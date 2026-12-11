"""Static contract for safe isolated Next.js route-recovery runner; no app imports or DB."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BROWSER_E2E = ROOT / "tests" / "iec_general_acquisition_browser_e2e.py"
RUNNER = ROOT / "scripts" / "run_iec_general_acquisition_browser_e2e_preserve_backend_frontend.ps1"


def test_isolated_browser_frontend_uses_webpack_for_route_recovery():
    source = BROWSER_E2E.read_text(encoding="utf-8")
    assert 'FRONTEND_PORT = 3000' in source
    assert 'command = [npm, "run", "dev", "--", "--hostname", FRONTEND_HOST, "--port", str(FRONTEND_PORT), "--webpack"]' in source
    assert 'env["NEXT_PUBLIC_API_BASE_URL"] = API_BASE_URL' in source


def test_old_isolated_build_is_preserved_not_deleted():
    source = RUNNER.read_text(encoding="utf-8")
    assert '$env:TTL_NEXT_DIST_DIR = ".next-iec-preserve-backend-e2e"' in source
    assert 'Move-Item -LiteralPath $IsolatedDistDir -Destination $ArchivedDistDir' in source
    assert 'WAVE_17F_PRIOR_ISOLATED_NEXT_BUILD_PRESERVED: True' in source
    assert 'Remove-Item -LiteralPath $IsolatedDistDir' not in source


def test_live_frontend_and_backend_are_not_retargeted():
    source = RUNNER.read_text(encoding="utf-8")
    assert '$ApiPort = 8765' in source or '$ApiPort = 8765' in source
    assert '$FrontendPort = 3000' in source
    assert 'Existing project backend 8001 and frontend 3001 remain running' in source
    assert '$env:TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING = "true"' in source
    assert 'GENERAL_SOURCE_MAPPING_BINDINGS remains unchanged' in source
