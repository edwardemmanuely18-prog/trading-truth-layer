"""One-shot ECB currency writer for the dedicated Windows scheduled task.

Uses CURRENCY_SYNC_DATABASE_URL from backend/.env. This must authenticate as
an isolated ttl_currency_writer role; never point it at ttl_app_runtime.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from app.core.temporal_context import register_temporal_session_hook

from app.services.currency.currency_synchronization_service import CurrencySynchronizationService

logger = logging.getLogger("ttl.currency_sync")
BACKEND_ROOT = Path(__file__).resolve().parents[3]


def run_once(database_url: str | None = None) -> int:
    """Synchronize the latest ECB daily snapshot using the dedicated writer role."""
    load_dotenv(BACKEND_ROOT / ".env", override=False)
    url = str(database_url or os.getenv("CURRENCY_SYNC_DATABASE_URL") or "").strip()
    if not url:
        raise RuntimeError(
            "CURRENCY_SYNC_DATABASE_URL is not configured. Add a dedicated "
            "ttl_currency_writer connection URL to backend/.env."
        )
    if "asyncpg" in url.split(":", 1)[0].lower():
        raise RuntimeError(
            "CURRENCY_SYNC_DATABASE_URL must use a synchronous PostgreSQL driver; "
            "do not use the asyncpg URL."
        )

    register_temporal_session_hook()
    engine = create_engine(url, pool_pre_ping=True, future=True)
    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    db: Any = session_factory()
    try:
        # Transaction-local capability flag. RLS still restricts this role to ECB
        # rows and the database grant remains SELECT/INSERT/UPDATE on currency_rates.
        db.execute(
            text("SELECT set_config('ttl.currency_sync_access', 'true', true)")
        )
        synchronized = CurrencySynchronizationService.synchronize(db=db)
        logger.info("ECB synchronization completed: %s rate rows processed", synchronized)
        return int(synchronized)
    except Exception:
        db.rollback()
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
        count = run_once()
    except Exception:
        logger.exception("ECB currency synchronization failed; persisted rates were not confirmed updated")
        return 1
    print(f"TTL ECB currency synchronization: PASS ({count} currency rates processed)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
