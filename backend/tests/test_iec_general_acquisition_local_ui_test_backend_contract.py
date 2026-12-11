"""Static guards for the explicitly local Wave 17C browser-test entrypoint."""
from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _read(relative: str) -> str:
    path = REPO / relative
    assert path.is_file(), f"Missing reviewed file: {relative}"
    return path.read_text(encoding="utf-8")


def test_local_test_backend_is_guarded_before_application_import() -> None:
    source = _read("backend/tests/iec_general_acquisition_local_ui_test_backend.py")
    ast.parse(source)
    assert source.index("_validate_runtime_before_application_import()") < source.index("from app.main import app")
    for token in (
        'os.environ.get("ENVIRONMENT", "").strip().lower() != "test"',
        '"TTL_IEC_GENERAL_ACQUISITION_ENABLED"',
        '"TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV"',
        '"TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING"',
        '"TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE"',
        '"TTL_IEC_CURSOR_ENCRYPTION_KEY"',
        'EXPECTED_DB_HOST = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"',
        'EXPECTED_DB_NAME = "neondb"',
        'EXPECTED_BIND_HOST = "127.0.0.1"',
        'EXPECTED_BIND_PORT = "8011"',
        'allow_origins=sorted(EXPECTED_UI_ORIGINS)',
        'application.middleware_stack = None',
    ):
        assert token in source, f"Missing local backend gate: {token}"


def test_only_exact_risk_sample_binding_is_process_local() -> None:
    source = _read("backend/tests/iec_general_acquisition_local_ui_test_backend.py")
    assert 'GENERAL_SOURCE_MAPPING_BINDINGS != ()' in source
    assert 'SAMPLE_SYSTEM_KEY = "ttl-iec-wave16-sample-risk-api"' in source
    assert 'SAMPLE_SCHEMA_VERSION = "sample-risk-v1"' in source
    assert 'SAMPLE_SOURCE_ROLE = "RISK"' in source
    assert 'SAMPLE_MAPPING_ID = "wave16-test-only-risk-snapshot-var-v1"' in source
    assert '"deployment_tier": "TEST_ONLY"' in source
    assert '"not_for_production": True' in source
    assert '"test_purpose": "wave17c_local_browser_ui_e2e_only"' in source
    assert 'general_route.approved_general_mapping_binding_for = _approved_mapping_lookup_for_local_ui_e2e' in source
    assert 'return _test_binding if exact_sample else _original_lookup(connection)' in source
    assert '"PRODUCTION_ACTIVATION: NOT_ENABLED"' in source


def test_backend_launcher_requires_lab_fixture_and_loopback_listener() -> None:
    source = _read("backend/scripts/run_iec_general_acquisition_local_ui_test_backend.ps1")
    for token in (
        '"http://127.0.0.1:8877/fixture-info"',
        'TTL_IEC_INSTITUTIONAL_SYSTEMS_LAB_WAVE17B',
        'RUN_IEC_GENERAL_ACQUISITION_LOCAL_UI_TEST_BACKEND',
        'Read-Host "Paste the dedicated iec-staging PostgreSQL URL (hidden input)" -AsSecureString',
        '"127.0.0.1"',
        '$Port = 8011',
        'tests.iec_general_acquisition_local_ui_test_backend:app',
        'GENERAL_SOURCE_MAPPING_BINDINGS: unchanged and empty',
    ):
        assert token in source, f"Missing backend launcher guard: {token}"
    assert "--host $HostAddress --port $Port" in source
    assert "--reload" not in source
    assert "CORS_ALLOW_ORIGINS" in source
    assert '["http://localhost:3002","http://127.0.0.1:3002"]' in source


def test_frontend_launcher_targets_only_the_test_backend() -> None:
    source = _read("frontend/scripts/run_iec_general_acquisition_local_ui_e2e.ps1")
    assert '"http://127.0.0.1:8011"' in source
    assert "http://localhost:3002" in source
    assert "--hostname $HostAddress --port $Port" in source
    assert "localhost:3001 is not modified" in source


def test_profile_ui_distinguishes_metadata_onboarding_from_general_route() -> None:
    source = _read("frontend/src/app/workspace/[workspaceId]/institutional-evidence-connectivity/[profileId]/page.tsx")
    assert "General route is separate" in source
    assert "Request-time policy check" in source
    assert "Connection metadata only" in source
    assert "This page does not acquire or register evidence." in source
    assert "Evidence acquisition disabled</Pill>" not in source
    assert "topology?.acquisition_disabled_reason" not in source


def test_general_console_keeps_server_owned_mapping_policy() -> None:
    source = _read("frontend/src/app/workspace/[workspaceId]/institutional-evidence-connectivity/[profileId]/general-acquisitions/page.tsx")
    assert "acquireGeneralClaimEvidence" in source
    assert "Server gate and mapping approval remain authoritative" in source
    assert "Availability is determined by the backend process serving this page" in source
    assert "The endpoint remains disabled unless the deployment operator explicitly enables it" not in source
    payload_start = source.index("acquireGeneralClaimEvidence(")
    payload_end = source.index("setResult(response);", payload_start)
    request_call = source[payload_start:payload_end]
    assert "idempotency_key:" in request_call and "correlation_id:" in request_call
    assert "mapping_ids:" not in request_call and "mapping_id:" not in request_call and "source_url:" not in request_call
    assert "source declarations alone do not authorize acquisition" in source


def test_frontend_e2e_uses_isolated_next_build_directory():
    config = _read("frontend/next.config.ts")
    launcher = _read("frontend/scripts/run_iec_general_acquisition_local_ui_e2e.ps1")
    assert 'distDir: process.env.TTL_NEXT_DIST_DIR || ".next"' in config
    assert '$PreviousDistDir = [Environment]::GetEnvironmentVariable("TTL_NEXT_DIST_DIR", "Process")' in launcher
    assert '[Environment]::SetEnvironmentVariable("TTL_NEXT_DIST_DIR", ".next-iec-wave17c", "Process")' in launcher
    assert 'Remove-Item Env:TTL_NEXT_DIST_DIR -ErrorAction SilentlyContinue' in launcher
    assert 'localhost:3001 is not modified' in launcher
    assert '--port $Port' in launcher
