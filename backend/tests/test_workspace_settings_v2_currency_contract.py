from __future__ import annotations

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.workspace_settings_v2 import WorkspaceRegionalSettingsUpdate
from app.services.workspace_settings_v2 import service


class _FakeQuery:
    def __init__(self, row):
        self.row = row

    def filter(self, *_args, **_kwargs):
        return self

    def with_for_update(self):
        return self

    def first(self):
        return self.row


class _FakeDb:
    def __init__(self, workspace, preferences=None):
        self.workspace = workspace
        self.preferences = preferences
        self.commits = 0
        self.rollbacks = 0
        self.flushes = 0

    def query(self, model):
        if model is service.Workspace:
            return _FakeQuery(self.workspace)
        if model is service.WorkspacePreferences:
            return _FakeQuery(self.preferences)
        raise AssertionError(f"Unexpected query model: {model!r}")

    def add(self, row):
        self.preferences = row

    def flush(self):
        self.flushes += 1

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def _workspace(now):
    return SimpleNamespace(
        id=101,
        name="Regional Currency Acceptance Workspace",
        description=None,
        created_at=now,
        updated_at=now,
    )


def test_regional_schema_accepts_currency_only_and_normalizes_case():
    payload = WorkspaceRegionalSettingsUpdate(
        expected_preferences_updated_at=None,
        change_reason="Set workspace reporting currency",
        currency="tzs",
    )
    assert payload.currency == "TZS"
    assert payload.timezone is None
    assert payload.language is None
    assert payload.date_format is None


@pytest.mark.parametrize("value", ["US", "USDD", "U$D", "ï¼‘ï¼’ï¼“", "   "])
def test_regional_schema_rejects_malformed_currency_tokens(value):
    with pytest.raises(ValidationError):
        WorkspaceRegionalSettingsUpdate(
            expected_preferences_updated_at=None,
            change_reason="Set workspace reporting currency",
            currency=value,
        )


def test_currency_only_regional_update_persists_and_audits_atomically(monkeypatch):
    now = datetime(2026, 12, 4, 16, 0, 0)
    db = _FakeDb(_workspace(now))
    events = []

    monkeypatch.setattr(
        service,
        "log_audit_event",
        lambda _db, **kwargs: events.append(kwargs),
    )
    monkeypatch.setattr(
        service,
        "get_workspace_settings_overview",
        lambda _db, **_kwargs: {"preferences": {"currency": _db.preferences.currency}},
    )

    result = service.update_workspace_regional_preferences(
        db,
        workspace_id=101,
        actor_user_id=7,
        expected_preferences_updated_at=None,
        currency="tzs",
        change_reason="Set workspace reporting currency",
    )

    assert db.preferences.currency == "TZS"
    assert result["preferences"]["currency"] == "TZS"
    assert db.flushes == 1
    assert db.commits == 1
    assert db.rollbacks == 0
    assert len(events) == 1
    event = events[0]
    assert event["event_type"] == "workspace.settings.regional.updated"
    assert event["old_state"] == {"currency": "USD"}
    assert event["new_state"] == {"currency": "TZS"}
    assert event["metadata"]["changed_fields"] == ["currency"]
    assert event["metadata"]["presentation_preferences_only"] is False
    assert event["metadata"]["reporting_currency_changed"] is True
    assert event["metadata"]["display_timezone_only"] is False
    assert event["commit"] is False


def test_regional_service_rejects_malformed_currency_before_database_access():
    with pytest.raises(ValueError, match="three-letter ASCII currency code"):
        service.update_workspace_regional_preferences(
            object(),
            workspace_id=101,
            actor_user_id=7,
            expected_preferences_updated_at=None,
            currency="U$D",
            change_reason="Set workspace reporting currency",
        )


def test_workspace_time_context_includes_existing_reporting_currency():
    now = datetime(2026, 12, 4, 16, 0, 0)
    preferences = SimpleNamespace(
        timezone="Africa/Dar_es_Salaam",
        language="sw-TZ",
        currency="TZS",
        date_format="DD/MM/YYYY",
        updated_at=now,
    )
    db = _FakeDb(_workspace(now), preferences)

    result = service.get_workspace_time_context(db, workspace_id=101)

    assert result["workspace_id"] == 101
    assert result["currency"] == "TZS"
    assert result["timezone"] == "Africa/Dar_es_Salaam"
    assert result["language"] == "sw-TZ"
    assert result["date_format"] == "DD/MM/YYYY"


def test_workspace_time_context_uses_system_currency_default_without_preferences():
    now = datetime(2026, 12, 4, 16, 0, 0)
    db = _FakeDb(_workspace(now), None)

    result = service.get_workspace_time_context(db, workspace_id=101)

    assert result["currency"] == "USD"
    assert result["source"] == "system_defaults"


def test_regional_route_forwards_currency_through_existing_settings_gate():
    route_path = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "api"
        / "routes"
        / "workspace_settings_v2.py"
    )
    source = route_path.read_text(encoding="utf-8")
    regional_start = source.index(
        '@router.patch("/workspaces/{workspace_id}/settings/v2/regional")'
    )
    regional_end = source.index(
        '@router.get("/workspaces/{workspace_id}/settings/v2/institutional-profile")'
    )
    route = source[regional_start:regional_end]

    assert "currency=payload.currency" in route
    assert "WORKSPACE_SETTINGS_MANAGE" in route
    assert '"feature.administration.page.settings.access"' in route