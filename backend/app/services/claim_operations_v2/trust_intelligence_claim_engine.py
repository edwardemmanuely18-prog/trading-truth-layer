from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence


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
        band = cls._normalize(
            current_state.get("verification_band")
        )
        verification_state = cls._normalize(
            current_state.get("verification_state")
        )
        evidence_count = cls._number(
            current_state.get("evidence_objects")
        )
        has_performance = bool(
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

        trade_count = cls._number(current_state.get("trade_count"))
        net_profit = cls._number(current_state.get("net_profit"))
        profit_factor = cls._number(current_state.get("profit_factor"))
        execution_count = cls._number(current_state.get("execution_count"))
        order_count = cls._number(current_state.get("order_count"))
        order_execution_conversion = cls._number(current_state.get("order_execution_conversion"))
        execution_trade_conversion = cls._number(current_state.get("execution_trade_conversion"))
        conflicts = int(current_state.get("unresolved_conflicts") or 0)
        class_coverage = cls._number(current_state.get("evidence_class_coverage_ratio"))
        required_coverage = cls._number(current_state.get("required_evidence_coverage_ratio"))

        drivers: list[str] = []
        if has_performance and trade_count is not None:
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
            drivers.append("Execution integrity: " + "; ".join(execution_detail) + ".")
        if class_coverage is not None:
            drivers.append(f"Evidence-class representation: {class_coverage:.0%} of required evidence classes observed in the claim-mapped population.")
        if conflicts:
            drivers.append(f"Reconciliation state: {conflicts:,} unresolved claim-scoped conflicts remain.")
        if band:
            drivers.append(f"Verification boundary: TVS band = {band}; state = {verification_state or 'not established'}.")
        if not drivers:
            drivers.append("The claim-facing synthesis has no additional material driver beyond the canonical state exposed by the snapshot.")

        trigger_details = [
            str(item) for item in current_state.get("revalidation_triggers", ()) or ()
            if str(item).strip()
        ]
        if conflicts:
            trigger_details.append("Reconciliation break")
        if band in {"LIMITED", "DEVELOPING", "INSUFFICIENT", "INCONCLUSIVE", "BLOCKED"}:
            trigger_details.append("Verification posture change")
        if required_coverage is not None and required_coverage < 1:
            trigger_details.append("Required evidence coverage change")
        if not trigger_details:
            trigger_details.append("Material evidence or analytical state change")

        relationships = [
            "Claim → TPS performance",
            "Claim → execution evidence",
            "Claim → evidence reasoning",
            "Claim → TVS verification",
        ]

        explanation = (
            f"{claim_type.title()} claim #{claim_id if claim_id is not None else 'unidentified'} "
            f"version {version_number if version_number is not None else 'unidentified'} contributes a {current_trust_state.lower().replace('_', ' ')} trust state from materialized claim facts. "
            + (f"The current evidence/analytics state includes {int(trade_count):,} TPS trades. " if trade_count is not None else "")
            + (f"{conflicts:,} unresolved reconciliation conflicts constrain reliance. " if conflicts else "")
            + f"TVS currently reports {band or verification_state or 'an unestablished verification posture'}. "
            "This is a claim-level contribution, not an institutional Trust Intelligence verdict."
        )

        improvement_priorities = list(improvement_priorities)
        if class_coverage is not None and class_coverage < 1:
            improvement_priorities.insert(0, "Increase observed coverage of the claim-required evidence classes represented in the canonical evidence population.")
        if order_execution_conversion is not None and order_execution_conversion < 1:
            improvement_priorities.insert(0, "Resolve order-to-execution representation gaps before treating execution evidence as complete.")
        if conflicts:
            improvement_priorities.insert(0, "Resolve the claim-scoped reconciliation conflicts that currently constrain representation and reliance.")
        improvement_priorities = list(dict.fromkeys(improvement_priorities))[:4]

        dependencies = (
            "Claim-scoped evidence population",
            "TPS claim-specific performance state",
            "Evidence Reasoning reconciliation state",
            "TVS claim-specific verification state",
        )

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
        pillars = (
            pillar_states
            if isinstance(pillar_states, Mapping)
            else {}
        )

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
                    "NOT_ESTABLISHED"
                    if not events
                    else "REVIEW_RECOMMENDED"
                ),
                confidence="LIMITED",
                synthesis_status="NOT_PERFORMED",
                explanation=(
                    "Trust Intelligence claim synthesis requires explicit "
                    "cross-pillar claim states. No lower-pillar state set was supplied."
                ),
                improvement_priorities=(
                    "Supply the canonical lower-pillar claim states required for synthesis.",
                ),
                revalidation_reasons=tuple(cls._event_reasons(events)),
                dependencies=(
                    "Identity claim state",
                    "Infrastructure claim state",
                    "Financial claim state",
                    "Trading claim state",
                    "Risk claim state",
                    "Governance claim state",
                    "Due Diligence claim state",
                    "Transparency claim state",
                    "Integrity claim state",
                    "Compliance claim state",
                    "Reputation claim state",
                ),
                metadata={
                    "engine": cls.NAME,
                    "claim_id": claim_id,
                    "version_number": version_number,
                },
            )

        scores: list[int] = []
        established = 0
        limited = 0
        unavailable = 0
        dependencies: list[str] = []

        for pillar_name, pillar in pillars.items():
            state = cls._normalize(
                pillar.get("verification_band")
                or pillar.get("state")
                or pillar.get("trust_state")
            )
            score = cls._SEVERITY.get(state, 0)
            scores.append(score)
            if score >= 3:
                established += 1
            elif score in (1, 2):
                limited += 1
            else:
                unavailable += 1
            dependencies.append(str(pillar_name))

        average = (
            sum(scores) / len(scores)
            if scores
            else 0.0
        )

        current = (
            "STRONG"
            if average >= 3.5 and unavailable == 0
            else "SUPPORTED"
            if average >= 2.75 and unavailable <= max(1, len(scores) // 5)
            else "LIMITED"
            if average >= 1.75
            else "INSUFFICIENT"
        )

        historical_label = cls._historical_label(
            historical_states
        )
        trend = cls._trend(
            historical_states=historical_states,
            current_state=current,
        )

        reasons = list(
            cls._event_reasons(events)
        )
        if limited or unavailable:
            reasons.append(
                f"{limited} lower-pillar state(s) are limited and "
                f"{unavailable} are unavailable."
            )

        revalidation_state = (
            "REVIEW_RECOMMENDED"
            if reasons
            else "NO_MATERIAL_TRIGGER_OBSERVED"
        )

        improvement = []
        if unavailable:
            improvement.append(
                "Establish the unavailable lower-pillar claim states before treating "
                "the synthesis as a complete institutional trust posture."
            )
        if limited:
            improvement.append(
                "Strengthen limited lower-pillar verification states and resolve their "
                "stated evidence or verification constraints."
            )
        if not improvement:
            improvement.append(
                "Maintain the established lower-pillar evidence and verification states "
                "and reassess when material conditions change."
            )

        confidence = (
            "HIGH"
            if established == len(scores) and scores
            else "MODERATE"
            if established + limited == len(scores) and established >= max(1, len(scores) // 2)
            else "LIMITED"
        )

        return TrustIntelligenceClaimSynthesis(
            materialization_status="CROSS_PILLAR_SYNTHESIZED",
            state="AVAILABLE",
            current_trust_state=current,
            historical_trust_state=historical_label,
            trust_trend=trend,
            revalidation_trigger_state=revalidation_state,
            confidence=confidence,
            synthesis_status="CROSS_PILLAR_SYNTHESIS",
            pillar_count=len(scores),
            established_pillar_count=established,
            limited_pillar_count=limited,
            unavailable_pillar_count=unavailable,
            explanation=(
                "Trust Intelligence synthesis is based on explicit lower-pillar "
                "claim states supplied to this claim-facing engine. The engine does "
                "not independently verify those states."
            ),
            improvement_priorities=tuple(improvement),
            revalidation_reasons=tuple(dict.fromkeys(reasons)),
            dependencies=tuple(
                sorted(
                    dict.fromkeys(dependencies)
                )
            ),
            metadata={
                "engine": cls.NAME,
                "claim_id": claim_id,
                "version_number": version_number,
                "pillar_count": len(scores),
                # Historical state is already supplied as canonical claim context.
                # Preserve it for downstream read-only visualization without
                # inventing timeline observations.
                "historical_states": tuple(
                    dict(item)
                    for item in historical_states
                    if isinstance(item, Mapping)
                ),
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
