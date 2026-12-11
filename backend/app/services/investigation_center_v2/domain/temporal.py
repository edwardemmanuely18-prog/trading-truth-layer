from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping


class TemporalReconstructionConflict(RuntimeError):
    pass


def temporal_event_projection(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Expand independent time semantics without coercing date-only values to instants."""
    fields = (
        ("event_occurred_at", "EVENT_CHRONOLOGY", "EVENT_OCCURRED", "INSTANT"),
        ("effective_from", "EVENT_CHRONOLOGY", "EFFECTIVE_FROM", "INSTANT"),
        ("effective_to", "EVENT_CHRONOLOGY", "EFFECTIVE_TO", "INSTANT"),
        ("observation_period_start", "OBSERVATION_PERIOD", "OBSERVATION_PERIOD_START", "DATE"),
        ("observation_period_end", "OBSERVATION_PERIOD", "OBSERVATION_PERIOD_END", "DATE"),
        ("source_published_at", "EVIDENCE_LIFECYCLE", "SOURCE_PUBLISHED", "INSTANT"),
        ("source_as_of_at", "EVIDENCE_LIFECYCLE", "SOURCE_AS_OF", "INSTANT"),
        ("source_vintage_date", "EVIDENCE_LIFECYCLE", "SOURCE_VINTAGE", "DATE"),
        ("acquired_at", "EVIDENCE_LIFECYCLE", "ACQUIRED", "INSTANT"),
        ("registered_at", "EVIDENCE_LIFECYCLE", "REGISTERED", "INSTANT"),
        ("processed_at", "EVIDENCE_LIFECYCLE", "PROCESSED", "INSTANT"),
        ("analyzed_at", "EVIDENCE_LIFECYCLE", "ANALYZED", "INSTANT"),
    )
    result = []
    for field, construct, event_type, expected_kind in fields:
        value = record.get(field)
        if value is None:
            continue
        is_date_only = expected_kind == "DATE" or (hasattr(value, "year") and not hasattr(value, "hour"))
        precision = "DATE_ONLY" if is_date_only else str(record.get("event_time_precision") or "EXACT")
        result.append({
            "temporal_construct": construct,
            "record_type": str(record.get("record_type") or "UNKNOWN"),
            "temporal_event_type": event_type,
            "temporal_value": value.isoformat() if hasattr(value, "isoformat") else str(value),
            "occurred_at": None if is_date_only else (value.isoformat() if hasattr(value, "isoformat") else str(value)),
            "time_precision": precision,
            "source_record_id": record.get("temporal_record_id"),
            "canonical_reference": record.get("canonical_reference_json") or {},
            "epistemic_support": record.get("epistemic_support"),
            "evidence_condition": record.get("evidence_condition"),
            "processing_lifecycle": record.get("processing_lifecycle"),
        })
    return result


def replay_status(items: list[Mapping[str, Any]]) -> tuple[str, dict[str, int]]:
    counts = {
        "ELIGIBLE": sum(1 for item in items if str(item.get("eligibility")) == "ELIGIBLE"),
        "ELIGIBLE_DATE_PRECISION": sum(1 for item in items if str(item.get("eligibility")) == "ELIGIBLE_DATE_PRECISION"),
        "NOT_YET_AVAILABLE": sum(1 for item in items if str(item.get("eligibility")) == "NOT_YET_AVAILABLE"),
        "UNRESOLVED": sum(1 for item in items if str(item.get("eligibility")) == "UNRESOLVED"),
        "NOT_POINT_IN_TIME_ELIGIBLE": sum(1 for item in items if str(item.get("eligibility")) == "NOT_POINT_IN_TIME_ELIGIBLE"),
        "SUPERSEDED_BY_LATER_ELIGIBLE_VINTAGE": sum(1 for item in items if str(item.get("eligibility")) == "SUPERSEDED_BY_LATER_ELIGIBLE_VINTAGE"),
    }
    eligible = counts["ELIGIBLE"] + counts["ELIGIBLE_DATE_PRECISION"]
    excluded = counts["NOT_YET_AVAILABLE"] + counts["NOT_POINT_IN_TIME_ELIGIBLE"] + counts["SUPERSEDED_BY_LATER_ELIGIBLE_VINTAGE"]
    if eligible == len(items) and counts["ELIGIBLE_DATE_PRECISION"] == 0:
        status = "ELIGIBLE_FOR_SELECTED_INPUTS"
    elif eligible:
        status = "PARTIAL_FOR_SELECTED_INPUTS"
    elif counts["UNRESOLVED"]:
        status = "INDETERMINATE"
    else:
        status = "NO_SELECTED_INPUTS_ELIGIBLE"
    return status, counts


__all__ = ["TemporalReconstructionConflict", "temporal_event_projection", "replay_status"]
