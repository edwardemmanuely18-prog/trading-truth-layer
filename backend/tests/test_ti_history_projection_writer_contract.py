from __future__ import annotations

import ast
from pathlib import Path


def test_new_snapshot_revision_writes_v2_projection_in_same_transaction_without_feature_flag():
    backend_root = Path(__file__).resolve().parents[1]
    source_path = (
        backend_root
        / "app"
        / "services"
        / "claim_operations_v2"
        / "snapshot_revision_repository.py"
    )
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    method = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "append_snapshot_revision"
    )
    method_source = ast.get_source_segment(source, method) or ""

    assert "TTL_TI_HISTORY_PROJECTION_WRITE_ENABLED" not in method_source
    assert "UCSClaimTIHistoryProjection" in method_source
    assert "build_ti_history_projection_values" in method_source
    assert "IMMUTABLE_REVISION" in method_source
    assert "TRUST_INTELLIGENCE" in method_source
    assert "db.add(UCSClaimTIHistoryProjection(**ti_values))" in method_source

    # The same function flushes the revision and the sidecar, but never commits;
    # the caller still owns the atomic revision/request/quota transaction.
    assert method_source.count("db.flush()") >= 2
    assert "db.commit()" not in method_source
    assert "db.rollback()" not in method_source
