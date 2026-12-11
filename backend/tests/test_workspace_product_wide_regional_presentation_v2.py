"""Product-wide workspace regional presentation contract for Settings V2."""
from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend" / "src"
BACKEND = ROOT / "backend" / "app"


def read_frontend(relative: str) -> str:
    return (FRONTEND / relative).read_text(encoding="utf-8-sig")


def test_workspace_provider_and_context_remain_workspace_scoped():
    provider = read_frontend("components/WorkspaceTimeProvider.tsx")
    layout = read_frontend("app/workspace/[workspaceId]/layout.tsx")
    assert "getWorkspaceTimeContext(workspaceId)" in provider
    assert "result.workspace_id !== workspaceId" in provider
    assert "setLanguage(result.language || DEFAULT_LANGUAGE)" in provider
    assert "setDateFormat(result.date_format || DEFAULT_DATE_FORMAT)" in provider
    assert "export function useOptionalWorkspaceTime()" in provider
    assert "<WorkspaceTimeProvider workspaceId={workspaceId}>" in layout


def test_shared_formatter_preserves_calendar_dates_and_workspace_preferences():
    formatter = read_frontend("lib/workspace-time.ts")
    assert "export function formatWorkspaceDateOnly(" in formatter
    assert 'instantDateParts(parsed, "UTC", locale)' in formatter
    assert "export function formatWorkspaceDateTimeWithPreferences(" in formatter
    assert "preferences.locale, preferences.dateFormat" in formatter
    assert '"DD/MM/YYYY"' in formatter
    assert '"MM/DD/YYYY"' in formatter


def test_settings_regional_screen_uses_canonical_workspace_preferences():
    page = read_frontend("components/settings-v2/WorkspaceSettingsV2Page.tsx")
    assert "locale: workspaceLocale" in page
    assert "dateFormat: workspaceDateFormat" in page
    assert "setWorkspaceRegionalPreferences" in page
    assert "formatWorkspaceDateTime(value, timezone" in page
    assert "workspaceLocale, workspaceDateFormat" in page
    assert "updateWorkspaceSettingsV2Regional" in page


def test_product_wide_workspace_page_consumers_receive_locale_and_date_format():
    consumers = [
        "app/workspace/[workspaceId]/system-records/page.tsx",
        "app/workspace/[workspaceId]/evidence/page.tsx",
        "app/workspace/[workspaceId]/evidence-packages/page.tsx",
        "app/workspace/[workspaceId]/evidence-explorer/page.tsx",
        "app/workspace/[workspaceId]/audit-integrity/page.tsx",
        "app/workspace/[workspaceId]/public-records/page.tsx",
        "app/workspace/[workspaceId]/ledger/page.tsx",
        "app/workspace/[workspaceId]/provider-connections/page.tsx",
        "app/workspace/[workspaceId]/members/page.tsx",
        "app/workspace/[workspaceId]/account-records/page.tsx",
        "app/workspace/[workspaceId]/sync-jobs/page.tsx",
        "app/workspace/[workspaceId]/trading-records/page.tsx",
        "app/workspace/[workspaceId]/institutional-evidence-connectivity/page.tsx",
        "app/workspace/[workspaceId]/administration/page.tsx",
        "app/workspace/[workspaceId]/roles/page.tsx",
        "app/workspace/[workspaceId]/claims/page.tsx",
        "app/workspace/[workspaceId]/import-center/page.tsx",
        "app/workspace/[workspaceId]/claims/[id]/page.tsx",
        "app/workspace/[workspaceId]/administration/evidence-requests/page.tsx",
        "app/workspace/[workspaceId]/administration/evidence-requests/[requestId]/page.tsx",
        "app/workspace/[workspaceId]/institutional-evidence-connectivity/[profileId]/page.tsx",
        "app/workspace/[workspaceId]/institutional-evidence-connectivity/staging-test/page.tsx",
        "app/workspace/[workspaceId]/institutional-evidence-connectivity/[profileId]/general-acquisitions/page.tsx",
        "app/workspace/[workspaceId]/provider-connections/[connectionId]/page.tsx",
        "app/workspace/[workspaceId]/evidence-explorer/[canonicalEvidenceId]/page.tsx",
        "app/workspace/[workspaceId]/claim-operations/governance/page.tsx",
        "app/workspace/[workspaceId]/claim/[id]/page.tsx",
        "app/workspace/[workspaceId]/trust-intelligence/_components/DomainShell.tsx",
        "app/workspace/[workspaceId]/trust-intelligence/_components/data.ts",
    ]
    for relative in consumers:
        source = read_frontend(relative)
        assert (
            ("locale" in source and "dateFormat" in source)
            or ("WorkspaceDatePreferences" in source and "formatWorkspaceDateTimeWithPreferences" in source)
        ), relative
        assert (
            "formatWorkspaceDateTime" in source
            or "formatWorkspaceDateOnly" in source
            or "useTIWorkspacePresentation" in source
            or "workspacePreferences" in source
            or "WorkspaceDatePreferences" in source
        ), relative


def test_shared_date_components_support_workspace_and_non_workspace_mounts():
    provider = read_frontend("components/WorkspaceTimeProvider.tsx")
    chart = read_frontend("components/EquityCurveChart.tsx")
    trade_table = read_frontend("components/TradeTable.tsx")
    assert "useOptionalWorkspaceTime" in provider
    assert "useOptionalWorkspaceTime" in chart
    assert "useOptionalWorkspaceTime" in trade_table
    assert "workspaceTime?.locale" in chart
    assert "workspaceTime?.dateFormat" in chart
    assert "workspaceTime?.locale" in trade_table
    assert "workspaceTime?.dateFormat" in trade_table


def test_evidence_detail_preserves_date_only_values_without_timezone_shift():
    detail = read_frontend(
        "app/workspace/[workspaceId]/evidence-explorer/[canonicalEvidenceId]/page.tsx"
    )
    assert "return formatWorkspaceDateOnly(text, timezone, locale, dateFormat)" in detail
    assert "formatWorkspaceDateTime(date, timezone" in detail


def test_ti_display_consumers_use_shared_regional_presentation():
    components = [
        "TrustIntelligenceSubdomainSurface.tsx",
        "TrustIntelligenceAnalyticalProfile.tsx",
        "TrustIntelligenceWorkspaceClaimMonitoring.tsx",
        "TrustIntelligenceTI08DecisionContext.tsx",
        "TrustIntelligenceTI07Revalidation.tsx",
        "TrustIntelligenceAnalyticalCoverageMatrix.tsx",
        "TrustIntelligenceInstitutionalStabilityTrendGraph.tsx",
        "TrustIntelligenceOverview.tsx",
        "TrustIntelligencePrimitives.tsx",
        "TI02InstitutionalState.tsx",
        "TrustIntelligenceTI02InstitutionalState.tsx",
        "TrustIntelligenceTI01CrossPillarState.tsx",
    ]
    for filename in components:
        source = read_frontend(f"components/trust-intelligence-v2/{filename}")
        assert "useTIWorkspacePresentation" in source, filename

    overview = read_frontend("components/trust-intelligence-v2/TrustIntelligenceAnalyticalOverview.tsx")
    assert "formatWorkspaceDateOnly(key, \"UTC\", preferences.locale, preferences.dateFormat)" in overview
    assert "analyticalActivity(data, presentation.preferences)" in overview


def test_iec_temporal_displays_receive_preferences_without_changing_input_contract():
    iec = read_frontend(
        "app/workspace/[workspaceId]/institutional-evidence-connectivity/[profileId]/page.tsx"
    )
    assert "formatWorkspaceDateOnly(normalized, timezone, locale, dateFormat)" in iec
    assert "workspaceLocale" in iec and "workspaceDateFormat" in iec
    assert "datetime-local fields represent the operator's browser-local time" in iec
    assert "`${normalized}Z`" in iec


def test_settings_route_inventory_and_exact_entitlement_boundary_are_unchanged():
    inventory_path = BACKEND / "services" / "authorization_v2" / "route_policy_inventory.json"
    inventory = json.loads(inventory_path.read_text(encoding="utf-8-sig"))
    assert inventory["route_registration_count"] == 542
    assert inventory["unique_method_path_count"] == 538
    settings = [r for r in inventory["routes"] if "/settings/v2/" in r["path"]]
    assert len(settings) == 7

    expected = {
        ("GET", "/api/workspaces/{workspace_id}/settings/v2/overview", "read_workspace_settings_overview"),
        ("GET", "/api/workspaces/{workspace_id}/settings/v2/audit", "read_workspace_settings_audit"),
        ("PATCH", "/api/workspaces/{workspace_id}/settings/v2/identity", "patch_workspace_settings_identity"),
        ("GET", "/api/workspaces/{workspace_id}/settings/v2/context", "read_workspace_time_context"),
        ("PATCH", "/api/workspaces/{workspace_id}/settings/v2/regional", "patch_workspace_settings_regional"),
        ("GET", "/api/workspaces/{workspace_id}/settings/v2/institutional-profile", "read_workspace_institutional_profile"),
        ("PATCH", "/api/workspaces/{workspace_id}/settings/v2/institutional-profile", "patch_workspace_institutional_profile"),
    }
    actual = {(r["method"], r["path"], r["endpoint"]) for r in settings}
    assert actual == expected

    context = next(r for r in settings if r["endpoint"] == "read_workspace_time_context")
    assert context["resolved_dependency_names"] == ["require_v2_workspace_access"]
    assert context.get("commercial_entitlement_key") is None
    assert context["commercial_gate_status"] == "not_applicable_active_member_time_context"
    assert context["implementation_status"] == "implemented_no_commercial_page_gate"
    gated = [r for r in settings if r["endpoint"] != "read_workspace_time_context"]
    assert len(gated) == 6
    for route in gated:
        assert route["commercial_entitlement_key"] == "feature.administration.page.settings.access"
        assert route["commercial_resource_type"] == "subdomain"
        assert route["commercial_resource_key"] == "administration:settings"


def test_regional_resource_mapping_and_route_runtime_remain_untouched():
    mappings = (BACKEND / "services" / "entitlements_v2" / "resource_mappings.py").read_text(encoding="utf-8-sig")
    routes = (BACKEND / "api" / "routes" / "workspace_settings_v2.py").read_text(encoding="utf-8-sig")
    assert '"feature.administration.page.settings.access":' in mappings
    assert '"subdomain", "administration:settings"' in mappings
    assert 'Depends(require_v2_workspace_access)' in routes
    assert '"feature.administration.page.settings.access"' in routes
    assert '"administration:settings"' in routes


def test_regional_maturity_is_not_promoted_before_currency_formatting_scope():
    service = (BACKEND / "services" / "workspace_settings_v2" / "service.py").read_text(encoding="utf-8-sig")
    contract = (ROOT / "backend" / "tests" / "test_workspace_settings_v2_contract.py").read_text(encoding="utf-8-sig")
    assert '"regional_reporting": "partial"' in service
    assert '"regional_reporting": "partial"' in contract
