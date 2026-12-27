
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Mapping

from app.services.evidence_contract_v2.registry import claim_analytical_contract
from app.services.source_environment import normalize_source_environment_scope

from .evidence_taxonomy import (
    EVIDENCE_TYPE_SEMANTIC_MAP,
    INSTITUTIONAL_RECORD_TYPE_SEMANTIC_MAP,
    primary_semantic_evidence_type,
    semantic_types_for_evidence_type,
)

from .requirement_policy import resolve_authority_requirement

from .models import (
    AuthorityApplicability,
    AuthorityBasis,
    AuthorityModel,
    AuthorityRequirement,
    AuthorityStatus,
    AuthorityType,
    CanonicalClaim,
    CanonicalStateSource,
    ClaimComposition,
    ClaimStateAssemblyRequest,
    ClaimOutputProfile,
    ClaimStateSnapshot,
    ClaimStateStatus,
    EvidenceStateSummary,
    PerformanceStateSummary,
    VerificationStateSummary,
    ObservedEvidenceScope,
    ClaimFindingsState,
    AnalyticsState,
    GovernanceState,
    RelationshipState,
    PublicTrustState,
    GovernanceHistoryState,
    CompositionChapter,
    CompositionField,
    CompositionValueSource,
    ClaimScope,
    ConsumerProfile,
    ScopeBoundary,
    ScopeBoundaryType,
    ScopeInclusionMode,
    ScopeResolutionStatus,
    ClaimType,
    ClaimTypeProfile,
    CANONICAL_EVIDENCE_CONTRACT_VERSION,
    DERIVED_EVIDENCE_TYPES,
    ENGINE_EVIDENCE_TYPES,
    EVIDENCE_CAPABILITIES,
    EvidenceOrigin,
    EvidenceRequirementProfile,
    normalize_lifecycle_requirement_profile,
    EvidenceState,
    FreshnessRevalidationPolicy,
    MaterialityContext,
    MaterialityLevel,
    PILLAR_DEFINITIONS,
    ReliabilityPolicy,
    SufficiencyOutcome,
    SufficiencyRule,
    TrustLayer,
    VerificationDepth,
    VerificationMethod,
)



_UNIVERSAL_CHAPTERS = (
    CompositionChapter.CLAIM_IDENTITY,
    CompositionChapter.INSTITUTIONAL_PURPOSE,
    CompositionChapter.EVIDENCE_PROVENANCE,
    CompositionChapter.EVIDENCE_SCOPE,
    CompositionChapter.VERIFICATION,
    CompositionChapter.CLAIM_FINDINGS,
    CompositionChapter.TRUST_INTELLIGENCE,
    CompositionChapter.ANALYTICS,
    CompositionChapter.GOVERNANCE,
    CompositionChapter.RELATIONSHIPS,
    CompositionChapter.PUBLIC_TRUST,
    CompositionChapter.GOVERNANCE_HISTORY,
)


def _f(
    key: str,
    label: str,
    source: CompositionValueSource,
    *,
    required: bool = False,
    repeatable: bool = False,
    presentation: str = "VALUE",
    notes: str | None = None,
) -> CompositionField:
    return CompositionField(
        key=key,
        label=label,
        source=source,
        required=required,
        repeatable=repeatable,
        presentation=presentation,
        notes=notes,
    )


_UNIVERSAL_COMPOSITION_FIELDS = {
    CompositionChapter.CLAIM_IDENTITY: (
        _f("claim_name", "Claim Name", CompositionValueSource.UCS, required=True),
        _f("claim_type", "Claim Type", CompositionValueSource.UCS, required=True),
        _f("claim_domain", "Claim Domain", CompositionValueSource.UCS, required=True),
        _f("claim_classification", "Claim Classification", CompositionValueSource.UCS),
        _f("claim_id", "Claim ID", CompositionValueSource.UCS, required=True),
        _f("version", "Version", CompositionValueSource.UCS, required=True),
        _f("workspace", "Workspace", CompositionValueSource.UCS, required=True),
        _f("owner", "Owner", CompositionValueSource.UCS),
        _f("issuer", "Issuer", CompositionValueSource.UCS),
        _f("creation", "Creation", CompositionValueSource.GOVERNANCE),
        _f("lifecycle", "Lifecycle", CompositionValueSource.GOVERNANCE, required=True),
        _f("visibility", "Visibility", CompositionValueSource.GOVERNANCE, required=True),
    ),
    CompositionChapter.INSTITUTIONAL_PURPOSE: (
        _f("institutional_question", "Institutional Question", CompositionValueSource.UCS, required=True, presentation="NARRATIVE"),
        _f("purpose", "Purpose", CompositionValueSource.UCS, required=True, presentation="NARRATIVE"),
        _f("business_context", "Business Context", CompositionValueSource.UCS, presentation="NARRATIVE"),
        _f("decision_supported", "Decision Supported", CompositionValueSource.UCS, presentation="NARRATIVE"),
        _f("trust_pillar", "Trust Pillar", CompositionValueSource.UCS, required=True),
        _f("consumers", "Consumers", CompositionValueSource.UCS, repeatable=True),
    ),
    CompositionChapter.EVIDENCE_PROVENANCE: (
        _f("evidence_sources", "Evidence Sources", CompositionValueSource.EVIDENCE_REGISTRY, repeatable=True, presentation="TABLE"),
        _f("synchronization_jobs", "Synchronization Jobs", CompositionValueSource.EVIDENCE_REGISTRY, repeatable=True, presentation="TABLE"),
        _f("provider_accounts", "Provider Accounts", CompositionValueSource.EVIDENCE_REGISTRY, repeatable=True, presentation="TABLE"),
        _f("synchronization_time", "Synchronization Time", CompositionValueSource.EVIDENCE_REGISTRY),
        _f("coverage", "Coverage", CompositionValueSource.EVIDENCE_REGISTRY),
        _f("evidence_quality", "Evidence Quality", CompositionValueSource.EVIDENCE_REGISTRY),
        _f("missing_evidence", "Missing Evidence", CompositionValueSource.EVIDENCE_REGISTRY, repeatable=True),
        _f("evidence_confidence", "Evidence Confidence", CompositionValueSource.EVIDENCE_REGISTRY),
    ),
    CompositionChapter.EVIDENCE_SCOPE: (
        _f("included_evidence", "Included Evidence", CompositionValueSource.EVIDENCE_REGISTRY, repeatable=True),
        _f("excluded_evidence", "Excluded Evidence", CompositionValueSource.EVIDENCE_REGISTRY, repeatable=True),
        _f("exclusion_reason", "Reason", CompositionValueSource.EVIDENCE_REGISTRY, repeatable=True),
        _f("coverage_percent", "Coverage %", CompositionValueSource.EVIDENCE_REGISTRY),
        _f("coverage_quality", "Coverage Quality", CompositionValueSource.EVIDENCE_REGISTRY),
        _f("time_window", "Time Window", CompositionValueSource.UCS),
        _f("symbols", "Symbols", CompositionValueSource.UCS, repeatable=True),
        _f("accounts", "Accounts", CompositionValueSource.UCS, repeatable=True),
        _f("members", "Members", CompositionValueSource.UCS, repeatable=True),
        _f("strategies", "Strategies", CompositionValueSource.UCS, repeatable=True),
        _f("jurisdictions", "Jurisdictions", CompositionValueSource.UCS, repeatable=True),
        _f("currencies", "Currencies", CompositionValueSource.UCS, repeatable=True),
    ),
    CompositionChapter.VERIFICATION: (
        _f("verification_engines", "Verification Engines", CompositionValueSource.TVS, repeatable=True),
        _f("verification_rules", "Verification Rules", CompositionValueSource.TVS, repeatable=True),
        _f("verification_checks", "Verification Checks", CompositionValueSource.TVS, repeatable=True),
        _f("verification_confidence", "Verification Confidence", CompositionValueSource.TVS),
        _f("verification_exceptions", "Verification Exceptions", CompositionValueSource.TVS, repeatable=True),
        _f("verification_findings", "Verification Findings", CompositionValueSource.TVS, repeatable=True),
        _f("verification_verdict", "Verification Verdict", CompositionValueSource.TVS),
    ),
    CompositionChapter.CLAIM_FINDINGS: (
        _f("institutional_verdict", "Institutional Verdict", CompositionValueSource.UCS, required=True, presentation="NARRATIVE"),
        _f("key_findings", "Key Findings", CompositionValueSource.UCS, repeatable=True, presentation="LIST"),
        _f("strengths", "Strengths", CompositionValueSource.UCS, repeatable=True, presentation="LIST"),
        _f("weaknesses", "Weaknesses", CompositionValueSource.UCS, repeatable=True, presentation="LIST"),
        _f("observed_risks", "Observed Risks", CompositionValueSource.UCS, repeatable=True, presentation="LIST"),
        _f("observed_controls", "Observed Controls", CompositionValueSource.UCS, repeatable=True, presentation="LIST"),
        _f("confidence", "Confidence", CompositionValueSource.TVS),
        _f("recommendations", "Recommendations", CompositionValueSource.UCS, repeatable=True, presentation="LIST"),
    ),
    CompositionChapter.TRUST_INTELLIGENCE: (
        _f("trust_contributions", "Trust Contributions", CompositionValueSource.TRUST_INTELLIGENCE, repeatable=True, presentation="TABLE"),
        _f("integrity", "Integrity", CompositionValueSource.TRUST_INTELLIGENCE),
        _f("transparency", "Transparency", CompositionValueSource.TRUST_INTELLIGENCE),
        _f("governance", "Governance", CompositionValueSource.TRUST_INTELLIGENCE),
        _f("operational_reliability", "Operational Reliability", CompositionValueSource.TRUST_INTELLIGENCE),
        _f("financial_reliability", "Financial Reliability", CompositionValueSource.TRUST_INTELLIGENCE),
        _f("risk_discipline", "Risk Discipline", CompositionValueSource.TRUST_INTELLIGENCE),
        _f("evidence_quality", "Evidence Quality", CompositionValueSource.TRUST_INTELLIGENCE),
        _f("behavior", "Behaviour", CompositionValueSource.TRUST_INTELLIGENCE),
        _f("trust_weight", "Contribution Weight", CompositionValueSource.TRUST_INTELLIGENCE),
        _f("trust_score", "Contribution Score", CompositionValueSource.TRUST_INTELLIGENCE),
        _f("trust_confidence", "Contribution Confidence", CompositionValueSource.TRUST_INTELLIGENCE),
    ),
    CompositionChapter.ANALYTICS: (
        _f("equity_curve", "Equity Curve", CompositionValueSource.TPS, presentation="CHART"),
        _f("metrics", "Metrics", CompositionValueSource.TPS, repeatable=True, presentation="TABLE"),
        _f("timeline", "Timeline", CompositionValueSource.TPS, presentation="TABLE"),
        _f("trade_distribution", "Trade Distribution", CompositionValueSource.TPS, presentation="CHART"),
        _f("performance", "Performance", CompositionValueSource.TPS, presentation="TABLE"),
        _f("exposure", "Exposure", CompositionValueSource.TPS, presentation="TABLE"),
        _f("pnl", "PnL", CompositionValueSource.TPS, presentation="TABLE"),
    ),
    CompositionChapter.GOVERNANCE: (
        _f("lifecycle", "Lifecycle", CompositionValueSource.GOVERNANCE),
        _f("version", "Version", CompositionValueSource.GOVERNANCE),
        _f("claim_graph", "Claim Graph", CompositionValueSource.GOVERNANCE, repeatable=True),
        _f("lineage", "Lineage", CompositionValueSource.GOVERNANCE, repeatable=True),
        _f("audit", "Audit", CompositionValueSource.GOVERNANCE, repeatable=True),
        _f("network", "Network", CompositionValueSource.GOVERNANCE, repeatable=True),
        _f("exposure", "Exposure", CompositionValueSource.GOVERNANCE),
        _f("publication", "Publication", CompositionValueSource.GOVERNANCE),
    ),
    CompositionChapter.RELATIONSHIPS: (
        _f("supports", "Supports", CompositionValueSource.GOVERNANCE, repeatable=True),
        _f("consumed_by", "Consumed By", CompositionValueSource.GOVERNANCE, repeatable=True),
        _f("depends_on", "Depends On", CompositionValueSource.GOVERNANCE, repeatable=True),
        _f("related_claims", "Related Claims", CompositionValueSource.GOVERNANCE, repeatable=True),
        _f("verification_certificate", "Verification Certificate", CompositionValueSource.TVS),
        _f("capital_assessment", "Capital Assessment", CompositionValueSource.TRUST_INTELLIGENCE),
    ),
    CompositionChapter.PUBLIC_TRUST: (
        _f("public_url", "Public URL", CompositionValueSource.PUBLIC_TRUST),
        _f("verification_url", "Verification URL", CompositionValueSource.PUBLIC_TRUST),
        _f("qr", "QR", CompositionValueSource.PUBLIC_TRUST),
        _f("disclosure", "Disclosure", CompositionValueSource.PUBLIC_TRUST),
        _f("redactions", "Redactions", CompositionValueSource.PUBLIC_TRUST, repeatable=True),
        _f("public_summary", "Public Summary", CompositionValueSource.PUBLIC_TRUST, presentation="NARRATIVE"),
        _f("institutional_summary", "Institutional Summary", CompositionValueSource.PUBLIC_TRUST, presentation="NARRATIVE"),
    ),
    CompositionChapter.GOVERNANCE_HISTORY: (
        _f("audit_timeline", "Audit Timeline", CompositionValueSource.GOVERNANCE, repeatable=True),
        _f("disputes", "Disputes", CompositionValueSource.GOVERNANCE, repeatable=True),
        _f("reviews", "Reviews", CompositionValueSource.GOVERNANCE, repeatable=True),
        _f("challenges", "Challenges", CompositionValueSource.GOVERNANCE, repeatable=True),
        _f("approvals", "Approvals", CompositionValueSource.GOVERNANCE, repeatable=True),
    ),
}


_CLAIM_OUTPUT_PROFILES = {
    ClaimType.IDENTITY: (
        "Identity",
        "Establish the identity of the trading participant.",
        "Who are you and can your environment be trusted?",
        ("Identity Verified", "Organization Verified", "Broker Account Verified", "Ownership Verified", "Provider Identity Verified"),
        ("Desktop Trading Engine", "Gateway Engine", "Financial Engine"),
        ("Claims", "Trust Intelligence", "Investigation Center", "Public Trust"),
    ),
    ClaimType.INFRASTRUCTURE: (
        "Infrastructure",
        "Establish trust in the operating environment.",
        "Who are you and can your environment be trusted?",
        ("Desktop Environment Verified", "Gateway Connectivity Verified", "Trading Environment Verified", "Platform Integrity Verified", "Authentication Verified", "Provider Synchronization Verified"),
        ("Desktop Trading Engine", "Gateway Engine"),
        ("Claims", "Trust Intelligence", "Investigation Center", "Public Trust"),
    ),
    ClaimType.FINANCIAL: (
        "Financial",
        "Establish financial legitimacy.",
        "Who are you and can your environment be trusted?",
        ("Capital Verified", "Funding Verified", "Settlement Verified", "Custody Verified", "Cash Flow Verified", "Collateral Verified", "Payment Verification"),
        ("Financial Engine",),
        ("Claims", "Trust Intelligence", "Investigation Center", "Public Trust"),
    ),
    ClaimType.TRADING: (
        "Trading",
        "Measure trading operations.",
        "How do you actually operate?",
        ("Trading Performance", "Execution Quality", "Position Management", "Portfolio Performance", "Trade History", "Strategy Statistics"),
        ("Desktop Trading Engine", "Gateway Engine"),
        ("Claims", "Trust Intelligence", "Investigation Center", "Reports", "Public Trust"),
    ),
    ClaimType.RISK: (
        "Risk",
        "Measure institutional risk discipline.",
        "How do you actually operate?",
        ("Risk Management", "Drawdown Control", "Exposure Control", "Position Sizing", "Margin Discipline", "Leverage Management", "Concentration Risk"),
        ("Desktop Trading Engine", "Gateway Engine", "Financial Engine"),
        ("Claims", "Trust Intelligence", "Investigation Center", "Reports", "Public Trust"),
    ),
    ClaimType.GOVERNANCE: (
        "Governance",
        "Measure operational governance.",
        "How do you actually operate?",
        ("Governance Framework", "Policy Compliance", "Operational Governance", "Decision Governance", "Workflow Governance", "Control Framework"),
        ("Cross-domain evidence",),
        ("Claims", "Trust Intelligence", "Investigation Center", "Public Trust"),
    ),
    ClaimType.DUE_DILIGENCE: (
        "Due Diligence",
        "Establish institutional review readiness.",
        "Can independent institutions verify everything?",
        ("Due Diligence Ready", "Allocator Ready", "Institutional Review Ready", "Investment Committee Ready", "Operational Review Ready"),
        ("Almost every lower claim",),
        ("Allocators", "Auditors", "Investment Committees", "Trust Intelligence", "Investigation Center", "Public Trust"),
    ),
    ClaimType.TRANSPARENCY: (
        "Transparency",
        "Establish evidence visibility.",
        "Can independent institutions verify everything?",
        ("Evidence Transparency", "Disclosure Completeness", "Traceability", "Audit Trail", "Evidence Availability"),
        ("Canonical Evidence",),
        ("Claims", "Trust Intelligence", "Investigation Center", "Public Trust"),
    ),
    ClaimType.INTEGRITY: (
        "Integrity",
        "Establish evidence authenticity.",
        "Can independent institutions verify everything?",
        ("Evidence Integrity", "Provenance Verified", "Manipulation Detection", "Data Consistency", "Evidence Authenticity"),
        ("Verification Engine", "Evidence Graph"),
        ("Claims", "Trust Intelligence", "Investigation Center", "Public Trust"),
    ),
    ClaimType.COMPLIANCE: (
        "Compliance",
        "Establish regulatory trust.",
        "Should institutions trust you?",
        ("AML", "KYC", "Regulatory Compliance", "Licensing", "Jurisdiction Verification"),
        ("Canonical evidence and authority records",),
        ("Trust Intelligence", "Investigation Center", "Public Trust"),
    ),
    ClaimType.REPUTATION: (
        "Reputation",
        "Establish market confidence.",
        "Should institutions trust you?",
        ("Independent Reviews", "Institutional References", "Counterparty Reputation", "Professional Reputation", "External Validation"),
        ("Review / reference evidence",),
        ("Trust Intelligence", "Investigation Center", "Public Trust"),
    ),
    ClaimType.TRUST_INTELLIGENCE: (
        "Trust Intelligence",
        "Synthesize institutional trust across the lower pillars.",
        "Should institutions trust you?",
        (
            "Institutional Trust Score",
            "Capital Allocation Readiness",
            "Trust Stability",
            "Trust Trend",
            "Confidence Rating",
            "Institutional Confidence Index",
        ),
        (
            "Allocators",
            "Auditors",
            "Brokers",
            "Prime Brokers",
            "Family Offices",
            "Investment Committees",
        ),
        (
            "Identity; Infrastructure; Financial; Trading; Risk; Governance; "
            "Due Diligence; Transparency; Integrity; Compliance; Reputation",
        ),
    ),
}


# ---------------------------------------------------------------------------
# Canonical Plane A authority contract
# ---------------------------------------------------------------------------
#
# This is a definition-time policy, not an assertion that the corresponding
# authority has already been observed. Actual authority bases must still be
# supplied explicitly by an authoritative source and are therefore left empty
# in the default contract. The default vector exists so every UCS V2 claim
# carries an explicit authority contract in Plane A even before evidence is
# materialized.
#
# The vocabulary below uses the canonical AuthorityType enum from models.py.
# Classes are semantic authority obligations and are deliberately distinct
# from observed authority bases.
# ---------------------------------------------------------------------------

_DEFAULT_AUTHORITY_POLICY: dict[ClaimType, dict[str, Any]] = {
    ClaimType.IDENTITY: {
        "required_authority_classes": (
            "IDENTITY",
            "OWNERSHIP",
            "ACCOUNT_CONTROL",
        ),
        "preferred_authority_classes": (
            "BROKER_ACCOUNT",
        ),
        "required_authority_types": (
            AuthorityType.PERSON,
            AuthorityType.ORGANIZATION,
        ),
        "preferred_authority_types": (
            AuthorityType.BROKER,
        ),
        "independent_authority_required": False,
        "authority_notes": (
            "Identity authority concepts are relevant when this claim asserts "
            "ownership, account control, or delegated representation. Entity identity "
            "alone does not make a separate authority basis mandatory. Broker/account "
            "authority is preferred context where applicable; no observed authority "
            "basis is asserted by the default contract."
        ),
    },
    ClaimType.INFRASTRUCTURE: {
        # Infrastructure is an operational/evidentiary claim. The gateway,
        # session, authentication and connection evidence establish the
        # operational state that the claim is designed to report. They do not
        # automatically establish institutional authority, so authority is not
        # a lifecycle prerequisite for this claim type.
        "required_authority_classes": (),
        "preferred_authority_classes": (
            "BROKER_ENDPOINT",
            "SYSTEM_CONTROL",
        ),
        "required_authority_types": (),
        "preferred_authority_types": (
            AuthorityType.BROKER,
            AuthorityType.SYSTEM,
        ),
        "independent_authority_required": False,
        "authority_notes": (
            "Infrastructure claims are operational claims. Institutional "
            "authority is not required for the operational lifecycle contract; "
            "broker/system authority may be supplied as preferred context when "
            "an authoritative source explicitly declares it."
        ),
    },
    ClaimType.FINANCIAL: {
        "required_authority_classes": (
            "CAPITAL",
            "FUNDING",
            "SETTLEMENT",
            "CUSTODY",
        ),
        "preferred_authority_classes": (
            "BANKING",
            "BROKER_CUSTODY",
        ),
        "required_authority_types": (
            AuthorityType.BANK,
            AuthorityType.CUSTODIAN,
        ),
        "preferred_authority_types": (
            AuthorityType.BROKER,
        ),
        "independent_authority_required": False,
        "authority_notes": (
            "Capital, funding, settlement and custody authority concepts are available "
            "when the specific financial assertion depends on them. Bank and custodian "
            "types are canonical vocabulary, not observed authority. Activate a claim-level "
            "authority requirement through the versioned profile when applicable."
        ),
    },
    ClaimType.TRADING: {
        "required_authority_classes": (
            "ORDER",
            "EXECUTION",
            "POSITION",
            "TRADE",
        ),
        "preferred_authority_classes": (
            "MARKET_DATA",
            "EXECUTION_RECORD",
        ),
        "required_authority_types": (
            AuthorityType.BROKER,
            AuthorityType.MARKET_OPERATOR,
        ),
        "preferred_authority_types": (
            AuthorityType.SYSTEM,
        ),
        "independent_authority_required": False,
        "authority_notes": (
            "Broker and market-operator authority may be relevant to trading assertions "
            "that depend on source authorization or venue authority. Their presence in this "
            "template is not proof of an observed basis or an unconditional claim-level gate."
        ),
    },
    ClaimType.RISK: {
        "required_authority_classes": (
            "POSITION_RISK",
            "MARGIN",
            "EQUITY",
            "EXPOSURE",
        ),
        "preferred_authority_classes": (
            "CUSTODY",
            "RISK_CONTROL",
        ),
        "required_authority_types": (
            AuthorityType.BROKER,
            AuthorityType.CUSTODIAN,
        ),
        "preferred_authority_types": (
            AuthorityType.INTERNAL_GOVERNANCE,
        ),
        "independent_authority_required": False,
        "authority_notes": (
            "Broker, custodian and internal-governance authority may support risk assertions "
            "where the claim depends on externally or institutionally authorized controls. "
            "Applicability must be activated by the claim-specific requirement profile."
        ),
    },
    ClaimType.GOVERNANCE: {
        # Governance is an operational/evidentiary claim in TTL V2.
        # Its Plane-B state is established from the governed cross-domain
        # evidence that the claim can actually acquire (controls, activity,
        # account/connection context, audit history when available, etc.).
        #
        # Formal organizational/internal-governance authority is valuable
        # corroborating context, but the base Governance claim must remain
        # materially usable in workspaces that do not have a dedicated
        # authority-record producer such as policy/approval/decision/workflow
        # records. Therefore authority is OPTIONAL for the canonical
        # Governance lifecycle contract and is represented as preferred
        # context only when an authoritative source explicitly declares it.
        "required_authority_classes": (),
        "preferred_authority_classes": (
            "POLICY",
            "APPROVAL",
            "CONTROL",
            "DECISION",
            "CONTRACTUAL_CONTROL",
            "AUDIT_CONTROL",
        ),
        "required_authority_types": (),
        "preferred_authority_types": (
            AuthorityType.ORGANIZATION,
            AuthorityType.INTERNAL_GOVERNANCE,
            AuthorityType.CONTRACT,
            AuthorityType.AUDITOR,
        ),
        "independent_authority_required": False,
        "authority_notes": (
            "Governance claims measure operational governance from the "
            "claim's governed evidence universe. Formal organizational or "
            "internal-governance authority is optional corroborating context "
            "when explicitly declared by an authoritative source; it is not "
            "a lifecycle prerequisite for the base Governance claim."
        ),
    },
    ClaimType.DUE_DILIGENCE: {
        "required_authority_classes": (
            "INDEPENDENT_REVIEW",
            "AUDIT",
            "INSTITUTIONAL_REVIEW",
        ),
        "preferred_authority_classes": (
            "REGULATORY_REVIEW",
            "ALLOCATOR_REVIEW",
        ),
        "required_authority_types": (
            AuthorityType.AUDITOR,
            AuthorityType.INDEPENDENT_REVIEWER,
        ),
        "preferred_authority_types": (
            AuthorityType.REGULATOR,
        ),
        "independent_authority_required": False,
        "authority_notes": (
            "Independent-review and auditor authority concepts are available for due-diligence "
            "assertions that require formal independent attestation. A specific claim profile "
            "must activate this requirement; the default contract does not assert a basis."
        ),
    },
    ClaimType.TRANSPARENCY: {
        # Transparency measures whether the claim-scoped evidence universe is
        # visible, disclosed, traceable and auditable. The evidence contract
        # itself remains authoritative; a separate auditor/attestor is not a
        # prerequisite for creating or verifying the Transparency claim.
        #
        # Keep independent attestation and audit authority as preferred
        # corroborating context. If an authoritative source is later supplied,
        # it can enrich the claim without changing the lifecycle semantics.
        "required_authority_classes": (),
        "preferred_authority_classes": (
            "DISCLOSURE",
            "TRACEABILITY",
            "AUDIT_TRAIL",
            "INDEPENDENT_ATTESTATION",
        ),
        "required_authority_types": (),
        "preferred_authority_types": (
            AuthorityType.AUDITOR,
            AuthorityType.INDEPENDENT_REVIEWER,
            AuthorityType.SYSTEM,
        ),
        "independent_authority_required": False,
        "authority_notes": (
            "Transparency verification is grounded in the canonical evidence "
            "universe, disclosure state, provenance, traceability and audit "
            "visibility available to TTL. Auditor and independent-attestation "
            "authority remain preferred corroborating context rather than a "
            "lifecycle prerequisite when no authoritative producer is present."
        ),
    },
    ClaimType.INTEGRITY: {
        # Integrity is established from the claim-scoped canonical evidence,
        # provenance, hash controls and Integrity Monitor observations. TTL V2
        # does not currently have a dedicated auditor/attestation acquisition
        # producer that could be a universal lifecycle prerequisite.
        #
        # Keep external/independent authority as preferred corroborating
        # context. An explicitly supplied authority basis can enrich the claim,
        # but its absence must not make every bounded Integrity claim impossible
        # to verify. This follows the V2 distinction between source access,
        # artifact assurance and verification authority.
        "required_authority_classes": (),
        "preferred_authority_classes": (
            "PROVENANCE",
            "HASH_INTEGRITY",
            "MANIPULATION_CONTROL",
            "INDEPENDENT_ATTESTATION",
        ),
        "required_authority_types": (),
        "preferred_authority_types": (
            AuthorityType.AUDITOR,
            AuthorityType.INDEPENDENT_REVIEWER,
            AuthorityType.SYSTEM,
        ),
        "independent_authority_required": False,
        "authority_notes": (
            "Integrity verification is grounded in claim-scoped canonical "
            "evidence, provenance, hash controls and the canonical Integrity "
            "Monitor. Auditor, independent-review and attestation authority "
            "remain preferred corroborating context rather than a lifecycle "
            "prerequisite unless a future claim-specific contract explicitly "
            "requires them."
        ),
    },
    ClaimType.COMPLIANCE: {
        # Current Compliance verification is grounded in evidence classes
        # that TTL can acquire today. Regulatory authority remains preferred
        # future context until TTL has a real regulator/compliance producer.
        "required_authority_classes": (),
        "preferred_authority_classes": (
            "AUTHORIZATION",
            "JURISDICTION",
            "COMPLIANCE_STATUS",
            "BROKER_COMPLIANCE",
            "AUDIT",
        ),
        "required_authority_types": (),
        "preferred_authority_types": (
            AuthorityType.REGULATOR,
            AuthorityType.AUDITOR,
            AuthorityType.BROKER,
        ),
        "independent_authority_required": False,
        "authority_notes": (
            "Current Compliance lifecycle verification is based on canonical "
            "TTL acquisition evidence. Regulatory authority, authorization, "
            "jurisdiction and formal compliance-status bases remain preferred "
            "future authority context until corresponding authoritative "
            "producers are available."
        ),
    },
    ClaimType.REPUTATION: {
        "required_authority_classes": (
            "INDEPENDENT_REVIEW",
            "REFERENCE",
            "EXTERNAL_VALIDATION",
        ),
        "preferred_authority_classes": (
            "COUNTERPARTY_VALIDATION",
            "INSTITUTIONAL_REFERENCE",
        ),
        "required_authority_types": (
            AuthorityType.INDEPENDENT_REVIEWER,
        ),
        "preferred_authority_types": (
            AuthorityType.AUDITOR,
            AuthorityType.ORGANIZATION,
        ),
        "independent_authority_required": False,
        "authority_notes": (
            "Independent-reviewer authority may be required when the particular reputation "
            "assertion depends on formal independent review. The type is canonical vocabulary; "
            "the default contract does not assert an observed basis or universally activate the gate."
        ),
    },
    ClaimType.TRUST_INTELLIGENCE: {
        "required_authority_classes": (
            "CROSS_PILLAR_TRUST",
            "INSTITUTIONAL_ATTESTATION",
            "DEPENDENCY_REVIEW",
        ),
        "preferred_authority_classes": (
            "AUDIT",
            "INDEPENDENT_REVIEW",
        ),
        "required_authority_types": (
            AuthorityType.AUDITOR,
        ),
        "preferred_authority_types": (
            AuthorityType.INDEPENDENT_REVIEWER,
            AuthorityType.INTERNAL_GOVERNANCE,
        ),
        "independent_authority_required": False,
        "authority_notes": (
            "Trust Intelligence can use auditor or independent-reviewer authority as attestation "
            "context where the intended reliance posture requires it. A versioned claim policy "
            "must explicitly activate this prerequisite; the default contract asserts no basis."
        ),
    },
}


def _default_authority(claim_type: ClaimType) -> AuthorityModel:
    """Return the canonical Plane A authority contract for a claim type.

    This method defines policy only. It never queries evidence, creates source
    records, or marks an authority as established. Actual authority bases must
    still be supplied through an explicit authoritative source.
    """

    policy = _DEFAULT_AUTHORITY_POLICY[claim_type]

    required_authority_classes = tuple(
        policy["required_authority_classes"]
    )
    required_authority_types = tuple(
        policy["required_authority_types"]
    )
    authority_required = bool(
        required_authority_classes or required_authority_types
    )

    return AuthorityModel(
        required_authority_classes=required_authority_classes,
        preferred_authority_classes=tuple(
            policy["preferred_authority_classes"]
        ),
        required_authority_types=required_authority_types,
        preferred_authority_types=tuple(
            policy["preferred_authority_types"]
        ),
        authority_bases=(),
        independent_authority_required=bool(
            policy["independent_authority_required"]
        ),
        # Type-level authority concepts are conditional defaults, not universal
        # lifecycle gates. A claim-specific evidence requirement or explicit
        # authoring declaration activates them.
        status=AuthorityStatus.NOT_REQUIRED,
        applicability=(
            AuthorityApplicability.CONDITIONAL
            if authority_required
            else AuthorityApplicability.NOT_REQUIRED
        ),
        limitations=(
            (
                "Authority is not a lifecycle prerequisite for this claim "
                "contract; any preferred authority context must be explicitly "
                "declared by an authoritative source."
            )
            if not authority_required
            else (
                "Default authority contract; no authority basis is asserted "
                "until an authoritative source is explicitly declared."
            ),
        ),
        authority_notes=(
            (
                "Conditional authority vocabulary: these template concepts do not "
                "independently gate a lifecycle transition unless the current claim "
                "requirement profile activates authority. "
                + str(policy["authority_notes"])
            )
            if authority_required
            else str(policy["authority_notes"])
        ),
    )


def build_claim_composition(
    claim_type: ClaimType,
) -> ClaimComposition:
    return ClaimComposition(
        chapters=_UNIVERSAL_CHAPTERS,
        fields_by_chapter=tuple(
            (
                chapter,
                _UNIVERSAL_COMPOSITION_FIELDS[
                    chapter
                ],
            )
            for chapter in _UNIVERSAL_CHAPTERS
        ),
    )


def build_claim_output_profile(
    claim_type: ClaimType,
) -> ClaimOutputProfile:
    definition = PILLAR_DEFINITIONS[
        claim_type
    ]
    (
        title,
        purpose,
        question,
        outputs,
        consumers,
        source_domains,
    ) = _CLAIM_OUTPUT_PROFILES[
        claim_type
    ]

    contract = claim_analytical_contract(claim_type)
    return ClaimOutputProfile(
        claim_type=claim_type,
        layer=definition.layer,
        pillar_number=definition.number,
        title=title,
        purpose=purpose,
        institutional_question=question,
        chapter_composition=build_claim_composition(
            claim_type
        ),
        primary_outputs=outputs,
        primary_consumers=consumers,
        source_domains=source_domains,
        output_notes=(
            f"V2 analytical contract: TPS={contract.get('tps', ())}; "
            f"DAS={contract.get('das', ())}; TVS={contract.get('tvs', ())}."
            if contract else None
        ),
    )



@dataclass(frozen=True, slots=True)
class CanonicalClaimInputs:
    evidence: EvidenceStateSummary = field(
        default_factory=EvidenceStateSummary
    )
    performance: PerformanceStateSummary = field(
        default_factory=PerformanceStateSummary
    )
    verification: VerificationStateSummary = field(
        default_factory=VerificationStateSummary
    )
    observed_scope: ObservedEvidenceScope = field(default_factory=ObservedEvidenceScope)
    findings: ClaimFindingsState = field(default_factory=ClaimFindingsState)
    claim_intelligence: Mapping[str, Any] = field(default_factory=dict)
    analytics: AnalyticsState = field(default_factory=AnalyticsState)
    governance: GovernanceState = field(default_factory=GovernanceState)
    relationships: RelationshipState = field(default_factory=RelationshipState)
    public_trust: PublicTrustState = field(default_factory=PublicTrustState)
    governance_history: GovernanceHistoryState = field(default_factory=GovernanceHistoryState)
    governance_metadata: Mapping[str, Any] = field(
        default_factory=dict
    )
    trust_intelligence: Mapping[str, Any] = field(
        default_factory=dict
    )
    normalized_calculation_context: Any | None = None
    das_result: Any | None = None
    evidence_reasoning_context: Any | None = None
    calculation_run_id: str | None = None
    snapshot_id: str | None = None
    generated_at: str | None = None


@dataclass(frozen=True, slots=True)
class ClaimContext:
    claim_type: ClaimType
    layer: TrustLayer
    pillar_number: int
    claim_type_profile: ClaimTypeProfile
    requested_scope: ClaimScope
    requested_authority: AuthorityModel
    requested_consumers: ConsumerProfile
    requested_reliability: ReliabilityPolicy
    sufficiency_rules: SufficiencyRule
    materiality_context: MaterialityContext
    freshness_revalidation: FreshnessRevalidationPolicy
    verification_method: VerificationMethod
    output_profile: ClaimOutputProfile
    canonical_inputs: CanonicalClaimInputs = field(
        default_factory=CanonicalClaimInputs
    )
    canonical_state: ClaimStateSnapshot | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def evidence_requirements(self) -> EvidenceRequirementProfile:
        return self.claim_type_profile.evidence_requirements



def _derive_claim_state(
    *,
    claim_type: ClaimType,
    lifecycle,
    visibility,
    canonical_inputs: CanonicalClaimInputs,
    snapshot_id: str | None,
    generated_at: str | None,
) -> ClaimStateSnapshot:
    blockers: list[str] = []
    limitations: list[str] = []

    if canonical_inputs.evidence.missing_required:
        blockers.append(
            "missing_required_evidence"
        )

    if canonical_inputs.evidence.conflicts:
        blockers.append(
            "evidence_conflict"
        )

    if (
        canonical_inputs.verification.available
        and canonical_inputs.verification.verification_state
        in {
            "INCONCLUSIVE",
            "BLOCKED",
            "CONTEXT_INCOMPLETE",
        }
    ):
        blockers.append(
            "verification_not_established"
        )

    stale = (
        canonical_inputs.evidence.freshness_status
        in {"STALE", "EXPIRED", "INVALID"}
    )

    # Requirement incompleteness is a lifecycle/assessment blocker, not proof
    # that the persisted snapshot itself is stale. Missing requirements remain
    # in ``blockers`` above and are checked independently by ClaimLifecycleGate.
    # Conflating missing evidence with snapshot currentness caused a second,
    # redundant currentness blocker even when a governed alternative could
    # satisfy the exact requirement. True freshness staleness and unresolved
    # evidence conflicts still require revalidation.
    revalidation_required = stale or bool(canonical_inputs.evidence.conflicts)

    if revalidation_required:
        limitations.append(
            "Canonical state requires revalidation."
        )

    if blockers:
        status = (
            ClaimStateStatus.BLOCKED
        )
    elif lifecycle.value == "LOCKED":
        status = ClaimStateStatus.LOCKED
    elif lifecycle.value == "PUBLISHED":
        status = ClaimStateStatus.PUBLISHED
    elif (
        canonical_inputs.verification.available
        and canonical_inputs.verification.verification_score
        is not None
    ):
        status = ClaimStateStatus.VERIFIED
    elif canonical_inputs.evidence.evidence_count > 0:
        status = ClaimStateStatus.EVIDENCE_READY
    else:
        status = ClaimStateStatus.DEFINED

    if stale:
        status = ClaimStateStatus.STALE
    elif revalidation_required and status not in {
        ClaimStateStatus.BLOCKED,
        ClaimStateStatus.STALE,
    }:
        status = ClaimStateStatus.REVALIDATION_REQUIRED

    return ClaimStateSnapshot(
        claim_id=None,
        workspace_id=0,
        version_number=0,
        status=status,
        lifecycle=lifecycle,
        visibility=visibility,
        evidence=canonical_inputs.evidence,
        performance=canonical_inputs.performance,
        verification=canonical_inputs.verification,
        observed_scope=canonical_inputs.observed_scope,
        findings=canonical_inputs.findings,
        claim_intelligence=dict(canonical_inputs.claim_intelligence),
        analytics=canonical_inputs.analytics,
        governance=canonical_inputs.governance,
        relationships=canonical_inputs.relationships,
        public_trust=canonical_inputs.public_trust,
        governance_history=canonical_inputs.governance_history,
        governance_metadata=dict(
            canonical_inputs.governance_metadata
        ),
        trust_intelligence=dict(
            canonical_inputs.trust_intelligence
        ),
        normalized_calculation_context=canonical_inputs.normalized_calculation_context,
        das_result=canonical_inputs.das_result,
        evidence_reasoning_context=canonical_inputs.evidence_reasoning_context,
        calculation_run_id=canonical_inputs.calculation_run_id,
        generated_at=generated_at,
        state_source=CanonicalStateSource.UCS,
        snapshot_id=snapshot_id,
        stale=stale,
        revalidation_required=revalidation_required,
        blockers=tuple(blockers),
        limitations=tuple(limitations),
        metadata={
            "claim_type": claim_type.value,
            "governance_metadata_present": bool(
                canonical_inputs.governance_metadata
            ),
            "trust_intelligence_present": bool(
                canonical_inputs.trust_intelligence
            ),
        },
    )


class ClaimContextBuilder:
    def build(
        self,
        *,
        claim_type: ClaimType,
        scope: ClaimScope | None = None,
        authority: AuthorityModel | None = None,
        consumers: Any = None,
        reliability: ReliabilityPolicy | None = None,
        sufficiency_rules: SufficiencyRule | None = None,
        materiality_context: MaterialityContext | None = None,
        freshness_revalidation: FreshnessRevalidationPolicy | None = None,
        verification_method: VerificationMethod | None = None,
        canonical_inputs: CanonicalClaimInputs | None = None,
        canonical_state: ClaimStateSnapshot | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> ClaimContext:
        from .models import CLAIM_EVIDENCE_MATRIX

        definition = PILLAR_DEFINITIONS[claim_type]
        requirements = CLAIM_EVIDENCE_MATRIX.get(claim_type)

        if requirements is None:
            raise ValueError(
                f"No canonical evidence matrix exists for {claim_type.value}."
            )

        profile = EvidenceRequirementProfile(
            claim_type=claim_type,
            requirements=tuple(requirements),
            minimum_sufficiency="SUFFICIENT",
            verification_depth=(
                VerificationDepth.INSTITUTIONAL
                if claim_type in {
                    ClaimType.DUE_DILIGENCE,
                    ClaimType.INTEGRITY,
                    ClaimType.TRUST_INTELLIGENCE,
                }
                else VerificationDepth.ENHANCED
                if claim_type in {
                    ClaimType.FINANCIAL,
                    ClaimType.RISK,
                    ClaimType.COMPLIANCE,
                    ClaimType.REPUTATION,
                }
                else VerificationDepth.STANDARD
            ),
            methodology_version=CANONICAL_EVIDENCE_CONTRACT_VERSION,
            revalidation_required=claim_type in {
                ClaimType.FINANCIAL,
                ClaimType.RISK,
                ClaimType.COMPLIANCE,
                ClaimType.REPUTATION,
                ClaimType.TRUST_INTELLIGENCE,
            },
        )

        normalized_scope = self._normalize_scope(
            scope or ClaimScope()
        )
        normalized_authority = self._normalize_authority(
            authority if authority is not None else _default_authority(claim_type)
        )
        normalized_consumers = self._normalize_consumers(
            consumers
        )
        normalized_reliability = (
            reliability or ReliabilityPolicy()
        )
        normalized_sufficiency = (
            sufficiency_rules
            or self._default_sufficiency_rules(
                claim_type,
                profile,
            )
        )
        authority_decision = resolve_authority_requirement(
            normalized_authority,
            profile,
            normalized_sufficiency,
        )
        normalized_authority = replace(
            normalized_authority,
            status=resolve_authority_status(
                normalized_authority,
                required=authority_decision.required,
            ),
        )
        default_materiality = self._default_materiality(
            claim_type
        )
        if materiality_context is None:
            normalized_materiality = default_materiality
        else:
            normalized_materiality = replace(
                materiality_context,
                material_findings=(
                    materiality_context.material_findings
                    or default_materiality.material_findings
                ),
                notes=(
                    materiality_context.notes
                    or default_materiality.notes
                ),
            )
        normalized_freshness = (
            freshness_revalidation
            or self._default_freshness(
                claim_type
            )
        )
        # Historical/windowed claims use the declared evidence window as their
        # freshness basis. This does not invent a universal age threshold.
        has_declared_window = bool(
            normalized_scope.period_start
            or normalized_scope.period_end
        )
        if (
            has_declared_window
            and normalized_freshness.freshness_basis != "USER_AUTHORED_TEMPORAL_SCOPE"
        ):
            normalized_freshness = replace(
                normalized_freshness,
                freshness_mode="WINDOW_BOUND",
                policy_mode="WINDOW_BOUND",
                freshness_basis="DECLARED_CLAIM_EVIDENCE_WINDOW",
                policy_basis="DECLARED_CLAIM_EVIDENCE_WINDOW",
                expected_freshness_seconds=None,
                evidence_age_limit_seconds=None,
                notes=(
                    normalized_freshness.notes
                    or "Freshness is bounded by the persisted claim evidence window; no universal evidence-age threshold is inferred."
                ),
            )
        normalized_verification = (
            verification_method
            or self._default_verification_method(
                claim_type,
                profile,
            )
        )

        return ClaimContext(
            claim_type=claim_type,
            layer=definition.layer,
            pillar_number=definition.number,
            claim_type_profile=ClaimTypeProfile(
                definition=definition,
                evidence_requirements=profile,
            ),
            requested_scope=normalized_scope,
            requested_authority=normalized_authority,
            requested_consumers=normalized_consumers,
            requested_reliability=normalized_reliability,
            sufficiency_rules=normalized_sufficiency,
            materiality_context=normalized_materiality,
            freshness_revalidation=normalized_freshness,
            verification_method=normalized_verification,
            output_profile=build_claim_output_profile(
                claim_type
            ),
            canonical_inputs=(
                canonical_inputs
                or CanonicalClaimInputs()
            ),
            canonical_state=canonical_state,
            metadata=dict(metadata or {}),
        )



    @staticmethod
    def _normalize_scope(scope: ClaimScope) -> ClaimScope:
        """
        Normalize the persisted declared scope without deriving observed
        scope or inventing missing dimensions.

        An explicitly supplied resolution status is respected except for the
        initial UNSET state, which is deterministically resolved from the
        declared scope dimensions already present on the object.
        """
        validate_claim_scope(scope)

        if scope.resolution_status is ScopeResolutionStatus.UNSET:
            return replace(
                scope,
                resolution_status=resolve_scope_status(scope),
            )

        return scope

    @staticmethod
    def normalize_existing_authority(
        claim_type: ClaimType,
        authority: AuthorityModel,
        evidence_requirements: EvidenceRequirementProfile | None = None,
        sufficiency_rules: SufficiencyRule | None = None,
    ) -> AuthorityModel:
        """Normalize legacy authority vectors into the current applicability policy.

        The old claim-type defaults stored required authority classes even when
        the claim's evidence requirement profile did not activate authority.
        Those exact template defaults become CONDITIONAL. A custom persisted
        required vector that differs from the canonical template remains REQUIRED
        for backward compatibility with explicitly authored authority controls.
        """
        canonical = _default_authority(claim_type)
        mode = getattr(authority, "applicability", None)
        if isinstance(mode, str):
            try:
                mode = AuthorityApplicability(mode.strip().upper())
            except ValueError:
                mode = AuthorityApplicability.UNRESOLVED

        if mode is None:
            same_default_vector = (
                tuple(getattr(authority, "required_authority_classes", ()) or ())
                == tuple(canonical.required_authority_classes or ())
                and tuple(
                    getattr(authority, "required_authority_types", ()) or ()
                ) == tuple(canonical.required_authority_types or ())
                and bool(getattr(authority, "independent_authority_required", False))
                == bool(canonical.independent_authority_required)
                and tuple(getattr(authority, "preferred_authority_classes", ()) or ())
                == tuple(canonical.preferred_authority_classes or ())
                and tuple(getattr(authority, "preferred_authority_types", ()) or ())
                == tuple(canonical.preferred_authority_types or ())
            )
            has_custom_required_vector = bool(
                getattr(authority, "required_authority_classes", ())
                or getattr(authority, "required_authority_types", ())
                or getattr(authority, "independent_authority_required", False)
            )
            mode = (
                canonical.applicability
                if same_default_vector
                else AuthorityApplicability.REQUIRED
                if has_custom_required_vector
                else AuthorityApplicability.NOT_REQUIRED
            )

        def ordered_union(*groups):
            seen = set()
            result = []
            for group in groups:
                for value in group or ():
                    key = getattr(value, "value", value)
                    key = str(key)
                    if key in seen:
                        continue
                    seen.add(key)
                    result.append(value)
            return tuple(result)

        # Preserve explicit user-authored vectors; default vectors remain as
        # conditional concept vocabulary and do not independently activate a gate.
        normalized = replace(
            authority,
            applicability=mode,
            preferred_authority_classes=ordered_union(
                authority.preferred_authority_classes,
                canonical.preferred_authority_classes,
            ),
            preferred_authority_types=ordered_union(
                authority.preferred_authority_types,
                canonical.preferred_authority_types,
            ),
        )
        decision = resolve_authority_requirement(
            normalized,
            evidence_requirements,
            sufficiency_rules,
        )
        return replace(
            normalized,
            status=resolve_authority_status(
                normalized,
                required=decision.required,
            ),
        )

    @staticmethod
    def _normalize_authority(authority: AuthorityModel) -> AuthorityModel:
        """Normalize authority shape without promoting template concepts to gates."""
        validate_authority_model(authority)
        mode = getattr(authority, "applicability", None)
        if mode is None:
            mode = (
                AuthorityApplicability.CONDITIONAL
                if (
                    authority.required_authority_classes
                    or authority.required_authority_types
                    or authority.independent_authority_required
                )
                else AuthorityApplicability.NOT_REQUIRED
            )
        elif isinstance(mode, str):
            try:
                mode = AuthorityApplicability(mode.strip().upper())
            except ValueError:
                mode = AuthorityApplicability.UNRESOLVED
        normalized = replace(authority, applicability=mode)
        return replace(
            normalized,
            status=resolve_authority_status(normalized),
        )

    @staticmethod
    def _normalize_consumers(
        consumers: Any,
    ) -> ConsumerProfile:
        """
        Normalize consumer input to the canonical ConsumerProfile model.

        A mapping is accepted for compatibility with JSON/API callers, while
        missing values remain explicit defaults rather than being inferred
        from the claim type or frontend.
        """
        if consumers is None:
            return ConsumerProfile()

        if isinstance(consumers, ConsumerProfile):
            return consumers

        if isinstance(consumers, Mapping):
            intended = consumers.get("intended_consumers", ())
            limitations = consumers.get(
                "reliance_limitations",
                (),
            )

            return ConsumerProfile(
                intended_consumers=tuple(
                    str(item)
                    for item in (intended or ())
                ),
                disclosure_class=str(
                    consumers.get(
                        "disclosure_class",
                        "INTERNAL",
                    )
                ),
                reliance_class=str(
                    consumers.get(
                        "reliance_class",
                        "NONE",
                    )
                ),
                portability=str(
                    consumers.get(
                        "portability",
                        "RESTRICTED",
                    )
                ),
                reliance_limitations=tuple(
                    str(item)
                    for item in (limitations or ())
                ),
            )

        raise TypeError(
            "consumers must be a ConsumerProfile, mapping, or None."
        )


    @staticmethod
    def build_state_from_request(
        *,
        claim_id: int | None,
        workspace_id: int,
        version_number: int,
        lifecycle,
        visibility,
        claim_type: ClaimType,
        request: ClaimStateAssemblyRequest,
    ) -> ClaimStateSnapshot:
        inputs = CanonicalClaimInputs(
            evidence=request.evidence,
            performance=request.performance,
                verification=request.verification,
            observed_scope=request.observed_scope,
            findings=request.findings,
            claim_intelligence=dict(request.claim_intelligence),
            analytics=request.analytics,
            governance=request.governance,
            relationships=request.relationships,
            public_trust=request.public_trust,
            governance_history=request.governance_history,
            governance_metadata=dict(
                request.governance_metadata
            ),
            trust_intelligence=dict(
                request.trust_intelligence
            ),
            normalized_calculation_context=request.normalized_calculation_context,
            das_result=request.das_result,
            evidence_reasoning_context=request.evidence_reasoning_context,
            calculation_run_id=request.calculation_run_id,
            snapshot_id=request.snapshot_id,
            generated_at=request.generated_at,
        )

        return ClaimContextBuilder.build_canonical_state(
            claim_id=claim_id,
            workspace_id=workspace_id,
            version_number=version_number,
            lifecycle=lifecycle,
            visibility=visibility,
            inputs=inputs,
            claim_type=claim_type,
            snapshot_id=request.snapshot_id,
            generated_at=request.generated_at,
        )


    @staticmethod
    def build_canonical_state(
        *,
        claim_id: int | None,
        workspace_id: int,
        version_number: int,
        lifecycle,
        visibility,
        inputs: CanonicalClaimInputs,
        claim_type: ClaimType,
        snapshot_id: str | None = None,
        generated_at: str | None = None,
    ) -> ClaimStateSnapshot:
        state = _derive_claim_state(
            claim_type=claim_type,
            lifecycle=lifecycle,
            visibility=visibility,
            canonical_inputs=inputs,
            snapshot_id=snapshot_id,
            generated_at=generated_at,
        )

        return replace(
            state,
            claim_id=claim_id,
            workspace_id=workspace_id,
            version_number=version_number,
        )


    @staticmethod
    def _default_sufficiency_rules(
        claim_type: ClaimType,
        profile: EvidenceRequirementProfile,
    ) -> SufficiencyRule:
        # Required evidence, independent-source and reconciliation controls are
        # derived from the per-evidence requirement profile. The per-evidence
        # ``authority`` flag remains a source/evidence-level requirement; it is
        # deliberately not the claim-level AuthorityModel basis gate, which is
        # resolved separately by requirement_policy.resolve_authority_requirement.
        #
        # Due Diligence is a cross-pillar institutional assessment. Its evidence
        # profile may declare independent-source and reconciliation semantics for
        # review visibility, but those are not additional DD lifecycle gates.
        # DD relies on the already-established lower-pillar evidence, verification
        # and audit state instead of demanding a second Registry reconciliation or
        # source-count determination at the aggregate claim boundary.
        is_due_diligence = claim_type is ClaimType.DUE_DILIGENCE

        independent_source_requirement = (
            0
            if is_due_diligence
            else max(
                (
                    requirement.min_independent_sources
                    for requirement in profile.required_requirements
                ),
                default=0,
            )
        )
        reconciliation_requirement = (
            False
            if is_due_diligence
            else any(
                item.reconciliation_required
                for item in profile.required_requirements
            )
        )

        return SufficiencyRule(
            minimum_required_items=len(
                profile.required_requirements
            ),
            minimum_required_coverage_ratio=1.0,
            minimum_independent_sources=independent_source_requirement,
            require_authority=any(
                requirement.authority is AuthorityRequirement.REQUIRED
                for requirement in profile.required_requirements
            ),
            require_reconciliation=reconciliation_requirement,
            allow_partial=True,
            allow_conditional=True,
            block_on_conflict=True,
            block_on_unknown=True,
            block_on_unobservable_required=True,
            block_on_stale_required=(
                claim_type
                in {
                    ClaimType.FINANCIAL,
                    ClaimType.RISK,
                    ClaimType.COMPLIANCE,
                    ClaimType.REPUTATION,
                    ClaimType.TRUST_INTELLIGENCE,
                }
            ),
            required_outcome=SufficiencyOutcome.SUFFICIENT,
        )

    # Canonical Plane A materiality policy.
    #
    # These are material consideration areas, not observations about the
    # current evidence state. They describe the conditions that can change
    # institutional decision posture for each claim type before Plane B
    # evidence is materialized.
    _DEFAULT_MATERIALITY_POLICY: dict[
        ClaimType,
        dict[str, tuple[str, ...] | str],
    ] = {
        ClaimType.IDENTITY: {
            "findings": (
                "material identity discrepancy",
                "material ownership discrepancy",
                "material authorization or control exception",
            ),
            "notes": (
                "Materiality is assessed against identity, ownership and "
                "authorization conditions. A matter is material when a "
                "discrepancy or exception could change the institutional "
                "identity, ownership or reliance posture."
            ),
        },
        ClaimType.INFRASTRUCTURE: {
            "findings": (
                "material availability impairment",
                "material connectivity failure",
                "material authentication or environment-control exception",
            ),
            "notes": (
                "Materiality is assessed against availability, connectivity "
                "and authentication conditions. A matter is material when "
                "operational impairment or control failure could change "
                "institutional reliance on the operating environment."
            ),
        },
        ClaimType.FINANCIAL: {
            "findings": (
                "material capital or funding discrepancy",
                "material settlement exception",
                "material custody or collateral exposure",
            ),
            "notes": (
                "Materiality is assessed against capital, funding, settlement "
                "and custody conditions. A matter is material when its "
                "magnitude, persistence or interaction could change the "
                "supported financial decision or reliance posture."
            ),
        },
        ClaimType.TRADING: {
            "findings": (
                "material performance deviation",
                "material execution-quality exception",
                "material strategy or trading-behaviour deviation",
            ),
            "notes": (
                "Materiality is assessed against performance, execution and "
                "strategy-behaviour conditions. A matter is material when "
                "its magnitude, persistence or interaction could reasonably "
                "change the supported trading or allocation decision."
            ),
        },
        ClaimType.RISK: {
            "findings": (
                "material drawdown deterioration",
                "material exposure concentration",
                "material leverage excess",
                "material margin stress",
                "material position-sizing or concentration exception",
            ),
            "notes": (
                "Materiality is assessed against drawdown, exposure, leverage, "
                "margin and concentration conditions. A matter is material "
                "when its magnitude, persistence or interaction could change "
                "the institutional risk, allocation or reliance posture."
            ),
        },
        ClaimType.GOVERNANCE: {
            "findings": (
                "material control deficiency",
                "material approval exception",
                "material override or policy breach",
                "material decision-governance weakness",
            ),
            "notes": (
                "Materiality is assessed against control, approval, override "
                "and policy conditions. A matter is material when a governance "
                "deficiency could change institutional control, accountability "
                "or decision posture."
            ),
        },
        ClaimType.DUE_DILIGENCE: {
            "findings": (
                "material review-readiness gap",
                "material evidence-sufficiency deficiency",
                "material institutional-review exception",
            ),
            "notes": (
                "Materiality is assessed against review readiness, evidence "
                "sufficiency and institutional-review conditions. A matter is "
                "material when it could change whether the claim can support "
                "independent institutional reliance."
            ),
        },
        ClaimType.TRANSPARENCY: {
            "findings": (
                "material observability gap",
                "material traceability break",
                "material disclosure deficiency",
            ),
            "notes": (
                "Materiality is assessed against observability, traceability "
                "and disclosure conditions. A matter is material when reduced "
                "visibility or traceability could change institutional reliance "
                "on the claim."
            ),
        },
        ClaimType.INTEGRITY: {
            "findings": (
                "material authenticity exception",
                "material provenance gap",
                "material manipulation indicator",
                "material consistency break",
            ),
            "notes": (
                "Materiality is assessed against authenticity, provenance, "
                "manipulation and consistency conditions. A matter is material "
                "when it could change confidence in the integrity or reliability "
                "of the underlying evidence."
            ),
        },
        ClaimType.COMPLIANCE: {
            "findings": (
                "material regulatory-status exception",
                "material licensing deficiency",
                "material sanctions exposure",
                "material jurisdictional exception",
            ),
            "notes": (
                "Materiality is assessed against regulatory status, licensing, "
                "sanctions and jurisdiction conditions. A matter is material "
                "when it could change regulatory reliance, eligibility or "
                "institutional decision posture."
            ),
        },
        ClaimType.REPUTATION: {
            "findings": (
                "material reference deficiency",
                "material dispute exposure",
                "material adverse external review",
                "material counterparty-experience concern",
            ),
            "notes": (
                "Materiality is assessed against references, disputes, external "
                "reviews and counterparty experience. A matter is material when "
                "it could reasonably change institutional confidence or reliance."
            ),
        },
        ClaimType.TRUST_INTELLIGENCE: {
            "findings": (
                "material trust-state deterioration",
                "material adverse trust trend",
                "material dependency change",
                "material cross-pillar trust change",
            ),
            "notes": (
                "Materiality is assessed against trust state, trend, dependencies "
                "and material cross-pillar changes. A matter is material when it "
                "could change institutional trust, confidence or allocation posture."
            ),
        },
    }

    @staticmethod
    def _default_materiality(
        claim_type: ClaimType,
    ) -> MaterialityContext:
        policy = ClaimContextBuilder._DEFAULT_MATERIALITY_POLICY[claim_type]
        dimensions = {
            ClaimType.IDENTITY: (
                "identity",
                "ownership",
                "authorization",
            ),
            ClaimType.INFRASTRUCTURE: (
                "availability",
                "connectivity",
                "authentication",
            ),
            ClaimType.FINANCIAL: (
                "capital",
                "funding",
                "settlement",
                "custody",
            ),
            ClaimType.TRADING: (
                "performance",
                "execution",
                "strategy_behavior",
            ),
            ClaimType.RISK: (
                "drawdown",
                "exposure",
                "leverage",
                "margin",
                "concentration",
            ),
            ClaimType.GOVERNANCE: (
                "control",
                "approval",
                "override",
                "policy",
            ),
            ClaimType.DUE_DILIGENCE: (
                "readiness",
                "evidence_sufficiency",
                "institutional_review",
            ),
            ClaimType.TRANSPARENCY: (
                "observability",
                "traceability",
                "disclosure",
            ),
            ClaimType.INTEGRITY: (
                "authenticity",
                "provenance",
                "manipulation",
                "consistency",
            ),
            ClaimType.COMPLIANCE: (
                "regulatory_status",
                "licensing",
                "sanctions",
                "jurisdiction",
            ),
            ClaimType.REPUTATION: (
                "references",
                "disputes",
                "external_reviews",
                "counterparty_experience",
            ),
            ClaimType.TRUST_INTELLIGENCE: (
                "trust_state",
                "trend",
                "dependencies",
                "material_changes",
            ),
        }[claim_type]

        return MaterialityContext(
            materiality_basis=dimensions,
            decision_impact_dimensions=dimensions,
            material_findings=tuple(policy["findings"]),
            default_level=MaterialityLevel.MODERATE,
            threshold_policy="CLAIM_SPECIFIC",
            notes=str(policy["notes"]),
        )

    @staticmethod
    def _default_freshness(
        claim_type: ClaimType,
    ) -> FreshnessRevalidationPolicy:
        sensitive = claim_type in {
            ClaimType.FINANCIAL,
            ClaimType.RISK,
            ClaimType.COMPLIANCE,
            ClaimType.REPUTATION,
            ClaimType.TRUST_INTELLIGENCE,
        }

        return FreshnessRevalidationPolicy(
            freshness_mode=("TIME_BOUND" if sensitive else "EVENT_DRIVEN"),
            freshness_basis="CLAIM_TYPE_SENSITIVITY_POLICY",
            expected_freshness_seconds=86400 if sensitive else None,
            evidence_age_limit_seconds=604800 if sensitive else None,
            change_sensitive=sensitive,
            policy_mode="CURRENT_STATE_TIME_BOUND" if sensitive else "EVENT_DRIVEN",
            policy_basis="CLAIM_TYPE_SENSITIVITY_POLICY",
            stale_policy="REVALIDATE_AFFECTED_SCOPE",
            notes=(
                "Claim-type sensitivity policy applies a time-bound freshness contract."
                if sensitive
                else
                "Freshness is event-driven unless a finite claim evidence window changes the basis."
            ),
            event_triggers=(
                "ownership_change",
                "key_person_change",
                "strategy_change",
                "mandate_change",
                "material_aum_change",
                "leverage_change",
                "material_drawdown",
                "liquidity_deterioration",
                "provider_change",
                "regulatory_event",
                "litigation",
                "cyber_incident",
                "valuation_anomaly",
                "performance_anomaly",
                "reconciliation_break",
                "counterparty_change",
                "adverse_media",
                "sanctions",
                "evidence_conflict",
                "contractual_change",
            ),
            review_conditions=(
                "material_evidence_change",
                "required_evidence_stale",
                "new_unresolved_conflict",
            ),
            revalidation_scope=(
                "affected_claim",
                "affected_pillar",
                "affected_evidence",
            ),
            adaptive_monitoring=True,
        )

    # Canonical Plane A methodology note for the default TVS contract.
    # This describes the declared verification methodology only. It does not
    # assert that verification has completed or that the claim is verified.
    _DEFAULT_VERIFICATION_METHOD_NOTES = (
        "TVS V2 evaluates claim-specific evidence sufficiency, authority, "
        "independence and dependency, coverage, freshness, and reconciliation "
        "state. Where applicable, the verification contract also requires "
        "representation/reality reconciliation against source evidence. "
        "Verification results and verification-state notes are materialized "
        "separately by the canonical TVS result."
    )

    @staticmethod
    def _default_verification_method(
        claim_type: ClaimType,
        profile: EvidenceRequirementProfile,
    ) -> VerificationMethod:
        rules = (
            "evaluate_claim_specific_evidence_sufficiency",
            "evaluate_authority",
            "evaluate_independence_and_dependency",
            "evaluate_coverage",
            "evaluate_freshness",
            "evaluate_reconciliation_state",
        )

        if claim_type in {
            ClaimType.TRADING,
            ClaimType.RISK,
            ClaimType.FINANCIAL,
        }:
            rules += (
                "reconcile_representation_against_source_evidence",
            )

        return VerificationMethod(
            engine="TVS_V2",
            version="2.0",
            rules=rules,
            required_reconciliations=tuple(
                item.evidence_type
                for item in profile.required_requirements
                if item.reconciliation_required
            ),
            representation_reality_test=(
                claim_type
                in {
                    ClaimType.IDENTITY,
                    ClaimType.INFRASTRUCTURE,
                    ClaimType.FINANCIAL,
                    ClaimType.TRADING,
                    ClaimType.RISK,
                    ClaimType.GOVERNANCE,
                    ClaimType.INTEGRITY,
                }
            ),
            notes=ClaimContextBuilder._DEFAULT_VERIFICATION_METHOD_NOTES,
        )

    @staticmethod
    @staticmethod
    def from_existing_claim(
        claim: CanonicalClaim,
    ) -> ClaimContext:
        """Build the canonical materialization context from a saved claim.

        Persisted canonical claims carry the complete authoring specification.
        Older/compatibility claim representations may omit optional authoring
        fields such as ``authority_model``, ``evidence_requirements``,
        ``sufficiency_rules``, ``consumers`` or ``reliability_policy``. Those
        omissions are handled by the same canonical builder defaults used for
        new claims; no authority evidence or verification outcome is inferred.

        An explicitly persisted authority model is still normalized first so
        custom user-authored authority requirements and legacy applicability
        semantics remain intact.
        """
        specification = claim.specification
        claim_type = getattr(specification, "claim_type", None)
        if claim_type is None:
            raise ValueError("Existing claim specification requires a claim_type.")

        evidence_requirements = getattr(
            specification,
            "evidence_requirements",
            None,
        )
        sufficiency_rules = getattr(
            specification,
            "sufficiency_rules",
            None,
        )
        authority_model = getattr(
            specification,
            "authority_model",
            None,
        )

        # ``None`` means the legacy representation did not persist an explicit
        # authority model. Passing None deliberately invokes ClaimContextBuilder's
        # existing canonical claim-type default; it does not assert that authority
        # has been evidenced or established.
        normalized_existing_authority = (
            ClaimContextBuilder.normalize_existing_authority(
                claim_type,
                authority_model,
                evidence_requirements,
                sufficiency_rules,
            )
            if authority_model is not None
            else None
        )

        context = ClaimContextBuilder().build(
            claim_type=claim_type,
            scope=getattr(specification, "scope", None),
            authority=normalized_existing_authority,
            consumers=getattr(specification, "consumers", None),
            reliability=getattr(specification, "reliability_policy", None),
        )

        # Use normalized values produced by the canonical builder rather than
        # re-inserting raw persisted vectors. In particular, legacy Transparency
        # claims may persist UNESTABLISHED authority even though their current
        # Plane-A contract has no required authority.
        normalized_authority = context.requested_authority
        normalized_scope = context.requested_scope
        normalized_consumers = context.requested_consumers
        normalized_reliability = context.requested_reliability
        normalized_sufficiency = context.sufficiency_rules
        normalized_materiality = context.materiality_context
        normalized_freshness = context.freshness_revalidation
        normalized_verification = context.verification_method
        identity = getattr(specification, "identity", None)

        return ClaimContext(
            claim_type=context.claim_type,
            layer=context.layer,
            pillar_number=context.pillar_number,
            claim_type_profile=ClaimTypeProfile(
                definition=context.claim_type_profile.definition,
                evidence_requirements=normalize_lifecycle_requirement_profile(
                    evidence_requirements or context.evidence_requirements
                ),
            ),
            requested_scope=normalized_scope,
            requested_authority=normalized_authority,
            requested_consumers=normalized_consumers,
            requested_reliability=normalized_reliability,
            sufficiency_rules=normalized_sufficiency,
            materiality_context=normalized_materiality,
            freshness_revalidation=normalized_freshness,
            verification_method=normalized_verification,
            output_profile=build_claim_output_profile(claim_type),
            metadata={
                "claim_id": getattr(identity, "claim_id", None),
                "version_number": getattr(identity, "version_number", None),
                "authority_normalized": (
                    normalized_authority.status.value
                    if hasattr(normalized_authority.status, "value")
                    else str(normalized_authority.status)
                ),
            },
        )



def validate_claim_scope(
    scope: ClaimScope,
) -> None:
    """
    Validate scope as a deterministic claim boundary.

    Scope is a definition contract; this function does not query providers.
    """

    if (
        scope.period_start
        and scope.period_end
        and scope.period_start > scope.period_end
    ):
        raise ValueError(
            "Claim scope period_start cannot be after period_end."
        )

    if (
        scope.resolution_status
        is ScopeResolutionStatus.CONFLICTED
    ):
        raise ValueError(
            "Claim scope is conflicted."
        )

    if (
        scope.resolution_status
        is ScopeResolutionStatus.UNSATISFIABLE
    ):
        raise ValueError(
            "Claim scope is unsatisfiable."
        )

    source_environment_boundaries = tuple(
        boundary
        for boundary in scope.boundaries
        if boundary.boundary_type is ScopeBoundaryType.SOURCE_ENVIRONMENT
    )
    if len(source_environment_boundaries) > 1:
        raise ValueError(
            "Claim scope may declare only one SOURCE_ENVIRONMENT boundary. "
            "Combine explicitly permitted environments into one boundary."
        )

    account_identity_boundaries = tuple(
        boundary
        for boundary in scope.boundaries
        if boundary.boundary_type is ScopeBoundaryType.ACCOUNT
    )
    if len(account_identity_boundaries) > 1:
        raise ValueError("Claim scope may declare only one ACCOUNT canonical-identity boundary.")
    for boundary in account_identity_boundaries:
        if not isinstance(boundary.mode, ScopeInclusionMode):
            raise ValueError("ACCOUNT boundary mode must be INCLUDE or EXCLUDE.")
        canonical_account_values = tuple(
            str(value).strip()
            for value in (boundary.values or ())
            if str(value).strip()
        )
        if len(set(canonical_account_values)) != len(canonical_account_values):
            raise ValueError("ACCOUNT boundary contains duplicate canonical workspace Account IDs.")

    institutional_connection_boundaries = tuple(
        boundary
        for boundary in scope.boundaries
        if boundary.boundary_type is ScopeBoundaryType.INSTITUTIONAL_SOURCE_CONNECTION
    )
    if len(institutional_connection_boundaries) > 1:
        raise ValueError(
            "Claim scope may declare only one INSTITUTIONAL_SOURCE_CONNECTION boundary."
        )
    for boundary in institutional_connection_boundaries:
        source_connection_values = tuple(
            str(value).strip()
            for value in (boundary.values or ())
            if str(value).strip()
        )
        if len(set(source_connection_values)) != len(source_connection_values):
            raise ValueError(
                "INSTITUTIONAL_SOURCE_CONNECTION boundary contains duplicate values."
            )

    for boundary in scope.boundaries:
        if not boundary.values:
            raise ValueError(
                f"Scope boundary {boundary.boundary_type.value} "
                "requires at least one value."
            )

        if (
            boundary.boundary_type is ScopeBoundaryType.PERIOD
            and len(boundary.values) not in {1, 2}
        ):
            raise ValueError(
                "Period scope boundary must contain one or two values."
            )

        if boundary.boundary_type is ScopeBoundaryType.SOURCE_ENVIRONMENT:
            if not isinstance(boundary.mode, ScopeInclusionMode):
                raise ValueError(
                    "SOURCE_ENVIRONMENT boundary mode must be INCLUDE or EXCLUDE."
                )
            normalized = tuple(
                normalize_source_environment_scope(value)
                for value in boundary.values
            )
            if len(set(normalized)) != len(normalized):
                raise ValueError(
                    "SOURCE_ENVIRONMENT boundary contains duplicate canonical values."
                )


def validate_authority_model(
    authority: AuthorityModel,
) -> None:
    """
    Validate the explicit authority vector.

    Authority is contextual and does not imply a universal hierarchy.
    """

    if (
        authority.status is AuthorityStatus.CONFLICTED
        and not authority.limitations
    ):
        raise ValueError(
            "Conflicted authority must carry explicit limitations."
        )

    if (
        authority.independent_authority_required
        and authority.independent_basis_count == 0
        and authority.status is not AuthorityStatus.NOT_REQUIRED
    ):
        raise ValueError(
            "Independent authority is required but no independent authority "
            "basis is declared."
        )

    for basis in authority.authority_bases:
        if not basis.basis and not basis.source_id:
            raise ValueError(
                "Each authority basis requires a basis or source_id."
            )

        if (
            basis.effective_from
            and basis.effective_to
            and basis.effective_from > basis.effective_to
        ):
            raise ValueError(
                "Authority basis effective_from cannot be after effective_to."
            )

        if basis.authority_weight <= 0:
            raise ValueError(
                "Authority basis weight must be positive."
            )

    if (
        authority.effective_period_start
        and authority.effective_period_end
        and authority.effective_period_start
        > authority.effective_period_end
    ):
        raise ValueError(
            "Authority effective period is invalid."
        )


def resolve_scope_status(
    scope: ClaimScope,
    *,
    required_boundaries: tuple[ScopeBoundaryType, ...] = (),
) -> ScopeResolutionStatus:
    validate_claim_scope(scope)

    declared = {
        boundary.boundary_type
        for boundary in scope.boundaries
    }

    if scope.period_start or scope.period_end:
        declared.add(ScopeBoundaryType.PERIOD)

    if scope.entity_ids:
        declared.add(ScopeBoundaryType.ENTITY)

    if scope.account_ids:
        declared.add(ScopeBoundaryType.ACCOUNT)

    if scope.member_ids:
        declared.add(ScopeBoundaryType.MEMBER)

    if scope.symbols or scope.asset_classes:
        declared.add(ScopeBoundaryType.ASSET)

    if scope.strategies:
        declared.add(ScopeBoundaryType.STRATEGY)

    if scope.currencies:
        declared.add(ScopeBoundaryType.CURRENCY)

    if scope.jurisdictions:
        declared.add(ScopeBoundaryType.JURISDICTION)

    if scope.source_ids or any(
        boundary.boundary_type is ScopeBoundaryType.INSTITUTIONAL_SOURCE_CONNECTION
        for boundary in scope.boundaries
    ):
        declared.add(ScopeBoundaryType.SOURCE)

    missing = set(required_boundaries) - declared

    if missing:
        return ScopeResolutionStatus.PARTIAL

    if not declared:
        return ScopeResolutionStatus.UNSET

    return ScopeResolutionStatus.DEFINED


def resolve_authority_status(
    authority: AuthorityModel,
    *,
    required: bool | None = None,
) -> AuthorityStatus:
    """Resolve observed authority status without inferring applicability from vocabulary.

    Callers with the claim's requirement profile pass the result of the shared
    requirement-policy evaluator. Without that context, a conditional template is
    not treated as a mandatory gate.
    """
    validate_authority_model(authority)
    if authority.status in {
        AuthorityStatus.CONFLICTED,
        AuthorityStatus.PARTIAL,
        AuthorityStatus.ESTABLISHED,
    }:
        return authority.status

    if required is None:
        mode = getattr(authority, "applicability", None)
        mode = getattr(mode, "value", mode)
        normalized_mode = str(mode or "").upper()
        if normalized_mode == AuthorityApplicability.UNRESOLVED.value:
            return AuthorityStatus.UNESTABLISHED
        if normalized_mode == AuthorityApplicability.REQUIRED.value:
            required = True
        elif normalized_mode in {
            AuthorityApplicability.CONDITIONAL.value,
            AuthorityApplicability.NOT_REQUIRED.value,
        }:
            required = False
        else:
            # Backward compatibility: before applicability was introduced,
            # AuthorityStatus.REQUIRED represented an explicit obligation.
            # Do not infer a requirement merely from template vocabulary.
            required = authority.status is AuthorityStatus.REQUIRED

    if not required:
        return AuthorityStatus.NOT_REQUIRED
    if authority.has_authority_basis:
        return AuthorityStatus.ESTABLISHED
    return AuthorityStatus.UNESTABLISHED


def validate_claim_context(
    context: ClaimContext,
) -> None:
    definition = PILLAR_DEFINITIONS[context.claim_type]

    if definition.layer != context.layer:
        raise ValueError(
            "Claim layer does not match canonical pillar definition."
        )

    if definition.number != context.pillar_number:
        raise ValueError(
            "Claim pillar number does not match canonical definition."
        )

    validate_claim_scope(
        context.requested_scope
    )
    validate_authority_model(
        context.requested_authority
    )

    profile = context.evidence_requirements

    if not profile.requirements:
        raise ValueError(
            "Every UCS V2 claim type requires a canonical evidence profile."
        )

    if (
        len(context.output_profile.chapter_composition.chapters)
        != 12
    ):
        raise ValueError(
            "Every UCS V2 claim must expose the 12-chapter universal composition."
        )

    if (
        context.sufficiency_rules.minimum_required_items
        > len(profile.required_requirements)
    ):
        raise ValueError(
            "Sufficiency rule requires more evidence items than the profile."
        )

    if not (
        0.0
        < context.sufficiency_rules.minimum_required_coverage_ratio
        <= 1.0
    ):
        raise ValueError(
            "minimum_required_coverage_ratio must be > 0 and <= 1."
        )

    if context.sufficiency_rules.minimum_independent_sources < 0:
        raise ValueError(
            "minimum_independent_sources must be >= 0."
        )

    required_requirements = profile.required_requirements
    is_due_diligence = context.claim_type is ClaimType.DUE_DILIGENCE
    expected_independent_sources = (
        0
        if is_due_diligence
        else max(
            (
                requirement.min_independent_sources
                for requirement in required_requirements
            ),
            default=0,
        )
    )
    expected_authority_requirement = any(
        requirement.authority is AuthorityRequirement.REQUIRED
        for requirement in required_requirements
    )

    if (
        context.sufficiency_rules.minimum_independent_sources
        != expected_independent_sources
    ):
        raise ValueError(
            "Sufficiency independent-source requirement must be derived from "
            "the canonical evidence requirement profile."
        )

    if (
        context.sufficiency_rules.require_authority
        != expected_authority_requirement
    ):
        raise ValueError(
            "Sufficiency authority requirement must be derived from the "
            "canonical evidence requirement profile."
        )

    expected_reconciliation_requirement = (
        False
        if is_due_diligence
        else any(
            requirement.reconciliation_required
            for requirement in required_requirements
        )
    )
    if context.sufficiency_rules.require_reconciliation != expected_reconciliation_requirement:
        raise ValueError(
            "Sufficiency reconciliation requirement must follow the canonical "
            "lifecycle policy for the claim type."
        )

    if not context.verification_method.engine:
        raise ValueError(
            "A canonical verification engine must be declared."
        )

    acquisition_vocab = {
        evidence_type
        for types in ENGINE_EVIDENCE_TYPES.values()
        for evidence_type in types
    }
    # The claim matrix may deliberately declare a semantic evidence class even
    # when no single acquisition engine owns that class directly (for example
    # DEAL or a provider report surface). Validation accepts the frozen semantic
    # vocabulary without asserting producer ownership.
    acquisition_vocab.update(
        semantic_type
        for raw_type in EVIDENCE_TYPE_SEMANTIC_MAP
        for semantic_type in semantic_types_for_evidence_type(raw_type)
    )
    acquisition_vocab.update(
        semantic_type
        for semantic_types in INSTITUTIONAL_RECORD_TYPE_SEMANTIC_MAP.values()
        for semantic_type in semantic_types
    )

    # Governance audit_event remains a special source-originated acquisition
    # contract. Application-generated audit ledger events must not be promoted
    # to provider evidence simply because they share the same semantic label.
    conditional_source_originated_acquisition_vocab = {"audit_event"}

    for requirement in profile.requirements:
        evidence_type = str(requirement.evidence_type).strip().lower()

        # Raw Evidence Explorer/provider labels must never become separate
        # Plane-A claim requirements when they normalize into another semantic
        # class. Example: DEAL is a registered raw class that contributes to
        # canonical EXECUTION; it is not a second claim requirement.
        primary_semantic = primary_semantic_evidence_type(evidence_type)
        # The Financial matrix intentionally retains native directional funding
        # records as non-blocking supporting requirements. Their DEPOSIT /
        # WITHDRAWAL source labels feed financial analytics independently from
        # the broader cash_transfer / funding_event semantic buckets. Keep this
        # exception exact: other claims must not promote raw aliases to requirements.
        is_native_financial_funding_requirement = (
            context.claim_type is ClaimType.FINANCIAL
            and evidence_type in {"deposit", "withdrawal"}
            and requirement.origin is EvidenceOrigin.ACQUISITION
            and getattr(requirement.level, "value", requirement.level) == "SUPPORTING"
            and getattr(requirement.role, "value", requirement.role) == "SUPPORTING"
        )
        if (
            not is_native_financial_funding_requirement
            and primary_semantic
            and primary_semantic != evidence_type
            and evidence_type in {
                str(raw).strip().lower()
                for raw in EVIDENCE_TYPE_SEMANTIC_MAP
            }
        ):
            raise ValueError(
                "Raw/provider evidence alias cannot be a standalone claim "
                f"requirement: {requirement.evidence_type!r}; use "
                f"{primary_semantic!r}."
            )

        if requirement.origin is EvidenceOrigin.ACQUISITION:
            declared_by_engine = bool(requirement.source_engines)
            known_engine_type = evidence_type in acquisition_vocab
            known_conditional_source_type = (
                evidence_type in conditional_source_originated_acquisition_vocab
                and bool(requirement.conditional_required)
                and declared_by_engine
            )

            if not known_engine_type and not known_conditional_source_type:
                raise ValueError(
                    f"Unknown acquisition evidence type: "
                    f"{requirement.evidence_type!r}."
                )

        if (
            requirement.origin is not EvidenceOrigin.ACQUISITION
            and requirement.evidence_type not in DERIVED_EVIDENCE_TYPES
        ):
            raise ValueError(
                f"Unknown derived evidence type: "
                f"{requirement.evidence_type!r}."
            )


def evaluate_evidence_readiness(
    context: ClaimContext,
    *,
    evidence_state: EvidenceState,
    coverage_ratio: float,
    independent_source_count: int,
    authority_established: bool,
    reconciled: bool,
    conflicts_present: bool = False,
    unknown_required: bool = False,
    unobservable_required: bool = False,
    stale_required: bool = False,
) -> dict[str, Any]:
    rule = context.sufficiency_rules
    blockers: list[str] = []
    limitations: list[str] = []

    if coverage_ratio < rule.minimum_required_coverage_ratio:
        blockers.append(
            "required_evidence_coverage_below_threshold"
        )

    if independent_source_count < rule.minimum_independent_sources:
        blockers.append(
            "insufficient_independent_sources"
        )

    authority_decision = resolve_authority_requirement(
        context.requested_authority,
        context.evidence_requirements,
        rule,
    )
    if authority_decision.required is True and not authority_established:
        blockers.append("required_authority_not_established")
    elif authority_decision.required is None:
        blockers.append("authority_requirement_policy_unresolved")

    if rule.require_reconciliation and not reconciled:
        blockers.append(
            "required_reconciliation_not_complete"
        )

    if conflicts_present and rule.block_on_conflict:
        blockers.append(
            "unresolved_evidence_conflict"
        )

    if unknown_required and rule.block_on_unknown:
        blockers.append(
            "required_evidence_state_unknown"
        )

    if unobservable_required and rule.block_on_unobservable_required:
        blockers.append(
            "required_evidence_unobservable"
        )

    if stale_required and rule.block_on_stale_required:
        blockers.append(
            "required_evidence_stale"
        )

    if blockers:
        outcome = (
            SufficiencyOutcome.INCONCLUSIVE
            if (
                conflicts_present
                or unknown_required
                or unobservable_required
            )
            else SufficiencyOutcome.INSUFFICIENT
        )
        return {
            "sufficiency": outcome,
            "evidence_state": evidence_state,
            "coverage_ratio": coverage_ratio,
            "independent_source_count": independent_source_count,
            "authority_established": authority_established,
            "reconciled": reconciled,
            "conflicts_present": conflicts_present,
            "unknown_required": unknown_required,
            "unobservable_required": unobservable_required,
            "stale_required": stale_required,
            "limitations": tuple(limitations),
            "blocking_reasons": tuple(blockers),
        }

    if coverage_ratio < 1.0:
        limitations.append("Evidence coverage is partial.")

    if stale_required:
        limitations.append(
            "One or more required evidence objects are stale."
        )

    if not reconciled:
        limitations.append(
            "Reconciliation is incomplete."
        )

    if limitations and rule.allow_conditional:
        outcome = SufficiencyOutcome.CONDITIONAL
    elif (
        evidence_state is EvidenceState.PARTIAL
        and rule.allow_partial
    ):
        outcome = SufficiencyOutcome.PARTIAL
    else:
        outcome = rule.required_outcome

    return {
        "sufficiency": outcome,
        "evidence_state": evidence_state,
        "coverage_ratio": coverage_ratio,
        "independent_source_count": independent_source_count,
        "authority_established": authority_established,
        "reconciled": reconciled,
        "conflicts_present": conflicts_present,
        "unknown_required": unknown_required,
        "unobservable_required": unobservable_required,
        "stale_required": stale_required,
        "limitations": tuple(limitations),
        "blocking_reasons": tuple(),
    }


__all__ = [
    "CanonicalClaimInputs",
    "ClaimContext",
    "ClaimContextBuilder",
    "_default_authority",
    "build_claim_composition",
    "build_claim_output_profile",
    "CanonicalClaimInputs",
    "evaluate_evidence_readiness",
    "resolve_authority_status",
    "resolve_scope_status",
    "validate_authority_model",
    "validate_claim_context",
    "validate_claim_scope",
]
