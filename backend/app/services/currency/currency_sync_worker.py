"""One-shot, auditable ECB currency synchronization worker.

The worker requires a dedicated CURRENCY_SYNC_DATABASE_URL that authenticates as
ttl_currency_writer. Never use the API DATABASE_URL or ttl_app_runtime role.
"""
from __future__ import annotations

import logging
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[3]
# Load the dedicated worker's local environment before importing app.core.db.
# This does not override process-level values and the writer URL is still read
# only from CURRENCY_SYNC_DATABASE_URL.
load_dotenv(BACKEND_ROOT / ".env", override=False)

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.core.temporal_context import register_temporal_session_hook
from app.models.currency_sync_run import CurrencySyncRun
from app.services.currency.currency_publication_calendar import (
    latest_expected_ecb_publication_date,
)
from app.services.currency.currency_synchronization_service import (
    CurrencySynchronizationService,
)

logger = logging.getLogger("ttl.currency_sync")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _set_writer_context(db: Any) -> None:
    # Transaction-local capability flag. The writer role remains limited by
    # table grants and RLS policies to ECB rate rows and its own run ledger.
    db.execute(text("SELECT set_config('ttl.currency_sync_access', 'true', true)"))


def run_once(database_url: str | None = None) -> dict[str, Any]:
    """Synchronize ECB's rolling 90-day publication history exactly once.

    A run-start record is committed before external I/O. Rate changes and the
    SUCCESS outcome are committed together. On failure, rate changes roll back
    and a separate transaction records FAILED with a bounded diagnostic.
    """
    load_dotenv(BACKEND_ROOT / ".env", override=False)
    url = str(database_url or os.getenv("CURRENCY_SYNC_DATABASE_URL") or "").strip()
    if not url:
        raise RuntimeError(
            "CURRENCY_SYNC_DATABASE_URL is not configured. Supply the dedicated "
            "ttl_currency_writer URL as a deployment secret."
        )
    if "asyncpg" in url.split(":", 1)[0].lower():
        raise RuntimeError(
            "CURRENCY_SYNC_DATABASE_URL must use a synchronous PostgreSQL driver; "
            "do not use the asyncpg URL."
        )

    started = _utc_now()
    expected_date = latest_expected_ecb_publication_date(started)
    run_id = str(uuid.uuid4())

    register_temporal_session_hook()
    engine = create_engine(url, pool_pre_ping=True, future=True)
    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    db: Any = session_factory()

    run_recorded = False
    run = CurrencySyncRun(
        run_id=run_id,
        provider="ECB",
        source_url="https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml",
        status="RUNNING",
        started_at=started,
        expected_publication_date=expected_date,
        created_at=started,
    )
    try:
        actual_role = db.execute(text("SELECT current_user")).scalar()
        if actual_role != "ttl_currency_writer":
            raise RuntimeError(
                "CURRENCY_SYNC_WRITER_ROLE_MISMATCH: expected ttl_currency_writer."
            )
        _set_writer_context(db)
        db.add(run)
        db.commit()  # Durable RUNNING record survives external fetch failures.
        run_recorded = True

        _set_writer_context(db)
        summary = CurrencySynchronizationService.synchronize_history(
            db=db,
            now=started,
            commit=False,
        )
        finished = _utc_now()
        persisted_run = (
            db.query(CurrencySyncRun)
            .filter(CurrencySyncRun.run_id == run_id)
            .first()
        )
        if persisted_run is None:
            raise RuntimeError("CURRENCY_SYNC_RUN_LEDGER_ROW_MISSING")

        persisted_run.status = "SUCCESS"
        persisted_run.finished_at = finished
        persisted_run.expected_publication_date = summary.expected_publication_date
        persisted_run.latest_publication_date = summary.latest_publication_date
        persisted_run.publication_dates_seen = summary.publication_dates_seen
        persisted_run.rows_received = summary.rows_received
        persisted_run.rows_inserted = summary.rows_inserted
        persisted_run.rows_updated = summary.rows_updated
        persisted_run.rows_unchanged = summary.rows_unchanged
        persisted_run.duration_ms = max(
            0,
            int((finished - started).total_seconds() * 1000),
        )
        db.commit()  # FX upserts and successful audit outcome are atomic.

        result = {
            "run_id": run_id,
            "status": "SUCCESS",
            "expected_publication_date": summary.expected_publication_date.isoformat(),
            "latest_publication_date": summary.latest_publication_date.isoformat(),
            "publication_dates_seen": summary.publication_dates_seen,
            "rows_received": summary.rows_received,
            "rows_inserted": summary.rows_inserted,
            "rows_updated": summary.rows_updated,
            "rows_unchanged": summary.rows_unchanged,
            "duration_ms": persisted_run.duration_ms,
        }
        logger.info("ECB currency synchronization completed: %s", result)
        return result

    except Exception as exc:
        db.rollback()
        finished = _utc_now()
        try:
            if not run_recorded:
                raise RuntimeError("CURRENCY_SYNC_RUN_NOT_RECORDED")
            _set_writer_context(db)
            persisted_run = (
                db.query(CurrencySyncRun)
                .filter(CurrencySyncRun.run_id == run_id)
                .first()
            )
            if persisted_run is not None:
                persisted_run.status = "FAILED"
                persisted_run.finished_at = finished
                persisted_run.error_code = (
                    "ECB_PUBLICATION_MISSING"
                    if type(exc).__name__ == "ECBPublicationMissingError"
                    else type(exc).__name__.upper()[:100]
                )
                # Do not persist arbitrary exception text: request URLs,
                # proxy details and provider response bodies may contain secrets.
                persisted_run.error_message = type(exc).__name__[:1000]
                persisted_run.duration_ms = max(
                    0,
                    int((finished - started).total_seconds() * 1000),
                )
                db.commit()
        except Exception as ledger_exc:
            db.rollback()
            if run_recorded:
                logger.exception("Failed to persist ECB synchronization failure outcome")
        logger.exception("ECB currency synchronization failed; rate changes were rolled back")
        raise
    finally:
        db.close()
        engine.dispose()


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        result = run_once()
    except Exception:
        return 1
    print(
        "TTL ECB currency synchronization: PASS "
        f"(run_id={result['run_id']}, "
        f"publication_date={result['latest_publication_date']}, "
        f"inserted={result['rows_inserted']}, "
        f"updated={result['rows_updated']}, "
        f"unchanged={result['rows_unchanged']})",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
