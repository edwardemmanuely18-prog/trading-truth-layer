from pathlib import Path


def test_local_activation_launcher_reuses_existing_backend_and_database_without_temp_login():
    script = Path(__file__).resolve().parents[1] / "scripts" / "run_local_iec_general_acquisition.ps1"
    source = script.read_text(encoding="utf-8")

    assert "app.main:app" in source
    assert "--port 8001" in source
    assert '"development"' in source
    assert '"TTL_IEC_GENERAL_ACQUISITION_ALLOW_LOCAL_TEST"' in source
    assert '"TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING"' in source
    assert "I_CONFIRM_NON_PRODUCTION_DATABASE" in source
    assert '"127.0.0.1", 8877' in source
    assert "DATABASE_URL =" not in source
    assert "_provision_temporary_ui_test_login" not in source
    assert "uvicorn app.main:app" in source


def test_local_activation_launcher_does_not_offer_an_alternate_frontend_or_api_port():
    script = Path(__file__).resolve().parents[1] / "scripts" / "run_local_iec_general_acquisition.ps1"
    source = script.read_text(encoding="utf-8")

    assert "--port 8001" in source
    assert "3002" not in source
    assert "8011" not in source
    assert "127.0.0.1:8877" in source
