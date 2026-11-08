from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace

from .analytics_context import AnalyticsContext
from .domain_registry import DASDomainRegistry
from .domains import (
    due_diligence_analytics,
    trading_analytics,
    capital_analytics,
    compliance_analytics,
    financial_analytics,
    governance_analytics,
    identity_analytics,
    infrastructure_analytics,
    integrity_analytics,
    reputation_analytics,
    risk_analytics,
    transparency_analytics,
)
from .measurement_contracts import normalize_measurement_metadata
from .models import (
    AnalyticsLimitation,
    AnalyticsOutput,
    AnalyticsOutputState,
    AnalyticsWarning,
    DomainAnalyticsMetadata,
    DomainAnalyticsResult,
)


_CURRENCY_METADATA_FIELDS = ("currency_code", "denomination", "currency", "currency_source")


def _normalize_output_currency_metadata(
    outputs: Mapping[str, AnalyticsOutput],
    context_metadata: Mapping[str, object] | None,
) -> dict[str, AnalyticsOutput]:
    """Persist a declared denomination alongside source-owned DAS outputs.

    The measurement registry supplies semantics for known monetary outputs. CNS
    reporting currency is attached only when the normalized producer context
    explicitly declares it and the output contract is monetary (or the output
    itself explicitly declares a currency denomination). Values are unchanged.
    """
    context = dict(context_metadata or {})
    normalized_outputs: dict[str, AnalyticsOutput] = {}

    reporting_currency = context.get("reporting_currency")
    currency_normalization = context.get("currency_normalization")
    if not isinstance(reporting_currency, str) and isinstance(currency_normalization, Mapping):
        reporting_currency = currency_normalization.get("reporting_currency")
    reporting_currency = (
        reporting_currency.strip().upper()
        if isinstance(reporting_currency, str) and reporting_currency.strip()
        else None
    )

    for key, output in outputs.items():
        supplied = dict(output.metadata or {})
        contract = normalize_measurement_metadata(
            "DAS",
            key,
            supplied=supplied,
            context=context,
        )
        raw_code = contract.get("currency_code") or contract.get("denomination") or contract.get("currency")
        if not isinstance(raw_code, str):
            normalized_outputs[key] = output
            continue

        code = raw_code.strip().upper()
        if len(code) != 3 or not code.isalpha():
            normalized_outputs[key] = output
            continue

        explicit_contract = normalize_measurement_metadata(
            "DAS", key, supplied=supplied, context={}
        )
        explicit_code = (
            explicit_contract.get("currency_code")
            or explicit_contract.get("denomination")
        )
        metadata = dict(supplied)
        metadata["currency_code"] = code
        metadata["denomination"] = code
        metadata["currency"] = code
        if supplied.get("currency_source"):
            metadata["currency_source"] = supplied["currency_source"]
        elif isinstance(explicit_code, str) and explicit_code.strip():
            metadata["currency_source"] = "producer_declared_currency"
        elif reporting_currency == code:
            metadata["currency_source"] = "reporting_currency"
        elif contract.get("currency_source") is not None:
            metadata["currency_source"] = contract["currency_source"]

        normalized_outputs[key] = (
            replace(output, metadata=metadata) if metadata != supplied else output
        )

    return normalized_outputs


class DomainAnalyticsEngine:
    """Canonical DAS calculation engine."""

    VERSION = "1.9"

    DEFAULT_DOMAINS = (
        "IDENTITY",
        "INFRASTRUCTURE",
        "FINANCIAL",
        "CAPITAL",
        "RISK",
        "GOVERNANCE",
        "TRANSPARENCY",
        "INTEGRITY",
        "COMPLIANCE",
        "REPUTATION",
    )

    CLAIM_DOMAIN_MAP = {
        "IDENTITY": ("IDENTITY",),
        "INFRASTRUCTURE": ("INFRASTRUCTURE",),
        "FINANCIAL": ("FINANCIAL",),
        "TRADING": ("TRADING",),
        "RISK": ("RISK",),
        "GOVERNANCE": ("GOVERNANCE",),
        "DUE_DILIGENCE": ("DUE_DILIGENCE",),
        "TRANSPARENCY": ("TRANSPARENCY",),
        "INTEGRITY": ("INTEGRITY",),
        "COMPLIANCE": ("COMPLIANCE",),
        "REPUTATION": ("REPUTATION",),
        # Trust Intelligence is synthesized by its own claim-facing engine,
        # not by the generic DAS analytics engine.
        "TRUST_INTELLIGENCE": (),
    }

    CLAIM_OUTPUT_ALLOWLIST = {
        "IDENTITY": {
            "subjects",
            "accounts",
            "ownership",
            "authority",
            "account_scope",
            "account_operating_state",
            "account_context",
            "identity_evidence_coverage",
            "identity_consistency",
            "authentication_account_concordance",
            "identity_relationship_graph",
        },
        "INFRASTRUCTURE": {
            "gateway_status",
            "gateway_observation_count",
            "connection_observation_count",
            "endpoint_observation_count",
            "terminal_observation_count",
            "server_observation_count",
            "authentication_observation_count",
            "session_count",
            "authentication_state",
            "infrastructure_evidence_coverage",
            "endpoint_availability_profile",
            "session_authentication_coverage",
            "authenticated_session_ratio",
            "sync_state",
            "gateway_connectivity_timeline",
            "session_authentication_timeline",
        },
        "FINANCIAL": {
            # Account & operating environment is a bounded DAS projection over
            # explicit account-linked financial evidence. It never infers
            # identity or state from provider names alone.
            "accounts", "account_scope", "account_operating_state", "account_context",
            # Canonical balance / cash observations.
            "cash_balance", "balance_observation_count", "latest_balance",
            "balance_change", "balance_series", "cash_balance_observation_count",
            "cash_balance_series",
            # Statement / capital outputs.
            "revenue", "gross_profit", "net_income", "cash_flow",
            "assets", "liabilities",
            # Funding-flow analytics over explicit DEPOSIT / WITHDRAWAL or
            # equivalent directional transfer evidence.
            "deposit_count", "withdrawal_count", "gross_deposits",
            "gross_withdrawals", "net_funding_flow", "funding_activity_count",
            "funding_flow_series",
            # Evidence coverage diagnostics.
            "financial_evidence_coverage", "funding_evidence_coverage",
            "capital_return_basis", "reconciliation_coverage",
        },
        "TRADING": {
            "order_count", "execution_count", "position_count",
            "symbol_count", "order_to_trade_conversion",
            # Account & Operating Environment is a bounded DAS-owned
            # projection of explicit account context already carried by
            # claim-scoped trading evidence.
            "accounts", "account_scope", "account_operating_state",
        },
        "RISK": {
            # Account / operating context. These values remain optional for
            # Risk; DAS surfaces them only when explicitly present.
            "accounts", "account_scope", "account_operating_state", "account_context",
            # Existing compatibility scalars.
            "leverage", "margin_utilization", "margin_headroom",
            "leverage_utilization", "margin_stress", "capital_efficiency",
            "concentration", "position_concentration", "exposure",
            "gross_exposure", "net_exposure", "open_position_count",
            "exposure_utilization", "unrealized_pnl", "holding_duration",
            "position_turnover", "mark_to_market", "price_validation",
            "spread", "relative_spread", "spread_bps", "bid_ask_quality",
            "margin", "buying_power",
            # Symbol / position sizing analytics.
            "symbol_concentration", "top_n_exposure_concentration",
            "long_exposure_ratio", "short_exposure_ratio",
            "symbol_exposure_composition", "position_size_distribution",
            "max_position_exposure", "median_position_exposure",
            "position_size_dispersion",
            # Temporal Risk series.
            "exposure_series", "gross_exposure_series", "net_exposure_series",
            "exposure_utilization_series", "net_to_gross_exposure_ratio",
            "concentration_series", "leverage_series", "capital_base_series",
            "capital_to_exposure_series", "margin_series",
            "margin_utilization_series", "margin_headroom_series",
            "margin_stress_series", "drawdown_series", "rolling_drawdown",
            "drawdown_duration", "drawdown_velocity", "recovery_duration",
        },
        "GOVERNANCE": {
            # Bounded account / operating context is a DAS projection used by
            # the Governance claim view; it is not a verification verdict.
            "accounts",
            "account_scope",
            "account_operating_state",
            "account_context",
            "account_context_completeness",
            "evidence_class_coverage",
            "control_perimeter_coverage",
            "access_authority_coverage",
            "operational_environment_coverage",
            "governance_record_coverage",
            "governed_activity_count",
            "order_activity",
            "execution_activity",
            "trade_activity",
            "deal_activity",
            "position_activity",
            "activity_class_coverage",
            "approval_state",
            "review_state",
            "decision_state",
            "workflow_state",
            "challenge_state",
            "dispute_state",
            "control_coverage",
            "control_completeness",
            "control_evidence_state",
            "policy_evidence_state",
            "audit_evidence_state",
            "activity_consistency",
            "control_consistency",
            "governance_evidence_consistency",
            "audit_source_verification_state",
            "governance_reconciliation_state",
            # Evidence-grounded Governance analytical profiles. These are
            # structured DAS outputs consumed by the common visualization layer.
            "governance_evidence_composition",
            "governance_control_surface_profile",
            "governance_activity_mix",
            "governance_coverage_profile",
        },
        "DUE_DILIGENCE": {
            # Cross-pillar DD synthesis plus explicit account/environment context.
            # Account outputs are contextual Registry projections and do not alter
            # the lower-pillar dependency contract.
            "accounts", "account_scope", "account_operating_state",
            "account_context", "account_context_completeness",
            "claim_count", "evidence_record_count",
            "verification_result_count", "audit_coverage",
            "required_pillar_coverage", "supporting_pillar_coverage",
            "cross_pillar_coverage", "identity_analytics_coverage",
            "financial_analytics_coverage", "trading_analytics_coverage",
            "risk_analytics_coverage", "governance_analytics_coverage",
            "analytical_coverage", "verification_coverage",
            "evidence_coverage", "material_gap_count",
            "verification_gap_count", "diligence_completeness_state",
            "dependency_materialization_coverage",
            "verified_required_pillar_count", "tvs_verification_breadth",
            "tvs_verification_quality", "lowest_tvs_verification_band",
            "critical_verification_exception_count",
            "evidence_integrity_coverage", "audit_integrity_coverage",
            "dependency_lifecycle_coverage", "dependency_scope_alignment",
            "dependency_analytics_version_alignment",
            "evidence_source_attribution_coverage", "evidence_hash_coverage",
            "evidence_provenance_coverage", "evidence_source_diversity_count",
            "pillar_coverage_profile", "verification_band_profile",
            "evidence_composition_profile", "due_diligence_dependency_graph",
            "primary_dd_risk_driver",
            "institutional_diligence_verdict",
            "institutional_diligence_interpretation",
            "verdict_blocking_conditions",
        },
        "TRANSPARENCY": {
            "evidence_availability", "disclosure_completeness",
            "audit_coverage", "traceability",
            "evidence_record_coverage", "excluded_evidence_rate",
            "provenance_coverage",
            "accounts", "account_scope", "account_operating_state",
            "account_context", "account_context_completeness",
            "transparency_traceability_profile",
            "transparency_evidence_composition_profile",
            "transparency_audit_source_profile",
            "transparency_visibility_graph",
        },
        "INTEGRITY": {
            # Reusable Account & Operating Environment context. These outputs are
            # contextual DAS materialization, not Integrity evidence requirements.
            "accounts",
            "account_scope",
            "account_operating_state",
            "account_context",
            "account_context_completeness",
            "evidence_record_count",
            "provenance_coverage",
            "hash_coverage",
            "evidence_integrity_coverage",
            "integrity_scan_status",
            "integrity_alerts",
            "integrity_high_severity_alerts",
            "integrity_critical_alerts",
            "integrity_warning_alerts",
            "integrity_control_coverage",
            "provenance_hash_alignment_coverage",
            "source_attribution_coverage",
            "orphan_provenance_count",
            "orphan_hash_count",
            "duplicate_evidence_identifier_count",
            "hash_reuse_across_identity_count",
            "integrity_clear_record_coverage",
            "integrity_alert_severity_profile",
            "integrity_control_graph",
            "consistency",
        },
        "COMPLIANCE": {
            # Canonical Account & Operating Environment projections.
            "accounts",
            "account_scope",
            "account_operating_state",
            "account_context",
            "account_context_completeness",
            # Core Compliance evidence/control coverage.
            "account_identity_evidence_coverage",
            "authentication_access_coverage",
            "broker_provider_verification_coverage",
            "operational_activity_monitoring_coverage",
            "account_control_coverage",
            "system_control_evidence_coverage",
            "compliance_evidence_completeness",
            # Elite, deterministic Compliance observability outputs.
            "compliance_evidence_breadth",
            "provider_attribution_coverage",
            "compliance_source_diversity",
            "compliance_control_surface_coverage",
            "compliance_control_coverage_profile",
            "compliance_evidence_class_profile",
            "compliance_control_graph",
        },
        "REPUTATION": {
            # Legacy compatibility outputs.
            "counterparty_score", "review_count",
            "reference_count", "external_validation",
            # Elite deterministic Reputation analytics / profiles.
            "external_validation_count",
            "reputation_evidence_coverage_profile",
            "reputation_signal_composition_profile",
            "reputation_source_profile",
            "reputation_source_diversity_count",
            "reputation_independent_source_count",
            "reputation_independence_state",
            "reputation_review_requirement_state",
            "reputation_temporal_profile",
            "reputation_relationship_graph",
        },
        "TRUST_INTELLIGENCE": set(),
    }

    def __init__(self, registry: DASDomainRegistry | None = None) -> None:
        self.registry = registry or DASDomainRegistry()
        self._register_defaults()

    def _register_defaults(self) -> None:
        defaults = {
            "IDENTITY": identity_analytics,
            "INFRASTRUCTURE": infrastructure_analytics,
            "FINANCIAL": financial_analytics,
            "TRADING": trading_analytics,
            "RISK": risk_analytics,
            "CAPITAL": capital_analytics,
            "GOVERNANCE": governance_analytics,
            "DUE_DILIGENCE": due_diligence_analytics,
            "TRANSPARENCY": transparency_analytics,
            "INTEGRITY": integrity_analytics,
            "COMPLIANCE": compliance_analytics,
            "REPUTATION": reputation_analytics,
        }
        for name, processor in defaults.items():
            if name not in self.registry.names():
                self.registry.register(name, processor)

    def domains_for_claim(self, claim_type: str) -> tuple[str, ...]:
        """Return the canonical DAS domains applicable to one claim type."""
        key = str(claim_type).strip().upper()
        return tuple(self.CLAIM_DOMAIN_MAP.get(key, ()))

    def compute(
        self,
        context: AnalyticsContext,
        *,
        domains: Sequence[str] | None = None,
    ) -> DomainAnalyticsResult:
        claim_type = context.scope.metadata.get("claim_type")
        claim_type_value = getattr(claim_type, "value", claim_type)
        normalized_claim_type = str(
            claim_type_value or ""
        ).strip().upper()
        mapped_domains = self.CLAIM_DOMAIN_MAP.get(
            normalized_claim_type
        )

        warnings: list[AnalyticsWarning] = []

        # Claim Operations is the canonical scope boundary. Even when a caller
        # supplies an explicit domain list, DAS must never execute a domain that
        # is outside the canonical claim-to-domain contract. This prevents a
        # convenience/legacy caller from widening the analytical scope and then
        # relying on the output allowlist to hide the resulting work.
        requested_domains = (
            tuple(
                dict.fromkeys(
                    str(name).strip().upper()
                    for name in domains
                    if str(name).strip()
                )
            )
            if domains is not None
            else None
        )

        if mapped_domains is None:
            selected = ()
            if normalized_claim_type:
                warnings.append(
                    AnalyticsWarning(
                        code="UNKNOWN_CLAIM_TYPE",
                        message=(
                            f"No claim-specific analytics contract exists for "
                            f"{normalized_claim_type!r}; no default DAS domains were executed."
                        ),
                    )
                )
        elif requested_domains is None:
            selected = tuple(mapped_domains)
        else:
            allowed = set(mapped_domains)
            selected = tuple(
                name
                for name in requested_domains
                if name in allowed
            )
            rejected = tuple(
                name
                for name in requested_domains
                if name not in allowed
            )
            if rejected:
                warnings.append(
                    AnalyticsWarning(
                        code="CLAIM_DOMAIN_SCOPE_REJECTED",
                        message=(
                            "Explicit DAS domain request exceeded the canonical "
                            f"claim scope for {normalized_claim_type or 'UNKNOWN'}; "
                            f"rejected domains: {', '.join(rejected)}."
                        ),
                    )
                )
            # A valid claim contract with an explicit but empty selection is a
            # deliberate no-op. It must not silently fall back to the mapped
            # domain because that would defeat the caller's bounded selection.

        outputs: dict[str, AnalyticsOutput] = {}
        limitations: list[AnalyticsLimitation] = []

        for name in selected:
            try:
                result = self.registry.execute(name, context)
            except KeyError as exc:
                warnings.append(
                    AnalyticsWarning(
                        code="UNKNOWN_DOMAIN",
                        message=str(exc),
                    )
                )
                continue
            outputs.update(result)

        if normalized_claim_type in self.CLAIM_OUTPUT_ALLOWLIST:
            allowed_outputs = self.CLAIM_OUTPUT_ALLOWLIST[normalized_claim_type]
            outputs = {
                key: output
                for key, output in outputs.items()
                if key in allowed_outputs
            }

        # Keep denomination on the canonical DAS output before Claim Operations
        # materializes the claim snapshot. TI can then transport the same source
        # metadata into metric catalogues and historical-series responses.
        outputs = _normalize_output_currency_metadata(outputs, context.metadata)

        for key, output in outputs.items():
            if output.state in {
                AnalyticsOutputState.UNAVAILABLE,
                AnalyticsOutputState.INSUFFICIENT,
            }:
                limitations.append(
                    AnalyticsLimitation(
                        code=f"{output.state.value}_{key.upper()}",
                        message=output.limitations[0]
                        if output.limitations
                        else "Required inputs are unavailable or insufficient.",
                        details={
                            "domain": output.domain,
                            "required_inputs": output.required_inputs,
                            "state": output.state.value,
                        },
                    )
                )

        total_outputs = len(outputs)
        analytical_coverage_ratio = (
            len([output for output in outputs.values() if output.state == AnalyticsOutputState.COMPUTED]) / total_outputs
            if total_outputs > 0
            else None
        )

        metadata = DomainAnalyticsMetadata(
            calculation_version=self.VERSION,
            evidence_object_count=len(context.all_objects()),
            analytical_coverage_ratio=analytical_coverage_ratio,
            domains_executed=selected,
            metadata={
                "registry_snapshot_id": context.registry_snapshot_id,
                **dict(context.metadata),
            },
        )

        return DomainAnalyticsResult(
            scope=context.scope,
            outputs=outputs,
            warnings=tuple(warnings),
            limitations=tuple(limitations),
            metadata=metadata,
        )
