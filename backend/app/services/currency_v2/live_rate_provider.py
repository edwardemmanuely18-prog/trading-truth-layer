"""Live FX provider contract for CNS V2."""

from __future__ import annotations

from datetime import date, datetime
from typing import Protocol

from .models import CurrencyRate


class LiveRateProvider(Protocol):
    """Provider contract for current FX lookup."""

    def get_rate(
        self,
        *,
        from_currency: str,
        to_currency: str,
        rate_date: date | None,
        rate_timestamp: datetime | None,
    ) -> CurrencyRate | None:
        ...
