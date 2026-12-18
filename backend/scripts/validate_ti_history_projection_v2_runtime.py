from __future__ import annotations

import argparse
import math
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from time import perf_counter
from typing import Any


def _bootstrap_backend_import_path() -> Path:
    """Add the exact backend source root before importing the TTL application."""
    candidates: list[Path] = []
    explicit = os.environ.get("TTL_BACKEND_ROOT", "").strip()
    if explicit:
        candidates.append(Path(explicit).expanduser())

    cwd = Path.cwd()
    candidates.extend((cwd, cwd / "backend", cwd.parent / "backend", cwd.parent))

    seen: set[str] = set()
    for candidate in candidates:
        try:
            resolved = candidate.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        token = str(resolved).casefold()
        if token in seen:
            continue
        seen.add(token)
        if (resolved / "app" / "core" / "db.py").is_file():
            root = str(resolved)
            if root not in sys.path:
                sys.path.insert(0, root)
            return resolved

    raise RuntimeError(
        "TTL_BACKEND_IMPORT_ROOT_NOT_FOUND: set the process-only TTL_BACKEND_ROOT "
        "environment variable to C:\\PROJECTS\\trading-truth-layer\\backend. "
        "No application files or configuration were changed."
    )


BACKEND_ROOT = _bootstrap_backend_import_path()

from sqlalchemy import func, text  # noqa: E402

from app.core.db import SessionLocal  # noqa: E402
from app.models.ucs_ti_history_projection import UCSClaimTIHistoryProjection  # noqa: E402
from app.services.claim_operations_v2.claim_service import SQLAlchemyUCSApplicationPersistence  # noqa: E402
from app.services.trust_intelligence_v2.history_projection import (  # noqa: E402
    compact_claim_intelligence,
    compact_source_metric_inventory,
    compact_verification,
)


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only production audit: compare the existing JSONB path with the "
            "indexed TI history sidecar using the established TI consumer contract, "
            "then verify tenant RLS isolation."
        )
    )
    parser.add_argument("--workspace-id", type=int, required=True)
    parser.add_argument("--isolation-workspace-id", type=int, required=True)
    parser.add_argument("--max-diffs", type=int, default=100)
    return parser.parse_args()


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _consumer_contract(value: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize only the intentional compaction in the sidecar contract.

    Unmatched domain_output_metadata is omitted by design because the TI
    workspace consumer only reads metadata for present domain_outputs keys.
    IEC inventory, TVS verification, and Claim Intelligence are normalized by
    the exact compaction functions used by the sidecar builder.
    """
    normalized = dict(value)
    analytics = _mapping(normalized.get("analytics"))
    domain_outputs = _mapping(analytics.get("domain_outputs"))
    raw_metadata = _mapping(analytics.get("domain_output_metadata"))
    analytics["domain_output_metadata"] = {
        key: raw_metadata[key] for key in domain_outputs if key in raw_metadata
    }
    inventory = _mapping(analytics.get("source_metric_inventory"))
    # The legacy read adapter emits this minimal placeholder without the
    # ownership markers present on the already-compacted sidecar placeholder.
    # Mark the placeholder before normalization so comparison is idempotent.
    if inventory.get("status") == "NOT_YET_MATERIALIZED":
        inventory.setdefault("owner", "IEC_CLAIM_OPERATIONS")
        inventory.setdefault("source_reported_not_independently_verified", True)
    analytics["source_metric_inventory"] = compact_source_metric_inventory(inventory)
    normalized["analytics"] = analytics
    normalized["verification"] = compact_verification(normalized.get("verification"))
    normalized["claim_intelligence"] = compact_claim_intelligence(
        normalized.get("claim_intelligence")
    )
    # The read-model implementation may expose this redundant convenience
    # value; the legacy consumer contract carries it as analytics.available.
    normalized.pop("analytics_available", None)
    return normalized


def _equal(left: Any, right: Any, path: str, diffs: list[str], max_diffs: int) -> None:
    if len(diffs) >= max_diffs:
        return
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        left_keys, right_keys = set(left), set(right)
        for key in sorted(left_keys - right_keys, key=str):
            if len(diffs) < max_diffs:
                diffs.append(f"{path}.{key}: missing from sidecar result")
        for key in sorted(right_keys - left_keys, key=str):
            if len(diffs) < max_diffs:
                diffs.append(f"{path}.{key}: unexpected in sidecar result")
        for key in sorted(left_keys & right_keys, key=str):
            _equal(left[key], right[key], f"{path}.{key}", diffs, max_diffs)
            if len(diffs) >= max_diffs:
                return
        return
    if (
        isinstance(left, Sequence) and not isinstance(left, (str, bytes, bytearray))
        and isinstance(right, Sequence) and not isinstance(right, (str, bytes, bytearray))
    ):
        if len(left) != len(right):
            diffs.append(f"{path}: sequence length legacy={len(left)} sidecar={len(right)}")
            return
        for index, (left_item, right_item) in enumerate(zip(left, right)):
            _equal(left_item, right_item, f"{path}[{index}]", diffs, max_diffs)
            if len(diffs) >= max_diffs:
                return
        return
    if isinstance(left, (datetime, date)) and isinstance(right, (datetime, date)):
        if left.isoformat() != right.isoformat():
            diffs.append(f"{path}: datetime legacy={left.isoformat()} sidecar={right.isoformat()}")
        return
    if (
        isinstance(left, (int, float, Decimal)) and not isinstance(left, bool)
        and isinstance(right, (int, float, Decimal)) and not isinstance(right, bool)
    ):
        if not math.isclose(float(left), float(right), rel_tol=1e-10, abs_tol=1e-12):
            diffs.append(f"{path}: numeric legacy={left!r} sidecar={right!r}")
        return
    if left != right:
        diffs.append(f"{path}: legacy={left!r} sidecar={right!r}")


def main() -> int:
    args = _args()
    if args.workspace_id < 1 or args.isolation_workspace_id < 1:
        raise SystemExit("Workspace identifiers must be positive.")
    if args.workspace_id == args.isolation_workspace_id:
        raise SystemExit("The isolation workspace must differ from the audited workspace.")
    if not 1 <= args.max_diffs <= 100:
        raise SystemExit("--max-diffs must be between 1 and 100.")

    old_read_flag = os.environ.get("TTL_TI_HISTORY_PROJECTION_READ_ENABLED")
    db = SessionLocal()
    try:
        db.execute(
            text("SELECT set_config('ttl.workspace_id', :workspace_id, true)"),
            {"workspace_id": str(args.workspace_id)},
        )
        identity = db.execute(text(
            "SELECT current_user AS database_role, current_setting('ttl.workspace_id', true) AS workspace_scope"
        )).mappings().one()
        if identity["database_role"] != "ttl_app_runtime":
            raise RuntimeError(
                "DATABASE_ROLE_MISMATCH: expected ttl_app_runtime, "
                f"received {identity['database_role']}"
            )
        if str(identity["workspace_scope"]) != str(args.workspace_id):
            raise RuntimeError("TENANT_SCOPE_NOT_SET: the requested workspace scope was not applied.")

        persistence = SQLAlchemyUCSApplicationPersistence(db)

        # Separate SQLAlchemy execute/plan time from CursorResult fetch/decode
        # time for the sidecar path. The application method's normal timer
        # combines both, which is insufficient to locate the remaining latency.
        original_retry = persistence._query_all_with_retry
        def _timed_retry(factory, *, label="SQL_QUERY_ALL"):
            if label != "GET_WORKSPACE_TI_HISTORY_PROJECTIONS_V2":
                return original_retry(factory, label=label)
            execute_started = perf_counter()
            cursor_result = factory()
            execute_seconds = perf_counter() - execute_started
            fetch_started = perf_counter()
            rows = cursor_result.all()
            fetch_seconds = perf_counter() - fetch_started
            compressed_payload_bytes = 0
            for row in rows:
                mapping = row._mapping if hasattr(row, "_mapping") else row
                value = mapping.get("payload_zlib") if isinstance(mapping, Mapping) else None
                if value is not None:
                    compressed_payload_bytes += len(value)
            print(f"TI_HISTORY_SIDECAR_SQL_EXECUTE_SECONDS={execute_seconds:.6f}")
            print(f"TI_HISTORY_SIDECAR_FETCH_DECODE_SECONDS={fetch_seconds:.6f}")
            print(f"TI_HISTORY_SIDECAR_FETCHED_ROWS={len(rows)}")
            print(f"TI_HISTORY_SIDECAR_COMPRESSED_PAYLOAD_BYTES={compressed_payload_bytes}")
            return rows
        persistence._query_all_with_retry = _timed_retry

        os.environ["TTL_TI_HISTORY_PROJECTION_READ_ENABLED"] = "0"
        legacy_started = perf_counter()
        legacy = persistence.get_workspace_trust_intelligence_claim_projections(
            workspace_id=args.workspace_id
        )
        legacy_seconds = perf_counter() - legacy_started

        os.environ["TTL_TI_HISTORY_PROJECTION_READ_ENABLED"] = "1"
        sidecar_started = perf_counter()
        sidecar = persistence.get_workspace_trust_intelligence_claim_projections(
            workspace_id=args.workspace_id
        )
        sidecar_seconds = perf_counter() - sidecar_started

        diffs: list[str] = []
        legacy_keys, sidecar_keys = set(legacy), set(sidecar)
        for key in sorted(legacy_keys - sidecar_keys):
            diffs.append(f"claim_version={key}: absent from sidecar result")
            if len(diffs) >= args.max_diffs:
                break
        for key in sorted(sidecar_keys - legacy_keys):
            if len(diffs) >= args.max_diffs:
                break
            diffs.append(f"claim_version={key}: unexpected in sidecar result")
        for key in sorted(legacy_keys & sidecar_keys):
            if len(diffs) >= args.max_diffs:
                break
            _equal(
                _consumer_contract(legacy[key]),
                _consumer_contract(sidecar[key]),
                f"claim_version={key}", diffs, args.max_diffs,
            )

        # Prove the runtime role cannot read workspace 1's rows under another tenant scope.
        db.execute(
            text("SELECT set_config('ttl.workspace_id', :workspace_id, true)"),
            {"workspace_id": str(args.isolation_workspace_id)},
        )
        foreign_visible = db.query(func.count()).select_from(UCSClaimTIHistoryProjection).filter(
            UCSClaimTIHistoryProjection.workspace_id == args.workspace_id
        ).scalar() or 0

        db.execute(
            text("SELECT set_config('ttl.workspace_id', :workspace_id, true)"),
            {"workspace_id": str(args.workspace_id)},
        )
        owner_visible = db.query(func.count()).select_from(UCSClaimTIHistoryProjection).filter(
            UCSClaimTIHistoryProjection.workspace_id == args.workspace_id,
            UCSClaimTIHistoryProjection.projection_schema_version == 2,
        ).scalar() or 0
        v1_unchanged_visible = db.query(func.count()).select_from(UCSClaimTIHistoryProjection).filter(
            UCSClaimTIHistoryProjection.workspace_id == args.workspace_id,
            UCSClaimTIHistoryProjection.projection_schema_version == 1,
        ).scalar() or 0

        print(f"TI_HISTORY_BACKEND_IMPORT_ROOT={BACKEND_ROOT}")
        print(f"TI_HISTORY_PARITY_WORKSPACE={args.workspace_id}")
        print(f"TI_HISTORY_PARITY_LEGACY_ROWS={len(legacy)}")
        print(f"TI_HISTORY_PARITY_SIDECAR_ROWS={len(sidecar)}")
        print(f"TI_HISTORY_PARITY_DIFF_COUNT={len(diffs)}")
        print(f"TI_HISTORY_PARITY_LEGACY_SECONDS={legacy_seconds:.6f}")
        print(f"TI_HISTORY_PARITY_SIDECAR_SECONDS={sidecar_seconds:.6f}")
        print(f"TI_HISTORY_SIDECAR_READ_TARGET_LT_2S={'PASS' if sidecar_seconds < 2.0 else 'FAIL'}")
        print(f"TI_HISTORY_SIDECAR_READ_TARGET_SECONDS=2.000000")
        print(f"TI_HISTORY_RLS_RUNTIME_ROLE={identity['database_role']}")
        print(f"TI_HISTORY_RLS_OWNER_SCOPE_VISIBLE_V2={owner_visible}")
        print(f"TI_HISTORY_RLS_FOREIGN_SCOPE_VISIBLE={foreign_visible}")
        print(f"TI_HISTORY_V1_ROWS_UNCHANGED_VISIBLE={v1_unchanged_visible}")
        if diffs:
            for item in diffs:
                print(f"TI_HISTORY_PARITY_DIFF {item}")
        parity_ok = (
            not diffs and len(legacy) == len(sidecar)
            and owner_visible == len(sidecar) and foreign_visible == 0
            and v1_unchanged_visible == len(legacy)
        )
        print(f"TI_HISTORY_RUNTIME_AUDIT_RESULT={'PASS' if parity_ok else 'FAIL'}")
        return 0 if parity_ok else 2
    finally:
        db.rollback()
        db.close()
        if old_read_flag is None:
            os.environ.pop("TTL_TI_HISTORY_PROJECTION_READ_ENABLED", None)
        else:
            os.environ["TTL_TI_HISTORY_PROJECTION_READ_ENABLED"] = old_read_flag


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"TI_HISTORY_RUNTIME_AUDIT_FAILED {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
