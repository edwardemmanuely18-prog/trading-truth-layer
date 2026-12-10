from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Any, Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class TemporalValidationError(ValueError):
    pass


RECORD_TYPES = frozenset({
    "OBSERVED_EVENT", "SOURCE_OBSERVATION", "ACQUISITION_ACTIVITY",
    "REGISTRY_ACTIVITY", "CALCULATED_METRIC", "FINDING_REFERENCE",
})
EPISTEMIC_SUPPORT = frozenset({
    "OBSERVED_IN_SOURCE", "CALCULATED", "CORROBORATED", "INFERRED", "NOT_ESTABLISHED",
})
EVIDENCE_CONDITIONS = frozenset({
    "COMPLETE_FOR_SCOPE", "PARTIAL", "GAP", "CONFLICT", "STALE",
    "REVISED_SUPERSEDED", "UNAVAILABLE",
})
PROCESSING_LIFECYCLES = frozenset({
    "DETECTED", "ATTEMPTED", "ACQUIRED", "NORMALIZED", "REGISTERED",
    "ANALYZED", "FAILED", "SUPERSEDED",
})
TIME_PRECISIONS = frozenset({"EXACT", "DATE_ONLY", "ESTIMATED", "UNKNOWN"})
WINDOW_TYPES = frozenset({"PRE_EVENT", "DURING_EVENT", "POST_EVENT"})
STRATEGY_PHASES = frozenset({"PRE_SURVIVAL", "SURVIVAL", "POST_SURVIVAL"})
RECONSTRUCTION_TYPES = frozenset({"OBSERVED", "INFERRED", "ESTIMATED", "RECONSTRUCTED", "UNRESOLVED"})
KNOWLEDGE_BASES = frozenset({"INSTITUTIONAL_ACQUISITION", "PUBLIC_RELEASE"})
CUTOFF_GRANULARITIES = frozenset({"INSTANT", "DAY"})

# These reference attributes are intentionally narrow. Full artifacts, raw payloads,
# account identifiers, tickets/deals, credentials and untyped source blobs are not accepted.
_REFERENCE_KEYS = frozenset({"domain", "object_type", "canonical_id", "version", "snapshot_id"})
_SAFE_CONTEXT_KEYS = frozenset({
    "calendar_code", "event_category", "market_scope_code", "dimension_code",
    "methodology_name", "methodology_version", "engine_version", "time_source",
    "source_timezone", "availability_basis", "revision_number", "source_hash",
})


def require_aware(value: datetime | None, field: str, *, required: bool = False) -> datetime | None:
    if value is None:
        if required:
            raise TemporalValidationError(f"{field} is required")
        return None
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise TemporalValidationError(f"{field} must include an explicit timezone offset")
    return value.astimezone(timezone.utc)


def parse_aware_datetime(value: Any) -> datetime | None:
    """Parse a source timestamp only when its timezone is explicit; never assume local time."""
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def parse_explicit_publication_timestamp(metadata: Mapping[str, Any] | None) -> datetime | None:
    """Return only a declared public-release timestamp; calculation time is not publication time."""
    if not isinstance(metadata, Mapping):
        return None
    for key in ("publicly_released_at", "public_release_at", "published_at"):
        parsed = parse_aware_datetime(metadata.get(key))
        if parsed is not None:
            return parsed
    return None


def normalize_timezone(value: str) -> str:
    zone = str(value or "").strip()
    if not zone:
        raise TemporalValidationError("An IANA timezone is required")
    try:
        ZoneInfo(zone)
    except ZoneInfoNotFoundError as exc:
        raise TemporalValidationError(f"Unknown IANA timezone: {zone}") from exc
    return zone


def normalize_canonical_reference(value: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TemporalValidationError("canonical_reference must be an object")
    unknown = set(value) - _REFERENCE_KEYS
    if unknown:
        raise TemporalValidationError(
            "canonical_reference contains unsupported attributes: " + ", ".join(sorted(unknown))
        )
    result = {key: value.get(key) for key in _REFERENCE_KEYS if value.get(key) is not None}
    for key in ("domain", "object_type", "canonical_id"):
        if not isinstance(result.get(key), str) or not result[key].strip():
            raise TemporalValidationError(f"canonical_reference.{key} is required")
        result[key] = result[key].strip()
        maximum = {"domain": 64, "object_type": 64, "canonical_id": 256}[key]
        if len(result[key]) > maximum:
            raise TemporalValidationError(f"canonical_reference.{key} exceeds {maximum} characters")
    for key in ("version", "snapshot_id"):
        if key in result:
            if not isinstance(result[key], (str, int)) or not str(result[key]).strip():
                raise TemporalValidationError(f"canonical_reference.{key} must be a non-empty string or integer")
            result[key] = str(result[key]).strip()
            maximum = 128 if key == "version" else 256
            if len(result[key]) > maximum:
                raise TemporalValidationError(f"canonical_reference.{key} exceeds {maximum} characters")
    return result


def normalize_safe_context(value: Mapping[str, Any] | None) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise TemporalValidationError("safe_context must be an object")
    unknown = set(value) - _SAFE_CONTEXT_KEYS
    if unknown:
        raise TemporalValidationError(
            "safe_context contains unsupported attributes: " + ", ".join(sorted(unknown))
        )
    result: dict[str, Any] = {}
    for key, item in value.items():
        if item is None:
            continue
        if not isinstance(item, (str, int, float, bool)):
            raise TemporalValidationError(f"safe_context.{key} must be scalar")
        if isinstance(item, str) and len(item) > 256:
            raise TemporalValidationError(f"safe_context.{key} is too long")
        result[key] = item
    return result


def normalize_temporal_record(payload: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise TemporalValidationError("Temporal record payload must be an object")
    record_type = str(payload.get("record_type") or "").strip().upper()
    if record_type not in RECORD_TYPES:
        raise TemporalValidationError("Unsupported temporal record_type")
    epistemic = str(payload.get("epistemic_support") or "NOT_ESTABLISHED").strip().upper()
    if epistemic not in EPISTEMIC_SUPPORT:
        raise TemporalValidationError("Unsupported epistemic_support")
    condition = str(payload.get("evidence_condition") or "PARTIAL").strip().upper()
    if condition not in EVIDENCE_CONDITIONS:
        raise TemporalValidationError("Unsupported evidence_condition")
    processing = str(payload.get("processing_lifecycle") or "DETECTED").strip().upper()
    if processing not in PROCESSING_LIFECYCLES:
        raise TemporalValidationError("Unsupported processing_lifecycle")
    precision = str(payload.get("event_time_precision") or "UNKNOWN").strip().upper()
    if precision not in TIME_PRECISIONS:
        raise TemporalValidationError("Unsupported event_time_precision")
    source_reference = normalize_canonical_reference(payload.get("canonical_reference") or {})
    timezone_name = normalize_timezone(str(payload.get("source_timezone") or "UTC"))

    times = {
        "event_occurred_at": require_aware(payload.get("event_occurred_at"), "event_occurred_at"),
        "effective_from": require_aware(payload.get("effective_from"), "effective_from"),
        "effective_to": require_aware(payload.get("effective_to"), "effective_to"),
        "source_published_at": require_aware(payload.get("source_published_at"), "source_published_at"),
        "source_as_of_at": require_aware(payload.get("source_as_of_at"), "source_as_of_at"),
        "acquired_at": require_aware(payload.get("acquired_at"), "acquired_at"),
        "registered_at": require_aware(payload.get("registered_at"), "registered_at"),
        "processed_at": require_aware(payload.get("processed_at"), "processed_at"),
        "analyzed_at": require_aware(payload.get("analyzed_at"), "analyzed_at"),
    }
    date_fields = {}
    for field in ("observation_period_start", "observation_period_end", "source_vintage_date"):
        item = payload.get(field)
        if isinstance(item, datetime):
            raise TemporalValidationError(f"{field} must be a calendar date, not a datetime")
        if item is not None and not isinstance(item, date):
            try:
                item = date.fromisoformat(str(item))
            except (TypeError, ValueError) as exc:
                raise TemporalValidationError(f"{field} must be an ISO date") from exc
        date_fields[field] = item
    if times["effective_from"] and times["effective_to"] and times["effective_from"] >= times["effective_to"]:
        raise TemporalValidationError("effective_from must be earlier than effective_to")
    if date_fields["observation_period_start"] and date_fields["observation_period_end"]:
        if date_fields["observation_period_start"] > date_fields["observation_period_end"]:
            raise TemporalValidationError("observation_period_start must not exceed observation_period_end")
    if not any(times.values()) and not any(date_fields.values()):
        raise TemporalValidationError("At least one source-supported temporal value is required")
    if precision == "EXACT" and times["event_occurred_at"] is None and not times["effective_from"]:
        raise TemporalValidationError("EXACT precision requires event_occurred_at or effective_from")
    if precision == "DATE_ONLY" and not (date_fields["observation_period_start"] or date_fields["source_vintage_date"]):
        raise TemporalValidationError("DATE_ONLY precision requires an observation or vintage date")
    if record_type == "OBSERVED_EVENT" and epistemic not in {"OBSERVED_IN_SOURCE", "CORROBORATED", "NOT_ESTABLISHED"}:
        raise TemporalValidationError("An observed event cannot be labelled calculated or inferred; use a reconstruction artifact")

    title = str(payload.get("title") or "").strip()
    description = str(payload.get("description") or "").strip()
    source_domain = str(payload.get("source_domain") or source_reference["domain"]).strip().upper()
    source_event_id = payload.get("source_event_id")
    if source_event_id is not None:
        source_event_id = str(source_event_id).strip()
        if not source_event_id:
            source_event_id = None
    supersedes_record_id = payload.get("supersedes_record_id")
    if supersedes_record_id is not None:
        supersedes_record_id = str(supersedes_record_id).strip()
        if not supersedes_record_id or len(supersedes_record_id) > 256:
            raise TemporalValidationError("supersedes_record_id must be a non-empty identifier of at most 256 characters")
    idempotency_key = str(payload.get("idempotency_key") or "").strip()
    if len(title) < 4 or len(title) > 240:
        raise TemporalValidationError("title must contain between 4 and 240 characters")
    if len(description) > 4000:
        raise TemporalValidationError("description cannot exceed 4000 characters")
    if len(idempotency_key) < 8 or len(idempotency_key) > 256:
        raise TemporalValidationError("idempotency_key must contain 8 to 256 characters")
    if source_event_id is not None and len(source_event_id) > 256:
        raise TemporalValidationError("source_event_id must be a string of at most 256 characters")
    if len(source_domain) > 96 or not source_domain:
        raise TemporalValidationError("source_domain must contain between 1 and 96 characters")

    return {
        "record_type": record_type,
        "title": title,
        "description": description,
        "source_domain": source_domain,
        "source_event_id": source_event_id,
        "canonical_reference": source_reference,
        "source_timezone": timezone_name,
        "event_time_precision": precision,
        "epistemic_support": epistemic,
        "evidence_condition": condition,
        "processing_lifecycle": processing,
        "event_occurred_at": times["event_occurred_at"],
        "effective_from": times["effective_from"],
        "effective_to": times["effective_to"],
        "observation_period_start": date_fields["observation_period_start"],
        "observation_period_end": date_fields["observation_period_end"],
        "source_published_at": times["source_published_at"],
        "source_as_of_at": times["source_as_of_at"],
        "source_vintage_date": date_fields["source_vintage_date"],
        "acquired_at": times["acquired_at"],
        "registered_at": times["registered_at"],
        "processed_at": times["processed_at"],
        "analyzed_at": times["analyzed_at"],
        "safe_context": normalize_safe_context(payload.get("safe_context")),
        "supersedes_record_id": supersedes_record_id,
        "idempotency_key": idempotency_key,
    }


def normalize_windows(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw = payload.get("windows")
    if not isinstance(raw, list) or not raw or len(raw) > 3:
        raise TemporalValidationError("windows must contain one to three pre/during/post windows")
    normalized = []
    seen = set()
    for item in raw:
        if not isinstance(item, Mapping):
            raise TemporalValidationError("Each temporal window must be an object")
        kind = str(item.get("window_type") or "").strip().upper()
        if kind not in WINDOW_TYPES or kind in seen:
            raise TemporalValidationError("Each window_type must be unique and one of PRE_EVENT, DURING_EVENT, POST_EVENT")
        seen.add(kind)
        start = require_aware(item.get("starts_at"), f"{kind}.starts_at", required=True)
        end = require_aware(item.get("ends_at"), f"{kind}.ends_at", required=True)
        if start >= end:
            raise TemporalValidationError(f"{kind} starts_at must be earlier than ends_at")
        zone = normalize_timezone(str(item.get("timezone") or "UTC"))
        calendar_code = str(item.get("calendar_code") or "UTC_24X7").strip().upper()
        method_name = str(item.get("methodology_name") or "").strip()
        method_version = str(item.get("methodology_version") or "").strip()
        if len(calendar_code) > 48 or len(method_name) < 2 or len(method_name) > 200 or len(method_version) < 1 or len(method_version) > 96:
            raise TemporalValidationError("Every temporal window requires bounded calendar and methodology identifiers")
        normalized.append({
            "window_type": kind, "starts_at": start, "ends_at": end,
            "timezone": zone, "calendar_code": calendar_code,
            "methodology_name": method_name, "methodology_version": method_version,
            "allow_overlap": bool(item.get("allow_overlap", False)),
            "overlap_reason": str(item.get("overlap_reason") or "").strip() or None,
        })
    # A single episode's PRE/DURING/POST windows must be ordered and non-overlapping
    # unless every overlap participant expressly declares an explained overlap.
    normalized.sort(key=lambda row: row["starts_at"])
    for previous, current in zip(normalized, normalized[1:]):
        if current["starts_at"] < previous["ends_at"]:
            if not (previous["allow_overlap"] and current["allow_overlap"] and previous["overlap_reason"] and current["overlap_reason"]):
                raise TemporalValidationError("Overlapping episode windows require explicit allow_overlap and rationale on both windows")
    return normalized


def normalize_strategy_segment(payload: Mapping[str, Any]) -> dict[str, Any]:
    phase = str(payload.get("phase") or "").strip().upper()
    if phase not in STRATEGY_PHASES:
        raise TemporalValidationError("Strategy lifecycle phase must be PRE_SURVIVAL, SURVIVAL or POST_SURVIVAL")
    subject = normalize_canonical_reference(payload.get("strategy_reference") or {})
    if subject["domain"].upper() not in {"CLAIM_OPERATIONS", "EVIDENCE_REGISTRY", "INSTITUTIONAL_PROFILE", "STRATEGY_REGISTRY"}:
        raise TemporalValidationError("Strategy reference must point to an approved canonical strategy/subject domain")
    start = require_aware(payload.get("starts_at"), "starts_at", required=True)
    end = require_aware(payload.get("ends_at"), "ends_at")
    if end and start >= end:
        raise TemporalValidationError("Strategy lifecycle starts_at must be earlier than ends_at")
    zone = normalize_timezone(str(payload.get("timezone") or "UTC"))
    method_name = str(payload.get("methodology_name") or "").strip()
    method_version = str(payload.get("methodology_version") or "").strip()
    rationale = str(payload.get("rationale") or "").strip()
    if len(method_name) < 2 or len(method_version) < 1 or len(rationale) < 12:
        raise TemporalValidationError("Strategy lifecycle segments require method name/version and rationale")
    epistemic = str(payload.get("epistemic_support") or "NOT_ESTABLISHED").strip().upper()
    if epistemic not in EPISTEMIC_SUPPORT:
        raise TemporalValidationError("Unsupported strategy lifecycle epistemic_support")
    limitations = payload.get("limitations") or []
    if not isinstance(limitations, list) or len(limitations) > 50:
        raise TemporalValidationError("Strategy lifecycle limitations must be a list of at most 50 items")
    if any(not str(item).strip() for item in limitations):
        raise TemporalValidationError("Strategy lifecycle limitations cannot contain empty entries")
    return {
        "phase": phase, "strategy_reference": subject, "starts_at": start, "ends_at": end,
        "timezone": zone, "methodology_name": method_name,
        "methodology_version": method_version, "rationale": rationale,
        "epistemic_support": epistemic,
        "limitations": [str(x).strip()[:1000] for x in limitations],
    }


def normalize_reconstruction(payload: Mapping[str, Any]) -> dict[str, Any]:
    kind = str(payload.get("reconstruction_type") or "").strip().upper()
    if kind not in RECONSTRUCTION_TYPES:
        raise TemporalValidationError("Unsupported reconstruction_type")
    statement = str(payload.get("statement") or "").strip()
    method_name = str(payload.get("methodology_name") or "").strip()
    method_version = str(payload.get("methodology_version") or "").strip()
    assumptions = payload.get("assumptions") or []
    limitations = payload.get("limitations") or []
    support_refs = payload.get("supporting_temporal_record_ids") or []
    if len(statement) < 12 or len(statement) > 8000:
        raise TemporalValidationError("Reconstruction statement must contain 12 to 8000 characters")
    if len(method_name) < 2 or len(method_version) < 1:
        raise TemporalValidationError("Reconstruction methodology name and version are required")
    if kind in {"INFERRED", "ESTIMATED", "RECONSTRUCTED"} and not assumptions:
        raise TemporalValidationError("Inferred, estimated and reconstructed artifacts must disclose assumptions")
    if kind in {"INFERRED", "ESTIMATED", "RECONSTRUCTED", "UNRESOLVED"} and not limitations:
        raise TemporalValidationError("Non-directly-observed reconstruction artifacts must disclose limitations")
    if not isinstance(assumptions, list) or len(assumptions) > 100:
        raise TemporalValidationError("assumptions must be a list of at most 100 items")
    if not isinstance(limitations, list) or len(limitations) > 100:
        raise TemporalValidationError("limitations must be a list of at most 100 items")
    if not isinstance(support_refs, list) or len(support_refs) > 250:
        raise TemporalValidationError("supporting_temporal_record_ids must be a list of at most 250 items")
    if len(set(map(str, support_refs))) != len(support_refs):
        raise TemporalValidationError("supporting_temporal_record_ids cannot contain duplicates")
    epistemic = str(payload.get("epistemic_support") or "NOT_ESTABLISHED").upper()
    condition = str(payload.get("evidence_condition") or "PARTIAL").upper()
    if epistemic not in EPISTEMIC_SUPPORT:
        raise TemporalValidationError("Unsupported reconstruction epistemic_support")
    if condition not in EVIDENCE_CONDITIONS:
        raise TemporalValidationError("Unsupported reconstruction evidence_condition")
    if kind == "OBSERVED" and epistemic == "INFERRED":
        raise TemporalValidationError("OBSERVED reconstructions cannot be labelled INFERRED")
    if kind == "UNRESOLVED" and epistemic not in {"NOT_ESTABLISHED", "INFERRED"}:
        raise TemporalValidationError("UNRESOLVED reconstructions must use NOT_ESTABLISHED or INFERRED support")
    if any(not str(x).strip() for x in assumptions + limitations):
        raise TemporalValidationError("Assumptions and limitations cannot contain empty entries")
    return {
        "reconstruction_type": kind, "statement": statement,
        "methodology_name": method_name, "methodology_version": method_version,
        "assumptions": [str(x).strip()[:2000] for x in assumptions],
        "limitations": [str(x).strip()[:2000] for x in limitations],
        "uncertainty_statement": str(payload.get("uncertainty_statement") or "").strip()[:4000],
        "supporting_temporal_record_ids": [str(x) for x in support_refs],
        "epistemic_support": epistemic,
        "evidence_condition": condition,
    }


def normalize_replay_request(payload: Mapping[str, Any]) -> dict[str, Any]:
    cutoff = payload.get("as_of_cutoff")
    if not isinstance(cutoff, datetime) or cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise TemporalValidationError("as_of_cutoff must include an explicit timezone offset")
    zone_name = normalize_timezone(str(payload.get("cutoff_timezone") or ""))
    granularity = str(payload.get("cutoff_granularity") or "INSTANT").strip().upper()
    if granularity not in CUTOFF_GRANULARITIES:
        raise TemporalValidationError("cutoff_granularity must be INSTANT or DAY")
    basis = str(payload.get("knowledge_basis") or "INSTITUTIONAL_ACQUISITION").strip().upper()
    if basis not in KNOWLEDGE_BASES:
        raise TemporalValidationError("knowledge_basis must be INSTITUTIONAL_ACQUISITION or PUBLIC_RELEASE")
    record_ids = payload.get("temporal_record_ids") or []
    evidence_ids = payload.get("evidence_link_ids") or []
    market_ids = payload.get("market_observation_ids") or []
    state_ids = payload.get("market_state_snapshot_ids") or []
    analytics_ids = payload.get("market_analytics_result_ids") or []
    for name, values in (("temporal_record_ids", record_ids), ("evidence_link_ids", evidence_ids),
                         ("market_observation_ids", market_ids), ("market_state_snapshot_ids", state_ids),
                         ("market_analytics_result_ids", analytics_ids)):
        if not isinstance(values, list) or len(values) > 500:
            raise TemporalValidationError(f"{name} must be a list of at most 500 identifiers")
        if len(set(map(str, values))) != len(values):
            raise TemporalValidationError(f"{name} cannot contain duplicate identifiers")
        if any(value is None or not str(value).strip() for value in values):
            raise TemporalValidationError(f"{name} cannot contain empty identifiers")
    if not any((record_ids, evidence_ids, market_ids, state_ids, analytics_ids)):
        raise TemporalValidationError("Historical replay requires at least one explicitly selected input")
    market_context_snapshot_id = payload.get("market_context_snapshot_id")
    if any((market_ids, state_ids, analytics_ids)) and not market_context_snapshot_id:
        raise TemporalValidationError("Market Environment inputs require an exact case-linked market_context_snapshot_id")
    try:
        market_ids = [int(x) for x in market_ids]
        analytics_ids = [int(x) for x in analytics_ids]
    except (TypeError, ValueError) as exc:
        raise TemporalValidationError("Market observation and analytics result identifiers must be integers") from exc
    if any(x <= 0 for x in market_ids + analytics_ids):
        raise TemporalValidationError("Market observation and analytics result identifiers must be positive")
    method_name = str(payload.get("methodology_name") or "IIS_TEMPORAL_AS_OF_REPLAY").strip()
    method_version = str(payload.get("methodology_version") or "1.0.0").strip()
    if not method_name or len(method_name) > 200 or not method_version or len(method_version) > 96:
        raise TemporalValidationError("Replay methodology name/version is invalid")
    return {
        "as_of_cutoff": cutoff.astimezone(timezone.utc),
        "cutoff_timezone": zone_name,
        "cutoff_granularity": granularity,
        "knowledge_basis": basis,
        "temporal_record_ids": [str(x) for x in record_ids],
        "evidence_link_ids": [str(x) for x in evidence_ids],
        "market_observation_ids": [int(x) for x in market_ids],
        "market_state_snapshot_ids": [str(x) for x in state_ids],
        "market_analytics_result_ids": [int(x) for x in analytics_ids],
        "market_context_snapshot_id": str(market_context_snapshot_id) if market_context_snapshot_id else None,
        "methodology_name": method_name,
        "methodology_version": method_version,
    }


def effective_cutoff_utc(cutoff: datetime, zone_name: str, granularity: str) -> datetime:
    zone = ZoneInfo(zone_name)
    local = cutoff.astimezone(zone)
    if granularity == "DAY":
        local = datetime.combine(local.date(), time.max, tzinfo=zone)
    return local.astimezone(timezone.utc)


def classify_availability(
    *, knowledge_basis: str, cutoff: datetime, cutoff_granularity: str,
    cutoff_timezone: str, source_published_at: datetime | None = None,
    source_vintage_date: date | None = None, acquired_at: datetime | None = None,
    registered_at: datetime | None = None, ingested_at: datetime | None = None,
    availability_basis: str | None = None,
) -> dict[str, Any]:
    """Conservative knowledge-time classification; event time alone never proves availability."""
    limit = effective_cutoff_utc(cutoff, cutoff_timezone, cutoff_granularity)
    basis = str(availability_basis or "UNKNOWN").upper()
    if knowledge_basis == "INSTITUTIONAL_ACQUISITION":
        candidates = [
            ("ACQUIRED_AT", require_aware(acquired_at, "acquired_at")),
            ("REGISTERED_AT", require_aware(registered_at, "registered_at")),
            ("PLATFORM_INGESTED_AT", require_aware(ingested_at, "ingested_at")),
        ]
        available = [(label, stamp) for label, stamp in candidates if stamp is not None]
        if not available:
            return {"eligibility": "UNRESOLVED", "reason": "NO_INSTITUTIONAL_AVAILABILITY_TIMESTAMP", "available_at": None, "precision": "UNKNOWN"}
        label, stamp = min(available, key=lambda item: item[1])
        if stamp > limit:
            return {"eligibility": "NOT_YET_AVAILABLE", "reason": f"{label}_AFTER_CUTOFF", "available_at": stamp.isoformat(), "precision": "EXACT"}
        return {"eligibility": "ELIGIBLE", "reason": label, "available_at": stamp.isoformat(), "precision": "EXACT"}

    published = require_aware(source_published_at, "source_published_at")
    if published is not None:
        if published > limit:
            return {"eligibility": "NOT_YET_AVAILABLE", "reason": "SOURCE_PUBLICATION_AFTER_CUTOFF", "available_at": published.isoformat(), "precision": "EXACT"}
        return {"eligibility": "ELIGIBLE", "reason": "SOURCE_PUBLICATION_TIMESTAMP", "available_at": published.isoformat(), "precision": "EXACT"}
    if basis == "SOURCE_VINTAGE" and source_vintage_date is not None:
        if cutoff_granularity != "DAY":
            return {"eligibility": "UNRESOLVED", "reason": "DATE_ONLY_VINTAGE_CANNOT_PROVE_INTRADAY_AVAILABILITY", "available_at": source_vintage_date.isoformat(), "precision": "DATE_ONLY"}
        cutoff_date = cutoff.astimezone(ZoneInfo(cutoff_timezone)).date()
        if source_vintage_date > cutoff_date:
            return {"eligibility": "NOT_YET_AVAILABLE", "reason": "SOURCE_VINTAGE_AFTER_CUTOFF_DATE", "available_at": source_vintage_date.isoformat(), "precision": "DATE_ONLY"}
        return {"eligibility": "ELIGIBLE_DATE_PRECISION", "reason": "SOURCE_VINTAGE_DATE_ONLY", "available_at": source_vintage_date.isoformat(), "precision": "DATE_ONLY"}
    if basis in {"OBSERVATION_DATE_ONLY", "OBSERVATION_DATE_ONLY_LICENSED"}:
        return {"eligibility": "UNRESOLVED", "reason": "OBSERVATION_PERIOD_IS_NOT_A_PUBLICATION_TIMESTAMP", "available_at": None, "precision": "DATE_ONLY"}
    return {"eligibility": "UNRESOLVED", "reason": "UNKNOWN_SOURCE_AVAILABILITY_BASIS", "available_at": None, "precision": "UNKNOWN"}


__all__ = [
    "TemporalValidationError", "RECORD_TYPES", "EPISTEMIC_SUPPORT", "EVIDENCE_CONDITIONS",
    "PROCESSING_LIFECYCLES", "TIME_PRECISIONS", "WINDOW_TYPES", "STRATEGY_PHASES",
    "RECONSTRUCTION_TYPES", "KNOWLEDGE_BASES", "CUTOFF_GRANULARITIES",
    "normalize_temporal_record", "normalize_windows", "normalize_strategy_segment", "parse_aware_datetime",
    "parse_explicit_publication_timestamp",
    "normalize_reconstruction", "normalize_replay_request", "classify_availability",
    "effective_cutoff_utc", "normalize_canonical_reference", "normalize_safe_context",
]
