"""Core CNS V2 monetary normalization engine."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping

from .context import build_normalization_context
from .models import (
    CurrencyRate,
    CurrencyNormalizationContext,
    CurrencyNormalizationMode,
    CurrencyNormalizationStatus,
    NormalizationEntry,
    NormalizedEvidence,
)
from .provenance import build_conversion_metadata, build_normalization_id
from .rate_cache import CurrencyRateCache
from .rate_resolver import (
    CurrencyRateResolutionError,
    CurrencyRateResolver,
    RateConflictError,
    RateStaleError,
    RateUnavailableError,
    UnsupportedCurrencyError,
)


_EXCEPTION_STATUS = {
    RateStaleError: CurrencyNormalizationStatus.RATE_STALE,
    RateConflictError: CurrencyNormalizationStatus.RATE_CONFLICT,
    UnsupportedCurrencyError: CurrencyNormalizationStatus.UNSUPPORTED_CURRENCY,
    RateUnavailableError: CurrencyNormalizationStatus.RATE_UNAVAILABLE,
}


class CurrencyNormalizationEngine:
    """Normalize bounded monetary observations into one reporting currency."""

    def __init__(
        self,
        *,
        resolver: CurrencyRateResolver,
        cache: CurrencyRateCache | None = None,
    ) -> None:
        self.resolver = resolver
        self.cache = cache or CurrencyRateCache()

    def normalize_observations(
        self,
        *,
        workspace_id: int,
        claim_id: int | None,
        reporting_currency: str,
        mode: CurrencyNormalizationMode,
        observations: Iterable[Mapping[str, Any]],
        scope: Mapping[str, Any] | None = None,
        rate_policy: Mapping[str, Any] | None = None,
    ) -> tuple[CurrencyNormalizationContext, list[NormalizedEvidence]]:
        """Normalize observations and return the context plus derived projections."""

        reporting_currency = reporting_currency.upper().strip()
        normalization_id = build_normalization_id()
        entries: list[NormalizationEntry] = []
        normalized: list[NormalizedEvidence] = []

        for observation in observations:
            evidence_id = str(observation.get("evidence_id") or "").strip()
            field = str(observation.get("field") or "amount").strip()
            native_currency = str(observation.get("currency") or "").upper().strip()
            source_timestamp = self._coerce_datetime(observation.get("source_timestamp"))
            rate_date = self._coerce_date(observation.get("rate_date"))
            rate_timestamp = self._coerce_datetime(observation.get("rate_timestamp"))
            if rate_date is None and source_timestamp is not None:
                rate_date = source_timestamp.date()
            if rate_timestamp is None and source_timestamp is not None:
                rate_timestamp = source_timestamp

            source_provider = self._text(observation.get("source_provider"))
            source_reference = self._text(observation.get("source_reference"))
            source_engine = self._text(observation.get("source_engine"))
            source_integrity_hash = self._text(observation.get("source_integrity_hash"))

            raw_status = str(observation.get("status") or "ok").strip().lower()
            amount = observation.get("amount")

            if not evidence_id or not native_currency:
                normalized.append(
                    NormalizedEvidence(
                        evidence_id=evidence_id,
                        field=field,
                        native_amount=Decimal(0),
                        native_currency=native_currency,
                        normalized_amount=None,
                        normalized_currency=reporting_currency,
                        conversion_rate=None,
                        rate_date=rate_date,
                        rate_timestamp=rate_timestamp,
                        rate_provider=None,
                        rate_source=None,
                        conversion_method="not_applicable",
                        normalization_id=normalization_id,
                        status=CurrencyNormalizationStatus.NOT_APPLICABLE,
                        limitations=("Evidence ID and native currency are required.",),
                        source_timestamp=source_timestamp,
                        source_provider=source_provider,
                        source_reference=source_reference,
                        source_engine=source_engine,
                        source_integrity_hash=source_integrity_hash,
                        metadata={"field": field},
                    )
                )
                entries.append(
                    self._entry(
                        normalization_id=normalization_id,
                        evidence_id=evidence_id,
                        field=field,
                        source_amount=Decimal(0),
                        source_currency=native_currency,
                        normalized_amount=None,
                        normalized_currency=reporting_currency,
                        status=CurrencyNormalizationStatus.NOT_APPLICABLE,
                        limitations=("Evidence ID and native currency are required.",),
                        source_timestamp=source_timestamp,
                        source_provider=source_provider,
                        source_reference=source_reference,
                        source_engine=source_engine,
                        source_integrity_hash=source_integrity_hash,
                    )
                )
                continue

            if amount is None or raw_status == "invalid_amount":
                limitation = f"Invalid monetary value for field '{field}'."
                entries.append(
                    self._entry(
                        normalization_id=normalization_id,
                        evidence_id=evidence_id,
                        field=field,
                        source_amount=Decimal(0),
                        source_currency=native_currency,
                        normalized_amount=None,
                        normalized_currency=reporting_currency,
                        status=CurrencyNormalizationStatus.INVALID_AMOUNT,
                        limitations=(limitation,),
                        source_timestamp=source_timestamp,
                        source_provider=source_provider,
                        source_reference=source_reference,
                        source_engine=source_engine,
                        source_integrity_hash=source_integrity_hash,
                    )
                )
                normalized.append(
                    NormalizedEvidence(
                        evidence_id=evidence_id,
                        field=field,
                        native_amount=Decimal(0),
                        native_currency=native_currency,
                        normalized_amount=None,
                        normalized_currency=reporting_currency,
                        conversion_rate=None,
                        rate_date=rate_date,
                        rate_timestamp=rate_timestamp,
                        rate_provider=None,
                        rate_source=None,
                        conversion_method="invalid",
                        normalization_id=normalization_id,
                        status=CurrencyNormalizationStatus.INVALID_AMOUNT,
                        limitations=(limitation,),
                        source_timestamp=source_timestamp,
                        source_provider=source_provider,
                        source_reference=source_reference,
                        source_engine=source_engine,
                        source_integrity_hash=source_integrity_hash,
                        metadata={"field": field},
                    )
                )
                continue

            try:
                amount_decimal = Decimal(str(amount))
            except (InvalidOperation, TypeError, ValueError):
                limitation = f"Invalid monetary value for field '{field}'."
                entries.append(
                    self._entry(
                        normalization_id=normalization_id,
                        evidence_id=evidence_id,
                        field=field,
                        source_amount=Decimal(0),
                        source_currency=native_currency,
                        normalized_amount=None,
                        normalized_currency=reporting_currency,
                        status=CurrencyNormalizationStatus.INVALID_AMOUNT,
                        limitations=(limitation,),
                        source_timestamp=source_timestamp,
                        source_provider=source_provider,
                        source_reference=source_reference,
                        source_engine=source_engine,
                        source_integrity_hash=source_integrity_hash,
                    )
                )
                normalized.append(
                    NormalizedEvidence(
                        evidence_id=evidence_id,
                        field=field,
                        native_amount=Decimal(0),
                        native_currency=native_currency,
                        normalized_amount=None,
                        normalized_currency=reporting_currency,
                        conversion_rate=None,
                        rate_date=rate_date,
                        rate_timestamp=rate_timestamp,
                        rate_provider=None,
                        rate_source=None,
                        conversion_method="invalid",
                        normalization_id=normalization_id,
                        status=CurrencyNormalizationStatus.INVALID_AMOUNT,
                        limitations=(limitation,),
                        source_timestamp=source_timestamp,
                        source_provider=source_provider,
                        source_reference=source_reference,
                        source_engine=source_engine,
                        source_integrity_hash=source_integrity_hash,
                        metadata={"field": field},
                    )
                )
                continue

            if native_currency == reporting_currency:
                rate = CurrencyRate(
                    from_currency=native_currency,
                    to_currency=reporting_currency,
                    rate=Decimal(1),
                    rate_date=rate_date,
                    rate_timestamp=rate_timestamp,
                    provider="TTL",
                    source="identity",
                    rate_id="identity",
                )
                status = CurrencyNormalizationStatus.ALREADY_CANONICAL
                conversion_method = "identity"
                provider = "TTL"
                source = "identity"
                limitations: tuple[str, ...] = ()
                normalized_amount = amount_decimal
            else:
                try:
                    rate = self.cache.get(
                        from_currency=native_currency,
                        to_currency=reporting_currency,
                        mode=mode,
                        rate_date=rate_date,
                        rate_timestamp=rate_timestamp,
                    )
                    if rate is not None:
                        self.resolver.validate_rate(rate, mode=mode)
                    else:
                        rate = self.resolver.resolve(
                            from_currency=native_currency,
                            to_currency=reporting_currency,
                            mode=mode,
                            rate_date=rate_date,
                            rate_timestamp=rate_timestamp,
                        )
                        self.cache.set(
                            rate,
                            mode=mode,
                            rate_date=rate_date,
                            rate_timestamp=rate_timestamp,
                        )

                    normalized_amount = amount_decimal * rate.rate
                    status = CurrencyNormalizationStatus.NORMALIZED
                    conversion_method = "provider_rate"
                    provider = rate.provider
                    source = rate.source
                    limitations = ()
                except CurrencyRateResolutionError as exc:
                    status = _EXCEPTION_STATUS.get(type(exc), CurrencyNormalizationStatus.RATE_UNAVAILABLE)
                    rate = None
                    normalized_amount = None
                    conversion_method = "unavailable"
                    provider = None
                    source = None
                    limitations = (str(exc),)

            metadata = dict(
                build_conversion_metadata(
                    normalization_id=normalization_id,
                    rate=rate,
                    native_currency=native_currency,
                    normalized_currency=reporting_currency,
                    mode=mode.value,
                    field=field,
                    source_timestamp=source_timestamp,
                    source_provider=source_provider,
                    source_reference=source_reference,
                    source_engine=source_engine,
                    source_integrity_hash=source_integrity_hash,
                )
            )
            metadata.update(dict(observation.get("metadata") or {}))

            entries.append(
                self._entry(
                    normalization_id=normalization_id,
                    evidence_id=evidence_id,
                    field=field,
                    source_amount=amount_decimal,
                    source_currency=native_currency,
                    normalized_amount=normalized_amount,
                    normalized_currency=reporting_currency,
                    status=status,
                    rate=rate.rate if rate else None,
                    rate_date=rate.rate_date if rate else rate_date,
                    rate_timestamp=rate.rate_timestamp if rate else rate_timestamp,
                    rate_provider=provider,
                    rate_source=source,
                    limitations=limitations,
                    source_timestamp=source_timestamp,
                    source_provider=source_provider,
                    source_reference=source_reference,
                    source_engine=source_engine,
                    source_integrity_hash=source_integrity_hash,
                )
            )
            normalized.append(
                NormalizedEvidence(
                    evidence_id=evidence_id,
                    field=field,
                    native_amount=amount_decimal,
                    native_currency=native_currency,
                    normalized_amount=normalized_amount,
                    normalized_currency=reporting_currency,
                    conversion_rate=rate.rate if rate else None,
                    rate_date=rate.rate_date if rate else rate_date,
                    rate_timestamp=rate.rate_timestamp if rate else rate_timestamp,
                    rate_provider=provider,
                    rate_source=source,
                    conversion_method=conversion_method,
                    normalization_id=normalization_id,
                    status=status,
                    limitations=limitations,
                    source_timestamp=source_timestamp,
                    source_provider=source_provider,
                    source_reference=source_reference,
                    source_engine=source_engine,
                    source_integrity_hash=source_integrity_hash,
                    metadata=metadata,
                )
            )

        context = build_normalization_context(
            workspace_id=workspace_id,
            claim_id=claim_id,
            reporting_currency=reporting_currency,
            mode=mode,
            entries=entries,
            normalization_id=normalization_id,
            scope=scope,
            rate_policy=rate_policy,
        )
        return context, normalized

    @staticmethod
    def _entry(
        *,
        normalization_id: str,
        evidence_id: str,
        field: str,
        source_amount: Decimal,
        source_currency: str,
        normalized_amount: Decimal | None,
        normalized_currency: str,
        status: CurrencyNormalizationStatus,
        rate: Decimal | None = None,
        rate_date: date | None = None,
        rate_timestamp: datetime | None = None,
        rate_provider: str | None = None,
        rate_source: str | None = None,
        limitations: tuple[str, ...] = (),
        source_timestamp: datetime | None = None,
        source_provider: str | None = None,
        source_reference: str | None = None,
        source_engine: str | None = None,
        source_integrity_hash: str | None = None,
    ) -> NormalizationEntry:
        return NormalizationEntry(
            evidence_id=evidence_id,
            field=field,
            source_amount=source_amount,
            source_currency=source_currency,
            normalized_amount=normalized_amount,
            normalized_currency=normalized_currency,
            status=status,
            rate=rate,
            rate_date=rate_date,
            rate_timestamp=rate_timestamp,
            rate_provider=rate_provider,
            rate_source=rate_source,
            normalization_id=normalization_id,
            limitations=limitations,
            source_timestamp=source_timestamp,
            source_provider=source_provider,
            source_reference=source_reference,
            source_engine=source_engine,
            source_integrity_hash=source_integrity_hash,
        )

    @staticmethod
    def _coerce_date(value: Any) -> date | None:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            try:
                return date.fromisoformat(value[:10])
            except ValueError:
                return None
        return None

    @staticmethod
    def _coerce_datetime(value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None
        return None

    @staticmethod
    def _text(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None
