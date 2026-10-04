"""Bounded CNS V2 rate cache."""

from __future__ import annotations

from datetime import date, datetime
from threading import RLock

from .models import CurrencyNormalizationMode, CurrencyRate


class CurrencyRateCache:
    """Provider-neutral, process-local cache keyed by exact rate context."""

    def __init__(self) -> None:
        self._values: dict[
            tuple[str, str, CurrencyNormalizationMode, date | None, datetime | None],
            CurrencyRate,
        ] = {}
        self._lock = RLock()

    def get(
        self,
        *,
        from_currency: str,
        to_currency: str,
        mode: CurrencyNormalizationMode,
        rate_date: date | None,
        rate_timestamp: datetime | None,
    ) -> CurrencyRate | None:
        key = self._key(
            from_currency,
            to_currency,
            mode,
            rate_date,
            rate_timestamp,
        )
        with self._lock:
            return self._values.get(key)

    def set(
        self,
        rate: CurrencyRate,
        *,
        mode: CurrencyNormalizationMode,
        rate_date: date | None = None,
        rate_timestamp: datetime | None = None,
    ) -> None:
        """Cache a rate against the lookup context used to obtain it.

        The provider's returned date/timestamp remain part of the CurrencyRate
        provenance. The optional key fields represent the requested lookup
        context, which may intentionally be ``None`` for current/live lookup.
        """

        key = self._key(
            rate.from_currency,
            rate.to_currency,
            mode,
            rate_date,
            rate_timestamp,
        )
        with self._lock:
            self._values[key] = rate

    def clear(self) -> None:
        with self._lock:
            self._values.clear()

    @staticmethod
    def _key(
        from_currency: str,
        to_currency: str,
        mode: CurrencyNormalizationMode,
        rate_date: date | None,
        rate_timestamp: datetime | None,
    ) -> tuple[str, str, CurrencyNormalizationMode, date | None, datetime | None]:
        return (
            from_currency.upper(),
            to_currency.upper(),
            mode,
            rate_date,
            rate_timestamp,
        )
