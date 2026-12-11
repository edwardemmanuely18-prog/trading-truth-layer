from __future__ import annotations

import argparse
from dataclasses import replace

from app.core.db import SessionLocal
from app.models.ucs_claim import UCSClaim
from app.services.claim_operations_v2.claim_engine import ClaimOperationsEngine
from app.services.claim_operations_v2.claim_service import _canonical_from_json, _canonical_to_json


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Repair one mutable UCS claim's integrity hash after the self-referential hash fix."
    )
    parser.add_argument("--workspace-id", type=int, required=True)
    parser.add_argument("--claim-id", type=int, required=True)
    parser.add_argument("--version-number", type=int, default=None)
    args = parser.parse_args()

    db = SessionLocal()
    try:
        query = db.query(UCSClaim).filter(
            UCSClaim.workspace_id == args.workspace_id,
            UCSClaim.id == args.claim_id,
        )
        if args.version_number is not None:
            query = query.filter(UCSClaim.version_number == args.version_number)
        row = query.first()

        if row is None:
            raise SystemExit("UCS claim not found.")

        lifecycle = str(row.lifecycle or "").strip().upper()
        if lifecycle != "DRAFT":
            raise SystemExit(
                f"Refusing automatic hash repair for lifecycle {lifecycle!r}. "
                "Only mutable DRAFT claims may be repaired by this script."
            )

        claim = _canonical_from_json(row.canonical_json)
        claim_without_hash = replace(
            claim,
            lineage=replace(
                claim.lineage,
                claim_hash=None,
            ),
        )

        engine = ClaimOperationsEngine()
        repaired_hash = engine.compute_claim_hash(claim_without_hash)
        repaired_claim = replace(
            claim_without_hash,
            lineage=replace(
                claim_without_hash.lineage,
                claim_hash=repaired_hash,
            ),
        )

        old_hash = row.claim_hash
        row.claim_hash = repaired_hash
        row.canonical_json = _canonical_to_json(repaired_claim)
        db.commit()

        print(
            "UCS CLAIM HASH REPAIRED",
            {
                "workspace_id": args.workspace_id,
                "claim_id": args.claim_id,
                "version_number": row.version_number,
                "old_hash": old_hash,
                "new_hash": repaired_hash,
                "lifecycle": lifecycle,
            },
            flush=True,
        )
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
