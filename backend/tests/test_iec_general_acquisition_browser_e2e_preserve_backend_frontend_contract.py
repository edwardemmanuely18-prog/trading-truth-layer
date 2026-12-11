"""Static/no-database contract checks for the alternate browser-E2E runner."""
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent


def read(relative: str) -> str:
    path = REPO / relative
    assert path.is_file(), f"Missing reviewed file: {relative}"
    return path.read_text(encoding="utf-8")


def test_runner_preserves_existing_project_backend_and_frontend_ports():
    source = read("backend/scripts/run_iec_general_acquisition_browser_e2e_preserve_backend_frontend.ps1")
    assert '$FixturePort = 8877' in source
    assert '$ApiPort = 8765' in source
    assert '$FrontendPort = 3000' in source
    assert 'Assert-PortAvailable $FixturePort' in source
    assert 'Assert-PortAvailable $ApiPort' in source
    assert 'Assert-PortAvailable $FrontendPort' in source
    assert '$env:TTL_NEXT_DIST_DIR = ".next-iec-preserve-backend-e2e"' in source
    assert '"TTL_NEXT_DIST_DIR"' in source
    assert 'Existing project backend 8001 and frontend 3001 remain running' in source
    assert 'existing lab process on 8877 must be stopped temporarily' in source
    assert 'tests\\iec_general_acquisition_browser_e2e.py' in source
    assert 'RUN_IEC_GENERAL_ACQUISITION_BROWSER_E2E_PRESERVE_BACKEND_FRONTEND_STAGING' in source
    assert '-AsSecureString' in source
    assert 'GENERAL_SOURCE_MAPPING_BINDINGS remains unchanged' in source
    assert '$FixturePort = 8878' not in source
    assert '$ApiPort = 8001' not in source
    assert '$FrontendPort = 3001' not in source


def test_local_test_runner_does_not_request_db_url_or_execute_e2e():
    source = read("backend/scripts/test_iec_general_acquisition_browser_e2e_preserve_backend_frontend.ps1")
    assert 'test_iec_general_acquisition_browser_e2e_preserve_backend_frontend_contract.py' in source
    assert 'test_iec_general_acquisition_browser_e2e_contract.py' in source
    assert 'DATABASE_URL' not in source
    assert 'Read-Host' not in source
