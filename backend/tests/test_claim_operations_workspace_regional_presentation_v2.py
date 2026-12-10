"""Regression contracts for Claim Operations workspace regional presentation."""

from pathlib import Path
import re


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CLAIM_OPS_ROOT = PROJECT_ROOT / "frontend" / "src" / "components" / "claim-operations"

MIGRATED_COMPONENTS = (
    "ClaimIntelligencePrimitives.tsx",
    "IntentAwareRelationshipState.tsx",
    "V2AnalyticalVisualizations.tsx",
    "SourceMetricDiagnosticGraph.tsx",
    "SourceMetricInventoryPanel.tsx",
)


def source(name: str) -> str:
    path = CLAIM_OPS_ROOT / name
    assert path.is_file(), f"Missing Claim Operations regional presentation source: {path}"
    return path.read_text(encoding="utf-8")


def test_claim_operations_formatter_reads_live_workspace_regional_preferences():
    helper = source("claimOperationsRegionalTime.ts")
    regional_display = (PROJECT_ROOT / "frontend" / "src" / "lib" / "ptl-public-display.ts").read_text(encoding="utf-8")
    assert "useOptionalWorkspaceTime()" in helper
    assert "resolveRegionalTimePreferences(workspaceTime, fallbackTimezone)" in helper
    assert 'const DEFAULT_PUBLIC_TIMEZONE = "UTC";' in regional_display
    assert 'const DEFAULT_PUBLIC_LOCALE = "en-US";' in regional_display
    assert 'const DEFAULT_PUBLIC_DATE_FORMAT = "YYYY-MM-DD";' in regional_display
    assert "timezone: source?.timezone?.trim() || fallbackTimezone?.trim() || DEFAULT_PUBLIC_TIMEZONE" in regional_display
    assert "locale: source?.locale?.trim() || DEFAULT_PUBLIC_LOCALE" in regional_display
    assert "dateFormat: source?.dateFormat?.trim() || DEFAULT_PUBLIC_DATE_FORMAT" in regional_display
    assert "formatWorkspaceDateTimeWithPreferences" in helper
    assert "formatWorkspaceDateOnly" in helper


def test_claim_operations_shared_preference_type_contains_all_three_display_preferences():
    helper = source("claimOperationsRegionalTime.ts")
    contract = re.search(r"export type ClaimOperationsRegionalTime\s*=\s*WorkspaceDatePreferences\s*&\s*\{([^}]+)\}", helper, re.S)
    assert contract, "Typed regional presentation contract is missing"
    for field in ("timezone: string", "locale: string", "dateFormat: string"):
        assert field in contract.group(1)


def test_date_only_values_use_calendar_date_formatter_and_never_become_midnight_instants():
    helper = source("claimOperationsRegionalTime.ts")
    assert "function dateOnly(value: string" in helper
    assert "formatWorkspaceDateOnly(value, preferences.timezone, preferences.locale, preferences.dateFormat)" in helper
    assert "DATE_ONLY_NO_INSTANT" in helper
    assert "formatClaimOperationsDateOnlyValue" in helper


def test_unqualified_source_wall_clocks_are_not_assigned_the_workspace_timezone():
    helper = source("claimOperationsRegionalTime.ts")
    assert "Timezone not provided by source" in helper
    assert "if (!hasExplicitTimezone || unknownTimezone)" in helper
    assert 'return `${normalized.replace("T", " ").replace(/\\s+/g, " ")} · Timezone not provided by source`' in helper


def test_explicit_eat_gmt_and_utc_offsets_are_normalized_before_workspace_display():
    helper = source("claimOperationsRegionalTime.ts")
    assert r"/\bEAT\b/i" in helper
    assert r"/\bGMT\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?\b/i" in helper
    assert r"/\bUTC\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?\b/i" in helper
    assert '.replace(/\\s+EAT$/i, "+03:00")' in helper
    assert '.replace(/\\s+(?:UTC|GMT)$/i, "Z")' in helper


def test_embedded_relationship_and_analytical_text_recursively_formats_dates():
    helper = source("claimOperationsRegionalTime.ts")
    assert "export function formatClaimOperationsText(" in helper
    assert "Array.isArray(value)" in helper
    assert "Object.entries(value as Record<string, unknown>)" in helper
    assert "formatClaimOperationsDateTime(match, preferences)" in helper


def test_claim_intelligence_components_use_the_live_workspace_context():
    primitives = source("ClaimIntelligencePrimitives.tsx")
    assert "useClaimOperationsRegionalTime" in primitives
    assert "formatClaimOperationsDateTime" in primitives
    assert "displayText(value.interpretation, regionalPresentation)" in primitives
    assert "StructuredDetailValue value={detail} regionalPresentation={regionalPresentation}" in primitives
    assert "assessmentMode regionalPresentation={regionalPresentation}" in primitives


def test_live_timeline_timezone_is_separate_from_recorded_snapshot_timezone():
    primitives = source("ClaimIntelligencePrimitives.tsx")
    assert "const timelineDisplayTimezone = regionalPresentation.timezone || workspaceTimezone?.trim() || \"UTC\"" in primitives
    assert "snapshotRecordedTimezone={payloadDisplayTimezone}" in primitives
    assert "Snapshot recorded timezone metadata:" in primitives
    assert "const timeZone = regionalPresentation.timezone || displayTimezone?.trim() || \"UTC\"" in primitives


def test_timeline_window_temporal_classification_keeps_iana_zone_and_dst_contract():
    temporal = source("timelineTemporalWindow.ts")
    assert "buildTimelineWindow" in temporal
    assert "classifyTimelineItem" in temporal
    assert "timeZone" in temporal
    assert "candidates.size !== 1" in temporal
    assert "This local time occurs twice" in temporal
    assert "This local time does not exist" in temporal
    assert "DATE_ONLY" in temporal


def test_relationship_state_formats_generated_measurement_and_narrative_values():
    relationship = source("IntentAwareRelationshipState.tsx")
    assert "useClaimOperationsRegionalTime" in relationship
    assert "formatClaimOperationsDateTime(value, presentation)" in relationship
    assert 'label="Measurement period" value={edge.measurement_period} presentation={presentation}' in relationship
    assert 'label="Generated at" value={formatGeneratedAt(edge.generated_at, presentation)} presentation={presentation}' in relationship
    assert "formatClaimOperationsText(rawText(edge.what_it_establishes" in relationship
    assert "formatClaimOperationsText(rawText(edge.what_it_does_not_establish" in relationship


def test_v2_analytical_visualizations_pass_workspace_preferences_to_charts_and_narratives():
    visualizations = source("V2AnalyticalVisualizations.tsx")
    assert "useClaimOperationsRegionalTime" in visualizations
    assert "formatChartTimestamp(value: string, presentation: ClaimOperationsRegionalTime)" in visualizations
    assert "formatVisualizationText(value: unknown, presentation: ClaimOperationsRegionalTime)" in visualizations
    assert "formatChartLabel(points[index].label, presentation)" in visualizations
    assert "formatVisualizationText(value, presentation)" in visualizations
    assert "Africa/Dar_es_Salaam" not in visualizations
    assert "Africa/Nairobi" not in visualizations


def test_chart_text_recognizes_iso_instants_and_preserves_unqualified_source_timezone_warning():
    visualizations = source("V2AnalyticalVisualizations.tsx")
    assert "Timezone not provided by source" in visualizations
    assert "formatClaimOperationsDateTime(normalized, presentation, \"EXPLICIT_TIMEZONE\")" in visualizations
    assert "formatClaimOperationsDateTime(match, presentation)" in visualizations
    assert r"(?:T|\s+)\d{2}:\d{2}:\d{2}" in visualizations


def test_source_metric_diagnostic_graph_uses_regional_preferences_and_preserves_date_only_rows():
    diagnostic = source("SourceMetricDiagnosticGraph.tsx")
    assert "useClaimOperationsRegionalTime" in diagnostic
    assert "formatClaimOperationsInstant(timestamp, presentation, withTime)" in diagnostic
    assert "formatClaimOperationsDateOnlyValue(point.label, presentation)" in diagnostic
    assert "if (points.every((point) => point.dateOnly))" in diagnostic
    assert "workspace timezone: {presentation.timezone}" in diagnostic
    assert "Africa/Dar_es_Salaam" not in diagnostic


def test_source_metric_inventory_uses_workspace_regional_formatter_for_all_temporal_fields():
    inventory = source("SourceMetricInventoryPanel.tsx")
    assert "useClaimOperationsRegionalTime" in inventory
    assert "formatClaimOperationsDateTime(value, presentation)" in inventory
    assert "formatMetricPeriod(item, presentation)" in inventory
    assert "formatMetricTimestamp(item.reported_at, presentation)" in inventory
    assert "Africa/Dar_es_Salaam" not in inventory


def test_regional_migration_does_not_change_source_temporal_parser_or_timeline_window_module():
    # This component remains a boundary-calculation module, not a presentation formatter.
    temporal = source("timelineTemporalWindow.ts")
    assert "buildTimelineWindow" in temporal
    assert "classifyTimelineItem" in temporal
    # The five migrated renderers consume the presentation helper rather than duplicating defaults.
    for name in MIGRATED_COMPONENTS:
        contents = source(name)
        assert "useClaimOperationsRegionalTime" in contents or name == "V2AnalyticalVisualizations.tsx", name


def test_analytical_detail_strip_receives_workspace_regional_presentation_at_every_chart_callsite():
    visualizations = source("V2AnalyticalVisualizations.tsx")
    signature = re.search(
        r"function AnalyticalDetailStrip\(\{\s*output,\s*points,\s*presentation,\s*\}: \{"
        r"\s*output: V2AnalyticalOutput;\s*points: NumericPoint\[\];"
        r"\s*presentation: ClaimOperationsRegionalTime;\s*\}\)",
        visualizations,
        re.S,
    )
    assert signature, "AnalyticalDetailStrip must explicitly receive the regional presentation contract"
    calls = re.findall(r"<AnalyticalDetailStrip\b([^>]*)/>", visualizations)
    assert len(calls) == 4, f"Unexpected AnalyticalDetailStrip call count: {len(calls)}"
    assert all("presentation={presentation}" in call for call in calls), calls
