from __future__ import annotations

from types import SimpleNamespace

from app.services.claim_operations_v2.claim_intelligence_contract import (
    AnalyticalInterpretation,
    ClaimIntent,
    DecisionDimensionSpec,
)
from app.services.claim_operations_v2.claim_evidence_intelligence import build_claim_evidence_intelligence
from app.services.claim_operations_v2.claim_intelligence_engine import ClaimIntelligenceEngine
from app.services.claim_operations_v2.claim_intelligence_rules import ClaimIntelligenceRules


def test_analytics_projection_separates_engine_outputs_from_source_submitted_observations() -> None:
    interpretations = (
        AnalyticalInterpretation(
            metric="identity_evidence_coverage",
            title="Identity Evidence Coverage",
            state="COMPUTED",
            value=0.5,
            unit="RATIO",
            source="DAS",
            provenance_type="ENGINE_OUTPUT",
            owner_system="DAS",
            methodology="governed coverage calculation",
            methodology_version="3",
            decision_dimensions=("ENTITY_IDENTITY",),
        ),
        AnalyticalInterpretation(
            metric="source_metric::account_count::CE-001",
            title="Account Count",
            state="SOURCE_REPORTED",
            value=3,
            unit="COUNT",
            source="IEC_SOURCE_REPORTED",
            provenance_type="SOURCE_SUBMITTED",
            owner_system="IEC",
            source_evidence_refs=("CE-001",),
            independently_verified=False,
            decision_dimensions=("ENTITY_IDENTITY",),
        ),
        AnalyticalInterpretation(
            metric="legacy_unknown_metric",
            title="Legacy Unknown Metric",
            state="UNAVAILABLE",
            source="LEGACY_ADAPTER",
            provenance_type="UNCLASSIFIED",
        ),
    )
    analytics = SimpleNamespace(
        domain_output_count=9,
        domain_computed_count=2,
        domain_output_states={"computed_a": "COMPUTED", "computed_b": "COMPUTED", "missing": "UNAVAILABLE"},
        source_metric_inventory={
            "summary": {
                "source_metric_records": 4,
                "eligible_supporting": 2,
                "unmapped_candidates": 1,
                "mapped_but_excluded": 1,
            },
            "items": [
                {
                    "native_key": "account_count",
                    "label": "Account Count",
                    "claim_disposition": "ELIGIBLE_SUPPORTING",
                    "value_disclosed": True,
                    "source_reported_value": 3,
                    "source_reported_unit": "count",
                    "source_system_id": "meridian-crown-identity-api",
                    "evidence_id": "CE-001",
                    "period_start": "2026-10-21T04:00:00Z",
                    "period_end": "2026-10-21T05:00:00Z",
                    "period_semantics": "INTERVAL",
                    "methodology_name": "source count",
                    "methodology_version": "1",
                },
                {
                    "native_key": "account_count",
                    "label": "Account Count Other Environment",
                    "claim_disposition": "ELIGIBLE_SUPPORTING",
                    "value_disclosed": True,
                    "source_reported_value": 4,
                    "source_reported_unit": "count",
                    "source_system_id": "meridian-crown-identity-api",
                    "evidence_id": "CE-002",
                },
                {
                    "native_key": "screening_count",
                    "label": "Screening Count Candidate",
                    "claim_disposition": "UNMAPPED_CANDIDATE",
                    "value_disclosed": True,
                    "source_reported_value": 0,
                    "evidence_id": "CE-003",
                },
                {
                    "native_key": "excluded_count",
                    "label": "Excluded Count",
                    "claim_disposition": "MAPPED_BUT_EXCLUDED",
                    "value_disclosed": True,
                    "source_reported_value": 99,
                    "evidence_id": "CE-004",
                },
            ],
        },
        population_context={"period_start": "2026-10-01", "period_end": "2026-10-31"},
    )

    projection = ClaimIntelligenceEngine._analytics_intelligence_projection(
        analytics=analytics,
        analytical_interpretations=interpretations,
        claim_id=50,
        version_number=1,
        claim_type="IDENTITY",
        snapshot_id="ucs-v2:50:1:registry-workspace-1:claim-50:type-IDENTITY",
    )

    assert projection["claim_context"]["snapshot_id"] == "ucs-v2:50:1:registry-workspace-1:claim-50:type-IDENTITY"
    assert projection["counts"]["declared_domain_outputs"] == 9
    assert projection["counts"]["computed_domain_outputs"] == 2
    assert [row["metric"] for row in projection["engine_outputs"]] == ["identity_evidence_coverage"]
    assert len(projection["source_submitted_observations"]) == 2
    assert all(row["provenance_type"] == "SOURCE_SUBMITTED" for row in projection["source_submitted_observations"])
    assert projection["source_submitted_observations"][0]["source_evidence_refs"] == ["CE-001"]
    assert projection["source_submitted_observations"][0]["independently_verified"] is None
    assert projection["source_submitted_observations"][0]["verification_state"] == "NOT_ESTABLISHED"
    assert projection["counts"]["source_metric_unmapped_candidates"] == 1
    assert len(projection["unclassified_interpretations"]) == 1
    assert all(row["metric"] != "screening_count" for row in projection["source_submitted_observations"])


def test_decision_projection_exposes_class_gaps_and_provenance_of_analytical_inputs() -> None:
    dimension = {
        "dimension": "ENTITY_IDENTITY",
        "title": "Entity identity",
        "state": "SUPPORTED_WITH_LIMITATIONS",
        "decision_impact": "MATERIAL",
        "reliance_impact": "CONSTRAINED",
        "materiality": "HIGH",
        "interpretation": "Identity support remains bounded by evidence coverage.",
        "evidence_refs": ["USER"],
        "observed_evidence_refs": ["USER"],
        "eligible_evidence_refs": ["USER"],
        "excluded_evidence_refs": [],
        "observed_evidence_class_counts": {"USER": 1, "ACCOUNT": 0, "BROKER": 0},
        "eligible_evidence_class_counts": {"USER": 1, "ACCOUNT": 0, "BROKER": 0},
        "evidence_eligibility_state": "ESTABLISHED",
        "expected_evidence_refs": ["USER", "ACCOUNT", "BROKER"],
        "analytic_refs": ["identity_evidence_coverage"],
        "limitations": ["ACCOUNT and BROKER classes are not represented."],
        "recommendation": "Acquire and map the missing account and broker evidence.",
    }
    analytics = [
        {
            "metric": "identity_evidence_coverage",
            "title": "Identity Evidence Coverage",
            "state": "COMPUTED",
            "value": 0.3333,
            "unit": "RATIO",
            "source": "DAS",
            "owner_system": "DAS",
            "provenance_type": "ENGINE_OUTPUT",
            "source_evidence_refs": [],
            "measurement_period": {"start": "2026-10-01", "end": "2026-10-31"},
            "methodology": "governed coverage calculation",
            "methodology_version": "3",
            "independently_verified": None,
            "decision_dimensions": ["ENTITY_IDENTITY"],
            "interpretation": "One of three expected classes is represented.",
            "limitations": ["Class representation does not prove sufficiency."],
        }
    ]

    projection = ClaimIntelligenceEngine._decision_model_projection(
        dimensions=[dimension], analytical_interpretations=analytics
    )
    result = projection["dimensions"][0]

    assert projection["dimension_count"] == 1
    assert projection["limited_count"] == 1
    assert result["missing_evidence_refs"] == ["ACCOUNT", "BROKER"]
    assert result["evidence_coverage"]["expected_class_count"] == 3
    assert result["evidence_coverage"]["observed_expected_class_count"] == 1
    assert result["evidence_coverage"]["ratio"] == 1 / 3
    assert result["analytical_inputs"][0]["provenance_type"] == "ENGINE_OUTPUT"
    assert result["analytical_inputs"][0]["owner_system"] == "DAS"
    assert "recalculate" not in result["analytical_inputs"][0]["interpretation"].lower()


def _identity_intent() -> ClaimIntent:
    return ClaimIntent(
        claim_name="Identity assessment",
        claim_type="IDENTITY",
        institutional_question="Is the institution's identity representation supported?",
        purpose="Identity due diligence",
        decision_supported="Identity assurance",
        business_context=None,
        intended_consumers=("Allocator", "Risk officer"),
        reliance_class="LIMITED",
        reliance_limitations=(),
        permitted_use=("Due diligence",),
        scope={"period_start": "2026-10-01", "period_end": "2026-10-31"},
        scope_summary="1-31 October 2026",
        restrictions=(),
        materiality_level="HIGH",
        materiality_dimensions=("ENTITY_IDENTITY",),
        freshness_policy={},
    )


def test_observed_evidence_never_becomes_support_when_eligibility_breakdown_is_unknown() -> None:
    spec = DecisionDimensionSpec(
        key="ENTITY_IDENTITY",
        title="Entity identity",
        evidence_types=("USER", "ACCOUNT"),
        core=True,
        requires_evidence=True,
        full_support_requires_verification=True,
        materiality_weight="HIGH",
    )
    evidence = SimpleNamespace(
        evidence_type_counts={"USER": 3},
        eligible_count=3,
        # Deliberately no eligible_evidence_type_counts: total eligibility
        # cannot determine which semantic class is eligible.
    )
    verification = SimpleNamespace(verification_state="VALIDATED", verification_band="GOOD")

    result = ClaimIntelligenceRules.assess_dimensions(
        intent=_identity_intent(),
        dimension_specs=(spec,),
        evidence=evidence,
        performance=None,
        analytics=None,
        verification=verification,
        reasoning=None,
        claim_id=50,
        version_number=1,
        profile_version="test-profile",
        generated_at="2026-10-24T10:00:00Z",
    )[0]

    assert result.evidence_refs == ("USER",)
    assert result.eligible_evidence_refs == ()
    assert result.evidence_eligibility_state == "NOT_ESTABLISHED"
    # The current rule explicitly returns NOT_SUPPORTED when class-level
    # eligibility is unknown; aggregate eligible_count must not be promoted
    # into decision support for a semantic evidence class.
    assert result.state == "NOT_SUPPORTED"
    assert any("raw class presence cannot establish decision support" in value for value in result.limitations)
    assert "ACCOUNT" in (result.recommendation or "")
    assert result.state != "SUPPORTED"


def test_observed_but_ineligible_required_class_constrains_decision_state() -> None:
    spec = DecisionDimensionSpec(
        key="ENTITY_IDENTITY",
        title="Entity identity",
        evidence_types=("USER", "ACCOUNT"),
        core=True,
        requires_evidence=True,
        full_support_requires_verification=True,
        materiality_weight="HIGH",
    )
    evidence = SimpleNamespace(
        evidence_type_counts={"USER": 3, "ACCOUNT": 2},
        eligible_evidence_type_counts={"USER": 3, "ACCOUNT": 0},
        eligible_count=3,
    )
    verification = SimpleNamespace(verification_state="VALIDATED", verification_band="GOOD")

    result = ClaimIntelligenceRules.assess_dimensions(
        intent=_identity_intent(),
        dimension_specs=(spec,),
        evidence=evidence,
        performance=None,
        analytics=None,
        verification=verification,
        reasoning=None,
        claim_id=50,
        version_number=1,
        profile_version="test-profile",
        generated_at="2026-10-24T10:00:00Z",
    )[0]

    assert result.observed_evidence_refs == ("USER", "ACCOUNT")
    assert result.eligible_evidence_refs == ("USER",)
    assert result.excluded_evidence_refs == ("ACCOUNT",)
    assert result.state == "SUPPORTED_WITH_LIMITATIONS"
    assert any("Observed but ineligible" in value or "observed but have no eligible" in value.lower() for value in result.limitations)
    assert "ACCOUNT" in (result.recommendation or "")


def test_legacy_analytic_term_match_is_a_candidate_not_full_support() -> None:
    spec = DecisionDimensionSpec(
        key="ENTITY_IDENTITY",
        title="Entity identity",
        evidence_types=("USER",),
        analytics_terms=("identity",),
        analytics_keys=(),
        core=True,
        requires_evidence=True,
        requires_analytics=True,
        full_support_requires_verification=True,
        materiality_weight="HIGH",
    )
    evidence = SimpleNamespace(
        evidence_type_counts={"USER": 1},
        eligible_evidence_type_counts={"USER": 1},
        eligible_count=1,
    )
    analytics = SimpleNamespace(
        domain_outputs={"identity_evidence_coverage": 0.5},
        domain_output_states={"identity_evidence_coverage": "COMPUTED"},
        domain_output_metadata={"identity_evidence_coverage": {"unit": "RATIO", "methodology": "governed coverage method"}},
    )
    verification = SimpleNamespace(verification_state="VALIDATED", verification_band="GOOD")

    interpretations = ClaimIntelligenceRules.build_analytical_interpretations(
        intent=_identity_intent(),
        profile=SimpleNamespace(claim_type="IDENTITY"),
        dimension_specs=(spec,),
        analytics=analytics,
        performance=None,
        evidence=evidence,
        claim_id=50,
        version_number=1,
        generated_at="2026-10-24T10:00:00Z",
    )
    result = ClaimIntelligenceRules.assess_dimensions(
        intent=_identity_intent(),
        dimension_specs=(spec,),
        evidence=evidence,
        performance=None,
        analytics=analytics,
        verification=verification,
        reasoning=None,
        claim_id=50,
        version_number=1,
        profile_version="test-profile",
        generated_at="2026-10-24T10:00:00Z",
    )[0]

    assert interpretations[0].decision_dimension_linkage["ENTITY_IDENTITY"] == "LEGACY_SEMANTIC_TERM_MATCH"
    assert result.analytic_link_basis == "LEGACY_SEMANTIC_TERM_MATCH"
    assert result.state == "SUPPORTED_WITH_LIMITATIONS"
    assert any("exact governed TPS/DAS output keys" in value for value in result.limitations) or any("legacy semantic-term matching" in value for value in result.limitations)


def test_relationship_projection_separates_explicit_bindings_candidates_and_source_context() -> None:
    dimension = SimpleNamespace(
        dimension="ENTITY_IDENTITY",
        title="Entity identity",
        state="SUPPORTED_WITH_LIMITATIONS",
        expected_evidence_refs=("USER", "ACCOUNT"),
        observed_evidence_refs=("USER", "ACCOUNT"),
        eligible_evidence_refs=("USER",),
        excluded_evidence_refs=("ACCOUNT",),
        evidence_eligibility_state="ESTABLISHED",
        observed_evidence_class_counts={"USER": 3, "ACCOUNT": 2},
        eligible_evidence_class_counts={"USER": 3, "ACCOUNT": 0},
        decision_impact="MATERIAL",
        reliance_impact="CONSTRAINED",
        materiality="HIGH",
        interpretation="Identity evidence is observed, but the account class is not eligible.",
        recommendation="Resolve account mapping and eligibility.",
        analytic_refs=("identity_evidence_coverage",),
        reasoning_refs=(),
        verification_refs=("TVS:VALIDATED",),
    )
    computed = AnalyticalInterpretation(
        metric="identity_evidence_coverage",
        title="Identity Evidence Coverage",
        state="COMPUTED",
        value=0.5,
        unit="RATIO",
        source="DAS",
        provenance_type="ENGINE_OUTPUT",
        owner_system="DAS",
        decision_dimensions=("ENTITY_IDENTITY",),
        decision_dimension_linkage={"ENTITY_IDENTITY": "EXPLICIT_PROFILE_METRIC_KEY"},
        evidence_refs=("USER", "ACCOUNT"),
        registry_evidence_refs=("REG-OBJECT-1",),
        methodology="governed coverage method",
    )
    candidate = AnalyticalInterpretation(
        metric="identity_legacy_metric",
        title="Identity Legacy Metric",
        state="COMPUTED",
        value=1,
        source="DAS",
        provenance_type="ENGINE_OUTPUT",
        owner_system="DAS",
        decision_dimensions=("ENTITY_IDENTITY",),
        decision_dimension_linkage={"ENTITY_IDENTITY": "LEGACY_SEMANTIC_TERM_MATCH"},
    )
    source_context = AnalyticalInterpretation(
        metric="source_metric::account_count::CE-001",
        title="Source Account Count",
        state="SOURCE_REPORTED",
        value=3,
        source="IEC_SOURCE_REPORTED",
        provenance_type="SOURCE_SUBMITTED",
        owner_system="IEC",
        source_evidence_refs=("CE-001",),
        decision_dimensions=("ENTITY_IDENTITY",),
        decision_dimension_linkage={"ENTITY_IDENTITY": "EXPLICIT_SOURCE_MAPPING"},
    )

    relationships = ClaimIntelligenceEngine._relationships(
        intent=_identity_intent(),
        dimensions=(dimension,),
        evidence=SimpleNamespace(evidence_type_counts={"USER": 3, "ACCOUNT": 2}),
        performance=SimpleNamespace(available=True, trade_count=3),
        analytics=SimpleNamespace(domain_output_states={"identity_evidence_coverage": "COMPUTED"}),
        reasoning=None,
        verification=SimpleNamespace(verification_state="VALIDATED", verification_band="GOOD"),
        analytical_interpretations=(computed, candidate, source_context),
        claim_id=50,
        version_number=1,
        generated_at="2026-10-24T10:00:00Z",
        observed_scope=SimpleNamespace(registry_evidence_ids=("REG-OBJECT-1",)),
    )

    groups = {str(edge.get("relationship_group")): [] for edge in relationships}
    for edge in relationships:
        groups.setdefault(str(edge.get("relationship_group")), []).append(edge)

    assert any(edge.get("relationship") == "INFORMS_DECISION_DIMENSION" and edge.get("state") == "ESTABLISHED" for edge in groups["ANALYTICAL_INPUT"])
    assert any(edge.get("relationship") == "CANDIDATE_ANALYTIC_ASSOCIATION" and edge.get("state") == "CANDIDATE" for edge in groups["ANALYTICAL_CANDIDATE"])
    assert any(edge.get("relationship") == "CONTEXT_FOR_DECISION_DIMENSION" and edge.get("state") == "SOURCE_REPORTED" for edge in groups["SOURCE_METRIC_CONTEXT"])
    assert not any(edge.get("target") in {"USER", "ACCOUNT"} for edge in relationships), "semantic class names must not masquerade as Registry object IDs"
    resolved_registry_reference = next(
        edge for edge in relationships
        if edge.get("relationship") == "DECLARED_INPUT_REFERENCE"
        and edge.get("source") == "ANALYTIC:identity_evidence_coverage"
        and edge.get("evidence_basis") == ("REG-OBJECT-1",)
    )
    assert resolved_registry_reference.get("target") == "REGISTRY:REG-OBJECT-1"
    assert resolved_registry_reference.get("state") == "ESTABLISHED"
    assert resolved_registry_reference.get("reference_resolution_state") == "EXACT_CANONICAL_REGISTRY_OBJECT_MATCHED_IN_ELIGIBLE_SCOPE"
    assert resolved_registry_reference.get("matched_registry_object_ids") == ("REG-OBJECT-1",)

    unresolved_source_reference = next(
        edge for edge in relationships
        if edge.get("relationship") == "DECLARES_SOURCE_EVIDENCE_REFERENCE"
        and edge.get("source") == "SOURCE_REFERENCE:CE-001"
    )
    assert unresolved_source_reference.get("state") == "CANDIDATE"
    assert unresolved_source_reference.get("reference_resolution_state") == "NO_EXACT_MATCH_IN_ELIGIBLE_SCOPE"
    assert unresolved_source_reference.get("matched_registry_object_ids") == ()


def test_source_submitted_reference_resolves_only_on_exact_eligible_registry_id_match() -> None:
    source_context = AnalyticalInterpretation(
        metric="source_metric::ownership_count::CE-002",
        title="Source Ownership Count",
        state="SOURCE_REPORTED",
        value=1,
        source="IEC_SOURCE_REPORTED",
        provenance_type="SOURCE_SUBMITTED",
        owner_system="IEC",
        source_evidence_refs=("CE-002", "CE-404"),
        decision_dimensions=(),
    )

    relationships = ClaimIntelligenceEngine._relationships(
        intent=_identity_intent(),
        dimensions=(),
        evidence=SimpleNamespace(evidence_type_counts={}),
        performance=SimpleNamespace(available=False, trade_count=0),
        analytics=SimpleNamespace(domain_output_states={}),
        reasoning=None,
        verification=SimpleNamespace(verification_state="NOT_AVAILABLE", verification_band="NOT_AVAILABLE"),
        analytical_interpretations=(source_context,),
        claim_id=50,
        version_number=1,
        generated_at="2026-10-24T10:00:00Z",
        observed_scope=SimpleNamespace(registry_evidence_ids=("CE-002",)),
    )

    resolved = next(edge for edge in relationships if edge.get("source") == "SOURCE_REFERENCE:CE-002")
    unresolved = next(edge for edge in relationships if edge.get("source") == "SOURCE_REFERENCE:CE-404")

    assert resolved.get("state") == "OBSERVED"
    assert resolved.get("reference_resolution_state") == "EXACT_CANONICAL_REGISTRY_OBJECT_MATCHED_IN_ELIGIBLE_SCOPE"
    assert resolved.get("matched_registry_object_ids") == ("CE-002",)
    assert resolved.get("object_level_lineage_established") is True
    assert "does not independently establish source authority" in resolved.get("what_it_does_not_establish", "")

    assert unresolved.get("state") == "CANDIDATE"
    assert unresolved.get("reference_resolution_state") == "NO_EXACT_MATCH_IN_ELIGIBLE_SCOPE"
    assert unresolved.get("matched_registry_object_ids") == ()
    assert unresolved.get("object_level_lineage_established") is False
    assert "does not prove the record is absent or acquisition failed" in unresolved.get("what_it_does_not_establish", "")


def test_claim_relationship_graph_preserves_analytical_bindings_without_claiming_object_level_evidence() -> None:
    intent = SimpleNamespace(
        canonical_question="What is established about the entity identity?",
        institutional_question="What is established about the entity identity?",
        submitted_question=None,
        effective_decision_question="What is established about the entity identity?",
        question_alignment_state="CANONICAL_QUESTION_ONLY",
        authoring_contract_status="NOT_SUPPLIED",
        purpose="Identity due diligence",
        decision_supported="Identity assurance",
        business_context=None,
    )
    dimension_spec = DecisionDimensionSpec(
        key="ENTITY_IDENTITY",
        title="Entity identity",
        evidence_types=("USER",),
        analytics_keys=("identity_evidence_coverage",),
        core=True,
    )
    profile = SimpleNamespace(contract=SimpleNamespace(decision_dimensions=(dimension_spec,), relationship_families=()))
    relationships = (
        {
            "source": "ANALYTIC:identity_evidence_coverage",
            "source_label": "Identity Evidence Coverage",
            "relationship": "INFORMS_DECISION_DIMENSION",
            "relationship_label": "Computed output linked by explicit binding",
            "target": "DECISION:ENTITY_IDENTITY",
            "target_label": "Entity identity",
            "direction": "FORWARD",
            "state": "ESTABLISHED",
            "output_state": "COMPUTED",
            "relationship_group": "ANALYTICAL_INPUT",
            "basis": "EXPLICIT_PROFILE_METRIC_KEY",
            "association_basis": "EXPLICIT_PROFILE_METRIC_KEY",
            "basis_kind": "DIMENSION_LINKAGE_BASIS",
            "provenance_type": "ENGINE_OUTPUT",
            "owner_system": "DAS",
            "value": 0.5,
            "unit": "RATIO",
            "evidence_basis": ("REG-OBJ-1",),
            "what_it_establishes": "This computed output is explicitly bound to the identity dimension.",
            "what_it_does_not_establish": "The linkage alone does not prove evidence sufficiency.",
        },
        {
            "source": "ANALYTIC:identity_candidate_metric",
            "source_label": "Identity Candidate Metric",
            "relationship": "CANDIDATE_ANALYTIC_ASSOCIATION",
            "relationship_label": "Candidate analytical association",
            "target": "DECISION:ENTITY_IDENTITY",
            "target_label": "Entity identity",
            "state": "CANDIDATE",
            "output_state": "COMPUTED",
            "relationship_group": "ANALYTICAL_CANDIDATE",
            "association_basis": "LEGACY_SEMANTIC_TERM_MATCH",
            "basis_kind": "DIMENSION_LINKAGE_BASIS",
            "provenance_type": "ENGINE_OUTPUT",
            "owner_system": "DAS",
            "what_it_establishes": "A legacy term matched the metric name.",
            "what_it_does_not_establish": "This is not an established dependency.",
        },
        {
            "source": "ANALYTIC:source_metric::account_count::CE-001",
            "source_label": "Source Account Count",
            "relationship": "CONTEXT_FOR_DECISION_DIMENSION",
            "relationship_label": "Source observation context",
            "target": "DECISION:ENTITY_IDENTITY",
            "target_label": "Entity identity",
            "state": "SOURCE_REPORTED",
            "output_state": "SOURCE_REPORTED",
            "relationship_group": "SOURCE_METRIC_CONTEXT",
            "association_basis": "EXPLICIT_SOURCE_MAPPING",
            "basis_kind": "DIMENSION_LINKAGE_BASIS",
            "provenance_type": "SOURCE_SUBMITTED",
            "owner_system": "IEC",
            "what_it_establishes": "The source metric is mapped as context.",
            "what_it_does_not_establish": "It is not a computed output or independently verified fact.",
        },
        {
            "source": "CLAIM:50",
            "source_label": "Claim 50",
            "relationship": "ANALYZED_BY",
            "target": "DAS",
            "target_label": "Domain Analytics System",
            "relationship_group": "PROCESSING_LINEAGE",
            "state": "COMPUTED",
            "basis": "DAS_OUTPUT",
        },
        {
            "source": "CLAIM:50",
            "source_label": "Claim 50",
            "relationship": "ASSESSES_DECISION_DIMENSION",
            "target": "DECISION:ENTITY_IDENTITY",
            "target_label": "Entity identity",
            "relationship_group": "DECISION_ASSESSMENT",
            "basis_kind": "DECISION_DIMENSION_ASSESSMENT",
            "state": "SUPPORTED_WITH_LIMITATIONS",
        },
    )
    result = build_claim_evidence_intelligence(
        claim_type="IDENTITY",
        claim_id=50,
        version_number=1,
        intent=intent,
        profile=profile,
        dimensions=(),
        findings=(),
        strengths=(),
        limitations=(),
        observed_risks=(),
        observed_controls=(),
        recommendations=(),
        revalidation_implications=(),
        relationships=relationships,
        evidence=None,
        evidence_posture={"evidence_type_counts": {"USER": 1}},
        verification_posture={"state": "VALIDATED", "band": "GOOD"},
        reasoning_posture={"open_conflicts": 0},
        temporal_posture={"revalidation_required": False, "current_state": "NOT_MATERIALIZED", "reasons": []},
        temporal_state=None,
        trust_contribution={},
        declared_scope={},
        observed_scope=SimpleNamespace(registry_evidence_ids=("REG-OBJ-1",)),
        generated_at="2026-10-24T10:00:00Z",
        snapshot_id="snapshot-50-v1",
        source_metric_inventory={"items": []},
    )

    section = result["sections"]["relationship_dependencies"]
    items = section["items"]
    assert section["explicit_analytical_link_count"] == 1
    assert section["candidate_analytical_link_count"] == 1
    assert section["source_metric_context_link_count"] == 1
    assert section["unresolved_candidate_edge_count"] == 0
    assert any(item.get("relationship_evidence_state") == "EXPLICIT_PROFILE_ANALYTICAL_BINDING" for item in items)
    graph = section["graph"]
    assert any(edge.get("status") == "EXPLICIT_PROFILE_ANALYTIC_BINDING" for edge in graph["edges"])
    assert any(edge.get("status") == "CANDIDATE_NOT_ESTABLISHED" for edge in graph["edges"])
    input_edge = next(edge for edge in graph["edges"] if edge.get("status") == "DECLARED_INPUT_REFERENCE_MATCHED")
    assert input_edge["matched_registry_object_ids"] == ["REG-OBJ-1"]
    assert "not independently validated" in input_edge["qualification"].lower()
    assert graph["summary"]["declared_metric_input_reference_count"] == 1
    assert not any(edge.get("status") == "OBJECT_LEVEL_EVIDENCE_LINKED" and edge.get("relationship_type") == "INFORMS_REQUIREMENT" for edge in graph["edges"])


def test_metric_catalog_normalizes_explicit_measurement_period_bounds_for_tps_and_das() -> None:
    performance = SimpleNamespace(
        available=True,
        trade_count=12,
        derived_output_metadata={
            "trade_count": {
                "measurement_period_start": "2026-10-01",
                "measurement_period_end": "2026-10-31",
                "measurement_period_semantics": "TRADE_ACTIVITY_WINDOW",
            }
        },
    )
    analytics = SimpleNamespace(
        domain_outputs={"identity_evidence_coverage": 0.5},
        domain_output_states={"identity_evidence_coverage": "COMPUTED"},
        domain_output_metadata={
            "identity_evidence_coverage": {
                "period_start": "2026-10-05",
                "period_end": "2026-10-29",
                "period_semantics": "OBSERVATION_WINDOW",
            }
        },
    )

    catalog = ClaimIntelligenceRules._metric_catalog(performance, analytics)

    assert catalog["trade_count"]["measurement_period"] == {
        "start": "2026-10-01",
        "end": "2026-10-31",
        "semantics": "TRADE_ACTIVITY_WINDOW",
    }
    assert catalog["identity_evidence_coverage"]["measurement_period"] == {
        "start": "2026-10-05",
        "end": "2026-10-29",
        "semantics": "OBSERVATION_WINDOW",
    }


def test_metric_catalog_preserves_each_source_observation_and_calculation_ownership() -> None:
    performance = SimpleNamespace(
        available=True,
        trade_count=12,
        derived_output_metadata={
            "trade_count": {
                "unit": "COUNT",
                "measurement_period": {"start": "2026-10-01", "end": "2026-10-31"},
                "methodology": "TPS trade ledger aggregation",
                "methodology_version": "4",
            }
        },
    )
    analytics = SimpleNamespace(
        domain_outputs={"identity_evidence_coverage": 0.5},
        domain_output_states={"identity_evidence_coverage": "COMPUTED"},
        domain_output_metadata={"identity_evidence_coverage": {"display_unit": "RATIO", "methodology": "DAS coverage calculation"}},
        source_metric_inventory={
            "items": [
                {"native_key": "account_count", "label": "Account Count", "claim_disposition": "ELIGIBLE_SUPPORTING", "value_disclosed": True, "source_reported_value": 2, "evidence_id": "CE-A"},
                {"native_key": "account_count", "label": "Account Count", "claim_disposition": "ELIGIBLE_SUPPORTING", "value_disclosed": True, "source_reported_value": 3, "evidence_id": "CE-B"},
                {"native_key": "excluded_count", "claim_disposition": "MAPPED_BUT_EXCLUDED", "value_disclosed": True, "source_reported_value": 100, "evidence_id": "CE-X"},
            ]
        },
    )

    catalog = ClaimIntelligenceRules._metric_catalog(performance, analytics)

    assert catalog["trade_count"]["owner_system"] == "TPS"
    assert catalog["trade_count"]["provenance_type"] == "ENGINE_OUTPUT"
    assert catalog["trade_count"]["registry_evidence_refs"] == ()
    assert catalog["trade_count"]["source_evidence_refs"] == ()
    assert catalog["identity_evidence_coverage"]["owner_system"] == "DAS"
    assert catalog["identity_evidence_coverage"]["registry_evidence_refs"] == ()
    source_rows = [value for key, value in catalog.items() if key.startswith("source_metric::")]
    assert len(source_rows) == 2
    assert {tuple(row["source_evidence_refs"]) for row in source_rows} == {("CE-A",), ("CE-B",)}
    assert all(row["owner_system"] == "IEC" and row["provenance_type"] == "SOURCE_SUBMITTED" for row in source_rows)
    assert not any("CE-X" in row.get("source_evidence_refs", ()) for row in catalog.values())


def test_revalidation_plan_is_condition_based_and_never_asserts_trigger_occurrence() -> None:
    decision_model = {
        "dimensions": [
            {
                "dimension": "OWNERSHIP",
                "title": "Ownership and control",
                "state": "SUPPORTED_WITH_LIMITATIONS",
                "materiality": "HIGH",
                "decision_impact": "MATERIAL",
                "missing_evidence_refs": ["ACCOUNT", "AUTHENTICATION"],
                "evidence_coverage": {"expected_class_count": 3, "observed_expected_class_count": 1, "missing_class_count": 2},
                "analytical_inputs": [{"metric": "account_context", "provenance_type": "ENGINE_OUTPUT"}],
                "recommendation": "Review the account and authentication evidence.",
                "evidence_refs": ["USER"],
                "analytic_refs": ["account_context"],
                "verification_refs": ["TVS:CLAIM_SCOPED_VERIFICATION"],
            },
            {
                "dimension": "IDENTITY_CONTINUITY",
                "title": "Identity continuity",
                "state": "SUPPORTED",
                "materiality": "MODERATE",
                "missing_evidence_refs": [],
                "evidence_coverage": {"eligibility_state": "ESTABLISHED", "expected_class_count": 1, "observed_expected_class_count": 1, "eligible_expected_class_count": 1, "missing_class_count": 0},
                "observed_but_not_eligible_classes": [],
                "analytical_inputs": [],
                "limitations": [],
            },
        ]
    }
    plan = ClaimIntelligenceEngine._revalidation_plan_projection(
        decision_model=decision_model,
        snapshot_id="snapshot-50-v1",
        claim_id=50,
        version_number=1,
    )

    assert len(plan) == 1
    item = plan[0]
    assert item["affected_dimension"] == "OWNERSHIP"
    assert item["priority"] == "HIGH"
    assert item["missing_evidence_classes"] == ["ACCOUNT", "AUTHENTICATION"]
    assert item["trigger_state"] == "CONFIGURED_CONDITIONS_NOT_OBSERVED"
    assert any("Canonical Registry evidence of class ACCOUNT is acquired within claim scope" in value for value in item["trigger_conditions"])
    assert item["snapshot_id"] == "snapshot-50-v1"
    assert item["claim_id"] == 50 and item["version_number"] == 1


def test_unavailable_engine_output_preserves_method_and_prerequisite_diagnostics() -> None:
    spec = DecisionDimensionSpec(
        key="ENTITY_IDENTITY",
        title="Entity identity",
        evidence_types=("USER", "ACCOUNT"),
        analytics_keys=("identity_evidence_coverage",),
        core=True,
        requires_evidence=True,
        requires_analytics=True,
        full_support_requires_verification=True,
        materiality_weight="HIGH",
    )
    analytics = SimpleNamespace(
        domain_outputs={"identity_evidence_coverage": None},
        domain_output_states={"identity_evidence_coverage": "UNAVAILABLE"},
        domain_output_metadata={
            "identity_evidence_coverage": {
                "domain": "IDENTITY",
                "unit": "RATIO",
                "methodology": "governed class coverage",
                "methodology_version": "3.1",
                "calculation_version": "DAS-COVERAGE-3",
                "required_inputs": ["CLAIM_SCOPED_REGISTRY_EVIDENCE", "ELIGIBLE_EVIDENCE_BY_CLASS"],
                "missing_inputs": ["ELIGIBLE_EVIDENCE_BY_CLASS"],
                "limitations": ["The owning analytics snapshot did not provide eligible evidence counts by class."],
            }
        },
        source_metric_inventory={"items": []},
    )

    rows = ClaimIntelligenceRules.build_analytical_interpretations(
        intent=_identity_intent(),
        profile=SimpleNamespace(claim_type="IDENTITY"),
        dimension_specs=(spec,),
        analytics=analytics,
        performance=None,
        evidence=None,
        claim_id=50,
        version_number=1,
        generated_at="2026-10-24T10:00:00Z",
    )
    result = next(row for row in rows if row.metric == "identity_evidence_coverage")
    mapping = result.to_mapping()

    assert result.state == "UNAVAILABLE"
    assert result.output_domain == "IDENTITY"
    assert result.methodology == "governed class coverage"
    assert result.methodology_version == "3.1"
    assert result.calculation_version == "DAS-COVERAGE-3"
    assert result.required_inputs == ("CLAIM_SCOPED_REGISTRY_EVIDENCE", "ELIGIBLE_EVIDENCE_BY_CLASS")
    assert result.missing_inputs == ("ELIGIBLE_EVIDENCE_BY_CLASS",)
    assert "eligible evidence counts by class" in (result.state_reason or "").lower()
    assert mapping["required_inputs"] == ["CLAIM_SCOPED_REGISTRY_EVIDENCE", "ELIGIBLE_EVIDENCE_BY_CLASS"]
    assert mapping["missing_inputs"] == ["ELIGIBLE_EVIDENCE_BY_CLASS"]
    assert mapping["value"] is None, "Unavailable output must not become a synthetic zero."
