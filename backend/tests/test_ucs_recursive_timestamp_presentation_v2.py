from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UCS_PAGE = ROOT / "frontend/src/app/workspace/[workspaceId]/ucs/[id]/page.tsx"
UCS = UCS_PAGE.read_text(encoding="utf-8-sig")


def _section(start_marker: str, end_marker: str) -> str:
    start = UCS.index(start_marker)
    end = UCS.index(end_marker, start)
    return UCS[start:end]


def test_materialized_record_recursive_fields_receive_workspace_preferences():
    section = _section("function MaterializedRecordSection(", "function isDateTimeField(")
    assert "locale: workspaceLocale, dateFormat: workspaceDateFormat" in section
    assert "timeZone={workspaceTimezone}" in section
    assert "locale={workspaceLocale}" in section
    assert "dateFormat={workspaceDateFormat}" in section
    assert "renderRecordFieldValue(key, item, timeZone, locale, dateFormat)" in section
    assert "formatDateTime(value, timeZone, locale, dateFormat)" in section
    assert "renderUnknown(item, timeZone, locale, dateFormat)" in section


def test_generic_nested_value_renderer_propagates_preferences_recursively():
    renderer = UCS[UCS.index("function renderUnknown("):]
    assert 'function renderUnknown(value: unknown, timeZone = "UTC", locale = "en-GB", dateFormat?: string)' in renderer
    assert "formatDateTime(value, timeZone, locale, dateFormat)" in renderer
    assert "renderUnknown(item, timeZone, locale, dateFormat)" in renderer


def test_authority_scope_nested_periods_receive_workspace_preferences():
    section = _section("function AuthorityScopeFieldCard(", "function AuthorityFieldCard(")
    assert "locale: workspaceLocale, dateFormat: workspaceDateFormat" in section
    assert "authorityScopeReadableValue(periodStart, \"start\", workspaceTimezone, workspaceLocale, workspaceDateFormat)" in section
    assert "authorityScopeReadableValue(periodEnd, \"end\", workspaceTimezone, workspaceLocale, workspaceDateFormat)" in section
    helper = _section("function authorityScopeReadableValue(", "function AuthorityScopeFieldCard(")
    assert "formatDateTime(text, timeZone, locale, dateFormat)" in helper
    assert 'authorityScopeReadableValue(item, "", timeZone, locale, dateFormat)' in helper


def test_structured_analytical_observations_use_workspace_preferences():
    section = _section("function StructuredAnalyticalValueDetails(", "function formatUnknownScalar(")
    assert "locale: workspaceLocale, dateFormat: workspaceDateFormat" in section
    assert "formatDateTime(row.timestamp, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in section
    assert "formatDateTime(timestamp, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in section
    assert "formatUnknownScalar(child, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in section
    assert "formatUnknownScalar(itemValue, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in section


def test_recursive_unknown_scalar_formatter_preserves_preferences():
    helper = _section("function formatUnknownScalar(", "function formatDisplayText(")
    assert 'function formatUnknownScalar(value: unknown, timeZone = "UTC", locale = "en-GB", dateFormat?: string)' in helper
    assert "formatDateTime(value, timeZone, locale, dateFormat)" in helper
    assert "formatDateTime(String(item), timeZone, locale, dateFormat)" in helper
    assert "formatUnknownScalar(item, timeZone, locale, dateFormat)" in helper


def test_analytical_series_summary_accepts_explicit_preferences():
    helper = _section("function analyticalValueSummary(", "function StructuredAnalyticalValueDetails(")
    assert 'timeZone = "UTC", locale = "en-GB", dateFormat?: string' in helper
    assert "formatDateTime(first.timestamp, timeZone, locale, dateFormat)" in helper
    assert "formatDateTime(timestamps[0], timeZone, locale, dateFormat)" in helper


def test_structured_governance_profile_passes_preferences_into_observation_values():
    helper = _section("function GovernanceStructuredObservationProfile(", "function CompactAnalyticsMaterializationProfile(")
    assert "locale: string;" in helper
    assert "dateFormat: string;" in helper
    assert "formatInstitutionalStructuredObservationValue(" in helper
    assert "measurement,\n                    timeZone, locale, dateFormat," in helper


def test_das_compact_summaries_use_explicit_workspace_preferences():
    helper = _section("function compactDASOutputSummary(", "type InterpretationSection =")
    assert 'timeZone = "UTC", locale = "en-GB", dateFormat?: string' in helper
    assert "formatUnknownScalar(item, timeZone, locale, dateFormat)" in helper
    assert "analyticalValueSummary(value, measurement?.unit, measurement?.currency, timeZone, locale, dateFormat)" in helper
    card = _section("function DASCalculatedOutputCard(", "function CILFindingCategory(")
    assert "locale: workspaceLocale, dateFormat: workspaceDateFormat" in card
    assert "compactDASOutputSummary(key, value, measurement, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in card


def test_claim_analytics_output_rows_use_workspace_preferences():
    section = _section("function ClaimAnalyticsIntelligence(", "function PublicTrustIntelligence(")
    assert "locale: workspaceLocale, dateFormat: workspaceDateFormat" in section
    assert "analyticalValueSummary(row.value, row.unit, null, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in section


def test_tps_scalar_timestamp_values_use_workspace_preferences():
    helper = _section("function formatTPSMeasurement(", "function formatHumanDuration(")
    assert "timeZone: string" in helper
    assert "locale = \"en-GB\"" in helper
    assert "dateFormat?: string" in helper
    assert "isIsoDateTimeString(value)" in helper
    assert "formatDateTime(value, timeZone, locale, dateFormat)" in helper
    assert "formatTPSStructuredValue(value, timeZone, locale, dateFormat)" in helper
