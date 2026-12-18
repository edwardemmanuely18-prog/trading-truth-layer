from __future__ import annotations

"""Canonical Trust Intelligence pillar-level intelligence projection.

This module is deliberately a read-model adapter. It does not calculate TVS,
TPS or DAS results and it does not infer unsupported causal relationships.
It combines already-materialized lower-pillar state, verification context,
owned analytics and Claim Intelligence interpretation into one bounded
institutional profile for each lower pillar.
"""

from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from .analytical_projection import build_analytical_profile

from .profiles import (
    TRUST_INTELLIGENCE_PILLARS,
    PILLAR_ANALYTICS_OWNERS,
    classify_pillar_posture,
)

PILLAR_ANALYTICS_OWNER_FALLBACKS = PILLAR_ANALYTICS_OWNERS

def _record(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    return {}


def _sequence(value: Any) -> tuple[Any, ...]:
    if value is None:
        return ()
    if isinstance(value, (tuple, list, set)):
        return tuple(value)
    return (value,)


def _text(value: Any) -> str | None:
    if value is None:
        return None
    raw = getattr(value, "value", value)
    text = str(raw).strip()
    return text or None


def _as_utc_datetime(value: Any) -> datetime | None:
    """Parse a canonical timestamp for chronological workspace monitoring."""
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _chronology_timestamp(row: Mapping[str, Any]) -> datetime:
    """Return the strongest available canonical timestamp for ordering."""
    for field in (
        "effective_at",
        "created_at",
        "updated_at",
        "verified_at",
        "published_at",
        "locked_at",
        "snapshot_generated_at",
    ):
        parsed = _as_utc_datetime(row.get(field))
        if parsed is not None:
            return parsed
    return datetime.min.replace(tzinfo=timezone.utc)


def _first(mapping: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value is not None and value != "":
            return value
    return None


def _dedupe_mappings(items: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Any], ...]:
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        normalized = dict(item)
        key = "|".join(
            str(normalized.get(field) or "")
            for field in ("source", "relationship", "target", "metric", "title")
        )
        if not key.strip("|"):
            key = repr(sorted((str(k), str(v)) for k, v in normalized.items()))
        if key in seen:
            continue
        seen.add(key)
        result.append(normalized)
    return tuple(result)


def _scope_from_claim_intelligence(claim_intelligence: Mapping[str, Any]) -> dict[str, Any]:
    context = _record(claim_intelligence.get("context"))
    scope = _record(context.get("scope"))
    if not scope:
        scope = _record(claim_intelligence.get("scope"))

    result: dict[str, Any] = {}
    for key in (
        "period_start",
        "period_end",
        "as_of_date",
        "lookback_value",
        "lookback_unit",
        "freshness_requirement",
        "aggregation_level",
    ):
        if scope.get(key) is not None:
            result[key] = scope[key]

    scope_summary = _first(
        context,
        "scope_summary",
    ) or _first(claim_intelligence, "scope_summary")
    if scope_summary:
        result["summary"] = scope_summary
    return result


def _timeframe_context(
    raw: Mapping[str, Any],
    claim_intelligence: Mapping[str, Any],
    analytics: Mapping[str, Any],
    generated_at: Any = None,
) -> dict[str, Any]:
    scope = _record(raw.get("scope"))
    ci_scope = _scope_from_claim_intelligence(claim_intelligence)

    period_start = _first(scope, "period_start") or ci_scope.get("period_start")
    period_end = _first(scope, "period_end") or ci_scope.get("period_end")
    as_of = _first(scope, "as_of_date", "as_of") or ci_scope.get("as_of_date")

    observed_scope = _record(raw.get("observed_scope"))
    if not period_start:
        period_start = observed_scope.get("period_start")
    if not period_end:
        period_end = observed_scope.get("period_end")

    return {
        "period_start": period_start,
        "period_end": period_end,
        "as_of": as_of,
        "lookback_value": ci_scope.get("lookback_value"),
        "lookback_unit": ci_scope.get("lookback_unit"),
        "scope_summary": ci_scope.get("summary"),
        "snapshot_generated_at": raw.get("snapshot_generated_at") or generated_at,
        "verification_as_of": (
            raw.get("verification", {}).get("verified_at")
            if isinstance(raw.get("verification"), Mapping)
            else None
        ),
        "analytics_generated_at": analytics.get("generated_at") or generated_at,
    }


def _verification_context(raw: Mapping[str, Any]) -> dict[str, Any]:
    verification = _record(raw.get("verification"))
    component_states = _record(
        verification.get("component_states")
        or verification.get("components")
    )
    component_details = _record(
        verification.get("component_details")
    )

    score = _first(
        verification,
        "verification_score",
        "score",
        "assessed_verification_score",
    )
    maximum = _first(
        verification,
        "verification_maximum",
        "maximum",
        "assessed_verification_maximum",
    )

    return {
        "available": bool(verification.get("available")),
        "state": _text(_first(verification, "verification_state", "state")) or "NOT_AVAILABLE",
        "band": _text(_first(verification, "verification_band", "band")) or "NOT_AVAILABLE",
        "score": score,
        "maximum": maximum,
        "assessed_score": verification.get("assessed_verification_score"),
        "assessed_maximum": verification.get("assessed_verification_maximum"),
        "score_basis": verification.get("score_basis"),
        "certificate_id": verification.get("certificate_id"),
        "verified_at": verification.get("verified_at") or verification.get("generated_at"),
        "component_states": component_states,
        "component_details": component_details,
        "notes": tuple(str(item) for item in _sequence(verification.get("notes")) if str(item).strip()),
        "limitations": tuple(str(item) for item in _sequence(verification.get("limitations")) if str(item).strip()),
        "owner": "TVS",
        "basis": "TVS_VERIFICATION_CONTEXT",
    }


def _interpretation_by_metric(claim_intelligence: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    interpretations = claim_intelligence.get("analytical_interpretations") or ()
    result: dict[str, Mapping[str, Any]] = {}
    for item in _sequence(interpretations):
        if not isinstance(item, Mapping):
            continue
        metric = _text(item.get("metric"))
        if metric:
            result[metric.strip().lower()] = dict(item)
    return result


def _analytics_signals(
    raw: Mapping[str, Any],
    claim_intelligence: Mapping[str, Any],
) -> tuple[dict[str, Any], ...]:
    analytics = _record(raw.get("analytics"))
    interpretation_index = _interpretation_by_metric(claim_intelligence)
    signals: list[dict[str, Any]] = []

    for item in _sequence(analytics.get("metrics")):
        if not isinstance(item, Mapping):
            continue
        metric = _text(item.get("name") or item.get("key") or item.get("metric"))
        if not metric:
            continue
        context = _record(_record(analytics.get("metric_contexts")).get(metric))
        interpretation = interpretation_index.get(metric.lower(), {})
        state = _text(item.get("state")) or "COMPUTED"
        signals.append(
            {
                "key": metric,
                "label": _text(item.get("label") or item.get("title")) or metric.replace("_", " "),
                "owner": _text(item.get("source")) or _text(context.get("source")) or "TPS",
                "state": state,
                "value": item.get("value"),
                "unit": item.get("unit") or context.get("unit"),
                "display_unit": item.get("display_unit") or context.get("display_unit"),
                "interpretation": interpretation.get("interpretation") or context.get("interpretation"),
                "methodology": interpretation.get("calculation_basis") or context.get("calculation_basis") or context.get("methodology"),
                "timeframe": {
                    "period_start": context.get("period_start"),
                    "period_end": context.get("period_end"),
                    "scope": interpretation.get("scope") or context.get("scope"),
                },
                "evidence_refs": tuple(interpretation.get("evidence_refs") or context.get("source_evidence") or ()),
                "reasoning_refs": tuple(interpretation.get("reasoning_refs") or ()),
                "verification_refs": tuple(interpretation.get("verification_refs") or ()),
                "limitations": tuple(str(value) for value in (interpretation.get("limitations") or context.get("limitations") or ()) if str(value).strip()),
                "source_system": _text(item.get("source")) or _text(context.get("source")) or "TPS",
            }
        )

    outputs = _record(analytics.get("domain_outputs"))
    states = _record(analytics.get("domain_output_states"))
    metadata = _record(analytics.get("domain_output_metadata"))
    for key, value in outputs.items():
        context = _record(metadata.get(key))
        interpretation = interpretation_index.get(str(key).lower(), {})
        signals.append(
            {
                "key": str(key),
                "label": _text(interpretation.get("title")) or str(key).replace("_", " "),
                "owner": "DAS",
                "state": _text(states.get(key)) or "UNKNOWN",
                "value": value,
                "unit": context.get("unit"),
                "display_unit": context.get("display_unit"),
                "interpretation": interpretation.get("interpretation") or context.get("interpretation"),
                "methodology": context.get("methodology") or interpretation.get("calculation_basis"),
                "timeframe": {
                    "period_start": context.get("period_start"),
                    "period_end": context.get("period_end"),
                    "scope": interpretation.get("scope") or context.get("scope"),
                },
                "evidence_refs": tuple(interpretation.get("evidence_refs") or context.get("source_evidence") or ()),
                "reasoning_refs": tuple(interpretation.get("reasoning_refs") or ()),
                "verification_refs": tuple(interpretation.get("verification_refs") or ()),
                "limitations": tuple(str(value) for value in (interpretation.get("limitations") or context.get("limitations") or ()) if str(value).strip()),
                "source_system": "DAS",
            }
        )

    return _dedupe_mappings(signals)


def _claim_intelligence_interpretations(claim_intelligence: Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    return _dedupe_mappings(
        tuple(
            dict(item)
            for item in _sequence(claim_intelligence.get("analytical_interpretations"))
            if isinstance(item, Mapping)
        )
    )


def _claim_intelligence_relationships(claim_intelligence: Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    sources = [
        *_sequence(claim_intelligence.get("relationships")),
        *_sequence(claim_intelligence.get("claim_intelligence_relationships")),
    ]
    normalized: list[dict[str, Any]] = []
    for item in sources:
        if not isinstance(item, Mapping):
            continue
        edge = dict(item)
        edge.setdefault("basis", "CLAIM_INTELLIGENCE_RELATIONSHIP")
        normalized.append(edge)
    return _dedupe_mappings(normalized)



def _object_field(value: Any, *names: str, default: Any = None) -> Any:
    if value is None:
        return default
    if isinstance(value, Mapping):
        for name in names:
            if name in value and value[name] is not None:
                return value[name]
        return default
    for name in names:
        candidate = getattr(value, name, None)
        if candidate is not None:
            return candidate
    return default


CLAIM_TYPE_TO_PILLAR: dict[str, str] = {
    pillar: pillar for pillar in TRUST_INTELLIGENCE_PILLARS
}


def _claim_metadata(claim: Any) -> dict[str, Any]:
    specification = _object_field(claim, "specification", default={})
    identity = _object_field(specification, "identity", default={})
    lifecycle = _object_field(claim, "lifecycle", default={})
    lineage = _object_field(claim, "lineage", default={})
    claim_type = _object_field(specification, "claim_type")
    claim_type = _object_field(claim_type, "value", default=claim_type)
    # Claim identity is the primary source. Older canonical payloads can have
    # incomplete identity lineage while retaining the root/parent in the
    # canonical ClaimLineage object. Use that lineage only as a missing-field
    # fallback; never override an explicitly supplied identity value.
    identity_root = _object_field(identity, "root_claim_id")
    lineage_root = _object_field(lineage, "root_claim_id")
    identity_parent = _object_field(identity, "parent_claim_id")
    lineage_parent = _object_field(lineage, "parent_claim_id")
    identity_version = _object_field(identity, "version_number")
    lineage_version = _object_field(lineage, "version_number")
    return {
        "claim_id": _object_field(identity, "claim_id"),
        "claim_number": _object_field(identity, "claim_number"),
        "version_number": identity_version if identity_version is not None else lineage_version,
        "root_claim_id": identity_root if identity_root is not None else lineage_root,
        "parent_claim_id": identity_parent if identity_parent is not None else lineage_parent,
        # Enums must cross this read-model boundary as their canonical value,
        # not ``str(EnumMember)`` (which can include the Python enum class name).
        "version_relationship": _text(_object_field(identity, "version_relationship", default=None)),
        "name": _object_field(specification, "name"),
        "claim_type": str(claim_type).strip().upper() if claim_type is not None else None,
        "purpose": _object_field(specification, "purpose"),
        "institutional_question": _object_field(specification, "institutional_question"),
        "decision_context": _object_field(specification, "decision_context"),
        "lifecycle": _text(_object_field(lifecycle, "lifecycle", default=lifecycle)) or "UNKNOWN",
        "visibility": _text(_object_field(lifecycle, "visibility", default=None)) or "UNKNOWN",
        "mutable": _object_field(lifecycle, "mutable"),
        "terminal": _object_field(lifecycle, "terminal"),
        "claim_hash": _object_field(lineage, "claim_hash"),
        "effective_at": _object_field(claim, "effective_at"),
        "created_at": _object_field(claim, "created_at"),
        "updated_at": _object_field(claim, "updated_at"),
        "verified_at": _object_field(claim, "verified_at"),
        "published_at": _object_field(claim, "published_at"),
        "locked_at": _object_field(claim, "locked_at"),
    }


def build_workspace_claim_series_directory(
    *,
    claims: Sequence[Any],
) -> dict[str, Any]:
    """Build only stable workspace claim-series keys and population counts.

    This directory deliberately avoids constructing pillar intelligence,
    analytics, temporal state, or full claim presentation rows. Its lineage
    validation is identical to build_workspace_pillar_claim_history: a shared
    root becomes a succession series only when canonical root/revision
    relationships, unique versions, and parent ordering all validate.
    """
    metadata_rows: list[dict[str, Any]] = []
    lineage_candidates: dict[tuple[str, int], list[dict[str, Any]]] = {}
    claim_latest_version: dict[tuple[str, int], int] = {}
    lower_pillar_count = 0

    for claim in claims:
        metadata = _claim_metadata(claim)
        claim_type = str(metadata.get("claim_type") or "UNKNOWN").strip().upper()
        claim_id = metadata.get("claim_id")
        version = metadata.get("version_number")
        try:
            claim_id_i = int(claim_id) if claim_id is not None else None
            version_i = int(version) if version is not None else None
        except (TypeError, ValueError):
            claim_id_i = None
            version_i = None

        metadata_rows.append(metadata)
        if claim_type not in CLAIM_TYPE_TO_PILLAR or claim_id_i is None or version_i is None:
            continue

        lower_pillar_count += 1
        root = metadata.get("root_claim_id")
        try:
            root_id = int(root) if root is not None else claim_id_i
        except (TypeError, ValueError):
            root_id = claim_id_i

        claim_identity = (claim_type, claim_id_i)
        claim_latest_version[claim_identity] = max(
            version_i,
            claim_latest_version.get(claim_identity, 0),
        )
        lineage_candidates.setdefault((claim_type, root_id), []).append({
            "claim_id": claim_id_i,
            "version_number": version_i,
            "parent_claim_id": metadata.get("parent_claim_id"),
            "version_relationship": (
                str(metadata.get("version_relationship") or "")
                .strip().upper().replace("-", "_")
            ),
        })

    valid_lineages: set[tuple[str, int]] = set()
    latest_by_root: dict[tuple[str, int], int] = {}
    for identity, members in lineage_candidates.items():
        versions = [member["version_number"] for member in members]
        relationships = {member["version_relationship"] for member in members}
        distinct_versions = set(versions)
        has_root = bool(relationships.intersection({"ROOT", "INITIAL", "ROOT_CLAIM"}))
        has_revision = bool(relationships.intersection({"REVISION", "VERSION_OF", "VERSIONED", "REVISION_OF"}))
        claim_versions = {str(member["claim_id"]): member["version_number"] for member in members}
        parent_links_valid = all(
            member["parent_claim_id"] is None
            or (
                str(member["parent_claim_id"]) in claim_versions
                and claim_versions[str(member["parent_claim_id"])] < member["version_number"]
            )
            for member in members
            if member["version_relationship"] in {"REVISION", "VERSION_OF", "VERSIONED", "REVISION_OF"}
        )
        if (
            len(members) > 1
            and len(versions) == len(distinct_versions)
            and len(distinct_versions) > 1
            and has_root
            and has_revision
            and parent_links_valid
        ):
            valid_lineages.add(identity)

        latest_by_root[identity] = max(
            versions,
            default=0,
        )

    series_rows: dict[tuple[str, int], list[dict[str, Any]]] = {}
    pillar_counts = {pillar: 0 for pillar in TRUST_INTELLIGENCE_PILLARS}
    linked_series: set[tuple[str, int]] = set()
    independent_series: set[tuple[str, int]] = set()
    unmapped_count = 0

    for metadata in metadata_rows:
        claim_type = str(metadata.get("claim_type") or "UNKNOWN").strip().upper()
        claim_id = metadata.get("claim_id")
        version = metadata.get("version_number")
        if claim_type == "TRUST_INTELLIGENCE":
            continue
        if claim_type not in CLAIM_TYPE_TO_PILLAR:
            unmapped_count += 1
            continue
        try:
            claim_id_i = int(claim_id)
            version_i = int(version)
        except (TypeError, ValueError):
            unmapped_count += 1
            continue

        root = metadata.get("root_claim_id")
        try:
            root_id = int(root) if root is not None else claim_id_i
        except (TypeError, ValueError):
            root_id = claim_id_i
        lineage_identity = (claim_type, root_id)
        lineage_established = lineage_identity in valid_lineages
        series_id = root_id if lineage_established else claim_id_i
        pillar = CLAIM_TYPE_TO_PILLAR[claim_type]
        series_rows.setdefault((pillar, series_id), []).append({
            "claim_id": claim_id_i,
            "version_number": version_i,
            "series_id": series_id,
            "canonical_lineage_established": lineage_established,
        })
        pillar_counts[pillar] += 1
        series_key = (pillar, series_id)
        if lineage_established:
            linked_series.add(series_key)
        else:
            independent_series.add(series_key)

    per_pillar: dict[str, dict[str, int]] = {
        pillar: {
            "claim_series_count": 0,
            "linked_succession_series_count": 0,
            "independent_series_count": 0,
            "historical_version_count": 0,
        }
        for pillar in TRUST_INTELLIGENCE_PILLARS
    }
    lineage_members: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for metadata in metadata_rows:
        claim_type = str(metadata.get("claim_type") or "UNKNOWN").strip().upper()
        pillar = CLAIM_TYPE_TO_PILLAR.get(claim_type)
        if pillar is None:
            continue
        try:
            claim_id_i = int(metadata.get("claim_id"))
            version_i = int(metadata.get("version_number"))
        except (TypeError, ValueError):
            continue
        root = metadata.get("root_claim_id")
        try:
            root_id = int(root) if root is not None else claim_id_i
        except (TypeError, ValueError):
            root_id = claim_id_i
        identity = (claim_type, root_id)
        lineage_members.setdefault(identity, []).append({
            "claim_id": claim_id_i,
            "version_number": version_i,
            "lineage_established": identity in valid_lineages,
        })

    for (claim_type, _root_id), members in lineage_members.items():
        pillar = CLAIM_TYPE_TO_PILLAR[claim_type]
        stats = per_pillar[pillar]
        if members and members[0]["lineage_established"]:
            stats["claim_series_count"] += 1
            stats["linked_succession_series_count"] += 1
            stats["historical_version_count"] += max(0, len(members) - 1)
        else:
            # Without canonical root/revision continuity, each claim identity
            # remains an independent series. Multiple versions of one claim
            # still retain chronology, but do not establish succession.
            by_claim: dict[int, list[int]] = {}
            for member in members:
                by_claim.setdefault(member["claim_id"], []).append(member["version_number"])
            for versions in by_claim.values():
                stats["claim_series_count"] += 1
                stats["independent_series_count"] += 1
                stats["historical_version_count"] += max(0, len(versions) - 1)

    monitoring = {
        "total_workspace_claims": len(metadata_rows),
        "lower_pillar_claim_versions": lower_pillar_count,
        "claim_series_count": len(series_rows),
        "linked_succession_series_count": len(linked_series),
        "independent_series_count": len(independent_series),
        "unmapped_claim_count": unmapped_count,
        "pillar_counts": pillar_counts,
        "per_pillar": per_pillar,
        "population_status": "IDENTITY_DIRECTORY_COMPLETE",
        "read_mode": "CANONICAL_IDENTITY_LINEAGE_DIRECTORY",
    }
    return {
        "series_rows": series_rows,
        "monitoring": monitoring,
    }


def _increment_count(counter: dict[str, int], key: Any) -> None:
    token = str(key or "UNKNOWN").strip().upper() or "UNKNOWN"
    counter[token] = counter.get(token, 0) + 1


def _series_summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    ordered = sorted(
        (dict(row) for row in rows if isinstance(row, Mapping)),
        key=lambda row: (
            int(row.get("version_number") or 0),
            _chronology_timestamp(row),
            int(row.get("claim_id") or 0),
        ),
    )
    current = next((row for row in ordered if row.get("is_latest_version")), ordered[-1] if ordered else {})
    relationships = {
        str(row.get("version_relationship") or "").strip().upper().replace("-", "_")
        for row in ordered
    }
    version_values = [row.get("version_number") for row in ordered if row.get("version_number") is not None]
    distinct_versions = set(version_values)
    has_explicit_root = bool(relationships.intersection({"ROOT", "INITIAL", "ROOT_CLAIM"}))
    has_explicit_revision = bool(relationships.intersection({"REVISION", "VERSION_OF", "VERSIONED", "REVISION_OF"}))
    claim_ids = {str(row.get("claim_id")) for row in ordered if row.get("claim_id") is not None}
    claim_versions = {
        str(row.get("claim_id")): row.get("version_number")
        for row in ordered if row.get("claim_id") is not None
    }
    parent_links_valid = all(
        row.get("parent_claim_id") is None
        or (
            str(row.get("parent_claim_id")) in claim_ids
            and claim_versions.get(str(row.get("parent_claim_id"))) is not None
            and row.get("version_number") is not None
            and claim_versions[str(row.get("parent_claim_id"))] < row.get("version_number")
        )
        for row in ordered if str(row.get("version_relationship") or "").strip().upper().replace("-", "_") in {"REVISION", "VERSION_OF", "VERSIONED", "REVISION_OF"}
    )
    linked = (
        len(ordered) > 1
        and len(version_values) == len(distinct_versions)
        and len(distinct_versions) > 1
        and has_explicit_root
        and has_explicit_revision
        and parent_links_valid
    )
    series_chronology = _chronology_timestamp(ordered[0]) if ordered else datetime.min.replace(tzinfo=timezone.utc)
    current_chronology = _chronology_timestamp(current) if current else datetime.min.replace(tzinfo=timezone.utc)
    return {
        "series_id": current.get("series_id"),
        "claim_type": current.get("claim_type"),
        "claim_count": len(ordered),
        "version_count": len(ordered),
        "current_claim_id": current.get("claim_id"),
        "current_version_number": current.get("version_number"),
        "current_name": current.get("name"),
        "chronology_at": series_chronology.isoformat() if series_chronology != datetime.min.replace(tzinfo=timezone.utc) else None,
        "current_chronology_at": current_chronology.isoformat() if current_chronology != datetime.min.replace(tzinfo=timezone.utc) else None,
        "linked_version_lineage": linked,
        "lineage_class": "VERSION_LINEAGE" if linked else "INDEPENDENT_CLAIM_SERIES",
        "versions": tuple(ordered),
        "current": current,
    }


def _workspace_population_profile(
    *,
    pillar: str,
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    series_map: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        if row.get("canonical_lineage_established") is True:
            series_id = str(row.get("series_id") or row.get("claim_id") or "UNKNOWN")
        else:
            # An unvalidated/shared root is not a succession key. Keep the exact
            # claim/version independently inspectable rather than grouping it.
            series_id = f"CLAIM:{row.get('claim_id') or 'UNKNOWN'}:VERSION:{row.get('version_number') or 'UNKNOWN'}"
        series_map.setdefault(series_id, []).append(row)

    series_candidates = [_series_summary(items) for items in series_map.values()]
    series = tuple(
        sorted(
            series_candidates,
            key=lambda item: (
                _as_utc_datetime(item.get("chronology_at")) or datetime.min.replace(tzinfo=timezone.utc),
                str(item.get("series_id") or ""),
            ),
        )
    )
    current = tuple(row for row in rows if row.get("is_latest_version"))
    historical = tuple(row for row in rows if not row.get("is_latest_version"))

    state_distribution: dict[str, int] = {}
    verification_distribution: dict[str, int] = {}
    temporal_distribution: dict[str, int] = {}
    analytics_owner_distribution: dict[str, int] = {}
    lifecycle_distribution: dict[str, int] = {}

    analytics_current = 0
    analytics_historical = 0
    signal_total_current = 0
    signal_total_all = 0
    revalidation_current = 0
    revalidation_all = 0
    latest_observed = None

    for row in rows:
        _increment_count(lifecycle_distribution, row.get("lifecycle"))
        _increment_count(state_distribution, row.get("pillar_posture"))
        verification = _record(row.get("verification"))
        temporal = _record(row.get("temporal"))
        analytics = _record(row.get("analytics"))
        _increment_count(verification_distribution, verification.get("band") or verification.get("state"))
        _increment_count(temporal_distribution, temporal.get("current_state") or temporal.get("trend") or "NOT_ESTABLISHED")

        signal_count = int(analytics.get("signal_count") or analytics.get("domain_output_count") or 0)
        signal_total_all += signal_count
        owners = tuple(str(item).upper() for item in (analytics.get("owners") or ()) if str(item).strip())
        for owner in owners:
            _increment_count(analytics_owner_distribution, owner)
        if signal_count > 0 and row.get("is_latest_version"):
            analytics_current += 1
        if signal_count > 0 and not row.get("is_latest_version"):
            analytics_historical += 1
        if row.get("is_latest_version"):
            signal_total_current += signal_count
        if temporal.get("revalidation_required") is True:
            revalidation_all += 1
            if row.get("is_latest_version"):
                revalidation_current += 1
        observed = temporal.get("observed_at")
        if observed is not None and (latest_observed is None or str(observed) > str(latest_observed)):
            latest_observed = observed

    linked_series = sum(1 for item in series if item.get("linked_version_lineage"))
    independent_series = sum(1 for item in series if not item.get("linked_version_lineage"))

    return {
        "pillar": pillar,
        "claim_series_count": len(series),
        "current_version_count": len(current),
        "historical_version_count": len(historical),
        "linked_succession_series_count": linked_series,
        "independent_series_count": independent_series,
        "current_claim_ids": tuple(row.get("claim_id") for row in current),
        "current_series_ids": tuple(row.get("series_id") for row in series if row.get("current")),
        "state_distribution": dict(sorted(state_distribution.items())),
        "verification_distribution": dict(sorted(verification_distribution.items())),
        "temporal_distribution": dict(sorted(temporal_distribution.items())),
        "lifecycle_distribution": dict(sorted(lifecycle_distribution.items())),
        "analytics": {
            "current_claim_series_with_analytics": analytics_current,
            "historical_versions_with_analytics": analytics_historical,
            "current_claim_series_without_analytics": max(0, len(current) - analytics_current),
            "total_canonical_signals_current": signal_total_current,
            "total_canonical_signals_all_versions": signal_total_all,
            "owner_distribution": dict(sorted(analytics_owner_distribution.items())),
        },
        "temporal": {
            "current_state_distribution": dict(sorted(temporal_distribution.items())),
            "current_revalidation_required": revalidation_current,
            "all_revalidation_required": revalidation_all,
            "latest_observed_at": latest_observed,
        },
        "claim_series": series,
        "monitoring_basis": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
    }


def build_workspace_pillar_claim_history(
    *,
    claims: Sequence[Any],
    projections: Mapping[tuple[int, int], Mapping[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build workspace-wide lower-pillar claim lineage without materializing claims.

    Every canonical UCS claim version is retained in the returned pillar history.
    Snapshot/TVS/DAS/Claim Intelligence context is read only from the compact
    persisted projection. The latest version in each claim lineage is marked as
    current, while prior versions remain available for traceability.
    """
    by_pillar: dict[str, list[dict[str, Any]]] = {pillar: [] for pillar in TRUST_INTELLIGENCE_PILLARS}
    unmapped: list[dict[str, Any]] = []

    # First collect canonical identity/lifecycle data. No lower claim state is inferred.
    canonical_rows: list[tuple[dict[str, Any], Mapping[str, Any] | None, str | None]] = []
    for claim in claims:
        metadata = _claim_metadata(claim)
        claim_type = metadata.get("claim_type")
        claim_id = metadata.get("claim_id")
        version = metadata.get("version_number")
        try:
            key = (int(claim_id), int(version)) if claim_id is not None and version is not None else None
        except (TypeError, ValueError):
            key = None
        projection = projections.get(key) if key is not None else None
        canonical_rows.append((metadata, projection, claim_type))

    # Determine latest versions and separately validate whether canonical lineage
    # metadata permits a connected progression. A shared root identifier/count
    # alone is not sufficient to assert succession.
    lineage_latest: dict[tuple[str, int], int] = {}
    claim_latest_version: dict[tuple[str, int], int] = {}
    lineage_candidates: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for metadata, _, claim_type in canonical_rows:
        claim_id = metadata.get("claim_id")
        version = metadata.get("version_number")
        if claim_id is None or version is None:
            continue
        try:
            claim_id_i = int(claim_id)
            version_i = int(version)
        except (TypeError, ValueError):
            continue
        root = metadata.get("root_claim_id")
        try:
            root_id = int(root) if root is not None else claim_id_i
        except (TypeError, ValueError):
            root_id = claim_id_i
        claim_identity = (str(claim_type or "UNKNOWN"), claim_id_i)
        claim_latest_version[claim_identity] = max(version_i, claim_latest_version.get(claim_identity, 0))
        lineage_candidates.setdefault((str(claim_type or "UNKNOWN"), root_id), []).append({
            "claim_id": claim_id_i,
            "version_number": version_i,
            "parent_claim_id": metadata.get("parent_claim_id"),
            "version_relationship": str(metadata.get("version_relationship") or "").strip().upper().replace("-", "_"),
        })

    valid_lineages: set[tuple[str, int]] = set()
    for identity, members in lineage_candidates.items():
        versions = [member["version_number"] for member in members]
        relationships = {member["version_relationship"] for member in members}
        distinct_versions = set(versions)
        has_root = bool(relationships.intersection({"ROOT", "INITIAL", "ROOT_CLAIM"}))
        has_revision = bool(relationships.intersection({"REVISION", "VERSION_OF", "VERSIONED", "REVISION_OF"}))
        claim_versions = {str(member["claim_id"]): member["version_number"] for member in members}
        parent_links_valid = all(
            member["parent_claim_id"] is None
            or (
                str(member["parent_claim_id"]) in claim_versions
                and claim_versions[str(member["parent_claim_id"])] < member["version_number"]
            )
            for member in members
            if member["version_relationship"] in {"REVISION", "VERSION_OF", "VERSIONED", "REVISION_OF"}
        )
        if len(members) > 1 and len(versions) == len(distinct_versions) and len(distinct_versions) > 1 and has_root and has_revision and parent_links_valid:
            valid_lineages.add(identity)

    for metadata, _, _ in canonical_rows:
        claim_id = metadata.get("claim_id")
        version = metadata.get("version_number")
        if claim_id is None or version is None:
            continue
        try:
            claim_id_i = int(claim_id)
            version_i = int(version)
        except (TypeError, ValueError):
            continue
        root = metadata.get("root_claim_id")
        try:
            series_id = int(root) if root is not None else claim_id_i
        except (TypeError, ValueError):
            series_id = claim_id_i
        lineage_latest[(str(metadata.get("claim_type") or "UNKNOWN"), series_id)] = max(
            version_i,
            lineage_latest.get((str(metadata.get("claim_type") or "UNKNOWN"), series_id), 0),
        )

    for metadata, projection, claim_type in canonical_rows:
        pillar = CLAIM_TYPE_TO_PILLAR.get(str(claim_type or "").strip().upper())
        if pillar is None:
            unmapped.append({
                **metadata,
                "snapshot_state": "CURRENT" if projection is not None else "UNRESOLVED",
                "snapshot_id": (projection or {}).get("composite_snapshot_id") if isinstance(projection, Mapping) else None,
                "snapshot_generated_at": (projection or {}).get("generated_at") if isinstance(projection, Mapping) else None,
                "source": "CANONICAL_UCS_WORKSPACE_CLAIM_INVENTORY",
            })
            continue

        claim_id = metadata.get("claim_id")
        version = metadata.get("version_number")
        try:
            claim_id_i = int(claim_id) if claim_id is not None else None
            version_i = int(version) if version is not None else None
        except (TypeError, ValueError):
            claim_id_i = None
            version_i = None

        root = metadata.get("root_claim_id")
        try:
            root_id = int(root) if root is not None else claim_id_i
        except (TypeError, ValueError):
            root_id = claim_id_i
        lineage_identity = (str(claim_type or "UNKNOWN"), root_id)
        canonical_lineage_established = lineage_identity in valid_lineages
        series_id = root_id if canonical_lineage_established else claim_id_i
        if canonical_lineage_established:
            is_latest = bool(
                version_i is not None
                and lineage_latest.get((str(claim_type or "UNKNOWN"), root_id), version_i) == version_i
            )
        else:
            is_latest = bool(
                version_i is not None
                and claim_id_i is not None
                and claim_latest_version.get((str(claim_type or "UNKNOWN"), claim_id_i), version_i) == version_i
            )

        projection_mapping = projection if isinstance(projection, Mapping) else {}
        verification_mapping = projection_mapping.get("verification") if isinstance(projection_mapping.get("verification"), Mapping) else {}
        snapshot_state = "CURRENT" if projection else "UNRESOLVED"
        pillar_posture, dependency_health, posture_limitations = classify_pillar_posture(
            snapshot_state=snapshot_state,
            verification_state=verification_mapping.get("verification_state"),
            verification_band=verification_mapping.get("verification_band"),
        )
        raw = {
            "claim_id": claim_id_i,
            "version_number": version_i,
            "root_claim_id": series_id,
            "series_id": series_id,
            "canonical_lineage_established": canonical_lineage_established,
            "claim_type": str(claim_type or "").upper(),
            "pillar_posture": pillar_posture,
            "claim_status": metadata.get("lifecycle"),
            "lifecycle": metadata.get("lifecycle"),
            "snapshot_state": snapshot_state,
            "dependency_health": dependency_health,
            "snapshot_id": projection_mapping.get("composite_snapshot_id"),
            "snapshot_generated_at": projection_mapping.get("generated_at"),
            "verification": projection_mapping.get("verification") or {},
            "analytics": projection_mapping.get("analytics") or {},
            "performance": projection_mapping.get("performance") or {},
            "claim_intelligence": projection_mapping.get("claim_intelligence") or {},
            "analytics_available": bool((projection_mapping.get("analytics") or {}).get("available"))
                if isinstance(projection_mapping.get("analytics"), Mapping)
                else False,
            "verification_verified_at": (projection_mapping.get("verification") or {}).get("verified_at")
                if isinstance(projection_mapping.get("verification"), Mapping)
                else None,
            "revalidation_required": (
                ((projection_mapping.get("claim_intelligence") or {}).get("temporal_posture") or {}).get("revalidation_required")
                if isinstance(projection_mapping.get("claim_intelligence"), Mapping)
                and isinstance(((projection_mapping.get("claim_intelligence") or {}).get("temporal_posture") or {}).get("revalidation_required"), bool)
                else None
            ),
        }
        intelligence = build_pillar_intelligence(pillar=pillar, raw=raw)
        temporal = _record(intelligence.get("temporal"))
        verification = _record(intelligence.get("verification"))
        analytics = _record(intelligence.get("analytics"))
        timeframe = _record(intelligence.get("timeframe"))

        row = {
            **metadata,
            "pillar": pillar,
            "series_id": series_id,
            "canonical_lineage_established": canonical_lineage_established,
            "is_latest_version": is_latest,
            "snapshot_state": raw["snapshot_state"],
            "snapshot_id": raw["snapshot_id"],
            "pillar_posture": pillar_posture,
            "dependency_health": dependency_health,
            "snapshot_generated_at": raw["snapshot_generated_at"],
            "verification": verification,
            "analytics": analytics,
            "evidence": _record(intelligence.get("evidence")),
            "timeframe": timeframe,
            "temporal": temporal,
            "relationships": tuple(intelligence.get("relationships") or ()),
            "intelligence_summary": intelligence.get("intelligence_summary"),
            "claim_confidence": intelligence.get("claim_confidence"),
            "claim_verdict": intelligence.get("claim_verdict"),
            "limitations": tuple(dict.fromkeys((*posture_limitations, *(intelligence.get("limitations") or ())))),
            "source": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
        }
        by_pillar[pillar].append(row)

    for pillar in TRUST_INTELLIGENCE_PILLARS:
        by_pillar[pillar].sort(
            key=lambda row: (
                _chronology_timestamp(row),
                int(row.get("version_number") or 0),
                int(row.get("claim_id") or 0),
            )
        )

    pillar_payload: dict[str, Any] = {}
    for pillar in TRUST_INTELLIGENCE_PILLARS:
        rows = tuple(by_pillar[pillar])
        current = tuple(row for row in rows if row.get("is_latest_version"))
        population = _workspace_population_profile(pillar=pillar, rows=rows)
        pillar_payload[pillar] = {
            **population,
            "claim_count": len(rows),
            "version_count": len(rows),
            "current_claim_count": len(current),
            "claims": rows,
            "temporal_lineage": {
                "current_claims": tuple(
                    {
                        "claim_id": row.get("claim_id"),
                        "version_number": row.get("version_number"),
                        "series_id": row.get("series_id"),
                    }
                    for row in current
                ),
                "historical_versions": tuple(
                    {
                        "claim_id": row.get("claim_id"),
                        "version_number": row.get("version_number"),
                        "series_id": row.get("series_id"),
                    }
                    for row in rows
                    if not row.get("is_latest_version")
                ),
            },
        }

    all_rows = [row for rows in by_pillar.values() for row in rows]
    lifecycle_counts: dict[str, int] = {}
    revalidation_count = 0
    materialized_count = 0
    unresolved_count = 0
    latest_observed = None
    for row in all_rows:
        lifecycle = str(row.get("lifecycle") or "UNKNOWN").upper()
        lifecycle_counts[lifecycle] = lifecycle_counts.get(lifecycle, 0) + 1
        if row.get("snapshot_state") == "CURRENT":
            materialized_count += 1
        else:
            unresolved_count += 1
        if _record(row.get("temporal")).get("revalidation_required") is True:
            revalidation_count += 1
        temporal_observed = _record(row.get("temporal")).get("observed_at")
        analytics = _record(row.get("analytics"))
        profile = _record(analytics.get("analytical_profile"))
        analytical_observed = profile.get("generated_at")
        observed = temporal_observed or row.get("snapshot_generated_at") or analytical_observed
        if observed is not None and (latest_observed is None or str(observed) > str(latest_observed)):
            latest_observed = observed

    monitoring = {
        "total_workspace_claims": len(claims),
        "lower_pillar_claim_versions": len(all_rows),
        "represented_pillars": sum(1 for pillar in TRUST_INTELLIGENCE_PILLARS if pillar_payload[pillar]["claim_count"]),
        "unmapped_claim_count": len(unmapped),
        "materialized_claim_versions": materialized_count,
        "unresolved_claim_versions": unresolved_count,
        "revalidation_required_claim_versions": revalidation_count,
        "latest_observed_at": latest_observed,
        "lifecycle_distribution": lifecycle_counts,
        "pillar_counts": {pillar: pillar_payload[pillar]["claim_count"] for pillar in TRUST_INTELLIGENCE_PILLARS},
        "claim_series_count": sum(int(pillar_payload[pillar].get("claim_series_count", 0) or 0) for pillar in TRUST_INTELLIGENCE_PILLARS),
        "linked_succession_series_count": sum(int(pillar_payload[pillar].get("linked_succession_series_count", 0) or 0) for pillar in TRUST_INTELLIGENCE_PILLARS),
        "independent_series_count": sum(int(pillar_payload[pillar].get("independent_series_count", 0) or 0) for pillar in TRUST_INTELLIGENCE_PILLARS),
        "source": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
        "lineage_semantics": "Each claim lineage retains all available canonical versions; latest version is marked current and prior versions remain historical. No missing history is inferred.",
        "unmapped_claims": tuple(unmapped),
    }
    return pillar_payload, monitoring


def build_pillar_intelligence(
    *,
    pillar: str,
    raw: Mapping[str, Any],
) -> dict[str, Any]:
    pillar = str(pillar).strip().upper()
    claim_intelligence = _record(raw.get("claim_intelligence"))
    analytics = _record(raw.get("analytics"))
    verification = _verification_context(raw)
    timeframe = _timeframe_context(
        raw,
        claim_intelligence,
        analytics,
        generated_at=raw.get("snapshot_generated_at"),
    )
    interpretations = _claim_intelligence_interpretations(claim_intelligence)
    relationships = _claim_intelligence_relationships(claim_intelligence)
    signals = _analytics_signals(raw, claim_intelligence)
    analytical_profile = build_analytical_profile(raw)
    temporal_posture = _record(claim_intelligence.get("temporal_posture"))
    evidence_posture = _record(claim_intelligence.get("evidence_posture"))
    claim_intent = _record(claim_intelligence.get("intent") or claim_intelligence.get("institutional_intent"))
    # Claim Operations owns the authored freshness/revalidation policy. TI carries
    # the exact versioned object for inspection; it does not calculate freshness.
    freshness_policy = _record(claim_intent.get("freshness_policy"))
    freshness_mode = str(
        freshness_policy.get("freshness_mode") or freshness_policy.get("policy_mode") or ""
    ).strip().upper()
    freshness_basis = str(
        freshness_policy.get("freshness_basis") or freshness_policy.get("policy_basis") or ""
    ).strip().upper()
    # Dataclass defaults such as UNSPECIFIED, adaptive_monitoring=True and
    # change_sensitive=False are not proof that an owner supplied a policy.
    # Require a meaningful mode plus an authored basis or operative policy term.
    meaningful_freshness_mode = freshness_mode not in {
        "", "UNSPECIFIED", "NOT_ESTABLISHED", "NOT_SUPPLIED", "UNKNOWN", "NONE",
    }
    meaningful_freshness_basis = freshness_basis not in {
        "", "UNSPECIFIED", "NOT_ESTABLISHED", "NOT_SUPPLIED", "UNKNOWN", "NONE",
    }
    freshness_policy_supplied = bool(
        meaningful_freshness_mode
        and (
            meaningful_freshness_basis
            or freshness_policy.get("expected_freshness_seconds") is not None
            or freshness_policy.get("evidence_age_limit_seconds") is not None
            or bool(freshness_policy.get("stale_policy"))
            or bool(freshness_policy.get("event_triggers"))
            or bool(freshness_policy.get("review_conditions"))
            or bool(freshness_policy.get("revalidation_scope"))
        )
    )

    analytical_owners = tuple(dict.fromkeys(
        str(signal.get("owner"))
        for signal in signals
        if str(signal.get("owner") or "").strip()
    ))
    profile_owners = tuple(
        str(owner).upper()
        for owner in _record(analytical_profile.get("owners"))
        if str(owner).strip()
    )
    if profile_owners:
        analytical_owners = tuple(dict.fromkeys((*analytical_owners, *profile_owners)))
    if not analytical_owners:
        analytical_owners = PILLAR_ANALYTICS_OWNER_FALLBACKS.get(pillar, ("DAS",))

    return {
        "pillar": pillar,
        "state": {
            "posture": raw.get("pillar_posture") or raw.get("posture"),
            "snapshot_state": raw.get("snapshot_state"),
            "lifecycle": raw.get("claim_status") or raw.get("lifecycle"),
            "dependency_health": raw.get("dependency_health"),
        },
        "verification": verification,
        "analytics": {
            "available": bool(
                raw.get("analytics_available")
                or raw.get("analytics_materialized")
                or analytics.get("available")
                or int(analytical_profile.get("observation_count") or 0) > 0
            ),
            "signal_count": len(signals),
            "owners": analytical_owners,
            "signals": signals,
            "interpretations": interpretations,
            "summary": claim_intelligence.get("intelligence_summary"),
            "families": tuple(analytics.get("analytics_families") or ()),
            "limitations": tuple(str(item) for item in (analytics.get("limitations") or ()) if str(item).strip()),
            # Compact analytical intelligence contract. Underlying TPS/DAS values
            # remain owned by their engines; this is a TI read-model projection.
            "analytical_profile": analytical_profile,
            "source_metric_inventory": _record(analytics.get("source_metric_inventory")),
            "source_metric_inventory_status": (
                str(_record(analytics.get("source_metric_inventory")).get("status") or "NOT_YET_MATERIALIZED").upper()
            ),
        },
        "evidence": {
            # Claim Intelligence / Evidence Registry owns these source-evidence
            # posture fields. TI carries them without converting analytics coverage
            # into evidence coverage or inventing a presence state.
            "evidence_quality": evidence_posture.get("evidence_quality"),
            "evidence_quality_supplied": evidence_posture.get("evidence_quality_supplied") is True,
            "registered_objects": evidence_posture.get("registered_objects"),
            "registered_objects_supplied": evidence_posture.get("registered_objects_supplied") is True,
            "mapped_objects": evidence_posture.get("mapped_objects"),
            "mapped_objects_supplied": evidence_posture.get("mapped_objects_supplied") is True,
            "eligible_objects": evidence_posture.get("eligible_objects"),
            "eligible_objects_supplied": evidence_posture.get("eligible_objects_supplied") is True,
            "mapped_excluded_objects": evidence_posture.get("mapped_excluded_objects"),
            "mapped_excluded_objects_supplied": evidence_posture.get("mapped_excluded_objects_supplied") is True,
            "unmapped_objects": evidence_posture.get("unmapped_objects"),
            "required_coverage": evidence_posture.get("required_coverage"),
            "required_coverage_supplied": evidence_posture.get("required_coverage_supplied") is True,
            "evidence_class_coverage": evidence_posture.get("evidence_class_coverage"),
            "eligible_object_ratio": evidence_posture.get("eligible_object_ratio"),
            "evidence_type_counts": evidence_posture.get("evidence_type_counts"),
            "evidence_type_counts_supplied": evidence_posture.get("evidence_type_counts_supplied") is True,
            "observed_classes": evidence_posture.get("observed_classes"),
            "required_requirement_count": evidence_posture.get("required_requirement_count"),
            "required_requirement_count_supplied": evidence_posture.get("required_requirement_count_supplied") is True,
            "matched_required_requirement_count": evidence_posture.get("matched_required_requirement_count"),
            "matched_required_requirement_count_supplied": evidence_posture.get("matched_required_requirement_count_supplied") is True,
            "missing_required_requirement_count": evidence_posture.get("missing_required_requirement_count"),
            "missing_required_requirement_count_supplied": evidence_posture.get("missing_required_requirement_count_supplied") is True,
            "population_invariants": evidence_posture.get("population_invariants"),
            "coverage_basis": evidence_posture.get("coverage_basis"),
            "evidence_population_supplied": evidence_posture.get("evidence_population_supplied") is True,
            "limitations": tuple(str(item) for item in (evidence_posture.get("limitations") or ()) if str(item).strip()),
        },
        "timeframe": timeframe,
        "freshness": {
            "policy": dict(freshness_policy),
            "policy_status": "ESTABLISHED" if freshness_policy_supplied else "NOT_ESTABLISHED",
            "policy_owner": "CLAIM_OPERATIONS / UCS",
            "policy_source": "VERSIONED_CLAIM_INTELLIGENCE_PROFILE" if freshness_policy_supplied else "NOT_SUPPLIED",
            "evaluation_authority": "CLAIM_OPERATIONS / UCS",
            "ti_evaluation_status": "NOT_PERFORMED",
        },
        "temporal": {
            "current_state": temporal_posture.get("current_state") or raw.get("temporal_state"),
            "prior_state": temporal_posture.get("prior_state"),
            "stability": temporal_posture.get("stability"),
            "trend": temporal_posture.get("trend"),
            "revalidation_required": (
                True
                if temporal_posture.get("revalidation_required") is True or raw.get("revalidation_required") is True
                else False
                if temporal_posture.get("revalidation_required") is False or raw.get("revalidation_required") is False
                else None
            ),
            "reasons": tuple(str(item) for item in (temporal_posture.get("reasons") or ()) if str(item).strip()),
        },
        "relationships": relationships,
        "intelligence_summary": claim_intelligence.get("intelligence_summary"),
        "claim_confidence": claim_intelligence.get("confidence"),
        "claim_verdict": claim_intelligence.get("institutional_verdict"),
        "limitations": tuple(dict.fromkeys(
            [
                *[str(item) for item in (raw.get("limitations") or ()) if str(item).strip()],
                *[str(item) for item in (verification.get("limitations") or ()) if str(item).strip()],
                *[str(item) for item in (analytics.get("limitations") or ()) if str(item).strip()],
                *[str(item) for item in (claim_intelligence.get("limitations") or ()) if str(item).strip()],
            ]
        )),
        "source": "CANONICAL_UCS_TRUST_INTELLIGENCE_PILLAR_INTELLIGENCE",
        "owners": {
            "verification": "TVS",
            "analytics": tuple(analytical_owners),
            "temporal": "TEMPORAL_TRUST",
            "evidence": "TES",
        },
    }


def build_pillar_intelligence_map(
    pillar_states: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for pillar in TRUST_INTELLIGENCE_PILLARS:
        raw = pillar_states.get(pillar) or {}
        result[pillar] = build_pillar_intelligence(pillar=pillar, raw=raw)
    return result


def build_relationships(
    pillar_intelligence: Mapping[str, Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    relationships: list[dict[str, Any]] = []
    for pillar, profile in pillar_intelligence.items():
        verification = _record(profile.get("verification"))
        analytics = _record(profile.get("analytics"))
        temporal = _record(profile.get("temporal"))
        timeframe = _record(profile.get("timeframe"))
        source = f"PILLAR:{pillar}"

        relationships.append({
            "source": source,
            "relationship": "VERIFIED_BY",
            "target": "TVS",
            "direction": "FORWARD",
            "state": verification.get("state"),
            "basis": "TVS_VERIFICATION_CONTEXT",
            "verification_basis": tuple(
                ref for ref in (f"TVS:{verification.get('state')}",) if ref
            ),
            "timeframe": timeframe,
            "interpretation": "TVS supplies the claim-specific verification context for this pillar.",
            "generated_at": timeframe.get("verification_as_of"),
        })

        owners = tuple(analytics.get("owners") or ())
        if "TPS" in owners:
            relationships.append({
                "source": source,
                "relationship": "ANALYZED_BY",
                "target": "TPS",
                "direction": "FORWARD",
                "state": "COMPUTED" if analytics.get("available") else "UNAVAILABLE",
                "basis": "TPS_CLAIM_SCOPED_OUTPUT",
                "analytics_basis": tuple(
                    signal.get("key")
                    for signal in analytics.get("signals") or ()
                    if signal.get("owner") == "TPS"
                ),
                "timeframe": timeframe,
                "interpretation": "TPS supplies trading-performance outputs where the pillar requires them.",
                "generated_at": timeframe.get("analytics_generated_at"),
            })
        if "DAS" in owners:
            relationships.append({
                "source": source,
                "relationship": "ANALYZED_BY",
                "target": "DAS",
                "direction": "FORWARD",
                "state": "COMPUTED" if analytics.get("available") else "UNAVAILABLE",
                "basis": "DAS_DOMAIN_ANALYTICS_OUTPUT",
                "analytics_basis": tuple(
                    signal.get("key")
                    for signal in analytics.get("signals") or ()
                    if signal.get("owner") == "DAS"
                ),
                "timeframe": timeframe,
                "interpretation": "DAS supplies claim-scoped domain analytics without changing the underlying source truth.",
                "generated_at": timeframe.get("analytics_generated_at"),
            })

        relationships.append({
            "source": source,
            "relationship": "MONITORED_BY",
            "target": "TEMPORAL_TRUST",
            "direction": "FORWARD",
            "state": "REVALIDATION_REQUIRED" if temporal.get("revalidation_required") else "CURRENT",
            "basis": "TEMPORAL_TRUST_STATE_CONTEXT",
            "timeframe": timeframe,
            "affected_pillars": (pillar,),
            "interpretation": "Temporal Trust owns current/prior state, material change and revalidation context.",
            "generated_at": timeframe.get("snapshot_generated_at"),
        })

        for relationship in profile.get("relationships") or ():
            item = dict(relationship)
            item["pillar"] = pillar
            relationships.append(item)

    return _dedupe_mappings(relationships)


__all__ = [
    "PILLAR_ANALYTICS_OWNER_FALLBACKS",
    "build_pillar_intelligence",
    "build_pillar_intelligence_map",
    "build_relationships",
]
