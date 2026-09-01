
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Mapping

from .models import (
    AuthorityBasis,
    AuthorityModel,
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
    ScopeResolutionStatus,
    ClaimType,
    ClaimTypeProfile,
    DERIVED_EVIDENCE_TYPES,
    ENGINE_EVIDENCE_TYPES,
    EvidenceOrigin,
    EvidenceRequirementProfile,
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
        _f("issuer", "Issuer", CompositionValueSourceValueSource.UCS if False else CompositionValueSource.UCS),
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
        in {"STALE", "EXPIRED"}
    )

    revalidation_required = (
        stale
        or bool(canonical_inputs.evidence.conflicts)
        or bool(canonical_inputs.evidence.missing_required)
    )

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
            methodology_version="UCS-V2-3",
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
            authority or AuthorityModel()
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
        normalized_materiality = (
            materiality_context
            or self._default_materiality(
                claim_type
            )
        )
        normalized_freshness = (
            freshness_revalidation
            or self._default_freshness(
                claim_type
            )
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
    def _normalize_authority(
        authority: AuthorityModel,
    ) -> AuthorityModel:
        """
        Normalize authority status from the explicit canonical authority
        vector without creating authority evidence or source records.
        """
        validate_authority_model(authority)

        if authority.status in {
            AuthorityStatus.NOT_REQUIRED,
            AuthorityStatus.REQUIRED,
        }:
            return replace(
                authority,
                status=resolve_authority_status(authority),
            )

        return authority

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
        return SufficiencyRule(
            minimum_required_items=len(
                profile.required_requirements
            ),
            minimum_required_coverage_ratio=1.0,
            minimum_independent_sources=max(
                (
                    requirement.min_independent_sources
                    for requirement in profile.required_requirements
                ),
                default=1,
            ),
            require_authority=True,
            require_reconciliation=any(
                item.reconciliation_required
                for item in profile.required_requirements
            ),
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

    @staticmethod
    def _default_materiality(
        claim_type: ClaimType,
    ) -> MaterialityContext:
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
            default_level=MaterialityLevel.MODERATE,
            threshold_policy="CLAIM_SPECIFIC",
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
            expected_freshness_seconds=86400 if sensitive else None,
            evidence_age_limit_seconds=604800 if sensitive else None,
            change_sensitive=sensitive,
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
        )

    @staticmethod
    def from_existing_claim(
        claim: CanonicalClaim,
    ) -> ClaimContext:
        specification = claim.specification
        context = ClaimContextBuilder().build(
            claim_type=specification.claim_type,
            scope=specification.scope,
            authority=specification.authority_model,
            consumers=specification.consumers,
            reliability=specification.reliability_policy,
        )

        return ClaimContext(
            claim_type=context.claim_type,
            layer=context.layer,
            pillar_number=context.pillar_number,
            claim_type_profile=ClaimTypeProfile(
                definition=context.claim_type_profile.definition,
                evidence_requirements=(
                    specification.evidence_requirements
                    or context.evidence_requirements
                ),
            ),
            requested_scope=specification.scope,
            requested_authority=specification.authority_model,
            requested_consumers=specification.consumers,
            requested_reliability=specification.reliability_policy,
            sufficiency_rules=specification.sufficiency_rules,
            materiality_context=specification.materiality_context,
            freshness_revalidation=specification.freshness_revalidation,
            verification_method=specification.verification_method,
            output_profile=build_claim_output_profile(
                specification.claim_type
            ),
            metadata={
                "claim_id": specification.identity.claim_id,
                "version_number": specification.identity.version_number,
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

    if scope.source_ids:
        declared.add(ScopeBoundaryType.SOURCE)

    missing = set(required_boundaries) - declared

    if missing:
        return ScopeResolutionStatus.PARTIAL

    if not declared:
        return ScopeResolutionStatus.UNSET

    return ScopeResolutionStatus.DEFINED


def resolve_authority_status(
    authority: AuthorityModel,
) -> AuthorityStatus:
    validate_authority_model(authority)

    if authority.status not in {
        AuthorityStatus.NOT_REQUIRED,
        AuthorityStatus.REQUIRED,
    }:
        return authority.status

    if not authority.required_authority_types and not authority.required_authority_classes:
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

    if context.sufficiency_rules.minimum_independent_sources <= 0:
        raise ValueError(
            "minimum_independent_sources must be positive."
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

    for requirement in profile.requirements:
        if (
            requirement.origin is EvidenceOrigin.ACQUISITION
            and requirement.evidence_type not in acquisition_vocab
        ):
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

    if rule.require_authority and not authority_established:
        blockers.append(
            "required_authority_not_established"
        )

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
