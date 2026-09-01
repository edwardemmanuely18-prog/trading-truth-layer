"""Renderer-output ownership registry for the DAS/TVS/TI/IIS boundary.

This module is intentionally metadata-only. It does not calculate values and is not
used by the UI. It records ownership boundaries while atomic claim-output profiles
are finalized. It provides one canonical place to document which system owns
each non-TPS renderer output while the full claim-output matrix is finalized.
"""

DAS_OWNED_OUTPUTS = {
    "subjects",
    "accounts",
    "ownership",
    "authority",
    "gateway_status",
    "session_count",
    "authentication_state",
    "sync_state",
    "revenue",
    "gross_profit",
    "net_income",
    "cash_balance",
    "assets",
    "liabilities",
    "cash_flow",
    "exposure",
    "leverage",
    "margin",
    "buying_power",
    "concentration",
    "policy_count",
    "approval_count",
    "workflow_count",
    "control_count",
    "disclosure_completeness",
    "traceability",
    "audit_coverage",
    "evidence_availability",
    "provenance_coverage",
    "hash_coverage",
    "integrity_alerts",
    "consistency",
    "kyc",
    "aml",
    "licensing",
    "jurisdiction",
    "review_count",
    "reference_count",
    "counterparty_score",
    "external_validation",
}

TVS_OWNED_ASSESSMENTS = {
    "identity_score",
    "environment_score",
    "governance_score",
    "transparency_score",
    "integrity_score",
    "compliance_score",
    "reputation_score",
    "risk_score",
    "verification_coverage",
}

TRUST_INTELLIGENCE_OWNED = {
    "trust_score",
    "capital_allocation_readiness",
    "trust_stability",
    "trust_trend",
    "confidence_rating",
    "institutional_confidence_index",
}

INVESTIGATION_OWNED = {
    "readiness",
    "missing_claims",
    "exceptions",
    "confidence",
}
