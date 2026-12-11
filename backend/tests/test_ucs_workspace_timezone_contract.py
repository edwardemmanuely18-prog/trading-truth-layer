from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UCS_PAGE = ROOT / "frontend/src/app/workspace/[workspaceId]/ucs/[id]/page.tsx"
TIMEZONE_HELPER = ROOT / "frontend/src/components/claim-operations/v2WorkspaceTimezone.ts"
WORKSPACE_LAYOUT = ROOT / "frontend/src/app/workspace/[workspaceId]/layout.tsx"
UCS = UCS_PAGE.read_text(encoding="utf-8-sig")
TIMEZONE = TIMEZONE_HELPER.read_text(encoding="utf-8-sig")
LAYOUT = WORKSPACE_LAYOUT.read_text(encoding="utf-8-sig")


def test_ucs_live_display_preferences_come_from_workspace_time_provider():
    assert 'import { useWorkspaceTime } from "@/components/WorkspaceTimeProvider";' in UCS
    assert "timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat" in UCS
    assert "resolveV2WorkspaceTimezone" not in UCS
    assert "workspaceTimezone={workspaceTimezone}" in UCS
    assert "WorkspaceTimeProvider workspaceId={workspaceId}>{children}</WorkspaceTimeProvider>" in LAYOUT


def test_historical_snapshot_timezone_is_read_separately_and_not_used_as_live_preference():
    assert "readV2SnapshotDisplayTimezone" in UCS
    assert "historicalSnapshotTimezone" in UCS
    assert "Snapshot display timezone metadata (retained)" in UCS
    assert "display_timezone =" not in UCS
    assert "display_timezone:" not in UCS


def test_snapshot_timezone_reader_does_not_invent_a_timezone_when_metadata_is_absent():
    assert "export function readV2SnapshotDisplayTimezone" in TIMEZONE
    assert "return null;" in TIMEZONE
    assert "return readV2SnapshotDisplayTimezone(claimEvidenceIntelligence) ?? DEFAULT_V2_WORKSPACE_TIMEZONE;" in TIMEZONE


def test_ucs_analytics_timestamp_formatters_accept_explicit_workspace_preferences():
    assert 'function formatAnalyticsTimestamp(value: unknown, timeZone: string, locale = "en-GB", dateFormat?: string)' in UCS
    assert 'function formatAnalyticsPeriod(value: unknown, timeZone: string, locale = "en-GB", dateFormat?: string)' in UCS
    assert 'timeZone = "Africa/Dar_es_Salaam"' not in UCS
    assert "formatAnalyticsPeriod(item.measurement_period, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in UCS


def test_analytics_date_only_values_remain_calendar_dates_without_timezone_shift():
    marker = 'if (/^\\d{4}-\\d{2}-\\d{2}$/.test(raw)) {'
    start = UCS.index("function formatAnalyticsTimestamp")
    end = UCS.index("function sameAnalyticsInstant", start)
    block = UCS[start:end]
    assert marker in block
    assert 'formatWorkspaceDateOnly(raw, "UTC", locale, dateFormat)' in block
    assert ' (date only)' in block
