from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from app.services.trust_intelligence_v2.service import TrustIntelligenceService
from .claim_intelligence_profiles import get_claim_intelligence_profile


@dataclass(frozen=True, slots=True)
class TrustIntelligenceClaimSynthesis:
    """Bounded Trust Intelligence synthesis prepared for a claim consumer.

    This engine is intentionally claim-facing. It consumes already-materialized
    pillar state and can produce a claim-scoped interpretation, trend/history
    classification, and revalidation guidance. It does not persist temporal
    history, monitor external systems, investigate findings, or own the eventual
    Trust Intelligence domain.
    """

    materialization_status: str
    state: str
    current_trust_state: str
    historical_trust_state: str
    trust_trend: str
    revalidation_trigger_state: str
    confidence: str
    synthesis_status: str

    pillar_count: int = 0
    established_pillar_count: int = 0
    limited_pillar_count: int = 0
    unavailable_pillar_count: int = 0

    explanation: str = ""
    improvement_priorities: tuple[str, ...] = ()
    revalidation_reasons: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    trust_drivers: tuple[str, ...] = ()
    revalidation_triggers: tuple[str, ...] = ()
    elite_relationships: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)


class TrustIntelligenceClaimEngine:
    """Claim-facing synthesis engine for UCS.

    It is deliberately narrower than the future Trust Intelligence domain:
      * no persistence;
      * no monitoring scheduler;
      * no external-event acquisition;
      * no investigation decisions;
      * no independent verification;
      * no permanent trust-state authority.

    It can consume explicit lower-pillar states when a Trust Intelligence claim
    is materialized, while also providing useful claim-scoped interpretation for
    ordinary pillar claims.
    """

    NAME = "TrustIntelligenceClaimEngine"

    # Keep aligned with ClaimMaterializationService.TPS_REQUIRED_CLAIM_TYPES.
    # Trust Intelligence synthesizes lower-domain state; it is not itself a
    # direct consumer of raw TPS trade/execution metrics.
    TPS_APPLICABLE_CLAIM_TYPES = frozenset({"TRADING", "RISK", "FINANCIAL"})

    _SEVERITY = {
        "STRONG": 4,
        "SUPPORTED": 4,
        "ACCEPTABLE": 3,
        "VERIFIED": 3,
        "DEVELOPING": 2,
        "LIMITED": 2,
        "REVIEW": 2,
        "INSUFFICIENT": 1,
        "INCONCLUSIVE": 1,
        "BLOCKED": 1,
        "UNAVAILABLE": 0,
        "UNKNOWN": 0,
        "NOT_ESTABLISHED": 0,
    }

    _REVALIDATION_EVENTS = {
        "OWNERSHIP_CHANGE",
        "KEY_PERSON_CHANGE",
        "STRATEGY_CHANGE",
        "MANDATE_CHANGE",
        "AUM_CHANGE",
        "LEVERAGE_CHANGE",
        "DRAWDOWN",
        "LIQUIDITY_DETERIORATION",
        "BROKER_CHANGE",
        "CUSTODIAN_CHANGE",
        "ADMINISTRATOR_CHANGE",
        "AUDITOR_CHANGE",
        "REGULATORY_EVENT",
        "LITIGATION",
        "CYBER_INCIDENT",
        "VALUATION_ANOMALY",
        "PERFORMANCE_ANOMALY",
        "RECONCILIATION_BREAK",
        "COUNTERPARTY_CHANGE",
        "ADVERSE_MEDIA",
        "SANCTIONS_EVENT",
        "EVIDENCE_CONFLICT",
        "CONTRACTUAL_CHANGE",
    }

    @classmethod
    def synthesize_claim(
        cls,
        *,
        claim_type: str,
        claim_id: int | None,
        version_number: int | None,
        current_state: Mapping[str, Any],
        historical_states: Sequence[Mapping[str, Any]] = (),
        events: Sequence[Mapping[str, Any] | str] = (),
        pillar_states: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> TrustIntelligenceClaimSynthesis:
        """Synthesize a bounded claim-facing TI state."""
        normalized_type = str(claim_type or "").upper()
        if normalized_type == "TRUST_INTELLIGENCE":
            return cls._synthesize_cross_pillar(
                claim_id=claim_id,
                version_number=version_number,
                current_state=current_state,
                historical_states=historical_states,
                events=events,
                pillar_states=pillar_states,
            )

        return cls._synthesize_claim_contribution(
            claim_type=normalized_type,
            claim_id=claim_id,
            version_number=version_number,
            current_state=current_state,
            historical_states=historical_states,
            events=events,
        )

    @classmethod
    def _synthesize_claim_contribution(
        cls,
        *,
        claim_type: str,
        claim_id: int | None,
        version_number: int | None,
        current_state: Mapping[str, Any],
        historical_states: Sequence[Mapping[str, Any]],
        events: Sequence[Mapping[str, Any] | str],
    ) -> TrustIntelligenceClaimSynthesis:
        claim_type_key = cls._normalize(claim_type)
        profile = get_claim_intelligence_profile(claim_type_key)
        uses_tps = claim_type_key in cls.TPS_APPLICABLE_CLAIM_TYPES
        band = cls._normalize(
            current_state.get("verification_band")
        )
        verification_state = cls._normalize(
            current_state.get("verification_state")
        )
        evidence_count = cls._number(
            current_state.get("evidence_objects")
        )
        has_performance = uses_tps and bool(
            current_state.get("performance_available")
        )
        has_analytics = bool(
            current_state.get("analytics_available")
        )
        has_findings = bool(
            current_state.get("findings_available")
        )

        current_trust_state = cls._current_state_from_claim(
            band=band,
            verification_state=verification_state,
            evidence_count=evidence_count,
            has_performance=has_performance,
            has_analytics=has_analytics,
        )

        historical_label = cls._historical_label(
            historical_states
        )
        trend = cls._trend(
            historical_states=historical_states,
            current_state=current_trust_state,
        )

        revalidation_reasons = list(
            cls._event_reasons(events)
        )

        if band in {
            "LIMITED",
            "DEVELOPING",
            "INSUFFICIENT",
            "INCONCLUSIVE",
            "BLOCKED",
        }:
            revalidation_reasons.append(
                f"Current verification posture is {band or verification_state or 'limited'}."
            )

        if revalidation_reasons:
            revalidation_state = "REVIEW_RECOMMENDED"
        else:
            revalidation_state = "NO_MATERIAL_TRIGGER_OBSERVED"

        improvement_priorities = cls._improvement_priorities(
            band=band,
            verification_state=verification_state,
            current_state=current_state,
            has_findings=has_findings,
        )

        confidence = cls._claim_confidence(
            band=band,
            verification_state=verification_state,
            evidence_count=evidence_count,
            historical_states=historical_states,
        )

        trade_count = cls._number(current_state.get("trade_count")) if has_performance else None
        net_profit = cls._number(current_state.get("net_profit")) if has_performance else None
        profit_factor = cls._number(current_state.get("profit_factor")) if has_performance else None
        execution_count = cls._number(current_state.get("execution_count")) if has_performance else None
        order_count = cls._number(current_state.get("order_count")) if has_performance else None
        order_execution_conversion = cls._nullable_float(current_state.get("order_execution_conversion")) if has_performance else None
        execution_trade_conversion = cls._nullable_float(current_state.get("execution_trade_conversion")) if has_performance else None
        conflicts = int(current_state.get("unresolved_conflicts") or 0)
        class_coverage = cls._nullable_float(current_state.get("evidence_class_coverage_ratio"))
        required_coverage = cls._nullable_float(current_state.get("required_evidence_coverage_ratio"))
        source_count = cls._nullable_int(current_state.get("observed_source_count"))
        observed_scope_counts = current_state.get("observed_scope_counts")
        if not isinstance(observed_scope_counts, Mapping):
            observed_scope_counts = {}
        eligible_type_counts = current_state.get("eligible_evidence_type_counts")
        if not isinstance(eligible_type_counts, Mapping):
            eligible_type_counts = {}
        metric_summary = current_state.get("source_metric_summary")
        if not isinstance(metric_summary, Mapping):
            metric_summary = {}

        drivers: list[str] = []
        drivers.append(
            f"Claim-scoped evidence population: {evidence_count:,} eligible Registry object(s)"
            + (f" across {source_count:,} identified source(s)." if source_count is not None else ".")
        )
        if class_coverage is not None:
            drivers.append(
                f"Evidence-class representation: {class_coverage:.0%} of required evidence classes are represented in the claim-mapped population."
            )
        if eligible_type_counts:
            top_types = sorted(
                ((str(key), cls._number(value)) for key, value in eligible_type_counts.items() if cls._number(value) > 0),
                key=lambda pair: (-pair[1], pair[0]),
            )[:6]
            if top_types:
                drivers.append(
                    "Eligible evidence composition: " + "; ".join(
                        f"{cls._humanize(key)} {count:,}" for key, count in top_types
                    ) + "."
                )
        observed_dimensions = [
            (key, cls._nullable_int(observed_scope_counts.get(key)))
            for key in ("entities", "accounts", "members", "asset_classes", "symbols", "strategies", "currencies", "jurisdictions", "providers", "platforms", "servers")
        ]
        populated_dimensions = [(key, count) for key, count in observed_dimensions if count is not None and count > 0]
        if populated_dimensions:
            drivers.append(
                "Observed scope dimensions: " + "; ".join(
                    f"{cls._humanize(key)} {count:,}" for key, count in populated_dimensions
                ) + "."
            )
        metric_total = cls._nullable_int(metric_summary.get("source_metric_records"))
        eligible_metric_count = cls._nullable_int(metric_summary.get("eligible_supporting"))
        unmapped_metric_count = cls._nullable_int(metric_summary.get("unmapped_candidates"))
        excluded_metric_count = cls._nullable_int(metric_summary.get("mapped_but_excluded"))
        if metric_total is not None:
            metric_detail = f"{metric_total:,} source-reported metric record(s) inventoried"
            if eligible_metric_count is not None:
                metric_detail += f", {eligible_metric_count:,} currently eligible as supporting inputs"
            if unmapped_metric_count is not None:
                metric_detail += f", {unmapped_metric_count:,} unmapped or candidate record(s)"
            if excluded_metric_count is not None:
                metric_detail += f", {excluded_metric_count:,} mapped-but-excluded record(s)"
            drivers.append(
                "Source-metric readiness: " + metric_detail + ". Only exact, approved, claim-applicable and dimension-compatible metrics may support downstream calculations; source reports are not independent proof of truth."
            )
        if uses_tps and has_performance and trade_count is not None:
            perf_detail = f"TPS trade population = {int(trade_count):,}"
            if net_profit is not None:
                perf_detail += f"; net profit = {net_profit:,.2f}"
            if profit_factor is not None:
                perf_detail += f"; profit factor = {profit_factor:.2f}"
            drivers.append(f"Performance reproducibility: {perf_detail}.")
            if order_count is not None or execution_count is not None:
                execution_detail = []
                if order_count is not None:
                    execution_detail.append(f"orders = {int(order_count):,}")
                if execution_count is not None:
                    execution_detail.append(f"executions = {int(execution_count):,}")
                if order_execution_conversion is not None:
                    execution_detail.append(f"order-to-execution = {order_execution_conversion:.2%}")
                if execution_trade_conversion is not None:
                    execution_detail.append(f"execution-to-trade = {execution_trade_conversion:.2%}")
                drivers.append("Execution representation: " + "; ".join(execution_detail) + ".")
        if conflicts:
            drivers.append(f"Reconciliation state: {conflicts:,} unresolved claim-scoped conflict(s) remain.")
        component_scores = current_state.get("verification_components")
        if isinstance(component_scores, Mapping):
            component_labels = (
                ("evidence", "Evidence"),
                ("integrity", "Integrity"),
                ("governance", "Governance"),
                ("transparency", "Transparency"),
                ("stability", "Stability"),
                ("network", "Network"),
                ("reviews", "Reviews"),
                ("disputes", "Disputes"),
            )
            assessed_parts = []
            for key, label in component_labels:
                value = component_scores.get(key)
                if not isinstance(value, Mapping):
                    continue
                score = cls._nullable_float(value.get("score"))
                maximum = cls._nullable_float(value.get("maximum"))
                if score is not None and maximum is not None:
                    assessed_parts.append(f"{label} {score:g}/{maximum:g}")
            if assessed_parts:
                drivers.append("TVS component scorecard (read from TVS; not recalculated by UCS): " + "; ".join(assessed_parts) + ".")
        if band:
            drivers.append(f"Verification boundary: TVS band = {cls._humanize(band)}; state = {cls._humanize(verification_state) if verification_state else 'Not established'}.")
        if not drivers:
            drivers.extend(cls._humanize(item) for item in profile.trust_drivers)

        trigger_details = [
            str(item) for item in current_state.get("revalidation_triggers", ()) or ()
            if str(item).strip()
        ]
        if conflicts:
            trigger_details.append("Reconcile changes to claim-scoped evidence or conflicting source representations")
        if band in {"LIMITED", "DEVELOPING", "INSUFFICIENT", "INCONCLUSIVE", "BLOCKED"}:
            trigger_details.append("Reassess if the TVS verification posture changes")
        if required_coverage is not None and required_coverage < 1:
            trigger_details.append("Reassess when required evidence coverage changes")
        # Profile triggers describe monitored change classes, not events already
        # observed. Prefix them so they cannot be mistaken for detected changes.
        trigger_details.extend(
            f"Revalidate after material {cls._humanize(trigger).lower()} change"
            for trigger in profile.revalidation_triggers
        )
        if not trigger_details:
            trigger_details.append("Reassess after a material claim-scoped evidence or analytical state change")

        relationships = list(profile.elite_relationships)

        evidence_count_text = f"{evidence_count:,} eligible Registry object(s)"
        source_count_text = f" from {source_count:,} identified source(s)" if source_count is not None else ""
        metric_text = ""
        if metric_total is not None:
            eligible_metric_text = "not reported" if eligible_metric_count is None else f"{eligible_metric_count:,}"
            metric_text = f" The source-metric inventory contains {metric_total:,} record(s), of which {eligible_metric_text} currently meet the claim's supporting-input eligibility contract."
        performance_text = (
            f" TPS reports {int(trade_count):,} claim-scoped trades."
            if uses_tps and has_performance and trade_count is not None else ""
        )
        conflict_text = f" {conflicts:,} unresolved reconciliation conflict(s) constrain reliance." if conflicts else ""
        explanation = (
            f"{profile.claim_type.title()} claim #{claim_id if claim_id is not None else 'unidentified'} "
            f"version {version_number if version_number is not None else 'unidentified'} synthesizes {evidence_count_text}{source_count_text}."
            + performance_text + metric_text + conflict_text
            + f" TVS currently reports {cls._humanize(band) if band else cls._humanize(verification_state) if verification_state else 'an unestablished verification posture'}. "
            "This is a claim-level synthesis of materialized state, not an independent institutional Trust Intelligence verdict."
        )

        improvement_priorities = list(improvement_priorities)
        if class_coverage is not None and class_coverage < 1:
            improvement_priorities.insert(0, "Improve coverage of evidence classes required by this claim's canonical contract.")
        if uses_tps and order_execution_conversion is not None and order_execution_conversion < 1:
            improvement_priorities.insert(0, "Reconcile order and execution representation before treating trading execution evidence as complete.")
        if metric_total is not None and eligible_metric_count == 0:
            improvement_priorities.insert(0, "Resolve missing native keys, source schema/method metadata, approved mappings, claim applicability, measurement periods and quantity dimensions before source metrics can support this claim.")
        if conflicts:
            improvement_priorities.insert(0, "Resolve claim-scoped reconciliation conflicts before increasing reliance.")
        improvement_priorities = list(dict.fromkeys(improvement_priorities))[:5]

        dependencies_list = [
            "Claim-scoped evidence population",
            "Claim-type analytical families",
            "Evidence Reasoning reconciliation state",
            "TVS claim-specific verification state",
            "Temporal Trust dependency and revalidation state",
        ]
        if uses_tps:
            dependencies_list.insert(1, "TPS claim-specific performance state")
        dependencies = tuple(dependencies_list)

        return TrustIntelligenceClaimSynthesis(
            materialization_status="CLAIM_CONTRIBUTION_SYNTHESIZED",
            state="AVAILABLE",
            current_trust_state=current_trust_state,
            historical_trust_state=historical_label,
            trust_trend=trend,
            revalidation_trigger_state=revalidation_state,
            confidence=confidence,
            synthesis_status="CLAIM_LEVEL_SYNTHESIS",
            explanation=explanation,
            improvement_priorities=tuple(improvement_priorities),
            revalidation_reasons=tuple(dict.fromkeys(revalidation_reasons)),
            dependencies=dependencies,
            trust_drivers=tuple(dict.fromkeys(drivers)),
            revalidation_triggers=tuple(dict.fromkeys(trigger_details)),
            elite_relationships=tuple(dict.fromkeys(relationships)),
            metadata={
                "effective_drivers": tuple(dict.fromkeys(drivers)),
                "effective_revalidation_triggers": tuple(dict.fromkeys(trigger_details)),
                "effective_relationships": tuple(dict.fromkeys(relationships)),
                "engine": cls.NAME,
                "claim_type": claim_type,
                "claim_id": claim_id,
                "version_number": version_number,
                "historical_state_count": len(historical_states),
                "event_count": len(events),
                "historical_states": tuple(
                    dict(item)
                    for item in historical_states
                    if isinstance(item, Mapping)
                ),
            },
        )

    @classmethod
    def _synthesize_cross_pillar(
        cls,
        *,
        claim_id: int | None,
        version_number: int | None,
        current_state: Mapping[str, Any],
        historical_states: Sequence[Mapping[str, Any]],
        events: Sequence[Mapping[str, Any] | str],
        pillar_states: Mapping[str, Mapping[str, Any]] | None,
    ) -> TrustIntelligenceClaimSynthesis:
        """Adapt the canonical Elite TI domain result to the UCS claim contract.

        Claim Operations remains the orchestration/read-model boundary. The
        state synthesis itself is delegated to the Trust Intelligence domain
        service so TI does not retain a second competing methodology here.
        """
        pillars = pillar_states if isinstance(pillar_states, Mapping) else {}

        if not pillars:
            return TrustIntelligenceClaimSynthesis(
                materialization_status="NOT_MATERIALIZED",
                state="UNAVAILABLE",
                current_trust_state="NOT_ESTABLISHED",
                historical_trust_state=cls._historical_label(historical_states),
                trust_trend=cls._trend(
                    historical_states=historical_states,
                    current_state="NOT_ESTABLISHED",
                ),
                revalidation_trigger_state=(
                    "NOT_ESTABLISHED" if not events else "REVIEW_RECOMMENDED"
                ),
                confidence="LIMITED",
                synthesis_status="NOT_PERFORMED",
                explanation=(
                    "Trust Intelligence requires the canonical lower-pillar state projection before synthesis can be established."
                ),
                improvement_priorities=(
                    "Supply the canonical lower-pillar claim states required for synthesis.",
                ),
                revalidation_reasons=tuple(cls._event_reasons(events)),
                dependencies=tuple(sorted(
                    dict.fromkeys(
                        (
                            "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING",
                            "RISK", "GOVERNANCE", "DUE_DILIGENCE", "TRANSPARENCY",
                            "INTEGRITY", "COMPLIANCE", "REPUTATION",
                        )
                    )
                )),
                metadata={
                    "engine": cls.NAME,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "methodology_version": TrustIntelligenceService.METHODOLOGY_VERSION,
                },
            )

        result = TrustIntelligenceService.synthesize(
            pillar_states=pillars,
            historical_states=historical_states,
            events=events,
            workspace_id=current_state.get("workspace_id"),
            claim_id=claim_id,
            version_number=version_number,
        )
        canonical = result.state

        established = sum(
            1 for pillar in canonical.pillar_states if pillar.pillar_posture == "ESTABLISHED"
        )
        limited = sum(
            1 for pillar in canonical.pillar_states if pillar.pillar_posture == "LIMITED"
        )
        unavailable = sum(
            1 for pillar in canonical.pillar_states
            if pillar.pillar_posture == "INSUFFICIENT"
        )

        return TrustIntelligenceClaimSynthesis(
            materialization_status="CROSS_PILLAR_SYNTHESIZED",
            state="AVAILABLE",
            current_trust_state=canonical.current_state,
            historical_trust_state=canonical.historical_state,
            trust_trend=canonical.trend,
            revalidation_trigger_state=canonical.revalidation_trigger_state,
            confidence=canonical.confidence,
            synthesis_status="ELITE_CROSS_PILLAR_SYNTHESIS",
            pillar_count=len(canonical.pillar_states),
            established_pillar_count=established,
            limited_pillar_count=limited,
            unavailable_pillar_count=unavailable,
            explanation=(
                "Trust Intelligence state is synthesized from the canonical current state of the eleven lower pillars. TVS remains verification authority; no lower-pillar analytics or verification is recalculated by TI."
            ),
            improvement_priorities=canonical.readiness.limitations
            or (
                "Maintain current lower-pillar canonical state and revalidate on material change.",
            ),
            revalidation_reasons=canonical.decision_context.revalidation_reasons,
            dependencies=tuple(p.pillar for p in canonical.pillar_states),
            trust_drivers=canonical.drivers,
            revalidation_triggers=canonical.revalidation_triggers,
            elite_relationships=(
                "TI_DEPENDS_ON_CANONICAL_LOWER_PILLAR_STATE",
                "TI_STATE_GOVERNED_BY_TVS_VERIFICATION_CONTEXT",
                "TI_TEMPORAL_STATE_GOVERNED_BY_TEMPORAL_TRUST",
            ),
            metadata={
                "engine": cls.NAME,
                "domain_engine": TrustIntelligenceService.NAME,
                "claim_id": claim_id,
                "version_number": version_number,
                "methodology_version": canonical.methodology_version,
                "canonical_state": {
                    "current_state": canonical.current_state,
                    "historical_state": canonical.historical_state,
                    "trend": canonical.trend,
                    "stability": canonical.stability,
                    "confidence": canonical.confidence,
                    "coverage": dict(canonical.coverage),
                    "dependency_health": dict(canonical.dependency_health),
                    "confidence_dimensions": dict(canonical.confidence_dimensions),
                    "readiness": {
                        "state": canonical.readiness.state,
                        "basis": canonical.readiness.basis,
                        "blockers": canonical.readiness.blockers,
                        "limitations": canonical.readiness.limitations,
                    },
                    "decision_context": {
                        "state_basis": canonical.decision_context.state_basis,
                        "primary_drivers": canonical.decision_context.primary_drivers,
                        "material_limitations": canonical.decision_context.material_limitations,
                        "affected_pillars": canonical.decision_context.affected_pillars,
                        "revalidation_reasons": canonical.decision_context.revalidation_reasons,
                    },
                },
                "pillar_states": tuple(
                    {
                        "pillar": p.pillar,
                        "claim_id": p.claim_id,
                        "version_number": p.version_number,
                        "lifecycle": p.lifecycle,
                        "snapshot_id": p.snapshot_id,
                        "snapshot_generated_at": p.snapshot_generated_at,
                        "snapshot_state": p.snapshot_state,
                        "verification_state": p.verification_state,
                        "verification_band": p.verification_band,
                        "certificate_id": p.certificate_id,
                        "verified_at": p.verified_at,
                        "analytics_materialized": p.analytics_materialized,
                        "dependency_health": p.dependency_health,
                        "pillar_posture": p.pillar_posture,
                        "limitations": p.limitations,
                    }
                    for p in canonical.pillar_states
                ),
                "historical_states": tuple(
                    dict(item) for item in historical_states if isinstance(item, Mapping)
                ),
                "observations": tuple(canonical.observations),
                "formula_discipline": dict(result.metadata.get("formula_discipline") or {}),
            },
        )

    @classmethod
    def _current_state_from_claim(
        cls,
        *,
        band: str,
        verification_state: str,
        evidence_count: int,
        has_performance: bool,
        has_analytics: bool,
    ) -> str:
        if band in {"INSUFFICIENT", "INCONCLUSIVE", "BLOCKED"}:
            return "INSUFFICIENT"
        if band in {"LIMITED", "DEVELOPING", "REVIEW"}:
            return "LIMITED"
        if band in {"SUPPORTED", "ACCEPTABLE", "VERIFIED", "STRONG"}:
            return "SUPPORTED"
        if verification_state in {"V2 SCORE READY", "SCORE READY"}:
            if evidence_count and (has_performance or has_analytics):
                return "SUPPORTED"
            return "DEVELOPING"
        if evidence_count:
            return "DEVELOPING"
        return "NOT_ESTABLISHED"

    @classmethod
    def _historical_label(
        cls,
        historical_states: Sequence[Mapping[str, Any]],
    ) -> str:
        if not historical_states:
            return "NO_PRIOR_GOVERNED_TRUST_STATE"
        latest = historical_states[-1]
        value = cls._normalize(
            latest.get("current_trust_state")
            or latest.get("trust_state")
            or latest.get("verification_band")
            or latest.get("state")
        )
        return value or "PRIOR_STATE_PRESENT"

    @classmethod
    def _trend(
        cls,
        *,
        historical_states: Sequence[Mapping[str, Any]],
        current_state: str,
    ) -> str:
        if not historical_states:
            return "INSUFFICIENT_HISTORY"

        previous = cls._normalize(
            historical_states[-1].get("current_trust_state")
            or historical_states[-1].get("trust_state")
            or historical_states[-1].get("verification_band")
            or historical_states[-1].get("state")
        )
        current_score = cls._SEVERITY.get(
            cls._normalize(current_state),
            0,
        )
        previous_score = cls._SEVERITY.get(
            previous,
            0,
        )

        if current_score > previous_score:
            return "IMPROVING"
        if current_score < previous_score:
            return "DETERIORATING"
        return "STABLE"

    @classmethod
    def _event_reasons(
        cls,
        events: Sequence[Mapping[str, Any] | str],
    ) -> list[str]:
        reasons: list[str] = []
        for event in events:
            raw = (
                event.get("type")
                or event.get("event_type")
                or event.get("name")
                if isinstance(event, Mapping)
                else event
            )
            normalized = str(raw or "").strip().upper().replace("-", "_").replace(" ", "_")
            if normalized in cls._REVALIDATION_EVENTS:
                reasons.append(
                    f"Material event observed: {normalized.replace('_', ' ').title()}."
                )
        return reasons

    @classmethod
    def _improvement_priorities(
        cls,
        *,
        band: str,
        verification_state: str,
        current_state: Mapping[str, Any],
        has_findings: bool,
    ) -> list[str]:
        priorities: list[str] = []
        if band in {"LIMITED", "DEVELOPING"}:
            priorities.append(
                "Strengthen the evidence coverage, authority, reconciliation, integrity, "
                "transparency and governance conditions represented by the current verification state."
            )
        elif band in {"INSUFFICIENT", "INCONCLUSIVE", "BLOCKED"}:
            priorities.append(
                "Resolve the evidence or verification conditions preventing higher-assurance reliance."
            )
        else:
            priorities.append(
                "Maintain the current claim evidence and verification posture and revalidate after material change."
            )

        if has_findings:
            priorities.append(
                "Address material claim findings and their recommendations before higher-assurance reliance."
            )

        if not verification_state:
            priorities.append(
                "Maintain an explicit claim-specific verification state so downstream synthesis remains attributable."
            )

        return priorities

    @classmethod
    def _claim_confidence(
        cls,
        *,
        band: str,
        verification_state: str,
        evidence_count: int,
        historical_states: Sequence[Mapping[str, Any]],
    ) -> str:
        if band in {"INSUFFICIENT", "INCONCLUSIVE", "BLOCKED"}:
            return "LIMITED"
        if band in {"LIMITED", "DEVELOPING", "REVIEW"}:
            return "MODERATE"
        if evidence_count and (
            band in {"SUPPORTED", "ACCEPTABLE", "VERIFIED", "STRONG"}
            or verification_state in {"V2 SCORE READY", "SCORE READY"}
        ):
            return "HIGH" if historical_states else "MODERATE"
        return "LIMITED"

    @staticmethod
    def _normalize(value: Any) -> str:
        return str(value or "").strip().upper().replace("-", "_").replace(" ", "_")

    @staticmethod
    def _number(value: Any) -> int:
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _nullable_int(value: Any) -> int | None:
        if value is None or isinstance(value, bool):
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _nullable_float(value: Any) -> float | None:
        if value is None or isinstance(value, bool):
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if number == number and number not in (float("inf"), float("-inf")) else None

    @staticmethod
    def _humanize(value: Any) -> str:
        return str(value or "").strip().replace("_", " ").replace("-", " ").title() or "Not available"
