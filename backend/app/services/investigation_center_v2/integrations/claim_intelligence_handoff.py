from __future__ import annotations

"""Read-only Claim Operations → IIS bounded intelligence handoff adapter.

Consumes an exact UCS claim/version/composite snapshot. It does not acquire
source evidence, recalculate Claim Intelligence, create IIS findings, or select
newer snapshots. A bounded receipt can be preserved in the existing IIS case
hash-linked event ledger.
"""

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping

from app.services.investigation_center_v2.contracts.referral import canonical_json, json_safe
from app.services.investigation_center_v2.integrations.ucs_analysis import (
    UCSAnalysisAdapter,
    UCSAnalysisUnavailable,
)


RECEIPT_VERSION = "1.0.0"
_MAX_SECTION_ITEMS = 50
_MAX_SIGNAL_COUNT = 100
_MAX_RECEIPT_BYTES = 600_000
_MAX_STRING_CHARS = 2_000
_MAX_MAPPING_KEYS = 60
_MAX_NESTED_ITEMS = 30
_SECTION_KEYS = (
    "key_findings",
    "strengths",
    "evidence_timeline",
    "weaknesses_limitations",
    "observed_controls",
    "observed_risks",
    "trust_drivers",
    "revalidation_impact",
    "revalidation_triggers",
    "relationship_dependencies",
)


class ClaimIntelligenceHandoffUnavailable(RuntimeError):
    pass


def _mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return dict(parsed) if isinstance(parsed, Mapping) else {}
    return {}


def _hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _bounded_value(value: Any, *, depth: int = 0) -> Any:
    """Bound nested CIL data before it is persisted in the IIS event ledger."""
    if depth >= 5:
        if isinstance(value, Mapping):
            return {"_truncated": True, "_reason": "MAX_NESTING_DEPTH"}
        if isinstance(value, (list, tuple)):
            return {"_truncated": True, "_reason": "MAX_NESTING_DEPTH"}
    if isinstance(value, Mapping):
        items = list(value.items())[:_MAX_MAPPING_KEYS]
        projected = {str(key): _bounded_value(item, depth=depth + 1) for key, item in items}
        if len(value) > len(items):
            projected["_truncated_keys"] = len(value) - len(items)
        return projected
    if isinstance(value, (list, tuple)):
        items = list(value)[:_MAX_NESTED_ITEMS]
        projected = [_bounded_value(item, depth=depth + 1) for item in items]
        if len(value) > len(items):
            projected.append({"_truncated_items": len(value) - len(items)})
        return projected
    if isinstance(value, str) and len(value) > _MAX_STRING_CHARS:
        return value[:_MAX_STRING_CHARS] + "…[truncated]"
    return json_safe(value)


def _bounded_collection(items: Any, *, maximum: int) -> tuple[list[Any], bool]:
    if not isinstance(items, (list, tuple)):
        return [], False
    projected = [_bounded_value(item) for item in items[:maximum]]
    return projected, len(items) > maximum


def _section_projection(cei: Mapping[str, Any]) -> dict[str, Any]:
    raw_sections = _mapping(cei.get("sections"))
    result: dict[str, Any] = {}
    for key in _SECTION_KEYS:
        raw = _mapping(raw_sections.get(key))
        if not raw:
            result[key] = {
                "section_key": key,
                "state": "NOT_SUPPLIED",
                "item_count": 0,
                "items": [],
                "empty_state_explanation": "This section was not supplied by the exact Claim Intelligence snapshot.",
            }
            continue
        items = raw.get("items") if isinstance(raw.get("items"), list) else []
        projected_items = [_bounded_value(item) for item in items[:_MAX_SECTION_ITEMS]]
        section = {
            "section_key": key,
            "title": raw.get("title"),
            "description": raw.get("description"),
            "purpose": raw.get("purpose"),
            "state": raw.get("state"),
            "item_count": int(raw.get("item_count") or len(items)),
            "items": projected_items,
            "items_truncated": len(items) > _MAX_SECTION_ITEMS,
            "empty_state_explanation": raw.get("empty_state_explanation"),
        }
        # Keep bounded summaries, not the full object/relationship graph payload.
        for summary_key in ("timeline_summary", "graph_summary", "graph_crosslink_summary"):
            if raw.get(summary_key) is not None:
                section[summary_key] = json_safe(raw[summary_key])
        result[key] = section
    return result


def _signal_projection(signal: Mapping[str, Any], index: int) -> dict[str, Any]:
    normalized = json_safe(dict(signal))
    signal_hash = _hash(normalized)
    supplied_id = normalized.get("signal_id") or normalized.get("id")
    signal_id = str(supplied_id).strip() if supplied_id else f"CILH-{signal_hash[:24]}"
    return {
        "signal_id": signal_id,
        "signal_hash": signal_hash,
        "signal_type": normalized.get("signal_type") or normalized.get("type") or "UNSPECIFIED",
        "materiality": normalized.get("materiality") or normalized.get("severity") or "UNSPECIFIED",
        "observation": normalized.get("observation") or normalized.get("summary") or "",
        "decision_dimension": normalized.get("decision_dimension"),
        "evidence_refs": list(normalized.get("evidence_refs") or [])[:100],
        "analytics_refs": list(normalized.get("analytics_refs") or [])[:100],
        "reasoning_refs": list(normalized.get("reasoning_refs") or [])[:100],
        "verification_refs": list(normalized.get("verification_refs") or [])[:100],
        "boundary": str(normalized.get("boundary") or "").upper(),
        "claim_id": normalized.get("claim_id"),
        "version_number": normalized.get("version_number"),
        "generated_at": normalized.get("generated_at"),
        "source_index": index,
    }


class ClaimIntelligenceHandoffAdapter:
    @classmethod
    def project_snapshot(
        cls,
        snapshot: Mapping[str, Any],
        *,
        workspace_id: int,
        claim_id: int,
        claim_version: int,
        composite_snapshot_id: str,
    ) -> dict[str, Any]:
        """Build a bounded IIS projection from one exact UCS bundle."""
        if (
            int(snapshot.get("workspace_id") or 0) != int(workspace_id)
            or int(snapshot.get("claim_id") or 0) != int(claim_id)
            or int(snapshot.get("version_number") or 0) != int(claim_version)
            or str(snapshot.get("composite_snapshot_id") or "") != str(composite_snapshot_id)
        ):
            raise ClaimIntelligenceHandoffUnavailable(
                "The Claim Intelligence snapshot identity does not match the exact IIS case reference."
            )

        bundle_claim_intelligence = _mapping(snapshot.get("claim_intelligence"))
        if not bundle_claim_intelligence:
            # Some exact bundles retain the intelligence under a projection member.
            trust_projection = _mapping(snapshot.get("trust_projection_json"))
            bundle_claim_intelligence = _mapping(trust_projection.get("claim_intelligence"))
        cei = _mapping(bundle_claim_intelligence.get("claim_evidence_intelligence"))
        if not cei:
            # Keep the exact snapshot visible even if a historical bundle predates CEI.
            return {
                "projection_status": "CLAIM_INTELLIGENCE_NOT_MATERIALIZED",
                "claim_identity": {
                    "workspace_id": int(workspace_id),
                    "claim_id": int(claim_id),
                    "claim_version": int(claim_version),
                    "composite_snapshot_id": str(composite_snapshot_id),
                },
                "claim_intelligence_status": bundle_claim_intelligence.get("claim_intelligence_status") or "NOT_SUPPLIED",
                "sections": {},
                "iis_handoff_signals": [],
                "limitations": [
                    "The exact UCS snapshot exists, but it does not contain a materialized Question-to-Evidence Claim Intelligence projection. IIS did not substitute another snapshot or recalculate the assessment."
                ],
            }

        sections = _section_projection(cei)
        raw_signals = bundle_claim_intelligence.get("iis_handoff_signals")
        if not isinstance(raw_signals, (list, tuple)):
            raw_signals = []
        bounded_raw_signals = [
            item for item in raw_signals
            if isinstance(item, Mapping) and str(item.get("boundary") or "").upper() == "HANDOFF_ONLY"
        ]
        signals = [
            _signal_projection(item, index)
            for index, item in enumerate(bounded_raw_signals[:_MAX_SIGNAL_COUNT])
        ]

        question_data = _mapping(cei.get("questions"))
        profile_data = _mapping(cei.get("profile"))
        profile_contract = _mapping(profile_data.get("contract"))
        assessments = cei.get("requirement_assessments")
        if not isinstance(assessments, list):
            assessments = []
        projected_assessments, assessments_truncated = _bounded_collection(assessments, maximum=100)
        key_findings, key_findings_truncated = _bounded_collection(cei.get("findings"), maximum=100)
        follow_up_actions, follow_up_actions_truncated = _bounded_collection(cei.get("follow_up_actions"), maximum=50)
        timeline = _mapping(cei.get("evidence_timeline"))
        revalidation = _mapping(cei.get("revalidation"))
        relationships = _mapping(cei.get("relationship_dependencies"))
        projection = {
            "projection_status": "AVAILABLE",
            "claim_identity": {
                "workspace_id": int(workspace_id),
                "claim_id": int(claim_id),
                "claim_version": int(claim_version),
                "composite_snapshot_id": str(composite_snapshot_id),
            },
            "claim_intelligence_status": bundle_claim_intelligence.get("claim_intelligence_status") or bundle_claim_intelligence.get("status"),
            "claim_evidence_intelligence_version": bundle_claim_intelligence.get("claim_evidence_intelligence_version") or cei.get("schema_version"),
            "assessment_contract_version": cei.get("assessment_contract_version"),
            "profile": {
                "claim_type": profile_data.get("claim_type") or cei.get("claim_type"),
                "profile_id": profile_data.get("profile_id") or profile_contract.get("profile_id"),
                "profile_version": profile_data.get("version") or profile_contract.get("version"),
                "alignment_state": question_data.get("alignment_state"),
            },
            "questions": {
                "canonical_question": question_data.get("canonical_question"),
                "submitted_question": question_data.get("submitted_question"),
                "effective_decision_question": question_data.get("effective_decision_question"),
                "alignment_state": question_data.get("alignment_state"),
                "effective_question_state": question_data.get("effective_question_state"),
                "evaluation_boundary": question_data.get("evaluation_boundary"),
                "alignment_limitation": question_data.get("alignment_limitation"),
            },
            "requirement_summary": _bounded_value(cei.get("requirement_summary") or {}),
            "requirement_assessments": projected_assessments,
            "requirement_assessments_truncated": assessments_truncated,
            "findings": key_findings,
            "findings_truncated": key_findings_truncated,
            "follow_up_actions": follow_up_actions,
            "follow_up_actions_truncated": follow_up_actions_truncated,
            "evidence_timeline_summary": _bounded_value({
                key: timeline.get(key) for key in ("summary", "declared_period", "observed_evidence_period", "display_timezone", "timezone_policy") if timeline.get(key) is not None
            }),
            "revalidation_summary": _bounded_value({
                "snapshot_comparison": revalidation.get("snapshot_comparison"),
                "temporal_state": revalidation.get("temporal_state"),
                "revalidation_required": revalidation.get("revalidation_required"),
                "boundary": revalidation.get("boundary"),
                "configured_trigger_count": len(revalidation.get("configured_triggers") or []) if isinstance(revalidation.get("configured_triggers"), list) else 0,
                "observed_event_count": len(revalidation.get("observed_events") or []) if isinstance(revalidation.get("observed_events"), list) else 0,
                "impact_assessment_count": len(revalidation.get("impact_assessments") or []) if isinstance(revalidation.get("impact_assessments"), list) else 0,
            }),
            "relationship_summary": _bounded_value({
                key: relationships.get(key) for key in (
                    "evidence_backed_edge_count", "explicit_analytical_link_count", "candidate_analytical_link_count", "configured_analytical_gap_count",
                    "source_metric_context_link_count", "unresolved_candidate_count", "subsystem_dependency_count", "boundary"
                ) if relationships.get(key) is not None
            }),
            "sections": sections,
            "iis_handoff_signals": signals,
            "handoff_signal_count": len(bounded_raw_signals),
            "handoff_signals_truncated": len(bounded_raw_signals) > _MAX_SIGNAL_COUNT,
            "limitations": [
                "Claim Operations owns this analytical projection. IIS consumes it as investigative context and does not recalculate claim assessments or source metrics.",
                "Claim findings and supporting propositions are not automatically IIS investigative findings or conclusions.",
                "HANDOFF_ONLY signals require explicit IIS investigator review; they do not create an investigation, hypothesis, finding or acquisition request automatically.",
                "Evidence references remain owned by Evidence Registry and other canonical source domains; this projection does not copy raw source evidence.",
            ],
        }
        return json_safe(projection)

    @classmethod
    def build_receipt_for_exact_snapshot(
        cls,
        db,
        *,
        workspace_id: int,
        claim_id: int,
        claim_version: int,
        composite_snapshot_id: str,
    ) -> dict[str, Any]:
        snapshot = UCSAnalysisAdapter.load_exact(
            db,
            workspace_id=int(workspace_id),
            claim_id=int(claim_id),
            version_number=int(claim_version),
            composite_snapshot_id=str(composite_snapshot_id),
        )
        projection = cls.project_snapshot(
            snapshot,
            workspace_id=workspace_id,
            claim_id=claim_id,
            claim_version=claim_version,
            composite_snapshot_id=composite_snapshot_id,
        )
        generated_at = snapshot.get("generated_at")
        receipt = {
            "receipt_version": RECEIPT_VERSION,
            "receipt_status": "PINNED",
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "claim_identity": projection["claim_identity"],
            "source_snapshot_generated_at": generated_at.isoformat() if hasattr(generated_at, "isoformat") else generated_at,
            "claim_intelligence": projection,
        }
        encoded = canonical_json(receipt).encode("utf-8")
        # Large relationship/timeline snapshots are progressively reduced while
        # preserving each section's original item_count and explicit truncation state.
        while len(encoded) > _MAX_RECEIPT_BYTES:
            sections = receipt.get("claim_intelligence", {}).get("sections", {})
            reduced = False
            for section in sections.values():
                items = section.get("items") if isinstance(section, dict) else None
                if isinstance(items, list) and len(items) > 1:
                    section["items"] = items[: max(1, len(items) // 2)]
                    section["items_truncated"] = True
                    reduced = True
            if reduced:
                encoded = canonical_json(receipt).encode("utf-8")
                continue
            for key in ("requirement_assessments", "findings", "follow_up_actions"):
                collection = receipt.get("claim_intelligence", {}).get(key)
                if isinstance(collection, list) and len(collection) > 1:
                    receipt["claim_intelligence"][key] = collection[: max(1, len(collection) // 2)]
                    receipt["claim_intelligence"][f"{key}_truncated"] = True
                    reduced = True
            if not reduced:
                raise ClaimIntelligenceHandoffUnavailable(
                    "The bounded Claim Intelligence receipt exceeds the 600 KB IIS event limit even after truncation. The exact source snapshot remains unchanged; IIS did not store a partial receipt."
                )
            encoded = canonical_json(receipt).encode("utf-8")
        # The receipt hash must describe the exact projection that is persisted,
        # including any deterministic size-bound truncation performed above.
        receipt["claim_intelligence_hash"] = _hash(receipt["claim_intelligence"])
        encoded = canonical_json(receipt).encode("utf-8")
        if len(encoded) > _MAX_RECEIPT_BYTES:
            raise ClaimIntelligenceHandoffUnavailable(
                "The bounded Claim Intelligence receipt exceeds the 600 KB IIS event limit after final hashing."
            )
        return json_safe(receipt)

    @staticmethod
    def signal_identifier(signal: Mapping[str, Any]) -> str:
        return str(signal.get("signal_id") or f"CILH-{_hash(signal)[:24]}")


__all__ = ["ClaimIntelligenceHandoffAdapter", "ClaimIntelligenceHandoffUnavailable", "RECEIPT_VERSION"]
