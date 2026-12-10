"""CNS V2 FX rate resolution policy."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from .historical_rate_provider import HistoricalRateProvider
from .live_rate_provider import LiveRateProvider
from .models import CurrencyNormalizationMode, CurrencyRate


class CurrencyRateResolutionError(RuntimeError):
    """Base exception for rate-resolution failures."""


class RateUnavailableError(CurrencyRateResolutionError):
    """No valid rate can be established for the requested context."""


class RateStaleError(CurrencyRateResolutionError):
    """A live rate exists but violates the configured freshness policy."""


class RateConflictError(CurrencyRateResolutionError):
    """Multiple independent rates conflict within the configured policy."""


class UnsupportedCurrencyError(CurrencyRateResolutionError):
    """A requested currency is outside the configured supported set."""


class CurrencyRateResolver:
    """Resolve rates without silently substituting unsupported values."""

    def __init__(
        self,
        *,
        historical_provider: HistoricalRateProvider | None = None,
        live_provider: LiveRateProvider | None = None,
        max_live_age_seconds: int | None = None,
        supported_currencies: set[str] | frozenset[str] | None = None,
    ) -> None:
        self.historical_provider = historical_provider
        self.live_provider = live_provider
        self.max_live_age_seconds = max_live_age_seconds
        self.supported_currencies = (
            frozenset(currency.upper().strip() for currency in supported_currencies)
            if supported_currencies is not None
            else None
        )

    def resolve(
        self,
        *,
        from_currency: str,
        to_currency: str,
        mode: CurrencyNormalizationMode,
        rate_date: date | None = None,
        rate_timestamp: datetime | None = None,
    ) -> CurrencyRate:
        """Resolve a direct or inverse rate and validate its freshness."""

        source = from_currency.upper().strip()
        target = to_currency.upper().strip()
        self._validate_currencies(source, target)

        if source == target:
            return CurrencyRate(
                from_currency=source,
                to_currency=target,
                rate=1,
                rate_date=rate_date,
                rate_timestamp=rate_timestamp,
                provider="TTL",
                source="identity",
                rate_id="identity",
            )

        provider = (
            self.historical_provider
            if mode == CurrencyNormalizationMode.HISTORICAL
            else self.live_provider
        )
        if provider is None:
            raise RateUnavailableError(
                f"No {mode.value} currency-rate provider is configured."
            )

        try:
            direct = provider.get_rate(
                from_currency=source,
                to_currency=target,
                rate_date=rate_date,
                rate_timestamp=rate_timestamp,
            )
        except UnsupportedCurrencyError:
            raise
        except RateConflictError:
            raise
        except RateStaleError:
            raise

        if direct is not None:
            self.validate_rate(direct, mode=mode)
            return direct

        try:
            inverse = provider.get_rate(
                from_currency=target,
                to_currency=source,
                rate_date=rate_date,
                rate_timestamp=rate_timestamp,
            )
        except UnsupportedCurrencyError:
            raise
        except RateConflictError:
            raise
        except RateStaleError:
            raise

        if inverse is not None:
            self.validate_rate(inverse, mode=mode)
            return CurrencyRate(
                from_currency=source,
                to_currency=target,
                rate=1 / inverse.rate,
                rate_date=inverse.rate_date,
                rate_timestamp=inverse.rate_timestamp,
                provider=inverse.provider,
                source=inverse.source,
                rate_id=f"inverse:{inverse.rate_id or 'unknown'}",
                metadata={
                    **dict(inverse.metadata),
                    "derived_from_inverse": True,
                    "inverse_pair": f"{target}/{source}",
                },
            )

        raise RateUnavailableError(
            f"No {mode.value} rate available for {source}/{target}."
        )

    def validate_rate(
        self,
        rate: CurrencyRate,
        *,
        mode: CurrencyNormalizationMode,
        now: datetime | None = None,
    ) -> None:
        """Validate rate semantics, including live freshness for cached rates."""

        self._validate_currencies(rate.from_currency, rate.to_currency)
        if rate.rate <= 0:
            raise RateUnavailableError("Currency rate must be greater than zero.")

        if mode != CurrencyNormalizationMode.LIVE:
            return
        if self.max_live_age_seconds is None or rate.rate_timestamp is None:
            return

        current = now or datetime.now(timezone.utc)
        timestamp = rate.rate_timestamp
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        age = (current - timestamp).total_seconds()
        if age < 0:
            return
        if age > self.max_live_age_seconds:
            raise RateStaleError(
                f"Live FX rate is stale by {age:.0f}s; maximum is "
                f"{self.max_live_age_seconds}s."
            )

    def _validate_currencies(self, *currencies: str) -> None:
        if self.supported_currencies is None:
            return
        unsupported = [
            currency for currency in currencies if currency not in self.supported_currencies
        ]
        if unsupported:
            raise UnsupportedCurrencyError(
                "Unsupported currency code(s): " + ", ".join(sorted(set(unsupported)))
            )
