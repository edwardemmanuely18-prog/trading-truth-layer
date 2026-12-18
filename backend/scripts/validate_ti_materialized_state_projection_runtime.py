from __future__ import annotations

import argparse
import json
import os
import sys
from time import perf_counter
from typing import Any

from sqlalchemy import text

from app.core.db import SessionLocal
from app.models.ucs_claim import UCSClaim
from app.models.ucs_ti_materialized_state_projection import UCSClaimTIMaterializedStateProjection
from app.services.trust_intelligence_v2.materialized_state_projection import TI_MATERIALIZED_STATE_PAYLOAD_CACHE
from app.services.claim_operations_v2.claim_service import SQLAlchemyUCSApplicationPersistence

DISABLE_FLAG = "TTL_TI_MATERIALIZED_STATE_PROJECTION_DISABLED"
SUBDOMAINS = (
    "TI-01", "TI-02", "TI-03", "TI-04", "TI-05", "TI-06", "TI-07", "TI-08",
)


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read-only parity and RLS audit for materialized TI state projections.")
    parser.add_argument("--workspace-id", type=int, action="append", required=True, help="Workspace to audit; repeat for product-wide tenant coverage.")
    parser.add_argument("--isolation-workspace-id", type=int, required=True)
    parser.add_argument("--max-diffs", type=int, default=100)
    return parser.parse_args()


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _canonical(value: Any) -> str:
    return json.dumps(_jsonable(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def main() -> int:
    args = _args()
    workspace_ids = list(dict.fromkeys(int(value) for value in args.workspace_id))
    if not workspace_ids or any(value < 1 for value in workspace_ids):
        raise SystemExit("at least one positive workspace-id is required.")
    if args.isolation_workspace_id < 1 or args.max_diffs < 1:
        raise SystemExit("isolation-workspace-id and max-diffs must be positive.")
    if len(workspace_ids) == 1 and args.isolation_workspace_id == workspace_ids[0]:
        raise SystemExit("isolation-workspace-id must differ from the audited workspace.")

    previous_flag = os.environ.get(DISABLE_FLAG)
    db = SessionLocal()
    try:
        runtime_role = db.execute(text("SELECT current_user")).scalar_one()
        print(f"TI_MATERIALIZED_STATE_RUNTIME_ROLE={runtime_role}")
        print(f"TI_MATERIALIZED_STATE_WORKSPACES={','.join(str(value) for value in workspace_ids)}")
        if str(runtime_role) != "ttl_app_runtime":
            raise RuntimeError(f"Expected ttl_app_runtime; found {runtime_role}.")

        persistence = SQLAlchemyUCSApplicationPersistence(db)
        identities_by_workspace: dict[int, list[tuple[int, int]]] = {}
        legacy: dict[tuple[int, int, int], dict[str, Any]] = {}
        legacy_started = perf_counter()
        os.environ[DISABLE_FLAG] = "1"
        for workspace_id in workspace_ids:
            db.execute(
                text("SELECT set_config('ttl.workspace_id', :workspace_id, true)"),
                {"workspace_id": str(workspace_id)},
            )
            identities = (
                db.query(UCSClaim.id, UCSClaim.version_number)
                .filter(
                    UCSClaim.workspace_id == workspace_id,
                    UCSClaim.claim_type == "TRUST_INTELLIGENCE",
                )
                .order_by(UCSClaim.id.asc(), UCSClaim.version_number.asc())
                .all()
            )
            identities_by_workspace[workspace_id] = [
                (int(claim_id), int(version_number)) for claim_id, version_number in identities
            ]
            print(
                f"TI_MATERIALIZED_STATE_WORKSPACE_SOURCE_IDENTITIES="
                f"{workspace_id}:{len(identities)}"
            )
            for claim_id, version_number in identities_by_workspace[workspace_id]:
                identity = (workspace_id, claim_id, version_number)
                overview = persistence.get_trust_intelligence_overview_projection(
                    workspace_id=workspace_id, claim_id=claim_id, version_number=version_number
                )
                subdomains = {
                    key: persistence.get_trust_intelligence_subdomain_projection(
                        workspace_id=workspace_id,
                        claim_id=claim_id,
                        version_number=version_number,
                        internal_subdomain_key=key,
                    )
                    for key in SUBDOMAINS
                }
                legacy[identity] = {"overview": overview, "subdomains": subdomains}
        legacy_seconds = perf_counter() - legacy_started

        # Force the sidecar-enabled phase even when the caller had a stale
        # process-level rollback flag. Restore the caller's value in finally.
        os.environ.pop(DISABLE_FLAG, None)

        # First establish that every current source identity has a sidecar.
        # This is deliberately separate from performance measurement.
        current_sidecar_identities = 0
        for workspace_id, identities in identities_by_workspace.items():
            db.execute(
                text("SELECT set_config('ttl.workspace_id', :workspace_id, true)"),
                {"workspace_id": str(workspace_id)},
            )
            for claim_id, version_number in identities:
                if persistence._read_ti_materialized_state_sidecar(
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                ) is not None:
                    current_sidecar_identities += 1

        # Measure one cold read per identity followed by warm Overview/Subdomain
        # reads. The database metadata/RLS resolution still runs on every call.
        TI_MATERIALIZED_STATE_PAYLOAD_CACHE.clear()
        sidecar: dict[tuple[int, int, int], dict[str, Any]] = {}
        sidecar_started = perf_counter()
        for workspace_id, identities in identities_by_workspace.items():
            db.execute(
                text("SELECT set_config('ttl.workspace_id', :workspace_id, true)"),
                {"workspace_id": str(workspace_id)},
            )
            for claim_id, version_number in identities:
                identity = (workspace_id, claim_id, version_number)
                overview = persistence.get_trust_intelligence_overview_projection(
                    workspace_id=workspace_id, claim_id=claim_id, version_number=version_number
                )
                subdomains = {
                    key: persistence.get_trust_intelligence_subdomain_projection(
                        workspace_id=workspace_id,
                        claim_id=claim_id,
                        version_number=version_number,
                        internal_subdomain_key=key,
                    )
                    for key in SUBDOMAINS
                }
                sidecar[identity] = {"overview": overview, "subdomains": subdomains}
        sidecar_seconds = perf_counter() - sidecar_started

        differences: list[str] = []
        for identity in sorted(set(legacy) | set(sidecar)):
            left = legacy.get(identity)
            right = sidecar.get(identity)
            if left is None or right is None:
                differences.append(f"workspace_claim_version={identity}: identity presence mismatch")
                continue
            if _canonical(left["overview"]) != _canonical(right["overview"]):
                differences.append(f"workspace_claim_version={identity}.overview: payload mismatch")
            for key in SUBDOMAINS:
                if _canonical(left["subdomains"].get(key)) != _canonical(right["subdomains"].get(key)):
                    differences.append(f"workspace_claim_version={identity}.{key}: payload mismatch")

        total_own_visible = 0
        total_foreign_visible = 0
        workspace_rls_ok = True
        for workspace_id, identities in identities_by_workspace.items():
            db.execute(
                text("SELECT set_config('ttl.workspace_id', :workspace_id, true)"),
                {"workspace_id": str(workspace_id)},
            )
            own_visible = (
                db.query(UCSClaimTIMaterializedStateProjection)
                .filter(UCSClaimTIMaterializedStateProjection.workspace_id == workspace_id)
                .count()
            )
            total_own_visible += own_visible
            if own_visible < len(identities):
                workspace_rls_ok = False
            print(f"TI_MATERIALIZED_STATE_RLS_OWN_SCOPE_VISIBLE={workspace_id}:{own_visible}")

            foreign_workspace_ids = [value for value in workspace_ids if value != workspace_id]
            if args.isolation_workspace_id != workspace_id and args.isolation_workspace_id not in foreign_workspace_ids:
                foreign_workspace_ids.append(args.isolation_workspace_id)
            for foreign_workspace_id in foreign_workspace_ids:
                db.execute(
                    text("SELECT set_config('ttl.workspace_id', :workspace_id, true)"),
                    {"workspace_id": str(foreign_workspace_id)},
                )
                foreign_visible = (
                    db.query(UCSClaimTIMaterializedStateProjection)
                    .filter(UCSClaimTIMaterializedStateProjection.workspace_id == workspace_id)
                    .count()
                )
                total_foreign_visible += foreign_visible
                if foreign_visible:
                    workspace_rls_ok = False
                print(
                    "TI_MATERIALIZED_STATE_RLS_FOREIGN_SCOPE_VISIBLE="
                    f"{workspace_id}-under-{foreign_workspace_id}:{foreign_visible}"
                )

        cache_stats = TI_MATERIALIZED_STATE_PAYLOAD_CACHE.stats()
        total_identities = sum(len(values) for values in identities_by_workspace.values())
        print(f"TI_MATERIALIZED_STATE_SOURCE_IDENTITIES={total_identities}")
        print(f"TI_MATERIALIZED_STATE_LEGACY_SECONDS={legacy_seconds:.6f}")
        print(f"TI_MATERIALIZED_STATE_SIDECAR_SECONDS={sidecar_seconds:.6f}")
        print(f"TI_MATERIALIZED_STATE_PARITY_IDENTITIES={len(sidecar)}")
        print(f"TI_MATERIALIZED_STATE_CURRENT_SIDECAR_IDENTITIES={current_sidecar_identities}")
        print(f"TI_MATERIALIZED_STATE_PARITY_DIFF_COUNT={len(differences)}")
        print(f"TI_MATERIALIZED_STATE_RLS_OWN_SCOPE_VISIBLE={total_own_visible}")
        print(f"TI_MATERIALIZED_STATE_RLS_FOREIGN_SCOPE_VISIBLE={total_foreign_visible}")
        print(f"TI_MATERIALIZED_STATE_CACHE_ENTRIES={cache_stats['entries']}")
        print(f"TI_MATERIALIZED_STATE_CACHE_BYTES={cache_stats['bytes']}")
        print(f"TI_MATERIALIZED_STATE_CACHE_HITS={cache_stats['hits']}")
        print(f"TI_MATERIALIZED_STATE_CACHE_MISSES={cache_stats['misses']}")
        print(f"TI_MATERIALIZED_STATE_CACHE_EVICTIONS={cache_stats['evictions']}")
        if differences:
            for item in differences[: args.max_diffs]:
                print(f"TI_MATERIALIZED_STATE_PARITY_DIFF {item}")

        result_ok = (
            not differences
            and workspace_rls_ok
            and total_foreign_visible == 0
            and len(sidecar) == len(legacy)
            and current_sidecar_identities == total_identities
        )
        print(f"TI_MATERIALIZED_STATE_RUNTIME_AUDIT_RESULT={'PASS' if result_ok else 'FAIL'}")
        return 0 if result_ok else 2
    finally:
        TI_MATERIALIZED_STATE_PAYLOAD_CACHE.clear()
        if previous_flag is None:
            os.environ.pop(DISABLE_FLAG, None)
        else:
            os.environ[DISABLE_FLAG] = previous_flag
        db.close()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"TI_MATERIALIZED_STATE_RUNTIME_AUDIT_FAILED {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
