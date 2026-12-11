from __future__ import annotations

import ast
from pathlib import Path


ROUTE_PATH = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "api"
    / "routes"
    / "trust_intelligence_v2.py"
)


def _route_source() -> str:
    return ROUTE_PATH.read_text(encoding="utf-8")


def _reconciliation_function():
    source = _route_source()
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "reconcile_trust_intelligence_analytical_events":
            return source, node
    raise AssertionError("TI reconciliation endpoint was not found")


def test_ti_reconciliation_imports_current_revision_projection_only():
    source = _route_source()
    assert "from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotCurrent" in source
    assert "from app.models.ucs_claim_snapshot import UCSClaimSnapshot" not in source


def test_ti_reconciliation_has_no_legacy_snapshot_orm_references():
    source, function = _reconciliation_function()
    function_source = ast.get_source_segment(source, function)
    assert function_source is not None
    assert "UCSClaimSnapshotCurrent" in function_source
    assert "UCSClaimSnapshot." not in function_source
    assert "ucs_claim_snapshots" not in function_source


def test_ti_reconciliation_uses_current_revision_projection_for_both_queries():
    source, function = _reconciliation_function()
    queries = []
    for node in ast.walk(function):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "db" and node.func.attr == "query":
                queries.append(node)
    assert len(queries) == 2, "page query and exact predecessor-version query must both be present"
    for query in queries:
        query_source = ast.get_source_segment(source, query)
        assert query_source is not None
        assert "UCSClaimSnapshotCurrent." in query_source
        assert "UCSClaimSnapshot." not in query_source


def test_ti_reconciliation_keyset_and_workspace_scope_use_current_revision_identity():
    source, function = _reconciliation_function()
    function_source = ast.get_source_segment(source, function)
    assert function_source is not None
    assert "UCSClaimSnapshotCurrent.workspace_id == workspace_id" in function_source
    assert "UCSClaimSnapshotCurrent.claim_id > cursor_claim_id" in function_source
    assert "UCSClaimSnapshotCurrent.version_number > cursor_version_number" in function_source
    assert ".order_by(UCSClaimSnapshotCurrent.claim_id.asc(), UCSClaimSnapshotCurrent.version_number.asc())" in function_source


def test_ti_predecessor_lookup_is_exact_version_and_same_workspace():
    source, function = _reconciliation_function()
    function_source = ast.get_source_segment(source, function)
    assert function_source is not None
    assert "UCSClaimSnapshotCurrent.workspace_id == workspace_id" in function_source
    assert "UCSClaimSnapshotCurrent.claim_id == claim_id" in function_source
    assert "UCSClaimSnapshotCurrent.version_number == version_number - 1" in function_source


def test_ti_response_identifies_immutable_revision_source():
    source, function = _reconciliation_function()
    function_source = ast.get_source_segment(source, function)
    assert function_source is not None
    assert '"source": "CANONICAL_UCS_CLAIM_SNAPSHOT_REVISIONS"' in function_source
    assert "legacy or stale rows are never substituted" in function_source.lower()
