from __future__ import annotations

import hashlib
import json
import os
import zlib
from datetime import datetime, timezone
from time import perf_counter
from typing import Any, Mapping

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.services.trust_intelligence_v2.analytical_projection import (
    build_workspace_analytical_monitoring_timeline,
    build_workspace_analytical_summary,
)
from app.services.trust_intelligence_v2.pillar_intelligence import (
    build_workspace_claim_series_directory,
    build_workspace_pillar_claim_history,
)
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
    """Coalesce a workspace refresh request in the caller's transaction.

    The caller must be an already-authorized workspace transaction. With the
    feature flag off, canonical writes remain completely independent of the
    optional projection schema during staged rollout.
    """
    if int(workspace_id) < 1:
        raise ValueError("workspace_id must be positive.")
    if not workspace_projection_enabled():
        return None
    result = db.execute(
        text(
            """
            INSERT INTO public.ucs_ti_workspace_projection_refresh_queue (
                workspace_id, requested_generation, completed_generation,
                status, attempt_count, requested_at, updated_at, next_attempt_at
            )
            VALUES (:workspace_id, 1, 0, 'PENDING', 0, now(), now(), now())
            ON CONFLICT (workspace_id) DO UPDATE
            SET requested_generation =
                    public.ucs_ti_workspace_projection_refresh_queue.requested_generation + 1,
                status = CASE
                    WHEN public.ucs_ti_workspace_projection_refresh_queue.status = 'RUNNING'
                        THEN 'RUNNING'
                    ELSE 'PENDING'
                END,
                next_attempt_at = now(),
                last_error_code = NULL,
                requested_at = now(),
                updated_at = now()
            RETURNING requested_generation
            """
        ),
        {"workspace_id": int(workspace_id)},
    )
    return int(result.scalar_one())


def _latest_market_context_references(
    db: Session,
    *,
    workspace_id: int,
) -> dict[str, Any]:
    """Return compact exact snapshot references, never raw market observations."""
    latest_versions = (
        select(
            MarketEnvironmentClaimContextSnapshot.workspace_id.label("workspace_id"),
            MarketEnvironmentClaimContextSnapshot.claim_id.label("claim_id"),
            MarketEnvironmentClaimContextSnapshot.version_number.label("version_number"),
            # Per exact claim version, select only the newest immutable context
            # snapshot rather than hydrating every historical snapshot.
            text("max(snapshot_version)").label("snapshot_version"),
        )
        .where(MarketEnvironmentClaimContextSnapshot.workspace_id == int(workspace_id))
        .group_by(
            MarketEnvironmentClaimContextSnapshot.workspace_id,
            MarketEnvironmentClaimContextSnapshot.claim_id,
            MarketEnvironmentClaimContextSnapshot.version_number,
        )
        .subquery()
    )
    latest_rows = db.execute(
        select(MarketEnvironmentClaimContextSnapshot)
        .join(
            latest_versions,
            (MarketEnvironmentClaimContextSnapshot.workspace_id == latest_versions.c.workspace_id)
            & (MarketEnvironmentClaimContextSnapshot.claim_id == latest_versions.c.claim_id)
            & (MarketEnvironmentClaimContextSnapshot.version_number == latest_versions.c.version_number)
            & (MarketEnvironmentClaimContextSnapshot.snapshot_version == latest_versions.c.snapshot_version),
        )
        .where(MarketEnvironmentClaimContextSnapshot.workspace_id == int(workspace_id))
        .order_by(
            MarketEnvironmentClaimContextSnapshot.claim_id.asc(),
            MarketEnvironmentClaimContextSnapshot.version_number.asc(),
        )
    ).scalars().all()

    status_counts: dict[str, int] = {}
    snapshot_refs: list[dict[str, Any]] = []
    observed_reference_count = 0
    state_reference_count = 0
    latest_materialized_at: datetime | None = None

    for (claim_id, version_number), row in sorted(latest.items()):
        status = str(row.context_status or "UNKNOWN").strip().upper() or "UNKNOWN"
        status_counts[status] = status_counts.get(status, 0) + 1
        observations = row.observation_references if isinstance(row.observation_references, list) else []
        states = row.environment_state_references if isinstance(row.environment_state_references, list) else []
        observed_reference_count += len(observations)
        state_reference_count += len(states)
        created_at = row.created_at
        if created_at is not None and (
            latest_materialized_at is None or created_at > latest_materialized_at
        ):
            latest_materialized_at = created_at
        snapshot_refs.append(
            {
                "workspace_id": int(row.workspace_id),
                "claim_id": claim_id,
                "version_number": version_number,
                "snapshot_id": str(row.id),
                "snapshot_version": int(row.snapshot_version),
                "snapshot_hash": str(row.snapshot_hash),
                "context_status": status,
                "market_scope_code": str(row.market_scope_code or "UNKNOWN"),
                "period_start": row.scope_period_start.isoformat() if row.scope_period_start else None,
                "period_end": row.scope_period_end.isoformat() if row.scope_period_end else None,
                "dimension_codes": list(row.dimension_codes or []),
                "observation_reference_count": len(observations),
                "environment_state_reference_count": len(states),
                "materialized_at": created_at.isoformat() if created_at else None,
                "owner": "MARKET_ENVIRONMENT",
                "source_of_truth": "MARKET_ENVIRONMENT_CLAIM_CONTEXT_SNAPSHOT",
            }
        )

    available_count = sum(
        count for status, count in status_counts.items()
        if status in {"AVAILABLE", "PARTIAL", "CONTEXTUAL"}
    )
    return {
        "owner": "MARKET_ENVIRONMENT",
        "status": "AVAILABLE" if snapshot_refs else "NOT_MATERIALIZED",
        "snapshot_count": len(snapshot_refs),
        "claim_version_count_with_snapshot": len(snapshot_refs),
        "status_counts": dict(sorted(status_counts.items())),
        "observation_reference_count": observed_reference_count,
        "environment_state_reference_count": state_reference_count,
        "latest_materialized_at": (
            latest_materialized_at.isoformat() if latest_materialized_at else None
        ),
        "snapshots": snapshot_refs,
        "publication_boundary": {
            "ti08_publication_owner": "PUBLIC_TRUST_LAYER",
            "ti08_direct_market_acquisition": False,
            "ti08_publication_status": "NOT_READ_BY_WORKSPACE_PROJECTION",
        },
        "limitations": [
            "Snapshot presence is not a measure of market-data sufficiency or claim support.",
            "The projection carries exact Market Environment snapshot references and hashes; it does not copy raw market observations.",
            "Publication into TI-08 remains owned by the authorized Public Trust Layer path.",
            "Unknown publication timestamps and point-in-time eligibility limitations remain source-owned and must not be inferred from ingestion time.",
        ],
    }


def build_workspace_projection_payload(
    *,
    workspace_id: int,
    ucs: Any,
) -> dict[str, Any]:
    """Build the complete Overview read model from canonical Claim Operations data."""
    normalized_workspace_id = int(workspace_id)
    if normalized_workspace_id < 1:
        raise ValueError("workspace_id must be positive.")

    started = perf_counter()
    claims = tuple(ucs.list_claim_inventory(workspace_id=normalized_workspace_id))
    projections = ucs.load_workspace_trust_intelligence_claim_projections(
        workspace_id=normalized_workspace_id,
    )
    if not isinstance(projections, Mapping):
        raise TypeError("Claim Operations workspace TI projections must be a mapping.")

    pillar_profiles, monitoring_raw = build_workspace_pillar_claim_history(
        claims=claims,
        projections=projections,
    )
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

    monitoring = dict(monitoring_raw)
    monitoring.update(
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
            "claim_series_count": int(directory_monitoring.get("claim_series_count") or 0),
            "linked_succession_series_count": int(
                directory_monitoring.get("linked_succession_series_count") or 0
            ),
            "independent_series_count": int(
                directory_monitoring.get("independent_series_count") or 0
            ),
            "unmapped_claim_count": int(directory_monitoring.get("unmapped_claim_count") or 0),
            "page_series_count": int(directory_monitoring.get("claim_series_count") or 0),
            "page_version_count": int(directory_monitoring.get("lower_pillar_claim_versions") or 0),
            "page_claim_count": int(directory_monitoring.get("lower_pillar_claim_versions") or 0),
            "pillar_intelligence": normalized_profiles,
        }
    )
    monitoring["page_materialized_claim_versions"] = int(
        monitoring.get("materialized_claim_versions") or 0
    )
    monitoring["page_unresolved_claim_versions"] = int(
        monitoring.get("unresolved_claim_versions") or 0
    )
    monitoring["page_revalidation_required_claim_versions"] = int(
        monitoring.get("revalidation_required_claim_versions") or 0
    )
    monitoring["page_latest_observed_at"] = monitoring.get("latest_observed_at")

    analytical = build_workspace_analytical_summary(
        normalized_profiles,
        monitoring=monitoring,
    )
    timeline = build_workspace_analytical_monitoring_timeline(
        normalized_profiles,
        monitoring=monitoring,
    )
    analytical = dict(analytical or {})
    analytical["monitoring_timeline"] = timeline

    persistence = getattr(ucs, "persistence", None)
    db = getattr(persistence, "db", None)
    if db is None:
        raise RuntimeError("Workspace TI projection build requires the Claim Operations database session.")
    market_context = _latest_market_context_references(
        db,
        workspace_id=normalized_workspace_id,
    )

    series_count = int(directory_monitoring.get("claim_series_count") or 0)
    version_count = int(directory_monitoring.get("lower_pillar_claim_versions") or 0)
    return {
        "workspace_id": normalized_workspace_id,
        "pillar_intelligence": normalized_profiles,
        "workspace_claim_monitoring": monitoring,
        "analytical_intelligence": analytical,
        "analytical_monitoring_timeline": timeline,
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
            "market_context_snapshot_count": int(market_context["snapshot_count"]),
            "build_seconds": round(perf_counter() - started, 6),
        },
    }


def encode_workspace_projection(payload: Mapping[str, Any]) -> tuple[bytes, str, int]:
    raw = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return zlib.compress(raw, level=6), hashlib.sha256(raw).hexdigest(), len(raw)


def decode_workspace_projection(payload_zlib: bytes, expected_sha256: str) -> dict[str, Any]:
    raw = zlib.decompress(bytes(payload_zlib))
    actual = hashlib.sha256(raw).hexdigest()
    if actual != str(expected_sha256).lower():
        raise ValueError("TTL_TI_WORKSPACE_PROJECTION_HASH_MISMATCH")
    decoded = json.loads(raw.decode("utf-8"))
    if not isinstance(decoded, dict):
        raise ValueError("TTL_TI_WORKSPACE_PROJECTION_PAYLOAD_NOT_OBJECT")
    return decoded


def load_workspace_projection(db: Session, *, workspace_id: int) -> dict[str, Any]:
    """Return the last complete generation plus an explicit freshness state."""
    if int(workspace_id) < 1:
        raise ValueError("workspace_id must be positive.")
    if not workspace_projection_enabled():
        return {"projection_status": "NOT_CONFIGURED", "payload": None, "metadata": {}}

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
        return {"projection_status": "NOT_BUILT", "payload": None, "metadata": {}}

    payload = decode_workspace_projection(row["payload_zlib"], row["payload_sha256"])
    requested = int(row["requested_generation"] or row["generation"])
    completed = int(row["completed_generation"] or row["generation"])
    queue_status = str(row["queue_status"] or "READY").upper()
    if requested > completed or queue_status == "PENDING":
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
    compressed, digest, uncompressed_bytes = encode_workspace_projection(payload)
    diagnostics = payload.get("build_diagnostics")
    diagnostics = diagnostics if isinstance(diagnostics, Mapping) else {}

    db.execute(
        text(
            """
            INSERT INTO public.ucs_ti_workspace_intelligence_projections (
                workspace_id, generation, projection_schema_version,
                payload_zlib, payload_sha256, payload_uncompressed_bytes,
                payload_compressed_bytes, source_claim_inventory_count,
                source_projection_count, built_at
            )
            VALUES (
                :workspace_id, :generation, :schema_version,
                :payload_zlib, :payload_sha256, :uncompressed_bytes,
                :compressed_bytes, :inventory_count, :projection_count, now()
            )
            """
        ),
        {
            "workspace_id": int(workspace_id),
            "generation": int(generation),
            "schema_version": PROJECTION_SCHEMA_VERSION,
            "payload_zlib": compressed,
            "payload_sha256": digest,
            "uncompressed_bytes": uncompressed_bytes,
            "compressed_bytes": len(compressed),
            "inventory_count": int(diagnostics.get("canonical_claim_inventory_count") or 0),
            "projection_count": int(diagnostics.get("compact_snapshot_projection_count") or 0),
        },
    )

    completed = db.execute(
        text(
            """
            UPDATE public.ucs_ti_workspace_projection_refresh_queue
            SET completed_generation = GREATEST(completed_generation, :generation),
                status = CASE
                    WHEN requested_generation > :generation THEN 'PENDING'
                    ELSE 'READY'
                END,
                lease_token = NULL,
                lease_owner = NULL,
                lease_expires_at = NULL,
                attempt_count = CASE
                    WHEN requested_generation > :generation THEN attempt_count
                    ELSE 0
                END,
                last_error_code = NULL,
                next_attempt_at = now(),
                updated_at = now()
            WHERE workspace_id = :workspace_id
              AND status = 'RUNNING'
              AND lease_token = CAST(:lease_token AS uuid)
            """
        ),
        {
            "workspace_id": int(workspace_id),
            "generation": int(generation),
            "lease_token": str(lease_token),
        },
    )
    if completed.rowcount != 1:
        raise RuntimeError("TTL_TI_WORKSPACE_PROJECTION_LEASE_LOST")

    db.execute(
        text(
            """
            INSERT INTO public.ucs_ti_workspace_projection_heads (
                workspace_id, generation, projection_schema_version,
                payload_sha256, source_claim_inventory_count,
                source_projection_count, built_at, updated_at
            )
            VALUES (
                :workspace_id, :generation, :schema_version,
                :payload_sha256, :inventory_count, :projection_count, now(), now()
            )
            ON CONFLICT (workspace_id) DO UPDATE
            SET generation = EXCLUDED.generation,
                projection_schema_version = EXCLUDED.projection_schema_version,
                payload_sha256 = EXCLUDED.payload_sha256,
                source_claim_inventory_count = EXCLUDED.source_claim_inventory_count,
                source_projection_count = EXCLUDED.source_projection_count,
                built_at = EXCLUDED.built_at,
                updated_at = now()
            WHERE public.ucs_ti_workspace_projection_heads.generation < EXCLUDED.generation
            """
        ),
        {
            "workspace_id": int(workspace_id),
            "generation": int(generation),
            "schema_version": PROJECTION_SCHEMA_VERSION,
            "payload_sha256": digest,
            "inventory_count": int(diagnostics.get("canonical_claim_inventory_count") or 0),
            "projection_count": int(diagnostics.get("compact_snapshot_projection_count") or 0),
        },
    )
