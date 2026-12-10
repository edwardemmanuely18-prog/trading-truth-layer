from __future__ import annotations

import argparse


def repair_snapshot(workspace_id: int, claim_id: int, version_number: int) -> int:
    """Retired no-op: historical snapshot repair is prohibited.

    This legacy standalone utility intentionally does not create a database
    session or bypass the Database Target Router. A corrected TVS state must be
    produced through an authenticated, router-managed governed materialization,
    which appends a new immutable revision.
    """
    if workspace_id < 1 or claim_id < 1 or version_number < 1:
        raise ValueError("workspace_id, claim_id and version_number must be positive.")
    print("STATUS=RETIRED_NO_DATABASE_ACCESS")
    print("ACTION=USE_ROUTER_MANAGED_GOVERNED_MATERIALIZATION")
    print("LEGACY_ROWS_MUTATED=0")
    print("IMMUTABLE_REVISION_WRITTEN=0")
    return 12


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Retired TVS repair utility. No database access; use router-managed governed materialization."
    )
    parser.add_argument("--workspace-id", type=int, required=True)
    parser.add_argument("--claim-id", type=int, required=True)
    parser.add_argument("--version-number", type=int, required=True)
    args = parser.parse_args()
    return repair_snapshot(args.workspace_id, args.claim_id, args.version_number)


if __name__ == "__main__":
    raise SystemExit(main())
