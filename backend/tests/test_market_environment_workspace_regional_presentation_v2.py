from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "frontend" / "src"
UI = (SRC / "components" / "market-environment" / "MarketEnvironmentUI.tsx").read_text(encoding="utf-8")
OVERVIEW = (SRC / "components" / "market-environment" / "MarketEnvironmentOverview.tsx").read_text(encoding="utf-8")
SECTION = (SRC / "components" / "market-environment" / "MarketEnvironmentSection.tsx").read_text(encoding="utf-8")
INTEGRITY = (SRC / "app" / "workspace" / "[workspaceId]" / "integrity-analytics" / "page.tsx").read_text(encoding="utf-8")
VERIFICATION = (SRC / "app" / "workspace" / "[workspaceId]" / "verification-analytics" / "page.tsx").read_text(encoding="utf-8")


def function_body(source: str, name: str) -> str:
    match = re.search(rf"(?:export\s+)?function\s+{re.escape(name)}\b", source)
    assert match, f"function {name} was not found"
    next_function = re.search(r"^(?:export\s+default\s+)?function\s+[A-Za-z_$]", source[match.end():], re.MULTILINE)
    end = match.end() + next_function.start() if next_function else len(source)
    return source[match.start():end]


def test_market_environment_shared_hook_reads_workspace_regional_preferences():
    assert "useWorkspaceTime()" in UI
    assert "timezone: timezone || \"UTC\"" in UI
    assert "locale: locale || \"en-US\"" in UI
    assert "dateFormat" in UI
    assert "formatWorkspaceDateTimeWithPreferences" in UI
    assert "formatWorkspaceDateOnly" in UI


def test_market_environment_timestamp_hook_converts_explicit_instants_to_workspace_time():
    hook = function_body(UI, "useMarketEnvironmentRegionalTime")
    assert "formatWorkspaceDateTimeWithPreferences(presentationValue, preferences" in hook
    assert "timeZoneName: \"short\"" in hook


def test_market_environment_timestamp_hook_does_not_assume_zone_for_naive_iso_values():
    hook = function_body(UI, "useMarketEnvironmentRegionalTime")
    assert "timestampShape && !hasExplicitZone" in hook
    assert "Source timezone not supplied" in hook


def test_market_environment_timestamp_hook_normalizes_explicit_eat_gmt_and_utc_suffixes():
    hook = function_body(UI, "useMarketEnvironmentRegionalTime")
    assert "\\s+EAT" in hook
    assert "\\s+UTC" in hook
    assert "\\s+GMT" in hook


def test_market_environment_date_only_hook_preserves_non_iso_source_period_labels():
    hook = function_body(UI, "useMarketEnvironmentRegionalTime")
    assert "if (!/^\\d{4}-\\d{2}-\\d{2}$/.test(calendarDate)) return calendarDate" in hook
    assert "formatWorkspaceDateOnly(calendarDate" in hook


def test_market_environment_overview_consumes_shared_workspace_formatter():
    assert "useMarketEnvironmentRegionalTime" in OVERVIEW
    assert "const { formatTimestamp, formatDateOnly }" in OVERVIEW
    assert "formatTimestamp(dataHealth.latest_ingested_at)" in OVERVIEW


def test_market_environment_overview_uses_date_only_formatting_for_source_periods_and_vintages():
    assert "formatDateOnly(String(state.as_of_date))" in OVERVIEW
    assert "formatDateOnly(String(dataHealth.latest_observation_period))" in OVERVIEW
    assert "runPeriod(run, formatDateOnly)" in OVERVIEW


def test_connectors_view_uses_workspace_timestamp_formatter():
    body = function_body(SECTION, "ConnectorsView")
    assert "useMarketEnvironmentRegionalTime()" in body
    assert "formatTimestamp(row.last_success_at)" in body


def test_acquisition_view_uses_workspace_time_and_locale_date_preferences():
    body = function_body(SECTION, "AcquisitionView")
    assert "useMarketEnvironmentRegionalTime()" in body
    assert "formatAcquisitionWindow(run.requested_start_date, run.requested_end_date, formatDateOnly)" in body
    assert "formatTimestamp(run.created_at)" in body


def test_acquisition_window_formats_date_only_bounds_without_timezone_shifting():
    body = function_body(SECTION, "formatAcquisitionDate")
    assert "formatDateOnly(String(value).slice(0, 10)" in body
    assert "new Date(" not in body


def test_analytics_and_state_snapshot_instants_use_workspace_time():
    analytics = function_body(SECTION, "AnalyticsView")
    states = function_body(SECTION, "StatesView")
    assert "useMarketEnvironmentRegionalTime()" in analytics
    assert "formatTimestamp(batch.created_at)" in analytics
    assert "useMarketEnvironmentRegionalTime()" in states
    assert "formatTimestamp(selectedSnapshot.generated_at)" in states


def test_state_snapshot_as_of_date_uses_date_only_formatter():
    states = function_body(SECTION, "StatesView")
    assert 'formatDateOnly(latestSnapshot.as_of_date' in states or 'formatDateOnly(latestSnapshot?.as_of_date' in states
    assert "formatDateOnly(state.as_of_date, formatDateOnly)" not in states


def test_claim_market_context_uses_date_only_and_workspace_instant_formatters():
    body = function_body(SECTION, "ClaimContextView")
    assert "useMarketEnvironmentRegionalTime()" in body
    assert "contextDate(context.scope_period_start, formatDateOnly)" in body
    assert "formatTimestamp(context.created_at)" in body
    assert "contextTimestamp(stateMaterializationResult.generated_at, formatTimestamp)" in body


def test_context_date_and_timestamp_helpers_have_distinct_semantics():
    date_body = function_body(SECTION, "contextDate")
    timestamp_body = function_body(SECTION, "contextTimestamp")
    assert "formatDateOnly(raw.slice(0, 10)" in date_body
    assert "formatTimestamp(raw)" in timestamp_body
    assert "new Date(" not in date_body
    assert "new Date(" not in timestamp_body


def test_release_reference_period_and_vintage_values_remain_date_only():
    body = function_body(SECTION, "formatReleaseDate")
    assert "formatDateOnly(value.slice(0, 10)" in body
    assert "new Date(" not in body
    assert "formatReleaseDate(release.vintage_date, formatDateOnly)" in SECTION


def test_observation_release_and_ingestion_instants_use_workspace_time_formatter():
    body = function_body(SECTION, "ObservationTable")
    assert "useMarketEnvironmentRegionalTime()" in body
    assert "formatTimestamp(observation.released_at)" in body
    assert "formatTimestamp(observation.observed_at)" in body
    assert "formatTimestamp(observation.ingested_at)" in body


def test_audit_payload_timestamps_use_workspace_formatter_and_keep_raw_payload():
    display = function_body(SECTION, "auditPayloadDisplayValue")
    detail = function_body(SECTION, "AuditEventDetailPanel")
    assert "formatTimestamp(value)" in display
    assert "auditPayloadDisplay(value, key, formatTimestamp)" in detail
    assert "Workspace time · original UTC retained in structured payload" in detail


def test_audit_date_filter_uses_workspace_timezone_for_explicit_instants():
    helper = function_body(SECTION, "auditWorkspaceDateKey")
    events = function_body(SECTION, "AuditEventsView")
    assert "timeZone: timezone || \"UTC\"" in helper
    assert "auditWorkspaceDateKey(event.created_at, preferences.timezone)" in events
    assert "preferences.timezone" in events


def test_integrity_scan_timestamps_use_workspace_presentation_preferences():
    assert "useWorkspaceTime()" in INTEGRITY
    assert "formatWorkspaceDateTimeWithPreferences" in INTEGRITY
    assert "workspaceDatePreferences" in INTEGRITY
    assert ".toLocaleString()" not in INTEGRITY


def test_verification_lifecycle_dates_use_workspace_preferences():
    assert "useWorkspaceTime()" in VERIFICATION
    assert VERIFICATION.count("formatWorkspaceDateTimeWithPreferences(") == 3
    assert ".toLocaleDateString()" not in VERIFICATION


def test_verification_event_sorting_keeps_instant_ordering_unchanged():
    assert "new Date(" in VERIFICATION
    assert ").getTime()" in VERIFICATION
    assert "b.locked_at" in VERIFICATION and "a.locked_at" in VERIFICATION


def test_market_environment_acquisition_guard_remains_canonical_utc_date():
    body = function_body(SECTION, "currentDateInputValue")
    assert 'new Date().toISOString().slice(0, 10)' in body


def test_audit_date_only_fields_are_not_converted_as_instants():
    assert 'if (typeof value !== "string" || !/(?:_at|_timestamp|_datetime)$/i.test(key)) return false' in function_body(SECTION, 'isAuditTimestampValue')
    assert 'return /^\\d{4}-\\d{2}-\\d{2}[T ]\\d{2}:\\d{2}/.test(value)' in function_body(SECTION, 'isAuditTimestampValue')


def test_market_environment_timestamp_labels_do_not_claim_browser_local_time():
    assert '>Workspace time</div>' in SECTION
    assert 'current workspace time zone' in SECTION
    assert "browser&apos;s local time zone" not in SECTION
    assert "browser's local timezone" not in SECTION
