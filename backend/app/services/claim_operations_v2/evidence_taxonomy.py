"""Canonical semantic evidence taxonomy for UCS V2.

The Registry may contain provider-facing or Evidence Explorer-facing names. Claim
requirements consume a provider-neutral semantic vocabulary. This module owns that
normalization so eligibility, materialization and Plane-A validation use the same
contract without importing UI code or provider adapters.
"""
from __future__ import annotations

from typing import Mapping


# ---------------------------------------------------------------------------
# Frozen Evidence Explorer -> semantic contract
# ---------------------------------------------------------------------------

EVIDENCE_TYPE_SEMANTIC_MAP: dict[str, tuple[str, ...]] = {
    "TRADE": ("trade",),
    "ORDER": ("order",),
    "EXECUTION": ("execution",),
    # A provider DEAL is an execution-level representation while retaining the
    # explicit deal class for contracts that still declare DEAL as corroboration.
    "DEAL": ("execution", "deal"),
    "POSITION": ("position",),
    "DEPOSIT": ("cash_transfer", "funding_event"),
    "WITHDRAWAL": ("cash_transfer", "funding_event"),
    "ACCOUNT": ("account",),
    "BALANCE": ("balance",),
    "EQUITY": ("equity",),
    "MARGIN": ("margin",),
    "BUYING_POWER": ("buying_power",),
    "SYMBOL": ("symbol",),
    "PRICE": ("price",),
    "GATEWAY": ("gateway",),
    "SESSION": ("session",),
    "AUTHENTICATION": ("authentication",),
    "ENDPOINT": ("endpoint",),
    "CONNECTION": ("connection",),
    "INSTRUMENT": ("instrument",),
    "MARKET_DATA": ("market_data",),
    "QUOTE": ("quote",),
    # HISTORY is a coverage/context class. It is not a replacement for the
    # underlying order/execution/trade records.
    "HISTORY": ("history",),
    "ACTIVITY": ("activity",),
    # Reputation is composed from Registry-derived evidence classes. Keep these
    # mappings explicit so eligibility, DAS and UCS share one semantic contract.
    "REVIEW": ("review",),
    "REFERENCE": ("reference",),
    "COUNTERPARTY_RECORD": ("counterparty_record",),
    "EXTERNAL_VALIDATION": ("external_validation",),
    "DIVIDEND_INCOME": ("corporate_action",),
    "FEE_COMMISSION": ("trade_cost",),
    "ADJUSTMENT": ("balance_adjustment",),
    # CUSTOM remains surface-resolved at eligibility time.
    "CUSTOM": ("provider_report",),
}


CUSTOM_EVIDENCE_SURFACE_MAP: dict[str, tuple[str, ...]] = {
    "account_statistics": ("provider_report",),
    "trade_statistics_for_charts": ("provider_report",),
    "default": ("provider_report",),
}


_CANONICAL: dict[str, str] = {
    "TERMINAL": "TERMINAL",
    "TERMINALS": "TERMINAL",
    "USER": "USER",
    "USERS": "USER",
    "BROKER": "BROKER",
    "BROKERS": "BROKER",
    "SERVER": "SERVER",
    "SERVERS": "SERVER",
    "GATEWAY": "GATEWAY",
    "GATEWAYS": "GATEWAY",
    "SESSION": "SESSION",
    "SESSIONS": "SESSION",
    "AUTHENTICATION": "AUTHENTICATION",
    "AUTHENTICATIONS": "AUTHENTICATION",
    "CONFIGURATION": "CONFIGURATION",
    "CONFIGURATIONS": "CONFIGURATION",
    "CONFIG": "CONFIGURATION",
    "ENDPOINT": "ENDPOINT",
    "ENDPOINTS": "ENDPOINT",
    "CONNECTION": "CONNECTION",
    "CONNECTIONS": "CONNECTION",
    "INSTRUMENT": "INSTRUMENT",
    "INSTRUMENTS": "INSTRUMENT",
    "TRADE": "TRADE",
    "TRADES": "TRADE",
    "ORDER": "ORDER",
    "ORDERS": "ORDER",
    "EXECUTION": "EXECUTION",
    "EXECUTIONS": "EXECUTION",
    "DEAL": "DEAL",
    "DEALS": "DEAL",
    "POSITION": "POSITION",
    "POSITIONS": "POSITION",
    "SYMBOL": "SYMBOL",
    "SYMBOLS": "SYMBOL",
    "PRICE": "PRICE",
    "PRICES": "PRICE",
    "QUOTE": "QUOTE",
    "QUOTES": "QUOTE",
    "MARKET_DATA": "MARKET_DATA",
    "MARKETDATA": "MARKET_DATA",
    "HISTORY": "HISTORY",
    "ACTIVITY": "ACTIVITY",
    "REVIEW": "REVIEW",
    "REVIEWS": "REVIEW",
    "REFERENCE": "REFERENCE",
    "REFERENCES": "REFERENCE",
    "COUNTERPARTY_RECORD": "COUNTERPARTY_RECORD",
    "COUNTERPARTY_RECORDS": "COUNTERPARTY_RECORD",
    "EXTERNAL_VALIDATION": "EXTERNAL_VALIDATION",
    "EXTERNAL_VALIDATIONS": "EXTERNAL_VALIDATION",
    "ACCOUNT": "ACCOUNT",
    "ACCOUNTS": "ACCOUNT",
    "BALANCE": "BALANCE",
    "BALANCES": "BALANCE",
    "EQUITY": "EQUITY",
    "EQUITIES": "EQUITY",
    "MARGIN": "MARGIN",
    "MARGINS": "MARGIN",
    "BUYING_POWER": "BUYING_POWER",
    "CASH_BALANCE": "CASH_BALANCE",
    "CASH_BALANCES": "CASH_BALANCE",
    "CASH_TRANSFER": "CASH_TRANSFER",
    "CASH_TRANSFERS": "CASH_TRANSFER",
    "FUNDING_EVENT": "FUNDING_EVENT",
    "FUNDING_EVENTS": "FUNDING_EVENT",
    "SETTLEMENT_INSTRUCTION": "SETTLEMENT_INSTRUCTION",
    "SETTLEMENT_INSTRUCTIONS": "SETTLEMENT_INSTRUCTION",
    "SETTLEMENT_CONFIRMATION": "SETTLEMENT_CONFIRMATION",
    "SETTLEMENT_CONFIRMATIONS": "SETTLEMENT_CONFIRMATION",
    "CUSTODY_HOLDING": "CUSTODY_HOLDING",
    "CUSTODY_HOLDINGS": "CUSTODY_HOLDING",
    "CORPORATE_ACTION": "CORPORATE_ACTION",
    "CORPORATE_ACTIONS": "CORPORATE_ACTION",
    "BANK_STATEMENT": "BANK_STATEMENT",
    "BANK_STATEMENTS": "BANK_STATEMENT",
    "LETTER_OF_CREDIT": "LETTER_OF_CREDIT",
    "LETTERS_OF_CREDIT": "LETTER_OF_CREDIT",
    "BANK_GUARANTEE": "BANK_GUARANTEE",
    "BANK_GUARANTEES": "BANK_GUARANTEE",
    "COLLATERAL": "COLLATERAL",
    "PAYMENT": "PAYMENT",
    "PAYMENTS": "PAYMENT",
    "TRADE_COST": "TRADE_COST",
    "TRADE_COSTS": "TRADE_COST",
    "BALANCE_ADJUSTMENT": "BALANCE_ADJUSTMENT",
    "BALANCE_ADJUSTMENTS": "BALANCE_ADJUSTMENT",
    "PROVIDER_REPORT": "PROVIDER_REPORT",
    "PROVIDER_REPORTS": "PROVIDER_REPORT",
    "EVIDENCE_RECORD": "EVIDENCE_RECORD",
    "VERIFICATION_RESULT": "VERIFICATION_RESULT",
    "REGISTRY_SNAPSHOT": "REGISTRY_SNAPSHOT",
    "VERIFICATION_ARTIFACT": "VERIFICATION_ARTIFACT",
    "AUDIT_EVENT": "AUDIT_EVENT",
    "PROVENANCE": "PROVENANCE",
    "HASH": "HASH",

    # Canonical claim-state evidence classes.
    #
    # Claim Operations exposes the materialized lower-pillar claim state using
    # both singular and plural surface labels in different layers. They
    # represent the same canonical evidence class and must reconcile to one
    # bucket for eligibility, required-class coverage and inventory rendering.
    "IDENTITY_CLAIM": "IDENTITY_CLAIM",
    "IDENTITY_CLAIMS": "IDENTITY_CLAIM",
    "INFRASTRUCTURE_CLAIM": "INFRASTRUCTURE_CLAIM",
    "INFRASTRUCTURE_CLAIMS": "INFRASTRUCTURE_CLAIM",
    "FINANCIAL_CLAIM": "FINANCIAL_CLAIM",
    "FINANCIAL_CLAIMS": "FINANCIAL_CLAIM",
    "TRADING_CLAIM": "TRADING_CLAIM",
    "TRADING_CLAIMS": "TRADING_CLAIM",
    "RISK_CLAIM": "RISK_CLAIM",
    "RISK_CLAIMS": "RISK_CLAIM",
    "GOVERNANCE_CLAIM": "GOVERNANCE_CLAIM",
    "GOVERNANCE_CLAIMS": "GOVERNANCE_CLAIM",
    "DUE_DILIGENCE_CLAIM": "DUE_DILIGENCE_CLAIM",
    "DUE_DILIGENCE_CLAIMS": "DUE_DILIGENCE_CLAIM",
    "TRANSPARENCY_CLAIM": "TRANSPARENCY_CLAIM",
    "TRANSPARENCY_CLAIMS": "TRANSPARENCY_CLAIM",
    "INTEGRITY_CLAIM": "INTEGRITY_CLAIM",
    "INTEGRITY_CLAIMS": "INTEGRITY_CLAIM",
    "COMPLIANCE_CLAIM": "COMPLIANCE_CLAIM",
    "COMPLIANCE_CLAIMS": "COMPLIANCE_CLAIM",
    "REPUTATION_CLAIM": "REPUTATION_CLAIM",
    "REPUTATION_CLAIMS": "REPUTATION_CLAIM",

    "INTEGRITY_SCAN": "INTEGRITY_SCAN",
    "EVIDENCE_GRAPH": "EVIDENCE_GRAPH",
}


def _token(value: object) -> str:
    return str(value or "").strip().upper().replace("-", "_").replace(" ", "_")


def canonical_evidence_type(value: object) -> str:
    """Return the legacy/storage canonical class without applying semantic remapping."""
    token = _token(value)
    return _CANONICAL.get(token, token)


def _surface_token(surface: object) -> str:
    return str(surface or "").strip().lower().replace("-", "_").replace(" ", "_")


def semantic_types_for_evidence_type(
    value: object,
    *,
    custom_surface: object | None = None,
) -> tuple[str, ...]:
    """Return the frozen provider-neutral semantic classes for one evidence object."""
    token = _token(value)
    if token == "CUSTOM":
        surface = _surface_token(custom_surface)
        return CUSTOM_EVIDENCE_SURFACE_MAP.get(
            surface,
            CUSTOM_EVIDENCE_SURFACE_MAP["default"],
        )

    mapped = EVIDENCE_TYPE_SEMANTIC_MAP.get(token)
    if mapped:
        return mapped

    canonical = canonical_evidence_type(value)
    return (canonical.lower(),) if canonical else ()


def raw_evidence_types_for_semantic_type(
    value: object,
) -> tuple[str, ...]:
    """Return registered Evidence Explorer/storage classes that realize a semantic type."""
    semantic = _surface_token(value)
    if not semantic:
        return ()
    matches = tuple(
        raw_type
        for raw_type, semantic_types in EVIDENCE_TYPE_SEMANTIC_MAP.items()
        if semantic in semantic_types
    )
    return tuple(sorted(set(matches)))


def primary_semantic_evidence_type(
    value: object,
    *,
    custom_surface: object | None = None,
) -> str:
    """Return the one storage/claim bucket used to avoid duplicating one object."""
    values = semantic_types_for_evidence_type(
        value,
        custom_surface=custom_surface,
    )
    return values[0] if values else ""


def is_dynamic_evidence_type(value: object) -> bool:
    return _token(value) == "CUSTOM"


def equivalent_semantic_evidence_type(
    left: object,
    right: object,
    *,
    custom_surface: object | None = None,
) -> bool:
    left_values = set(
        semantic_types_for_evidence_type(left, custom_surface=custom_surface)
    )
    right_values = set(
        semantic_types_for_evidence_type(right, custom_surface=custom_surface)
    )
    return bool(left_values and right_values and left_values.intersection(right_values))


def storage_collection_key(value: object) -> str:
    canonical = canonical_evidence_type(value).upper()
    return {
        "MARKET_DATA": "market_data",
        "BUYING_POWER": "buying_power",
        "COLLATERAL": "collateral",
        "ACCOUNT": "accounts",
        "BALANCE": "balances",
        "EQUITY": "equities",
        "MARGIN": "margins",
        "POSITION": "positions",
        "TRADE": "trades",
        "ORDER": "orders",
        "EXECUTION": "executions",
        "DEAL": "deals",
        "BROKER": "brokers",
        "USER": "users",
        "AUTHENTICATION": "authentications",
        "CONFIGURATION": "configurations",
        "CONNECTION": "connections",
        "INSTRUMENT": "instruments",
        "QUOTE": "quotes",
        "PRICE": "prices",
        "CASH_BALANCE": "cash_balances",
        "CASH_TRANSFER": "cash_transfers",
        "DEPOSIT": "deposits",
        "WITHDRAWAL": "withdrawals",
        "FUNDING_EVENT": "funding_events",
        "SETTLEMENT_INSTRUCTION": "settlement_instructions",
        "SETTLEMENT_CONFIRMATION": "settlement_confirmations",
        "CUSTODY_HOLDING": "custody_holdings",
        "CORPORATE_ACTION": "corporate_actions",
        "BANK_STATEMENT": "bank_statements",
        "LETTER_OF_CREDIT": "letters_of_credit",
        "BANK_GUARANTEE": "bank_guarantees",
        "PAYMENT": "payments",
        "TERMINAL": "terminals",
        "SERVER": "servers",
        "GATEWAY": "gateways",
        "SESSION": "sessions",
        "ENDPOINT": "endpoints",
        "SYMBOL": "symbols",
        "HISTORY": "history",
        "ACTIVITY": "activity",
        # Reputation Registry classes use explicit semantic storage buckets.
        # Keep these names stable so eligibility and downstream projections do
        # not depend on the generic ``canonical.lower() + "s"`` fallback.
        "REVIEW": "reviews",
        "REFERENCE": "references",
        "COUNTERPARTY_RECORD": "counterparty_records",
        "EXTERNAL_VALIDATION": "external_validations",
        "TRADE_COST": "trade_cost",
        "BALANCE_ADJUSTMENT": "balance_adjustment",
        "PROVIDER_REPORT": "provider_report",
        "EVIDENCE_RECORD": "evidence_records",
        "VERIFICATION_RESULT": "verification_results",
        "REGISTRY_SNAPSHOT": "registry_snapshots",
        "VERIFICATION_ARTIFACT": "verification_artifacts",
    }.get(canonical, canonical.lower() + "s")


def equivalent_evidence_type(left: object, right: object) -> bool:
    l = canonical_evidence_type(left)
    r = canonical_evidence_type(right)
    return bool(l) and bool(r) and l == r


__all__ = [
    "CUSTOM_EVIDENCE_SURFACE_MAP",
    "EVIDENCE_TYPE_SEMANTIC_MAP",
    "canonical_evidence_type",
    "equivalent_evidence_type",
    "equivalent_semantic_evidence_type",
    "is_dynamic_evidence_type",
    "primary_semantic_evidence_type",
    "semantic_types_for_evidence_type",
    "raw_evidence_types_for_semantic_type",
    "storage_collection_key",
]
