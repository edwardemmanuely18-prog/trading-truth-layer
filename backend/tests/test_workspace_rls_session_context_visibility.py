from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.api.workspace_rls_scope import with_workspace_rls_context
from app.core.rls_context import (
    apply_rls_context_after_begin,
    context_values,
    inherit_active_workspace_rls_context,
    set_rls_context,
    set_rls_workspace_context,
    verified_workspace_rls_scope,
    verified_agent_command_workspace_rls_scope,
)


class _FakeSession:
    def __init__(self) -> None:
        self.info: dict = {}
        self.bind = SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

    def get_bind(self):
        return self.bind


class _FakeConnection:
    def __init__(self) -> None:
        self.dialect = SimpleNamespace(name="postgresql")
        self.executed: list[tuple[object, dict]] = []

    def execute(self, statement, parameters):
        self.executed.append((statement, dict(parameters)))


def _new_independent_session() -> tuple[_FakeSession, dict[str, str]]:
    """Exercise the SQLAlchemy after_begin hook used by SessionLocal repos."""
    target = _FakeSession()
    connection = _FakeConnection()
    apply_rls_context_after_begin(
        target,
        SimpleNamespace(parent=None),
        connection,
    )
    assert len(connection.executed) == 1
    return target, connection.executed[0][1]


def _policy_visible_rows(rows: list[dict], workspace_setting: str) -> list[dict]:
    """Mirror the frozen TTL RLS predicate: workspace_id = ttl.workspace_id."""
    return [row for row in rows if str(row["workspace_id"]) == workspace_setting]


def test_positive_workspace_visibility_is_inherited_by_independent_repository_sessions():
    source = _FakeSession()
    # The request membership dependency is the only authority that sets this.
    set_rls_workspace_context(source, user_id=17, workspace_id=1)
    rows = [
        {"workspace_id": 1, "record_id": "workspace-1-evidence"},
        {"workspace_id": 2, "record_id": "workspace-2-evidence"},
    ]

    with verified_workspace_rls_scope(source, workspace_id=1):
        target, settings = _new_independent_session()
        assert settings["user_id"] == "17"
        assert settings["workspace_id"] == "1"
        assert context_values(target)["workspace_id"] == "1"
        visible = _policy_visible_rows(rows, settings["workspace_id"])

    assert [row["record_id"] for row in visible] == ["workspace-1-evidence"]


def test_negative_cross_workspace_isolation_does_not_expose_other_workspace_rows():
    source = _FakeSession()
    set_rls_workspace_context(source, user_id=17, workspace_id=1)
    rows = [
        {"workspace_id": 1, "record_id": "workspace-1-evidence"},
        {"workspace_id": 2, "record_id": "workspace-2-evidence"},
    ]

    with pytest.raises(RuntimeError, match="VERIFIED_WORKSPACE_RLS_CONTEXT_MISMATCH"):
        with verified_workspace_rls_scope(source, workspace_id=2):
            pass

    # A separate, independently authorized request for workspace 2 receives
    # exactly workspace 2's scope; context from the first request is not reused.
    second_source = _FakeSession()
    set_rls_workspace_context(second_source, user_id=22, workspace_id=2)
    with verified_workspace_rls_scope(second_source, workspace_id=2):
        target, settings = _new_independent_session()
        visible = _policy_visible_rows(rows, settings["workspace_id"])
        assert context_values(target)["user_id"] == "22"

    assert [row["record_id"] for row in visible] == ["workspace-2-evidence"]


def test_only_verified_user_and_workspace_are_inherited_not_tokens_or_elevated_scopes():
    source = _FakeSession()
    set_rls_context(
        source,
        user_id=17,
        workspace_id=1,
        session_token_hash="a" * 64,
        platform_user_directory=True,
        platform_audit_access=True,
        iean_invitation_token_hash="b" * 64,
    )

    with verified_workspace_rls_scope(source, workspace_id=1):
        target, settings = _new_independent_session()

    assert settings["user_id"] == "17"
    assert settings["workspace_id"] == "1"
    assert settings["session_token_hash"] == ""
    assert settings["platform_user_directory"] == ""
    assert settings["platform_audit_access"] == ""
    assert settings["iean_invitation_token_hash"] == ""
    assert context_values(target)["workspace_id"] == "1"


def test_fresh_repository_session_does_not_inherit_scope_after_route_exits():
    source = _FakeSession()
    set_rls_workspace_context(source, user_id=17, workspace_id=1)

    with verified_workspace_rls_scope(source, workspace_id=1):
        scoped_target, scoped_settings = _new_independent_session()
        assert scoped_settings["workspace_id"] == "1"

    unscoped_target = _FakeSession()
    unscoped_connection = _FakeConnection()
    apply_rls_context_after_begin(
        unscoped_target,
        SimpleNamespace(parent=None),
        unscoped_connection,
    )
    assert unscoped_connection.executed == []
    assert context_values(unscoped_target)["workspace_id"] == ""



def test_existing_conflicting_repository_context_is_rejected_not_overwritten():
    source = _FakeSession()
    set_rls_workspace_context(source, user_id=17, workspace_id=1)
    target = _FakeSession()
    set_rls_workspace_context(target, user_id=22, workspace_id=2)

    with verified_workspace_rls_scope(source, workspace_id=1):
        with pytest.raises(RuntimeError, match="RLS_CONTEXT_CONFLICT_WITH_ACTIVE_WORKSPACE_SCOPE"):
            inherit_active_workspace_rls_context(target)

    assert context_values(target)["workspace_id"] == "2"
    assert context_values(target)["user_id"] == "22"


def test_route_wrapper_propagates_scope_only_for_handler_lifetime():
    source = _FakeSession()
    set_rls_workspace_context(source, user_id=17, workspace_id=1)

    @with_workspace_rls_context
    def endpoint(*, workspace_id: int, db: _FakeSession):
        target, settings = _new_independent_session()
        return target, settings

    target, settings = endpoint(workspace_id=1, db=source)
    assert settings["workspace_id"] == "1"
    assert context_values(target)["user_id"] == "17"

    unscoped = _FakeSession()
    connection = _FakeConnection()
    apply_rls_context_after_begin(unscoped, SimpleNamespace(parent=None), connection)
    assert connection.executed == []


def test_workspace_visibility_routes_are_wrapped_and_have_request_sessions():
    backend_root = Path(__file__).resolve().parents[1]
    route_root = backend_root / "app" / "api" / "routes"
    modules = (
        "provider_connections.py",
        "provider_reporting.py",
        "provider_source_context.py",
        "institutional_evidence_connectivity.py",
        "iec_general_acquisition.py",
        "iec_claim_acquisition.py",
        "evidence_registry_v2.py",
    )

    for filename in modules:
        tree = ast.parse((route_root / filename).read_text(encoding="utf-8"))
        handlers = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and any(
                isinstance(dec, ast.Call)
                and isinstance(dec.func, ast.Attribute)
                and isinstance(dec.func.value, ast.Name)
                and dec.func.value.id == "router"
                for dec in node.decorator_list
            )
        ]
        assert handlers, f"No route handlers found in {filename}"

        for handler in handlers:
            decorator_names = {
                dec.id for dec in handler.decorator_list if isinstance(dec, ast.Name)
            }
            assert "with_workspace_rls_context" in decorator_names, (
                f"{filename}:{handler.name} missing workspace RLS scope wrapper"
            )
            parameter_names = {
                arg.arg for arg in handler.args.args + handler.args.kwonlyargs
            }
            assert "workspace_id" in parameter_names, (
                f"{filename}:{handler.name} does not expose workspace_id"
            )
            assert "db" in parameter_names, (
                f"{filename}:{handler.name} does not expose its verified request Session"
            )

def test_verified_agent_command_scope_inherits_only_command_workspace():
    source = _FakeSession()

    with verified_agent_command_workspace_rls_scope(source, workspace_id=1):
        target, settings = _new_independent_session()
        assert settings["workspace_id"] == "1"
        assert settings["user_id"] == ""
        assert settings["api_client_id"] == ""
        assert context_values(target)["workspace_id"] == "1"
        assert context_values(target)["user_id"] == ""

    # Once the command-result handler exits, a fresh repository session must
    # not inherit the command workspace.
    unscoped = _FakeSession()
    connection = _FakeConnection()
    apply_rls_context_after_begin(unscoped, SimpleNamespace(parent=None), connection)
    assert connection.executed == []
    assert context_values(unscoped)["workspace_id"] == ""
    assert context_values(source)["workspace_id"] == ""


def test_agent_command_scope_rejects_existing_human_user_context():
    source = _FakeSession()
    set_rls_workspace_context(source, user_id=17, workspace_id=1)

    with pytest.raises(
        RuntimeError,
        match="AGENT_COMMAND_RLS_SCOPE_REQUIRES_NO_USER_OR_ELEVATED_CONTEXT",
    ):
        with verified_agent_command_workspace_rls_scope(source, workspace_id=1):
            pass

    assert context_values(source)["user_id"] == "17"
    assert context_values(source)["workspace_id"] == "1"


def test_agent_command_scope_rejects_mismatched_existing_workspace():
    source = _FakeSession()
    set_rls_context(source, user_id=None, workspace_id=2)

    with pytest.raises(RuntimeError, match="AGENT_COMMAND_RLS_CONTEXT_WORKSPACE_MISMATCH"):
        with verified_agent_command_workspace_rls_scope(source, workspace_id=1):
            pass

    assert context_values(source)["workspace_id"] == "2"

