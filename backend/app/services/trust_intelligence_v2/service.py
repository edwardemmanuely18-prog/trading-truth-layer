from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
from dataclasses import asdict, is_dataclass
from datetime import datetime
from typing import Any, Iterable, Mapping, Sequence

from .models import (
    CanonicalTrustIntelligenceState,
    TIDecisionContext,
    TIDiligenceDelta,
    TIPillarInput,
    TIPillarState,
    TICanonicalDependency,
    TICanonicalSnapshot,
    TIReadiness,
    TISynthesisResult,
    TIStateDetermination,
)
from .graph_projection import TIEliteGraphProjector
from .domain_contract import build_institutional_domain_payload, PUBLIC_CONTRACT_VERSION
from .cross_pillar_state import project as project_cross_pillar_state
from .institutional_state import project as project_institutional_state
from .composition import project as project_composition
from .coverage_confidence import project as project_coverage_confidence
from .stability_trend import project as project_stability_trend
from .observations import project as project_observations
from .revalidation import project as project_revalidation
from .decision_context import project as project_decision_context
from .pillar_intelligence import build_pillar_intelligence, build_relationships
from .profiles import (
    BLOCKING_SNAPSHOT_STATES,
    BLOCKING_VERIFICATION_BANDS,
    BLOCKING_VERIFICATION_STATES,
    CURRENT_SNAPSHOT_STATES,
    DEVELOPING_VERIFICATION_BANDS,
    DEVELOPING_VERIFICATION_STATES,
    ESTABLISHED_VERIFICATION_BANDS,
    ESTABLISHED_VERIFICATION_STATES,
    LIMITING_VERIFICATION_BANDS,
    LIMITING_VERIFICATION_STATES,
    METHODOLOGY_VERSION,
    STALE_SNAPSHOT_STATES,
    TRUST_INTELLIGENCE_PILLARS,
    STATE_SELECTION_RULE_VERSION,
    classify_pillar_posture,
)

class TrustIntelligenceService:
    """Canonical Elite Trust Intelligence state synthesis.

    This service is deliberately a synthesis consumer. It does not calculate
    lower-pillar analytics, issue TVS verification, persist raw evidence, or
    recursively materialize lower claims.
    """

    NAME = "TrustIntelligenceService"
    METHODOLOGY_VERSION = METHODOLOGY_VERSION
    SNAPSHOT_CONTRACT_VERSION = "TI-ELITE-V2-SNAPSHOT-1.0"
    ANALYTICS_CONTRACT_VERSION = "TI-ELITE-V2-ANALYTICS-1.0"
    PUBLIC_CONTRACT_VERSION = PUBLIC_CONTRACT_VERSION

    @classmethod
    def synthesize(
        cls,
        *,
        pillar_states: Mapping[str, Mapping[str, Any]] | None,
        historical_states: Sequence[Mapping[str, Any]] = (),
        events: Sequence[Mapping[str, Any] | str] = (),
        temporal_state: Mapping[str, Any] | None = None,
        generated_at: str | None = None,
        workspace_id: int | None = None,
        claim_id: int | None = None,
        version_number: int | None = None,
        workspace_claim_monitoring: Mapping[str, Any] | None = None,
    ) -> TISynthesisResult:
        normalized = cls._normalize_pillar_inputs(pillar_states or {})
        observed = {item.pillar: item for item in normalized}
        pillar_intelligence: dict[str, Mapping[str, Any]] = {
            pillar: build_pillar_intelligence(pillar=pillar, raw=(observed[pillar].raw if pillar in observed else {}))
            for pillar in TRUST_INTELLIGENCE_PILLARS
        }

        pillars: list[TIPillarState] = []
        for pillar_name in TRUST_INTELLIGENCE_PILLARS:
            raw = observed.get(pillar_name)
            if raw is None:
                pillars.append(
                    TIPillarState(
                        pillar=pillar_name,
                        claim_id=None,
                        version_number=None,
                        lifecycle="MISSING",
                        snapshot_id=None,
                        snapshot_generated_at=None,
                        snapshot_state="MISSING",
                        verification_state="NOT_REPORTED",
                        verification_band="NOT_REPORTED",
                        certificate_id=None,
                        verified_at=None,
                        analytics_materialized=False,
                        dependency_health="MISSING",
                        pillar_posture="INSUFFICIENT",
                        limitations=(
                            "Required lower-pillar state was not supplied to Trust Intelligence.",
                        ),
                        intelligence=pillar_intelligence.get(pillar_name, {}),
                        analytics_state="UNAVAILABLE",
                        freshness_state="MISSING",
                        dependency_state="MISSING",
                        coverage_state="MISSING",
                        authority_state="UNESTABLISHED",
                        revalidation_state="NOT_ESTABLISHED",
                        provenance={
                            "source_system": "TRUST_INTELLIGENCE",
                            "source_projection": "CANONICAL_UCS_CROSS_PILLAR_PROJECTION",
                            "pillar_state_basis": "MISSING_CANONICAL_LOWER_PILLAR_STATE",
                            "owner": "TRUST_INTELLIGENCE",
                        },
                    )
                )
            else:
                pillars.append(cls._build_pillar_state(raw, intelligence=pillar_intelligence.get(pillar_name, {})))

        coverage = cls._coverage(pillars)
        dependency_health = cls._dependency_health(pillars)
        current_state, state_reasons, state_determination = cls._institutional_state(pillars)
        temporal_context = cls._temporal_context(temporal_state, historical_states)
        historical_state = cls._historical_state(historical_states)
        if temporal_context.get("prior_state") and historical_state == "NO_PRIOR_GOVERNED_TRUST_STATE":
            historical_state = str(temporal_context["prior_state"])
        comparison_context = {
            "prior_observed_at": temporal_context.get("prior_generated_at"),
            "prior_timestamp_basis": temporal_context.get("prior_timestamp_basis"),
            "prior_methodology_version": temporal_context.get("prior_methodology_version"),
            "current_observed_at": generated_at,
            "current_timestamp_basis": "CANONICAL_TI_SNAPSHOT_GENERATED_AT" if generated_at is not None else "NOT_SUPPLIED",
            "current_methodology_version": METHODOLOGY_VERSION,
        }
        trend = cls._trend(
            historical_states,
            current_state,
            prior_state=temporal_context.get("prior_state"),
            **comparison_context,
        )
        stability = cls._stability(
            historical_states,
            current_state,
            prior_state=temporal_context.get("prior_state"),
            **comparison_context,
        )
        confidence, confidence_dimensions = cls._confidence(
            pillars=pillars,
            coverage=coverage,
            dependency_health=dependency_health,
        )
        readiness = cls._readiness(
            current_state=current_state,
            pillars=pillars,
            coverage=coverage,
            confidence=confidence,
        )

        event_observations = cls._observations(events)
        # Events and pillar conditions remain diagnostic observations. They do not,
        # by themselves, establish Temporal Trust's formal revalidation decision.
        diagnostic_trigger_observations = cls._unique((
            *cls._event_revalidation_triggers(events),
            *cls._pillar_revalidation_triggers(pillars),
        ))
        temporal_triggers = cls._temporal_revalidation_triggers(temporal_state)
        # Retain diagnostic trigger observations for traceability and existing
        # state consumers, but determine the formal status from Temporal Trust
        # fields only (the UI projection separates candidates from formal triggers).
        revalidation_triggers = cls._unique((*diagnostic_trigger_observations, *temporal_triggers))
        explicit_temporal_revalidation_state = cls._normalize(
            temporal_context.get("revalidation_status")
            or temporal_context.get("revalidation_state")
            or temporal_context.get("trigger_state")
        )
        if explicit_temporal_revalidation_state in {"REVALIDATION_REQUIRED", "REVALIDATION_TRIGGERED", "REQUIRED", "TRIGGERED"}:
            revalidation_trigger_state = "REVALIDATION_REQUIRED"
        elif explicit_temporal_revalidation_state in {"REVIEW_RECOMMENDED", "NOT_REQUIRED", "NO_MATERIAL_TRIGGER_OBSERVED", "NOT_ESTABLISHED"}:
            revalidation_trigger_state = explicit_temporal_revalidation_state
        elif temporal_context.get("revalidation_required_supplied") and temporal_context.get("revalidation_required") is True:
            revalidation_trigger_state = "REVALIDATION_REQUIRED"
        elif temporal_context.get("revalidation_required_supplied") and temporal_context.get("revalidation_required") is False:
            revalidation_trigger_state = "NOT_REQUIRED"
        elif temporal_context.get("evaluation_status") != "ESTABLISHED":
            # Absence of Temporal Trust state is not evidence that no trigger exists.
            revalidation_trigger_state = "NOT_ESTABLISHED"
        else:
            # A current trust posture and locally observed events do not authorize TI
            # to create a Temporal Trust decision or infer that review is required.
            revalidation_trigger_state = "NOT_ESTABLISHED"

        drivers = cls._drivers(pillars)
        limitations = cls._limitations(
            pillars=pillars,
            coverage=coverage,
            confidence_dimensions=confidence_dimensions,
        )
        affected_pillars = tuple(
            pillar.pillar
            for pillar in pillars
            if pillar.snapshot_state != "CURRENT"
            or pillar.pillar_posture in {"LIMITED", "INSUFFICIENT"}
        )
        diligence_delta = cls._diligence_delta(
            historical_states=historical_states,
            current_state=current_state,
            current_confidence=confidence,
            current_readiness=readiness.state,
            affected_pillars=affected_pillars,
            revalidation_trigger_state=revalidation_trigger_state,
        )
        decision_context = TIDecisionContext(
            state_basis=tuple(cls._unique(state_reasons)),
            primary_drivers=tuple(drivers),
            material_limitations=tuple(limitations),
            affected_pillars=affected_pillars,
            revalidation_reasons=tuple(cls._unique((*diagnostic_trigger_observations, *revalidation_triggers))),
            diligence_delta_status=diligence_delta.status,
        )
        pillar_intelligence = {
            pillar.pillar: dict(pillar.intelligence)
            for pillar in pillars
        }
        pillar_relationships = build_relationships(pillar_intelligence)

        canonical_state = CanonicalTrustIntelligenceState(
            current_state=current_state,
            confidence=confidence,
            historical_state=historical_state,
            trend=trend,
            stability=stability,
            readiness=readiness,
            coverage=coverage,
            dependency_health=dependency_health,
            confidence_dimensions=confidence_dimensions,
            pillar_states=tuple(pillars),
            pillar_intelligence=pillar_intelligence,
            pillar_relationships=pillar_relationships,
            workspace_claim_monitoring=dict(workspace_claim_monitoring or {}),
            drivers=tuple(drivers),
            limitations=tuple(limitations),
            decision_context=decision_context,
            state_determination=state_determination,
            diligence_delta=diligence_delta,
            revalidation_trigger_state=revalidation_trigger_state,
            revalidation_triggers=tuple(revalidation_triggers),
            contextual_reconsideration_reasons=tuple(diagnostic_trigger_observations),
            formal_temporal_triggers=tuple(temporal_triggers),
            observations=tuple(event_observations),
            methodology_version=METHODOLOGY_VERSION,
        )

        metadata = {
            "engine": cls.NAME,
            "methodology_version": METHODOLOGY_VERSION,
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "generated_at": generated_at,
            "lower_pillar_count": len(TRUST_INTELLIGENCE_PILLARS),
            "formula_discipline": {
                "numeric_averaging": False,
                "universal_trust_score": False,
                "frontend_calculation": False,
            },
            "canonical_owner": "TRUST_INTELLIGENCE",
            "verification_owner": "TVS",
            "analytics_owner": "DAS",
            "performance_owner": "TPS",
            "temporal_owner": "TEMPORAL_TRUST",
            "temporal_context": temporal_context,
            "historical_states": tuple(item for item in historical_states if isinstance(item, Mapping)),
            "events": tuple(item for item in events if isinstance(item, (Mapping, str))),
            "snapshot_contract_version": cls.SNAPSHOT_CONTRACT_VERSION,
            "analytics_contract_version": cls.ANALYTICS_CONTRACT_VERSION,
            "diligence_delta_status": diligence_delta.status,
            "diligence_delta_basis": diligence_delta.basis,
            "pillar_intelligence": pillar_intelligence,
            "pillar_relationships": pillar_relationships,
            "workspace_claim_monitoring": dict(workspace_claim_monitoring or {}),
        }
        return TISynthesisResult(state=canonical_state, metadata=metadata)

    @classmethod
    def _normalize_pillar_inputs(
        cls,
        pillar_states: Mapping[str, Mapping[str, Any]],
    ) -> tuple[TIPillarInput, ...]:
        normalized: list[TIPillarInput] = []
        for raw_name, raw in pillar_states.items():
            if not isinstance(raw, Mapping):
                continue
            pillar = cls._normalize(raw_name)
            if pillar not in TRUST_INTELLIGENCE_PILLARS:
                continue
            normalized.append(TIPillarInput(pillar=pillar, raw=dict(raw)))
        return tuple(normalized)

    @classmethod
    def _build_pillar_state(
        cls,
        input_value: TIPillarInput,
        *,
        intelligence: Mapping[str, Any] | None = None,
    ) -> TIPillarState:
        raw = input_value.raw
        snapshot_state = cls._normalize(raw.get("snapshot_state")) or "UNRESOLVED"
        verification_state = cls._normalize(raw.get("verification_state")) or "NOT_REPORTED"
        verification_band = cls._normalize(raw.get("verification_band")) or "NOT_REPORTED"
        lifecycle = cls._normalize(
            raw.get("claim_status") or raw.get("lifecycle")
        ) or "UNKNOWN"

        pillar_posture, dependency_health, limitations = classify_pillar_posture(
            snapshot_state=snapshot_state,
            verification_state=verification_state,
            verification_band=verification_band,
        )
        limitations = list(limitations)

        analytics_materialized = bool(
            raw.get("analytics_materialized")
            or raw.get("analytics_snapshot_available")
        )
        analytics_state = (
            cls._normalize(raw.get("analytics_state"))
            or ("AVAILABLE" if analytics_materialized else "UNAVAILABLE")
        )
        freshness_state = (
            cls._normalize(raw.get("freshness_state"))
            or {
                "CURRENT": "CURRENT",
                "STALE": "STALE",
                "MISSING": "MISSING",
                "PROJECTION_ERROR": "ERROR",
                "UNRESOLVED": "UNRESOLVED",
            }.get(snapshot_state, snapshot_state)
        )
        dependency_state = cls._normalize(raw.get("dependency_state")) or dependency_health
        coverage_state = cls._normalize(raw.get("coverage_state")) or (
            "SUPPORTED" if snapshot_state == "CURRENT" and (
                analytics_materialized
                or cls._normalize(raw.get("verification_state")) not in {"", "NOT_REPORTED", "UNKNOWN"}
            ) else snapshot_state
        )
        authority_state = cls._normalize(raw.get("authority_state")) or "NOT_REQUIRED"
        revalidation_state = cls._normalize(raw.get("revalidation_state")) or (
            "REVALIDATION_REQUIRED" if bool(raw.get("revalidation_required")) else "NOT_ESTABLISHED"
        )
        provenance = dict(raw.get("provenance") or {}) if isinstance(raw.get("provenance"), Mapping) else {}
        provenance.setdefault("source_system", raw.get("source") or "CANONICAL_UCS_TRUST_PROJECTION")
        provenance.setdefault("owner", "TRUST_INTELLIGENCE")
        provenance.setdefault("verification_owner", "TVS")
        provenance.setdefault("analytics_owner", "DAS / TPS")
        provenance.setdefault("temporal_owner", "TEMPORAL_TRUST")
        provenance.setdefault("claim_state_owner", "CLAIM_OPERATIONS")

        return TIPillarState(
            pillar=input_value.pillar,
            claim_id=cls._int_or_none(raw.get("claim_id") or raw.get("source_claim_id")),
            version_number=cls._int_or_none(raw.get("version_number")),
            lifecycle=lifecycle,
            snapshot_id=cls._text_or_none(raw.get("snapshot_id")),
            snapshot_generated_at=raw.get("snapshot_generated_at"),
            snapshot_state=snapshot_state,
            verification_state=verification_state,
            verification_band=verification_band,
            certificate_id=cls._text_or_none(raw.get("certificate_id")),
            verified_at=raw.get("verification_verified_at") or raw.get("verified_at"),
            analytics_materialized=analytics_materialized,
            dependency_health=dependency_health,
            pillar_posture=pillar_posture,
            limitations=tuple(cls._unique(limitations)),
            intelligence=dict(intelligence or {}),
            analytics_state=analytics_state,
            freshness_state=freshness_state,
            dependency_state=dependency_state,
            coverage_state=coverage_state,
            authority_state=authority_state,
            revalidation_state=revalidation_state,
            provenance=provenance,
        )

    @classmethod
    def _coverage(cls, pillars: Sequence[TIPillarState]) -> dict[str, Any]:
        required = len(TRUST_INTELLIGENCE_PILLARS)
        selected = sum(1 for p in pillars if p.claim_id is not None)
        current = sum(1 for p in pillars if p.snapshot_state == "CURRENT")
        stale = sum(1 for p in pillars if p.snapshot_state == "STALE")
        missing = sum(1 for p in pillars if p.snapshot_state == "MISSING")
        unavailable = sum(1 for p in pillars if p.snapshot_state == "UNAVAILABLE")
        projection_errors = sum(1 for p in pillars if p.snapshot_state == "PROJECTION_ERROR")
        unresolved = sum(1 for p in pillars if p.snapshot_state == "UNRESOLVED")
        return {
            "required": required,
            "selected": selected,
            "current": current,
            "stale": stale,
            "missing": missing,
            "unavailable": unavailable,
            "projection_error": projection_errors,
            "unresolved": unresolved,
            "current_ratio": current / required if required else None,
        }

    @classmethod
    def _dependency_health(cls, pillars: Sequence[TIPillarState]) -> dict[str, Any]:
        distribution = Counter(p.dependency_health for p in pillars)
        return {
            "all_current": all(p.snapshot_state == "CURRENT" for p in pillars),
            "distribution": dict(sorted(distribution.items())),
            "healthy_count": sum(
                1
                for p in pillars
                if p.dependency_health in {"CURRENT_ESTABLISHED", "CURRENT_DEVELOPING", "CURRENT_LIMITED"}
            ),
        }

    @classmethod
    def _institutional_state(
        cls,
        pillars: Sequence[TIPillarState],
    ) -> tuple[str, tuple[str, ...], TIStateDetermination]:
        """Select the institutional posture using an explicit constraint-priority rule.

        No averaging, voting or hidden winner selection is used. More restrictive
        canonical conditions take precedence over less restrictive posture states.
        Dependency currentness is reported separately and never overrides a lower-
        pillar verification limitation.
        """
        def names(items: Sequence[TIPillarState]) -> tuple[str, ...]:
            return tuple(p.pillar for p in items)

        reasons: list[str] = []
        blocking_snapshot = [p for p in pillars if p.snapshot_state in BLOCKING_SNAPSHOT_STATES]
        blocking = [p for p in pillars if p.pillar_posture == "INSUFFICIENT"]
        stale = [p for p in pillars if p.snapshot_state in STALE_SNAPSHOT_STATES]
        limited = [p for p in pillars if p.pillar_posture == "LIMITED"]
        developing = [p for p in pillars if p.pillar_posture == "DEVELOPING"]
        established = [p for p in pillars if p.pillar_posture == "ESTABLISHED"]
        supported = [
            p for p in pillars
            if p.pillar_posture not in {"INSUFFICIENT", "LIMITED", "DEVELOPING", "ESTABLISHED"}
        ]

        if blocking_snapshot:
            selected = "INSUFFICIENT"
            code = "BLOCKING_DEPENDENCY_CONDITION"
            reasons.extend(f"{p.pillar}: snapshot state is {p.snapshot_state}." for p in blocking_snapshot)
            interpretation = (
                "The institutional posture is INSUFFICIENT because one or more required lower-pillar dependencies "
                "cannot currently support a governed synthesis."
            )
        elif blocking:
            selected = "INSUFFICIENT"
            code = "INSUFFICIENT_PILLAR_POSTURE"
            reasons.extend(
                f"{p.pillar}: verification posture is insufficient ({p.verification_state or p.verification_band})."
                for p in blocking
            )
            interpretation = (
                "The institutional posture is INSUFFICIENT because at least one required lower-pillar verification "
                "posture is insufficient for institutional reliance."
            )
        elif stale or limited:
            selected = "LIMITED"
            code = "LIMITING_CONSTRAINT" if limited else "STALE_DEPENDENCY_CONSTRAINT"
            for p in stale:
                if p.pillar_posture == "LIMITED":
                    reasons.append(f"{p.pillar}: snapshot stale and verification posture is limited.")
                else:
                    reasons.append(f"{p.pillar}: snapshot stale.")
            for p in limited:
                if p not in stale:
                    reasons.append(f"{p.pillar}: limited verification posture.")
            limiting_names = names(limited)
            stale_names = names(stale)
            if limiting_names:
                interpretation = (
                    "The institutional posture is LIMITED because one or more lower-pillar conditions are "
                    "explicitly limited or conditional. Current dependency availability does not override that "
                    "verification constraint."
                )
            else:
                interpretation = (
                    "The institutional posture is LIMITED because a required lower-pillar snapshot is stale. "
                    "Current dependency availability is therefore insufficient for unrestricted institutional reliance."
                )
        elif developing:
            selected = "DEVELOPING"
            code = "DEVELOPING_PILLAR_POSTURE"
            reasons.extend(
                f"{p.pillar}: lower-pillar state remains developing or not yet established."
                for p in developing
            )
            interpretation = (
                "The institutional posture is DEVELOPING because no blocking or limited condition is present, "
                "but one or more lower-pillar states remain developing or not yet established."
            )
        elif len(established) == len(TRUST_INTELLIGENCE_PILLARS):
            selected = "ESTABLISHED"
            code = "ALL_PILLARS_ESTABLISHED"
            reasons.append(
                "All eleven lower-pillar snapshots are current and established by their canonical verification state."
            )
            interpretation = (
                "The institutional posture is ESTABLISHED because every required lower-pillar state is current "
                "and canonically established."
            )
        else:
            selected = "SUPPORTED"
            code = "SUPPORTED_CURRENT_SYNTHESIS"
            reasons.append(
                "All required lower-pillar snapshots are current, but the synthesis does not meet the established-state condition."
            )
            interpretation = (
                "The institutional posture is SUPPORTED because required dependencies are current and no higher-priority "
                "limiting condition was observed, while the full established-state condition is not met."
            )

        determination = TIStateDetermination(
            rule_version=STATE_SELECTION_RULE_VERSION,
            rule_code=code,
            selected_state=selected,
            blocking_pillars=names(blocking_snapshot) if blocking_snapshot else names(blocking),
            limiting_pillars=names(limited),
            stale_pillars=names(stale),
            developing_pillars=names(developing),
            established_pillars=names(established),
            supported_pillars=names(supported),
            evaluated_pillar_count=len(pillars),
            current_dependency_count=sum(1 for p in pillars if p.snapshot_state == "CURRENT"),
            selection_basis=tuple(reasons),
            interpretation=interpretation,
        )
        return selected, tuple(reasons), determination

    @classmethod
    def _confidence(
        cls,
        *,
        pillars: Sequence[TIPillarState],
        coverage: Mapping[str, Any],
        dependency_health: Mapping[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        """Select confidence using the existing canonical rule and expose its trace.

        The trace records the exact branch inputs used by the canonical selector.
        It does not introduce weights or a second browser-side classification rule.
        """
        required = len(TRUST_INTELLIGENCE_PILLARS)
        verification_available = sum(
            1
            for pillar in pillars
            if pillar.verification_state not in {"", "NOT_REPORTED", "UNKNOWN"}
            or pillar.verification_band not in {"", "NOT_REPORTED", "UNKNOWN"}
        )
        established = sum(1 for pillar in pillars if pillar.pillar_posture == "ESTABLISHED")
        limited = sum(1 for pillar in pillars if pillar.pillar_posture == "LIMITED")
        blocked = sum(1 for pillar in pillars if pillar.pillar_posture == "INSUFFICIENT")
        selected = coverage.get("selected")
        current = coverage.get("current")
        healthy_count = dependency_health.get("healthy_count")
        high_branch = (
            established == required
            and verification_available == required
            and current == required
        )
        moderate_branch = (
            blocked == 0
            and selected == required
            and current is not None
            and current >= required - 1
            and verification_available >= required - 1
        )
        dimensions: dict[str, Any] = {
            "evidence_availability": selected / required if required and isinstance(selected, (int, float)) else None,
            "verification_availability": verification_available / required if required else None,
            "freshness": current / required if required and isinstance(current, (int, float)) else None,
            "cross_pillar_completeness": selected / required if required and isinstance(selected, (int, float)) else None,
            "dependency_health": healthy_count / required if required and isinstance(healthy_count, (int, float)) else None,
            "established_pillars": established,
            "limited_pillars": limited,
            "blocked_pillars": blocked,
        }
        if high_branch:
            confidence = "HIGH"
            branch = "HIGH"
            qualifying_change = "No stronger confidence classification is defined by the current canonical rule."
        elif moderate_branch:
            confidence = "MODERATE"
            branch = "MODERATE"
            qualifying_change = (
                "The canonical HIGH branch requires every required pillar posture to be ESTABLISHED, "
                "verification state or band to be available for every required pillar, and every required snapshot to be CURRENT."
            )
        else:
            confidence = "LIMITED"
            branch = "LIMITED"
            qualifying_change = (
                "The canonical MODERATE branch requires zero insufficient pillars, all required dependencies selected, "
                "at least required minus one current snapshots, and verification state or band available for at least required minus one pillars."
            )

        high_checks = (
            ("Every required pillar posture is ESTABLISHED", established, required, established == required),
            ("Verification state or band is available for every required pillar", verification_available, required, verification_available == required),
            ("Every required snapshot is CURRENT", current, required, current == required),
        )
        moderate_checks = (
            ("No pillar is classified INSUFFICIENT", blocked, 0, blocked == 0),
            ("Every required dependency is selected", selected, required, selected == required),
            ("At least required minus one snapshots are CURRENT", current, max(required - 1, 0), current is not None and current >= required - 1),
            ("Verification state or band is available for at least required minus one pillars", verification_available, max(required - 1, 0), verification_available >= required - 1),
        )
        selected_checks = high_checks if branch == "HIGH" else moderate_checks
        positive_conditions = [label for label, _, _, met in (*high_checks, *moderate_checks) if met]
        failed_selected_checks = [
            f"{label}: observed {observed}, required {expected}." if observed is not None
            else f"{label}: not established by the current canonical input."
            for label, observed, expected, met in selected_checks if not met
        ]
        if branch == "HIGH":
            constraining_conditions: list[str] = []
            binding_conditions: list[str] = []
        elif branch == "MODERATE":
            # Moderate is selected only when the Moderate branch qualifies; expose
            # the unmet HIGH criteria as the conditions that bind the classification.
            binding_conditions = [
                f"{label}: observed {observed}, required {expected}." if observed is not None
                else f"{label}: not established by the current canonical input."
                for label, observed, expected, met in high_checks if not met
            ]
            constraining_conditions = list(binding_conditions)
        else:
            binding_conditions = list(failed_selected_checks)
            constraining_conditions = list(failed_selected_checks)
        if limited:
            detail = f"{limited} pillar(s) have a LIMITED canonical posture."
            if detail not in constraining_conditions:
                constraining_conditions.append(detail)
            if branch != "HIGH" and detail not in binding_conditions:
                binding_conditions.append(detail)
        if isinstance(healthy_count, (int, float)) and healthy_count < required:
            detail = f"Dependency health is healthy for {healthy_count} of {required} required pillars."
            if detail not in constraining_conditions:
                constraining_conditions.append(detail)
            if branch != "HIGH" and detail not in binding_conditions:
                binding_conditions.append(detail)
        selected_branch_criteria = high_checks if branch == "HIGH" else moderate_checks
        dimensions["_determination_trace"] = {
            "owner": "TRUST_INTELLIGENCE",
            "rule_id": "CANONICAL_TI_CONFIDENCE_SELECTION",
            "rule_version": "1.0",
            "selected_branch": branch,
            "classification": confidence,
            "inputs": {
                "required": required,
                "selected": selected,
                "current": current,
                "verification_available": verification_available,
                "established_pillars": established,
                "limited_pillars": limited,
                "blocked_pillars": blocked,
                "healthy_dependency_count": healthy_count,
            },
            "positive_conditions": tuple(positive_conditions),
            "constraining_conditions": tuple(constraining_conditions),
            "binding_conditions": tuple(binding_conditions),
            "branch_criteria": tuple(
                {
                    "criterion": label,
                    "observed": observed,
                    "expected": expected,
                    "satisfied": met,
                }
                for label, observed, expected, met in selected_branch_criteria
            ),
            "qualifying_change": qualifying_change,
            "qualifying_change_status": "ESTABLISHED_FROM_CANONICAL_SELECTION_RULE",
            "availability_dimension_semantics": "Availability proportions describe the presence/currentness of required canonical inputs; they are not confidence strength or evidence sufficiency.",
            "interpretation": (
                f"Confidence is {confidence} under canonical rule {branch}. "
                f"The trace records the selected rule branch, its criteria and {len(binding_conditions)} binding condition(s); "
                "no weighted composite score is calculated."
            ),
        }
        return confidence, dimensions

    @classmethod
    def _readiness(
        cls,
        *,
        current_state: str,
        pillars: Sequence[TIPillarState],
        coverage: Mapping[str, Any],
        confidence: str,
    ) -> TIReadiness:
        blockers = [
            f"{p.pillar}: {p.snapshot_state}"
            for p in pillars
            if p.snapshot_state in BLOCKING_SNAPSHOT_STATES
        ]
        blockers.extend(
            f"{p.pillar}: insufficient verification posture"
            for p in pillars
            if p.pillar_posture == "INSUFFICIENT"
        )

        limitations = [
            f"{p.pillar}: stale snapshot"
            for p in pillars
            if p.snapshot_state == "STALE"
        ]
        limitations.extend(
            f"{p.pillar}: limited verification posture"
            for p in pillars
            if p.pillar_posture == "LIMITED"
        )

        if blockers or current_state == "INSUFFICIENT":
            return TIReadiness(
                state="NOT_READY",
                basis=("One or more required lower-pillar dependencies are insufficient for institutional readiness.",),
                blockers=tuple(cls._unique(blockers)),
                limitations=tuple(cls._unique(limitations)),
            )
        if limitations or current_state in {"LIMITED", "DEVELOPING"}:
            return TIReadiness(
                state="CONDITIONAL",
                basis=(
                    f"Institutional trust posture is {current_state}; reliance remains conditional on the stated limitations.",
                    f"Confidence classification is {confidence}.",
                ),
                blockers=(),
                limitations=tuple(cls._unique(limitations)),
            )
        return TIReadiness(
            state="READY",
            basis=(
                "All required lower-pillar dependencies are current and the institutional synthesis has no blocking limitation.",
            ),
            blockers=(),
            limitations=(),
        )

    @classmethod
    def _historical_state(cls, history: Sequence[Mapping[str, Any]]) -> str:
        if not history:
            return "NO_PRIOR_GOVERNED_TRUST_STATE"
        latest = history[-1]
        return cls._normalize(
            latest.get("current_trust_state")
            or latest.get("trust_state")
            or latest.get("state")
            or latest.get("verification_band")
        ) or "PRIOR_STATE_PRESENT"

    @staticmethod
    def _parse_comparable_timestamp(value: Any) -> datetime | None:
        """Parse only explicit timezone-aware timestamps for temporal comparisons."""
        if value is None or value == "":
            return None
        try:
            parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed

    @classmethod
    def _temporal_comparison(
        cls,
        history: Sequence[Mapping[str, Any]],
        current_state: str,
        *,
        prior_state: str | None = None,
        prior_observed_at: Any = None,
        prior_timestamp_basis: Any = None,
        current_observed_at: Any = None,
        current_timestamp_basis: Any = None,
        prior_methodology_version: Any = None,
        current_methodology_version: Any = None,
    ) -> dict[str, Any]:
        records = [item for item in history if isinstance(item, Mapping)]
        latest = records[-1] if records else {}
        prior = cls._normalize(prior_state) if prior_state else cls._historical_state(records)
        current = cls._normalize(current_state)
        # Only the canonical TI snapshot/effective timestamp establishes state chronology.
        # Temporal Trust ledger-recorded time is event audit time, not state observation time.
        prior_time_raw = prior_observed_at if prior_observed_at is not None else (latest.get("snapshot_generated_at") or latest.get("generated_at") or latest.get("timestamp"))
        current_time_raw = current_observed_at
        prior_basis = str(prior_timestamp_basis or latest.get("timestamp_basis") or "").strip().upper()
        current_basis = str(current_timestamp_basis or ("CANONICAL_TI_SNAPSHOT_GENERATED_AT" if current_time_raw is not None else "NOT_SUPPLIED")).strip().upper()
        canonical_time_bases = {
            "CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT",
            "CANONICAL_TI_SNAPSHOT_GENERATED_AT",
            "CANONICAL_TI_SNAPSHOT_TIME",
        }
        prior_time = cls._parse_comparable_timestamp(prior_time_raw) if prior_basis in canonical_time_bases else None
        current_time = cls._parse_comparable_timestamp(current_time_raw) if current_basis in canonical_time_bases else None
        prior_method = str(prior_methodology_version or latest.get("methodology_version") or "").strip()
        current_method = str(current_methodology_version or "").strip()
        limitations: list[str] = []
        if not prior or prior == "NO_PRIOR_GOVERNED_TRUST_STATE":
            status = "NO_PRIOR_GOVERNED_TRUST_STATE"
            limitations.append("No prior governed trust-state observation is available for comparison.")
        elif prior_time is None or current_time is None:
            status = "NOT_ESTABLISHED"
            limitations.append("A timezone-aware observation timestamp is missing from the prior or current state.")
        elif current_time <= prior_time:
            status = "NOT_ESTABLISHED"
            limitations.append("The current canonical TI snapshot time is not strictly later than the prior canonical TI snapshot time.")
        elif not prior_method or not current_method:
            status = "NOT_ESTABLISHED"
            limitations.append("Methodology identity is not established for both observations, so temporal comparability cannot be confirmed.")
        elif prior_method != current_method:
            status = "NOT_ESTABLISHED"
            limitations.append("The prior and current observations use different methodology versions.")
        else:
            status = "ESTABLISHED"
        return {
            "comparison_status": status,
            "prior_state": prior,
            "current_state": current,
            "prior_observed_at": prior_time_raw,
            "current_observed_at": current_time_raw,
            "prior_timestamp_basis": prior_basis or "NOT_SUPPLIED",
            "current_timestamp_basis": current_basis or "NOT_SUPPLIED",
            "prior_methodology_version": prior_method or None,
            "current_methodology_version": current_method or None,
            "states_equal": bool(prior and current and prior == current),
            "basis": "CHRONOLOGICALLY_ORDERED_CANONICAL_TI_STATE_OBSERVATIONS",
            "limitations": tuple(cls._unique(limitations)),
        }

    @classmethod
    def _trend(
        cls,
        history: Sequence[Mapping[str, Any]],
        current_state: str,
        *,
        prior_state: str | None = None,
        prior_observed_at: Any = None,
        prior_timestamp_basis: Any = None,
        current_observed_at: Any = None,
        current_timestamp_basis: Any = None,
        prior_methodology_version: Any = None,
        current_methodology_version: Any = None,
    ) -> str:
        """Classify direction only when canonical temporal comparison supports it.

        Categorical state labels are not ordered as numerical scores. A state change
        therefore does not imply improvement or deterioration.
        """
        records = [item for item in history if isinstance(item, Mapping)]
        if not records and not prior_state:
            return "INSUFFICIENT_HISTORY"
        comparison = cls._temporal_comparison(
            records, current_state, prior_state=prior_state,
            prior_observed_at=prior_observed_at,
            prior_timestamp_basis=prior_timestamp_basis,
            current_observed_at=current_observed_at,
            current_timestamp_basis=current_timestamp_basis,
            prior_methodology_version=prior_methodology_version,
            current_methodology_version=current_methodology_version,
        )
        if comparison["comparison_status"] != "ESTABLISHED":
            return "NOT_ESTABLISHED"
        # Equal canonical states establish no directional state change. Unequal
        # categorical states require an explicit governed trend determination.
        return "STABLE" if comparison["states_equal"] else "NOT_ESTABLISHED"

    @classmethod
    def _stability(
        cls,
        history: Sequence[Mapping[str, Any]],
        current_state: str,
        *,
        prior_state: str | None = None,
        prior_observed_at: Any = None,
        prior_timestamp_basis: Any = None,
        current_observed_at: Any = None,
        current_timestamp_basis: Any = None,
        prior_methodology_version: Any = None,
        current_methodology_version: Any = None,
    ) -> str:
        records = [item for item in history if isinstance(item, Mapping)]
        if not records and not prior_state:
            return "NO_PRIOR_GOVERNED_TRUST_STATE"
        comparison = cls._temporal_comparison(
            records, current_state, prior_state=prior_state,
            prior_observed_at=prior_observed_at,
            prior_timestamp_basis=prior_timestamp_basis,
            current_observed_at=current_observed_at,
            current_timestamp_basis=current_timestamp_basis,
            prior_methodology_version=prior_methodology_version,
            current_methodology_version=current_methodology_version,
        )
        if comparison["comparison_status"] != "ESTABLISHED":
            return "NOT_ESTABLISHED"
        return "STABLE" if comparison["states_equal"] else "STATE_CHANGED"

    @classmethod
    def from_dependency_projection(
        cls,
        *,
        dependency_states: Mapping[str, Mapping[str, Any]] | None,
        historical_states: Sequence[Mapping[str, Any]] = (),
        events: Sequence[Mapping[str, Any] | str] = (),
        temporal_state: Mapping[str, Any] | None = None,
        generated_at: str | None = None,
        workspace_id: int | None = None,
        claim_id: int | None = None,
        version_number: int | None = None,
        workspace_claim_monitoring: Mapping[str, Any] | None = None,
    ) -> TISynthesisResult:
        """Synthesize directly from the persisted 11-pillar TI projection."""
        return cls.synthesize(
            pillar_states=dependency_states or {},
            historical_states=historical_states,
            events=events,
            temporal_state=temporal_state,
            generated_at=generated_at,
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            workspace_claim_monitoring=workspace_claim_monitoring,
        )

    @classmethod
    def to_canonical_snapshot(
        cls,
        result: TISynthesisResult,
        *,
        workspace_id: int | None,
        claim_id: int | None,
        version_number: int | None,
        generated_at: Any | None,
    ) -> TICanonicalSnapshot:
        state = result.state
        dependency_manifest = tuple(
            {
                "pillar": pillar.pillar,
                "claim_id": pillar.claim_id,
                "version_number": pillar.version_number,
                "snapshot_id": pillar.snapshot_id,
                "snapshot_state": pillar.snapshot_state,
                "lifecycle": pillar.lifecycle,
                "verification_state": pillar.verification_state,
                "verification_band": pillar.verification_band,
                "certificate_id": pillar.certificate_id,
                "snapshot_generated_at": pillar.snapshot_generated_at,
                "dependency_health": pillar.dependency_health,
                "analytics_state": pillar.analytics_state,
                "freshness_state": pillar.freshness_state,
                "dependency_state": pillar.dependency_state,
                "coverage_state": pillar.coverage_state,
                "authority_state": pillar.authority_state,
                "revalidation_state": pillar.revalidation_state,
                "provenance": dict(pillar.provenance),
            }
            for pillar in state.pillar_states
        )
        raw_identity = {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "current_state": state.current_state,
            "confidence": state.confidence,
            "readiness": state.readiness.state,
            "trend": state.trend,
            "stability": state.stability,
            "pillars": dependency_manifest,
            "methodology_version": state.methodology_version,
            "pillar_intelligence_count": len(state.pillar_intelligence),
            "pillar_relationship_count": len(state.pillar_relationships),
        }
        canonical_json = json.dumps(raw_identity, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
        state_id = f"ti-state:{sha256(canonical_json).hexdigest()}"
        temporal_context = dict(result.metadata.get("temporal_context") or {})
        return TICanonicalSnapshot(
            snapshot_contract_version=cls.SNAPSHOT_CONTRACT_VERSION,
            state_id=state_id,
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            generated_at=generated_at,
            current_state=state.current_state,
            confidence=state.confidence,
            readiness_state=state.readiness.state,
            stability=state.stability,
            trend=state.trend,
            historical_state=state.historical_state,
            coverage=dict(state.coverage),
            dependency_health=dict(state.dependency_health),
            confidence_dimensions=dict(state.confidence_dimensions),
            pillar_states=tuple(
                {
                    "pillar": pillar.pillar,
                    "claim_id": pillar.claim_id,
                    "version_number": pillar.version_number,
                    "lifecycle": pillar.lifecycle,
                    "snapshot_id": pillar.snapshot_id,
                    "snapshot_generated_at": pillar.snapshot_generated_at,
                    "snapshot_state": pillar.snapshot_state,
                    "verification_state": pillar.verification_state,
                    "verification_band": pillar.verification_band,
                    "certificate_id": pillar.certificate_id,
                    "verified_at": pillar.verified_at,
                    "analytics_materialized": pillar.analytics_materialized,
                    "dependency_health": pillar.dependency_health,
                    "pillar_posture": pillar.pillar_posture,
                    "limitations": pillar.limitations,
                    "intelligence": dict(pillar.intelligence),
                    "analytics_state": pillar.analytics_state,
                    "freshness_state": pillar.freshness_state,
                    "dependency_state": pillar.dependency_state,
                    "coverage_state": pillar.coverage_state,
                    "authority_state": pillar.authority_state,
                    "revalidation_state": pillar.revalidation_state,
                    "provenance": dict(pillar.provenance),
                }
                for pillar in state.pillar_states
            ),
            pillar_intelligence=dict(state.pillar_intelligence),
            pillar_relationships=tuple(state.pillar_relationships),
            workspace_claim_monitoring=dict(state.workspace_claim_monitoring),
            dependency_manifest=dependency_manifest,
            temporal_context=temporal_context,
            diligence_delta=cls._diligence_delta_payload(state.diligence_delta),
            limitations=state.limitations,
            methodology_version=state.methodology_version,
            basis=state.basis,
        )

    @classmethod
    def to_claim_projection(
        cls,
        result: TISynthesisResult,
        *,
        workspace_id: int | None,
        claim_id: int | None,
        version_number: int | None,
        generated_at: Any | None,
    ) -> dict[str, Any]:
        """Adapt canonical TI state into the bounded UCS claim projection."""
        snapshot = cls.to_canonical_snapshot(
            result,
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            generated_at=generated_at,
        )
        state = result.state
        elite = cls.build_elite_analytics(result, snapshot=snapshot)
        established = sum(1 for item in state.pillar_states if item.pillar_posture == "ESTABLISHED")
        limited = sum(1 for item in state.pillar_states if item.pillar_posture == "LIMITED")
        insufficient = sum(1 for item in state.pillar_states if item.pillar_posture == "INSUFFICIENT")
        return {
            "materialization_status": "CROSS_PILLAR_SYNTHESIZED",
            "state": "AVAILABLE",
            "current_trust_state": state.current_state,
            "historical_trust_state": state.historical_state,
            "trust_trend": state.trend,
            "trust_stability": state.stability,
            "revalidation_trigger_state": state.revalidation_trigger_state,
            "confidence": state.confidence,
            "confidence_rating": state.confidence,
            "institutional_confidence_index": dict(state.confidence_dimensions),
            "capital_allocation_readiness": {
                "state": state.readiness.state,
                "basis": state.readiness.basis,
                "blockers": state.readiness.blockers,
                "limitations": state.readiness.limitations,
            },
            "synthesis_status": "ELITE_CROSS_PILLAR_SYNTHESIS",
            "pillar_count": len(state.pillar_states),
            "established_pillar_count": established,
            "limited_pillar_count": limited,
            "unavailable_pillar_count": insufficient,
            "trust_drivers": state.drivers,
            "revalidation_triggers": state.revalidation_triggers,
            "revalidation_reasons": state.decision_context.revalidation_reasons,
            "temporal_revalidation_context": dict(snapshot.temporal_context),
            "revalidation_plan": {
                "state": state.revalidation_trigger_state,
                "minimum_scopes": tuple(snapshot.temporal_context.get("minimum_revalidation_scopes") or ()),
                "affected_pillars": tuple(snapshot.temporal_context.get("affected_pillars") or ()),
                "open_requests": tuple(snapshot.temporal_context.get("open_requests") or ()),
                "owner": "TEMPORAL_TRUST",
                "historical_state_preserved": True,
            },
            "diligence_delta": cls._diligence_delta_payload(state.diligence_delta),
            "pillar_intelligence": dict(state.pillar_intelligence),
            "analytical_intelligence": cls._analytical_intelligence_summary(state.pillar_intelligence),
            "pillar_relationships": tuple(state.pillar_relationships),
            "workspace_claim_monitoring": dict(state.workspace_claim_monitoring),
            # Preserve the canonical semantic subdomain projections in the
            # claim projection so the durable compact TI read model can expose
            # TI-01..TI-08 without reconstructing them in the browser.
            "subdomains": dict(elite.get("subdomains") or {}),
            "decision_context": {
                "state_basis": state.decision_context.state_basis,
                "primary_drivers": state.decision_context.primary_drivers,
                "material_limitations": state.decision_context.material_limitations,
                "affected_pillars": state.decision_context.affected_pillars,
                "revalidation_reasons": state.decision_context.revalidation_reasons,
                "diligence_delta_status": state.decision_context.diligence_delta_status,
            },
            "dependencies": tuple(p.pillar for p in state.pillar_states),
            "elite_analytics": elite,
            "canonical_state": {
                "snapshot_contract_version": snapshot.snapshot_contract_version,
                "state_id": snapshot.state_id,
                "current_state": snapshot.current_state,
                "confidence": snapshot.confidence,
                "readiness": {
                    "state": snapshot.readiness_state,
                    "basis": state.readiness.basis,
                    "blockers": state.readiness.blockers,
                    "limitations": state.readiness.limitations,
                },
                "stability": snapshot.stability,
                "trend": snapshot.trend,
                "historical_state": snapshot.historical_state,
                "coverage": snapshot.coverage,
                "dependency_health": snapshot.dependency_health,
                "confidence_dimensions": snapshot.confidence_dimensions,
                "pillar_states": snapshot.pillar_states,
                "pillar_intelligence": snapshot.pillar_intelligence,
                "pillar_relationships": snapshot.pillar_relationships,
                "workspace_claim_monitoring": snapshot.workspace_claim_monitoring,
                "dependency_manifest": snapshot.dependency_manifest,
                "temporal_context": snapshot.temporal_context,
                "diligence_delta": cls._diligence_delta_payload(state.diligence_delta),
                "limitations": snapshot.limitations,
                "methodology_version": snapshot.methodology_version,
                "basis": snapshot.basis,
                "owner": snapshot.owner,
            },
            "dependency_manifest": snapshot.dependency_manifest,
            "temporal_context": snapshot.temporal_context,
            "engine_metadata": dict(result.metadata),
        }

    @classmethod
    def _analytical_intelligence_summary(cls, pillar_intelligence: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
        """Compact institutional analytics summary over canonical pillar profiles."""
        pillars: dict[str, Any] = {}
        owners: Counter[str] = Counter()
        total = 0
        computed = 0
        verification_components = 0
        pillars_with_analytics = 0
        for pillar, intelligence in pillar_intelligence.items():
            analytics = dict((intelligence or {}).get("analytics") or {})
            profile = dict(analytics.get("analytical_profile") or {})
            observations = tuple(profile.get("observations") or ())
            profile_owners = dict(profile.get("owners") or {})
            for owner, count in profile_owners.items():
                owners[str(owner).upper()] += int(count or 0)
            observation_count = int(profile.get("observation_count") or len(observations))
            computed_count = int(profile.get("computed_observation_count") or 0)
            components = tuple((profile.get("verification") or {}).get("components") or ())
            if observation_count or analytics.get("available"):
                pillars_with_analytics += 1
            total += observation_count
            computed += computed_count
            verification_components += len(components)
            pillars[pillar] = {
                "pillar": pillar,
                "observation_count": observation_count,
                "computed_observation_count": computed_count,
                "owners": profile_owners,
                "analytical_coverage_ratio": profile.get("analytical_coverage_ratio"),
                "applicable_output_count": profile.get("applicable_output_count"),
                "applicable_output_coverage_ratio": profile.get("applicable_output_coverage_ratio"),
                "verification_score": (profile.get("verification") or {}).get("score"),
                "verification_maximum": (profile.get("verification") or {}).get("maximum"),
                "verification_band": (profile.get("verification") or {}).get("band"),
                "verification_component_count": len(components),
                "registry_snapshot_id": profile.get("registry_snapshot_id"),
                "analytics_version": profile.get("version"),
            }
        return {
            "source": "CANONICAL_UCS_CLAIM_OPERATIONS_ANALYTICS_VERIFICATION",
            "owner": "TRUST_INTELLIGENCE",
            "analytics_owners": dict(sorted(owners.items())),
            "pillar_count": len(pillars),
            "pillars_with_analytics": pillars_with_analytics,
            "total_observation_count": total,
            "computed_observation_count": computed,
            "verification_component_observation_count": verification_components,
            "pillar_profiles": pillars,
            "formula_discipline": {
                "numeric_averaging": False,
                "universal_trust_score": False,
                "browser_calculation": False,
            },
            "limitations": (
                "Analytical values remain owned by TPS/DAS and verification remains owned by TVS.",
                "Trust Intelligence transports and contextualizes canonical outputs; it does not recalculate them.",
                "Metric absence is not interpreted as negative truth.",
            ),
        }

    @classmethod
    def build_elite_analytics(
        cls,
        result: TISynthesisResult,
        *,
        snapshot: TICanonicalSnapshot | None = None,
    ) -> dict[str, Any]:
        """Build explainable Elite TI analytics from the canonical TI state.

        Phase 3 intentionally adds richer composition, stability, trend,
        drivers, diligence delta and decision-context views without introducing
        a second verifier, a universal score, or browser-side arithmetic.
        """
        state = result.state
        snapshot = snapshot or cls.to_canonical_snapshot(
            result,
            workspace_id=result.metadata.get("workspace_id"),
            claim_id=result.metadata.get("claim_id"),
            version_number=result.metadata.get("version_number"),
            generated_at=result.metadata.get("generated_at"),
        )

        composition = cls._composition_profile(state.pillar_states, current_state=state.current_state)
        drivers = cls._driver_profile(state.pillar_states)
        stability = cls._stability_profile(
            history=result.metadata.get("historical_states") or (),
            state=state,
            temporal_context=snapshot.temporal_context,
            current_observed_at=snapshot.generated_at,
            current_methodology_version=state.methodology_version,
        )
        trend = cls._trend_profile(
            history=result.metadata.get("historical_states") or (),
            state=state,
            temporal_context=snapshot.temporal_context,
            current_observed_at=snapshot.generated_at,
            current_methodology_version=state.methodology_version,
        )
        stability = cls._with_contract(
            stability,
            basis=stability["basis"],
            limitations=stability["limitations"],
        )
        trend = cls._with_contract(
            trend,
            basis=trend["basis"],
            limitations=trend["limitations"],
        )
        drivers = cls._with_contract(
            drivers,
            basis="PILLAR_POSTURE_DRIVER_CLASSIFICATION",
            limitations=state.limitations,
        )
        diligence_delta = cls._diligence_delta_payload(state.diligence_delta)
        diligence_delta = cls._with_contract(
            diligence_delta,
            basis=diligence_delta["basis"],
            limitations=diligence_delta["limitations"],
        )
        decision_context_projection = project_decision_context(
            state,
            temporal_context=snapshot.temporal_context,
            generated_at=snapshot.generated_at,
        )
        decision_context = cls._with_contract(
            {
                **dict(decision_context_projection.get("decision_context") or {}),
                "diligence_delta": diligence_delta,
                "institutional_use": "INSTITUTIONAL_DILIGENCE_CONTEXT",
                "investment_recommendation": False,
            },
            basis="CANONICAL_TI_STATE_AND_DILIGENCE_DELTA",
            limitations=state.limitations,
        )

        posture_distribution = Counter(p.pillar_posture for p in state.pillar_states)
        pillar_matrix = tuple(
            {
                "pillar": p.pillar,
                "posture": p.pillar_posture,
                "lifecycle": p.lifecycle,
                "snapshot_state": p.snapshot_state,
                "verification_state": p.verification_state,
                "verification_band": p.verification_band,
                "dependency_health": p.dependency_health,
                "analytics_materialized": p.analytics_materialized,
                "snapshot_id": p.snapshot_id,
                "certificate_id": p.certificate_id,
                "limitations": p.limitations,
                "source": p.source,
            }
            for p in state.pillar_states
        )

        coverage_limitations = tuple(state.limitations)
        readiness_payload = cls._with_contract(
            {
                "state": state.readiness.state,
                "basis": state.readiness.basis,
                "blockers": state.readiness.blockers,
                "limitations": state.readiness.limitations,
            },
            basis="CANONICAL_TI_READINESS_FROM_LOWER_PILLAR_STATE",
            limitations=state.readiness.limitations,
        )
        overview = cls._with_contract(
            {
                "state": state.current_state,
                "confidence": state.confidence,
                "confidence_rating": state.confidence,
                "readiness": state.readiness.state,
                "trend": state.trend,
                "stability": state.stability,
                "state_id": snapshot.state_id,
            },
            basis="CANONICAL_TI_STATE_SYNTHESIS",
            limitations=state.limitations,
        )
        coverage = cls._with_contract(
            dict(state.coverage),
            basis="ELEVEN_PILLAR_CANONICAL_DEPENDENCY_COVERAGE",
            limitations=coverage_limitations,
        )
        dependency_health = cls._with_contract(
            dict(state.dependency_health),
            basis="CANONICAL_TI_DEPENDENCY_PROJECTION_HEALTH",
            limitations=coverage_limitations,
        )
        confidence = cls._with_contract(
            dict(state.confidence_dimensions),
            basis="EXPLICIT_COMPONENT_CONFIDENCE_DIMENSIONS",
            limitations=state.limitations,
        )
        trust_composition = cls._with_contract(
            {
                "posture_distribution": dict(sorted(posture_distribution.items())),
                "layers": composition["layers"],
                "layer_composition": composition["layers"],
                "pillar_matrix": pillar_matrix,
                "drivers": drivers,
                "composition_mode": "STATE_ONLY_NO_NUMERIC_CONTRIBUTION",
                "synthesis_role": composition["synthesis_role"],
                "verification_composition": {
                    "distribution": dict(sorted(Counter(p.verification_state for p in state.pillar_states).items())),
                },
                "analytical_composition": {
                    "available": sum(1 for p in state.pillar_states if p.analytics_materialized),
                    "unavailable": sum(1 for p in state.pillar_states if not p.analytics_materialized),
                },
                "driver_analysis": drivers,
            },
            basis="LOWER_PILLAR_POSTURE_AND_FOUR_LAYER_COMPOSITION",
            limitations=composition["limitations"],
        )

        dependency_nodes = tuple(
            (
                {
                    "id": "TRUST_INTELLIGENCE",
                    "kind": "SYNTHESIS",
                    "state": state.current_state,
                    "confidence": state.confidence,
                    "readiness": state.readiness.state,
                },
            )
            + tuple(
                {
                    "id": p.pillar,
                    "kind": "PILLAR",
                    "state": p.pillar_posture,
                    "snapshot_state": p.snapshot_state,
                    "verification_state": p.verification_state,
                    "verification_band": p.verification_band,
                    "snapshot_id": p.snapshot_id,
                    "certificate_id": p.certificate_id,
                }
                for p in state.pillar_states
            )
        )
        dependency_edges = tuple(
            {
                "source": "TRUST_INTELLIGENCE",
                "relation": "DEPENDS_ON",
                "target": p.pillar,
                "state": p.pillar_posture,
                "snapshot_state": p.snapshot_state,
                "snapshot_id": p.snapshot_id,
                "verification_state": p.verification_state,
                "verification_band": p.verification_band,
            }
            for p in state.pillar_states
        )
        dependency_graph = cls._with_contract(
            {"nodes": dependency_nodes, "edges": dependency_edges},
            basis="ELEVEN_PILLAR_CANONICAL_DEPENDENCY_GRAPH",
            limitations=("Graph expresses dependency/state relationships only; it does not infer causal contribution.",),
        )

        open_requests = tuple(snapshot.temporal_context.get("open_requests") or ())
        minimum_scopes = tuple(snapshot.temporal_context.get("minimum_revalidation_scopes") or ())
        temporal_revalidation_plan = cls._with_contract(
            {
                "state": state.revalidation_trigger_state,
                "required": (
                    bool(snapshot.temporal_context.get("revalidation_required"))
                    if snapshot.temporal_context.get("revalidation_required_supplied") is True
                    else None
                ),
                "required_supplied": snapshot.temporal_context.get("revalidation_required_supplied") is True,
                "determination_state": (
                    "REQUIRED" if snapshot.temporal_context.get("revalidation_required") is True
                    else "NOT_REQUIRED" if snapshot.temporal_context.get("revalidation_required_supplied") is True
                    and snapshot.temporal_context.get("revalidation_required") is False
                    else "NOT_ESTABLISHED"
                ),
                "last_event_id": snapshot.temporal_context.get("last_event_id"),
                "stale_since": snapshot.temporal_context.get("stale_since"),
                "affected_pillars": tuple(snapshot.temporal_context.get("affected_pillars") or ()),
                "minimum_scopes": minimum_scopes,
                "open_requests": open_requests,
                "triggers": tuple(state.revalidation_triggers),
                "owner": "TEMPORAL_TRUST",
                "historical_state_preserved": True,
            },
            basis="TEMPORAL_TRUST_REVALIDATION_STATE_AND_MINIMUM_SCOPE",
            limitations=(
                "Temporal Trust owns the authoritative event classification, affected-claim resolution and minimum revalidation scope.",
            ),
        )

        explicit_affected_pillars = {
            str(value).strip().upper()
            for value in (snapshot.temporal_context.get("affected_pillars") or ())
            if str(value).strip()
        }
        revalidation_pillars = tuple(
            p for p in state.pillar_states if p.pillar.strip().upper() in explicit_affected_pillars
        )
        revalidation_nodes = tuple(
            {"id": p.pillar, "kind": "DEPENDENCY", "state": p.snapshot_state}
            for p in revalidation_pillars
        )
        revalidation_edges = tuple(
            {
                "source": "TRUST_INTELLIGENCE",
                "relation": "REQUIRES_REVALIDATION",
                "target": p.pillar,
                "state": p.snapshot_state,
                "reason": p.limitations[0] if p.limitations else p.pillar_posture,
                "minimum_scope": minimum_scopes[0] if minimum_scopes else None,
            }
            for p in revalidation_pillars
        )
        revalidation_graph = cls._with_contract(
            {"nodes": revalidation_nodes, "edges": revalidation_edges},
            basis="CURRENT_TI_LIMITATIONS_AND_TEMPORAL_REVALIDATION_CONTEXT",
            limitations=("Minimum scope planning is represented here; Temporal Trust remains the authoritative revalidation planner.",),
        )

        historical_records = tuple(
            item
            for item in (result.metadata.get("historical_states") or ())
            if isinstance(item, Mapping)
        )
        trust_observations = tuple(
            cls._annotate_observation(item, state=state)
            for item in state.observations
        )

        graph_outputs = TIEliteGraphProjector.project(
            state=state,
            snapshot=snapshot,
            historical_states=historical_records,
            observations=trust_observations,
            revalidation_plan=temporal_revalidation_plan,
            workspace_claim_monitoring=state.workspace_claim_monitoring,
        )
        dependency_graph = graph_outputs["cross_pillar_dependency_graph"]
        pillar_intelligence_graph = graph_outputs["pillar_intelligence_relationship_graph"]
        analytical_relationship_graph = graph_outputs.get("analytical_relationship_graph")
        workspace_claim_lineage_graph = graph_outputs.get("workspace_claim_lineage_graph")
        pillar_trust_state_evolution_graph = graph_outputs.get("pillar_trust_state_evolution_graph")
        revalidation_graph = graph_outputs["revalidation_graph"]
        current_timeline = (
            {
                "timestamp": snapshot.generated_at,
                "state": snapshot.current_state,
                "state_id": snapshot.state_id,
                "source": "TRUST_INTELLIGENCE",
                "owner": "TRUST_INTELLIGENCE",
                "basis": "CANONICAL_TI_STATE_SNAPSHOT",
                "methodology_version": state.methodology_version,
                "limitations": state.limitations,
            },
        )
        historical_timeline = tuple(
            cls._annotate_history_item(item, state=state)
            for item in historical_records
        )
        trend_timeline = tuple(
            {
                "timestamp": snapshot.generated_at,
                "trend": snapshot.trend,
                "state": snapshot.current_state,
                "prior_state": state.diligence_delta.prior_state,
                "source": "TRUST_INTELLIGENCE",
                "owner": "TRUST_INTELLIGENCE",
                "basis": trend["basis"],
                "methodology_version": state.methodology_version,
                "limitations": trend["limitations"],
            },
        )

        institutional_trust_state_timeline = graph_outputs["institutional_trust_state_timeline"]
        pillar_matrix_graph = graph_outputs["trust_pillar_matrix"]
        composition_graph = graph_outputs["trust_composition_graph"]
        layer_composition_graph = graph_outputs.get("trust_layer_composition_graph")
        verification_composition_graph = graph_outputs.get("trust_verification_composition_graph")
        analytical_composition_graph = graph_outputs.get("trust_analytical_composition_graph")
        driver_graph = graph_outputs.get("trust_driver_graph")
        state_determination_trace_graph = graph_outputs.get("trust_state_determination_trace_graph")
        driver_interaction_graph = graph_outputs.get("trust_driver_interaction_graph")
        layer_driver_heatmap = graph_outputs.get("trust_layer_driver_heatmap")
        stability_timeline_graph = graph_outputs["trust_stability_timeline"]
        verification_coverage_graph = graph_outputs["verification_coverage_graph"]
        pillar_coverage_heatmap_graph = graph_outputs["pillar_coverage_heatmap_graph"]
        readiness_state_graph = graph_outputs["capital_allocation_readiness_state_graph"]
        confidence_evidence_graph = graph_outputs["confidence_evidence_quality_graph"]

        analytical_intelligence = cls._analytical_intelligence_summary(state.pillar_intelligence)

        output_metadata = {
            "institutional_trust_overview": cls._analytic_metadata("CANONICAL_TI_STATE_SYNTHESIS", state.limitations),
            "pillar_trust_composition": cls._analytic_metadata("ELEVEN_PILLAR_STATE_COMPOSITION", composition["limitations"]),
            "cross_pillar_coverage": cls._analytic_metadata("ELEVEN_PILLAR_CANONICAL_DEPENDENCY_COVERAGE", coverage_limitations),
            "dependency_health": cls._analytic_metadata("CANONICAL_TI_DEPENDENCY_PROJECTION_HEALTH", coverage_limitations),
            "confidence": cls._analytic_metadata("EXPLICIT_COMPONENT_CONFIDENCE_DIMENSIONS", state.limitations),
            "allocation_readiness": cls._analytic_metadata("CANONICAL_TI_READINESS_FROM_LOWER_PILLAR_STATE", state.readiness.limitations),
            "trust_composition": cls._analytic_metadata("LOWER_PILLAR_POSTURE_AND_FOUR_LAYER_COMPOSITION", composition["limitations"]),
            "stability": cls._analytic_metadata(stability["basis"], stability["limitations"]),
            "trend": cls._analytic_metadata(trend["basis"], trend["limitations"]),
            "trust_drivers": cls._analytic_metadata("PILLAR_POSTURE_DRIVER_CLASSIFICATION", state.limitations),
            "diligence_delta": cls._analytic_metadata(diligence_delta["basis"], diligence_delta["limitations"]),
            "decision_context": cls._analytic_metadata("CANONICAL_TI_STATE_AND_DILIGENCE_DELTA", state.limitations),
            "institutional_trust_state_timeline": cls._analytic_metadata(
                "CANONICAL_TI_STATE_AND_RETAINED_TEMPORAL_STATE_HISTORY",
                institutional_trust_state_timeline.get("limitations") or (),
            ),
            "trust_pillar_matrix": cls._analytic_metadata(
                "CURRENT_CANONICAL_TI_PILLAR_STATE",
                pillar_matrix_graph.get("limitations") or (),
            ),
            "trust_composition_graph": cls._analytic_metadata(
                "FOUR_LAYER_STATE_COMPOSITION_OF_CANONICAL_LOWER_PILLARS",
                composition_graph.get("limitations") or (),
            ),
            "trust_layer_composition_graph": cls._analytic_metadata(
                "FOUR_LAYER_STATE_COMPOSITION_OF_CANONICAL_LOWER_PILLARS",
                (layer_composition_graph or {}).get("limitations") or (),
            ),
            "trust_verification_composition_graph": cls._analytic_metadata(
                "CANONICAL_TVS_VERIFICATION_STATE_PER_LOWER_PILLAR",
                (verification_composition_graph or {}).get("limitations") or (),
                source="TVS",
                owner="TVS",
            ),
            "trust_analytical_composition_graph": cls._analytic_metadata(
                "CANONICAL_TPS_DAS_ANALYTICAL_PROFILE_AVAILABILITY",
                (analytical_composition_graph or {}).get("limitations") or (),
                source="DAS/TPS",
                owner="TRUST_INTELLIGENCE",
            ),
            "trust_driver_graph": cls._analytic_metadata(
                state.state_determination.rule_name,
                (driver_graph or {}).get("limitations") or (),
            ),
            "trust_state_determination_trace_graph": cls._analytic_metadata(
                "CANONICAL_TI_STATE_SELECTION_AND_COMPOSITION_TRACE",
                (state_determination_trace_graph or {}).get("limitations") or (),
            ),
            "trust_driver_interaction_graph": cls._analytic_metadata(
                "DETERMINISTIC_TI03_DRIVER_CLASSIFICATION_AND_CANONICAL_STATE_RULE",
                (driver_interaction_graph or {}).get("limitations") or (),
            ),
            "trust_layer_driver_heatmap": cls._analytic_metadata(
                "DETERMINISTIC_TI03_LAYER_AND_DRIVER_CLASSIFICATION",
                (layer_driver_heatmap or {}).get("limitations") or (),
            ),
            "trust_stability_timeline": cls._analytic_metadata(
                "CANONICAL_TI_STATE_HISTORY_AND_TEMPORAL_TRUST_EVENTS",
                stability_timeline_graph.get("limitations") or (),
            ),
            "verification_coverage_graph": cls._analytic_metadata(
                "CANONICAL_TI_PILLAR_SNAPSHOT_AND_VERIFICATION_COVERAGE",
                verification_coverage_graph.get("limitations") or (),
            ),
            "pillar_coverage_heatmap_graph": cls._analytic_metadata(
                "CANONICAL_TI_PILLAR_COVERAGE_AND_VERIFICATION_CONTEXT",
                pillar_coverage_heatmap_graph.get("limitations") or (),
            ),
            "capital_allocation_readiness_state_graph": cls._analytic_metadata(
                "CANONICAL_TI_READINESS_STATE_HISTORY",
                readiness_state_graph.get("limitations") or (),
            ),
            "confidence_evidence_quality_graph": cls._analytic_metadata(
                "EXPLICIT_TI_CONFIDENCE_DIMENSIONS",
                confidence_evidence_graph.get("limitations") or (),
            ),
            "analytical_intelligence": cls._analytic_metadata(
                "CANONICAL_UCS_CLAIM_OPERATIONS_ANALYTICS_VERIFICATION",
                analytical_intelligence.get("limitations") or (),
                source="TRUST_INTELLIGENCE",
                owner="TRUST_INTELLIGENCE",
            ),
            "pillar_intelligence": cls._analytic_metadata(
                "CANONICAL_PILLAR_STATE_VERIFICATION_ANALYTICS_TEMPORAL_RELATIONSHIPS",
                tuple(
                    item
                    for profile in state.pillar_intelligence.values()
                    for item in (profile.get("limitations") or ())
                ),
            ),
            "analytical_relationship_graph": cls._analytic_metadata(
                (analytical_relationship_graph or {}).get("basis") or "CANONICAL_UCS_CLAIM_OPERATIONS_ANALYTICS_VERIFICATION",
                (analytical_relationship_graph or {}).get("limitations") or (),
                source=(analytical_relationship_graph or {}).get("source_system") or "TRUST_INTELLIGENCE",
                owner=(analytical_relationship_graph or {}).get("owner") or "TRUST_INTELLIGENCE",
            ),
            "pillar_intelligence_relationship_graph": cls._analytic_metadata(
                pillar_intelligence_graph.get("basis") or "CANONICAL_PILLAR_INTELLIGENCE_RELATIONSHIPS",
                pillar_intelligence_graph.get("limitations") or (),
                source=pillar_intelligence_graph.get("source_system") or "TRUST_INTELLIGENCE",
                owner=pillar_intelligence_graph.get("owner") or "TRUST_INTELLIGENCE",
            ),
            "workspace_claim_lineage_graph": cls._analytic_metadata(
                (workspace_claim_lineage_graph or {}).get("basis") or "CANONICAL_UCS_WORKSPACE_CLAIM_LINEAGE",
                (workspace_claim_lineage_graph or {}).get("limitations") or (),
                source=(workspace_claim_lineage_graph or {}).get("source_system") or "TRUST_INTELLIGENCE",
                owner=(workspace_claim_lineage_graph or {}).get("owner") or "TRUST_INTELLIGENCE",
            ),
            "dependency_graph": cls._analytic_metadata(
                dependency_graph.get("basis") or "ELEVEN_PILLAR_CANONICAL_DEPENDENCY_GRAPH",
                dependency_graph.get("limitations") or (),
                source=dependency_graph.get("source_system") or "TRUST_INTELLIGENCE",
                owner=dependency_graph.get("owner") or "TRUST_INTELLIGENCE",
            ),
            "revalidation_graph": cls._analytic_metadata(
                revalidation_graph.get("basis") or "TEMPORAL_TRUST_REVALIDATION_CONTEXT",
                revalidation_graph.get("limitations") or (),
                source=revalidation_graph.get("source_system") or "TEMPORAL_TRUST",
                owner=revalidation_graph.get("owner") or "TEMPORAL_TRUST",
            ),
            "current_trust_state_timeline": cls._analytic_metadata("CANONICAL_TI_STATE_SNAPSHOT", state.limitations),
            "trust_intelligence_trust_state_timeline": cls._analytic_metadata(
                "CANONICAL_TI_STATE_AND_RETAINED_TEMPORAL_STATE_HISTORY",
                institutional_trust_state_timeline.get("limitations") or (),
            ),
            "historical_trust_state_timeline": cls._analytic_metadata(
                "TEMPORAL_TRUST_TI_STATE_OBSERVATIONS",
                ("Historical TI history reflects retained observations only; absent observations are not inferred.",),
                source="TEMPORAL_TRUST",
                owner="TEMPORAL_TRUST",
            ),
            "trust_trend_timeline": cls._analytic_metadata(trend["basis"], trend["limitations"]),
            "trust_observations": cls._analytic_metadata(
                "TEMPORAL_TRUST_OBSERVATION_LEDGER",
                ("Observation semantics are sourced from the existing Temporal Trust ledger/event context.",),
                source="TEMPORAL_TRUST",
                owner="TEMPORAL_TRUST",
            ),
            "revalidation_triggers": cls._analytic_metadata(
                "CURRENT_TI_REVALIDATION_TRIGGER_CONTEXT",
                state.limitations,
                source="TRUST_INTELLIGENCE",
                owner="TRUST_INTELLIGENCE",
            ),
            "revalidation_plan": cls._analytic_metadata(
                "TEMPORAL_TRUST_REVALIDATION_STATE_AND_MINIMUM_SCOPE",
                temporal_revalidation_plan.get("limitations") or (),
                source="TEMPORAL_TRUST",
                owner="TEMPORAL_TRUST",
            ),
        }

        subdomains = {
            "TI-01": project_cross_pillar_state(
                state.pillar_states,
                state.pillar_relationships,
                dependency_graph=dependency_graph,
                workspace_monitoring=state.workspace_claim_monitoring,
                coverage_profile=state.coverage,
                generated_at=snapshot.generated_at,
            ),
            "TI-02": project_institutional_state(
                state,
                snapshot,
                monitoring_graph=institutional_trust_state_timeline,
            ),
            "TI-03": project_composition(
                state,
                trust_composition,
                drivers,
                snapshot=snapshot,
                graphs=graph_outputs,
            ),
            "TI-04": project_coverage_confidence(
                state,
                snapshot=snapshot,
                graphs=graph_outputs,
                metadata=result.metadata,
            ),
            "TI-05": project_stability_trend(state, stability, trend, snapshot=snapshot),
            "TI-06": project_observations(state, trust_observations),
            "TI-07": project_revalidation(
                state,
                temporal_revalidation_plan,
                snapshot.temporal_context,
            ),
            "TI-08": {
                **decision_context_projection,
                "decision_context": decision_context,
            },
        }

        return {
            "contract_version": cls.ANALYTICS_CONTRACT_VERSION,
            "source_system": "TRUST_INTELLIGENCE",
            "owner": "TRUST_INTELLIGENCE",
            "methodology_version": state.methodology_version,
            "basis": state.basis,
            "institutional_trust_overview": overview,
            "pillar_trust_composition": pillar_matrix,
            "cross_pillar_coverage": coverage,
            "dependency_health": dependency_health,
            "confidence": confidence,
            "allocation_readiness": readiness_payload,
            "trust_composition": trust_composition,
            "stability": stability,
            "trend": trend,
            "trust_drivers": drivers,
            "state_determination": {
                "rule_version": state.state_determination.rule_version,
                "rule_name": state.state_determination.rule_name,
                "rule_code": state.state_determination.rule_code,
                "selected_state": state.state_determination.selected_state,
                "priority_order": state.state_determination.priority_order,
                "blocking_pillars": state.state_determination.blocking_pillars,
                "limiting_pillars": state.state_determination.limiting_pillars,
                "stale_pillars": state.state_determination.stale_pillars,
                "developing_pillars": state.state_determination.developing_pillars,
                "established_pillars": state.state_determination.established_pillars,
                "supported_pillars": state.state_determination.supported_pillars,
                "evaluated_pillar_count": state.state_determination.evaluated_pillar_count,
                "current_dependency_count": state.state_determination.current_dependency_count,
                "selection_basis": state.state_determination.selection_basis,
                "interpretation": state.state_determination.interpretation,
            },
            "analytical_intelligence": analytical_intelligence,
            "pillar_intelligence": dict(state.pillar_intelligence),
            "pillar_relationships": tuple(state.pillar_relationships),
            "workspace_claim_monitoring": dict(state.workspace_claim_monitoring),
            "diligence_delta": diligence_delta,
            "decision_context": decision_context,
            "institutional_trust_state_timeline": institutional_trust_state_timeline,
            "trust_pillar_matrix": pillar_matrix_graph,
            "trust_composition_graph": composition_graph,
            "trust_layer_composition_graph": layer_composition_graph,
            "trust_verification_composition_graph": verification_composition_graph,
            "trust_analytical_composition_graph": analytical_composition_graph,
            "trust_driver_graph": driver_graph,
            "trust_state_determination_trace_graph": state_determination_trace_graph,
            "trust_driver_interaction_graph": driver_interaction_graph,
            "trust_layer_driver_heatmap": layer_driver_heatmap,
            "trust_stability_timeline": stability_timeline_graph,
            "verification_coverage_graph": verification_coverage_graph,
            "pillar_coverage_heatmap_graph": pillar_coverage_heatmap_graph,
            "capital_allocation_readiness_state_graph": readiness_state_graph,
            "confidence_evidence_quality_graph": confidence_evidence_graph,
            "dependency_graph": dependency_graph,
            "pillar_intelligence_relationship_graph": pillar_intelligence_graph,
            "analytical_relationship_graph": analytical_relationship_graph,
            "workspace_claim_lineage_graph": workspace_claim_lineage_graph,
            "pillar_trust_state_evolution_graph": pillar_trust_state_evolution_graph,
            "revalidation_graph": revalidation_graph,
            "current_trust_state_timeline": current_timeline,
            "trust_intelligence_trust_state_timeline": tuple(institutional_trust_state_timeline.get("series") or ()),
            "historical_trust_state_timeline": historical_timeline,
            "trust_trend_timeline": trend_timeline,
            "trust_observations": trust_observations,
            "revalidation_triggers": tuple(state.revalidation_triggers),
            "contextual_reconsideration_signals": tuple(state.contextual_reconsideration_reasons),
            "formal_temporal_trigger_reasons": tuple(state.formal_temporal_triggers),
            "formal_temporal_trigger_references": tuple(
                (decision_context_projection.get("formal_temporal_revalidation") or {}).get("formal_trigger_references") or ()
            ),
            "revalidation_plan": temporal_revalidation_plan,
            "subdomains": subdomains,
            "subdomain_contract_version": "TI-ELITE-V2-SUBDOMAINS-1.0",
            "output_metadata": output_metadata,
            "limitations": tuple(state.limitations),
        }

    @classmethod
    def workspace_claim_lineage_graph(cls, monitoring: Mapping[str, Any]) -> dict[str, Any]:
        """Return the canonical workspace claim lineage graph projection."""
        return TIEliteGraphProjector._workspace_claim_lineage_graph(monitoring)

    @classmethod
    def pillar_trust_state_evolution_graph(cls, monitoring: Mapping[str, Any]) -> dict[str, Any]:
        """Return the canonical lower-pillar trust-state evolution graph."""
        return TIEliteGraphProjector._pillar_trust_state_evolution_graph(monitoring)

    @classmethod
    def to_institutional_domain(
        cls,
        result: TISynthesisResult,
        *,
        snapshot: TICanonicalSnapshot | None = None,
    ) -> dict[str, Any]:
        """Return the stable product-facing Trust Intelligence domain model.

        The method is a pure projection of canonical TI state and the existing
        elite analytics output. It deliberately does not create a second
        synthesis path.
        """
        snapshot = snapshot or cls.to_canonical_snapshot(
            result,
            workspace_id=result.metadata.get("workspace_id"),
            claim_id=result.metadata.get("claim_id"),
            version_number=result.metadata.get("version_number"),
            generated_at=result.metadata.get("generated_at"),
        )
        claim_projection = cls.to_claim_projection(
            result,
            workspace_id=result.metadata.get("workspace_id"),
            claim_id=result.metadata.get("claim_id"),
            version_number=result.metadata.get("version_number"),
            generated_at=result.metadata.get("generated_at"),
        )
        return build_institutional_domain_payload(payload=claim_projection)

    @classmethod
    def _composition_profile(
        cls,
        pillars: Sequence[TIPillarState],
        *,
        current_state: str,
    ) -> dict[str, Any]:
        layer_map: dict[str, tuple[str, ...]] = {
            "FOUNDATIONAL_TRUST": ("IDENTITY", "INFRASTRUCTURE", "FINANCIAL"),
            "OPERATIONAL_TRUST": ("TRADING", "RISK", "GOVERNANCE"),
            "VERIFICATION_TRUST": ("DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY"),
            "MARKET_TRUST": ("COMPLIANCE", "REPUTATION"),
        }
        by_pillar = {p.pillar: p for p in pillars}
        layers: dict[str, Any] = {}
        limitations: list[str] = []
        for layer, member_names in layer_map.items():
            members = [by_pillar[name] for name in member_names if name in by_pillar]
            dist = Counter(p.pillar_posture for p in members)
            current = sum(p.snapshot_state == "CURRENT" for p in members)
            layers[layer] = {
                "lower_pillars": member_names,
                "present": len(members),
                "required": len(member_names),
                "current": current,
                "developing": dist.get("DEVELOPING", 0),
                "limited": dist.get("LIMITED", 0),
                "insufficient": dist.get("INSUFFICIENT", 0),
                "posture_distribution": dict(sorted(dist.items())),
                "coverage_ratio": current / len(member_names) if member_names else None,
                "driver_pillars": tuple(
                    p.pillar for p in members if p.pillar_posture != "ESTABLISHED"
                ),
            }
            if len(members) != len(member_names):
                limitations.append(f"{layer}: one or more required lower-pillar states were not supplied.")

        # Trust Intelligence is the synthesis node of Market Trust, not a
        # dependency member of its own state. This prevents self-counting.
        return {
            "layers": layers,
            "synthesis_role": {
                "pillar": "TRUST_INTELLIGENCE",
                "state": current_state,
                "included_in_market_trust": True,
                "dependency_member_counted": False,
                "reason": "Trust Intelligence is the synthesis node of the Market Trust layer and must not self-reference.",
            },
            "limitations": tuple(cls._unique(limitations)),
        }

    @classmethod
    def _driver_profile(cls, pillars: Sequence[TIPillarState]) -> dict[str, Any]:
        established: list[str] = []
        developing: list[str] = []
        limiting: list[str] = []
        insufficient: list[str] = []
        freshness_pressure: list[str] = []
        for pillar in pillars:
            record = f"{pillar.pillar}: {pillar.pillar_posture.lower()} state."
            if pillar.pillar_posture == "ESTABLISHED":
                established.append(record)
            elif pillar.pillar_posture == "DEVELOPING":
                developing.append(record)
            elif pillar.pillar_posture == "LIMITED":
                limiting.append(record)
            else:
                insufficient.append(record)
            if pillar.snapshot_state != "CURRENT":
                freshness_pressure.append(pillar.pillar)
        return {
            "established": tuple(established),
            "developing": tuple(developing),
            "limiting": tuple(limiting),
            "insufficient": tuple(insufficient),
            "freshness_pressure": tuple(freshness_pressure),
            "all": tuple(cls._drivers(pillars)),
        }

    @staticmethod
    def _format_temporal_span(seconds: int) -> str:
        """Format an explicitly observed interval without implying sample cadence."""
        remaining = max(0, int(seconds))
        days, remaining = divmod(remaining, 86_400)
        hours, remaining = divmod(remaining, 3_600)
        minutes, seconds = divmod(remaining, 60)
        if days:
            parts = [f"{days} day{'s' if days != 1 else ''}"]
            if hours:
                parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
            return ", ".join(parts)
        if hours:
            parts = [f"{hours} hour{'s' if hours != 1 else ''}"]
            if minutes:
                parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
            return ", ".join(parts)
        if minutes:
            parts = [f"{minutes} minute{'s' if minutes != 1 else ''}"]
            if seconds:
                parts.append(f"{seconds} second{'s' if seconds != 1 else ''}")
            return ", ".join(parts)
        return f"{seconds} second{'s' if seconds != 1 else ''}"

    @classmethod
    def _stability_profile(
        cls,
        *,
        history: Sequence[Mapping[str, Any]],
        state: CanonicalTrustIntelligenceState,
        temporal_context: Mapping[str, Any],
        current_observed_at: Any = None,
        current_methodology_version: Any = None,
    ) -> dict[str, Any]:
        records = [item for item in history if isinstance(item, Mapping)]
        records_with_state = [
            item for item in records
            if cls._normalize(item.get("current_trust_state") or item.get("trust_state") or item.get("state"))
        ]
        current = cls._normalize(state.current_state)
        states = [cls._normalize(item.get("current_trust_state") or item.get("trust_state") or item.get("state")) for item in records_with_state]
        distinct_states = tuple(dict.fromkeys([*states, current]))
        current_streak: int | None = None
        transition_count: int | None = None
        comparison = cls._temporal_comparison(
            records_with_state,
            state.current_state,
            prior_state=temporal_context.get("prior_state"),
            prior_observed_at=temporal_context.get("prior_generated_at"),
            prior_timestamp_basis=temporal_context.get("prior_timestamp_basis"),
            current_observed_at=current_observed_at,
            current_timestamp_basis="CANONICAL_TI_SNAPSHOT_GENERATED_AT" if current_observed_at is not None else "NOT_SUPPLIED",
            prior_methodology_version=temporal_context.get("prior_methodology_version"),
            current_methodology_version=current_methodology_version,
        )
        # Full-history statistics are only temporal statistics when every state
        # observation has a valid, unique, increasing time and one methodology.
        chronological: list[tuple[datetime, str, str]] = []
        current_time = cls._parse_comparable_timestamp(current_observed_at)
        current_method = str(current_methodology_version or "").strip()
        full_history_valid = bool(records_with_state and current_time is not None and current_method)
        seen_times: set[float] = set()
        for item in records_with_state:
            raw_time = item.get("snapshot_generated_at") or item.get("generated_at") or item.get("timestamp")
            raw_basis = str(item.get("timestamp_basis") or "NOT_SUPPLIED").strip().upper()
            if raw_basis not in {"CANONICAL_TI_SNAPSHOT_EFFECTIVE_AT", "CANONICAL_TI_SNAPSHOT_GENERATED_AT", "CANONICAL_TI_SNAPSHOT_TIME"}:
                full_history_valid = False
                break
            parsed_time = cls._parse_comparable_timestamp(raw_time)
            value = cls._normalize(item.get("current_trust_state") or item.get("trust_state") or item.get("state"))
            method = str(item.get("methodology_version") or "").strip()
            if parsed_time is None or not value or not method:
                full_history_valid = False
                break
            stamp = parsed_time.timestamp()
            if stamp in seen_times:
                full_history_valid = False
                break
            seen_times.add(stamp)
            chronological.append((parsed_time, value, method))
        if full_history_valid:
            chronological.sort(key=lambda item: item[0])
            methods = {item[2] for item in chronological}
            if len(methods) != 1 or next(iter(methods)) != current_method:
                full_history_valid = False
            elif not chronological or current_time <= chronological[-1][0]:
                full_history_valid = False
        temporal_span_seconds: int | None = None
        temporal_span: str | None = None
        first_observed_at: str | None = None
        last_observed_at: str | None = None
        adjacent_state_comparison_count: int | None = None
        adjacent_state_persistence_percent: float | None = None
        latest_transition_at: str | None = None
        current_state_streak_started_at: str | None = None
        if full_history_valid:
            sequence = [(item[0], item[1]) for item in chronological] + [(current_time, current)]
            transition_indices = [
                index + 1
                for index, (previous, following) in enumerate(zip(sequence, sequence[1:]))
                if previous[1] != following[1]
            ]
            transition_count = len(transition_indices)
            adjacent_state_comparison_count = max(0, len(sequence) - 1)
            if adjacent_state_comparison_count:
                adjacent_state_persistence_percent = round(
                    (adjacent_state_comparison_count - transition_count)
                    / adjacent_state_comparison_count * 100,
                    2,
                )
            current_streak = 0
            for _, value in reversed(sequence):
                if value != current:
                    break
                current_streak += 1
            first_observed_at = sequence[0][0].isoformat()
            last_observed_at = sequence[-1][0].isoformat()
            temporal_span_seconds = int((sequence[-1][0] - sequence[0][0]).total_seconds())
            temporal_span = cls._format_temporal_span(temporal_span_seconds)
            if transition_indices:
                latest_transition_at = sequence[transition_indices[-1]][0].isoformat()
            if current_streak:
                current_state_streak_started_at = sequence[len(sequence) - current_streak][0].isoformat()
        limitations = list(comparison["limitations"])
        if not records:
            limitations.append("No prior governed TI state is retained; historical stability cannot be established.")
        if records and not full_history_valid:
            limitations.append("Historical state counts are retained, but chronology or methodology comparability is incomplete; transition count and current-state streak are not established.")
        if temporal_context.get("revalidation_required"):
            limitations.append("An open Temporal Trust revalidation condition is present in the current context.")
        if full_history_valid:
            stability_state = "STABLE" if transition_count == 0 else "STATE_CHANGED"
            comparison_status = "ESTABLISHED"
        else:
            stability_state = "NO_PRIOR_GOVERNED_TRUST_STATE" if not records else "NOT_ESTABLISHED"
            comparison_status = comparison["comparison_status"] if comparison["comparison_status"] != "ESTABLISHED" else "NOT_ESTABLISHED"
        return {
            "state": stability_state,
            "prior_state": comparison["prior_state"],
            "current_state": state.current_state,
            "methodology_version": current_method or None,
            "history_depth": len(records),
            "retained_history_record_count": len(records),
            "observed_state_count": len(records_with_state),
            "retained_state_observation_count": len(records_with_state),
            "current_snapshot_included_in_sequence": True if full_history_valid else None,
            "comparison_observation_count": len(records_with_state) + 1 if full_history_valid else None,
            "current_state_streak_includes_current_snapshot": True if full_history_valid and current_streak is not None else None,
            "current_state_streak_basis": (
                "CONSECUTIVE_CANONICAL_STATE_OBSERVATIONS_INCLUDING_CURRENT_SNAPSHOT"
                if full_history_valid else "NOT_ESTABLISHED"
            ),
            "distinct_state_count": len(distinct_states),
            "distinct_states": tuple(distinct_states),
            "state_transition_count": transition_count,
            "adjacent_state_comparison_count": adjacent_state_comparison_count,
            "adjacent_state_persistence_percent": adjacent_state_persistence_percent,
            "current_state_streak": current_streak,
            "current_state_streak_started_at": current_state_streak_started_at,
            "latest_transition_at": latest_transition_at,
            "streak_unit": "CONSECUTIVE_OBSERVATIONS",
            "first_observed_at": first_observed_at,
            "last_observed_at": last_observed_at,
            "temporal_span": temporal_span,
            "temporal_span_seconds": temporal_span_seconds,
            "prior_observed_at": comparison["prior_observed_at"],
            "current_observed_at": current_observed_at,
            "comparison_status": comparison_status,
            "temporal_coverage": "ESTABLISHED" if full_history_valid else "NOT_ESTABLISHED",
            # Snapshot currency is not source freshness. Keep the two concepts separate.
            "dependency_currency_pressure": tuple(
                p.pillar for p in state.pillar_states if p.snapshot_state != "CURRENT"
            ),
            "source_freshness_status": "NOT_ESTABLISHED",
            "source_freshness_pressure": None,
            "source_freshness_basis": "NO_GOVERNED_SOURCE_FRESHNESS_EVALUATION_SUPPLIED_TO_TI05",
            # Deprecated compatibility field: never populate from snapshot_state.
            "freshness_pressure": None,
            "temporal_revalidation_required": temporal_context.get("revalidation_required") if temporal_context.get("revalidation_required_supplied") else None,
            "basis": comparison["basis"],
            "limitations": tuple(cls._unique(limitations)),
        }

    @classmethod
    def _trend_profile(
        cls,
        *,
        history: Sequence[Mapping[str, Any]],
        state: CanonicalTrustIntelligenceState,
        temporal_context: Mapping[str, Any],
        current_observed_at: Any = None,
        current_methodology_version: Any = None,
    ) -> dict[str, Any]:
        records = [item for item in history if isinstance(item, Mapping)]
        prior_state = temporal_context.get("prior_state")
        prior_observed_at = temporal_context.get("prior_generated_at")
        prior_timestamp_basis = temporal_context.get("prior_timestamp_basis")
        prior_methodology_version = temporal_context.get("prior_methodology_version")
        comparison = TrustIntelligenceService._temporal_comparison(
            records,
            state.current_state,
            prior_state=prior_state,
            prior_observed_at=prior_observed_at,
            prior_timestamp_basis=prior_timestamp_basis,
            current_observed_at=current_observed_at,
            current_timestamp_basis="CANONICAL_TI_SNAPSHOT_GENERATED_AT" if current_observed_at is not None else "NOT_SUPPLIED",
            prior_methodology_version=prior_methodology_version,
            current_methodology_version=current_methodology_version,
        )
        trend_value = state.trend
        limitations = list(comparison["limitations"])
        if not records and not prior_state:
            trend_value = "INSUFFICIENT_HISTORY"
            limitations.append("Trend requires at least one prior governed TI state observation.")
        elif comparison["comparison_status"] != "ESTABLISHED":
            trend_value = "NOT_ESTABLISHED"
        elif comparison["states_equal"]:
            trend_value = "STABLE"
        else:
            # Categorical state changes establish a transition, not a direction.
            trend_value = "NOT_ESTABLISHED"
            limitations.append("A categorical state change was observed, but no authoritative directional trend determination was supplied.")
        return {
            "trend": trend_value,
            "change_direction": trend_value,
            "prior_state": comparison["prior_state"],
            "current_state": state.current_state,
            "methodology_version": current_methodology_version or None,
            "history_depth": len(records),
            "prior_observed_at": comparison["prior_observed_at"],
            "current_observed_at": current_observed_at,
            "comparison_status": comparison["comparison_status"],
            "interpretation": (
                "No directional state change observed across comparable, chronologically ordered observations."
                if trend_value == "STABLE" else
                "Trend direction is not established from the available canonical comparison basis."
            ),
            "basis": comparison["basis"],
            "limitations": tuple(cls._unique(limitations)),
        }

    @classmethod
    def _diligence_delta(
        cls,
        *,
        historical_states: Sequence[Mapping[str, Any]],
        current_state: str,
        current_confidence: str,
        current_readiness: str,
        affected_pillars: Sequence[str],
        revalidation_trigger_state: str,
    ) -> TIDiligenceDelta:
        records = [item for item in historical_states if isinstance(item, Mapping)]
        if not records:
            return TIDiligenceDelta(
                status="NO_PRIOR_STATE",
                prior_state=None,
                current_state=current_state,
                current_confidence=current_confidence,
                current_readiness=current_readiness,
                affected_pillars=tuple(affected_pillars),
                revalidation_state=revalidation_trigger_state,
                limitations=("No prior retained TI state exists; the current state is the baseline for future diligence deltas.",),
            )
        prior = records[-1]
        prior_state = cls._normalize(
            prior.get("current_trust_state") or prior.get("trust_state") or prior.get("state")
        ) or None
        prior_confidence = cls._normalize(prior.get("confidence")) or None
        prior_readiness = cls._normalize(prior.get("readiness")) or None
        changed: list[str] = []
        if prior_state != cls._normalize(current_state):
            changed.append("current_state")
        if prior_confidence != cls._normalize(current_confidence):
            changed.append("confidence")
        if prior_readiness != cls._normalize(current_readiness):
            changed.append("readiness")
        methodology_version = cls._normalize(prior.get("methodology_version")) or None
        if methodology_version and methodology_version != cls._normalize(METHODOLOGY_VERSION):
            changed.append("methodology_version")
        if changed:
            status = "STATE_CHANGED" if "current_state" in changed else "ATTRIBUTES_CHANGED"
        else:
            status = "NO_CHANGE"
        limitations = [
            "Historical TI observations retain synthesis metadata; lower-pillar historical deltas are not inferred from absent ledger detail.",
        ]
        return TIDiligenceDelta(
            status=status,
            prior_state=prior_state,
            current_state=current_state,
            prior_confidence=prior_confidence,
            current_confidence=current_confidence,
            prior_readiness=prior_readiness,
            current_readiness=current_readiness,
            changed_dimensions=tuple(changed),
            affected_pillars=tuple(affected_pillars),
            revalidation_state=revalidation_trigger_state,
            limitations=tuple(limitations),
        )

    @staticmethod
    def _diligence_delta_payload(delta: TIDiligenceDelta) -> dict[str, Any]:
        return {
            "status": delta.status,
            "prior_state": delta.prior_state,
            "current_state": delta.current_state,
            "prior_confidence": delta.prior_confidence,
            "current_confidence": delta.current_confidence,
            "prior_readiness": delta.prior_readiness,
            "current_readiness": delta.current_readiness,
            "changed_dimensions": delta.changed_dimensions,
            "affected_pillars": delta.affected_pillars,
            "revalidation_state": delta.revalidation_state,
            "basis": delta.basis,
            "limitations": delta.limitations,
        }

    @classmethod
    def _annotate_history_item(
        cls,
        item: Mapping[str, Any],
        *,
        state: CanonicalTrustIntelligenceState,
    ) -> dict[str, Any]:
        output = dict(item)
        output.update(
            {
                # Temporal Trust stores the append-only observation; Trust Intelligence
                # owns the canonical state determination represented by that observation.
                "source": "TRUST_INTELLIGENCE",
                "owner": "TRUST_INTELLIGENCE",
                "ledger_owner": "TEMPORAL_TRUST",
                "basis": "RETAINED_TI_STATE_OBSERVATION_STORED_IN_TEMPORAL_TRUST",
                # Do not backfill a historical methodology from the current state.
                "methodology_version": item.get("methodology_version"),
                "limitations": (
                    "Historical observation reflects the retained TI synthesis state; lower-pillar history is not inferred.",
                    "Temporal Trust is the append-only ledger owner; Trust Intelligence owns the state determination.",
                ),
            }
        )
        return output

    @classmethod
    def _annotate_observation(
        cls,
        item: Mapping[str, Any],
        *,
        state: CanonicalTrustIntelligenceState,
    ) -> dict[str, Any]:
        output = dict(item)
        output.update(
            {
                "source": output.get("source") or output.get("source_type") or "TEMPORAL_TRUST",
                "owner": "TEMPORAL_TRUST",
                "basis": "TEMPORAL_TRUST_OBSERVATION_CONTEXT",
                # Event/observation method metadata stays source-supplied; it is not
                # inherited from the current TI methodology.
                "methodology_version": output.get("methodology_version"),
                "limitations": (
                    "Observation semantics are carried from existing temporal event context; causal significance is not inferred by this projection.",
                ),
            }
        )
        return output

    @classmethod
    def _analytic_metadata(
        cls,
        basis: str,
        limitations: Sequence[str],
        *,
        source: str = "TRUST_INTELLIGENCE",
        owner: str = "TRUST_INTELLIGENCE",
    ) -> dict[str, Any]:
        return {
            "source": source,
            "owner": owner,
            "basis": basis,
            "methodology_version": cls.METHODOLOGY_VERSION,
            "contract_version": cls.ANALYTICS_CONTRACT_VERSION,
            "limitations": tuple(str(item) for item in limitations if str(item).strip()),
        }

    @classmethod
    def _with_contract(
        cls,
        payload: Mapping[str, Any],
        *,
        basis: str,
        limitations: Sequence[str],
    ) -> dict[str, Any]:
        result = dict(payload)
        result.update(
            cls._analytic_metadata(basis, limitations)
        )
        return result

    @classmethod
    def _temporal_mapping(cls, temporal_state: Any | None) -> dict[str, Any]:
        if temporal_state is None:
            return {}
        if isinstance(temporal_state, Mapping):
            return dict(temporal_state)
        if is_dataclass(temporal_state):
            try:
                return dict(asdict(temporal_state))
            except Exception:
                pass
        values: dict[str, Any] = {}
        for name in (
            "current_state",
            "revalidation_required",
            "revalidation_status",
            "revalidation_state",
            "trigger_state",
            "stale_since",
            "last_event_id",
            "reasons",
            "open_requests",
        ):
            value = getattr(temporal_state, name, None)
            if value is not None:
                values[name] = value
        return values

    @classmethod
    def _request_mapping(cls, request: Any) -> dict[str, Any]:
        if isinstance(request, Mapping):
            return dict(request)
        if is_dataclass(request):
            try:
                return dict(asdict(request))
            except Exception:
                pass
        return {
            name: getattr(request, name, None)
            for name in (
                "request_id",
                "event_id",
                "workspace_id",
                "claim_id",
                "version_number",
                "scope",
                "status",
                "reasons",
                "created_at",
                "metadata",
            )
            if getattr(request, name, None) is not None
        }

    @classmethod
    def _temporal_context(
        cls,
        temporal_state: Mapping[str, Any] | Any | None,
        historical_states: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        temporal = cls._temporal_mapping(temporal_state)
        history = [item for item in historical_states if isinstance(item, Mapping)]
        prior = history[-1] if history else {}
        raw_open_requests = temporal.get("open_requests")
        open_requests_supplied = (
            "open_requests" in temporal
            and isinstance(raw_open_requests, (list, tuple))
        )
        requests = tuple(
            cls._request_mapping(item)
            for item in (raw_open_requests if open_requests_supplied else ())
        )
        minimum_scopes = tuple(
            dict.fromkeys(
                str(item.get("scope") or item.get("metadata", {}).get("minimum_scope"))
                for item in requests
                if str(item.get("scope") or item.get("metadata", {}).get("minimum_scope") or "").strip()
            )
        )
        affected_pillars: list[str] = []
        request_reasons: list[str] = []
        for request in requests:
            metadata = request.get("metadata") if isinstance(request.get("metadata"), Mapping) else {}
            affected_pillars.extend(
                str(item).strip().upper()
                for item in (metadata.get("affected_pillars") or ())
                if str(item).strip()
            )
            request_reasons.extend(
                str(item).strip()
                for item in (request.get("reasons") or ())
                if str(item).strip()
            )
        raw_revalidation_required = temporal.get("revalidation_required")
        # This is a typed decision field. A non-empty string such as "false"
        # must not become True merely because it is truthy in Python.
        revalidation_required_supplied = isinstance(raw_revalidation_required, bool)
        revalidation_status_supplied = any(
            key in temporal and temporal.get(key) not in (None, "")
            for key in ("revalidation_status", "revalidation_state", "trigger_state")
        )
        has_event_reference = bool(temporal.get("last_event_id"))
        current_state_supplied = temporal.get("current_state") not in (None, "")
        has_open_requests = bool(requests)
        has_reason = bool(temporal.get("reasons") or request_reasons)
        source_evaluated = (
            revalidation_required_supplied
            or revalidation_status_supplied
            or has_event_reference
            or current_state_supplied
            or has_open_requests
            or has_reason
            or open_requests_supplied
            or bool(temporal.get("stale_since"))
        )
        current_state = cls._normalize(temporal.get("current_state"))
        if not current_state or current_state in {"CURRENT", "NOT_ESTABLISHED"} and not source_evaluated:
            current_state = "NOT_ESTABLISHED"
        return {
            "evaluation_status": "ESTABLISHED" if source_evaluated else "NOT_ESTABLISHED",
            "monitoring_status": "CONTEXT_SUPPLIED" if source_evaluated else "NOT_ESTABLISHED",
            "monitoring_basis": "EXPLICIT_TEMPORAL_TRUST_STATE_OR_REQUEST_REGISTER" if source_evaluated else "NO_TEMPORAL_TRUST_EVALUATION_SUPPLIED",
            "open_requests_supplied": open_requests_supplied,
            "current_state_supplied": current_state_supplied,
            "revalidation_required_supplied": revalidation_required_supplied,
            "revalidation_status_supplied": revalidation_status_supplied,
            "current_state": current_state,
            "revalidation_status": temporal.get("revalidation_status"),
            "revalidation_state": temporal.get("revalidation_state"),
            "trigger_state": temporal.get("trigger_state"),
            "revalidation_required": (
                raw_revalidation_required if revalidation_required_supplied else None
            ),
            "stale_since": temporal.get("stale_since"),
            "last_event_id": temporal.get("last_event_id"),
            "reasons": tuple(
                dict.fromkeys(
                    [
                        *(
                            str(x)
                            for x in (temporal.get("reasons") or ())
                            if str(x).strip()
                        ),
                        *request_reasons,
                    ]
                )
            ),
            "open_request_count": len(requests) if open_requests_supplied else None,
            "open_requests": requests if open_requests_supplied else None,
            "minimum_revalidation_scopes": minimum_scopes,
            "affected_pillars": tuple(dict.fromkeys(affected_pillars)),
            "prior_state": cls._normalize(
                prior.get("current_trust_state") or prior.get("trust_state") or prior.get("state")
            ) or None,
            # Only Temporal Trust effective_at (the canonical TI snapshot time) is state chronology.
            # Ledger-recorded observed_at remains a separate audit timestamp.
            "prior_generated_at": prior.get("snapshot_generated_at") or prior.get("generated_at") or prior.get("timestamp"),
            "prior_timestamp_basis": prior.get("timestamp_basis") or "NOT_SUPPLIED",
            "prior_ledger_recorded_at": prior.get("ledger_recorded_at") or prior.get("observed_at"),
            "prior_state_id": prior.get("state_id") or prior.get("event_id"),
            "history_observation_count": len(history),
            "history_source": "TEMPORAL_TRUST_TI_STATE_OBSERVED",
            "prior_methodology_version": prior.get("methodology_version"),
        }

    @classmethod
    def _drivers(cls, pillars: Sequence[TIPillarState]) -> tuple[str, ...]:
        result: list[str] = []
        for pillar in pillars:
            if pillar.pillar_posture == "ESTABLISHED":
                result.append(f"{pillar.pillar}: established current state.")
            elif pillar.pillar_posture == "DEVELOPING":
                result.append(f"{pillar.pillar}: developing or not-yet-established state.")
            elif pillar.pillar_posture == "LIMITED":
                result.append(f"{pillar.pillar}: limited or conditional state.")
            else:
                result.append(f"{pillar.pillar}: insufficient state requiring resolution.")
        return tuple(result)

    @classmethod
    def _limitations(
        cls,
        *,
        pillars: Sequence[TIPillarState],
        coverage: Mapping[str, Any],
        confidence_dimensions: Mapping[str, Any],
    ) -> tuple[str, ...]:
        limitations: list[str] = []
        if coverage.get("current") != coverage.get("required"):
            limitations.append(
                f"{coverage.get('current', 0)} of {coverage.get('required', 0)} lower-pillar snapshots are current."
            )
        limitations.extend(
            limitation
            for pillar in pillars
            for limitation in pillar.limitations
        )
        if confidence_dimensions.get("verification_availability", 0) < 1:
            limitations.append("Not every lower-pillar dependency exposes an explicit verification state or band.")
        return tuple(cls._unique(limitations))

    @classmethod
    def _observations(
        cls,
        events: Sequence[Mapping[str, Any] | str],
    ) -> tuple[Mapping[str, Any], ...]:
        """Normalize Temporal Trust events without discarding their audit envelope.

        Temporal Trust remains authoritative for event identity, materiality,
        temporal resolution and revalidation scope. TI only shapes the fields
        needed for downstream read models; it does not reclassify events.
        """
        observations: list[Mapping[str, Any]] = []
        for event in events:
            if not isinstance(event, Mapping):
                raw_event = str(event).strip()
                if raw_event:
                    observations.append({
                        "event_id": None,
                        "observation_id": None,
                        "event_type": cls._normalize(raw_event),
                        "source": "UNKNOWN",
                        "source_type": "UNKNOWN",
                        "source_domain": "UNKNOWN",
                        "dependency_key": None,
                        "materiality": "UNKNOWN",
                        "effective_at": None,
                        "observed_at": None,
                        "before_state": {},
                        "after_state": {},
                        "limitations": ("Legacy string event has no canonical event identity or temporal envelope.",),
                    })
                continue

            metadata = event.get("metadata") if isinstance(event.get("metadata"), Mapping) else {}
            temporal_resolution = metadata.get("temporal_resolution") if isinstance(metadata, Mapping) else {}
            if not isinstance(temporal_resolution, Mapping):
                temporal_resolution = {}

            event_id = event.get("event_id") or event.get("observation_id")
            event_type = cls._normalize(event.get("event_type") or event.get("type") or event.get("name"))
            source_type = event.get("source_type") or event.get("source") or event.get("source_domain") or event.get("source_system") or "UNKNOWN"
            source_domain = event.get("source_domain") or event.get("source_system") or event.get("source_type") or event.get("source") or "UNKNOWN"

            # Metric identity may be supplied at the event root or within the
            # producer-owned metadata. Keep the original identifiers; do not
            # infer a metric from numeric values or arbitrary payload keys.
            metric_key = next((
                event.get(field) for field in ("metric_key", "metric", "analytical_metric", "output_key", "metric_id")
                if event.get(field) not in (None, "")
            ), None)
            if metric_key is None and isinstance(metadata, Mapping):
                metric_key = next((
                    metadata.get(field) for field in ("metric_key", "metric", "analytical_metric", "output_key", "metric_id")
                    if metadata.get(field) not in (None, "")
                ), None)

            affected_claim_ids = temporal_resolution.get("affected_claim_ids") or event.get("affected_claim_ids") or ()
            affected_pillars = event.get("affected_pillars") or temporal_resolution.get("affected_pillars") or ()
            revalidation_resolutions = event.get("revalidation_resolutions") or temporal_resolution.get("resolutions") or ()

            observation: dict[str, Any] = {
                "event_id": event_id,
                "observation_id": event_id,
                "event_type": event_type,
                "source": source_type,
                "source_type": source_type,
                "source_domain": source_domain,
                "source_system": event.get("source_system") or source_domain,
                "dependency_key": event.get("dependency_key"),
                "metric_key": metric_key,
                "metric": event.get("metric") or metric_key,
                "analytical_metric": event.get("analytical_metric") or metric_key,
                "materiality": cls._normalize(event.get("materiality") or "UNKNOWN"),
                "effective_at": event.get("effective_at"),
                "observed_at": event.get("observed_at"),
                "source_reference": event.get("source_reference"),
                "actor_id": event.get("actor_id"),
                "before_state": event.get("before_state") if isinstance(event.get("before_state"), Mapping) else {},
                "after_state": event.get("after_state") if isinstance(event.get("after_state"), Mapping) else {},
                "affected_pillars": tuple(str(value) for value in affected_pillars if value is not None),
                "affected_claim_ids": tuple(affected_claim_ids),
                "revalidation_resolutions": tuple(revalidation_resolutions),
                "temporal_resolution": dict(temporal_resolution),
                "metadata": dict(metadata),
                "payload_hash": event.get("payload_hash"),
            }
            # Preserve known source fields used by event readers when supplied.
            for field in (
                "workspace_id", "claim_id", "version_number", "snapshot_reference",
                "evidence_reference", "source_event_id", "event_family", "change_kind",
                "temporal_resolution_state", "revalidation_required", "impact_context",
            ):
                if event.get(field) is not None:
                    observation[field] = event[field]
            observations.append(observation)
        return tuple(observations)

    @classmethod
    def _event_revalidation_triggers(
        cls,
        events: Sequence[Mapping[str, Any] | str],
    ) -> tuple[str, ...]:
        triggers: list[str] = []
        for event in events:
            raw = (
                event.get("event_type") or event.get("type") or event.get("name")
                if isinstance(event, Mapping)
                else event
            )
            value = cls._normalize(raw)
            if value:
                triggers.append(value)
        return tuple(cls._unique(triggers))

    @classmethod
    def _pillar_revalidation_triggers(cls, pillars: Sequence[TIPillarState]) -> tuple[str, ...]:
        triggers: list[str] = []
        for pillar in pillars:
            if pillar.snapshot_state == "STALE":
                triggers.append(f"{pillar.pillar}:STALE_SNAPSHOT")
            elif pillar.snapshot_state in BLOCKING_SNAPSHOT_STATES:
                triggers.append(f"{pillar.pillar}:{pillar.snapshot_state}")
            elif pillar.pillar_posture in {"LIMITED", "INSUFFICIENT"}:
                triggers.append(f"{pillar.pillar}:VERIFICATION_POSTURE_CHANGE")
        return tuple(cls._unique(triggers))

    @classmethod
    def _temporal_revalidation_triggers(
        cls,
        temporal_state: Mapping[str, Any] | Any | None,
    ) -> tuple[str, ...]:
        temporal = cls._temporal_mapping(temporal_state)
        if not temporal.get("revalidation_required"):
            return ()
        values = [
            str(item)
            for item in (temporal.get("reasons") or ())
            if str(item).strip()
        ]
        for request in temporal.get("open_requests") or ():
            mapped = cls._request_mapping(request)
            scope = mapped.get("scope") or (mapped.get("metadata") or {}).get("minimum_scope")
            if scope:
                values.append(f"SCOPE:{scope}")
            for reason in mapped.get("reasons") or ():
                if str(reason).strip():
                    values.append(str(reason))
        if not values:
            values.append("TEMPORAL_REVALIDATION_REQUIRED")
        return tuple(cls._unique(values))

    @staticmethod
    def _normalize(value: Any) -> str:
        return str(value or "").strip().upper().replace("-", "_").replace(" ", "_")

    @staticmethod
    def _text_or_none(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @staticmethod
    def _int_or_none(value: Any) -> int | None:
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _unique(values: Iterable[str]) -> tuple[str, ...]:
        seen: set[str] = set()
        result: list[str] = []
        for value in values:
            text = str(value).strip()
            if not text or text in seen:
                continue
            seen.add(text)
            result.append(text)
        return tuple(result)
