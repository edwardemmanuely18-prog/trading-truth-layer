from __future__ import annotations

import ast
from pathlib import Path


BACKEND = Path(__file__).resolve().parents[2]


def _function_nodes(path: Path, names: set[str]) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    module = ast.parse(path.read_text(encoding="utf-8-sig"))
    found: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for node in ast.walk(module):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names:
            found[node.name] = node
    return found


def _assert_bootstrap_dependency_is_last(node: ast.FunctionDef | ast.AsyncFunctionDef, dependency_name: str) -> None:
    arguments = node.args.args
    names = [arg.arg for arg in arguments]
    assert names[-1] == "_artifact_integrity_runtime"
    defaults = [None] * (len(arguments) - len(node.args.defaults)) + list(node.args.defaults)
    default = defaults[-1]
    assert isinstance(default, ast.Call)
    assert isinstance(default.func, ast.Name) and default.func.id == "Depends"
    assert default.args and isinstance(default.args[0], ast.Name)
    assert default.args[0].id == dependency_name


def test_ptl_artifact_create_and_download_are_bootstrapped_after_authorization():
    path = BACKEND / "app/api/routes/public_trust_layer_v2.py"
    functions = _function_nodes(path, {"post_ptl_artifact", "download_ptl_artifact"})
    assert set(functions) == {"post_ptl_artifact", "download_ptl_artifact"}
    for node in functions.values():
        _assert_bootstrap_dependency_is_last(node, "get_ptl_artifact_integrity_runtime")
    source = path.read_text(encoding="utf-8-sig")
    assert "get_ptl_artifact_integrity_runtime" in source


def test_iis_artifact_write_and_shared_read_routes_are_bootstrapped():
    path = BACKEND / "app/api/routes/investigation_center_v2.py"
    names = {
        "submit_iis_investigation_report_version",
        "render_iis_investigation_report_pdf",
        "download_iis_investigation_report_artifact",
        "verify_iis_investigation_report_artifact",
        "generate_iis_investigation_report",
        "generate_iis_investigation_report_version",
        "recover_iis_investigation_report_generation",
        "create_iis_investigation_report_disclosure",
    }
    functions = _function_nodes(path, names)
    assert set(functions) == names
    for node in functions.values():
        _assert_bootstrap_dependency_is_last(node, "get_iis_artifact_integrity_runtime")
    source = path.read_text(encoding="utf-8-sig")
    assert "get_iis_artifact_integrity_runtime" in source


def test_bootstrap_does_not_modify_shared_database_or_activation_files():
    # The package adds a dedicated request dependency. It must not move runtime
    # initialization into get_db, global middleware, app startup or SQL.
    bootstrap = BACKEND / "app/services/artifact_integrity_v2/request_bootstrap.py"
    assert bootstrap.is_file()
    source = bootstrap.read_text(encoding="utf-8-sig")
    assert "app.state.ttl_artifact_integrity_provider_factory_v2" in source
    assert "set_rls_workspace_context" not in source
    assert "TTL_ARTIFACT_INTEGRITY_V2_MODE" in source
    assert "allow_application_append_only=False" in source
