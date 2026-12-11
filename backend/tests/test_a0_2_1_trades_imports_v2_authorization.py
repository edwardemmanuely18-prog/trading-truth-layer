from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROUTES = BACKEND / "app" / "api" / "routes"
TRADES_PATH = ROUTES / "trades.py"
IMPORTS_PATH = ROUTES / "imports.py"


def _module(path: Path) -> tuple[str, ast.Module]:
    source = path.read_text(encoding="utf-8")
    return source, ast.parse(source, filename=str(path))


def _route_functions(tree: ast.Module) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    found: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if any(
            isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and isinstance(decorator.func.value, ast.Name)
            and decorator.func.value.id == "router"
            for decorator in node.decorator_list
        ):
            found[node.name] = node
    return found


def _argument_default(node: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> str | None:
    positional = list(node.args.args)
    defaults = list(node.args.defaults)
    first_default = len(positional) - len(defaults)
    for index, argument in enumerate(positional):
        if argument.arg == name and index >= first_default:
            return ast.unparse(defaults[index - first_default])
    for argument, default in zip(node.args.kwonlyargs, node.args.kw_defaults):
        if argument.arg == name and default is not None:
            return ast.unparse(default)
    return None


def _argument_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    return {arg.arg for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)}


def test_trade_routes_are_guarded_by_central_route_policies() -> None:
    _, tree = _module(TRADES_PATH)
    routes = _route_functions(tree)
    expected = {
        "list_trades": "trades.list",
        "get_workspace_usage": "trades.metrics.read",
        "create_trade": "trades.create",
        "update_trade": "trades.update",
        "delete_trade": "trades.delete",
        "import_trades_csv": "trades.csv_import",
        "strategy_performance": "trades.strategy_performance.read",
    }
    assert set(routes) == set(expected)
    for name, policy_id in expected.items():
        node = routes[name]
        assert "access" in _argument_names(node), name
        default = _argument_default(node, "access") or ""
        assert "require_route_policy" in default, name
        assert policy_id in default, (name, default)


def test_trade_routes_do_not_use_legacy_membership_roles() -> None:
    source, _ = _module(TRADES_PATH)
    for legacy in (
        "require_workspace_member",
        "require_workspace_operator_or_owner",
        "WorkspaceMembership",
        "get_current_user",
        "current_user: User",
    ):
        assert legacy not in source
    assert "/debug/trades" not in source


def test_trade_csv_import_is_attributed_to_authenticated_v2_user() -> None:
    source, _ = _module(TRADES_PATH)
    assert 'actor_user_id=access.user_id' in source
    assert "require_route_policy('trades.csv_import')" in source


def test_all_workspace_import_routes_use_v2_domain_guard() -> None:
    _, tree = _module(IMPORTS_PATH)
    routes = _route_functions(tree)
    dynamic_workspace_routes = {"ingest_webhook_trades", "get_import_batch"}
    assert "ingest_webhook_trades" in routes
    assert "get_import_batch" in routes

    for name, node in routes.items():
        if name in dynamic_workspace_routes:
            continue
        assert "access" in _argument_names(node), name
        default = _argument_default(node, "access") or ""
        assert "require_route_policy" in default, name
        expected_policy = "imports.list" if name == "list_import_batches" else {
            "create_import_batch": "imports.create",
            "upload_import_file": "imports.upload",
            "preview_import_file": "imports.preview",
            "confirm_import_preview": "imports.preview.confirm",
            "upload_csv_import": "imports.csv_upload",
            "enable_auto_import": "imports.auto_enable",
            "configure_auto_import": "imports.auto_configure",
            "enable_stream_import": "imports.stream_enable",
            "ingest_stream_event": "imports.stream_event",
            "confirm_import_preview_legacy": "imports.legacy_confirm",
            "reject_import_preview": "imports.legacy_reject",
        }[name]
        assert expected_policy in default, (name, default)


def test_body_and_object_resolved_import_routes_use_canonical_resolver() -> None:
    source, tree = _module(IMPORTS_PATH)
    routes = _route_functions(tree)
    for name in ("ingest_webhook_trades", "get_import_batch"):
        node = routes[name]
        names = _argument_names(node)
        assert "request" in names
        assert "current_user" in names
        assert "get_current_user" in source
        assert "_resolve_import_workspace_access" in ast.unparse(node)
    assert "get_v2_workspace_authorization" in source
    assert "require_domain_level" in source
    assert 'minimum_level="operating"' in source
    assert 'minimum_level="read_only"' in source


def test_import_preview_sessions_are_bound_to_route_workspace() -> None:
    source, _ = _module(IMPORTS_PATH)
    assert source.count("preview_session.workspace_id != workspace_id") >= 2
    # One check belongs to the current preview confirmation route, and two to
    # the legacy confirm/reject endpoints.


def test_import_writes_record_the_authenticated_actor() -> None:
    source, _ = _module(IMPORTS_PATH)
    assert source.count("actor_user_id=access.user_id") >= 4


def test_import_routes_do_not_use_legacy_membership_guard() -> None:
    source, _ = _module(IMPORTS_PATH)
    assert "require_workspace_member" not in source


def test_no_workspace_import_handler_is_left_unguarded() -> None:
    _, tree = _module(IMPORTS_PATH)
    routes = _route_functions(tree)
    assert len(routes) == 14
    expected = {
        "list_import_batches", "create_import_batch", "ingest_webhook_trades",
        "upload_import_file", "preview_import_file", "confirm_import_preview",
        "upload_csv_import", "enable_auto_import", "configure_auto_import",
        "enable_stream_import", "ingest_stream_event", "get_import_batch",
        "confirm_import_preview_legacy", "reject_import_preview",
    }
    assert set(routes) == expected
