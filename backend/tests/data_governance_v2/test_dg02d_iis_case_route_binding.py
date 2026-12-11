from __future__ import annotations

import ast
from pathlib import Path


ROUTE = (
    Path(__file__).resolve().parents[2]
    / "app"
    / "api"
    / "routes"
    / "investigation_center_v2.py"
)

_READ_HANDLERS = {
    "list_cases",
    "get_case",
    "list_investigations",
    "get_investigation",
}


def _functions():
    source = ROUTE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _call_lines(function: ast.AST, function_name: str) -> list[int]:
    return [
        node.lineno
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == function_name
    ]


def test_only_four_existing_authorized_case_read_handlers_resolve_case_context():
    functions = _functions()
    handlers_with_context = {
        name
        for name, function in functions.items()
        if _call_lines(function, "resolve_investigation_case_context")
    }
    assert handlers_with_context == _READ_HANDLERS


def test_every_case_read_context_resolution_occurs_after_case_access_check():
    functions = _functions()
    for name in sorted(_READ_HANDLERS):
        function = functions[name]
        access_lines = _call_lines(function, "require_case_access")
        context_lines = _call_lines(function, "resolve_investigation_case_context")
        assert access_lines, f"{name} no longer invokes require_case_access"
        assert len(context_lines) == 1, f"{name} must resolve workspace context once"
        assert context_lines[0] > max(access_lines), (
            f"{name} resolves DG context before the existing case-access checks"
        )


def test_list_routes_resolve_once_after_authorized_case_filtering():
    functions = _functions()
    for name in ("list_cases", "list_investigations"):
        function = functions[name]
        context_line = _call_lines(function, "resolve_investigation_case_context")[0]
        loops = [
            node
            for node in ast.walk(function)
            if isinstance(node, ast.For)
            and isinstance(node.target, ast.Name)
            and node.target.id in {"case", "candidates"}
        ]
        assert loops
        assert context_line > max(node.end_lineno for node in loops)
        assert "_with_case_data_governance" in {
            node.func.id
            for node in ast.walk(function)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }


def test_detail_routes_attach_context_only_to_the_case_api_projection():
    functions = _functions()
    get_case_source = ast.unparse(functions["get_case"])
    get_investigation_source = ast.unparse(functions["get_investigation"])

    assert "detail['case']" in get_case_source
    assert "detail['data_governance']" not in get_case_source  # helper owns the nested key
    assert "case_projection['data_governance']" in get_investigation_source
    assert "'case': case_projection" in get_investigation_source


def test_case_context_metadata_is_not_written_to_database_or_publication_paths():
    source = ROUTE.read_text(encoding="utf-8")
    assert "data_governance_context_json" not in source
    assert "set_config('ttl.user_id'" not in source
    assert "set_config('ttl.workspace_id'" not in source
    # The resolver is referenced only by the four authorized read handlers.
    assert source.count("resolve_investigation_case_context(") == 4


def test_response_attachment_is_a_copy_and_does_not_mutate_case_projection_in_place():
    functions = _functions()
    helper_source = ast.unparse(functions["_with_case_data_governance"])
    assert "result = dict(case)" in helper_source
    assert "result['data_governance'] = context" in helper_source
    assert "case[\"data_governance\"] =" not in helper_source
