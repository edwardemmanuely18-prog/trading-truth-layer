import ast
from pathlib import Path

ROUTER = Path(__file__).resolve().parents[3] / "api" / "routes" / "investigation_center_v2.py"


def test_report_verification_route_is_case_read_protected_and_returns_integrity_metadata_only():
    source = ROUTER.read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "verify_iis_investigation_report_artifact")
    decorator = next(
        node for node in function.decorator_list
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name) and node.func.value.id == "router"
    )
    assert decorator.func.attr == "get"
    assert "artifacts/{artifact_id}/verification" in str(decorator.args[0].value)
    function_source = ast.get_source_segment(source, function) or ""
    assert "Depends(_IIS_REPORT_READ)" in function_source
    assert "X-IIS-Access-Purpose" in function_source
    assert "verify_artifact" in function_source
    assert "Response(" not in function_source


def test_verification_origin_is_bound_to_browser_origin():
    source = ROUTER.read_text(encoding="utf-8")
    assert 'request.headers.get("origin")' in source
    assert "verification base URL must match the browser request origin" in source
