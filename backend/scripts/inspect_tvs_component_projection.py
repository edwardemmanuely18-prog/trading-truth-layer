from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping

# Run from backend/ with PYTHONPATH set, or from repo root with PYTHONPATH=backend.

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


def normalize_key(value: object) -> str:
    raw = str(value).strip()
    if "." in raw:
        raw = raw.rsplit(".", 1)[-1]
    return "".join(ch.lower() if ch.isalnum() else "_" for ch in raw).strip("_")


def normalized_mapping(value: object) -> dict[str, object]:
    if not isinstance(value, Mapping):
        return {}
    return {normalize_key(k): v for k, v in value.items()}


def main() -> int:
    workspace_id = int(os.environ.get("UCS_WORKSPACE_ID", "1"))
    claim_id = int(os.environ.get("UCS_CLAIM_ID", "33"))
    version_number = int(os.environ.get("UCS_VERSION_NUMBER", "1"))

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

        bundle = row.bundle_json if isinstance(row.bundle_json, Mapping) else {}
        verification = bundle.get("verification") if isinstance(bundle, Mapping) else None
        if not isinstance(verification, Mapping):
            print("VERIFICATION_SECTION_MISSING")
            return 3

        score = verification.get("score", verification.get("verification_score"))
        print(json.dumps({
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "composite_snapshot_id": row.composite_snapshot_id,
            "aggregate_score": score,
            "aggregate_maximum": verification.get("verification_maximum", verification.get("maximum_points")),
            "assessed_score": verification.get("assessed_verification_score"),
            "assessed_maximum": verification.get("assessed_verification_maximum"),
            "verification_keys": sorted(map(str, verification.keys())),
            "component_states": verification.get("component_states"),
            "component_details_keys": sorted(map(str, (verification.get("component_details") or {}).keys())) if isinstance(verification.get("component_details"), Mapping) else [],
            "component_scores": verification.get("component_scores"),
        }, indent=2, default=str))

        missing = []
        for name in COMPONENTS:
            score_key = f"{name}_score"
            max_key = f"{name}_maximum"
            if verification.get(score_key) is None and verification.get(max_key) is None:
                missing.append(name)

        print("MISSING_COMPONENT_FIELDS=", ",".join(missing) if missing else "NONE")

        details = normalized_mapping(verification.get("component_details"))
        states = normalized_mapping(verification.get("component_states"))
        if details:
            print("NORMALIZED_COMPONENT_DETAIL_KEYS=", ",".join(sorted(details)))
            for component_name in ("reviews", "disputes"):
                detail = details.get(component_name)
                print(
                    f"COMPONENT_DETAIL_{component_name.upper()}=",
                    json.dumps(detail, indent=2, default=str),
                )
        if states:
            print("NORMALIZED_COMPONENT_STATE_KEYS=", ",".join(sorted(states)))

        if score is not None and missing:
            print(
                "DIAGNOSIS=Aggregate TVS score is persisted, but the current locked snapshot lacks one or more component projections. "
                "The scorecard is therefore projection-incomplete, not evidence that TVS failed to calculate the aggregate score."
            )
            return 10

        print("DIAGNOSIS=Snapshot contains component projection fields.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
