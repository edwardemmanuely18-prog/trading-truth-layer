from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

from app.core.rls_context import (
    context_values,
    inherit_active_workspace_rls_context,
    set_rls_workspace_context,
)
from app.api.routes import notifications_v2


class FakeSession:
    def __init__(self):
        self.info = {}
        self.closed = False
        self.bind = SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

    def get_bind(self):
        return self.bind

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self):
        self.dialect = SimpleNamespace(name="postgresql")
        self.executed = []

    def execute(self, statement, parameters):
        self.executed.append(dict(parameters))


def test_sse_poll_enters_verified_scope_only_for_one_sync_database_batch(monkeypatch):
    source = FakeSession()
    set_rls_workspace_context(source, user_id=17, workspace_id=9)
    repository_session = FakeSession()
    captured = {}

    monkeypatch.setattr(notifications_v2, "SessionLocal", lambda: repository_session)

    def fake_list(session, **kwargs):
        captured.update(kwargs)
        # Mirror SQLAlchemy after_begin: the active verified pair is inherited
        # when the fresh repository session starts its first transaction.
        assert inherit_active_workspace_rls_context(session) is True
        assert context_values(session)["user_id"] == "17"
        assert context_values(session)["workspace_id"] == "9"
        return {"cursor": "next", "events": [], "has_more": False}

    monkeypatch.setattr(notifications_v2, "list_recipient_notification_updates", fake_list)

    result = notifications_v2._fetch_notifications_updates_in_verified_scope(
        source_session=source,
        workspace_id=9,
        recipient_user_id=17,
        cursor=None,
    )

    assert result["cursor"] == "next"
    assert captured == {
        "workspace_id": 9,
        "recipient_user_id": 17,
        "cursor": None,
        "limit": notifications_v2._SSE_MAX_EVENTS_PER_POLL,
    }
    assert repository_session.closed is True

    # After the one synchronous poll exits, the current context must not retain
    # the verified pair and must not leak into a later unrelated operation.
    unrelated = FakeSession()
    assert inherit_active_workspace_rls_context(unrelated) is False
    assert context_values(unrelated)["workspace_id"] == ""


def test_sse_scope_helper_is_sync_and_contains_no_async_suspension():
    source_path = Path(notifications_v2.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    helper = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_fetch_notifications_updates_in_verified_scope"
    )
    assert not any(isinstance(node, (ast.Await, ast.Yield, ast.YieldFrom)) for node in ast.walk(helper))

    stream = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "event_generator"
    )
    # The async generator delegates each polling unit to the synchronous helper;
    # it does not open the ContextVar scope itself.
    assert not any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "verified_workspace_rls_scope"
        for node in ast.walk(stream)
    )


def test_sse_poll_scope_is_reset_when_repository_query_raises(monkeypatch):
    import pytest

    source = FakeSession()
    set_rls_workspace_context(source, user_id=17, workspace_id=9)
    repository_session = FakeSession()
    monkeypatch.setattr(notifications_v2, "SessionLocal", lambda: repository_session)

    def fail(*args, **kwargs):
        assert inherit_active_workspace_rls_context(repository_session) is True
        raise RuntimeError("simulated repository failure")

    monkeypatch.setattr(notifications_v2, "list_recipient_notification_updates", fail)
    with pytest.raises(RuntimeError, match="simulated repository failure"):
        notifications_v2._fetch_notifications_updates_in_verified_scope(
            source_session=source,
            workspace_id=9,
            recipient_user_id=17,
            cursor=None,
        )

    assert repository_session.closed is True
    unrelated = FakeSession()
    assert inherit_active_workspace_rls_context(unrelated) is False
    assert context_values(unrelated)["workspace_id"] == ""
