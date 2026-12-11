from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UCS_PAGE = ROOT / "frontend/src/app/workspace/[workspaceId]/ucs/[id]/page.tsx"
UCS = UCS_PAGE.read_text(encoding="utf-8-sig")


def test_ucs_formatter_uses_shared_workspace_locale_date_and_timezone():
    start = UCS.index("function formatDateTime(")
    end = UCS.index("function formatDeclaredScopeBound(", start)
    formatter = UCS[start:end]
    assert 'timeZone = "UTC", locale = "en-GB", dateFormat?: string' in formatter
    assert "formatWorkspaceDateTime(" in formatter
    assert "displayZone," in formatter
    assert "timeZoneName: \"short\"" in formatter
    assert "locale," in formatter
    assert "dateFormat," in formatter
    assert 'timeZone: "Africa/Nairobi"' not in formatter
    assert 'return `${formatter.format(parsed)} EAT`' not in formatter


def test_ucs_formatter_preserves_calendar_dates_without_timezone_shift():
    start = UCS.index("function formatDateTime(")
    end = UCS.index("function formatDeclaredScopeBound(", start)
    formatter = UCS[start:end]
    assert "Date-only scope values are calendar dates, not instants" in formatter
    assert 'formatWorkspaceDateOnly(normalized, "UTC", locale, dateFormat)' in formatter


def test_ucs_eat_source_suffix_is_normalized_as_source_offset_not_display_zone():
    start = UCS.index("function formatDateTime(")
    end = UCS.index("function formatDeclaredScopeBound(", start)
    formatter = UCS[start:end]
    assert '"$1+03:00"' in formatter
    assert "timeZone: displayZone" not in formatter  # the shared formatter receives displayZone as its timezone argument
    assert "displayZone," in formatter


def test_plane_a_and_plane_b_receive_live_workspace_presentation_preferences():
    plane_a = UCS[UCS.index("function PlaneASection("):UCS.index("function PlaneBSection(")]
    plane_b_start = UCS.index("function PlaneBSection(")
    plane_b = UCS[plane_b_start:plane_b_start + 2600]
    assert "workspaceTimezone: string;" in plane_a
    assert "workspaceLocale: string;" in plane_a
    assert "workspaceDateFormat: string;" in plane_a
    assert "formatDateTime(definition.created_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in plane_a
    assert "workspaceLocale: string;" in plane_b
    assert "workspaceDateFormat: string;" in plane_b
    assert "formatDateTime(evidence.generated_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in UCS


def test_materialized_and_governance_timestamp_surfaces_receive_workspace_preferences():
    required = [
        "formatDateTime(evidence.generated_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)",
        "formatDateTime(verification.generated_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)",
        "formatDateTime(readStringField(record.created_at), workspaceTimezone, workspaceLocale, workspaceDateFormat)",
        "formatDateTime(validObservations[0].timestamp, workspaceTimezone, workspaceLocale, workspaceDateFormat)",
        "formatDateTime(observation.timestamp, workspaceTimezone, workspaceLocale, workspaceDateFormat)",
    ]
    for expression in required:
        assert expression in UCS, expression


def test_scope_helpers_accept_preferences_and_preserve_calendar_date_semantics():
    assert 'function formatDeclaredScopeBound(value: string | null | undefined, timeZone = "UTC", locale = "en-GB", dateFormat?: string)' in UCS
    scope = UCS[UCS.index("function scopePeriod("):UCS.index("function joinValues(")]
    assert 'locale = "en-GB"' in scope
    assert "dateFormat?: string" in scope
    assert "formatDateTime(scope.period_start, timeZone, locale, dateFormat)" in scope
    assert "value={scopePeriod(definition.scope, workspaceTimezone, workspaceLocale, workspaceDateFormat)}" in UCS


def test_ucs_page_has_no_hardcoded_nairobi_display_timezone():
    assert 'timeZone: "Africa/Nairobi"' not in UCS
    assert 'return `${formatter.format(parsed)} EAT`' not in UCS
