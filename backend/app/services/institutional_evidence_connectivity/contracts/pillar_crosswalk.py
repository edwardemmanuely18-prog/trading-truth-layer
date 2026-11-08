"""Indicative pillar/evidence crosswalk for mapping only, not a mandatory requirements profile.

Claim Operations/UCS owns the actual requirements for a claim family and intended reliance.
The examples below assist source discovery and do not establish automatic sufficiency.
"""
from __future__ import annotations

from dataclasses import dataclass
from .common import Pillar


@dataclass(frozen=True, slots=True)
class PillarEvidenceFamily:
    pillar: Pillar
    evidence_families: tuple[str, ...]
    example_record_types: tuple[str, ...]
    example_source_metrics: tuple[str, ...]
    source_acquisition_enabled: bool = True
    ownership_note: str = ""


PILLAR_EVIDENCE_CROSSWALK: dict[Pillar, PillarEvidenceFamily] = {
    Pillar.IDENTITY: PillarEvidenceFamily(Pillar.IDENTITY, ("LEGAL_IDENTITY", "OWNERSHIP", "ENTITY_REGISTER"), ("LEGAL_ENTITY", "OWNERSHIP_RECORD", "ACCOUNT_IDENTITY"), ("ACCOUNT_COUNT", "OWNERSHIP_PERCENTAGE"), ownership_note="Source-reported identity/ownership remains distinct from TTL verification."),
    Pillar.INFRASTRUCTURE: PillarEvidenceFamily(Pillar.INFRASTRUCTURE, ("SYSTEM_INVENTORY", "SECURITY_CONTROL", "INCIDENT", "RECOVERY"), ("SYSTEM_ASSET", "INCIDENT_RECORD", "RECOVERY_TEST"), ("UPTIME_RATIO", "INCIDENT_COUNT", "RECOVERY_TIME"), ownership_note="Operational and technical source data; metrics retain method and observation window."),
    Pillar.FINANCIAL: PillarEvidenceFamily(Pillar.FINANCIAL, ("FINANCIAL_STATEMENT", "LEDGER", "BANK", "CUSTODY", "CASH_FLOW", "NAV_SUPPORT"), ("FINANCIAL_STATEMENT", "LEDGER_ENTRY", "BANK_STATEMENT", "CUSTODY_HOLDING"), ("NAV", "CASH_BALANCE", "LEVERAGE_RATIO"), ownership_note="CNS owns currency normalization; source-reported amounts retain original currency and basis."),
    Pillar.TRADING: PillarEvidenceFamily(Pillar.TRADING, ("TRADING_ACTIVITY", "ORDER", "EXECUTION", "POSITION", "ACCOUNT_STATEMENT", "TRADING_CASH_FLOW"), ("ORDER", "EXECUTION", "POSITION", "DEAL", "TRADE"), ("SOURCE_REPORTED_RETURN", "SOURCE_REPORTED_DRAWDOWN", "SOURCE_REPORTED_WIN_RATE"), ownership_note="TPS owns TTL-derived performance metrics; source-reported figures remain separately attributed."),
    Pillar.RISK: PillarEvidenceFamily(Pillar.RISK, ("RISK_POSITION", "EXPOSURE", "LIMIT", "BREACH", "OVERRIDE", "STRESS_TEST"), ("RISK_POSITION", "RISK_LIMIT", "BREACH_EVENT", "OVERRIDE_EVENT"), ("SOURCE_VAR", "SOURCE_STRESS_LOSS", "GROSS_EXPOSURE", "NET_EXPOSURE"), ownership_note="Source metrics are not TTL risk calculations; DAS owns designated domain analytics."),
    Pillar.GOVERNANCE: PillarEvidenceFamily(Pillar.GOVERNANCE, ("POLICY", "APPROVAL", "BOARD_RECORD", "EXCEPTION", "REMEDIATION"), ("POLICY_VERSION", "APPROVAL_EVENT", "BOARD_MINUTE", "EXCEPTION_EVENT"), ("APPROVAL_CYCLE_TIME", "OPEN_EXCEPTION_COUNT"), ownership_note="Policy existence does not prove effective operation or compliance."),
    Pillar.DUE_DILIGENCE: PillarEvidenceFamily(Pillar.DUE_DILIGENCE, ("DUE_DILIGENCE_SUPPORT", "QUESTIONNAIRE", "DECLARATION", "OPEN_ITEM"), ("QUESTIONNAIRE_RESPONSE", "SUPPORTING_DOCUMENT", "DILIGENCE_OPEN_ITEM"), ("REVIEW_COMPLETION_RATIO", "OPEN_ITEM_COUNT"), ownership_note="Reuses registered evidence; UCS/readiness owns claim-specific requirement state."),
    Pillar.TRANSPARENCY: PillarEvidenceFamily(Pillar.TRANSPARENCY, ("DISCLOSURE", "PUBLICATION", "VERSION_HISTORY", "REQUIRED_FIELD_COVERAGE"), ("DISCLOSURE_DOCUMENT", "PUBLICATION_EVENT", "VERSION_RECORD"), ("DISCLOSURE_COMPLETENESS_RATIO", "PUBLICATION_LATENCY"), ownership_note="A completeness measure is not by itself verification of the disclosed content."),
    Pillar.INTEGRITY: PillarEvidenceFamily(Pillar.INTEGRITY, ("INTEGRITY_PROOF", "SIGNATURE", "HASH", "CORRECTION", "RECONCILIATION"), ("CONTENT_HASH", "DIGITAL_SIGNATURE", "CORRECTION_EVENT", "RECONCILIATION_ITEM"), ("VALIDATION_FAILURE_COUNT", "RECONCILIATION_BREAK_COUNT"), ownership_note="Hash/signature supports integrity properties, not the truth of a claim."),
    Pillar.COMPLIANCE: PillarEvidenceFamily(Pillar.COMPLIANCE, ("LICENSE", "REGULATORY_FILING", "NOTICE", "KYC_AML", "CONTROL", "REMEDIATION"), ("LICENSE_RECORD", "FILING_RECEIPT", "REGULATORY_NOTICE", "CONTROL_TEST"), ("FILING_COMPLETION_RATIO", "SCREENING_COUNT", "TRAINING_COMPLETION_RATIO"), ownership_note="Allegations, source screenings, findings and resolved actions remain separate evidence classes."),
    Pillar.REPUTATION: PillarEvidenceFamily(Pillar.REPUTATION, ("PUBLIC_RECORD", "LITIGATION", "REGULATORY_CASE", "DISPUTE", "RESOLUTION"), ("PUBLIC_CASE", "LITIGATION_DOCKET", "REGULATORY_FINDING", "DISPUTE_RESOLUTION"), ("OPEN_CASE_COUNT", "RESOLVED_CASE_COUNT"), ownership_note="Allegation, finding, appeal, outcome and subject identity require separate provenance."),
    Pillar.TRUST_INTELLIGENCE: PillarEvidenceFamily(Pillar.TRUST_INTELLIGENCE, ("CANONICAL_PILLAR_STATE", "VERIFICATION_STATE", "COVERAGE_STATE", "DEPENDENCY_STATE", "TEMPORAL_CHANGE"), (), (), source_acquisition_enabled=False, ownership_note="Consumes lower-pillar canonical state; IEC must not acquire duplicate raw evidence or build a second verifier."),
}


def pillar_crosswalk_for(pillar: Pillar) -> PillarEvidenceFamily:
    return PILLAR_EVIDENCE_CROSSWALK[pillar]
