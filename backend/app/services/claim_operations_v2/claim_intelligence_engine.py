from __future__ import annotations

"""Claim-level institutional intelligence engine for Claim Operations V2.

CIL is the deterministic interpretation bridge between the authored claim and
already-materialized evidence/analytics/verification state. It does not acquire
data, calculate TPS/DAS metrics, issue TVS verdicts, monitor temporal state,
perform cross-claim Trust Intelligence, or investigate/adjudicate anomalies.
"""

from dataclasses import replace
import re
from typing import Any, Mapping

from .claim_intelligence_context import ClaimIntelligenceContextBuilder
from .claim_evidence_intelligence import build_claim_evidence_intelligence
from .claim_intelligence_contract import ClaimIntelligenceState
from .claim_intelligence_profiles import get_claim_intelligence_profile
from .claim_intelligence_rules import ClaimIntelligenceRules


class ClaimIntelligenceEngine:
    VERSION = "4.5"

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
        registered_raw = cls._read(evidence, "registered_object_count", "registered_count", "evidence_count", default=None)
        registered_supplied = registered_raw is not None
        registered = int(registered_raw or 0) if registered_supplied else 0
        mapped = cls._read(evidence, "mapped_count")
        eligible = cls._read(evidence, "eligible_count")
        mapped_excluded = cls._read(evidence, "mapped_excluded_count")
        evidence_quality_raw = cls._read(evidence, "evidence_quality", "quality", default=None)
        required_coverage_raw = cls._read(evidence, "required_evidence_coverage_ratio", "coverage_ratio", default=None)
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
            "registered_objects_supplied": registered_supplied,
            "mapped_objects": mapped,
            "mapped_objects_supplied": mapped is not None,
            "eligible_objects": eligible,
            "eligible_objects_supplied": eligible is not None,
            "mapped_excluded_objects": mapped_excluded,
            "mapped_excluded_objects_supplied": mapped_excluded is not None,
            "unmapped_objects": unmapped,
            "evidence_type_counts": counts,
            "evidence_type_counts_supplied": cls._read(evidence, "evidence_type_counts", default=None) is not None,
            "observed_classes": max(
                int(cls._read(evidence, "evidence_type_count", default=0) or 0),
                len(counts),
            ),
            "required_coverage": required_coverage_raw,
            "required_coverage_supplied": required_coverage_raw is not None,
            "evidence_class_coverage": cls._read(evidence, "evidence_class_coverage_ratio"),
            "eligible_object_ratio": cls._read(evidence, "eligible_object_coverage_ratio", "object_coverage_ratio"),
            "evidence_quality": cls._string(evidence_quality_raw, "NOT_ESTABLISHED"),
            "evidence_quality_supplied": evidence_quality_raw is not None,
            "evidence_population_supplied": any((registered_supplied, mapped is not None, eligible is not None, required_coverage_raw is not None, evidence_quality_raw is not None, cls._read(evidence, "evidence_type_counts", default=None) is not None)),
            "required_requirement_count": int(cls._read(evidence, "required_requirement_count", default=0) or 0),
            "required_requirement_count_supplied": cls._read(evidence, "required_requirement_count", default=None) is not None,
            "matched_required_requirement_count": int(cls._read(evidence, "matched_required_requirement_count", default=0) or 0),
            "matched_required_requirement_count_supplied": cls._read(evidence, "matched_required_requirement_count", default=None) is not None,
            "missing_required_requirement_count": int(cls._read(evidence, "missing_required_requirement_count", default=0) or 0),
            "missing_required_requirement_count_supplied": cls._read(evidence, "missing_required_requirement_count", default=None) is not None,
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
    def _status_labeled_trust_drivers(
        cls,
        configured_drivers: Any,
        dimensions: Any,
        reasoning_posture: Mapping[str, Any],
    ) -> list[str]:
        """Render driver taxonomy as current, evidence-bounded state, not as facts."""
        aliases = {
            "IDENTITY_CONTINUITY": ("identity", "continuity", "account", "entity"),
            "REPRESENTATION_INTEGRITY": ("representation", "authority", "ownership", "identity"),
            "AUTHORITY_QUALITY": ("authority", "ownership", "representative"),
            "SOURCE_AGREEMENT": ("source", "agreement", "reconciliation", "consistency", "conflict"),
        }
        output: list[str] = []
        open_conflicts = int(reasoning_posture.get("open_conflicts", 0) or 0)
        for raw in configured_drivers or ():
            key = str(getattr(raw, "value", raw) or "").strip()
            if not key:
                continue
            normalized = key.replace("-", "_").replace(" ", "_").upper()
            label = " ".join(part.capitalize() for part in re.split(r"[_\s]+", key) if part)
            terms = aliases.get(normalized, tuple(part.lower() for part in re.split(r"[_\s]+", key) if len(part) > 3))
            matched = []
            for dimension in dimensions or ():
                searchable = " ".join(str(getattr(dimension, field, "") or "") for field in ("dimension", "title", "description")).lower()
                if terms and any(term in searchable for term in terms):
                    matched.append(dimension)
            matching_states = {str(getattr(item, "state", "") or "").upper() for item in matched}
            has_basis = any(
                tuple(getattr(item, "evidence_refs", ()) or ())
                or tuple(getattr(item, "analytic_refs", ()) or ())
                for item in matched
            )
            if "CONFLICTED" in matching_states or (normalized == "SOURCE_AGREEMENT" and open_conflicts > 0):
                state = "CONFLICTED"
            elif matched and has_basis and matching_states and matching_states.issubset({"SUPPORTED"}):
                state = "SUPPORTED"
            elif matched and (has_basis or matching_states.intersection({"SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED", "CONFLICTED"})):
                state = "LIMITED"
            else:
                state = "NOT OBSERVED"
            if state == "NOT OBSERVED":
                detail = "no matching claim-scoped evidence or analytical basis is established in this materialization"
            elif state == "CONFLICTED":
                detail = "a matching conflict or unresolved reconciliation state is present"
            elif state == "SUPPORTED":
                refs = sorted({str(ref) for item in matched for ref in (tuple(getattr(item, "evidence_refs", ()) or ()) + tuple(getattr(item, "analytic_refs", ()) or ()))})
                detail = "materialized basis: " + ", ".join(refs[:6])
            else:
                refs = sorted({str(ref) for item in matched for ref in (tuple(getattr(item, "evidence_refs", ()) or ()) + tuple(getattr(item, "analytic_refs", ()) or ()))})
                detail = "partial basis: " + (", ".join(refs[:6]) if refs else "claim-scoped support is incomplete")
            output.append(f"{label} — {state}: {detail}.")
        return output

    @classmethod
    def _status_labeled_revalidation_triggers(
        cls,
        configured_triggers: Any,
        temporal_posture: Mapping[str, Any],
    ) -> list[str]:
        """Keep configured trigger conditions distinct from observed change events."""
        required = bool(temporal_posture.get("revalidation_required"))
        temporal_state = str(temporal_posture.get("current_state") or "NOT_MATERIALIZED").replace("_", " ")
        reasons = [str(item).strip() for item in (temporal_posture.get("reasons") or ()) if str(item).strip()]
        basis = "; ".join(reasons[:3]) or f"temporal state: {temporal_state}"
        output: list[str] = []
        for raw in configured_triggers or ():
            key = str(getattr(raw, "value", raw) or "").strip()
            if not key:
                continue
            label = " ".join(part.capitalize() for part in re.split(r"[_\s-]+", key) if part)
            if required:
                output.append(f"{label} — REVALIDATION REQUIRED: {basis}. The trigger event itself is not inferred.")
            else:
                output.append(f"{label} — CONFIGURED CONDITION; occurrence is not established in this snapshot.")
        if required and not output:
            output.append(f"Claim-scoped revalidation is REQUIRED: {basis}.")
        return output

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
        analytical_interpretations: Any,
        claim_id: int | None,
        version_number: int | None,
        generated_at: str | None,
        observed_scope: Any = None,
    ) -> tuple[Mapping[str, Any], ...]:
        edges: list[Mapping[str, Any]] = []
        # This scope exposes canonical Registry objects that are eligible in the
        # current materialization. Exact membership is enough to resolve a
        # declared reference within this snapshot; absence is not proof that a
        # record does not exist elsewhere or that acquisition failed.
        eligible_registry_ids = set(
            cls._tuple_strings(cls._read(observed_scope, "registry_evidence_ids", default=()))
        )

        for dimension in dimensions:
            if getattr(dimension, "state", "") == "NOT_APPLICABLE":
                continue
            source = f"CLAIM:{claim_id or 'UNIDENTIFIED'}"
            target = f"DECISION:{getattr(dimension, 'dimension', 'UNKNOWN')}"
            dimension_title = str(getattr(dimension, "title", None) or getattr(dimension, "dimension", "Decision dimension"))
            dimension_state = str(getattr(dimension, "state", "CONDITIONAL"))
            expected_classes = tuple(getattr(dimension, "expected_evidence_refs", ()) or ())
            observed_classes = tuple(getattr(dimension, "observed_evidence_refs", ()) or getattr(dimension, "evidence_refs", ()) or ())
            eligible_classes = tuple(getattr(dimension, "eligible_evidence_refs", ()) or ())
            excluded_classes = tuple(getattr(dimension, "excluded_evidence_refs", ()) or ())
            eligibility_state = str(getattr(dimension, "evidence_eligibility_state", "NOT_ESTABLISHED") or "NOT_ESTABLISHED")
            missing_classes = tuple(item for item in expected_classes if item not in set(eligible_classes)) if eligibility_state == "ESTABLISHED" else tuple(item for item in expected_classes if item not in set(observed_classes))
            edges.append({
                "source": source,
                "source_label": f"Claim {claim_id or 'unidentified'}",
                "relationship": "ASSESSES_DECISION_DIMENSION",
                "relationship_label": "Assesses decision dimension",
                "target": target,
                "target_label": dimension_title,
                "direction": "FORWARD",
                "state": dimension_state,
                "relationship_group": "DECISION_ASSESSMENT",
                "basis": "CIL_DECISION_DIMENSION_ASSESSMENT",
                "basis_kind": "DECISION_DIMENSION_ASSESSMENT",
                "what_it_establishes": str(getattr(dimension, "interpretation", "") or "The current materialized state assesses this decision dimension within the declared claim scope."),
                "what_it_does_not_establish": "The assessment is bounded by the represented evidence population, mapping, temporal coverage and verification state; it does not certify facts that are not directly established.",
                "decision_impact": str(getattr(dimension, "decision_impact", "CONTEXTUAL")),
                "reliance_impact": str(getattr(dimension, "reliance_impact", "CONSTRAINED")),
                "materiality": str(getattr(dimension, "materiality", "MODERATE")),
                "missing_evidence_classes": missing_classes,
                "observed_but_not_eligible_classes": excluded_classes,
                "evidence_eligibility_state": eligibility_state,
                "observed_evidence_class_counts": dict(getattr(dimension, "observed_evidence_class_counts", {}) or {}),
                "eligible_evidence_class_counts": dict(getattr(dimension, "eligible_evidence_class_counts", {}) or {}),
                "recommended_action": str(getattr(dimension, "recommendation", "Review the evidence and verification limitations for this dimension.")),
                "evidence_basis": eligible_classes if eligibility_state == "ESTABLISHED" else (),
                "observed_evidence_basis": observed_classes,
                "expected_evidence_basis": expected_classes,
                "analytics_basis": tuple(getattr(dimension, "analytic_refs", ()) or ()),
                "reasoning_basis": tuple(getattr(dimension, "reasoning_refs", ()) or ()),
                "verification_basis": tuple(getattr(dimension, "verification_refs", ()) or ()),
                "generated_at": generated_at,
                "claim_id": claim_id,
                "version_number": version_number,
            })

        # Class-level presence and eligibility are carried by the decision model's
        # evidence_coverage contract. They are intentionally not emitted as
        # object-relationship edges: semantic class names (USER, ACCOUNT, etc.)
        # are not Registry IDs and would otherwise inflate unresolved-link counts.

        calc = "MATERIALIZED" if performance is not None or analytics is not None else "NOT_MATERIALIZED"
        edges.append({
            "source": f"CLAIM:{claim_id or 'UNIDENTIFIED'}",
            "relationship": "NORMALIZED_BY",
            "relationship_label": "Normalized by calculation context",
            "target": "CNS",
            "target_label": "Canonical calculation context",
            "relationship_group": "PROCESSING_LINEAGE",
            "what_it_establishes": "The canonical calculation context organized the inputs used by downstream calculation owners.",
            "what_it_does_not_establish": "Normalization alone does not prove an input was eligible or a decision conclusion is supported.",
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
            "relationship_label": "Performance outputs owned by TPS",
            "target": "TPS",
            "target_label": "Trading Performance System",
            "relationship_group": "PROCESSING_LINEAGE",
            "what_it_establishes": "TPS is the calculation owner for the performance outputs represented in this materialized claim state.",
            "what_it_does_not_establish": "This ownership edge does not certify the source population or imply that every requested metric was computed.",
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
            "relationship_label": "Domain analytics owned by DAS",
            "target": "DAS",
            "target_label": "Domain Analytics System",
            "relationship_group": "PROCESSING_LINEAGE",
            "what_it_establishes": "DAS owns the domain analytics outputs and their reported computation states in this snapshot.",
            "what_it_does_not_establish": "The presence of an output or analytics module does not mean each output is computed or applicable.",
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
            "relationship_label": "Reconciled through evidence reasoning",
            "target": "Evidence Reasoning",
            "target_label": "Evidence Reasoning",
            "relationship_group": "PROCESSING_LINEAGE",
            "what_it_establishes": "The claim consumes the materialized reconciliation state exposed by Evidence Reasoning.",
            "what_it_does_not_establish": "A materialization link alone does not mean conflicts are absent or resolved.",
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
            "relationship_label": "Verification state owned by TVS",
            "target": "TVS",
            "target_label": "Trust Verification System",
            "relationship_group": "PROCESSING_LINEAGE",
            "what_it_establishes": "The claim references the TVS verification state shown in the current snapshot.",
            "what_it_does_not_establish": "The edge does not override the TVS state, band, or limitations.",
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
            "relationship_label": "Bounded contribution to Trust Intelligence",
            "target": "Trust Intelligence",
            "target_label": "Trust Intelligence",
            "relationship_group": "PROCESSING_LINEAGE",
            "what_it_establishes": "This claim may contribute bounded state to Trust Intelligence under its governed interface.",
            "what_it_does_not_establish": "This is not a cross-claim trust score or an investment recommendation.",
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
        # Add explicit analytical-input edges only where a materialized output
        # declares a link to a decision dimension. These edges carry provenance
        # and do not infer support solely from shared labels.
        dimensions_by_key = {
            str(getattr(dimension, "dimension", "")).strip().upper().replace("-", "_").replace(" ", "_"): dimension
            for dimension in dimensions
            if str(getattr(dimension, "dimension", "")).strip()
        }
        for candidate in analytical_interpretations or ():
            if hasattr(candidate, "to_mapping") and callable(candidate.to_mapping):
                row = candidate.to_mapping()
            elif isinstance(candidate, Mapping):
                row = dict(candidate)
            else:
                continue
            metric = str(row.get("metric") or "").strip()
            if not metric:
                continue
            provenance = str(row.get("provenance_type") or "UNCLASSIFIED").upper()
            owner = str(row.get("owner_system") or row.get("source") or "UNCLASSIFIED")
            state = str(row.get("state") or "UNKNOWN").upper()
            metric_node = f"ANALYTIC:{metric}"
            metric_title = str(row.get("title") or metric.replace("_", " ").title())
            source_evidence_refs = row.get("source_evidence_refs") or ()
            if isinstance(source_evidence_refs, str):
                source_evidence_refs = (source_evidence_refs,)
            source_evidence_refs = tuple(str(value).strip() for value in source_evidence_refs if str(value).strip()) if isinstance(source_evidence_refs, (tuple, list, set)) else ()
            # ``evidence_refs`` is a legacy semantic-class list. Never turn
            # those values (e.g. USER, ACCOUNT) into fabricated Registry IDs.
            evidence_class_refs = row.get("evidence_refs") or ()
            if isinstance(evidence_class_refs, str):
                evidence_class_refs = (evidence_class_refs,)
            evidence_class_refs = tuple(str(value).strip() for value in evidence_class_refs if str(value).strip()) if isinstance(evidence_class_refs, (tuple, list, set)) else ()
            registry_evidence_refs = row.get("registry_evidence_refs") or ()
            if isinstance(registry_evidence_refs, str):
                registry_evidence_refs = (registry_evidence_refs,)
            registry_evidence_refs = tuple(str(value).strip() for value in registry_evidence_refs if str(value).strip()) if isinstance(registry_evidence_refs, (tuple, list, set)) else ()
            dimensions_raw = row.get("decision_dimensions") or ()
            if isinstance(dimensions_raw, str):
                dimensions_raw = (dimensions_raw,)
            dimension_keys = tuple(dict.fromkeys(str(value).strip().upper().replace("-", "_").replace(" ", "_") for value in dimensions_raw if str(value).strip())) if isinstance(dimensions_raw, (tuple, list, set)) else ()
            linkage_raw = row.get("decision_dimension_linkage") or {}
            linkage = {str(key).strip().upper().replace("-", "_").replace(" ", "_"): str(value).strip().upper() for key, value in linkage_raw.items()} if isinstance(linkage_raw, Mapping) else {}
            if provenance == "SOURCE_SUBMITTED":
                for evidence_id in source_evidence_refs:
                    exact_match = evidence_id in eligible_registry_ids
                    edges.append({
                        "source": f"SOURCE_REFERENCE:{evidence_id}",
                        "source_label": f"Source-declared evidence reference {evidence_id}",
                        "relationship": "DECLARES_SOURCE_EVIDENCE_REFERENCE",
                        "relationship_label": "Declares source evidence reference",
                        "target": metric_node,
                        "target_label": metric_title,
                        "direction": "FORWARD",
                        # The reference declaration is observed in the source
                        # payload. Object-level resolution is recorded separately
                        # and never upgrades the source observation to independent
                        # verification or decision sufficiency.
                        "state": "OBSERVED" if exact_match else "CANDIDATE",
                        "observation_state": "SOURCE_REPORTED",
                        "relationship_group": "SOURCE_METRIC_LINEAGE",
                        "basis": "EXPLICIT_SOURCE_EVIDENCE_REFERENCE",
                        "basis_kind": "DECLARED_EVIDENCE_REFERENCE_REQUIRES_REGISTRY_RESOLUTION",
                        "reference_resolution_state": (
                            "EXACT_CANONICAL_REGISTRY_OBJECT_MATCHED_IN_ELIGIBLE_SCOPE"
                            if exact_match else "NO_EXACT_MATCH_IN_ELIGIBLE_SCOPE"
                        ),
                        "matched_registry_object_ids": (evidence_id,) if exact_match else (),
                        "object_level_lineage_established": exact_match,
                        "evidence_basis": (evidence_id,),
                        "analytics_basis": (metric,),
                        "provenance_type": provenance,
                        "owner_system": owner,
                        "measurement_period": row.get("measurement_period"),
                        "methodology": row.get("methodology"),
                        "methodology_version": row.get("methodology_version"),
                        "independently_verified": row.get("independently_verified"),
                        "verification_state": row.get("verification_state") or ("INDEPENDENTLY_VERIFIED" if row.get("independently_verified") is True else "NOT_INDEPENDENTLY_VERIFIED" if row.get("independently_verified") is False else "NOT_ESTABLISHED"),
                        "what_it_establishes": (
                            f"The source observation declares {evidence_id} as its evidence reference, and the identifier exactly matches a canonical Registry object listed as eligible in this materialized scope."
                            if exact_match else
                            f"The source observation declares {evidence_id} as its evidence reference, but no exact match was found in the canonical Registry object IDs eligible in this materialized scope."
                        ),
                        "what_it_does_not_establish": (
                            "Exact reference resolution establishes object-level lineage in this snapshot only. It does not independently establish source authority, independent verification, or whole-claim sufficiency."
                            if exact_match else
                            "No exact match in the eligible object set does not prove the record is absent or acquisition failed; the record may be outside this materialized scope or use a different identifier. Eligibility and sufficiency remain unestablished."
                        ),
                        "claim_id": claim_id,
                        "version_number": version_number,
                        "generated_at": generated_at,
                    })
            elif provenance == "ENGINE_OUTPUT":
                # Only the dedicated Registry-ID field can create a record-level
                # relationship. Semantic evidence class names are never IDs.
                for evidence_id in registry_evidence_refs:
                    exact_match = evidence_id in eligible_registry_ids
                    edges.append({
                        "source": metric_node,
                        "source_label": metric_title,
                        "relationship": "DECLARED_INPUT_REFERENCE",
                        "relationship_label": "Declares analytical input reference",
                        "target": f"REGISTRY:{evidence_id}" if exact_match else f"DECLARED_REGISTRY_REF:{evidence_id}",
                        "target_label": f"Registry evidence {evidence_id}" if exact_match else f"Declared Registry reference {evidence_id}",
                        "direction": "BACKWARD_TO_INPUT",
                        "state": "ESTABLISHED" if exact_match else "CANDIDATE",
                        "output_state": state,
                        "relationship_group": "ANALYTICAL_INPUT_LINEAGE",
                        "basis": str(row.get("calculation_basis") or row.get("methodology") or "EXPLICIT_ANALYTICAL_EVIDENCE_REFERENCE"),
                        "basis_kind": "DECLARED_INPUT_REFERENCE_REQUIRES_REGISTRY_RESOLUTION",
                        "reference_resolution_state": (
                            "EXACT_CANONICAL_REGISTRY_OBJECT_MATCHED_IN_ELIGIBLE_SCOPE"
                            if exact_match else "NO_EXACT_MATCH_IN_ELIGIBLE_SCOPE"
                        ),
                        "matched_registry_object_ids": (evidence_id,) if exact_match else (),
                        "object_level_lineage_established": exact_match,
                        "evidence_basis": (evidence_id,),
                        "analytics_basis": (metric,),
                        "provenance_type": provenance,
                        "owner_system": owner,
                        "measurement_period": row.get("measurement_period"),
                        "methodology": row.get("methodology") or row.get("calculation_basis"),
                        "methodology_version": row.get("methodology_version"),
                        "independently_verified": row.get("independently_verified"),
                        "what_it_establishes": (
                            f"The owning engine declares {evidence_id} as an input reference for {metric_title}; the identifier exactly matches a canonical Registry object listed as eligible in this materialized scope."
                            if exact_match else
                            f"The owning engine declares {evidence_id} as an input reference for {metric_title}, but no exact match was found in the canonical Registry object IDs eligible in this materialized scope."
                        ),
                        "what_it_does_not_establish": (
                            "The resolved input reference does not by itself establish that the method, input population, period, verification or decision sufficiency is adequate."
                            if exact_match else
                            "No exact match in the eligible object set does not prove the record is absent or acquisition failed. Do not infer eligibility, completeness or sufficiency from the declaration."
                        ),
                        "claim_id": claim_id,
                        "version_number": version_number,
                        "generated_at": generated_at,
                    })
            for dimension_key in dimension_keys:
                dimension = dimensions_by_key.get(dimension_key)
                if dimension is None:
                    continue
                dimension_title = str(getattr(dimension, "title", None) or dimension_key)
                association_basis = linkage.get(dimension_key, "LEGACY_ASSOCIATION_NOT_VERIFIED")
                if provenance == "SOURCE_SUBMITTED":
                    # Only the explicit mapping branch above is permitted for
                    # source observations. A metric name/term match is not a
                    # valid substitute for an approved source-to-decision link.
                    if association_basis != "EXPLICIT_SOURCE_MAPPING":
                        continue
                    relationship = "CONTEXT_FOR_DECISION_DIMENSION"
                    relationship_label = "Source observation mapped to decision context"
                    relationship_group = "SOURCE_METRIC_CONTEXT"
                    relationship_state = "SOURCE_REPORTED"
                    establishes = f"The source observation is explicitly mapped as context for {dimension_title}; it is not a TTL-computed result."
                    boundary = "A source-to-decision mapping does not establish independent verification, eligibility or decision sufficiency."
                elif association_basis in {"EXPLICIT_PROFILE_METRIC_KEY", "EXPLICIT_OUTPUT_DIMENSION_MAPPING"} and state == "COMPUTED":
                    relationship = "INFORMS_DECISION_DIMENSION"
                    relationship_label = "Computed output linked by explicit binding"
                    relationship_group = "ANALYTICAL_INPUT"
                    relationship_state = "ESTABLISHED"
                    establishes = f"The computed {owner} output {metric_title} is explicitly bound to {dimension_title} by {association_basis.lower().replace('_', ' ')}."
                    boundary = "The explicit metric link does not by itself establish that the evidence population, method, period, verification or other required decision inputs are sufficient."
                elif association_basis == "LEGACY_SEMANTIC_TERM_MATCH":
                    relationship = "CANDIDATE_ANALYTIC_ASSOCIATION"
                    relationship_label = "Candidate analytical association — semantic term match"
                    relationship_group = "ANALYTICAL_CANDIDATE"
                    relationship_state = "CANDIDATE"
                    establishes = f"The metric name matches a legacy profile term associated with {dimension_title}; the association has not been promoted to an explicit metric-key binding."
                    boundary = "This is a candidate association, not an established dependency, and must not be presented as decision support until the profile binds an exact output key."
                else:
                    relationship = "CONFIGURED_FOR_DECISION_DIMENSION"
                    relationship_label = "Configured output association; result not computed"
                    relationship_group = "ANALYTICAL_INPUT_GAP"
                    relationship_state = state if state not in {"COMPUTED", "SOURCE_REPORTED"} else "CANDIDATE"
                    establishes = f"The owning system declares a connection between {metric_title} and {dimension_title}, but the output state is {state}."
                    boundary = "The declared association does not establish a computed result or support the decision until the output reaches an admissible state."
                edges.append({
                    "source": metric_node,
                    "source_label": metric_title,
                    "relationship": relationship,
                    "relationship_label": relationship_label,
                    "target": f"DECISION:{dimension_key}",
                    "target_label": dimension_title,
                    "direction": "FORWARD",
                    "state": relationship_state,
                    "output_state": state,
                    "relationship_group": relationship_group,
                    "basis": association_basis,
                    "basis_kind": "DIMENSION_LINKAGE_BASIS",
                    "association_basis": association_basis,
                    "evidence_basis": registry_evidence_refs if provenance == "ENGINE_OUTPUT" else source_evidence_refs,
                    "evidence_class_basis": evidence_class_refs,
                    "analytics_basis": (metric,),
                    "provenance_type": provenance,
                    "owner_system": owner,
                    "value": row.get("value"),
                    "unit": row.get("unit"),
                    "measurement_period": row.get("measurement_period"),
                    "methodology": row.get("methodology") or row.get("calculation_basis"),
                    "methodology_version": row.get("methodology_version"),
                    "independently_verified": row.get("independently_verified"),
                    "verification_state": row.get("verification_state") or ("INDEPENDENTLY_VERIFIED" if row.get("independently_verified") is True else "NOT_INDEPENDENTLY_VERIFIED" if row.get("independently_verified") is False else "NOT_ESTABLISHED"),
                    "limitations": row.get("limitations") or (),
                    "what_it_establishes": establishes,
                    "what_it_does_not_establish": boundary,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "generated_at": generated_at,
                })


        return tuple(edges)

    @classmethod
    def _analytics_intelligence_projection(
        cls,
        *,
        analytics: Any,
        analytical_interpretations: Any,
        claim_id: Any,
        version_number: Any,
        claim_type: str,
        snapshot_id: str | None,
    ) -> dict[str, Any]:
        """Project analytics with explicit calculation ownership and provenance.

        This is a descriptive projection of materialized outputs. It never
        recalculates metrics, promotes source-reported values to engine outputs,
        or treats mapping approval as independent verification.
        """
        rows: list[dict[str, Any]] = []
        for item in analytical_interpretations or ():
            if hasattr(item, "to_mapping") and callable(item.to_mapping):
                row = item.to_mapping()
            elif isinstance(item, Mapping):
                row = dict(item)
            else:
                continue
            source = str(row.get("source") or "").upper()
            provenance = str(row.get("provenance_type") or "").upper()
            if provenance not in {"ENGINE_OUTPUT", "SOURCE_SUBMITTED"}:
                if source in {"TPS", "DAS", "TRUST_INTELLIGENCE_CLAIM_ENGINE"}:
                    provenance = "ENGINE_OUTPUT"
                elif source in {"IEC_SOURCE_REPORTED", "SOURCE_REPORTED", "IEC"} or str(row.get("state") or "").upper() == "SOURCE_REPORTED":
                    provenance = "SOURCE_SUBMITTED"
                else:
                    provenance = "UNCLASSIFIED"
            row["provenance_type"] = provenance
            row["owner_system"] = row.get("owner_system") or ("IEC" if provenance == "SOURCE_SUBMITTED" else source or "UNCLASSIFIED")
            rows.append(row)

        engine_rows = [row for row in rows if row.get("provenance_type") == "ENGINE_OUTPUT"]
        submitted_rows = [row for row in rows if row.get("provenance_type") == "SOURCE_SUBMITTED"]
        unclassified_rows = [row for row in rows if row.get("provenance_type") == "UNCLASSIFIED"]
        domain_states = cls._read(analytics, "domain_output_states", default={}) or {}
        source_inventory = cls._read(analytics, "source_metric_inventory", default={}) or {}
        inventory_summary = source_inventory.get("summary", {}) if isinstance(source_inventory, Mapping) else {}
        inventory_summary = dict(inventory_summary) if isinstance(inventory_summary, Mapping) else {}
        source_items = source_inventory.get("items", ()) if isinstance(source_inventory, Mapping) else ()
        source_items = [item for item in source_items if isinstance(item, Mapping)] if isinstance(source_items, (list, tuple)) else []
        state_counts: dict[str, int] = {}
        for row in engine_rows:
            state = str(row.get("state") or "UNKNOWN").upper()
            state_counts[state] = state_counts.get(state, 0) + 1

        declared_outputs = cls._read(analytics, "domain_output_count", default=None)
        if declared_outputs is None:
            declared_outputs = len(domain_states) if isinstance(domain_states, Mapping) else 0
        computed_outputs = cls._read(analytics, "domain_computed_count", default=None)
        if computed_outputs is None:
            computed_outputs = sum(1 for state in domain_states.values() if str(state).upper() == "COMPUTED") if isinstance(domain_states, Mapping) else 0

        # Only show submitted source values already disclosed and eligible in
        # this claim inventory. Excluded/unmapped values remain represented by
        # counts and the dedicated source inventory view, not promoted here.
        source_cards: list[dict[str, Any]] = []
        for item in source_items:
            if item.get("claim_disposition") != "ELIGIBLE_SUPPORTING" or not item.get("value_disclosed"):
                continue
            evidence_id = str(item.get("evidence_id") or "").strip()
            source_cards.append({
                "metric": str(item.get("native_key") or item.get("label") or "Source metric"),
                "title": str(item.get("label") or item.get("native_key") or "Source metric"),
                "state": "SOURCE_REPORTED",
                "value": item.get("source_reported_value"),
                "unit": item.get("source_reported_unit"),
                "owner_system": "IEC",
                "provenance_type": "SOURCE_SUBMITTED",
                "source": str(item.get("source_system") or item.get("source_system_id") or "Source system"),
                "source_evidence_refs": [evidence_id] if evidence_id else [],
                "measurement_period": {
                    "start": item.get("period_start"),
                    "end": item.get("period_end"),
                    "semantics": item.get("period_semantics"),
                },
                "methodology": item.get("methodology_name"),
                "methodology_version": item.get("methodology_version"),
                "independently_verified": item.get("independently_verified") if isinstance(item.get("independently_verified"), bool) else None,
                "verification_state": item.get("verification_state") or ("INDEPENDENTLY_VERIFIED" if item.get("independently_verified") is True else "NOT_INDEPENDENTLY_VERIFIED" if item.get("independently_verified") is False else "NOT_ESTABLISHED"),
                "limitations": list(item.get("limitations") or ()) if isinstance(item.get("limitations"), (list, tuple)) else [],
                "claim_disposition": item.get("claim_disposition"),
                "mapping_status": item.get("mapping_status"),
                "source_system_id": item.get("source_system_id") or item.get("source_system"),
                "source_adapter_family": item.get("source_adapter_family"),
                "source_schema_version": item.get("source_schema_version"),
                "metric_definition_id": item.get("metric_definition_id"),
                "quantity_dimension": item.get("quantity_dimension"),
                "period_semantics": item.get("period_semantics"),
                "source_environment": item.get("source_environment") or item.get("environment"),
                "scope": dict(item.get("scope")) if isinstance(item.get("scope"), Mapping) else None,
                "scope_status": item.get("scope_status"),
                "scope_eligible": item.get("scope_eligible"),
                "mapping_reason": item.get("mapping_reason"),
                "claim_applicability_basis": item.get("claim_applicability_basis"),
                "source_reported_not_independently_verified": item.get("source_reported_not_independently_verified"),
            })

        return {
            "schema_version": "CIL_ANALYTICS_INTELLIGENCE_V1",
            "claim_context": {
                "claim_id": claim_id,
                "version_number": version_number,
                "claim_type": claim_type,
                "snapshot_id": snapshot_id,
                "scope": cls._read(analytics, "population_context", default={}) or {},
            },
            "ownership_contract": {
                "TPS": "Owns trading-performance calculations and their stated population.",
                "DAS": "Owns deterministic domain analytics and the state of each declared output.",
                "IEC_SOURCE_REPORTED": "Carries source-submitted observations; values remain source-reported unless independently verified through an authorized process.",
                "CIL": "Interprets the already-materialized outputs for the claim decision context and does not recalculate them.",
            },
            "counts": {
                "engine_interpretations": len(engine_rows),
                "engine_computed_interpretations": sum(1 for row in engine_rows if str(row.get("state") or "").upper() == "COMPUTED"),
                "engine_unavailable_interpretations": sum(1 for row in engine_rows if str(row.get("state") or "").upper() == "UNAVAILABLE"),
                "engine_insufficient_interpretations": sum(1 for row in engine_rows if str(row.get("state") or "").upper() == "INSUFFICIENT"),
                "engine_state_counts": state_counts,
                "declared_domain_outputs": int(declared_outputs or 0),
                "computed_domain_outputs": int(computed_outputs or 0),
                "source_metric_records": int(inventory_summary.get("source_metric_records", len(source_items)) or 0),
                "source_metric_eligible_supporting": int(inventory_summary.get("eligible_supporting", 0) or 0),
                "source_metric_unmapped_candidates": int(inventory_summary.get("unmapped_candidates", 0) or 0),
                "source_metric_mapped_but_excluded": int(inventory_summary.get("mapped_but_excluded", 0) or 0),
                "source_metric_mapping_incomplete": int(inventory_summary.get("mapping_metadata_incomplete", 0) or 0),
                "source_metric_not_applicable": int(inventory_summary.get("not_applicable_to_claim", 0) or 0),
                "source_metric_disclosed_eligible_values": len(source_cards),
                "unclassified_interpretations": len(unclassified_rows),
            },
            "engine_outputs": engine_rows,
            "source_submitted_observations": source_cards,
            "unclassified_interpretations": unclassified_rows,
            "limits": [
                "Source-submitted values are not TTL-computed analytics.",
                "A source metric's approval or scope eligibility does not by itself establish correctness, sufficiency, independence or verification.",
                "Missing analytics are reported as unavailable or unclassified; no replacement value is synthesized.",
            ],
        }

    @classmethod
    def _decision_model_projection(
        cls,
        *,
        dimensions: Any,
        analytical_interpretations: Any,
    ) -> dict[str, Any]:
        """Project decision dimensions with separate observed/eligible classes.

        Values named ``evidence_refs`` in historical states are semantic class
        keys, not canonical Registry IDs. The projection makes that explicit and
        never treats raw class presence as eligible support.
        """
        def token(value: Any) -> str:
            return str(value or "").strip().upper().replace("-", "_").replace(" ", "_")

        rows: list[dict[str, Any]] = []
        for item in dimensions or ():
            if hasattr(item, "to_mapping") and callable(item.to_mapping):
                row = item.to_mapping()
            elif isinstance(item, Mapping):
                row = dict(item)
            else:
                continue

            expected = list(cls._tuple_strings(row.get("expected_evidence_refs")))
            observed = list(cls._tuple_strings(row.get("observed_evidence_refs") or row.get("evidence_refs")))
            eligible_value = row.get("eligible_evidence_refs")
            # An empty list can mean either “known zero” or “not supplied”.
            # Eligibility is established only by the explicit state flag.
            eligibility_state = str(row.get("evidence_eligibility_state") or "NOT_ESTABLISHED").upper()
            eligible = list(cls._tuple_strings(eligible_value)) if isinstance(eligible_value, (str, tuple, list, set)) else []
            excluded = list(cls._tuple_strings(row.get("excluded_evidence_refs")))
            if not excluded and eligibility_state == "ESTABLISHED":
                excluded = [value for value in observed if token(value) not in {token(v) for v in eligible}]

            observed_counts_raw = row.get("observed_evidence_class_counts")
            eligible_counts_raw = row.get("eligible_evidence_class_counts")
            observed_counts = {token(key): value for key, value in observed_counts_raw.items()} if isinstance(observed_counts_raw, Mapping) else {}
            eligible_counts = {token(key): value for key, value in eligible_counts_raw.items()} if isinstance(eligible_counts_raw, Mapping) else {}
            observed_set = {token(value) for value in observed}
            eligible_set = {token(value) for value in eligible}
            expected_set = {token(value) for value in expected}

            def class_count_positive(counts: Mapping[str, Any], class_name: Any) -> bool:
                raw_count = counts.get(token(class_name))
                try:
                    return raw_count is not None and float(raw_count) > 0
                except (TypeError, ValueError):
                    return False

            observed_class_set = {token(value) for value in expected if token(value) in observed_set or class_count_positive(observed_counts, value)}
            eligible_class_set = {token(value) for value in expected if token(value) in eligible_set or class_count_positive(eligible_counts, value)} if eligibility_state == "ESTABLISHED" else set()
            missing_observed = [value for value in expected if token(value) not in observed_class_set]
            missing_eligible = [value for value in expected if token(value) not in eligible_class_set] if eligibility_state == "ESTABLISHED" else []
            missing_for_revalidation = missing_eligible if eligibility_state == "ESTABLISHED" else missing_observed

            dimension_key = token(row.get("dimension") or row.get("id"))
            declared_analytic_refs = {token(value) for value in cls._tuple_strings(row.get("analytic_refs"))}
            input_rows: list[dict[str, Any]] = []
            for candidate in analytical_interpretations or ():
                source_row = candidate.to_mapping() if hasattr(candidate, "to_mapping") and callable(candidate.to_mapping) else dict(candidate) if isinstance(candidate, Mapping) else None
                if not source_row:
                    continue
                candidate_dimensions = source_row.get("decision_dimensions") or ()
                if isinstance(candidate_dimensions, str):
                    candidate_dimensions = (candidate_dimensions,)
                candidate_dimension_keys = {token(value) for value in candidate_dimensions if str(value or "").strip()} if isinstance(candidate_dimensions, (tuple, list, set)) else set()
                metric_key = token(source_row.get("metric"))
                matches_dimension = bool(dimension_key and dimension_key in candidate_dimension_keys)
                matches_declared_metric = bool(metric_key and metric_key in declared_analytic_refs)
                if not (matches_dimension or matches_declared_metric):
                    continue
                linkage_raw = source_row.get("decision_dimension_linkage") or {}
                linkage = {token(key): str(value).strip().upper() for key, value in linkage_raw.items()} if isinstance(linkage_raw, Mapping) else {}
                association_basis = linkage.get(dimension_key)
                if not association_basis and matches_declared_metric:
                    association_basis = str(row.get("analytic_link_basis") or "LEGACY_ASSOCIATION_NOT_VERIFIED").upper()
                if not association_basis:
                    association_basis = "LEGACY_ASSOCIATION_NOT_VERIFIED"
                source_provenance = str(source_row.get("provenance_type") or "UNCLASSIFIED").upper()
                if source_provenance == "SOURCE_SUBMITTED" and association_basis != "EXPLICIT_SOURCE_MAPPING":
                    # Do not create a decision input merely because a source
                    # metric name shares a word with the decision dimension.
                    continue
                input_rows.append({
                    "metric": source_row.get("metric"),
                    "title": source_row.get("title"),
                    "state": source_row.get("state"),
                    "value": source_row.get("value"),
                    "unit": source_row.get("unit"),
                    "source": source_row.get("source"),
                    "owner_system": source_row.get("owner_system"),
                    "provenance_type": source_row.get("provenance_type") or "UNCLASSIFIED",
                    "source_evidence_refs": source_row.get("source_evidence_refs") or [] if source_provenance == "SOURCE_SUBMITTED" else [],
                    "registry_evidence_refs": source_row.get("registry_evidence_refs") or [] if source_provenance == "ENGINE_OUTPUT" else [],
                    "evidence_class_refs": source_row.get("evidence_refs") or [],
                    "measurement_period": source_row.get("measurement_period"),
                    "methodology": source_row.get("methodology") or source_row.get("calculation_basis"),
                    "methodology_version": source_row.get("methodology_version"),
                    "independently_verified": source_row.get("independently_verified"),
                    "interpretation": source_row.get("interpretation"),
                    "limitations": source_row.get("limitations") or [],
                    "association_basis": association_basis,
                    "association_state": (
                        "ESTABLISHED" if association_basis in {"EXPLICIT_PROFILE_METRIC_KEY", "EXPLICIT_OUTPUT_DIMENSION_MAPPING"} and str(source_row.get("state") or "").upper() == "COMPUTED"
                        else "CANDIDATE" if association_basis == "LEGACY_SEMANTIC_TERM_MATCH"
                        else "CONTEXT_ONLY" if source_provenance == "SOURCE_SUBMITTED"
                        else "NOT_ESTABLISHED"
                    ),
                })

            expected_class_rows = []
            for class_name in expected:
                observed_count = observed_counts.get(token(class_name))
                eligible_count = eligible_counts.get(token(class_name))
                class_is_observed = token(class_name) in observed_class_set
                class_is_eligible = eligibility_state == "ESTABLISHED" and token(class_name) in eligible_class_set
                class_is_excluded = eligibility_state == "ESTABLISHED" and class_is_observed and not class_is_eligible
                class_state = (
                    "NOT_REPRESENTED" if not class_is_observed
                    else "ELIGIBLE" if class_is_eligible
                    else "OBSERVED_NOT_ELIGIBLE" if class_is_excluded
                    else "ELIGIBILITY_UNKNOWN"
                )
                expected_class_rows.append({
                    # `class_name`/booleans are the stable presentation contract;
                    # `evidence_class` and counts are retained for existing consumers.
                    "class_name": class_name,
                    "evidence_class": class_name,
                    "observed": class_is_observed,
                    "eligible": class_is_eligible if eligibility_state == "ESTABLISHED" else None,
                    "excluded": class_is_excluded if eligibility_state == "ESTABLISHED" else None,
                    "observed_count": observed_count,
                    "eligible_count": eligible_count if eligibility_state == "ESTABLISHED" else None,
                    "state": class_state,
                })

            observed_expected_count = len(observed_class_set)
            eligible_expected_count = len(eligible_class_set) if eligibility_state == "ESTABLISHED" else None
            excluded_class_count = sum(1 for value in expected if token(value) in observed_class_set and token(value) not in eligible_class_set) if eligibility_state == "ESTABLISHED" else None
            observed_ratio = observed_expected_count / len(expected) if expected else None
            eligible_ratio = eligible_expected_count / len(expected) if expected and eligible_expected_count is not None else None

            row["observed_evidence_refs"] = observed
            row["eligible_evidence_refs"] = eligible
            row["excluded_evidence_refs"] = excluded
            row["missing_evidence_refs"] = missing_for_revalidation
            row["missing_observed_evidence_classes"] = missing_observed
            row["observed_but_not_eligible_classes"] = excluded
            row["expected_evidence_class_details"] = expected_class_rows
            missing_eligible_classes = [value for value in expected if token(value) not in eligible_set] if eligibility_state == "ESTABLISHED" else None
            eligible_class_names = [value for value in expected if token(value) in eligible_set] if eligibility_state == "ESTABLISHED" else None
            row["evidence_coverage"] = {
                "expected_class_count": len(expected),
                "observed_expected_class_count": observed_expected_count,
                "eligible_expected_class_count": eligible_expected_count,
                "represented_class_count": observed_expected_count,
                "eligible_class_count": eligible_expected_count,
                "excluded_class_count": excluded_class_count,
                "missing_class_count": len(missing_for_revalidation),
                "missing_observed_classes": missing_observed,
                "missing_eligible_classes": missing_eligible_classes,
                "expected_classes": expected,
                "observed_classes": [value for value in expected if token(value) in observed_class_set],
                "eligible_classes": eligible_class_names,
                "class_details": expected_class_rows,
                "observed_ratio": observed_ratio,
                "observed_coverage_ratio": observed_ratio,
                "ratio": eligible_ratio,
                "eligible_coverage_ratio": eligible_ratio,
                "coverage_ratio": observed_ratio,
                "eligibility_state": eligibility_state,
                "basis": "Observed class representation and class-level eligibility are separate. Counts and associations do not prove object-level sufficiency.",
            }
            row["analytical_inputs"] = input_rows
            row["decision_logic"] = {
                "dimension_state": row.get("state"),
                "decision_impact": row.get("decision_impact"),
                "materiality": row.get("materiality"),
                "interpretation": row.get("interpretation") or row.get("observation"),
                "observed_classes": observed,
                "eligible_classes": eligible,
                "observed_but_not_eligible_classes": excluded,
                "missing_observed_classes": missing_observed,
                "evidence_eligibility_state": eligibility_state,
                "analytical_input_count": len(input_rows),
                "analytical_input_keys": [str(value.get("metric")) for value in input_rows if value.get("metric")],
                "established_analytical_input_count": sum(1 for value in input_rows if value.get("association_state") == "ESTABLISHED"),
                "candidate_analytical_input_count": sum(1 for value in input_rows if value.get("association_state") == "CANDIDATE"),
                "analytic_link_basis": row.get("analytic_link_basis") or "NOT_ESTABLISHED",
                "limitations": row.get("limitations") or [],
                "recommended_next_step": row.get("recommendation"),
                "support_boundary": "Class presence and analytical association are not proof of object-level eligibility, temporal fit, independence or sufficiency.",
            }
            rows.append(row)

        supported = sum(1 for row in rows if str(row.get("state") or "").upper() == "SUPPORTED")
        limited = sum(1 for row in rows if str(row.get("state") or "").upper() in {"SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED", "CONFLICTED"})
        unsupported = sum(1 for row in rows if str(row.get("state") or "").upper() == "NOT_SUPPORTED")
        unresolved = sum(1 for row in rows if str(row.get("state") or "").upper() not in {"SUPPORTED", "SUPPORTED_WITH_LIMITATIONS", "PARTIALLY_SUPPORTED", "CONFLICTED", "NOT_SUPPORTED", "NOT_APPLICABLE"})
        return {
            "dimensions": rows,
            "dimension_count": len(rows),
            "supported_count": supported,
            "limited_count": limited,
            "unsupported_count": unsupported,
            "unresolved_count": unresolved,
            "interpretation": "Each dimension distinguishes observed Registry class presence from class-level eligibility and from associated materialized analytics. A positive class count or a linked analytical output does not, by itself, establish object-level sufficiency.",
        }

    @classmethod
    def _revalidation_plan_projection(
        cls,
        *,
        decision_model: Mapping[str, Any],
        snapshot_id: str | None,
        claim_id: Any,
        version_number: Any,
    ) -> list[dict[str, Any]]:
        """Create dimension-specific revalidation conditions from explicit gaps."""
        plan: list[dict[str, Any]] = []
        dimensions = decision_model.get("dimensions", ())
        for dimension in dimensions if isinstance(dimensions, (list, tuple)) else ():
            if not isinstance(dimension, Mapping):
                continue
            state_token = str(dimension.get("state") or "").upper()
            coverage = dimension.get("evidence_coverage") if isinstance(dimension.get("evidence_coverage"), Mapping) else {}
            missing_observed = list(dimension.get("missing_observed_evidence_classes") or [])
            observed_but_ineligible = list(dimension.get("observed_but_not_eligible_classes") or [])
            missing_for_revalidation = list(dimension.get("missing_evidence_refs") or [])
            eligibility_state = str(coverage.get("eligibility_state") or "NOT_ESTABLISHED").upper()
            # Older decision projections expose missing evidence only through
            # missing_evidence_refs. When eligibility is unknown, treat those
            # as observed-coverage gaps for revalidation planning rather than
            # emitting only a generic eligibility-breakdown action.
            if not missing_observed and eligibility_state != "ESTABLISHED":
                missing_observed = list(missing_for_revalidation)
            inputs = dimension.get("analytical_inputs") or []
            inputs = [item for item in inputs if isinstance(item, Mapping)] if isinstance(inputs, (list, tuple)) else []
            input_gaps = [item for item in inputs if str(item.get("state") or "").upper() in {"UNAVAILABLE", "INSUFFICIENT", "NOT_COMPUTED", "ERROR"}]
            source_reported_inputs = [item for item in inputs if str(item.get("provenance_type") or "").upper() == "SOURCE_SUBMITTED"]
            limitations = [str(value).strip() for value in (dimension.get("limitations") or []) if str(value).strip()]
            if state_token in {"SUPPORTED", "NOT_APPLICABLE"} and not missing_for_revalidation and not observed_but_ineligible and not input_gaps and eligibility_state == "ESTABLISHED" and not limitations:
                continue

            materiality_token = str(dimension.get("materiality") or "MODERATE").upper()
            priority = "HIGH" if materiality_token in {"HIGH", "CRITICAL"} else "STANDARD"
            title = str(dimension.get("title") or dimension.get("dimension") or "Decision dimension")
            details: list[dict[str, Any]] = []
            for evidence_class in missing_observed:
                details.append({
                    "condition_type": "REQUIRED_EVIDENCE_CLASS_RECEIVED",
                    "condition": f"Canonical Registry evidence of class {evidence_class} is acquired within claim scope.",
                    "evaluation_state": "CONFIGURED_NOT_OBSERVED",
                    "resolution_gate": "Mapping and eligibility pass for this class in the claim snapshot.",
                    "evidence_class": evidence_class,
                })
            for evidence_class in observed_but_ineligible:
                details.append({
                    "condition_type": "OBSERVED_EVIDENCE_BECOMES_ELIGIBLE",
                    "condition": f"Existing records of class {evidence_class} pass the applicable mapping, eligibility and temporal-scope checks.",
                    "evaluation_state": "CONFIGURED_NOT_OBSERVED",
                    "resolution_gate": "Eligible Registry count for this class is explicitly materialized.",
                    "evidence_class": evidence_class,
                })
            if eligibility_state != "ESTABLISHED":
                details.append({
                    "condition_type": "ELIGIBILITY_BREAKDOWN_AVAILABLE",
                    "condition": "Registry publishes the eligible evidence count by semantic class for this claim snapshot.",
                    "evaluation_state": "MONITORING_STATE_UNKNOWN",
                    "resolution_gate": "Do not infer class eligibility from total eligible-object counts or raw class presence.",
                    "evidence_class": None,
                })
            for item in input_gaps:
                details.append({
                    "condition_type": "ANALYTICAL_OUTPUT_BECOMES_AVAILABLE",
                    "condition": f"Owning system {item.get('owner_system') or item.get('source') or 'not identified'} transitions output {item.get('metric') or item.get('title') or 'not identified'} from {str(item.get('state') or 'UNKNOWN').upper()} to an explicitly computed state.",
                    "evaluation_state": "CONFIGURED_NOT_OBSERVED",
                    "resolution_gate": "Output carries an owner, declared population/period and methodology metadata.",
                    "metric": item.get("metric"),
                })
            for item in source_reported_inputs:
                details.append({
                    "condition_type": "SOURCE_OBSERVATION_REVALIDATED",
                    "condition": f"Source-reported observation {item.get('metric') or item.get('title') or 'not identified'} is corroborated or independently verified under an explicit policy.",
                    "evaluation_state": "CONFIGURED_NOT_OBSERVED",
                    "resolution_gate": "Keep provenance as source-submitted; do not relabel it as a TTL calculation.",
                    "metric": item.get("metric"),
                })
            reasoning_refs = [str(value) for value in (dimension.get("reasoning_refs") or []) if str(value).strip()]
            if any("CONFLICT" in value.upper() for value in reasoning_refs) or any("conflict" in value.lower() for value in limitations):
                details.append({
                    "condition_type": "RECONCILIATION_CONFLICT_STATE_CHANGES",
                    "condition": "Open reconciliation conflicts affecting this decision dimension are resolved or explicitly dispositioned.",
                    "evaluation_state": "CONFIGURED_NOT_OBSERVED",
                    "resolution_gate": "Evidence Reasoning provides a current conflict disposition for the same claim scope.",
                })
            verification_refs = [str(value) for value in (dimension.get("verification_refs") or []) if str(value).strip()]
            if verification_refs:
                details.append({
                    "condition_type": "VERIFICATION_STATE_CHANGES",
                    "condition": "The current claim-scoped verification state or band changes materially.",
                    "evaluation_state": "CONFIGURED_NOT_OBSERVED",
                    "resolution_gate": "Re-evaluate only against the new materialized TVS state and its specific limitations.",
                    "verification_refs": verification_refs,
                })
            if not details:
                details.append({
                    "condition_type": "ASSESSMENT_BASIS_CHANGES",
                    "condition": f"The evidence, analytics or verification basis affecting {title} changes materially.",
                    "evaluation_state": "CONDITION_CONFIGURED_EVENT_NOT_OBSERVED",
                    "resolution_gate": "Compare the updated basis against this exact claim version and snapshot.",
                })

            action_parts = []
            for detail in details:
                resolution_gate = str(detail.get("resolution_gate") or "").strip()
                if resolution_gate and resolution_gate not in action_parts:
                    action_parts.append(resolution_gate)
            authored_action = str(dimension.get("recommendation") or "").strip()
            required_action = " ".join(([authored_action] if authored_action else []) + action_parts)
            plan.append({
                "id": f"CIL.REVALIDATION.{str(dimension.get('dimension') or 'DIMENSION').upper()}",
                "affected_dimension": dimension.get("dimension"),
                "title": title,
                "current_assessment": state_token or "NOT_ESTABLISHED",
                "decision_impact": dimension.get("decision_impact") or "CONTEXTUAL",
                "materiality": materiality_token,
                "priority": priority,
                "trigger_state": "CONFIGURED_CONDITIONS_NOT_OBSERVED",
                "trigger_conditions": [str(item["condition"]) for item in details],
                "trigger_details": details,
                "basis": "DIMENSION_SPECIFIC_EVIDENCE_ELIGIBILITY_ANALYTICS_AND_VERIFICATION_STATE",
                "missing_evidence_classes": missing_for_revalidation,
                "missing_observed_evidence_classes": missing_observed,
                "observed_but_not_eligible_classes": observed_but_ineligible,
                "analytical_inputs": inputs,
                "evidence_class_coverage": dict(coverage),
                "limitations": limitations,
                "reason": str(dimension.get("interpretation") or dimension.get("observation") or "Current assessment requires a scoped review."),
                "required_action": required_action or f"Reassess {title} when its identified evidence or analytical conditions change.",
                "evidence_refs": dimension.get("evidence_refs") or [],
                "analytics_refs": dimension.get("analytic_refs") or [],
                "verification_refs": dimension.get("verification_refs") or [],
                "snapshot_id": snapshot_id,
                "claim_id": claim_id,
                "version_number": version_number,
            })
        return plan

    @classmethod
    def compose(cls, *, claim: Any, evidence: Any, performance: Any, verification: Any, analytics: Any, observed_scope: Any, evidence_reasoning_context: Any | None = None, temporal_state: Any | None = None, normalized_calculation_context: Any | None = None, authoring_contract: Mapping[str, Any] | None = None, snapshot_id: str | None = None) -> Mapping[str, Any]:
        specification = cls._read(claim, "specification")
        claim_type_obj = cls._read(specification, "claim_type")
        claim_type = cls._string(cls._read(claim_type_obj, "value", default=claim_type_obj), "UNKNOWN").upper()
        profile = get_claim_intelligence_profile(claim_type)
        contract = profile.contract
        identity = cls._read(specification, "identity")
        claim_id = cls._read(identity, "claim_id")
        version_number = cls._read(identity, "version_number")
        generated_at = cls._string(cls._read(evidence_reasoning_context, "generated_at")) or cls._string(cls._read(analytics, "generated_at"))

        # The governed claim-type definition owns the canonical question.
        # Plane A's stored specification is a compatibility fallback only; an
        # author-submitted question is recovered independently from its authoring contract.
        # The versioned CIL profile now owns a distinct canonical question for
        # each of the twelve claim types. Keep PILLAR_DEFINITIONS and the stored
        # specification as compatibility fallbacks only; neither may overwrite
        # the explicit profile question or the separate submitted question.
        canonical_question = cls._string(cls._read(contract, "canonical_question"))
        if not canonical_question:
            try:
                from .models import PILLAR_DEFINITIONS
                definition = PILLAR_DEFINITIONS.get(claim_type)
                if definition is not None:
                    canonical_question = cls._string(cls._read(definition, "institutional_question"))
            except Exception:
                canonical_question = None
        canonical_question = canonical_question or cls._string(cls._read(specification, "institutional_question"))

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
            authoring_contract=authoring_contract,
            canonical_question=canonical_question,
        )

        # Keep legacy consumers on the canonical question field. The submitted
        # question stays separately traceable in the contract payload.
        if canonical_question:
            intent = replace(
                intent,
                institutional_question=canonical_question,
                canonical_question=canonical_question,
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
        relationships = tuple(
            {**dict(edge), "snapshot_id": snapshot_id}
            for edge in cls._relationships(
                intent=intent,
                dimensions=dimensions,
                evidence=evidence,
                performance=performance,
                analytics=analytics,
                reasoning=evidence_reasoning_context,
                verification=verification,
                analytical_interpretations=analytical_interpretations,
                claim_id=claim_id,
                version_number=version_number,
                generated_at=generated_at,
                observed_scope=observed_scope,
            )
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
            "revalidation_triggers": cls._status_labeled_revalidation_triggers(
                contract.revalidation_triggers,
                temporal_posture,
            ),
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
            "drivers": cls._status_labeled_trust_drivers(
                contract.trust_drivers,
                dimensions,
                reasoning_posture,
            ),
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
                    "canonical_question": intent.canonical_question or intent.institutional_question,
                    "submitted_question": intent.submitted_question,
                    "effective_decision_question": intent.effective_decision_question or intent.institutional_question,
                    "question_alignment_state": intent.question_alignment_state,
                    "authoring_contract_status": intent.authoring_contract_status,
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
                "canonical_question": intent.canonical_question or intent.institutional_question,
                "submitted_question": intent.submitted_question,
                "effective_decision_question": intent.effective_decision_question or intent.institutional_question,
                "question_alignment_state": intent.question_alignment_state,
                "canonical_question_source": intent.canonical_question_source,
                "submitted_question_source": intent.submitted_question_source,
                "authoring_contract_status": intent.authoring_contract_status,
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
        mapping["decision_model"] = cls._decision_model_projection(
            dimensions=dimensions,
            analytical_interpretations=analytical_interpretations,
        )
        mapping["analytics_intelligence"] = cls._analytics_intelligence_projection(
            analytics=analytics,
            analytical_interpretations=analytical_interpretations,
            claim_id=claim_id,
            version_number=version_number,
            claim_type=claim_type,
            snapshot_id=snapshot_id,
        )
        mapping["revalidation_plan"] = cls._revalidation_plan_projection(
            decision_model=mapping["decision_model"],
            snapshot_id=snapshot_id,
            claim_id=claim_id,
            version_number=version_number,
        )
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

        claim_evidence_intelligence = build_claim_evidence_intelligence(
            claim_type=claim_type,
            claim_id=claim_id,
            version_number=version_number,
            intent=claim_intent,
            profile=profile,
            dimensions=dimensions,
            findings=findings,
            strengths=strengths,
            limitations=limitations,
            observed_risks=risks,
            observed_controls=controls,
            recommendations=recommendations,
            revalidation_implications=revalidation,
            relationships=relationships,
            evidence=evidence,
            evidence_posture=evidence_posture,
            verification_posture=verification_posture,
            reasoning_posture=reasoning_posture,
            temporal_posture=temporal_posture,
            temporal_state=temporal_state,
            trust_contribution=trust_contribution,
            declared_scope=claim_intent.scope,
            observed_scope=observed_scope,
            generated_at=generated_at,
            snapshot_id=snapshot_id,
            source_metric_inventory=cls._read(analytics, "source_metric_inventory", default={}),
            revalidation_plan=mapping.get("revalidation_plan", ()),
        )
        mapping["snapshot_id"] = snapshot_id
        mapping["claim_evidence_intelligence"] = claim_evidence_intelligence
        mapping["canonical_institutional_question"] = claim_evidence_intelligence["questions"]["canonical_question"]
        mapping["submitted_question"] = claim_evidence_intelligence["questions"]["submitted_question"]
        mapping["effective_decision_question"] = claim_evidence_intelligence["questions"]["effective_decision_question"]
        mapping["question_alignment_state"] = claim_evidence_intelligence["questions"]["alignment_state"]
        mapping["finding_records"] = claim_evidence_intelligence["findings"]
        mapping["key_findings"] = [item.get("text") or item.get("observation") or item.get("title") for item in claim_evidence_intelligence["sections"]["key_findings"]["items"][:8]]
        mapping["claim_evidence_intelligence_version"] = claim_evidence_intelligence["schema_version"]
        return mapping


__all__ = ["ClaimIntelligenceEngine"]
