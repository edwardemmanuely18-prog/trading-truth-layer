from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from typing import Mapping

logger = logging.getLogger("ttl.billing_v2.embedded_processor")

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_WORKER_COMMAND = (
    "from app.services.billing_v2.processor.worker import run_forever; "
    "run_forever()"
)


def _enabled(value: str | None) -> bool:
    return str(value or "").strip().lower() in _TRUE_VALUES


def build_worker_environment(source: Mapping[str, str] | None = None) -> dict[str, str]:
    """Build an isolated worker environment without changing the API process."""
    values = dict(os.environ if source is None else source)
    worker_database_url = str(
        values.get("TTL_BILLING_PROCESSOR_DATABASE_URL", "") or ""
    ).strip()
    if not worker_database_url:
        raise RuntimeError(
            "BILLING_PROCESSOR_DATABASE_URL_REQUIRED_FOR_EMBEDDED_RUNTIME"
        )
    if not _enabled(values.get("TTL_BILLING_V2_ENABLED")):
        raise RuntimeError("BILLING_PROCESSOR_BLOCKED: TTL_BILLING_V2_ENABLED is false")
    if not _enabled(values.get("TTL_BILLING_PROCESSOR_ENABLED")):
        raise RuntimeError(
            "BILLING_PROCESSOR_BLOCKED: TTL_BILLING_PROCESSOR_ENABLED is false"
        )

    values["DATABASE_URL"] = worker_database_url
    values["TTL_DATABASE_SERVICE"] = "billing_processor"
    return values


def _supervise_worker(app, stop_event: threading.Event, worker_env: dict[str, str]) -> None:
    backoff_seconds = 5
    while not stop_event.is_set():
        process: subprocess.Popen | None = None
        try:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    _WORKER_COMMAND,
                ],
                env=worker_env,
                stdin=subprocess.DEVNULL,
                stdout=None,
                stderr=None,
                close_fds=True,
            )
            app.state.ttl_billing_v2_processor_pid = process.pid
        except Exception:
            logger.exception(
                "Billing V2 embedded processor could not be started; it will be retried."
            )
            if stop_event.wait(backoff_seconds):
                break
            backoff_seconds = min(backoff_seconds * 2, 60)
            continue

        backoff_seconds = 5
        while process.poll() is None and not stop_event.wait(1):
            pass

        if stop_event.is_set():
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            break

        logger.error(
            "Billing V2 embedded processor exited unexpectedly (exit_code=%s); restarting.",
            process.returncode,
        )
        app.state.ttl_billing_v2_processor_pid = None
        if stop_event.wait(backoff_seconds):
            break
        backoff_seconds = min(backoff_seconds * 2, 60)

    app.state.ttl_billing_v2_processor_pid = None


def start_embedded_billing_processor(app) -> bool:
    """Start the isolated Billing V2 processor inside the existing web service.

    This is an opt-in, no-additional-service-cost deployment mode. The worker
    runs in a child interpreter with its own processor-only Neon connection.
    """
    if not _enabled(os.getenv("TTL_BILLING_FREE_PLAN_EMBEDDED_PROCESSOR_ENABLED")):
        logger.info("Billing V2 embedded processor is disabled.")
        return False

    worker_env = build_worker_environment()
    stop_event = threading.Event()
    supervisor = threading.Thread(
        target=_supervise_worker,
        args=(app, stop_event, worker_env),
        name="ttl-billing-v2-processor-supervisor",
        daemon=True,
    )
    app.state.ttl_billing_v2_processor_stop_event = stop_event
    app.state.ttl_billing_v2_processor_thread = supervisor
    app.state.ttl_billing_v2_processor_pid = None
    supervisor.start()
    logger.info("Billing V2 embedded processor supervisor started.")
    return True


def stop_embedded_billing_processor(app) -> None:
    stop_event = getattr(app.state, "ttl_billing_v2_processor_stop_event", None)
    supervisor = getattr(app.state, "ttl_billing_v2_processor_thread", None)
    if stop_event is None:
        return
    stop_event.set()
    if supervisor is not None and supervisor.is_alive():
        supervisor.join(timeout=15)
        if supervisor.is_alive():
            logger.warning(
                "Billing V2 embedded processor supervisor did not stop within the shutdown window."
            )
