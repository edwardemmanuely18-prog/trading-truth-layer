from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from .models import TIPillarState

SUBDOMAIN_ID = "TI-01"
SUBDOMAIN_NAME = "Cross-Pillar State Reconstruction"
OWNER = "TRUST_INTELLIGENCE"


def _record(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _analytical_profile(value: Any) -> dict[str, Any]:
    intelligence = _record(value)
    analytics = _record(intelligence.get("analytics"))
    return _record(analytics.get("analytical_profile"))


def _workspace_analytical_profile(
    monitoring: Mapping[str, Any],
    *,
    pillar: str,
    claim_id: Any,
    version_number: Any,
) -> dict[str, Any]:
    """Return the already-materialized analytical profile for one canonical claim.

    This is a transport fallback only. It does not calculate analytics; it reuses
    the compact workspace pillar history already supplied by Claim Operations.
    """
    profiles = _record(monitoring.get("pillar_intelligence"))
    pillar_profile = _record(profiles.get(pillar))
    claims = pillar_profile.get("claims")
    if not isinstance(claims, (list, tuple)):
        return {}

    try:
        target_claim_id = int(claim_id) if claim_id is not None else None
    except (TypeError, ValueError):
        target_claim_id = None
    try:
        target_version = int(version_number) if version_number is not None else None
    except (TypeError, ValueError):
        target_version = None

    candidates = [
        row for row in claims
        if isinstance(row, Mapping)
        and (target_claim_id is None or row.get("claim_id") == target_claim_id)
        and (target_version is None or row.get("version_number") == target_version)
    ]
    if not candidates and target_claim_id is not None:
        candidates = [
            row for row in claims
            if isinstance(row, Mapping) and row.get("claim_id") == target_claim_id
        ]
    if not candidates:
        candidates = [row for row in claims if isinstance(row, Mapping) and row.get("is_latest_version")]
    if not candidates:
        return {}

    candidate = candidates[0]
    analytics = _record(candidate.get("analytics"))
    return _record(analytics.get("analytical_profile"))


def build_continuity_projection(
    pillar_profiles: Mapping[str, Any] | None,
    monitoring: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Build the bounded continuous cross-pillar read model from workspace projections.

    This is a read-model transformation only. It preserves canonical claim-series
    identity and explicit version lineage, and it never infers succession across
    independent claim roots.
    """
    profiles = pillar_profiles if isinstance(pillar_profiles, Mapping) else {}
    monitor = monitoring if isinstance(monitoring, Mapping) else {}
    pillar_rows: list[dict[str, Any]] = []
    observation_count = 0

    def timestamp_for(row: Mapping[str, Any]) -> tuple[Any, str]:
        temporal = row.get("temporal")
        if isinstance(temporal, Mapping):
            value = temporal.get("observed_at")
            if value is not None and str(value).strip():
                return value, "TEMPORAL_TRUST_OBSERVED_AT"
        # Claim lifecycle and snapshot timestamps are deliberately not promoted
        # to source-observation time. They are carried in separate fields below.
        return None, "NOT_SUPPLIED"

    def _timestamp_order(value: Any) -> float:
        if value is None or not str(value).strip():
            return float("-inf")
        try:
            parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except (TypeError, ValueError, OverflowError):
            return float("-inf")

    def record_timestamp_for(row: Mapping[str, Any]) -> tuple[Any, str]:
        # These are claim-record lifecycle/effective timestamps, not evidence
        # observation timestamps. Select the latest supplied field and retain
        # its exact basis for display and audit.
        candidates = (
            (row.get("effective_at"), "CLAIM_EFFECTIVE_AT"),
            (row.get("created_at"), "CLAIM_CREATED_AT"),
            (row.get("updated_at"), "CLAIM_UPDATED_AT"),
            (row.get("verified_at"), "CLAIM_VERIFIED_AT"),
            (row.get("published_at"), "CLAIM_PUBLISHED_AT"),
            (row.get("locked_at"), "CLAIM_LOCKED_AT"),
        )
        supplied = [(value, basis) for value, basis in candidates if value is not None and str(value).strip()]
        if not supplied:
            return None, "NOT_SUPPLIED"
        return max(supplied, key=lambda item: _timestamp_order(item[0]))

    for pillar, profile in profiles.items():
        if not isinstance(profile, Mapping):
            continue
        series_rows = profile.get("claim_series")
        if not isinstance(series_rows, (list, tuple)):
            continue
        compact_series: list[dict[str, Any]] = []
        for series in series_rows:
            if not isinstance(series, Mapping):
                continue
            points: list[dict[str, Any]] = []
            versions = series.get("versions")
            if not isinstance(versions, (list, tuple)):
                continue
            linked = bool(series.get("linked_version_lineage") is True)
            lineage_class = str(series.get("lineage_class") or ("VERSION_LINEAGE" if linked else "INDEPENDENT_CLAIM_SERIES"))
            for row in versions:
                if not isinstance(row, Mapping):
                    continue
                ts, timestamp_basis = timestamp_for(row)
                record_ts, record_timestamp_basis = record_timestamp_for(row)
                state = str(row.get("pillar_posture") or row.get("claim_verdict") or "NOT_ESTABLISHED").strip().upper()
                snapshot_state = str(row.get("snapshot_state") or "UNRESOLVED").strip().upper()
                point = {
                    "timestamp": ts,
                    "timestamp_basis": timestamp_basis,
                    "observation_timestamp": ts,
                    "record_timestamp": record_ts,
                    "record_timestamp_basis": record_timestamp_basis,
                    "claim_effective_at": row.get("effective_at"),
                    "claim_created_at": row.get("created_at"),
                    "claim_updated_at": row.get("updated_at"),
                    "claim_verified_at": row.get("verified_at"),
                    "claim_published_at": row.get("published_at"),
                    "claim_locked_at": row.get("locked_at"),
                    "projection_generated_at": row.get("snapshot_generated_at"),
                    "state": state,
                    "series_id": row.get("series_id") or series.get("series_id"),
                    "claim_id": row.get("claim_id"),
                    "version_number": row.get("version_number"),
                    "claim_name": row.get("name"),
                    "claim_type": row.get("claim_type"),
                    "lifecycle": row.get("lifecycle"),
                    "current": bool(row.get("is_latest_version")),
                    "historical": not bool(row.get("is_latest_version")),
                    "lineage_class": lineage_class,
                    "canonical_lineage_established": linked,
                    "version_relationship": row.get("version_relationship"),
                    "connected": linked,
                    "snapshot_id": row.get("snapshot_id"),
                    "snapshot_state": snapshot_state,
                    "resolution_status": str(
                        row.get("resolution_status")
                        or ("MATERIALIZED" if snapshot_state == "CURRENT" else "UNRESOLVED")
                    ),
                    "resolution_reason": row.get("resolution_reason") or row.get("snapshot_resolution_reason"),
                    "source": row.get("source") or "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
                    "owner": "TRUST_INTELLIGENCE",
                }
                points.append(point)
            points.sort(key=lambda item: (str(item.get("timestamp") or ""), int(item.get("version_number") or 0), int(item.get("claim_id") or 0)))
            if points:
                latest_record_point = max(
                    points,
                    key=lambda item: _timestamp_order(item.get("record_timestamp")),
                )
                latest_observation_point = max(
                    (item for item in points if item.get("observation_timestamp") not in (None, "")),
                    key=lambda item: _timestamp_order(item.get("observation_timestamp")),
                    default={},
                )
                latest_snapshot_point = max(
                    (item for item in points if item.get("projection_generated_at") not in (None, "")),
                    key=lambda item: _timestamp_order(item.get("projection_generated_at")),
                    default={},
                )
                compact_series.append({
                    "series_id": series.get("series_id"),
                    "lineage_class": lineage_class,
                    "canonical_lineage_established": linked,
                    "connected": linked,
                    "latest_record_at": latest_record_point.get("record_timestamp"),
                    "latest_record_timestamp_basis": latest_record_point.get("record_timestamp_basis") or "NOT_SUPPLIED",
                    "latest_observed_at": latest_observation_point.get("observation_timestamp"),
                    "latest_snapshot_generated_at": latest_snapshot_point.get("projection_generated_at"),
                    "observation_count": len(points),
                    "current_observation_count": sum(1 for point in points if point.get("current")),
                    "historical_observation_count": sum(1 for point in points if point.get("historical")),
                    "materialized_observation_count": sum(1 for point in points if point.get("snapshot_state") == "CURRENT"),
                    "unresolved_observation_count": sum(1 for point in points if point.get("snapshot_state") != "CURRENT"),
                    "points": tuple(points),
                })
                observation_count += len(points)
        if compact_series:
            pillar_points = [point for item in compact_series for point in item.get("points", ()) if isinstance(point, Mapping)]
            latest_pillar_record = max(
                pillar_points,
                key=lambda item: _timestamp_order(item.get("record_timestamp")),
                default={},
            )
            latest_pillar_observation = max(
                (item for item in pillar_points if item.get("observation_timestamp") not in (None, "")),
                key=lambda item: _timestamp_order(item.get("observation_timestamp")),
                default={},
            )
            latest_pillar_snapshot = max(
                (item for item in pillar_points if item.get("projection_generated_at") not in (None, "")),
                key=lambda item: _timestamp_order(item.get("projection_generated_at")),
                default={},
            )
            pillar_rows.append({
                "pillar": pillar,
                "label": profile.get("pillar") or pillar,
                "latest_record_at": latest_pillar_record.get("record_timestamp"),
                "latest_record_timestamp_basis": latest_pillar_record.get("record_timestamp_basis") or "NOT_SUPPLIED",
                "latest_observed_at": latest_pillar_observation.get("observation_timestamp"),
                "latest_snapshot_generated_at": latest_pillar_snapshot.get("projection_generated_at"),
                "observation_count": sum(int(item.get("observation_count") or 0) for item in compact_series),
                "series_count": len(compact_series),
                "current_observation_count": sum(int(item.get("current_observation_count") or 0) for item in compact_series),
                "historical_observation_count": sum(int(item.get("historical_observation_count") or 0) for item in compact_series),
                "materialized_observation_count": sum(int(item.get("materialized_observation_count") or 0) for item in compact_series),
                "unresolved_observation_count": sum(int(item.get("unresolved_observation_count") or 0) for item in compact_series),
                "current_version_count": sum(int(item.get("current_observation_count") or 0) for item in compact_series),
                "historical_version_count": sum(int(item.get("historical_observation_count") or 0) for item in compact_series),
                "series": tuple(compact_series),
                "points": tuple(point for series in compact_series for point in series.get("points", ())),
                "unresolved_records": tuple(
                    point for series in compact_series for point in series.get("points", ())
                    if point.get("snapshot_state") != "CURRENT"
                ),
            })

    unresolved_records = tuple(
        point
        for pillar_row in pillar_rows
        for point in pillar_row.get("unresolved_records", ())
        if isinstance(point, Mapping)
    )
    all_points = [
        point
        for pillar_row in pillar_rows
        for point in pillar_row.get("points", ())
        if isinstance(point, Mapping)
    ]
    latest_source_observation_point = max(
        (point for point in all_points if point.get("observation_timestamp") not in (None, "")),
        key=lambda point: _timestamp_order(point.get("observation_timestamp")),
        default={},
    )
    latest_record_point = max(
        (point for point in all_points if point.get("record_timestamp") not in (None, "")),
        key=lambda point: _timestamp_order(point.get("record_timestamp")),
        default={},
    )
    latest_snapshot_point = max(
        (point for point in all_points if point.get("projection_generated_at") not in (None, "")),
        key=lambda point: _timestamp_order(point.get("projection_generated_at")),
        default={},
    )
    latest_source_observation = latest_source_observation_point.get("observation_timestamp")
    return {
        "basis": "CANONICAL_UCS_WORKSPACE_CLAIM_SERIES_AND_VERSION_OBSERVATIONS",
        "semantic": "PILLAR_TRUST_STATE_EVOLUTION",
        "observation_count": observation_count,
        "current_observation_count": sum(int(item.get("current_observation_count") or 0) for item in pillar_rows),
        "historical_observation_count": sum(int(item.get("historical_observation_count") or 0) for item in pillar_rows),
        "unresolved_record_count": len(unresolved_records),
        "unresolved_records": unresolved_records,
        "claim_version_count": int(monitor.get("lower_pillar_claim_versions") or 0),
        "materialized_claim_versions": int(monitor.get("materialized_claim_versions") or 0),
        "unresolved_claim_versions": int(monitor.get("unresolved_claim_versions") or 0),
        "claim_series_count": int(monitor.get("claim_series_count") or 0),
        "linked_succession_series_count": int(monitor.get("linked_succession_series_count") or 0),
        "independent_series_count": int(monitor.get("independent_series_count") or 0),
        # The workspace monitoring field may represent a snapshot refresh in
        # older projections. Derive this label only from source-owned temporal
        # observations carried by the point records above.
        "latest_observed_at": latest_source_observation,
        "latest_record_at": latest_record_point.get("record_timestamp"),
        "latest_record_timestamp_basis": latest_record_point.get("record_timestamp_basis") or "NOT_SUPPLIED",
        "latest_snapshot_generated_at": latest_snapshot_point.get("projection_generated_at"),
        "pillars": tuple(pillar_rows),
        "limitations": (
            "Independent claim roots remain separate observations; succession is asserted only where canonical version linkage exists.",
            "Missing timestamps or states are omitted rather than inferred.",
        ),
    }


def project(
    pillar_states: Sequence[TIPillarState],
    pillar_relationships: Sequence[Mapping[str, Any]] = (),
    *,
    dependency_graph: Mapping[str, Any] | None = None,
    continuity_graph: Mapping[str, Any] | None = None,
    workspace_monitoring: Mapping[str, Any] | None = None,
    coverage_profile: Mapping[str, Any] | None = None,
    generated_at: Any = None,
) -> dict[str, Any]:
    """Expose the canonical eleven-pillar reconstruction without recalculation.

    V17 keeps TI-01 authoritative but makes the read model more complete for an
    elite subdomain surface: state-distribution context, the canonical TI ->
    pillar dependency graph, and projection timestamp are exposed directly.
    None of these values are calculated in the browser.
    """
    monitoring = workspace_monitoring if isinstance(workspace_monitoring, Mapping) else {}
    continuity = continuity_graph if isinstance(continuity_graph, Mapping) else {}

    rows = tuple(
        {
            "pillar": item.pillar,
            "claim_id": item.claim_id,
            "version_number": item.version_number,
            "lifecycle": item.lifecycle,
            "snapshot_id": item.snapshot_id,
            "snapshot_generated_at": item.snapshot_generated_at,
            "snapshot_state": item.snapshot_state,
            "verification_state": item.verification_state,
            "verification_band": item.verification_band,
            "certificate_id": item.certificate_id,
            "verified_at": item.verified_at,
            "analytics_materialized": item.analytics_materialized,
            "dependency_health": item.dependency_health,
            "pillar_posture": item.pillar_posture,
            "analytics_state": item.analytics_state,
            # Legacy freshness_state is derived from snapshot availability in
            # the resolver. Keep it for backward compatibility but expose the
            # semantics explicitly so consumers do not present it as source
            # freshness or as canonical dependency health.
            "freshness_state": item.freshness_state,
            "source_freshness_state": (
                _record(item.intelligence).get("source_freshness_state")
                or _record(item.intelligence).get("freshness_policy_state")
            ),
            "projection_availability": item.snapshot_state,
            "dependency_state": item.dependency_state,
            "coverage_state": item.coverage_state,
            "authority_state": item.authority_state,
            "revalidation_state": item.revalidation_state,
            "provenance": dict(item.provenance),
            "limitations": item.limitations,
            "source": item.source,
            "intelligence": dict(item.intelligence),
            "analytical_profile": (
                _analytical_profile(item.intelligence)
                or _workspace_analytical_profile(
                    monitoring,
                    pillar=item.pillar,
                    claim_id=item.claim_id,
                    version_number=item.version_number,
                )
            ),
            "analytical_summary": {},
        }
        for item in pillar_states
    )

    rows = tuple(
        {
            **row,
            "analytical_summary": {
                "observation_count": int(_record(row.get("analytical_profile")).get("observation_count") or 0),
                "computed_observation_count": int(_record(row.get("analytical_profile")).get("computed_observation_count") or 0),
                "owners": dict(_record(row.get("analytical_profile")).get("owners") or {}),
                "analytical_coverage_ratio": _record(row.get("analytical_profile")).get("analytical_coverage_ratio"),
            },
        }
        for row in rows
    )

    # Keep reliance limitations attached to the canonical pillar/claim/version
    # projection that supplied them. Do not flatten away the source context.
    reliance_limitation_register: list[dict[str, Any]] = []
    for row in rows:
        provenance = _record(row.get("provenance"))
        raw_limitations = row.get("limitations")
        if not isinstance(raw_limitations, (list, tuple)):
            raw_limitations = (raw_limitations,) if raw_limitations not in (None, "") else ()
        for limitation in raw_limitations:
            if isinstance(limitation, Mapping):
                detail = dict(limitation)
                text = str(detail.get("limitation") or detail.get("description") or detail.get("message") or "").strip()
            else:
                detail = {}
                text = str(limitation or "").strip()
            if not text:
                continue
            reliance_limitation_register.append({
                **detail,
                "pillar": row.get("pillar"),
                "claim_id": row.get("claim_id"),
                "version_number": row.get("version_number"),
                "snapshot_id": row.get("snapshot_id"),
                "limitation": text,
                "projection_source": row.get("source"),
                "source_system": provenance.get("source_system"),
                "source_owner": detail.get("source_owner") or provenance.get("limitation_owner"),
            })

    posture_values = [str(item.get("pillar_posture") or "").upper() for item in rows]
    developing = sum(value == "DEVELOPING" for value in posture_values)
    limited = sum(value in {"LIMITED", "LIMITED_OR_CONDITIONAL"} for value in posture_values)
    unavailable = sum(value in {"UNAVAILABLE", "MISSING", "PROJECTION_ERROR", "UNRESOLVED"} for value in posture_values)
    insufficient = sum(value == "INSUFFICIENT" for value in posture_values)
    established = sum(value == "ESTABLISHED" for value in posture_values)
    not_established = sum(value == "NOT_ESTABLISHED" for value in posture_values)

    verification_values = [str(item.get("verification_band") or item.get("verification_state") or "NOT_ESTABLISHED").upper() for item in rows]
    trusted_verification = sum(value in {"TRUSTED", "VERIFIED", "STRONG", "ACCEPTABLE"} for value in verification_values)
    established_verification = sum(value == "ESTABLISHED" for value in verification_values)
    developing_verification = sum(value in {"DEVELOPING", "REVIEW", "PENDING", "ESTABLISHMENT_READY"} for value in verification_values)
    limited_verification = sum(value in {"LIMITED", "LIMITED_OR_CONDITIONAL", "CONDITIONAL"} for value in verification_values)
    insufficient_verification = sum(value in {"BLOCKED", "INCONCLUSIVE", "INSUFFICIENT"} for value in verification_values)
    constrained_pillars = tuple(
        row["pillar"]
        for row in rows
        if str(row.get("pillar_posture") or "").upper()
        in {"LIMITED", "LIMITED_OR_CONDITIONAL", "INSUFFICIENT", "UNAVAILABLE", "MISSING", "PROJECTION_ERROR", "UNRESOLVED"}
    )

    graph = dict(dependency_graph) if isinstance(dependency_graph, Mapping) else {}

    def timestamp_order(value: Any) -> float:
        if value is None or not str(value).strip():
            return float("-inf")
        try:
            parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except (TypeError, ValueError, OverflowError):
            return float("-inf")

    # Compact continuous-state read model. This is intentionally derived from the
    # existing canonical workspace claim/version evolution projection rather than
    # re-reading bundles or inferring succession in the browser.
    compact_pillar_series: list[dict[str, Any]] = []
    for pillar_record in continuity.get("series") or ():
        if not isinstance(pillar_record, Mapping):
            continue
        compact_points: list[dict[str, Any]] = []
        for point in pillar_record.get("points") or ():
            if not isinstance(point, Mapping):
                continue
            compact_points.append({
                "timestamp": point.get("timestamp"),
                "timestamp_basis": point.get("timestamp_basis") or "NOT_SUPPLIED",
                "observation_timestamp": point.get("observation_timestamp"),
                "timestamp_basis": point.get("timestamp_basis") or "NOT_SUPPLIED",
                # Claim-record chronology is deliberately separate from a
                # source/evidence observation timestamp.
                "record_timestamp": point.get("record_timestamp"),
                "record_timestamp_basis": point.get("record_timestamp_basis") or "NOT_SUPPLIED",
                "claim_effective_at": point.get("claim_effective_at"),
                "claim_created_at": point.get("claim_created_at"),
                "claim_updated_at": point.get("claim_updated_at"),
                "claim_verified_at": point.get("claim_verified_at"),
                "claim_published_at": point.get("claim_published_at"),
                "claim_locked_at": point.get("claim_locked_at"),
                "projection_generated_at": point.get("projection_generated_at"),
                "state": point.get("state"),
                "series_id": point.get("series_id"),
                "claim_id": point.get("claim_id"),
                "version_number": point.get("version_number"),
                "claim_name": point.get("claim_name"),
                "claim_type": point.get("claim_type"),
                "lifecycle": point.get("lifecycle"),
                "current": bool(point.get("current")),
                "historical": bool(point.get("historical")),
                "lineage_class": point.get("lineage_class") or "INDEPENDENT_CLAIM_SERIES",
                "canonical_lineage_established": bool(point.get("canonical_lineage_established")),
                "version_relationship": point.get("version_relationship"),
                "connected": bool(point.get("connected")),
                "snapshot_id": point.get("snapshot_id"),
                "snapshot_state": point.get("snapshot_state"),
                "resolution_status": point.get("resolution_status"),
                "resolution_reason": point.get("resolution_reason"),
                "source": point.get("source") or "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
                "owner": point.get("owner") or OWNER,
            })
        compact_points.sort(key=lambda item: (str(item.get("timestamp") or ""), int(item.get("version_number") or 0), int(item.get("claim_id") or 0)))
        if compact_points:
            compact_pillar_series.append({
                "pillar": pillar_record.get("pillar"),
                "label": pillar_record.get("label"),
                "series_count": int(pillar_record.get("series_count") or 0),
                "observation_count": len(compact_points),
                "current_observation_count": sum(1 for item in compact_points if item.get("current")),
                "historical_observation_count": sum(1 for item in compact_points if item.get("historical")),
                "current_version_count": sum(1 for item in compact_points if item.get("current")),
                "historical_version_count": sum(1 for item in compact_points if item.get("historical")),
                "materialized_observation_count": sum(1 for item in compact_points if str(item.get("snapshot_state") or "").upper() == "CURRENT"),
                "unresolved_observation_count": sum(1 for item in compact_points if str(item.get("snapshot_state") or "").upper() != "CURRENT"),
                "unresolved_records": tuple(item for item in compact_points if str(item.get("snapshot_state") or "").upper() != "CURRENT"),
                "latest_record_at": pillar_record.get("latest_record_at"),
                "latest_record_timestamp_basis": pillar_record.get("latest_record_timestamp_basis") or "NOT_SUPPLIED",
                "latest_observed_at": pillar_record.get("latest_observed_at"),
                "latest_snapshot_generated_at": pillar_record.get("latest_snapshot_generated_at"),
                "points": tuple(compact_points),
            })

    # Some callers supply the already-aggregated continuity projection, while
    # others supply only the canonical per-pillar series records. In the latter
    # case derive the summary timestamps from those records/points without
    # promoting snapshot or claim-record chronology to observation time.
    all_compact_points = [
        point
        for pillar_record in compact_pillar_series
        for point in pillar_record.get("points", ())
        if isinstance(point, Mapping)
    ]
    latest_compact_record_point = max(
        (point for point in all_compact_points if point.get("record_timestamp") not in (None, "")),
        key=lambda point: timestamp_order(point.get("record_timestamp")),
        default={},
    )
    latest_compact_observation_point = max(
        (point for point in all_compact_points if point.get("observation_timestamp") not in (None, "")),
        key=lambda point: timestamp_order(point.get("observation_timestamp")),
        default={},
    )
    latest_compact_snapshot_point = max(
        (point for point in all_compact_points if point.get("projection_generated_at") not in (None, "")),
        key=lambda point: timestamp_order(point.get("projection_generated_at")),
        default={},
    )
    latest_compact_record_series = max(
        (item for item in compact_pillar_series if item.get("latest_record_at") not in (None, "")),
        key=lambda item: timestamp_order(item.get("latest_record_at")),
        default={},
    )
    latest_compact_snapshot_series = max(
        (item for item in compact_pillar_series if item.get("latest_snapshot_generated_at") not in (None, "")),
        key=lambda item: timestamp_order(item.get("latest_snapshot_generated_at")),
        default={},
    )
    latest_record_at = continuity.get("latest_record_at") or latest_compact_record_series.get("latest_record_at") or latest_compact_record_point.get("record_timestamp")
    latest_record_basis = continuity.get("latest_record_timestamp_basis") or latest_compact_record_series.get("latest_record_timestamp_basis") or latest_compact_record_point.get("record_timestamp_basis") or "NOT_SUPPLIED"
    latest_observed_at = continuity.get("latest_observed_at") or latest_compact_observation_point.get("observation_timestamp")
    latest_snapshot_generated_at = continuity.get("latest_snapshot_generated_at") or latest_compact_snapshot_series.get("latest_snapshot_generated_at") or latest_compact_snapshot_point.get("projection_generated_at")

    analytical_summary_by_pillar: dict[str, Any] = {}
    for item in pillar_states:
        intelligence = _record(item.intelligence)
        profile = (
            _analytical_profile(intelligence)
            or _workspace_analytical_profile(
                monitoring,
                pillar=item.pillar,
                claim_id=item.claim_id,
                version_number=item.version_number,
            )
        )
        analytical_summary_by_pillar[item.pillar] = {
            "pillar": item.pillar,
            "observation_count": int(profile.get("observation_count") or 0),
            "computed_observation_count": int(profile.get("computed_observation_count") or 0),
            "owners": dict(profile.get("owners") or {}),
            "analytical_coverage_ratio": profile.get("analytical_coverage_ratio"),
            "verification": dict(profile.get("verification") or {}),
        }

    return {
        "subdomain_id": SUBDOMAIN_ID,
        "subdomain": SUBDOMAIN_NAME,
        "owner": OWNER,
        "provenance": {
            "source_system": "CANONICAL_UCS_TRUST_PROJECTION",
            "claim_state_owner": "CLAIM_OPERATIONS",
            "verification_owner": "TVS",
            "analytics_owner": "DAS / TPS",
            "temporal_owner": "TEMPORAL_TRUST",
            "synthesis_owner": OWNER,
            "basis": "CANONICAL_ELEVEN_PILLAR_CROSS_PILLAR_STATE",
            "generated_at": generated_at,
        },
        "pillar_count": len(rows),
        "required_pillar_count": 11,
        "complete": len(rows) == 11,
        "generated_at": generated_at,
        "pillars": rows,
        "state_distribution": {
            "required": 11,
            "represented": len(rows),
            "complete": len(rows) == 11,
            "developing": developing,
            "limited": limited,
            "unavailable": unavailable,
            "insufficient": insufficient,
            "established": established,
            "not_established": not_established,
            "constrained_pillars": constrained_pillars,
            "posture": {
                "trusted": 0,
                "established": established,
                "developing": developing,
                "limited": limited,
                "insufficient": insufficient,
                "unavailable": unavailable,
                "not_established": not_established,
            },
            "verification": {
                "trusted": trusted_verification,
                "established": established_verification,
                "developing": developing_verification,
                "limited": limited_verification,
                "insufficient": insufficient_verification,
                "unavailable": sum(value in {"NOT_AVAILABLE", "NOT_REPORTED", "UNKNOWN", ""} for value in verification_values),
                "not_established": sum(value in {"NOT_ESTABLISHED"} for value in verification_values),
            },
        },
        "coverage_profile": dict(coverage_profile) if isinstance(coverage_profile, Mapping) else {
            "required": 11,
            "selected": sum(1 for item in rows if item.get("claim_id") is not None),
            "projection_current": sum(1 for item in rows if str(item.get("snapshot_state") or "").upper() == "CURRENT"),
            "projection_unresolved": sum(1 for item in rows if str(item.get("snapshot_state") or "").upper() != "CURRENT"),
            "source_freshness_supplied": sum(1 for item in rows if item.get("source_freshness_state") not in (None, "")),
            "unavailable": unavailable,
        },
        "dependency_graph": graph,
        "continuity": {
            "basis": continuity.get("basis") or "CANONICAL_UCS_WORKSPACE_CLAIM_SERIES_AND_VERSION_OBSERVATIONS",
            "semantic": continuity.get("semantic") or "PILLAR_TRUST_STATE_EVOLUTION",
            "observation_count": int(continuity.get("observation_count") or sum(item["observation_count"] for item in compact_pillar_series)),
            "current_observation_count": int(continuity.get("current_observation_count") or sum(item.get("current_observation_count", 0) for item in compact_pillar_series)),
            "historical_observation_count": int(continuity.get("historical_observation_count") or sum(item.get("historical_observation_count", 0) for item in compact_pillar_series)),
            "unresolved_record_count": int(continuity.get("unresolved_record_count") or sum(item.get("unresolved_observation_count", 0) for item in compact_pillar_series)),
            "unresolved_records": tuple(point for item in compact_pillar_series for point in item.get("unresolved_records", ())),
            "claim_version_count": int(monitoring.get("lower_pillar_claim_versions") or 0),
            "materialized_claim_versions": int(monitoring.get("materialized_claim_versions") or 0),
            "unresolved_claim_versions": int(monitoring.get("unresolved_claim_versions") or 0),
            "claim_series_count": int(monitoring.get("claim_series_count") or 0),
            "linked_succession_series_count": int(monitoring.get("linked_succession_series_count") or 0),
            "independent_series_count": int(monitoring.get("independent_series_count") or 0),
            "latest_observed_at": latest_observed_at,
            "latest_record_at": latest_record_at,
            "latest_record_timestamp_basis": latest_record_basis,
            "latest_snapshot_generated_at": latest_snapshot_generated_at,
            "pillars": tuple(compact_pillar_series),
            "limitations": tuple(continuity.get("limitations") or (
                "Independent claim roots remain separate observations; succession is asserted only where canonical version linkage exists.",
                "Missing timestamps or states are omitted rather than inferred.",
            )),
        },
        "pillar_intelligence": {
            item.pillar: dict(item.intelligence)
            for item in pillar_states
        },
        "pillar_relationships": tuple(
            dict(relationship)
            for relationship in pillar_relationships
            if isinstance(relationship, Mapping)
        ),
        "reliance_limitation_register": tuple(reliance_limitation_register),
        "analytical_intelligence": dict(
            monitoring.get("analytical_intelligence")
            if isinstance(monitoring.get("analytical_intelligence"), Mapping)
            else {
                "source": "CANONICAL_UCS_CLAIM_OPERATIONS_ANALYTICS_VERIFICATION",
                "owner": OWNER,
                "pillar_count": len(analytical_summary_by_pillar),
                "pillars_with_analytics": sum(1 for item in analytical_summary_by_pillar.values() if int(item.get("observation_count") or 0) > 0),
                "total_observation_count": sum(int(item.get("observation_count") or 0) for item in analytical_summary_by_pillar.values()),
                "computed_observation_count": sum(int(item.get("computed_observation_count") or 0) for item in analytical_summary_by_pillar.values()),
                "analytics_owners": {},
                "verification_component_observation_count": sum(int(item.get("verification", {}).get("component_count") or 0) for item in analytical_summary_by_pillar.values()),
                "pillar_profiles": analytical_summary_by_pillar,
                "formula_discipline": {
                    "numeric_averaging": False,
                    "universal_trust_score": False,
                    "browser_calculation": False,
                },
                "limitations": (
                    "Analytical values remain owned by TPS/DAS and verification remains owned by TVS.",
                ),
            }
        ),
        "basis": "CANONICAL_UCS_CROSS_PILLAR_PROJECTION",
        "limitations": tuple(
            limitation
            for item in pillar_states
            for limitation in item.limitations
        ),
    }
