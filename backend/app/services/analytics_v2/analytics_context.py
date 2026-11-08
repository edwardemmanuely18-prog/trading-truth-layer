from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from .models import AnalyticsScope


EVIDENCE_KEY_ALIASES = {
    # Identity / account
    "user": "user",
    "users": "user",
    "identity": "user",
    "authentication": "authentication",
    "auth": "authentication",
    "configuration": "configurations",
    "config": "configurations",
    "configurations": "configurations",
    "account": "account",
    "accounts": "account",
    "broker": "broker",
    "brokers": "broker",

    # Infrastructure
    "terminal": "terminal",
    "terminals": "terminal",
    "gateway": "gateway",
    "gateways": "gateway",
    "session": "sessions",
    "sessions": "sessions",
    "connection": "connections",
    "connections": "connections",
    "endpoint": "endpoints",
    "endpoints": "endpoints",
    "synchronization": "synchronization",
    "synchronisations": "synchronization",
    "sync": "sync",

    # Trading / market
    "trade": "trades",
    "trades": "trades",
    "order": "orders",
    "orders": "orders",
    "execution": "executions",
    "executions": "executions",
    "deal": "deals",
    "deals": "deals",
    "position": "positions",
    "positions": "positions",
    "symbol": "symbols",
    "symbols": "symbols",
    "price": "prices",
    "prices": "prices",
    "quote": "quotes",
    "quotes": "quotes",
    "market_data": "market_data",
    "marketdata": "market_data",

    # Capital / financial
    "balance": "balances",
    "balances": "balances",
    "equity": "equities",
    "equities": "equities",
    "margin": "margins",
    "margins": "margins",
    "buying_power": "buying_power",
    "cash_balance": "cash_balances",
    "cash_balances": "cash_balances",
    "cash_transfer": "cash_transfers",
    "cash_transfers": "cash_transfers",
    "funding_event": "funding_events",
    "funding_events": "funding_events",
    "deposit": "deposits",
    "deposits": "deposits",
    "withdrawal": "withdrawals",
    "withdrawals": "withdrawals",

    # Settlement / custody / banking
    "settlement_instruction": "settlement_instructions",
    "settlement_instructions": "settlement_instructions",
    "settlement_confirmation": "settlement_confirmations",
    "settlement_confirmations": "settlement_confirmations",
    "custody_holding": "custody_holdings",
    "custody_holdings": "custody_holdings",
    "corporate_action": "corporate_actions",
    "corporate_actions": "corporate_actions",
    "bank_statement": "bank_statements",
    "bank_statements": "bank_statements",
    "letter_of_credit": "letters_of_credit",
    "letters_of_credit": "letters_of_credit",
    "bank_guarantee": "bank_guarantees",
    "bank_guarantees": "bank_guarantees",

    # Financial statements
    "financial": "financial",
    "financial_statement": "financial_statements",
    "financial_statements": "financial_statements",
    "revenue": "revenues",
    "revenues": "revenues",
    "expense": "expenses",
    "expenses": "expenses",
    "asset": "assets",
    "assets": "assets",
    "liability": "liabilities",
    "liabilities": "liabilities",
    "cash_flow": "cash_flows",
    "cash_flows": "cash_flows",

    # Governance / transparency / integrity
    "policy": "policies",
    "policies": "policies",
    "approval": "approvals",
    "approvals": "approvals",
    "approval_record": "approvals",
    "approval_records": "approvals",
    "workflow": "workflows",
    "workflows": "workflows",
    "workflow_record": "workflows",
    "workflow_records": "workflows",
    "decision": "decisions",
    "decisions": "decisions",
    "decision_record": "decisions",
    "decision_records": "decisions",
    "control": "controls",
    "controls": "controls",
    "control_record": "controls",
    "control_records": "controls",
    "policy_record": "policies",
    "policy_records": "policies",
    "disclosure": "disclosures",
    "disclosures": "disclosures",
    "audit_event": "audit_events",
    "audit_events": "audit_events",
    "review": "reviews",
    "reviews": "reviews",
    "challenge": "challenges",
    "challenges": "challenges",
    "dispute": "disputes",
    "disputes": "disputes",
    "integrity_record": "integrity_records",
    "integrity_records": "integrity_records",

    # Reputation / compliance
    "reference": "references",
    "references": "references",
    "counterparty": "counterparties",
    "counterparties": "counterparties",
    "external_validation": "external_validations",
    "external_validations": "external_validations",
    "compliance": "compliance",
    "license": "licensing",
    "licensing": "licensing",
    "jurisdiction": "jurisdictions",
    "jurisdictions": "jurisdictions",
    "dividend_income": "dividend_income",
    "fee_commission": "fee_commissions",
    "adjustment": "adjustments",
    "adjustments": "adjustments",
    "instrument": "instruments",
    "instruments": "instruments",
    "history": "history",
    "activity": "activity",
    "activities": "activity",

    # Institutional source objects and source-produced metrics. These aliases
    # preserve their typed semantic class in DAS; they do not synthesize values.
    "institutional_source_record": "institutional_source_records",
    "institutional_source_records": "institutional_source_records",
    "source_metric": "source_metrics",
    "source_metrics": "source_metrics",
    "risk_position": "risk_positions",
    "risk_positions": "risk_positions",
    "risk_snapshot": "risk_snapshots",
    "risk_snapshots": "risk_snapshots",
    "risk_limit": "risk_limits",
    "risk_limits": "risk_limits",
    "risk_limit_breach": "risk_limit_breaches",
    "risk_limit_breaches": "risk_limit_breaches",
    "risk_override_event": "risk_override_events",
    "risk_override_events": "risk_override_events",
    "stress_test": "stress_tests",
    "stress_tests": "stress_tests",
    "legal_entity": "legal_entities",
    "legal_entities": "legal_entities",
    "ownership_record": "ownership_records",
    "ownership_records": "ownership_records",
    "system_asset": "system_assets",
    "system_assets": "system_assets",
    "incident_record": "incident_records",
    "incident_records": "incident_records",
    "recovery_test": "recovery_tests",
    "recovery_tests": "recovery_tests",
    "financial_statement": "financial_statements",
    "ledger_entry": "ledger_entries",
    "ledger_entries": "ledger_entries",
    "custody_holding": "custody_holdings",
    "policy_record": "policies",
    "approval_record": "approvals",
    "board_record": "board_records",
    "exception_record": "exception_records",
    "remediation_record": "remediation_records",
    "questionnaire_response": "questionnaire_responses",
    "supporting_document": "supporting_documents",
    "diligence_open_item": "diligence_open_items",
    "disclosure_document": "disclosure_documents",
    "publication_event": "publication_events",
    "version_record": "version_records",
    "content_hash": "content_hashes",
    "digital_signature": "digital_signatures",
    "reconciliation_item": "reconciliation_items",
    "license_record": "license_records",
    "filing_receipt": "filing_receipts",
    "regulatory_notice": "regulatory_notices",
    "control_test": "control_tests",
    "public_case": "public_cases",
    "litigation_docket": "litigation_dockets",
    "regulatory_finding": "regulatory_findings",
    "dispute_resolution": "dispute_resolutions",
}

SEMANTIC_EVIDENCE_KEYS = (
    "user",
    "authentication",
    "account",
    "configurations",
    "broker",
    "terminal",
    "gateway",
    "sessions",
    "connections",
    "endpoints",
    "synchronization",
    "sync",
    "trades",
    "orders",
    "executions",
    "deals",
    "positions",
    "symbols",
    "prices",
    "quotes",
    "market_data",
    "balances",
    "equities",
    "margins",
    "buying_power",
    "cash_balances",
    "cash_transfers",
    "funding_events",
    "deposits",
    "withdrawals",
    "settlement_instructions",
    "settlement_confirmations",
    "custody_holdings",
    "corporate_actions",
    "bank_statements",
    "letters_of_credit",
    "bank_guarantees",
    "collateral",
    "payments",
    "financial",
    "financial_statements",
    "revenues",
    "expenses",
    "assets",
    "liabilities",
    "cash_flows",
    "policies",
    "approvals",
    "workflows",
    "decisions",
    "controls",
    "reviews",
    "challenges",
    "disputes",
    "disclosures",
    "audit_events",
    "integrity_records",
    "references",
    "counterparties",
    "external_validations",
    "compliance",
    "licensing",
    "jurisdictions",
    "institutional_source_records",
    "source_metrics",
    "risk_positions",
    "risk_snapshots",
    "risk_limits",
    "risk_limit_breaches",
    "risk_override_events",
    "stress_tests",
    "legal_entities",
    "ownership_records",
    "system_assets",
    "incident_records",
    "recovery_tests",
    "ledger_entries",
    "board_records",
    "exception_records",
    "remediation_records",
    "questionnaire_responses",
    "supporting_documents",
    "diligence_open_items",
    "disclosure_documents",
    "publication_events",
    "version_records",
    "content_hashes",
    "digital_signatures",
    "reconciliation_items",
    "license_records",
    "filing_receipts",
    "regulatory_notices",
    "control_tests",
    "public_cases",
    "litigation_dockets",
    "regulatory_findings",
    "dispute_resolutions",
)


class AnalyticsContextError(ValueError):
    pass


def _canonical_evidence_key(key: Any) -> str:
    """Normalize Registry evidence keys to the DAS semantic vocabulary."""
    raw = getattr(key, "value", key)
    normalized = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
    return EVIDENCE_KEY_ALIASES.get(normalized, normalized)


def _collection(value: Any) -> tuple[Any, ...]:
    if value is None:
        return ()
    if isinstance(value, tuple):
        return value
    if isinstance(value, list):
        return tuple(value)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return tuple(value)
    raise AnalyticsContextError(
        f"Evidence collection must be a sequence, got {type(value)!r}."
    )


class AnalyticsContext:
    """Canonical claim-scoped DAS input boundary."""

    __slots__ = (
        "scope",
        "evidence",
        "registry_snapshot_id",
        "warnings",
        "limitations",
        "metadata",
        "normalized_calculation_context",
    )

    def __init__(
        self,
        *,
        scope: AnalyticsScope,
        evidence: Mapping[str, Sequence[Any]],
        registry_snapshot_id: str | None = None,
        warnings: Sequence[str] = (),
        limitations: Sequence[str] = (),
        metadata: Mapping[str, Any] | None = None,
        normalized_calculation_context: Any | None = None,
    ) -> None:
        if scope.workspace_id <= 0:
            raise AnalyticsContextError("workspace_id must be positive.")
        if (
            scope.period_start is not None
            and scope.period_end is not None
            and scope.period_start > scope.period_end
        ):
            raise AnalyticsContextError(
                "period_start cannot be after period_end."
            )

        normalized: dict[str, tuple[Any, ...]] = {
            key: ()
            for key in SEMANTIC_EVIDENCE_KEYS
        }

        for key, value in evidence.items():
            canonical_key = _canonical_evidence_key(key)
            collection = _collection(value)
            normalized[canonical_key] = normalized.get(canonical_key, ()) + collection

        self.scope = scope
        self.evidence = normalized
        self.registry_snapshot_id = registry_snapshot_id
        self.warnings = tuple(str(item) for item in warnings)
        self.limitations = tuple(str(item) for item in limitations)
        self.metadata = dict(metadata or {})
        self.normalized_calculation_context = normalized_calculation_context

    def get(self, key: str) -> tuple[Any, ...]:
        return tuple(self.evidence.get(key, ()))

    def count(self, key: str) -> int:
        return len(self.get(key))

    def all_objects(self) -> tuple[Any, ...]:
        result: list[Any] = []
        for collection in self.evidence.values():
            result.extend(collection)
        return tuple(result)

    @property
    def workspace_id(self) -> int:
        return self.scope.workspace_id

    @property
    def claim_id(self) -> int | None:
        return self.scope.claim_id

    @property
    def generated_at(self) -> datetime:
        value = self.metadata.get("generated_at")
        if isinstance(value, datetime):
            return value
        return datetime.utcnow()
