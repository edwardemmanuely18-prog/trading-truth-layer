from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.services.workspace_settings_v2 import service
from app.models.workspace import Workspace
from app.models.workspace_preferences import WorkspacePreferences


class Query:
    def __init__(self, value):
        self.value = value

    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return self.value


class FakeDB:
    def __init__(self, workspace, preferences):
        self.workspace = workspace
        self.preferences = preferences

    def query(self, model):
        if model is Workspace:
            return Query(self.workspace)
        if model is WorkspacePreferences:
            return Query(self.preferences)
        raise AssertionError(f"Unexpected query model: {model!r}")


def test_workspace_time_context_includes_saved_locale_and_date_format():
    instant = datetime(2026, 11, 22, 12, 0)
    workspace = SimpleNamespace(id=42)
    preferences = SimpleNamespace(
        workspace_id=42,
        timezone="Africa/Dar_es_Salaam",
        language="sw-TZ",
        date_format="DD/MM/YYYY",
        updated_at=instant,
    )
    result = service.get_workspace_time_context(FakeDB(workspace, preferences), workspace_id=42)
    assert result["workspace_id"] == 42
    assert result["timezone"] == "Africa/Dar_es_Salaam"
    assert result["language"] == "sw-TZ"
    assert result["date_format"] == "DD/MM/YYYY"
    assert result["source"] == "workspace_preferences"


def test_workspace_time_context_defaults_are_backward_compatible():
    result = service.get_workspace_time_context(FakeDB(SimpleNamespace(id=9), None), workspace_id=9)
    assert result["timezone"] == "UTC"
    assert result["language"] == "English"
    assert result["date_format"] == "YYYY-MM-DD"
    assert result["source"] == "system_defaults"


def test_workspace_time_context_rejects_missing_workspace():
    with pytest.raises(service.WorkspaceSettingsNotFound):
        service.get_workspace_time_context(FakeDB(None, None), workspace_id=999)


def test_provider_contract_exposes_workspace_locale_and_date_convention():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    source = (root / "frontend" / "src" / "components" / "WorkspaceTimeProvider.tsx").read_text(encoding="utf-8")
    assert "setWorkspaceRegionalPreferences" in source
    assert "dateFormat" in source
    assert "locale" in source


def test_shared_formatter_supports_workspace_date_conventions_and_gregorian_calendar():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    source = (root / "frontend" / "src" / "lib" / "workspace-time.ts").read_text(encoding="utf-8")
    for token in ("DD/MM/YYYY", "MM/DD/YYYY", "DD MMM YYYY", "DD MMMM YYYY"):
        assert token in source
    assert "formatWorkspaceDateTimeWithPreferences" in source
    assert 'calendar: "gregory"' in source
