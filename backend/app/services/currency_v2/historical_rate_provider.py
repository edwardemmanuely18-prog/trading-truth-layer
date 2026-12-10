"""Historical FX provider contract for CNS V2."""

from __future__ import annotations

from datetime import date, datetime
from typing import Protocol

from .models import CurrencyRate


class HistoricalRateProvider(Protocol):
    """Provider contract for deterministic historical FX lookup."""

    def get_rate(
        self,
        *,
        from_currency: str,
        to_currency: str,
        rate_date: date | None,
        rate_timestamp: datetime | None,
    ) -> CurrencyRate | None:
        ...
