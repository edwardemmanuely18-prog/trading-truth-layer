from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
CONFIG = BACKEND / "app/core/config.py"
WORKER = BACKEND / "app/services/notifications_v2/dispatcher/worker.py"
PREFLIGHT = BACKEND / "app/services/notifications_v2/dispatcher/deployment_preflight.py"


def _config_env_file_for(service: str) -> str:
    env = os.environ.copy()
    env["TTL_DATABASE_SERVICE"] = service
    env["DATABASE_URL"] = "postgresql://ttl_test_user:ttl_test_password@localhost:5432/ttl_test"
    code = "from app.core.config import Settings; print('NONE' if Settings.model_config.get('env_file') is None else 'CONFIGURED')"
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def test_notifications_dispatcher_does_not_load_shared_repository_dotenv():
    assert _config_env_file_for("notifications_dispatcher") == "NONE"


def test_api_process_retains_existing_repository_dotenv_behavior():
    assert _config_env_file_for("api") == "CONFIGURED"


def test_dispatcher_handles_sigint_and_sigterm_and_finishes_current_claim():
    source = WORKER.read_text(encoding="utf-8")
    assert "_STOP_REQUESTED = Event()" in source
    assert "signal.signal(signal.SIGINT, _request_shutdown)" in source
    assert "signal.signal(signal.SIGTERM, _request_shutdown)" in source
    assert "while not _STOP_REQUESTED.is_set():" in source
    assert "_STOP_REQUESTED.wait(poll_seconds)" in source
    assert "stopped cleanly" in source


def test_deployment_preflight_is_read_only_and_keeps_secrets_out_of_output():
    source = PREFLIGHT.read_text(encoding="utf-8")
    assert "RESEND_API_CALL=NOT_PERFORMED" in source
    assert "EMAIL_SENT=NO" in source
    assert "QUEUE_CLAIMED=NO" in source
    assert "DATABASE_WRITES=NONE" in source
    assert "WORKER_STARTED=NO" in source
    assert "type(exc).__name__" in source
    assert "str(exc)" not in source
    assert "settings.DATABASE_URL" not in source
    assert "settings.RESEND_API_KEY" not in source


def test_preflight_requires_explicit_worker_environment_and_disabled_flag():
    source = PREFLIGHT.read_text(encoding="utf-8")
    for token in (
        '"DATABASE_URL"', '"RESEND_API_KEY"', '"EMAIL_FROM"',
        '"TTL_DATABASE_SERVICE"', '"TTL_NOTIFICATIONS_DISPATCHER_ENABLED"',
        'service == "notifications_dispatcher"',
        'enabled_raw in {"0", "false", "no"}',
    ):
        assert token in source


def test_preflight_checks_worker_role_function_grants_and_no_direct_table_access():
    source = PREFLIGHT.read_text(encoding="utf-8")
    for token in (
        "ttl_notifications_dispatcher_worker",
        "ttl_notifications_dispatcher",
        "claim_execute",
        "complete_execute",
        "outbox_select",
        "attempts_select",
        "role_bypassrls",
        "api_dispatcher_member",
        "statement_timeout",
    ):
        assert token in source
