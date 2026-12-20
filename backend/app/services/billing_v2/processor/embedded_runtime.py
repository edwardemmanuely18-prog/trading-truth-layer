from __future__ import annotations

import logging
import os
import threading

from app.core.config import settings
from app.services.billing_v2.processor import worker

logger = logging.getLogger("ttl.billing_v2.embedded_processor")

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


def _enabled(value: str | None) -> bool:
    return str(value or "").strip().lower() in _TRUE_VALUES


def _supervise_worker(stop_event: threading.Event) -> None:
    backoff_seconds = 5
    while not stop_event.is_set():
        try:
            worker.run_forever(
                worker_id=f"billing-processor-embedded-{os.getpid()}",
                stop_event=stop_event,
            )
            if stop_event.is_set():
                break
            logger.error("Billing V2 processor loop exited unexpectedly; it will be restarted.")
        except Exception:
            logger.exception("Billing V2 processor loop failed; it will be restarted.")
        if stop_event.wait(backoff_seconds):
            break
        backoff_seconds = min(backoff_seconds * 2, 60)


def start_embedded_billing_processor(app) -> bool:
    """Start Billing V2 processing without adding a paid Render service."""
    if not bool(getattr(settings, "TTL_BILLING_FREE_PLAN_EMBEDDED_PROCESSOR_ENABLED", False)):
        logger.info("Billing V2 embedded processor is disabled.")
        return False
    if not bool(getattr(settings, "TTL_BILLING_V2_ENABLED", False)):
        raise RuntimeError("BILLING_PROCESSOR_BLOCKED: TTL_BILLING_V2_ENABLED is false")
    if not bool(getattr(settings, "TTL_BILLING_PROCESSOR_ENABLED", False)):
        raise RuntimeError("BILLING_PROCESSOR_BLOCKED: TTL_BILLING_PROCESSOR_ENABLED is false")

    worker_database_url = str(
        os.getenv("TTL_BILLING_PROCESSOR_DATABASE_URL", "") or ""
    ).strip()
    if not worker_database_url:
        raise RuntimeError("BILLING_PROCESSOR_DATABASE_URL_REQUIRED_FOR_EMBEDDED_RUNTIME")

    # This pool authenticates independently as ttl_billing_processor_worker.
    # The API's DATABASE_URL and API sessionmaker are never replaced.
    worker.configure_embedded_processor_database(worker_database_url)

    stop_event = threading.Event()
    supervisor = threading.Thread(
        target=_supervise_worker,
        args=(stop_event,),
        name="ttl-billing-v2-processor-supervisor",
        daemon=True,
    )
    app.state.ttl_billing_v2_processor_stop_event = stop_event
    app.state.ttl_billing_v2_processor_thread = supervisor
    app.state.ttl_billing_v2_processor_status = "starting"
    supervisor.start()
    app.state.ttl_billing_v2_processor_status = "running"
    logger.info("Billing V2 embedded processor supervisor started.")
    return True


def stop_embedded_billing_processor(app) -> None:
    stop_event = getattr(app.state, "ttl_billing_v2_processor_stop_event", None)
    supervisor = getattr(app.state, "ttl_billing_v2_processor_thread", None)
    if stop_event is not None:
        stop_event.set()
    if supervisor is not None and supervisor.is_alive():
        supervisor.join(timeout=15)
        if supervisor.is_alive():
            logger.warning(
                "Billing V2 embedded processor supervisor did not stop within the shutdown window."
            )
    worker.dispose_embedded_processor_database()
    app.state.ttl_billing_v2_processor_status = "stopped"
