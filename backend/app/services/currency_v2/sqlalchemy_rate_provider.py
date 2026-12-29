"""Read-only historical FX provider over persisted ECB reference rates.

The ECB feed is a daily EUR reference-rate snapshot. It is suitable for
historical conversion only; it is deliberately not exposed as a live provider.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

from app.models.currency_rate import CurrencyRate as CurrencyRateRow
from app.services.currency.currency_publication_calendar import (
    expected_ecb_rate_date_for_observation,
)

from .models import CurrencyRate as CNSCurrencyRate


class SQLAlchemyHistoricalECBRateProvider:
    """Resolve historical direct/cross rates from persisted EUR-based ECB rows.

    Each lookup owns a short-lived SQLAlchemy session and performs SELECT only.
    No session is retained across threads or materialization runs.
    """

    def __init__(
        self,
        session_factory: Callable[[], Any],
        *,
        max_lookback_days: int = 7,
    ) -> None:
        if max_lookback_days < 0 or max_lookback_days > 14:
            raise ValueError("max_lookback_days must be between 0 and 14")
        self._session_factory = session_factory
        self.max_lookback_days = max_lookback_days

    def get_rate(
        self,
        *,
        from_currency: str,
        to_currency: str,
        rate_date: date | None,
        rate_timestamp: datetime | None,
    ) -> CNSCurrencyRate | None:
        source = str(from_currency or "").strip().upper()
        target = str(to_currency or "").strip().upper()
        requested_date = rate_date or (rate_timestamp.date() if rate_timestamp else None)
        if not source or not target or requested_date is None:
            return None
        if source == target:
            return CNSCurrencyRate(
                from_currency=source,
                to_currency=target,
                rate=Decimal("1"),
                rate_date=requested_date,
                provider="TTL",
                source="identity",
                rate_id="identity",
            )

        required = {currency for currency in (source, target) if currency != "EUR"}
        if not required:
            return CNSCurrencyRate(
                from_currency=source,
                to_currency=target,
                rate=Decimal("1"),
                rate_date=requested_date,
                provider="TTL",
                source="identity",
                rate_id="identity",
            )

        expected_rate_date = expected_ecb_rate_date_for_observation(
            requested_date=requested_date,
            rate_timestamp=rate_timestamp,
        )
        # A previous publication is valid only when it is the date the ECB
        # calendar says should apply to this observation (weekends/holidays).
        # A missed weekday publication is not silently substituted with a
        # seven-day-old snapshot.
        lower_bound = requested_date - timedelta(days=self.max_lookback_days)
        if expected_rate_date < lower_bound:
            return None
        db = self._session_factory()
        try:
            rows = (
                db.query(CurrencyRateRow)
                .filter(
                    CurrencyRateRow.from_currency == "EUR",
                    CurrencyRateRow.to_currency.in_(sorted(required)),
                    CurrencyRateRow.provider == "ECB",
                    CurrencyRateRow.rate_date == expected_rate_date,
                )
                .order_by(CurrencyRateRow.rate_date.desc())
                .all()
            )
        finally:
            db.close()

        # Build only from provider rows that satisfy the requested direction,
        # provider and time bounds. A common publication date prevents mixing
        # different daily snapshots into one synthetic cross rate.
        by_date: dict[date, dict[str, Decimal]] = {}
        for row in rows:
            if str(getattr(row, "from_currency", "")).upper() != "EUR":
                continue
            if str(getattr(row, "provider", "")).upper() != "ECB":
                continue
            currency = str(getattr(row, "to_currency", "")).upper()
            effective_date = getattr(row, "rate_date", None)
            if currency not in required or not isinstance(effective_date, date):
                continue
            if effective_date != expected_rate_date:
                continue
            try:
                value = Decimal(str(row.exchange_rate))
            except (InvalidOperation, TypeError, ValueError):
                continue
            if value <= 0 or not value.is_finite():
                continue
            by_date.setdefault(effective_date, {})[currency] = value

        common_dates = [
            effective_date
            for effective_date, quotes in by_date.items()
            if required.issubset(quotes.keys())
        ]
        if not common_dates:
            return None
        effective_date = max(common_dates)
        quotes = by_date[effective_date]
        eur_to_source = Decimal("1") if source == "EUR" else quotes[source]
        eur_to_target = Decimal("1") if target == "EUR" else quotes[target]
        cross_rate = eur_to_target / eur_to_source
        if cross_rate <= 0 or not cross_rate.is_finite():
            return None

        source_quote = str(eur_to_source)
        target_quote = str(eur_to_target)
        return CNSCurrencyRate(
            from_currency=source,
            to_currency=target,
            rate=cross_rate,
            rate_date=effective_date,
            rate_timestamp=None,
            provider="ECB",
            source="ECB_DAILY_REFERENCE_EUR_CROSS_RATE",
            rate_id=f"ECB:{source}:{target}:{effective_date.isoformat()}",
            metadata={
                "rate_basis": "EUR_REFERENCE_CROSS_RATE",
                "requested_rate_date": requested_date.isoformat(),
                "expected_publication_date": expected_rate_date.isoformat(),
                "effective_rate_date": effective_date.isoformat(),
                "lookback_days": (requested_date - effective_date).days,
                "freshness_policy": "STRICT_ECB_PUBLICATION_CALENDAR_NO_STALE_SUBSTITUTION",
                "eur_to_source": source_quote,
                "eur_to_target": target_quote,
                "provider": "ECB",
                "temporal_semantics": "DAILY_HISTORICAL_REFERENCE_NOT_LIVE",
            },
        )
