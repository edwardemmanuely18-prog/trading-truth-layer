from datetime import date, datetime

from sqlalchemy.orm import Session

from app.models.currency_rate import CurrencyRate
from app.services.currency.currency_publication_calendar import (
    latest_expected_ecb_publication_date,
)


class CurrencyBootstrapService:

    @staticmethod
    def has_exchange_rates(
        db: Session,
    ) -> bool:
        return db.query(CurrencyRate).first() is not None

    @staticmethod
    def has_todays_rates(
        db: Session,
    ) -> bool:
        # Retained for callers that explicitly need literal calendar-date coverage.
        today = date.today()
        return (
            db.query(CurrencyRate)
            .filter(
                CurrencyRate.provider == "ECB",
                CurrencyRate.rate_date == today,
            )
            .first()
            is not None
        )

    @staticmethod
    def has_expected_rates(
        db: Session,
        *,
        now: datetime | None = None,
    ) -> bool:
        expected_date = latest_expected_ecb_publication_date(now)
        rows = (
            db.query(CurrencyRate)
            .filter(
                CurrencyRate.provider == "ECB",
                CurrencyRate.from_currency == "EUR",
                CurrencyRate.rate_date == expected_date,
            )
            .count()
        )
        # The ECB's standard reference basket contains 30 quote rows including EUR.
        # Requiring the complete persisted snapshot prevents partial days from
        # appearing fresh merely because one currency pair exists.
        return rows >= 30

    @staticmethod
    def requires_synchronization(
        db: Session,
        *,
        now: datetime | None = None,
    ) -> bool:
        if not CurrencyBootstrapService.has_exchange_rates(db):
            return True
        return not CurrencyBootstrapService.has_expected_rates(db, now=now)
