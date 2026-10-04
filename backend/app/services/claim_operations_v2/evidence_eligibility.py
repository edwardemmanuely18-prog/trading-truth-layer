from __future__ import annotations

"""TTL V2 claim-scoped evidence eligibility.

This module classifies already-materialized Evidence Registry objects against the
canonical claim evidence matrix. It supports claim-scoped Governance evidence
collections as well as acquisition evidence, including conditional activation of
source-originated Governance audit-event obligations. It never acquires,
registers, reconciles, or computes financial/trading/verification truth.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Sequence

from .evidence_taxonomy import (
    canonical_evidence_type,
    primary_semantic_evidence_type,
    semantic_types_for_evidence_type,
    storage_collection_key,
)

from .models import (
    CLAIM_EVIDENCE_MATRIX,
    ClaimScope,
    ClaimType,
    EvidenceOrigin,
    EvidenceRequirement,
    EvidenceRequirementLevel,
    EvidenceRole,
)

CANONICAL_EVIDENCE_CONTRACT_VERSION = "UCS-V2-EVIDENCE-4"



SEMANTIC_COLLECTION_ALIASES: dict[str, str] = {
    "terminal": "terminals", "terminals": "terminals",
    "user": "users", "users": "users",
    "broker": "brokers", "brokers": "brokers",
    "server": "servers", "servers": "servers",
    "gateway": "gateways", "gateways": "gateways",
    "session": "sessions", "sessions": "sessions",
    "authentication": "authentications", "authentications": "authentications",
    "endpoint": "endpoints", "endpoints": "endpoints",
    "connection": "connections", "connections": "connections",
    "instrument": "instruments", "instruments": "instruments",
    "trade": "trades", "trades": "trades",
    "order": "orders", "orders": "orders",
    "execution": "executions", "executions": "executions",
    "deal": "deals", "deals": "deals",
    "position": "positions", "positions": "positions",
    "symbol": "symbols", "symbols": "symbols",
    "price": "prices", "prices": "prices",
    "quote": "quotes", "quotes": "quotes",
    "market_data": "market_data", "marketdata": "market_data",
    "history": "history", "histories": "history",
    "activity": "activity", "activities": "activity",
    "trade_cost": "trade_cost", "trade_costs": "trade_cost",
    "balance_adjustment": "balance_adjustment", "balance_adjustments": "balance_adjustment",
    "provider_report": "provider_report", "provider_reports": "provider_report",
    # Governance registry-derived semantic collections.
    "policy_record": "policies", "policy_records": "policies",
    "approval_record": "approvals", "approval_records": "approvals",
    "decision_record": "decisions", "decision_records": "decisions",
    "workflow_record": "workflows", "workflow_records": "workflows",
    "review": "reviews", "reviews": "reviews",
    "reference": "references", "references": "references",
    "counterparty_record": "counterparty_records", "counterparty_records": "counterparty_records",
    "counterparty": "counterparty_records",
    "external_validation": "external_validations", "external_validations": "external_validations",
    "challenge": "challenges", "challenges": "challenges",
    "dispute": "disputes", "disputes": "disputes",
    "account": "accounts", "accounts": "accounts",
    "balance": "balances", "balances": "balances",
    "equity": "equities", "equities": "equities",
    "margin": "margins", "margins": "margins",
    "buying_power": "buying_power",
    "cash_balance": "cash_balances", "cash_balances": "cash_balances",
    "cash_transfer": "cash_transfers", "cash_transfers": "cash_transfers",
    "funding_event": "funding_events", "funding_events": "funding_events",
    # Financial directional activity is also represented directly in the
    # Registry as DEPOSIT / WITHDRAWAL. Keep those raw classes distinct from
    # the broader CASH_TRANSFER / FUNDING_EVENT semantic families so claim-
    # scoped Financial requirements can observe and report them explicitly.
    "deposit": "deposits", "deposits": "deposits",
    "withdrawal": "withdrawals", "withdrawals": "withdrawals",
    "settlement_instruction": "settlement_instructions", "settlement_instructions": "settlement_instructions",
    "settlement_confirmation": "settlement_confirmations", "settlement_confirmations": "settlement_confirmations",
    "custody_holding": "custody_holdings", "custody_holdings": "custody_holdings",
    "corporate_action": "corporate_actions", "corporate_actions": "corporate_actions",
    "bank_statement": "bank_statements", "bank_statements": "bank_statements",
    "letter_of_credit": "letters_of_credit", "letters_of_credit": "letters_of_credit",
    "bank_guarantee": "bank_guarantees", "bank_guarantees": "bank_guarantees",
    "collateral": "collateral", "payment": "payments", "payments": "payments",
}


EVIDENCE_FIELD_CONTRACTS: dict[str, tuple[tuple[str, tuple[str,...]],...]] = {
    'TRADE': (
        ('Identity', ('trade_id', 'broker_trade_id', 'trade_reference', 'parent_trade_id')),
        ('Lifecycle', ('trade_status', 'side', 'executed_at', 'opened_at', 'closed_at', 'duration')),
        ('Instrument', ('symbol', 'asset_class', 'exchange', 'market', 'contract_size', 'point_size')),
        ('Execution', ('entry_price', 'exit_price', 'average_entry_price', 'average_exit_price', 'volume', 'quote_quantity', 'entry_execution', 'exit_execution', 'order_id', 'position_id', 'deal_id')),
        ('Financial', ('realized_pnl', 'gross_pnl', 'net_pnl', 'commission', 'commission_asset', 'fees', 'role', 'swap', 'slippage')),
        ('Strategy', ('strategy_id', 'strategy_name')),
        ('Provenance', ('provider', 'platform', 'account_id', 'account_name', 'environment', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'ORDER': (
        ('Identity', ('order_id', 'client_order_id', 'parent_order_id')),
        ('Instruction', ('symbol', 'side', 'order_type', 'quantity', 'filled_quantity', 'remaining_quantity', 'average_fill_price', 'limit_price', 'stop_price', 'time_in_force')),
        ('Lifecycle', ('status', 'created_at', 'updated_at', 'closed_at')),
        ('Account & Strategy', ('account_id', 'account_name', 'provider', 'strategy_id', 'strategy_name')),
        ('Relationships', ('execution_id', 'position_id', 'deal_id')),
        ('Provenance', ('source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'EXECUTION': (
        ('Identity', ('execution_id', 'order_id', 'deal_id')),
        ('Execution', ('symbol', 'side', 'quantity', 'execution_price', 'execution_time', 'entry_exit_classification', 'market_position')),
        ('Execution Quality', ('slippage', 'commission', 'fees', 'exchange', 'server_name')),
        ('Account', ('account_id', 'account_name', 'provider', 'platform', 'currency')),
        ('Provenance', ('source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'POSITION': (
        ('Identity', ('position_id', 'symbol')),
        ('Exposure', ('side', 'quantity', 'average_price', 'open_price', 'current_price', 'market_value', 'exposure')),
        ('Lifecycle', ('position_status', 'opened_at', 'updated_at', 'closed_at')),
        ('Financial & Risk', ('unrealized_pnl', 'realized_pnl', 'margin_used', 'leverage')),
        ('Relationships', ('trade_id', 'order_id', 'execution_id')),
        ('Account & Provenance', ('account_id', 'account_name', 'provider', 'platform', 'environment', 'currency', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'DEAL': (
        ('Identity', ('deal_id', 'execution_id', 'order_id', 'position_id')),
        ('Execution', ('deal_type', 'side', 'symbol', 'quantity', 'price', 'deal_time')),
        ('Financial', ('realized_pnl', 'commission', 'fees', 'swap')),
        ('Account & Provenance', ('account_id', 'account_name', 'provider', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'DEPOSIT': (
        ('Funding Activity', ('amount', 'activity_kind', 'source_deal_id', 'timestamp')),
        ('Account', ('account_id', 'account_name', 'currency', 'provider_reference')),
        ('Source', ('provider', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'WITHDRAWAL': (
        ('Funding Activity', ('amount', 'activity_kind', 'source_deal_id', 'timestamp')),
        ('Account', ('account_id', 'account_name', 'currency', 'provider_reference')),
        ('Source', ('provider', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'ACCOUNT': (
        ('Identity', ('account_id', 'account_number', 'provider_account_id', 'provider_account_key', 'user_id', 'account_name', 'account_type', 'date_opened', 'date_funded')),
        ('Environment & State', ('provider', 'platform', 'environment', 'account_state', 'trading_enabled', 'read_only', 'can_trade', 'can_withdraw', 'can_deposit', 'permissions', 'access_rights', 'investor_mode')),
        ('Financial Configuration', ('currency', 'leverage', 'margin_mode', 'hedging_enabled', 'netting_enabled', 'maker_commission', 'taker_commission', 'buyer_commission', 'seller_commission', 'commission_rates')),
        ('Provider Controls', ('brokered', 'require_self_trade_prevention', 'prevent_sor')),
        ('Infrastructure', ('broker', 'server_name', 'broker_id', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'BALANCE': (
        ('Snapshot', ('timestamp', 'account_id', 'provider_account_id', 'currency', 'balance_asset', 'transaction_id', 'activity_kind')),
        ('Financial', ('balance', 'free', 'locked', 'funds_in_order', 'cash', 'available_cash', 'balance_delta', 'closed_trade_profit_loss', 'trade_fee', 'deposits', 'withdrawals')),
        ('Source', ('provider', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'EQUITY': (
        ('Snapshot', ('timestamp', 'account_id', 'currency')),
        ('Equity', ('equity', 'balance', 'unrealized_pnl', 'realized_pnl')),
        ('Source', ('provider', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'MARGIN': (
        ('Snapshot', ('timestamp', 'account_id', 'currency')),
        ('Margin Utilization', ('used_margin', 'position_margin', 'initial_margin', 'intraday_margin', 'maintenance_margin')),
        ('Margin Capacity', ('buying_power', 'excess_initial_margin', 'excess_maintenance_margin', 'free_margin', 'margin_level')),
        ('Source', ('provider', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'BUYING_POWER': (
        ('Snapshot', ('timestamp', 'account_id', 'currency')),
        ('Capacity', ('buying_power', 'available_margin', 'available_equity', 'maximum_position_value')),
        ('Risk', ('leverage', 'available_risk')),
        ('Source', ('provider', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'SYMBOL': (
        ('Identity', ('symbol', 'symbol_id', 'display_name', 'canonical_instrument')),
        ('Classification', ('asset_class', 'exchange', 'market', 'currency')),
        ('Contract', ('contract_size', 'tick_size', 'tick_value', 'point_size', 'price_precision')),
        ('Trading State', ('trading_status', 'trading_enabled', 'expiration_date')),
        ('Provenance', ('provider', 'provider_identifier', 'source', 'provenance_level', 'evidence_hash', 'synchronization')),
    ),
    'PRICE': (
        ('Snapshot', ('symbol', 'timestamp', 'price', 'price_type', 'source')),
        ('Quote', ('bid', 'ask', 'spread', 'bid_size', 'ask_size')),
        ('Market', ('open', 'high', 'low', 'close', 'last', 'volume')),
        ('Provenance', ('provider', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'GATEWAY': (
        ('Gateway Identity', ('gateway_id', 'gateway_name', 'gateway_type', 'gateway_version', 'provider', 'vendor')),
        ('Endpoint & Transport', ('host', 'port', 'protocol', 'transport', 'endpoint_url', 'secure_connection', 'implementation')),
        ('Connection State', ('connection_status', 'active', 'connected_at', 'disconnected_at', 'last_heartbeat')),
        ('Provenance', ('source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'SESSION': (
        ('Session Identity', ('session_id', 'provider', 'gateway_type', 'gateway_version')),
        ('Session State', ('session_status', 'authenticated', 'login_time', 'logout_time', 'expiration_time', 'reconnect_count')),
        ('Network', ('remote_address', 'local_address', 'last_heartbeat', 'heartbeat_interval_seconds')),
        ('Provenance', ('source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'AUTHENTICATION': (
        ('Authentication', ('authentication_id', 'authentication_method', 'authenticated', 'provider', 'account_id', 'organization')),
        ('Credentials & Permissions', ('api_key_present', 'certificate_present', 'token_present', 'token_expiration', 'permissions')),
        ('Provenance', ('source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'ENDPOINT': (
        ('Endpoint Identity', ('endpoint_id', 'endpoint_name', 'endpoint_url', 'provider')),
        ('Transport', ('host', 'port', 'protocol', 'transport', 'secure')),
        ('Availability', ('available', 'latency_ms', 'timeout_seconds', 'rate_limit')),
        ('Provenance', ('source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'CONNECTION': (
        ('Connection Identity', ('connection_id', 'provider_connection_id', 'provider')),
        ('Connection State', ('connection_status', 'established_at', 'closed_at', 'reconnect_attempts')),
        ('Network', ('remote_ip', 'remote_port', 'local_ip', 'local_port', 'encrypted', 'compression_enabled')),
        ('Traffic', ('bytes_sent', 'bytes_received')),
        ('Provenance', ('source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'INSTRUMENT': (
        ('Identity', ('instrument_id', 'security_id', 'symbol', 'symbol_description')),
        ('Classification', ('security_type', 'asset_class', 'exchange', 'market', 'currency', 'base_currency', 'quote_currency')),
        ('Contract', ('contract_size', 'tick_size', 'tick_value', 'minimum_quantity', 'maximum_quantity', 'quantity_increment')),
        ('Trading State', ('trading_enabled',)),
        ('Provenance', ('provider', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'MARKET_DATA': (
        ('Market Identity', ('market_data_id', 'symbol', 'asset_class', 'exchange', 'market')),
        ('Market Snapshot', ('bid', 'ask', 'last', 'open_price', 'high_price', 'low_price', 'close_price', 'volume', 'open_interest', 'market_timestamp')),
        ('Provenance', ('provider', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'QUOTE': (
        ('Quote Identity', ('quote_id', 'symbol', 'asset_class', 'exchange', 'market')),
        ('Executable Quote', ('bid_price', 'ask_price', 'bid_size', 'ask_size', 'spread', 'quote_timestamp', 'executable')),
        ('Provenance', ('provider', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'HISTORY': (
        ('Coverage', ('period', 'from_time', 'to_time', 'history_status')),
        ('Coverage Counts', ('total_orders', 'total_executions', 'total_trades', 'total_deals', 'total_positions')),
        ('Provider', ('provider', 'account_id', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'ACTIVITY': (
        ('Identity', ('activity_id', 'activity_type', 'category')),
        ('Event', ('severity', 'message', 'source', 'occurred_at')),
        ('Relationships', ('reference_id', 'user_id', 'terminal_id', 'broker_id', 'server_id')),
        ('Details', ('details', 'provider', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'DIVIDEND_INCOME': (
        ('Dividend / Income Activity', ('transaction_id', 'description', 'amount', 'timestamp', 'account_id', 'currency', 'asset_class', 'symbol', 'conid', 'security_id', 'security_id_type', 'provider_reference')),
        ('Source', ('provider', 'platform', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'FEE_COMMISSION': (
        ('Fee / Commission', ('transaction_id', 'activity_kind', 'amount', 'fee_amount', 'commission', 'currency', 'account_id', 'symbol', 'order_id', 'execution_id', 'provider_reference')),
        ('Source', ('provider', 'platform', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
    'ADJUSTMENT': (
        ('Balance Adjustment', ('transaction_id', 'activity_kind', 'amount', 'adjustment_amount', 'balance_delta', 'currency', 'account_id', 'provider_reference')),
        ('Source', ('provider', 'platform', 'source', 'provenance_level', 'native_identifiers', 'evidence_hash', 'synchronization')),
    ),
}

CUSTOM_PROVIDER_CONTEXT_FIELDS: tuple[str, ...] = (
    "provider", "platform", "account_id", "account_name", "environment",
    "currency", "broker", "server_name", "source", "provenance_level",
    "native_identifiers", "evidence_hash", "synchronization",
)

CUSTOM_SURFACE_FIELD_CONTRACTS: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "account_statistics": (
        ("Account Statistics", (
            "record_type", "sierra_report_surface", "symbol_scope", "account_scope",
            "row_role", "symbol", "account_id", "currency", "daily_pnl",
            "open_pnl", "net_pnl", "profit", "num_trades",
            "total_flat_to_flat_trades", "total_quantity_filled", "provider_reference",
        )),
        ("Provider Context & Provenance", CUSTOM_PROVIDER_CONTEXT_FIELDS),
    ),
    "trade_statistics_for_charts": (
        ("Trade Statistics for Charts", (
            "record_type", "sierra_report_surface", "symbol_scope", "account_scope",
            "row_role", "symbol", "chart", "account_id", "currency", "daily_pnl",
            "open_pnl", "open_quantity", "open_avg_price", "total_fills_daily",
            "runup", "drawdown", "closed_pnl", "daily_net_pnl", "last_trade_pnl",
            "last_price_used", "order_fills_start_datetime", "provider_reference",
        )),
        ("Provider Context & Provenance", CUSTOM_PROVIDER_CONTEXT_FIELDS),
    ),
    "default": (
        ("Custom Evidence", (
            "record_type", "provider_report_surface", "sierra_report_surface",
            "report_id", "report_definition", "product", "coverage_status",
            "supported", "statement_categories", "provider_reference", "reason",
        )),
        ("Provider Context & Provenance", CUSTOM_PROVIDER_CONTEXT_FIELDS),
    ),
}

FIELD_SCOPE_DIMENSIONS: dict[str, str] = {
    "entity_id": "entity", "user_id": "entity",
    "account_id": "account", "account_number": "account",
    "provider_account_id": "account", "provider_account_key": "account",
    "account_scope": "account",
    "symbol": "symbol", "symbol_id": "symbol", "symbol_scope": "symbol",
    "canonical_instrument": "instrument", "instrument_id": "instrument",
    "security_id": "instrument", "conid": "instrument",
    "strategy": "strategy", "strategy_id": "strategy", "strategy_name": "strategy",
    "strategies": "strategy", "currency": "currency",
    "base_currency": "currency", "quote_currency": "currency",
    "period": "period", "from_time": "period", "to_time": "period",
    "period_start": "period", "period_end": "period",
    "source": "source", "source_id": "source", "provider": "source",
    "platform": "source", "provider_reference": "source",
}

PROVENANCE_FIELDS = frozenset({
    "provider", "platform", "source", "provenance_level", "native_identifiers",
    "evidence_hash", "payload_hash", "synchronization", "provider_reference",
    "connector_name", "connector_version", "translator_name", "translator_version",
    "received_at", "registered_at_utc", "registered_at_timezone",
})

PROVIDER_REPORTED_METRIC_FIELDS = frozenset({
    "daily_pnl", "open_pnl", "closed_pnl", "daily_net_pnl", "last_trade_pnl",
    "profit", "num_trades", "percent_profitable", "flat_to_flat_percent_profitable",
    "total_profit", "total_loss", "expectancy", "average_trade", "avg_winner",
    "avg_loser", "largest_winner", "largest_loser", "runup", "drawdown",
    "entry_efficiency", "exit_efficiency", "total_efficiency",
})


# Registry-derived Reputation evidence contracts. These classes are canonical
# semantic surfaces; the fields are descriptive only and are never synthesized.
EVIDENCE_FIELD_CONTRACTS.update({
    "REVIEW": (
        ("Identity", ("review_id", "canonical_evidence_id", "evidence_id")),
        ("Reviewer / Source", ("reviewer_id", "source_id", "source_name", "provider_id", "provider_name")),
        ("Subject / Claim", ("claim_id", "subject_id", "entity_id", "member_id")),
        ("Assessment", ("rating", "score", "result", "status", "review_type")),
        ("Temporal", ("reviewed_at", "timestamp", "occurred_at", "created_at", "updated_at")),
        ("Provenance", ("source_engine", "source_system", "evidence_hash", "provenance_level")),
    ),
    "REFERENCE": (
        ("Identity", ("reference_id", "canonical_evidence_id", "evidence_id")),
        ("Source / Relationship", ("source_id", "source_name", "provider_id", "provider_name", "relationship_id", "relationship_type")),
        ("Subject / Claim", ("claim_id", "subject_id", "entity_id", "member_id", "counterparty_id")),
        ("Assessment", ("rating", "score", "result", "status")),
        ("Temporal", ("referenced_at", "timestamp", "occurred_at", "created_at", "updated_at")),
        ("Provenance", ("source_engine", "source_system", "evidence_hash", "provenance_level")),
    ),
    "COUNTERPARTY_RECORD": (
        ("Identity", ("counterparty_id", "canonical_evidence_id", "evidence_id")),
        ("Relationship", ("relationship_id", "relationship_type", "relationship")),
        ("Subject / Claim", ("claim_id", "subject_id", "entity_id", "member_id")),
        ("Assessment", ("score", "counterparty_score", "rating", "result", "status")),
        ("Temporal", ("observed_at", "timestamp", "occurred_at", "created_at", "updated_at")),
        ("Provenance", ("source_id", "source_name", "source_engine", "source_system", "evidence_hash", "provenance_level")),
    ),
    "EXTERNAL_VALIDATION": (
        ("Identity", ("validation_id", "canonical_evidence_id", "evidence_id")),
        ("Validator / Source", ("validator_id", "source_id", "source_name", "provider_id", "provider_name")),
        ("Subject / Identity", ("claim_id", "subject_id", "entity_id", "member_id", "account_id")),
        ("Outcome", ("result", "status", "validation", "rating", "score")),
        ("Temporal", ("validated_at", "timestamp", "occurred_at", "created_at", "updated_at")),
        ("Provenance", ("source_engine", "source_system", "evidence_hash", "provenance_level")),
    ),
})


class EvidenceEligibilityError(ValueError):
    """Raised when eligibility cannot be evaluated safely."""


@dataclass(frozen=True, slots=True)
class EvidenceEligibilityRecord:
    evidence_id: str
    eligible: bool
    matched_requirements: tuple[str, ...] = ()
    excluded_reasons: tuple[str, ...] = ()
    evidence_type: str | None = None
    origin: str | None = None
    source_engine: str | None = None
    requirement_levels: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ClaimEvidenceEligibilityResult:
    claim_type: ClaimType
    scope: ClaimScope
    records: tuple[EvidenceEligibilityRecord, ...]
    eligible_evidence: Mapping[str, tuple[Any, ...]]
    excluded_evidence: Mapping[str, tuple[Any, ...]]
    requirements: tuple[EvidenceRequirement, ...]
    matched_requirement_keys: tuple[str, ...]
    missing_required_requirements: tuple[str, ...]
    counts: Mapping[str, int]
    metadata: Mapping[str, Any] = field(default_factory=dict)
    claim_evidence: Mapping[str, tuple[Any, ...]] = field(default_factory=dict)

    @property
    def eligible_count(self) -> int:
        return sum(len(items) for items in self.eligible_evidence.values())

    @property
    def excluded_count(self) -> int:
        return sum(len(items) for items in self.excluded_evidence.values())

    @property
    def mapped_count(self) -> int:
        return sum(len(items) for items in self.claim_evidence.values())


class ClaimEvidenceEligibilityResolver:
    """Resolve canonical claim-scoped evidence without silently broadening scope."""

    def __init__(
        self,
        *,
        evidence_matrix: Mapping[ClaimType, Sequence[EvidenceRequirement]] | None = None,
    ) -> None:
        self._matrix = evidence_matrix or CLAIM_EVIDENCE_MATRIX

    def resolve(
        self,
        *,
        claim_type: ClaimType,
        scope: ClaimScope,
        registry_context: Any,
    ) -> ClaimEvidenceEligibilityResult:
        """Resolve already-registered evidence to a claim and its detail contract.

        The resolver is deliberately read-only. It never acquires evidence, queries
        providers, or recalculates domain analytics. It performs four deterministic
        operations: semantic normalization, claim/scope matching, field-detail
        mapping, and availability/limitation reporting.
        """
        requirements = tuple(self._matrix.get(claim_type, ()))
        if not requirements:
            raise EvidenceEligibilityError(
                f"No canonical evidence requirements exist for {claim_type.value}."
            )

        envelope = self._normalize_registry_context(registry_context)
        evidence_map = envelope["evidence"]

        eligible: dict[str, list[Any]] = {}
        excluded: dict[str, list[Any]] = {}
        claim_evidence: dict[str, list[Any]] = {}
        records: list[EvidenceEligibilityRecord] = []
        eligible_matched_keys: set[str] = set()
        mapped_matched_keys: set[str] = set()
        semantic_type_counts: dict[str, int] = {}
        raw_type_counts: dict[str, int] = {}
        detail_summary_by_type: dict[str, dict[str, Any]] = {}
        limitation_counts: dict[str, int] = {}
        conflict_count = 0
        seen_registry_objects: set[tuple[str, str]] = set()

        for collection_key, objects in evidence_map.items():
            for obj in objects:
                raw_type = self._evidence_type(obj)
                raw_type_key = self._normalize_token(raw_type)
                if raw_type_key:
                    raw_type_counts[raw_type_key] = raw_type_counts.get(raw_type_key, 0) + 1

                # Registry storage may expose the same canonical object through
                # historical singular/plural collection aliases. Preserve the
                # raw aliases for diagnostics, but evaluate one logical object
                # once so coverage, eligibility, source counts and downstream
                # analytics cannot be inflated by representation duplicates.
                canonical_type = canonical_evidence_type(raw_type_key)
                evidence_id = self._evidence_id(obj, collection_key)
                dedupe_key = (canonical_type, evidence_id)
                if evidence_id and dedupe_key in seen_registry_objects:
                    continue
                seen_registry_objects.add(dedupe_key)

                matches = self._match_requirements(
                    obj,
                    requirements,
                    claim_type=claim_type,
                )
                record = self._evaluate_object(
                    obj=obj,
                    collection_key=collection_key,
                    scope=scope,
                    matches=matches,
                    claim_type=claim_type,
                )
                records.append(record)

                for semantic_type in self._semantic_types(obj):
                    semantic_key = str(semantic_type).upper()
                    semantic_type_counts[semantic_key] = semantic_type_counts.get(semantic_key, 0) + 1

                detail_summary = dict(record.metadata.get("detail_summary", {}))
                primary_key = self._semantic_collection_key(
                    collection_key=collection_key,
                    evidence_type=record.evidence_type,
                    obj=obj,
                )
                if detail_summary:
                    aggregate = detail_summary_by_type.setdefault(
                        primary_key,
                        {
                            "object_count": 0,
                            "field_total": 0,
                            "field_present": 0,
                            "field_not_provided": 0,
                            "field_not_observed": 0,
                            "field_not_applicable": 0,
                            "field_unknown": 0,
                            "domain_field_count": 0,
                            "scope_field_count": 0,
                            "provenance_field_count": 0,
                            "provider_reported_metric_count": 0,
                            "declared_missing_required_field_count": 0,
                        },
                    )
                    aggregate["object_count"] += 1
                    for key in aggregate:
                        if key == "object_count":
                            continue
                        aggregate[key] += int(detail_summary.get(key, 0) or 0)

                for limitation in record.metadata.get("limitations", ()) or ():
                    limitation_counts[str(limitation)] = limitation_counts.get(str(limitation), 0) + 1
                if str(record.metadata.get("conflict_state", "")).upper() == "CONFLICT":
                    conflict_count += 1

                if matches:
                    semantic_key = self._semantic_collection_key(
                        collection_key=collection_key,
                        evidence_type=record.evidence_type,
                        obj=obj,
                    )
                    claim_evidence.setdefault(semantic_key, []).append(obj)
                    mapped_matched_keys.update(record.matched_requirements)

                if record.eligible:
                    semantic_key = self._semantic_collection_key(
                        collection_key=collection_key,
                        evidence_type=record.evidence_type,
                        obj=obj,
                    )
                    eligible.setdefault(semantic_key, []).append(obj)
                    eligible_matched_keys.update(record.matched_requirements)
                elif matches:
                    # Excluded is reserved for evidence that was successfully
                    # mapped to a canonical claim requirement but failed scope,
                    # detail, source or conflict eligibility. Unmatched records
                    # belong to the separate unmapped population.
                    semantic_key = self._semantic_collection_key(
                        collection_key=collection_key,
                        evidence_type=record.evidence_type,
                        obj=obj,
                    )
                    excluded.setdefault(semantic_key, []).append(obj)

        conditional_active_keys: set[str] = set()
        for requirement in requirements:
            if (
                self._level(requirement) == "REQUIRED"
                and bool(getattr(requirement, "conditional_required", False))
                and self._conditional_requirement_active(
                    requirement=requirement,
                    records=records,
                )
            ):
                conditional_active_keys.add(self._requirement_key(requirement))

        active_required_keys = {
            self._requirement_key(req)
            for req in requirements
            if (
                self._level(req) == "REQUIRED"
                and (
                    not bool(getattr(req, "conditional_required", False))
                    or self._requirement_key(req) in conditional_active_keys
                )
            )
        }
        required = {canonical_evidence_type(key) for key in active_required_keys}
        missing_required = tuple(sorted(required - eligible_matched_keys))

        requirement_status: dict[str, dict[str, Any]] = {}
        for requirement in requirements:
            key = self._requirement_key(requirement)
            matched_records = [record for record in records if key in record.matched_requirements]
            mapped_count = len(matched_records)
            eligible_count = sum(1 for record in matched_records if record.eligible)
            excluded_count = mapped_count - eligible_count
            unresolved_source_count = sum(
                1
                for record in matched_records
                if "SOURCE_ENGINE_UNRESOLVED" in {str(reason).upper() for reason in record.excluded_reasons}
            )
            field_total = sum(
                int(record.metadata.get("detail_summary", {}).get("field_total", 0) or 0)
                for record in matched_records
            )
            field_present = sum(
                int(record.metadata.get("detail_summary", {}).get("field_present", 0) or 0)
                for record in matched_records
            )
            field_not_provided = sum(
                int(record.metadata.get("detail_summary", {}).get("field_not_provided", 0) or 0)
                for record in matched_records
            )
            conflict_records = sum(
                1
                for record in matched_records
                if str(record.metadata.get("conflict_state", "")).upper() == "CONFLICT"
            )
            source_semantics_verified = any(
                bool(record.source_engine)
                and str(record.origin or "").upper() == "ACQUISITION"
                for record in matched_records
            )
            is_conditional = bool(getattr(requirement, "conditional_required", False))
            is_active_required = (
                self._level(requirement) == "REQUIRED"
                and (not is_conditional or key in conditional_active_keys)
            )
            requirement_status[key] = {
                "availability_state": (
                    "OBSERVED" if eligible_count else
                    "MAPPED_NOT_ELIGIBLE" if mapped_count else
                    "UNAVAILABLE"
                ),
                "source_identity_state": (
                    "UNRESOLVED" if unresolved_source_count else
                    "RESOLVED" if mapped_count else
                    "NOT_OBSERVED"
                ),
                "source_identity_unresolved_count": unresolved_source_count,
                "source_semantics_verified": source_semantics_verified,
                "mapped_count": mapped_count,
                "eligible_count": eligible_count,
                "excluded_count": excluded_count,
                "conditional_required": is_conditional,
                "active_required": is_active_required,
                "required_missing": is_active_required and eligible_count == 0,
                "coverage_ratio": (eligible_count / mapped_count) if mapped_count else None,
                "detail_field_count": field_total,
                "detail_field_present_count": field_present,
                "detail_field_missing_count": field_not_provided,
                "detail_field_coverage_ratio": (field_present / field_total) if field_total else None,
                "conflict_record_count": conflict_records,
                "limitations": tuple(
                    dict.fromkeys(
                        limitation
                        for record in matched_records
                        for limitation in record.metadata.get("limitations", ()) or ()
                    )
                ),
                "notes": (
                    "Evidence is mapped to the claim but one or more eligibility/detail conditions remain unresolved."
                    if mapped_count and not eligible_count else None
                ),
            }

        metadata = {
            "claim_type": claim_type.value,
            "scope": self._scope_metadata(scope),
            "registry_snapshot_id": (
                envelope.get("metadata", {}).get("registry_snapshot_id")
                or envelope.get("metadata", {}).get("snapshot_id")
                or envelope.get("source_snapshot_id")
            ),
            "claim_scoped": True,
            "mapping_contract_version": CANONICAL_EVIDENCE_CONTRACT_VERSION,
            "required_evidence_types": tuple(sorted(required)),
            "conditional_required_evidence_types": tuple(
                sorted(
                    canonical_evidence_type(self._requirement_key(req))
                    for req in requirements
                    if (
                        self._level(req) == "REQUIRED"
                        and bool(getattr(req, "conditional_required", False))
                    )
                )
            ),
            "active_conditional_required_evidence_types": tuple(
                sorted(canonical_evidence_type(key) for key in conditional_active_keys)
            ),
            "requirement_status": requirement_status,
            "claim_evidence_by_type": {
                str(key).upper(): tuple(value) for key, value in claim_evidence.items()
            },
            "claim_evidence_types": tuple(sorted(storage_collection_key(key) for key in claim_evidence)),
            "eligible_evidence_by_type": {
                str(key).upper(): tuple(value) for key, value in eligible.items()
            },
            "eligible_evidence_types": tuple(sorted(storage_collection_key(key) for key in eligible)),
            "excluded_evidence_by_type": {
                str(key).upper(): tuple(value) for key, value in excluded.items()
            },
            "raw_evidence_type_counts": raw_type_counts,
            "semantic_evidence_type_counts": semantic_type_counts,
            "mapped_evidence_count": sum(len(v) for v in claim_evidence.values()),
            "mapped_excluded_evidence_count": max(
                0,
                sum(len(v) for v in claim_evidence.values()) - sum(len(v) for v in eligible.values()),
            ),
            "unmapped_evidence_count": max(
                0,
                len(records) - sum(len(v) for v in claim_evidence.values()),
            ),
            "excluded_evidence_count": sum(len(v) for v in excluded.values()),
            "eligible_evidence_count": sum(len(v) for v in eligible.values()),
            "non_eligible_or_unmapped_evidence_count": (
                max(0, sum(len(v) for v in claim_evidence.values()) - sum(len(v) for v in eligible.values()))
                + max(0, len(records) - sum(len(v) for v in claim_evidence.values()))
            ),
            "field_mapping": {
                "contract_version": CANONICAL_EVIDENCE_CONTRACT_VERSION,
                "detail_contract_count": len(EVIDENCE_FIELD_CONTRACTS),
                "dynamic_custom_surfaces": tuple(sorted(CUSTOM_SURFACE_FIELD_CONTRACTS)),
                "by_semantic_collection": detail_summary_by_type,
            },
            "limitations": tuple(sorted(limitation_counts)),
            "limitation_counts": limitation_counts,
            "conflict_count": conflict_count,
            # Preserve an independently-established source count only when the
            # Registry already supplied one. Source volume/provider count is not
            # equivalent to independence and must never be inferred here.
            "independent_source_count": self._explicit_independent_source_count(envelope),
            "coverage": {
                "object_coverage_ratio": (
                    sum(len(v) for v in eligible.values()) / len(records)
                    if records else None
                ),
                "eligible_object_coverage_ratio": (
                    sum(len(v) for v in eligible.values()) / len(records)
                    if records else None
                ),
                # Class coverage answers whether required evidence classes are
                # represented in the claim-mapped population. Strict eligibility
                # is tracked separately so an observed class is not reported as
                # missing merely because one or more object-level conditions
                # prevented downstream eligibility.
                "evidence_class_coverage_ratio": (
                    len({canonical_evidence_type(k) for k in claim_evidence.keys()}
                        & {canonical_evidence_type(req.evidence_type) for req in requirements if getattr(req, "evidence_type", None)})
                    / len({canonical_evidence_type(req.evidence_type) for req in requirements if getattr(req, "evidence_type", None)})
                    if requirements else None
                ),
                "eligible_evidence_class_coverage_ratio": (
                    len({canonical_evidence_type(k) for k in eligible.keys()}
                        & {canonical_evidence_type(req.evidence_type) for req in requirements if getattr(req, "evidence_type", None)})
                    / len({canonical_evidence_type(req.evidence_type) for req in requirements if getattr(req, "evidence_type", None)})
                    if requirements else None
                ),
                "observed_required_evidence_class_count": len(
                    {canonical_evidence_type(k) for k in claim_evidence.keys()}
                    & {canonical_evidence_type(req.evidence_type) for req in requirements if getattr(req, "evidence_type", None)}
                ),
                "eligible_required_evidence_class_count": len(
                    {canonical_evidence_type(k) for k in eligible.keys()}
                    & {canonical_evidence_type(req.evidence_type) for req in requirements if getattr(req, "evidence_type", None)}
                ),
                "required_evidence_class_count": len(
                    {canonical_evidence_type(req.evidence_type) for req in requirements if getattr(req, "evidence_type", None)}
                ),
                "required_evidence_coverage_ratio": (
                    (len(required) - len(missing_required)) / len(required)
                    if required else None
                ),
                "detail_field_coverage_ratio": (
                    sum(v.get("field_present", 0) for v in detail_summary_by_type.values())
                    / max(sum(v.get("field_total", 0) for v in detail_summary_by_type.values()), 1)
                    if detail_summary_by_type else None
                ),
                "basis": "CLAIM_SCOPED_REGISTRY_RECONCILIATION",
            },
        }

        return ClaimEvidenceEligibilityResult(
            claim_type=claim_type,
            scope=scope,
            records=tuple(records),
            eligible_evidence={k: tuple(v) for k, v in eligible.items()},
            excluded_evidence={k: tuple(v) for k, v in excluded.items()},
            requirements=requirements,
            matched_requirement_keys=tuple(sorted(eligible_matched_keys)),
            missing_required_requirements=missing_required,
            counts={
                "registered": len(records),
                "mapped": sum(len(v) for v in claim_evidence.values()),
                "eligible": sum(len(v) for v in eligible.values()),
                "mapped_excluded": max(
                    0,
                    sum(len(v) for v in claim_evidence.values()) - sum(len(v) for v in eligible.values()),
                ),
                "unmapped": max(
                    0,
                    len(records) - sum(len(v) for v in claim_evidence.values()),
                ),
                "excluded": sum(len(v) for v in excluded.values()),
                "non_eligible_or_unmapped": (
                    max(0, sum(len(v) for v in claim_evidence.values()) - sum(len(v) for v in eligible.values()))
                    + max(0, len(records) - sum(len(v) for v in claim_evidence.values()))
                ),
                "required_requirements": len(required),
                "missing_required_requirements": len(missing_required),
                "mapped_required_requirements": len(mapped_matched_keys & required),
                "eligible_required_requirements": len(eligible_matched_keys & required),
                "conflicts": conflict_count,
            },
            metadata=metadata,
            claim_evidence={k: tuple(v) for k, v in claim_evidence.items()},
        )

    @staticmethod
    def _explicit_independent_source_count(envelope: Mapping[str, Any]) -> int | None:
        candidates = (
            envelope.get("independent_source_count"),
            envelope.get("provenance", {}).get("independent_source_count")
            if isinstance(envelope.get("provenance"), Mapping)
            else None,
            envelope.get("metadata", {}).get("independent_source_count")
            if isinstance(envelope.get("metadata"), Mapping)
            else None,
        )
        for candidate in candidates:
            try:
                value = int(candidate) if candidate is not None else None
            except (TypeError, ValueError):
                continue
            if value is not None and value >= 0:
                return value
        return None

    def _conditional_requirement_active(
        self,
        *,
        requirement: EvidenceRequirement,
        records: Sequence[EvidenceEligibilityRecord],
    ) -> bool:
        """Return whether a conditional requirement is semantically activated.

        A Governance ``audit_event`` becomes a required obligation only when
        at least one mapped acquisition record has an explicitly resolved
        source engine. Missing/ambiguous source identity therefore does not
        turn an application-generated audit ledger event into source evidence.
        """
        allowed_engines = {
            str(value).strip().upper()
            for value in (getattr(requirement, "source_engines", ()) or ())
            if str(value).strip()
        }
        key = self._requirement_key(requirement)
        for record in records:
            if key not in record.matched_requirements:
                continue
            if str(record.origin or "").upper() != "ACQUISITION":
                continue
            if not record.source_engine:
                continue
            if allowed_engines and str(record.source_engine).upper() not in allowed_engines:
                continue
            return True
        return False

    def _match_requirements(
        self,
        obj: Any,
        requirements: Sequence[EvidenceRequirement],
        *,
        claim_type: ClaimType,
    ) -> tuple[EvidenceRequirement, ...]:
        evidence_type = self._normalize_token(self._evidence_type(obj))
        origin = self._normalize_token(self._origin(obj))
        source_engine = self._source_engine(obj)
        custom_surface = self._custom_surface(obj) if evidence_type == "CUSTOM" else None
        semantic_types = {
            self._normalize_token(value)
            for value in semantic_types_for_evidence_type(
                evidence_type,
                custom_surface=custom_surface,
            )
        }
        matched: list[EvidenceRequirement] = []

        for requirement in requirements:
            required_type = self._normalize_token(
                getattr(requirement, "evidence_type", "")
            )
            required_semantics = {
                self._normalize_token(value)
                for value in semantic_types_for_evidence_type(required_type)
            }
            required_origin = self._normalize_token(
                getattr(
                    getattr(requirement, "origin", None),
                    "value",
                    getattr(requirement, "origin", ""),
                )
            )
            source_engines = tuple(
                str(value).strip().upper()
                for value in (getattr(requirement, "source_engines", ()) or ())
                if str(value).strip()
            )

            type_match = bool(required_semantics.intersection(semantic_types))
            origin_match = not required_origin or required_origin == origin
            source_match = (not source_engines) or (
                bool(source_engine) and source_engine in source_engines
            )

            if evidence_type == "CUSTOM" and required_type in {"PROVIDER_REPORT"}:
                if not self._custom_surface_supports_claim(
                    claim_type=claim_type,
                    surface=custom_surface,
                ):
                    type_match = False

            if type_match and origin_match and source_match:
                matched.append(requirement)

        return tuple(matched)

    def _evaluate_object(
        self,
        *,
        obj: Any,
        collection_key: str,
        scope: ClaimScope,
        matches: Sequence[EvidenceRequirement],
        claim_type: ClaimType,
    ) -> EvidenceEligibilityRecord:
        evidence_id = self._evidence_id(obj, collection_key)
        evidence_type = self._evidence_type(obj)
        origin = self._origin(obj)
        source_engine = self._source_engine(obj)
        reasons: list[str] = []
        matched_keys = [self._requirement_key(req) for req in matches]
        custom_surface = self._custom_surface(obj) if self._normalize_token(evidence_type) == "CUSTOM" else None

        if not matches:
            reasons.append("CLAIM_TYPE_EVIDENCE_MAPPING_MISMATCH")
        else:
            needs_source = any(
                bool(getattr(req, "source_engines", ()))
                for req in matches
            )
            if needs_source and not source_engine:
                reasons.append("SOURCE_ENGINE_UNRESOLVED")

        # Due Diligence verification_result objects are explicit TVS projections
        # from already-materialized lower-pillar claim/version snapshots. They
        # are subsystem-derived verification state, not provider observations.
        is_dd_tvs_verification = (
            self._normalize_token(self._evidence_type(obj))
            == canonical_evidence_type("verification_result")
            and self._normalize_token(self._origin(obj)) == "SUBSYSTEM_DERIVED"
            and any(
                canonical_evidence_type(self._requirement_key(req))
                == canonical_evidence_type("verification_result")
                for req in matches
            )
            and any(self._level(req) == "REQUIRED" for req in matches)
        )
        is_registry_snapshot = (
            self._normalize_token(self._evidence_type(obj))
            == canonical_evidence_type("registry_snapshot")
            and self._normalize_token(self._origin(obj)) == "REGISTRY_DERIVED"
            and any(
                canonical_evidence_type(self._requirement_key(req))
                == canonical_evidence_type("registry_snapshot")
                for req in matches
            )
        )
        is_tvs_verification_artifact = (
            self._normalize_token(self._evidence_type(obj))
            == canonical_evidence_type("verification_artifact")
            and self._normalize_token(self._origin(obj)) == "SUBSYSTEM_DERIVED"
            and self._normalize_token(self._source_engine(obj)) == "TVS"
            and any(
                canonical_evidence_type(self._requirement_key(req))
                == canonical_evidence_type("verification_artifact")
                for req in matches
            )
        )
        is_cross_pillar_claim_projection = (
            self._normalize_token(self._origin(obj)) == "CROSS_PILLAR"
            and self._normalize_token(self._source_engine(obj)) == "UCS_CLAIM_OPERATIONS"
            and any(
                self._normalize_token(
                    getattr(
                        getattr(requirement, "origin", None),
                        "value",
                        getattr(requirement, "origin", ""),
                    )
                ) == "CROSS_PILLAR"
                for requirement in matches
            )
        )
        is_claim_integrity_scan = (
            self._normalize_token(self._evidence_type(obj))
            == canonical_evidence_type("integrity_scan")
            and self._normalize_token(self._origin(obj)) == "SUBSYSTEM_DERIVED"
            and self._normalize_token(self._source_engine(obj)) == "INTEGRITY_MONITOR_V2"
            and any(
                canonical_evidence_type(self._requirement_key(req))
                == canonical_evidence_type("integrity_scan")
                and self._normalize_token(
                    getattr(
                        getattr(req, "origin", None),
                        "value",
                        getattr(req, "origin", ""),
                    )
                ) == "SUBSYSTEM_DERIVED"
                for req in matches
            )
        )

        scope_reason = None
        if (
            not is_dd_tvs_verification
            and not is_registry_snapshot
            and not is_tvs_verification_artifact
            and not is_cross_pillar_claim_projection
            and not is_claim_integrity_scan
        ):
            scope_reason = self._scope_exclusion_reason(obj, scope)
            if scope_reason:
                reasons.append(scope_reason)

        if is_cross_pillar_claim_projection:
            scope_bypass_reasons = {
                "OUTSIDE_MEMBER_SCOPE",
                "OUTSIDE_ACCOUNT_SCOPE",
                "OUTSIDE_SYMBOL_SCOPE",
                "OUTSIDE_STRATEGY_SCOPE",
                "OUTSIDE_CURRENCY_SCOPE",
                "OUTSIDE_JURISDICTION_SCOPE",
                "OUTSIDE_TEMPORAL_SCOPE",
                "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE",
                "SCOPE_BOUNDARY_UNRESOLVED",
            }
            reasons = [
                reason
                for reason in reasons
                if str(reason) not in scope_bypass_reasons
            ]

        detail_mapping, detail_summary = self._map_evidence_details(
            obj=obj,
            claim_type=claim_type,
            evidence_type=evidence_type,
            matches=matches,
            custom_surface=custom_surface,
        )
        if detail_summary.get("declared_missing_required_field_count", 0):
            reasons.append("DETAIL_FIELDS_MISSING")

        conflict_state = self._conflict_state(obj)
        if conflict_state == "CONFLICT":
            reasons.append("EVIDENCE_CONFLICT_REPORTED")

        limitations = list(dict.fromkeys(reasons))
        eligible = bool(matches) and not scope_reason and not any(
            reason in {
                "SOURCE_ENGINE_UNRESOLVED",
                "EVIDENCE_CONFLICT_REPORTED",
            }
            for reason in limitations
        )
        levels = tuple(sorted({self._level(req) for req in matches}))
        roles = tuple(sorted({self._role(req) for req in matches}))

        return EvidenceEligibilityRecord(
            evidence_id=evidence_id,
            eligible=eligible,
            matched_requirements=tuple(sorted(set(matched_keys))),
            excluded_reasons=tuple(dict.fromkeys(reasons)),
            evidence_type=evidence_type,
            origin=origin,
            source_engine=source_engine,
            requirement_levels=levels,
            roles=roles,
            metadata={
                "collection": collection_key,
                "source_engine_resolved": bool(source_engine),
                "semantic_types": tuple(
                    semantic_types_for_evidence_type(
                        evidence_type,
                        custom_surface=custom_surface,
                    )
                ),
                "primary_semantic_type": primary_semantic_evidence_type(
                    evidence_type,
                    custom_surface=custom_surface,
                ),
                "custom_surface": custom_surface,
                "claim_type": claim_type.value,
                "scope_evaluation": (
                    "CANONICAL_CROSS_PILLAR_CLAIM_STATE"
                    if is_cross_pillar_claim_projection
                    else "STANDARD_CLAIM_EVIDENCE_SCOPE"
                ),
                "detail_contract_present": bool(detail_mapping),
                "detail_fields": tuple(detail_mapping),
                "detail_summary": detail_summary,
                "limitations": tuple(dict.fromkeys(limitations)),
                "conflict_state": conflict_state,
            },
        )

    @staticmethod
    def _custom_surface_supports_claim(
        *,
        claim_type: ClaimType,
        surface: str | None,
    ) -> bool:
        normalized = str(surface or "default").strip().lower()
        if claim_type in {ClaimType.TRANSPARENCY, ClaimType.INTEGRITY}:
            return True
        if claim_type is ClaimType.TRADING:
            return normalized in {
                "account_statistics",
                "trade_statistics_for_charts",
            }
        return False

    @classmethod
    def _semantic_types(cls, obj: Any) -> tuple[str, ...]:
        evidence_type = cls._evidence_type(obj)
        surface = cls._custom_surface(obj) if cls._normalize_token(evidence_type) == "CUSTOM" else None
        return semantic_types_for_evidence_type(
            evidence_type,
            custom_surface=surface,
        )

    @classmethod
    def _custom_surface(cls, obj: Any) -> str:
        value = cls._first_value(
            obj,
            "provider_report_surface",
            "sierra_report_surface",
            "report_surface",
            "surface",
        )
        return str(value).strip().lower() if value is not None else "default"

    @classmethod
    def _detail_contracts_for(
        cls,
        *,
        evidence_type: str,
        custom_surface: str | None,
    ) -> tuple[tuple[str, tuple[str, ...]], ...]:
        normalized = cls._normalize_token(evidence_type)
        if normalized == "CUSTOM":
            return CUSTOM_SURFACE_FIELD_CONTRACTS.get(
                str(custom_surface or "default").strip().lower(),
                CUSTOM_SURFACE_FIELD_CONTRACTS["default"],
            )
        return EVIDENCE_FIELD_CONTRACTS.get(normalized, ())

    @classmethod
    def _field_detail_class(
        cls,
        *,
        evidence_type: str,
        section: str,
        field_name: str,
    ) -> str:
        normalized_type = cls._normalize_token(evidence_type)
        section_token = str(section or "").strip().lower()
        if field_name in PROVENANCE_FIELDS or any(
            marker in section_token
            for marker in ("provenance", "source", "provider context")
        ):
            return "PROVENANCE_CONTEXT"
        if field_name in FIELD_SCOPE_DIMENSIONS:
            return "SCOPE_CONTEXT"
        if normalized_type == "HISTORY":
            return "COVERAGE_CONTEXT"
        if normalized_type == "CUSTOM" and field_name in PROVIDER_REPORTED_METRIC_FIELDS:
            return "PROVIDER_REPORTED_METRIC"
        if field_name.endswith("_id") and any(
            marker in section_token
            for marker in ("identity", "relationship", "account")
        ):
            return "IDENTITY_OR_LINKAGE"
        return "DOMAIN_FACT"

    @classmethod
    def _map_evidence_details(
        cls,
        *,
        obj: Any,
        claim_type: ClaimType,
        evidence_type: str,
        matches: Sequence[EvidenceRequirement],
        custom_surface: str | None,
    ) -> tuple[tuple[Mapping[str, Any], ...], dict[str, Any]]:
        contracts = cls._detail_contracts_for(
            evidence_type=evidence_type,
            custom_surface=custom_surface,
        )
        matched_keys = tuple(sorted({cls._requirement_key(req) for req in matches}))
        detail_rows: list[Mapping[str, Any]] = []
        counts = {
            "field_total": 0,
            "field_present": 0,
            "field_not_provided": 0,
            "field_not_observed": 0,
            "field_not_applicable": 0,
            "field_unknown": 0,
            "domain_field_count": 0,
            "domain_field_present_count": 0,
            "scope_field_count": 0,
            "scope_field_present_count": 0,
            "coverage_field_count": 0,
            "coverage_field_present_count": 0,
            "provenance_field_count": 0,
            "provenance_field_present_count": 0,
            "provider_reported_metric_count": 0,
            "provider_reported_metric_present_count": 0,
            "declared_missing_required_field_count": 0,
        }
        declared_missing = cls._declared_missing_fields(obj)
        declared_missing_set = set(declared_missing)

        for section, fields in contracts:
            for field_name in fields:
                detail_class = cls._field_detail_class(
                    evidence_type=evidence_type,
                    section=section,
                    field_name=field_name,
                )
                state = cls._field_state(obj, field_name)
                scope_dimension = FIELD_SCOPE_DIMENSIONS.get(field_name)
                present = state == "PRESENT"
                counts["field_total"] += 1
                if present:
                    counts["field_present"] += 1
                elif state == "NOT_PROVIDED":
                    counts["field_not_provided"] += 1
                elif state == "NOT_OBSERVED":
                    counts["field_not_observed"] += 1
                elif state == "NOT_APPLICABLE":
                    counts["field_not_applicable"] += 1
                else:
                    counts["field_unknown"] += 1
                if field_name in declared_missing_set:
                    counts["declared_missing_required_field_count"] += 1

                if detail_class == "PROVENANCE_CONTEXT":
                    counts["provenance_field_count"] += 1
                    if present:
                        counts["provenance_field_present_count"] += 1
                elif detail_class == "SCOPE_CONTEXT":
                    counts["scope_field_count"] += 1
                    if present:
                        counts["scope_field_present_count"] += 1
                elif detail_class == "COVERAGE_CONTEXT":
                    counts["coverage_field_count"] += 1
                    if present:
                        counts["coverage_field_present_count"] += 1
                elif detail_class == "PROVIDER_REPORTED_METRIC":
                    counts["provider_reported_metric_count"] += 1
                    if present:
                        counts["provider_reported_metric_present_count"] += 1
                else:
                    counts["domain_field_count"] += 1
                    if present:
                        counts["domain_field_present_count"] += 1

                requirement_keys = matched_keys
                if detail_class in {"PROVENANCE_CONTEXT", "SCOPE_CONTEXT", "COVERAGE_CONTEXT"}:
                    requirement_keys = ()

                detail_rows.append(
                    {
                        "section": section,
                        "field": field_name,
                        "detail_class": detail_class,
                        "scope_dimension": scope_dimension,
                        "state": state,
                        "observed": present,
                        "satisfies_requirement": bool(requirement_keys),
                        "matched_requirement_keys": requirement_keys,
                        "claim_type": claim_type.value,
                    }
                )

        # Keep the evidence record lightweight: retain the full field contract
        # only on the in-memory eligibility record, while this summary is what
        # downstream Plane-B snapshot metadata consumes.
        detail_summary = {
            **counts,
            "contract_field_count": sum(len(fields) for _, fields in contracts),
            "contract_sections": tuple(section for section, _ in contracts),
            "declared_missing_required_fields": tuple(sorted(declared_missing)),
            "field_coverage_ratio": (
                counts["field_present"] / counts["field_total"]
                if counts["field_total"]
                else None
            ),
            "domain_field_coverage_ratio": (
                (
                    (
                        counts["domain_field_present_count"]
                        + counts["provider_reported_metric_present_count"]
                    )
                    / max(
                        counts["domain_field_count"]
                        + counts["provider_reported_metric_count"],
                        1,
                    )
                )
                if (counts["domain_field_count"] or counts["provider_reported_metric_count"])
                else None
            ),
            "mapping_contract_version": CANONICAL_EVIDENCE_CONTRACT_VERSION,
        }
        return tuple(detail_rows), detail_summary

    @classmethod
    def _field_state(cls, obj: Any, field_name: str) -> str:
        """Classify field availability without turning absence into a false value."""
        assessment = cls._first_value(obj, "evidence_completeness")
        if isinstance(assessment, Mapping):
            for container_name in ("field_states", "states", "fields"):
                container = assessment.get(container_name)
                if isinstance(container, Mapping) and field_name in container:
                    value = container[field_name]
                    if isinstance(value, Mapping):
                        state = value.get("state") or value.get("status")
                    else:
                        state = value
                    if state is not None:
                        return cls._normalize_field_state(state)
            for key, state_name in (
                ("missing_required_fields", "NOT_PROVIDED"),
                ("missing_conditional_fields", "NOT_PROVIDED"),
                ("not_applicable_fields", "NOT_APPLICABLE"),
                ("not_observed_fields", "NOT_OBSERVED"),
                ("unknown_fields", "UNKNOWN"),
                ("present_fields", "PRESENT"),
            ):
                values = assessment.get(key)
                if isinstance(values, (list, tuple, set)) and field_name in values:
                    return state_name

        found = cls._field_exists(obj, field_name)
        if not found:
            return "NOT_OBSERVED"
        value = cls._first_value(obj, field_name)
        return "PRESENT" if value is not None else "NOT_PROVIDED"

    @staticmethod
    def _normalize_field_state(value: Any) -> str:
        token = str(getattr(value, "value", value) or "").strip().upper().replace("-", "_").replace(" ", "_")
        if token in {"PRESENT", "OBSERVED", "AVAILABLE", "PROVIDED"}:
            return "PRESENT"
        if token in {"MISSING", "NOT_PROVIDED", "ABSENT"}:
            return "NOT_PROVIDED"
        if token in {"NOT_APPLICABLE", "N_A", "NA"}:
            return "NOT_APPLICABLE"
        if token in {"NOT_OBSERVED", "UNOBSERVED"}:
            return "NOT_OBSERVED"
        if token in {"UNKNOWN", "UNRESOLVED"}:
            return "UNKNOWN"
        return token or "UNKNOWN"

    @classmethod
    def _field_exists(cls, obj: Any, field_name: str) -> bool:
        containers = (
            obj,
            cls._field(obj, "canonical_payload"),
            cls._field(obj, "raw_payload"),
            cls._field(obj, "provenance_payload"),
            cls._field(obj, "provenance"),
            cls._field(obj, "metadata"),
            cls._field(obj, "custom_fields"),
        )
        for container in containers:
            if isinstance(container, Mapping) and field_name in container:
                return True
            if container is not None and not isinstance(container, Mapping) and hasattr(container, field_name):
                return True
        return False

    @classmethod
    def _declared_missing_fields(cls, obj: Any) -> tuple[str, ...]:
        assessment = cls._first_value(obj, "evidence_completeness")
        if not isinstance(assessment, Mapping):
            return ()
        values: list[str] = []
        for key in ("missing_required_fields", "missing_conditional_fields"):
            raw = assessment.get(key)
            if isinstance(raw, (list, tuple, set)):
                values.extend(str(value) for value in raw)
        return tuple(dict.fromkeys(values))

    @classmethod
    def _conflict_state(cls, obj: Any) -> str:
        for container_name in ("reconciliation", "quality", "integrity", "metadata"):
            container = cls._field(obj, container_name)
            if not isinstance(container, Mapping):
                continue
            value = None
            for key in (
                "conflict_state",
                "reconciliation_state",
                "reconciliation_status",
                "conflict",
            ):
                if key in container:
                    value = container[key]
                    break
            if isinstance(value, bool):
                return "CONFLICT" if value else "CLEAR"
            if value is not None:
                token = cls._normalize_token(value)
                if token in {"CONFLICT", "CONFLICTED", "MISMATCH", "INCONSISTENT"}:
                    return "CONFLICT"
                if token in {"CLEAR", "RECONCILED", "MATCHED", "CONSISTENT"}:
                    return "CLEAR"
        return "UNKNOWN"


    def _scope_exclusion_reason(self, obj: Any, scope: ClaimScope) -> str | None:
        # External/IEAN evidence can be submitted after the governed claim
        # period while explicitly describing the historical evidence period it
        # covers. A submission timestamp is therefore not the evidence-period
        # timestamp when a governed coverage interval is present.
        evidence_period_start, evidence_period_end, has_explicit_period = (
            self._evidence_coverage_interval(obj)
        )

        if has_explicit_period:
            if scope.period_start is not None and evidence_period_end is not None:
                comparison = self._compare_time(evidence_period_end, scope.period_start)
                if comparison is None:
                    return "EVIDENCE_PERIOD_UNRESOLVED"
                if comparison < 0:
                    return "OUTSIDE_TEMPORAL_SCOPE"

            if scope.period_end is not None and evidence_period_start is not None:
                comparison = self._compare_time(evidence_period_start, scope.period_end)
                if comparison is None:
                    return "EVIDENCE_PERIOD_UNRESOLVED"
                if comparison > 0:
                    return "OUTSIDE_TEMPORAL_SCOPE"
        else:
            timestamp = self._timestamp(obj)
            if scope.period_start is not None:
                comparison = self._compare_time(timestamp, scope.period_start)
                if comparison is None:
                    return "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE"
                if comparison < 0:
                    return "OUTSIDE_TEMPORAL_SCOPE"
            if scope.period_end is not None:
                comparison = self._compare_time(timestamp, scope.period_end)
                if comparison is None:
                    return "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE"
                if comparison > 0:
                    return "OUTSIDE_TEMPORAL_SCOPE"

        scoped_values = (
            ("member_ids", ("member_id",), "OUTSIDE_MEMBER_SCOPE"),
            (
                "account_ids",
                (
                    "account_id",
                    "account",
                    "provider_account_id",
                    "broker_account_id",
                    "account_number",
                ),
                "OUTSIDE_ACCOUNT_SCOPE",
            ),
            ("symbols", ("symbol", "asset", "instrument"), "OUTSIDE_SYMBOL_SCOPE"),
            ("strategies", ("strategy_tag", "strategy", "strategy_name"), "OUTSIDE_STRATEGY_SCOPE"),
            ("currencies", ("currency", "quote_currency", "base_currency"), "OUTSIDE_CURRENCY_SCOPE"),
            ("jurisdictions", ("jurisdiction", "country", "region"), "OUTSIDE_JURISDICTION_SCOPE"),
        )
        for scope_name, names, outside_reason in scoped_values:
            allowed = tuple(getattr(scope, scope_name, ()) or ())
            if not allowed:
                continue
            value = self._first_value(obj, *names)
            if value is None:
                return "SCOPE_BOUNDARY_UNRESOLVED"
            normalized_allowed = {self._normalize_scope_token(v) for v in allowed}
            if self._normalize_scope_token(value) not in normalized_allowed:
                return outside_reason
        return None

    @classmethod
    def _normalize_registry_context(cls, registry_context: Any) -> dict[str, Any]:
        if registry_context is None:
            raise EvidenceEligibilityError("Evidence Registry context cannot be None.")
        if isinstance(registry_context, Mapping):
            envelope = dict(registry_context)
        else:
            envelope = {
                "evidence": getattr(registry_context, "evidence", None),
                "metadata": getattr(registry_context, "metadata", {}),
                "source_snapshot_id": getattr(registry_context, "source_snapshot_id", None),
            }
        evidence = envelope.get("evidence")
        if not isinstance(evidence, Mapping):
            raise EvidenceEligibilityError(
                "Evidence Registry context must provide an 'evidence' mapping."
            )

        # Normalize collection keys at the Registry → eligibility boundary.
        # Direct Financial Registry classes DEPOSIT / WITHDRAWAL must remain
        # distinct collections; they must not collapse into the broader
        # CASH_TRANSFER / FUNDING_EVENT semantic collections. Merge aliases
        # deterministically when both singular and plural forms are supplied.
        normalized_evidence: dict[str, list[Any]] = {}
        for key, values in evidence.items():
            raw_key = cls._normalize_token(key).lower()
            collection_key = SEMANTIC_COLLECTION_ALIASES.get(raw_key, raw_key)
            bucket = normalized_evidence.setdefault(collection_key, [])
            bucket.extend(tuple(values or ()))

        envelope["evidence"] = {
            key: tuple(values) for key, values in normalized_evidence.items()
        }
        envelope["metadata"] = dict(envelope.get("metadata") or {})
        return envelope

    @classmethod
    def _first_value(cls, obj: Any, *names: str) -> Any:
        # Direct object/mapping fields first.
        for name in names:
            value = cls._field(obj, name)
            if value is not None:
                return value

        # Canonical nested containers used by Registry evidence objects.
        containers = ["identity", "provenance", "metadata", "provider", "canonical_payload", "provenance_payload", "raw_payload"]
        for container_name in containers:
            container = cls._field(obj, container_name)
            if container is None:
                continue
            for name in names:
                value = cls._field(container, name)
                if value is not None:
                    return value
        return None

    @staticmethod
    def _field(obj: Any, name: str, default: Any = None) -> Any:
        if isinstance(obj, Mapping):
            return obj.get(name, default)
        return getattr(obj, name, default)

    @classmethod
    def _evidence_id(cls, obj: Any, collection_key: str) -> str:
        value = cls._first_value(obj, "evidence_id", "canonical_evidence_id", "id", "object_id")
        return str(value) if value is not None else f"{collection_key}:{id(obj)}"

    @classmethod
    def _evidence_type(cls, obj: Any) -> str:
        value = cls._first_value(obj, "evidence_type", "type", "kind")
        return cls._normalize_token(value)

    @classmethod
    def _origin(cls, obj: Any) -> str:
        value = cls._first_value(obj, "origin", "evidence_origin")
        if isinstance(value, EvidenceOrigin):
            return value.value
        return cls._normalize_token(value) or "UNKNOWN"

    @classmethod
    def _source_engine(cls, obj: Any) -> str:
        value = cls._first_value(obj, "source_engine", "engine", "source_system", "origin_engine")
        if value is None:
            # Registry adapters sometimes store the engine under explicit metadata.
            value = cls._first_value(obj, "source_engine_name", "source_provider_engine")
        return cls._normalize_token(value)

    @classmethod
    def _evidence_coverage_interval(
        cls,
        obj: Any,
    ) -> tuple[datetime | None, datetime | None, bool]:
        """Return an explicitly declared evidence-coverage interval.

        IEAN carries ``iean_period_start`` / ``iean_period_end`` because the
        evidence may be submitted after the historical claim window. Those
        fields describe the period the assertion covers; ``timestamp`` or
        ``iean_submitted_at`` describes acquisition/submission time instead.
        """

        start_value = cls._first_value(
            obj,
            "evidence_period_start",
            "iean_period_start",
            "coverage_period_start",
            "period_start",
        )
        end_value = cls._first_value(
            obj,
            "evidence_period_end",
            "iean_period_end",
            "coverage_period_end",
            "period_end",
        )

        explicit = start_value is not None or end_value is not None
        if not explicit:
            return None, None, False

        return (
            cls._parse_temporal_value(start_value),
            cls._parse_temporal_value(end_value),
            True,
        )

    @staticmethod
    def _parse_temporal_value(value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None
            try:
                if len(text) == 10:
                    from datetime import date, time
                    return datetime.combine(
                        date.fromisoformat(text),
                        time.min,
                    )
                return datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return None
        return None

    @classmethod
    def _timestamp(cls, obj: Any) -> datetime | None:
        value = cls._first_value(
            obj,
            "timestamp", "event_time", "trade_time", "execution_time", "deal_time",
            "opened_at", "closed_at", "created_at", "occurred_at", "snapshot_time",
            "recorded_at", "updated_at", "as_of", "synchronized_at", "captured_at",
        )
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None
        return None

    @staticmethod
    def _compare_time(actual: datetime | None, boundary: Any) -> int | None:
        if actual is None:
            return None
        if isinstance(boundary, datetime):
            expected = boundary
            # Avoid inventing a timezone for mixed aware/naive datetime values.
            if (actual.tzinfo is None) != (expected.tzinfo is None):
                return None
            return (actual > expected) - (actual < expected)

        if isinstance(boundary, str):
            text = boundary.strip()
            # Claim temporal boundaries are commonly persisted as calendar
            # dates (YYYY-MM-DD). Comparing at the date level is deterministic
            # and does not invent a timezone.
            if len(text) == 10:
                try:
                    from datetime import date
                    expected_date = date.fromisoformat(text)
                except ValueError:
                    expected_date = None
                if expected_date is not None:
                    return (actual.date() > expected_date) - (actual.date() < expected_date)
            try:
                expected = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return None
            if (actual.tzinfo is None) != (expected.tzinfo is None):
                return None
            return (actual > expected) - (actual < expected)

        return None

    @classmethod
    def _requirement_key(cls, requirement: EvidenceRequirement) -> str:
        return canonical_evidence_type(
            cls._normalize_token(getattr(requirement, "evidence_type", ""))
        )

    @classmethod
    def _level(cls, requirement: EvidenceRequirement) -> str:
        value = getattr(requirement, "level", "")
        return cls._normalize_token(getattr(value, "value", value))

    @classmethod
    def _role(cls, requirement: EvidenceRequirement) -> str:
        value = getattr(requirement, "role", "")
        return cls._normalize_token(getattr(value, "value", value))

    @classmethod
    def _semantic_collection_key(
        cls,
        *,
        collection_key: str,
        evidence_type: str | None,
        obj: Any | None = None,
    ) -> str:
        # Resolve the raw Evidence Explorer/Registry type into the frozen
        # provider-neutral semantic collection before exposing claim-scoped
        # evidence. Direct Financial DEPOSIT / WITHDRAWAL are intentionally
        # handled before their broader semantic families so they remain
        # addressable as first-class claim requirements.
        raw_candidates: list[Any] = []
        if evidence_type:
            raw_candidates.append(evidence_type)
        if obj is not None:
            surface = cls._custom_surface(obj)
            if surface:
                raw_candidates.append(surface)
        raw_candidates.append(collection_key)

        for candidate in raw_candidates:
            if candidate is None:
                continue
            normalized = cls._normalize_token(candidate)
            if not normalized:
                continue

            normalized_lower = normalized.lower()
            direct_collection = SEMANTIC_COLLECTION_ALIASES.get(normalized_lower)
            if normalized_lower in {"deposit", "deposits", "withdrawal", "withdrawals"}:
                return direct_collection or normalized_lower

            semantic_candidates = semantic_types_for_evidence_type(normalized)
            for semantic in semantic_candidates:
                semantic_key = str(getattr(semantic, "value", semantic)).strip().lower()
                if semantic_key in {"deposit", "deposits", "withdrawal", "withdrawals"}:
                    return SEMANTIC_COLLECTION_ALIASES.get(semantic_key, semantic_key)

            if direct_collection:
                return direct_collection

            # storage_collection_key is the canonical compatibility fallback
            # for registry-native semantic collection names.
            return storage_collection_key(normalized)

        return storage_collection_key(collection_key)

    @staticmethod
    def _normalize_token(value: Any) -> str:
        if value is None:
            return ""
        raw = getattr(value, "value", value)
        text = str(raw).strip().upper().replace("-", "_").replace(" ", "_")
        if "." in text:
            text = text.rsplit(".", 1)[-1]
        return text

    @classmethod
    def _normalize_scope_token(cls, value: Any) -> str:
        return cls._normalize_token(value)

    @staticmethod
    def _scope_metadata(scope: ClaimScope) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for name in (
            "period_start", "period_end", "entity_ids", "account_ids", "member_ids",
            "asset_classes", "symbols", "strategies", "currencies", "jurisdictions",
            "aggregation_level", "source_ids",
        ):
            value = getattr(scope, name, None)
            if isinstance(value, datetime):
                value = value.isoformat()
            elif isinstance(value, tuple):
                value = list(value)
            values[name] = value
        return values


__all__ = [
    "ClaimEvidenceEligibilityResolver",
    "ClaimEvidenceEligibilityResult",
    "EvidenceEligibilityError",
    "EvidenceEligibilityRecord",
]
