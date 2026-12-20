from __future__ import annotations

import base64
import hashlib
import json
import os
import zlib
from datetime import datetime
from time import perf_counter
from typing import Any, Mapping

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.services.trust_intelligence_v2.analytical_projection import (
    build_workspace_analytical_monitoring_timeline,
    build_workspace_analytical_summary,
)
from app.services.trust_intelligence_v2.pillar_intelligence import (
    TRUST_INTELLIGENCE_PILLARS,
    build_workspace_claim_series_directory,
    build_workspace_pillar_claim_history,
)
from app.services.trust_intelligence_v2.service import TrustIntelligenceService
from app.services.market_environment.models.claim_context import (
    MarketEnvironmentClaimContextSnapshot,
)

PROJECTION_SCHEMA_VERSION = 1
_WORKSPACE_PROJECTION_ENABLED = "TTL_TI_WORKSPACE_PROJECTION_ENABLED"


def workspace_projection_enabled() -> bool:
    return os.getenv(_WORKSPACE_PROJECTION_ENABLED, "").strip().lower() in {
        "1", "true", "yes", "on",
    }


def request_workspace_projection_refresh(db: Session, *, workspace_id: int) -> int | None:
    """Coalesce a workspace refresh request through the controlled database API.

    The caller must already have an authorized workspace transaction. When the
    runtime flag is off, canonical source writes remain independent of the new
    projection schema during the staged rollout.
    """
    normalized_workspace_id = int(workspace_id)
    if normalized_workspace_id < 1:
        raise ValueError("workspace_id must be positive.")
    if not workspace_projection_enabled():
        return None
    result = db.execute(
        text("SELECT public.ttl_ti_workspace_projection_enqueue_v1(:workspace_id)"),
        {"workspace_id": normalized_workspace_id},
    )
    value = result.scalar_one()
    return int(value) if value is not None else None


def _latest_market_context_references(
    db: Session,
    *,
    workspace_id: int,
) -> dict[str, Any]:
    """Read compact metadata for each claim version's latest context snapshot.

    A single workspace-filtered window pass replaces the former self-join that
    rescanned the market-context index once per candidate snapshot.
    """
    normalized_workspace_id = int(workspace_id)
    latest_rows = db.execute(
        text(
            """
            WITH ranked_context AS (
                SELECT
                    m.id,
                    m.workspace_id,
                    m.claim_id,
                    m.version_number,
                    m.snapshot_version,
                    m.scope_period_start,
                    m.scope_period_end,
                    m.market_scope_code,
                    m.context_status,
                    m.dimension_codes,
                    m.snapshot_hash,
                    m.created_at,
                    jsonb_array_length(m.observation_references) AS observation_reference_count,
                    jsonb_array_length(m.environment_state_references) AS environment_state_reference_count,
                    row_number() OVER (
                        PARTITION BY m.workspace_id, m.claim_id, m.version_number
                        ORDER BY m.snapshot_version DESC
                    ) AS version_rank
                FROM public.market_environment_claim_context_snapshots m
                WHERE m.workspace_id = :workspace_id
            )
            SELECT *
            FROM ranked_context
            WHERE version_rank = 1
            ORDER BY created_at DESC, claim_id ASC, version_number ASC
            """
        ),
        {"workspace_id": normalized_workspace_id},
    ).mappings().all()

    status_counts: dict[str, int] = {}
    observed_reference_count = 0
    state_reference_count = 0
    available_snapshot_count = 0
    unavailable_snapshot_count = 0
    dimension_counts: dict[str, int] = {}
    latest_materialized_at: datetime | None = None
    snapshot_refs: list[dict[str, Any]] = []
    snapshot_reference_limit = 250

    for row in latest_rows:
        claim_id = int(row["claim_id"])
        version_number = int(row["version_number"])
        status = str(row["context_status"] or "UNKNOWN").strip().upper() or "UNKNOWN"
        status_counts[status] = status_counts.get(status, 0) + 1
        observation_count = int(row["observation_reference_count"] or 0)
        state_count = int(row["environment_state_reference_count"] or 0)
        observed_reference_count += observation_count
        state_reference_count += state_count
        created_at = row["created_at"]
        if created_at is not None and (
            latest_materialized_at is None or created_at > latest_materialized_at
        ):
            latest_materialized_at = created_at
        if status in {"AVAILABLE", "PARTIAL", "CONTEXTUAL"}:
            available_snapshot_count += 1
        else:
            unavailable_snapshot_count += 1
        dimension_codes = [
            str(code).strip().upper()
            for code in (row["dimension_codes"] or [])
            if str(code).strip()
        ]
        for dimension in dimension_codes:
            dimension_counts[dimension] = dimension_counts.get(dimension, 0) + 1
        if len(snapshot_refs) < snapshot_reference_limit:
            period_start = row["scope_period_start"]
            period_end = row["scope_period_end"]
            snapshot_refs.append(
                {
                    "workspace_id": int(row["workspace_id"]),
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "snapshot_id": str(row["id"]),
                    "snapshot_version": int(row["snapshot_version"]),
                    "snapshot_hash": str(row["snapshot_hash"]),
                    "context_status": status,
                    "market_scope_code": str(row["market_scope_code"] or "UNKNOWN"),
                    "period_start": period_start.isoformat() if period_start else None,
                    "period_end": period_end.isoformat() if period_end else None,
                    "dimension_codes": dimension_codes,
                    "observation_reference_count": observation_count,
                    "environment_state_reference_count": state_count,
                    "materialized_at": created_at.isoformat() if created_at else None,
                    "owner": "MARKET_ENVIRONMENT",
                    "source_of_truth": "MARKET_ENVIRONMENT_CLAIM_CONTEXT_SNAPSHOT",
                }
            )

    snapshot_count = len(latest_rows)
    return {
        "owner": "MARKET_ENVIRONMENT",
        "status": "AVAILABLE" if available_snapshot_count else (
            "NOT_MATERIALIZED" if snapshot_count == 0 else "PARTIAL"
        ),
        "snapshot_count": snapshot_count,
        "claim_version_count_with_snapshot": snapshot_count,
        "available_snapshot_count": available_snapshot_count,
        "unavailable_or_incomplete_snapshot_count": unavailable_snapshot_count,
        "status_counts": dict(sorted(status_counts.items())),
        "dimension_reference_counts": dict(sorted(dimension_counts.items())),
        "observation_reference_count": observed_reference_count,
        "environment_state_reference_count": state_reference_count,
        "latest_materialized_at": (
            latest_materialized_at.isoformat() if latest_materialized_at else None
        ),
        "snapshot_reference_limit": snapshot_reference_limit,
        "snapshot_references_returned": len(snapshot_refs),
        "snapshot_references_truncated": snapshot_count > len(snapshot_refs),
        "snapshot_references": snapshot_refs,
        "publication_boundary": {
            "ti08_publication_owner": "PUBLIC_TRUST_LAYER",
            "ti08_direct_market_acquisition": False,
            "ti08_publication_status": "NOT_READ_BY_WORKSPACE_PROJECTION",
        },
        "limitations": [
            "Snapshot presence is not a measure of market-data sufficiency or claim support.",
            "The projection carries bounded exact Market Environment snapshot references and hashes; raw market observations remain in Market Environment.",
            "Publication into TI-08 remains owned by the authorized Public Trust Layer path.",
            "Unknown publication timestamps and point-in-time eligibility limitations remain source-owned and must not be inferred from ingestion time.",
        ],
    }


def build_workspace_projection_payload(
    *,
    workspace_id: int,
    ucs: Any,
) -> dict[str, Any]:
    """Build the complete Overview read model from canonical Claim Operations data.

    This runs in the dedicated background worker, never in an API/materialization
    request. It uses the same source builders and population reconciliation as
    the existing paginated Overview path.
    """
    normalized_workspace_id = int(workspace_id)
    if normalized_workspace_id < 1:
        raise ValueError("workspace_id must be positive.")

    started = perf_counter()
    claims = tuple(ucs.list_claim_inventory(workspace_id=normalized_workspace_id))
    # Mirror the live TI Overview query contract: exclude the TI claim itself
    # and load compact snapshot projections in bounded batches of at most 100
    # exact claim-version identities. This bounds row transfer and decompression
    # for large workspaces while preserving the canonical history builder input.
    claim_versions: list[tuple[int, int]] = []
    seen_versions: set[tuple[int, int]] = set()
    for claim in claims:
        specification = claim.get("specification") if isinstance(claim, Mapping) else getattr(claim, "specification", None)
        if isinstance(specification, Mapping):
            claim_type = specification.get("claim_type")
            identity = specification.get("identity")
        else:
            claim_type = getattr(specification, "claim_type", None)
            identity = getattr(specification, "identity", None)
        claim_type_value = getattr(claim_type, "value", claim_type)
        if str(claim_type_value or "").strip().upper() == "TRUST_INTELLIGENCE":
            continue
        if isinstance(identity, Mapping):
            claim_id = identity.get("claim_id")
            version_number = identity.get("version_number")
        else:
            claim_id = getattr(identity, "claim_id", None)
            version_number = getattr(identity, "version_number", None)
        try:
            pair = (int(claim_id), int(version_number))
        except (TypeError, ValueError):
            continue
        if pair[0] > 0 and pair[1] > 0 and pair not in seen_versions:
            seen_versions.add(pair)
            claim_versions.append(pair)

    projections: dict[tuple[int, int], Mapping[str, Any]] = {}
    for batch_start in range(0, len(claim_versions), 100):
        batch = tuple(claim_versions[batch_start:batch_start + 100])
        batch_rows = ucs.load_workspace_trust_intelligence_claim_projections(
            workspace_id=normalized_workspace_id,
            claim_versions=batch,
        )
        if not isinstance(batch_rows, Mapping):
            raise TypeError("Claim Operations workspace TI projections must be a mapping.")
        projections.update(batch_rows)

    pillar_profiles_value, monitoring_value = build_workspace_pillar_claim_history(
        claims=claims,
        projections=projections,
    )
    if not isinstance(pillar_profiles_value, Mapping):
        raise TypeError("Canonical workspace history builder returned invalid pillar profiles.")
    if not isinstance(monitoring_value, Mapping):
        raise TypeError("Canonical workspace history builder returned invalid monitoring metadata.")

    pillar_profiles = dict(pillar_profiles_value)
    monitoring_raw = dict(monitoring_value)
    required_monitoring = {
        "total_workspace_claims",
        "lower_pillar_claim_versions",
        "claim_series_count",
        "materialized_claim_versions",
        "unresolved_claim_versions",
    }
    if not required_monitoring.issubset(monitoring_raw):
        raise ValueError("Canonical workspace history builder omitted required population counters.")
    if not all(isinstance(pillar_profiles.get(pillar), Mapping) for pillar in TRUST_INTELLIGENCE_PILLARS):
        raise ValueError("Canonical workspace history builder did not return all eleven lower-pillar populations.")

    # Require the same population reconciliation as the existing Overview.
    total_claims = int(monitoring_raw["total_workspace_claims"])
    lower_version_count = int(monitoring_raw["lower_pillar_claim_versions"])
    profile_version_count = sum(
        int(pillar_profiles[pillar].get("version_count") or 0)
        for pillar in TRUST_INTELLIGENCE_PILLARS
    )
    profile_series_count = sum(
        int(pillar_profiles[pillar].get("claim_series_count") or 0)
        for pillar in TRUST_INTELLIGENCE_PILLARS
    )
    materialized_count = int(monitoring_raw["materialized_claim_versions"])
    unresolved_count = int(monitoring_raw["unresolved_claim_versions"])
    if total_claims != len(claims):
        raise ValueError("Workspace claim total does not match canonical inventory.")
    if profile_version_count != lower_version_count:
        raise ValueError("Lower-pillar version profiles do not reconcile to canonical workspace totals.")
    if profile_series_count != int(monitoring_raw["claim_series_count"]):
        raise ValueError("Pillar claim-series profiles do not reconcile to workspace series total.")
    if materialized_count + unresolved_count != lower_version_count:
        raise ValueError("Materialized and unresolved counts do not reconcile to lower-pillar version population.")

    directory = build_workspace_claim_series_directory(claims=claims)
    directory_monitoring = directory.get("monitoring") if isinstance(directory, Mapping) else {}
    directory_monitoring = directory_monitoring if isinstance(directory_monitoring, Mapping) else {}
    per_pillar = directory_monitoring.get("per_pillar")
    per_pillar = per_pillar if isinstance(per_pillar, Mapping) else {}

    normalized_profiles: dict[str, dict[str, Any]] = {}
    for pillar, raw_profile in pillar_profiles.items():
        if not isinstance(raw_profile, Mapping):
            continue
        profile = dict(raw_profile)
        global_counts = per_pillar.get(pillar)
        global_counts = global_counts if isinstance(global_counts, Mapping) else {}
        for key in (
            "claim_series_count",
            "linked_succession_series_count",
            "independent_series_count",
            "historical_version_count",
        ):
            if key in global_counts:
                profile[key] = int(global_counts.get(key) or 0)
        normalized_profiles[str(pillar)] = profile

    # The original live Overview passes the raw canonical pillar profiles and
    # the canonical history monitoring envelope into its analytics builders.
    # Reproduce those exact inputs before adding UI/read-model metadata.
    monitoring_for_derived = dict(monitoring_raw)
    monitoring_for_derived["pillar_intelligence"] = pillar_profiles
    monitoring_for_derived["mode"] = "LIVE_WORKSPACE_CANONICAL_CLAIM_MONITORING"

    analytical_status = "AVAILABLE"
    try:
        analytical = build_workspace_analytical_summary(
            pillar_profiles,
            monitoring=monitoring_for_derived,
        )
        timeline = build_workspace_analytical_monitoring_timeline(
            pillar_profiles,
            monitoring=monitoring_for_derived,
        )
        if not isinstance(analytical, Mapping) or not isinstance(timeline, Mapping):
            raise TypeError("Canonical workspace analytics builders returned invalid data.")
        analytical = dict(analytical)
        timeline = dict(timeline)
        analytical["monitoring_timeline"] = timeline
    except Exception as exc:
        analytical_status = "UNAVAILABLE"
        analytical = {
            "status": "UNAVAILABLE",
            "population_scope": "WORKSPACE_LOWER_PILLAR_CLAIM_VERSIONS",
            "projection_population_complete": True,
            "error_code": "WORKSPACE_ANALYTICS_UNAVAILABLE",
            "error": "The canonical workspace hierarchy is available, but its analytical summary could not be prepared.",
        }
        timeline = {
            "status": "UNAVAILABLE",
            "population_scope": "WORKSPACE_LOWER_PILLAR_CLAIM_VERSIONS",
            "projection_population_complete": True,
            "points": [],
            "pillars": [],
            "error_code": "WORKSPACE_ANALYTICS_UNAVAILABLE",
            "error": "The workspace analytical monitoring timeline is temporarily unavailable.",
        }

    graphs: dict[str, Any] = {}
    graph_errors: dict[str, str] = {}
    for graph_key, graph_builder in (
        ("workspace_claim_lineage_graph", TrustIntelligenceService.workspace_claim_lineage_graph),
        ("pillar_trust_state_evolution_graph", TrustIntelligenceService.pillar_trust_state_evolution_graph),
    ):
        try:
            graph_value = graph_builder(monitoring_for_derived)
            if not isinstance(graph_value, Mapping):
                raise TypeError("Canonical workspace graph builder returned invalid data.")
            graphs[graph_key] = dict(graph_value)
        except Exception:
            graph_errors[graph_key] = "WORKSPACE_GRAPH_UNAVAILABLE"
    if analytical_status == "AVAILABLE":
        graphs["institutional_analytical_monitoring_timeline"] = timeline

    response_monitoring = dict(monitoring_raw)
    response_monitoring.update(
        {
            "workspace_id": normalized_workspace_id,
            "source": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
            "owner": "CLAIM_OPERATIONS",
            "status": "AVAILABLE",
            "resolution_mode": "PREMATERIALIZED_WORKSPACE_PROJECTION",
            "read_mode": "VERSIONED_WORKSPACE_READ_MODEL",
            "population_scope": "WORKSPACE_CANONICAL_CLAIM_POPULATION",
            "projection_population_status": "COMPLETE",
            "projection_population_complete": True,
            "claim_series_count": int(monitoring_raw.get("claim_series_count") or 0),
            "linked_succession_series_count": int(monitoring_raw.get("linked_succession_series_count") or 0),
            "independent_series_count": int(monitoring_raw.get("independent_series_count") or 0),
            "unmapped_claim_count": int(directory_monitoring.get("unmapped_claim_count") or 0),
            "page_series_count": int(monitoring_raw.get("claim_series_count") or 0),
            "page_version_count": lower_version_count,
            "page_materialized_claim_versions": materialized_count,
            "page_unresolved_claim_versions": unresolved_count,
            "page_revalidation_required_claim_versions": int(
                monitoring_raw.get("revalidation_required_claim_versions") or 0
            ),
            "page_latest_observed_at": monitoring_raw.get("latest_observed_at"),
            "graph_projection_status": "PARTIALLY_UNAVAILABLE" if graph_errors else "AVAILABLE",
            "analytical_projection_status": analytical_status,
        }
    )
    if graph_errors:
        response_monitoring["graph_projection_errors"] = graph_errors
    response_monitoring.pop("pillar_intelligence", None)
    response_monitoring.pop("analytical_intelligence", None)
    response_monitoring.pop("analytical_monitoring_timeline", None)

    persistence = getattr(ucs, "persistence", None)
    db = getattr(persistence, "db", None)
    if db is None:
        raise RuntimeError("Workspace TI projection build requires the Claim Operations database session.")
    market_context = _latest_market_context_references(
        db,
        workspace_id=normalized_workspace_id,
    )

    series_count = int(monitoring_raw.get("claim_series_count") or 0)
    version_count = lower_version_count
    unique_claim_ids = {
        int(row.get("claim_id"))
        for profile in normalized_profiles.values()
        for row in (profile.get("claims") or [])
        if isinstance(row, Mapping) and row.get("claim_id") is not None
    }

    return {
        "workspace_id": normalized_workspace_id,
        "pillar_intelligence": normalized_profiles,
        "workspace_claim_monitoring": response_monitoring,
        "analytical_intelligence": analytical,
        "analytical_monitoring_timeline": timeline,
        "graphs": graphs,
        "market_context": market_context,
        "page": {
            "limit": series_count,
            "count": series_count,
            "has_more": False,
            "next_cursor": None,
            "series_count_total": series_count,
            "version_count_total": version_count,
            "series_count_loaded": series_count,
            "version_count_loaded": version_count,
        },
        "count": series_count,
        "limit": series_count,
        "has_more": False,
        "next_cursor": None,
        "source": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
        "owner": "CLAIM_OPERATIONS",
        "read_mode": "PREMATERIALIZED_WORKSPACE_PROJECTION",
        "projection_population_status": "COMPLETE",
        "projection_population_complete": True,
        "build_diagnostics": {
            "workspace_id": normalized_workspace_id,
            "canonical_claim_inventory_count": len(claims),
            "compact_snapshot_projection_count": len(projections),
            "claim_series_count": series_count,
            "claim_version_count": version_count,
            "unique_lower_pillar_claim_count": len(unique_claim_ids),
            "market_context_snapshot_count": int(market_context["snapshot_count"]),
            "build_seconds": round(perf_counter() - started, 6),
        },
    }



_STORAGE_MARKER = "__ttl_workspace_projection_storage__"
_STORAGE_FORMAT = "TTL_TI_WORKSPACE_PROJECTION_COMPACT_V1"
_VERSION_REFS_KEY = "__ttl_version_refs"
_CURRENT_REF_KEY = "__ttl_current_ref"


def _compact_workspace_projection_for_storage(
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Remove repeated object copies from the persisted representation only.

    Canonical claim/version rows remain stored once in each pillar's claims
    collection. Claim-series versions and current members become integer
    references to those rows. Repeated timeline and IEC summary aliases are
    also stored once. The read boundary expands these references back into the
    established response contract.
    """
    if _STORAGE_MARKER in payload:
        raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_MARKER_RESERVED")

    compact = dict(payload)
    metadata: dict[str, Any] = {
        "format": _STORAGE_FORMAT,
        "compacted_pillars": [],
        "analytical_timeline_alias": False,
        "graph_timeline_alias": False,
        "timeline_iec_source_metrics_alias": False,
    }

    profiles = compact.get("pillar_intelligence")
    if isinstance(profiles, Mapping):
        compact_profiles: dict[str, Any] = dict(profiles)
        for pillar, profile_value in profiles.items():
            if not isinstance(profile_value, Mapping):
                continue
            claims = profile_value.get("claims")
            series_values = profile_value.get("claim_series")
            if not isinstance(claims, (list, tuple)) or not isinstance(series_values, (list, tuple)):
                continue
            if not series_values:
                continue

            claim_indexes: dict[tuple[str, str], int] = {}
            valid_claim_population = True
            for index, claim in enumerate(claims):
                if not isinstance(claim, Mapping):
                    valid_claim_population = False
                    break
                claim_id = claim.get("claim_id")
                version_number = claim.get("version_number")
                if claim_id is None or version_number is None:
                    valid_claim_population = False
                    break
                identity = (str(claim_id), str(version_number))
                if identity in claim_indexes:
                    valid_claim_population = False
                    break
                claim_indexes[identity] = index

            if not valid_claim_population:
                continue

            compact_series: list[dict[str, Any]] = []
            valid_series_population = True
            for series_value in series_values:
                if not isinstance(series_value, Mapping):
                    valid_series_population = False
                    break
                if _VERSION_REFS_KEY in series_value or _CURRENT_REF_KEY in series_value:
                    raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_KEY_RESERVED")

                versions = series_value.get("versions")
                current = series_value.get("current")
                if not isinstance(versions, (list, tuple)) or not isinstance(current, Mapping):
                    valid_series_population = False
                    break

                version_refs: list[int] = []
                for version in versions:
                    if not isinstance(version, Mapping):
                        valid_series_population = False
                        break
                    identity = (
                        str(version.get("claim_id")),
                        str(version.get("version_number")),
                    )
                    index = claim_indexes.get(identity)
                    if index is None or dict(claims[index]) != dict(version):
                        valid_series_population = False
                        break
                    version_refs.append(index)
                if not valid_series_population:
                    break

                current_identity = (
                    str(current.get("claim_id")),
                    str(current.get("version_number")),
                )
                current_ref = claim_indexes.get(current_identity)
                if current_ref is None or dict(claims[current_ref]) != dict(current):
                    valid_series_population = False
                    break

                compact_item = dict(series_value)
                compact_item.pop("versions", None)
                compact_item.pop("current", None)
                compact_item[_VERSION_REFS_KEY] = version_refs
                compact_item[_CURRENT_REF_KEY] = current_ref
                compact_series.append(compact_item)

            if valid_series_population:
                compact_profile = dict(profile_value)
                compact_profile["claim_series"] = compact_series
                compact_profiles[str(pillar)] = compact_profile
                metadata["compacted_pillars"].append(str(pillar))

        if metadata["compacted_pillars"]:
            compact["pillar_intelligence"] = compact_profiles

    # These paths are aliases of the same derived timeline. Store the timeline
    # once and restore the two established aliases when reading the projection.
    timeline = compact.get("analytical_monitoring_timeline")
    analytical_value = compact.get("analytical_intelligence")
    graphs_value = compact.get("graphs")
    if isinstance(timeline, Mapping):
        analytical_copy = dict(analytical_value) if isinstance(analytical_value, Mapping) else None
        graphs_copy = dict(graphs_value) if isinstance(graphs_value, Mapping) else None

        if analytical_copy is not None and analytical_copy.get("monitoring_timeline") == timeline:
            analytical_copy.pop("monitoring_timeline", None)
            metadata["analytical_timeline_alias"] = True

        if graphs_copy is not None and graphs_copy.get("institutional_analytical_monitoring_timeline") == timeline:
            graphs_copy.pop("institutional_analytical_monitoring_timeline", None)
            metadata["graph_timeline_alias"] = True

        timeline_copy = dict(timeline)
        analytical_iec = (
            analytical_copy.get("iec_source_metrics")
            if analytical_copy is not None
            else None
        )
        if (
            "iec_source_metrics" in timeline_copy
            and isinstance(analytical_iec, Mapping)
            and timeline_copy.get("iec_source_metrics") == analytical_iec
        ):
            timeline_copy.pop("iec_source_metrics", None)
            metadata["timeline_iec_source_metrics_alias"] = True

        if any((
            metadata["analytical_timeline_alias"],
            metadata["graph_timeline_alias"],
            metadata["timeline_iec_source_metrics_alias"],
        )):
            compact["analytical_monitoring_timeline"] = timeline_copy
            if analytical_copy is not None:
                compact["analytical_intelligence"] = analytical_copy
            if graphs_copy is not None:
                compact["graphs"] = graphs_copy

    compact[_STORAGE_MARKER] = metadata
    return compact


def _expand_workspace_projection_from_storage(
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Restore the public workspace projection shape after checksum validation."""
    metadata = payload.pop(_STORAGE_MARKER, None)
    if metadata is None:
        # Backward compatibility with projections written before compact storage.
        return payload
    if not isinstance(metadata, Mapping) or metadata.get("format") != _STORAGE_FORMAT:
        raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_FORMAT_INVALID")

    profiles = payload.get("pillar_intelligence")
    compacted_pillars = metadata.get("compacted_pillars") or ()
    if compacted_pillars:
        if not isinstance(profiles, Mapping):
            raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_PROFILES_INVALID")
        expanded_profiles = dict(profiles)
        for pillar in compacted_pillars:
            profile_value = expanded_profiles.get(str(pillar))
            if not isinstance(profile_value, Mapping):
                raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_PILLAR_INVALID")
            claims = profile_value.get("claims")
            series_values = profile_value.get("claim_series")
            if not isinstance(claims, list) or not isinstance(series_values, list):
                raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_SERIES_INVALID")

            expanded_series: list[dict[str, Any]] = []
            for series_value in series_values:
                if not isinstance(series_value, Mapping):
                    raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_SERIES_INVALID")
                version_refs = series_value.get(_VERSION_REFS_KEY)
                current_ref = series_value.get(_CURRENT_REF_KEY)
                if not isinstance(version_refs, list):
                    raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_VERSION_REFS_INVALID")
                if (
                    isinstance(current_ref, bool)
                    or not isinstance(current_ref, int)
                    or current_ref < 0
                    or current_ref >= len(claims)
                ):
                    raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_CURRENT_REF_INVALID")

                versions: list[Mapping[str, Any]] = []
                for index in version_refs:
                    if (
                        isinstance(index, bool)
                        or not isinstance(index, int)
                        or index < 0
                        or index >= len(claims)
                        or not isinstance(claims[index], Mapping)
                    ):
                        raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_VERSION_REF_INVALID")
                    versions.append(claims[index])

                current_row = claims[current_ref]
                if not isinstance(current_row, Mapping):
                    raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_CURRENT_ROW_INVALID")

                expanded_item = dict(series_value)
                expanded_item.pop(_VERSION_REFS_KEY, None)
                expanded_item.pop(_CURRENT_REF_KEY, None)
                expanded_item["versions"] = versions
                expanded_item["current"] = current_row
                expanded_series.append(expanded_item)

            expanded_profile = dict(profile_value)
            expanded_profile["claim_series"] = expanded_series
            expanded_profiles[str(pillar)] = expanded_profile
        payload["pillar_intelligence"] = expanded_profiles

    # Restore aliases only after the underlying timeline has been validated
    # and expanded. All aliases point to the same in-memory object.
    timeline_value = payload.get("analytical_monitoring_timeline")
    analytical_value = payload.get("analytical_intelligence")
    graphs_value = payload.get("graphs")
    if isinstance(timeline_value, Mapping):
        timeline = dict(timeline_value)
        if metadata.get("timeline_iec_source_metrics_alias") is True:
            if not isinstance(analytical_value, Mapping) or not isinstance(
                analytical_value.get("iec_source_metrics"), Mapping
            ):
                raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_IEC_SUMMARY_MISSING")
            timeline["iec_source_metrics"] = analytical_value["iec_source_metrics"]

        payload["analytical_monitoring_timeline"] = timeline

        if metadata.get("analytical_timeline_alias") is True:
            if not isinstance(analytical_value, Mapping):
                raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_ANALYTICAL_MISSING")
            analytical_copy = dict(analytical_value)
            analytical_copy["monitoring_timeline"] = timeline
            payload["analytical_intelligence"] = analytical_copy

        if metadata.get("graph_timeline_alias") is True:
            if not isinstance(graphs_value, Mapping):
                raise ValueError("TTL_TI_WORKSPACE_PROJECTION_STORAGE_GRAPHS_MISSING")
            graphs_copy = dict(graphs_value)
            graphs_copy["institutional_analytical_monitoring_timeline"] = timeline
            payload["graphs"] = graphs_copy

    return payload


def encode_workspace_projection(payload: Mapping[str, Any]) -> tuple[bytes, str, int]:
    storage_payload = _compact_workspace_projection_for_storage(payload)
    raw = json.dumps(
        storage_payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return zlib.compress(raw, level=6), hashlib.sha256(raw).hexdigest(), len(raw)


def decode_workspace_projection(payload_zlib: bytes, expected_sha256: str) -> dict[str, Any]:
    # Match the compressed history reader's hard decompression ceiling. A
    # malformed or tampered blob must not expand without bound in an API worker.
    max_payload_bytes = 64 * 1024 * 1024
    decompressor = zlib.decompressobj()
    raw = decompressor.decompress(bytes(payload_zlib), max_payload_bytes + 1)
    if len(raw) > max_payload_bytes or decompressor.unconsumed_tail or not decompressor.eof:
        raise ValueError("TTL_TI_WORKSPACE_PROJECTION_PAYLOAD_SIZE_OR_STREAM_INVALID")
    raw += decompressor.flush()
    if len(raw) > max_payload_bytes:
        raise ValueError("TTL_TI_WORKSPACE_PROJECTION_PAYLOAD_SIZE_INVALID")
    actual = hashlib.sha256(raw).hexdigest()
    if actual != str(expected_sha256).lower():
        raise ValueError("TTL_TI_WORKSPACE_PROJECTION_HASH_MISMATCH")
    decoded = json.loads(raw.decode("utf-8"))
    if not isinstance(decoded, dict):
        raise ValueError("TTL_TI_WORKSPACE_PROJECTION_PAYLOAD_NOT_OBJECT")
    return _expand_workspace_projection_from_storage(decoded)


def load_workspace_projection(
    db: Session,
    *,
    workspace_id: int,
    include_market_context: bool = False,
) -> dict[str, Any]:
    """Return the last complete generation plus an explicit freshness state."""
    if int(workspace_id) < 1:
        raise ValueError("workspace_id must be positive.")
    if not workspace_projection_enabled():
        return {
            "projection_status": "NOT_CONFIGURED",
            "payload": None,
            "metadata": {"workspace_id": int(workspace_id)},
        }

    row = db.execute(
        text(
            """
            SELECT
                h.generation,
                h.projection_schema_version,
                h.payload_sha256,
                h.built_at,
                h.source_claim_inventory_count,
                h.source_projection_count,
                p.payload_zlib,
                q.requested_generation,
                q.completed_generation,
                q.status AS queue_status,
                q.last_error_code
            FROM public.ucs_ti_workspace_projection_heads h
            JOIN public.ucs_ti_workspace_intelligence_projections p
              ON p.workspace_id = h.workspace_id
             AND p.generation = h.generation
            LEFT JOIN public.ucs_ti_workspace_projection_refresh_queue q
              ON q.workspace_id = h.workspace_id
            WHERE h.workspace_id = :workspace_id
            """
        ),
        {"workspace_id": int(workspace_id)},
    ).mappings().first()
    if row is None:
        return {
            "projection_status": "NOT_BUILT",
            "payload": None,
            "metadata": {"workspace_id": int(workspace_id)},
        }

    payload = decode_workspace_projection(row["payload_zlib"], row["payload_sha256"])
    # Market Environment owns its own page, operation entitlement and data-access
    # boundary. The TI overview projection read deliberately omits market metadata;
    # a separate API route may opt in only after those guards succeed.
    if not include_market_context:
        payload.pop("market_context", None)
    requested = int(row["requested_generation"] or row["generation"])
    completed = int(row["completed_generation"] or row["generation"])
    queue_status = str(row["queue_status"] or "READY").upper()
    if requested > completed or queue_status in {"PENDING", "RUNNING"}:
        freshness = "STALE"
        projection_status = "REFRESHING" if queue_status == "RUNNING" else "STALE"
    elif queue_status == "FAILED":
        freshness = "STALE"
        projection_status = "STALE"
    else:
        freshness = "CURRENT"
        projection_status = "CURRENT"

    return {
        "projection_status": projection_status,
        "payload": payload,
        "metadata": {
            "workspace_id": int(workspace_id),
            "generation": int(row["generation"]),
            "requested_generation": requested,
            "completed_generation": completed,
            "projection_schema_version": int(row["projection_schema_version"]),
            "payload_sha256": str(row["payload_sha256"]),
            "built_at": row["built_at"].isoformat() if row["built_at"] else None,
            "source_claim_inventory_count": int(row["source_claim_inventory_count"] or 0),
            "source_projection_count": int(row["source_projection_count"] or 0),
            "freshness": freshness,
            "queue_status": queue_status,
            "last_error_code": row["last_error_code"],
        },
    }


def publish_workspace_projection(
    db: Session,
    *,
    workspace_id: int,
    generation: int,
    lease_token: str,
    payload: Mapping[str, Any],
) -> None:
    """Publish through a lease-fenced SECURITY DEFINER database function."""
    # Persist the Market Environment-owned summary in a separate compact
    # JSONB sidecar. The compressed TI Overview blob never duplicates it.
    market_context = payload.get("market_context")
    if not isinstance(market_context, Mapping):
        market_context = {}
    market_context_raw = json.dumps(
        dict(market_context),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    market_context_sha256 = hashlib.sha256(market_context_raw).hexdigest()

    ti_payload = dict(payload)
    ti_payload.pop("market_context", None)
    compressed, digest, uncompressed_bytes = encode_workspace_projection(ti_payload)
    diagnostics = payload.get("build_diagnostics")
    diagnostics = diagnostics if isinstance(diagnostics, Mapping) else {}
    db.execute(
        text(
            """
            SELECT public.ttl_ti_workspace_projection_publish_v1(
                :workspace_id,
                :generation,
                CAST(:lease_token AS uuid),
                :payload_zlib,
                :payload_sha256,
                :uncompressed_bytes,
                CAST(:market_context_json AS jsonb),
                :market_context_sha256,
                :compressed_bytes,
                :inventory_count,
                :projection_count
            )
            """
        ),
        {
            "workspace_id": int(workspace_id),
            "generation": int(generation),
            "lease_token": str(lease_token),
            "payload_zlib": compressed,
            "payload_sha256": digest,
            "uncompressed_bytes": uncompressed_bytes,
            "compressed_bytes": len(compressed),
            "market_context_json": market_context_raw.decode("utf-8"),
            "market_context_sha256": market_context_sha256,
            "inventory_count": int(diagnostics.get("canonical_claim_inventory_count") or 0),
            "projection_count": int(diagnostics.get("compact_snapshot_projection_count") or 0),
        },
    )



def load_workspace_projection_transport(
    db: Session,
    *,
    workspace_id: int,
) -> dict[str, Any]:
    """Return the stored compact zlib payload without expanding it in the API.

    The browser verifies the SHA-256 digest, inflates the compact JSON and
    restores the established public shape. This keeps large JSON object graphs
    out of the memory-constrained API process.
    """
    normalized_workspace_id = int(workspace_id)
    if normalized_workspace_id < 1:
        raise ValueError("workspace_id must be positive.")
    if not workspace_projection_enabled():
        return {
            "projection_status": "NOT_CONFIGURED",
            "payload": None,
            "payload_transport": None,
            "metadata": {"workspace_id": normalized_workspace_id},
        }

    row = db.execute(
        text(
            """
            SELECT
                h.generation,
                h.projection_schema_version,
                h.payload_sha256 AS head_payload_sha256,
                h.built_at,
                h.source_claim_inventory_count,
                h.source_projection_count,
                p.payload_zlib,
                p.payload_sha256,
                p.payload_uncompressed_bytes,
                p.payload_compressed_bytes,
                q.requested_generation,
                q.completed_generation,
                q.status AS queue_status,
                q.last_error_code
            FROM public.ucs_ti_workspace_projection_heads h
            JOIN public.ucs_ti_workspace_intelligence_projections p
              ON p.workspace_id = h.workspace_id
             AND p.generation = h.generation
            LEFT JOIN public.ucs_ti_workspace_projection_refresh_queue q
              ON q.workspace_id = h.workspace_id
            WHERE h.workspace_id = :workspace_id
            """
        ),
        {"workspace_id": normalized_workspace_id},
    ).mappings().first()
    if row is None:
        return {
            "projection_status": "NOT_BUILT",
            "payload": None,
            "payload_transport": None,
            "metadata": {"workspace_id": normalized_workspace_id},
        }

    compressed = bytes(row["payload_zlib"] or b"")
    compressed_bytes = int(row["payload_compressed_bytes"] or 0)
    uncompressed_bytes = int(row["payload_uncompressed_bytes"] or 0)
    payload_sha256 = str(row["payload_sha256"] or "").lower()
    if (
        not compressed
        or len(compressed) != compressed_bytes
        or compressed_bytes > 16 * 1024 * 1024
        or uncompressed_bytes < 1
        or uncompressed_bytes > 64 * 1024 * 1024
        or len(payload_sha256) != 64
        or any(char not in "0123456789abcdef" for char in payload_sha256)
        or str(row["head_payload_sha256"] or "").lower() != payload_sha256
    ):
        raise RuntimeError("TTL_TI_WORKSPACE_PROJECTION_TRANSPORT_METADATA_INVALID")

    requested = int(row["requested_generation"] or row["generation"])
    completed = int(row["completed_generation"] or row["generation"])
    queue_status = str(row["queue_status"] or "READY").upper()
    if requested > completed or queue_status in {"PENDING", "RUNNING"}:
        freshness = "STALE"
        projection_status = "REFRESHING" if queue_status == "RUNNING" else "STALE"
    elif queue_status == "FAILED":
        freshness = "STALE"
        projection_status = "STALE"
    else:
        freshness = "CURRENT"
        projection_status = "CURRENT"

    return {
        "projection_status": projection_status,
        "payload": None,
        "payload_transport": {
            "encoding": "ZLIB_BASE64",
            "storage_format": _STORAGE_FORMAT,
            "data_base64": base64.b64encode(compressed).decode("ascii"),
            "payload_sha256": payload_sha256,
            "uncompressed_bytes": uncompressed_bytes,
            "compressed_bytes": compressed_bytes,
        },
        "metadata": {
            "workspace_id": normalized_workspace_id,
            "generation": int(row["generation"]),
            "requested_generation": requested,
            "completed_generation": completed,
            "projection_schema_version": int(row["projection_schema_version"]),
            "payload_sha256": payload_sha256,
            "built_at": row["built_at"].isoformat() if row["built_at"] else None,
            "source_claim_inventory_count": int(row["source_claim_inventory_count"] or 0),
            "source_projection_count": int(row["source_projection_count"] or 0),
            "freshness": freshness,
            "queue_status": queue_status,
            "last_error_code": row["last_error_code"],
        },
    }


def load_workspace_market_context_projection(
    db: Session,
    *,
    workspace_id: int,
) -> dict[str, Any]:
    """Read the compact Market Context sidecar without decoding TI history."""
    normalized_workspace_id = int(workspace_id)
    if normalized_workspace_id < 1:
        raise ValueError("workspace_id must be positive.")
    if not workspace_projection_enabled():
        return {
            "workspace_id": normalized_workspace_id,
            "projection_status": "NOT_CONFIGURED",
            "market_context": None,
            "metadata": {"workspace_id": normalized_workspace_id},
        }
    row = db.execute(
        text(
            """
            SELECT
                h.generation,
                h.built_at,
                p.market_context_json,
                p.market_context_sha256,
                q.requested_generation,
                q.completed_generation,
                q.status AS queue_status,
                q.last_error_code
            FROM public.ucs_ti_workspace_projection_heads h
            JOIN public.ucs_ti_workspace_intelligence_projections p
              ON p.workspace_id = h.workspace_id
             AND p.generation = h.generation
            LEFT JOIN public.ucs_ti_workspace_projection_refresh_queue q
              ON q.workspace_id = h.workspace_id
            WHERE h.workspace_id = :workspace_id
            """
        ),
        {"workspace_id": normalized_workspace_id},
    ).mappings().first()
    if row is None:
        return {
            "workspace_id": normalized_workspace_id,
            "projection_status": "NOT_BUILT",
            "market_context": None,
            "metadata": {"workspace_id": normalized_workspace_id},
        }

    market_context = row["market_context_json"]
    market_context = dict(market_context) if isinstance(market_context, Mapping) else {}
    raw = json.dumps(
        market_context,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    actual = hashlib.sha256(raw).hexdigest()
    expected = str(row["market_context_sha256"] or "").lower()
    if actual != expected:
        raise ValueError("TTL_TI_WORKSPACE_MARKET_CONTEXT_HASH_MISMATCH")

    requested = int(row["requested_generation"] or row["generation"])
    completed = int(row["completed_generation"] or row["generation"])
    queue_status = str(row["queue_status"] or "READY").upper()
    if requested > completed or queue_status in {"PENDING", "RUNNING", "FAILED"}:
        freshness = "STALE"
        projection_status = "REFRESHING" if queue_status in {"PENDING", "RUNNING"} else "STALE"
    else:
        freshness = "CURRENT"
        projection_status = "CURRENT"
    return {
        "workspace_id": normalized_workspace_id,
        "projection_status": projection_status,
        "market_context": market_context,
        "metadata": {
            "workspace_id": normalized_workspace_id,
            "generation": int(row["generation"]),
            "requested_generation": requested,
            "completed_generation": completed,
            "built_at": row["built_at"].isoformat() if row["built_at"] else None,
            "market_context_sha256": actual,
            "freshness": freshness,
            "queue_status": queue_status,
            "last_error_code": row["last_error_code"],
        },
    }
