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
    audit_scope_line = call_line("set_rls_feedback_access_audit_context")
    audit_event_line = call_line("log_audit_event")
    commit_line = call_line("commit", receiver="db")

    assert flush_line < audit_scope_line < audit_event_line < commit_line, (
        "The pending grant must be flushed before the transaction-local audit "
        "scope is installed, and the audit event must be written before commit."
    )
