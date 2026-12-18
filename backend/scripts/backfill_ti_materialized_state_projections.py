from __future__ import annotations

import argparse
import sys
from types import SimpleNamespace
from typing import Any

from sqlalchemy import and_, func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import OperationalError

from app.core.db import SessionLocal
from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotAvailable
from app.models.ucs_ti_materialized_state_projection import UCSClaimTIMaterializedStateProjection
from app.services.trust_intelligence_v2.materialized_state_projection import (
    build_ti_materialized_state_projection_values,
)


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Backfill the compressed TI materialized-state sidecar for one workspace. "
            "Reads only the trust_intelligence and Elite fallback JSONB roots from the canonical source."
        )
    )
    parser.add_argument("--workspace-id", type=int, required=True)
    parser.add_argument("--max-rows", type=int, default=25)
    return parser.parse_args()


def _next_unprojected(db: Any, workspace_id: int):
    source = UCSClaimSnapshotAvailable
    projection = UCSClaimTIMaterializedStateProjection
    bundle = source.bundle_json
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
            source.trust_projection_json.label("trust_projection_json"),
            bundle["trust_intelligence"].label("canonical_trust_intelligence"),
            bundle["analytics"]["trust_intelligence_elite"].label("canonical_elite_fallback"),
        )
        .join(
            UCSClaim,
            and_(
                UCSClaim.workspace_id == source.workspace_id,
                UCSClaim.id == source.claim_id,
                UCSClaim.version_number == source.version_number,
            ),
        )
        .outerjoin(
            projection,
            and_(
                projection.workspace_id == source.workspace_id,
                projection.claim_id == source.claim_id,
                projection.version_number == source.version_number,
                projection.composite_snapshot_id == source.composite_snapshot_id,
                projection.projection_schema_version == 1,
            ),
        )
        .filter(
            source.workspace_id == int(workspace_id),
            UCSClaim.claim_type == "TRUST_INTELLIGENCE",
            projection.workspace_id.is_(None),
        )
        .order_by(source.claim_id.asc(), source.version_number.asc())
        .limit(1)
        .one_or_none()
    )
    return SimpleNamespace(**result._mapping) if result is not None else None


def _counts(db: Any, workspace_id: int) -> tuple[int, int, int]:
    source = UCSClaimSnapshotAvailable.__table__
    projection = UCSClaimTIMaterializedStateProjection.__table__
    claim = UCSClaim.__table__
    joined = source.join(
        claim,
        and_(
            claim.c.workspace_id == source.c.workspace_id,
            claim.c.id == source.c.claim_id,
            claim.c.version_number == source.c.version_number,
        ),
    ).outerjoin(
        projection,
        and_(
            projection.c.workspace_id == source.c.workspace_id,
            projection.c.claim_id == source.c.claim_id,
            projection.c.version_number == source.c.version_number,
            projection.c.composite_snapshot_id == source.c.composite_snapshot_id,
            projection.c.projection_schema_version == 1,
        ),
    )
    base = (source.c.workspace_id == int(workspace_id), claim.c.claim_type == "TRUST_INTELLIGENCE")
    expected = db.query(func.count()).select_from(joined).filter(*base).scalar() or 0
    covered = (
        db.query(func.count()).select_from(joined)
        .filter(*base, projection.c.workspace_id.is_not(None)).scalar() or 0
    )
    missing = (
        db.query(func.count()).select_from(joined)
        .filter(*base, projection.c.workspace_id.is_(None)).scalar() or 0
    )
    return int(expected), int(covered), int(missing)


def _project_one(workspace_id: int) -> tuple[str, int, str] | None:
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
        values = build_ti_materialized_state_projection_values(
            workspace_id=int(row.workspace_id),
            claim_id=int(row.claim_id),
            version_number=int(row.version_number),
            composite_snapshot_id=str(row.composite_snapshot_id),
            snapshot_revision_id=str(row.snapshot_revision_id) if row.snapshot_revision_id else None,
            source_kind=source_kind,
            source_claim_hash=str(row.source_claim_hash) if row.source_claim_hash else None,
            trust_projection_json=row.trust_projection_json,
            canonical_trust_intelligence=row.canonical_trust_intelligence,
            canonical_elite_fallback=row.canonical_elite_fallback,
            generated_at=row.generated_at,
        )
        result = db.execute(
            pg_insert(UCSClaimTIMaterializedStateProjection)
            .values(**values)
            .on_conflict_do_nothing(
                index_elements=[
                    "workspace_id", "claim_id", "version_number", "composite_snapshot_id",
                    "projection_schema_version",
                ]
            )
        )
        db.commit()
        return (
            "INSERTED" if result.rowcount else "ALREADY_PRESENT",
            int(row.claim_id),
            str(values["projection_status"]),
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
    duplicates = 0
    retries = 0
    consecutive_retries = 0
    while inserted + duplicates < args.max_rows:
        try:
            outcome = _project_one(args.workspace_id)
        except OperationalError:
            if consecutive_retries >= 2:
                raise
            consecutive_retries += 1
            retries += 1
            print(f"TI_MATERIALIZED_STATE_TRANSIENT_RETRY attempt={consecutive_retries}/2", file=sys.stderr)
            continue
        consecutive_retries = 0
        if outcome is None:
            break
        status, claim_id, projection_status = outcome
        if status == "INSERTED":
            inserted += 1
            print(
                f"TI_MATERIALIZED_STATE_BACKFILL_INSERTED workspace={args.workspace_id} "
                f"claim={claim_id} status={projection_status}"
            )
        else:
            duplicates += 1
            print(f"TI_MATERIALIZED_STATE_BACKFILL_ALREADY_PRESENT workspace={args.workspace_id} claim={claim_id}")

    verify = SessionLocal()
    try:
        verify.execute(
            text("SELECT set_config('ttl.workspace_id', :workspace_id, true)"),
            {"workspace_id": str(args.workspace_id)},
        )
        expected, covered, missing = _counts(verify, args.workspace_id)
        verify.commit()
    finally:
        verify.close()

    print(
        "TI_MATERIALIZED_STATE_BACKFILL_SUMMARY "
        f"workspace_id={args.workspace_id} inserted={inserted} duplicate_races={duplicates} "
        f"eligible_source_rows={expected} covered_source_rows={covered} "
        f"missing_source_rows={missing} transient_retries={retries} max_rows={args.max_rows}"
    )
    return 2 if missing else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"TI_MATERIALIZED_STATE_BACKFILL_FAILED {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
