"""Canonical CNS V2 data contracts.

CNS V2 creates derived currency-normalization projections over canonical
Evidence Registry observations. It never replaces or mutates source evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Mapping


class CurrencyNormalizationMode(str, Enum):
    """Rate-time semantics used by a normalization pass."""

    HISTORICAL = "historical"
    LIVE = "live"


class CurrencyNormalizationStatus(str, Enum):
    """Per-observation normalization outcomes."""

    NORMALIZED = "normalized"
    ALREADY_CANONICAL = "already_canonical"
    RATE_UNAVAILABLE = "rate_unavailable"
    RATE_STALE = "rate_stale"
    RATE_CONFLICT = "rate_conflict"
    UNSUPPORTED_CURRENCY = "unsupported_currency"
    INVALID_AMOUNT = "invalid_amount"
    NOT_APPLICABLE = "not_applicable"


class CurrencyNormalizationContextStatus(str, Enum):
    """Aggregate status for a bounded normalization context."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    INCONCLUSIVE = "inconclusive"
    EMPTY = "empty"


@dataclass(frozen=True, slots=True)
class CurrencyRate:
    """A provider-sourced FX rate from ``from_currency`` into ``to_currency``."""

    from_currency: str
    to_currency: str
    rate: Decimal
    rate_date: date | None = None
    rate_timestamp: datetime | None = None
    provider: str = "UNKNOWN"
    source: str | None = None
    rate_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "from_currency", self.from_currency.upper().strip())
        object.__setattr__(self, "to_currency", self.to_currency.upper().strip())
        object.__setattr__(self, "rate", Decimal(str(self.rate)))
        if not self.from_currency or not self.to_currency:
            raise ValueError("Currency codes are required.")
        if self.rate <= 0:
            raise ValueError("Currency rate must be greater than zero.")


@dataclass(frozen=True, slots=True)
class NormalizedEvidence:
    """Derived monetary projection for one canonical evidence field."""

    evidence_id: str
    field: str
    native_amount: Decimal
    native_currency: str
    normalized_amount: Decimal | None
    normalized_currency: str
    conversion_rate: Decimal | None
    rate_date: date | None
    rate_timestamp: datetime | None
    rate_provider: str | None
    rate_source: str | None
    conversion_method: str
    normalization_id: str
    status: CurrencyNormalizationStatus
    limitations: tuple[str, ...] = ()
    source_timestamp: datetime | None = None
    source_provider: str | None = None
    source_reference: str | None = None
    source_engine: str | None = None
    source_integrity_hash: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def observation_key(self) -> str:
        return f"{self.evidence_id}:{self.field}"


@dataclass(frozen=True, slots=True)
class NormalizationEntry:
    """Traceable conversion entry inside a normalization context."""

    evidence_id: str
    field: str
    source_amount: Decimal
    source_currency: str
    normalized_amount: Decimal | None
    normalized_currency: str
    status: CurrencyNormalizationStatus
    rate: Decimal | None = None
    rate_date: date | None = None
    rate_timestamp: datetime | None = None
    rate_provider: str | None = None
    rate_source: str | None = None
    normalization_id: str | None = None
    limitations: tuple[str, ...] = ()
    source_timestamp: datetime | None = None
    source_provider: str | None = None
    source_reference: str | None = None
    source_engine: str | None = None
    source_integrity_hash: str | None = None

    @property
    def observation_key(self) -> str:
        return f"{self.evidence_id}:{self.field}"


@dataclass(frozen=True, slots=True)
class CurrencyNormalizationContext:
    """Canonical CNS context consumed by downstream analytical systems."""

    normalization_id: str
    workspace_id: int
    claim_id: int | None
    reporting_currency: str
    mode: CurrencyNormalizationMode
    created_at: datetime
    entries: tuple[NormalizationEntry, ...]
    scope: Mapping[str, Any] = field(default_factory=dict)
    rate_policy: Mapping[str, Any] = field(default_factory=dict)
    source_evidence_ids: tuple[str, ...] = ()
    status: CurrencyNormalizationContextStatus = CurrencyNormalizationContextStatus.EMPTY
    limitations: tuple[str, ...] = ()

    # V2 calculation-run lineage. These fields describe derived calculation
    # context and never mutate canonical/source evidence.
    calculation_run_id: str | None = None
    registry_snapshot_id: str | None = None
    provider_source_context_ids: tuple[str, ...] = ()
    engine_versions: Mapping[str, str] = field(default_factory=dict)
    projected_registry_context: Mapping[str, Any] = field(default_factory=dict)
    frozen_at: datetime | None = None

    @property
    def successful_entries(self) -> tuple[NormalizationEntry, ...]:
        return tuple(
            entry
            for entry in self.entries
            if entry.status
            in {
                CurrencyNormalizationStatus.NORMALIZED,
                CurrencyNormalizationStatus.ALREADY_CANONICAL,
            }
        )

    @property
    def failed_entries(self) -> tuple[NormalizationEntry, ...]:
        return tuple(
            entry
            for entry in self.entries
            if entry.status
            not in {
                CurrencyNormalizationStatus.NORMALIZED,
                CurrencyNormalizationStatus.ALREADY_CANONICAL,
            }
        )

    @property
    def is_complete(self) -> bool:
        return self.status == CurrencyNormalizationContextStatus.COMPLETE


# Canonical V2 terminology used by Claim Operations/TPS/DAS/TVS.
NormalizedCalculationContext = CurrencyNormalizationContext
