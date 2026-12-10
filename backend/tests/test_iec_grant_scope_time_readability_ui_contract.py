"""Wave 17F readability and onboarding safety contracts for IEC grants."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "frontend/src/app/workspace/[workspaceId]/institutional-evidence-connectivity/[profileId]/page.tsx"
SOURCE = PAGE.read_text(encoding="utf-8-sig")


def test_lab_start_steps_are_visible_when_catalogue_is_unavailable():
    assert "backend/scripts/run_iec_institutional_systems_lab_api.ps1" in SOURCE
    assert "RUN_IEC_INSTITUTIONAL_SYSTEMS_LAB_LOCAL_API" in SOURCE
    assert "frontend on localhost:3001 does not start the source API automatically" in SOURCE
    assert "Reload local sample catalogue" in SOURCE


def test_manual_api_mode_is_explained_and_remains_explicit():
    assert 'option value="MANUAL">Manual configuration · standalone API</option>' in SOURCE
    assert "Connect a standalone institution-owned API manually. Endpoint paths and schema details are advanced settings." in SOURCE


def test_manual_grant_scope_uses_structured_dimension_and_identifier_controls():
    assert 'aria-label="Build authorized source scope"' in SOURCE
    assert 'Exact source identifier{currentSourceScopeValues.length > 0 ? <select' in SOURCE
    assert "updateManualGrantScopeDimension(event.target.value)" in SOURCE
    assert "The manual JSON editor is intentionally not shown here." in SOURCE
    # Raw JSON remains available only under an advanced disclosure, not as the default field.
    assert 'summary className="cursor-pointer text-xs font-semibold text-slate-600">Advanced: edit multi-dimension scope JSON</summary>' in SOURCE
    assert 'Authorized scope (JSON object)<textarea' not in SOURCE


def test_local_lab_scope_does_not_fall_back_to_manual_json_when_catalogue_is_missing():
    assert "selectedGrantIsLocalLabConnection ? (" in SOURCE
    assert 'aria-label="Synthetic scope unavailable until the lab is running"' in SOURCE
    assert "The manual JSON editor is intentionally not shown here." in SOURCE


def test_grant_time_preview_uses_the_authoritative_workspace_timezone():
    assert 'import { useWorkspaceTime } from "../../../../../components/WorkspaceTimeProvider";' in SOURCE
    assert 'function grantTimeBoundDisplay(value?: string | null, timezone = "UTC", locale = "en-US", dateFormat = "YYYY-MM-DD")' in SOURCE
    assert 'formatWorkspaceDateTime(parsed, timezone' in SOURCE
    assert 'timeZoneName: "short"' in SOURCE
    assert "grantTimeBoundDisplay(grantAuthorizedTimeStart, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in SOURCE
    assert "grantTimeBoundDisplay(grantAuthorizedTimeEnd, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in SOURCE
    assert "selected workspace timezone ({workspaceTimezone})" in SOURCE
    assert 'timeZone: "Africa/Nairobi"' not in SOURCE
    assert 'return `${formatted} EAT`' not in SOURCE
    assert "submitted as UTC ISO-8601" in SOURCE


def test_workspace_timezone_load_failures_are_explicit_in_iec():
    assert 'status: workspaceTimeStatus' in SOURCE
    assert 'error: workspaceTimeError' in SOURCE
    assert 'refreshWorkspaceTime' in SOURCE
    assert 'role="alert"' in SOURCE
    assert "temporarily shown in UTC" in SOURCE


def test_iec_date_only_values_are_not_shifted_by_workspace_timezone():
    assert 'if (/^\\d{4}-\\d{2}-\\d{2}$/.test(normalized))' in SOURCE
    assert '(date only)' in SOURCE


def test_scope_and_time_backend_contracts_remain_authoritative():
    assert "JSON.parse(grantAuthorizedScopeJson)" in SOURCE
    assert "authorized_scope: authorizedScope" in SOURCE
    assert "authorizedTimeStart.toISOString()" in SOURCE
    assert "authorizedTimeEnd.toISOString()" in SOURCE


def test_saved_grant_time_window_is_readable_with_exact_json_available_on_demand():
    assert 'Authorized time window</div>' in SOURCE
    assert 'grantStoredTimeBound(grant.authorized_time_scope?.start, workspaceTimezone, workspaceLocale, workspaceDateFormat)' in SOURCE
    assert 'grantStoredTimeBound(grant.authorized_time_scope?.end, workspaceTimezone, workspaceLocale, workspaceDateFormat)' in SOURCE
    assert 'View exact UTC time-scope JSON' in SOURCE
    assert 'function grantStoredTimeBound(value: unknown, timezone = "UTC", locale = "en-US", dateFormat = "YYYY-MM-DD")' in SOURCE
