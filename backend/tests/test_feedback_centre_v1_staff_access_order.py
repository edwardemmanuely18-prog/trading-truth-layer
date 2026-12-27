from __future__ import annotations

import ast
from pathlib import Path


def test_self_request_flushes_grant_before_enabling_audit_scope():
    source_path = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "services"
        / "feedback_centre_v1"
        / "staff_access.py"
    )
    module = ast.parse(source_path.read_text(encoding="utf-8"))
    function = next(
        node
        for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "request_staff_access"
    )

    def call_line(function_name: str, receiver: str | None = None) -> int:
        matches = []
        for node in ast.walk(function):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                continue
            if node.func.id != function_name:
                continue
            if receiver is not None:
                continue
            matches.append(node.lineno)
        if receiver is not None:
            for node in ast.walk(function):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                if node.func.attr == function_name and isinstance(node.func.value, ast.Name):
                    if node.func.value.id == receiver:
                        matches.append(node.lineno)
        assert len(matches) == 1, f"Expected one {receiver + '.' if receiver else ''}{function_name}() call"
        return matches[0]

    flush_line = call_line("flush", receiver="db")
    audit_scope_line = call_line("_staff_access_audit_write")
    audit_event_line = call_line("log_audit_event")
    commit_line = call_line("commit", receiver="db")

    assert flush_line < audit_scope_line < audit_event_line < commit_line, (
        "The pending grant must be flushed before the transaction-local audit "
        "scope is installed, and the audit event must be written before commit."
    )


def test_audit_write_scope_is_enabled_for_insert_then_cleared_before_commit():
    source_path = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "services"
        / "feedback_centre_v1"
        / "staff_access.py"
    )
    module = ast.parse(source_path.read_text(encoding="utf-8"))
    helper = next(
        node
        for node in module.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_staff_access_audit_write"
    )
    assert any(
        isinstance(decorator, ast.Name) and decorator.id == "contextmanager"
        for decorator in helper.decorator_list
    )

    calls = [
        node
        for node in ast.walk(helper)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "set_rls_feedback_access_audit_context"
    ]
    assert len(calls) == 2, "Audit helper must enable and explicitly clear the one-shot GUC"
    enabled = next(
        call for call in calls
        if any(keyword.arg == "enabled" and isinstance(keyword.value, ast.Constant)
               and keyword.value.value is True for keyword in call.keywords)
    )
    disabled = next(
        call for call in calls
        if any(keyword.arg == "enabled" and isinstance(keyword.value, ast.Constant)
               and keyword.value.value is False for keyword in call.keywords)
    )
    assert enabled.lineno < disabled.lineno

    request_fn = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "request_staff_access"
    )
    scoped_audit = [
        node for node in request_fn.body
        if isinstance(node, ast.With)
        and isinstance(node.items[0].context_expr, ast.Call)
        and isinstance(node.items[0].context_expr.func, ast.Name)
        and node.items[0].context_expr.func.id == "_staff_access_audit_write"
    ]
    assert len(scoped_audit) == 1
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "log_audit_event"
        for node in ast.walk(scoped_audit[0])
    )
    assert request_fn.body.index(scoped_audit[0]) < next(
        i for i, node in enumerate(request_fn.body)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr == "commit"
    )


def test_staff_access_decision_uses_database_transaction_clock_for_expiry_guard():
    source_path = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "services"
        / "feedback_centre_v1"
        / "staff_access.py"
    )
    module = ast.parse(source_path.read_text(encoding="utf-8"))
    clock_helper = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "_transaction_now"
    )
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "text"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and node.args[0].value == "SELECT transaction_timestamp()"
        for node in ast.walk(clock_helper)
    )

    decision = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "decide_staff_access_request"
    )
    clock_calls = [
        node for node in ast.walk(decision)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_transaction_now"
    ]
    assert len(clock_calls) == 1, "Approval decisions must use one database transaction timestamp"
    assert not any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_utcnow"
        for node in ast.walk(decision)
    ), "Approval expiry must not mix the Python wall clock with PostgreSQL now()"
    assert "row.expires_at = now + timedelta(days=days)" in ast.get_source_segment(
        source_path.read_text(encoding="utf-8"), decision
    )
    assert "row.decided_at = now" in ast.get_source_segment(
        source_path.read_text(encoding="utf-8"), decision
    )
