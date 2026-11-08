from __future__ import annotations
from collections import Counter
from typing import Any, Mapping, Sequence
from urllib.parse import quote

from ..analytics_v2.measurement_contracts import measurement_metadata_for, normalize_measurement_metadata
TVS_COMPONENTS = (
    "evidence",
    "integrity",
    "governance",
    "transparency",
    "stability",
    "network",
    "review",
    "dispute",
)
ANALYTICAL_PILLARS = (
    "IDENTITY",
    "INFRASTRUCTURE",
    "FINANCIAL",
    "TRADING",
    "RISK",
    "GOVERNANCE",
    "DUE_DILIGENCE",
    "TRANSPARENCY",
    "INTEGRITY",
    "COMPLIANCE",
    "REPUTATION",
)

def _record(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}

def _sequence(value: Any) -> tuple[Any, ...]:
    if isinstance(value, (list, tuple)):
        return tuple(value)
    return ()

def _text_items(value: Any) -> tuple[str, ...]:
    """Normalize messages without splitting strings or nested character arrays."""
    def leaves(item: Any) -> list[str]:
        if item is None:
            return []
        if isinstance(item, str):
            return [item]
        if isinstance(item, Mapping):
            candidate = item.get("message") or item.get("description") or item.get("reason") or item.get("label")
            return leaves(candidate)
        if isinstance(item, (list, tuple, set, frozenset)):
            result: list[str] = []
            for child in item:
                result.extend(leaves(child))
            return result
        return [str(item)]

    values = leaves(value)
    if not values:
        return ()
    if len(values) >= 8 and all(len(item) == 1 for item in values):
        joined = "".join(values).strip()
        return (joined,) if joined else ()
    return tuple(item.strip() for item in values if item.strip())

_UNKNOWN_MEASUREMENT_TEXT = frozenset({
    "", "unknown", "not established", "unit not established", "unknown unit",
    "n/a", "na", "none", "null", "undefined", "not supplied",
})

_MEASUREMENT_TEXT_FIELDS = frozenset({
    "unit", "display_unit", "unit_label", "unit_symbol", "measure_unit",
    "quantity_kind", "measurement_dimension", "denomination", "currency_code",
    "currency", "display_format", "value_format", "number_format",
})

def _usable_measurement_value(field: str, value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        normalized = " ".join(value.strip().lower().replace("_", " ").split())
        if not normalized:
            return False
        if field in _MEASUREMENT_TEXT_FIELDS and normalized in _UNKNOWN_MEASUREMENT_TEXT:
            return False
    return True

def _unit_fields(
    metadata: Mapping[str, Any],
    context: Mapping[str, Any] | None = None,
    *,
    owner: str | None = None,
    key: str | None = None,
) -> dict[str, Any]:
    """Return the shared canonical measurement contract for a TI observation.

    TI is a consumer of TPS/DAS measurement metadata. Reuse the authoritative
    DAS contract normalizer here so legacy aliases (for example ``currency``)
    are exposed consistently as ``currency_code`` and nested descriptors never
    leak into the public history response as arbitrary objects.
    """
    metadata_record = _record(metadata)
    context_record = _record(context)
    return normalize_measurement_metadata(
        owner or metadata_record.get("owner") or context_record.get("owner"),
        key or metadata_record.get("key") or metadata_record.get("name"),
        supplied=metadata_record,
        context=context_record,
    )

def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text or default

def _metric_owner(item: Mapping[str, Any], context: Mapping[str, Any], default: str) -> str:
    owner = _text(item.get("owner") or item.get("source") or context.get("owner") or context.get("source"))
    if owner.upper() in {"TPS", "PERFORMANCE", "TRADING_PERFORMANCE"}:
        return "TPS"
    if owner.upper() in {"DAS", "DOMAIN_ANALYTICS", "ANALYTICS"}:
        return "DAS"
    if owner.upper() == "TVS":
        return "TVS"
    return default

def _metric_value_profile(value: Any) -> dict[str, Any]:
    """Describe metric value shape without calculating or changing the metric."""
    if isinstance(value, (list, tuple)):
        values = list(value)
        if not values:
            return {"value_kind": "EMPTY_SERIES", "temporal_eligibility": "NOT_ESTABLISHED", "point_count": 0}
        if all(isinstance(item, Mapping) for item in values):
            timestamp_keys = ("timestamp", "observed_at", "effective_at", "time", "date", "period_end", "period_start")
            timestamped = [any(item.get(key) not in (None, "") for key in timestamp_keys) for item in values]
            if all(timestamped):
                return {"value_kind": "TIMESTAMPED_SERIES", "temporal_eligibility": "ELIGIBLE_IF_COMPARABLE", "point_count": len(values)}
            if any(timestamped):
                return {"value_kind": "PARTIALLY_TIMESTAMPED_SERIES", "temporal_eligibility": "NOT_ELIGIBLE_INCOMPLETE_TIMESTAMPS", "point_count": len(values)}
            return {"value_kind": "STRUCTURED_SERIES", "temporal_eligibility": "NO_POINT_TIMESTAMPS", "point_count": len(values)}
        if all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in values):
            return {"value_kind": "NUMERIC_SERIES", "temporal_eligibility": "NO_POINT_TIMESTAMPS", "point_count": len(values)}
        return {"value_kind": "STRUCTURED_SERIES", "temporal_eligibility": "NOT_ESTABLISHED", "point_count": len(values)}
    if isinstance(value, Mapping):
        # A lone timestamp/value object is a point; other mappings are structured outputs.
        has_timestamp = any(value.get(key) not in (None, "") for key in ("timestamp", "observed_at", "effective_at", "time", "date"))
        if has_timestamp and "value" in value:
            return {"value_kind": "TIMESTAMPED_POINT", "temporal_eligibility": "ELIGIBLE_IF_COMPARABLE", "point_count": 1}
        return {"value_kind": "STRUCTURED_OUTPUT", "temporal_eligibility": "NOT_ESTABLISHED", "point_count": None}
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return {"value_kind": "SCALAR", "temporal_eligibility": "CLAIM_VERSION_HISTORY_IF_COMPARABLE", "point_count": None}
    if isinstance(value, bool):
        return {"value_kind": "BOOLEAN_STATE", "temporal_eligibility": "STATE_HISTORY_IF_COMPARABLE", "point_count": None}
    if value is None:
        return {"value_kind": "UNKNOWN", "temporal_eligibility": "NOT_ESTABLISHED", "point_count": None}
    return {"value_kind": "CATEGORICAL", "temporal_eligibility": "STATE_HISTORY_IF_COMPARABLE", "point_count": None}

def _matching_key(mapping: Mapping[str, Any], key: str) -> str | None:
    normalized = str(key).strip().lower()
    for candidate in mapping:
        if str(candidate).strip().lower() == normalized:
            return str(candidate)
    return None

def _observation(
    *,
    key: str,
    value: Any,
    state: Any,
    owner: str,
    label: Any = None,
    unit: Any = None,
    display_unit: Any = None,
    metadata: Mapping[str, Any] | None = None,
    metric_context: Mapping[str, Any] | None = None,
    generated_at: Any = None,
) -> dict[str, Any]:
    metadata = _record(metadata)
    metric_context = _record(metric_context)
    period_start = metric_context.get("period_start") or metadata.get("period_start")
    period_end = metric_context.get("period_end") or metadata.get("period_end")
    observed_at = (metric_context.get("observed_at") or metadata.get("observed_at")
                   or metric_context.get("timestamp") or metadata.get("timestamp"))
    if observed_at not in (None, ""):
        timestamp_basis = "SOURCE_OBSERVED_AT" if (metric_context.get("observed_at") or metadata.get("observed_at")) else "EXPLICIT_METRIC_TIMESTAMP"
        observation_timestamp = observed_at
    elif period_end not in (None, ""):
        timestamp_basis, observation_timestamp = "SOURCE_PERIOD_END", period_end
    elif period_start not in (None, ""):
        timestamp_basis, observation_timestamp = "SOURCE_PERIOD_START", period_start
    else:
        timestamp_basis, observation_timestamp = "NOT_SUPPLIED", None
    methodology = (
        metadata.get("methodology")
        or metric_context.get("methodology")
        or metric_context.get("calculation_basis")
        or metadata.get("calculation_basis")
    )
    unit_contract = measurement_metadata_for(owner, key)
    return {
        "key": str(key),
        "label": _text(label, str(key).replace("_", " ")),
        "owner": owner,
        "state": _text(state, "UNKNOWN").upper(),
        "value": value,
        **_metric_value_profile(value),
        "unit": unit if unit is not None else metadata.get("unit") or metric_context.get("unit"),
        "display_unit": display_unit if display_unit is not None else metadata.get("display_unit") or metric_context.get("display_unit"),
        **_unit_fields(metadata, metric_context, owner=owner, key=key),
        "precision": metadata.get("precision") if metadata.get("precision") is not None else metric_context.get("precision") if metric_context.get("precision") is not None else unit_contract.get("precision"),
        "decimal_places": metadata.get("decimal_places") if metadata.get("decimal_places") is not None else metric_context.get("decimal_places") if metric_context.get("decimal_places") is not None else unit_contract.get("decimal_places"),
        "display_format": metadata.get("display_format") or metric_context.get("display_format") or unit_contract.get("display_format"),
        "value_format": metadata.get("value_format") or metric_context.get("value_format") or unit_contract.get("value_format"),
        "number_format": metadata.get("number_format") or metric_context.get("number_format") or unit_contract.get("number_format"),
        "period_start": period_start,
        "period_end": period_end,
        "timestamp": observation_timestamp,
        "timestamp_basis": timestamp_basis,
        "methodology": methodology,
        "source_evidence": _text_items(metadata.get("source_evidence") or metric_context.get("source_evidence")),
        "required_inputs": _text_items(metadata.get("required_inputs") or metric_context.get("required_inputs")),
        "domain": metadata.get("domain") or metric_context.get("domain"),
        "claim_id": metadata.get("claim_id"),
        "version_number": metadata.get("version_number"),
        "root_claim_id": metadata.get("root_claim_id"),
        "series_id": metadata.get("series_id"),
        "claim_type": metadata.get("claim_type"),
        "limitations": _text_items(metadata.get("limitations") or metric_context.get("limitations")),
        "generated_at": generated_at,
    }

def source_metric_history_key(item: Mapping[str, Any]) -> str:
    """Stable owner-qualified identity for one IEC source-reported metric.

    Names alone are deliberately insufficient: provider, schema, definition,
    quantity dimension and period semantics remain part of the identity.
    """
    identity_fields = (
        ("source_system", item.get("source_system_id") or "UNKNOWN"),
        ("schema", item.get("source_schema_version") or "UNKNOWN"),
        ("definition", item.get("metric_definition_id") or "NATIVE_DEFINITION"),
        ("metric", item.get("source_metric_key") or item.get("native_key") or "UNKNOWN"),
        ("dimension", item.get("quantity_dimension") or "UNKNOWN"),
        ("period", item.get("period_semantics") or "UNKNOWN"),
    )
    return "IEC::" + "::".join(
        f"{name}={quote(str(value).strip(), safe='')}"
        for name, value in identity_fields
    )


def _source_metric_timestamp_basis(item: Mapping[str, Any]) -> tuple[Any, str]:
    for key, basis in (
        ("reported_at", "SOURCE_REPORTED_AT"),
        ("period_end", "SOURCE_PERIOD_END"),
        ("period_start", "SOURCE_PERIOD_START"),
    ):
        value = item.get(key)
        if value is not None and str(value).strip():
            return value, basis
    return None, "NOT_SUPPLIED"


def _claim_record_timestamp(row: Mapping[str, Any]) -> tuple[Any, str]:
    """Return the latest claim lifecycle timestamp with its exact field basis.

    This is claim-record chronology, not source-observation time and must never
    be used as a substitute for the metric's source/period/report timestamp.
    """
    candidates = (
        (row.get("effective_at"), "CLAIM_EFFECTIVE_AT"),
        (row.get("created_at"), "CLAIM_CREATED_AT"),
        (row.get("updated_at"), "CLAIM_UPDATED_AT"),
        (row.get("verified_at"), "CLAIM_VERIFIED_AT"),
        (row.get("published_at"), "CLAIM_PUBLISHED_AT"),
        (row.get("locked_at"), "CLAIM_LOCKED_AT"),
    )
    parsed: list[tuple[float, Any, str]] = []
    for value, basis in candidates:
        if value in (None, ""):
            continue
        try:
            from datetime import datetime, timezone
            date_value = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if date_value.tzinfo is None:
                date_value = date_value.replace(tzinfo=timezone.utc)
            parsed.append((date_value.timestamp(), value, basis))
        except (TypeError, ValueError, OverflowError):
            continue
    if not parsed:
        return None, "NOT_SUPPLIED"
    _, value, basis = max(parsed, key=lambda item: item[0])
    return value, basis


def build_analytical_profile(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    """Build a compact, provenance-preserving analytical profile from ClaimOps state.

    No metric is calculated here. TPS/DAS values and TVS component assessments are

    only normalized into a TI-readable analytical contract.

    """
    raw = _record(raw)
    analytics = _record(raw.get("analytics"))
    verification = _record(raw.get("verification"))
    contexts = _record(analytics.get("metric_contexts"))
    output_metadata = _record(analytics.get("domain_output_metadata"))
    output_states = _record(analytics.get("domain_output_states"))
    observations: list[dict[str, Any]] = []
    for item in _sequence(analytics.get("metrics")):
        if not isinstance(item, Mapping):
            continue
        key = _text(item.get("name") or item.get("key") or item.get("metric"))
        if not key:
            continue
        context = _record(contexts.get(key))
        claim_type = _text(analytics.get("claim_type") or raw.get("claim_type")).upper()
        default_owner = "TPS" if claim_type == "TRADING" else "DAS"
        owner = _metric_owner(item, context, default_owner)
        observations.append(
            _observation(
                key=key,
                value=item.get("value"),
                state=item.get("state") or "COMPUTED",
                owner=owner,
                label=item.get("label") or item.get("title"),
                unit=item.get("unit"),
                display_unit=item.get("display_unit"),
                metric_context=context,
                metadata={
                    **dict(item),
                    "claim_id": raw.get("claim_id"),
                    "version_number": raw.get("version_number"),
                    "root_claim_id": raw.get("root_claim_id"),
                    "series_id": raw.get("series_id"),
                    "claim_type": analytics.get("claim_type") or raw.get("claim_type"),
                },
                generated_at=analytics.get("generated_at"),
            )
        )
    for key, value in _record(analytics.get("domain_outputs")).items():
        metadata = _record(output_metadata.get(key))
        observations.append(
            _observation(
                key=str(key),
                value=value,
                state=output_states.get(key) or "UNKNOWN",
                owner="DAS",
                label=metadata.get("label") or metadata.get("title"),
                unit=metadata.get("unit"),
                display_unit=metadata.get("display_unit"),
                metadata={
                    **metadata,
                    "claim_id": raw.get("claim_id"),
                    "version_number": raw.get("version_number"),
                    "root_claim_id": raw.get("root_claim_id"),
                    "series_id": raw.get("series_id"),
                    "claim_type": analytics.get("claim_type") or raw.get("claim_type"),
                },
                generated_at=analytics.get("generated_at"),
            )
        )
    # Preserve bounded TPS performance transport supplied by Claim Operations.
    # Current ClaimOps V22+ places the bounded TPS object under analytics.performance;
    # accept raw.performance as a compatibility path without creating another source.
    performance = _record(analytics.get("performance") or raw.get("performance"))
    derived_outputs = _record(performance.get("derived_outputs"))
    derived_states = _record(performance.get("derived_output_states"))
    derived_metadata = _record(performance.get("derived_output_metadata"))
    # Promote compact TPS scalar performance fields as governed observations
    # when they are not already present in the canonical analytics metrics map.
    for key in (
        "trade_count", "net_profit", "gross_profit", "gross_loss", "profit_factor",
        "expectancy", "average_win", "average_loss", "payoff_ratio", "winning_trades",
        "losing_trades", "win_rate", "loss_rate", "max_drawdown", "recovery_factor",
        "volatility", "sharpe", "sortino",
    ):
        if key in performance and performance.get(key) is not None:
            derived_outputs.setdefault(key, performance.get(key))
            derived_states.setdefault(key, "COMPUTED" if performance.get("available") else "UNAVAILABLE")
            derived_metadata.setdefault(key, {"source": "TPS"})
    existing_keys = {str(item.get("key")) for item in observations}
    for key, value in derived_outputs.items():
        # Do not carry large time-series or nested objects into this compact read model.
        # Series are represented by the \`series\` catalog below.
        if isinstance(value, (list, tuple, dict, set, frozenset)):
            continue
        if str(key) in existing_keys:
            continue
        metadata = _record(derived_metadata.get(key))
        observations.append(
            _observation(
                key=str(key),
                value=value,
                state=derived_states.get(key) or ("COMPUTED" if performance.get("available") else "UNAVAILABLE"),
                owner="TPS",
                label=metadata.get("label"),
                unit=metadata.get("unit"),
                display_unit=metadata.get("display_unit"),
                metadata={
                    **metadata,
                    "claim_id": raw.get("claim_id"),
                    "version_number": raw.get("version_number"),
                    "root_claim_id": raw.get("root_claim_id"),
                    "series_id": raw.get("series_id"),
                    "claim_type": analytics.get("claim_type") or raw.get("claim_type"),
                },
                generated_at=performance.get("generated_at") or analytics.get("generated_at"),
            )
        )
    # De-duplicate by canonical owner + key + period.
    deduped: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for item in observations:
        period_key = (
            _text(item.get("period_start"), ""),
            _text(item.get("period_end"), ""),
        )
        deduped[(item["owner"], item["key"], *period_key)] = item
    observations = list(deduped.values())
    observations.sort(key=lambda item: (str(item.get("owner")), str(item.get("key"))))
    state_counts = Counter(str(item.get("state") or "UNKNOWN").upper() for item in observations)
    owner_counts = Counter(str(item.get("owner") or "UNKNOWN").upper() for item in observations)

    # IEC reports are a separate source-reported channel. They are intentionally
    # excluded from specialist observation/owner counts and computed coverage.
    source_inventory = _record(analytics.get("source_metric_inventory"))
    source_reported_metrics: list[dict[str, Any]] = []
    for source_item in _sequence(source_inventory.get("items")):
        if not isinstance(source_item, Mapping):
            continue
        item = dict(source_item)
        value_disclosed = item.get("value_disclosed") is True
        scope_eligible = item.get("scope_eligible") is True
        if not (value_disclosed and scope_eligible):
            item.pop("source_reported_value", None)
            source_value = None
        else:
            source_value = item.get("source_reported_value")
        timestamp_value, timestamp_basis = _source_metric_timestamp_basis(item)
        identity = source_metric_history_key(item)
        item.update({
            "key": identity,
            "history_key": identity,
            "owner": "IEC",
            "state": item.get("claim_disposition") or "SOURCE_REPORTED",
            "value": source_value,
            "unit": item.get("source_reported_unit"),
            "display_unit": item.get("source_reported_unit"),
            "currency_code": item.get("source_reported_currency"),
            "methodology": item.get("methodology_name") or item.get("methodology_version"),
            "timestamp": timestamp_value,
            "timestamp_basis": timestamp_basis,
            "source_reported_not_independently_verified": True,
            "source_owner": "IEC_CLAIM_OPERATIONS",
        })
        source_reported_metrics.append(item)

    source_summary = _record(source_inventory.get("summary"))
    source_reported_metric_summary = {
        "status": source_inventory.get("status") or ("AVAILABLE" if source_inventory.get("contract_version") else "NOT_YET_MATERIALIZED"),
        "record_count": len(source_reported_metrics),
        "scope_eligible_count": sum(1 for item in source_reported_metrics if item.get("scope_eligible") is True),
        "disclosed_count": sum(1 for item in source_reported_metrics if item.get("value_disclosed") is True and item.get("scope_eligible") is True),
        "eligible_for_claim_count": sum(1 for item in source_reported_metrics if item.get("eligible_for_claim") is True),
        "source_inventory_summary": dict(source_summary),
        "owner": "IEC_CLAIM_OPERATIONS",
        "counting_basis": "CLAIM_VERSION_SOURCE_METRIC_INVENTORY_RECORDS; EXCLUDED_FROM_TPS_DAS_OBSERVATION_COUNTS",
    }

    verification_components: list[dict[str, Any]] = []
    component_states = _record(verification.get("component_states"))
    component_details = _record(verification.get("component_details"))
    legacy_component_fields = {
        "evidence": ("evidence_score", "evidence_maximum"),
        "integrity": ("integrity_score", "integrity_maximum"),
        "governance": ("governance_score", "governance_maximum"),
        "transparency": ("transparency_score", "transparency_maximum"),
        "stability": ("stability_score", "stability_maximum"),
        "network": ("network_score", "network_maximum"),
        "review": ("review_score", "review_maximum"),
        "dispute": ("dispute_score", "dispute_maximum"),
    }
    # TVS publishes canonical component keys in uppercase:
    # EVIDENCE_AUTHENTICITY, INTEGRITY, GOVERNANCE, TRANSPARENCY,
    # STABILITY, VERIFICATION_NETWORK, INDEPENDENT_REVIEW, DISPUTE_RESOLUTION.
    # The compact TI contract uses a shorter display key but must read both
    # canonical uppercase keys and legacy lowercase aliases.
    canonical_component_keys = {
        "evidence": "EVIDENCE_AUTHENTICITY",
        "integrity": "INTEGRITY",
        "governance": "GOVERNANCE",
        "transparency": "TRANSPARENCY",
        "stability": "STABILITY",
        "network": "VERIFICATION_NETWORK",
        "review": "INDEPENDENT_REVIEW",
        "dispute": "DISPUTE_RESOLUTION",
    }
    legacy_score_fields = {
        "evidence": ("evidence_score", "evidence_maximum"),
        "integrity": ("integrity_score", "integrity_maximum"),
        "governance": ("governance_score", "governance_maximum"),
        "transparency": ("transparency_score", "transparency_maximum"),
        "stability": ("stability_score", "stability_maximum"),
        "network": ("network_score", "network_maximum"),
        "review": ("review_score", "review_maximum"),
        "dispute": ("dispute_score", "dispute_maximum"),
    }
    for component in TVS_COMPONENTS:
        canonical_key = canonical_component_keys[component]
        detail = (
            _record(component_details.get(canonical_key))
            or _record(component_details.get(component))
        )
        state = (
            component_states.get(canonical_key)
            or component_states.get(component)
            or detail.get("assessment_state")
        )
        legacy_score_key, legacy_max_key = legacy_score_fields[component]
        earned = (
            detail.get("canonical_earned_points")
            if detail.get("canonical_earned_points") is not None
            else detail.get("earned_points")
        )
        maximum = (
            detail.get("canonical_maximum")
            if detail.get("canonical_maximum") is not None
            else detail.get("maximum_points")
        )
        if earned is None:
            earned = verification.get(legacy_score_key)
        if maximum is None:
            maximum = verification.get(legacy_max_key)
        # A canonical TVS component is an observed verification component
        # when either the canonical state or component detail exists. It may be
        # NOT_ASSESSED/INCOMPLETE; that state is still meaningful and must not
        # disappear from TI.
        materialized = (
            canonical_key in component_states
            or canonical_key in component_details
            or component in component_states
            or component in component_details
            or earned is not None
            or maximum is not None
        )
        if not materialized:
            continue
        verification_components.append(
            {
                "component": canonical_key,
                "display_name": {
                    "EVIDENCE_AUTHENTICITY": "Evidence Authenticity",
                    "INTEGRITY": "Integrity",
                    "GOVERNANCE": "Governance",
                    "TRANSPARENCY": "Transparency",
                    "STABILITY": "Stability",
                    "VERIFICATION_NETWORK": "Verification Network",
                    "INDEPENDENT_REVIEW": "Independent Review",
                    "DISPUTE_RESOLUTION": "Dispute Resolution",
                }[canonical_key],
                "earned_points": earned,
                "maximum_points": maximum,
                "assessment_state": state or "NOT_ASSESSED",
                "reason": detail.get("reason"),
                "owner": "TVS",
                "basis": "TVS_VERIFICATION_CONTEXT",
                "verified_at": verification.get("verified_at") or verification.get("generated_at"),
            }
        )
    # Keep a compact catalogue for non-scalar outputs. Values themselves remain
    # in the canonical Claim Operations payload and are fetched only on demand.
    series_catalog_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    def register_catalogue_output(
        *, key: str, value: Any, owner: str, metadata: Mapping[str, Any] | None = None,
        state: Any = None,
    ) -> None:
        description = _metric_value_profile(value)
        metadata_record = _record(metadata)
        owner_key = str(owner or "UNKNOWN").upper()
        normalized_key = str(key)
        series_catalog_by_key[(owner_key, normalized_key.lower())] = {
            "key": normalized_key,
            "label": metadata_record.get("label") or metadata_record.get("title") or normalized_key.replace("_", " "),
            "owner": owner_key,
            "state": _text(state or metadata_record.get("state"), "UNKNOWN").upper(),
            "unit": metadata_record.get("unit"),
            "display_unit": metadata_record.get("display_unit"),
            **_unit_fields(metadata_record, owner=owner_key, key=normalized_key),
            "precision": metadata_record.get("precision") if metadata_record.get("precision") is not None else _unit_fields(metadata_record, owner=owner_key, key=normalized_key).get("precision"),
            "decimal_places": metadata_record.get("decimal_places") if metadata_record.get("decimal_places") is not None else _unit_fields(metadata_record, owner=owner_key, key=normalized_key).get("decimal_places"),
            "display_format": metadata_record.get("display_format") or _unit_fields(metadata_record, owner=owner_key, key=normalized_key).get("display_format"),
            "value_format": metadata_record.get("value_format") or _unit_fields(metadata_record, owner=owner_key, key=normalized_key).get("value_format"),
            "number_format": metadata_record.get("number_format") or _unit_fields(metadata_record, owner=owner_key, key=normalized_key).get("number_format"),
            "methodology": metadata_record.get("methodology") or metadata_record.get("calculation_basis"),
            "source": metadata_record.get("source") or owner_key,
            "required_inputs": _text_items(metadata_record.get("required_inputs")),
            "source_evidence": _text_items(metadata_record.get("source_evidence")),
            "limitations": _text_items(metadata_record.get("limitations")),
            **description,
        }
    for key in ("equity_curve", "periodic_returns", "equity_return_series", "timeline", "trust_state_timeline"):
        if key in analytics and isinstance(analytics.get(key), (list, tuple, Mapping)):
            owner = "TPS" if key in {"equity_curve", "periodic_returns", "equity_return_series"} else "DAS"
            register_catalogue_output(key=key, value=analytics.get(key), owner=owner)
    # DAS domain outputs include timestamped series as well as structured outputs.
    for key, value in _record(analytics.get("domain_outputs")).items():
        if isinstance(value, (list, tuple, Mapping)):
            register_catalogue_output(
                key=str(key), value=value, owner="DAS",
                metadata=_record(output_metadata.get(key)), state=output_states.get(key),
            )
    # TPS series/structured outputs are described here without copying their
    # values into the compact analytical profile.
    for key, value in derived_outputs.items():
        if isinstance(value, (list, tuple, Mapping)):
            register_catalogue_output(
                key=str(key), value=value, owner="TPS",
                metadata=_record(derived_metadata.get(key)), state=derived_states.get(key),
            )
    series_catalog = tuple(sorted(series_catalog_by_key.values(), key=lambda item: (str(item.get("owner")), str(item.get("key")))))
    computed = state_counts.get("COMPUTED", 0)
    total = len(observations)
    return {
        "version": analytics.get("analytics_version") or analytics.get("claim_profile_version"),
        "claim_type": analytics.get("claim_type") or raw.get("claim_type"),
        "owners": dict(sorted(owner_counts.items())),
        "states": dict(sorted(state_counts.items())),
        "observation_count": total,
        "computed_observation_count": computed,
        "analytical_coverage_ratio": analytics.get("analytical_coverage_ratio"),
        # Claim Operations defines domain_output_count as the declared output
        # denominator and domain_computed_count as the computed numerator.
        # Carry those source-owned values without deriving them from observed
        # metric cards or IEC inventory records.
        "domain_computed_count": analytics.get("domain_computed_count"),
        "domain_output_count": analytics.get("domain_output_count"),
        "analytical_coverage_basis": (
            "CLAIM_OPERATIONS_DOMAIN_COMPUTED_OVER_DECLARED_OUTPUTS"
            if analytics.get("domain_computed_count") is not None
            and analytics.get("domain_output_count") is not None
            else "NOT_SUPPLIED"
        ),
        "applicable_output_count": analytics.get("applicable_output_count"),
        "applicable_output_coverage_ratio": analytics.get("applicable_output_coverage_ratio"),
        "domains_executed": tuple(analytics.get("domains_executed") or ()),
        "registry_snapshot_id": analytics.get("registry_snapshot_id"),
        "generated_at": analytics.get("generated_at") or performance.get("generated_at") or raw.get("snapshot_generated_at"),
        "observations": tuple(observations),
        "series": tuple(series_catalog),
        "source_reported_metrics": tuple(source_reported_metrics),
        "source_reported_metric_summary": source_reported_metric_summary,
        "methodology_version": analytics.get("methodology_version") or analytics.get("analytics_version") or analytics.get("claim_profile_version"),
        "source_basis": analytics.get("source_basis") or analytics.get("basis"),
        "source_owner": "TPS_DAS_SPECIALIST_ANALYTICS",
        "verification": {
            "available": bool(verification.get("available")),
            "score": verification.get("verification_score"),
            "maximum": verification.get("verification_maximum"),
            "assessed_score": verification.get("assessed_verification_score"),
            "assessed_maximum": verification.get("assessed_verification_maximum"),
            "band": verification.get("verification_band"),
            "state": verification.get("verification_state"),
            "score_basis": verification.get("score_basis"),
            "certificate_id": verification.get("certificate_id"),
            "components": tuple(verification_components),
        },
        "source": "CANONICAL_UCS_CLAIM_OPERATIONS_ANALYTICS_VERIFICATION",
        "limitations": tuple(dict.fromkeys((*_text_items(analytics.get("limitations")), *_text_items(verification.get("limitations"))))),
    }

def build_workspace_analytical_monitoring_timeline(
    pillar_profiles: Mapping[str, Any] | None,
    *,
    monitoring: Mapping[str, Any] | None = None,
    limit_per_pillar: int = 180,
) -> dict[str, Any]:
    """Project canonical analytical observations into an eleven-pillar timeline.

    Visualization projection only: no analytics, averaging, ranking or interpolation.

    Every point remains tied to an originating claim/version and specialist owner.

    """
    profiles = pillar_profiles if isinstance(pillar_profiles, Mapping) else {}
    monitor = monitoring if isinstance(monitoring, Mapping) else {}
    pillar_rows: list[dict[str, Any]] = []
    source_metric_pillar_rows: list[dict[str, Any]] = []
    total_points = 0
    source_metric_total = 0
    for pillar, profile_value in profiles.items():
        if not isinstance(profile_value, Mapping):
            continue
        rows = profile_value.get("claims")
        rows = rows if isinstance(rows, (list, tuple)) else ()
        points: list[dict[str, Any]] = []
        source_metric_points: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            analytics = _record(row.get("analytics"))
            profile = _record(analytics.get("analytical_profile"))
            source_inventory = _record(analytics.get("source_metric_inventory"))
            raw_source_items = source_inventory.get("items") if isinstance(source_inventory.get("items"), (list, tuple)) else ()
            for source_item in raw_source_items:
                if not isinstance(source_item, Mapping):
                    continue
                if source_item.get("diagnostic_visualization_graphable") is not True and source_item.get("eligible_for_claim") is not True:
                    continue
                timestamp = source_item.get("reported_at") or source_item.get("period_end") or source_item.get("generated_at")
                if timestamp is None or not str(timestamp).strip():
                    continue
                source_metric_points.append({
                    "timestamp": timestamp,
                    "pillar": str(pillar).upper(),
                    "claim_id": row.get("claim_id"),
                    "version_number": row.get("version_number"),
                    "series_id": row.get("series_id"),
                    "claim_type": row.get("claim_type"),
                    "evidence_id": source_item.get("evidence_id"),
                    "metric_key": source_item.get("source_metric_key") or source_item.get("native_key"),
                    "label": source_item.get("label") or source_item.get("native_key"),
                    "value": source_item.get("source_reported_value") if source_item.get("value_disclosed") is True else None,
                    "value_disclosed": source_item.get("value_disclosed") is True,
                    "unit": source_item.get("source_reported_unit"),
                    "currency": source_item.get("source_reported_currency"),
                    "owner": "IEC",
                    "source_system_id": source_item.get("source_system_id"),
                    "mapping_status": source_item.get("mapping_status"),
                    "scope_status": source_item.get("scope_status"),
                    "claim_disposition": source_item.get("claim_disposition"),
                    "source_reported_not_independently_verified": True,
                })
            observations = profile.get("observations")
            observations = observations if isinstance(observations, (list, tuple)) else ()
            # TVS verification components are canonical observations too. Keep
            # them in the same timeline so the institutional view can distinguish
            # analytical ownership (TPS/DAS) from verification activity (TVS).
            verification = profile.get("verification")
            verification = verification if isinstance(verification, Mapping) else {}
            verification_components = verification.get("components")
            verification_components = (
                verification_components
                if isinstance(verification_components, (list, tuple))
                else ()
            )
            timeline_observations = list(observations)
            for component in verification_components:
                if not isinstance(component, Mapping):
                    continue
                timeline_observations.append(
                    {
                        "key": component.get("component"),
                        "label": component.get("display_name") or component.get("component"),
                        "owner": "TVS",
                        "state": component.get("assessment_state") or "NOT_ASSESSED",
                        "period_start": None,
                        "period_end": component.get("verified_at") or profile.get("generated_at"),
                        "generated_at": component.get("verified_at") or profile.get("generated_at"),
                        "claim_id": row.get("claim_id"),
                        "version_number": row.get("version_number"),
                        "series_id": row.get("series_id"),
                        "claim_type": row.get("claim_type"),
                    }
                )
            for observation in timeline_observations:
                if not isinstance(observation, Mapping):
                    continue
                timestamp = (
                    observation.get("period_end")
                    or observation.get("period_start")
                    or observation.get("generated_at")
                    or row.get("snapshot_generated_at")
                )
                if timestamp is None or not str(timestamp).strip():
                    continue
                row_temporal = _record(row.get("temporal"))
                points.append({
                    "timestamp": timestamp,
                    "pillar": str(pillar).upper(),
                    "claim_id": row.get("claim_id"),
                    "version_number": row.get("version_number"),
                    "series_id": row.get("series_id"),
                    "claim_type": row.get("claim_type"),
                    "root_claim_id": row.get("root_claim_id"),
                    "key": observation.get("key"),
                    "label": observation.get("label") or observation.get("key"),
                    "owner": str(observation.get("owner") or "UNKNOWN").upper(),
                    "state": str(observation.get("state") or "UNKNOWN").upper(),
                    "value": observation.get("value"),
                    "unit": observation.get("display_unit") or observation.get("unit"),
                    "methodology": observation.get("methodology"),
                    "limitations": tuple(observation.get("limitations") or ()),
                    "generated_at": observation.get("generated_at") or row.get("snapshot_generated_at"),
                    "period_start": observation.get("period_start"),
                    "period_end": observation.get("period_end"),
                    "source_system": observation.get("source_system") or "CLAIM_OPERATIONS",
                    "source": row.get("source") or "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
                    # Change/materiality/revalidation are observation-level only.
                    # Claim-level temporal posture must not be copied onto every metric,
                    # otherwise an entire event bucket is falsely counted as changed.
                    "change_status": observation.get("change_status"),
                    "prior_value": observation.get("prior_value"),
                    "previous_value": observation.get("previous_value"),
                    "materiality": observation.get("materiality"),
                    "event_type": observation.get("event_type"),
                    "revalidation_required": (
                        True if observation.get("revalidation_required") is True
                        else False if observation.get("revalidation_required") is False
                        else None
                    ),
                })
        points.sort(key=lambda item: (
            str(item.get("timestamp") or ""),
            int(item.get("version_number") or 0),
            int(item.get("claim_id") or 0),
            str(item.get("key") or ""),
        ))
        if len(points) > limit_per_pillar:
            points = points[-limit_per_pillar:]
        source_metric_points.sort(key=lambda item: (str(item.get("timestamp") or ""), str(item.get("evidence_id") or "")))
        if len(source_metric_points) > limit_per_pillar:
            source_metric_points = source_metric_points[-limit_per_pillar:]
        if source_metric_points:
            source_metric_pillar_rows.append({
                "pillar": str(pillar).upper(),
                "label": str(profile_value.get("pillar") or pillar).replace("_", " "),
                "observation_count": len(source_metric_points),
                "points": tuple(source_metric_points),
            })
            source_metric_total += len(source_metric_points)
        if points:
            pillar_rows.append({
                "pillar": str(pillar).upper(),
                "label": str(profile_value.get("pillar") or pillar).replace("_", " "),
                "observation_count": len(points),
                "points": tuple(points),
            })
            total_points += len(points)
    all_points = [point for pillar in pillar_rows for point in pillar.get("points", ())]
    timestamps = [str(point.get("timestamp")) for point in all_points if point.get("timestamp") is not None]
    start = min(timestamps) if timestamps else None
    end = max(timestamps) if timestamps else None
    owner_counts = Counter(str(point.get("owner") or "UNKNOWN").upper() for point in all_points)
    state_counts = Counter(str(point.get("state") or "UNKNOWN").upper() for point in all_points)
    change_metadata_count = sum(
        1 for point in all_points
        if point.get("change_status") not in (None, "")
        or point.get("prior_value") is not None
        or point.get("previous_value") is not None
    )
    explicit_change_states = {"CHANGED", "VALUE_CHANGED", "INCREASED", "DECREASED", "MOVED", "DIFFERENT", "MATERIAL_CHANGE"}
    change_count = sum(
        1 for point in all_points
        if str(point.get("change_status") or "").strip().upper().replace("-", "_").replace(" ", "_") in explicit_change_states
    )
    material_change_count = sum(1 for point in all_points if str(point.get("materiality") or "").upper() == "MATERIAL")
    revalidation_event_count = sum(1 for point in all_points if point.get("revalidation_required") is True)
    return {
        "graph_id": "institutional_analytical_monitoring_timeline",
        "graph_type": "ANALYTICAL_MONITORING_TIMELINE",
        "semantic": "CANONICAL_ANALYTICAL_OBSERVATIONS_OVER_TIME",
        "source_system": "TRUST_INTELLIGENCE",
        "owner": "TRUST_INTELLIGENCE",
        "contract_version": "TI-ELITE-V2-ANALYTICAL-MONITORING-1.0",
        "basis": "CANONICAL_UCS_CLAIM_OPERATIONS_ANALYTICS_VERIFICATION",
        "generated_at": monitor.get("latest_observed_at"),
        "window": {"start": start, "end": end},
        "pillar_count": len(pillar_rows),
        "observation_count": total_points,
        "change_count": change_count,
        "change_metadata_count": change_metadata_count,
        "unchanged_or_nonchange_observation_count": max(0, total_points - change_count),
        "material_change_count": material_change_count,
        "revalidation_event_count": revalidation_event_count,
        "owner_distribution": dict(sorted(owner_counts.items())),
        "state_distribution": dict(sorted(state_counts.items())),
        "pillars": tuple(pillar_rows),
        "iec_source_metric_timeline": {
            "owner": "IEC_CLAIM_OPERATIONS",
            "status": "AVAILABLE" if source_metric_total else "NOT_YET_MATERIALIZED",
            "observation_count": source_metric_total,
            "pillars": tuple(source_metric_pillar_rows),
            "counted_separately_from_specialist_observations": True,
            "source_reported_not_independently_verified": True,
        },
        # Keep the complete bounded inventory summary beside the visualization
        # lane. The lane is a timestamped subset; the summary also includes
        # eligible/unmapped/withheld inventory records that are not graphable.
        "iec_source_metrics": _build_iec_source_metric_summary(profiles),
        "limitations": (
            "Each timeline point represents an explicitly materialized analytical observation attached to a canonical claim/version.",
            "Trust Intelligence does not recalculate specialist metrics or infer missing analytical observations.",
            "Independent claim roots remain separate series; canonical continuity is never inferred from visual similarity.",
        ),
    }

def _canonical_lineage_relationship(value: Any) -> str:
    """Normalize canonical/legacy lineage relationship tokens safely."""
    raw = getattr(value, "value", value)
    token = _text(raw).strip().upper().replace("-", "_").replace(" ", "_")
    # VERSION_OF is present in legacy materialized histories and denotes a
    # revision member. Preserve it as a compatible alias for REVISION.
    if token in {"VERSION_OF", "VERSIONED", "REVISION_OF"}:
        return "REVISION"
    if token in {"ROOT_CLAIM", "INITIAL"}:
        return "ROOT"
    return token


def _build_iec_metric_history(
    *,
    rows: Sequence[Mapping[str, Any]],
    metric_key: str,
    limit: int,
) -> dict[str, Any]:
    """Return source-reported IEC observations without inventing timestamps.

    IEC history remains source-reported, scope/disclosure-gated and separate
    from TPS/DAS calculations. Undisclosed values remain absent from points.
    """
    safe_limit = max(1, min(int(limit or 240), 1000))
    normalized_key = str(metric_key or "").strip().lower()

    lineage_members: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        claim_id = row.get("claim_id")
        claim_type = str(row.get("claim_type") or "UNKNOWN").upper()
        relationship = _canonical_lineage_relationship(row.get("version_relationship"))
        if relationship not in {"ROOT", "REVISION"}:
            continue
        root = row.get("root_claim_id") or row.get("series_id") or claim_id
        identity = (claim_type, str(root or claim_id or "UNKNOWN"))
        lineage_members.setdefault(identity, []).append({
            "claim_id": claim_id,
            "version_number": row.get("version_number"),
            "parent_claim_id": row.get("parent_claim_id"),
            "relationship": relationship,
        })

    valid_lineages: set[tuple[str, str]] = set()
    for identity, members in lineage_members.items():
        versions = [member.get("version_number") for member in members if member.get("version_number") is not None]
        distinct_versions = set(versions)
        has_root = any(member.get("relationship") == "ROOT" for member in members)
        has_revision = any(member.get("relationship") == "REVISION" for member in members)
        if len(distinct_versions) <= 1 or len(versions) != len(distinct_versions) or not has_root or not has_revision:
            continue
        claim_versions = {
            str(member.get("claim_id")): member.get("version_number")
            for member in members if member.get("claim_id") is not None
        }
        parent_links_valid = all(
            member.get("parent_claim_id") is None
            or (
                str(member.get("parent_claim_id")) in claim_versions
                and claim_versions[str(member.get("parent_claim_id"))] < member.get("version_number")
            )
            for member in members if member.get("relationship") == "REVISION"
        )
        if parent_links_valid:
            valid_lineages.add(identity)

    buckets: dict[tuple[str, str], dict[str, Any]] = {}
    observation_count = 0
    value_kinds: set[str] = set()
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        analytics = _record(row.get("analytics"))
        inventory = _record(analytics.get("source_metric_inventory"))
        if not inventory:
            wrapped = _record(row.get("_ti_read_analytics"))
            inventory = _record(wrapped.get("source_metric_inventory"))
        items = _sequence(inventory.get("items"))
        claim_id = row.get("claim_id")
        version = row.get("version_number")
        claim_type = str(row.get("claim_type") or "UNKNOWN").upper()
        relationship = _canonical_lineage_relationship(row.get("version_relationship"))
        root = row.get("root_claim_id") or row.get("series_id") or claim_id
        identity = (claim_type, str(root or claim_id or "UNKNOWN"))
        connected = relationship in {"ROOT", "REVISION"} and identity in valid_lineages
        series_id = str(root or claim_id or "UNKNOWN") if connected else str(claim_id or "UNKNOWN")
        lineage_class = "VERSION_LINEAGE" if connected else "INDEPENDENT_CLAIM_SERIES"

        for source_item in items:
            if not isinstance(source_item, Mapping):
                continue
            if source_metric_history_key(source_item).lower() != normalized_key:
                continue
            value_disclosed = source_item.get("value_disclosed") is True
            scope_eligible = source_item.get("scope_eligible") is True
            value = source_item.get("source_reported_value") if value_disclosed and scope_eligible else None
            timestamp_value, timestamp_basis = _source_metric_timestamp_basis(source_item)
            item = dict(source_item)
            if value is None:
                item.pop("source_reported_value", None)
            value_kind = _metric_value_profile(value).get("value_kind", "UNKNOWN")
            value_kinds.add(str(value_kind))
            record_timestamp, record_timestamp_basis = _claim_record_timestamp(row)
            point = {
                "timestamp": timestamp_value,
                "timestamp_basis": timestamp_basis,
                "observation_timestamp": timestamp_value,
                "record_timestamp": record_timestamp,
                "record_timestamp_basis": record_timestamp_basis,
                "claim_effective_at": row.get("effective_at"),
                "claim_created_at": row.get("created_at"),
                "claim_updated_at": row.get("updated_at"),
                "claim_verified_at": row.get("verified_at"),
                "claim_published_at": row.get("published_at"),
                "claim_locked_at": row.get("locked_at"),
                "producer_generated_at": source_item.get("generated_at") or inventory.get("generated_at"),
                "snapshot_generated_at": row.get("snapshot_generated_at"),
                "reported_at": source_item.get("reported_at"),
                "period_start": source_item.get("period_start"),
                "period_end": source_item.get("period_end"),
                "claim_id": claim_id,
                "version_number": version,
                "claim_type": row.get("claim_type"),
                "series_id": series_id,
                "lineage_class": lineage_class,
                "connected": connected,
                "owner": "IEC",
                "source_owner": "IEC_CLAIM_OPERATIONS",
                "source": "IEC_SOURCE_METRIC_INVENTORY",
                "key": normalized_key,
                "label": source_item.get("label") or source_item.get("native_key"),
                "state": source_item.get("claim_disposition") or "SOURCE_REPORTED",
                "value": value,
                "value_kind": value_kind,
                "unit": source_item.get("source_reported_unit"),
                "display_unit": source_item.get("source_reported_unit"),
                "currency_code": source_item.get("source_reported_currency"),
                "methodology": source_item.get("methodology_name") or source_item.get("methodology_version"),
                "methodology_version": source_item.get("methodology_version"),
                "source_system_id": source_item.get("source_system_id"),
                "source_schema_version": source_item.get("source_schema_version"),
                "metric_definition_id": source_item.get("metric_definition_id"),
                "native_key": source_item.get("native_key"),
                "source_metric_key": source_item.get("source_metric_key"),
                "quantity_dimension": source_item.get("quantity_dimension"),
                "period_semantics": source_item.get("period_semantics"),
                "evidence_id": source_item.get("evidence_id"),
                "mapping_status": source_item.get("mapping_status"),
                "mapping_version": source_item.get("mapping_version"),
                "mapping_fingerprint": source_item.get("mapping_fingerprint"),
                "claim_disposition": source_item.get("claim_disposition"),
                "scope_status": source_item.get("scope_status"),
                "scope_eligible": scope_eligible,
                "eligible_for_claim": source_item.get("eligible_for_claim") is True,
                "value_disclosed": value_disclosed and scope_eligible,
                "diagnostic_visualization_graphable": source_item.get("diagnostic_visualization_graphable") is True,
                "source_reported_not_independently_verified": True,
                "limitations": tuple(source_item.get("limitations") or source_item.get("exclusion_reasons") or ()),
                "claim_name": row.get("name"),
                "snapshot_id": row.get("snapshot_id"),
            }
            bucket = buckets.setdefault((series_id, lineage_class), {
                "series_id": series_id,
                "lineage_class": lineage_class,
                "connected": connected,
                "points": [],
            })
            bucket["points"].append(point)
            observation_count += 1

    series_rows = list(buckets.values())
    for bucket in series_rows:
        points = sorted(bucket["points"], key=lambda point: (
            str(point.get("timestamp") or "~UNTIMESTAMPED"),
            str(point.get("reported_at") or ""),
            str(point.get("evidence_id") or ""),
        ))
        bucket["points"] = points[-safe_limit:]
        bucket["observation_count"] = len(points)
        bucket["returned_observation_count"] = len(bucket["points"])
        fields = (
            "source_system_id", "source_schema_version", "metric_definition_id",
            "source_metric_key", "native_key", "quantity_dimension", "unit",
            "currency_code", "period_semantics", "methodology_version",
        )
        consistent = all(
            len({str(point.get(field) or "").strip() for point in points}) == 1
            and bool(str(points[0].get(field) or "").strip())
            for field in fields
        ) if points else False
        all_timestamped = bool(points) and all(point.get("timestamp") is not None for point in points)
        bucket["source_identity_consistent"] = consistent
        bucket["timestamped"] = all_timestamped
        bucket["comparable"] = bool(bucket["connected"] and consistent and all_timestamped)
        if not bucket["connected"]:
            reason = "INDEPENDENT_CLAIM_SERIES_NOT_JOINED"
        elif not consistent:
            reason = "SOURCE_IDENTITY_OR_MEASUREMENT_CONTRACT_CHANGED_OR_MISSING"
        elif not all_timestamped:
            reason = "SOURCE_OBSERVATION_TIMESTAMP_NOT_SUPPLIED"
        else:
            reason = "COMPARABLE_SOURCE_REPORTED_SERIES"
        bucket["comparability_status"] = reason

    return {
        "metric": metric_key,
        "owner": "IEC",
        "series": tuple(series_rows),
        "series_count": len(series_rows),
        "observation_count": observation_count,
        "returned_observation_count": sum(len(item.get("points") or ()) for item in series_rows),
        "value_kinds": tuple(sorted(value_kinds)),
        "basis": "IEC_SOURCE_REPORTED_METRIC_INVENTORY_EVIDENCE_RECORDS",
        "timestamp_policy": "REPORTED_AT_THEN_PERIOD_END_THEN_PERIOD_START; GENERATED_AT_IS_NEVER_A_POINT_TIMESTAMP",
        "limitations": (
            "IEC values remain source-reported and are not independently verified by this view.",
            "Only scope-eligible and explicitly disclosed values are returned; all other values remain withheld.",
            "IEC records do not enter TPS/DAS specialist observations, computed outputs or computed coverage.",
            "A line is permitted only for explicit canonical version lineage with consistent source identity, schema, metric definition, unit, currency, quantity dimension, period semantics, methodology and source timestamps.",
            "Untimestamped records remain available for inspection and are not assigned projection-generation dates.",
        ),
    }


def build_metric_history(
    *,
    rows: Sequence[Mapping[str, Any]],
    metric_key: str,
    owner: str | None = None,
    limit: int = 240,
) -> dict[str, Any]:
    """Return a bounded metric history from materialized ClaimOps versions.

    Scalar observations remain claim-version points. Non-scalar outputs are
    attached to their materialized version on demand; this does not calculate,
    interpolate, timestamp or flatten their native values.
    """
    normalized_key = _text(metric_key).lower()
    normalized_owner = _text(owner).upper() or None
    safe_limit = max(1, min(int(limit or 240), 1000))
    if normalized_owner == "IEC":
        return _build_iec_metric_history(rows=rows, metric_key=metric_key, limit=safe_limit)
    series: dict[tuple[str, str], dict[str, Any]] = {}
    observed = 0
    matched_owner: str | None = normalized_owner
    lineage_members: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for candidate_row in rows:
        if not isinstance(candidate_row, Mapping):
            continue
        candidate_claim_id = candidate_row.get("claim_id")
        candidate_intelligence = _record(candidate_row.get("claim_intelligence"))
        # The workspace row is built from canonical UCS identity. Nested Claim
        # Intelligence is a derived projection and must not override a canonical
        # root/relationship when the two disagree. Only explicit ROOT/REVISION
        # records participate in revision-lineage counts; CLONE and unknown
        # relationships are independently inspectable, not time continuity.
        candidate_type = str(candidate_row.get("claim_type") or candidate_intelligence.get("claim_type") or "UNKNOWN").upper()
        relationship = _canonical_lineage_relationship(candidate_row.get("version_relationship") or candidate_intelligence.get("version_relationship"))
        if relationship in {"ROOT", "REVISION"}:
            candidate_root = candidate_row.get("root_claim_id") or candidate_row.get("series_id") or candidate_intelligence.get("root_claim_id") or candidate_claim_id
            candidate_series_id = str(candidate_root or candidate_claim_id or "UNKNOWN")
            identity = (candidate_type, candidate_series_id)
            lineage_members.setdefault(identity, []).append({
                "claim_id": candidate_claim_id,
                "version_number": row_version if (row_version := candidate_row.get("version_number")) is not None else None,
                "parent_claim_id": candidate_row.get("parent_claim_id"),
                "relationship": relationship,
            })
    # A shared root identifier by itself is insufficient. Require an explicit
    # revision relationship and more than one unique version. This prevents
    # duplicate initial ROOT records under one root from masquerading as a
    # longitudinal revision sequence.
    valid_lineages: set[tuple[str, str]] = set()
    for identity, members in lineage_members.items():
        versions = [member.get("version_number") for member in members if member.get("version_number") is not None]
        distinct_versions = set(versions)
        has_root = any(member.get("relationship") == "ROOT" for member in members)
        has_revision = any(member.get("relationship") == "REVISION" for member in members)
        versions_are_unique = len(versions) == len(distinct_versions)
        if len(distinct_versions) > 1 and has_root and has_revision and versions_are_unique:
            claim_versions = {
                str(member.get("claim_id")): member.get("version_number")
                for member in members if member.get("claim_id") is not None
            }
            parent_links_valid = all(
                member.get("parent_claim_id") is None
                or (
                    str(member.get("parent_claim_id")) in claim_versions
                    and claim_versions[str(member.get("parent_claim_id"))] < member.get("version_number")
                )
                for member in members if member.get("relationship") == "REVISION"
            )
            if parent_links_valid:
                valid_lineages.add(identity)
    observed_value_kinds: set[str] = set()
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        claim_id = row.get("claim_id")
        version_number = row.get("version_number")
        analytics = _record(row.get("analytics"))
        verification = _record(row.get("verification"))
        performance = _record(analytics.get("performance") or row.get("performance"))
        claim_intelligence = _record(row.get("claim_intelligence"))
        # Canonical claim-history fields own lineage identity. Claim Intelligence
        # may enrich interpretation but cannot silently redefine the lineage.
        relationship = _canonical_lineage_relationship(row.get("version_relationship") or claim_intelligence.get("version_relationship"))
        claim_type = str(row.get("claim_type") or claim_intelligence.get("claim_type") or "UNKNOWN").upper()
        canonical_root = row.get("root_claim_id") or row.get("series_id") or claim_intelligence.get("root_claim_id") or claim_id
        candidate_lineage_id = str(canonical_root or claim_id or "UNKNOWN")
        connected_lineage = (
            relationship in {"ROOT", "REVISION"}
            and (claim_type, candidate_lineage_id) in valid_lineages
        )
        if connected_lineage:
            series_id = candidate_lineage_id
        else:
            # A clone, an unclassified relationship, an independent root, or
            # an invalid/ambiguous version group receives its own inspection
            # series even if it carries a copied root identifier.
            series_id = str(claim_id or row.get("series_id") or "UNKNOWN")
        lineage_class = "VERSION_LINEAGE" if connected_lineage else "INDEPENDENT_CLAIM_SERIES"
        generated_at = row.get("generated_at") or row.get("snapshot_generated_at")
        persisted_profile = _record(analytics.get("analytical_profile"))
        profile = persisted_profile if isinstance(persisted_profile.get("observations"), (list, tuple)) else build_analytical_profile({
            "analytics": analytics,
            "performance": row.get("performance") or {},
            "verification": verification,
            "claim_intelligence": claim_intelligence,
            "claim_type": claim_intelligence.get("claim_type") or row.get("claim_type"),
        })
        matches = [
            item for item in (profile.get("observations") or ())
            if isinstance(item, Mapping)
            and str(item.get("key") or "").strip().lower() == normalized_key
            and (normalized_owner is None or str(item.get("owner") or "").upper() == normalized_owner)
        ] if normalized_key else []
        # Older compact profiles intentionally omit large arrays and mappings.
        # Resolve such outputs directly from this exact persisted claim version.
        if normalized_key and not matches:
            candidate: Any = None
            candidate_owner: str | None = None
            candidate_metadata: Mapping[str, Any] = {}
            candidate_state: Any = None
            actual_key: str | None = None
            # The workspace pillar-history read model wraps the original payload
            # and carries metric values in `analytics.signals`. Resolve those first
            # so series values survive without rehydrating a separate engine.
            signal_match = next((
                item for item in _sequence(analytics.get("signals"))
                if isinstance(item, Mapping)
                and str(item.get("key") or item.get("name") or "").strip().lower() == normalized_key
                and (normalized_owner is None or str(item.get("owner") or item.get("source_system") or "").upper() == normalized_owner)
            ), None)
            if isinstance(signal_match, Mapping):
                candidate = signal_match.get("value")
                candidate_owner = str(signal_match.get("owner") or signal_match.get("source_system") or "UNKNOWN").upper()
                candidate_metadata = signal_match
                candidate_state = signal_match.get("state")
                actual_key = str(signal_match.get("key") or signal_match.get("name") or normalized_key)
            domain_outputs = _record(analytics.get("domain_outputs"))
            domain_key = _matching_key(domain_outputs, normalized_key)
            if actual_key is None:
                actual_key = domain_key
            if domain_key is not None and signal_match is None and normalized_owner in (None, "DAS"):
                candidate = domain_outputs[domain_key]
                candidate_owner = "DAS"
                candidate_metadata = _record(_record(analytics.get("domain_output_metadata")).get(domain_key))
                candidate_state = _record(analytics.get("domain_output_states")).get(domain_key)
                actual_key = domain_key
            derived_outputs = _record(performance.get("derived_outputs"))
            derived_key = _matching_key(derived_outputs, normalized_key)
            if signal_match is None and derived_key is not None and normalized_owner in (None, "TPS") and candidate is None:
                candidate = derived_outputs[derived_key]
                candidate_owner = "TPS"
                candidate_metadata = _record(_record(performance.get("derived_output_metadata")).get(derived_key))
                candidate_state = _record(performance.get("derived_output_states")).get(derived_key)
                actual_key = derived_key
            if signal_match is None and domain_key is None and derived_key is None and actual_key is None and normalized_key in {str(key).lower() for key in analytics}:
                root_key = _matching_key(analytics, normalized_key)
                catalog_owner = next((str(item.get("owner")).upper() for item in (profile.get("series") or ()) if isinstance(item, Mapping) and str(item.get("key") or "").lower() == normalized_key), None)
                candidate_owner = catalog_owner or ("TPS" if root_key in {"equity_curve", "periodic_returns", "equity_return_series"} else "DAS")
                if normalized_owner in (None, candidate_owner):
                    candidate = analytics.get(root_key)
                    actual_key = root_key
            if actual_key is not None and candidate is not None and candidate_owner and (normalized_owner is None or candidate_owner == normalized_owner):
                shape = _metric_value_profile(candidate)
                matches = [{
                    "key": str(actual_key),
                    "label": candidate_metadata.get("label") or candidate_metadata.get("title") or str(actual_key).replace("_", " "),
                    "owner": candidate_owner,
                    "state": _text(candidate_state, "COMPUTED" if candidate is not None else "UNKNOWN").upper(),
                    "value": candidate,
                    "unit": candidate_metadata.get("unit"),
                    "display_unit": candidate_metadata.get("display_unit"),
                    **_unit_fields(candidate_metadata, owner=candidate_owner, key=actual_key),
                    "precision": candidate_metadata.get("precision") if candidate_metadata.get("precision") is not None else _unit_fields(candidate_metadata, owner=candidate_owner, key=actual_key).get("precision"),
                    "decimal_places": candidate_metadata.get("decimal_places") if candidate_metadata.get("decimal_places") is not None else _unit_fields(candidate_metadata, owner=candidate_owner, key=actual_key).get("decimal_places"),
                    "display_format": candidate_metadata.get("display_format") or _unit_fields(candidate_metadata, owner=candidate_owner, key=actual_key).get("display_format"),
                    "value_format": candidate_metadata.get("value_format") or _unit_fields(candidate_metadata, owner=candidate_owner, key=actual_key).get("value_format"),
                    "number_format": candidate_metadata.get("number_format") or _unit_fields(candidate_metadata, owner=candidate_owner, key=actual_key).get("number_format"),
                    "methodology": candidate_metadata.get("methodology") or candidate_metadata.get("calculation_basis"),
                    "source_evidence": _text_items(candidate_metadata.get("source_evidence")),
                    "required_inputs": _text_items(candidate_metadata.get("required_inputs")),
                    "limitations": _text_items(candidate_metadata.get("limitations")),
                    **shape,
                }]
        for item in matches:
            item_owner = str(item.get("owner") or "UNKNOWN").upper()
            matched_owner = matched_owner or item_owner
            shape = _metric_value_profile(item.get("value"))
            value_kind = str(item.get("value_kind") or shape.get("value_kind") or "UNKNOWN")
            observed_value_kinds.add(value_kind)
            if item.get("observed_at") not in (None, ""):
                point_timestamp, point_timestamp_basis = item.get("observed_at"), "SOURCE_OBSERVED_AT"
            elif item.get("timestamp") not in (None, ""):
                point_timestamp, point_timestamp_basis = item.get("timestamp"), item.get("timestamp_basis") or "EXPLICIT_METRIC_TIMESTAMP"
            elif item.get("period_end") not in (None, ""):
                point_timestamp, point_timestamp_basis = item.get("period_end"), "SOURCE_PERIOD_END"
            elif item.get("period_start") not in (None, ""):
                point_timestamp, point_timestamp_basis = item.get("period_start"), "SOURCE_PERIOD_START"
            else:
                point_timestamp, point_timestamp_basis = None, "NOT_SUPPLIED"
            record_timestamp, record_timestamp_basis = _claim_record_timestamp(row)
            producer_generated_at = item.get("generated_at") or analytics.get("generated_at") or performance.get("generated_at") or row.get("generated_at")
            point = {
                "timestamp": point_timestamp,
                "timestamp_basis": point_timestamp_basis,
                "observation_timestamp": point_timestamp,
                "record_timestamp": record_timestamp,
                "record_timestamp_basis": record_timestamp_basis,
                "claim_effective_at": row.get("effective_at"),
                "claim_created_at": row.get("created_at"),
                "claim_updated_at": row.get("updated_at"),
                "claim_verified_at": row.get("verified_at"),
                "claim_published_at": row.get("published_at"),
                "claim_locked_at": row.get("locked_at"),
                "producer_generated_at": producer_generated_at,
                "snapshot_generated_at": row.get("snapshot_generated_at") or row.get("generated_at"),
                "claim_effective_at": row.get("effective_at"),
                "claim_created_at": row.get("created_at"),
                "claim_updated_at": row.get("updated_at"),
                "claim_id": claim_id,
                "version_number": version_number,
                "series_id": series_id,
                "lineage_class": lineage_class,
                "connected": lineage_class == "VERSION_LINEAGE",
                "label": item.get("label"),
                "owner": item_owner,
                "state": item.get("state"),
                "value": item.get("value"),
                "value_kind": value_kind,
                "temporal_eligibility": item.get("temporal_eligibility") or shape.get("temporal_eligibility"),
                "point_count": shape.get("point_count"),
                "unit": item.get("unit"),
                "display_unit": item.get("display_unit"),
                **_unit_fields(item, owner=item_owner, key=item.get("key")),
                "precision": item.get("precision") if item.get("precision") is not None else _unit_fields(item, owner=item_owner, key=item.get("key")).get("precision"),
                "decimal_places": item.get("decimal_places") if item.get("decimal_places") is not None else _unit_fields(item, owner=item_owner, key=item.get("key")).get("decimal_places"),
                "display_format": item.get("display_format") or _unit_fields(item, owner=item_owner, key=item.get("key")).get("display_format"),
                "value_format": item.get("value_format") or _unit_fields(item, owner=item_owner, key=item.get("key")).get("value_format"),
                "number_format": item.get("number_format") or _unit_fields(item, owner=item_owner, key=item.get("key")).get("number_format"),
                "methodology": item.get("methodology"),
                "source_evidence": item.get("source_evidence"),
                "required_inputs": _text_items(item.get("required_inputs")),
                "limitations": _text_items(item.get("limitations")),
                "generated_at": item.get("generated_at") or generated_at,
                "snapshot_id": row.get("composite_snapshot_id") or row.get("snapshot_id"),
            }
            bucket = series.setdefault((series_id, lineage_class), {
                "series_id": series_id,
                "lineage_class": lineage_class,
                "connected": lineage_class == "VERSION_LINEAGE",
                "points": [],
            })
            bucket["points"].append(point)
            observed += 1
    series_rows = list(series.values())
    for bucket in series_rows:
        sorted_points = sorted(bucket["points"], key=lambda item: (
            str(item.get("timestamp") or ""),
            int(item.get("version_number") or 0),
            int(item.get("claim_id") or 0),
        ))
        # Keep the most recent observations under a bound while preserving chronological display order.
        bucket["points"] = sorted_points[-safe_limit:]
        bucket["observation_count"] = len(sorted_points)
        bucket["returned_observation_count"] = len(bucket["points"])
        unit_pairs = [
            (str(point.get("unit") or point.get("display_unit") or "").strip().upper(), str(point.get("currency_code") or "").strip().upper())
            for point in sorted_points
        ]
        units = set(unit_pairs)
        methods = [str(point.get("methodology") or "").strip() for point in sorted_points]
        method_set = set(methods)
        formats = {str(point.get("display_format") or point.get("value_format") or point.get("number_format") or "").strip().upper() for point in sorted_points}
        # A missing unit or calculation methodology is unknown, not proof of compatibility.
        unit_known = bool(unit_pairs) and all(unit or currency for unit, currency in unit_pairs)
        generic_currency_without_code = any(
            any(token in unit for token in ("CURRENCY", "MONEY", "MONETARY")) and not currency
            for unit, currency in unit_pairs
        )
        bucket["unit_consistent"] = len(units) <= 1 and unit_known and not generic_currency_without_code
        bucket["methodology_consistent"] = len(method_set) <= 1 and bool(method_set) and all(methods)
        bucket["format_consistent"] = len(formats) <= 1
        bucket["timestamped"] = bool(sorted_points) and all(point.get("timestamp") not in (None, "") for point in sorted_points)
        bucket["comparable"] = bucket["connected"] and bucket["unit_consistent"] and bucket["methodology_consistent"] and bucket["format_consistent"] and bucket["timestamped"]
        if not bucket["connected"]:
            bucket["comparability_status"] = "INDEPENDENT_SERIES_NOT_JOINED"
        elif not bucket["unit_consistent"]:
            bucket["comparability_status"] = "UNIT_NOT_ESTABLISHED_OR_CHANGED"
        elif not bucket["methodology_consistent"]:
            bucket["comparability_status"] = "METHODOLOGY_NOT_ESTABLISHED_OR_CHANGED"
        elif not bucket["format_consistent"]:
            bucket["comparability_status"] = "DISPLAY_FORMAT_CHANGED"
        elif not bucket["timestamped"]:
            bucket["comparability_status"] = "SOURCE_OBSERVATION_TIMESTAMP_NOT_SUPPLIED"
        else:
            bucket["comparability_status"] = "COMPARABLE"
    return {
        "metric": metric_key or None,
        "owner": matched_owner,
        "series": tuple(series_rows),
        "series_count": len(series_rows),
        "observation_count": observed,
        "returned_observation_count": sum(len(item.get("points") or ()) for item in series_rows),
        "value_kinds": tuple(sorted(observed_value_kinds)),
        "basis": "EXPLICIT_CANONICAL_CLAIM_VERSION_ANALYTICAL_OBSERVATIONS",
        "limitations": (
            "Values are read from materialized Claim Operations projections; no metric is recalculated in Trust Intelligence.",
            "A time trend is established only where canonical timestamps, connected lineage, unit consistency and methodology consistency support comparison.",
            "Untimestamped arrays remain available for inspection but are not plotted as time series.",
            "Independent claim series remain separate and are never concatenated into one trend.",
        ),
    }

def _build_iec_source_metric_summary(profiles: Mapping[str, Any]) -> dict[str, Any]:
    """Aggregate IEC source-reported inventories without mixing them into TPS/DAS metrics."""
    summary_keys = (
        "source_metric_records", "eligible_supporting", "eligible_source_reported_unmapped",
        "mapped_but_excluded", "unmapped_candidates", "mapping_metadata_incomplete",
        "mapping_applicability_conflicts", "mapping_applicability_missing", "dimension_conflicts",
        "non_numeric_values", "not_applicable_to_claim", "mapping_contract_approved",
        "scope_eligible_values_disclosed", "eligible_values_disclosed",
        "diagnostic_graphable_source_reported_observations", "diagnostic_graph_withheld_or_not_graphable",
    )
    totals: Counter[str] = Counter()
    all_items: list[dict[str, Any]] = []
    inventory_rows = 0
    claim_version_rows = 0
    missing_inventory_rows = 0
    unique_inventory_keys: set[tuple[str, str, str]] = set()
    pillar_counts: Counter[str] = Counter()
    contract_versions: Counter[str] = Counter()
    for pillar, profile_value in profiles.items():
        if not isinstance(profile_value, Mapping):
            continue
        claims = profile_value.get("claims") if isinstance(profile_value.get("claims"), (list, tuple)) else ()
        for row in claims:
            if not isinstance(row, Mapping):
                continue
            claim_version_rows += 1
            analytics = _record(row.get("analytics"))
            inventory = analytics.get("source_metric_inventory")
            if not isinstance(inventory, Mapping) or not inventory.get("contract_version"):
                missing_inventory_rows += 1
                continue
            inventory_rows += 1
            contract_versions[str(inventory.get("contract_version"))] += 1
            raw_summary = _record(inventory.get("summary"))
            for key in summary_keys:
                value = raw_summary.get(key)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    totals[key] += int(value)
            items = inventory.get("items") if isinstance(inventory.get("items"), (list, tuple)) else ()
            for item in items:
                if not isinstance(item, Mapping):
                    continue
                evidence_id = str(item.get("evidence_id") or "").strip()
                claim_id = str(row.get("claim_id") or "").strip()
                version = str(row.get("version_number") or "").strip()
                # Evidence records are deduplicated only within an explicit canonical
                # claim/version identity. Unscoped entries remain separate.
                key = (evidence_id, claim_id, version) if evidence_id and claim_id and version else (
                    evidence_id or f"UNSCOPED-{len(all_items)}", str(pillar), str(len(all_items))
                )
                if key in unique_inventory_keys:
                    continue
                unique_inventory_keys.add(key)
                pillar_counts[str(pillar).upper()] += 1
                item_copy = dict(item)
                # Defence in depth: a malformed upstream payload must never leak
                # a value that IEC has marked as undisclosed.
                if item_copy.get("value_disclosed") is not True:
                    item_copy.pop("source_reported_value", None)
                item_copy.update({
                    "pillar": str(pillar).upper(),
                    "claim_id": row.get("claim_id"),
                    "version_number": row.get("version_number"),
                    "claim_type": row.get("claim_type"),
                    "claim_name": row.get("name"),
                    "claim_is_current_version": row.get("is_latest_version") is True,
                    "source_owner": "IEC_CLAIM_OPERATIONS",
                    "source_reported_not_independently_verified": True,
                })
                all_items.append(item_copy)
    if inventory_rows == 0:
        status = "NOT_YET_MATERIALIZED"
    elif missing_inventory_rows:
        status = "PARTIAL"
    else:
        status = "AVAILABLE"
    all_items.sort(key=lambda item: (str(item.get("reported_at") or item.get("generated_at") or ""), str(item.get("pillar") or ""), str(item.get("evidence_id") or "")), reverse=True)
    limit = 500
    return {
        "status": status,
        "owner": "IEC_CLAIM_OPERATIONS",
        "source": "TTL_SOURCE_METRIC_INVENTORY_V3",
        "inventory_claim_versions": inventory_rows,
        "claim_version_population": claim_version_rows,
        "claim_versions_without_inventory": missing_inventory_rows,
        "contract_version_distribution": dict(sorted(contract_versions.items())),
        "summary": {key: totals.get(key, 0) for key in summary_keys},
        "pillar_record_distribution": dict(sorted(pillar_counts.items())),
        "items": tuple(all_items[:limit]),
        "items_returned": min(len(all_items), limit),
        "items_total": len(all_items),
        "items_truncated": len(all_items) > limit,
        "counting_basis": "SOURCE_INVENTORY_RECORDS_DEDUPLICATED_BY_EVIDENCE_ID_AND_CANONICAL_CLAIM_VERSION",
        "limitation": "IEC source-reported metrics are not independently verified by their presence in this projection and are not included in computed TPS/DAS coverage.",
    }


def build_workspace_analytical_summary(
    pillar_profiles: Mapping[str, Any] | None,
    *,
    monitoring: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Summarize canonical DAS/TPS/TVS observations across the workspace.

    Counts are produced from the canonical claim/version rows supplied by
    Claim Operations. This function does not recalculate specialist metrics,
    assess verification, rank pillars, or infer claim lineage.
    """
    profiles = pillar_profiles if isinstance(pillar_profiles, Mapping) else {}
    monitor = monitoring if isinstance(monitoring, Mapping) else {}
    pillars: dict[str, Any] = {}
    owner_counts: Counter[str] = Counter()
    total_observations = 0
    computed_observations = 0
    verification_components = 0
    pillars_with_analytics = 0
    normalized_profiles = {
        str(pillar).strip().upper(): profile_value
        for pillar, profile_value in profiles.items()
    }
    missing_pillar_profiles = tuple(
        pillar
        for pillar in ANALYTICAL_PILLARS
        if not isinstance(normalized_profiles.get(pillar), Mapping)
    )
    invalid_pillar_profiles = sum(
        1 for pillar in ANALYTICAL_PILLARS
        if pillar in normalized_profiles and not isinstance(normalized_profiles[pillar], Mapping)
    )
    claim_population_missing_pillars = len(missing_pillar_profiles)
    claim_list_missing_pillars = 0
    claim_version_rows = 0
    invalid_claim_rows = 0
    observation_count_missing_claim_versions = 0
    computed_count_missing_claim_versions = 0
    owner_count_missing_claim_versions = 0
    invalid_owner_counts = 0

    def optional_count(value: Any) -> int | None:
        if value is None or value == "" or isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value if value >= 0 else None
        if isinstance(value, float):
            return int(value) if value >= 0 and value.is_integer() else None
        if isinstance(value, str):
            try:
                parsed = int(value.strip())
            except (TypeError, ValueError):
                return None
            return parsed if parsed >= 0 else None
        return None

    component_names = (
        "EVIDENCE_AUTHENTICITY",
        "INTEGRITY",
        "GOVERNANCE",
        "TRANSPARENCY",
        "STABILITY",
        "VERIFICATION_NETWORK",
        "INDEPENDENT_REVIEW",
        "DISPUTE_RESOLUTION",
    )
    component_ledger: dict[str, dict[str, Any]] = {
        name: {"keys": set(), "states": Counter()} for name in component_names
    }
    verification_context_keys: set[tuple[str, str, str]] = set()
    certificate_ids: set[str] = set()
    scored_context_keys: set[tuple[str, str, str]] = set()
    verification_states: Counter[str] = Counter()
    unscoped_verification_contexts = 0

    for pillar, profile_value in profiles.items():
        if not isinstance(profile_value, Mapping):
            continue
        claims = profile_value.get("claims")
        claims_supplied = isinstance(claims, (list, tuple))
        claims_seq = claims if claims_supplied else ()
        if not claims_supplied:
            claim_population_missing_pillars += 1
            claim_list_missing_pillars += 1
        pillar_observations = 0
        pillar_computed = 0
        pillar_observation_missing = 0
        pillar_computed_missing = 0
        pillar_owner_counts: Counter[str] = Counter()
        pillar_owner_count_missing = 0
        pillar_components = 0
        materialized_claims = 0
        for row_index, row in enumerate(claims_seq):
            if not isinstance(row, Mapping):
                invalid_claim_rows += 1
                continue
            analytics = row.get("analytics")
            analytics = analytics if isinstance(analytics, Mapping) else {}
            profile = analytics.get("analytical_profile")
            profile = profile if isinstance(profile, Mapping) else {}
            claim_version_rows += 1
            obs_count_value = optional_count(profile.get("observation_count"))
            computed_count_value = optional_count(profile.get("computed_observation_count"))
            if obs_count_value is None:
                observation_count_missing_claim_versions += 1
                pillar_observation_missing += 1
                obs_count = 0
            else:
                obs_count = obs_count_value
            if computed_count_value is None:
                computed_count_missing_claim_versions += 1
                pillar_computed_missing += 1
                computed_count = 0
            else:
                computed_count = computed_count_value
            owners_value = profile.get("owners")
            owners_supplied = isinstance(owners_value, Mapping)
            owners = owners_value if owners_supplied else {}
            if not owners_supplied:
                owner_count_missing_claim_versions += 1
                pillar_owner_count_missing += 1
            verification = profile.get("verification")
            verification = verification if isinstance(verification, Mapping) else {}
            components = verification.get("components")
            components = components if isinstance(components, (list, tuple)) else ()
            claim_id = row.get("claim_id") or row.get("root_claim_id")
            version_number = row.get("version_number")
            identity = (str(pillar).upper(), str(claim_id or ""), str(version_number or ""))
            has_verification = bool(
                verification.get("state")
                or verification.get("band")
                or verification.get("score") is not None
                or verification.get("certificate_id")
                or components
            )
            if has_verification:
                if claim_id is not None and version_number is not None:
                    if identity not in verification_context_keys:
                        verification_context_keys.add(identity)
                        state = str(verification.get("state") or verification.get("band") or "NOT_REPORTED").upper()
                        verification_states[state] += 1
                    if verification.get("score") is not None:
                        scored_context_keys.add(identity)
                else:
                    unscoped_verification_contexts += 1
            certificate_id = verification.get("certificate_id")
            if certificate_id not in (None, ""):
                certificate_ids.add(str(certificate_id))
            if obs_count:
                materialized_claims += 1
            pillar_observations += obs_count
            pillar_computed += computed_count
            pillar_components += len(components)
            for component in components:
                if not isinstance(component, Mapping):
                    continue
                canonical = str(component.get("component") or "").strip().upper()
                if canonical not in component_ledger:
                    continue
                # Claim/version identity is the deduplication key. When either
                # identifier is absent, retain the row as unscoped rather than
                # merging it with another claim or pretending it is canonical.
                if claim_id is not None and version_number is not None:
                    component_key = "|".join(identity)
                else:
                    component_key = f"UNSCOPED|{str(pillar).upper()}|{row_index}|{canonical}"
                component_keys = component_ledger[canonical]["keys"]
                if component_key not in component_keys:
                    component_keys.add(component_key)
                    component_state = str(component.get("assessment_state") or "NOT_ASSESSED").strip().upper()
                    component_ledger[canonical]["states"][component_state] += 1
            for owner, count in owners.items():
                normalized_owner = str(owner).upper()
                normalized_count = optional_count(count)
                if normalized_count is None:
                    invalid_owner_counts += 1
                    pillar_owner_count_missing += 1
                    continue
                pillar_owner_counts[normalized_owner] += normalized_count
                owner_counts[normalized_owner] += normalized_count
        if pillar_observations or claims_seq:
            pillars_with_analytics += 1 if pillar_observations else 0
        total_observations += pillar_observations
        computed_observations += pillar_computed
        verification_components += pillar_components
        pillars[pillar] = {
            "pillar": pillar,
            "claim_version_count": len(claims_seq),
            "materialized_claim_versions": None if pillar_observation_missing else materialized_claims,
            "observation_count": None if pillar_observation_missing else pillar_observations,
            "computed_observation_count": None if pillar_computed_missing else pillar_computed,
            "owners": None if pillar_owner_count_missing else dict(sorted(pillar_owner_counts.items())),
            "owner_count_population_complete": pillar_owner_count_missing == 0,
            "verification_component_count": pillar_components,
        }

    component_classes = [
        {
            "component": name,
            "observed_count": len(component_ledger[name]["keys"]),
            "assessment_state_counts": dict(sorted(component_ledger[name]["states"].items())),
            # TVS owns these state labels. Count as assessed only where the TVS
            # assessment contract explicitly supplies an outcome; readiness,
            # availability and missingness states remain separate.
            "assessed_count": sum(
                count for state, count in component_ledger[name]["states"].items()
                if state in {"ASSESSED", "COMPLETE", "COMPLETED", "VERIFIED", "CERTIFIED", "STRONG", "CLEAR", "VALID", "PARTIAL", "TRANSPARENT", "LIMITED", "IMMATURE", "UNDER_CHALLENGE", "UNSUPPORTED", "REVIEW"}
            ),
            "not_assessed_count": component_ledger[name]["states"].get("NOT_ASSESSED", 0),
            "owner": "TVS",
        }
        for name in component_names
    ]
    claim_population_complete = (
        not missing_pillar_profiles
        and claim_list_missing_pillars == 0
        and invalid_pillar_profiles == 0
        and invalid_claim_rows == 0
    )
    observation_count_population_complete = (
        claim_population_complete and observation_count_missing_claim_versions == 0
    )
    computed_count_population_complete = (
        claim_population_complete and computed_count_missing_claim_versions == 0
    )
    owner_count_population_complete = (
        claim_population_complete
        and owner_count_missing_claim_versions == 0
        and invalid_owner_counts == 0
    )
    total_observation_count = total_observations if observation_count_population_complete else None
    computed_observation_count = computed_observations if computed_count_population_complete else None
    computed_percentage = (
        round((computed_observations / total_observations) * 100, 1)
        if observation_count_population_complete and computed_count_population_complete and total_observations > 0 else None
    )
    verification_summary = {
        "source": "CANONICAL_UCS_CLAIM_OPERATIONS_TVS_COMPONENTS",
        "owner": "TVS",
        "counting_basis": "UNIQUE_CANONICAL_CLAIM_VERSION",
        "claim_version_context_count": len(verification_context_keys),
        "claim_version_population_count": claim_version_rows,
        "claim_version_population_complete": claim_population_complete,
        "score_available_context_count": len(scored_context_keys),
        "distinct_certificate_count": len(certificate_ids),
        "component_observation_count": sum(len(item["keys"]) for item in component_ledger.values()),
        "unscoped_context_record_count": unscoped_verification_contexts,
        "state_distribution": dict(sorted(verification_states.items())),
        "component_classes": component_classes,
        "assessment_state_contract": {
            "version": "TVS_COMPONENT_ASSESSMENT_STATE_MAP_2",
            "assessed_states": ["ASSESSED", "COMPLETE", "COMPLETED", "VERIFIED", "CERTIFIED", "STRONG", "CLEAR", "VALID", "PARTIAL", "TRANSPARENT", "LIMITED", "IMMATURE", "UNDER_CHALLENGE", "UNSUPPORTED", "REVIEW"],
            "not_assessed_states": ["NOT_ASSESSED"],
            "other_states_remain_unclassified": True,
        },
        "limitations": (
            "A component is counted as observed when a canonical component record exists; observed does not mean assessed.",
            "Assessment-state counts are carried from TVS and are not recalculated by Trust Intelligence.",
            "Unscoped records are disclosed separately and are not counted as unique claim/version contexts.",
        ),
    }
    iec_source_metrics = _build_iec_source_metric_summary(profiles)
    return {
        "source": "CANONICAL_UCS_CLAIM_OPERATIONS_ANALYTICS_VERIFICATION",
        "owner": "TRUST_INTELLIGENCE",
        "iec_source_metrics": iec_source_metrics,
        "pillar_count": len(profiles),
        "pillars_with_analytics": pillars_with_analytics if observation_count_population_complete else None,
        "pillars_with_analytics_population_complete": observation_count_population_complete,
        "total_observation_count": total_observation_count,
        "computed_observation_count": computed_observation_count,
        "claim_population_complete": claim_population_complete,
        "claim_version_rows": claim_version_rows,
        "invalid_claim_rows": invalid_claim_rows,
        "observation_count_population_complete": observation_count_population_complete,
        "computed_count_population_complete": computed_count_population_complete,
        "observation_count_missing_claim_versions": observation_count_missing_claim_versions,
        "computed_count_missing_claim_versions": computed_count_missing_claim_versions,
        "claim_population_missing_pillars": claim_population_missing_pillars,
        "claim_list_missing_pillars": claim_list_missing_pillars,
        "invalid_pillar_profiles": invalid_pillar_profiles,
        "missing_pillar_profiles": missing_pillar_profiles,
        "required_pillar_count": len(ANALYTICAL_PILLARS),
        "computed_coverage": {
            "numerator": computed_observation_count,
            "denominator": total_observation_count,
            "percentage": computed_percentage,
            "basis": "COMPUTED_CANONICAL_OBSERVATIONS_OVER_ALL_CANONICAL_ANALYTICAL_OBSERVATIONS",
        },
        "analytics_owners": dict(sorted(owner_counts.items())) if owner_count_population_complete else None,
        "analytics_owners_population_complete": owner_count_population_complete,
        "owner_count_missing_claim_versions": owner_count_missing_claim_versions,
        "invalid_owner_counts": invalid_owner_counts,
        "verification_component_observation_count": verification_components,
        "verification_summary": verification_summary,
        "claim_version_count": optional_count(monitor.get("lower_pillar_claim_versions")),
        "materialized_claim_versions": optional_count(monitor.get("materialized_claim_versions")),
        "unresolved_claim_versions": optional_count(monitor.get("unresolved_claim_versions")),
        "claim_series_count": optional_count(monitor.get("claim_series_count")),
        "latest_observed_at": monitor.get("latest_observed_at"),
        "pillar_profiles": pillars,
        "metric_definitions": {
            "total_observation_count": "Canonical observation records supplied by Claim Operations for the selected workspace population.",
            "computed_observation_count": "Canonical observations already marked computed by their specialist producer; no computation occurs in Trust Intelligence.",
            "analytics_owners": "Producer-owned counts by TPS/DAS and any other declared specialist owner; counts are not quality rankings.",
        },
        "formula_discipline": {
            "numeric_averaging": False,
            "universal_trust_score": False,
            "browser_calculation": False,
        },
        "limitations": (
            "Analytical values remain owned by TPS/DAS and verification remains owned by TVS.",
            "Counts represent canonical observations available in Claim Operations projections; unavailable metrics are not converted to zero.",
            "Computed coverage is a population descriptor, not a measure of evidence sufficiency, validity, confidence or trustworthiness.",
        ),
    }

