from __future__ import annotations

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import re

import pytest
from pydantic import ValidationError

from app.core.workspace_regional_preferences import (
    SUPPORTED_WORKSPACE_DATE_FORMATS,
    SUPPORTED_WORKSPACE_LOCALES,
    normalize_workspace_date_format,
    normalize_workspace_language,
)
from app.schemas.workspace_settings_v2 import WorkspaceRegionalSettingsUpdate


def test_workspace_locale_supports_global_bcp47_choices_and_legacy_default():
    assert normalize_workspace_language("en-gb") == "en-GB"
    assert normalize_workspace_language("sw-TZ") == "sw-TZ"
    assert normalize_workspace_language("English") == "English"
    with pytest.raises(ValueError):
        normalize_workspace_language("Klingon")


def test_workspace_date_formats_are_explicitly_allowlisted():
    assert normalize_workspace_date_format("DD/MM/YYYY") == "DD/MM/YYYY"
    assert normalize_workspace_date_format("YYYY-MM-DD") == "YYYY-MM-DD"
    with pytest.raises(ValueError):
        normalize_workspace_date_format("DD/MM/YY")


def test_regional_update_accepts_locale_only_or_date_format_only_changes():
    locale_payload = WorkspaceRegionalSettingsUpdate(
        expected_preferences_updated_at="2026-11-22T12:00:00",
        change_reason="Adopt institutional locale",
        language="sw-TZ",
    )
    date_payload = WorkspaceRegionalSettingsUpdate(
        expected_preferences_updated_at=None,
        change_reason="Standardize report date convention",
        date_format="DD/MM/YYYY",
    )
    assert locale_payload.language == "sw-TZ"
    assert locale_payload.timezone is None
    assert date_payload.date_format == "DD/MM/YYYY"
    assert date_payload.timezone is None


def test_regional_update_rejects_empty_or_unsupported_preferences():
    with pytest.raises(ValidationError):
        WorkspaceRegionalSettingsUpdate(
            expected_preferences_updated_at=None,
            change_reason="Change regional preferences",
        )
    with pytest.raises(ValidationError):
        WorkspaceRegionalSettingsUpdate(
            expected_preferences_updated_at=None,
            change_reason="Change regional preferences",
            language="Klingon",
        )
    with pytest.raises(ValidationError):
        WorkspaceRegionalSettingsUpdate(
            expected_preferences_updated_at=None,
            change_reason="Change regional preferences",
            date_format="DD/MM/YY",
        )
    with pytest.raises(ValidationError):
        WorkspaceRegionalSettingsUpdate(
            expected_preferences_updated_at=None,
            change_reason="Change regional preferences",
            language=None,
        )


def test_regional_service_updates_locale_and_date_format_atomically(monkeypatch):
    from app.services.workspace_settings_v2 import service

    now = datetime(2026, 11, 22, 12, 0)
    workspace = SimpleNamespace(
        id=101,
        name="Institutional Workspace",
        description=None,
        created_at=now,
        updated_at=now,
    )
    preferences = SimpleNamespace(
        workspace_id=101,
        timezone="Africa/Dar_es_Salaam",
        language="English",
        currency="USD",
        date_format="YYYY-MM-DD",
        auto_refresh=True,
        auto_save=True,
        created_at=now,
        updated_at=now,
    )

    class FakeQuery:
        def __init__(self, row):
            self.row = row
        def filter(self, *_args, **_kwargs):
            return self
        def with_for_update(self):
            return self
        def first(self):
            return self.row

    class FakeDb:
        def __init__(self):
            self.commits = 0
            self.rollbacks = 0
        def query(self, model):
            if model.__name__ == "Workspace":
                return FakeQuery(workspace)
            if model.__name__ == "WorkspacePreferences":
                return FakeQuery(preferences)
            return FakeQuery(None)
        def flush(self):
            pass
        def commit(self):
            self.commits += 1
        def rollback(self):
            self.rollbacks += 1

    events = []
    monkeypatch.setattr(service, "log_audit_event", lambda db, **kwargs: events.append(kwargs))
    monkeypatch.setattr(
        service,
        "get_workspace_settings_overview",
        lambda db, **kwargs: {
            "preferences": {
                "timezone": preferences.timezone,
                "language": preferences.language,
                "date_format": preferences.date_format,
                "updated_at": preferences.updated_at.isoformat(),
            }
        },
    )

    db = FakeDb()
    result = service.update_workspace_regional_preferences(
        db,
        workspace_id=101,
        actor_user_id=7,
        expected_preferences_updated_at=now.isoformat(),
        timezone_name=None,
        language="sw-TZ",
        date_format="DD/MM/YYYY",
        change_reason="Adopt institutional locale",
    )

    assert preferences.timezone == "Africa/Dar_es_Salaam"
    assert preferences.language == "sw-TZ"
    assert preferences.date_format == "DD/MM/YYYY"
    assert result["preferences"]["language"] == "sw-TZ"
    assert result["preferences"]["date_format"] == "DD/MM/YYYY"
    assert db.commits == 1
    assert db.rollbacks == 0
    assert len(events) == 1
    assert events[0]["event_type"] == "workspace.settings.regional.updated"
    assert events[0]["old_state"] == {"language": "English", "date_format": "YYYY-MM-DD"}
    assert events[0]["new_state"] == {"language": "sw-TZ", "date_format": "DD/MM/YYYY"}
    assert events[0]["metadata"]["changed_fields"] == ["date_format", "language"]
    assert events[0]["metadata"]["presentation_preferences_only"] is True
    assert events[0]["metadata"]["display_timezone_only"] is False
    assert events[0]["commit"] is False


def test_regional_route_forwards_only_explicitly_supplied_fields():
    route_path = Path(__file__).resolve().parents[1] / "app" / "api" / "routes" / "workspace_settings_v2.py"
    source = route_path.read_text(encoding="utf-8")
    regional_start = source.index('@router.patch("/workspaces/{workspace_id}/settings/v2/regional")')
    regional_end = source.index('@router.get("/workspaces/{workspace_id}/settings/v2/institutional-profile")')
    route = source[regional_start:regional_end]
    assert "timezone_name=payload.timezone" in route
    assert "language=payload.language" in route
    assert "date_format=payload.date_format" in route
    assert "WORKSPACE_SETTINGS_MANAGE" in route


def test_frontend_locale_and_date_options_match_backend_allowlists():
    api_path = (
        Path(__file__).resolve().parents[2]
        / "frontend" / "src" / "lib" / "workspace-settings-v2-api.ts"
    )
    source = api_path.read_text(encoding="utf-8")
    locale_block = re.search(
        r"export const WORKSPACE_LANGUAGE_OPTIONS = \[([\s\S]*?)\] as const;", source
    )
    date_block = re.search(
        r"export const WORKSPACE_DATE_FORMAT_OPTIONS = \[([\s\S]*?)\] as const;", source
    )
    assert locale_block and date_block
    frontend_locales = set(re.findall(r'\{ value: "([^"]+)"', locale_block.group(1)))
    frontend_formats = set(re.findall(r'\{ value: "([^"]+)"', date_block.group(1)))
    assert frontend_locales == set(SUPPORTED_WORKSPACE_LOCALES)
    assert frontend_formats == set(SUPPORTED_WORKSPACE_DATE_FORMATS)


def test_settings_page_exposes_locale_date_controls_and_changed_field_payloads():
    page_path = (
        Path(__file__).resolve().parents[2]
        / "frontend" / "src" / "components" / "settings-v2" / "WorkspaceSettingsV2Page.tsx"
    )
    source = page_path.read_text(encoding="utf-8")
    assert 'id="settings-workspace-language"' in source
    assert 'id="settings-workspace-date-format"' in source
    assert "languageChanged ? { language: languageDraft } : {}" in source
    assert "dateFormatChanged ? { date_format: dateFormatDraft } : {}" in source
    assert "setWorkspaceRegionalPreferences({" in source
    assert "timezone: result.preferences.timezone" in source
    assert "language: result.preferences.language" in source
    assert "dateFormat: result.preferences.date_format" in source
    assert "updatedAt: result.preferences.updated_at" in source
