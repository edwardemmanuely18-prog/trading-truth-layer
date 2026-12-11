from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.services.claim_operations_v2.claim_evidence_intelligence import (
    SECTION_ORDER,
    build_claim_evidence_intelligence,
)
from app.services.claim_operations_v2.claim_intelligence_profiles import get_claim_intelligence_profile


CLAIM_TYPES = (
    "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK",
    "DUE_DILIGENCE", "GOVERNANCE", "TRANSPARENCY", "INTEGRITY",
    "COMPLIANCE", "REPUTATION", "TRUST_INTELLIGENCE",
)


def _build(
    claim_type: str,
    *,
    timeline_events: tuple[dict[str, Any], ...] = (),
    relationships: tuple[dict[str, Any], ...] = (),
    temporal_state: Any = None,
    snapshot_id: str | None = None,
    source_metric_inventory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    profile = get_claim_intelligence_profile(claim_type)
    specs = tuple(profile.contract.decision_dimensions)
    evidence_counts: dict[str, int] = {}
    dimensions = []
    for spec in specs:
        observed = tuple(str(value).upper() for value in spec.evidence_types[:1])
        for evidence_type in observed:
            evidence_counts[evidence_type] = evidence_counts.get(evidence_type, 0) + 1
        dimensions.append(SimpleNamespace(
            dimension=spec.key,
            title=spec.title,
            state="SUPPORTED_WITH_LIMITATIONS",
            support_state="SUPPORTED_WITH_LIMITATIONS",
            evidence_refs=observed,
            expected_evidence_refs=tuple(str(value).upper() for value in spec.evidence_types),
            analytic_refs=(),
            verification_refs=(),
            limitations=("Evidence coverage is bounded to the evaluated Registry population.",),
            decision_impact="MATERIAL",
            reliance_impact="LIMITED",
            recommendation="Review the documented evidence gap.",
            generated_at="2026-10-24T06:00:00+03:00",
        ))
    primary_dimension = specs[0].key
    finding = {
        "finding_type": f"{claim_type}_TIMELINE_GRAPH_TEST",
        "title": f"{claim_type.replace('_', ' ').title()} evidence conclusion",
        "observation": "A test conclusion linked to an exact Registry object.",
        "analytical_signal": "TEST_ONLY",
        "evidence_basis": ["REG-001"],
        "analytical_basis": [],
        "reasoning_basis": [],
        "verification_impact": "TEST_ONLY",
        "trust_impact": "TEST_ONLY",
        "revalidation_impact": "Reassess if the linked source record changes.",
        "materiality": "HIGH",
        "status": "MATERIALIZED",
        "decision_dimension": primary_dimension,
        "decision_impact": "MATERIAL",
        "reliance_impact": "LIMITED",
        "lineage": {"rule_id": f"TEST.{claim_type}.TIMELINE_GRAPH"},
    }
    canonical_question = f"What does the available {claim_type.replace('_', ' ').lower()} evidence establish?"
    intent = SimpleNamespace(
        institutional_question=canonical_question,
        canonical_question=canonical_question,
        submitted_question=f"Does the evidence establish the {claim_type.lower()} assertion?",
        effective_decision_question=f"Does the evidence establish the {claim_type.lower()} assertion?",
        question_alignment_state="SUBMITTED_QUESTION_ALIGNS_WITH_CANONICAL",
        authoring_contract_status="AVAILABLE",
        purpose="Test shared claim intelligence contract",
        decision_supported="Test-only assessment",
        business_context=None,
    )
    observed_scope = SimpleNamespace(
        period_start="2026-10-02T09:00:00+03:00",
        period_end="2026-10-03T10:00:00+03:00",
        registry_evidence_ids=("REG-001", "REG-002"),
        evidence_types=tuple(evidence_counts),
        generated_at="2026-10-24T06:00:00+03:00",
        timeline_events=timeline_events,
        timeline_summary={"eligible_registry_objects": 2, "timeline_events_emitted": len(timeline_events)},
        display_timezone="Africa/Dar_es_Salaam",
        period_timezone_state="EXPLICIT_TIMEZONE_NORMALIZED_TO_UTC",
    )
    return build_claim_evidence_intelligence(
        claim_type=claim_type,
        claim_id=50,
        version_number=1,
        intent=intent,
        profile=profile,
        dimensions=dimensions,
        findings=(finding,),
        strengths=(),
        limitations=("Test limitation",),
        observed_risks=("Test risk candidate",),
        observed_controls=("Test control candidate",),
        recommendations=("Review test evidence",),
        revalidation_implications=("Reassess affected conclusion after qualifying change",),
        relationships=relationships,
        evidence=SimpleNamespace(evidence_type_counts=evidence_counts),
        evidence_posture={"evidence_type_counts": evidence_counts, "state": "TEST"},
        verification_posture={"state": "LIMITED", "band": "LIMITED"},
        reasoning_posture={"open_conflicts": 0, "status": "TEST"},
        temporal_posture={"current_state": "CURRENT", "revalidation_required": False, "reasons": []},
        temporal_state=temporal_state,
        trust_contribution={"current_state": "LIMITED", "limitations": ["Test-only contract validation"]},
        declared_scope={"period_start": "2026-10-01", "period_end": "2026-10-31"},
        observed_scope=observed_scope,
        generated_at="2026-10-24T06:00:00+03:00",
        snapshot_id=snapshot_id,
        source_metric_inventory=source_metric_inventory,
    )


@pytest.mark.parametrize("claim_type", CLAIM_TYPES)
def test_all_claim_types_emit_shared_timeline_and_graph_contract(claim_type: str) -> None:
    payload = _build(claim_type)
    assert payload["schema_version"] == "1.8.0"
    assert tuple(payload["sections"]) == tuple(key for key, _ in SECTION_ORDER)
    assert "evidence_timeline" in payload["sections"]
    assert "graph" in payload["sections"]["relationship_dependencies"]
    graph = payload["relationship_dependencies"]["graph"]
    assert graph["claim_ref"] == "CLAIM:50:V1"
    assert graph["version_number"] == 1
    assert graph["summary"]["configured_profile_families_are_not_edges"] is True
    assert graph["summary"]["unmatched_edges_rendered_as_established"] is False
    assert payload["evidence_timeline"]["timezone_policy"] == "DO_NOT_INFER_TIMEZONE_FOR_NAIVE_SOURCE_TIMESTAMPS"
    assert payload["quality_checks"]["historical_snapshot_mutation"] is False
    for section in payload["sections"].values():
        for item in section["items"]:
            assert payload["questions"]["effective_decision_question_ref"] in item.get("question_refs", [])


def test_timeline_never_promotes_naive_source_time_or_ingestion_time_to_utc() -> None:
    payload = _build("IDENTITY", timeline_events=(
        {
            "event_id": "EVENT-NAIVE",
            "registry_object_id": "REG-001",
            "title": "Provider observed entity state",
            "category": "SOURCE_EVIDENCE_OBSERVATION",
            "evidence_type": "LEGAL_ENTITY",
            "source_system_id": "test-provider",
            "source_event_time": "2026-10-02T09:30:00",
            "source_event_timezone_state": "TIMEZONE_NOT_PROVIDED_BY_SOURCE",
            "ingested_at": "2026-10-24T06:00:00+03:00",
            "temporal_basis": "SOURCE_EVENT_TIME",
            "eligibility_state": "ELIGIBLE_IN_MATERIALIZED_SCOPE",
        },
        {
            "event_id": "EVENT-EXPLICIT",
            "registry_object_id": "REG-002",
            "title": "Explicitly timed source observation",
            "category": "SOURCE_EVIDENCE_OBSERVATION",
            "evidence_type": "ACCOUNT_IDENTITY",
            "source_system_id": "test-provider",
            "source_event_time": "2026-10-03T07:00:00Z",
            "source_event_time_utc": "2026-10-03T07:00:00+00:00",
            "source_event_timezone_state": "EXPLICIT_TIMEZONE",
            "ingested_at": "2026-10-24T06:00:00+03:00",
            "temporal_basis": "SOURCE_EVENT_TIME",
            "eligibility_state": "ELIGIBLE_IN_MATERIALIZED_SCOPE",
        },
    ))
    items = payload["evidence_timeline"]["items"]
    naive = next(item for item in items if item["event_id"] == "EVENT-NAIVE")
    explicit = next(item for item in items if item["event_id"] == "EVENT-EXPLICIT")
    assert naive["source_event_timezone_state"] == "TIMEZONE_NOT_PROVIDED_BY_SOURCE"
    assert naive["source_event_time_utc"] is None
    assert naive["source_event_time"] == "2026-10-02T09:30:00"
    assert naive["ingested_at"] == "2026-10-24T06:00:00+03:00"
    assert explicit["source_event_time_utc"] == "2026-10-03T07:00:00+00:00"
    assert explicit["registry_object_id"] == "REG-002"
    assert payload["quality_checks"]["timeline_lifecycle_timestamps_used_as_event_time"] is False




def test_timeline_assigns_default_temporal_basis_from_available_source_fields() -> None:
    payload = _build("IDENTITY", timeline_events=(
        {
            "event_id": "EVENT-POINT-NO-BASIS",
            "registry_object_id": "REG-001",
            "title": "Source event without an explicit basis label",
            "category": "SOURCE_EVIDENCE_OBSERVATION",
            "source_event_time": "2026-10-03T07:00:00Z",
        },
        {
            "event_id": "EVENT-PERIOD-NO-BASIS",
            "registry_object_id": "REG-002",
            "title": "Reporting period without an explicit basis label",
            "category": "SOURCE_EVIDENCE_OBSERVATION",
            "evidence_period_start": "2026-10-01T00:00:00Z",
            "evidence_period_end": "2026-10-15T00:00:00Z",
        },
    ))
    items = payload["evidence_timeline"]["items"]
    point = next(item for item in items if item["event_id"] == "EVENT-POINT-NO-BASIS")
    period = next(item for item in items if item["event_id"] == "EVENT-PERIOD-NO-BASIS")
    assert point["temporal_basis"] == "SOURCE_EVENT_TIME"
    assert period["temporal_basis"] == "SOURCE_REPORTED_PERIOD"


def test_timeline_normalizes_explicit_event_and_period_boundaries_without_inference() -> None:
    payload = _build("IDENTITY", timeline_events=(
        {
            "event_id": "EVENT-PERIOD-EXPLICIT",
            "registry_object_id": "REG-001",
            "title": "Explicit reporting interval",
            "category": "SOURCE_EVIDENCE_OBSERVATION",
            "evidence_type": "LEGAL_ENTITY",
            "temporal_basis": "EVIDENCE_PERIOD",
            "evidence_period_start": "2026-10-01T09:00:00+03:00",
            "evidence_period_end": "2026-10-15T17:00:00+03:00",
        },
        {
            "event_id": "EVENT-PERIOD-NAIVE",
            "registry_object_id": "REG-002",
            "title": "Unqualified reporting interval",
            "category": "SOURCE_EVIDENCE_OBSERVATION",
            "evidence_type": "ACCOUNT_IDENTITY",
            "temporal_basis": "EVIDENCE_PERIOD",
            "evidence_period_start": "2026-10-01T09:00:00",
            "evidence_period_end": "2026-10-15T17:00:00",
        },
        {
            "event_id": "EVENT-UTC-MIDNIGHT",
            "registry_object_id": "REG-002",
            "title": "Explicit UTC midnight event",
            "category": "SOURCE_EVIDENCE_OBSERVATION",
            "evidence_type": "ACCOUNT_IDENTITY",
            "source_event_time": "2026-10-01T00:00:00Z",
            "temporal_basis": "SOURCE_EVENT_TIME",
        },
    ))
    items = payload["evidence_timeline"]["items"]
    explicit = next(item for item in items if item["event_id"] == "EVENT-PERIOD-EXPLICIT")
    naive = next(item for item in items if item["event_id"] == "EVENT-PERIOD-NAIVE")
    midnight = next(item for item in items if item["event_id"] == "EVENT-UTC-MIDNIGHT")

    assert explicit["evidence_period_start_utc"] == "2026-10-01T06:00:00+00:00"
    assert explicit["evidence_period_end_utc"] == "2026-10-15T14:00:00+00:00"
    assert naive["evidence_period_start_utc"] is None
    assert naive["evidence_period_end_utc"] is None
    assert midnight["source_event_time_utc"] == "2026-10-01T00:00:00+00:00"


def test_temporal_trust_event_receives_explicit_utc_normalization_only() -> None:
    payload = _build(
        "IDENTITY",
        temporal_state=SimpleNamespace(observed_events=(
            {
                "event_id": "TT-EVENT-EXPLICIT",
                "event_type": "CONTROL_CHANGE",
                "occurred_at": "2026-10-02T10:30:00+03:00",
                "period_start": "2026-10-01",
                "period_end": "2026-10-05",
            },
            {
                "event_id": "TT-EVENT-NAIVE",
                "event_type": "CONTROL_REVIEW",
                "occurred_at": "2026-10-02T10:30:00",
            },
        )),
    )
    items = payload["evidence_timeline"]["items"]
    explicit = next(item for item in items if item["event_id"] == "TT-EVENT-EXPLICIT")
    naive = next(item for item in items if item["event_id"] == "TT-EVENT-NAIVE")
    assert explicit["source_event_time_utc"] == "2026-10-02T07:30:00+00:00"
    assert explicit["evidence_period_start_utc"] is None
    assert explicit["evidence_period_end_utc"] is None
    assert naive["source_event_time_utc"] is None
    assert naive["source_event_timezone_state"] == "TIMEZONE_NOT_PROVIDED_BY_SOURCE"

def test_unmatched_timeline_object_is_visible_but_never_claimed_as_registry_lineage() -> None:
    payload = _build("IDENTITY", timeline_events=(
        {
            "event_id": "EVENT-UNMATCHED",
            "registry_object_id": "REG-NOT-IN-SCOPE",
            "title": "Unresolved source observation",
            "source_event_time": "2026-10-03T07:00:00Z",
            "source_event_timezone_state": "EXPLICIT_TIMEZONE",
            "temporal_basis": "SOURCE_EVENT_TIME",
        },
    ))
    item = payload["evidence_timeline"]["items"][0]
    assert item["status"] == "EVIDENCE_REFERENCE_UNRESOLVED"
    assert item["registry_object_id"] is None
    assert item["matched_registry_object_ids"] == []
    graph = payload["relationship_dependencies"]["graph"]
    assert not any(
        edge["relationship_type"] == "OBSERVED_AS" and "REG-NOT-IN-SCOPE" in edge.get("matched_registry_object_ids", [])
        for edge in graph["edges"]
    )


def test_relationship_graph_keeps_exact_lineage_and_unresolved_candidates_separate() -> None:
    payload = _build("RISK", relationships=(
        {"source": "Portfolio A", "relationship": "HAS_RISK", "target": "Risk Metric", "basis": "TEST_EXACT", "evidence_basis": ["REG-001"]},
        {"source": "Portfolio A", "relationship": "CORROBORATES", "target": "Provider B", "basis": "TEST_UNRESOLVED", "evidence_basis": ["NOT-A-REGISTRY-ID"]},
    ))
    graph = payload["relationship_dependencies"]["graph"]
    linked = [edge for edge in graph["edges"] if edge["relationship_type"] == "HAS_RISK"]
    candidates = [edge for edge in graph["edges"] if edge["relationship_type"] == "CORROBORATES"]
    assert len(linked) == 1
    assert linked[0]["status"] == "OBJECT_LEVEL_EVIDENCE_LINKED_REQUIRES_SEMANTIC_REVIEW"
    assert linked[0]["matched_registry_object_ids"] == ["REG-001"]
    assert len(candidates) == 1
    assert candidates[0]["status"] == "UNRESOLVED_CANDIDATE_NOT_ESTABLISHED"
    assert candidates[0]["matched_registry_object_ids"] == []
    assert graph["summary"]["unmatched_edges_rendered_as_established"] is False


def test_configured_profile_families_do_not_create_real_world_relationship_edges() -> None:
    payload = _build("IDENTITY")
    graph = payload["relationship_dependencies"]["graph"]
    profile_families = payload["relationship_dependencies"]["configured_profile_families"]
    for family in profile_families:
        assert family["status"] == "CONFIGURED_NOT_OBSERVED"
        assert not any(
            edge["relationship_type"] == family["relationship_family"]
            and edge["status"] == "OBJECT_LEVEL_EVIDENCE_LINKED_REQUIRES_SEMANTIC_REVIEW"
            for edge in graph["edges"]
        )



def test_canonical_snapshot_id_is_shared_by_timeline_graph_nodes_and_edges() -> None:
    snapshot_id = "ucs-v2:50:1:registry-snapshot-abc"
    payload = _build(
        "IDENTITY",
        snapshot_id=snapshot_id,
        timeline_events=(
            {
                "event_id": "EVENT-SNAPSHOT-LINK",
                "registry_object_id": "REG-001",
                "title": "Source assertion within snapshot",
                "category": "SOURCE_EVIDENCE_OBSERVATION",
                "evidence_type": "LEGAL_ENTITY",
                "source_event_time": "2026-10-02T09:30:00+03:00",
                "source_event_timezone_state": "EXPLICIT_TIMEZONE",
                "temporal_basis": "SOURCE_EVENT_TIME",
            },
        ),
    )
    graph = payload["relationship_dependencies"]["graph"]
    assert payload["composite_snapshot_id"] == snapshot_id
    assert payload["snapshot_context"] == "CANONICAL_COMPOSITE_SNAPSHOT"
    assert payload["evidence_timeline"]["items"][0]["composite_snapshot_id"] == snapshot_id
    assert graph["composite_snapshot_id"] == snapshot_id
    assert graph["snapshot_context"] == "CANONICAL_COMPOSITE_SNAPSHOT"
    assert graph["summary"]["nodes_without_snapshot_id"] == 0
    assert graph["summary"]["edges_without_snapshot_id"] == 0
    assert all(node["composite_snapshot_id"] == snapshot_id for node in graph["nodes"])
    assert all(edge["composite_snapshot_id"] == snapshot_id for edge in graph["edges"])
    assert any(node["node_type"] == "ASSESSMENT_SNAPSHOT" and node["node_id"] == f"SNAPSHOT:{snapshot_id}" for node in graph["nodes"])
    assert payload["quality_checks"]["snapshot_id_propagated_to_graph_and_timeline"] is True


def test_source_metric_inventory_creates_traceable_metric_nodes_without_promoting_unverified_values() -> None:
    inventory = {
        "contract_version": "TTL_SOURCE_METRIC_INVENTORY_V3",
        "claim_type": "IDENTITY",
        "summary": {"source_metric_records": 2, "eligible_supporting": 1},
        "items": [
            {
                "evidence_id": "REG-001",
                "native_key": "kyc_refresh_completion_pct",
                "label": "KYC refresh completion",
                "source_system_id": "provider-a",
                "source_reported_value": 100,
                "value_disclosed": True,
                "scope_eligible": True,
                "scope_status": "IN_SCOPE",
                "source_reported_unit": "%",
                "period_start": "2026-10-01",
                "period_end": "2026-10-20",
                "period_semantics": "INTERVAL",
                "methodology_name": "Provider completion report",
                "methodology_version": "2",
                "mapping_status": "APPROVED",
                "mapping_version": "map-v2",
                "mapping_fingerprint": "abc123",
                "claim_disposition": "ELIGIBLE_SUPPORTING",
                "eligible_for_claim": True,
                "matched_requirements": [],
                "input_references": ["REG-002", "UNKNOWN-INPUT-REF"],
                "source_reported_not_independently_verified": True,
            },
            {
                "evidence_id": "REG-OUT-OF-SCOPE",
                "native_key": "restricted_population_count",
                "label": "Restricted population count",
                "source_system_id": "provider-a",
                "source_reported_value": None,
                "value_disclosed": False,
                "scope_eligible": False,
                "scope_status": "OUT_OF_SCOPE",
                "mapping_status": "UNMAPPED",
                "claim_disposition": "MAPPED_BUT_EXCLUDED",
                "eligible_for_claim": False,
                "matched_requirements": [],
                "input_references": [],
                "source_reported_not_independently_verified": True,
            },
        ],
    }
    payload = _build("IDENTITY", snapshot_id="ucs-v2:50:1:registry-snapshot-abc", source_metric_inventory=inventory)
    graph = payload["relationship_dependencies"]["graph"]
    metric_nodes = [node for node in graph["nodes"] if node["node_type"] == "SOURCE_METRIC"]
    assert len(metric_nodes) == 2
    eligible = next(node for node in metric_nodes if node["detail"].get("evidence_id") == "REG-001")
    excluded = next(node for node in metric_nodes if node["detail"].get("evidence_id") == "REG-OUT-OF-SCOPE")
    assert eligible["detail"]["source_reported_value"] == 100
    assert eligible["detail"]["source_reported_not_independently_verified"] is True
    assert eligible["detail"]["linkage_state"] == "EXACT_REGISTRY_OBJECT_LINKED"
    assert eligible["registry_object_id"] == "REG-001"
    assert excluded["detail"]["source_reported_value"] is None
    assert excluded["status"] == "REGISTRY_REFERENCE_NOT_IN_ELIGIBLE_SCOPE"
    assert graph["summary"]["source_metric_node_count"] == 2
    assert graph["summary"]["source_metric_registry_link_count"] == 1
    assert any(
        edge["source_node_id"] == eligible["node_id"]
        and edge["target_node_id"] == "REGISTRY:REG-002"
        and edge["relationship_type"] == "DERIVED_FROM"
        and edge["status"] == "EXACT_OBJECT_LINEAGE"
        for edge in graph["edges"]
    )
    assert any(
        edge["source_node_id"] == eligible["node_id"]
        and edge["status"] == "UNRESOLVED_CANDIDATE_NOT_ESTABLISHED"
        and (graph_node := next((node for node in graph["nodes"] if node["node_id"] == edge["target_node_id"]), {})).get("detail", {}).get("input_reference") == "UNKNOWN-INPUT-REF"
        for edge in graph["edges"]
    )
    assert payload["source_metric_inventory"]["contract_version"] == "TTL_SOURCE_METRIC_INVENTORY_V3"


def test_missing_snapshot_and_unmatched_metric_ids_are_not_fabricated() -> None:
    payload = _build("RISK", source_metric_inventory={"items": [
        {
            "native_key": "risk_model_open_findings",
            "source_system_id": "risk-provider",
            "source_reported_value": 3,
            "value_disclosed": True,
            "scope_eligible": True,
            "claim_disposition": "IN_SCOPE_UNMAPPED_SOURCE_METRIC",
            "mapping_status": "UNMAPPED",
            "input_references": [],
        },
    ]})
    graph = payload["relationship_dependencies"]["graph"]
    assert payload["composite_snapshot_id"] is None
    assert payload["snapshot_context"] == "SNAPSHOT_ID_NOT_SUPPLIED"
    assert graph["composite_snapshot_id"] is None
    assert not any(node["node_type"] == "ASSESSMENT_SNAPSHOT" for node in graph["nodes"])
    metric = next(node for node in graph["nodes"] if node["node_type"] == "SOURCE_METRIC")
    assert metric["status"] == "REGISTRY_REFERENCE_NOT_SUPPLIED"
    assert "registry_object_id" not in metric
    assert payload["revalidation"]["snapshot_comparison"]["state"] == "NO_COMPARABLE_PRIOR_SNAPSHOT_SUPPLIED"
