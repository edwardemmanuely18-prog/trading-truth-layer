"""Durable operational ledger for the privileged ECB FX sync worker."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Column, Date, DateTime, Integer, String, Text

from app.core.db import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CurrencySyncRun(Base):
    __tablename__ = "currency_sync_runs"

    run_id = Column(String(36), primary_key=True)
    provider = Column(String(32), nullable=False, index=True)
    source_url = Column(String(512), nullable=False)
    status = Column(String(16), nullable=False, index=True)
    started_at = Column(DateTime(timezone=True), nullable=False)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    expected_publication_date = Column(Date, nullable=True)
    latest_publication_date = Column(Date, nullable=True)
    publication_dates_seen = Column(Integer, nullable=False, default=0)
    rows_received = Column(Integer, nullable=False, default=0)
    rows_inserted = Column(Integer, nullable=False, default=0)
    rows_updated = Column(Integer, nullable=False, default=0)
    rows_unchanged = Column(Integer, nullable=False, default=0)
    error_code = Column(String(100), nullable=True)
    error_message = Column(Text, nullable=True)
    duration_ms = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utc_now)
