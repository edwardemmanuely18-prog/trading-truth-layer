from __future__ import annotations

"""
Institutional Raw Evidence

RawEvidence is the broker-neutral transport object exchanged between the
Desktop Trading Engine and the Universal Evidence Adapter (UEA).

Every supported broker MUST emit RawEvidence before entering the UEA.

Responsibilities
----------------

• Represent one standardized broker evidence object
• Preserve original provider identifiers
• Preserve trading information
• Preserve financial information
• Preserve raw provider payload
• Carry synchronization metadata

RawEvidence is NOT canonical evidence.

CanonicalEvidence is produced later by the EvidenceCanonicalizer.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from .raw_metadata import RawMetadata


# ============================================================================
# Evidence Types
# ============================================================================

class EvidenceType(str, Enum):

    # Universal trading evidence
    TRADE = "TRADE"
    ORDER = "ORDER"
    POSITION = "POSITION"
    EXECUTION = "EXECUTION"
    DEAL = "DEAL"

    # Universal identity / account / financial evidence
    # USER is a first-class transport type and represents an explicitly
    # acquired authenticated operator. It must never be synthesized from
    # ACCOUNT or AUTHENTICATION evidence.
    USER = "USER"
    ACCOUNT = "ACCOUNT"
    BALANCE = "BALANCE"
    EQUITY = "EQUITY"
    MARGIN = "MARGIN"
    DEPOSIT = "DEPOSIT"
    WITHDRAWAL = "WITHDRAWAL"
    BUYING_POWER = "BUYING_POWER"
    COLLATERAL = "COLLATERAL"

    # Universal market evidence
    SYMBOL = "SYMBOL"
    INSTRUMENT = "INSTRUMENT"
    PRICE = "PRICE"
    QUOTE = "QUOTE"
    MARKET_DATA = "MARKET_DATA"

    # Universal history / operational evidence
    HISTORY = "HISTORY"
    ACTIVITY = "ACTIVITY"

    # Financial / transactional reporting evidence
    CASH_FUNDING_TRANSACTION = "CASH_FUNDING_TRANSACTION"
    FEE_COMMISSION = "FEE_COMMISSION"
    DIVIDEND_INCOME = "DIVIDEND_INCOME"
    CORPORATE_ACTION = "CORPORATE_ACTION"
    ADJUSTMENT = "ADJUSTMENT"
    PROVIDER_SOURCE_RECORD = "PROVIDER_SOURCE_RECORD"
    # Institutional source records and source-produced metrics are explicit UEA
    # classes. Native record_type / metric_key remains separate metadata.
    INSTITUTIONAL_SOURCE_RECORD = "INSTITUTIONAL_SOURCE_RECORD"
    SOURCE_METRIC = "SOURCE_METRIC"

    # Gateway infrastructure evidence
    GATEWAY = "GATEWAY"
    SESSION = "SESSION"
    AUTHENTICATION = "AUTHENTICATION"
    ENDPOINT = "ENDPOINT"
    CONNECTION = "CONNECTION"

    # IEAN semantic evidence. These are first-class UEA semantic types rather
    # than fabricated trading evidence or generic CUSTOM rows.
    REVIEW = "REVIEW"
    REFERENCE = "REFERENCE"
    COUNTERPARTY_RECORD = "COUNTERPARTY_RECORD"
    EXTERNAL_VALIDATION = "EXTERNAL_VALIDATION"

    # Extensible provider-specific fallback
    CUSTOM = "CUSTOM"


# ============================================================================
# Evidence Status
# ============================================================================

class EvidenceStatus(str, Enum):

    NEW = "NEW"
    UPDATED = "UPDATED"
    CLOSED = "CLOSED"
    CANCELLED = "CANCELLED"
    DELETED = "DELETED"
    UNKNOWN = "UNKNOWN"


# ============================================================================
# Original Provider Identifiers
# ============================================================================

@dataclass(slots=True)
class ProviderIdentifiers:
    """
    Original identifiers supplied by the broker.

    Every broker may populate only the identifiers that
    are applicable.
    """

    ticket_id: str | None = None
    order_id: str | None = None
    deal_id: str | None = None
    position_id: str | None = None
    execution_id: str | None = None
    trade_id: str | None = None
    external_id: str | None = None


# ============================================================================
# Instrument Information
# ============================================================================

@dataclass(slots=True)
class InstrumentInformation:

    symbol: str | None = None
    asset_class: str | None = None
    exchange: str | None = None
    market: str | None = None
    contract_size: float | None = None
    point_size: float | None = None


# ============================================================================
# Trading Information
# ============================================================================

@dataclass(slots=True)
class TradingInformation:
    """
    Broker-neutral trading/financial values carried with one RawEvidence
    object.

    The additional lifecycle and P&L fields are additive transport fields.
    They do not redefine the canonical evidence model; they preserve
    provider-derived values until the UEA/canonicalization boundary.
    """

    # Core trading values
    side: str | None = None
    volume: float | None = None
    entry_price: float | None = None
    exit_price: float | None = None

    # Order pricing
    limit_price: float | None = None
    stop_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None

    # Execution pricing
    average_fill_price: float | None = None
    average_entry_price: float | None = None
    average_exit_price: float | None = None

    # Lifecycle / state
    status: str | None = None
    position_status: str | None = None
    trade_status: str | None = None

    # Costs / P&L
    commission: float | None = None
    swap: float | None = None
    fees: float | None = None
    gross_pnl: float | None = None
    net_pnl: float | None = None
    realized_pnl: float | None = None
    unrealized_pnl: float | None = None
    profit: float | None = None

    # Account / financial snapshot values
    balance: float | None = None
    equity: float | None = None
    current_balance: float | None = None
    current_equity: float | None = None
    cash: float | None = None
    available_cash: float | None = None
    margin: float | None = None
    used_margin: float | None = None
    free_margin: float | None = None
    available_margin: float | None = None
    initial_margin: float | None = None
    intraday_margin: float | None = None
    maintenance_margin: float | None = None
    position_margin: float | None = None
    excess_initial_margin: float | None = None
    excess_maintenance_margin: float | None = None
    margin_level: float | None = None
    buying_power: float | None = None
    collateral: float | None = None
    available_equity: float | None = None
    currency: str | None = None
    current_price: float | None = None
    market_value: float | None = None
    exposure: float | None = None
    leverage: float | None = None


# ============================================================================
# Evidence Timing
# ============================================================================

@dataclass(slots=True)
class EvidenceTiming:

    created_at: datetime | None = None
    opened_at: datetime | None = None
    executed_at: datetime | None = None
    modified_at: datetime | None = None
    closed_at: datetime | None = None

    # Point-in-time observation timestamp for snapshots/state evidence.
    # This is distinct from semantic event timestamps and synchronization time.
    observed_at: datetime | None = None

    synchronized_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


# ============================================================================
# Raw Evidence
# ============================================================================

@dataclass(slots=True)
class RawEvidence:
    """
    Broker-neutral evidence transported from the Desktop
    Trading Engine to the Universal Evidence Adapter.
    """

    evidence_type: EvidenceType

    # Required dataclass field MUST precede all defaulted fields.
    # Keeping metadata here preserves the existing constructor contract while
    # preventing Python's "non-default argument follows default argument"
    # import-time failure.
    metadata: RawMetadata

    status: EvidenceStatus = EvidenceStatus.NEW

    provider_ids: ProviderIdentifiers = field(
        default_factory=ProviderIdentifiers
    )

    instrument: InstrumentInformation = field(
        default_factory=InstrumentInformation
    )

    trading: TradingInformation = field(
        default_factory=TradingInformation
    )

    timing: EvidenceTiming = field(
        default_factory=EvidenceTiming
    )

    raw_payload: dict[str, Any] = field(default_factory=dict)

    custom_fields: dict[str, Any] = field(default_factory=dict)

    tags: list[str] = field(default_factory=list)

    @property
    def observation_time(self) -> datetime | None:
        """Return the point-in-time observation timestamp for snapshot evidence."""
        return self.timing.observed_at

    def validate(self) -> list[str]:
        """
        Validate transport integrity.
        """

        issues: list[str] = []

        issues.extend(self.metadata.validate())

        if self.evidence_type is None:
            issues.append("Evidence type is required.")

        if not isinstance(self.raw_payload, dict):
            issues.append("Raw payload must be a dictionary.")

        return issues

    @property
    def provider_name(self) -> str:
        return self.metadata.provider.provider_name

    @property
    def provider_platform(self) -> str:
        return self.metadata.provider.provider_platform

    @property
    def broker_account_id(self) -> str | None:
        return self.metadata.account.broker_account_id

    @property
    def account_state(self) -> str:
        return self.metadata.account.account_state

    @property
    def evidence_hash(self) -> str | None:
        return self.metadata.transport.evidence_hash

    @property
    def synchronization_id(self) -> str:
        return self.metadata.synchronization.synchronization_id

    def to_dict(self) -> dict[str, Any]:
        """
        Export the transport object for diagnostics,
        persistence or auditing.
        """

        return {
            "evidence_type": self.evidence_type.value,
            "status": self.status.value,
            "provider_name": self.provider_name,
            "provider_platform": self.provider_platform,
            "broker_account_id": self.broker_account_id,
            "account_state": self.account_state,
            "evidence_hash": self.evidence_hash,
            "synchronization_id": self.synchronization_id,
            "provider_identifiers": asdict(self.provider_ids),
            "instrument": asdict(self.instrument),
            "trading": asdict(self.trading),
            "timing": {
                "created_at": self.timing.created_at,
                "opened_at": self.timing.opened_at,
                "executed_at": self.timing.executed_at,
                "modified_at": self.timing.modified_at,
                "closed_at": self.timing.closed_at,
                "observed_at": self.timing.observed_at,
                "synchronized_at": self.timing.synchronized_at,
            },
            "metadata": self.metadata.to_dict(),
            "tags": self.tags,
            "custom_fields": self.custom_fields,
            "raw_payload": self.raw_payload,
        }
