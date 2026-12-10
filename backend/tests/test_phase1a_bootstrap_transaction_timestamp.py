from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]


def _function_source(relative: str, name: str) -> str:
    source = (BACKEND / relative).read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    )
    return ast.unparse(function)


def test_founder_bootstrap_uses_postgres_transaction_timestamp_for_rls_dates():
    source = _function_source(
        "app/api/routes/members_v2.py",
        "bootstrap_workspace_founder_authority_v2",
    )
    assert "transaction_timestamp()" in source
    assert "datetime.now(" not in source
    assert "decided_at=now" in source
    assert "effective_at=now" in source


def test_founder_bootstrap_audit_flushes_inside_the_single_outer_commit():
    source = _function_source(
        "app/api/routes/members_v2.py",
        "bootstrap_workspace_founder_authority_v2",
    )
    assert "commit=False" in source
    assert source.index("log_audit_event(") < source.rindex("db.commit()")


def test_workspace_owner_baseline_guard_remains_in_ordinary_access_replacement():
    source = _function_source(
        "app/api/routes/members_v2.py",
        "replace_workspace_member_access_v2",
    )
    assert "WORKSPACE_OWNER_BASELINE_CODE" in source
    assert "_reject_system_access_baseline_replacement" in source
