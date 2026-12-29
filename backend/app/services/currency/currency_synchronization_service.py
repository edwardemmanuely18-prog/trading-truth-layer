from datetime import datetime
from sqlalchemy.orm import Session

from app.services.currency.rate_sync_service import (
    CurrencyRateSyncService,
    CurrencySyncSummary,
)


class CurrencySynchronizationService:

    @staticmethod
    def synchronize(
        db: Session,
    ) -> int:
        """Backward-compatible entry point for the scheduled ECB history sync."""
        summary = CurrencySynchronizationService.synchronize_history(
            db=db,
            commit=True,
        )
        return summary.rows_received

    @staticmethod
    def synchronize_history(
        *,
        db: Session,
        now: datetime | None = None,
        commit: bool = False,
    ) -> CurrencySyncSummary:
        """Synchronize and report the full recoverable 90-day ECB publication window."""
        return CurrencyRateSyncService.sync_history(
            db=db,
            now=now,
            commit=commit,
        )
