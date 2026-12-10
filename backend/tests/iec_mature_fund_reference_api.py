"""Meridian Crown Capital Partners synthetic mature-fund reference API.

This is an additive, in-memory TEST fixture. It reuses the reviewed IEC Lab HTTP
contract but serves on its own 127.0.0.1:8878 loopback address with separately
allowlisted source identities for a broader synthetic institutional population.
It never writes a database, authorizes production mappings, or emits TTL verdicts.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib
import json
import os
import re
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

INSTITUTION_NAME = "Meridian Crown Capital Partners (Synthetic)"
FIXTURE_MARKER = "TTL_MATURE_FUND_REFERENCE_MCC_V1"
API_VERSION = "1.1"
EXPECTED_HOST = "127.0.0.1"
EXPECTED_PORT = 8878
REQUIRED_CONFIRMATION_ENV = "TTL_MATURE_FUND_LOCAL_CONFIRMATION"
REQUIRED_CONFIRMATION = "RUN_MERIDIAN_CROWN_MATURE_FUND_API_LOCAL"
DEFAULT_SCOPE_RUN_ID = "079169a1964b409b"  # Existing lab scope shown by the user; native IDs get a separate MCC namespace.

# This local TEST fixture simulates a provider that returns bounded multi-record pages.
# Page width is server-side source behavior; the IEC request contract remains unchanged.
MATURE_MAX_RECORDS_PER_PAGE = 10

STRATEGIES: tuple[dict[str, Any], ...] = (
    {
        "strategy_id": "MCC-STRAT-GLOBAL-MACRO",
        "strategy_code": "GLOBAL_MACRO",
        "strategy_name": "Meridian Crown Global Macro",
        "strategy_type": "GLOBAL_MACRO",
        "strategy_aum_usd": 7_500_000.0,
        "allocation_ratio": 0.3505,
        "primary_markets": ["FX", "SOVEREIGN_RATES", "GOLD", "SILVER", "ENERGY"],
    },
    {
        "strategy_id": "MCC-STRAT-EQUITY-LONG-SHORT",
        "strategy_code": "EQUITY_LONG_SHORT",
        "strategy_name": "Meridian Crown Equity Long/Short",
        "strategy_type": "EQUITY_LONG_SHORT",
        "strategy_aum_usd": 6_100_000.0,
        "allocation_ratio": 0.2850,
        "primary_markets": ["DEVELOPED_EQUITIES", "INDEX_FUTURES", "SINGLE_STOCK_OPTIONS"],
    },
    {
        "strategy_id": "MCC-STRAT-SYSTEMATIC-FUTURES",
        "strategy_code": "SYSTEMATIC_FUTURES",
        "strategy_name": "Meridian Crown Systematic Futures",
        "strategy_type": "SYSTEMATIC_FUTURES",
        "strategy_aum_usd": 4_200_000.0,
        "allocation_ratio": 0.1963,
        "primary_markets": ["RATES_FUTURES", "EQUITY_INDEX_FUTURES", "COMMODITIES"],
    },
    {
        "strategy_id": "MCC-STRAT-CREDIT-RELATIVE-VALUE",
        "strategy_code": "CREDIT_RELATIVE_VALUE",
        "strategy_name": "Meridian Crown Credit Relative Value",
        "strategy_type": "CREDIT_RELATIVE_VALUE",
        "strategy_aum_usd": 3_600_000.0,
        "allocation_ratio": 0.1682,
        "primary_markets": ["CREDIT", "CORPORATE_BONDS", "RATES_SPREADS", "CASH_BONDS"],
    },
)

# Added fields are source-native institution data, not TTL canonical type claims.
# Each metric is tied to one declared source record type. The source contract only
# exposes fields supported by IEC's current v1.1 capability/metric validators.

def _metric(
    value: int | float,
    unit: str,
    input_record_type: str,
    quantity_kind: str,
    description: str,
    *,
    currency: str | None = None,
    strategy_values: list[int | float] | None = None,
) -> dict[str, Any]:
    return {
        "value": value,
        "unit": unit,
        "currency": currency,
        "input_record_type": input_record_type,
        "quantity_kind": quantity_kind,
        "description": description,
        "methodology_name": "Meridian Crown source-reported calculation (synthetic)",
        "methodology_version": "MCC-METRIC-1.0",
        "strategy_values": strategy_values,
    }


# One/two source-native family groups per institutional system. The pre-existing
# audited source families from Wave 17B are retained in addition to these groups.
_EXTRA_GROUPS: dict[str, list[tuple[str, dict[str, dict[str, Any]], dict[str, dict[str, Any]]]]] = {
    "IDENTITY": [
        (
            "MCC_IDENTITY_OWNERSHIP_CONTROLS",
            {
                "MCC_BENEFICIAL_OWNER": {"owner_ref": "MCC-OWNER-004", "ownership_percentage": 31.5, "ownership_basis": "VOTING_RIGHTS", "effective_from": "2026-01-01T00:00:00Z", "jurisdiction": "GB"},
                "MCC_ENTITY_STRUCTURE": {"relationship_id": "MCC-REL-010", "parent_entity_ref": "MCC-GP-001", "child_entity_ref": "MCC-FUND-001", "ownership_share": 100.0, "relationship_status": "ACTIVE"},
                "MCC_AUTHORIZED_PERSON": {"person_ref": "MCC-PERSON-008", "role_title": "Chief Investment Officer", "authority_status": "ACTIVE", "authority_limit_usd": 5_000_000.0},
            },
            {
                "beneficial_owner_count": _metric(4, "count", "MCC_BENEFICIAL_OWNER", "COUNT", "Count of disclosed beneficial owners", strategy_values=[4, 4, 3, 4]),
                "ownership_concentration_pct": _metric(68.5, "percent", "MCC_ENTITY_STRUCTURE", "PERCENTAGE", "Largest disclosed ownership interest as reported", strategy_values=[68.5, 68.5, 72.0, 65.0]),
                "active_authorized_person_count": _metric(8, "count", "MCC_AUTHORIZED_PERSON", "COUNT", "Number of active authorized persons", strategy_values=[8, 7, 6, 5]),
            },
        ),
        (
            "MCC_IDENTITY_KYC_SCREENING",
            {
                "MCC_KYC_CASE": {"kyc_case_id": "MCC-KYC-2026-014", "subject_ref": "MCC-ENTITY-001", "risk_rating": "MEDIUM", "review_status": "COMPLETE", "next_review_at": "2027-02-01T00:00:00Z"},
                "MCC_SANCTIONS_SCREENING": {"screening_id": "MCC-SCR-026", "subject_ref": "MCC-ENTITY-001", "match_count": 0, "resolution_status": "CLOSED_NO_MATCH", "screened_at": "2026-09-29T12:00:00Z"},
                "MCC_ONBOARDING_REVIEW": {"onboarding_id": "MCC-ONB-005", "onboarding_status": "APPROVED", "cycle_hours": 54.0, "reviewer_role": "COMPLIANCE_REVIEWER"},
            },
            {
                "kyc_refresh_completion_pct": _metric(97.0, "percent", "MCC_KYC_CASE", "PERCENTAGE", "Completed KYC refresh reviews / reviews due", strategy_values=[97.0, 96.0, 99.0, 94.0]),
                "sanctions_unresolved_match_count": _metric(0, "count", "MCC_SANCTIONS_SCREENING", "COUNT", "Unresolved sanctions matches reported by source", strategy_values=[0, 0, 0, 0]),
                "onboarding_cycle_hours": _metric(54.0, "hour", "MCC_ONBOARDING_REVIEW", "DURATION", "Elapsed time for the source onboarding workflow", strategy_values=[54.0, 61.0, 42.0, 68.0]),
            },
        ),
    ],
    "INFRASTRUCTURE": [
        (
            "MCC_INFRASTRUCTURE_RESILIENCE",
            {
                "MCC_VENDOR_SERVICE": {"vendor_service_id": "MCC-VS-003", "service_name": "Portfolio Risk Platform", "criticality": "CRITICAL", "service_status": "ACTIVE", "rto_minutes": 30.0},
                "MCC_RECOVERY_EXERCISE": {"exercise_id": "MCC-DR-2026-02", "exercise_type": "REGION_FAILOVER", "exercise_result": "PASS", "recovery_minutes": 21.0, "tested_at": "2026-09-18T08:00:00Z"},
                "MCC_CONTINUITY_TEST": {"continuity_test_id": "MCC-BCP-009", "test_status": "PASS", "participants_count": 14, "issues_open": 0},
                "MCC_CHANGE_RELEASE": {"release_id": "MCC-REL-2026.09.4", "change_risk": "MEDIUM", "deployment_status": "COMPLETED", "rollback_tested": True},
            },
            {
                "vendor_critical_service_count": _metric(6, "count", "MCC_VENDOR_SERVICE", "COUNT", "Critical vendor services inventoried", strategy_values=[6, 5, 4, 6]),
                "recovery_time_objective_minutes": _metric(30.0, "minute", "MCC_RECOVERY_EXERCISE", "DURATION", "Recovery time observed in the source exercise", strategy_values=[21.0, 28.0, 18.0, 30.0]),
                "continuity_open_issue_count": _metric(0, "count", "MCC_CONTINUITY_TEST", "COUNT", "Open issues from continuity tests", strategy_values=[0, 1, 0, 0]),
            },
        ),
        (
            "MCC_INFRASTRUCTURE_ACCESS_SECURITY",
            {
                "MCC_ACCESS_CONTROL_REVIEW": {"access_review_id": "MCC-IAM-2026-Q3", "privileged_accounts_reviewed": 42, "exceptions_open": 1, "review_status": "COMPLETE"},
                "MCC_PATCH_COMPLIANCE": {"patch_report_id": "MCC-PATCH-2026-09", "eligible_assets": 183, "patched_assets": 178, "report_status": "PUBLISHED"},
                "MCC_SECURITY_INCIDENT": {"security_incident_id": "MCC-SEC-013", "severity": "LOW", "incident_status": "CLOSED", "containment_minutes": 16.0},
            },
            {
                "privileged_access_review_pct": _metric(97.6, "percent", "MCC_ACCESS_CONTROL_REVIEW", "PERCENTAGE", "Privileged identities reviewed in the reporting window", strategy_values=[97.6, 96.4, 98.1, 95.7]),
                "patch_compliance_pct": _metric(97.3, "percent", "MCC_PATCH_COMPLIANCE", "PERCENTAGE", "Eligible assets patched within the source policy window", strategy_values=[97.3, 96.8, 99.0, 95.2]),
                "security_incident_containment_minutes": _metric(16.0, "minute", "MCC_SECURITY_INCIDENT", "DURATION", "Source-reported containment duration", strategy_values=[16.0, 24.0, 11.0, 19.0]),
            },
        ),
    ],
    "FINANCIAL": [
        (
            "MCC_FINANCIAL_NAV_VALUATION",
            {
                "MCC_NAV_RECONCILIATION": {"nav_reconciliation_id": "MCC-NAV-2026-09-30", "administrator_nav_usd": 21_400_000.0, "internal_nav_usd": 21_385_000.0, "break_amount_usd": 15_000.0, "reconciliation_status": "UNDER_REVIEW"},
                "MCC_VALUATION_OBSERVATION": {"valuation_observation_id": "MCC-VAL-219", "instrument_id": "MCC-BOND-2029-A", "valuation_price": 98.47, "price_currency": "USD", "valuation_source": "INDEPENDENT_VENDOR"},
                "MCC_CASH_FLOW": {"cash_flow_id": "MCC-CF-882", "flow_type": "INVESTOR_SUBSCRIPTION", "amount": 425_000.0, "currency": "USD", "settlement_status": "SETTLED"},
            },
            {
                "nav_reconciliation_break_usd": _metric(15_000.0, "USD", "MCC_NAV_RECONCILIATION", "MONETARY", "Difference between administrator and internal NAV values", currency="USD", strategy_values=[5_000.0, 8_000.0, 1_000.0, 1_000.0]),
                "monthly_net_flow_usd": _metric(425_000.0, "USD", "MCC_CASH_FLOW", "MONETARY", "Source-reported net subscriptions less redemptions", currency="USD", strategy_values=[150_000.0, 125_000.0, 95_000.0, 55_000.0]),
                "valuation_observation_count": _metric(73, "count", "MCC_VALUATION_OBSERVATION", "COUNT", "Number of instrument valuation observations", strategy_values=[18, 26, 15, 14]),
            },
        ),
        (
            "MCC_FINANCIAL_EXPENSES_CAPITAL",
            {
                "MCC_CAPITAL_ACTIVITY": {"capital_activity_id": "MCC-CAP-032", "activity_type": "REDEMPTION_NOTICE", "amount": 180_000.0, "currency": "USD", "activity_status": "PENDING_SETTLEMENT"},
                "MCC_FEE_ACCRUAL": {"fee_accrual_id": "MCC-FEE-2026-Q3", "management_fee_usd": 118_500.0, "performance_fee_usd": 72_000.0, "accrual_status": "REVIEWED"},
                "MCC_RECEIVABLE_PAYABLE": {"balance_item_id": "MCC-AP-083", "balance_type": "PAYABLE", "amount": 47_250.0, "currency": "USD", "due_date": "2026-10-30T00:00:00Z"},
                "MCC_FINANCIAL_AUDIT_FINDING": {"audit_finding_id": "MCC-FIN-AUD-004", "finding_severity": "LOW", "finding_status": "REMEDIATION_IN_PROGRESS", "owner_role": "FUND_CONTROLLER"},
            },
            {
                "fee_accrual_usd": _metric(190_500.0, "USD", "MCC_FEE_ACCRUAL", "MONETARY", "Management and performance fees accrued by the source", currency="USD", strategy_values=[58_000.0, 74_000.0, 31_000.0, 27_500.0]),
                "outstanding_payables_usd": _metric(47_250.0, "USD", "MCC_RECEIVABLE_PAYABLE", "MONETARY", "Source-reported outstanding payable balance", currency="USD", strategy_values=[12_500.0, 18_750.0, 7_500.0, 8_500.0]),
                "financial_audit_open_findings": _metric(1, "count", "MCC_FINANCIAL_AUDIT_FINDING", "COUNT", "Open findings from financial operations audit", strategy_values=[0, 1, 0, 0]),
            },
        ),
    ],
    "TRADING": [
        (
            "MCC_TRADING_PERFORMANCE_ATTRIBUTION",
            {
                "MCC_STRATEGY_RETURN_OBSERVATION": {"return_observation_id": "MCC-RET-2026-09", "gross_return_ratio": 0.092, "net_return_ratio": 0.071, "benchmark_return_ratio": 0.034, "return_period": "2026-09"},
                "MCC_TRADE_ALLOCATION": {"allocation_id": "MCC-ALLOC-019", "trade_ref": "MCC-TRD-8901", "allocation_ratio": 0.25, "allocation_status": "POSTED", "allocation_method": "PRO_RATA"},
                "MCC_BLOTTER_CORRECTION": {"correction_id": "MCC-BLOT-CR-012", "trade_ref": "MCC-TRD-8822", "correction_reason": "BROKER_FEE_ADJUSTMENT", "correction_status": "APPROVED"},
            },
            {
                "strategy_gross_return_ratio": _metric(0.092, "ratio", "MCC_STRATEGY_RETURN_OBSERVATION", "RATIO", "Source-reported gross strategy return for the declared period", strategy_values=[0.092, 0.118, 0.076, 0.061]),
                "strategy_net_return_ratio": _metric(0.071, "ratio", "MCC_STRATEGY_RETURN_OBSERVATION", "RATIO", "Source-reported net strategy return after stated costs", strategy_values=[0.071, 0.084, 0.058, 0.049]),
                "benchmark_return_ratio": _metric(0.034, "ratio", "MCC_STRATEGY_RETURN_OBSERVATION", "RATIO", "Source-reported benchmark return", strategy_values=[0.034, 0.052, 0.041, 0.029]),
            },
        ),
        (
            "MCC_TRADING_EXECUTION_COSTS",
            {
                "MCC_EXECUTION_QUALITY": {"execution_quality_id": "MCC-EXQ-2026-09", "eligible_fills": 1482, "on_benchmark_fills": 1329, "measurement_unit": "FILL", "report_status": "FINAL"},
                "MCC_TRANSACTION_COST": {"transaction_cost_id": "MCC-TCA-991", "spread_cost_bps": 1.8, "slippage_bps": 0.7, "commission_usd": 8_650.0, "analysis_status": "FINAL"},
                "MCC_BORROW_COST": {"borrow_cost_id": "MCC-BORROW-2026-09", "borrow_fee_usd": 11_450.0, "short_inventory_usd": 2_100_000.0, "source_status": "CONFIRMED"},
            },
            {
                "execution_benchmark_hit_pct": _metric(89.7, "percent", "MCC_EXECUTION_QUALITY", "PERCENTAGE", "Fills inside the source benchmark tolerance", strategy_values=[89.7, 86.5, 92.1, 90.3]),
                "average_slippage_bps": _metric(0.7, "bps", "MCC_TRANSACTION_COST", "BASIS_POINTS", "Source-reported average implementation slippage", strategy_values=[0.7, 1.4, 0.4, 0.9]),
                "borrow_fee_usd": _metric(11_450.0, "USD", "MCC_BORROW_COST", "MONETARY", "Source-reported securities borrow fee", currency="USD", strategy_values=[0.0, 11_450.0, 0.0, 0.0]),
            },
        ),
    ],
    "RISK": [
        (
            "MCC_RISK_LIQUIDITY_COUNTERPARTY",
            {
                "MCC_LIQUIDITY_STRESS": {"liquidity_stress_id": "MCC-LS-0926", "scenario_id": "MCC-SCENARIO-REDEMPTIONS-20PCT", "estimated_liquidation_days": 3.5, "loss_estimate_usd": 182_000.0, "scenario_status": "COMPLETED"},
                "MCC_COUNTERPARTY_EXPOSURE": {"counterparty_exposure_id": "MCC-CP-104", "counterparty_ref": "MCC-PRIME-BROKER-02", "exposure_usd": 1_250_000.0, "collateral_usd": 1_080_000.0, "counterparty_status": "ACTIVE"},
                "MCC_COLLATERAL_POSITION": {"collateral_position_id": "MCC-COLL-009", "collateral_type": "TREASURY_BILLS", "market_value_usd": 3_250_000.0, "haircut_ratio": 0.02, "collateral_status": "PLEDGED"},
                "MCC_MARGIN_CALL": {"margin_call_id": "MCC-MC-027", "call_amount_usd": 125_000.0, "currency": "USD", "call_status": "SATISFIED", "satisfied_at": "2026-09-16T15:30:00Z"},
            },
            {
                "liquidity_stress_loss_usd": _metric(182_000.0, "USD", "MCC_LIQUIDITY_STRESS", "MONETARY", "Source-computed liquidity stress loss; not independently verified", currency="USD", strategy_values=[72_000.0, 48_000.0, 29_000.0, 33_000.0]),
                "liquidity_liquidation_days": _metric(3.5, "day", "MCC_LIQUIDITY_STRESS", "DURATION", "Estimated time to liquidate under source scenario assumptions", strategy_values=[2.0, 4.5, 1.5, 6.0]),
                "counterparty_net_exposure_usd": _metric(170_000.0, "USD", "MCC_COUNTERPARTY_EXPOSURE", "MONETARY", "Exposure net of stated collateral, as reported by source", currency="USD", strategy_values=[45_000.0, 55_000.0, 30_000.0, 40_000.0]),
                "collateral_haircut_ratio": _metric(0.02, "ratio", "MCC_COLLATERAL_POSITION", "RATIO", "Source-reported collateral haircut ratio", strategy_values=[0.02, 0.025, 0.015, 0.03]),
            },
        ),
        (
            "MCC_RISK_MODEL_LIMITS",
            {
                "MCC_FACTOR_EXPOSURE": {"factor_exposure_id": "MCC-FE-172", "factor_name": "REAL_RATES", "exposure_usd": 680_000.0, "factor_unit": "USD", "measurement_status": "APPROVED"},
                "MCC_RISK_MODEL_VALIDATION": {"validation_id": "MCC-RMV-2026-Q3", "model_name": "MCC Portfolio VaR Model", "validation_status": "CONDITIONALLY_APPROVED", "open_findings": 2},
                "MCC_CONCENTRATION_REPORT": {"concentration_report_id": "MCC-CONC-2026-09", "top_five_weight_pct": 37.8, "largest_issuer_weight_pct": 9.5, "report_status": "FINAL"},
                "MCC_LIMIT_UTILIZATION": {"utilization_id": "MCC-LU-108", "limit_key": "GROSS_EXPOSURE", "utilization_ratio": 0.84, "limit_state": "WITHIN_LIMIT"},
            },
            {
                "factor_exposure_usd": _metric(680_000.0, "USD", "MCC_FACTOR_EXPOSURE", "MONETARY", "Source-reported factor exposure", currency="USD", strategy_values=[240_000.0, 180_000.0, 90_000.0, 170_000.0]),
                "risk_model_open_findings": _metric(2, "count", "MCC_RISK_MODEL_VALIDATION", "COUNT", "Open validation findings against source risk models", strategy_values=[0, 1, 0, 1]),
                "top_five_concentration_pct": _metric(37.8, "percent", "MCC_CONCENTRATION_REPORT", "PERCENTAGE", "Top five holdings as a share of the relevant strategy portfolio", strategy_values=[37.8, 43.4, 26.2, 31.5]),
                "risk_limit_utilization_ratio": _metric(0.84, "ratio", "MCC_LIMIT_UTILIZATION", "RATIO", "Reported utilization of the source-defined risk limit", strategy_values=[0.84, 0.91, 0.72, 0.78]),
            },
        ),
    ],
    "GOVERNANCE": [
        (
            "MCC_GOVERNANCE_DECISIONS_DELEGATIONS",
            {
                "MCC_CONFLICT_REGISTER": {"conflict_entry_id": "MCC-COI-014", "conflict_category": "PERSONAL_INVESTMENT", "mitigation_status": "MITIGATED", "review_owner": "COMPLIANCE"},
                "MCC_COMMITTEE_DECISION": {"decision_id": "MCC-IC-2026-093", "committee_name": "Investment Committee", "decision_status": "APPROVED_WITH_LIMITS", "decision_date": "2026-09-22T14:00:00Z"},
                "MCC_DELEGATION_RECORD": {"delegation_id": "MCC-DEL-018", "delegate_role": "HEAD_OF_TRADING", "authority_limit_usd": 2_000_000.0, "delegation_status": "ACTIVE"},
            },
            {
                "open_conflict_register_count": _metric(1, "count", "MCC_CONFLICT_REGISTER", "COUNT", "Open conflicts requiring ongoing monitoring", strategy_values=[0, 1, 0, 0]),
                "committee_decision_latency_days": _metric(2.0, "day", "MCC_COMMITTEE_DECISION", "DURATION", "Elapsed time from submission to committee decision", strategy_values=[2.0, 3.0, 1.0, 4.0]),
                "delegated_authority_exception_count": _metric(0, "count", "MCC_DELEGATION_RECORD", "COUNT", "Exceptions to the recorded delegation policy", strategy_values=[0, 0, 0, 0]),
            },
        ),
        (
            "MCC_GOVERNANCE_POLICY_REMEDIATION",
            {
                "MCC_POLICY_ATTESTATION": {"attestation_id": "MCC-ATT-2026-09", "policy_id": "MCC-POL-RISK-03", "attestation_status": "COMPLETE", "attested_population": 37},
                "MCC_KEY_PERSON_CHANGE": {"key_person_event_id": "MCC-KP-006", "event_type": "ROLE_CHANGE", "notification_status": "FILED", "effective_date": "2026-08-31T00:00:00Z"},
                "MCC_CONTROL_OWNER_REVIEW": {"control_review_id": "MCC-COR-065", "control_id": "MCC-CONTROL-65", "review_outcome": "EFFECTIVE_WITH_ACTIONS", "actions_open": 1},
            },
            {
                "policy_attestation_pct": _metric(94.6, "percent", "MCC_POLICY_ATTESTATION", "PERCENTAGE", "Required policy attestations completed by the reporting population", strategy_values=[94.6, 93.0, 98.0, 91.0]),
                "key_person_change_notification_lag_days": _metric(1.0, "day", "MCC_KEY_PERSON_CHANGE", "DURATION", "Time from effective change to required notification", strategy_values=[1.0, 2.0, 0.5, 1.5]),
                "control_owner_actions_open": _metric(1, "count", "MCC_CONTROL_OWNER_REVIEW", "COUNT", "Open follow-up actions from control owner reviews", strategy_values=[1, 0, 0, 0]),
            },
        ),
    ],
    "DUE_DILIGENCE": [
        (
            "MCC_DUE_DILIGENCE_REVIEWS",
            {
                "MCC_OPERATIONAL_DD_REVIEW": {"operational_review_id": "MCC-ODD-2026", "review_status": "COMPLETE", "critical_findings": 1, "reviewed_at": "2026-08-15T00:00:00Z"},
                "MCC_INVESTMENT_DD_REVIEW": {"investment_review_id": "MCC-IDD-2026", "review_status": "APPROVED", "strategy_process_assessed": True, "reviewed_at": "2026-08-20T00:00:00Z"},
                "MCC_AUDIT_OPINION": {"audit_opinion_id": "MCC-AUDIT-2025", "opinion_type": "UNQUALIFIED", "auditor_independence_status": "CONFIRMED", "period_end": "2025-12-31T00:00:00Z"},
            },
            {
                "operational_dd_completion_pct": _metric(100.0, "percent", "MCC_OPERATIONAL_DD_REVIEW", "PERCENTAGE", "Operational due-diligence review completion reported by the source", strategy_values=[100.0, 100.0, 96.0, 100.0]),
                "operational_dd_critical_finding_count": _metric(1, "count", "MCC_OPERATIONAL_DD_REVIEW", "COUNT", "Critical operational due-diligence findings", strategy_values=[0, 1, 0, 0]),
                "investment_dd_completion_pct": _metric(96.0, "percent", "MCC_INVESTMENT_DD_REVIEW", "PERCENTAGE", "Investment due-diligence review completion reported by source", strategy_values=[96.0, 94.0, 99.0, 92.0]),
            },
        ),
        (
            "MCC_DUE_DILIGENCE_VENDORS_REMEDIATION",
            {
                "MCC_VENDOR_DD_REVIEW": {"vendor_review_id": "MCC-VDD-027", "vendor_name": "Synthetic Prime Broker Two", "review_status": "CONDITIONAL", "open_issues": 2},
                "MCC_DD_REMEDIATION": {"dd_remediation_id": "MCC-DDR-014", "finding_ref": "MCC-ODD-FIND-02", "remediation_status": "IN_PROGRESS", "due_date": "2026-11-15T00:00:00Z"},
                "MCC_QUESTIONNAIRE_ATTESTATION": {"attestation_id": "MCC-DDQ-2026", "questionnaire_version": "4.1", "completion_ratio": 0.94, "attestation_status": "SIGNED"},
            },
            {
                "vendor_dd_open_issue_count": _metric(2, "count", "MCC_VENDOR_DD_REVIEW", "COUNT", "Open vendor due-diligence issues", strategy_values=[1, 2, 0, 1]),
                "dd_remediation_overdue_count": _metric(0, "count", "MCC_DD_REMEDIATION", "COUNT", "Overdue due-diligence remediation actions", strategy_values=[0, 0, 0, 0]),
                "questionnaire_completion_ratio": _metric(0.94, "ratio", "MCC_QUESTIONNAIRE_ATTESTATION", "RATIO", "Source-reported questionnaire completion ratio", strategy_values=[0.94, 0.91, 0.97, 0.89]),
            },
        ),
    ],
    "TRANSPARENCY": [
        (
            "MCC_TRANSPARENCY_DISCLOSURES",
            {
                "MCC_INVESTOR_REPORT": {"investor_report_id": "MCC-Q3-2026", "report_period": "2026-Q3", "publication_status": "PUBLISHED", "approval_status": "APPROVED"},
                "MCC_HOLDINGS_DISCLOSURE": {"holdings_disclosure_id": "MCC-HOLD-2026-09", "disclosed_positions": 84, "eligible_positions": 86, "disclosure_status": "PUBLISHED"},
                "MCC_VALUATION_DISCLOSURE": {"valuation_disclosure_id": "MCC-VD-2026-Q3", "valuation_method": "INDEPENDENT_PRICE_WITH_REVIEW", "disclosure_status": "PUBLISHED", "exceptions_disclosed": 2},
            },
            {
                "investor_reporting_timeliness_pct": _metric(98.0, "percent", "MCC_INVESTOR_REPORT", "PERCENTAGE", "Investor reports published by the scheduled deadline", strategy_values=[98.0, 96.0, 100.0, 94.0]),
                "holdings_disclosure_coverage_pct": _metric(97.7, "percent", "MCC_HOLDINGS_DISCLOSURE", "PERCENTAGE", "Eligible positions included in the disclosure", strategy_values=[97.7, 98.3, 96.0, 95.8]),
                "valuation_exception_disclosure_count": _metric(2, "count", "MCC_VALUATION_DISCLOSURE", "COUNT", "Valuation exceptions disclosed in investor materials", strategy_values=[1, 1, 0, 0]),
            },
        ),
        (
            "MCC_TRANSPARENCY_CORRECTIONS_METHODS",
            {
                "MCC_REPORT_CORRECTION": {"report_correction_id": "MCC-CORR-006", "report_ref": "MCC-Q2-2026", "correction_reason": "LATE_CUSTODIAN_ADJUSTMENT", "correction_status": "CLOSED", "latency_hours": 3.0},
                "MCC_REPORTING_CALENDAR": {"calendar_id": "MCC-REPORT-CAL-2026", "scheduled_reports": 48, "reports_issued": 47, "calendar_status": "ACTIVE"},
                "MCC_METHODOLOGY_DISCLOSURE": {"methodology_disclosure_id": "MCC-METH-012", "methodology_version": "3.4", "approval_status": "APPROVED", "effective_date": "2026-07-01T00:00:00Z"},
            },
            {
                "report_correction_latency_hours": _metric(3.0, "hour", "MCC_REPORT_CORRECTION", "DURATION", "Time between accepted correction and republished report", strategy_values=[3.0, 5.0, 2.0, 4.0]),
                "report_schedule_completion_pct": _metric(97.9, "percent", "MCC_REPORTING_CALENDAR", "PERCENTAGE", "Reports issued relative to reports scheduled", strategy_values=[97.9, 95.0, 100.0, 93.0]),
                "methodology_version_age_days": _metric(111, "day", "MCC_METHODOLOGY_DISCLOSURE", "DURATION", "Age of the disclosed active methodology version", strategy_values=[111, 111, 111, 111]),
            },
        ),
    ],
    "INTEGRITY": [
        (
            "MCC_INTEGRITY_RECONCILIATION_QUALITY",
            {
                "MCC_RECONCILIATION_BREAK": {"reconciliation_break_id": "MCC-REC-BRK-031", "left_source": "INTERNAL_LEDGER", "right_source": "ADMINISTRATOR", "difference_usd": 1_250.0, "break_status": "OPEN"},
                "MCC_VALUATION_EXCEPTION": {"valuation_exception_id": "MCC-VAL-EX-009", "instrument_id": "MCC-CREDIT-021", "exception_type": "STALE_MARK", "exception_status": "RESOLVED", "resolution_hours": 5.0},
                "MCC_DATA_QUALITY_CHECK": {"data_quality_check_id": "MCC-DQ-2026-09", "records_examined": 18_426, "records_passed": 18_397, "check_status": "COMPLETED"},
            },
            {
                "unresolved_reconciliation_break_count": _metric(1, "count", "MCC_RECONCILIATION_BREAK", "COUNT", "Unresolved source reconciliation breaks", strategy_values=[0, 1, 0, 0]),
                "reconciliation_break_value_usd": _metric(1_250.0, "USD", "MCC_RECONCILIATION_BREAK", "MONETARY", "Value of the remaining reconciliation break", currency="USD", strategy_values=[0.0, 1_250.0, 0.0, 0.0]),
                "data_quality_pass_pct": _metric(99.84, "percent", "MCC_DATA_QUALITY_CHECK", "PERCENTAGE", "Records passing the source quality checks", strategy_values=[99.84, 99.7, 99.95, 99.5]),
            },
        ),
        (
            "MCC_INTEGRITY_AUDIT_SIGNATURE_ACCESS",
            {
                "MCC_AUDIT_EVENT": {"audit_event_id": "MCC-AUD-89122", "actor_role": "PORTFOLIO_OPERATIONS", "action_type": "NAV_OVERRIDE_REVIEWED", "event_status": "COMPLETED"},
                "MCC_SIGNATURE_VERIFICATION": {"signature_verification_id": "MCC-SIG-113", "object_ref": "MCC-INVESTOR-REPORT-Q3", "signature_status": "VALID", "algorithm": "ED25519"},
                "MCC_ACCESS_REVIEW": {"access_review_id": "MCC-ACCESS-2026-Q3", "accounts_reviewed": 63, "revocations_required": 2, "review_status": "COMPLETE"},
            },
            {
                "audit_event_exception_count": _metric(0, "count", "MCC_AUDIT_EVENT", "COUNT", "Audit events requiring investigation in the selected period", strategy_values=[0, 0, 0, 0]),
                "signature_validation_failure_count": _metric(0, "count", "MCC_SIGNATURE_VERIFICATION", "COUNT", "Signature validation failures reported by source", strategy_values=[0, 0, 0, 0]),
                "access_revocation_required_count": _metric(2, "count", "MCC_ACCESS_REVIEW", "COUNT", "Access revocations identified in the last review", strategy_values=[1, 1, 0, 0]),
            },
        ),
    ],
    "COMPLIANCE": [
        (
            "MCC_COMPLIANCE_SCREENING_CASES",
            {
                "MCC_AML_SCREENING_CASE": {"aml_case_id": "MCC-AML-073", "subject_ref": "MCC-ENTITY-001", "risk_score": 0.08, "case_status": "CLOSED_NO_ESCALATION", "reviewed_at": "2026-09-27T10:00:00Z"},
                "MCC_SANCTIONS_ALERT": {"sanctions_alert_id": "MCC-SAN-000", "match_classification": "FALSE_POSITIVE", "alert_status": "CLOSED", "resolution_code": "IDENTITY_MISMATCH"},
                "MCC_COMPLIANCE_BREACH": {"compliance_breach_id": "MCC-COMP-BR-004", "control_area": "PERSONAL_ACCOUNT_DEALING", "severity": "LOW", "breach_status": "REMEDIATED"},
            },
            {
                "aml_escalated_case_count": _metric(1, "count", "MCC_AML_SCREENING_CASE", "COUNT", "AML cases escalated for second-line review", strategy_values=[0, 1, 0, 0]),
                "sanctions_unresolved_alert_count": _metric(0, "count", "MCC_SANCTIONS_ALERT", "COUNT", "Unresolved sanctions alerts reported by the source", strategy_values=[0, 0, 0, 0]),
                "compliance_breach_open_count": _metric(0, "count", "MCC_COMPLIANCE_BREACH", "COUNT", "Open compliance breaches remaining at reporting cutoff", strategy_values=[0, 0, 0, 0]),
            },
        ),
        (
            "MCC_COMPLIANCE_REGULATORY_TRAINING",
            {
                "MCC_REGULATORY_FILING": {"regulatory_filing_id": "MCC-FIL-2026-Q3", "filing_type": "QUARTERLY_RETURN", "filing_status": "ACCEPTED", "submitted_at": "2026-10-10T10:00:00Z"},
                "MCC_LICENSE_STATUS": {"license_status_id": "MCC-LIC-GB-001", "license_type": "INVESTMENT_MANAGEMENT", "license_status": "ACTIVE", "next_review_at": "2027-03-31T00:00:00Z"},
                "MCC_TRAINING_ATTESTATION": {"training_attestation_id": "MCC-TRN-2026-Q3", "eligible_staff": 48, "completed_staff": 46, "attestation_status": "CLOSED"},
                "MCC_SURVEILLANCE_ALERT": {"surveillance_alert_id": "MCC-SUR-019", "alert_category": "UNUSUAL_ORDER_PATTERN", "alert_status": "CLOSED", "disposition": "EXPLAINED"},
            },
            {
                "regulatory_filing_on_time_pct": _metric(100.0, "percent", "MCC_REGULATORY_FILING", "PERCENTAGE", "Regulatory filings accepted by the source-defined deadline", strategy_values=[100.0, 100.0, 100.0, 100.0]),
                "training_completion_pct": _metric(95.8, "percent", "MCC_TRAINING_ATTESTATION", "PERCENTAGE", "Eligible staff completing required compliance training", strategy_values=[95.8, 93.0, 100.0, 91.0]),
                "surveillance_alert_open_count": _metric(0, "count", "MCC_SURVEILLANCE_ALERT", "COUNT", "Open market surveillance alerts at reporting cutoff", strategy_values=[0, 0, 0, 0]),
            },
        ),
    ],
    "REPUTATION": [
        (
            "MCC_REPUTATION_MEDIA_COMPLAINTS",
            {
                "MCC_ADVERSE_MEDIA_OBSERVATION": {"media_observation_id": "MCC-MEDIA-026", "source_name": "Synthetic Public News Index", "sentiment_class": "NEUTRAL", "review_status": "REVIEWED", "observed_on": "2026-09-21T00:00:00Z"},
                "MCC_INVESTOR_COMPLAINT": {"complaint_id": "MCC-CMP-015", "complaint_category": "REPORTING_TIMELINESS", "complaint_status": "RESOLVED", "resolution_days": 4.0},
                "MCC_REFERENCE_CHECK": {"reference_check_id": "MCC-REF-012", "reference_type": "ADMINISTRATOR_REFERENCE", "result_score": 4.6, "review_status": "COMPLETE"},
            },
            {
                "adverse_media_open_review_count": _metric(0, "count", "MCC_ADVERSE_MEDIA_OBSERVATION", "COUNT", "Adverse-media observations still awaiting review", strategy_values=[0, 0, 0, 0]),
                "investor_complaint_unresolved_count": _metric(0, "count", "MCC_INVESTOR_COMPLAINT", "COUNT", "Unresolved investor complaints reported by the source", strategy_values=[0, 0, 0, 0]),
                "reference_check_score": _metric(4.6, "score_5", "MCC_REFERENCE_CHECK", "SCORE", "Source-reported reference-check score on a five-point scale", strategy_values=[4.7, 4.5, 4.8, 4.4]),
            },
        ),
        (
            "MCC_REPUTATION_LEGAL_DISCLOSURES",
            {
                "MCC_REGULATORY_ACTION": {"regulatory_action_id": "MCC-RA-000", "authority_name": "Synthetic Supervisory Authority", "action_status": "NO_ACTIVE_ACTION", "case_reference": "MCC-RA-2026-000"},
                "MCC_LITIGATION_UPDATE": {"litigation_update_id": "MCC-LIT-001", "docket_ref": "MCC-DOCKET-001", "update_type": "STATUS_CHECK", "update_status": "FILED"},
                "MCC_PUBLIC_DISCLOSURE": {"public_disclosure_id": "MCC-PUB-2026-09", "disclosure_type": "GOVERNANCE_UPDATE", "publication_status": "PUBLISHED", "correction_required": False},
            },
            {
                "active_regulatory_action_count": _metric(0, "count", "MCC_REGULATORY_ACTION", "COUNT", "Active regulatory actions reported in the synthetic public-register feed", strategy_values=[0, 0, 0, 0]),
                "litigation_update_lag_days": _metric(2.0, "day", "MCC_LITIGATION_UPDATE", "DURATION", "Time from case event to source-recorded update", strategy_values=[2.0, 3.0, 1.0, 2.5]),
                "public_disclosure_correction_count": _metric(0, "count", "MCC_PUBLIC_DISCLOSURE", "COUNT", "Corrections required to the cited public disclosures", strategy_values=[0, 0, 0, 0]),
            },
        ),
    ],
    "PORTFOLIO_SOURCE": [
        (
            "MCC_PORTFOLIO_HOLDINGS_ALLOCATION",
            {
                "MCC_PORTFOLIO_DEFINITION": {"portfolio_definition_id": "MCC-PORT-DEF-001", "portfolio_name": "Meridian Crown Master Portfolio", "portfolio_status": "ACTIVE", "base_currency": "USD"},
                "MCC_HOLDING_LOT": {"holding_lot_id": "MCC-HLOT-109", "instrument_id": "MCC-UST-2030-A", "quantity": 1_250_000.0, "market_value_usd": 1_242_500.0, "asset_class": "SOVEREIGN_BOND"},
                "MCC_ASSET_ALLOCATION": {"allocation_observation_id": "MCC-AA-2026-09", "asset_class": "FIXED_INCOME", "weight_ratio": 0.28, "allocation_status": "REPORTED"},
                "MCC_STRATEGY_ALLOCATION": {"strategy_allocation_id": "MCC-SA-2026-09", "allocated_capital_usd": 7_500_000.0, "allocation_ratio": 0.3505, "allocation_status": "APPROVED"},
            },
            {
                "portfolio_active_holding_count": _metric(84, "count", "MCC_HOLDING_LOT", "COUNT", "Active holding lots reported by portfolio operations", strategy_values=[21, 31, 18, 14]),
                "asset_class_allocation_ratio": _metric(0.28, "ratio", "MCC_ASSET_ALLOCATION", "RATIO", "Source-reported allocation to the specified asset class", strategy_values=[0.28, 0.44, 0.12, 0.31]),
                "strategy_allocation_ratio": _metric(0.3505, "ratio", "MCC_STRATEGY_ALLOCATION", "RATIO", "Strategy capital as a proportion of fund-level allocated capital", strategy_values=[0.3505, 0.2850, 0.1963, 0.1682]),
            },
        ),
        (
            "MCC_PORTFOLIO_VALUATION_LIQUIDITY_BENCHMARKS",
            {
                "MCC_PORTFOLIO_VALUATION": {"portfolio_valuation_id": "MCC-PV-2026-09-30", "valuation_basis": "FAIR_VALUE", "valuation_currency": "USD", "valuation_status": "REVIEWED"},
                "MCC_LIQUIDITY_PROFILE": {"liquidity_profile_id": "MCC-LIQ-2026-09", "days_to_liquidate_95pct": 4.0, "cash_buffer_ratio": 0.083, "profile_status": "CURRENT"},
                "MCC_BENCHMARK_MAPPING": {"benchmark_mapping_id": "MCC-BM-019", "benchmark_code": "MIXED_STRATEGY_BENCHMARK", "tracking_error_ratio": 0.034, "mapping_status": "APPROVED"},
                "MCC_EXPOSURE_SNAPSHOT": {"exposure_snapshot_id": "MCC-EX-2026-09", "gross_exposure_usd": 28_750_000.0, "net_exposure_usd": 18_400_000.0, "snapshot_status": "FINAL"},
            },
            {
                "portfolio_liquidation_days_95pct": _metric(4.0, "day", "MCC_LIQUIDITY_PROFILE", "DURATION", "Source-reported estimated days to liquidate 95 percent of assets", strategy_values=[2.0, 3.5, 1.2, 6.0]),
                "benchmark_tracking_error_ratio": _metric(0.034, "ratio", "MCC_BENCHMARK_MAPPING", "RATIO", "Source-reported tracking error under the source-defined benchmark method", strategy_values=[0.021, 0.046, 0.018, 0.031]),
                "portfolio_gross_exposure_usd": _metric(28_750_000.0, "USD", "MCC_EXPOSURE_SNAPSHOT", "MONETARY", "Source-reported gross exposure at the snapshot time", currency="USD", strategy_values=[9_200_000.0, 8_100_000.0, 6_750_000.0, 4_700_000.0]),
                "portfolio_net_exposure_usd": _metric(18_400_000.0, "USD", "MCC_EXPOSURE_SNAPSHOT", "MONETARY", "Source-reported net exposure at the snapshot time", currency="USD", strategy_values=[7_100_000.0, 5_200_000.0, 3_600_000.0, 2_500_000.0]),
            },
        ),
    ],
}

PROFILE_IDENTITY: dict[str, dict[str, str]] = {
    "IDENTITY": {"system_key": "meridian-crown-identity-api", "schema_version": "mcc-identity-v1", "source_role": "DILIGENCE", "profile_name": "identity"},
    "INFRASTRUCTURE": {"system_key": "meridian-crown-infrastructure-api", "schema_version": "mcc-infrastructure-v1", "source_role": "TECHNOLOGY", "profile_name": "infrastructure"},
    "FINANCIAL": {"system_key": "meridian-crown-financial-api", "schema_version": "mcc-financial-v1", "source_role": "FINANCIAL", "profile_name": "financial"},
    "TRADING": {"system_key": "meridian-crown-trading-api", "schema_version": "mcc-trading-v1", "source_role": "TRADING", "profile_name": "trading"},
    "RISK": {"system_key": "meridian-crown-risk-api", "schema_version": "mcc-risk-v1", "source_role": "RISK", "profile_name": "risk"},
    "GOVERNANCE": {"system_key": "meridian-crown-governance-api", "schema_version": "mcc-governance-v1", "source_role": "CONTROL", "profile_name": "governance"},
    "DUE_DILIGENCE": {"system_key": "meridian-crown-due-diligence-api", "schema_version": "mcc-due-diligence-v1", "source_role": "DILIGENCE", "profile_name": "due-diligence"},
    "TRANSPARENCY": {"system_key": "meridian-crown-transparency-api", "schema_version": "mcc-transparency-v1", "source_role": "REPORTING", "profile_name": "transparency"},
    "INTEGRITY": {"system_key": "meridian-crown-integrity-api", "schema_version": "mcc-integrity-v1", "source_role": "CONTROL", "profile_name": "integrity"},
    "COMPLIANCE": {"system_key": "meridian-crown-compliance-api", "schema_version": "mcc-compliance-v1", "source_role": "CONTROL", "profile_name": "compliance"},
    "REPUTATION": {"system_key": "meridian-crown-reputation-api", "schema_version": "mcc-reputation-v1", "source_role": "REPORTING", "profile_name": "reputation"},
    "PORTFOLIO_SOURCE": {"system_key": "meridian-crown-portfolio-api", "schema_version": "mcc-portfolio-v1", "source_role": "PORTFOLIO", "profile_name": "portfolio"},
}

EXTRA_REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "MCC_BENEFICIAL_OWNER": ("owner_ref", "ownership_percentage"),
    "MCC_ENTITY_STRUCTURE": ("relationship_id", "parent_entity_ref", "child_entity_ref"),
    "MCC_AUTHORIZED_PERSON": ("person_ref", "role_title", "authority_status"),
    "MCC_KYC_CASE": ("kyc_case_id", "subject_ref", "review_status"),
    "MCC_SANCTIONS_SCREENING": ("screening_id", "subject_ref", "resolution_status"),
    "MCC_ONBOARDING_REVIEW": ("onboarding_id", "onboarding_status"),
    "MCC_VENDOR_SERVICE": ("vendor_service_id", "service_name", "service_status"),
    "MCC_RECOVERY_EXERCISE": ("exercise_id", "exercise_result", "recovery_minutes"),
    "MCC_CONTINUITY_TEST": ("continuity_test_id", "test_status"),
    "MCC_CHANGE_RELEASE": ("release_id", "deployment_status"),
    "MCC_ACCESS_CONTROL_REVIEW": ("access_review_id", "review_status"),
    "MCC_PATCH_COMPLIANCE": ("patch_report_id", "report_status"),
    "MCC_SECURITY_INCIDENT": ("security_incident_id", "incident_status"),
    "MCC_NAV_RECONCILIATION": ("nav_reconciliation_id", "reconciliation_status"),
    "MCC_VALUATION_OBSERVATION": ("valuation_observation_id", "instrument_id", "valuation_price"),
    "MCC_CASH_FLOW": ("cash_flow_id", "flow_type", "amount"),
    "MCC_CAPITAL_ACTIVITY": ("capital_activity_id", "activity_type", "amount"),
    "MCC_FEE_ACCRUAL": ("fee_accrual_id", "accrual_status"),
    "MCC_RECEIVABLE_PAYABLE": ("balance_item_id", "balance_type", "amount"),
    "MCC_FINANCIAL_AUDIT_FINDING": ("audit_finding_id", "finding_status"),
    "MCC_STRATEGY_RETURN_OBSERVATION": ("return_observation_id", "net_return_ratio"),
    "MCC_TRADE_ALLOCATION": ("allocation_id", "trade_ref", "allocation_status"),
    "MCC_BLOTTER_CORRECTION": ("correction_id", "trade_ref", "correction_status"),
    "MCC_EXECUTION_QUALITY": ("execution_quality_id", "eligible_fills", "on_benchmark_fills"),
    "MCC_TRANSACTION_COST": ("transaction_cost_id", "slippage_bps"),
    "MCC_BORROW_COST": ("borrow_cost_id", "borrow_fee_usd"),
    "MCC_LIQUIDITY_STRESS": ("liquidity_stress_id", "scenario_id"),
    "MCC_COUNTERPARTY_EXPOSURE": ("counterparty_exposure_id", "counterparty_ref", "exposure_usd"),
    "MCC_COLLATERAL_POSITION": ("collateral_position_id", "collateral_type", "market_value_usd"),
    "MCC_MARGIN_CALL": ("margin_call_id", "call_amount_usd", "call_status"),
    "MCC_FACTOR_EXPOSURE": ("factor_exposure_id", "factor_name", "exposure_usd"),
    "MCC_RISK_MODEL_VALIDATION": ("validation_id", "model_name", "validation_status"),
    "MCC_CONCENTRATION_REPORT": ("concentration_report_id", "top_five_weight_pct"),
    "MCC_LIMIT_UTILIZATION": ("utilization_id", "limit_key", "utilization_ratio"),
    "MCC_CONFLICT_REGISTER": ("conflict_entry_id", "conflict_category", "mitigation_status"),
    "MCC_COMMITTEE_DECISION": ("decision_id", "committee_name", "decision_status"),
    "MCC_DELEGATION_RECORD": ("delegation_id", "delegate_role", "delegation_status"),
    "MCC_POLICY_ATTESTATION": ("attestation_id", "policy_id", "attestation_status"),
    "MCC_KEY_PERSON_CHANGE": ("key_person_event_id", "event_type", "notification_status"),
    "MCC_CONTROL_OWNER_REVIEW": ("control_review_id", "control_id", "review_outcome"),
    "MCC_OPERATIONAL_DD_REVIEW": ("operational_review_id", "review_status"),
    "MCC_INVESTMENT_DD_REVIEW": ("investment_review_id", "review_status"),
    "MCC_AUDIT_OPINION": ("audit_opinion_id", "opinion_type", "auditor_independence_status"),
    "MCC_VENDOR_DD_REVIEW": ("vendor_review_id", "vendor_name", "review_status"),
    "MCC_DD_REMEDIATION": ("dd_remediation_id", "finding_ref", "remediation_status"),
    "MCC_QUESTIONNAIRE_ATTESTATION": ("attestation_id", "questionnaire_version", "attestation_status"),
    "MCC_INVESTOR_REPORT": ("investor_report_id", "report_period", "publication_status"),
    "MCC_HOLDINGS_DISCLOSURE": ("holdings_disclosure_id", "disclosure_status"),
    "MCC_VALUATION_DISCLOSURE": ("valuation_disclosure_id", "disclosure_status"),
    "MCC_REPORT_CORRECTION": ("report_correction_id", "correction_status"),
    "MCC_REPORTING_CALENDAR": ("calendar_id", "calendar_status"),
    "MCC_METHODOLOGY_DISCLOSURE": ("methodology_disclosure_id", "methodology_version", "approval_status"),
    "MCC_RECONCILIATION_BREAK": ("reconciliation_break_id", "break_status"),
    "MCC_VALUATION_EXCEPTION": ("valuation_exception_id", "exception_status"),
    "MCC_DATA_QUALITY_CHECK": ("data_quality_check_id", "check_status"),
    "MCC_AUDIT_EVENT": ("audit_event_id", "action_type", "event_status"),
    "MCC_SIGNATURE_VERIFICATION": ("signature_verification_id", "signature_status"),
    "MCC_ACCESS_REVIEW": ("access_review_id", "review_status"),
    "MCC_AML_SCREENING_CASE": ("aml_case_id", "case_status"),
    "MCC_SANCTIONS_ALERT": ("sanctions_alert_id", "alert_status"),
    "MCC_COMPLIANCE_BREACH": ("compliance_breach_id", "breach_status"),
    "MCC_REGULATORY_FILING": ("regulatory_filing_id", "filing_status"),
    "MCC_LICENSE_STATUS": ("license_status_id", "license_status"),
    "MCC_TRAINING_ATTESTATION": ("training_attestation_id", "attestation_status"),
    "MCC_SURVEILLANCE_ALERT": ("surveillance_alert_id", "alert_status"),
    "MCC_ADVERSE_MEDIA_OBSERVATION": ("media_observation_id", "review_status"),
    "MCC_INVESTOR_COMPLAINT": ("complaint_id", "complaint_status"),
    "MCC_REFERENCE_CHECK": ("reference_check_id", "review_status"),
    "MCC_REGULATORY_ACTION": ("regulatory_action_id", "action_status"),
    "MCC_LITIGATION_UPDATE": ("litigation_update_id", "update_status"),
    "MCC_PUBLIC_DISCLOSURE": ("public_disclosure_id", "publication_status"),
    "MCC_PORTFOLIO_DEFINITION": ("portfolio_definition_id", "portfolio_name", "portfolio_status"),
    "MCC_HOLDING_LOT": ("holding_lot_id", "instrument_id", "market_value_usd"),
    "MCC_ASSET_ALLOCATION": ("allocation_observation_id", "asset_class", "weight_ratio"),
    "MCC_STRATEGY_ALLOCATION": ("strategy_allocation_id", "allocated_capital_usd", "allocation_status"),
    "MCC_PORTFOLIO_VALUATION": ("portfolio_valuation_id", "valuation_basis", "valuation_status"),
    "MCC_LIQUIDITY_PROFILE": ("liquidity_profile_id", "profile_status"),
    "MCC_BENCHMARK_MAPPING": ("benchmark_mapping_id", "benchmark_code", "mapping_status"),
    "MCC_EXPOSURE_SNAPSHOT": ("exposure_snapshot_id", "gross_exposure_usd", "net_exposure_usd"),
}

_SPECIAL_STRATEGY_METRICS: dict[str, list[int | float]] = {
    "source_reported_return": [0.084, 0.112, 0.067, 0.054],
    "source_reported_drawdown": [0.061, 0.083, 0.047, 0.039],
    "source_reported_win_rate": [0.56, 0.53, 0.57, 0.62],
    "source_reported_gross_return": [0.101, 0.128, 0.079, 0.064],
    "source_reported_net_return": [0.084, 0.096, 0.062, 0.053],
    "source_reported_return_ratio": [0.084, 0.112, 0.067, 0.054],
    "var_99_1d": [4300.0, 3900.0, 2700.0, 3100.0],
    "source_var": [4650.0, 4100.0, 2900.0, 3300.0],
    "gross_exposure": [126000.0, 152000.0, 89000.0, 105000.0],
    "net_exposure": [88000.0, 101000.0, 52000.0, 69000.0],
}


def _quantity_kind_from_unit(unit: str | None, currency: str | None = None) -> str:
    normalized = str(unit or "").strip().casefold()
    if currency or normalized in {"usd", "eur", "gbp", "jpy", "chf", "cad", "aud"}:
        return "MONETARY"
    if normalized in {"percent", "%", "pct"}:
        return "PERCENTAGE"
    if normalized in {"ratio", "multiple", "fraction"}:
        return "RATIO"
    if normalized in {"count", "integer", "items"}:
        return "COUNT"
    if normalized in {"minute", "minutes", "hour", "hours", "day", "days", "second", "seconds"}:
        return "DURATION"
    if normalized in {"bps", "basis_points"}:
        return "BASIS_POINTS"
    if normalized.startswith("score"):
        return "SCORE"
    if normalized in {"price", "price_usd", "points"}:
        return "PRICE"
    if normalized in {"unknown", "na", "n/a", ""}:
        return "UNKNOWN"
    return "SOURCE_DEFINED_DIMENSION"


def _strategy_values_for(metric_key: str, definition: Mapping[str, Any]) -> list[int | float]:
    explicit = definition.get("strategy_values")
    if isinstance(explicit, list) and len(explicit) == len(STRATEGIES):
        return [value for value in explicit]
    if metric_key in _SPECIAL_STRATEGY_METRICS:
        return list(_SPECIAL_STRATEGY_METRICS[metric_key])
    value = definition.get("value", 0)
    unit = str(definition.get("unit") or "").casefold()
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return [0, 0, 0, 0]
    if unit == "count":
        base_value = int(round(value))
        return [max(0, base_value + delta) for delta in (0, 1, -1, 0)]
    factors = (0.98, 1.03, 0.94, 1.06)
    result: list[int | float] = []
    for factor in factors:
        scaled = round(float(value) * factor, 6)
        result.append(int(round(scaled)) if isinstance(value, int) else scaled)
    return result


def _load_base_module(repo_root: str | Path):
    root = Path(repo_root).resolve()
    tests_dir = root / "backend" / "tests"
    module_path = tests_dir / "iec_institutional_systems_lab_api.py"
    if not module_path.is_file():
        raise RuntimeError("The reviewed baseline IEC lab API is missing from backend/tests; the mature-fund fixture will not start.")
    sys.path.insert(0, str(tests_dir)) if str(tests_dir) not in sys.path else None
    return importlib.import_module("iec_institutional_systems_lab_api")


def build_mature_fund_state(repo_root: str | Path, *, run_id: str = DEFAULT_SCOPE_RUN_ID, now: datetime | None = None):
    """Build the expanded synthetic state while retaining the original 12 profiles."""
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-fA-F]{16}", run_id):
        raise ValueError("run_id must be exactly 16 hexadecimal characters")
    base = _load_base_module(repo_root)

    def _is_mature(profile: Any) -> bool:
        return str(getattr(profile, "system_key", "")).startswith("meridian-crown-")

    def _required_fields(profile: Any, record_type: str, values: Mapping[str, Any]) -> list[str]:
        if not _is_mature(profile):
            return base._required_fields_for(record_type, values)
        primary = list(base._required_fields_for(record_type, values))
        primary.extend(EXTRA_REQUIRED_FIELDS.get(record_type.upper(), ()))
        primary.append("strategy_id")
        # Keep projection contracts deterministic and duplicate-free.
        return list(dict.fromkeys(primary))

    class MatureFundState(base.LabState):
        def __post_init__(self) -> None:
            super().__post_init__()
            self.institution_name = INSTITUTION_NAME
            self.catalog_fixture_marker = FIXTURE_MARKER
            self.fund_id = f"MCC-FUND-{self.run_id[:8].upper()}"
            self.vehicle_id = f"MCC-VEHICLE-{self.run_id[:8].upper()}"
            self.source_snapshot_id_mcc = f"MCC-REFERENCE-SNAPSHOT-{self.run_id[:8].upper()}-Q3-2026"
            self.strategy_catalog = copy.deepcopy(list(STRATEGIES))
            mature_profiles: dict[str, Any] = {}
            for role_key, identity in PROFILE_IDENTITY.items():
                source_role = role_key if role_key in base._PROFILE_SOURCE else role_key
                raw = copy.deepcopy(base._PROFILE_SOURCE[source_role])
                raw["system_key"] = identity["system_key"]
                raw["system_name"] = f"{INSTITUTION_NAME} — {role_key.replace('_', ' ').title()} Systems API (Synthetic)"
                raw["schema_version"] = identity["schema_version"]
                raw["source_role"] = identity["source_role"]
                raw["eligible_claim_types"] = []
                # Use the original source catalogue as a realistic baseline, then
                # add new firm-native family/record/metric populations below.
                for family, records, metrics in _EXTRA_GROUPS[role_key]:
                    raw["family_groups"][family] = list(records.keys())
                    raw["records"].update(copy.deepcopy(records))
                    raw["metrics"].update(copy.deepcopy(metrics))
                profile = self._build_profile(f"MATURE_{role_key}", raw)
                # Every mature-fund record carries a strategy identity in its
                # schema, plus the broader fund context and reporting currency.
                first_strategy = self.strategy_catalog[0]
                for record_type, template in profile.record_templates.items():
                    template.setdefault("fund_id", self.fund_id)
                    template.setdefault("fund_name", self.institution_name)
                    template.setdefault("strategy_id", first_strategy["strategy_id"])
                    template.setdefault("strategy_name", first_strategy["strategy_name"])
                    template.setdefault("strategy_code", first_strategy["strategy_code"])
                    template.setdefault("strategy_type", first_strategy["strategy_type"])
                    template.setdefault("strategy_aum_usd", first_strategy["strategy_aum_usd"])
                    template.setdefault("strategy_allocation_ratio", first_strategy["allocation_ratio"])
                    template.setdefault("reporting_currency", "USD")
                    template.setdefault("as_of_period", "2026-Q3")
                for metric_key, definition in profile.metrics.items():
                    definition.setdefault("quantity_kind", _quantity_kind_from_unit(definition.get("unit"), definition.get("currency")))
                    definition.setdefault("description", f"Source-reported {metric_key.replace('_', ' ')}; not independently verified by TTL.")
                    definition.setdefault("methodology_name", "Meridian Crown source-reported calculation (synthetic)")
                    definition.setdefault("methodology_version", "MCC-METRIC-1.0")
                    definition["strategy_values"] = _strategy_values_for(metric_key, definition)
                    if not definition.get("currency") and str(definition.get("unit") or "").upper() in {"USD", "EUR", "GBP"}:
                        definition["currency"] = str(definition["unit"]).upper()
                mature_profiles[role_key] = profile
            self.profiles.update({f"MATURE_{role_key}": profile for role_key, profile in mature_profiles.items()})
            self.mature_profiles_by_role = mature_profiles

        def _is_mature_profile(self, profile: Any) -> bool:
            return _is_mature(profile)

        def fixture_info(self) -> dict[str, Any]:
            base_info = super().fixture_info()
            mature = [self.profile_summary(p) for p in self.mature_profiles_by_role.values()]
            baseline = [self.profile_summary(p) for p in self.profiles.values() if not self._is_mature_profile(p)]
            return {
                **base_info,
                "fixture_marker": FIXTURE_MARKER,
                "institution_name": self.institution_name,
                "fixture_profile": "MATURE_FUND_REFERENCE",
                "fixture_profile_version": "1.0",
                "mature_fund_system_count": len(mature),
                "baseline_system_count": len(baseline),
                "systems": baseline + mature,
                "mature_fund": {
                    "fund_id": self.fund_id,
                    "fund_name": self.institution_name,
                    "fund_type": "MULTI_STRATEGY_ALTERNATIVE_INVESTMENT_FUND",
                    "base_currency": "USD",
                    "reporting_cutoff": "2026-09-30T23:59:59Z",
                    "persistence": "NONE",
                    "system_data_is_synthetic": True,
                },
                "strategies": [
                    {key: value for key, value in strategy.items()}
                    for strategy in self.strategy_catalog
                ],
                "canonical_claim_categories": [
                    "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK",
                    "DUE_DILIGENCE", "GOVERNANCE", "TRANSPARENCY", "COMPLIANCE",
                    "INTEGRITY", "REPUTATION",
                ],
                "trust_intelligence": "DOWNSTREAM_ONLY_NOT_A_DIRECT_SOURCE_PROFILE",
                "source_metric_status": "SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED",
                "mapping_status": "NO_PRODUCTION_MAPPINGS_APPROVED_BY_THIS_FIXTURE",
                "network_scope": "LOOPBACK_ONLY",
                "persistence": "NONE",
            }

        def health(self, system_key: str | None = None) -> dict[str, Any]:
            result = super().health(system_key)
            profile = self.profile_by_key(system_key) if system_key else None
            # Process-level health identifies this API instance; a queried legacy
            # profile retains its original marker while MCC profile health is distinct.
            if system_key is None or (profile is not None and self._is_mature_profile(profile)):
                result["fixture_marker"] = FIXTURE_MARKER
                result["fixture_profile"] = "MATURE_FUND_REFERENCE"
            return result

        def profile_summary(self, profile: Any) -> dict[str, Any]:
            summary = super().profile_summary(profile)
            if self._is_mature_profile(profile):
                summary.update({
                    "institution_name": self.institution_name,
                    "dataset_role": "MATURE_FUND_REFERENCE",
                    "strategy_count": len(self.strategy_catalog),
                    "canonical_claim_type": None,
                    "eligible_claim_types": [],
                    "source_metrics_are_source_reported": True,
                    "mapping_status": "UNMAPPED_UNLESS_TTL_TEST_MAPPING_APPROVES",
                })
            return summary

        def _scope_request_allowed(self, request_scope: Mapping[str, Any]) -> bool:
            if not isinstance(request_scope, Mapping):
                return False
            allowed_values: dict[str, set[str]] = {
                "account_ids": {self.account_id},
                "entity_ids": {self.entity_id},
                "portfolio_ids": {self.portfolio_id},
                "fund_ids": {self.fund_id},
                "vehicle_ids": {self.vehicle_id},
                "strategy_ids": {item["strategy_id"] for item in self.strategy_catalog},
                "instrument_ids": {
                    str(value)
                    for profile in self.mature_profiles_by_role.values()
                    for values in profile.record_templates.values()
                    for key, value in values.items()
                    if key == "instrument_id" and isinstance(value, str) and value.strip()
                },
                "jurisdictions": {"GB", "US", "LU", "IE", "KY"},
                "currencies": {"USD", "EUR", "GBP"},
            }
            saw_bound = False
            for key, values in request_scope.items():
                if key not in allowed_values:
                    if values in (None, [], (), ""):
                        continue
                    return False
                if values in (None, [], (), ""):
                    continue
                saw_bound = True
                if not isinstance(values, list) or not values or any(not isinstance(v, str) for v in values):
                    return False
                if not set(values).issubset(allowed_values[key]):
                    return False
            return saw_bound

        def _scope_for_record(self, request_scope: Mapping[str, Any] | None = None, *, strategy: Mapping[str, Any] | None = None, template: Mapping[str, Any] | None = None) -> dict[str, str]:
            request_scope = request_scope or {}
            scope = super()._scope_for_record(request_scope)
            scope["fund_id"] = self.fund_id
            active_strategy = strategy or self.strategy_catalog[0]
            scope["strategy_id"] = str(active_strategy["strategy_id"])
            template = template or {}
            instrument = template.get("instrument_id")
            if isinstance(instrument, str) and instrument.strip():
                scope["instrument_id"] = instrument.strip()
            vehicle = template.get("vehicle_id")
            if isinstance(vehicle, str) and vehicle.strip():
                scope["vehicle_id"] = vehicle.strip()
            return scope

        def _make_record(self, profile: Any, record_type: str, row_index: int, request_scope: Mapping[str, Any] | None = None, time_bounds: tuple[datetime, datetime] | None = None) -> dict[str, Any]:
            if not self._is_mature_profile(profile):
                return super()._make_record(profile, record_type, row_index, request_scope, time_bounds)
            base_record = super()._make_record(profile, record_type, row_index, request_scope, time_bounds)
            strategy = self.strategy_catalog[row_index % len(self.strategy_catalog)]
            factor = (0.98, 1.00, 1.03, 0.95)[row_index % len(self.strategy_catalog)]
            template = copy.deepcopy(profile.record_templates[record_type])
            fields: dict[str, Any] = {}
            for key, value in template.items():
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    fields[key] = value
                elif key in {"strategy_aum_usd"}:
                    fields[key] = float(strategy["strategy_aum_usd"])
                elif key in {"strategy_allocation_ratio"}:
                    fields[key] = float(strategy["allocation_ratio"])
                elif key.endswith("_count") or key.endswith("_items") or key in {"eligible_staff", "completed_staff", "records_examined", "records_passed", "scheduled_reports", "reports_issued", "participants_count", "privileged_accounts_reviewed", "eligible_assets", "patched_assets", "eligible_fills", "on_benchmark_fills", "accounts_reviewed", "revocations_required"}:
                    fields[key] = max(0, int(round(value + (row_index % 2))))
                else:
                    fields[key] = round(float(value) * factor, 6)
            fields.update({
                "fund_id": self.fund_id,
                "fund_name": self.institution_name,
                "strategy_id": strategy["strategy_id"],
                "strategy_name": strategy["strategy_name"],
                "strategy_code": strategy["strategy_code"],
                "strategy_type": strategy["strategy_type"],
                "strategy_aum_usd": strategy["strategy_aum_usd"],
                "strategy_allocation_ratio": strategy["allocation_ratio"],
                "reporting_currency": "USD",
                "as_of_period": "2026-Q3",
            })
            if "account_id" not in fields:
                fields["account_id"] = self.account_id
            if "entity_id" not in fields:
                fields["entity_id"] = self.entity_id
            if "portfolio_id" not in fields:
                fields["portfolio_id"] = self.portfolio_id
            if "currency" not in fields:
                fields["currency"] = "USD"
            fields["observed_at"] = base_record["observed_at"]
            fields["effective_at"] = base_record["effective_at"]
            native_id = f"MCC-MATURE-V1:{profile.system_key}:{record_type.lower()}:{self.run_id[:8]}:{strategy['strategy_id']}"
            record_scope = self._scope_for_record(request_scope, strategy=strategy, template=fields)
            return {
                "record_type": record_type,
                "source_record_id": native_id,
                "observed_at": base_record["observed_at"],
                "effective_at": base_record["effective_at"],
                "scope": record_scope,
                "fields": fields,
                "raw_payload": dict(fields),
                "_row_index": row_index,
                "_strategy_index": row_index % len(self.strategy_catalog),
            }

        def capabilities(self, profile: Any) -> dict[str, Any]:
            result = super().capabilities(profile)
            if not self._is_mature_profile(profile):
                return result
            # Optional deployment-environment metadata is a source declaration only.
            # IEC displays it after discovery but does not treat it as an operator-verified policy classification.
            result["source_environment"] = "TEST"
            # Expose bounded, exact source identifiers so the IEC grant UI can
            # prefill a specific scope from discovery rather than making the
            # operator guess IDs. The catalog is metadata only; it does not grant
            # access or approve any mapping.
            scope_instrument_ids = sorted({
                str(value)
                for mature_profile in self.mature_profiles_by_role.values()
                for values in mature_profile.record_templates.values()
                for key, value in values.items()
                if key == "instrument_id" and isinstance(value, str) and value.strip()
            })
            result["scope_catalog"] = {
                "account_ids": [self.account_id],
                "entity_ids": [self.entity_id],
                "portfolio_ids": [self.portfolio_id],
                "fund_ids": [self.fund_id],
                "vehicle_ids": [self.vehicle_id],
                "strategy_ids": [str(item["strategy_id"]) for item in self.strategy_catalog],
                "instrument_ids": scope_instrument_ids,
                "jurisdictions": ["GB", "US", "LU", "IE", "KY"],
                "currencies": ["USD", "EUR", "GBP"],
            }
            # Correct source provenance in the declared nested history notes.
            # Legacy Wave 17B profiles return before this branch and remain unchanged.
            for family in result.get("family_capabilities", []):
                history = family.get("history")
                if isinstance(history, dict):
                    history["notes"] = FIXTURE_MARKER
                for requirement in family.get("record_requirements", []):
                    record_type = requirement.get("record_type")
                    if record_type in profile.record_templates:
                        requirement["required_fields"] = _required_fields(profile, str(record_type), profile.record_templates[str(record_type)])
                for metric in family.get("source_metrics", []):
                    definition = profile.metrics.get(metric.get("metric_key"), {})
                    metric["description"] = str(definition.get("description") or "Source-reported metric; not independently verified by TTL.")
                    metric["methodology_name"] = str(definition.get("methodology_name") or "Meridian Crown source-reported calculation (synthetic)")
                    metric["methodology_version"] = str(definition.get("methodology_version") or "MCC-METRIC-1.0")
            return result

        def schema(self, profile: Any) -> dict[str, Any]:
            result = super().schema(profile)
            if not self._is_mature_profile(profile):
                return result
            result["institution_name"] = self.institution_name
            result["fixture_marker"] = FIXTURE_MARKER
            result["fixture_profile"] = "MATURE_FUND_REFERENCE"
            result["schema_semantics"] = "Versioned source-native declarations; do not infer canonical TTL mapping from the source's labels."
            result["scope_dimensions"] = ["fund_id", "strategy_id", "portfolio_id", "account_id", "entity_id", "instrument_id", "jurisdiction", "currency"]
            for item in result.get("records", []):
                record_type = str(item.get("record_type") or "")
                template = profile.record_templates.get(record_type, {})
                fields = item.setdefault("fields", {})
                for field_name, value in template.items():
                    fields.setdefault(field_name, base._json_type(value))
                item["required_fields"] = _required_fields(profile, record_type, template)
                item["scope_dimensions"] = ["fund_id", "strategy_id", "portfolio_id", "account_id", "entity_id", "instrument_id", "jurisdiction", "currency"]
            for metric in result.get("source_metrics", []):
                definition = profile.metrics.get(metric.get("metric_key"), {})
                metric["quantity_kind"] = str(definition.get("quantity_kind") or _quantity_kind_from_unit(metric.get("unit"), metric.get("currency")))
                metric["definition_version"] = str(definition.get("methodology_version") or "MCC-METRIC-1.0")
                metric["description"] = str(definition.get("description") or "Source-reported metric; not independently verified by TTL.")
                metric["strategy_granularity"] = "PER_STRATEGY"
            result["strategies"] = [dict(item) for item in self.strategy_catalog]
            return result

        def _acquisition_plan(self, profile: Any, document: Mapping[str, Any]):
            if not self._is_mature_profile(profile):
                return super()._acquisition_plan(profile, document)
            # Reuse the reviewed request validator and exact UEC contract. The
            # baseline validator checks the common raw projection; after it runs,
            # enforce the mature-fund-only strategy and native field requirements
            # directly. Do not monkey-patch a module-global validator in this
            # threaded HTTP server.
            validation_doc = dict(document)
            validation_doc["cursor"] = None
            fingerprint, _base_records, internals = super()._acquisition_plan(profile, validation_doc)
            requirement_doc = document.get("requirement") or {}
            requested_field_set = {
                str(value).strip()
                for value in (requirement_doc.get("fields") or [])
                if isinstance(value, str) and value.strip()
            }
            requested_type_values = tuple(
                dict.fromkeys(
                    str(item).strip().upper()
                    for item in (requirement_doc.get("record_types") or [])
                    if isinstance(item, str) and item.strip()
                )
            )
            for native_type in requested_type_values:
                if native_type not in profile.record_templates:
                    raise base.LabRequestError(422, "MATURE_FUND_RECORD_TYPE_UNDECLARED", "The requested source-native record type is not declared by this exact profile.")
                required_projection = set(_required_fields(profile, native_type, profile.record_templates[native_type]))
                if not required_projection.issubset(requested_field_set):
                    raise base.LabRequestError(422, "SOURCE_REQUIRED_FIELD_PROJECTION_INCOMPLETE", "The authorized field projection omits source-native fields required by this record type.")
            requirement = document["requirement"]
            request_scope = document["scope"]["request"]
            time_scope = document.get("time_scope") or {}
            start = datetime.fromisoformat(str(time_scope["start"]).replace("Z", "+00:00")).astimezone(timezone.utc)
            end = datetime.fromisoformat(str(time_scope["end"]).replace("Z", "+00:00")).astimezone(timezone.utc)
            requested_types = tuple(dict.fromkeys(str(item).strip().upper() for item in (requirement.get("record_types") or [])))
            requested_fields = tuple(dict.fromkeys(str(item).strip() for item in (requirement.get("fields") or [])))
            requested_metrics = tuple(dict.fromkeys(str(item).strip().lower() for item in (requirement.get("source_metric_keys") or [])))
            fields_set = set(requested_fields)
            requested_strategies = set(request_scope.get("strategy_ids") or [])
            strategy_indexes = [
                index for index, strategy in enumerate(self.strategy_catalog)
                if not requested_strategies or strategy["strategy_id"] in requested_strategies
            ]
            if not strategy_indexes:
                raise base.LabRequestError(403, "MATURE_FUND_STRATEGY_SCOPE_REJECTED", "No selected strategy is within the synthetic fund scope.")
            requested_instruments = set(request_scope.get("instrument_ids") or [])
            records: list[dict[str, Any]] = []
            for record_type in requested_types:
                for strategy_index in strategy_indexes:
                    record = self._make_record(profile, record_type, strategy_index, request_scope, (start, end))
                    observed_at = datetime.fromisoformat(record["observed_at"].replace("Z", "+00:00")).astimezone(timezone.utc)
                    if not (start <= observed_at <= end):
                        continue
                    instrument = record["fields"].get("instrument_id")
                    if requested_instruments and instrument not in requested_instruments:
                        continue
                    projection = {key: value for key, value in record["fields"].items() if key in fields_set}
                    record["fields"] = projection
                    record["raw_payload"] = dict(projection)
                    records.append(record)
            cursor = document.get("cursor")
            offset = 0 if cursor is None else self._decode_cursor(str(cursor), profile, fingerprint)
            if offset is None:
                raise base.LabRequestError(400, "SOURCE_CURSOR_INVALID", "Cursor is invalid for this source, request, or run.")
            if offset > len(records):
                raise base.LabRequestError(400, "SOURCE_CURSOR_OFFSET_INVALID", "Cursor offset is outside the bounded result set.")
            plan = {
                "request_id": document.get("request_id"),
                "fingerprint": fingerprint,
                "record_types": list(requested_types),
                "fields": list(requested_fields),
                "metric_keys": list(requested_metrics),
                "time_scope": dict(time_scope),
            }
            return fingerprint, records, {"plan": [plan], "offset": [str(offset)]}

        def acquire_page(self, profile: Any, document: Mapping[str, Any], idempotency_header: str):
            if not self._is_mature_profile(profile):
                return super().acquire_page(profile, document, idempotency_header)
            fingerprint, records, internals = self._acquisition_plan(profile, document)
            offset = int(internals["offset"][0])
            plan = internals["plan"][0]
            header_key = str(idempotency_header or document.get("idempotency_key") or "")
            cursor_token = document.get("cursor")
            cursor_fingerprint = hashlib.sha256(str(cursor_token or "<first-page>").encode()).hexdigest()[:24]
            cache_key = (profile.system_key, f"{header_key}:{cursor_fingerprint}")
            with self._lock:
                cached = self._page_cache.get(cache_key)
                if cached:
                    cached_fingerprint, cached_body = cached
                    expected_fingerprint = base._compact_hash({"fingerprint": fingerprint, "cursor": document.get("cursor")})
                    if cached_fingerprint != expected_fingerprint:
                        return 409, self._error("IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST", "The idempotency key is already bound to a different request page.", str(document.get("request_id")))
                    return 200, json.loads(json.dumps(cached_body))
            if offset >= len(records):
                return 400, self._error("SOURCE_CURSOR_EXHAUSTED", "Cursor points beyond the bounded result set.", str(document.get("request_id")))
            page_end = min(offset + MATURE_MAX_RECORDS_PER_PAGE, len(records))
            page_source_records = records[offset:page_end]
            projected_records: list[dict[str, Any]] = []
            page_metrics: list[dict[str, Any]] = []
            page_strategy_ids: list[str] = []

            # Build source metrics against every record in this page. Each metric
            # retains an exact typed reference to its own source-native input row.
            for record in page_source_records:
                strategy_index = int(record.get("_strategy_index", 0))
                strategy = self.strategy_catalog[strategy_index]
                page_strategy_ids.append(str(strategy["strategy_id"]))
                for metric_key in plan["metric_keys"]:
                    definition = profile.metrics[metric_key]
                    if str(definition.get("input_record_type", "")).upper() != str(record["record_type"]).upper():
                        continue
                    strategy_values = definition.get("strategy_values") or _strategy_values_for(metric_key, definition)
                    metric_value = strategy_values[strategy_index]
                    metric_scope = dict(record["scope"])
                    quantity_kind = str(definition.get("quantity_kind") or _quantity_kind_from_unit(definition.get("unit"), definition.get("currency")))
                    metric_doc = {
                        "metric_key": metric_key,
                        "source_metric_id": f"MCC-MATURE-V1:{profile.system_key}:{metric_key}:{self.run_id[:8]}:{strategy['strategy_id']}",
                        "value": metric_value,
                        "unit": str(definition.get("unit") or "unknown"),
                        "period_start": record["observed_at"],
                        "period_end": record["observed_at"],
                        "granularity": "1d",
                        "producer": profile.system_key,
                        "producer_version": profile.schema_version,
                        "methodology_name": str(definition.get("methodology_name") or "Meridian Crown source-reported calculation (synthetic)"),
                        "methodology_version": str(definition.get("methodology_version") or "MCC-METRIC-1.0"),
                        "methodology_reference": f"urn:meridian-crown:metric-definition:{metric_key}:v1:quantity-kind:{quantity_kind}",
                        "input_basis": "SOURCE_RECORDS",
                        "source_input_refs": [{
                            "source_system_id": profile.system_key,
                            "record_type": record["record_type"],
                            "schema_version": profile.schema_version,
                            "source_record_id": record["source_record_id"],
                            "scope": metric_scope,
                        }],
                        "reported_at": base._utc_iso(self.now),
                        "scope": metric_scope,
                        "limitations": [FIXTURE_MARKER, "SYNTHETIC_REFERENCE_DATA", "SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED"],
                    }
                    if definition.get("currency"):
                        metric_doc["currency"] = str(definition["currency"])
                    page_metrics.append(metric_doc)
                projected_records.append({key: value for key, value in record.items() if not key.startswith("_")})

            complete = page_end >= len(records)
            returned_times = [str(record["observed_at"]) for record in projected_records]
            coverage = {
                "complete": complete,
                "pagination_complete": complete,
                "expected_record_count": len(records),
                "returned_record_count": len(projected_records),
                "requested_period_start": plan["time_scope"].get("start"),
                "requested_period_end": plan["time_scope"].get("end"),
                "returned_period_start": min(returned_times) if returned_times else None,
                "returned_period_end": max(returned_times) if returned_times else None,
                "limitations": [],
                "reason_codes": [],
                "source_snapshot_id": self.source_snapshot_id_mcc,
            }
            response = {
                "contract": base.RESULT_CONTRACT,
                "version": base.RESULT_VERSION,
                "system_id": profile.system_key,
                "schema_version": profile.schema_version,
                "request_id": plan["request_id"],
                "records": projected_records,
                "source_metrics": page_metrics,
                "coverage": coverage,
                "next_cursor": None if complete else self._cursor(profile, fingerprint, page_end),
            }
            with self._lock:
                self.requests.append({
                    "system_key": profile.system_key,
                    "request_id": plan["request_id"],
                    "idempotency_key_hash": hashlib.sha256(cache_key[1].encode()).hexdigest(),
                    "cursor_present": cursor_token is not None,
                    "record_types": list(plan["record_types"]),
                    "metric_keys": list(plan["metric_keys"]),
                    "page_offset": offset,
                    "page_end": page_end,
                    "returned_record_count": len(projected_records),
                    "strategy_id": page_strategy_ids[0] if len(page_strategy_ids) == 1 else None,
                    "strategy_ids": page_strategy_ids,
                })
                cache_fingerprint = base._compact_hash({"fingerprint": fingerprint, "cursor": document.get("cursor")})
                self._page_cache[cache_key] = (cache_fingerprint, response)
            return 200, response

    now_value = now or datetime.now(timezone.utc)
    state = MatureFundState(run_id=run_id, now=now_value)
    return base, state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Meridian Crown synthetic mature-fund API (loopback-only test fixture)")
    parser.add_argument("--repo-root", required=True, help="TTL repository root")
    parser.add_argument("--host", default=EXPECTED_HOST)
    parser.add_argument("--port", default=EXPECTED_PORT, type=int)
    parser.add_argument("--run-id", default=None)
    args = parser.parse_args(argv)
    if os.environ.get(REQUIRED_CONFIRMATION_ENV) != REQUIRED_CONFIRMATION:
        print("MATURE_FUND_API_START_BLOCKED: explicit local fixture confirmation is missing.", flush=True)
        return 2
    if args.host != EXPECTED_HOST or args.port != EXPECTED_PORT:
        print("MATURE_FUND_API_START_BLOCKED: only 127.0.0.1:8878 is authorized for the Meridian Crown IEC test fixture; Wave 17B remains on 8877.", flush=True)
        return 2
    run_id = args.run_id or os.environ.get("TTL_IEC_LAB_RUN_ID") or DEFAULT_SCOPE_RUN_ID
    try:
        base, state = build_mature_fund_state(args.repo_root, run_id=run_id)
        # Validate all 12 new capability snapshots with the same validator IEC
        # uses. Import the validator from the application contract module rather
        # than treating the reviewed source server as the contract authority.
        backend_path = str((Path(args.repo_root).resolve() / "backend"))
        if backend_path not in sys.path:
            sys.path.insert(0, backend_path)
        contract_module = importlib.import_module(
            "app.services.institutional_evidence_connectivity.integrations.institutional_api"
        )
        validate_capability_document = contract_module.validate_capability_document
        for profile in state.profiles.values():
            cap = state.capabilities(profile)
            if profile.system_key.startswith("meridian-crown-"):
                validated = validate_capability_document(
                    cap,
                    expected_system_id=profile.system_key,
                    expected_schema_version=profile.schema_version,
                )
                if validated.version != "1.1" or not validated.family_capabilities:
                    raise RuntimeError("Mature-fund capability contract is not a valid v1.1 grouped declaration.")
    except Exception as exc:
        print(f"MATURE_FUND_API_START_BLOCKED: source contract validation failed ({type(exc).__name__}).", flush=True)
        return 2
    try:
        server = base.create_server(state, host=args.host, port=args.port)
    except OSError:
        print("MATURE_FUND_API_START_BLOCKED: 127.0.0.1:8878 is already in use. No process was stopped.", flush=True)
        return 2
    print("MERIDIAN_CROWN_MATURE_FUND_REFERENCE_API: STARTED", flush=True)
    print(f"BASE_URL: http://{args.host}:{args.port}", flush=True)
    print(f"INSTITUTION: {INSTITUTION_NAME}", flush=True)
    print(f"FIXTURE_MARKER: {FIXTURE_MARKER} (MCC-specific TEST_ONLY provenance marker)", flush=True)
    print("MATURE_FUND_SYSTEM_PROFILES: 12", flush=True)
    print("BASELINE_LAB_SYSTEM_PROFILES: 12 (retained unchanged)", flush=True)
    print("CANONICAL_CLAIM_CATEGORIES: 11", flush=True)
    print("STRATEGY_PROFILES: 4", flush=True)
    print("PERSISTENCE: NONE", flush=True)
    print("NETWORK_SCOPE: LOOPBACK_ONLY", flush=True)
    print("PRODUCTION_MAPPING_BINDINGS: UNCHANGED; all new source-native families remain UNMAPPED", flush=True)
    print("Browse /health, /fixture-info and /api/v1/systems. Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("MERIDIAN_CROWN_MATURE_FUND_REFERENCE_API: STOPPING", flush=True)
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
