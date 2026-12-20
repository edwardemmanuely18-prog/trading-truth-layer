from __future__ import annotations

import logging
import os
import threading

from app.core.config import settings
from app.services.billing_v2.paddle.client import PaddleV2Client
from app.services.billing_v2.processor import worker

logger = logging.getLogger("ttl.billing_v2.embedded_processor")
_RUNTIME_READY = False


def is_embedded_processor_ready() -> bool:
    return _RUNTIME_READY


def _processor_database_url() -> str:
    configured = getattr(settings, "TTL_BILLING_PROCESSOR_DATABASE_URL", None)
    getter = getattr(configured, "get_secret_value", None)
    value = getter() if callable(getter) else configured
    return str(value or "").strip()


def _supervise_worker(app, stop_event: threading.Event) -> None:
    global _RUNTIME_READY
    backoff_seconds = 5
    poll_seconds = max(
        15.0,
        min(float(getattr(settings, "TTL_BILLING_FREE_PLAN_PROCESSOR_POLL_SECONDS", 30.0)), 60.0),
    )

    def mark_cycle_ready() -> None:
        global _RUNTIME_READY
        _RUNTIME_READY = True
        app.state.ttl_billing_v2_processor_status = "running"

    while not stop_event.is_set():
        try:
            _RUNTIME_READY = False
            app.state.ttl_billing_v2_processor_status = "starting"
            worker.run_forever(
                worker_id=f"billing-processor-embedded-{os.getpid()}",
                poll_seconds=poll_seconds,
                stop_event=stop_event,
                on_cycle=mark_cycle_ready,
            )
            if stop_event.is_set():
                break
            logger.error("Billing V2 processor loop exited unexpectedly; restarting.")
        except Exception as exc:
            _RUNTIME_READY = False
            app.state.ttl_billing_v2_processor_status = "degraded"
            # Do not log exception text: database/provider exceptions can contain
            # connection metadata. The exception class is sufficient for triage.
            logger.error(
                "Billing V2 processor loop failed; restarting (error_type=%s).",
                type(exc).__name__,
            )
        if stop_event.wait(backoff_seconds):
            break
        backoff_seconds = min(backoff_seconds * 2, 60)


def start_embedded_billing_processor(app) -> bool:
    """Start Billing V2 inside the existing API service with a separate DB role."""
    global _RUNTIME_READY

    if not bool(getattr(settings, "TTL_BILLING_FREE_PLAN_EMBEDDED_PROCESSOR_ENABLED", False)):
        logger.info("Billing V2 embedded processor is disabled.")
        app.state.ttl_billing_v2_processor_status = "disabled"
        _RUNTIME_READY = False
        return False

    if not bool(getattr(settings, "TTL_BILLING_V2_ENABLED", False)):
        logger.warning("Billing V2 embedded processor blocked: billing_v2_disabled.")
        app.state.ttl_billing_v2_processor_status = "blocked"
        _RUNTIME_READY = False
        return False
    if not bool(getattr(settings, "TTL_BILLING_PROCESSOR_ENABLED", False)):
        logger.warning("Billing V2 embedded processor blocked: billing_processor_disabled.")
        app.state.ttl_billing_v2_processor_status = "blocked"
        _RUNTIME_READY = False
        return False

    database_url = _processor_database_url()
    if not database_url:
        logger.warning("Billing V2 embedded processor blocked: processor_database_url_missing.")
        app.state.ttl_billing_v2_processor_status = "blocked"
        _RUNTIME_READY = False
        return False

    try:
        # The processor uses an isolated pool and verifies current_user before
        # readiness is published. The API DATABASE_URL/sessionmaker is untouched.
        worker.configure_embedded_processor_database(database_url)
        client = PaddleV2Client.from_settings(settings)
        client.close()
    except Exception as exc:
        worker.dispose_embedded_processor_database()
        logger.error(
            "Billing V2 embedded processor configuration failed (error_type=%s).",
            type(exc).__name__,
        )
        app.state.ttl_billing_v2_processor_status = "blocked"
        _RUNTIME_READY = False
        return False

    stop_event = threading.Event()
    supervisor = threading.Thread(
        target=_supervise_worker,
        args=(app, stop_event),
        name="ttl-billing-v2-processor-supervisor",
        daemon=True,
    )
    app.state.ttl_billing_v2_processor_stop_event = stop_event
    app.state.ttl_billing_v2_processor_thread = supervisor
    app.state.ttl_billing_v2_processor_status = "starting"
    supervisor.start()
    _RUNTIME_READY = False
    app.state.ttl_billing_v2_processor_status = "starting"
    logger.info("Billing V2 embedded processor supervisor started with dedicated DB role.")
    return True


def stop_embedded_billing_processor(app) -> None:
    global _RUNTIME_READY
    _RUNTIME_READY = False
    stop_event = getattr(app.state, "ttl_billing_v2_processor_stop_event", None)
    supervisor = getattr(app.state, "ttl_billing_v2_processor_thread", None)
    if stop_event is not None:
        stop_event.set()
    if supervisor is not None and supervisor.is_alive():
        supervisor.join(timeout=15)
        if supervisor.is_alive():
            logger.warning(
                "Billing V2 embedded processor supervisor did not stop within shutdown window."
            )
    worker.dispose_embedded_processor_database()
    app.state.ttl_billing_v2_processor_status = "stopped"
