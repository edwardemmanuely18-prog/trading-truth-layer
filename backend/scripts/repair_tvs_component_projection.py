from __future__ import annotations

import argparse
import json
from collections.abc import Mapping
from copy import deepcopy

from app.core.db import SessionLocal
from app.models.ucs_claim_snapshot import UCSClaimSnapshot


COMPONENTS = (
    "evidence",
    "integrity",
    "governance",
    "transparency",
    "stability",
    "network",
    "reviews",
    "disputes",
)


ALIASES = {
    "evidence": ("evidence",),
    "integrity": ("integrity",),
    "governance": ("governance",),
    "transparency": ("transparency",),
    "stability": ("stability",),
    "network": ("network",),
    "reviews": ("reviews", "review", "independent_review", "independent_reviews"),
    "disputes": ("disputes", "dispute", "dispute_resolution", "dispute_component"),
}


def first(mapping: Mapping, *keys: str):
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def detail_score(detail):
    if not isinstance(detail, Mapping):
        return None
    nested = detail.get("details") if isinstance(detail.get("details"), Mapping) else {}
    value = first(
        detail,
        "canonical_score",
        "earned_points",
        "earned_score",
        "score",
        "awarded_points",
        "points",
    )
    if value is None:
        value = first(
            nested,
            "canonical_score",
            "earned_points",
            "earned_score",
            "score",
            "awarded_points",
            "points",
        )
    return value


def detail_maximum(detail):
    if not isinstance(detail, Mapping):
        return None
    nested = detail.get("details") if isinstance(detail.get("details"), Mapping) else {}
    value = first(
        detail,
        "canonical_maximum",
        "maximum_points",
        "maximum",
        "max_points",
    )
    if value is None:
        value = first(
            nested,
            "canonical_maximum",
            "maximum_points",
            "maximum",
            "max_points",
        )
    return value


def repair_snapshot(workspace_id: int, claim_id: int, version_number: int) -> int:
    db = SessionLocal()
    try:
        row = (
            db.query(UCSClaimSnapshot)
            .filter(
                UCSClaimSnapshot.workspace_id == workspace_id,
                UCSClaimSnapshot.claim_id == claim_id,
                UCSClaimSnapshot.version_number == version_number,
            )
            .first()
        )
        if row is None:
            print("SNAPSHOT_NOT_FOUND")
            return 2

        if not isinstance(row.bundle_json, Mapping):
            print("BUNDLE_NOT_MAPPING")
            return 3

        bundle = deepcopy(dict(row.bundle_json))
        verification = bundle.get("verification")
        if not isinstance(verification, Mapping):
            print("VERIFICATION_SECTION_MISSING")
            return 4

        verification = deepcopy(dict(verification))
        component_details = verification.get("component_details")
        if not isinstance(component_details, Mapping):
            print("COMPONENT_DETAILS_MISSING")
            return 5

        repaired = []
        unresolved = []

        for name in COMPONENTS:
            if verification.get(f"{name}_score") is not None and verification.get(f"{name}_maximum") is not None:
                continue

            detail = None
            for alias in ALIASES[name]:
                candidate = component_details.get(alias)
                if isinstance(candidate, Mapping):
                    detail = candidate
                    break

            score = detail_score(detail)
            maximum = detail_maximum(detail)

            if score is None or maximum is None:
                unresolved.append(name)
                continue

            verification[f"{name}_score"] = score
            verification[f"{name}_maximum"] = maximum
            repaired.append(name)

        if unresolved:
            print(
                "REPAIR_ABORTED_UNRESOLVED=",
                ",".join(unresolved),
            )
            print(
                "No TVS score was invented. The snapshot was not modified."
            )
            return 10

        if not repaired:
            print("NO_REPAIR_NEEDED")
            return 0

        verification["component_details"] = dict(component_details)
        bundle["verification"] = verification
        row.bundle_json = bundle
        db.commit()

        print(
            json.dumps(
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "repaired_components": repaired,
                    "composite_snapshot_id": row.composite_snapshot_id,
                },
                indent=2,
                default=str,
            )
        )
        print("STATUS=PROJECTION_REPAIRED")
        return 0
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Repair missing flattened TVS component score/max fields "
            "from existing canonical component_details only. "
            "No TVS recalculation occurs."
        )
    )
    parser.add_argument("--workspace-id", type=int, required=True)
    parser.add_argument("--claim-id", type=int, required=True)
    parser.add_argument("--version-number", type=int, required=True)
    args = parser.parse_args()

    return repair_snapshot(
        workspace_id=args.workspace_id,
        claim_id=args.claim_id,
        version_number=args.version_number,
    )


if __name__ == "__main__":
    raise SystemExit(main())
