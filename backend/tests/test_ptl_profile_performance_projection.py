from __future__ import annotations

import inspect
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.api.routes import institutional_profile_intelligence_v2 as intelligence_route
from app.api.routes import public_trust_layer_v2 as ptl_route
from app.models.evidence_registry import EvidenceRegistryModel
from app.services.public_trust_layer_v2.services import profile_service


def test_institutional_evidence_filter_is_workspace_scoped_and_exact_for_all_populated_markers():
    predicates = intelligence_route._institutional_evidence_predicates(
        workspace_id=41,
        profile_id="iec-profile-41",
        connection_ids={"connection-1", "connection-2"},
        node_ids={"node-1"},
        psc_ids={"psc-1"},
    )
    statement = select(EvidenceRegistryModel.canonical_evidence_id).where(*predicates)
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = str(compiled).lower()
    bound_strings = set()
    for value in compiled.params.values():
        if isinstance(value, str):
            bound_strings.add(value.lower())
        elif isinstance(value, (list, tuple, set)):
            bound_strings.update(str(item).lower() for item in value if isinstance(item, str))

    # SQLAlchemy binds JSON ->> keys as parameters; they are not necessarily
    # rendered as SQL literals in str(compiled). Assert both the SQL shape and
    # the actual bound marker/value set so the test checks executable semantics.
    assert "v2_evidence_registry.workspace_id" in sql
    assert "->>" in sql
    assert {
        "institutional_profile_id",
        "institutional_source_connection_id",
        "source_node_id",
        "psc_id",
        "provider_source_context_id",
    }.issubset(bound_strings)
    assert {"iec-profile-41", "connection-1", "connection-2", "node-1", "psc-1"}.issubset(bound_strings)
    assert " or " in sql
    assert " and " in sql


def test_institutional_evidence_filter_rejects_populated_markers_when_topology_has_no_matching_ids():
    predicates = intelligence_route._institutional_evidence_predicates(
        workspace_id=41,
        profile_id="iec-profile-41",
        connection_ids=set(),
        node_ids=set(),
        psc_ids=set(),
    )
    statement = select(EvidenceRegistryModel.canonical_evidence_id).where(*predicates)
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = str(compiled).lower()
    bound_strings = set()
    for value in compiled.params.values():
        if isinstance(value, str):
            bound_strings.add(value.lower())
        elif isinstance(value, (list, tuple, set)):
            bound_strings.update(str(item).lower() for item in value if isinstance(item, str))

    # The marker names are JSON-path bind parameters. With no topology IDs,
    # each non-profile identity marker must be SQL-NULL constrained; the
    # profile marker remains the only accepted positive lineage path.
    assert {
        "institutional_profile_id",
        "institutional_source_connection_id",
        "source_node_id",
        "psc_id",
        "provider_source_context_id",
    }.issubset(bound_strings)
    assert "is null" in sql
    assert "iec-profile-41" in bound_strings
    assert not any(value.startswith("connection-") for value in bound_strings)
    assert not any(value.startswith("node-") for value in bound_strings)
    assert "psc-1" not in bound_strings


def test_evidence_projection_uses_grouped_aggregates_and_a_six_record_scalar_sample():
    source = inspect.getsourcefile(intelligence_route)
    assert source is not None
    module_source = __import__("pathlib").Path(source).read_text(encoding="utf-8")

    endpoint_start = module_source.index("def get_institutional_subject_evidence(")
    endpoint_end = module_source.index('@router.get("/claims")', endpoint_start)
    endpoint_source = module_source[endpoint_start:endpoint_end]
    assert "_INSTITUTIONAL_EVIDENCE_SAMPLE_LIMIT = 6" in module_source
    assert ".group_by(" in endpoint_source
    assert "func.count(EvidenceRegistryModel.canonical_evidence_id)" in endpoint_source
    assert ".limit(_INSTITUTIONAL_EVIDENCE_SAMPLE_LIMIT)" in endpoint_source
    assert '"distributions"' in endpoint_source
    assert '"DATABASE_FILTERED_EXACT_MATCH"' in endpoint_source
    assert "EvidenceRegistryModel.canonical_payload" not in endpoint_source
    assert "EvidenceRegistryModel.provenance_payload" not in endpoint_source


def test_relationship_graph_is_workspace_scoped_two_hop_and_hard_bounded():
    source_path = inspect.getsourcefile(profile_service)
    assert source_path is not None
    source = __import__("pathlib").Path(source_path).read_text(encoding="utf-8")
    graph_start = source.index("def get_relationship_graph(")
    graph_end = source.index("@ptl_operation_entitlement_pending", graph_start)
    graph_source = source[graph_start:graph_end]
    managed_funds_source = graph_source.split("managed_fund_ids = (", 1)[1].split(").subquery()", 1)[0]

    assert "PTLSubjectRelationshipV2.workspace_id == workspace_id" in graph_source
    assert 'PTLSubjectRelationshipV2.relationship_type == "INSTITUTION_MANAGES_FUND"' in managed_funds_source
    assert 'PTLSubjectRelationshipV2.relationship_type == "FUND_HAS_STRATEGY"' in graph_source
    assert "source_subject_id.in_(managed_fund_ids)" in graph_source
    assert ".limit(edge_limit + 1).all()" in graph_source
    assert "edge_limit > 500" in graph_source
    assert "PTLSubjectV2.workspace_id == workspace_id" in graph_source


def test_relationship_route_preserves_legacy_response_and_offers_bounded_graph_mode(monkeypatch):
    subject_id = UUID("00000000-0000-0000-0000-000000000123")
    calls = []

    def fake_graph(db, *, workspace_id, subject_id):
        calls.append((workspace_id, subject_id))
        return {"workspace_id": workspace_id, "subject_id": str(subject_id), "items": [], "subjects": [], "scan": {}}

    def fake_list(db, *, workspace_id, subject_id):
        calls.append(("legacy", workspace_id, subject_id))
        return [{"relationship_id": "legacy-edge"}]

    monkeypatch.setattr(ptl_route, "get_relationship_graph", fake_graph)
    monkeypatch.setattr(ptl_route, "list_relationships", fake_list)

    legacy = ptl_route.get_ptl_relationships(
        workspace_id=41,
        subject_id=subject_id,
        db=object(),
        access=object(),
        commercial_entitlement_access_1=object(),
    )
    assert legacy == {"items": [{"relationship_id": "legacy-edge"}]}

    graph = ptl_route.get_ptl_relationships(
        workspace_id=41,
        subject_id=subject_id,
        include_related_subjects=True,
        db=object(),
        access=object(),
        commercial_entitlement_access_1=object(),
    )

    assert graph["workspace_id"] == 41
    assert calls == [("legacy", 41, subject_id), (41, subject_id)]


def test_direct_subject_endpoint_already_embeds_profile_configuration():
    source = inspect.getsource(ptl_route.get_ptl_subject)
    service_path = inspect.getsourcefile(profile_service)
    assert service_path is not None
    service_source = __import__("pathlib").Path(service_path).read_text(encoding="utf-8")

    assert "get_subject(db, workspace_id=workspace_id, subject_id=subject_id)" in source
    assert 'result["profile_configuration"]' in service_source
    assert "PTLProfileConfigurationV2" in service_source
