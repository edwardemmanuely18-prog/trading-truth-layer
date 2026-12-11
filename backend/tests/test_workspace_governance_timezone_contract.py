from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "frontend/src/app/workspace/[workspaceId]/claim-operations/governance/page.tsx"
SOURCE = PAGE.read_text(encoding="utf-8-sig")


def test_claim_governance_reads_the_shared_workspace_timezone():
    assert 'import { useWorkspaceTime } from "../../../../../components/WorkspaceTimeProvider";' in SOURCE
    assert "timezone: workspaceTimezone" in SOURCE
    assert "timezone={workspaceTimezone}" in SOURCE
    assert "formatDate(\n                      record.created_at,\n                      timezone" in SOURCE
    assert 'timeZone: "Africa/Nairobi"' not in SOURCE


def test_claim_governance_surfaces_workspace_timezone_load_failures():
    assert 'workspaceTimeStatus === "loading"' in SOURCE
    assert 'workspaceTimeStatus === "error"' in SOURCE
    assert "refreshWorkspaceTime" in SOURCE
    assert 'role="alert"' in SOURCE
    assert "temporarily shown in UTC" in SOURCE


def test_claim_governance_passes_workspace_regional_preferences_to_record_table():
    # The table must receive the resolved workspace timezone, locale and date format.
    assert "timezone={workspaceTimezone}" in SOURCE
    assert "locale={workspaceLocale}" in SOURCE
    assert "dateFormat={workspaceDateFormat}" in SOURCE

    # The component declares all three props explicitly and applies them together.
    assert "function RecordTable({\n  title,\n  records,\n  timezone,\n  locale,\n  dateFormat,\n}: {" in SOURCE
    assert "  timezone: string;\n  locale: string;\n  dateFormat: string;" in SOURCE
    assert "formatDate(\n                      record.created_at,\n                      timezone,\n                      locale,\n                      dateFormat,\n                    )" in SOURCE
