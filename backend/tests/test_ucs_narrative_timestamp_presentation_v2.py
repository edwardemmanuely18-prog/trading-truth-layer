from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UCS_PAGE = ROOT / "frontend/src/app/workspace/[workspaceId]/ucs/[id]/page.tsx"
UCS = UCS_PAGE.read_text(encoding="utf-8-sig")


def _section(start_marker: str, end_marker: str) -> str:
    start = UCS.index(start_marker)
    end = UCS.index(end_marker, start)
    return UCS[start:end]


def test_narrative_formatter_accepts_workspace_timezone_locale_and_date_format():
    helper = _section("function formatDisplayText(", "function compactNarrative(")
    assert 'function formatDisplayText(value: string, timeZone = "UTC", locale = "en-GB", dateFormat?: string)' in helper
    assert "formatDateTime(match, timeZone, locale, dateFormat)" in helper
    assert "formatDateTime(String(timestamp), timeZone, locale, dateFormat)" in helper
    assert "formatUnknownScalar(itemValue, timeZone, locale, dateFormat)" in helper


def test_serialized_observation_series_render_in_workspace_preferences():
    helper = _section("function formatDisplayText(", "function compactNarrative(")
    assert "formatDateTime(first.timestamp, timeZone, locale, dateFormat)" in helper
    assert "formatDateTime(last.timestamp, timeZone, locale, dateFormat)" in helper
    assert "formatUnknownScalar(first.value, timeZone, locale, dateFormat)" in helper
    assert "formatSerializedObjectFragments(text, timeZone, locale, dateFormat)" in helper


def test_serialized_object_fragments_propagate_preferences_recursively():
    helper = _section("function formatSerializedObjectFragments(", "function AccountContextCompactCard(")
    assert 'timeZone = "UTC", locale = "en-GB", dateFormat?: string' in helper
    assert "formatDisplayText(rawValue, timeZone, locale, dateFormat)" in helper


def test_nested_json_style_narrative_fields_keep_workspace_preferences():
    helper = _section("function formatDisplayText(", "function compactNarrative(")
    assert "formatDisplayText(rawValue, timeZone, locale, dateFormat)" in helper
    assert "formatDisplayText(String(itemValue), timeZone, locale, dateFormat)" in helper


def test_timezone_helpers_preserve_existing_single_argument_map_callback_contracts():
    assert "function displayValue(value: unknown): string" in UCS
    assert "function displayInstitutionalSystemValue(value: unknown): string" in UCS
    assert 'function displayValueInTimezone(value: unknown, timeZone: string, locale = "en-GB", dateFormat?: string)' in UCS
    assert 'function displayInstitutionalSystemValueInTimezone(value: unknown, timeZone: string, locale = "en-GB", dateFormat?: string)' in UCS


def test_unknown_scalar_and_display_value_pass_preferences_into_free_text():
    scalar = _section("function formatUnknownScalar(", "function formatDisplayText(")
    display = _section("function displayValue(", "function labelize(")
    assert "formatDisplayText(value, timeZone, locale, dateFormat)" in scalar
    assert 'function displayValueInTimezone(value: unknown, timeZone: string, locale = "en-GB", dateFormat?: string)' in display
    assert "formatDisplayText(value, timeZone, locale, dateFormat)" in display
    assert "formatUnknownScalar(value, timeZone, locale, dateFormat)" in display


def test_institutional_summary_recursion_uses_workspace_preferences():
    helper = _section("function institutionalNarrativeValue(", "function InstitutionalClaimSummaryPanel(")
    panel = _section("function InstitutionalClaimSummaryPanel(", "function ClaimIntelligencePreMaterialization(")
    assert 'timeZone = "UTC", locale = "en-GB", dateFormat?: string' in helper
    assert 'institutionalNarrativeValue(item, "", timeZone, locale, dateFormat)' in helper
    assert "institutionalNarrativeValue(candidate, fallback, timeZone, locale, dateFormat)" in helper
    assert "locale: workspaceLocale, dateFormat: workspaceDateFormat" in panel
    assert "workspaceTimezone" in panel


def test_claim_intelligence_executive_text_uses_workspace_preferences():
    section = _section("function ClaimIntelligenceExecutiveSection(", "function CILPostureCard(")
    assert "formatDisplayText(impactText, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in section
    assert "formatDisplayText(actionText, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in section
    assert "formatDisplayText(typeof item.reason === \"string\"" in section
    assert "formatDisplayText(typeof item.required_action === \"string\"" in section


def test_analytical_input_and_decision_dimension_narratives_use_workspace_preferences():
    analytical = _section("function CILAnalyticalInputCard(", "function CILDimensionCard(")
    dimension = _section("function CILDimensionCard(", "function formatAnalyticsTimestamp(")
    assert "formatDisplayText(String(input.interpretation), workspaceTimezone, workspaceLocale, workspaceDateFormat)" in analytical
    assert "locale: workspaceLocale, dateFormat: workspaceDateFormat" in dimension
    assert "formatDisplayText(String(item.interpretation ?? \"No interpretation supplied.\"), workspaceTimezone, workspaceLocale, workspaceDateFormat)" in dimension
    assert "formatDisplayText(String(item.recommendation ?? \"No action supplied\"), workspaceTimezone, workspaceLocale, workspaceDateFormat)" in dimension


def test_analytics_source_timestamp_fallback_and_notes_use_workspace_preferences():
    timestamp = _section("function formatAnalyticsTimestamp(", "function sameAnalyticsInstant(")
    analytics = _section("function AnalyticsIntelligenceSection(", "function CILAnalyticsCard(")
    assert "formatDisplayText(raw, timeZone, locale, dateFormat)" in timestamp
    assert "formatWorkspaceDateOnly(raw, \"UTC\", locale, dateFormat)" in timestamp
    assert "displayValueInTimezone(item.methodology ?? \"Methodology not supplied by source\", workspaceTimezone, workspaceLocale, workspaceDateFormat)" in analytics
    assert "formatDisplayText(String(item.mapping_reason), workspaceTimezone, workspaceLocale, workspaceDateFormat)" in analytics


def test_claim_analytics_and_das_narratives_use_workspace_preferences():
    cil = _section("function CILAnalyticsCard(", "function DASCalculatedOutputCards(")
    das = _section("function DASCalculatedOutputCard(", "function CILFindingCategory(")
    assert "formatDisplayText(item.interpretation, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in cil
    assert "formatDisplayText(item.calculation_basis, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in cil
    assert "formatDisplayText(stateExplanation, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in cil
    assert "formatDisplayText(compactDASOutputSummary(key, value, measurement, workspaceTimezone, workspaceLocale, workspaceDateFormat), workspaceTimezone, workspaceLocale, workspaceDateFormat)" in das


def test_trust_intelligence_and_finding_narratives_use_workspace_preferences():
    trust = _section("function TrustIntelligenceSection(", "function ClaimIntelligenceExecutiveSection(")
    finding = _section("function CILFindingCategory(", "function CILObservedControlsPanel(")
    assert "locale: workspaceLocale, dateFormat: workspaceDateFormat" in trust
    assert "displayInstitutionalSystemValueInTimezone(item, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in trust
    assert "locale: workspaceLocale, dateFormat: workspaceDateFormat" in finding
    assert "formatDisplayText(displayInstitutionalSystemValueInTimezone(item, workspaceTimezone, workspaceLocale, workspaceDateFormat), workspaceTimezone, workspaceLocale, workspaceDateFormat)" in finding


def test_observed_control_narratives_use_workspace_preferences():
    section = _section("function CILObservedControlsPanel(", "type SerializedObservation =")
    assert "locale: workspaceLocale, dateFormat: workspaceDateFormat" in section
    assert "formatDisplayText(displayInstitutionalSystemValueInTimezone(item, workspaceTimezone, workspaceLocale, workspaceDateFormat), workspaceTimezone, workspaceLocale, workspaceDateFormat)" in section


def test_explicit_eat_gmt_and_date_only_source_contracts_are_preserved():
    formatter = _section("function formatDateTime(", "function formatDeclaredScopeBound(")
    analytics = _section("function formatAnalyticsTimestamp(", "function sameAnalyticsInstant(")
    assert r"\s+EAT$" in formatter
    assert r"\s+GMT([+-])(\d{1,2})$" in formatter
    assert "Naive canonical ISO datetimes retain the existing UTC interpretation." in formatter
    assert ' (date only)' in analytics
    assert "Timezone not provided by source" in analytics
    assert "Source timezone could not be normalized" in analytics


def test_route_level_compact_das_summaries_keep_workspace_preferences_after_text_normalization():
    assert "formatDisplayText(compactDASOutputSummary(key, value, measurement, workspaceTimezone, workspaceLocale, workspaceDateFormat), workspaceTimezone, workspaceLocale, workspaceDateFormat)" in UCS


def test_explicit_eat_suffix_is_consumed_before_workspace_timezone_display():
    helper = _section("function formatDisplayText(", "function compactNarrative(")
    formatter = _section("function formatDateTime(", "function formatDeclaredScopeBound(")
    assert r"\s+EAT" in helper
    assert "formatDateTime(match, timeZone, locale, dateFormat)" in helper
    assert r"\s+EAT$" in formatter


def test_explicit_gmt_offset_suffix_is_consumed_before_workspace_timezone_display():
    helper = _section("function formatDisplayText(", "function compactNarrative(")
    formatter = _section("function formatDateTime(", "function formatDeclaredScopeBound(")
    assert r"\s+GMT[+-]\d{1,2}" in helper
    assert r"\s+GMT([+-])(\d{1,2})$" in formatter


def test_explicit_date_only_and_utc_storage_contracts_are_unchanged():
    formatter = _section("function formatDateTime(", "function formatDeclaredScopeBound(")
    assert "Date-only scope values are calendar dates, not instants" in formatter
    assert 'formatWorkspaceDateOnly(normalized, "UTC", locale, dateFormat)' in formatter
    assert "Naive canonical ISO datetimes retain the existing UTC interpretation." in formatter
