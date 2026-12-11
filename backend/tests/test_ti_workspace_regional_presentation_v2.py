"""Regression contracts for TI V2 workspace regional presentation adoption."""

from pathlib import Path
import re


PROJECT_ROOT = Path(__file__).resolve().parents[2]
TI_ROOT = PROJECT_ROOT / "frontend" / "src" / "components" / "trust-intelligence-v2"

REGIONAL_COMPONENTS = (
    "TrustIntelligenceDomainShell.tsx",
    "TrustIntelligenceSubdomainPage.tsx",
    "TrustIntelligenceAnalyticalTimeline.tsx",
    "TrustIntelligenceAnalyticalMonitoringTimeline.tsx",
    "TrustIntelligenceAnalyticalOverview.tsx",
    "TrustIntelligenceAnalyticalRelationshipGraph.tsx",
    "TrustIntelligenceInstitutionalMonitoringGraphs.tsx",
    "TrustIntelligencePillarStateTimeline.tsx",
    "TrustIntelligencePillarTrustStateEvolutionGraph.tsx",
    "TrustIntelligenceTI03CompositionDrivers.tsx",
    "TrustIntelligenceTI04CoverageConfidence.tsx",
    "TrustIntelligenceTI04MonitoringGraphs.tsx",
    "TrustIntelligenceTI05PillarAnalyticsTrendExplorer.tsx",
    "TrustIntelligenceTI06MaterialChange.tsx",
)


def source(name: str) -> str:
    path = TI_ROOT / name
    assert path.is_file(), f"Missing TI V2 regional presentation source: {path}"
    return path.read_text(encoding="utf-8")


def test_shared_formatter_consumes_workspace_timezone_locale_and_date_format():
    helper = source("TrustIntelligenceWorkspaceFormatting.ts")
    assert "useWorkspaceTime()" in helper
    assert "timezone: timezone || \"UTC\"" in helper
    assert "locale: locale || \"en-US\"" in helper
    assert "dateFormat: dateFormat || \"YYYY-MM-DD\"" in helper
    assert "formatWorkspaceDateTimeWithPreferences" in helper
    assert "formatWorkspaceDateOnly" in helper


def test_regional_timestamp_surfaces_use_the_shared_workspace_hook():
    for name in REGIONAL_COMPONENTS:
        contents = source(name)
        assert "useTIWorkspacePresentation" in contents, name


def test_ti_v2_date_display_has_no_fixed_east_africa_timezone_or_label():
    checked = REGIONAL_COMPONENTS + ("TrustIntelligenceTI05PillarAnalyticsTrendExplorer.tsx",)
    for name in set(checked):
        contents = source(name)
        assert not re.search(r'timeZone\s*:\s*["\']Africa/', contents), name
        assert "GMT+3" not in contents, name
        assert "Source / period timestamp · EAT" not in contents, name


def test_explicit_eat_and_gmt_offsets_are_normalized_but_naive_iso_wall_clock_is_preserved():
    helper = source("TrustIntelligenceWorkspaceFormatting.ts")
    assert "normalizeExplicitTimezoneSuffix" in helper
    assert r"\s+EAT" in helper
    assert r"\s+GMT([+-])" in helper
    assert r"(?:\s*\(UTC\))?" in helper
    assert "unqualified ISO wall-clock value" in helper
    assert "if (isIsoDateTime && !hasExplicitTimezone(normalizedText)) return trimmed" in helper


def test_date_only_values_are_not_converted_as_midnight_instants():
    helper = source("TrustIntelligenceWorkspaceFormatting.ts")
    assert re.search(r'if \(typeof value === "string" && /\^\\d\{4\}-\\d\{2\}-\\d\{2\}\$/.test\(value.trim\(\)\)\)', helper)
    assert "formatWorkspaceDateOnly(trimmed" in helper


def test_axis_formatter_preserves_unqualified_iso_wall_clock_values():
    helper = source("TrustIntelligenceWorkspaceFormatting.ts")
    assert "Match timestamp-detail handling: never infer a timezone for naive source values." in helper
    assert "if (isIsoDateTime && !hasExplicitTimezone(normalizedText)) return trimmed" in helper


def test_analytical_overview_keeps_source_timezone_grouping_and_uses_workspace_locale_for_labels():
    overview = source("TrustIntelligenceAnalyticalOverview.tsx")
    assert "timeline.source_timezone ?? timeline.timezone ?? timeline.time_zone" in overview
    assert "timeZone: requestedTimezone" in overview
    assert "new Intl.DateTimeFormat(preferences.locale" in overview
    assert 'formatWorkspaceDateOnly(key, "UTC", preferences.locale, preferences.dateFormat)' in overview
    assert "analyticalActivity(data, presentation.preferences)" in overview
    assert "presentation.formatTimestamp(signal.observedAt)" in overview


def test_ti03_to_ti06_timestamp_components_use_workspace_presentation():
    for name in (
        "TrustIntelligenceTI03CompositionDrivers.tsx",
        "TrustIntelligenceTI04CoverageConfidence.tsx",
        "TrustIntelligenceTI04MonitoringGraphs.tsx",
        "TrustIntelligenceTI05PillarAnalyticsTrendExplorer.tsx",
        "TrustIntelligenceTI06MaterialChange.tsx",
    ):
        contents = source(name)
        assert "useTIWorkspacePresentation" in contents, name
        assert "Africa/Nairobi" not in contents, name
        assert "GMT+3" not in contents, name


def test_analytical_timeline_identifies_the_active_workspace_timezone():
    timeline = source("TrustIntelligenceAnalyticalTimeline.tsx")
    assert "Workspace timezone · {presentation.timezone}" in timeline
    assert "Source / period timestamp · EAT" not in timeline


def test_migrated_regional_components_do_not_use_legacy_utc_timestamp_formatter():
    legacy_import = re.compile(
        r"import\s*\{[^}]*\bformatTimestamp\b[^}]*\}\s*from\s*[\"']\.\/TrustIntelligenceUtils"
    )
    for name in REGIONAL_COMPONENTS:
        contents = source(name)
        assert not legacy_import.search(contents), name
