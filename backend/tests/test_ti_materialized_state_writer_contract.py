from __future__ import annotations

import ast
from pathlib import Path


def test_append_snapshot_revision_writes_ti_state_sidecar_in_same_transaction():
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
    methods = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "append_snapshot_revision"
    ]
    method = methods[-1]
    method_source = ast.get_source_segment(source, method) or ""

    assert '"TRUST_INTELLIGENCE"' in method_source
    assert "build_ti_materialized_state_projection_values" in method_source
    assert "UCSClaimTIMaterializedStateProjection" in method_source
    assert "db.add(UCSClaimTIMaterializedStateProjection(**ti_state_values))" in method_source
    assert "TTL_TI_MATERIALIZED_STATE_PROJECTION_WRITE_ENABLED" not in method_source
    assert "db.commit()" not in method_source
    assert "db.rollback()" not in method_source
    assert "db.flush()" in method_source


def test_trust_intelligence_and_ordinary_history_sidecars_use_disjoint_writer_branches():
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
    methods = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "append_snapshot_revision"
    ]
    method_source = ast.get_source_segment(source, methods[-1]) or ""

    assert "build_ti_history_projection_values" in method_source
    assert "UCSClaimTIHistoryProjection(**ti_values)" in method_source
    assert "build_ti_materialized_state_projection_values" in method_source
    assert "UCSClaimTIMaterializedStateProjection(**ti_state_values)" in method_source
