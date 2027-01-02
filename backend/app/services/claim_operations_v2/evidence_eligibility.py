"""TTL V2 claim-scoped evidence eligibility.

This module classifies already-materialized Evidence Registry objects against the
canonical claim evidence matrix. It supports claim-scoped Governance evidence
collections as well as acquisition evidence, including conditional activation of
source-originated Governance audit-event obligations. It never acquires,
registers, reconciles, or computes financial/trading/verification truth.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
import calendar
import hashlib
import math
from typing import Any, Callable, Mapping, Sequence

from app.services.source_native_contract_v2 import (
    CONTRACT_VERSION,
    DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG,
    MappingRule,
    SourceNativeMappingCatalog,
    describe_source_metric,
    describe_source_native_record,
    resolve_mapping,
)
from app.services.source_environment import normalize_source_environment

from .evidence_taxonomy import (
    canonical_evidence_type,
    semantic_types_for_evidence_type,
    storage_collection_key,
)

from .models import (
    CLAIM_EVIDENCE_MATRIX,
    CANONICAL_EVIDENCE_CONTRACT_VERSION,
    AuthorityRequirement,
    ClaimScope,
    ClaimType,
    EvidenceOrigin,
    EvidenceRequirement,
    EvidenceRequirementLevel,
    EvidenceRequirementProfile,
    EvidenceRole,
    normalize_lifecycle_requirement_profile,
    is_lifecycle_required_requirement,
)
from .requirement_metric_alternative_policy import (
    catalog_rule_matches_candidate,
    resolve_requirement_metric_keys,
)
from .source_metric_intelligence import (
    _metric_period_covered,
    source_metric_keys_for_claim,
)

TEMPORAL_SCOPE_SEMANTICS_VERSION = "TTL-TEMPORAL-SCOPE-SEMANTICS-V1"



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


# Explicit aliases for server-canonical payloads. This is deliberately
# type-bounded: Claim Operations may read semantic facts from the canonical
# acquisition subcontracts without recursively trusting arbitrary raw source
# payloads or using those values to approve source-native mappings.
CANONICAL_PAYLOAD_FIELD_ALIASES: dict[str, dict[str, tuple[tuple[str, ...], ...]]] = {
    "DEAL": {
        "price": (
            ("execution", "entry_price"),
            ("execution", "execution_price"),
            ("metadata", "price"),
            ("metadata", "entry_price"),
            ("metadata", "execution_price"),
        ),
        "deal_time": (
            ("timing", "executed_at"),
            ("timing", "deal_time"),
            ("metadata", "deal_time"),
            ("metadata", "executed_at"),
            ("metadata", "timestamp"),
        ),
        "deal_id": (
            ("execution", "deal_id"),
            ("identity", "original_deal_id"),
            ("metadata", "deal_id"),
        ),
        "order_id": (
            ("execution", "order_id"),
            ("identity", "original_order_id"),
            ("metadata", "order_id"),
        ),
        "position_id": (
            ("execution", "position_id"),
            ("identity", "original_position_id"),
            ("metadata", "position_id"),
        ),
        "quantity": (
            ("execution", "volume"),
            ("metadata", "quantity"),
            ("metadata", "volume"),
        ),
        "side": (
            ("execution", "side"),
            ("metadata", "side"),
        ),
        "symbol": (
            ("instrument", "symbol"),
            ("metadata", "symbol"),
        ),
    },
    "ORDER": {
        "order_id": (
            ("identity", "original_order_id"),
            ("order", "order_id"),
            ("metadata", "order_id"),
        ),
        "client_order_id": (
            ("order", "client_order_id"),
            ("metadata", "client_order_id"),
        ),
        "quantity": (
            ("order", "quantity"),
            ("order", "volume"),
            ("metadata", "quantity"),
        ),
        "filled_quantity": (
            ("order", "filled_quantity"),
            ("metadata", "filled_quantity"),
        ),
        "remaining_quantity": (
            ("order", "remaining_quantity"),
            ("metadata", "remaining_quantity"),
        ),
        "created_at": (
            ("timing", "created_at"),
            ("metadata", "created_at"),
        ),
        "updated_at": (
            ("timing", "modified_at"),
            ("metadata", "updated_at"),
        ),
        "symbol": (
            ("instrument", "symbol"),
            ("metadata", "symbol"),
        ),
        "side": (
            ("order", "side"),
            ("metadata", "side"),
        ),
    },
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
    "entity_id": "entity", "user_id": "entity", "fund_id": "entity",
    "portfolio_id": "account", "account_id": "account", "account_number": "account",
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


EVIDENCE_FIELD_CONTRACTS.update({
    "INSTITUTIONAL_SOURCE_RECORD": (
        ("Identity", ("institutional_source_record_id", "institutional_source_record_type", "institutional_source_system_id", "institutional_source_connection_id")),
        ("Institutional scope", ("entity_id", "fund_id", "strategy_id", "portfolio_id", "account_id", "currency", "institutional_source_scope")),
        ("Risk / source-native fields", ("risk_limit_id", "breach_id", "exposure", "gross_exposure", "net_exposure", "var_99_1d", "stress_loss", "limit_value", "breach_value")),
        ("Provenance", ("psc_id", "source_node_id", "institutional_profile_id", "source_schema_version", "raw_payload_hash", "institutional_source_fields")),
    ),
    "SOURCE_METRIC": (
        ("Metric identity", ("source_metric_key", "source_metric_id", "source_metric_producer", "source_metric_producer_version")),
        ("Value and measurement", ("source_metric_value", "source_metric_unit", "source_metric_currency", "source_metric_precision", "source_metric_granularity", "source_metric_period_start", "source_metric_period_end", "source_metric_reported_at")),
        ("Method and inputs", ("source_metric_methodology_name", "source_metric_methodology_version", "source_metric_methodology_reference", "source_metric_input_basis", "source_metric_input_evidence_refs", "source_metric_source_input_refs", "source_metric_limitations")),
        ("Provenance", ("psc_id", "source_node_id", "institutional_profile_id", "institutional_source_system_id", "institutional_source_connection_id", "source_schema_version", "source_native_payload_hash")),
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
        # ``eligible_evidence`` also exposes semantic aliases such as the DD
        # EVIDENCE_RECORD reference. Those aliases are requirement views of an
        # existing Registry object, not additional evidence objects.
        return int(self.counts.get("eligible", sum(len(items) for items in self.eligible_evidence.values())))

    @property
    def excluded_count(self) -> int:
        return int(self.counts.get("mapped_excluded", sum(len(items) for items in self.excluded_evidence.values())))

    @property
    def mapped_count(self) -> int:
        return int(self.counts.get("mapped", sum(len(items) for items in self.claim_evidence.values())))

    def without_detail_payloads(self) -> "ClaimEvidenceEligibilityResult":
        """Drop transient Registry object references after eligibility is finalized.

        Canonical decisions, evidence counts, requirements, matched keys,
        missing requirements and resolver metadata remain unchanged. Only
        per-record detail collections are omitted after their consumers finish.
        """
        return replace(
            self,
            records=(),
            eligible_evidence={},
            excluded_evidence={},
            claim_evidence={},
        )


class ClaimEvidenceEligibilityResolver:
    """Resolve canonical claim-scoped evidence without silently broadening scope."""

    def __init__(
        self,
        *,
        evidence_matrix: Mapping[ClaimType, Sequence[EvidenceRequirement]] | None = None,
        source_native_mapping_rules: Sequence[MappingRule] = (),
        source_native_mapping_catalog: SourceNativeMappingCatalog | None = None,
    ) -> None:
        self._matrix = evidence_matrix or CLAIM_EVIDENCE_MATRIX
        self.source_native_mapping_catalog = source_native_mapping_catalog or (
            SourceNativeMappingCatalog(rules=tuple(source_native_mapping_rules))
            if source_native_mapping_rules else DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG
        )
        self._source_native_mapping_rules = self.source_native_mapping_catalog.rules

    def resolve(
        self,
        *,
        claim_type: ClaimType,
        scope: ClaimScope,
        registry_context: Any,
        requirement_profile: Any | None = None,
        temporal_scope: Mapping[str, Any] | None = None,
        progress_callback: Callable[[Mapping[str, Any]], None] | None = None,
        release_unmapped_evidence: bool = False,
        retain_detail_payloads: bool = True,
        retain_record_details: bool = True,
    ) -> ClaimEvidenceEligibilityResult:
        """Resolve already-registered evidence to a claim and its detail contract.

        The resolver is deliberately read-only. It never acquires evidence, queries
        providers, or recalculates domain analytics. It performs four deterministic
        operations: semantic normalization, claim/scope matching, field-detail
        mapping, and availability/limitation reporting.
        """
        requirements, active_source_native_rules, requirement_profile_id = (
            self._requirements_for_claim_scope(
                claim_type=claim_type,
                scope=scope,
                requirement_profile=requirement_profile,
            )
        )
        if not requirements:
            raise EvidenceEligibilityError(
                f"No canonical evidence requirements exist for {claim_type.value}."
            )

        envelope = self._normalize_registry_context(registry_context)
        evidence_map = envelope["evidence"]
        if release_unmapped_evidence and isinstance(registry_context, dict):
            # The background executor owns this request-scoped envelope. Point
            # the original context at the normalized collections so drained
            # references are actually released even when aliases were merged.
            registry_context["evidence"] = evidence_map
        normalized_temporal_scope = (
            dict(temporal_scope) if isinstance(temporal_scope, Mapping) else None
        )
        temporal_scope_summary = self._temporal_scope_summary(
            scope=scope,
            temporal_scope=normalized_temporal_scope,
        )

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

        # Due Diligence exposes a generic EVIDENCE_RECORD requirement alongside
        # the native semantic class of each Registry object. The generic row is
        # a requirement-level alias of the same canonical Registry object; it
        # must not be independently re-evaluated with weaker/different temporal
        # or source rules. Its eligibility may be inherited only from the exact
        # native Registry object after that object independently passed the
        # existing claim requirement, scope, source and conflict checks.
        dd_evidence_record_requirement = None
        if claim_type is ClaimType.DUE_DILIGENCE:
            dd_evidence_record_requirement = next(
                (
                    requirement for requirement in requirements
                    if self._requirement_key(requirement) == canonical_evidence_type("EVIDENCE_RECORD")
                    and self._normalize_token(
                        getattr(
                            getattr(requirement, "origin", None),
                            "value",
                            getattr(requirement, "origin", ""),
                        )
                    ) == "REGISTRY_DERIVED"
                    and is_lifecycle_required_requirement(requirement)
                ),
                None,
            )

        # Key native objects by both workspace and canonical Registry identity.
        # Registry IDs are stable within a workspace; workspace binding prevents
        # an identically named ID in another tenant from ever being reused.
        eligible_native_registry_objects: dict[tuple[str, str], dict[str, Any]] = {}
        eligible_native_workspaces_by_identity: dict[str, set[str]] = {}
        projection_alias_diagnostics: dict[str, Any] = {
            "enabled": dd_evidence_record_requirement is not None,
            "projection_wrappers_seen": 0,
            "eligible_native_registry_objects_seen": 0,
            "eligible_native_registry_objects_indexed": 0,
            "eligible_aliases_created": 0,
            "wrappers_without_eligible_native_match": 0,
            "workspace_mismatch_rejections": 0,
            "registry_type_mismatch_rejections": 0,
            "identity_unresolved_rejections": 0,
            "eligible_native_registry_objects_without_identity": 0,
            "eligible_native_registry_objects_without_workspace": 0,
            "eligible_native_registry_objects_without_projection": 0,
            "projection_native_identity_intersections": 0,
            "eligible_non_registry_objects_ignored": 0,
            "ambiguous_identity_matches": 0,
            "native_registry_identity_field_counts": {},
            "projection_identity_field_counts": {},
            "identity_match_field_pairs": {},
            "native_identity_fingerprint_samples": [],
            "projection_identity_fingerprint_samples": [],
            "identity_fingerprint_intersections": [],
            "native_registry_origin_counts": {},
            "native_registry_source_engine_counts": {},
            "eligibility_basis": "EXACT_CANONICAL_REGISTRY_ID_WORKSPACE_AND_TYPE_AFTER_NATIVE_ELIGIBILITY",
        }

        # Index every explicit canonical Registry identity exposed by the
        # projection. A native object may carry both canonical_evidence_id and
        # a legacy registry_evidence_id; do not let one non-canonical alias hide
        # the shared canonical ID. Generic evidence_id/id are fallbacks only
        # when neither canonical Registry field is available.
        projection_wrapper_ids: set[str] = set()
        projection_identity_field_counts = projection_alias_diagnostics["projection_identity_field_counts"]
        total_evidence_items = sum(len(objects or ()) for objects in evidence_map.values())
        if claim_type is ClaimType.DUE_DILIGENCE:
            # Due Diligence requires a two-pass identity join so native objects
            # are assessed before EVIDENCE_RECORD wrappers. Preserve that path.
            evidence_items: Sequence[tuple[str, Any, bool]] = []
            evidence_items = []
            for collection_key, objects in evidence_map.items():
                for obj in objects:
                    is_projection_wrapper = self._is_due_diligence_registry_projection(
                        obj, claim_type=claim_type
                    )
                    if is_projection_wrapper:
                        projection_alias_diagnostics["projection_wrappers_seen"] += 1
                        for identity_field, projection_identity in self._registry_identity_candidates_for_alias(obj):
                            projection_wrapper_ids.add(projection_identity)
                            projection_identity_field_counts[identity_field] = (
                                projection_identity_field_counts.get(identity_field, 0) + 1
                            )
                            if len(projection_alias_diagnostics["projection_identity_fingerprint_samples"]) < 5:
                                projection_alias_diagnostics["projection_identity_fingerprint_samples"].append({
                                    "field": identity_field,
                                    "fingerprint": hashlib.sha256(projection_identity.encode("utf-8")).hexdigest()[:12],
                                    "length": len(projection_identity),
                                })
                    evidence_items.append((collection_key, obj, is_projection_wrapper))
            evidence_items.sort(key=lambda item: item[2])
        else:
            release_current_object = [False]

            def iter_registry_evidence_items():
                for collection_key, objects in evidence_map.items():
                    if release_unmapped_evidence and isinstance(objects, list):
                        # Eligibility determines whether the raw Registry object
                        # remains needed by later claim-specific projections. The
                        # loop sets release_current_object after matching; mapped
                        # and mapped-but-excluded objects remain in this context.
                        for index in range(len(objects)):
                            obj = objects[index]
                            if obj is None:
                                continue
                            release_current_object[0] = False
                            try:
                                yield collection_key, obj, False
                            finally:
                                if not release_current_object[0]:
                                    objects[index] = None
                                release_current_object[0] = False
                    else:
                        for obj in objects:
                            yield collection_key, obj, False
            evidence_items = iter_registry_evidence_items()

        indexed_native_registry_object_ids: set[str] = set()
        processed_evidence_items = 0
        evaluated_evidence_representation_count = 0
        population_registered_count = 0
        population_mapped_count = 0
        population_eligible_count = 0
        source_native_decisions: list[dict[str, Any]] = []
        temporal_exclusion_counts: dict[str, int] = {}
        temporal_exclusion_samples: list[dict[str, Any]] = []
        record_match_counts: dict[str, int] = {}
        temporal_reason_codes = {
            "AFTER_AS_OF_DATE",
            "REGISTERED_AFTER_AS_OF_DATE",
            "REGISTRY_AVAILABILITY_TIME_UNRESOLVED",
            "TIMESTAMP_REQUIRED_FOR_AS_OF_SCOPE",
            "VALIDITY_INTERVAL_UNRESOLVED",
            "NOT_YET_EFFECTIVE_AS_OF_DATE",
            "EXPIRED_BEFORE_AS_OF_DATE",
            "EVIDENCE_PERIOD_UNRESOLVED",
            "EVIDENCE_PERIOD_INVALID_ORDER",
            "EVIDENCE_PERIOD_AFTER_AS_OF_DATE",
            "EVIDENCE_PERIOD_EXTENDS_BEYOND_AS_OF_DATE",
            "LOOKBACK_WINDOW_UNRESOLVED",
            "SOURCE_METRIC_PERIOD_UNRESOLVED",
            "SOURCE_METRIC_PERIOD_START_OUTSIDE_SCOPE",
            "SOURCE_METRIC_PERIOD_END_OUTSIDE_SCOPE",
            "SOURCE_METRIC_PERIOD_NOT_ESTABLISHED_FOR_AS_OF",
            "SOURCE_METRIC_PERIOD_AFTER_AS_OF_DATE",
            "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE",
            "OUTSIDE_TEMPORAL_SCOPE",
            "UNSUPPORTED_TEMPORAL_SCOPE_MODE",
        }

        for collection_key, obj, is_projection_wrapper in evidence_items:
                processed_evidence_items += 1
                if progress_callback is not None and processed_evidence_items % 128 == 0:
                    memory = None
                    try:
                        from .memory_telemetry import process_memory_snapshot
                        memory = process_memory_snapshot()
                    except Exception:
                        memory = None
                    message = (
                        f"Evidence Eligibility evaluating {processed_evidence_items} "
                        f"of {total_evidence_items} Registry records"
                    )
                    progress_percent = min(
                        24,
                        17 + int(7 * processed_evidence_items / max(total_evidence_items, 1)),
                    )
                    event = {
                        "status": "RUNNING",
                        "phase": "eligibility",
                        "progress_percent": progress_percent,
                        "stage_index": 4,
                        "stage_count": 13,
                        "stage": message,
                    }
                    if memory is not None:
                        event["memory"] = memory
                    try:
                        progress_callback(event)
                    except Exception:
                        pass
                    print(
                        "[UCS DEBUG][ELIGIBILITY][MEMORY_CHECKPOINT]",
                        {
                            "processed": processed_evidence_items,
                            "total": total_evidence_items,
                            "memory": memory,
                        },
                        flush=True,
                    )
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
                    # Preserve duplicate raw aliases in the request-scoped
                    # Registry context. Existing Financial/Transparency
                    # projections may still inspect those original collections;
                    # eligibility itself continues to count/evaluate one object.
                    if release_unmapped_evidence:
                        release_current_object[0] = True
                    continue
                seen_registry_objects.add(dedupe_key)

                wrapper_identity_candidates = (
                    self._registry_identity_candidates_for_alias(obj)
                    if is_projection_wrapper else ()
                )
                registry_identity = (
                    wrapper_identity_candidates[0][1]
                    if wrapper_identity_candidates else None
                )
                alias_source = None
                if is_projection_wrapper and not wrapper_identity_candidates:
                    projection_alias_diagnostics["identity_unresolved_rejections"] += 1
                if is_projection_wrapper and wrapper_identity_candidates:
                    wrapper_workspace = self._first_value(obj, "workspace_id")
                    if wrapper_workspace is None:
                        projection_alias_diagnostics["workspace_mismatch_rejections"] += 1
                    else:
                        matched_sources: dict[str, dict[str, Any]] = {}
                        matched_fields: set[str] = set()
                        for wrapper_identity_field, wrapper_identity in wrapper_identity_candidates:
                            candidate_source = eligible_native_registry_objects.get(
                                (str(wrapper_workspace), wrapper_identity)
                            )
                            if candidate_source is not None:
                                matched_sources[str(candidate_source.get("evidence_id"))] = candidate_source
                                matched_fields.add(wrapper_identity_field)
                        if len(matched_sources) == 1:
                            alias_source = next(iter(matched_sources.values()))
                            for wrapper_identity_field in matched_fields:
                                native_identity_field = str(alias_source.get("identity_field") or "UNKNOWN")
                                pair_key = f"{native_identity_field}->{wrapper_identity_field}"
                                pair_counts = projection_alias_diagnostics["identity_match_field_pairs"]
                                pair_counts[pair_key] = pair_counts.get(pair_key, 0) + 1
                        elif len(matched_sources) > 1:
                            # A wrapper which resolves to multiple native records
                            # is ambiguous and must not inherit eligibility.
                            projection_alias_diagnostics["ambiguous_identity_matches"] += 1
                        elif any(
                            eligible_native_workspaces_by_identity.get(identity)
                            for _field, identity in wrapper_identity_candidates
                        ):
                            if not any(
                                str(wrapper_workspace) in eligible_native_workspaces_by_identity.get(identity, set())
                                for _field, identity in wrapper_identity_candidates
                            ):
                                projection_alias_diagnostics["workspace_mismatch_rejections"] += 1
                    if alias_source is not None:
                        wrapper_registry_type = self._normalize_token(
                            self._first_value(obj, "registry_evidence_type")
                        )
                        native_registry_type = self._normalize_token(
                            alias_source.get("registry_evidence_type")
                        )
                        if (
                            not wrapper_registry_type
                            or not native_registry_type
                            or wrapper_registry_type != native_registry_type
                        ):
                            projection_alias_diagnostics["registry_type_mismatch_rejections"] += 1
                            alias_source = None

                if is_projection_wrapper and alias_source is not None and dd_evidence_record_requirement is not None:
                    # This is a semantic pointer to an already eligible native
                    # Registry object, not a second evidence assertion. It can
                    # satisfy only the generic EVIDENCE_RECORD requirement.
                    matches = (dd_evidence_record_requirement,)
                    base_record = self._evaluate_object(
                        obj=obj,
                        collection_key=collection_key,
                        scope=scope,
                        matches=matches,
                        claim_type=claim_type,
                        source_native_mapping_rules=active_source_native_rules,
                        temporal_scope=normalized_temporal_scope,
                        retain_detail_payloads=retain_detail_payloads,
                    )
                    alias_metadata = dict(base_record.metadata)
                    alias_metadata.update({
                        "registry_projection_wrapper": True,
                        "registry_projection_alias": True,
                        "registry_projection_alias_basis": "NATIVE_REGISTRY_OBJECT_PASSED_EXISTING_ELIGIBILITY",
                        "registry_evidence_id": registry_identity,
                        "native_evidence_id": alias_source["evidence_id"],
                        "native_evidence_type": alias_source["evidence_type"],
                        "native_evidence_origin": alias_source["origin"],
                        "native_matched_requirements": alias_source["matched_requirements"],
                        "native_eligibility_state": "ELIGIBLE",
                        "native_source_engine": alias_source.get("source_engine"),
                        "native_conflict_state": alias_source.get("conflict_state"),
                        "conflict_state": alias_source.get("conflict_state") or alias_metadata.get("conflict_state"),
                        "limitations": tuple(alias_source.get("limitations") or ()),
                    })
                    record = replace(
                        base_record,
                        eligible=True,
                        matched_requirements=(self._requirement_key(dd_evidence_record_requirement),),
                        excluded_reasons=(),
                        requirement_levels=(self._level(dd_evidence_record_requirement),),
                        roles=(self._role(dd_evidence_record_requirement),),
                        metadata=alias_metadata,
                    )
                    projection_alias_diagnostics["eligible_aliases_created"] += 1
                else:
                    matches = self._match_requirements(
                        obj,
                        requirements,
                        claim_type=claim_type,
                        claim_scope=scope,
                        source_native_mapping_rules=active_source_native_rules,
                        temporal_scope=normalized_temporal_scope,
                    )
                    record = self._evaluate_object(
                        obj=obj,
                        collection_key=collection_key,
                        scope=scope,
                        matches=matches,
                        claim_type=claim_type,
                        source_native_mapping_rules=active_source_native_rules,
                        temporal_scope=normalized_temporal_scope,
                        retain_detail_payloads=retain_detail_payloads,
                    )
                    if is_projection_wrapper:
                        wrapper_metadata = dict(record.metadata)
                        wrapper_metadata.update({
                            "registry_projection_wrapper": True,
                            "registry_projection_alias": False,
                            "registry_evidence_id": registry_identity,
                        })
                        record = replace(record, metadata=wrapper_metadata)
                        if dd_evidence_record_requirement is not None:
                            projection_alias_diagnostics["wrappers_without_eligible_native_match"] += 1

                evaluated_evidence_representation_count += 1
                record_match_keys = {
                    canonical_evidence_type(record.evidence_type),
                    *semantic_types_for_evidence_type(record.evidence_type or ""),
                    *(str(key).upper() for key in record.matched_requirements),
                }
                for match_key in record_match_keys:
                    if match_key:
                        record_match_counts[match_key] = (
                            record_match_counts.get(match_key, 0) + 1
                        )
                if not is_projection_wrapper:
                    population_registered_count += 1
                    if record.matched_requirements:
                        population_mapped_count += 1
                        if record.eligible:
                            population_eligible_count += 1

                descriptor = (
                    record.metadata.get("source_native_descriptor")
                    if isinstance(record.metadata, Mapping)
                    else None
                )
                if isinstance(descriptor, Mapping):
                    source_native_decisions.append({
                        "evidence_id": record.evidence_id,
                        "object_kind": descriptor.get("object_kind"),
                        "native_key": descriptor.get("native_key"),
                        "mapping_status": descriptor.get("mapping_status"),
                        "mapping_reason": descriptor.get("mapping_reason"),
                        "mapping_version": descriptor.get("mapping_version"),
                        "mapping_fingerprint": descriptor.get("mapping_fingerprint"),
                        "claim_requirement_match_basis": descriptor.get("claim_requirement_match_basis"),
                        "eligible": record.eligible,
                        "excluded_reasons": tuple(record.excluded_reasons),
                    })

                if not is_projection_wrapper:
                    for reason in record.excluded_reasons:
                        if reason in temporal_reason_codes:
                            temporal_exclusion_counts[reason] = (
                                temporal_exclusion_counts.get(reason, 0) + 1
                            )
                            if len(temporal_exclusion_samples) < 8:
                                temporal_exclusion_samples.append({
                                    "evidence_id": record.evidence_id,
                                    "evidence_type": record.evidence_type,
                                    "reason": reason,
                                })

                # The worker still needs every mapped row for conditional
                # requirement activation and per-requirement status. Unmapped
                # rows have already contributed to the complete aggregate
                # counters above and are not consumed downstream; retaining
                # their per-record metadata only duplicates the raw Registry
                # graph in the memory-constrained background path.
                record_metadata = record.metadata if isinstance(record.metadata, Mapping) else {}
                is_in_scope_source_metric_support = (
                    canonical_evidence_type(record.evidence_type) == "SOURCE_METRIC"
                    and record_metadata.get("source_metric_scope_eligible") is True
                )
                if (
                    retain_record_details
                    or record.matched_requirements
                    or claim_type is ClaimType.DUE_DILIGENCE
                    or is_in_scope_source_metric_support
                ):
                    # In-scope source metrics can be separately governed TVS
                    # support even when they do not map to an ordinary
                    # requirement, so keep those records on the worker path.
                    records.append(record)

                if (
                    claim_type is ClaimType.DUE_DILIGENCE
                    and not is_projection_wrapper
                    and record.eligible
                    and self._normalize_token(self._evidence_type(obj)) != "EVIDENCE_RECORD"
                ):
                    # Only source/Registry-native records can back the generic
                    # Registry EVIDENCE_RECORD requirement. CROSS_PILLAR claims
                    # and SUBSYSTEM_DERIVED outputs may also be eligible, but are
                    # not Registry objects and must never enter this identity map.
                    native_origin = self._normalize_token(self._origin(obj)) or "UNKNOWN"
                    if native_origin not in {"ACQUISITION", "REGISTRY_DERIVED"}:
                        projection_alias_diagnostics["eligible_non_registry_objects_ignored"] += 1
                    else:
                        native_registry_type_value = self._first_value(obj, "registry_evidence_type") or self._evidence_type(obj)
                        native_registry_type = self._normalize_token(native_registry_type_value)
                        native_identity_candidates = self._registry_identity_candidates_for_alias(obj)
                        native_workspace_id = self._first_value(obj, "workspace_id")
                        native_source_engine = self._source_engine(obj) or "UNKNOWN"
                        projection_alias_diagnostics["eligible_native_registry_objects_seen"] += 1
                        origin_counts = projection_alias_diagnostics["native_registry_origin_counts"]
                        origin_counts[native_origin] = origin_counts.get(native_origin, 0) + 1
                        source_engine_counts = projection_alias_diagnostics["native_registry_source_engine_counts"]
                        source_engine_counts[native_source_engine] = source_engine_counts.get(native_source_engine, 0) + 1
                        native_field_counts = projection_alias_diagnostics["native_registry_identity_field_counts"]
                        for identity_field, identity in native_identity_candidates:
                            native_field_counts[identity_field] = native_field_counts.get(identity_field, 0) + 1
                            if len(projection_alias_diagnostics["native_identity_fingerprint_samples"]) < 5:
                                projection_alias_diagnostics["native_identity_fingerprint_samples"].append({
                                    "field": identity_field,
                                    "fingerprint": hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12],
                                    "length": len(identity),
                                })

                        if not native_identity_candidates:
                            projection_alias_diagnostics["eligible_native_registry_objects_without_identity"] += 1
                        elif native_workspace_id is None:
                            projection_alias_diagnostics["eligible_native_registry_objects_without_workspace"] += 1
                        else:
                            native_workspace = str(native_workspace_id)
                            candidate_intersections = [
                                (identity_field, identity)
                                for identity_field, identity in native_identity_candidates
                                if identity in projection_wrapper_ids
                            ]
                            for _identity_field, identity in native_identity_candidates:
                                eligible_native_workspaces_by_identity.setdefault(identity, set()).add(native_workspace)

                            if candidate_intersections and native_registry_type:
                                projection_alias_diagnostics["projection_native_identity_intersections"] += 1
                                if len(projection_alias_diagnostics["identity_fingerprint_intersections"]) < 5:
                                    for identity_field, identity in candidate_intersections[:5]:
                                        projection_alias_diagnostics["identity_fingerprint_intersections"].append({
                                            "field": identity_field,
                                            "fingerprint": hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12],
                                            "length": len(identity),
                                        })
                                indexed_native_registry_object_ids.add(str(record.evidence_id))
                                native_payload = {
                                    "evidence_id": record.evidence_id,
                                    "evidence_type": record.evidence_type,
                                    "registry_evidence_type": native_registry_type,
                                    "origin": record.origin,
                                    "matched_requirements": record.matched_requirements,
                                    "workspace_id": native_workspace_id,
                                    "source_engine": record.source_engine,
                                    "conflict_state": record.metadata.get("conflict_state"),
                                    "limitations": tuple(record.metadata.get("limitations", ()) or ()),
                                }
                                # Index every explicit identity candidate which
                                # intersects the loader's wrapper population.
                                # This handles native records that expose a
                                # canonical ID plus a legacy Registry-ID alias.
                                for identity_field, identity in candidate_intersections:
                                    native_payload_for_identity = {
                                        **native_payload,
                                        "identity_field": identity_field,
                                    }
                                    eligible_native_registry_objects.setdefault(
                                        (native_workspace, identity),
                                        native_payload_for_identity,
                                    )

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
                            "source_adaptive_attribute_count": 0,
                            "source_adaptive_attribute_present_count": 0,
                            "display_only_source_attribute_count": 0,
                            "source_adaptive_attributes_withheld_for_scope": 0,
                            "declared_missing_required_field_count": 0,
                        },
                    )
                    aggregate["object_count"] += 1
                    for key in aggregate:
                        if key == "object_count":
                            continue
                        aggregate[key] += int(detail_summary.get(key, 0) or 0)

                if not is_projection_wrapper:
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

                # The source generator resumes only after this loop body exits.
                # Retain every object that matched a canonical requirement,
                # including mapped-but-excluded observations: later claim-specific
                # projections can still need their raw Registry fields.
                if release_unmapped_evidence and claim_type is not ClaimType.DUE_DILIGENCE:
                    release_current_object[0] = bool(matches)

        conditional_active_keys: set[str] = set()
        for requirement in requirements:
            if (
                is_lifecycle_required_requirement(requirement)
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
                is_lifecycle_required_requirement(req)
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
                is_lifecycle_required_requirement(requirement)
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

        # Class coverage is requirement-semantic, not a raw Registry type-name
        # intersection. A provider may represent a required concept as a raw
        # record or a source metric with a different native name; the governed
        # resolver has already recorded that relationship in requirement_status.
        status_by_requirement = {
            canonical_evidence_type(key): value
            for key, value in requirement_status.items()
            if isinstance(value, Mapping)
        }
        observed_required_class_keys = {
            key for key in required
            if int(status_by_requirement.get(key, {}).get("mapped_count", 0) or 0) > 0
        }
        eligible_required_class_keys = {
            key for key in required
            if int(status_by_requirement.get(key, {}).get("eligible_count", 0) or 0) > 0
        }
        required_class_count = len(required)
        observed_required_class_count = len(observed_required_class_keys)
        eligible_required_class_count = len(eligible_required_class_keys)
        requirement_mapping_coverage_ratio = (
            len(mapped_matched_keys & required) / required_class_count
            if required_class_count else None
        )
        required_evidence_coverage_ratio = (
            len(eligible_matched_keys & required) / required_class_count
            if required_class_count else None
        )
        observed_required_class_coverage_ratio = (
            observed_required_class_count / required_class_count
            if required_class_count else None
        )
        eligible_required_class_coverage_ratio = (
            eligible_required_class_count / required_class_count
            if required_class_count else None
        )

        if dd_evidence_record_requirement is not None:
            projection_alias_diagnostics["eligible_native_registry_objects_indexed"] = len(
                indexed_native_registry_object_ids
            )
            projection_alias_diagnostics["eligible_native_registry_objects_without_projection"] = max(
                0,
                projection_alias_diagnostics["eligible_native_registry_objects_seen"]
                - projection_alias_diagnostics["projection_native_identity_intersections"],
            )

        population_mapped_excluded_count = max(
            0, population_mapped_count - population_eligible_count
        )
        population_unmapped_count = max(
            0, population_registered_count - population_mapped_count
        )

        metadata = {
            "claim_type": claim_type.value,
            "registry_projection_alias_diagnostics": dict(projection_alias_diagnostics),
            "temporal_scope": temporal_scope_summary,
            "temporal_scope_diagnostics": {
                "evaluated_evidence_objects": population_registered_count,
                "evaluated_evidence_representations": evaluated_evidence_representation_count,
                "temporal_exclusion_counts": dict(sorted(temporal_exclusion_counts.items())),
                "exclusion_samples": tuple(temporal_exclusion_samples),
            },
            "requirement_profile_id": requirement_profile_id,
            "source_native_contract_version": CONTRACT_VERSION,
            "source_native_mapping_catalog": self.source_native_mapping_catalog.describe(),
            "source_native_mapping_decisions": tuple(source_native_decisions),
            "record_detail_retention": (
                "FULL"
                if retain_record_details
                else "MAPPED_AND_OPTIONAL_SUPPORT"
            ),
            "retained_record_count": len(records),
            "record_match_counts": dict(sorted(record_match_counts.items())),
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
                        is_lifecycle_required_requirement(req)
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
            "mapped_evidence_count": population_mapped_count,
            "mapped_excluded_evidence_count": population_mapped_excluded_count,
            "unmapped_evidence_count": population_unmapped_count,
            "excluded_evidence_count": population_mapped_excluded_count,
            "eligible_evidence_count": population_eligible_count,
            "non_eligible_or_unmapped_evidence_count": (
                population_mapped_excluded_count + population_unmapped_count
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
                    population_eligible_count / population_registered_count
                    if population_registered_count else None
                ),
                "eligible_object_coverage_ratio": (
                    population_eligible_count / population_registered_count
                    if population_registered_count else None
                ),
                # Mapping and eligibility are separate layers. Observed class
                # coverage counts required semantic concepts with a governed
                # record match; eligible class coverage counts those with at
                # least one object that passed the full downstream boundary.
                "requirement_mapping_coverage_ratio": requirement_mapping_coverage_ratio,
                "evidence_class_coverage_ratio": observed_required_class_coverage_ratio,
                "eligible_evidence_class_coverage_ratio": eligible_required_class_coverage_ratio,
                "observed_required_evidence_class_count": observed_required_class_count,
                "eligible_required_evidence_class_count": eligible_required_class_count,
                "required_evidence_class_count": required_class_count,
                "required_evidence_coverage_ratio": required_evidence_coverage_ratio,
                "detail_field_coverage_ratio": (
                    sum(v.get("field_present", 0) for v in detail_summary_by_type.values())
                    / max(sum(v.get("field_total", 0) for v in detail_summary_by_type.values()), 1)
                    if detail_summary_by_type else None
                ),
                "basis": (
                    "Canonical requirement resolution: mapping coverage = required concepts with at least one mapped Registry representation / active required concepts; required evidence coverage = required concepts with at least one eligible claim-scoped representation / active required concepts; class coverage uses governed requirement match status rather than equality between provider Registry class names and canonical concept names. Object coverage = eligible Registry objects / registered objects."
                ),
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
                "registered": population_registered_count,
                "mapped": population_mapped_count,
                "eligible": population_eligible_count,
                "mapped_excluded": population_mapped_excluded_count,
                "unmapped": population_unmapped_count,
                "excluded": population_mapped_excluded_count,
                "non_eligible_or_unmapped": (
                    population_mapped_excluded_count + population_unmapped_count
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

    @classmethod
    def _has_required_institutional_source_connection_scope(cls, scope: ClaimScope) -> bool:
        """Identify explicitly source-bound institutional claims, not generic claims.

        The profile switch is intentionally driven only by a required INCLUDE
        institutional-source-connection boundary with non-empty resolved values.
        Legacy broker/provider scopes without that boundary continue to use the
        original canonical matrix unchanged.
        """
        for boundary in getattr(scope, "boundaries", ()) or ():
            boundary_type = cls._normalize_token(
                getattr(boundary.boundary_type, "value", boundary.boundary_type)
            )
            mode = cls._normalize_token(
                getattr(boundary.mode, "value", boundary.mode)
            )
            values = tuple(getattr(boundary, "values", ()) or ())
            if (
                boundary_type == "INSTITUTIONAL_SOURCE_CONNECTION"
                and mode == "INCLUDE"
                and bool(getattr(boundary, "required", False))
                and any(str(value or "").strip() for value in values)
            ):
                return True
        return False

    @classmethod
    def _profile_field(cls, profile: Any, name: str, default: Any = None) -> Any:
        if isinstance(profile, Mapping):
            return profile.get(name, default)
        return getattr(profile, name, default)

    @classmethod
    def _coerce_saved_requirement_profile(
        cls,
        profile: Any,
        claim_type: ClaimType,
    ) -> tuple[EvidenceRequirement, ...]:
        """Read a saved claim's requirement contract without mutating Plane A.

        Older persisted profiles may predate ``source_adapter_families``. Those
        empty fields are retained as legacy contract data; an exact, approved
        server-owned IEC MappingRule can still provide the route when the claim
        explicitly scopes institutional source connections. This does not grant
        a requirement credit by itself and does not promote SUPPORTING mappings.
        """
        if profile is None:
            return ()
        raw_claim_type = cls._profile_field(profile, "claim_type", None)
        raw_claim_type = getattr(raw_claim_type, "value", raw_claim_type)
        if cls._normalize_token(raw_claim_type) != cls._normalize_token(claim_type.value):
            return ()
        raw_requirements = cls._profile_field(profile, "requirements", ())
        if not isinstance(raw_requirements, (tuple, list)) or not raw_requirements:
            return ()

        def values(value: Any) -> tuple[Any, ...]:
            if value is None:
                return ()
            if isinstance(value, str):
                return (value,) if value.strip() else ()
            if isinstance(value, (tuple, list, set, frozenset)):
                return tuple(value)
            return ()

        def enum_value(enum_type: Any, raw: Any, default: Any) -> Any:
            raw = getattr(raw, "value", raw)
            if raw is None or not str(raw).strip():
                return default
            try:
                return enum_type(str(raw).strip().upper())
            except (TypeError, ValueError):
                return None

        result: list[EvidenceRequirement] = []
        for raw in raw_requirements:
            if isinstance(raw, EvidenceRequirement):
                result.append(raw)
                continue
            evidence_type = cls._profile_field(raw, "evidence_type", None)
            level = enum_value(
                EvidenceRequirementLevel,
                cls._profile_field(raw, "level", None),
                EvidenceRequirementLevel.SUPPORTING,
            )
            role = enum_value(
                EvidenceRole,
                cls._profile_field(raw, "role", None),
                EvidenceRole.SUPPORTING,
            )
            origin = enum_value(
                EvidenceOrigin,
                cls._profile_field(raw, "origin", None),
                EvidenceOrigin.ACQUISITION,
            )
            authority = enum_value(
                AuthorityRequirement,
                cls._profile_field(raw, "authority", None),
                AuthorityRequirement.NOT_REQUIRED,
            )
            if not str(evidence_type or "").strip() or None in (level, role, origin, authority):
                # Do not silently use a partially parsed profile. The caller
                # falls back to the canonical matrix as a compatibility path.
                return ()
            try:
                min_sources = int(cls._profile_field(raw, "min_independent_sources", 0) or 0)
            except (TypeError, ValueError):
                return ()
            result.append(EvidenceRequirement(
                evidence_type=str(getattr(evidence_type, "value", evidence_type)).strip(),
                level=level,
                role=role,
                origin=origin,
                source_engines=tuple(str(v).strip() for v in values(cls._profile_field(raw, "source_engines", ())) if str(v).strip()),
                authority=authority,
                min_independent_sources=max(0, min_sources),
                coverage_required=bool(cls._profile_field(raw, "coverage_required", True)),
                freshness_required=bool(cls._profile_field(raw, "freshness_required", False)),
                reconciliation_required=bool(cls._profile_field(raw, "reconciliation_required", False)),
                conditional_required=bool(cls._profile_field(raw, "conditional_required", False)),
                notes=cls._profile_field(raw, "notes", None),
                source_adapter_families=tuple(str(v).strip() for v in values(cls._profile_field(raw, "source_adapter_families", ())) if str(v).strip()),
                source_metric_keys=tuple(str(v).strip() for v in values(cls._profile_field(raw, "source_metric_keys", ())) if str(v).strip()),
                source_metric_alternatives_mode=str(cls._profile_field(raw, "source_metric_alternatives_mode", "GOVERNED_MAPPING") or "GOVERNED_MAPPING"),
                lifecycle_enforcement=str(cls._profile_field(raw, "lifecycle_enforcement", "AUTO") or "AUTO"),
            ))
        return tuple(result)

    def _requirements_for_claim_scope(
        self,
        *,
        claim_type: ClaimType,
        scope: ClaimScope,
        requirement_profile: Any | None = None,
    ) -> tuple[tuple[EvidenceRequirement, ...], tuple[MappingRule, ...], str]:
        """Resolve the same saved requirement contract used by alternatives and the gate.

        The resolver previously used CLAIM_EVIDENCE_MATRIX while the metric
        alternative producer used the claim's persisted EvidenceRequirementProfile.
        That split let Plane B raw-evidence matching and alternative resolution
        operate on different contracts. Prefer a valid saved profile, preserving
        the static matrix as a fallback for callers that do not have claim context.

        For explicit IEC source-connection scopes, legacy profiles with no adapter
        allow-list can use an exact server-approved INSTITUTIONAL_SOURCE_ADAPTER
        mapping. The mapping must still match claim type, target semantic, source
        identity/schema/native key and role; REQUIRED obligations still require a
        REQUIRED rule. TRUST_INTELLIGENCE remains a cross-pillar consumer.
        """
        saved_requirements = self._coerce_saved_requirement_profile(requirement_profile, claim_type)
        using_saved_profile = bool(saved_requirements)
        raw_requirements = saved_requirements or tuple(self._matrix.get(claim_type, ()))
        normalized_profile = normalize_lifecycle_requirement_profile(
            EvidenceRequirementProfile(claim_type=claim_type, requirements=tuple(raw_requirements))
        )
        canonical_requirements = tuple(normalized_profile.requirements if normalized_profile else raw_requirements)
        # Keep legacy Identity metadata backward-compatible. Its canonical
        # matrix remains V1 unless a persisted claim-specific profile is supplied.
        # Other claim types retain the V2 canonical-matrix identifier.
        base_profile_id = (
            "SAVED_CLAIM_REQUIREMENT_PROFILE_V2"
            if using_saved_profile
            else (
                "CANONICAL_MATRIX_V1"
                if claim_type is ClaimType.IDENTITY
                else "CANONICAL_MATRIX_V2"
            )
        )
        if not self._has_required_institutional_source_connection_scope(scope):
            return canonical_requirements, self._source_native_mapping_rules, base_profile_id

        if claim_type is ClaimType.TRUST_INTELLIGENCE:
            # Trust Intelligence consumes lower-pillar claim states rather than
            # direct Registry observations or source metrics.
            return canonical_requirements, self._source_native_mapping_rules, "TRUST_INTELLIGENCE_CROSS_PILLAR_V1"

        institutional_requirements = tuple(
            requirement
            for requirement in canonical_requirements
            if "INSTITUTIONAL_SOURCE_ADAPTER" in {
                self._normalize_token(value)
                for value in (getattr(requirement, "source_adapter_families", ()) or ())
            }
        )

        if claim_type is not ClaimType.IDENTITY:
            # Shared direct-claim policy: do not invent or promote primary
            # mappings. A governed saved-profile identifier is valid only when
            # a saved claim profile was actually supplied. Otherwise, identify
            # the IEC profile as unconfigured while retaining the canonical
            # requirement denominator and exact source-native mapping controls.
            profile_id = (
                "IEC_GOVERNED_SAVED_PROFILE_V1"
                if using_saved_profile
                else f"IEC_PROFILE_NOT_CONFIGURED_{claim_type.value}"
            )
            return canonical_requirements, self._source_native_mapping_rules, profile_id

        # Preserve the existing narrow IEC Identity compatibility behavior for
        # exact LEGAL_ENTITY mappings. Older claim definitions may not contain the
        # newer adapter-family field, so locate the requirement by canonical
        # semantic + acquisition origin, not by that newly introduced field.
        legal_entity_requirement = next(
            (
                requirement for requirement in canonical_requirements
                if self._normalize_token(getattr(requirement, "evidence_type", "")) == "LEGAL_ENTITY"
                and self._normalize_token(getattr(getattr(requirement, "origin", None), "value", getattr(requirement, "origin", ""))) == "ACQUISITION"
            ),
            None,
        )
        if legal_entity_requirement is None:
            if institutional_requirements:
                raise EvidenceEligibilityError(
                    "IEC-scoped IDENTITY is missing its institutional LEGAL_ENTITY requirement."
                )
            return canonical_requirements, self._source_native_mapping_rules, "IEC_GOVERNED_SAVED_PROFILE_V1"

        scoped_requirements: list[EvidenceRequirement] = []
        for requirement in canonical_requirements:
            if requirement is legal_entity_requirement:
                scoped_requirements.append(replace(
                    requirement,
                    level=EvidenceRequirementLevel.REQUIRED,
                    lifecycle_enforcement="REQUIRED",
                    role=EvidenceRole.PRIMARY,
                    coverage_required=True,
                    conditional_required=False,
                    notes=(
                        "IEC-scoped institutional Identity requires an exact, approved source-native LEGAL_ENTITY "
                        "assertion. It must pass the declared source-connection and temporal scope; supporting "
                        "records or metrics cannot substitute for this primary requirement."
                    ),
                ))
            elif requirement in institutional_requirements:
                # Preserve the prior Identity rule: only the exact legal-entity
                # assertion is primary; the remaining IEC-specific inputs stay
                # supporting/corroborating. Other legacy requirements remain as
                # declared rather than being silently demoted.
                scoped_requirements.append(replace(
                    requirement,
                    level=EvidenceRequirementLevel.SUPPORTING,
                    role=(
                        EvidenceRole.SUPPORTING
                        if self._normalize_token(getattr(requirement, "role", "")) != "CORROBORATING"
                        else EvidenceRole.CORROBORATING
                    ),
                    conditional_required=False,
                ))
            else:
                scoped_requirements.append(requirement)

        exact_identity_sources = {
            ("MERIDIAN_CROWN_IDENTITY_API", "mcc-identity-v1"),
            ("TTL_IEC_LAB_IDENTITY_API", "identity-source-v1"),
        }
        active_rules: list[MappingRule] = []
        promoted_legal_entity_rules = 0
        for rule in self._source_native_mapping_rules:
            source_identity = (
                self._normalize_token(getattr(rule, "source_system_id", None)),
                str(getattr(rule, "source_schema_version", "") or "").strip(),
            )
            is_exact_legal_entity = (
                bool(getattr(rule, "approved", False))
                and self._normalize_token(getattr(rule, "source_adapter_family", "")) == "INSTITUTIONAL_SOURCE_ADAPTER"
                and self._normalize_token(getattr(rule, "native_object_kind", "")) == "INSTITUTIONAL_SOURCE_RECORD"
                and self._normalize_token(getattr(rule, "native_key", "")) == "LEGAL_ENTITY"
                and self._normalize_token(getattr(rule, "target_semantic_type", "")) == "LEGAL_ENTITY"
                and "IDENTITY" in {
                    self._normalize_token(value)
                    for value in (getattr(rule, "claim_types", ()) or ())
                }
                and source_identity in exact_identity_sources
                and "TEST" in {
                    self._normalize_token(value)
                    for value in (getattr(rule, "allowed_environments", ()) or ())
                }
            )
            if is_exact_legal_entity:
                active_rules.append(replace(
                    rule,
                    evidence_role="REQUIRED",
                    mapping_version="TTL_IEC_SCOPED_IDENTITY_PRIMARY_V1",
                ))
                promoted_legal_entity_rules += 1
            else:
                active_rules.append(rule)

        if promoted_legal_entity_rules:
            return tuple(scoped_requirements), tuple(active_rules), "IEC_IDENTITY_SCOPED_V1"
        # If this older claim profile includes LEGAL_ENTITY but the approved
        # source-specific mapping is absent, leave the requirement in place and
        # fail closed. Never replace it with a different native record/metric.
        return tuple(scoped_requirements), tuple(active_rules), "IEC_IDENTITY_EXACT_MAPPING_REQUIRED_V1"

    @staticmethod
    def _metric_value_is_finite(value: Any) -> bool:
        if value is None or isinstance(value, bool):
            return False
        try:
            return math.isfinite(float(value))
        except (TypeError, ValueError, OverflowError):
            return False

    def _catalogued_source_metric_alternative_matches(
        self,
        obj: Any,
        requirement: EvidenceRequirement,
        *,
        claim_type: ClaimType,
        claim_scope: ClaimScope | None,
        source_native_mapping: Mapping[str, Any],
        source_native_mapping_rules: Sequence[MappingRule],
        temporal_scope: Mapping[str, Any] | None = None,
    ) -> tuple[bool, str]:
        """Resolve a SOURCE_METRIC against a required semantic obligation.

        New V3 path: an exact, server-approved MappingRule may explicitly declare
        ``approved_requirement_targets``. That binding is part of the mapping
        fingerprint, and is scoped by exact source system/schema/native key and
        claim type. It avoids a global list of metric names while preserving
        governed semantic intent. The legacy catalog path remains available for
        existing explicitly catalogued alternatives.
        """
        claim_name = self._normalize_token(getattr(claim_type, "value", claim_type))
        target = self._normalize_token(getattr(requirement, "evidence_type", ""))
        if claim_name == "TRUST_INTELLIGENCE":
            return False, "DIRECT_SOURCE_METRIC_SUBSTITUTION_NOT_APPLICABLE_TO_TRUST_INTELLIGENCE"
        if not target or target == "SOURCE_METRIC":
            return False, "NOT_A_CROSS_CLASS_REQUIREMENT"
        if claim_scope is None:
            return False, "CLAIM_SCOPE_NOT_SUPPLIED"
        if self._normalize_token(source_native_mapping.get("mapping_status")) != "APPROVED":
            return False, "SOURCE_NATIVE_MAPPING_NOT_APPROVED"
        if not source_native_mapping.get("mapping_version") or not source_native_mapping.get("mapping_fingerprint"):
            return False, "SOURCE_NATIVE_MAPPING_VERSION_OR_FINGERPRINT_MISSING"
        if self._normalize_token(source_native_mapping.get("target_semantic_type")) != "SOURCE_METRIC":
            return False, "MAPPING_IS_NOT_A_SOURCE_METRIC_MAPPING"

        mapping_claim_types = {
            self._normalize_token(value)
            for value in (source_native_mapping.get("claim_types") or ())
            if self._normalize_token(value)
        }
        if claim_name not in mapping_claim_types:
            return False, "SOURCE_NATIVE_MAPPING_NOT_APPROVED_FOR_CLAIM_TYPE"

        descriptor = describe_source_metric(obj, mapping_rules=source_native_mapping_rules)
        canonical_key = str(
            source_native_mapping.get("canonical_metric_key")
            or descriptor.get("canonical_metric_key")
            or descriptor.get("source_metric_key")
            or descriptor.get("native_key")
            or ""
        ).strip().lower()
        if not canonical_key:
            return False, "CANONICAL_OR_NATIVE_METRIC_IDENTITY_MISSING"

        declared_targets = {
            self._normalize_token(value)
            for value in (source_native_mapping.get("approved_requirement_targets") or ())
            if self._normalize_token(value)
        }
        explicitly_target_bound = target in declared_targets
        mapping_role = self._normalize_token(source_native_mapping.get("evidence_role"))
        profile_mode = self._normalize_token(
            getattr(requirement, "source_metric_alternatives_mode", "GOVERNED_MAPPING")
            or "GOVERNED_MAPPING"
        )
        disabled_modes = {"DISABLED", "DENY", "NONE", "NO_ALTERNATIVES", "METRIC_ALTERNATIVES_DISABLED"}
        strict_modes = {"REQUIRE_EXPLICIT_ALLOWLIST", "STRICT_EXPLICIT"}
        allowed_modes = {
            "GOVERNED_MAPPING", "CATALOG_DEFAULTS", "INHERIT_CATALOG", "CATALOG_POLICY",
            "MAPPING_BOUND", *strict_modes,
        }
        if profile_mode in disabled_modes:
            return False, "SOURCE_METRIC_ALTERNATIVES_EXPLICITLY_DISABLED_BY_REQUIREMENT_PROFILE"
        if profile_mode not in allowed_modes:
            return False, "SOURCE_METRIC_ALTERNATIVE_PROFILE_MODE_UNRECOGNIZED"
        if explicitly_target_bound:
            if mapping_role not in {"REQUIRED", "REQUIREMENT_ALTERNATIVE"}:
                return False, "TARGET_BOUND_MAPPING_REQUIRES_REQUIRED_OR_REQUIREMENT_ALTERNATIVE_ROLE"
            if profile_mode in strict_modes:
                explicit_keys = {
                    str(value).strip().lower()
                    for value in (getattr(requirement, "source_metric_keys", ()) or ())
                    if str(value).strip()
                }
                if not explicit_keys:
                    return False, "EXPLICIT_PROFILE_METRIC_ALLOWLIST_REQUIRED_BUT_EMPTY"
                if canonical_key not in explicit_keys:
                    return False, "SOURCE_METRIC_KEY_OUTSIDE_EXPLICIT_PROFILE_ALLOWLIST"
        elif mapping_role in {"", "DISPLAY_ONLY", "SUPPORTING_ONLY_DEFAULT"}:
            return False, "SOURCE_METRIC_MAPPING_ROLE_NOT_ELIGIBLE_FOR_REQUIREMENT_ALTERNATIVE"

        adapter_family = self._normalize_token(
            self._first_value(obj, "source_adapter_family", "dispatch_family")
        )
        permitted_families = {
            self._normalize_token(value)
            for value in (getattr(requirement, "source_adapter_families", ()) or ())
            if self._normalize_token(value)
        }
        # Backward-compatibility for a legacy saved requirement whose adapter
        # allow-list is empty: permit the generic IEC adapter only when the
        # claim explicitly binds one or more institutional source connections.
        # The scope check below still verifies that this actual object's
        # connection ID is inside the claim's included connection boundary.
        explicit_iec_scope_compatibility = (
            not permitted_families
            and adapter_family == "INSTITUTIONAL_SOURCE_ADAPTER"
            and self._has_required_institutional_source_connection_scope(claim_scope)
        )
        if not adapter_family or (
            adapter_family not in permitted_families
            and not explicit_iec_scope_compatibility
        ):
            return False, "SOURCE_ADAPTER_FAMILY_NOT_PERMITTED_BY_REQUIREMENT"

        catalog_rule = None
        if not explicitly_target_bound:
            allowed_keys, catalog_rule, permission_source = resolve_requirement_metric_keys(
                claim_name,
                target,
                (requirement,),
                claim_metric_keys=source_metric_keys_for_claim(claim_name),
            )
            if not isinstance(catalog_rule, Mapping):
                return False, "NO_EXPLICIT_TARGET_BINDING_OR_CATALOG_RULE_FOR_REQUIREMENT"
            if not allowed_keys:
                return False, f"NO_EFFECTIVE_METRIC_PERMISSION:{permission_source}"
            if canonical_key not in {str(value).strip().lower() for value in allowed_keys}:
                return False, "CANONICAL_METRIC_KEY_NOT_EXACTLY_PERMITTED_FOR_TARGET"
            dimension = self._normalize_token(descriptor.get("quantity_dimension"))
            dimension = {"MONETARY": "CURRENCY_AMOUNT", "MONEY": "CURRENCY_AMOUNT", "CURRENCY": "CURRENCY_AMOUNT"}.get(dimension, dimension)
            catalog_candidate = {
                "catalog_version": catalog_rule.get("catalog_version"),
                "catalog_rule_id": catalog_rule.get("rule_id"),
                "catalog_rule_fingerprint": catalog_rule.get("catalog_fingerprint"),
                "catalog_target_requirement": catalog_rule.get("target_requirement"),
                "catalog_semantic_relation": catalog_rule.get("semantic_relation"),
                "quantity_dimension": dimension,
            }
            catalog_ok, catalog_reason = catalog_rule_matches_candidate(
                rule=dict(catalog_rule),
                candidate=catalog_candidate,
                claim_type=claim_name,
                target_requirement=target,
                metric_key=canonical_key,
            )
            if not catalog_ok:
                return False, f"CATALOG_CANDIDATE_REJECTED:{catalog_reason}"

        if descriptor.get("quantity_dimension_conflict") is True:
            return False, "SOURCE_METRIC_DIMENSION_CONFLICT"
        if not str(descriptor.get("evidence_id") or "").strip():
            return False, "REGISTRY_EVIDENCE_ID_MISSING"
        if not str(descriptor.get("source_system_id") or "").strip():
            return False, "SOURCE_SYSTEM_ID_MISSING"
        if not str(descriptor.get("source_schema_version") or "").strip():
            return False, "SOURCE_SCHEMA_VERSION_MISSING"
        if not str(descriptor.get("metric_definition_id") or descriptor.get("quantity_dimension") or "").strip():
            return False, "METRIC_DEFINITION_OR_DIMENSION_MISSING"
        if not self._metric_value_is_finite(descriptor.get("source_reported_value")):
            return False, "SOURCE_REPORTED_NUMERIC_VALUE_NOT_ESTABLISHED"

        scope_reason = self._scope_exclusion_reason(
            obj, claim_scope, temporal_scope=temporal_scope
        )
        if scope_reason:
            return False, f"CLAIM_SCOPE_NOT_SATISFIED:{scope_reason}"
        period_semantics = self._normalize_token(
            source_native_mapping.get("period_semantics") or descriptor.get("period_semantics")
        )
        point_semantics = "POINT" in period_semantics or "POINT_IN_TIME" in period_semantics
        temporal_mode = self._normalize_token((temporal_scope or {}).get("mode"))
        if temporal_mode == "AS_OF":
            period_ok, period_basis = self._as_of_metric_period_covered(
                descriptor, temporal_scope
            )
        else:
            metric_scope = self._effective_metric_scope(
                claim_scope, temporal_scope=temporal_scope
            )
            period_ok, period_basis = _metric_period_covered(
                descriptor,
                metric_scope,
                allow_point_measurement=point_semantics or (
                    isinstance(catalog_rule, Mapping)
                    and "POINT_MEASUREMENT" in self._normalize_token(catalog_rule.get("semantic_relation"))
                ),
            )
        if not period_ok:
            return False, f"CLAIM_PERIOD_NOT_COVERED:{period_basis}"

        freshness = self._normalize_token(self._first_value(
            obj, "freshness_status", "source_metric_freshness_status", "evidence_freshness_status"
        ))
        if freshness in {"STALE", "EXPIRED", "INVALID", "OUT_OF_PERIOD", "REVOKED"}:
            return False, f"SOURCE_METRIC_FRESHNESS_{freshness}"
        if bool(getattr(requirement, "freshness_required", False)) and freshness not in {
            "FRESH", "CURRENT", "VALID", "IN_PERIOD", "NOT_STALE"
        }:
            return False, "REQUIRED_FRESHNESS_NOT_ESTABLISHED"

        authority_value = getattr(getattr(requirement, "authority", None), "value", getattr(requirement, "authority", "NOT_REQUIRED"))
        if self._normalize_token(authority_value) == "REQUIRED":
            authority_status = self._normalize_token(self._first_value(obj, "source_authority_status", "authority_status"))
            authority_basis = self._first_value(obj, "source_authority_basis_id", "authority_basis_id")
            if authority_status not in {"ESTABLISHED", "VERIFIED", "AUTHORIZED", "QUALIFIED", "CANONICAL_SUPPLIED"} or not str(authority_basis or "").strip():
                return False, "REQUIRED_SOURCE_AUTHORITY_NOT_ESTABLISHED"

        if bool(getattr(requirement, "reconciliation_required", False)):
            reconciliation = self._normalize_token(self._first_value(obj, "reconciliation_status", "source_reconciliation_status"))
            if reconciliation not in {"RECONCILED", "MATCHED", "RESOLVED", "PASSED", "NOT_REQUIRED", "CANONICAL_SUPPLIED"}:
                return False, "REQUIRED_RECONCILIATION_NOT_SATISFIED"

        conflict_status = self._normalize_token(self._first_value(obj, "conflict_status", "source_metric_conflict_status"))
        if conflict_status in {"CONFLICT", "CONFLICTED", "UNRESOLVED", "AMBIGUOUS"} or self._conflict_state(obj) == "CONFLICT":
            return False, "UNRESOLVED_METRIC_CONFLICT"

        minimum_sources = int(getattr(requirement, "min_independent_sources", 0) or 0)
        if minimum_sources:
            try:
                independent_count = int(self._first_value(obj, "independent_source_count", "source_independent_count") or 0)
            except (TypeError, ValueError):
                independent_count = 0
            if independent_count < minimum_sources:
                return False, f"INDEPENDENT_SOURCE_COUNT_{independent_count}_BELOW_{minimum_sources}"

        return True, (
            "APPROVED_MAPPING_EXPLICITLY_BINDS_METRIC_TO_REQUIRED_TARGET"
            if explicitly_target_bound else "APPROVED_CATALOGUED_SOURCE_METRIC_ALTERNATIVE"
        )

    def _match_requirements(
        self,
        obj: Any,
        requirements: Sequence[EvidenceRequirement],
        *,
        claim_type: ClaimType,
        claim_scope: ClaimScope | None = None,
        source_native_mapping_rules: Sequence[MappingRule] | None = None,
        temporal_scope: Mapping[str, Any] | None = None,
    ) -> tuple[EvidenceRequirement, ...]:
        evidence_type = self._normalize_token(self._evidence_type(obj))
        origin = self._normalize_token(self._origin(obj))
        source_engine = self._source_engine(obj)
        source_adapter_family = self._normalize_token(
            self._first_value(obj, "source_adapter_family", "dispatch_family")
        )
        institutional_record_type = self._first_value(
            obj, "institutional_source_record_type", "source_record_type", "record_type", "native_type", "native_key"
        )
        source_metric_key = self._first_value(
            obj, "source_metric_key", "metric_key", "source_metric_id", "metric_id", "native_key"
        )
        custom_surface = self._custom_surface(obj) if evidence_type == "CUSTOM" else None
        semantic_types = {
            self._normalize_token(value)
            for value in semantic_types_for_evidence_type(
                evidence_type,
                custom_surface=custom_surface,
                institutional_source_record_type=institutional_record_type,
                source_metric_key=source_metric_key,
            )
        }
        is_institutional_source = evidence_type in {
            "INSTITUTIONAL_SOURCE_RECORD", "SOURCE_METRIC"
        }
        source_native_mapping: dict[str, Any] = {}
        mapped_semantics: set[str] = set()
        active_mapping_rules = (
            self._source_native_mapping_rules
            if source_native_mapping_rules is None
            else tuple(source_native_mapping_rules)
        )
        if is_institutional_source:
            source_native_mapping = resolve_mapping(
                obj,
                active_mapping_rules,
                object_kind=evidence_type,
            )
            if source_native_mapping.get("mapping_status") == "APPROVED":
                mapped_claim_types = {
                    self._normalize_token(value)
                    for value in source_native_mapping.get("claim_types", ())
                }
                if claim_type.value in mapped_claim_types:
                    mapped_target = source_native_mapping.get("target_semantic_type")
                    if mapped_target:
                        mapped_semantics.add(self._normalize_token(mapped_target))
                        mapped_semantics.update(
                            self._normalize_token(value)
                            for value in semantic_types_for_evidence_type(mapped_target)
                        )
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
            source_adapter_families = tuple(
                self._normalize_token(value)
                for value in (getattr(requirement, "source_adapter_families", ()) or ())
                if self._normalize_token(value)
            )
            # An empty adapter allow-list in a legacy saved claim is not a
            # semantic prohibition against IEC. In an explicitly bounded IEC
            # scope, an exact server-owned mapping can provide this acquisition
            # route. Later checks still require matching claim type, target
            # semantic, source/schema/native identity and the appropriate role.
            # Out-of-scope / non-IEC objects cannot use this compatibility path.

            allowed_metric_keys = {
                self._normalize_token(value)
                for value in (getattr(requirement, "source_metric_keys", ()) or ())
                if self._normalize_token(value)
            }

            # Taxonomy class names are not the only acquisition route. For IEC,
            # the canonical requirement is matched through the exact server-owned
            # source-native mapping (claim type + source/schema/native identity +
            # semantic target + evidence role). The mapping must still be approved.
            type_match = (
                False
                if is_institutional_source
                else bool(required_semantics.intersection(semantic_types))
            )
            mapped_type_match = bool(mapped_semantics and required_semantics.intersection(mapped_semantics))
            origin_match = not required_origin or required_origin == origin
            mapped_claim_types_for_source = {
                self._normalize_token(value)
                for value in (source_native_mapping.get("claim_types") or ())
                if self._normalize_token(value)
            }
            mapping_claim_approved = (
                is_institutional_source
                and source_native_mapping.get("mapping_status") == "APPROVED"
                and claim_type.value in mapped_claim_types_for_source
            )
            # The exact approved IEC source mapping is the acquisition route;
            # legacy source-engine labels remain applicable to legacy engine rows.
            source_match = mapping_claim_approved if is_institutional_source else (
                (not source_engines) or (bool(source_engine) and source_engine in source_engines)
            )
            # Legacy Registry rows predate the source_adapter_family field and
            # remain matchable through their canonical evidence type, origin and
            # source-engine contract. Enforce an adapter-family allow-list when
            # the row actually declares a family. Institutional source records
            # still require an explicit approved mapping and a non-empty,
            # matching adapter family in the checks below.
            adapter_match = (
                not source_adapter_families
                or not source_adapter_family
                or source_adapter_family in source_adapter_families
            )
            resolved_metric_key = self._normalize_token(
                source_native_mapping.get("canonical_metric_key") or source_metric_key
            ) if evidence_type == "SOURCE_METRIC" else ""
            # source_metric_keys is the metric-key allow-list for a metric-class
            # requirement and the catalog's cross-class alternative path. Raw IEC
            # records are not filtered by this field. The alternative helper below
            # remains authoritative for every SOURCE_METRIC -> other-class transition.
            metric_match = (
                bool(resolved_metric_key)
                and bool(allowed_metric_keys)
                and resolved_metric_key in allowed_metric_keys
            ) if evidence_type == "SOURCE_METRIC" and required_type == "SOURCE_METRIC" else True

            catalogued_metric_alternative_match = False
            if evidence_type == "SOURCE_METRIC" and is_lifecycle_required_requirement(requirement) and required_type != "SOURCE_METRIC":
                catalogued_metric_alternative_match, _alternative_reason = self._catalogued_source_metric_alternative_matches(
                    obj, requirement, claim_type=claim_type, claim_scope=claim_scope,
                    source_native_mapping=source_native_mapping,
                    source_native_mapping_rules=active_mapping_rules,
                    temporal_scope=temporal_scope,
                )

            # A metric directly satisfying a SOURCE_METRIC requirement must have
            # mapping role REQUIRED. A cross-class alternative follows a different,
            # exact catalog permission and does not promote the metric globally.
            if evidence_type == "SOURCE_METRIC" and is_lifecycle_required_requirement(requirement):
                if required_type == "SOURCE_METRIC":
                    if (
                        source_native_mapping.get("mapping_status") != "APPROVED"
                        or self._normalize_token(source_native_mapping.get("evidence_role")) != "REQUIRED"
                        or claim_type.value not in mapped_claim_types_for_source
                        or not source_adapter_family
                        or source_adapter_family not in source_adapter_families
                        or not metric_match
                    ):
                        continue
                elif not catalogued_metric_alternative_match:
                    # The helper also validates an exact target-semantic MappingRule
                    # with REQUIRED role; it does not treat a source-metric class as
                    # an alternative unless the catalog authorizes that exact pair.
                    continue

            if is_institutional_source and mapped_type_match:
                declared_family = self._normalize_token(source_native_mapping.get("source_adapter_family") or source_adapter_family)
                declared_claims = {
                    self._normalize_token(value)
                    for value in source_native_mapping.get("claim_types", ())
                }
                mapping_role = self._normalize_token(source_native_mapping.get("evidence_role"))
                requirement_level = self._normalize_token(self._level(requirement))
                # Mapping authority is governed by the requirement level, not by
                # lifecycle_enforcement. A SUPPORTING source mapping must never
                # satisfy a REQUIRED evidence obligation, even when the obligation
                # is acquisition-origin and therefore non-blocking at lifecycle.
                role_match = mapping_role != "DISPLAY_ONLY" and (
                    requirement_level != "REQUIRED"
                    or mapping_role in {"REQUIRED", "REQUIREMENT_ALTERNATIVE"}
                )
                mapped_type_match = (
                    source_native_mapping.get("mapping_status") == "APPROVED"
                    and claim_type.value in declared_claims
                    and bool(source_adapter_family)
                    and source_adapter_family == declared_family
                    and (
                        source_adapter_family in source_adapter_families
                        if source_adapter_families
                        else (
                            source_adapter_family == "INSTITUTIONAL_SOURCE_ADAPTER"
                            and self._has_required_institutional_source_connection_scope(claim_scope)
                        )
                    )
                    and (evidence_type != "SOURCE_METRIC" or metric_match)
                    and role_match
                )
            elif catalogued_metric_alternative_match:
                # Only the exact catalogued requirement may interpret a SUPPORTING
                # source metric as an alternative to a different required class.
                mapped_type_match = True
            else:
                mapped_type_match = False
            # A source-native mapping may extend semantic compatibility only
            # when the exact approved map and governed requirement agree; cross-class
            # metric alternatives have additionally passed the catalog qualification above.
            if not type_match and mapped_type_match:
                type_match = True

            if evidence_type == "CUSTOM" and required_type in {"PROVIDER_REPORT"}:
                if not self._custom_surface_supports_claim(
                    claim_type=claim_type,
                    surface=custom_surface,
                ):
                    type_match = False

            if type_match and origin_match and source_match and adapter_match and metric_match:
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
        source_native_mapping_rules: Sequence[MappingRule] | None = None,
        temporal_scope: Mapping[str, Any] | None = None,
        retain_detail_payloads: bool = True,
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
            normalized_object_kind = self._normalize_token(evidence_type)
            needs_source = any(
                bool(getattr(req, "source_engines", ()))
                for req in matches
            ) and normalized_object_kind not in {"INSTITUTIONAL_SOURCE_RECORD", "SOURCE_METRIC"}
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
            and any(is_lifecycle_required_requirement(req) for req in matches)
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
            scope_reason = self._scope_exclusion_reason(
                obj, scope, temporal_scope=temporal_scope
            )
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

        source_native_descriptor = None
        normalized_evidence_type = self._normalize_token(evidence_type)
        active_mapping_rules = (
            self._source_native_mapping_rules
            if source_native_mapping_rules is None
            else tuple(source_native_mapping_rules)
        )
        if normalized_evidence_type == "SOURCE_METRIC":
            source_native_descriptor = describe_source_metric(obj, mapping_rules=active_mapping_rules)
            source_native_descriptor["claim_requirement_match_basis"] = (
                "EXPLICIT_EXISTING_CLAIM_REQUIREMENT" if matches else "NO_EXACT_CLAIM_REQUIREMENT_MATCH"
            )
            source_native_descriptor["claim_requirement_match_keys"] = tuple(sorted(set(matched_keys)))
        elif normalized_evidence_type == "INSTITUTIONAL_SOURCE_RECORD":
            source_native_descriptor = describe_source_native_record(obj, mapping_rules=active_mapping_rules)
            source_native_descriptor["claim_requirement_match_basis"] = (
                "EXPLICIT_EXISTING_CLAIM_REQUIREMENT" if matches else "NO_EXACT_CLAIM_REQUIREMENT_MATCH"
            )
            source_native_descriptor["claim_requirement_match_keys"] = tuple(sorted(set(matched_keys)))
        # Descriptor mapping and UCS requirement matching are distinct. An
        # exact existing requirement match does not itself approve a source map.

        detail_mapping, detail_summary = self._map_evidence_details(
            obj=obj,
            claim_type=claim_type,
            evidence_type=evidence_type,
            matches=matches,
            custom_surface=custom_surface,
            source_native_descriptor=source_native_descriptor,
            source_attributes_disclosable=scope_reason is None,
            retain_detail_payloads=retain_detail_payloads,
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
                "semantic_types": self._semantic_types(obj),
                "primary_semantic_type": (self._semantic_types(obj) or ("",))[0],
                "custom_surface": custom_surface,
                "source_adapter_family": self._normalize_token(self._first_value(obj, "source_adapter_family", "dispatch_family")) or None,
                "institutional_source_record_type": self._first_value(obj, "institutional_source_record_type", "source_record_type", "record_type"),
                "source_metric_key": self._first_value(
                    obj, "source_metric_key", "metric_key", "source_metric_id", "metric_id", "native_key"
                ),
                "source_native_contract_version": CONTRACT_VERSION if source_native_descriptor is not None else None,
                # Eligibility owns claim scope and temporal-scope evaluation. Keep
                # these separate from requirement matching: a native proof record
                # can be in-scope even when it has no legacy semantic alias.
                "proof_scope_valid": bool(source_native_descriptor is not None and scope_reason is None),
                "proof_time_coverage_valid": bool(source_native_descriptor is not None and scope_reason is None),
                "source_native_descriptor": source_native_descriptor,
                "source_native_metric_descriptor": source_native_descriptor if normalized_evidence_type == "SOURCE_METRIC" else None,
                # Scope is independent from UCS requirement matching. A metric may be
                # in the account/source/time boundary even when no canonical requirement
                # matches it; that must not be misreported as an out-of-scope observation.
                "source_metric_scope_eligible": (scope_reason is None) if normalized_evidence_type == "SOURCE_METRIC" else None,
                "source_metric_scope_exclusion_reason": scope_reason if normalized_evidence_type == "SOURCE_METRIC" else None,
                "claim_type": claim_type.value,
                "scope_evaluation": (
                    "CANONICAL_CROSS_PILLAR_CLAIM_STATE"
                    if is_cross_pillar_claim_projection
                    else "STANDARD_CLAIM_EVIDENCE_SCOPE"
                ),
                "detail_contract_present": bool(
                    detail_summary.get("contract_field_count", 0)
                    or detail_summary.get("source_adaptive_attributes_available", 0)
                ),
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
            institutional_source_record_type=cls._first_value(
                obj, "institutional_source_record_type", "source_record_type", "record_type", "native_type", "native_key"
            ),
            source_metric_key=cls._first_value(
                obj, "source_metric_key", "metric_key", "source_metric_id", "metric_id", "native_key"
            ),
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
        source_native_descriptor: Mapping[str, Any] | None = None,
        source_attributes_disclosable: bool = False,
        retain_detail_payloads: bool = True,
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
            "source_adaptive_attribute_count": 0,
            "source_adaptive_attribute_present_count": 0,
            "display_only_source_attribute_count": 0,
            "source_adaptive_attributes_withheld_for_scope": 0,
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

                if retain_detail_payloads:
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

        # Source-adaptive attributes are presentation-only observations from
        # named structured Registry projections. They do not add requirements,
        # grant mapping approval, or satisfy a claim requirement.
        if isinstance(source_native_descriptor, Mapping):
            adaptive_attributes = source_native_descriptor.get("source_attributes") or ()
            if isinstance(adaptive_attributes, (list, tuple)) and not source_attributes_disclosable:
                counts["source_adaptive_attributes_withheld_for_scope"] += len(adaptive_attributes)
            if isinstance(adaptive_attributes, (list, tuple)) and source_attributes_disclosable:
                for attribute in adaptive_attributes:
                    if not isinstance(attribute, Mapping):
                        continue
                    if (
                        attribute.get("display_only") is not True
                        or attribute.get("requirement_eligible") is not False
                    ):
                        continue
                    field_name = str(attribute.get("field") or "").strip()
                    if not field_name or len(field_name) > 128:
                        continue
                    counts["source_adaptive_attribute_count"] += 1
                    counts["source_adaptive_attribute_present_count"] += 1
                    counts["display_only_source_attribute_count"] += 1
                    if retain_detail_payloads:
                        detail_rows.append(
                            {
                                "section": "Additional source-reported details",
                                "field": field_name,
                                "display_label": attribute.get("display_label"),
                                "detail_class": "SOURCE_NATIVE_ATTRIBUTE",
                                "scope_dimension": None,
                                "state": "PRESENT",
                                "observed": True,
                                "source_reported_value": attribute.get("source_reported_value"),
                                "value_type": attribute.get("value_type"),
                                "source_container": attribute.get("source_container"),
                                "presentation_role": "SOURCE_REPORTED_DETAIL",
                                "semantic_status": "NOT_INFERRED_FROM_FIELD_NAME",
                                "display_only": True,
                                "satisfies_requirement": False,
                                "requirement_eligible": False,
                                "matched_requirement_keys": (),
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
            "source_adaptive_attributes_available": counts["source_adaptive_attribute_count"],
            "source_adaptive_attributes_display_only": counts["display_only_source_attribute_count"],
            "source_adaptive_attributes_withheld_for_scope": counts["source_adaptive_attributes_withheld_for_scope"],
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
        # Canonical semantic payloads can correct old completeness diagnostics
        # that were computed against narrower raw paths. Canonical values win;
        # legacy warnings remain only when the named canonical field is absent.
        semantic_found, semantic_value = cls._canonical_semantic_field(obj, field_name)
        if semantic_found and semantic_value is not None:
            return "PRESENT"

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
        semantic_found, _ = cls._canonical_semantic_field(obj, field_name)
        return semantic_found

    @classmethod
    def _declared_missing_fields(cls, obj: Any) -> tuple[str, ...]:
        assessment = cls._first_value(obj, "evidence_completeness")
        if not isinstance(assessment, Mapping):
            return ()
        values: list[str] = []
        for key in ("missing_required_fields", "missing_conditional_fields"):
            raw = assessment.get(key)
            if isinstance(raw, (list, tuple, set)):
                for value in raw:
                    field_name = str(value)
                    semantic_found, semantic_value = cls._canonical_semantic_field(obj, field_name)
                    if semantic_found and semantic_value is not None:
                        continue
                    values.append(field_name)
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


    @classmethod
    def _is_institutional_source_object(cls, obj: Any) -> bool:
        evidence_type = cls._normalize_token(cls._evidence_type(obj))
        registry_evidence_type = cls._normalize_token(
            cls._first_value(obj, "registry_evidence_type")
        )
        adapter_family = cls._normalize_token(
            cls._first_value(obj, "source_adapter_family", "dispatch_family")
        )
        acquisition_type = cls._normalize_token(
            cls._first_value(obj, "acquisition_type")
        )
        if adapter_family == "INSTITUTIONAL_SOURCE_ADAPTER":
            return True
        if acquisition_type == "INSTITUTIONAL_SOURCE":
            return True
        if evidence_type == "INSTITUTIONAL_SOURCE_RECORD" or registry_evidence_type == "INSTITUTIONAL_SOURCE_RECORD":
            return True
        if evidence_type == "SOURCE_METRIC" or registry_evidence_type == "SOURCE_METRIC":
            return bool(
                cls._first_value(
                    obj,
                    "institutional_source_connection_id",
                    "institutional_profile_id",
                    "source_node_id",
                    "institutional_source_environment",
                )
            )
        return False

    @classmethod
    def _temporal_scope_summary(
        cls,
        *,
        scope: ClaimScope,
        temporal_scope: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        """Return a bounded, explicit temporal interpretation for diagnostics."""
        mode = cls._normalize_token((temporal_scope or {}).get("mode")) or "LEGACY_INTERVAL"
        as_of = (temporal_scope or {}).get("as_of_date") or scope.period_end or scope.period_start
        summary: dict[str, Any] = {
            "mode": mode,
            "semantics_version": TEMPORAL_SCOPE_SEMANTICS_VERSION,
            "as_of_date": str(as_of) if as_of is not None else None,
            "period_start": scope.period_start,
            "period_end": scope.period_end,
        }
        if mode == "LOOKBACK":
            bounds = cls._lookback_bounds(scope=scope, temporal_scope=temporal_scope)
            if bounds is None:
                summary["resolution"] = "UNRESOLVED"
            else:
                summary["effective_period_start"], summary["effective_period_end"] = bounds
                summary["resolution"] = "RESOLVED"
        elif mode == "AS_OF":
            parsed_as_of = cls._parse_temporal_value(as_of)
            summary["effective_period_start"] = None
            summary["effective_period_end"] = parsed_as_of.date().isoformat() if parsed_as_of else None
            summary["semantic_basis"] = "VALID_AT_OR_AVAILABLE_ON_AS_OF_DATE"
            summary["resolution"] = "RESOLVED" if parsed_as_of is not None else "UNRESOLVED"
        elif mode in {"PERIOD", "ONGOING", "LEGACY_INTERVAL"}:
            summary["resolution"] = "RESOLVED"
        else:
            summary["resolution"] = "UNSUPPORTED_MODE"
        return summary

    @classmethod
    def _lookback_bounds(
        cls,
        *,
        scope: ClaimScope,
        temporal_scope: Mapping[str, Any] | None,
    ) -> tuple[str, str] | None:
        """Resolve LOOKBACK to a concrete inclusive interval using its authored amount/unit."""
        payload = temporal_scope or {}
        as_of_value = payload.get("as_of_date") or scope.period_end
        as_of = cls._parse_temporal_value(as_of_value)
        amount_raw = payload.get("lookback_value")
        unit = cls._normalize_token(payload.get("lookback_unit"))
        try:
            amount_float = float(amount_raw)
            amount = int(amount_float)
        except (TypeError, ValueError, OverflowError):
            return None
        if as_of is None or amount <= 0 or amount_float != amount:
            return None
        day = as_of.date()
        if unit in {"DAY", "DAYS"}:
            start = day - timedelta(days=amount)
        elif unit in {"WEEK", "WEEKS"}:
            start = day - timedelta(days=7 * amount)
        elif unit in {"MONTH", "MONTHS"}:
            total_month = day.year * 12 + (day.month - 1) - amount
            year, month_zero = divmod(total_month, 12)
            month = month_zero + 1
            start = date(year, month, min(day.day, calendar.monthrange(year, month)[1]))
        elif unit in {"YEAR", "YEARS"}:
            year = day.year - amount
            start = date(year, day.month, min(day.day, calendar.monthrange(year, day.month)[1]))
        else:
            return None
        return start.isoformat(), day.isoformat()

    @classmethod
    def _as_of_metric_period_covered(
        cls,
        descriptor: Mapping[str, Any],
        temporal_scope: Mapping[str, Any] | None,
    ) -> tuple[bool, str]:
        """Validate that a source metric represents a completed period by AS_OF.

        A point-in-time assessment is not a one-day reporting window. Its metric
        period must be explicit and must have ended on or before the as-of date;
        freshness and source-authority rules remain independently enforced.
        """
        payload = temporal_scope or {}
        as_of_value = payload.get("as_of_date")
        if as_of_value is None or cls._parse_temporal_value(as_of_value) is None:
            return False, "AS_OF_DATE_UNRESOLVED"
        start_value = descriptor.get("period_start")
        end_value = descriptor.get("period_end")
        if start_value is None and end_value is None:
            return False, "SOURCE_METRIC_PERIOD_NOT_ESTABLISHED_FOR_AS_OF"
        start = cls._parse_temporal_value(start_value)
        end = cls._parse_temporal_value(end_value)
        if start is None or end is None:
            return False, "SOURCE_METRIC_PERIOD_UNRESOLVED"
        order = cls._compare_time(start, end)
        if order is None or order > 0:
            return False, "SOURCE_METRIC_PERIOD_UNRESOLVED"
        end_comparison = cls._as_of_date_compare(end, as_of_value)
        if end_comparison is None:
            return False, "SOURCE_METRIC_PERIOD_UNRESOLVED"
        if end_comparison > 0:
            return False, "SOURCE_METRIC_PERIOD_AFTER_AS_OF_DATE"
        return True, "SOURCE_METRIC_PERIOD_ENDS_ON_OR_BEFORE_AS_OF_DATE"

    @classmethod
    def _effective_metric_scope(
        cls,
        scope: ClaimScope | None,
        *,
        temporal_scope: Mapping[str, Any] | None,
    ) -> ClaimScope | None:
        """Give source-metric period checks the authored AS_OF/LOOKBACK boundaries."""
        if scope is None or not isinstance(temporal_scope, Mapping):
            return scope
        mode = cls._normalize_token(temporal_scope.get("mode"))
        if mode == "AS_OF":
            as_of = temporal_scope.get("as_of_date") or scope.period_end or scope.period_start
            return replace(scope, period_start=None, period_end=str(as_of) if as_of is not None else None)
        if mode == "LOOKBACK":
            bounds = cls._lookback_bounds(scope=scope, temporal_scope=temporal_scope)
            if bounds is None:
                return replace(scope, period_start="__UNRESOLVED_LOOKBACK__")
            return replace(scope, period_start=bounds[0], period_end=bounds[1])
        return scope

    @classmethod
    def _as_of_date_compare(cls, actual: datetime | None, as_of_value: Any) -> int | None:
        """Compare a source timestamp to the inclusive AS_OF calendar date."""
        if actual is None:
            return None
        as_of = cls._parse_temporal_value(as_of_value)
        if as_of is None:
            return None
        date_only = (
            isinstance(as_of_value, date) and not isinstance(as_of_value, datetime)
        ) or (isinstance(as_of_value, str) and len(as_of_value.strip()) == 10)
        if date_only:
            return (actual.date() > as_of.date()) - (actual.date() < as_of.date())
        return cls._compare_time(actual, as_of)

    @classmethod
    def _compare_as_of_to_boundary(cls, as_of_value: Any, boundary: datetime | None) -> int | None:
        """Compare the assessment date to a validity/reporting boundary."""
        as_of = cls._parse_temporal_value(as_of_value)
        if as_of is None or boundary is None:
            return None
        date_only = (
            isinstance(as_of_value, date) and not isinstance(as_of_value, datetime)
        ) or (isinstance(as_of_value, str) and len(as_of_value.strip()) == 10)
        if date_only:
            return (as_of.date() > boundary.date()) - (as_of.date() < boundary.date())
        return cls._compare_time(as_of, boundary)

    def _scope_exclusion_reason(
        self,
        obj: Any,
        scope: ClaimScope,
        *,
        temporal_scope: Mapping[str, Any] | None = None,
    ) -> str | None:
        # Temporal scope semantics are claim-authoring semantics, not ordinary
        # interval aliases. AS_OF asks what was in force / available on one date;
        # historical reporting periods ending before that date remain admissible.
        temporal_mode = self._normalize_token((temporal_scope or {}).get("mode")) or "LEGACY_INTERVAL"
        allowed_modes = {"AS_OF", "PERIOD", "LOOKBACK", "ONGOING", "LEGACY_INTERVAL"}
        if temporal_mode not in allowed_modes:
            return "UNSUPPORTED_TEMPORAL_SCOPE_MODE"

        as_of_value = (temporal_scope or {}).get("as_of_date") or scope.period_end or scope.period_start
        if temporal_mode == "AS_OF":
            evidence_period_start, evidence_period_end, has_explicit_period = (
                self._evidence_reporting_period_interval(obj)
            )
        else:
            evidence_period_start, evidence_period_end, has_explicit_period = (
                self._evidence_coverage_interval(obj)
            )

        if temporal_mode == "AS_OF":
            if as_of_value is None or self._parse_temporal_value(as_of_value) is None:
                return "AS_OF_DATE_UNRESOLVED"

            # First evaluate explicit valid-time bounds. These must contain the
            # assessment date; partial or malformed validity declarations fail closed.
            validity_start, validity_end, has_validity = self._evidence_validity_interval(obj)
            if has_validity:
                if validity_start is None or validity_end is None:
                    return "VALIDITY_INTERVAL_UNRESOLVED"
                start_cmp = self._compare_as_of_to_boundary(as_of_value, validity_start)
                end_cmp = self._compare_as_of_to_boundary(as_of_value, validity_end)
                if start_cmp is None or end_cmp is None:
                    return "VALIDITY_INTERVAL_UNRESOLVED"
                if start_cmp < 0:
                    return "NOT_YET_EFFECTIVE_AS_OF_DATE"
                if end_cmp > 0:
                    return "EXPIRED_BEFORE_AS_OF_DATE"

            # A reporting/coverage period is not a validity interval. It may
            # end before the as-of date, but it must not describe a future period.
            # This allows historical statements, reviews and metric periods to
            # support a current institutional readiness assessment.
            if has_explicit_period:
                if evidence_period_start is None or evidence_period_end is None:
                    return "EVIDENCE_PERIOD_UNRESOLVED"
                order_cmp = self._compare_time(evidence_period_start, evidence_period_end)
                if order_cmp is None:
                    return "EVIDENCE_PERIOD_UNRESOLVED"
                if order_cmp > 0:
                    return "EVIDENCE_PERIOD_INVALID_ORDER"
                start_cmp = self._compare_as_of_to_boundary(as_of_value, evidence_period_start)
                end_cmp = self._compare_as_of_to_boundary(as_of_value, evidence_period_end)
                if start_cmp is None or end_cmp is None:
                    return "EVIDENCE_PERIOD_UNRESOLVED"
                if start_cmp < 0:
                    return "EVIDENCE_PERIOD_AFTER_AS_OF_DATE"
                if end_cmp < 0:
                    return "EVIDENCE_PERIOD_EXTENDS_BEYOND_AS_OF_DATE"
            source_timestamp = self._timestamp(obj)
            if not has_explicit_period and not has_validity and source_timestamp is None:
                return "TIMESTAMP_REQUIRED_FOR_AS_OF_SCOPE"
            if source_timestamp is not None:
                source_comparison = self._as_of_date_compare(source_timestamp, as_of_value)
                if source_comparison is None:
                    return "TIMESTAMP_REQUIRED_FOR_AS_OF_SCOPE"
                if source_comparison > 0:
                    return "AFTER_AS_OF_DATE"

            registry_available_at = self._registry_availability_timestamp(obj)
            if registry_available_at is not None:
                availability_comparison = self._as_of_date_compare(registry_available_at, as_of_value)
                if availability_comparison is None:
                    return "REGISTRY_AVAILABILITY_TIME_UNRESOLVED"
                if availability_comparison > 0:
                    return "REGISTERED_AFTER_AS_OF_DATE"

        elif temporal_mode == "LOOKBACK":
            lookback_bounds = self._lookback_bounds(scope=scope, temporal_scope=temporal_scope)
            if lookback_bounds is None:
                return "LOOKBACK_WINDOW_UNRESOLVED"
            effective_period_start, effective_period_end = lookback_bounds

            # Source metrics are period-bearing measurements: their entire
            # measurement period must fit inside the authored lookback window.
            metric_period_start_raw = self._temporal_first_value(obj, "source_metric_period_start", "sourceMetricPeriodStart")
            metric_period_end_raw = self._temporal_first_value(obj, "source_metric_period_end", "sourceMetricPeriodEnd")
            if metric_period_start_raw is not None or metric_period_end_raw is not None:
                metric_period_start = self._parse_temporal_value(metric_period_start_raw)
                metric_period_end = self._parse_temporal_value(metric_period_end_raw)
                if metric_period_start is None or metric_period_end is None:
                    return "SOURCE_METRIC_PERIOD_UNRESOLVED"
                start_cmp = self._compare_time(metric_period_start, effective_period_start)
                end_cmp = self._compare_time(metric_period_end, effective_period_end)
                if start_cmp is None or end_cmp is None:
                    return "SOURCE_METRIC_PERIOD_UNRESOLVED"
                if start_cmp < 0:
                    return "SOURCE_METRIC_PERIOD_START_OUTSIDE_SCOPE"
                if end_cmp > 0:
                    return "SOURCE_METRIC_PERIOD_END_OUTSIDE_SCOPE"

            if has_explicit_period:
                if evidence_period_start is None or evidence_period_end is None:
                    return "EVIDENCE_PERIOD_UNRESOLVED"
                order_cmp = self._compare_time(evidence_period_start, evidence_period_end)
                if order_cmp is None:
                    return "EVIDENCE_PERIOD_UNRESOLVED"
                if order_cmp > 0:
                    return "EVIDENCE_PERIOD_INVALID_ORDER"
                overlap_before = self._compare_time(evidence_period_end, effective_period_start)
                overlap_after = self._compare_time(evidence_period_start, effective_period_end)
                if overlap_before is None or overlap_after is None:
                    return "EVIDENCE_PERIOD_UNRESOLVED"
                if overlap_before < 0 or overlap_after > 0:
                    return "OUTSIDE_TEMPORAL_SCOPE"
            else:
                timestamp = self._timestamp(obj)
                start_cmp = self._compare_time(timestamp, effective_period_start)
                end_cmp = self._compare_time(timestamp, effective_period_end)
                if start_cmp is None or end_cmp is None:
                    return "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE"
                if start_cmp < 0 or end_cmp > 0:
                    return "OUTSIDE_TEMPORAL_SCOPE"

        else:
            # PERIOD retains the established strict overlap semantics.
            # LEGACY_INTERVAL is intentionally unchanged for claims that predate
            # the temporal-scope authoring contract. ONGOING normally has no
            # date bounds, but preserves any explicit server-owned boundaries.
            effective_period_start, effective_period_end = scope.period_start, scope.period_end

            metric_period_start_raw = self._temporal_first_value(obj, "source_metric_period_start", "sourceMetricPeriodStart")
            metric_period_end_raw = self._temporal_first_value(obj, "source_metric_period_end", "sourceMetricPeriodEnd")
            if metric_period_start_raw is not None or metric_period_end_raw is not None:
                metric_period_start = self._parse_temporal_value(metric_period_start_raw)
                metric_period_end = self._parse_temporal_value(metric_period_end_raw)
                if metric_period_start is None or metric_period_end is None:
                    return "SOURCE_METRIC_PERIOD_UNRESOLVED"
                if effective_period_start is not None:
                    comparison = self._compare_time(metric_period_start, effective_period_start)
                    if comparison is None:
                        return "SOURCE_METRIC_PERIOD_UNRESOLVED"
                    if comparison < 0:
                        return "SOURCE_METRIC_PERIOD_START_OUTSIDE_SCOPE"
                if effective_period_end is not None:
                    comparison = self._compare_time(metric_period_end, effective_period_end)
                    if comparison is None:
                        return "SOURCE_METRIC_PERIOD_UNRESOLVED"
                    if comparison > 0:
                        return "SOURCE_METRIC_PERIOD_END_OUTSIDE_SCOPE"

            if has_explicit_period:
                if evidence_period_start is None or evidence_period_end is None:
                    return "EVIDENCE_PERIOD_UNRESOLVED"
                if effective_period_start is not None:
                    comparison = self._compare_time(evidence_period_end, effective_period_start)
                    if comparison is None:
                        return "EVIDENCE_PERIOD_UNRESOLVED"
                    if comparison < 0:
                        return "OUTSIDE_TEMPORAL_SCOPE"
                if effective_period_end is not None:
                    comparison = self._compare_time(evidence_period_start, effective_period_end)
                    if comparison is None:
                        return "EVIDENCE_PERIOD_UNRESOLVED"
                    if comparison > 0:
                        return "OUTSIDE_TEMPORAL_SCOPE"
            else:
                timestamp = self._timestamp(obj)
                if effective_period_start is not None:
                    comparison = self._compare_time(timestamp, effective_period_start)
                    if comparison is None:
                        return "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE"
                    if comparison < 0:
                        return "OUTSIDE_TEMPORAL_SCOPE"
                if effective_period_end is not None:
                    comparison = self._compare_time(timestamp, effective_period_end)
                    if comparison is None:
                        return "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE"
                    if comparison > 0:
                        return "OUTSIDE_TEMPORAL_SCOPE"

        is_institutional_source = self._is_institutional_source_object(obj)
        account_identity_boundaries = tuple(
            boundary
            for boundary in scope.boundaries
            if getattr(boundary.boundary_type, "value", boundary.boundary_type) == "ACCOUNT"
        )
        if account_identity_boundaries and not is_institutional_source:
            # PTL's canonical ACCOUNT boundary carries workspace_account_id.
            # Native account_ids remain a separate Claim Operations evidence
            # filter; they are not canonical identity and cannot disambiguate
            # providers/environments. Missing canonical identity fails closed.
            boundary = account_identity_boundaries[0]  # duplicates are rejected by validate_claim_scope
            canonical_account_id = self._first_value(
                obj,
                "workspace_account_id",
                "canonical_workspace_account_id",
                "account_workspace_id",
            )
            if canonical_account_id is None or not str(canonical_account_id).strip():
                return "CANONICAL_ACCOUNT_IDENTITY_UNRESOLVED"
            normalized_account_id = self._normalize_scope_token(canonical_account_id)
            allowed_account_ids = {
                self._normalize_scope_token(value)
                for value in (boundary.values or ())
            }
            mode = self._normalize_token(
                getattr(boundary.mode, "value", boundary.mode)
            )
            if mode == "INCLUDE" and normalized_account_id not in allowed_account_ids:
                return "OUTSIDE_CANONICAL_ACCOUNT_SCOPE"
            if mode == "EXCLUDE" and normalized_account_id in allowed_account_ids:
                return "EXCLUDED_CANONICAL_ACCOUNT_SCOPE"

        institutional_connection_boundaries = tuple(
            boundary
            for boundary in scope.boundaries
            if getattr(boundary.boundary_type, "value", boundary.boundary_type)
            == "INSTITUTIONAL_SOURCE_CONNECTION"
        )
        if institutional_connection_boundaries and is_institutional_source:
            boundary = institutional_connection_boundaries[0]
            source_connection_id = self._first_value(
                obj,
                "institutional_source_connection_id",
                "source_connection_id",
                "system_connection_id",
            )
            if source_connection_id is None or not str(source_connection_id).strip():
                return "INSTITUTIONAL_SOURCE_CONNECTION_UNRESOLVED"

            normalized_source_connection_id = self._normalize_scope_token(source_connection_id)
            allowed_source_connections = {
                self._normalize_scope_token(value)
                for value in (boundary.values or ())
            }
            mode = self._normalize_token(
                getattr(boundary.mode, "value", boundary.mode)
            )
            if (
                mode == "INCLUDE"
                and normalized_source_connection_id not in allowed_source_connections
            ):
                return "OUTSIDE_INSTITUTIONAL_SOURCE_CONNECTION_SCOPE"
            if (
                mode == "EXCLUDE"
                and normalized_source_connection_id in allowed_source_connections
            ):
                return "EXCLUDED_INSTITUTIONAL_SOURCE_CONNECTION_SCOPE"

        # SOURCE_ENVIRONMENT is a hard claim-scope boundary for institutional
        # source records/metrics. It must not be inferred from an unrelated
        # broker account's account_environment field.
        environment_boundaries = tuple(
            boundary
            for boundary in scope.boundaries
            if getattr(boundary.boundary_type, "value", boundary.boundary_type)
            == "SOURCE_ENVIRONMENT"
        )
        if environment_boundaries and self._is_institutional_source_object(obj):
            boundary = environment_boundaries[0]  # duplicates are rejected by validate_claim_scope
            raw_environment = self._first_value(
                obj, "institutional_source_environment", "source_environment"
            )
            canonical_environment, _ = normalize_source_environment(raw_environment)
            boundary_values = {
                normalize_source_environment(value)[0]
                for value in (boundary.values or ())
            }
            mode = self._normalize_token(
                getattr(boundary.mode, "value", boundary.mode)
            )
            if canonical_environment == "UNKNOWN" and "UNKNOWN" not in boundary_values:
                return "SOURCE_ENVIRONMENT_UNRESOLVED"
            if mode == "INCLUDE" and canonical_environment not in boundary_values:
                return "OUTSIDE_SOURCE_ENVIRONMENT_SCOPE"
            if mode == "EXCLUDE" and canonical_environment in boundary_values:
                return "EXCLUDED_SOURCE_ENVIRONMENT"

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
            # Account scope applies to provider-account evidence. When the
            # claim explicitly scopes IEC parent connections as a separate
            # source family, those institutional records are governed by the
            # connection boundary above rather than being rejected for not
            # carrying a broker/provider account identifier. Non-IEC records
            # continue to obey account_ids exactly as before.
            include_connection_scope = bool(
                institutional_connection_boundaries
                and self._normalize_token(
                    getattr(
                        institutional_connection_boundaries[0].mode,
                        "value",
                        institutional_connection_boundaries[0].mode,
                    )
                ) == "INCLUDE"
            )
            if (
                scope_name == "account_ids"
                and include_connection_scope
                and is_institutional_source
            ):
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
            if values is None:
                continue
            if isinstance(values, (list, tuple)):
                sequence = values
            elif isinstance(values, (set, frozenset)):
                sequence = tuple(values)
            else:
                try:
                    sequence = tuple(values)
                except TypeError:
                    sequence = (values,)
            bucket = normalized_evidence.get(collection_key)
            if bucket is None:
                bucket = values if isinstance(values, list) else list(sequence)
                normalized_evidence[collection_key] = bucket
            elif bucket is not sequence:
                bucket.extend(sequence)

        # This is an internal read-only working view. Retain a single list
        # container per normalized class instead of copying every collection
        # into an additional tuple-of-references.
        envelope["evidence"] = normalized_evidence
        envelope["metadata"] = dict(envelope.get("metadata") or {})
        return envelope

    @classmethod
    def _first_value(cls, obj: Any, *names: str) -> Any:
        # Direct object fields first.
        for name in names:
            value = cls._field(obj, name)
            if value is not None:
                return value

        # Resolve named semantic fields from the server-canonical payload
        # using the bounded evidence-type aliases above. This is field access
        # only; source-native mapping approval remains a separate server policy.
        if len(names) == 1:
            semantic_found, semantic_value = cls._canonical_semantic_field(obj, names[0])
            if semantic_found and semantic_value is not None:
                return semantic_value

        # Inspect direct Registry metadata and the server-normalized canonical
        # acquisition wrapper before considering generic/source payloads. This
        # makes connection identity, source environment, and canonical event
        # timing readable without rewriting historical Registry records.
        for container_name in ("identity", "provenance", "metadata"):
            container = cls._field(obj, container_name)
            if not isinstance(container, Mapping):
                continue
            for name in names:
                value = container.get(name)
                if value is not None:
                    return value

        metadata = cls._field(obj, "metadata")
        canonical_payload = metadata.get("__ttl_canonical_payload") if isinstance(metadata, Mapping) else None
        canonical_metadata = canonical_payload.get("metadata") if isinstance(canonical_payload, Mapping) else None
        if isinstance(canonical_metadata, Mapping):
            for name in names:
                value = canonical_metadata.get(name)
                if value is not None:
                    return value
            # These are the named structured subcontracts within canonical
            # acquisition metadata. We do not traverse a source-native descriptor
            # or infer any mapping approval from raw_payload.
            for nested_name in ("source_metric", "institutional_source_fields", "institutional_source_scope"):
                nested = canonical_metadata.get(nested_name)
                if isinstance(nested, Mapping):
                    for name in names:
                        value = nested.get(name)
                        if value is not None:
                            return value

        # Remaining explicit one-level containers support legacy provider/detail
        # values. Source-native mapping approval is independently gated by the
        # exact server-owned contract in source_native_contract_v2.
        containers = [
            "provider", "canonical_payload", "provenance_payload", "raw_payload", "custom_fields",
            "institutional_source_fields", "institutional_source_scope", "source_metric",
        ]
        for container_name in containers:
            container = cls._field(obj, container_name)
            if container is None:
                continue
            for name in names:
                value = cls._field(container, name)
                if value is not None:
                    return value

        # A server-produced source-native descriptor can be exposed directly or
        # nested inside metadata/provenance. Resolve only these named shapes so
        # eligibility and semantic mapping use the same identity. Never inspect
        # a nested descriptor inside raw_payload: source content cannot grant
        # itself a server-owned mapping.
        descriptor_names = (
            "source_native_metric_descriptor",
            "source_native_descriptor",
            "source_metric_descriptor",
            "native_metric_descriptor",
        )
        for descriptor_name in descriptor_names:
            descriptor = cls._field(obj, descriptor_name)
            if isinstance(descriptor, Mapping):
                for name in names:
                    value = descriptor.get(name)
                    if value is not None:
                        return value
        trusted_containers = (
            "identity", "provenance", "metadata", "provider",
            "canonical_payload", "provenance_payload", "custom_fields",
        )
        for container_name in trusted_containers:
            container = cls._field(obj, container_name)
            if not isinstance(container, Mapping):
                continue
            for descriptor_name in descriptor_names:
                descriptor = container.get(descriptor_name)
                if not isinstance(descriptor, Mapping):
                    continue
                for name in names:
                    value = descriptor.get(name)
                    if value is not None:
                        return value
        return None

    @classmethod
    def _canonical_semantic_field(cls, obj: Any, field_name: str) -> tuple[bool, Any]:
        """Resolve one explicitly declared semantic alias from canonical data."""
        if not field_name:
            return False, None
        raw_type = cls._field(obj, "evidence_type")
        if raw_type is None:
            raw_type = cls._field(obj, "type", cls._field(obj, "kind"))
        evidence_type = cls._normalize_token(raw_type)
        field_paths = CANONICAL_PAYLOAD_FIELD_ALIASES.get(evidence_type, {}).get(field_name, ())
        if not field_paths:
            return False, None

        roots: list[Mapping[str, Any]] = []
        canonical_payload = cls._field(obj, "canonical_payload")
        if isinstance(canonical_payload, Mapping):
            roots.append(canonical_payload)

        metadata = cls._field(obj, "metadata")
        if isinstance(metadata, Mapping):
            wrapped = metadata.get("__ttl_canonical_payload")
            if isinstance(wrapped, Mapping):
                roots.append(wrapped)

        provenance_payload = cls._field(obj, "provenance_payload")
        if isinstance(provenance_payload, Mapping):
            wrapped = provenance_payload.get("canonical_payload")
            if isinstance(wrapped, Mapping):
                roots.append(wrapped)

        for root in roots:
            for path in field_paths:
                current: Any = root
                found = True
                for segment in path:
                    if not isinstance(current, Mapping) or segment not in current:
                        found = False
                        break
                    current = current[segment]
                if found:
                    return True, current
        return False, None

    @staticmethod
    def _field(obj: Any, name: str, default: Any = None) -> Any:
        if isinstance(obj, Mapping):
            return obj.get(name, default)
        return getattr(obj, name, default)

    @classmethod
    def _is_due_diligence_registry_projection(cls, obj: Any, *, claim_type: ClaimType) -> bool:
        """Identify the bounded DD-only generic Registry alias, not native records."""
        if claim_type is not ClaimType.DUE_DILIGENCE:
            return False
        if cls._normalize_token(cls._evidence_type(obj)) != "EVIDENCE_RECORD":
            return False
        registry_type = cls._first_value(obj, "registry_evidence_type")
        registry_candidates = cls._registry_identity_candidates_for_alias(obj)
        workspace_id = cls._first_value(obj, "workspace_id")
        # The materializer sets this private marker on the bounded projection.
        # It is direct-only: a source payload or nested metadata value cannot
        # self-declare as a server-generated Due Diligence projection.
        if cls._field(obj, "_ttl_dd_registry_projection") is True:
            return bool(registry_type and registry_candidates and workspace_id is not None)
        # Compatibility for pre-marker/caller-supplied contexts.
        if cls._normalize_token(cls._origin(obj)) != "REGISTRY_DERIVED":
            return False
        if cls._source_engine(obj) != "EVIDENCE_REGISTRY_V2":
            return False
        return bool(registry_type and registry_candidates and workspace_id is not None)

    @classmethod
    def _registry_identity_candidates_for_alias(cls, obj: Any) -> tuple[tuple[str, str], ...]:
        """Return explicit Registry-ID candidates in canonical-first order.

        `canonical_evidence_id` is the durable Registry primary identity. Some
        normalized native rows also expose a `registry_evidence_id` alias; retain
        both candidates so a stale/legacy alias cannot mask the canonical ID.
        Generic local IDs are considered only when neither Registry identity is
        available. Prefix removal is limited to the known semantic wrapper prefix.
        """
        candidates: list[tuple[str, str]] = []
        seen: set[str] = set()
        for field_name in ("canonical_evidence_id", "registry_evidence_id"):
            value = cls._first_value(obj, field_name)
            if value is None:
                continue
            identity = str(value).strip()
            if identity.lower().startswith("evidence-record:"):
                identity = identity[len("evidence-record:"):].strip()
            if identity and identity not in seen:
                candidates.append((field_name, identity))
                seen.add(identity)
        if not candidates:
            for field_name in ("evidence_id", "id", "object_id"):
                value = cls._first_value(obj, field_name)
                if value is None:
                    continue
                identity = str(value).strip()
                if identity.lower().startswith("evidence-record:"):
                    identity = identity[len("evidence-record:"):].strip()
                if identity and identity not in seen:
                    candidates.append((field_name, identity))
                    seen.add(identity)
        return tuple(candidates)

    @classmethod
    def _registry_identity_for_alias(cls, obj: Any) -> str | None:
        """Return the canonical-first explicit Registry identity, never a synthetic fallback."""
        candidates = cls._registry_identity_candidates_for_alias(obj)
        return candidates[0][1] if candidates else None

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
    def _temporal_first_value(cls, obj: Any, *names: str) -> Any:
        """Find explicitly named source temporal fields in known structured containers.

        The ordinary ``_first_value`` contract remains the first choice. This
        bounded second pass handles common adapter shapes such as
        ``raw_payload.fields.event_time`` and
        ``raw_payload.source_record.fields.period_start`` without recursively
        scanning arbitrary objects or treating Registry lifecycle timestamps as
        evidence time. Only the supplied temporal field names can be returned.
        """
        value = cls._first_value(obj, *names)
        if value is not None:
            return value

        nested_container_names = (
            "fields", "field_values", "attributes", "data", "record",
            "source_record", "source_record_data", "source_data", "source_fields",
            "measurement", "temporal", "period", "coverage", "validity",
            "effective_period", "payload", "details", "values", "metadata",
        )
        root_container_names = (
            "identity", "provenance", "metadata", "provider", "canonical_payload",
            "provenance_payload", "raw_payload", "custom_fields",
            "institutional_source_fields", "institutional_source_scope", "source_metric",
            "source_record", "source_record_payload", "source_data", "source_payload",
        )

        queue: list[tuple[Any, int]] = [(obj, 0)]
        for root_name in root_container_names:
            root = cls._field(obj, root_name)
            if isinstance(root, Mapping):
                queue.append((root, 1))

        nodes: list[Mapping[str, Any]] = []
        seen: set[int] = set()
        cursor = 0
        max_depth = 4
        max_containers = 128
        while cursor < len(queue) and len(nodes) < max_containers:
            container, depth = queue[cursor]
            cursor += 1
            if not isinstance(container, Mapping):
                continue
            identity = id(container)
            if identity in seen:
                continue
            seen.add(identity)
            nodes.append(container)
            if depth >= max_depth:
                continue
            for child_name in nested_container_names:
                child = container.get(child_name)
                if isinstance(child, Mapping) and id(child) not in seen:
                    queue.append((child, depth + 1))

        # Candidate-name precedence is deterministic, while each candidate is
        # checked against the bounded container traversal order.
        for name in names:
            wanted = str(name).casefold()
            for container in nodes:
                for key, candidate in container.items():
                    if str(key).casefold() == wanted and candidate is not None:
                        return candidate
        return None

    @classmethod
    def _registry_availability_timestamp(cls, obj: Any) -> datetime | None:
        """Read Registry-owned availability time without treating source payload dates as ingestion time."""
        candidate_names = (
            "registered_at", "registered_at_utc", "registry_registered_at",
            "ingested_at", "received_at", "imported_at",
        )
        value = cls._first_value(obj, *candidate_names)
        if value is None:
            metadata = cls._field(obj, "metadata")
            if isinstance(metadata, Mapping):
                for name in candidate_names:
                    if metadata.get(name) is not None:
                        value = metadata.get(name)
                        break
        return cls._parse_temporal_value(value)

    @classmethod
    def _evidence_validity_interval(
        cls,
        obj: Any,
    ) -> tuple[datetime | None, datetime | None, bool]:
        """Return an explicitly declared valid-time interval for AS_OF claims.

        Valid-time answers whether an artifact was in force on the assessment
        date. This is deliberately distinct from a reporting/coverage period,
        which may legitimately end before the assessment date.
        """
        start_value = cls._temporal_first_value(
            obj,
            "validity_period_start", "valid_from", "effective_from",
            "effective_period_start", "valid_from_date", "effective_from_date",
            "validity_start", "validity_start_date", "effective_start_date",
            "validityPeriodStart", "validFrom", "effectiveFrom",
            "effectivePeriodStart", "validFromDate", "effectiveFromDate",
        )
        end_value = cls._temporal_first_value(
            obj,
            "validity_period_end", "valid_to", "effective_to",
            "effective_period_end", "valid_to_date", "effective_to_date",
            "validity_end", "validity_end_date", "effective_end_date",
            "expiry_date", "expires_at", "validityPeriodEnd", "validTo",
            "effectiveTo", "effectivePeriodEnd", "validToDate", "effectiveToDate",
        )
        explicit = start_value is not None or end_value is not None
        if not explicit:
            return None, None, False
        return (
            cls._parse_temporal_value(start_value),
            cls._parse_temporal_value(end_value),
            True,
        )

    @classmethod
    def _evidence_reporting_period_interval(
        cls,
        obj: Any,
    ) -> tuple[datetime | None, datetime | None, bool]:
        """Return a reporting/measurement interval, excluding valid-time bounds."""
        start_value = cls._temporal_first_value(
            obj,
            "evidence_period_start", "iean_period_start", "source_metric_period_start",
            "coverage_period_start", "period_start", "start_date",
            "evidencePeriodStart", "ieanPeriodStart", "sourceMetricPeriodStart",
            "coveragePeriodStart", "periodStart", "startDate",
        )
        end_value = cls._temporal_first_value(
            obj,
            "evidence_period_end", "iean_period_end", "source_metric_period_end",
            "coverage_period_end", "period_end", "end_date",
            "evidencePeriodEnd", "ieanPeriodEnd", "sourceMetricPeriodEnd",
            "coveragePeriodEnd", "periodEnd", "endDate",
        )
        explicit = start_value is not None or end_value is not None
        if not explicit:
            return None, None, False
        return (
            cls._parse_temporal_value(start_value),
            cls._parse_temporal_value(end_value),
            True,
        )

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

        start_value = cls._temporal_first_value(
            obj,
            "evidence_period_start",
            "iean_period_start",
            "source_metric_period_start",
            "coverage_period_start",
            "effective_period_start",
            "period_start",
            "validity_period_start",
            "valid_from",
            "effective_from",
            "start_date",
            "evidencePeriodStart",
            "ieanPeriodStart",
            "sourceMetricPeriodStart",
            "coveragePeriodStart",
            "effectivePeriodStart",
            "periodStart",
            "validFrom",
            "effectiveFrom",
            "startDate",
        )
        end_value = cls._temporal_first_value(
            obj,
            "evidence_period_end",
            "iean_period_end",
            "source_metric_period_end",
            "coverage_period_end",
            "effective_period_end",
            "period_end",
            "validity_period_end",
            "valid_to",
            "effective_to",
            "end_date",
            "evidencePeriodEnd",
            "ieanPeriodEnd",
            "sourceMetricPeriodEnd",
            "coveragePeriodEnd",
            "effectivePeriodEnd",
            "periodEnd",
            "validTo",
            "effectiveTo",
            "endDate",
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
        if isinstance(value, date):
            return datetime.combine(value, datetime.min.time())
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None
            try:
                if len(text) == 10:
                    return datetime.combine(
                        date.fromisoformat(text),
                        datetime.min.time(),
                    )
                return datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                return None
        return None

    @classmethod
    def _timestamp(cls, obj: Any) -> datetime | None:
        """Return a source/event timestamp, never a Registry lifecycle timestamp.

        Claim-period eligibility must not be decided from ``created_at``,
        ``updated_at``, ``synchronized_at`` or ``captured_at``: those describe
        ingestion/handling, not necessarily the event or measurement asserted.
        Candidate fields are examined in order and invalid values do not mask a
        later valid source timestamp. A missing temporal basis fails closed in
        ``_scope_exclusion_reason``.
        """
        names = (
            "effective_at", "event_time", "timestamp", "occurred_at",
            "recorded_at", "trade_time", "execution_time", "executed_at", "deal_time",
            "opened_at", "closed_at", "measurement_time",
            "source_metric_reported_at", "reported_at", "observed_at",
            "snapshot_time", "as_of_period", "as_of",
            # Explicit source/event aliases used by structured provider records.
            # Deliberately omit ingestion/lifecycle fields such as created_at,
            # updated_at, synchronized_at, captured_at, received_at, and imported_at.
            "event_timestamp", "source_event_timestamp", "source_timestamp",
            "source_event_time", "measurement_timestamp", "event_at",
            "reported_date", "observed_date", "as_of_date", "business_date",
            "effective_date", "eventTime", "eventTimestamp", "sourceEventTimestamp",
            "sourceTimestamp", "sourceEventTime", "measurementTimestamp",
            "eventAt", "reportedAt", "observedAt", "asOfDate", "businessDate",
            "effectiveDate", "occurredAt", "recordedAt", "snapshotTime",
        )
        value = cls._temporal_first_value(obj, *names)
        return cls._parse_temporal_value(value)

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
        if obj is not None and cls._normalize_token(evidence_type or cls._evidence_type(obj)) == "CUSTOM":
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
            if normalized == "INSTITUTIONAL_SOURCE_RECORD" and obj is not None:
                institution_semantics = cls._semantic_types(obj)
                if institution_semantics:
                    institution_semantic = str(institution_semantics[0]).strip().lower()
                    return SEMANTIC_COLLECTION_ALIASES.get(
                        institution_semantic,
                        storage_collection_key(institution_semantic),
                    )
            if normalized_lower in {"deposit", "deposits", "withdrawal", "withdrawals"}:
                return direct_collection or normalized_lower

            semantic_candidates = (
                cls._semantic_types(obj)
                if obj is not None and normalized == cls._normalize_token(cls._evidence_type(obj))
                else semantic_types_for_evidence_type(normalized)
            )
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
        values["boundaries"] = [
            {
                "boundary_type": str(getattr(boundary.boundary_type, "value", boundary.boundary_type)),
                "values": [str(value) for value in (boundary.values or ())],
                "mode": str(getattr(boundary.mode, "value", boundary.mode)),
                "source": boundary.source,
                "required": bool(boundary.required),
                "notes": boundary.notes,
            }
            for boundary in (scope.boundaries or ())
        ]
        values["source_environment_scope"] = next(
            (
                boundary
                for boundary in values["boundaries"]
                if boundary["boundary_type"] == "SOURCE_ENVIRONMENT"
            ),
            None,
        )
        values["institutional_source_connection_scope"] = next(
            (
                boundary
                for boundary in values["boundaries"]
                if boundary["boundary_type"] == "INSTITUTIONAL_SOURCE_CONNECTION"
            ),
            None,
        )
        return values


__all__ = [
    "ClaimEvidenceEligibilityResolver",
    "ClaimEvidenceEligibilityResult",
    "EvidenceEligibilityError",
    "EvidenceEligibilityRecord",
]
