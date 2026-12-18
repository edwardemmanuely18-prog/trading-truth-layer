from __future__ import annotations

import argparse
import sys
from types import SimpleNamespace
from typing import Any

from sqlalchemy import and_, cast, case, func, literal, select, text
from sqlalchemy.dialects.postgresql import JSONB, insert as pg_insert
from sqlalchemy.exc import OperationalError

from app.core.db import SessionLocal
from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotAvailable
from app.models.ucs_ti_history_projection import UCSClaimTIHistoryProjection
from app.services.trust_intelligence_v2.history_projection import build_ti_history_projection_values


_JSONB_EMPTY = cast(literal("{}"), JSONB)


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Backfill compressed v2 TI history projections for one workspace using the configured "
            "Database Target Router. Source JSON is narrowed in PostgreSQL before transfer."
        )
    )
    parser.add_argument("--workspace-id", type=int, required=True)
    parser.add_argument(
        "--max-rows", type=int, default=25,
        help="Maximum source rows per invocation (one source row per transaction).",
    )
    return parser.parse_args()


def _safe_jsonb_object(expression: Any) -> Any:
    """Treat non-object/missing JSON roots as empty objects without changing valid roots."""
    return case(
        (func.jsonb_typeof(expression) == "object", expression),
        else_=_JSONB_EMPTY,
    )


def _compact_analytics_expressions(source: Any) -> tuple[Any, Any]:
    """Build the same analytics source roots while filtering unmatched metadata in SQL.

    The prior ORM entity query selected every mapped column, including large public and
    governance JSON documents and all unmatched Elite metadata. The builder only consumes
    bundle analytics/performance/verification/claim-intelligence and selected manifest roots.
    These expressions preserve the existing per-key JSONB COALESCE precedence and explicit
    JSON-null behavior, but return only the two compact analytics roots.
    """
    projected_raw = source.trust_projection_json["analytics"]
    canonical_raw = source.bundle_json["analytics"]
    projected = _safe_jsonb_object(projected_raw)
    canonical = _safe_jsonb_object(canonical_raw)

    projected_has_metadata = projected.op("?")("domain_output_metadata")
    canonical_has_metadata = canonical.op("?")("domain_output_metadata")

    # The existing builder first chooses domain_outputs by JSONB key-presence precedence.
    outputs_raw = case(
        (projected.op("?")("domain_outputs"), projected["domain_outputs"]),
        else_=canonical["domain_outputs"],
    )
    outputs = _safe_jsonb_object(outputs_raw)

    # Explicit JSON null in the projected root remains authoritative; it must not fall
    # through to canonical metadata. Non-object/null metadata compacts to an empty object.
    metadata_raw = case(
        (projected_has_metadata, projected["domain_output_metadata"]),
        else_=canonical["domain_output_metadata"],
    )
    metadata = _safe_jsonb_object(metadata_raw)

    metadata_entries = func.jsonb_each(metadata).table_valued("key", "value").alias("ti_history_metadata")
    output_entries = func.jsonb_each(outputs).table_valued("key", "value").alias("ti_history_domain_outputs")
    matched_metadata = (
        select(
            func.coalesce(
                func.jsonb_object_agg(metadata_entries.c.key, metadata_entries.c.value),
                _JSONB_EMPTY,
            )
        )
        .select_from(metadata_entries.join(output_entries, metadata_entries.c.key == output_entries.c.key))
        .scalar_subquery()
    )
    compact_metadata_object = cast(
        func.jsonb_build_object("domain_output_metadata", matched_metadata), JSONB
    )

    projected_without_metadata = projected.op("-")("domain_output_metadata")
    projected_compact_object = case(
        (
            projected_has_metadata,
            projected_without_metadata.op("||")(compact_metadata_object),
        ),
        else_=projected_without_metadata,
    )
    projected_compact = case(
        (func.jsonb_typeof(projected_raw) == "object", projected_compact_object),
        else_=projected_raw,
    )

    canonical_without_metadata = canonical.op("-")("domain_output_metadata")
    canonical_compact_object = case(
        (
            (~projected_has_metadata) & canonical_has_metadata,
            canonical_without_metadata.op("||")(compact_metadata_object),
        ),
        else_=canonical_without_metadata,
    )
    canonical_compact = case(
        (func.jsonb_typeof(canonical_raw) == "object", canonical_compact_object),
        else_=canonical_raw,
    )
    return projected_compact, canonical_compact


def _compact_source_payload_expressions(source: Any) -> tuple[Any, Any]:
    """Return compact bundle/manifest JSON documents consumed by the Python builder."""
    projected_analytics, canonical_analytics = _compact_analytics_expressions(source)

    compact_bundle = cast(
        func.jsonb_build_object(
            "analytics", canonical_analytics,
            "performance", source.bundle_json["performance"],
            "verification", source.bundle_json["verification"],
            "claim_intelligence", source.bundle_json["claim_intelligence"],
        ),
        JSONB,
    )
    # Preserve JSONB key-presence semantics. jsonb_build_object(key, SQL NULL)
    # manufactures a present JSON null key and suppresses the builder's fallback
    # to bundle_json. Optional manifest roots are merged only when the original
    # manifest actually contains the key; explicit JSON null remains explicit.
    compact_manifest = cast(
        func.jsonb_build_object(
            "projection_version", source.trust_projection_json["projection_version"],
        ),
        JSONB,
    )
    # Analytics is also optional at the manifest root. Include it only when the
    # original key exists; otherwise builder coverage must be determined from
    # the canonical bundle root rather than a manufactured empty object.
    compact_manifest = compact_manifest.op("||")(cast(
        case(
            (source.trust_projection_json.op("?")("analytics"),
             func.jsonb_build_object("analytics", projected_analytics)),
            else_=_JSONB_EMPTY,
        ),
        JSONB,
    ))
    for key in ("analytics_available", "verification", "claim_intelligence", "source_metric_inventory"):
        optional_object = cast(
            case(
                (source.trust_projection_json.op("?")(key),
                 func.jsonb_build_object(key, source.trust_projection_json[key])),
                else_=_JSONB_EMPTY,
            ),
            JSONB,
        )
        compact_manifest = compact_manifest.op("||")(optional_object)
    return compact_bundle, compact_manifest


def _source_projection_match(source: Any, projection: Any) -> Any:
    """Match a v2 sidecar to the exact available source and its provenance."""
    expected_source_kind = case(
        (source.source_relation == "REVISION", literal("IMMUTABLE_REVISION")),
        else_=literal("LEGACY_SNAPSHOT"),
    )
    expected_hash_verified = case(
        (source.source_relation == "REVISION", literal(True)),
        else_=literal(False),
    )
    return and_(
        projection.workspace_id == source.workspace_id,
        projection.claim_id == source.claim_id,
        projection.version_number == source.version_number,
        projection.composite_snapshot_id == source.composite_snapshot_id,
        projection.snapshot_revision_id.is_not_distinct_from(source.snapshot_revision_id),
        projection.source_claim_hash.is_not_distinct_from(source.source_claim_hash),
        projection.source_kind == expected_source_kind,
        projection.source_hash_verified == expected_hash_verified,
        projection.projection_schema_version == 2,
    )


def _source_projection_key_match(source: Any, projection: Any) -> Any:
    """Match the PK identity independently to detect conflicting provenance."""
    return and_(
        projection.workspace_id == source.workspace_id,
        projection.claim_id == source.claim_id,
        projection.version_number == source.version_number,
        projection.composite_snapshot_id == source.composite_snapshot_id,
        projection.projection_schema_version == 2,
    )


def _next_unprojected(db: Any, workspace_id: int):
    source, projection = UCSClaimSnapshotAvailable, UCSClaimTIHistoryProjection
    compact_bundle, compact_manifest = _compact_source_payload_expressions(source)

    # A PK collision with different source provenance must stop the backfill.
    # Otherwise ON CONFLICT DO NOTHING could silently leave an unusable row and
    # the same identity would be retried on every invocation.
    key_match = _source_projection_key_match(source, projection)
    exact_match = _source_projection_match(source, projection)
    conflict = (
        db.query(
            source.claim_id.label("claim_id"),
            projection.source_kind.label("stored_source_kind"),
            projection.source_claim_hash.label("stored_source_claim_hash"),
            projection.snapshot_revision_id.label("stored_snapshot_revision_id"),
            source.source_relation.label("source_relation"),
        )
        .join(UCSClaim, and_(
            UCSClaim.workspace_id == source.workspace_id,
            UCSClaim.id == source.claim_id,
            UCSClaim.version_number == source.version_number,
        ))
        .join(projection, key_match)
        .filter(
            source.workspace_id == workspace_id,
            UCSClaim.claim_type != "TRUST_INTELLIGENCE",
            ~exact_match,
        )
        .order_by(source.claim_id.asc(), source.version_number.asc())
        .limit(1)
        .one_or_none()
    )
    if conflict is not None:
        raise RuntimeError(
            "TI_HISTORY_PROJECTION_PROVENANCE_CONFLICT: "
            f"workspace_id={workspace_id}; claim_id={conflict.claim_id}; "
            f"source_relation={conflict.source_relation}; "
            f"stored_source_kind={conflict.stored_source_kind}; "
            f"stored_source_claim_hash_present={bool(conflict.stored_source_claim_hash)}; "
            f"stored_snapshot_revision_id_present={bool(conflict.stored_snapshot_revision_id)}."
        )

    # Select scalar identity/provenance fields and compact JSON expressions only. Do not
    # query the mapped source entity: that would transfer all snapshot JSONB columns.
    result = (
        db.query(
            source.workspace_id.label("workspace_id"),
            source.claim_id.label("claim_id"),
            source.version_number.label("version_number"),
            source.composite_snapshot_id.label("composite_snapshot_id"),
            source.snapshot_revision_id.label("snapshot_revision_id"),
            source.source_claim_hash.label("source_claim_hash"),
            source.source_relation.label("source_relation"),
            source.generated_at.label("generated_at"),
            compact_bundle.label("bundle_json"),
            compact_manifest.label("trust_projection_json"),
        )
        .join(UCSClaim, and_(
            UCSClaim.workspace_id == source.workspace_id,
            UCSClaim.id == source.claim_id,
            UCSClaim.version_number == source.version_number,
        ))
        .outerjoin(projection, exact_match)
        .filter(
            source.workspace_id == workspace_id,
            UCSClaim.claim_type != "TRUST_INTELLIGENCE",
            projection.workspace_id.is_(None),
        )
        .order_by(source.claim_id.asc(), source.version_number.asc())
        .limit(1)
        .one_or_none()
    )
    return SimpleNamespace(**result._mapping) if result is not None else None


def _counts(db: Any, workspace_id: int) -> tuple[int, int, int, int, int]:
    source, projection, claim = (
        UCSClaimSnapshotAvailable.__table__,
        UCSClaimTIHistoryProjection.__table__,
        UCSClaim.__table__,
    )
    source_claim_join = source.join(claim, and_(
        claim.c.workspace_id == source.c.workspace_id,
        claim.c.id == source.c.claim_id,
        claim.c.version_number == source.c.version_number,
    ))
    exact_join = source_claim_join.outerjoin(
        projection,
        _source_projection_match(source, projection),
    )
    key_join = source_claim_join.outerjoin(
        projection,
        _source_projection_key_match(source, projection),
    )
    base = (source.c.workspace_id == workspace_id, claim.c.claim_type != "TRUST_INTELLIGENCE")
    expected = (
        db.query(func.count()).select_from(source_claim_join).filter(*base).scalar() or 0
    )
    covered = (
        db.query(func.count()).select_from(exact_join)
        .filter(*base, projection.c.workspace_id.is_not(None)).scalar() or 0
    )
    missing = (
        db.query(func.count()).select_from(exact_join)
        .filter(*base, projection.c.workspace_id.is_(None)).scalar() or 0
    )
    conflicts = (
        db.query(func.count()).select_from(key_join)
        .filter(*base, projection.c.workspace_id.is_not(None),
                ~_source_projection_match(source, projection)).scalar() or 0
    )
    partial = (
        db.query(func.count()).select_from(exact_join)
        .filter(*base, projection.c.workspace_id.is_not(None),
                projection.c.projection_status == "PARTIAL").scalar() or 0
    )
    return int(expected), int(covered), int(missing), int(partial), int(conflicts)


def _project_one(workspace_id: int) -> tuple[str, int, str, str] | None:
    """Insert exactly one source row in its own transaction; return (status, claim_id)."""
    db = SessionLocal()
    try:
        db.execute(
            text("SELECT set_config('ttl.workspace_id', :workspace_id, true)"),
            {"workspace_id": str(workspace_id)},
        )
        row = _next_unprojected(db, workspace_id)
        if row is None:
            db.rollback()
            return None

        source_kind = "IMMUTABLE_REVISION" if str(row.source_relation) == "REVISION" else "LEGACY_SNAPSHOT"
        values = build_ti_history_projection_values(
            workspace_id=int(row.workspace_id),
            claim_id=int(row.claim_id),
            version_number=int(row.version_number),
            composite_snapshot_id=str(row.composite_snapshot_id),
            snapshot_revision_id=str(row.snapshot_revision_id) if row.snapshot_revision_id else None,
            source_kind=source_kind,
            source_claim_hash=str(row.source_claim_hash) if row.source_claim_hash else None,
            bundle_json=row.bundle_json,
            trust_projection_json=row.trust_projection_json,
            generated_at=row.generated_at,
        )
        insert_stmt = pg_insert(UCSClaimTIHistoryProjection).values(**values).on_conflict_do_nothing(
            index_elements=[
                "workspace_id", "claim_id", "version_number", "composite_snapshot_id",
                "projection_schema_version",
            ]
        )
        result = db.execute(insert_stmt)
        db.commit()
        return (
            "INSERTED" if result.rowcount else "ALREADY_PRESENT",
            int(row.claim_id), source_kind, str(values["projection_status"]),
        )
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def main() -> int:
    args = _args()
    if args.workspace_id < 1 or args.max_rows < 1 or args.max_rows > 1000:
        raise SystemExit("workspace-id must be positive; max-rows must be between 1 and 1000.")

    inserted = 0
    duplicate_races = 0
    transient_retries = 0
    consecutive_transient_retries = 0
    while inserted + duplicate_races < args.max_rows:
        try:
            outcome = _project_one(args.workspace_id)
        except OperationalError:
            # A failed read/SSL connection is not assumed to have committed. Each source
            # insert is its own transaction; reopening the Session retries the same missing
            # identity and ON CONFLICT protects a commit whose acknowledgement was lost.
            if consecutive_transient_retries >= 2:
                raise
            transient_retries += 1
            consecutive_transient_retries += 1
            print(
                f"BACKFILL_TRANSIENT_DB_RETRY attempt={consecutive_transient_retries}/2 "
                f"total={transient_retries}",
                file=sys.stderr,
            )
            continue
        consecutive_transient_retries = 0

        if outcome is None:
            break
        status, claim_id, source_kind, projection_status = outcome
        if status == "INSERTED":
            inserted += 1
            print(
                f"BACKFILL_INSERTED workspace={args.workspace_id} claim={claim_id} "
                f"source={source_kind} status={projection_status}"
            )
        else:
            duplicate_races += 1
            print(f"BACKFILL_ALREADY_PRESENT workspace={args.workspace_id} claim={claim_id}")

    verify = SessionLocal()
    try:
        verify.execute(
            text("SELECT set_config('ttl.workspace_id', :workspace_id, true)"),
            {"workspace_id": str(args.workspace_id)},
        )
        expected, covered, missing, partial, conflicts = _counts(verify, args.workspace_id)
        verify.commit()
    finally:
        verify.close()

    print(
        "TI_HISTORY_BACKFILL_SUMMARY "
        f"workspace_id={args.workspace_id} inserted={inserted} duplicate_races={duplicate_races} "
        f"eligible_source_rows={expected} covered_source_rows={covered} "
        f"missing_source_rows={missing} partial_projection_rows={partial} "
        f"provenance_conflicts={conflicts} "
        f"transient_retries={transient_retries} max_rows={args.max_rows}"
    )
    return 2 if missing or conflicts else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"TI_HISTORY_BACKFILL_FAILED {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
