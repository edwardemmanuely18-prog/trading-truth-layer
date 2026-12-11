from __future__ import annotations

"""
TVS V2 final gate.

The final gate does not modify verification semantics. It verifies that:

1. the multi-evidence acceptance suite passes;
2. every acceptance case remains below the 1-second TVS engine gate;
3. the request-facing snapshot/cache runtime also stays below the same gate
   on a warm cache hit.

Historical V1↔V2 real claim parity remains a separate command because it uses
the production database and a real ClaimSchema.
"""

import sys
from time import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = PROJECT_ROOT / "backend"

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(
        0,
        str(BACKEND_ROOT),
    )

from app.services.verification_v2.acceptance.acceptance_cases import (
    build_acceptance_cases,
)
from app.services.verification_v2.acceptance.runner import (
    run_acceptance_suite,
)
from app.services.verification_v2.runtime import (
    TVSRuntime,
    VerificationSnapshot,
)


def run_runtime_cache_smoke(
    *,
    case,
) -> float:
    runtime = TVSRuntime(
        max_seconds=1.0
    )

    snapshot = VerificationSnapshot(
        claim_schema_id=1,
        workspace_id=1,
        claim=None,
        workspace=None,
        registry_context=case.registry_context,
        created_at=time(),
        source_snapshot_id=(
            "final-gate-smoke"
        ),
        metadata={
            "purpose": "TVS V2 final gate"
        },
    )

    runtime.cache.set(
        snapshot
    )

    result = runtime.verify_claim(
        workspace_id=1,
        claim_schema_id=1,
        snapshot_loader=lambda: snapshot,
    )

    if not result.measurement.cache_hit:
        raise AssertionError(
            "Final runtime smoke did not exercise the warm cache path."
        )

    if not result.measurement.passed_subsecond_gate:
        raise AssertionError(
            "Warm-cache TVS runtime exceeded the 1-second gate: "
            f"{result.measurement.total_seconds:.6f}s"
        )

    return result.measurement.total_seconds


def main() -> None:
    cases = build_acceptance_cases()
    suite = run_acceptance_suite(
        cases=cases
    )

    print("")
    print("=" * 90)
    print("TVS V2 FINAL GATE")
    print("=" * 90)
    print(
        f"Multi-evidence acceptance: {suite.passed}"
    )

    if not suite.passed:
        raise SystemExit(
            "TVS V2 final gate blocked: acceptance suite failed."
        )

    runtime_seconds = []

    for case in cases:
        elapsed = run_runtime_cache_smoke(
            case=case
        )
        runtime_seconds.append(
            elapsed
        )

    maximum = max(
        runtime_seconds
    )

    print(
        "Warm-cache runtime max:      "
        f"{maximum:.6f}s"
    )
    print(
        "Sub-second runtime gate:     "
        f"{maximum < 1.0}"
    )

    if maximum >= 1.0:
        raise SystemExit(
            "TVS V2 final gate blocked: "
            "warm-cache runtime exceeded 1 second."
        )

    print(
        "TVS V2 FINAL GATE:           PASS"
    )
    print("=" * 90)
    print("")
    print(
        "Historical real-claim parity remains a separate required regression:"
    )
    print(
        "  python backend/scripts/run_real_tvs_claim_parity.py 1"
    )


if __name__ == "__main__":
    main()
