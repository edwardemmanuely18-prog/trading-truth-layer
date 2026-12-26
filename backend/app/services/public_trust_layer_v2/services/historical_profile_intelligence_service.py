from __future__ import annotations

from app.services.public_trust_layer_v2.commercial_entitlements import ptl_features_required

"""Read-only historical profile intelligence projection for one exact UCS claim version.

PTL composes existing canonical outputs. It does not calculate performance,
classify market regimes, create episode boundaries, infer causal attribution,
or replace Claim Operations, TPS, DAS, Market Environment, Evidence Registry,
Temporal Trust or TVS.
"""

import hashlib
import json
import math
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from time import perf_counter
from typing import Any, Mapping, Sequence

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotAvailable
from app.services.analytics_v2.measurement_contracts import measurement_metadata_for
from app.services.market_environment.models.claim_context import MarketEnvironmentClaimContextSnapshot
from app.services.temporal_trust_v2 import TemporalTrustService


class PTLHistoricalIntelligenceNotFound(RuntimeError):
    """The exact workspace LOCKED/PUBLIC claim version was not found."""


class PTLHistoricalIntelligenceSourceUnavailable(RuntimeError):
    """A canonical claim or history source could not be projected safely."""


_MAX_MARKET_CONTEXT_SNAPSHOTS = 50
_MAX_MARKET_OBSERVATIONS = 300
_MAX_SOURCE_EVIDENCE_EVENTS = 1000
_MAX_TEMPORAL_EVENTS = 500
_MAX_SERIES_POINTS = 256
_MAX_REGISTER_RECORDS = 1600
_MAX_TEXT = 320

# Exact canonical JSONB paths used by the historical projection. Keep these lists
# aligned with the member accesses below; selecting a complete parent object can
# cause very large TOAST values to be transferred and decoded unnecessarily.
_HISTORICAL_CLAIM_INTELLIGENCE_FIELDS = ("period_start", "period_end")
_HISTORICAL_OBSERVED_SCOPE_FIELDS = (
    "period_start",
    "period_end",
    "resolution_status",
    "registry_evidence_ids",
    "timeline_events",
)
_HISTORICAL_ANALYTICS_FIELDS = (
    "domain_output_states",
    "domain_outputs",
    "domain_output_metadata",
    "analytics_version",
    "generated_at",
)
_HISTORICAL_EVIDENCE_FIELDS = (
    "required_evidence_coverage_ratio",
    "eligible_evidence_class_coverage_ratio",
    "object_coverage_ratio",
    "reconciliation_status",
    "freshness_status",
    "missing_required_requirement_count",
    "required_requirement_count",
    "registered_object_count",
    "evidence_count",
    "eligible_count",
    "coverage_basis",
)
_HISTORICAL_PERFORMANCE_FIELDS = ("available", "version", "generated_at")

_SENSITIVE_REFERENCE_RE = re.compile(
    r"(?i)(?:workspace[_ -]?id|claim[_ -]?id|snapshot[_ -]?id|certificate[_ -]?id|"
    r"account[_ -]?id|provider[_ -]?id|record[_ -]?id|source[_ -]?reference|"
    r"canonical[_ -]?evidence[_ -]?id|registry[_ -]?id|connection[_ -]?id|"
    r"event[_ -]?id|dependency[_ -]?key)\s*[:=]"
)
_UUID_RE = re.compile(
    r"(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
)
_LONG_HEX_RE = re.compile(r"(?i)\b[0-9a-f]{32,}\b")
_ALLOWED_PERFORMANCE_METRICS = frozenset({
    "equity_curve",
    "equity_return_series",
    "periodic_returns",
    "equity_growth",
    "return_stability",
})
_ALLOWED_DRAWDOWN_METRICS = frozenset({
    "drawdown_series",
    "rolling_drawdown",
    "drawdown_duration",
    "drawdown_velocity",
    "recovery_duration",
    "max_drawdown",
    "equity_series_max_drawdown_ratio",
    "return_series_max_drawdown_ratio",
})
_ALLOWED_TEMPORAL_EVENT_TYPES = frozenset({
    "ANALYTICAL_OUTPUT_CHANGE_OBSERVED",
    "ANALYTICAL_MEASUREMENT_CONTRACT_CHANGED",
})


def _jsonb_member_projection(column: Any, fields: Sequence[str], *, label: str) -> Any:
    """Build one compact JSONB object from only the canonical paths consumed here."""
    arguments: list[Any] = []
    for field in fields:
        arguments.extend((field, column[field]))
    return func.jsonb_build_object(*arguments).label(label)


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _sequence(value: Any) -> Sequence[Any]:
    return value if isinstance(value, (list, tuple)) else ()


def _text(value: Any, *, limit: int = _MAX_TEXT) -> str | None:
    if value is None or isinstance(value, (Mapping, list, tuple, set)):
        return None
    rendered = str(value).strip()
    if not rendered:
        return None
    if _SENSITIVE_REFERENCE_RE.search(rendered):
        return None
    rendered = _UUID_RE.sub("[reference withheld]", rendered)
    rendered = _LONG_HEX_RE.sub("[reference withheld]", rendered)
    return rendered[:limit]


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return _text(value, limit=96)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(Decimal(str(value)))
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _nonnegative_int(value: Any) -> int | None:
    number = _number(value)
    if number is None or number < 0 or not number.is_integer():
        return None
    return int(number)


def _ratio(value: Any) -> float | None:
    number = _number(value)
    if number is None or number < 0 or number > 1:
        return None
    return number


def _date_part(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    rendered = str(value).strip()
    if not rendered:
        return None
    try:
        return date.fromisoformat(rendered[:10])
    except ValueError:
        return None


def _date_filter_matches(
    *,
    start_value: Any,
    end_value: Any,
    selected_start: date | None,
    selected_end: date | None,
) -> bool:
    start = _date_part(start_value)
    end = _date_part(end_value) or start
    if selected_start is None and selected_end is None:
        return True
    # If a record has no temporal basis, it cannot be placed inside a selected
    # period. It remains visible in the unfiltered register.
    if start is None and end is None:
        return False
    if start is None:
        start = end
    if end is None:
        end = start
    if selected_start is not None and end < selected_start:
        return False
    if selected_end is not None and start > selected_end:
        return False
    return True


def _date_sort_key(value: Any) -> tuple[int, str]:
    """Keep explicit UTC instants separate from source-local/date-only values."""
    if isinstance(value, datetime):
        if value.tzinfo is not None and value.utcoffset() is not None:
            return (0, value.astimezone(timezone.utc).isoformat())
        return (1, value.isoformat())
    if isinstance(value, date):
        return (1, value.isoformat())
    rendered = str(value or "").strip()
    if not rendered:
        return (2, "")
    try:
        parsed = datetime.fromisoformat(rendered.replace("Z", "+00:00"))
        if parsed.tzinfo is not None and parsed.utcoffset() is not None:
            return (0, parsed.astimezone(timezone.utc).isoformat())
        return (1, parsed.isoformat())
    except ValueError:
        return (1, rendered)


def _opaque_identity(value: Any) -> str | None:
    """Normalize an internal identifier for equality checks only; never display it."""
    if value is None:
        return None
    rendered = str(value).strip()
    return rendered or None


def _snapshot_integrity(payload: Mapping[str, Any], stored_hash: Any) -> bool:
    # Hashes are verification material, not display text: validate the raw
    # 64-character digest before any public-safe text redaction is applied.
    expected = str(stored_hash or "").strip()
    if not re.fullmatch(r"(?i)[0-9a-f]{64}", expected):
        return False
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    actual = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return actual.lower() == expected.lower()


def _safe_string_list(value: Any, *, limit: int = 12) -> list[str]:
    output: list[str] = []
    seen: set[str] = set()
    for item in _sequence(value):
        rendered = _text(item, limit=120)
        if not rendered or rendered in seen:
            continue
        seen.add(rendered)
        output.append(rendered)
        if len(output) >= limit:
            break
    return output


def _claim_period(bundle: Mapping[str, Any], claim: UCSClaim) -> tuple[str | None, str | None]:
    claim_intelligence = _mapping(bundle.get("claim_intelligence"))
    observed_scope = _mapping(bundle.get("observed_scope"))
    canonical_scope = _mapping(claim.canonical_json)
    scope = _mapping(canonical_scope.get("scope"))
    start = (
        _iso(scope.get("period_start") or scope.get("start_date"))
        or _iso(claim_intelligence.get("period_start"))
    )
    end = (
        _iso(scope.get("period_end") or scope.get("end_date"))
        or _iso(claim_intelligence.get("period_end"))
    )
    # Observed period is not a substitute for declared scope. It is returned
    # separately in the response when the claim contract does not supply dates.
    return start, end


def _project_market_state(row: MarketEnvironmentClaimContextSnapshot) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    payload = _mapping(row.context_payload)
    market_context = _mapping(payload.get("market_context"))
    if not _snapshot_integrity(payload, row.snapshot_hash):
        return (
            {
                "status": "INTEGRITY_NOT_ESTABLISHED",
                "snapshot_version": int(row.snapshot_version),
                "context_status": _text(row.context_status),
                "integrity_check": "FAILED_OR_UNAVAILABLE",
                "scope_resolution": "NOT_EXPOSED",
                "limitations": ["The stored Market Environment claim-context snapshot did not pass its canonical hash check; state and observation values are withheld."],
            },
            [],
            [],
        )

    payload_claim = _mapping(payload.get("claim"))
    if (
        _nonnegative_int(payload_claim.get("workspace_id")) != int(row.workspace_id)
        or _nonnegative_int(payload_claim.get("claim_id")) != int(row.claim_id)
        or _nonnegative_int(payload_claim.get("version_number")) != int(row.version_number)
    ):
        return (
            {
                "status": "IDENTITY_NOT_ESTABLISHED",
                "snapshot_version": int(row.snapshot_version),
                "context_status": _text(row.context_status),
                "integrity_check": "SNAPSHOT_HASH_MATCH_BUT_PAYLOAD_IDENTITY_MISMATCH",
                "scope_resolution": "NOT_EXPOSED",
                "limitations": ["The hashed Market Environment payload identity does not match its exact claim-context row; state and observation values are withheld."],
            },
            [],
            [],
        )

    scope_resolution = _mapping(market_context.get("scope_resolution"))
    if scope_resolution.get("global_fallback_used") is not False:
        return (
            {
                "status": "EXACT_SCOPE_NOT_ESTABLISHED",
                "snapshot_version": int(row.snapshot_version),
                "context_status": _text(row.context_status),
                "integrity_check": "SNAPSHOT_HASH_MATCH",
                "scope_resolution": "GLOBAL_FALLBACK_OR_EXACT_SCOPE_UNCONFIRMED",
                "limitations": ["The canonical snapshot does not explicitly establish exact claim-scope resolution without global fallback; market state and observations are withheld."],
            },
            [],
            [],
        )

    states: list[dict[str, Any]] = []
    for raw in _sequence(market_context.get("states")):
        state = _mapping(raw)
        states.append({
            "dimension": _text(state.get("dimension_name") or state.get("dimension_code"), limit=120),
            "canonical_state_label": _text(state.get("state_label"), limit=120),
            "directional_state": _text(state.get("directional_state"), limit=80),
            "confidence_band": _text(state.get("confidence_band"), limit=80),
            "as_of_date": _iso(state.get("as_of_date")),
            "snapshot_generated_at": _iso(state.get("generated_at")),
            "series_observed": _nonnegative_int(state.get("series_observed")),
            "series_expected": _nonnegative_int(state.get("series_expected")),
            "freshness_status": _text(state.get("freshness_status"), limit=80),
            "coherence_status": _text(state.get("coherence_status"), limit=80),
            "methodology_version": _text(state.get("methodology_version"), limit=96),
            "timestamp_basis": "CANONICAL_MARKET_STATE_AS_OF_DATE",
        })

    observations: list[dict[str, Any]] = []
    for raw in _sequence(market_context.get("observations")):
        observation = _mapping(raw)
        value = _number(observation.get("value"))
        unit = _text(observation.get("unit"), limit=64)
        observations.append({
            "record_type": "MARKET_OBSERVATION",
            "title": _text(observation.get("series_name") or observation.get("series_code") or "Market observation", limit=160),
            "dimension": _text(observation.get("dimension_name") or observation.get("dimension_code"), limit=120),
            "provider": _text(observation.get("provider_name"), limit=120),
            "dataset": _text(observation.get("dataset_name"), limit=120),
            "period_start": _iso(observation.get("period")),
            "period_end": _iso(observation.get("period_end")),
            "observed_at": _iso(observation.get("observed_at")),
            "value": value,
            "unit": unit,
            "vintage_date": _iso(observation.get("vintage_date")),
            "published_at": _iso(observation.get("released_at") or observation.get("release_published_at")),
            "release_vintage_date": _iso(observation.get("release_vintage_date")),
            "revision_number": _nonnegative_int(observation.get("revision_number")),
            "temporal_availability_basis": _text(observation.get("temporal_availability_basis"), limit=80),
            "evidence_timestamp_source": _text(observation.get("evidence_timestamp_source"), limit=80),
            "timestamp_basis": _text(observation.get("evidence_timestamp_source"), limit=80) or "SOURCE_PERIOD_OR_RELEASE_CONTEXT",
            "source_authority": "MARKET_ENVIRONMENT_CLAIM_CONTEXT_SNAPSHOT",
            "limitation": "A market observation is contextual evidence; it does not establish claim truth or causal attribution.",
        })

    status = _text(market_context.get("status") or row.context_status, limit=80) or "NOT_ESTABLISHED"
    state_status = "AVAILABLE" if states else "NO_EXACT_SCOPE_STATE_REFERENCES"
    if status in {"RELEVANCE_NOT_RESOLVED", "SCOPE_PERIOD_NOT_ESTABLISHED"}:
        state_status = status
    track = {
        "status": state_status,
        "context_status": status,
        "snapshot_version": int(row.snapshot_version),
        "snapshot_created_at": _iso(row.created_at),
        "scope_period_start": _iso(row.scope_period_start),
        "scope_period_end": _iso(row.scope_period_end),
        "exact_scope_match": scope_resolution.get("global_fallback_used") is False,
        "scope_resolution_status": _text(scope_resolution.get("status"), limit=80),
        "global_fallback_used": bool(scope_resolution.get("global_fallback_used", False)),
        "state_reference_count": len(states),
        "observation_reference_count": len(observations),
        "integrity_check": "SNAPSHOT_HASH_MATCH",
        "limitations": _safe_string_list(market_context.get("limitations"), limit=12),
        "authority": "MARKET_ENVIRONMENT",
    }
    return track, states[:_MAX_MARKET_OBSERVATIONS], observations[:_MAX_MARKET_OBSERVATIONS]


def _project_analytics_series(
    analytics: Mapping[str, Any],
    *,
    metric_key: str,
    selected_start: date | None,
    selected_end: date | None,
) -> dict[str, Any]:
    states = _mapping(analytics.get("domain_output_states"))
    outputs = _mapping(analytics.get("domain_outputs"))
    metadata_map = _mapping(analytics.get("domain_output_metadata"))
    output_state = str(states.get(metric_key) or "NOT_ASSESSED").strip().upper()
    source = _mapping(metadata_map.get(metric_key))
    owner = str(source.get("source") or source.get("owner") or "").strip().upper()
    raw_points = _sequence(outputs.get(metric_key))
    if output_state != "COMPUTED" or owner != "DAS" or not raw_points:
        return {
            "metric_key": metric_key,
            "status": output_state if output_state != "COMPUTED" else "NOT_AVAILABLE_IN_CANONICAL_SNAPSHOT",
            "point_count": 0,
            "points": [],
            "methodology": _text(source.get("methodology")),
            "limitations": _safe_string_list(source.get("limitations"), limit=8),
            "authority": "DAS",
        }

    measurement = measurement_metadata_for("DAS", metric_key)
    unit = _text(source.get("unit") or measurement.get("unit"), limit=80)
    display_unit = _text(source.get("display_unit") or measurement.get("display_unit"), limit=40)
    display_scale = _number(source.get("display_scale") or measurement.get("display_scale")) or 1.0
    currency_code = _text(source.get("currency_code") or source.get("currency") or measurement.get("currency_code"), limit=16)
    methodology = _text(source.get("methodology"), limit=300)
    required_inputs = _safe_string_list(source.get("required_inputs"), limit=12)
    source_evidence = _safe_string_list(source.get("source_evidence"), limit=12)
    if not methodology or not unit:
        return {
            "metric_key": metric_key,
            "status": "MEASUREMENT_CONTRACT_INCOMPLETE",
            "point_count": 0,
            "points": [],
            "methodology": methodology,
            "unit": unit,
            "limitations": ["The canonical output lacks a complete measurement description; values are withheld."],
            "authority": "DAS",
        }

    points: list[dict[str, Any]] = []
    eligible_points: list[dict[str, Any]] = []
    raw_count = len(raw_points)
    for raw in raw_points:
        point = _mapping(raw)
        timestamp = _iso(point.get("timestamp"))
        value = _number(point.get("value"))
        if timestamp is None or value is None:
            continue
        if not _date_filter_matches(
            start_value=timestamp,
            end_value=timestamp,
            selected_start=selected_start,
            selected_end=selected_end,
        ):
            continue
        eligible_points.append({"timestamp": timestamp, "value": value, "timestamp_basis": "CANONICAL_ANALYTICS_POINT_TIMESTAMP"})

    eligible_points.sort(key=lambda item: _date_sort_key(item.get("timestamp")))
    points = eligible_points[:_MAX_SERIES_POINTS]

    return {
        "metric_key": metric_key,
        "status": "AVAILABLE" if points else "NO_POINTS_IN_SELECTED_TIME_WINDOW",
        "point_count": len(points),
        "source_point_count": raw_count,
        "eligible_point_count_in_selected_window": len(eligible_points),
        "points_omitted_by_projection_limit": max(0, len(eligible_points) - len(points)),
        "points": points,
        "unit": unit,
        "display_unit": display_unit,
        "display_scale": display_scale,
        "currency_code": currency_code,
        "currency_basis": "SOURCE_SUPPLIED" if currency_code else "NOT_SUPPLIED",
        "methodology": methodology,
        "required_inputs": required_inputs,
        "source_evidence_categories": source_evidence,
        "limitations": _safe_string_list(source.get("limitations"), limit=8),
        "analytics_version": _text(analytics.get("analytics_version"), limit=96),
        "generated_at": _iso(analytics.get("generated_at")),
        "authority": "DAS",
        "recalculated_by_ptl": False,
    }


def _project_drawdown_scalar(analytics: Mapping[str, Any], key: str) -> dict[str, Any] | None:
    states = _mapping(analytics.get("domain_output_states"))
    outputs = _mapping(analytics.get("domain_outputs"))
    metadata_map = _mapping(analytics.get("domain_output_metadata"))
    state = str(states.get(key) or "NOT_ASSESSED").strip().upper()
    metadata = _mapping(metadata_map.get(key))
    if state != "COMPUTED" or key not in outputs:
        return None
    value = _number(outputs.get(key))
    if value is None:
        return None
    measurement = measurement_metadata_for("DAS", key)
    unit = _text(metadata.get("unit") or measurement.get("unit"), limit=80)
    methodology = _text(metadata.get("methodology"), limit=300)
    if not unit or not methodology:
        return None
    return {
        "metric_key": key,
        "value": value,
        "unit": unit,
        "display_unit": _text(metadata.get("display_unit") or measurement.get("display_unit"), limit=40),
        "display_scale": _number(metadata.get("display_scale") or measurement.get("display_scale")) or 1.0,
        "methodology": methodology,
        "required_inputs": _safe_string_list(metadata.get("required_inputs"), limit=10),
        "limitations": _safe_string_list(metadata.get("limitations"), limit=8),
        "authority": "DAS",
    }


def _project_temporal_events(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
) -> tuple[list[dict[str, Any]], bool]:
    raw_events = TemporalTrustService(db).list_trust_intelligence_events(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        limit=_MAX_TEMPORAL_EVENTS,
        offset=0,
        scope="claim",
        formal_only=False,
    )

    projected: list[dict[str, Any]] = []
    for raw in raw_events:
        event = _mapping(raw)
        event_type = str(event.get("event_type") or "").strip().upper()
        if event_type not in _ALLOWED_TEMPORAL_EVENT_TYPES:
            continue
        metadata = _mapping(event.get("metadata"))
        if (
            _nonnegative_int(metadata.get("claim_id")) != claim_id
            or _nonnegative_int(metadata.get("version_number")) != version_number
        ):
            continue
        if str(metadata.get("event_mode") or "").upper() == "OBSERVATION_ONLY" or bool(metadata.get("observation_only")):
            observation_mode = "OBSERVATION_ONLY"
        else:
            observation_mode = "CANONICAL_CHANGE_EVENT"
        metric_key = str(metadata.get("metric_key") or "").strip()
        source_type = str(event.get("source_type") or metadata.get("owner") or "").strip().upper()
        if not metric_key or source_type not in {"TPS", "DAS"}:
            continue
        if metric_key not in (_ALLOWED_PERFORMANCE_METRICS | _ALLOWED_DRAWDOWN_METRICS):
            continue

        before = _mapping(event.get("before_state"))
        after = _mapping(event.get("after_state"))
        measurement = _mapping(metadata.get("measurement"))
        current_time = _iso(after.get("timestamp") or event.get("effective_at"))
        previous_time = _iso(before.get("timestamp"))
        current_value = _number(after.get("value"))
        previous_value = _number(before.get("value"))
        if current_time is None:
            continue

        projected.append({
            "record_type": "ANALYTICAL_OUTPUT_CHANGE_OBSERVED",
            "title": f"{metric_key.replace('_', ' ').title()} observation",
            "metric_key": metric_key,
            "source_domain": source_type,
            "observation_origin": _text(metadata.get("observation_origin"), limit=80),
            "comparison_basis": _text(metadata.get("comparison_basis"), limit=120),
            "effective_at": _iso(event.get("effective_at")),
            "observed_at": _iso(event.get("observed_at")),
            "previous_timestamp": previous_time,
            "current_timestamp": current_time,
            "previous_value": previous_value,
            "current_value": current_value,
            "unit": _text(measurement.get("unit") or after.get("unit"), limit=80),
            "display_unit": _text(measurement.get("display_unit") or after.get("display_unit"), limit=40),
            "currency_code": _text(measurement.get("currency_code") or after.get("currency_code"), limit=16),
            "methodology": _text(measurement.get("methodology") or after.get("methodology"), limit=240),
            "materiality_assessment": _text(metadata.get("materiality_assessment"), limit=80) or "NOT_ASSESSED",
            "support_kind": "CANONICAL_ANALYTICAL_CHANGE_OBSERVATION",
            "evidence_condition": "NOT_ASSESSED_BY_TEMPORAL_OBSERVATION",
            "processing_state": observation_mode,
            "timestamp_basis": (
                "CANONICAL_NATIVE_SERIES_POINT_TIME"
                if metadata.get("observation_origin") == "CANONICAL_NATIVE_SERIES"
                else "CANONICAL_CLAIM_VERSION_GENERATED_AT"
            ),
            "causal_attribution": "NOT_ESTABLISHED",
            "claim_verification": "NOT_A_TVS_VERIFICATION_RESULT",
            "source_authority": "TEMPORAL_TRUST",
            "limitations": ["An observed output change does not establish materiality, cause or claim truth."],
        })
    truncated = len(raw_events) >= _MAX_TEMPORAL_EVENTS
    return projected, truncated


def _project_source_evidence_events(
    observed_scope: Mapping[str, Any],
    *,
    selected_start: date | None,
    selected_end: date | None,
) -> tuple[list[dict[str, Any]], int]:
    allowed_registry_ids = {
        str(value).strip()
        for value in _sequence(observed_scope.get("registry_evidence_ids"))
        if value is not None and str(value).strip()
    }
    raw_events = _sequence(observed_scope.get("timeline_events"))
    projected: list[dict[str, Any]] = []
    for raw in raw_events[:_MAX_SOURCE_EVIDENCE_EVENTS]:
        event = _mapping(raw)
        # UUID/opaque Registry identity is used only for exact membership. It is
        # never passed through display sanitization and is never returned.
        registry_id = _opaque_identity(event.get("registry_object_id"))
        if not registry_id or registry_id not in allowed_registry_ids:
            continue
        event_time = _iso(event.get("source_event_time"))
        source_observed = _iso(event.get("source_observed_at"))
        period_start = _iso(event.get("evidence_period_start"))
        period_end = _iso(event.get("evidence_period_end"))
        registered_at = _iso(event.get("ingested_at"))
        if not _date_filter_matches(
            start_value=event_time or source_observed or period_start,
            end_value=period_end or event_time or source_observed or period_start,
            selected_start=selected_start,
            selected_end=selected_end,
        ):
            continue
        temporal_basis = _text(event.get("temporal_basis"), limit=80) or "NOT_ESTABLISHED"
        source_category = _text(event.get("category"), limit=80) or "SOURCE_EVIDENCE_OBSERVATION"
        is_source_metric = source_category == "SOURCE_METRIC_REPORT"
        support_kind = (
            "SOURCE_REPORTED_METRIC"
            if is_source_metric
            else (
                "OBSERVED_IN_SOURCE"
                if str(event.get("temporal_confidence") or "").upper() == "SOURCE_DECLARED"
                else "SOURCE_REPORTED_PERIOD"
            )
        )
        projected.append({
            "record_type": "SOURCE_METRIC_REPORT" if is_source_metric else "SOURCE_EVIDENCE_OBSERVATION",
            "title": _text(event.get("title") or event.get("event_kind") or "Source evidence observation", limit=160),
            "event_kind": _text(event.get("event_kind") or source_category, limit=80),
            "source_category": source_category,
            "evidence_type": _text(event.get("evidence_type"), limit=80),
            "source_metric_key": _text(event.get("source_metric_key"), limit=120) if is_source_metric else None,
            "source_metric_value": _number(event.get("source_metric_value")) if is_source_metric else None,
            "source_metric_unit": _text(event.get("source_metric_unit"), limit=80) if is_source_metric else None,
            "source_metric_dimension": _text(event.get("source_metric_dimension"), limit=120) if is_source_metric else None,
            "source_attribution": "SOURCE_SYSTEM_RECORDED_BUT_IDENTIFIER_WITHHELD",
            "occurred_at": event_time,
            "source_observed_at": source_observed,
            "evidence_period_start": period_start,
            "evidence_period_end": period_end,
            "registered_at": registered_at,
            "timestamp_basis": temporal_basis,
            "temporal_confidence": _text(event.get("temporal_confidence"), limit=80),
            "eligibility_state": _text(event.get("eligibility_state"), limit=80),
            "relationship_state": "EXACT_REGISTRY_OBJECT_LINKED_TO_CLAIM_SCOPE",
            "support_kind": support_kind,
            "evidence_condition": _text(event.get("eligibility_state"), limit=80) or "NOT_ASSESSED",
            "materiality": "NOT_ASSESSED",
            "claim_verification": "NOT_A_TVS_VERIFICATION_RESULT",
            "causal_attribution": "NOT_ESTABLISHED",
            "source_authority": "UCS_OBSERVED_SCOPE_AND_EVIDENCE_REGISTRY",
            "limitations": [
                "This is a source observation linked to the claim scope, not proof that the reported activity caused a performance outcome.",
                "Source-reported metrics are displayed as reported; PTL does not recalculate or independently verify them.",
                "Registry registration time is shown separately from source event and observation time.",
            ],
        })
    omitted = max(0, len(raw_events) - _MAX_SOURCE_EVIDENCE_EVENTS)
    return projected, omitted


def _project_market_observation_records(
    market_observations: Sequence[Mapping[str, Any]],
    *,
    selected_start: date | None,
    selected_end: date | None,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for observation in market_observations:
        period_start = _iso(observation.get("period_start"))
        period_end = _iso(observation.get("period_end"))
        published_at = _iso(observation.get("published_at"))
        if not _date_filter_matches(
            start_value=period_start or published_at,
            end_value=period_end or period_start or published_at,
            selected_start=selected_start,
            selected_end=selected_end,
        ):
            continue
        records.append({
            **dict(observation),
            "support_kind": "SOURCE_REPORTED_OBSERVATION",
            "evidence_condition": "POINT_IN_TIME_ELIGIBLE_IN_MARKET_CONTEXT_SNAPSHOT",
            "materiality": "NOT_ASSESSED",
            "claim_verification": "NOT_A_TVS_VERIFICATION_RESULT",
            "causal_attribution": "NOT_ESTABLISHED",
        })
    return records


def _all_record_time(record: Mapping[str, Any]) -> Any:
    return (
        record.get("occurred_at")
        or record.get("current_timestamp")
        or record.get("period_start")
        or record.get("evidence_period_start")
        or record.get("as_of_date")
        or record.get("effective_at")
        or record.get("published_at")
        or record.get("source_observed_at")
        or record.get("observed_at")
    )


def _chronology_precision(records: Sequence[Mapping[str, Any]]) -> str:
    has_offset = False
    has_unqualified = False
    for record in records:
        for key in (
            "occurred_at", "current_timestamp", "effective_at", "observed_at",
            "source_observed_at", "published_at", "period_start", "as_of_date", "timestamp",
        ):
            value = record.get(key)
            if value is None:
                continue
            sort_group, _ = _date_sort_key(value)
            if sort_group == 0:
                has_offset = True
            elif sort_group == 1:
                has_unqualified = True
    if has_offset and has_unqualified:
        return "MIXED_EXPLICIT_INSTANTS_AND_SOURCE_LOCAL_OR_DATE_ONLY_VALUES"
    if has_offset:
        return "EXPLICIT_OFFSET_AWARE_INSTANTS"
    if has_unqualified:
        return "SOURCE_LOCAL_OR_DATE_ONLY_VALUES"
    return "NO_TEMPORAL_VALUES_ESTABLISHED"


@ptl_features_required('feature.public_trust.page.fund_institution_strategy_profile.access')
def get_public_claim_historical_profile_intelligence(
    db: Session,
    *,
    workspace_id: int,
    claim_id: int,
    version_number: int,
    start_date: date | None = None,
    end_date: date | None = None,
    record_type: str | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    """Compose a bounded, workspace-internal historical preview for one exact public claim version."""
    if workspace_id < 1 or claim_id < 1 or version_number < 1:
        raise ValueError("workspace_id, claim_id and version_number must be positive.")
    if page < 1 or page_size < 1 or page_size > 100:
        raise ValueError("page must be positive and page_size must be between 1 and 100.")
    if start_date and end_date and start_date > end_date:
        raise ValueError("start_date must be on or before end_date.")
    normalized_record_type = str(record_type or "").strip().upper() or None
    normalized_search = str(search or "").strip()[:100].casefold() or None
    allowed_register_types = {
        "SOURCE_EVIDENCE_OBSERVATION",
        "SOURCE_METRIC_REPORT",
        "MARKET_OBSERVATION",
        "ANALYTICAL_OUTPUT_CHANGE_OBSERVED",
    }
    if normalized_record_type and normalized_record_type not in allowed_register_types:
        raise ValueError("record_type is not a supported historical register type.")

    projection_started = perf_counter()
    claim_query_started = perf_counter()
    claim = (
        db.query(UCSClaim)
        .filter(
            UCSClaim.workspace_id == workspace_id,
            UCSClaim.id == claim_id,
            UCSClaim.version_number == version_number,
            UCSClaim.lifecycle == "LOCKED",
            UCSClaim.visibility == "PUBLIC",
        )
        .first()
    )
    print(
        "[PTL PERF]",
        {
            "stage": "historical.claim_lookup",
            "elapsed_ms": round((perf_counter() - claim_query_started) * 1000, 3),
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
        },
        flush=True,
    )
    if claim is None or (
        int(getattr(claim, "workspace_id", -1)) != workspace_id
        or int(getattr(claim, "id", -1)) != claim_id
        or int(getattr(claim, "version_number", -1)) != version_number
        or str(getattr(claim, "lifecycle", "")).upper() != "LOCKED"
        or str(getattr(claim, "visibility", "")).upper() != "PUBLIC"
    ):
        raise PTLHistoricalIntelligenceNotFound(
            "The exact workspace LOCKED/PUBLIC claim version is not available."
        )

    snapshot_query_started = perf_counter()
    snapshot = (
        db.query(
            UCSClaimSnapshotAvailable.workspace_id.label("workspace_id"),
            UCSClaimSnapshotAvailable.claim_id.label("claim_id"),
            UCSClaimSnapshotAvailable.version_number.label("version_number"),
            UCSClaimSnapshotAvailable.composite_snapshot_id.label("composite_snapshot_id"),
            UCSClaimSnapshotAvailable.generated_at.label("generated_at"),
            UCSClaimSnapshotAvailable.performance_snapshot_id.label("performance_snapshot_id"),
            UCSClaimSnapshotAvailable.evidence_snapshot_id.label("evidence_snapshot_id"),
            UCSClaimSnapshotAvailable.bundle_json["composite_snapshot_id"].label("bundle_composite_snapshot_id"),
            _jsonb_member_projection(
                UCSClaimSnapshotAvailable.bundle_json["claim_intelligence"],
                _HISTORICAL_CLAIM_INTELLIGENCE_FIELDS,
                label="claim_intelligence",
            ),
            _jsonb_member_projection(
                UCSClaimSnapshotAvailable.bundle_json["observed_scope"],
                _HISTORICAL_OBSERVED_SCOPE_FIELDS,
                label="observed_scope",
            ),
            _jsonb_member_projection(
                UCSClaimSnapshotAvailable.bundle_json["analytics"],
                _HISTORICAL_ANALYTICS_FIELDS,
                label="analytics",
            ),
            _jsonb_member_projection(
                UCSClaimSnapshotAvailable.bundle_json["evidence"],
                _HISTORICAL_EVIDENCE_FIELDS,
                label="evidence",
            ),
            _jsonb_member_projection(
                UCSClaimSnapshotAvailable.bundle_json["performance"],
                _HISTORICAL_PERFORMANCE_FIELDS,
                label="performance",
            ),
            UCSClaimSnapshotAvailable.snapshot_revision_id.label("snapshot_revision_id"),
            UCSClaimSnapshotAvailable.source_relation.label("source_relation"),
            UCSClaimSnapshotAvailable.provenance_status.label("provenance_status"),
            UCSClaimSnapshotAvailable.is_current.label("is_current"),
            UCSClaimSnapshotAvailable.source_claim_hash.label("source_claim_hash"),
        )
        .filter(
            UCSClaimSnapshotAvailable.workspace_id == workspace_id,
            UCSClaimSnapshotAvailable.claim_id == claim_id,
            UCSClaimSnapshotAvailable.version_number == version_number,
        )
        .first()
    )
    print(
        "[PTL PERF]",
        {
            "stage": "historical.snapshot_projection",
            "elapsed_ms": round((perf_counter() - snapshot_query_started) * 1000, 3),
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "projection_columns": 13,
            "full_bundle_hydration": False,
            "full_member_hydration": False,
            "projected_member_field_counts": {
                "claim_intelligence": len(_HISTORICAL_CLAIM_INTELLIGENCE_FIELDS),
                "observed_scope": len(_HISTORICAL_OBSERVED_SCOPE_FIELDS),
                "analytics": len(_HISTORICAL_ANALYTICS_FIELDS),
                "evidence": len(_HISTORICAL_EVIDENCE_FIELDS),
                "performance": len(_HISTORICAL_PERFORMANCE_FIELDS),
            },
        },
        flush=True,
    )
    if snapshot is None or (
        int(getattr(snapshot, "workspace_id", None) or -1) != workspace_id
        or int(getattr(snapshot, "claim_id", None) or -1) != claim_id
        or int(getattr(snapshot, "version_number", None) or -1) != version_number
    ):
        raise PTLHistoricalIntelligenceSourceUnavailable(
            "The canonical UCS snapshot for the exact claim version is not available."
        )
    bundle_snapshot_id = _opaque_identity(getattr(snapshot, "bundle_composite_snapshot_id", None))
    if not bundle_snapshot_id or bundle_snapshot_id != _opaque_identity(snapshot.composite_snapshot_id):
        raise PTLHistoricalIntelligenceSourceUnavailable(
            "The UCS bundle identity does not match its workspace claim snapshot row."
        )

    # Reconstruct only the canonical subdocuments consumed by this projection.
    # The large, unrelated UCS bundle members are never hydrated into Python.
    bundle = {
        "composite_snapshot_id": bundle_snapshot_id,
        "claim_intelligence": _mapping(getattr(snapshot, "claim_intelligence", None)),
        "observed_scope": _mapping(getattr(snapshot, "observed_scope", None)),
        "analytics": _mapping(getattr(snapshot, "analytics", None)),
        "evidence": _mapping(getattr(snapshot, "evidence", None)),
        "performance": _mapping(getattr(snapshot, "performance", None)),
    }
    claim_period_start, claim_period_end = _claim_period(bundle, claim)
    observed_scope = _mapping(bundle.get("observed_scope"))
    analytics = _mapping(bundle.get("analytics"))
    evidence = _mapping(bundle.get("evidence"))
    performance = _mapping(bundle.get("performance"))
    selected_start = start_date
    selected_end = end_date

    # Market Environment context is read only from exact claim-version snapshots.
    # Recompute is never invoked by PTL. All versions are retained for historical
    # state/vintage comparison; every one must pass its canonical payload hash.
    market_query_started = perf_counter()
    market_rows = (
        db.query(MarketEnvironmentClaimContextSnapshot)
        .filter(
            MarketEnvironmentClaimContextSnapshot.workspace_id == workspace_id,
            MarketEnvironmentClaimContextSnapshot.claim_id == claim_id,
            MarketEnvironmentClaimContextSnapshot.version_number == version_number,
        )
        .order_by(MarketEnvironmentClaimContextSnapshot.snapshot_version.desc())
        .limit(_MAX_MARKET_CONTEXT_SNAPSHOTS)
        .all()
    )
    market_rows = sorted(market_rows, key=lambda item: int(item.snapshot_version))
    print(
        "[PTL PERF]",
        {
            "stage": "historical.market_context_lookup",
            "elapsed_ms": round((perf_counter() - market_query_started) * 1000, 3),
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "returned_rows": len(market_rows),
        },
        flush=True,
    )

    market_state_points: list[dict[str, Any]] = []
    market_observations: list[dict[str, Any]] = []
    market_snapshot_integrity_failures = 0
    market_snapshot_versions: list[int] = []
    market_track_status = "NOT_ESTABLISHED"
    market_scope_context: dict[str, Any] = {}
    for market_row in market_rows:
        if (
            int(market_row.workspace_id) != workspace_id
            or int(market_row.claim_id) != claim_id
            or int(market_row.version_number) != version_number
        ):
            continue
        market_track, states, observations = _project_market_state(market_row)
        market_snapshot_versions.append(int(market_row.snapshot_version))
        if market_track.get("integrity_check") != "SNAPSHOT_HASH_MATCH":
            market_snapshot_integrity_failures += 1
            continue
        market_scope_context = market_track
        market_track_status = market_track.get("status") or "NOT_ESTABLISHED"
        for state in states:
            state = dict(state)
            state["market_context_snapshot_version"] = int(market_row.snapshot_version)
            if _date_filter_matches(
                start_value=state.get("as_of_date"),
                end_value=state.get("as_of_date"),
                selected_start=selected_start,
                selected_end=selected_end,
            ):
                market_state_points.append(state)
        for observation in observations:
            observation = dict(observation)
            observation["market_context_snapshot_version"] = int(market_row.snapshot_version)
            market_observations.append(observation)

    if market_rows and market_snapshot_integrity_failures == len(market_rows):
        market_track_status = "INTEGRITY_NOT_ESTABLISHED"
    elif not market_rows:
        market_track_status = "NO_EXACT_CLAIM_MARKET_CONTEXT_SNAPSHOT"

    market_observation_records = _project_market_observation_records(
        market_observations[:_MAX_MARKET_OBSERVATIONS],
        selected_start=selected_start,
        selected_end=selected_end,
    )

    # Canonical analytical series: only DAS outputs with an explicit COMPUTED
    # state, method, unit, required inputs and timestamps are eligible for a
    # timeline projection. PTL does not compute or interpolate values.
    capital_series = _project_analytics_series(
        analytics,
        metric_key="capital_base_series",
        selected_start=selected_start,
        selected_end=selected_end,
    )
    drawdown_series = _project_analytics_series(
        analytics,
        metric_key="drawdown_series",
        selected_start=selected_start,
        selected_end=selected_end,
    )
    drawdown_scalars = [
        item for item in (
            _project_drawdown_scalar(analytics, "drawdown_duration"),
            _project_drawdown_scalar(analytics, "drawdown_velocity"),
            _project_drawdown_scalar(analytics, "recovery_duration"),
        ) if item is not None
    ]

    temporal_query_started = perf_counter()
    temporal_records, temporal_history_truncated = _project_temporal_events(
        db,
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )
    print(
        "[PTL PERF]",
        {
            "stage": "historical.temporal_event_projection",
            "elapsed_ms": round((perf_counter() - temporal_query_started) * 1000, 3),
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "projected_events": len(temporal_records),
            "history_truncated": temporal_history_truncated,
        },
        flush=True,
    )
    temporal_records = [
        record for record in temporal_records
        if _date_filter_matches(
            start_value=record.get("current_timestamp") or record.get("effective_at"),
            end_value=record.get("current_timestamp") or record.get("effective_at"),
            selected_start=selected_start,
            selected_end=selected_end,
        )
    ]

    source_evidence_records, omitted_source_evidence_events = _project_source_evidence_events(
        observed_scope,
        selected_start=selected_start,
        selected_end=selected_end,
    )

    # One register retains explicit record families. These are source evidence
    # observations, market observations, or analytical output change observations;
    # no generic "verified activity" record is constructed.
    register_records: list[dict[str, Any]] = [
        *source_evidence_records,
        *market_observation_records,
        *temporal_records,
    ]
    if len(register_records) > _MAX_REGISTER_RECORDS:
        register_records = register_records[:_MAX_REGISTER_RECORDS]
        register_source_truncated = True
    else:
        register_source_truncated = False

    if normalized_record_type:
        filtered_records = [item for item in register_records if item.get("record_type") == normalized_record_type]
    else:
        filtered_records = list(register_records)
    if normalized_search:
        searchable_fields = ("title", "record_type", "event_kind", "source_category", "source_metric_key", "evidence_type", "metric_key", "dimension", "provider", "dataset")
        filtered_records = [
            item for item in filtered_records
            if any(normalized_search in str(item.get(field) or "").casefold() for field in searchable_fields)
        ]

    filtered_records.sort(
        key=lambda item: (
            _date_sort_key(_all_record_time(item)),
            str(item.get("record_type") or ""),
            str(item.get("title") or ""),
        )
    )
    total_filtered = len(filtered_records)
    start_index = (page - 1) * page_size
    page_items = filtered_records[start_index:start_index + page_size]

    observed_start = _iso(observed_scope.get("period_start"))
    observed_end = _iso(observed_scope.get("period_end"))
    declared_source_state = _text(observed_scope.get("resolution_status"), limit=80) or "NOT_ASSESSED"
    required_ratio = _ratio(evidence.get("required_evidence_coverage_ratio"))
    eligible_ratio = _ratio(evidence.get("eligible_evidence_class_coverage_ratio"))
    object_ratio = _ratio(evidence.get("object_coverage_ratio"))
    coverage_state = _text(evidence.get("reconciliation_status") or evidence.get("freshness_status"), limit=80)
    missing_requirement_count = _nonnegative_int(evidence.get("missing_required_requirement_count"))
    required_requirement_count = _nonnegative_int(evidence.get("required_requirement_count"))

    capital_base_series_available = capital_series.get("status") == "AVAILABLE"
    strategy_performance_track = {
        "status": "PERFORMANCE_SERIES_NOT_ESTABLISHED",
        "capital_base_observations_status": capital_series.get("status"),
        "capital_base_observations": capital_series if capital_base_series_available else None,
        "return_series": [],
        "return_basis": "NOT_ESTABLISHED_BY_THIS_SNAPSHOT_PROJECTION",
        "canonical_performance_summary_available": bool(performance.get("available")),
        "canonical_performance_version": _text(performance.get("version"), limit=96),
        "canonical_performance_generated_at": _iso(performance.get("generated_at")),
        "scalar_performance_values_disclosed": False,
        "notice": "Capital/equity observations, when available, are not investment returns. No TWR, MWR or cumulative return is inferred by PTL.",
        "authority": "TPS_FOR_PERFORMANCE_AND_DAS_FOR_CAPITAL_BASE_SERIES",
    }

    drawdown_track = {
        "status": drawdown_series.get("status"),
        "series": [drawdown_series] if drawdown_series.get("status") == "AVAILABLE" else [],
        "canonical_summaries": drawdown_scalars,
        "notice": "Drawdown and recovery values are shown only when the canonical DAS output is COMPUTED with method and unit metadata. PTL does not reconstruct peaks, troughs or recovery intervals.",
        "authority": "DAS",
    }

    market_track = {
        "status": market_track_status,
        "points": market_state_points[:_MAX_MARKET_OBSERVATIONS],
        "snapshot_versions": market_snapshot_versions,
        "snapshot_history_truncated": len(market_rows) >= _MAX_MARKET_CONTEXT_SNAPSHOTS,
        "snapshot_integrity_failures": market_snapshot_integrity_failures,
        "latest_context": market_scope_context,
        "notice": "Market-state references are exact-scope point-in-time snapshots, not inferred state intervals. Market observation chronology and market-state classification remain separate.",
        "authority": "MARKET_ENVIRONMENT",
    }

    source_metric_report_count = sum(item.get("record_type") == "SOURCE_METRIC_REPORT" for item in source_evidence_records)
    source_evidence_observation_count = len(source_evidence_records) - source_metric_report_count
    material_events_track = {
        "status": "PARTIALLY_AVAILABLE" if (source_evidence_records or temporal_records) else "NO_CANONICAL_EVENTS_IN_SCOPE",
        "source_observation_count": len(source_evidence_records),
        "source_evidence_observation_count": source_evidence_observation_count,
        "source_metric_report_count": source_metric_report_count,
        "analytical_output_change_count": len(temporal_records),
        "account_strategy_event_records_available": False,
        "notice": "This increment distinguishes claim-linked institutional source-record observations, source-reported metric reports and canonical analytical output change observations. Source metrics are not recalculated or independently verified by PTL. No account/strategy transaction events are inferred.",
        "authority": "UCS_OBSERVED_SCOPE_AND_TEMPORAL_TRUST",
    }

    coverage_track = {
        "status": "AVAILABLE" if any(value is not None for value in (required_ratio, eligible_ratio, object_ratio, required_requirement_count)) else "NOT_ASSESSED",
        "assessment_state": coverage_state or "NOT_ASSESSED",
        "observed_scope_resolution": declared_source_state,
        "observed_period_start": observed_start,
        "observed_period_end": observed_end,
        "required_evidence_coverage_ratio": required_ratio,
        "eligible_evidence_class_coverage_ratio": eligible_ratio,
        "object_coverage_ratio": object_ratio,
        "required_requirement_count": required_requirement_count,
        "missing_required_requirement_count": missing_requirement_count,
        "registered_evidence_count": _nonnegative_int(evidence.get("registered_object_count") or evidence.get("evidence_count")),
        "eligible_evidence_count": _nonnegative_int(evidence.get("eligible_count")),
        "coverage_basis": _text(evidence.get("coverage_basis"), limit=260),
        "selected_time_window": {
            "start_date": selected_start.isoformat() if selected_start else None,
            "end_date": selected_end.isoformat() if selected_end else None,
        },
        "temporal_interval_coverage": "NOT_ESTABLISHED_AS_INTERVALS_BY_CURRENT_UCS_SNAPSHOT",
        "notice": "An observed evidence period is not the complete declared claim period. Missing coverage is not converted to zero, and coverage does not establish claim truth.",
        "authority": "CLAIM_OPERATIONS_UCS_AND_GOVERNED_EVIDENCE_COVERAGE",
    }

    claim_name = _text(claim.name, limit=255)
    claim_type = _text(claim.claim_type, limit=64)
    declared_scope = _mapping(claim.canonical_json)
    declared_scope_payload = _mapping(declared_scope.get("scope"))
    declared_account_scope = _safe_string_list(
        declared_scope_payload.get("account_ids") or declared_scope_payload.get("accounts"), limit=20
    )
    declared_strategy_scope = _safe_string_list(
        declared_scope_payload.get("strategies") or declared_scope_payload.get("strategy_ids"), limit=20
    )

    result = {
        "claim": {
            "claim_id": claim_id,
            "version_number": version_number,
            "name": claim_name,
            "claim_type": claim_type,
            "lifecycle": "LOCKED",
            "visibility": "PUBLIC",
            "declared_period_start": claim_period_start,
            "declared_period_end": claim_period_end,
            "observed_period_start": observed_start,
            "observed_period_end": observed_end,
            "declared_strategy_scope_count": len(declared_strategy_scope),
            "declared_account_scope_count": len(declared_account_scope),
            "declared_account_scope_disclosed": False,
        },
        "canonical_snapshot": {
            "composite_snapshot_present": True,
            "snapshot_generated_at": _iso(snapshot.generated_at),
            "performance_snapshot_present": bool(_text(snapshot.performance_snapshot_id, limit=255)),
            "evidence_snapshot_present": bool(_text(snapshot.evidence_snapshot_id, limit=255)),
            "analytics_version": _text(analytics.get("analytics_version"), limit=96),
            "analytics_generated_at": _iso(analytics.get("generated_at")),
            "reconstructed_from_exact_claim_version": True,
            "snapshot_revision_id": _text(getattr(snapshot, "snapshot_revision_id", None), limit=36),
            "source_relation": _text(getattr(snapshot, "source_relation", None), limit=16),
            "provenance_status": _text(getattr(snapshot, "provenance_status", None), limit=64),
            "is_current": bool(getattr(snapshot, "is_current", False)),
            "source_claim_hash": _text(getattr(snapshot, "source_claim_hash", None), limit=64),
        },
        "time_axis": {
            "basis": "EXACT_CANONICAL_CLAIM_VERSION_AND_SOURCE_TIMESTAMPS",
            "claim_period_start": claim_period_start,
            "claim_period_end": claim_period_end,
            "selected_start_date": selected_start.isoformat() if selected_start else None,
            "selected_end_date": selected_end.isoformat() if selected_end else None,
            "shared_across_tracks": True,
            "chronology_precision": _chronology_precision(
                register_records
                + market_state_points
                + list(capital_series.get("points") or [])
                + list(drawdown_series.get("points") or [])
            ),
            "mixed_timestamp_qualification_notice": "Explicit-offset instants, source-local timestamps and date-only values remain distinguishable; they are not forced into false precision.",
        },
        "tracks": {
            "market_state": market_track,
            "strategy_performance": strategy_performance_track,
            "drawdown_recovery": drawdown_track,
            "material_events": material_events_track,
            "evidence_coverage": coverage_track,
        },
        "episode_windows": {
            "status": "NOT_ESTABLISHED",
            "windows": [],
            "reason": "No canonical, approved stress/state episode boundary contract is linked to this exact claim version. PTL does not create fixed pre/during/post windows or infer episodes from timestamps.",
        },
        "historical_findings": {
            "status": "NOT_ESTABLISHED_AS_MATERIAL_FINDINGS",
            "items": [],
            "reason": "The available temporal rows are typed source observations or analytical output change observations; they do not carry a canonical materiality assessment suitable for PTL to relabel as a finding.",
        },
        "register": {
            "items": page_items,
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total_filtered_records": total_filtered,
                "has_next": start_index + page_size < total_filtered,
                "source_history_truncated": (
                    temporal_history_truncated
                    or omitted_source_evidence_events > 0
                    or register_source_truncated
                    or len(market_rows) >= _MAX_MARKET_CONTEXT_SNAPSHOTS
                    or len(market_observations) > _MAX_MARKET_OBSERVATIONS
                ),
                "omitted_source_evidence_events": omitted_source_evidence_events,
                "register_projection_limit": _MAX_REGISTER_RECORDS,
            },
            "filters": {
                "record_type": normalized_record_type,
                "search": normalized_search,
                "start_date": start_date.isoformat() if start_date else None,
                "end_date": end_date.isoformat() if end_date else None,
            },
        },
        "source_authority": {
            "claim_identity_and_scope": "CLAIM_OPERATIONS_UCS",
            "market_state_and_observations": "MARKET_ENVIRONMENT_EXACT_CLAIM_CONTEXT_SNAPSHOTS",
            "capital_base_and_drawdown_series": "DAS_CANONICAL_OUTPUTS",
            "analytical_change_observations": "TEMPORAL_TRUST_LEDGER",
            "evidence_period_and_source_observations": "UCS_OBSERVED_SCOPE_AND_EVIDENCE_REGISTRY",
            "claim_verification": "TVS_REMAINS_CANONICAL_AND_IS_NOT_RECALCULATED_HERE",
        },
        "interpretation_guardrails": {
            "causal_attribution": "NOT_ESTABLISHED",
            "ptl_calculated_metrics": False,
            "ptl_created_market_state": False,
            "ptl_reclassified_claim_verification": False,
            "twr_mwr_interchangeable": False,
            "equity_balance_is_return": False,
            "materiality_created_by_ptl": False,
        },
        "disclosure": {
            "status": "INTERNAL_WORKSPACE_PREVIEW_ONLY",
            "approval_status": "NOT_ESTABLISHED",
            "audience_class": "INTERNAL_WORKSPACE",
            "external_access_enabled": False,
            "publication_snapshot_created": False,
            "recipient_grant_created": False,
            "authority": "PTL_PUBLICATION_GOVERNANCE_PENDING",
        },
        "notices": [
            "This view is reconstructed from the exact locked/public UCS claim version. It is not a separate calculation or verification authority.",
            "Market-state, event chronology, performance series, drawdown and evidence coverage are independent dimensions aligned to a shared date filter.",
            "Chronology, timing and co-movement do not establish causation, investment skill, resilience, misconduct or claim truth.",
            "Raw equity/balance observations are not returns. TWR, MWR, NAV/equity and capital balance are not interchangeable.",
            "No public PTL publication, audience approval, recipient grant or external access is created by this preview.",
        ],
    }
    print(
        "[PTL PERF]",
        {
            "stage": "historical.total",
            "elapsed_ms": round((perf_counter() - projection_started) * 1000, 3),
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "market_context_rows": len(market_rows),
            "temporal_event_count": len(temporal_records),
        },
        flush=True,
    )
    return result

# PTL_HISTORICAL_SNAPSHOT_NULL_IDENTITY_GUARD_FIX_1_0_0: absent projected identity values map to an invalid sentinel and follow the existing SourceUnavailable path.
