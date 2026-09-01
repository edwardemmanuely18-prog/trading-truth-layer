from __future__ import annotations

"""
Institutional Evidence Canonicalizer

Transforms standardized broker evidence into the canonical evidence model
used throughout the Trading Truth Layer (TTL).

Responsibilities
----------------
- Produce broker-neutral canonical evidence
- Preserve provider identity
- Preserve synchronization identity
- Preserve execution information
- Preserve financial information
- Preserve evidence-event timing information
- Produce immutable canonical objects

The canonicalizer does NOT:
- Verify evidence
- Publish evidence
- Deduplicate evidence
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    EvidenceType,
    RawEvidence,
)

from app.services.universal_evidence_adapter.synchronization.provenance_builder import (
    ProvenanceRecord,
)


# ============================================================================
# Canonical Identity
# ============================================================================

@dataclass(slots=True)
class CanonicalIdentity:
    canonical_evidence_id: str
    evidence_hash: str
    evidence_version: int = 1


# ============================================================================
# Provider Information
# ============================================================================

@dataclass(slots=True)
class ProviderInformation:
    provider_name: str
    provider_platform: str
    broker_server: str | None = None
    broker_account_id: str | None = None
    broker_account_name: str | None = None
    account_state: str | None = None
    account_currency: str | None = None


# ============================================================================
# Instrument Information
# ============================================================================

@dataclass(slots=True)
class InstrumentInformation:
    symbol: str | None = None
    asset_class: str | None = None
    market: str | None = None
    exchange: str | None = None


# ============================================================================
# Execution Information
# ============================================================================

@dataclass(slots=True)
class ExecutionInformation:
    ticket_id: str | None = None
    order_id: str | None = None
    deal_id: str | None = None
    position_id: str | None = None
    execution_id: str | None = None

    # Explicit lifecycle relationships for completed TRADE evidence.
    # These are additive to the legacy single relationship identifiers above.
    entry_order_id: str | None = None
    exit_order_id: str | None = None
    entry_execution_id: str | None = None
    exit_execution_id: str | None = None
    entry_deal_id: str | None = None
    exit_deal_id: str | None = None

    side: str | None = None
    volume: float | None = None
    entry_price: float | None = None
    exit_price: float | None = None
    executed_at: datetime | None = None


# ============================================================================
# Evidence Timing
# ============================================================================

@dataclass(slots=True)
class TimingInformation:
    """
    Canonical evidence-event timing.

    These are semantic event timestamps and are distinct from
    ``synchronized_at`` which represents synchronization time.

    ``executed_at`` is intentionally retained here in addition to
    ``ExecutionInformation.executed_at`` for backward compatibility.
    """

    created_at: datetime | None = None
    opened_at: datetime | None = None
    executed_at: datetime | None = None
    modified_at: datetime | None = None
    closed_at: datetime | None = None
    observed_at: datetime | None = None


# ============================================================================
# Financial Information
# ============================================================================

@dataclass(slots=True)
class FinancialInformation:
    profit: float | None = None
    commission: float | None = None
    swap: float | None = None
    fees: float | None = None
    balance: float | None = None
    equity: float | None = None
    unrealized_pnl: float | None = None
    realized_pnl: float | None = None
    used_margin: float | None = None
    free_margin: float | None = None
    buying_power: float | None = None
    collateral: float | None = None
    margin_level: float | None = None


# ============================================================================
# Canonical Evidence
# ============================================================================

@dataclass(slots=True)
class CanonicalEvidence:
    identity: CanonicalIdentity
    provider: ProviderInformation
    evidence_type: EvidenceType

    instrument: InstrumentInformation = field(
        default_factory=InstrumentInformation
    )

    execution: ExecutionInformation = field(
        default_factory=ExecutionInformation
    )

    timing: TimingInformation = field(
        default_factory=TimingInformation
    )

    financial: FinancialInformation = field(
        default_factory=FinancialInformation
    )

    provenance: ProvenanceRecord | None = None

    metadata: dict[str, Any] = field(
        default_factory=dict
    )

    synchronized_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


# ============================================================================
# Evidence Canonicalizer
# ============================================================================

class EvidenceCanonicalizer:
    """
    Produces canonical evidence objects.
    """

    @staticmethod
    def _timing_from_raw(evidence: RawEvidence) -> TimingInformation:
        """
        Preserve every semantic event timestamp already present on RawEvidence.

        ``synchronized_at`` is deliberately excluded from this structure
        because it is synchronization metadata, not evidence-event time.
        """
        timing = evidence.timing

        return TimingInformation(
            created_at=timing.created_at,
            opened_at=timing.opened_at,
            executed_at=timing.executed_at,
            modified_at=timing.modified_at,
            closed_at=timing.closed_at,
            observed_at=timing.observed_at,
        )

    @staticmethod
    def _first_non_empty(*values: Any) -> Any:
        """Return the first value that is not None/blank."""
        for value in values:
            if value is None:
                continue
            if isinstance(value, str) and not value.strip():
                continue
            return value
        return None

    @staticmethod
    def _nested_value(root: Any, *path: str) -> Any:
        """Safely read a nested mapping/object path."""
        current = root
        for key in path:
            if current is None:
                return None
            if isinstance(current, dict):
                current = current.get(key)
            else:
                current = getattr(current, key, None)
        return current

    @classmethod
    def _account_currency_from_raw(cls, evidence: RawEvidence) -> str | None:
        """Resolve the broker account currency without inventing a value."""
        custom = evidence.custom_fields or {}
        metadata = evidence.metadata
        payload = evidence.raw_payload or {}

        return cls._first_non_empty(
            getattr(getattr(metadata, "account", None), "account_currency", None),
            custom.get("account_currency"),
            custom.get("currency"),
            cls._nested_value(custom, "account", "currency"),
            cls._nested_value(custom, "account_fields", "currency"),
            cls._nested_value(payload, "account", "currency"),
            cls._nested_value(payload, "account_summary", "currency"),
        )

    @classmethod
    def _provider_reference(
        cls,
        evidence: RawEvidence,
        *,
        metadata: dict[str, Any],
    ) -> tuple[str | None, str | None]:
        """
        Select the strongest provider/native reference already supplied by the
        provider. No identifier is synthesized from unrelated values.
        """
        identifiers = evidence.provider_ids
        evidence_type = (
            evidence.evidence_type.value
            if hasattr(evidence.evidence_type, "value")
            else str(evidence.evidence_type)
        ).upper()

        candidates: dict[str, tuple[tuple[str, Any], ...]] = {
            "GATEWAY": (
                ("gateway_id", metadata.get("gateway_id")),
                ("external_id", identifiers.external_id),
            ),
            "SESSION": (
                ("session_id", metadata.get("session_id")),
                ("external_id", identifiers.external_id),
            ),
            "AUTHENTICATION": (
                ("authentication_id", metadata.get("authentication_id")),
                ("external_id", identifiers.external_id),
            ),
            "ENDPOINT": (
                ("endpoint_id", metadata.get("endpoint_id")),
                ("external_id", identifiers.external_id),
            ),
            "CONNECTION": (
                ("provider_connection_id", metadata.get("provider_connection_id")),
                ("connection_id", metadata.get("connection_id")),
                ("external_id", identifiers.external_id),
            ),
            "ACCOUNT": (
                ("account_id", identifiers.external_id),
                ("gateway_account_id", metadata.get("gateway_account_id")),
                ("account_id", metadata.get("account_id")),
            ),
            "INSTRUMENT": (
                ("instrument_id", metadata.get("instrument_id")),
                ("security_id", metadata.get("security_id")),
                ("external_id", identifiers.external_id),
            ),
            "ORDER": (
                ("order_id", identifiers.order_id),
                ("ticket_id", identifiers.ticket_id),
                ("broker_order_id", metadata.get("broker_order_id")),
                ("external_id", identifiers.external_id),
            ),
            "EXECUTION": (
                ("execution_id", identifiers.execution_id),
                ("order_id", identifiers.order_id),
                ("deal_id", identifiers.deal_id),
                ("external_id", identifiers.external_id),
            ),
            "DEAL": (
                ("deal_id", identifiers.deal_id),
                ("execution_id", identifiers.execution_id),
                ("order_id", identifiers.order_id),
                ("external_id", identifiers.external_id),
            ),
            "POSITION": (
                ("position_id", identifiers.position_id),
                ("trade_id", identifiers.trade_id),
                ("external_id", identifiers.external_id),
            ),
            "TRADE": (
                ("trade_id", identifiers.trade_id),
                ("order_id", identifiers.order_id),
                ("execution_id", identifiers.execution_id),
                ("deal_id", identifiers.deal_id),
                ("external_id", identifiers.external_id),
            ),
        }

        selected = candidates.get(
            evidence_type,
            (
                ("external_id", identifiers.external_id),
            ),
        )

        for reference_type, value in selected:
            if value is not None and not (
                isinstance(value, str) and not value.strip()
            ):
                return str(value), reference_type

        return None, None

    def canonicalize(
        self,
        *,
        identity: CanonicalIdentity,
        provider: ProviderInformation,
        evidence_type: EvidenceType,
        instrument: InstrumentInformation | None = None,
        execution: ExecutionInformation | None = None,
        timing: TimingInformation | None = None,
        financial: FinancialInformation | None = None,
        provenance: ProvenanceRecord | None = None,
        metadata: dict[str, Any] | None = None,
        synchronized_at: datetime | None = None,
    ) -> CanonicalEvidence:
        return CanonicalEvidence(
            identity=identity,
            provider=provider,
            evidence_type=evidence_type,
            instrument=instrument or InstrumentInformation(),
            execution=execution or ExecutionInformation(),
            timing=timing or TimingInformation(),
            financial=financial or FinancialInformation(),
            provenance=provenance,
            metadata=metadata or {},
            synchronized_at=(
                synchronized_at
                or datetime.now(timezone.utc)
            ),
        )

    def canonicalize_raw(
        self,
        evidence: RawEvidence,
        *,
        canonical_evidence_id: str,
        provenance: ProvenanceRecord,
    ) -> CanonicalEvidence:
        """
        Transform RawEvidence into CanonicalEvidence while preserving the
        complete semantic EvidenceTiming contract.
        """

        canonical_timing = self._timing_from_raw(evidence)

        # Preserve semantic event timestamps in the canonical metadata surface
        # as well as the typed ``timing`` structure. The V2 registry read
        # service explicitly exposes these metadata/provenance timing keys to
        # the claim eligibility resolver. Never use synchronized_at as an
        # evidence-event timestamp.
        metadata = dict(evidence.custom_fields or {})

        # Preserve transport-level environment/provider reference explicitly.
        environment = self._first_non_empty(
            metadata.get("environment"),
            metadata.get("account_environment"),
            getattr(
                getattr(evidence.metadata, "account", None),
                "environment",
                None,
            ),
        )
        if environment is not None:
            metadata.setdefault(
                "environment",
                str(environment).strip().lower(),
            )

        provider_reference = self._first_non_empty(
            metadata.get("provider_reference"),
            metadata.get("native_identifier"),
        )
        if provider_reference is not None:
            metadata.setdefault(
                "provider_reference",
                str(provider_reference),
            )

        # Preserve normalized provider metadata as explicit canonical fields.
        raw_provider = getattr(evidence.metadata, "provider", None)
        raw_account = getattr(evidence.metadata, "account", None)

        if metadata.get("provider_platform") is None:
            provider_platform = self._first_non_empty(
                getattr(raw_provider, "provider_platform", None),
                metadata.get("gateway_type"),
                metadata.get("platform"),
            )
            if provider_platform is not None:
                metadata["provider_platform"] = provider_platform

        if metadata.get("broker_server") is None:
            broker_server = self._first_non_empty(
                getattr(raw_provider, "broker_server", None),
                metadata.get("broker_server"),
            )
            if broker_server is not None:
                metadata["broker_server"] = broker_server

        account_currency = self._account_currency_from_raw(evidence)
        if account_currency is not None:
            metadata.setdefault("account_currency", account_currency)
            metadata.setdefault("currency", account_currency)

        # ``active`` / ``account_state`` is lifecycle state, not environment.
        # Never allow it to become an environment value such as "active".
        environment = self._first_non_empty(
            metadata.get("environment"),
            getattr(raw_account, "environment", None),
            getattr(raw_account, "broker_account_type", None),
            metadata.get("account_environment"),
        )
        if environment is not None:
            metadata.setdefault("environment", str(environment))

        # Preserve provider/native relationship identifiers that are not part
        # of the compact typed canonical execution contract.
        provider_identity_metadata = {
            "ticket_id": evidence.provider_ids.ticket_id,
            "order_id": evidence.provider_ids.order_id,
            "deal_id": evidence.provider_ids.deal_id,
            "position_id": evidence.provider_ids.position_id,
            "execution_id": evidence.provider_ids.execution_id,
            "trade_id": evidence.provider_ids.trade_id,
        }

        for key, value in provider_identity_metadata.items():
            if value is not None and metadata.get(key) is None:
                metadata[key] = value

        existing_provider_reference = self._first_non_empty(
            metadata.get("provider_reference"),
            metadata.get("native_identifier"),
        )

        provider_reference, provider_reference_type = self._provider_reference(
            evidence,
            metadata=metadata,
        )

        if provider_reference is None and existing_provider_reference is not None:
            provider_reference = str(existing_provider_reference)
            provider_reference_type = (
                metadata.get("provider_reference_type")
                or "provider_reference"
            )
        if provider_reference is not None:
            metadata.setdefault(
                "provider_reference",
                provider_reference,
            )
            metadata.setdefault(
                "provider_reference_type",
                provider_reference_type,
            )
            metadata.setdefault(
                "native_identifier",
                provider_reference,
            )

        # Preserve the explicit entry/exit relationship contract introduced by
        # the desktop trading engine. Do not infer values: only carry through
        # provider-supplied/derived values already present on RawEvidence.
        lifecycle_relationships = metadata.get("lifecycle_relationships")
        if not isinstance(lifecycle_relationships, dict):
            lifecycle_relationships = {}

        lifecycle_field_names = (
            "entry_order_id",
            "exit_order_id",
            "entry_execution_id",
            "exit_execution_id",
            "entry_deal_id",
            "exit_deal_id",
        )

        for field_name in lifecycle_field_names:
            value = metadata.get(field_name)
            if value is not None:
                lifecycle_relationships[field_name] = value

        if lifecycle_relationships:
            metadata["lifecycle_relationships"] = lifecycle_relationships

        timing_metadata = {
            "created_at": canonical_timing.created_at,
            "opened_at": canonical_timing.opened_at,
            "executed_at": canonical_timing.executed_at,
            "modified_at": canonical_timing.modified_at,
            "closed_at": canonical_timing.closed_at,
            "observed_at": canonical_timing.observed_at,
        }

        for key, value in timing_metadata.items():
            if value is not None and metadata.get(key) is None:
                metadata[key] = value

        # For a TRADE, preserve its full lifecycle payload alongside the typed
        # compact canonical structures. This prevents fields such as duration,
        # trade status, gross/net P&L, slippage and strategy data from being
        # silently discarded by canonicalization.
        if evidence.evidence_type == EvidenceType.TRADE:
            trade_surface_fields = (
                "trade_status",
                "parent_trade_id",
                "realized_pnl",
                "unrealized_pnl",
                "gross_pnl",
                "net_pnl",
                "net_profit",
                "commission",
                "swap",
                "fees",
                "slippage",
                "strategy_id",
                "strategy_name",
                "broker_trade_id",
                "trade_reference",
                "contract_size",
                "point_size",
            )
            for field_name in trade_surface_fields:
                if field_name in metadata:
                    continue
                value = getattr(evidence.trading, field_name, None)
                if value is None:
                    value = evidence.custom_fields.get(field_name)
                if value is not None:
                    metadata[field_name] = value

        if evidence.evidence_type == EvidenceType.MARKET_DATA:
            market_surface_fields = (
                "market_data_id",
                "instrument_id",
                "security_id",
                "bid",
                "ask",
                "last",
                "open_price",
                "high_price",
                "low_price",
                "close_price",
                "volume",
                "market_timestamp",
                "market_data_type",
                "last_exchange",
            )
            for field_name in market_surface_fields:
                if metadata.get(field_name) is not None:
                    continue
                value = metadata.get(field_name)
                if value is None:
                    value = evidence.custom_fields.get(field_name)
                if value is not None:
                    metadata[field_name] = value

        if evidence.evidence_type == EvidenceType.QUOTE:
            quote_surface_fields = (
                "quote_id",
                "instrument_id",
                "security_id",
                "bid_price",
                "ask_price",
                "bid_size",
                "ask_size",
                "spread",
                "quote_timestamp",
                "executable",
            )
            for field_name in quote_surface_fields:
                if metadata.get(field_name) is not None:
                    continue
                value = metadata.get(field_name)
                if value is None:
                    value = evidence.custom_fields.get(field_name)
                if value is not None:
                    metadata[field_name] = value

        if evidence.evidence_type == EvidenceType.POSITION:
            position_surface_fields = (
                "position_id",
                "direction",
                "average_price",
                "open_price",
                "current_price",
                "market_value",
                "unrealized_pnl",
                "realized_pnl",
                "margin_used",
                "leverage",
            )
            for field_name in position_surface_fields:
                if metadata.get(field_name) is not None:
                    continue
                value = getattr(evidence.trading, field_name, None)
                if value is None:
                    value = evidence.custom_fields.get(field_name)
                if value is not None:
                    metadata[field_name] = value

        # Provide one canonical semantic timestamp without inventing one from
        # synchronization time. The precedence reflects the event semantics
        # used by claim-scoped evidence eligibility.
        semantic_timestamp = {
            # Gateway open-order data is a point-in-time snapshot when the
            # provider does not expose an order-creation event timestamp.
            EvidenceType.ORDER: (
                canonical_timing.created_at
                or canonical_timing.observed_at
            ),
            EvidenceType.EXECUTION: (
                canonical_timing.executed_at
                or canonical_timing.observed_at
            ),
            EvidenceType.DEAL: (
                canonical_timing.executed_at
                or canonical_timing.observed_at
            ),
            EvidenceType.TRADE: (
                canonical_timing.opened_at
                or canonical_timing.closed_at
                or canonical_timing.observed_at
            ),
            EvidenceType.POSITION: (
                canonical_timing.opened_at
                or canonical_timing.modified_at
                or canonical_timing.closed_at
                or canonical_timing.observed_at
            ),
            # Point-in-time financial/market snapshots must use the provider's
            # observation time, never synchronization time.
            EvidenceType.BALANCE: canonical_timing.observed_at,
            EvidenceType.EQUITY: canonical_timing.observed_at,
            EvidenceType.MARGIN: canonical_timing.observed_at,
            EvidenceType.BUYING_POWER: canonical_timing.observed_at,
            EvidenceType.PRICE: canonical_timing.observed_at,
            EvidenceType.QUOTE: canonical_timing.observed_at,
            EvidenceType.MARKET_DATA: canonical_timing.observed_at,
        }.get(evidence.evidence_type)

        if semantic_timestamp is None:
            semantic_timestamp = (
                canonical_timing.observed_at
                or canonical_timing.executed_at
                or canonical_timing.opened_at
                or canonical_timing.created_at
                or canonical_timing.closed_at
            )

        if semantic_timestamp is not None and metadata.get("timestamp") is None:
            metadata["timestamp"] = semantic_timestamp

        return self.canonicalize(
            identity=CanonicalIdentity(
                canonical_evidence_id=canonical_evidence_id,
                evidence_hash=evidence.evidence_hash or "",
            ),
            provider=ProviderInformation(
                provider_name=evidence.provider_name,
                provider_platform=(
                    str(
                        self._first_non_empty(
                            evidence.provider_platform,
                            metadata.get("provider_platform"),
                            metadata.get("gateway_type"),
                            metadata.get("platform"),
                        )
                    )
                    if self._first_non_empty(
                        evidence.provider_platform,
                        metadata.get("provider_platform"),
                        metadata.get("gateway_type"),
                        metadata.get("platform"),
                    ) is not None
                    else "unknown"
                ),
                broker_server=self._first_non_empty(
                    getattr(
                        evidence.metadata.provider,
                        "broker_server",
                        None,
                    ),
                    metadata.get("broker_server"),
                ),
                broker_account_id=evidence.broker_account_id,
                broker_account_name=getattr(
                    evidence.metadata.account,
                    "broker_account_name",
                    None,
                ),
                account_state=evidence.account_state,
                account_currency=account_currency,
            ),
            evidence_type=evidence.evidence_type,
            instrument=InstrumentInformation(
                symbol=evidence.instrument.symbol,
                asset_class=evidence.instrument.asset_class,
                exchange=evidence.instrument.exchange,
                market=evidence.instrument.market,
            ),
            execution=ExecutionInformation(
                ticket_id=evidence.provider_ids.ticket_id,
                order_id=evidence.provider_ids.order_id,
                deal_id=evidence.provider_ids.deal_id,
                position_id=evidence.provider_ids.position_id,
                execution_id=evidence.provider_ids.execution_id,

                entry_order_id=metadata.get("entry_order_id"),
                exit_order_id=metadata.get("exit_order_id"),
                entry_execution_id=metadata.get("entry_execution_id"),
                exit_execution_id=metadata.get("exit_execution_id"),
                entry_deal_id=metadata.get("entry_deal_id"),
                exit_deal_id=metadata.get("exit_deal_id"),

                side=evidence.trading.side,
                volume=evidence.trading.volume,
                entry_price=evidence.trading.entry_price,
                exit_price=evidence.trading.exit_price,
                executed_at=evidence.timing.executed_at,
            ),
            timing=canonical_timing,
            financial=FinancialInformation(
                profit=evidence.trading.profit,
                commission=evidence.trading.commission,
                swap=evidence.trading.swap,
                fees=evidence.trading.fees,
                balance=evidence.trading.balance,
                equity=evidence.trading.equity,
                unrealized_pnl=self._first_non_empty(
                    self._nested_value(
                        evidence.trading,
                        "unrealized_pnl",
                    ),
                    evidence.custom_fields.get(
                        "unrealized_pnl"
                    ),
                ),
                realized_pnl=self._first_non_empty(
                    self._nested_value(
                        evidence.trading,
                        "realized_pnl",
                    ),
                    evidence.custom_fields.get(
                        "realized_pnl"
                    ),
                ),
                used_margin=self._first_non_empty(
                    self._nested_value(
                        evidence.trading,
                        "margin",
                    ),
                    evidence.custom_fields.get(
                        "margin_used"
                    ),
                ),
                free_margin=self._first_non_empty(
                    self._nested_value(
                        evidence.trading,
                        "free_margin",
                    ),
                    evidence.custom_fields.get(
                        "free_margin"
                    ),
                ),
                buying_power=evidence.trading.buying_power,
                collateral=evidence.trading.collateral,
                margin_level=evidence.trading.margin_level,
            ),
            provenance=provenance,
            metadata=metadata,
            synchronized_at=evidence.timing.synchronized_at,
        )

    def validate(
        self,
        evidence: CanonicalEvidence,
    ) -> list[str]:
        """
        Validate canonical identity, provider identity, relationship
        identifiers, and semantic event timing before publication.

        Synchronization time is never accepted as a substitute for event time.
        """
        issues: list[str] = []

        if not evidence.identity.canonical_evidence_id:
            issues.append("Canonical evidence ID is required.")

        if not evidence.identity.evidence_hash:
            issues.append("Evidence hash is required.")

        if not evidence.provider.provider_name:
            issues.append("Provider name is required.")

        if not evidence.provider.provider_platform:
            issues.append("Provider platform is required.")

        metadata = evidence.metadata or {}

        # Resolve the canonical provider/native reference from metadata.
        # This value is required by the infrastructure-reference validation
        # below and must never be an undefined local.
        provider_reference = self._first_non_empty(
            metadata.get("provider_reference"),
            metadata.get("native_identifier"),
        )

        execution = evidence.execution
        evidence_type = (
            evidence.evidence_type.value
            if hasattr(evidence.evidence_type, "value")
            else str(evidence.evidence_type)
        ).upper()

        identifiers = {
            "ticket_id": execution.ticket_id or metadata.get("ticket_id"),
            "order_id": execution.order_id or metadata.get("order_id"),
            "deal_id": execution.deal_id or metadata.get("deal_id"),
            "position_id": (
                execution.position_id
                or metadata.get("position_id")
                or metadata.get("broker_position_id")
            ),
            "execution_id": (
                execution.execution_id
                or metadata.get("execution_id")
            ),
            "trade_id": (
                metadata.get("trade_id")
                or metadata.get("broker_trade_id")
            ),
            "broker_ticket": metadata.get("broker_ticket"),
            "trade_reference": metadata.get("trade_reference"),
        }

        timing = evidence.timing

        semantic_timestamp = {
            "ORDER": timing.created_at or timing.observed_at,
            "EXECUTION": timing.executed_at or timing.observed_at,
            "DEAL": timing.executed_at or timing.observed_at,
            "TRADE": (
                timing.opened_at
                or timing.closed_at
                or timing.observed_at
            ),
            "POSITION": (
                timing.opened_at
                or timing.modified_at
                or timing.closed_at
                or timing.observed_at
            ),
        }.get(evidence_type)

        if evidence_type in {
            "ORDER",
            "EXECUTION",
            "DEAL",
            "TRADE",
            "POSITION",
        } and semantic_timestamp is None:
            issues.append(
                f"{evidence_type} semantic event timestamp is required."
            )

        identifier_ok = {
            "ORDER": identifiers["order_id"] or identifiers["ticket_id"],
            "EXECUTION": (
                identifiers["execution_id"]
                or identifiers["order_id"]
                or identifiers["deal_id"]
            ),
            "DEAL": (
                identifiers["deal_id"]
                or identifiers["execution_id"]
                or identifiers["order_id"]
            ),
            "TRADE": (
                identifiers["trade_id"]
                or identifiers["order_id"]
                or identifiers["execution_id"]
                or identifiers["deal_id"]
                or identifiers["broker_ticket"]
                or identifiers["trade_reference"]
            ),
            "POSITION": (
                identifiers["position_id"]
                or identifiers["trade_id"]
            ),
        }.get(evidence_type, True)

        if not identifier_ok:
            issues.append(
                f"{evidence_type} provider/native identifier is required."
            )

        if evidence_type in {
            "GATEWAY",
            "SESSION",
            "AUTHENTICATION",
            "ENDPOINT",
            "CONNECTION",
            "ACCOUNT",
            "INSTRUMENT",
            "ORDER",
            "EXECUTION",
            "DEAL",
            "POSITION",
            "TRADE",
        } and evidence_type != "AUTHENTICATION":
            if evidence_type in {
                "GATEWAY",
                "SESSION",
                "ENDPOINT",
                "CONNECTION",
                "ACCOUNT",
                "INSTRUMENT",
            } and not provider_reference:
                # Infrastructure identifiers may exist on their typed fields;
                # avoid fabricating a value, but require one when metadata has
                # otherwise established the canonical reference contract.
                typed_ref = {
                    "GATEWAY": metadata.get("gateway_id"),
                    "SESSION": metadata.get("session_id"),
                    "ENDPOINT": metadata.get("endpoint_id"),
                    "CONNECTION": (
                        metadata.get("provider_connection_id")
                        or metadata.get("connection_id")
                    ),
                    "ACCOUNT": (
                        metadata.get("gateway_account_id")
                        or metadata.get("account_id")
                    ),
                    "INSTRUMENT": (
                        metadata.get("instrument_id")
                        or metadata.get("security_id")
                    ),
                }.get(evidence_type)
                if not typed_ref:
                    issues.append(
                        f"{evidence_type} provider/native reference is required."
                    )

        if evidence_type == "TRADE":
            lifecycle = metadata.get("lifecycle_relationships") or {}
            if lifecycle and not any(
                lifecycle.get(name)
                for name in (
                    "entry_order_id",
                    "exit_order_id",
                    "entry_execution_id",
                    "exit_execution_id",
                    "entry_deal_id",
                    "exit_deal_id",
                )
            ):
                issues.append(
                    "TRADE lifecycle_relationships is present but contains no "
                    "recognized relationship identifiers."
                )

        return issues

    # ----------------------------------------------------------------------

    def process(
        self,
        *,
        evidence: RawEvidence,
        canonical_evidence_id: str,
        provenance: ProvenanceRecord,
    ) -> CanonicalEvidence:
        """
        Pipeline entry point.

        Produce canonical evidence.
        """
        return self.canonicalize_raw(
            evidence=evidence,
            canonical_evidence_id=canonical_evidence_id,
            provenance=provenance,
        )


__all__ = [
    "CanonicalIdentity",
    "ProviderInformation",
    "InstrumentInformation",
    "ExecutionInformation",
    "TimingInformation",
    "FinancialInformation",
    "CanonicalEvidence",
    "EvidenceCanonicalizer",
]
