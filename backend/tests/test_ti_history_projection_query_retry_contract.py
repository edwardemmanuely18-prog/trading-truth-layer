from __future__ import annotations

import ast
from pathlib import Path


def test_sidecar_reader_passes_unconsumed_result_to_query_retry_helper():
    backend_root = Path(__file__).resolve().parents[1]
    source_path = (
        backend_root
        / "app"
        / "services"
        / "claim_operations_v2"
        / "claim_service.py"
    )
    tree = ast.parse(source_path.read_text(encoding="utf-8"))

    target_method = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "_get_workspace_ti_history_projection_read_model":
            target_method = node
            break

    assert target_method is not None, "The TI sidecar reader method must exist."

    retry_calls = [
        node
        for node in ast.walk(target_method)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "_query_all_with_retry"
    ]
    assert len(retry_calls) == 1, "The sidecar reader must use the shared retry helper once."

    factory = retry_calls[0].args[0]
    assert isinstance(factory, ast.Lambda), "The retry helper must receive a lazy query factory."
    assert isinstance(factory.body, ast.Call), "The factory must return an executable result object."
    assert isinstance(factory.body.func, ast.Attribute)
    assert factory.body.func.attr == "execute", (
        "The factory must return Session.execute(statement), not an already-consumed list."
    )

    assert not any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "all"
        for node in ast.walk(factory.body)
    ), "The retry helper itself owns the single .all() consumption."
