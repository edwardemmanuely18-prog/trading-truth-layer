from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "frontend/src/app/workspace/[workspaceId]/ucs/[id]/page.tsx"
SOURCE = PAGE.read_text(encoding="utf-8-sig")


def test_ucs_consumes_the_canonical_workspace_time_provider_preferences():
    assert 'import { formatWorkspaceDateOnly, formatWorkspaceDateTime } from "@/lib/workspace-time";' in SOURCE
    assert "locale: workspaceLocale, dateFormat: workspaceDateFormat" in SOURCE
    assert "workspaceLocale={workspaceLocale}" in SOURCE
    assert "workspaceDateFormat={workspaceDateFormat}" in SOURCE


def test_user_facing_ucs_datetime_formatters_use_the_shared_workspace_formatter():
    date_time = SOURCE[SOURCE.index("function formatDateTime("):SOURCE.index("function formatDeclaredScopeBound(")]
    analytics = SOURCE[SOURCE.index("function formatAnalyticsTimestamp("):SOURCE.index("function sameAnalyticsInstant(")]
    assert "formatWorkspaceDateOnly(normalized, \"UTC\", locale, dateFormat)" in date_time
    assert "formatWorkspaceDateTime(" in date_time
    assert "formatWorkspaceDateOnly(raw, \"UTC\", locale, dateFormat)" in analytics
    assert "formatWorkspaceDateTime(" in analytics
    assert 'Intl.DateTimeFormat("en-GB"' not in SOURCE


def test_date_only_scope_bounds_remain_calendar_dates_and_are_not_timezone_shifted():
    scope_bound = SOURCE[SOURCE.index("function formatDeclaredScopeBound("):SOURCE.index("function scopePeriod(")]
    assert 'formatWorkspaceDateOnly(value, "UTC", locale, dateFormat)' in scope_bound
    assert "return formatDateTime(value, timeZone, locale, dateFormat)" in scope_bound


def test_recursive_timestamp_and_narrative_helpers_carry_locale_and_date_pattern():
    for signature in (
        'function formatUnknownScalar(value: unknown, timeZone = "UTC", locale = "en-GB", dateFormat?: string)',
        'function formatDisplayText(value: string, timeZone = "UTC", locale = "en-GB", dateFormat?: string)',
        'function renderUnknown(value: unknown, timeZone = "UTC", locale = "en-GB", dateFormat?: string)',
        'function analyticalValueSummary(value: unknown, unitValue: unknown, currencyValue: unknown, timeZone = "UTC", locale = "en-GB", dateFormat?: string)',
    ):
        assert signature in SOURCE
    assert "formatUnknownScalar(item, timeZone, locale, dateFormat)" in SOURCE
    assert "renderUnknown(item, timeZone, locale, dateFormat)" in SOURCE
    assert "formatDisplayText(rawValue, timeZone, locale, dateFormat)" in SOURCE


def test_analytics_date_offset_metadata_is_not_mistaken_for_user_locale_formatting():
    assert 'new Intl.DateTimeFormat("en-US", { timeZone, timeZoneName: "longOffset" })' in SOURCE
    assert SOURCE.count('Intl.DateTimeFormat("en-US"') == 1


def test_numeric_and_currency_formatting_path_is_not_replaced_by_date_preference_logic():
    assert "function formatGroupedNumber(" in SOURCE
    assert "function formatAnalyticalValue(" in SOURCE
    assert "style: \"currency\"" in SOURCE
    assert "maximumFractionDigits" in SOURCE


def test_observed_scope_date_fields_consume_workspace_locale_and_date_pattern():
    scope = SOURCE[SOURCE.index("function ObservedScopeSummary("):SOURCE.index("function formatDeclaredScopeBound(")]
    assert "locale: workspaceLocale, dateFormat: workspaceDateFormat" in scope
    assert "formatDeclaredScopeBound(declaredScope.period_start, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in scope
    assert "formatDateTime(observed.period_start, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in scope
    assert "formatDateTime(observed.generated_at, workspaceTimezone, workspaceLocale, workspaceDateFormat)" in scope


def test_claim_scope_card_declared_bounds_consume_current_workspace_preferences():
    scope = SOURCE[SOURCE.index("function CILClaimScopeCards("):SOURCE.index("function CILInfoBox(")]
    assert "locale: workspaceLocale, dateFormat: workspaceDateFormat" in scope
    assert 'formatDeclaredScopeBound(typeof scope.period_start === "string" ? scope.period_start : null, workspaceTimezone, workspaceLocale, workspaceDateFormat)' in scope
    assert 'formatDeclaredScopeBound(typeof scope.period_end === "string" ? scope.period_end : null, workspaceTimezone, workspaceLocale, workspaceDateFormat)' in scope
