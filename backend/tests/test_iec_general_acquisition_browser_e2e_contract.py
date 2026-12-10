"""Static contract tests for Wave 17F browser E2E; no application imports or DB access."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BROWSER_E2E = ROOT / "tests" / "iec_general_acquisition_browser_e2e.py"
RUNNER = ROOT / "scripts" / "run_iec_general_acquisition_browser_e2e.ps1"
LOCAL_RUNNER = ROOT / "scripts" / "test_iec_general_acquisition_browser_e2e_local.ps1"


def _source(path: Path) -> str:
    assert path.is_file(), f"required file missing: {path.name}"
    return path.read_text(encoding="utf-8")


def test_browser_e2e_uses_real_playwright_edge_and_operator_route():
    source = _source(BROWSER_E2E)
    assert "from playwright.sync_api import sync_playwright" in source
    assert 'launch(channel="msedge"' in source
    assert "Open general acquisition console" in source
    assert "general-acquisitions" in source
    assert "section[aria-labelledby='general-acquisition-form-title'] form" in source


def test_browser_e2e_uses_local_frontend_and_local_fastapi_only():
    source = _source(BROWSER_E2E)
    assert 'API_BASE_URL = f"http://{API_HOST}:{API_PORT}"' in source
    assert 'FRONTEND_BASE_URL = f"http://{FRONTEND_HOST}:{FRONTEND_PORT}"' in source
    assert '"NEXT_PUBLIC_API_BASE_URL"' in source
    assert "trading-truth-layer.onrender.com" in source
    assert "WAVE_17F_NO_PRODUCTION_API_REQUESTS: PASS" in source


def test_browser_authentication_is_test_token_in_local_storage():
    source = _source(BROWSER_E2E)
    assert "create_access_token(str(owner_id))" in source
    assert "ttl_access_token" in source
    assert "ttl_active_workspace_id" in source
    assert "Authorization" in source


def test_source_fixture_is_in_memory_and_loopback_only():
    source = _source(BROWSER_E2E)
    assert "start_sample_api(fixture_state)" in source
    assert "WAVE_17F_SAMPLE_SOURCE_PERSISTENCE: NONE" in source
    assert "WAVE_17F_SAMPLE_API_REQUESTS_AFTER_REPLAY: 2" in source
    assert "stop_sample_api(source_server, source_thread)" in source


def test_test_mapping_is_process_only_and_production_bindings_stay_empty():
    source = _source(BROWSER_E2E)
    assert "GENERAL_SOURCE_MAPPING_BINDINGS == ()" in source
    assert "approved_general_mapping_binding_for = process_only_binding" in source
    assert "approved_general_mapping_binding_for = original_binding_lookup" in source
    assert "TEST_ONLY" not in source or "_build_process_only_test_binding" in source


def test_ui_asserts_raw_metrics_boundary_and_replay():
    source = _source(BROWSER_E2E)
    for marker in (
        "WAVE_17F_BROWSER_GENERAL_ACQUISITION: PASS",
        "WAVE_17F_UI_RAW_REFERENCES_VISIBLE: 2",
        "WAVE_17F_UI_METRIC_REFERENCES_VISIBLE: 2",
        "WAVE_17F_BROWSER_REPLAY_IDEMPOTENT: PASS",
        "WAVE_17F_CANONICAL_REGISTRY_READBACK: PASS",
        "WAVE_17F_TYPED_METRIC_LINEAGE: PASS",
        "WAVE_17F_DURABLE_TWO_PAGE_CHECKPOINT: PASS",
    ):
        assert marker in source


def test_e2e_checks_authoritative_registry_and_checkpoint_values():
    source = _source(BROWSER_E2E)
    assert "read_institutional_raw_evidence_by_canonical_refs" in source
    assert "read_source_metrics_by_canonical_refs" in source
    assert "pages_committed" in source
    assert "records_committed" in source
    assert "metrics_committed" in source
    assert '== "COMPLETED"' in source


def test_cleanup_and_baseline_restore_are_unconditional():
    source = _source(BROWSER_E2E)
    assert "finally:" in source
    assert "_cleanup_synthetic_tenant" in source
    assert "WAVE_17F_SYNTHETIC_TENANT_CLEANUP: PASS" in source
    assert "WAVE_17F_REGISTRY_BASELINE_RESTORED: True" in source
    assert "WAVE_17F_CHECKPOINT_BASELINE_RESTORED: True" in source


def test_runner_requires_explicit_confirmation_and_hidden_exact_staging_url():
    source = _source(RUNNER)
    assert "RUN_IEC_GENERAL_ACQUISITION_BROWSER_E2E_STAGING" in source
    assert "Read-Host -Prompt" in source and "-AsSecureString" in source
    assert "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech" in source
    assert "neondb" in source
    assert "StagingDatabaseUrl" in source


def test_runner_checks_dependencies_and_ports_before_database_prompt():
    source = _source(RUNNER)
    confirmation_index = source.index("RUN_IEC_GENERAL_ACQUISITION_BROWSER_E2E_STAGING")
    assert "playwright.sync_api" in source
    assert "node_modules" in source and "msedge.exe" in source
    assert "TcpListener" in source
    assert source.index("Assert-PortAvailable") < confirmation_index
    assert source.index("Python Playwright is not installed") < confirmation_index


def test_local_runner_does_not_access_database_or_start_browser():
    source = _source(LOCAL_RUNNER)
    assert "test_iec_general_acquisition_browser_e2e_contract.py" in source
    assert "$env:DATABASE_URL" not in source
    assert "StagingDatabaseUrl" not in source
    assert "Read-Host" not in source


def test_node_frontend_process_does_not_receive_database_or_cursor_secrets():
    source = _source(BROWSER_E2E)
    assert 'for sensitive_name in ("DATABASE_URL", "TTL_IEC_CURSOR_ENCRYPTION_KEY", "TTL_FIXTURE_BEARER_TOKEN")' in source
    assert 'env.pop(sensitive_name, None)' in source


def test_runner_checks_wave16_helpers_before_database_prompt():
    source = _source(RUNNER)
    confirmation_index = source.index("RUN_IEC_GENERAL_ACQUISITION_BROWSER_E2E_STAGING")
    helper_names = (
        "iec_general_acquisition_sample_api_e2e.py",
        "iec_general_acquisition_sample_source_api.py",
        "iec_staging_claim_acquisition_e2e.py",
        "iec_staging_risk_core_claim_acquisition_e2e.py",
    )
    for helper in helper_names:
        assert helper in source
        assert source.index(helper) < confirmation_index


def test_browser_blocks_production_api_fallback_before_transmission():
    source = _source(BROWSER_E2E)
    assert 'page.route("https://trading-truth-layer.onrender.com/**", block_production_backend)' in source
    assert 'route.abort("blockedbyclient")' in source
    assert "WAVE_17F_NO_PRODUCTION_API_REQUESTS: PASS" in source


def test_browser_acceptance_scope_discloses_api_seeded_setup_boundary():
    source = _source(BROWSER_E2E)
    assert "WAVE_17F_FIXTURE_SETUP_METHOD: AUTHENTICATED_API_SEEDING" in source
    assert "source provisioning forms are not browser-tested in this wave" in source
