"""Synthetic multi-domain institutional API for IEC integration testing.

This is a deterministic, in-memory test fixture. It is not a vendor connector,
not a source of real fund data, and not a source of approved production mapping.
The production general-acquisition mapping registry is never imported or changed.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Mapping
from urllib.parse import unquote, urlsplit

BASE_URL = "http://127.0.0.1:8877"
FIXTURE_MARKER = "TTL_IEC_INSTITUTIONAL_SYSTEMS_LAB_WAVE17B"
API_CONTRACT = "TTL_INSTITUTIONAL_SOURCE_API"
API_VERSION = "1.1"
RESULT_CONTRACT = "TTL_INSTITUTIONAL_ACQUISITION_RESULT"
RESULT_VERSION = "1.0"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8877
# Only the local IEC development frontend may read the non-sensitive fixture catalogue.
# No credentials are allowed and no acquisition or capability endpoint receives CORS access.
LOCAL_FRONTEND_ORIGINS = frozenset({
    "http://localhost:3001",
    "http://127.0.0.1:3001",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
})
MAX_REQUEST_BYTES = 512 * 1024
PAGE_SIZE = 1
REQUIRED_CONFIRMATION_ENV = "TTL_IEC_LAB_LOCAL_CONFIRMATION"
REQUIRED_CONFIRMATION = "RUN_IEC_INSTITUTIONAL_SYSTEMS_LAB_LOCAL_API"

# This catalogue is based on the current static UCS source-category audit.
# The family labels used by non-risk profiles are lab-declared source labels,
# NOT authoritative TTL mapping approvals. Test mappings are a later gate.
_PROFILE_SOURCE: dict[str, dict[str, Any]] = {
    "IDENTITY": {
        "system_key": "ttl-iec-lab-identity-api",
        "system_name": "Synthetic Institutional Identity and Ownership API",
        "schema_version": "identity-source-v1",
        "source_role": "IDENTITY",
        "family_groups": {"IEC_LAB_IDENTITY": ["LEGAL_ENTITY", "OWNERSHIP_RECORD", "ACCOUNT_IDENTITY"]},
        "records": {
            "legal_entity": {"legal_name": "Northstar Demonstration Capital (Synthetic)", "registration_status": "ACTIVE", "jurisdiction": "GB", "registry_reference": "SYN-LE-0001"},
            "ownership_record": {"owner_entity_id": "SYN-OWNER-0001", "ownership_percentage": 68.5, "ownership_class": "ORDINARY", "effective_from": "2026-01-01T00:00:00Z"},
            "account_identity": {"account_id": "SYN-ACCT-0001", "account_type": "INSTITUTIONAL_CUSTODY", "account_status": "ACTIVE", "owner_entity_id": "SYN-ENTITY-0001"},
        },
        "metrics": {
            "account_count": {"value": 3, "unit": "count", "input_record_type": "ACCOUNT_IDENTITY"},
            "ownership_percentage": {"value": 68.5, "unit": "percent", "input_record_type": "OWNERSHIP_RECORD"},
        },
    },
    "INFRASTRUCTURE": {
        "system_key": "ttl-iec-lab-infrastructure-api",
        "system_name": "Synthetic Institutional Infrastructure Resilience API",
        "schema_version": "infrastructure-source-v1",
        "source_role": "INFRASTRUCTURE",
        "family_groups": {"IEC_LAB_INFRASTRUCTURE": ["SYSTEM_ASSET", "INCIDENT_RECORD", "RECOVERY_TEST"]},
        "records": {
            "system_asset": {"asset_id": "SYN-ASSET-0001", "system_name": "Portfolio Risk Service Node A", "availability_tier": "CRITICAL", "environment": "TEST", "asset_status": "IN_SERVICE"},
            "incident_record": {"incident_id": "SYN-INC-0001", "severity": "SEV2", "service_name": "Risk Calculation API", "incident_status": "CLOSED", "duration_minutes": 18.4},
            "recovery_test": {"recovery_test_id": "SYN-REC-0001", "result": "PASS", "recovery_time_minutes": 18.4, "test_type": "RESTORE_DRILL"},
        },
        "metrics": {
            "incident_count": {"value": 2, "unit": "count", "input_record_type": "INCIDENT_RECORD"},
            "recovery_time": {"value": 18.4, "unit": "minute", "input_record_type": "RECOVERY_TEST"},
            "uptime_ratio": {"value": 0.997, "unit": "ratio", "input_record_type": "SYSTEM_ASSET"},
        },
    },
    "FINANCIAL": {
        "system_key": "ttl-iec-lab-financial-api",
        "system_name": "Synthetic Fund Financial Operations API",
        "schema_version": "financial-operations-v1",
        "source_role": "FINANCIAL",
        "family_groups": {"IEC_LAB_FINANCIAL": ["FINANCIAL_STATEMENT", "LEDGER_ENTRY", "BANK_STATEMENT", "CUSTODY_HOLDING"]},
        "records": {
            "financial_statement": {"statement_period_end": "2026-09-30T00:00:00Z", "currency": "USD", "total_assets": 52400000.0, "total_liabilities": 31000000.0, "net_assets": 21400000.0},
            "ledger_entry": {"ledger_entry_id": "SYN-LEDGER-0001", "account_code": "1000-USD", "debit_amount": 125000.0, "credit_amount": 0.0, "currency": "USD", "entry_status": "POSTED"},
            "bank_statement": {"bank_account_ref": "SYN-BANK-0001", "statement_end_date": "2026-09-30T00:00:00Z", "ending_balance": 3100000.0, "currency": "USD"},
            "custody_holding": {"security_ref": "SYN-UST-2029", "quantity": 120000.0, "market_value": 12400000.0, "currency": "USD"},
        },
        "metrics": {
            "cash_balance": {"value": 3100000.0, "unit": "USD", "currency": "USD", "input_record_type": "BANK_STATEMENT"},
            "leverage_ratio": {"value": 1.25, "unit": "multiple", "input_record_type": "FINANCIAL_STATEMENT"},
            "nav": {"value": 21400000.0, "unit": "USD", "currency": "USD", "input_record_type": "FINANCIAL_STATEMENT"},
        },
    },
    "TRADING": {
        "system_key": "ttl-iec-lab-trading-api",
        "system_name": "Synthetic Institutional Trading Operations API",
        "schema_version": "trading-operations-v1",
        "source_role": "TRADING",
        "family_groups": {"TRADING_ACTIVITY": ["ORDER", "EXECUTION", "POSITION", "TRADE"]},
        "records": {
            "order": {"order_id": "SYN-ORDER-0001", "instrument_id": "XAUUSD-SYN", "side": "BUY", "quantity": 2.0, "order_status": "FILLED"},
            "execution": {"execution_id": "SYN-EXEC-0001", "order_id": "SYN-ORDER-0001", "filled_quantity": 2.0, "average_price": 2350.0, "currency": "USD", "venue": "SYNTHETIC_SIM"},
            "position": {"instrument_id": "XAUUSD-SYN", "net_quantity": 2.0, "market_value": 4700.0, "currency": "USD"},
            "trade": {"trade_id": "SYN-TRADE-0001", "instrument_id": "XAUUSD-SYN", "realized_pnl": 125.0, "currency": "USD", "side": "BUY"},
        },
        "metrics": {
            "source_reported_drawdown": {"value": 0.061, "unit": "ratio", "input_record_type": "TRADE"},
            "source_reported_return": {"value": 0.084, "unit": "ratio", "input_record_type": "TRADE"},
            "source_reported_win_rate": {"value": 0.56, "unit": "ratio", "input_record_type": "TRADE"},
        },
    },
    "RISK": {
        # Preserve the exact Wave 16 test-source identity and schema so IEC's
        # reviewed loopback test adapter can recognize this profile. Other lab
        # source profiles are NOT automatically authorized by this identity.
        "system_key": "ttl-iec-wave16-sample-risk-api",
        "system_name": "Synthetic Fund Risk and Exposure Control API",
        "schema_version": "sample-risk-v1",
        "source_role": "RISK",
        "family_groups": {
            "RISK_POSITION": ["RISK_POSITION", "RISK_SNAPSHOT"],
            "IEC_LAB_RISK_CONTROLS": ["RISK_LIMIT", "RISK_LIMIT_BREACH", "RISK_OVERRIDE_EVENT", "STRESS_TEST"],
        },
        "records": {
            "risk_position": {"instrument_id": "XAUUSD-SYN", "gross_exposure": 126000.0, "net_exposure": 88000.0, "currency": "USD"},
            "risk_snapshot": {"gross_exposure": 126000.0, "net_exposure": 88000.0, "margin_used": 18250.0, "currency": "USD"},
            "risk_limit": {"limit_id": "SYN-LIMIT-0001", "metric_key": "gross_exposure", "limit_value": 150000.0, "unit": "USD", "limit_status": "ACTIVE"},
            "risk_limit_breach": {"breach_id": "SYN-BREACH-0001", "limit_id": "SYN-LIMIT-0001", "threshold": 150000.0, "observed_value": 151200.0, "breach_status": "RESOLVED"},
            "risk_override_event": {"override_id": "SYN-OVERRIDE-0001", "limit_id": "SYN-LIMIT-0001", "actor_role": "SYNTHETIC_RISK_OFFICER", "reason_code": "TEST_APPROVED_OVERRIDE"},
            "stress_test": {"stress_test_id": "SYN-STRESS-0001", "scenario_name": "Synthetic rates up / metals down", "loss_estimate": 46500.0, "currency": "USD", "run_status": "COMPLETED"},
        },
        "metrics": {
            "gross_exposure": {"value": 126000.0, "unit": "USD", "currency": "USD", "input_record_type": "RISK_SNAPSHOT"},
            "net_exposure": {"value": 88000.0, "unit": "USD", "currency": "USD", "input_record_type": "RISK_SNAPSHOT"},
            "source_stress_loss": {"value": 46500.0, "unit": "USD", "currency": "USD", "input_record_type": "STRESS_TEST"},
            "source_var": {"value": 4300.0, "unit": "USD", "currency": "USD", "input_record_type": "RISK_SNAPSHOT"},
            "stress_loss": {"value": 46500.0, "unit": "USD", "currency": "USD", "input_record_type": "STRESS_TEST"},
            "var_99_1d": {"value": 4300.0, "unit": "USD", "currency": "USD", "input_record_type": "RISK_SNAPSHOT"},
        },
    },
    "GOVERNANCE": {
        "system_key": "ttl-iec-lab-governance-api",
        "system_name": "Synthetic Institutional Governance and Controls API",
        "schema_version": "governance-controls-v1",
        "source_role": "GOVERNANCE",
        "family_groups": {"IEC_LAB_GOVERNANCE": ["POLICY_RECORD", "APPROVAL_RECORD", "BOARD_RECORD", "EXCEPTION_RECORD", "REMEDIATION_RECORD"]},
        "records": {
            "policy_record": {"policy_id": "SYN-POL-0001", "policy_version": "3.2", "policy_status": "APPROVED"},
            "approval_record": {"approval_id": "SYN-APPROVAL-0001", "approval_status": "APPROVED", "approval_cycle_days": 2.7, "approved_by_role": "SYNTHETIC_CONTROL_COMMITTEE"},
            "board_record": {"meeting_id": "SYN-BOARD-2026-Q3", "resolution_count": 4, "minutes_status": "APPROVED"},
            "exception_record": {"exception_id": "SYN-EXCEPTION-0001", "severity": "MEDIUM", "exception_status": "OPEN", "age_days": 6},
            "remediation_record": {"remediation_id": "SYN-REMEDIATION-0001", "exception_id": "SYN-EXCEPTION-0001", "remediation_status": "IN_PROGRESS", "owner_role": "SYNTHETIC_CONTROL_OWNER"},
        },
        "metrics": {
            "approval_cycle_time": {"value": 2.7, "unit": "day", "input_record_type": "APPROVAL_RECORD"},
            "open_exception_count": {"value": 1, "unit": "count", "input_record_type": "EXCEPTION_RECORD"},
        },
    },
    "DUE_DILIGENCE": {
        "system_key": "ttl-iec-lab-due-diligence-api",
        "system_name": "Synthetic Institutional Due Diligence API",
        "schema_version": "due-diligence-v1",
        "source_role": "DUE_DILIGENCE",
        "family_groups": {"IEC_LAB_DUE_DILIGENCE": ["QUESTIONNAIRE_RESPONSE", "SUPPORTING_DOCUMENT", "DILIGENCE_OPEN_ITEM"]},
        "records": {
            "questionnaire_response": {"questionnaire_id": "SYN-DDQ-0001", "completion_ratio": 0.92, "response_status": "SUBMITTED"},
            "supporting_document": {"document_id": "SYN-DDDOC-0001", "document_type": "AUDITED_FINANCIALS", "document_version": "2025-SYNTHETIC", "integrity_state": "HASHED"},
            "diligence_open_item": {"open_item_id": "SYN-DDITEM-0001", "priority": "HIGH", "item_status": "OPEN", "days_open": 12, "owner_role": "SYNTHETIC_DD_TEAM"},
        },
        "metrics": {
            "open_item_count": {"value": 3, "unit": "count", "input_record_type": "DILIGENCE_OPEN_ITEM"},
            "review_completion_ratio": {"value": 0.92, "unit": "ratio", "input_record_type": "QUESTIONNAIRE_RESPONSE"},
        },
    },
    "TRANSPARENCY": {
        "system_key": "ttl-iec-lab-transparency-api",
        "system_name": "Synthetic Institutional Disclosure API",
        "schema_version": "transparency-disclosure-v1",
        "source_role": "TRANSPARENCY",
        "family_groups": {"IEC_LAB_TRANSPARENCY": ["DISCLOSURE_DOCUMENT", "PUBLICATION_EVENT", "VERSION_RECORD"]},
        "records": {
            "disclosure_document": {"disclosure_id": "SYN-DISC-0001", "document_version": "2.1", "approval_status": "APPROVED", "completeness_ratio": 0.96},
            "publication_event": {"publication_id": "SYN-PUB-0001", "channel": "SYNTHETIC_INVESTOR_PORTAL", "publication_status": "PUBLISHED", "latency_hours": 7.5},
            "version_record": {"object_id": "SYN-POL-0001", "object_version": "3.2", "change_type": "MINOR", "published": True},
        },
        "metrics": {
            "disclosure_completeness_ratio": {"value": 0.96, "unit": "ratio", "input_record_type": "DISCLOSURE_DOCUMENT"},
            "publication_latency": {"value": 7.5, "unit": "hour", "input_record_type": "PUBLICATION_EVENT"},
        },
    },
    "INTEGRITY": {
        "system_key": "ttl-iec-lab-integrity-api",
        "system_name": "Synthetic Evidence Integrity and Reconciliation API",
        "schema_version": "integrity-controls-v1",
        "source_role": "INTEGRITY",
        "family_groups": {"IEC_LAB_INTEGRITY": ["CONTENT_HASH", "DIGITAL_SIGNATURE", "CORRECTION_EVENT", "RECONCILIATION_ITEM"]},
        "records": {
            "content_hash": {"object_ref": "SYN-DOC-0001", "hash_algorithm": "SHA-256", "content_hash": "5e8f4e2c0a9b7d6c5f4e3d2c1b0a99887766554433221100ffeeddccbbaa0099", "hash_status": "RECORDED"},
            "digital_signature": {"signature_id": "SYN-SIG-0001", "signature_algorithm": "Ed25519", "verification_status": "PASS", "signing_actor": "SYNTHETIC_SIGNER"},
            "correction_event": {"correction_id": "SYN-CORR-0001", "object_ref": "SYN-DOC-0001", "reason_code": "SYNTHETIC_VALUE_CORRECTION", "prior_version": "1", "current_version": "2"},
            "reconciliation_item": {"reconciliation_id": "SYN-RECON-0001", "source_total": 100000.0, "comparison_total": 99980.0, "break_amount": 20.0, "currency": "USD", "reconciliation_status": "OPEN"},
        },
        "metrics": {
            "reconciliation_break_count": {"value": 2, "unit": "count", "input_record_type": "RECONCILIATION_ITEM"},
            "validation_failure_count": {"value": 1, "unit": "count", "input_record_type": "CONTENT_HASH"},
        },
    },
    "COMPLIANCE": {
        "system_key": "ttl-iec-lab-compliance-api",
        "system_name": "Synthetic Institutional Compliance Operations API",
        "schema_version": "compliance-operations-v1",
        "source_role": "COMPLIANCE",
        "family_groups": {"IEC_LAB_COMPLIANCE": ["LICENSE_RECORD", "FILING_RECEIPT", "REGULATORY_NOTICE", "CONTROL_TEST"]},
        "records": {
            "license_record": {"license_id": "SYN-LIC-0001", "license_type": "FIRM_AUTHORIZATION", "jurisdiction": "GB", "license_status": "ACTIVE", "expiry_date": "2027-12-31"},
            "filing_receipt": {"filing_id": "SYN-FILING-0001", "filing_type": "QUARTERLY_RETURN", "receipt_status": "ACCEPTED", "authority_ref": "SYN-REGULATOR-01"},
            "regulatory_notice": {"notice_id": "SYN-NOTICE-0001", "severity": "LOW", "notice_status": "ACKNOWLEDGED"},
            "control_test": {"control_id": "SYN-CTRL-0001", "control_name": "Synthetic Screening Control", "control_result": "PASS", "test_scope": "SYNTHETIC_SUBJECTS"},
        },
        "metrics": {
            "filing_completion_ratio": {"value": 0.98, "unit": "ratio", "input_record_type": "FILING_RECEIPT"},
            "screening_count": {"value": 12, "unit": "count", "input_record_type": "CONTROL_TEST"},
            "training_completion_ratio": {"value": 0.90, "unit": "ratio", "input_record_type": "CONTROL_TEST"},
        },
    },
    "REPUTATION": {
        "system_key": "ttl-iec-lab-reputation-api",
        "system_name": "Synthetic Public-Case and Dispute API",
        "schema_version": "reputation-cases-v1",
        "source_role": "REPUTATION",
        "family_groups": {"IEC_LAB_REPUTATION": ["PUBLIC_CASE", "LITIGATION_DOCKET", "REGULATORY_FINDING", "DISPUTE_RESOLUTION"]},
        "records": {
            "public_case": {"case_id": "SYN-CASE-0001", "source_name": "Synthetic Public Register", "case_type": "CIVIL_DISPUTE", "case_status": "OPEN", "jurisdiction": "GB"},
            "litigation_docket": {"docket_id": "SYN-DOCKET-0001", "court_name": "Synthetic Commercial Court", "case_reference": "SYN-2026-017", "docket_status": "ACTIVE"},
            "regulatory_finding": {"finding_id": "SYN-FINDING-0001", "authority_ref": "SYN-REGULATOR-01", "finding_outcome": "NO_BREACH"},
            "dispute_resolution": {"dispute_id": "SYN-DISPUTE-0001", "resolution_type": "SETTLEMENT", "resolution_status": "RESOLVED", "resolution_age_days": 21},
        },
        "metrics": {
            "open_case_count": {"value": 1, "unit": "count", "input_record_type": "PUBLIC_CASE"},
            "resolved_case_count": {"value": 4, "unit": "count", "input_record_type": "DISPUTE_RESOLUTION"},
        },
    },
}

# Portfolio is a source-system class, not a canonical ClaimType. It can only
# support explicit Trading/Risk requirements through reviewed test mappings.
_PROFILE_SOURCE["PORTFOLIO_SOURCE"] = {
    "system_key": "ttl-iec-lab-portfolio-api",
    "system_name": "Synthetic Institutional Portfolio and Holdings API",
    "schema_version": "portfolio-source-v1",
    "source_role": "PORTFOLIO_SOURCE",
    "eligible_claim_types": ["TRADING", "RISK"],
    "family_groups": {
        "RISK_POSITION": ["RISK_POSITION", "RISK_SNAPSHOT"],
        "TRADING_ACTIVITY": ["POSITION", "TRADE"],
    },
    "records": {
        "risk_position": {"instrument_id": "SYN-PORT-ASSET-01", "gross_exposure": 126000.0, "net_exposure": 88000.0, "currency": "USD"},
        "risk_snapshot": {"gross_exposure": 126000.0, "net_exposure": 88000.0, "margin_used": 18250.0, "currency": "USD"},
        "position": {"instrument_id": "SYN-PORT-ASSET-01", "net_quantity": 2.0, "market_value": 4700.0, "currency": "USD"},
        "trade": {"trade_id": "SYN-PORT-TRADE-01", "instrument_id": "SYN-PORT-ASSET-01", "realized_pnl": 125.0, "currency": "USD", "side": "BUY"},
    },
    "metrics": {
        "gross_exposure": {"value": 126000.0, "unit": "USD", "currency": "USD", "input_record_type": "RISK_SNAPSHOT"},
        "net_exposure": {"value": 88000.0, "unit": "USD", "currency": "USD", "input_record_type": "RISK_SNAPSHOT"},
        "source_reported_drawdown": {"value": 0.061, "unit": "ratio", "input_record_type": "TRADE"},
        "source_reported_return": {"value": 0.084, "unit": "ratio", "input_record_type": "TRADE"},
    },
}

# Static audit-derived expected declarations. A static support declaration is
# not a runtime mapping approval; tests guard catalogue drift against the audit.
EXPECTED_SUPPORT: dict[str, dict[str, tuple[str, ...]]] = {
    "IDENTITY": {"records": ("LEGAL_ENTITY", "OWNERSHIP_RECORD", "ACCOUNT_IDENTITY"), "metrics": ("account_count", "ownership_percentage")},
    "INFRASTRUCTURE": {"records": ("SYSTEM_ASSET", "INCIDENT_RECORD", "RECOVERY_TEST"), "metrics": ("incident_count", "recovery_time", "uptime_ratio")},
    "FINANCIAL": {"records": ("FINANCIAL_STATEMENT", "LEDGER_ENTRY", "BANK_STATEMENT", "CUSTODY_HOLDING"), "metrics": ("nav", "cash_balance", "leverage_ratio")},
    "TRADING": {"records": ("ORDER", "EXECUTION", "POSITION", "TRADE"), "metrics": ("source_reported_return", "source_reported_drawdown", "source_reported_win_rate")},
    "RISK": {"records": ("RISK_POSITION", "RISK_SNAPSHOT", "RISK_LIMIT", "RISK_LIMIT_BREACH", "RISK_OVERRIDE_EVENT", "STRESS_TEST"), "metrics": ("source_var", "var_99_1d", "source_stress_loss", "stress_loss", "gross_exposure", "net_exposure")},
    "GOVERNANCE": {"records": ("POLICY_RECORD", "APPROVAL_RECORD", "BOARD_RECORD", "EXCEPTION_RECORD", "REMEDIATION_RECORD"), "metrics": ("approval_cycle_time", "open_exception_count")},
    "DUE_DILIGENCE": {"records": ("QUESTIONNAIRE_RESPONSE", "SUPPORTING_DOCUMENT", "DILIGENCE_OPEN_ITEM"), "metrics": ("review_completion_ratio", "open_item_count")},
    "TRANSPARENCY": {"records": ("DISCLOSURE_DOCUMENT", "PUBLICATION_EVENT", "VERSION_RECORD"), "metrics": ("disclosure_completeness_ratio", "publication_latency")},
    "INTEGRITY": {"records": ("CONTENT_HASH", "DIGITAL_SIGNATURE", "CORRECTION_EVENT", "RECONCILIATION_ITEM"), "metrics": ("validation_failure_count", "reconciliation_break_count")},
    "COMPLIANCE": {"records": ("LICENSE_RECORD", "FILING_RECEIPT", "REGULATORY_NOTICE", "CONTROL_TEST"), "metrics": ("filing_completion_ratio", "screening_count", "training_completion_ratio")},
    "REPUTATION": {"records": ("PUBLIC_CASE", "LITIGATION_DOCKET", "REGULATORY_FINDING", "DISPUTE_RESOLUTION"), "metrics": ("open_case_count", "resolved_case_count")},
}


def _utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _compact_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return _utc_iso(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_safe(v) for v in value]
    return value


@dataclass
class LabProfile:
    claim_type: str | None
    system_key: str
    system_name: str
    schema_version: str
    source_role: str
    family_groups: dict[str, tuple[str, ...]]
    record_templates: dict[str, dict[str, Any]]
    metrics: dict[str, dict[str, Any]]
    eligible_claim_types: tuple[str, ...]

    @property
    def record_types(self) -> tuple[str, ...]:
        return tuple(self.record_templates)

    @property
    def fields(self) -> tuple[str, ...]:
        return tuple(sorted({field for values in self.record_templates.values() for field in values} | {
            "account_id", "entity_id", "portfolio_id", "currency", "observed_at", "effective_at"
        }))

    @property
    def metric_keys(self) -> tuple[str, ...]:
        return tuple(self.metrics)

    def records_for_family(self, family: str) -> tuple[str, ...]:
        return self.family_groups[family]


def _initial_run_id() -> str:
    """Preserve a selected local fixture identity across a controlled restart.

    When unset, retain the original per-process random identity behavior. The
    override is local-test-only and must be a 16-character hexadecimal ID.
    """
    configured = os.environ.get("TTL_IEC_LAB_RUN_ID")
    if configured is None or not configured.strip():
        return uuid.uuid4().hex[:16]
    value = configured.strip().lower()
    if len(value) != 16 or any(ch not in "0123456789abcdef" for ch in value):
        raise RuntimeError("TTL_IEC_LAB_RUN_ID must be exactly 16 hexadecimal characters.")
    return value


@dataclass
class LabState:
    """One process-run's bounded synthetic data, request log and cursor secret."""
    run_id: str = field(default_factory=_initial_run_id)
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    account_id: str = field(init=False)
    entity_id: str = field(init=False)
    portfolio_id: str = field(init=False)
    source_snapshot_id: str = field(init=False)
    profiles: dict[str, LabProfile] = field(default_factory=dict)
    requests: list[dict[str, Any]] = field(default_factory=list)
    _cursor_secret: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)
    _page_cache: dict[tuple[str, str], tuple[str, dict[str, Any]]] = field(default_factory=dict, repr=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)
    started_monotonic: float = field(default_factory=time.monotonic, repr=False)

    def __post_init__(self) -> None:
        # This is an explicitly loopback-only, non-persistent synthetic fixture.
        # Opaque page cursors must remain verifiable when the same run is
        # restarted; otherwise durable IEC checkpoints can reference a cursor
        # signed by a previous process's random key and fail with HTTP 400.
        # This deterministic value is not a production credential or auth token.
        self._cursor_secret = hashlib.sha256(
            b"TTL_IEC_LOCAL_SYNTHETIC_SOURCE_CURSOR_V1\0" + self.run_id.encode("ascii")
        ).digest()
        self.account_id = f"SYN-ACCT-{self.run_id[:8].upper()}"
        self.entity_id = f"SYN-ENTITY-{self.run_id[:8].upper()}"
        self.portfolio_id = f"SYN-PORT-{self.run_id[:8].upper()}"
        self.source_snapshot_id = f"SYN-SNAPSHOT-{self.run_id[:8].upper()}"
        if not self.profiles:
            self.profiles = {key: self._build_profile(key, value) for key, value in _PROFILE_SOURCE.items()}

    def _build_profile(self, source_key: str, raw: dict[str, Any]) -> LabProfile:
        templates: dict[str, dict[str, Any]] = {}
        for record_type, source_fields in raw["records"].items():
            # Shared audit scope and timestamps are separate contract fields; the
            # fields projection retains only what the caller authorizes.
            templates[record_type.upper()] = dict(source_fields)
        families = {name: tuple(types) for name, types in raw["family_groups"].items()}
        return LabProfile(
            claim_type=source_key if source_key in EXPECTED_SUPPORT else None,
            system_key=raw["system_key"],
            system_name=raw["system_name"],
            schema_version=raw["schema_version"],
            source_role=raw["source_role"],
            family_groups=families,
            record_templates=templates,
            metrics={k: dict(v) for k, v in raw["metrics"].items()},
            eligible_claim_types=tuple(raw.get("eligible_claim_types", (source_key,) if source_key in EXPECTED_SUPPORT else ())),
        )

    def fixture_info(self) -> dict[str, Any]:
        return {
            "fixture_marker": FIXTURE_MARKER,
            "api_contract": API_CONTRACT,
            "api_version": API_VERSION,
            "network_scope": "LOOPBACK_ONLY",
            "persistence": "NONE",
            "source_metric_status": "SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED",
            "mapping_status": "NO_PRODUCTION_MAPPINGS_APPROVED_BY_THIS_FIXTURE",
            "trust_intelligence": "DOWNSTREAM_ONLY_NOT_A_DIRECT_SOURCE_PROFILE",
            "run_id": self.run_id,
            "default_scope": {
                "account_id": self.account_id,
                "entity_id": self.entity_id,
                "portfolio_id": self.portfolio_id,
                "jurisdiction": "GB",
                "currency": "USD",
            },
            "systems": [self.profile_summary(profile) for profile in self.profiles.values()],
        }

    def profile_summary(self, profile: LabProfile) -> dict[str, Any]:
        cap_path = f"/api/v1/systems/{profile.system_key}/capabilities"
        schema_path = f"/api/v1/systems/{profile.system_key}/schema"
        acquisition_path = f"/api/v1/systems/{profile.system_key}/acquisitions"
        return {
            "system_key": profile.system_key,
            "system_name": profile.system_name,
            "source_role": profile.source_role,
            "schema_version": profile.schema_version,
            "canonical_claim_type": profile.claim_type,
            "eligible_claim_types": list(profile.eligible_claim_types),
            "evidence_families": list(profile.family_groups.keys()),
            "record_type_count": len(profile.record_types),
            "source_metric_key_count": len(profile.metric_keys),
            "capabilities_path": cap_path,
            "schema_path": schema_path,
            "acquisition_path": acquisition_path,
            "auth_mode": "NONE_TEST_FIXTURE_ONLY",
        }

    def profile_by_key(self, system_key: str) -> LabProfile | None:
        return next((p for p in self.profiles.values() if p.system_key == system_key), None)

    def health(self, system_key: str | None = None) -> dict[str, Any]:
        profile = self.profile_by_key(system_key) if system_key else None
        return {
            "status": "ok",
            "fixture_marker": FIXTURE_MARKER,
            "persistence": "NONE",
            "network_scope": "LOOPBACK_ONLY",
            "system_id": profile.system_key if profile else None,
            "schema_version": profile.schema_version if profile else None,
            "checked_at": _utc_iso(datetime.now(timezone.utc)),
        }

    def capabilities(self, profile: LabProfile) -> dict[str, Any]:
        start = _utc_iso(self.now - timedelta(days=30))
        end = _utc_iso(self.now)
        family_capabilities = []
        for family, record_types in profile.family_groups.items():
            family_fields = sorted({field for record_type in record_types for field in profile.record_templates[record_type]} | {
                "account_id", "entity_id", "portfolio_id", "currency", "observed_at", "effective_at"
            })
            family_metrics = []
            for key, definition in profile.metrics.items():
                if definition["input_record_type"] not in record_types:
                    continue
                family_metrics.append({
                    "metric_key": key,
                    "unit": definition["unit"],
                    "input_basis": "SOURCE_RECORDS",
                    "input_record_type": definition["input_record_type"],
                    "granularity": "1d",
                    "methodology_name": "Source-system declared calculation",
                    "methodology_version": "1.0-synthetic",
                    "history_start": start,
                    "history_end": end,
                    "history_coverage_state": "BOUNDED",
                })
            family_capabilities.append({
                "evidence_family": family,
                "record_types": list(record_types),
                "fields": family_fields,
                "granularities": ["intraday", "1d"],
                "source_metrics": family_metrics,
                # Expose minimum raw projections during discovery, not only at
                # acquisition time, so least-privilege grants can include exactly
                # the required fields and avoid hidden 4xx errors at the source.
                "record_requirements": [
                    {
                        "record_type": record_type,
                        "required_fields": _required_fields_for(
                            record_type, profile.record_templates[record_type]
                        ),
                    }
                    for record_type in record_types
                ],
                "history": {"coverage_state": "BOUNDED", "start": start, "end": end, "notes": FIXTURE_MARKER},
            })
        families = [item["evidence_family"] for item in family_capabilities]
        return {
            "contract": API_CONTRACT,
            "version": API_VERSION,
            "system_id": profile.system_key,
            "system_name": profile.system_name,
            "schema_version": profile.schema_version,
            "evidence_families": families,
            "record_types": [],
            "fields": [],
            "source_metrics": [],
            "family_capabilities": family_capabilities,
        }

    def schema(self, profile: LabProfile) -> dict[str, Any]:
        record_schemas = []
        for record_type, sample_values in profile.record_templates.items():
            field_schema = {key: _json_type(value) for key, value in sample_values.items()}
            field_schema.update({
                "account_id": "string",
                "entity_id": "string",
                "portfolio_id": "string",
                "currency": "string",
                "observed_at": "date-time",
                "effective_at": "date-time",
            })
            record_schemas.append({
                "record_type": record_type,
                "fields": field_schema,
                "scope_dimensions": ["account_id", "entity_id", "portfolio_id", "jurisdiction", "currency"],
                "required_fields": _required_fields_for(record_type, sample_values),
            })
        metric_schemas = []
        for key, definition in profile.metrics.items():
            metric_schemas.append({
                "metric_key": key,
                "value_type": "number",
                "unit": definition["unit"],
                "currency": definition.get("currency"),
                "input_basis": "SOURCE_RECORDS",
                "input_record_type": definition["input_record_type"],
                "producer_status": "SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED",
            })
        return {
            "contract": "TTL_INSTITUTIONAL_SOURCE_SCHEMA",
            "version": "1.0",
            "fixture_marker": FIXTURE_MARKER,
            "system_id": profile.system_key,
            "schema_version": profile.schema_version,
            "source_role": profile.source_role,
            "records": record_schemas,
            "source_metrics": metric_schemas,
            "pagination": {"cursor_type": "OPAQUE_SIGNED_TOKEN", "page_size": PAGE_SIZE},
            "limits": {"max_request_bytes": MAX_REQUEST_BYTES, "max_record_types_per_request": 32, "max_metric_keys_per_request": 100},
            "persistence": "NONE",
        }

    def _scope_for_record(self, request_scope: Mapping[str, Any] | None = None) -> dict[str, str]:
        request_scope = request_scope or {}
        plural_to_singular = {
            "entity_ids": "entity_id",
            "account_ids": "account_id",
            "portfolio_ids": "portfolio_id",
            "jurisdictions": "jurisdiction",
            "currencies": "currency",
        }
        expected = {
            "entity_id": self.entity_id,
            "account_id": self.account_id,
            "portfolio_id": self.portfolio_id,
            "jurisdiction": "GB",
            "currency": "USD",
        }
        selected: dict[str, str] = {}
        for plural, singular in plural_to_singular.items():
            values = request_scope.get(plural) or []
            if values:
                selected[singular] = expected[singular]
        return selected

    def _scope_request_allowed(self, request_scope: Mapping[str, Any]) -> bool:
        if not isinstance(request_scope, Mapping):
            return False
        allowed_values = {
            "account_ids": {self.account_id},
            "entity_ids": {self.entity_id},
            "portfolio_ids": {self.portfolio_id},
            "jurisdictions": {"GB"},
            "currencies": {"USD"},
        }
        saw_bound = False
        for key, value in request_scope.items():
            if key not in allowed_values:
                # Empty dimensions are present on the canonical request contract.
                if value in (None, [], (), ""):
                    continue
                return False
            if value in (None, [], (), ""):
                continue
            saw_bound = True
            if not isinstance(value, list) or not value or any(not isinstance(v, str) for v in value):
                return False
            if not set(value).issubset(allowed_values[key]):
                return False
        return saw_bound

    def _make_record(
        self,
        profile: LabProfile,
        record_type: str,
        row_index: int,
        request_scope: Mapping[str, Any] | None = None,
        time_bounds: tuple[datetime, datetime, datetime | None] | None = None,
    ) -> dict[str, Any]:
        template = dict(profile.record_templates[record_type])
        offset = timedelta(minutes=60 - (row_index * 15))
        if time_bounds is None:
            observed = self.now - offset
        else:
            window_start, window_end, as_of = time_bounds
            # Generate observations on the fixture's native cadence, then
            # let the request-window filter decide whether they qualify.
            # Clamping up to window_start fabricates a record at the boundary.
            upper_bound = min(window_end, self.now)
            if as_of is not None:
                upper_bound = min(upper_bound, as_of)
            observed = upper_bound - offset
        for key, value in list(template.items()):
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                template[key] = round(value + (row_index * max(abs(value) * 0.002, 0.1)), 6)
        if "account_id" not in template:
            template["account_id"] = self.account_id
        if "entity_id" not in template:
            template["entity_id"] = self.entity_id
        if "portfolio_id" not in template:
            template["portfolio_id"] = self.portfolio_id
        if "currency" not in template:
            template["currency"] = "USD"
        template["observed_at"] = _utc_iso(observed)
        template["effective_at"] = _utc_iso(observed)
        native_id = f"{profile.system_key}:{record_type.lower()}:{self.run_id[:8]}:{row_index + 1}"
        return {
            "record_type": record_type,
            "source_record_id": native_id,
            "observed_at": _utc_iso(observed),
            "effective_at": _utc_iso(observed),
            "scope": self._scope_for_record(request_scope),
            "fields": template,
            "raw_payload": dict(template),
            "_row_index": row_index,
        }

    def _cursor(self, profile: LabProfile, request_fingerprint: str, offset: int) -> str:
        body = json.dumps({"s": profile.system_key, "v": profile.schema_version, "r": request_fingerprint, "o": offset, "run": self.run_id}, sort_keys=True, separators=(",", ":")).encode()
        sig = hmac.new(self._cursor_secret, body, hashlib.sha256).digest()
        return _b64(body) + "." + _b64(sig)

    def _decode_cursor(self, cursor: str, profile: LabProfile, request_fingerprint: str) -> int | None:
        try:
            encoded, encoded_sig = cursor.split(".", 1)
            body = _unb64(encoded)
            supplied_sig = _unb64(encoded_sig)
            expected_sig = hmac.new(self._cursor_secret, body, hashlib.sha256).digest()
            if not hmac.compare_digest(supplied_sig, expected_sig):
                return None
            document = json.loads(body)
            if document != {"o": document.get("o"), "r": request_fingerprint, "run": self.run_id, "s": profile.system_key, "v": profile.schema_version}:
                return None
            offset = document.get("o")
            if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
                return None
            return offset
        except Exception:
            return None

    def _acquisition_plan(self, profile: LabProfile, document: Mapping[str, Any]) -> tuple[str, list[dict[str, Any]], dict[str, list[str]]]:
        allowed_root = {
            "contract", "contract_version", "request_id", "correlation_id", "idempotency_key", "purpose",
            "workspace_ref", "institutional_profile_ref", "claim_ref", "requirement_profile_ref",
            "requirement_profile_version", "authorization_grant_ref", "route_ref", "source_node_ref", "psc_ref",
            "requirement", "scope", "time_scope", "allow_partial_results", "cursor",
        }
        if set(document) - allowed_root:
            raise LabRequestError(400, "REQUEST_FIELDS_NOT_ALLOWED", "Request contains fields outside the sample source contract.")
        if document.get("contract") != "TTL_UNIVERSAL_EVIDENCE_CONTRACT":
            raise LabRequestError(400, "REQUEST_CONTRACT_UNSUPPORTED", "Expected TTL_UNIVERSAL_EVIDENCE_CONTRACT.")
        if document.get("contract_version") != "UCS-V2-EVIDENCE-4":
            raise LabRequestError(400, "REQUEST_CONTRACT_VERSION_UNSUPPORTED", "Expected UCS-V2-EVIDENCE-4.")
        purpose = str(document.get("purpose") or "").strip().upper()
        if purpose not in {"CLAIM_EVIDENCE_ACQUISITION", "SOURCE_EVIDENCE_INGESTION"}:
            raise LabRequestError(400, "REQUEST_PURPOSE_UNSUPPORTED", "The requested acquisition purpose is not supported by this source contract.")
        if purpose == "SOURCE_EVIDENCE_INGESTION" and any(
            document.get(key) not in (None, "")
            for key in ("claim_ref", "requirement_profile_ref", "requirement_profile_version")
        ):
            raise LabRequestError(400, "SOURCE_INGESTION_MUST_BE_CLAIM_INDEPENDENT", "Source ingestion must not be bound to a claim or claim requirement profile.")
        request_id = document.get("request_id")
        idempotency_key = document.get("idempotency_key")
        if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 256:
            raise LabRequestError(400, "REQUEST_ID_REQUIRED", "A bounded request_id is required.")
        if not isinstance(idempotency_key, str) or not idempotency_key.strip() or len(idempotency_key) > 256:
            raise LabRequestError(400, "IDEMPOTENCY_KEY_REQUIRED", "A bounded idempotency key is required.")
        scope_document = document.get("scope")
        if not isinstance(scope_document, Mapping):
            raise LabRequestError(400, "SCOPE_OBJECT_REQUIRED", "scope must be an object.")
        scope_request = scope_document.get("request")
        if not isinstance(scope_request, Mapping):
            raise LabRequestError(400, "SCOPE_REQUEST_OBJECT_REQUIRED", "scope.request must be an object.")
        if not self._scope_request_allowed(scope_request):
            raise LabRequestError(403, "SAMPLE_SCOPE_REJECTED", "Requested source scope is outside the synthetic fixture's exact scope.")
        time_scope = document.get("time_scope") or {}
        if not isinstance(time_scope, Mapping):
            raise LabRequestError(400, "TIME_SCOPE_INVALID", "time_scope must be an object.")
        try:
            time_start = datetime.fromisoformat(str(time_scope.get("start", "")).replace("Z", "+00:00"))
            time_end = datetime.fromisoformat(str(time_scope.get("end", "")).replace("Z", "+00:00"))
            if time_start.tzinfo is None or time_end.tzinfo is None or time_start > time_end:
                raise ValueError("invalid bounds")
            time_as_of = None
            as_of_raw = time_scope.get("as_of")
            if as_of_raw is not None:
                as_of = datetime.fromisoformat(str(as_of_raw).replace("Z", "+00:00"))
                if as_of.tzinfo is None or as_of > time_end:
                    raise ValueError("invalid as_of")
                time_as_of = as_of.astimezone(timezone.utc)
            time_start = time_start.astimezone(timezone.utc)
            time_end = time_end.astimezone(timezone.utc)
        except Exception:
            raise LabRequestError(422, "TIME_SCOPE_INVALID", "time_scope must provide valid timezone-aware start/end bounds and an optional as_of no later than end.") from None
        requirement = document.get("requirement")
        if not isinstance(requirement, Mapping):
            raise LabRequestError(400, "REQUIREMENT_OBJECT_REQUIRED", "A requirement object is required.")
        raw_record_types = requirement.get("record_types") or []
        raw_fields = requirement.get("fields") or []
        raw_metric_keys = requirement.get("source_metric_keys") or []
        for name, values, maximum in (("record_types", raw_record_types, 32), ("fields", raw_fields, 300), ("source_metric_keys", raw_metric_keys, 100)):
            if not isinstance(values, list) or len(values) > maximum or any(not isinstance(x, str) or not x.strip() for x in values):
                raise LabRequestError(400, "REQUIREMENT_LIST_INVALID", f"{name} must be a bounded array of strings.")
        requested_types = tuple(dict.fromkeys(item.strip().upper() for item in raw_record_types))
        requested_fields = tuple(dict.fromkeys(item.strip() for item in raw_fields))
        requested_metrics = tuple(dict.fromkeys(item.strip().lower() for item in raw_metric_keys))
        if not requested_types:
            raise LabRequestError(422, "RAW_RECORD_TYPES_REQUIRED_FOR_SAMPLE_METRICS", "This lab requires authorized raw input records so source-metric lineage can be demonstrated.")
        unsupported_types = set(requested_types) - set(profile.record_types)
        if unsupported_types:
            raise LabRequestError(403, "SOURCE_RECORD_TYPE_NOT_DECLARED", "One or more requested record types are not declared by this source contract.")
        if set(requested_fields) - set(profile.fields):
            raise LabRequestError(403, "SOURCE_FIELD_NOT_DECLARED", "One or more requested fields are not declared by this source contract.")
        if set(requested_metrics) - set(profile.metric_keys):
            raise LabRequestError(403, "SOURCE_METRIC_KEY_NOT_DECLARED", "One or more requested metric keys are not declared by this source contract.")
        # Fail closed if the request projects a metric without authorizing its
        # source-record input type. Never fabricate lineage or join ambiguously.
        for key in requested_metrics:
            input_type = profile.metrics[key]["input_record_type"]
            if input_type not in requested_types:
                raise LabRequestError(422, "SOURCE_METRIC_INPUT_RECORD_NOT_REQUESTED", "A requested source metric requires its declared input record type in the same bounded request.")
        fields_set = set(requested_fields)
        for record_type in requested_types:
            required = set(_required_fields_for(record_type, profile.record_templates[record_type]))
            if not required.issubset(fields_set):
                raise LabRequestError(422, "SOURCE_REQUIRED_FIELD_PROJECTION_INCOMPLETE", "The authorized field projection omits fields required by a requested source record type.")
        # Bind the cursor to the semantic acquisition, not to ephemeral transport
        # identifiers. Per-page idempotency keys and correlation IDs can change
        # between pages. The route planner can also issue a new route_ref when a
        # partial acquisition is resumed by a later UI request. Binding the cursor
        # to that ephemeral route reference makes a valid persisted continuation
        # unusable even when the source, schema, grant, scope, time bounds,
        # record/field projection, and stable request_id are unchanged.
        # Keep authorization_grant_ref, source_node_ref, psc_ref, request_id and
        # all semantic scope/projection fields in the fingerprint.
        fingerprint_doc = {
            key: value for key, value in document.items()
            if key not in {"cursor", "correlation_id", "idempotency_key", "route_ref"}
        }
        fingerprint_doc["system_key"] = profile.system_key
        fingerprint = _compact_hash(fingerprint_doc)
        records: list[dict[str, Any]] = []
        for record_type in requested_types:
            for row_index in range(2):
                record = self._make_record(
                    profile, record_type, row_index, scope_request, (time_start, time_end, time_as_of)
                )
                observed_at = datetime.fromisoformat(record["observed_at"].replace("Z", "+00:00")).astimezone(timezone.utc)
                if not (time_start <= observed_at <= time_end) or (
                    time_as_of is not None and observed_at > time_as_of
                ):
                    continue
                # The acquisition contract explicitly restricts both fields and
                # raw_payload to the authorized field projection.
                projection = {key: value for key, value in record["fields"].items() if key in fields_set}
                record["fields"] = projection
                record["raw_payload"] = dict(projection)
                records.append(record)
        cursor = document.get("cursor")
        offset = 0 if cursor is None else self._decode_cursor(str(cursor), profile, fingerprint)
        if offset is None:
            raise LabRequestError(400, "SOURCE_CURSOR_INVALID", "Cursor is invalid for this source, request, or run.")
        if offset > len(records) or (offset < len(records) and offset % PAGE_SIZE != 0):
            raise LabRequestError(400, "SOURCE_CURSOR_OFFSET_INVALID", "Cursor offset is outside the bounded result set.")
        plan = {
            "request_id": request_id,
            "fingerprint": fingerprint,
            "record_types": list(requested_types),
            "fields": list(requested_fields),
            "metric_keys": list(requested_metrics),
            "time_scope": document.get("time_scope") or {},
        }
        return fingerprint, records, {"plan": [plan], "offset": [str(offset)]}

    def acquire_page(self, profile: LabProfile, document: Mapping[str, Any], idempotency_header: str) -> tuple[int, dict[str, Any]]:
        fingerprint, records, internals = self._acquisition_plan(profile, document)
        offset = int(internals["offset"][0])
        header_key = str(idempotency_header or document.get("idempotency_key") or "")
        # Scope source-side idempotency to a single cursor page. This allows a
        # connector to reuse one acquisition idempotency header across pages,
        # while conflicting payloads for the same source + key + cursor fail.
        cursor_token = document.get("cursor")
        cursor_fingerprint = hashlib.sha256(str(cursor_token or "<first-page>").encode("utf-8")).hexdigest()[:24]
        key = (profile.system_key, f"{header_key}:{cursor_fingerprint}")
        with self._lock:
            cached = self._page_cache.get(key)
            if cached:
                cached_fingerprint, cached_body = cached
                if cached_fingerprint != _compact_hash({"fingerprint": fingerprint, "cursor": document.get("cursor")}):
                    return 409, self._error("IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST", "The idempotency key is already bound to a different request page.", str(document.get("request_id")))
                return 200, json.loads(json.dumps(cached_body))
        if not records:
            if document.get("cursor") is not None:
                return 400, self._error("SOURCE_CURSOR_EXHAUSTED", "Cursor points beyond an empty bounded result set.", str(document.get("request_id")))
            plan = internals["plan"][0]
            response = {
                "contract": RESULT_CONTRACT,
                "version": RESULT_VERSION,
                "system_id": profile.system_key,
                "schema_version": profile.schema_version,
                "request_id": plan["request_id"],
                "records": [],
                "source_metrics": [],
                "coverage": {
                    "complete": True,
                    "pagination_complete": True,
                    "expected_record_count": 0,
                    "returned_record_count": 0,
                    "requested_period_start": plan["time_scope"].get("start"),
                    "requested_period_end": plan["time_scope"].get("end"),
                    "returned_period_start": None,
                    "returned_period_end": None,
                    "limitations": ["NO_SYNTHETIC_RECORDS_IN_REQUESTED_TIME_WINDOW"],
                    "reason_codes": ["NO_RECORDS_IN_TIME_WINDOW"],
                    "source_snapshot_id": self.source_snapshot_id,
                },
                "next_cursor": None,
            }
            with self._lock:
                self.requests.append({
                    "system_key": profile.system_key,
                    "request_id": plan["request_id"],
                    "idempotency_key_hash": hashlib.sha256(key[1].encode()).hexdigest(),
                    "cursor_present": False,
                    "record_types": list(plan["record_types"]),
                    "metric_keys": list(plan["metric_keys"]),
                    "page_offset": 0,
                })
                self._page_cache[key] = (_compact_hash({"fingerprint": fingerprint, "cursor": document.get("cursor")}), response)
            return 200, response
        if offset >= len(records):
            return 400, self._error("SOURCE_CURSOR_EXHAUSTED", "Cursor points beyond the end of the result set.", str(document.get("request_id")))
        record = records[offset]
        record_type = record["record_type"]
        # Only return metrics whose typed source-record input is on this page.
        requested_metric_keys = internals["plan"][0]["metric_keys"]
        page_metrics = []
        for metric_key in requested_metric_keys:
            definition = profile.metrics[metric_key]
            if definition["input_record_type"] != record_type:
                continue
            row_index = record["_row_index"]
            metric_value = definition["value"]
            if isinstance(metric_value, (int, float)) and not isinstance(metric_value, bool):
                metric_value = round(metric_value + (row_index * max(abs(metric_value) * 0.002, 0.1)), 6)
            metric = {
                "metric_key": metric_key,
                "source_metric_id": f"{profile.system_key}:{metric_key}:{self.run_id[:8]}:{row_index + 1}",
                "value": metric_value,
                "unit": definition["unit"],
                "period_start": record["observed_at"],
                "period_end": record["observed_at"],
                "granularity": "1d",
                "producer": profile.system_key,
                "producer_version": profile.schema_version,
                "methodology_name": "Source-system declared calculation",
                "methodology_version": "1.0-synthetic",
                "input_basis": "SOURCE_RECORDS",
                "source_input_refs": [{
                    "source_system_id": profile.system_key,
                    "record_type": record_type,
                    "schema_version": profile.schema_version,
                    "source_record_id": record["source_record_id"],
                    "scope": dict(record["scope"]),
                }],
                "reported_at": _utc_iso(self.now),
                "scope": dict(record["scope"]),
                "limitations": [FIXTURE_MARKER, "SOURCE_REPORTED_NOT_INDEPENDENTLY_VERIFIED"],
            }
            if definition.get("currency"):
                metric["currency"] = definition["currency"]
            page_metrics.append(metric)
        projected_record = {key: value for key, value in record.items() if not key.startswith("_")}
        page_end = offset + 1
        complete = page_end >= len(records)
        plan = internals["plan"][0]
        coverage = {
            "complete": complete,
            "pagination_complete": complete,
            "expected_record_count": len(records),
            "returned_record_count": 1,
            "requested_period_start": plan["time_scope"].get("start"),
            "requested_period_end": plan["time_scope"].get("end"),
            "returned_period_start": projected_record["observed_at"],
            "returned_period_end": projected_record["observed_at"],
            "limitations": [],
            "reason_codes": [],
            "source_snapshot_id": self.source_snapshot_id,
        }
        response = {
            "contract": RESULT_CONTRACT,
            "version": RESULT_VERSION,
            "system_id": profile.system_key,
            "schema_version": profile.schema_version,
            "request_id": plan["request_id"],
            "records": [projected_record],
            "source_metrics": page_metrics,
            "coverage": coverage,
            "next_cursor": None if complete else self._cursor(profile, fingerprint, page_end),
        }
        # Every page response is cached by the exact idempotency key. The cache
        # is in memory only and cannot survive process exit.
        with self._lock:
            self.requests.append({
                "system_key": profile.system_key,
                "request_id": plan["request_id"],
                "idempotency_key_hash": hashlib.sha256(key[1].encode()).hexdigest(),
                "cursor_present": document.get("cursor") is not None,
                "record_types": list(plan["record_types"]),
                "metric_keys": list(plan["metric_keys"]),
                "page_offset": offset,
            })
            self._page_cache[key] = (_compact_hash({"fingerprint": fingerprint, "cursor": document.get("cursor")}), response)
        return 200, response

    def _error(self, code: str, message: str, request_id: str | None = None) -> dict[str, Any]:
        result: dict[str, Any] = {"code": code, "message": message, "fixture_marker": FIXTURE_MARKER}
        if request_id:
            result["request_id"] = request_id
        return result


class LabRequestError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _json_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    return "string"


def _required_fields_for(record_type: str, values: Mapping[str, Any]) -> list[str]:
    # Each source's minimum raw projection is explicit and stable. Mapping must
    # request these fields or acquisition fails closed; this is not a claim-
    # sufficiency declaration.
    by_type = {
        "RISK_SNAPSHOT": ("portfolio_id", "observed_at", "gross_exposure"),
        "RISK_POSITION": ("instrument_id", "observed_at", "net_exposure"),
        "STRESS_TEST": ("stress_test_id", "scenario_name", "loss_estimate"),
        "TRADE": ("trade_id", "instrument_id", "realized_pnl"),
        "POSITION": ("instrument_id", "net_quantity", "market_value"),
        "LEGAL_ENTITY": ("legal_name", "registration_status", "jurisdiction"),
        "OWNERSHIP_RECORD": ("owner_entity_id", "ownership_percentage", "effective_from"),
        "ACCOUNT_IDENTITY": ("account_id", "account_type", "account_status"),
        "SYSTEM_ASSET": ("asset_id", "system_name", "asset_status"),
        "INCIDENT_RECORD": ("incident_id", "severity", "incident_status"),
        "RECOVERY_TEST": ("recovery_test_id", "result", "recovery_time_minutes"),
        "FINANCIAL_STATEMENT": ("statement_period_end", "total_assets", "net_assets"),
        "LEDGER_ENTRY": ("ledger_entry_id", "account_code", "debit_amount", "credit_amount"),
        "BANK_STATEMENT": ("bank_account_ref", "statement_end_date", "ending_balance"),
        "CUSTODY_HOLDING": ("security_ref", "quantity", "market_value"),
        "ORDER": ("order_id", "instrument_id", "side", "quantity"),
        "EXECUTION": ("execution_id", "order_id", "filled_quantity", "average_price"),
        "RISK_LIMIT": ("limit_id", "metric_key", "limit_value"),
        "RISK_LIMIT_BREACH": ("breach_id", "limit_id", "observed_value"),
        "RISK_OVERRIDE_EVENT": ("override_id", "limit_id", "reason_code"),
        "POLICY_RECORD": ("policy_id", "policy_version", "policy_status"),
        "APPROVAL_RECORD": ("approval_id", "approval_status", "approval_cycle_days"),
        "BOARD_RECORD": ("meeting_id", "resolution_count", "minutes_status"),
        "EXCEPTION_RECORD": ("exception_id", "severity", "exception_status"),
        "REMEDIATION_RECORD": ("remediation_id", "remediation_status", "owner_role"),
        "QUESTIONNAIRE_RESPONSE": ("questionnaire_id", "completion_ratio", "response_status"),
        "SUPPORTING_DOCUMENT": ("document_id", "document_type", "integrity_state"),
        "DILIGENCE_OPEN_ITEM": ("open_item_id", "priority", "item_status"),
        "DISCLOSURE_DOCUMENT": ("disclosure_id", "document_version", "approval_status"),
        "PUBLICATION_EVENT": ("publication_id", "channel", "publication_status"),
        "VERSION_RECORD": ("object_id", "object_version", "change_type"),
        "CONTENT_HASH": ("object_ref", "hash_algorithm", "content_hash"),
        "DIGITAL_SIGNATURE": ("signature_id", "signature_algorithm", "verification_status"),
        "CORRECTION_EVENT": ("correction_id", "object_ref", "reason_code"),
        "RECONCILIATION_ITEM": ("reconciliation_id", "source_total", "comparison_total", "break_amount"),
        "LICENSE_RECORD": ("license_id", "license_type", "license_status"),
        "FILING_RECEIPT": ("filing_id", "filing_type", "receipt_status"),
        "REGULATORY_NOTICE": ("notice_id", "severity", "notice_status"),
        "CONTROL_TEST": ("control_id", "control_name", "control_result"),
        "PUBLIC_CASE": ("case_id", "source_name", "case_type", "case_status"),
        "LITIGATION_DOCKET": ("docket_id", "court_name", "case_reference", "docket_status"),
        "REGULATORY_FINDING": ("finding_id", "authority_ref", "finding_outcome"),
        "DISPUTE_RESOLUTION": ("dispute_id", "resolution_type", "resolution_status"),
    }
    values_by_type = tuple(by_type.get(record_type, ()))
    return list(dict.fromkeys((*values_by_type, "observed_at")))


def _normalise_type_values(values: Any) -> list[str]:
    if not isinstance(values, list) or any(not isinstance(x, str) for x in values):
        return []
    return [x.strip().upper() for x in values if x.strip()]


def create_server(state: LabState, host: str = DEFAULT_HOST, port: int = 0) -> ThreadingHTTPServer:
    """Create a server bound strictly to loopback; port 0 is for local tests."""
    if host != DEFAULT_HOST:
        raise ValueError("Institutional Systems Lab may bind only to 127.0.0.1.")
    if isinstance(port, bool) or not isinstance(port, int) or (port != 0 and not 1024 <= port <= 65535):
        raise ValueError("Port must be 0 for local tests or a non-privileged port.")

    class Handler(BaseHTTPRequestHandler):
        server_version = "TTLIECInstitutionalSystemsLab/17B"
        sys_version = ""
        protocol_version = "HTTP/1.1"

        def log_message(self, format_string: str, *args: Any) -> None:
            # Log HTTP method/path/status only. Request bodies, account scopes,
            # credentials, and field values are never written to the terminal.
            try:
                message = format_string % args
            except Exception:
                message = "HTTP_REQUEST_LOG_FORMAT_ERROR"
            print(f"IEC_SOURCE_HTTP {self.client_address[0]} {message}", flush=True)

        def send_json(self, status: int, body: Mapping[str, Any]) -> None:
            payload = json.dumps(_json_safe(dict(body)), sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-IEC-Lab-Fixture", FIXTURE_MARKER)
            # Browser-accessible UI catalogue is metadata-only. Do not expose CORS to other paths.
            if urlsplit(self.path).path == "/fixture-info":
                self.send_header("Vary", "Origin")
                origin = self.headers.get("Origin", "")
                if origin in LOCAL_FRONTEND_ORIGINS:
                    self.send_header("Access-Control-Allow-Origin", origin)
            self.end_headers()
            self.wfile.write(payload)

        def send_error_doc(self, status: int, code: str, message: str, request_id: str | None = None) -> None:
            self.send_json(status, state._error(code, message, request_id))

        def do_OPTIONS(self) -> None:
            path = urlsplit(self.path).path
            origin = self.headers.get("Origin", "")
            requested_method = self.headers.get("Access-Control-Request-Method", "GET").upper()
            if path != "/fixture-info" or origin not in LOCAL_FRONTEND_ORIGINS or requested_method != "GET":
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return
            requested_headers = self.headers.get("Access-Control-Request-Headers", "")
            accepted = {item.strip().lower() for item in requested_headers.split(",") if item.strip()}
            if not accepted.issubset({"accept", "content-type"}):
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
            if accepted:
                self.send_header("Access-Control-Allow-Headers", ", ".join(sorted(accepted)))
            self.send_header("Access-Control-Max-Age", "60")
            self.send_header("Vary", "Origin, Access-Control-Request-Method, Access-Control-Request-Headers")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            try:
                path = urlsplit(self.path).path
                if path in {"/health", "/healthz"}:
                    from urllib.parse import parse_qs
                    query = parse_qs(urlsplit(self.path).query, keep_blank_values=False)
                    requested_system = query.get("system_key", [None])[0]
                    profile = state.profile_by_key(requested_system) if requested_system else None
                    if requested_system and profile is None:
                        self.send_error_doc(404, "SOURCE_SYSTEM_NOT_FOUND", "The requested synthetic source system is not registered.")
                    else:
                        self.send_json(200, state.health(profile.system_key if profile else None))
                    return
                if path == "/fixture-info":
                    self.send_json(200, state.fixture_info())
                    return
                if path == "/api/v1/systems":
                    self.send_json(200, {"contract": "TTL_INSTITUTIONAL_SOURCE_CATALOG", "version": "1.0", "fixture_marker": getattr(state, "catalog_fixture_marker", FIXTURE_MARKER), "systems": [state.profile_summary(p) for p in state.profiles.values()]})
                    return
                if path == "/.well-known/ttl-capabilities":
                    profile = state.profile_by_key("ttl-iec-wave16-sample-risk-api")
                    if profile is None:
                        self.send_error_doc(503, "LAB_DEFAULT_PROFILE_MISSING", "The lab risk profile is unavailable.")
                    else:
                        self.send_json(200, state.capabilities(profile))
                    return
                parts = [unquote(p) for p in path.split("/") if p]
                if len(parts) == 5 and parts[:3] == ["api", "v1", "systems"] and parts[4] == "capabilities":
                    profile = state.profile_by_key(parts[3])
                    if profile is None:
                        self.send_error_doc(404, "SOURCE_SYSTEM_NOT_FOUND", "The requested synthetic source system is not registered.")
                    else:
                        self.send_json(200, state.capabilities(profile))
                    return
                if len(parts) == 5 and parts[:2] == ["api", "v1"] and parts[2] == "systems" and parts[4] == "schema":
                    profile = state.profile_by_key(parts[3])
                    if profile is None:
                        self.send_error_doc(404, "SOURCE_SYSTEM_NOT_FOUND", "The requested synthetic source system is not registered.")
                    else:
                        self.send_json(200, state.schema(profile))
                    return
                if len(parts) == 4 and parts[0] == "systems" and parts[2:] == [".well-known", "ttl-capabilities"]:
                    profile = state.profile_by_key(parts[1])
                    if profile is None:
                        self.send_error_doc(404, "SOURCE_SYSTEM_NOT_FOUND", "The requested synthetic source system is not registered.")
                    else:
                        self.send_json(200, state.capabilities(profile))
                    return
                self.send_error_doc(404, "ENDPOINT_NOT_FOUND", "The requested sample API endpoint does not exist.")
            except Exception:
                self.send_error_doc(500, "LAB_INTERNAL_ERROR", "The synthetic source API could not complete the request.")

        def do_POST(self) -> None:
            try:
                path = urlsplit(self.path).path
                parts = [unquote(p) for p in path.split("/") if p]
                if len(parts) != 5 or parts[:3] != ["api", "v1", "systems"] or parts[4] != "acquisitions":
                    self.send_error_doc(404, "ENDPOINT_NOT_FOUND", "The requested sample API endpoint does not exist.")
                    return
                profile = state.profile_by_key(parts[3])
                if profile is None:
                    self.send_error_doc(404, "SOURCE_SYSTEM_NOT_FOUND", "The requested synthetic source system is not registered.")
                    return
                if self.client_address[0] != DEFAULT_HOST:
                    self.send_error_doc(403, "LOOPBACK_ONLY", "Only loopback clients are permitted.")
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = 0
                if length < 1:
                    self.send_error_doc(400, "REQUEST_BODY_REQUIRED", "A JSON request body is required.")
                    return
                if length > MAX_REQUEST_BYTES:
                    self.send_error_doc(413, "REQUEST_BODY_TOO_LARGE", "The request exceeds the sample API size limit.")
                    return
                try:
                    document = json.loads(self.rfile.read(length).decode("utf-8"))
                except Exception:
                    self.send_error_doc(400, "REQUEST_JSON_INVALID", "The request body is not valid UTF-8 JSON.")
                    return
                if not isinstance(document, dict):
                    self.send_error_doc(400, "REQUEST_OBJECT_REQUIRED", "The request body must be a JSON object.")
                    return
                status, result = state.acquire_page(profile, document, str(self.headers.get("Idempotency-Key", "")))
                self.send_json(status, result)
            except LabRequestError as exc:
                # Log only a bounded policy code and status; never log payloads,
                # scope identifiers, cursor values, or credentials.
                print(f"IEC_SOURCE_ERROR status={exc.status} code={exc.code}", flush=True)
                self.send_error_doc(exc.status, exc.code, exc.message)
            except Exception:
                print("IEC_SOURCE_ERROR status=500 code=LAB_INTERNAL_ERROR", flush=True)
                self.send_error_doc(500, "LAB_INTERNAL_ERROR", "The synthetic source API could not complete the request.")

        def reject_read_only_method(self) -> None:
            """Return a deterministic 405 without leaving a request body unread.

            HTTP/1.1 permits persistent connections. If a client sends a body
            with PUT/PATCH/DELETE and this handler responds without consuming
            that body, the server may parse the body bytes as a second request
            and reset the socket before the client can read the 405 response.
            Consume only a bounded body; close the connection for invalid or
            oversized lengths instead of attempting an unbounded read.
            """
            raw_length = self.headers.get("Content-Length", "0")
            try:
                length = int(raw_length)
            except (TypeError, ValueError):
                self.close_connection = True
                self.send_error_doc(400, "REQUEST_CONTENT_LENGTH_INVALID", "The request content length is invalid.")
                return
            if length < 0:
                self.close_connection = True
                self.send_error_doc(400, "REQUEST_CONTENT_LENGTH_INVALID", "The request content length is invalid.")
                return
            if length > MAX_REQUEST_BYTES:
                self.close_connection = True
                self.send_error_doc(413, "REQUEST_BODY_TOO_LARGE", "The request exceeds the sample API size limit.")
                return
            if length:
                self.rfile.read(length)
            self.send_error_doc(405, "METHOD_NOT_ALLOWED", "The synthetic institutional API is read-only.")

        def do_PUT(self) -> None:
            self.reject_read_only_method()

        def do_PATCH(self) -> None:
            self.reject_read_only_method()

        def do_DELETE(self) -> None:
            self.reject_read_only_method()

    return ThreadingHTTPServer((host, port), Handler)


def _required_request_example(state: LabState, profile: LabProfile, record_type: str, metric_key: str) -> dict[str, Any]:
    record = state._make_record(profile, record_type, 0)
    return {
        "contract": "TTL_UNIVERSAL_EVIDENCE_CONTRACT",
        "contract_version": "UCS-V2-EVIDENCE-4",
        "request_id": "iec-lab-contract-request-0001",
        "correlation_id": "iec-lab-contract-corr-0001",
        "idempotency_key": "iec-lab-contract-idempotency-0001",
        "purpose": "CLAIM_EVIDENCE_ACQUISITION",
        "workspace_ref": "test-workspace",
        "institutional_profile_ref": "test-profile",
        "claim_ref": "test-claim",
        "requirement_profile_ref": "test-requirement",
        "requirement_profile_version": "test-v1",
        "authorization_grant_ref": "test-grant",
        "route_ref": "test-route",
        "source_node_ref": "test-node",
        "psc_ref": "test-psc",
        "requirement": {
            "requirement_id": "test-req",
            "pillar_refs": [profile.claim_type or "RISK"],
            "claim_family": profile.claim_type or "PORTFOLIO_SOURCE",
            "evidence_family": next(iter(profile.family_groups)),
            "record_types": [record_type],
            "fields": list(_required_fields_for(record_type, record["fields"])),
            "source_metric_keys": [metric_key],
            "evidence_role": "SUPPORTING",
        },
        "scope": {
            "request": {"entity_ids": [state.entity_id], "account_ids": [state.account_id], "portfolio_ids": [state.portfolio_id], "vehicle_ids": [], "strategy_ids": [], "instrument_ids": [], "jurisdictions": [], "currencies": []},
            "requirement": {"entity_ids": [], "account_ids": [], "portfolio_ids": [], "vehicle_ids": [], "strategy_ids": [], "instrument_ids": [], "jurisdictions": [], "currencies": []},
        },
        "time_scope": {"start": _utc_iso(state.now - timedelta(days=2)), "end": _utc_iso(state.now), "as_of": _utc_iso(state.now)},
        "allow_partial_results": True,
        "cursor": None,
    }


def _validate_request_smoke(state: LabState) -> None:
    # Fail startup if any profile metric references a record type not declared
    # in its source contract, or if the audit-derived support matrix has drifted.
    for role, expected in EXPECTED_SUPPORT.items():
        profile = state.profiles[role]
        if set(profile.record_types) != set(expected["records"]):
            raise RuntimeError(f"Lab source declaration drift for {role}: record taxonomy does not match current static audit.")
        if set(profile.metric_keys) != set(expected["metrics"]):
            raise RuntimeError(f"Lab source declaration drift for {role}: metric taxonomy does not match current static audit.")
        if any(metric["input_record_type"] not in profile.record_types for metric in profile.metrics.values()):
            raise RuntimeError(f"Lab source declaration has invalid metric input lineage for {role}.")
    if "TRUST_INTELLIGENCE" in state.profiles:
        raise RuntimeError("Trust Intelligence must remain downstream, not a direct source profile.")
    portfolio = state.profiles["PORTFOLIO_SOURCE"]
    if portfolio.claim_type is not None or set(portfolio.eligible_claim_types) != {"TRADING", "RISK"}:
        raise RuntimeError("Portfolio must remain a source-system class eligible only for explicit Trading/Risk requirements.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Loopback-only synthetic institutional systems lab API")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", default=DEFAULT_PORT, type=int)
    args = parser.parse_args(argv)
    if os.environ.get(REQUIRED_CONFIRMATION_ENV) != REQUIRED_CONFIRMATION:
        print("LAB_API_START_BLOCKED: explicit local fixture confirmation is missing.")
        return 2
    if args.host != DEFAULT_HOST or args.port != DEFAULT_PORT:
        print("LAB_API_START_BLOCKED: only 127.0.0.1:8877 is approved for this fixture.")
        return 2
    state = LabState()
    _validate_request_smoke(state)
    server = create_server(state, host=args.host, port=args.port)
    print("IEC_INSTITUTIONAL_SYSTEMS_LAB_API: STARTED")
    print(f"BASE_URL: {BASE_URL}")
    print(f"FIXTURE_MARKER: {FIXTURE_MARKER}")
    print(f"SYSTEM_PROFILE_COUNT: {len(state.profiles)}")
    print("CANONICAL_CLAIM_CATEGORIES: 11")
    print("PORTFOLIO_SOURCE_CLASS: PRESENT (eligible claim types: TRADING, RISK)")
    print("PERSISTENCE: NONE")
    print("PRODUCTION_MAPPING_BINDINGS: UNCHANGED")
    print("Press Ctrl+C to stop the local API.")
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("IEC_INSTITUTIONAL_SYSTEMS_LAB_API: STOPPING")
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
