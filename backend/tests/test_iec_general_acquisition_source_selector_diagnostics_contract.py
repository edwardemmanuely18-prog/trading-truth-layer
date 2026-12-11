"""Static contracts for IEC acquisition selector-load diagnostics; no DB or app imports."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT.parent / "frontend" / "src" / "app" / "workspace" / "[workspaceId]" / "institutional-evidence-connectivity" / "[profileId]" / "general-acquisitions" / "page.tsx"
E2E = ROOT / "tests" / "iec_general_acquisition_browser_e2e.py"


def test_source_and_claim_load_failures_are_independent_and_visible():
    source = PAGE.read_text(encoding="utf-8")
    assert "Unable to load institutional source connections:" in source
    assert "Unable to load persisted UCS claim inventory:" in source
    assert "const systemLoad = institutionalSystemConnectivityApi.list(workspaceId, profileId)" in source
    assert "const claimLoad = api.getUcsV2Claims(workspaceId)" in source
    assert "The source-list API returned no institutional connections for this profile." in source
    assert "sourceEligibilitySummary" in source


def test_browser_e2e_reports_sanitized_source_list_and_api_failure_diagnostics():
    source = E2E.read_text(encoding="utf-8")
    assert "WAVE_17F_SOURCE_LIST_RESPONSE_DIAGNOSTICS:" in source
    assert "WAVE_17F_LOCAL_API_ERROR_DIAGNOSTICS:" in source
    assert "WAVE_17F_VISIBLE_ALERT_TEXT:" in source
    assert '"has_last_discovery_at": bool(system.get("last_discovery_at"))' in source
    assert 'parsed.port != API_PORT' in source
