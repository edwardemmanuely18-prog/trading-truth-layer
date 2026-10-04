from __future__ import annotations

"""Claim-level institutional intelligence engine for Claim Operations V2.

CIL is the deterministic interpretation bridge between the authored claim and
already-materialized evidence/analytics/verification state. It does not acquire
data, calculate TPS/DAS metrics, issue TVS verdicts, monitor temporal state,
perform cross-claim Trust Intelligence, or investigate/adjudicate anomalies.
"""

from dataclasses import replace
from typing import Any, Mapping

from .claim_intelligence_context import ClaimIntelligenceContextBuilder
from .claim_intelligence_contract import ClaimIntelligenceState
from .claim_intelligence_profiles import get_claim_intelligence_profile
from .claim_intelligence_rules import ClaimIntelligenceRules


class ClaimIntelligenceEngine:
    VERSION = "4.4"

    @staticmethod
    def _read(obj: Any, *names: str, default: Any = None) -> Any:
        if obj is None:
            return default
        if isinstance(obj, Mapping):
            for name in names:
                if name in obj and obj[name] is not None:
                    return obj[name]
            return default
        for name in names:
            value = getattr(obj, name, None)
            if value is not None:
                return value
        return default

    @staticmethod
    def _string(value: Any, default: str | None = None) -> str | None:
        if value is None:
            return default
        value = getattr(value, "value", value)
        text = str(value).strip()
        return text or default

    @staticmethod
    def _tuple_strings(value: Any) -> tuple[str, ...]:
        if value is None:
            return ()
        if isinstance(value, str):
            return (value,) if value.strip() else ()
        if isinstance(value, (tuple, list, set)):
            return tuple(str(item) for item in value if str(item).strip())
        return (str(value),) if str(value).strip() else ()

    @classmethod
    def _scope_summary(cls, specification: Any) -> str:
        scope = cls._read(specification, "scope")
        period_start = cls._string(cls._read(scope, "period_start"))
        period_end = cls._string(cls._read(scope, "period_end"))
        parts: list[str] = []
        if period_start or period_end:
            parts.append(f"period {period_start or 'open'} → {period_end or 'open'}")
        for field_name, label in (
            ("account_ids", "accounts"),
            ("entity_ids", "entities"),
            ("symbols", "symbols"),
            ("strategies", "strategies"),
            ("source_ids", "sources"),
            ("asset_classes", "asset classes"),
        ):
            values = cls._read(scope, field_name, default=()) or ()
            if values:
                parts.append(f"{label} {len(values)}")
        return "; ".join(parts) if parts else "Claim-defined scope"

    @classmethod
    def _evidence_posture(cls, evidence: Any) -> dict[str, Any]:
        counts = {
            str(key).upper(): int(value or 0)
            for key, value in (cls._read(evidence, "evidence_type_counts", default={}) or {}).items()
        }
        registered = int(cls._read(evidence, "registered_object_count", "registered_count", "evidence_count", default=0) or 0)
        mapped = cls._read(evidence, "mapped_count")
        eligible = cls._read(evidence, "eligible_count")
        mapped_excluded = cls._read(evidence, "mapped_excluded_count")
        unmapped = cls._read(evidence, "unmapped_count")
        if mapped_excluded is None and mapped is not None and eligible is not None:
            mapped_excluded = max(0, int(mapped) - int(eligible))
        if unmapped is None and mapped is not None:
            unmapped = max(0, registered - int(mapped))
        invariants = {
            "registered_equals_mapped_plus_unmapped": (
                mapped is not None and unmapped is not None and registered == int(mapped) + int(unmapped)
            ),
            "mapped_equals_eligible_plus_mapped_excluded": (
                mapped is not None and eligible is not None and mapped_excluded is not None
                and int(mapped) == int(eligible) + int(mapped_excluded)
            ),
        }
        return {
            "registered_objects": registered,
            "mapped_objects": mapped,
            "eligible_objects": eligible,
            "mapped_excluded_objects": mapped_excluded,
            "unmapped_objects": unmapped,
            "evidence_type_counts": counts,
            "observed_classes": max(
                int(cls._read(evidence, "evidence_type_count", default=0) or 0),
                len(counts),
            ),
            "required_coverage": cls._read(evidence, "required_evidence_coverage_ratio", "coverage_ratio"),
            "evidence_class_coverage": cls._read(evidence, "evidence_class_coverage_ratio"),
            "eligible_object_ratio": cls._read(evidence, "eligible_object_coverage_ratio", "object_coverage_ratio"),
            "required_requirement_count": int(cls._read(evidence, "required_requirement_count", default=0) or 0),
            "matched_required_requirement_count": int(cls._read(evidence, "matched_required_requirement_count", default=0) or 0),
            "missing_required_requirement_count": int(cls._read(evidence, "missing_required_requirement_count", default=0) or 0),
            "missing_required": list(cls._read(evidence, "missing_required", default=()) or ()),
            "population_invariants": invariants,
            "evidence_quality": cls._string(cls._read(evidence, "evidence_quality", "quality"), "NOT_ESTABLISHED"),
            "coverage_basis": cls._string(cls._read(evidence, "coverage_basis")),
        }

    @classmethod
    def _reasoning_posture(cls, reasoning: Any | None) -> dict[str, Any]:
        if reasoning is None:
            return {
                "status": "NOT_MATERIALIZED",
                "authority": "NOT_AVAILABLE",
                "coverage": "NOT_AVAILABLE",
                "independence": "NOT_AVAILABLE",
                "dependency": "NOT_AVAILABLE",
                "representation": "NOT_AVAILABLE",
                "reconciliation": "NOT_AVAILABLE",
                "conflicts": 0,
                "open_conflicts": 0,
                "limitations": [],
            }
        reconciliation = cls._read(reasoning, "reconciliation_context")
        conflicts = int(cls._read(reasoning, "unresolved_conflict_count", default=0) or 0)
        if reconciliation is not None:
            conflicts = int(cls._read(reconciliation, "unresolved_conflict_count", default=conflicts) or conflicts)
        return {
            "status": cls._string(cls._read(reasoning, "materialization_status", "reasoning_status", "status"), "NOT_MATERIALIZED"),
            "reasoning_run_id": cls._string(cls._read(reasoning, "reasoning_run_id")),
            "authority": cls._string(cls._read(cls._read(reasoning, "authority_context"), "status", "state"), "NOT_AVAILABLE"),
            "coverage": cls._string(cls._read(cls._read(reasoning, "coverage_context"), "status", "state"), "NOT_AVAILABLE"),
            "independence": cls._string(cls._read(cls._read(reasoning, "independence_context"), "status", "state"), "NOT_AVAILABLE"),
            "dependency": cls._string(cls._read(cls._read(reasoning, "dependency_context"), "status", "state"), "NOT_AVAILABLE"),
            "representation": cls._string(cls._read(cls._read(reasoning, "representation_context"), "status", "state"), "NOT_AVAILABLE"),
            "reconciliation": cls._string(cls._read(reconciliation, "status", "state"), "NOT_AVAILABLE"),
            "conflicts": len(tuple(cls._read(reasoning, "conflicts", default=()) or ())),
            "open_conflicts": conflicts,
            "limitations": [str(v) for v in (cls._read(reasoning, "limitations", default=()) or ())],
        }

    @classmethod
    def _verification_posture(cls, verification: Any) -> dict[str, Any]:
        return {
            "available": bool(cls._read(verification, "available", default=False)),
            "state": cls._string(cls._read(verification, "verification_state", "state"), "NOT_AVAILABLE"),
            "band": cls._string(cls._read(verification, "verification_band", "band"), "NOT_AVAILABLE"),
            "assessed_score": cls._read(verification, "assessed_verification_score"),
            "assessed_maximum": cls._read(verification, "assessed_verification_maximum"),
            "score_basis": cls._read(verification, "score_basis"),
            "component_states": dict(cls._read(verification, "component_states", default={}) or {}),
            "component_details": dict(cls._read(verification, "component_details", default={}) or {}),
            "limitations": [str(v) for v in (cls._read(verification, "limitations", default=()) or ())],
        }

    @classmethod
    def _temporal_posture(cls, specification: Any, temporal_state: Any | None) -> dict[str, Any]:
        freshness = cls._read(specification, "freshness_revalidation")
        current_state = cls._string(cls._read(temporal_state, "current_state", "state"), "NOT_MATERIALIZED")
        required = cls._read(temporal_state, "revalidation_required")
        applicable = bool(
            cls._read(freshness, "freshness_mode", "policy_mode")
            or cls._read(cls._read(specification, "scope"), "period_start")
            or cls._read(cls._read(specification, "scope"), "period_end")
            or cls._read(freshness, "event_triggers")
        )
        return {
            "applicable": applicable,
            "current_state": current_state,
            "revalidation_required": bool(required),
            "revalidation_status": "REQUIRED" if required else ("APPLICABLE · NO REVALIDATION REQUIRED" if applicable else "NOT_APPLICABLE"),
            "freshness_mode": cls._string(cls._read(freshness, "freshness_mode", "policy_mode")),
            "freshness_basis": cls._string(cls._read(freshness, "freshness_basis", "policy_basis")),
            "expected_freshness_seconds": cls._read(freshness, "expected_freshness_seconds"),
            "evidence_age_limit_seconds": cls._read(freshness, "evidence_age_limit_seconds"),
            "change_sensitive": bool(cls._read(freshness, "change_sensitive", default=False)),
            "event_triggers": list(cls._read(freshness, "event_triggers", default=()) or ()),
            "review_conditions": list(cls._read(freshness, "review_conditions", default=()) or ()),
            "revalidation_scope": list(cls._read(freshness, "revalidation_scope", default=()) or ()),
            "reasons": [str(v) for v in (cls._read(temporal_state, "reasons", default=()) or ())],
        }

    @classmethod
    def _materiality_posture(cls, specification: Any) -> dict[str, Any]:
        materiality = cls._read(specification, "materiality_context")
        return {
            "level": cls._string(cls._read(materiality, "default_level"), "MODERATE"),
            "basis": [str(v) for v in (cls._read(materiality, "materiality_basis", default=()) or ())],
            "decision_dimensions": [str(v) for v in (cls._read(materiality, "decision_impact_dimensions", default=()) or ())],
            "material_finding_categories": [str(v) for v in (cls._read(materiality, "material_findings", default=()) or ())],
            "threshold_policy": cls._string(cls._read(materiality, "threshold_policy"), "CLAIM_SPECIFIC"),
        }

    @classmethod
    def _relationships(
        cls,
        *,
        intent: Any,
        dimensions: Any,
        evidence: Any,
        performance: Any,
        analytics: Any,
        reasoning: Any,
        verification: Any,
        claim_id: int | None,
        version_number: int | None,
        generated_at: str | None,
    ) -> tuple[Mapping[str, Any], ...]:
        counts = cls._read(evidence, "evidence_type_counts", default={}) or {}
        edges: list[Mapping[str, Any]] = []

        for dimension in dimensions:
            if getattr(dimension, "state", "") == "NOT_APPLICABLE":
                continue
            source = f"CLAIM:{claim_id or 'UNIDENTIFIED'}"
            target = f"DECISION:{getattr(dimension, 'dimension', 'UNKNOWN')}"
            edges.append({
                "source": source,
                "relationship": "SUPPORTS_DECISION_DIMENSION",
                "target": target,
                "direction": "FORWARD",
                "state": getattr(dimension, "state", "CONDITIONAL"),
                "basis": "CIL_DECISION_DIMENSION_ASSESSMENT",
                "evidence_basis": tuple(getattr(dimension, "evidence_refs", ()) or ()),
                "analytics_basis": tuple(getattr(dimension, "analytic_refs", ()) or ()),
                "reasoning_basis": tuple(getattr(dimension, "reasoning_refs", ()) or ()),
                "verification_basis": tuple(getattr(dimension, "verification_refs", ()) or ()),
                "generated_at": generated_at,
                "claim_id": claim_id,
                "version_number": version_number,
            })

        for evidence_type, count in counts.items():
            if int(count or 0) <= 0:
                continue
            edges.append({
                "source": f"CLAIM:{claim_id or 'UNIDENTIFIED'}",
                "relationship": "DEPENDS_ON",
                "target": str(evidence_type),
                "direction": "FORWARD",
                "state": "OBSERVED",
                "basis": "MATERIALIZED_EVIDENCE_STATE",
                "evidence_basis": (str(evidence_type),),
                "analytics_basis": (),
                "verification_basis": (),
                "generated_at": generated_at,
                "claim_id": claim_id,
                "version_number": version_number,
            })

        calc = "MATERIALIZED" if performance is not None or analytics is not None else "NOT_MATERIALIZED"
        edges.append({
            "source": f"CLAIM:{claim_id or 'UNIDENTIFIED'}",
            "relationship": "NORMALIZED_BY",
            "target": "CNS",
            "direction": "FORWARD",
            "state": calc,
            "basis": "CALCULATION_CONTEXT",
            "evidence_basis": (),
            "analytics_basis": (),
            "verification_basis": (),
            "generated_at": generated_at,
            "claim_id": claim_id,
            "version_number": version_number,
        })
        edges.append({
            "source": f"CLAIM:{claim_id or 'UNIDENTIFIED'}",
            "relationship": "ANALYZED_BY",
            "target": "TPS",
            "direction": "FORWARD",
            "state": "COMPUTED" if bool(cls._read(performance, "available", default=False)) else "NOT_APPLICABLE",
            "basis": "TPS_OUTPUT",
            "evidence_basis": ("TRADE",),
            "analytics_basis": ("TPS",),
            "verification_basis": (),
            "generated_at": generated_at,
            "claim_id": claim_id,
            "version_number": version_number,
        })
        computed_das = tuple(
            str(k) for k, v in (cls._read(analytics, "domain_output_states", default={}) or {}).items()
            if str(v).upper() == "COMPUTED"
        )
        edges.append({
            "source": f"CLAIM:{claim_id or 'UNIDENTIFIED'}",
            "relationship": "ANALYZED_BY",
            "target": "DAS",
            "direction": "FORWARD",
            "state": "COMPUTED" if computed_das else "NO_COMPUTED_OUTPUT",
            "basis": "DAS_OUTPUT",
            "evidence_basis": (),
            "analytics_basis": computed_das,
            "verification_basis": (),
            "generated_at": generated_at,
            "claim_id": claim_id,
            "version_number": version_number,
        })
        edges.append({
            "source": f"CLAIM:{claim_id or 'UNIDENTIFIED'}",
            "relationship": "REASONED_BY",
            "target": "Evidence Reasoning",
            "direction": "FORWARD",
            "state": cls._string(cls._read(reasoning, "materialization_status", "status"), "NOT_MATERIALIZED"),
            "basis": "EVIDENCE_REASONING_STATE",
            "evidence_basis": (),
            "analytics_basis": (),
            "verification_basis": (),
            "generated_at": generated_at,
            "claim_id": claim_id,
            "version_number": version_number,
        })
        verification_state = cls._string(cls._read(verification, "verification_state", "state"), "NOT_AVAILABLE")
        edges.append({
            "source": f"CLAIM:{claim_id or 'UNIDENTIFIED'}",
            "relationship": "VERIFIED_BY",
            "target": "TVS",
            "direction": "FORWARD",
            "state": verification_state,
            "basis": "TVS_VERIFICATION_CONTEXT",
            "evidence_basis": (),
            "analytics_basis": (),
            "verification_basis": (f"TVS:{verification_state}",),
            "generated_at": generated_at,
            "claim_id": claim_id,
            "version_number": version_number,
        })
        edges.append({
            "source": f"CLAIM:{claim_id or 'UNIDENTIFIED'}",
            "relationship": "CONTRIBUTES_TO",
            "target": "Trust Intelligence",
            "direction": "FORWARD",
            "state": "BOUNDED_CLAIM_LEVEL_INPUT",
            "basis": "CIL_TRUST_CONTRIBUTION_BOUNDARY",
            "evidence_basis": (),
            "analytics_basis": (),
            "verification_basis": (f"TVS:{verification_state}",),
            "generated_at": generated_at,
            "claim_id": claim_id,
            "version_number": version_number,
        })
        return tuple(edges)

    @classmethod
    def compose(cls, *, claim: Any, evidence: Any, performance: Any, verification: Any, analytics: Any, observed_scope: Any, evidence_reasoning_context: Any | None = None, temporal_state: Any | None = None, normalized_calculation_context: Any | None = None) -> Mapping[str, Any]:
        specification = cls._read(claim, "specification")
        claim_type_obj = cls._read(specification, "claim_type")
        claim_type = cls._string(cls._read(claim_type_obj, "value", default=claim_type_obj), "UNKNOWN").upper()
        profile = get_claim_intelligence_profile(claim_type)
        contract = profile.contract
        identity = cls._read(specification, "identity")
        claim_id = cls._read(identity, "claim_id")
        version_number = cls._read(identity, "version_number")
        generated_at = cls._string(cls._read(evidence_reasoning_context, "generated_at")) or cls._string(cls._read(analytics, "generated_at"))

        intent, context = ClaimIntelligenceContextBuilder.build(
            claim=claim,
            claim_type=claim_type,
            profile=profile,
            evidence=evidence,
            performance=performance,
            analytics=analytics,
            verification=verification,
            evidence_reasoning=evidence_reasoning_context,
            temporal_state=temporal_state,
        )

        # Plane A is authoritative for the question of this exact claim
        # version. Claim-type profile/default wording is domain framing only;
        # it must never replace an authored institutional question.
        canonical_question = cls._string(
            cls._read(
                specification,
                "institutional_question",
            )
        )
        if canonical_question:
            intent = replace(
                intent,
                institutional_question=canonical_question,
            )

        claim_intent = intent
        evidence_posture = cls._evidence_posture(evidence)
        reasoning_posture = cls._reasoning_posture(evidence_reasoning_context)
        verification_posture = cls._verification_posture(verification)
        temporal_posture = cls._temporal_posture(specification, temporal_state)
        materiality_posture = cls._materiality_posture(specification)

        dimensions = ClaimIntelligenceRules.assess_dimensions(
            intent=intent,
            dimension_specs=contract.decision_dimensions,
            evidence=evidence,
            performance=performance,
            analytics=analytics,
            verification=verification,
            reasoning=evidence_reasoning_context,
            claim_id=claim_id,
            version_number=version_number,
            profile_version=contract.contract_version,
            generated_at=generated_at,
        )
        analytical_interpretations = ClaimIntelligenceRules.build_analytical_interpretations(
            intent=intent,
            profile=profile,
            dimension_specs=contract.decision_dimensions,
            analytics=analytics,
            performance=performance,
            evidence=evidence,
            claim_id=claim_id,
            version_number=version_number,
            generated_at=generated_at,
        )
        findings, strengths, limitations, risks, controls, recommendations, revalidation, iis_signals = ClaimIntelligenceRules.build_findings(
            intent=intent,
            dimensions=dimensions,
            analytical_interpretations=analytical_interpretations,
            evidence=evidence,
            performance=performance,
            analytics=analytics,
            verification=verification,
            reasoning=evidence_reasoning_context,
            temporal=temporal_state,
            profile=profile,
            claim_id=claim_id,
            version_number=version_number,
            generated_at=generated_at,
        )
        relationships = cls._relationships(
            intent=intent,
            dimensions=dimensions,
            evidence=evidence,
            performance=performance,
            analytics=analytics,
            reasoning=evidence_reasoning_context,
            verification=verification,
            claim_id=claim_id,
            version_number=version_number,
            generated_at=generated_at,
        )

        verification_state = str(verification_posture["state"]).upper()
        verification_band = str(verification_posture["band"]).upper()
        deep_material_findings = tuple(
            finding
            for finding in findings
            if str(getattr(finding, "materiality", "")).upper() in {"HIGH", "CRITICAL"}
            and str(getattr(finding, "finding_type", "")).upper()
            in {
                "PERFORMANCE_REPRODUCTION_GAP",
                "EXECUTION_REPRESENTATION_GAP",
                "POSITION_RECONCILIATION_BREAK",
                "PRICING_ANOMALY",
                "TRADE_COMPLETENESS_GAP",
                "ANALYTICAL_CONSISTENCY",
                "REVALIDATION_REQUIREMENT",
            }
        )
        high_limits = any(d.state in {"NOT_SUPPORTED", "CONFLICTED"} and d.decision_impact == "MATERIAL" for d in dimensions)
        limited = (
            any(d.state in {"SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED", "CONFLICTED"} for d in dimensions)
            or bool(limitations)
            or bool(revalidation)
            or bool(deep_material_findings)
        )
        if high_limits:
            institutional_verdict = "INSUFFICIENT OR CONFLICTED FOR MATERIAL DECISION DIMENSIONS"
        elif limited or verification_band in {"LIMITED", "INCONCLUSIVE", "INSUFFICIENT", "BLOCKED"}:
            institutional_verdict = "SUPPORTED WITH LIMITATIONS"
        elif any(d.state == "SUPPORTED" for d in dimensions):
            institutional_verdict = "SUPPORTED WITHIN CLAIM SCOPE"
        else:
            institutional_verdict = "EVIDENCE AND STATE MATERIALIZED · VERIFICATION PENDING"

        confidence = "LIMITED" if high_limits or verification_band in {"BLOCKED", "INCONCLUSIVE"} else "MODERATE" if limited else "HIGH"
        lifecycle = cls._read(cls._read(claim, "lifecycle"), "lifecycle", default="")
        visibility = cls._read(cls._read(claim, "lifecycle"), "visibility", default="")
        consumers = cls._read(specification, "consumers")
        disclosure_class = cls._string(cls._read(consumers, "disclosure_class"), "INTERNAL").upper()
        reliance_class = intent.reliance_class.upper()
        disclosure_eligible = str(lifecycle).upper() in {"PUBLISHED", "LOCKED"} and str(visibility).upper() == "PUBLIC" and disclosure_class not in {"INTERNAL", "PRIVATE", ""}
        blockers: list[str] = []
        if str(lifecycle).upper() not in {"PUBLISHED", "LOCKED"}:
            blockers.append("Claim lifecycle does not authorize publication.")
        if str(visibility).upper() != "PUBLIC":
            blockers.append("Claim visibility is not PUBLIC.")
        if disclosure_class in {"INTERNAL", "PRIVATE", ""}:
            blockers.append("Disclosure class does not authorize public exposure.")
        if verification_band in {"BLOCKED", "INCONCLUSIVE", "LIMITED", "INSUFFICIENT"}:
            blockers.append("Current verification state limits higher-assurance publication reliance.")
        public_trust = {
            "materialization_status": "MATERIALIZED",
            "current_posture": "ELIGIBLE" if disclosure_eligible else "RESTRICTED",
            "disclosure_eligible": disclosure_eligible,
            "currentness": temporal_posture["current_state"],
            "lifecycle": str(lifecycle).upper() if lifecycle else "NOT_ESTABLISHED",
            "visibility": str(visibility).upper() if visibility else "NOT_ESTABLISHED",
            "disclosure_class": disclosure_class,
            "reliance_class": reliance_class,
            "permitted_fields": list(contract.public_fields),
            "blocked_fields": ["unpublished_findings", "private_internal_evidence", "investigation_state"],
            "blocking_conditions": blockers,
            "verification_limitations": list(verification_posture["limitations"]),
            "lifecycle_dependency": "PUBLISHED_OR_LOCKED_AND_PUBLIC_VISIBILITY",
            "revalidation_triggers": list(contract.revalidation_triggers),
            "publication_basis": ["LIFECYCLE", "VISIBILITY", "DISCLOSURE_CLASS", "TVS_VERIFICATION_STATE", "CLAIM_INTELLIGENCE_STATE"],
            "summary": "Public disclosure remains bounded by claim lifecycle, visibility, disclosure policy and verification limitations. CIL does not authorize publication and never exposes IIS state.",
        }
        reliance_limitations = list(intent.reliance_limitations)
        if limited:
            reliance_limitations.append("Claim-level materialized limitations are present in the current state.")
        if verification_band in {"LIMITED", "INCONCLUSIVE", "INSUFFICIENT", "BLOCKED"}:
            reliance_limitations.append(f"TVS verification posture is {verification_band}.")
        reliance_state = "LIMITED" if reliance_limitations or reliance_class in {"HIGH", "INSTITUTIONAL"} and high_limits else "ALIGNED"
        reliance_posture = {
            "reliance_class": intent.reliance_class,
            "intended_consumers": list(intent.intended_consumers),
            "permitted_use": list(intent.permitted_use),
            "limitations": list(dict.fromkeys(reliance_limitations)),
            "current_reliance_state": reliance_state,
            "interpretation": "Reliance posture is derived from the authored consumer/reliance contract and current claim-level limitations; CIL does not decide whether a party should invest or allocate capital.",
        }
        trust_contribution = {
            "scope": "CLAIM_LEVEL_CONTRIBUTION_ONLY",
            "current_state": "LIMITED" if limited else "SUPPORTED",
            "decision_dimensions": [
                {"dimension": d.dimension, "state": d.state, "reliance_impact": d.reliance_impact}
                for d in dimensions if d.state != "NOT_APPLICABLE"
            ],
            "drivers": list(contract.trust_drivers),
            "interpretation": "CIL supplies bounded claim-level signals to Trust Intelligence. It does not calculate a universal trust score, cross-claim trend or capital-allocation recommendation.",
            "limitations": list(dict.fromkeys(limitations)),
        }

        positive_dims = [d.title for d in dimensions if d.state == "SUPPORTED"]
        limited_dims = [d.title for d in dimensions if d.state in {"SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED", "CONFLICTED"}]
        unsupported_dims = [d.title for d in dimensions if d.state == "NOT_SUPPORTED"]
        summary = (
            f"{intent.claim_name} (claim #{claim_id if claim_id is not None else 'unidentified'}, V{version_number or '?'}) "
            f"addresses '{intent.institutional_question}' for the decision: {intent.decision_supported}. "
            f"The current materialized state directly supports {', '.join(positive_dims[:4]) or 'no decision dimension'}" 
            f"{'; limitations affect ' + ', '.join(limited_dims[:4]) if limited_dims else ''}" 
            f"{'; unsupported: ' + ', '.join(unsupported_dims[:3]) if unsupported_dims else ''}. "
            f"Reliance posture is {reliance_state.lower()} and TVS remains the canonical verification authority. "
            "This is bounded claim-level interpretation; IIS investigation and cross-claim Trust Intelligence remain outside CIL."
        )

        rule_ids = tuple(dict.fromkeys(
            [
                *(f"CIL.DIMENSION.{d.dimension}" for d in dimensions if d.state != "NOT_APPLICABLE"),
                *(f.lineage.rule_id for f in findings if f.lineage is not None),
            ]
        ))
        lineage = {
            "claim_id": claim_id,
            "version_number": version_number,
            "profile_contract": contract.contract_version,
            "engine_version": cls.VERSION,
            "generated_at": generated_at,
            "decision_input": {
                "question": intent.institutional_question,
                "purpose": intent.purpose,
                "decision_supported": intent.decision_supported,
                "business_context": intent.business_context,
                "reliance_class": intent.reliance_class,
                "intended_consumers": list(intent.intended_consumers),
            },
        }

        state = ClaimIntelligenceState(
            engine="ClaimIntelligenceEngine",
            version=cls.VERSION,
            contract_version=contract.contract_version,
            profile_version=contract.contract_version,
            claim_type=claim_type,
            claim_id=claim_id,
            version_number=version_number,
            context={
                "claim": {
                    "name": intent.claim_name,
                    "type": claim_type,
                    "id": claim_id,
                    "version": version_number,
                },
                "institutional_intent": {
                    "question": intent.institutional_question,
                    "purpose": intent.purpose,
                    "decision_supported": intent.decision_supported,
                    "business_context": intent.business_context,
                },
                "reliance": {
                    "class": intent.reliance_class,
                    "intended_consumers": list(intent.intended_consumers),
                    "limitations": list(intent.reliance_limitations),
                },
                "scope": intent.scope,
                "scope_summary": intent.scope_summary,
                "restrictions": list(intent.restrictions),
            },
            intent={
                "institutional_question": intent.institutional_question,
                "purpose": intent.purpose,
                "decision_supported": intent.decision_supported,
                "business_context": intent.business_context,
                "intended_consumers": list(intent.intended_consumers),
                "reliance_class": intent.reliance_class,
                "reliance_limitations": list(intent.reliance_limitations),
                "permitted_use": list(intent.permitted_use),
                "scope_summary": intent.scope_summary,
                "materiality_level": intent.materiality_level,
                "materiality_dimensions": list(intent.materiality_dimensions),
                "freshness_policy": dict(intent.freshness_policy),
            },
            decision_dimensions=tuple(dimensions),
            evidence_posture=evidence_posture,
            analytical_posture={
                "families": list(profile.analytics_families),
                "computed_outputs": [i.metric for i in analytical_interpretations if i.state == "COMPUTED"],
                "insufficient_outputs": [i.metric for i in analytical_interpretations if i.state == "INSUFFICIENT"],
                "unavailable_outputs": [i.metric for i in analytical_interpretations if i.state == "UNAVAILABLE"],
                "interpretation_count": len(analytical_interpretations),
                "higher_order_reasoning": {
                    "finding_count": len(deep_material_findings),
                    "finding_types": list(dict.fromkeys(str(f.finding_type) for f in deep_material_findings)),
                    "analytical_consistency_checks": sum(1 for f in findings if str(f.finding_type) == "ANALYTICAL_CONSISTENCY"),
                    "material_signals": [
                        {"type": str(f.finding_type), "title": f.title, "materiality": f.materiality, "confidence": f.confidence}
                        for f in deep_material_findings
                    ],
                    "source_of_truth": "CIL interpretation over already-materialized TPS/DAS/Evidence Reasoning/TVS/Temporal state; no source metric is recalculated.",
                },
                "population_context": {
                    "TPS_trade_count": getattr(performance, "trade_count", None),
                    "Registry_trade_count": evidence_posture["evidence_type_counts"].get("TRADE", 0),
                },
            },
            reasoning_posture=reasoning_posture,
            verification_posture=verification_posture,
            temporal_posture=temporal_posture,
            materiality_posture=materiality_posture,
            reliance_posture=reliance_posture,
            findings=tuple(findings),
            analytical_interpretations=tuple(analytical_interpretations),
            relationships=relationships,
            strengths=tuple(strengths),
            limitations=tuple(dict.fromkeys(limitations)),
            observed_risks=tuple(dict.fromkeys(risks)),
            observed_controls=tuple(dict.fromkeys(controls)),
            recommendations=tuple(dict.fromkeys(recommendations)),
            revalidation_implications=tuple(dict.fromkeys(revalidation)),
            trust_contribution=trust_contribution,
            public_trust_posture=public_trust,
            iis_handoff_signals=tuple(iis_signals),
            confidence=confidence,
            institutional_verdict=institutional_verdict,
            intelligence_summary=summary,
            rule_ids=rule_ids,
            lineage=lineage,
            status="MATERIALIZED_BUT_LIMITED" if limited or high_limits else "MATERIALIZED",
        )
        # Backward-compatible normalized mapping. The frontend and older
        # snapshot readers historically used a mixture of ``dimensions`` and
        # ``decision_dimensions`` plus several intent/status aliases. Keep one
        # canonical state while exposing those aliases as projections; no new
        # truth is inferred here.
        mapping = dict(state.to_mapping())
        dimensions = mapping.get("decision_dimensions") or mapping.get("dimensions") or []
        mapping["decision_dimensions"] = dimensions
        mapping["dimensions"] = dimensions
        mapping["decision_model"] = {
            "dimensions": dimensions,
            "dimension_count": len(dimensions),
            "supported_count": sum(1 for item in dimensions if str(cls._read(item, "state", default="")).upper() == "SUPPORTED"),
            "limited_count": sum(
                1 for item in dimensions
                if str(cls._read(item, "state", default="")).upper()
                in {"SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED", "CONFLICTED"}
            ),
            "unsupported_count": sum(1 for item in dimensions if str(cls._read(item, "state", default="")).upper() == "NOT_SUPPORTED"),
        }
        intent_mapping = mapping.get("intent")
        if isinstance(intent_mapping, Mapping):
            mapping["institutional_intent"] = dict(intent_mapping)
        elif not isinstance(mapping.get("institutional_intent"), Mapping):
            mapping["institutional_intent"] = {
                "institutional_question": claim_intent.institutional_question,
                "purpose": claim_intent.purpose,
                "decision_supported": claim_intent.decision_supported,
                "business_context": claim_intent.business_context,
                "scope_summary": claim_intent.scope_summary,
            }
        mapping["claim_intelligence_status"] = mapping.get(
            "claim_intelligence_status",
            mapping.get("status", "MATERIALIZED"),
        )
        mapping["status"] = mapping["claim_intelligence_status"]
        mapping["summary"] = mapping.get("intelligence_summary")

        # Canonical authored-intent aliases consumed by Findings, Trust Intelligence
        # and the Internal View. These are projections of Plane A, not inferred data.
        mapping["institutional_question"] = claim_intent.institutional_question
        mapping["purpose"] = claim_intent.purpose
        mapping["decision_supported"] = claim_intent.decision_supported
        mapping["decision_context"] = claim_intent.decision_supported
        mapping["business_context"] = claim_intent.business_context
        mapping["scope_summary"] = claim_intent.scope_summary
        mapping["claim_name"] = claim_intent.claim_name

        # The profiles already define separate emerging- and mature-institution
        # edges for all 12 claim types. Surface those declarations through CIL
        # as a bounded intelligence lens. They provide institutional relevance
        # context and are not scores, verdicts, or capital-allocation advice.
        mapping["institutional_maturity_lens"] = {
            "emerging_institution": str(
                getattr(profile, "emerging_edge", "") or ""
            ).strip(),
            "mature_institution": str(
                getattr(profile, "mature_edge", "") or ""
            ).strip(),
            "basis": "CLAIM_INTELLIGENCE_PROFILE",
        }
        mapping["reliance_class"] = claim_intent.reliance_class
        mapping["intended_consumers"] = list(claim_intent.intended_consumers)
        mapping["reliance_limitations"] = list(claim_intent.reliance_limitations)
        mapping["permitted_use"] = list(claim_intent.permitted_use)
        mapping["key_findings"] = [
            f"{finding.title}: {finding.observation}" if str(finding.observation or "").strip()
            else finding.title
            for finding in findings
            if str(finding.materiality or "").upper() in {"HIGH", "CRITICAL"}
        ][:8]
        mapping["finding_records"] = [finding.to_mapping() for finding in findings]
        mapping["verification_impact"] = list(verification_posture.get("limitations", ()))
        mapping["trust_impact"] = list(trust_contribution.get("limitations", ()))
        mapping["revalidation_impact"] = list(revalidation)
        mapping["intelligence_rule_ids"] = list(rule_ids)
        mapping["population_context"] = {
            "registered_objects": cls._read(evidence, "evidence_count", "registered_object_count", default=0),
            "mapped_objects": cls._read(evidence, "mapped_count"),
            "eligible_objects": cls._read(evidence, "eligible_count"),
            "mapped_excluded_objects": cls._read(evidence, "mapped_excluded_count"),
            "unmapped_objects": cls._read(evidence, "unmapped_count"),
            "tps_trade_count": cls._read(performance, "trade_count"),
            "tps_available": bool(cls._read(performance, "available", default=False)),
        }
        return mapping


__all__ = ["ClaimIntelligenceEngine"]
