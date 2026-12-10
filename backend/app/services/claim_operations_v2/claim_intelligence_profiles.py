from __future__ import annotations

"""Canonical claim-intelligence profiles for Claim Operations V2.

These profiles do not calculate metrics or verification. They declare which
claim-specific analytical families, finding signals, temporal trust drivers,
and public-trust fields are appropriate for each of the 12 canonical claim
classes. The owning engines still produce the actual values.
"""

from dataclasses import dataclass, replace
from typing import Any

from .claim_intelligence_contract import DecisionDimensionSpec
from .claim_type_questions import CANONICAL_QUESTIONS_BY_CLAIM_TYPE


@dataclass(frozen=True, slots=True)
class ClaimIntelligenceContract:
    """Canonical Plane-A contract for bounded claim-level intelligence.

    The contract declares what the shared Claim Intelligence engine may
    interpret for a claim type. It never becomes the owner of calculations,
    verification, temporal monitoring, Trust Intelligence or IIS decisions.
    """

    contract_version: str
    claim_type: str
    analytics_families: tuple[str, ...]
    relationship_families: tuple[str, ...]
    finding_signals: tuple[str, ...]
    materiality_dimensions: tuple[str, ...]
    trust_drivers: tuple[str, ...]
    revalidation_triggers: tuple[str, ...]
    public_fields: tuple[str, ...]
    public_disclosure_rules: tuple[str, ...]
    interpretation_rules: tuple[str, ...]
    decision_dimensions: tuple[DecisionDimensionSpec, ...] = ()
    reliance_signals: tuple[str, ...] = ()
    canonical_question: str = ""


@dataclass(frozen=True, slots=True)
class ClaimIntelligenceProfile:
    """Claim-type seed taxonomy retained for backwards compatibility."""

    claim_type: str
    analytics_families: tuple[str, ...]
    elite_relationships: tuple[str, ...]
    finding_signals: tuple[str, ...]
    trust_drivers: tuple[str, ...]
    revalidation_triggers: tuple[str, ...]
    public_fields: tuple[str, ...]
    emerging_edge: str
    mature_edge: str
    decision_dimensions: tuple[DecisionDimensionSpec, ...] = ()
    reliance_signals: tuple[str, ...] = ()

    @property
    def canonical_question(self) -> str:
        return CANONICAL_QUESTIONS_BY_CLAIM_TYPE.get(self.claim_type, "")

    @property
    def relationship_types(self) -> tuple[str, ...]:
        """Canonical relationship-family names exposed to the shared engine."""
        return self.elite_relationships

    @property
    def contract(self) -> ClaimIntelligenceContract:
        return ClaimIntelligenceContract(
            contract_version="4.4",
            claim_type=self.claim_type,
            analytics_families=self.analytics_families,
            relationship_families=self.elite_relationships,
            finding_signals=self.finding_signals,
            materiality_dimensions=(
                "EVIDENCE_SUFFICIENCY",
                "ANALYTICAL_SUPPORT",
                "VERIFICATION_IMPACT",
                "DECISION_IMPACT",
            ),
            trust_drivers=self.trust_drivers,
            revalidation_triggers=self.revalidation_triggers,
            public_fields=self.public_fields,
            public_disclosure_rules=(
                "LIFECYCLE",
                "VISIBILITY",
                "DISCLOSURE_CLASS",
                "VERIFICATION_LIMITATIONS",
                "REVALIDATION_STATE",
            ),
            interpretation_rules=self.finding_signals,
            decision_dimensions=self.decision_dimensions,
            reliance_signals=self.reliance_signals,
            canonical_question=self.canonical_question,
        )



PROFILES: dict[str, ClaimIntelligenceProfile] = {
    "IDENTITY": ClaimIntelligenceProfile(
        claim_type="IDENTITY",
        analytics_families=(
            "entity_identity",
            "account_identity",
            "ownership_and_representation",
            "authority_context",
            "identity_continuity",
        ),
        elite_relationships=(
            "entity↔account",
            "account↔provider",
            "ownership↔authority",
            "representation↔claim_scope",
        ),
        finding_signals=(
            "identity_mismatch",
            "ownership_gap",
            "representation_gap",
            "authority_gap",
            "identity_change",
        ),
        trust_drivers=(
            "identity_continuity",
            "representation_integrity",
            "authority_quality",
            "source_agreement",
        ),
        revalidation_triggers=(
            "ownership_change",
            "representative_change",
            "account_change",
            "provider_change",
            "identity_evidence_change",
        ),
        public_fields=(
            "claim_scope",
            "represented_entity",
            "verified_identity_state",
            "verification_period",
            "limitations",
            "certificate",
        ),
        emerging_edge="Make identity/account representation inspectable from provider and controlled identity evidence.",
        mature_edge="Reconcile entity, vehicle, account and provider representations across institutional systems.",
    ),
    "INFRASTRUCTURE": ClaimIntelligenceProfile(
        claim_type="INFRASTRUCTURE",
        analytics_families=(
            "connectivity",
            "availability",
            "authentication",
            "synchronization",
            "operational_continuity",
        ),
        elite_relationships=(
            "gateway↔session",
            "authentication↔connection",
            "provider↔synchronization",
            "incident↔evidence_continuity",
        ),
        finding_signals=(
            "connectivity_break",
            "authentication_failure",
            "synchronization_gap",
            "availability_degradation",
            "operational_incident",
        ),
        trust_drivers=(
            "operational_continuity",
            "source_availability",
            "synchronization_quality",
            "authentication_state",
        ),
        revalidation_triggers=(
            "provider_change",
            "endpoint_change",
            "gateway_change",
            "authentication_change",
            "incident",
        ),
        public_fields=(
            "operational_scope",
            "verified_environment_state",
            "coverage_period",
            "availability_limitations",
            "certificate",
        ),
        emerging_edge="Show whether the operating environment remained connected and observable.",
        mature_edge="Reconcile infrastructure state across gateways, endpoints, sessions and institutional event channels.",
    ),
    "FINANCIAL": ClaimIntelligenceProfile(
        claim_type="FINANCIAL",
        analytics_families=(
            "cash_and_balance",
            "capital_flows",
            "settlement",
            "custody",
            "financing_and_collateral",
        ),
        elite_relationships=(
            "cash↔capital_flow",
            "funding↔balance",
            "custody↔settlement",
            "collateral↔financing",
            "reported_state↔source_statement",
        ),
        finding_signals=(
            "balance_discontinuity",
            "unexplained_cash_flow",
            "settlement_break",
            "custody_mismatch",
            "funding_variance",
        ),
        trust_drivers=(
            "capital_continuity",
            "balance_reproducibility",
            "settlement_integrity",
            "custody_agreement",
        ),
        revalidation_triggers=(
            "material_funding_event",
            "withdrawal_or_deposit_change",
            "custodian_change",
            "statement_change",
            "balance_reconciliation_break",
        ),
        public_fields=(
            "financial_scope",
            "verified_balance_state",
            "capital_scope",
            "coverage_period",
            "limitations",
            "certificate",
        ),
        emerging_edge="Help establish capital continuity and explain cash movements from available financial evidence.",
        mature_edge="Reconcile manager, administrator, custodian, bank and treasury representations without replacing them.",
    ),
    "TRADING": ClaimIntelligenceProfile(
        claim_type="TRADING",
        analytics_families=(
            "trade_outcomes",
            "order_behaviour",
            "execution_quality",
            "position_management",
            "market_and_pricing",
            "performance_attribution",
            "representation_reconciliation",
        ),
        elite_relationships=(
            "order→execution",
            "execution→position",
            "position→performance",
            "execution→market_price",
            "reported_performance↔source_records",
        ),
        finding_signals=(
            "performance_reproduction_gap",
            "execution_representation_gap",
            "position_reconciliation_break",
            "pricing_anomaly",
            "trade_completeness_gap",
        ),
        trust_drivers=(
            "performance_reproducibility",
            "execution_integrity",
            "position_continuity",
            "source_agreement",
        ),
        revalidation_triggers=(
            "provider_change",
            "account_change",
            "strategy_change",
            "material_performance_change",
            "reconciliation_break",
        ),
        public_fields=(
            "verified_scope",
            "verified_period",
            "performance_summary",
            "evidence_classes",
            "verification_limitations",
            "certificate",
        ),
        emerging_edge="Provide a bounded, reproducible trading record from provider evidence.",
        mature_edge="Reconcile order, execution, position, portfolio, broker and administrator representations across systems.",
    ),
    "RISK": ClaimIntelligenceProfile(
        claim_type="RISK",
        analytics_families=(
            "exposure",
            "leverage",
            "margin",
            "concentration",
            "drawdown_and_stress",
            "position_sizing",
            "risk_state_continuity",
        ),
        elite_relationships=(
            "drawdown↔leverage",
            "drawdown↔margin",
            "exposure↔concentration",
            "position_size↔risk_state",
            "risk_state↔execution",
        ),
        finding_signals=(
            "drawdown_deterioration",
            "exposure_concentration",
            "exposure_concentration_observed",
            "leverage_excess",
            "margin_stress",
            "margin_stress_observed",
            "position_sizing_exception",
            "liquidity_spread_observed",
            "drawdown_recovery_delay",
            "account_operating_state_variation",
            "risk_state_discontinuity",
            "risk_data_continuity_gap",
            "material_reconciliation_exception",
        ),
        trust_drivers=(
            "risk_state_continuity",
            "control_observability",
            "risk_metric_reproducibility",
            "material_event_response",
        ),
        revalidation_triggers=(
            "material_drawdown",
            "leverage_change",
            "margin_change",
            "liquidity_deterioration",
            "concentration_change",
            "risk_limit_change",
        ),
        public_fields=(
            "risk_scope",
            "verified_risk_state",
            "key_risk_dimensions",
            "coverage_period",
            "limitations",
            "certificate",
        ),
        emerging_edge="Make actual observed risk discipline visible from broker/platform evidence.",
        mature_edge="Connect risk state to execution, positions, limits, margin, liquidity and cross-system representations.",
    ),
    "GOVERNANCE": ClaimIntelligenceProfile(
        claim_type="GOVERNANCE",
        analytics_families=(
            "control_perimeter",
            "review_and_approval",
            "policy_to_activity",
            "audit_traceability",
            "governance_evidence_coverage",
        ),
        elite_relationships=(
            "policy↔control",
            "control↔activity",
            "approval↔decision",
            "audit_event↔source_activity",
        ),
        finding_signals=(
            "control_gap",
            "approval_gap",
            "policy_activity_mismatch",
            "audit_trace_gap",
            "control_coverage_gap",
        ),
        trust_drivers=(
            "control_observability",
            "approval_integrity",
            "auditability",
            "policy_alignment",
        ),
        revalidation_triggers=(
            "policy_change",
            "approval_change",
            "control_change",
            "review_event",
            "material_audit_event",
        ),
        public_fields=(
            "governance_scope",
            "verified_control_state",
            "review_status",
            "coverage_period",
            "limitations",
            "certificate",
        ),
        emerging_edge="Make core control and approval evidence inspectable without requiring a full GRC replacement.",
        mature_edge="Link control policies to institutional activity, approvals, audits and source-system events.",
    ),
    "DUE_DILIGENCE": ClaimIntelligenceProfile(
        claim_type="DUE_DILIGENCE",
        analytics_families=(
            "pillar_coverage",
            "evidence_readiness",
            "verification_readiness",
            "cross_pillar_consistency",
            "diligence_gap_analysis",
        ),
        elite_relationships=(
            "pillar↔evidence",
            "claim↔verification",
            "question↔evidence_requirement",
            "finding↔revalidation",
        ),
        finding_signals=(
            "diligence_gap",
            "cross_pillar_inconsistency",
            "missing_support",
            "limited_verification",
            "unresolved_variance",
        ),
        trust_drivers=(
            "pillar_coverage",
            "cross_pillar_consistency",
            "evidence_readiness",
            "verification_readiness",
        ),
        revalidation_triggers=(
            "material_pillar_change",
            "new_required_evidence",
            "verification_change",
            "material_finding",
        ),
        public_fields=(
            "diligence_scope",
            "readiness_state",
            "supported_pillars",
            "known_limitations",
            "certificate",
        ),
        emerging_edge="Turn a diligence request into a bounded evidence-readiness package.",
        mature_edge="Coordinate cross-system diligence evidence without replacing specialist diligence systems.",
    ),
    "TRANSPARENCY": ClaimIntelligenceProfile(
        claim_type="TRANSPARENCY",
        analytics_families=(
            "disclosure_completeness",
            "traceability",
            "source_visibility",
            "publication_lineage",
            "evidence_availability",
        ),
        elite_relationships=(
            "disclosure↔source",
            "report↔evidence",
            "publication↔verification",
            "claim↔scope",
        ),
        finding_signals=(
            "disclosure_gap",
            "traceability_gap",
            "source_opacity",
            "publication_mismatch",
        ),
        trust_drivers=(
            "disclosure_completeness",
            "traceability",
            "source_visibility",
            "publication_integrity",
        ),
        revalidation_triggers=(
            "disclosure_change",
            "publication_change",
            "source_change",
            "methodology_change",
        ),
        public_fields=(
            "disclosure_scope",
            "verified_disclosures",
            "traceability_state",
            "limitations",
            "certificate",
        ),
        emerging_edge="Make disclosure support and traceability inspectable rather than assumed.",
        mature_edge="Link public reporting packages back to authoritative institutional source representations.",
    ),
    "INTEGRITY": ClaimIntelligenceProfile(
        claim_type="INTEGRITY",
        analytics_families=(
            "provenance",
            "hash_integrity",
            "artifact_consistency",
            "evidence_conflict",
            "lineage_integrity",
        ),
        elite_relationships=(
            "artifact↔hash",
            "source↔provenance",
            "evidence↔lineage",
            "conflict↔adjudication",
        ),
        finding_signals=(
            "integrity_break",
            "hash_mismatch",
            "provenance_gap",
            "lineage_break",
            "evidence_conflict",
        ),
        trust_drivers=(
            "provenance_integrity",
            "artifact_integrity",
            "lineage_integrity",
            "conflict_state",
        ),
        revalidation_triggers=(
            "artifact_change",
            "hash_change",
            "provenance_change",
            "new_conflict",
        ),
        public_fields=(
            "integrity_scope",
            "integrity_state",
            "provenance_state",
            "limitations",
            "certificate",
        ),
        emerging_edge="Establish whether evidence artifacts retain traceable provenance and integrity.",
        mature_edge="Trace integrity across source, artifact, canonical evidence and downstream verification lineage.",
    ),
    "COMPLIANCE": ClaimIntelligenceProfile(
        claim_type="COMPLIANCE",
        analytics_families=(
            "identity_and_account_authorization",
            "jurisdiction_context",
            "control_evidence",
            "compliance_evidence_coverage",
            "policy_attestation_state",
        ),
        elite_relationships=(
            "account↔authorization",
            "entity↔jurisdiction",
            "policy↔evidence",
            "control↔activity",
        ),
        finding_signals=(
            "authorization_gap",
            "jurisdiction_gap",
            "compliance_evidence_gap",
            "control_exception",
            "attestation_gap",
        ),
        trust_drivers=(
            "authorization_continuity",
            "jurisdiction_consistency",
            "control_observability",
            "evidence_completeness",
        ),
        revalidation_triggers=(
            "jurisdiction_change",
            "authorization_change",
            "policy_change",
            "new_compliance_evidence",
            "material_control_event",
        ),
        public_fields=(
            "compliance_scope",
            "verified_compliance_state",
            "jurisdiction_scope",
            "limitations",
            "certificate",
        ),
        emerging_edge="Give emerging institutions a structured, evidence-backed compliance readiness context.",
        mature_edge="Connect authorization, jurisdiction, control and activity evidence across institutional systems.",
    ),
    "REPUTATION": ClaimIntelligenceProfile(
        claim_type="REPUTATION",
        analytics_families=(
            "review_coverage",
            "reference_coverage",
            "counterparty_context",
            "external_validation",
            "source_independence",
        ),
        elite_relationships=(
            "review↔source",
            "reference↔relationship",
            "counterparty↔claim",
            "external_validation↔identity",
        ),
        finding_signals=(
            "reference_gap",
            "source_dependence",
            "conflicting_reference",
            "external_validation_gap",
        ),
        trust_drivers=(
            "source_independence",
            "reference_quality",
            "external_corroboration",
            "reputation_continuity",
        ),
        revalidation_triggers=(
            "new_review",
            "counterparty_change",
            "reference_change",
            "adverse_external_event",
        ),
        public_fields=(
            "reputation_scope",
            "reference_state",
            "independent_source_state",
            "limitations",
            "certificate",
        ),
        emerging_edge="Structure references and external validation into an inspectable reputation evidence package.",
        mature_edge="Compare institutional references and counterparties while preserving source independence and provenance.",
    ),
    "TRUST_INTELLIGENCE": ClaimIntelligenceProfile(
        claim_type="TRUST_INTELLIGENCE",
        analytics_families=(
            "cross_pillar_state",
            "current_vs_historical_state",
            "material_change",
            "affected_claims",
            "revalidation_scope",
        ),
        elite_relationships=(
            "pillar↔pillar",
            "material_change↔affected_claim",
            "current_state↔historical_state",
            "finding↔revalidation",
        ),
        finding_signals=(
            "cross_pillar_inconsistency",
            "material_state_change",
            "trust_state_degradation",
            "trust_state_improvement",
            "revalidation_requirement",
        ),
        trust_drivers=(
            "cross_pillar_coverage",
            "current_state_confidence",
            "historical_continuity",
            "material_change_detection",
            "revalidation_scope",
        ),
        revalidation_triggers=(
            "material_pillar_change",
            "current_state_change",
            "historical_break",
            "new_conflict",
            "affected_claim_detected",
        ),
        public_fields=(
            "trust_contribution_scope",
            "current_trust_state",
            "historical_state",
            "material_change_state",
            "revalidation_state",
            "limitations",
        ),
        emerging_edge="Provide a structured cross-pillar current-state explanation without creating a universal trust score.",
        mature_edge="Synthesize current and historical claim states across specialized institutional systems and revalidation paths.",
    ),
}



# ---------------------------------------------------------------------------
# Claim-specific decision-intelligence vocabulary.
#
# The profile remains declarative: it says what matters for a claim type and
# what evidence/analytics may support that dimension. It never supplies a
# result. The shared CIL engine evaluates these dimensions against the actual
# claim context and materialized state.
# ---------------------------------------------------------------------------

def _d(
    key: str,
    title: str,
    *,
    intent_terms: tuple[str, ...] = (),
    evidence_types: tuple[str, ...] = (),
    analytics_terms: tuple[str, ...] = (),
    analytics_keys: tuple[str, ...] = (),
    evidence_capabilities: tuple[str, ...] = (),
    core: bool = False,
    requires_analytics: bool = False,
    requires_evidence: bool = True,
    full_support_requires_verification: bool = True,
    materiality_weight: str = "MODERATE",
    description: str = "",
) -> DecisionDimensionSpec:
    return DecisionDimensionSpec(
        key=key,
        title=title,
        intent_terms=intent_terms,
        evidence_types=tuple(item.upper() for item in evidence_types),
        analytics_terms=analytics_terms,
        analytics_keys=tuple(str(item).strip().lower() for item in analytics_keys if str(item).strip()),
        evidence_capabilities=tuple(str(item).strip() for item in evidence_capabilities if str(item).strip()),
        core=core,
        requires_analytics=requires_analytics,
        requires_evidence=requires_evidence,
        full_support_requires_verification=full_support_requires_verification,
        materiality_weight=materiality_weight,
        description=description,
    )


_DECISION_DIMENSIONS: dict[str, tuple[DecisionDimensionSpec, ...]] = {
    "IDENTITY": (
        _d("ENTITY_IDENTITY", "Entity identity", intent_terms=("identity", "entity", "who", "represented"), evidence_types=("USER", "ACCOUNT", "BROKER"), analytics_terms=("identity", "subjects", "accounts"), core=True),
        _d("OWNERSHIP", "Ownership / control representation", intent_terms=("ownership", "control", "owner", "representation"), evidence_types=("ACCOUNT", "USER", "AUTHENTICATION"), analytics_terms=("ownership", "account"), core=True, materiality_weight="HIGH"),
        _d("AUTHORITY", "Authority basis", intent_terms=("authority", "authorized", "mandate", "source authority"), evidence_types=("AUTHENTICATION", "BROKER", "PROVIDER_REPORT"), analytics_terms=("authority",), core=False, full_support_requires_verification=True),
        _d("IDENTITY_CONTINUITY", "Identity continuity", intent_terms=("continuity", "change", "identity history"), evidence_types=("HISTORY", "ACTIVITY", "ACCOUNT"), analytics_terms=("continuity", "history"), core=False),
    ),
    "INFRASTRUCTURE": (
        _d("CONNECTIVITY", "Connectivity", intent_terms=("connect", "availability", "connectivity", "access"), evidence_types=("CONNECTION", "ENDPOINT", "GATEWAY"), analytics_terms=("connectivity", "availability"), core=True),
        _d("AUTHENTICATION", "Authentication / access", intent_terms=("authentication", "access", "authorization", "credential"), evidence_types=("AUTHENTICATION", "SESSION", "CONNECTION"), analytics_terms=("authentication", "access"), core=True),
        _d("SYNCHRONIZATION", "Synchronization continuity", intent_terms=("synchronization", "sync", "continuity", "data continuity"), evidence_types=("SESSION", "ACTIVITY", "HISTORY"), analytics_terms=("synchronization", "sync"), core=False),
        _d("OPERATIONAL_CONTINUITY", "Operational continuity", intent_terms=("continuity", "recovery", "incident", "resilience"), evidence_types=("ACTIVITY", "SESSION", "GATEWAY"), analytics_terms=("continuity", "incident"), core=False),
    ),
    "FINANCIAL": (
        _d("CAPITAL_POSITION", "Capital / balance position", intent_terms=("capital", "balance", "financial position", "assets"), evidence_types=("BALANCE", "EQUITY", "ACCOUNT"), analytics_terms=("balance", "capital", "equity"), core=True, requires_analytics=True, materiality_weight="HIGH"),
        _d("CAPITAL_FLOWS", "Capital flows", intent_terms=("cash", "transfer", "funding", "capital flow", "deposit", "withdrawal"), evidence_types=("DEPOSIT", "WITHDRAWAL", "BALANCE", "ACTIVITY"), analytics_terms=("cash", "capital flow", "funding"), core=True),
        _d("SETTLEMENT_CUSTODY", "Settlement / custody", intent_terms=("settlement", "custody", "administrator", "custodian"), evidence_types=("SETTLEMENT_CONFIRMATION", "CUSTODY_HOLDING", "BANK_STATEMENT"), analytics_terms=("settlement", "custody"), core=False),
        _d("FINANCING", "Financing / collateral", intent_terms=("financing", "margin", "collateral", "borrowing"), evidence_types=("MARGIN", "BUYING_POWER", "COLLATERAL"), analytics_terms=("financing", "margin", "collateral"), core=False),
    ),
    "TRADING": (
        _d(
            "TRADING_ACTIVITY",
            "Trading activity",
            intent_terms=("trading activity", "trade activity", "trades", "trade history", "operate", "operations"),
            evidence_types=("TRADE", "ORDER"),
            analytics_terms=("trade", "trade_count", "trade_outcomes"),
            analytics_keys=("trade_count", "trade_duration", "trade_frequency", "trade_outcomes", "net_profit", "gross_profit", "gross_loss", "profit_factor", "expectancy", "win_rate", "loss_rate", "average_win", "average_loss", "payoff_ratio"),
            evidence_capabilities=("trade_lifecycle_completeness", "order_to_trade_conversion", "trade_outcomes"),
            core=True, requires_analytics=True, materiality_weight="HIGH",
        ),
        _d(
            "EXECUTION",
            "Execution",
            intent_terms=("execution", "fills", "execution record", "order execution", "fill"),
            evidence_types=("ORDER", "EXECUTION", "DEAL"),
            analytics_terms=("execution", "order_to_execution", "fill", "slippage"),
            analytics_keys=("order_count", "fill_rate", "unfilled_rate", "partial_fill_rate", "cancellation_rate", "rejection_rate", "order_to_execution_conversion", "order_to_trade_conversion", "execution_count", "deal_count", "average_execution_price", "fill_quality", "fill_distribution", "slippage", "execution_latency", "execution_cost", "total_commission", "total_fees", "execution_consistency"),
            evidence_capabilities=("order_fill_state", "execution_count", "fill_quality", "execution_latency", "slippage", "execution_cost"),
            core=True, requires_analytics=True, materiality_weight="HIGH",
        ),
        _d(
            "POSITION_MANAGEMENT",
            "Position management",
            intent_terms=("position", "position management", "exposure", "holdings"),
            evidence_types=("POSITION", "TRADE"),
            analytics_terms=("position", "exposure", "position_management"),
            analytics_keys=("open_position_count", "holding_duration", "position_turnover", "unrealized_pnl", "exposure", "position_management", "position_concentration"),
            evidence_capabilities=("position_exposure", "holding_duration", "position_turnover", "unrealized_pnl"),
            core=False, requires_analytics=True,
        ),
        _d(
            "PERFORMANCE",
            "Portfolio / trading performance",
            intent_terms=("performance", "returns", "profit", "profitability", "track record", "portfolio performance"),
            evidence_types=("TRADE", "EQUITY", "BALANCE"),
            analytics_terms=("performance", "net_profit", "profit_factor", "drawdown", "trade_outcomes"),
            analytics_keys=("net_profit", "gross_profit", "gross_loss", "profit_factor", "expectancy", "average_win", "average_loss", "payoff_ratio", "win_rate", "loss_rate", "max_drawdown", "recovery_factor", "volatility", "sharpe", "sortino", "performance_band"),
            evidence_capabilities=("trade_outcomes", "equity_curve", "capital_return_basis", "return_stability"),
            core=True, requires_analytics=True, materiality_weight="HIGH",
        ),
        _d(
            "STRATEGY_ACTIVITY",
            "Strategy activity",
            intent_terms=("strategy", "strategy activity", "attribution", "approach"),
            evidence_types=("TRADE", "ORDER", "POSITION", "SYMBOL"),
            analytics_terms=("strategy", "attribution"),
            analytics_keys=("strategy_attribution", "strategy", "attribution"),
            evidence_capabilities=("strategy_attribution", "symbol_attribution"),
            core=False, requires_analytics=False,
        ),
        _d(
            "MARKET_CONTEXT",
            "Market / pricing context",
            intent_terms=("market", "pricing", "price", "quote", "liquidity", "market context"),
            evidence_types=("PRICE", "QUOTE", "MARKET_DATA"),
            analytics_terms=("market", "pricing", "volatility", "liquidity"),
            analytics_keys=("market", "pricing", "volatility", "liquidity", "spread", "quote_freshness"),
            evidence_capabilities=("price_validation", "quote_freshness", "execution_price_context"),
            core=False, requires_analytics=False,
        ),
        _d(
            "REPRESENTATION",
            "Representation / reconciliation",
            intent_terms=("representation", "reconcile", "reconciliation", "source agreement", "record agreement"),
            evidence_types=("TRADE", "ORDER", "EXECUTION", "POSITION"),
            analytics_terms=("representation", "reconciliation"),
            analytics_keys=("representation", "reconciliation", "lifecycle_completeness", "trade_lifecycle_completeness", "execution_trade_conversion"),
            evidence_capabilities=("order_to_trade_conversion", "execution_to_trade_conversion", "lifecycle_completeness"),
            core=False, requires_analytics=False, materiality_weight="HIGH",
        ),
    ),
    "RISK": (
        _d(
            "EXPOSURE",
            "Exposure",
            intent_terms=("exposure", "position", "portfolio risk", "gross", "net"),
            evidence_types=("POSITION", "EQUITY", "BALANCE", "BUYING_POWER"),
            analytics_keys=(
                "exposure", "gross_exposure", "net_exposure", "exposure_series",
                "gross_exposure_series", "net_exposure_series", "exposure_utilization",
                "exposure_utilization_series", "net_to_gross_exposure_ratio",
                "long_exposure_ratio", "short_exposure_ratio",
            ),
            evidence_capabilities=("position_exposure", "exposure_time_series"),
            core=True, requires_analytics=True, materiality_weight="HIGH",
            description="Observed claim-scoped gross/net exposure and its temporal utilization context.",
        ),
        _d(
            "LEVERAGE_MARGIN",
            "Leverage / margin",
            intent_terms=("leverage", "margin", "buying power", "financing"),
            evidence_types=("MARGIN", "BUYING_POWER", "BALANCE", "EQUITY"),
            analytics_keys=(
                "leverage", "leverage_series", "margin", "margin_series",
                "margin_utilization", "margin_utilization_series", "margin_headroom",
                "margin_headroom_series", "margin_stress", "margin_stress_series",
                "buying_power", "capital_to_exposure_series",
            ),
            evidence_capabilities=("margin_state", "buying_power_state"),
            core=True, requires_analytics=True, materiality_weight="HIGH",
            description="Observed leverage, margin and buying-power state without assuming a risk limit unless one is explicitly evidenced.",
        ),
        _d(
            "CONCENTRATION",
            "Concentration",
            intent_terms=("concentration", "symbol concentration", "top exposure", "portfolio risk"),
            evidence_types=("POSITION", "SYMBOL"),
            analytics_keys=(
                "concentration", "concentration_series", "position_concentration",
                "symbol_concentration", "top_n_exposure_concentration",
                "symbol_exposure_composition",
            ),
            evidence_capabilities=("symbol_identity", "symbol_exposure"),
            core=True, requires_analytics=True, materiality_weight="HIGH",
            description="Observed position and symbol-level concentration derived only from identifiable position evidence.",
        ),
        _d(
            "POSITION_SIZING",
            "Position sizing",
            intent_terms=("position size", "sizing", "position", "notional"),
            evidence_types=("POSITION", "SYMBOL"),
            analytics_keys=(
                "open_position_count", "position_size_distribution", "max_position_exposure",
                "median_position_exposure", "position_size_dispersion", "position_turnover",
            ),
            evidence_capabilities=("position_size", "position_time_series"),
            core=True, requires_analytics=True, materiality_weight="HIGH",
            description="Observed position-size population and changes without treating arbitrary size levels as violations.",
        ),
        _d(
            "DRAWDOWN_STRESS",
            "Drawdown / stress",
            intent_terms=("drawdown", "stress", "shock", "loss", "recovery"),
            evidence_types=("EQUITY", "POSITION", "MARGIN"),
            analytics_keys=(
                "max_drawdown", "drawdown_series", "rolling_drawdown", "drawdown_duration",
                "drawdown_velocity", "recovery_duration", "margin_stress", "margin_stress_series",
            ),
            evidence_capabilities=("equity_time_series", "drawdown_history"),
            core=True, requires_analytics=True, materiality_weight="HIGH",
            description="Observed equity drawdown and stress dynamics from explicit timestamped financial-state evidence.",
        ),
        _d(
            "RISK_CONTROLS_AND_CONTINUITY",
            "Risk controls / continuity",
            intent_terms=("continuity", "limit", "breach", "risk control", "operating state", "revalidation"),
            evidence_types=("ACCOUNT", "ACTIVITY", "HISTORY", "POLICY_RECORD", "CONTROL_RECORD"),
            analytics_keys=(
                "accounts", "account_scope", "account_operating_state", "holding_duration",
                "position_turnover",
            ),
            evidence_capabilities=("account_context", "risk_control_evidence", "risk_history"),
            core=False, requires_analytics=False, requires_evidence=False, materiality_weight="MODERATE",
            description="Continuity and control context remain bounded by explicit account/control/history evidence; analytics alone do not establish a control regime.",
        ),
    ),
    "GOVERNANCE": (
        _d("POLICY_IMPLEMENTATION", "Policy / control implementation", intent_terms=("policy", "control", "governance", "approval"), evidence_types=("POLICY_RECORD", "APPROVAL_RECORD", "WORKFLOW_RECORD"), analytics_terms=("governance", "control", "approval"), core=True),
        _d("DECISION_TRACE", "Decision traceability", intent_terms=("decision", "decision record", "meeting", "attestation"), evidence_types=("DECISION_RECORD", "AUDIT_EVENT", "REVIEW"), analytics_terms=("decision", "traceability"), core=True),
        _d("OVERSIGHT", "Oversight / review", intent_terms=("review", "oversight", "challenge", "audit"), evidence_types=("REVIEW", "CHALLENGE", "AUDIT_EVENT"), analytics_terms=("review", "oversight"), core=False),
        _d("EXCEPTION_MANAGEMENT", "Exception / remediation", intent_terms=("exception", "remediation", "breach", "issue"), evidence_types=("ACTIVITY", "DISPUTE", "WORKFLOW_RECORD"), analytics_terms=("exception", "remediation"), core=False),
    ),
    "DUE_DILIGENCE": (
        _d("CLAIM_COVERAGE", "Claim coverage", intent_terms=("coverage", "evidence", "screening", "diligence"), evidence_types=("IDENTITY_CLAIM", "FINANCIAL_CLAIM", "TRADING_CLAIM", "RISK_CLAIM", "GOVERNANCE_CLAIM", "EVIDENCE_RECORD", "VERIFICATION_RESULT"), analytics_terms=("coverage", "readiness"), core=True),
        _d("DEPENDENCY_REVIEW", "Dependency / cross-pillar review", intent_terms=("dependency", "cross-pillar", "related claim", "corroboration"), evidence_types=("IDENTITY_CLAIM", "FINANCIAL_CLAIM", "TRADING_CLAIM", "RISK_CLAIM", "GOVERNANCE_CLAIM", "VERIFICATION_RESULT"), analytics_terms=("dependency", "corroboration"), core=True),
        _d("READINESS", "Institutional readiness", intent_terms=("readiness", "ready", "institutional review", "screening"), evidence_types=("AUDIT_EVENT", "REVIEW", "VERIFICATION_ARTIFACT"), analytics_terms=("readiness", "verification"), core=False),
    ),
    "TRANSPARENCY": (
        _d("DISCLOSURE_COMPLETENESS", "Disclosure completeness", intent_terms=("disclosure", "transparency", "complete", "complete evidence"), evidence_types=("EVIDENCE_RECORD", "REGISTRY_SNAPSHOT", "AUDIT_EVENT"), analytics_terms=("disclosure", "completeness"), core=True),
        _d("TRACEABILITY", "Traceability", intent_terms=("traceability", "audit trail", "lineage", "source"), evidence_types=("AUDIT_EVENT", "EVIDENCE_RECORD", "HISTORY"), analytics_terms=("traceability", "lineage"), core=True),
        _d("EVIDENCE_AVAILABILITY", "Evidence availability", intent_terms=("availability", "missing", "access", "evidence visibility"), evidence_types=("EVIDENCE_RECORD", "REGISTRY_SNAPSHOT"), analytics_terms=("availability", "coverage"), core=False),
    ),
    "INTEGRITY": (
        _d("PROVENANCE", "Provenance integrity", intent_terms=("provenance", "source", "lineage", "authenticity"), evidence_types=("PROVENANCE", "EVIDENCE_RECORD", "PROVIDER_SOURCE_RECORD"), analytics_terms=("provenance", "traceability"), core=True, materiality_weight="HIGH"),
        _d("MANIPULATION", "Manipulation / integrity controls", intent_terms=("manipulation", "hash", "integrity", "tamper", "consistency"), evidence_types=("HASH", "INTEGRITY_SCAN", "EVIDENCE_GRAPH"), analytics_terms=("integrity", "hash", "consistency"), core=True, materiality_weight="HIGH"),
        _d("SOURCE_AGREEMENT", "Source agreement", intent_terms=("source agreement", "reconciliation", "cross-source"), evidence_types=("EVIDENCE_RECORD", "HISTORY"), analytics_terms=("reconciliation", "source agreement"), core=False, materiality_weight="HIGH"),
    ),
    "COMPLIANCE": (
        _d("IDENTITY_ACCESS", "Identity / access controls", intent_terms=("identity", "access", "authentication", "authorization"), evidence_types=("USER", "ACCOUNT", "AUTHENTICATION", "CONNECTION"), analytics_terms=("identity", "authentication", "access"), core=True),
        _d("JURISDICTION", "Jurisdiction / authorization", intent_terms=("jurisdiction", "authorization", "regulatory", "compliance"), evidence_types=("JURISDICTION", "AUTHORIZATION", "PROVIDER_REPORT"), analytics_terms=("jurisdiction", "authorization", "compliance"), core=True, materiality_weight="HIGH"),
        _d("OPERATIONAL_CONTROLS", "Operational compliance controls", intent_terms=("control", "monitoring", "operational", "compliance"), evidence_types=("TRADE", "ORDER", "POSITION", "AUDIT_EVENT"), analytics_terms=("control", "monitoring", "compliance"), core=False),
    ),
    "REPUTATION": (
        _d(
            "INDEPENDENT_CORROBORATION",
            "Independent corroboration",
            intent_terms=("independent", "reference", "review", "external validation"),
            evidence_types=("REVIEW", "REFERENCE", "EXTERNAL_VALIDATION"),
            analytics_terms=("corroboration", "reference"),
            analytics_keys=(
                "review_count",
                "reference_count",
                "external_validation_count",
                "reputation_evidence_coverage_profile",
                "reputation_signal_composition_profile",
                "reputation_source_diversity_count",
                "reputation_independent_source_count",
                "reputation_independence_state",
                "reputation_review_requirement_state",
                "reputation_temporal_profile",
            ),
            core=True,
            materiality_weight="HIGH",
        ),
        _d(
            "COUNTERPARTY_CONTEXT",
            "Counterparty context",
            intent_terms=("counterparty", "relationship", "market reputation"),
            evidence_types=("COUNTERPARTY_RECORD", "REFERENCE"),
            analytics_terms=("counterparty", "relationship"),
            analytics_keys=(
                "counterparty_score",
                "reputation_source_profile",
                "reputation_relationship_graph",
            ),
            core=False,
        ),
    ),
    "TRUST_INTELLIGENCE": (
        _d("CROSS_PILLAR_COHERENCE", "Cross-pillar coherence", intent_terms=("trust", "coherence", "cross-pillar", "institutional trust"), evidence_types=("IDENTITY_CLAIM", "TRADING_CLAIM", "RISK_CLAIM", "FINANCIAL_CLAIM"), analytics_terms=("cross_pillar", "coherence", "trust_stability"), core=True, requires_analytics=False),
        _d("TEMPORAL_STABILITY", "Temporal stability", intent_terms=("stability", "trend", "history", "recurring", "change"), evidence_types=("HISTORY",), analytics_terms=("trend", "stability"), core=True, requires_analytics=False),
        _d("RELIANCE_CONSISTENCY", "Reliance consistency", intent_terms=("reliance", "confidence", "capital allocation", "institutional confidence"), evidence_types=("VERIFICATION_RESULT", "IDENTITY_CLAIM", "INFRASTRUCTURE_CLAIM", "FINANCIAL_CLAIM", "TRADING_CLAIM", "RISK_CLAIM", "GOVERNANCE_CLAIM", "DUE_DILIGENCE_CLAIM", "TRANSPARENCY_CLAIM", "INTEGRITY_CLAIM", "COMPLIANCE_CLAIM", "REPUTATION_CLAIM"), analytics_terms=("confidence", "reliance"), core=False, requires_analytics=False),
        _d("VERIFICATION_CONSISTENCY", "Verification consistency", intent_terms=("verification", "verified", "verification state"), evidence_types=("VERIFICATION_RESULT",), analytics_terms=("verification"), core=True, requires_analytics=False),
    ),
}


def _enrich_profiles() -> dict[str, ClaimIntelligenceProfile]:
    enriched: dict[str, ClaimIntelligenceProfile] = {}
    for key, profile in PROFILES.items():
        dimensions = _DECISION_DIMENSIONS.get(key, ())
        enriched[key] = replace(
            profile,
            decision_dimensions=dimensions,
            reliance_signals=(
                "INTENDED_CONSUMERS",
                "RELIANCE_CLASS",
                "RELIANCE_LIMITATIONS",
                "DISCLOSURE_CLASS",
            ),
        )
    return enriched


PROFILES = _enrich_profiles()


def get_claim_intelligence_profile(claim_type: Any) -> ClaimIntelligenceProfile:
    value = getattr(claim_type, "value", claim_type)
    key = str(value or "").strip().upper()
    if key in PROFILES:
        return PROFILES[key]
    raise KeyError(f"Unsupported Claim Intelligence claim type: {key!r}")


__all__ = [
    "ClaimIntelligenceContract",
    "ClaimIntelligenceProfile",
    "CANONICAL_QUESTIONS_BY_CLAIM_TYPE",
    "PROFILES",
    "get_claim_intelligence_profile",
]
