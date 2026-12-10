from __future__ import annotations

from pathlib import Path
import ast

import pytest

from app.api.routes.ptl_entity_discovery_v2 import EntityDiscoveryDecisionCreate
from app.models.ptl_entity_discovery_v2 import (
    PTLEntityDiscoveryCandidateV2,
    PTLEntityDiscoveryDecisionV2,
    PTLEntitySourceIdentifierV2,
)
from app.services.public_trust_layer_v2.services.entity_discovery_reconciliation_service import (
    B3_1_DECISION_TYPES,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def test_b3_1_decision_types_are_identity_only_and_reuse_the_existing_ledger():
    assert B3_1_DECISION_TYPES == {
        "LINK_EXISTING_SUBJECT",
        "PROPOSE_SUBJECT_CREATION",
        "REJECT_CANDIDATE",
        "CONFIRM_SOURCE_IDENTIFIER",
        "REJECT_SOURCE_IDENTIFIER",
        "REQUEST_CANDIDATE_MERGE",
    }
    assert PTLEntityDiscoveryDecisionV2.__tablename__ == "ttl_ptl_entity_discovery_decisions_v2"
    assert PTLEntityDiscoveryCandidateV2.__tablename__ == "ttl_ptl_entity_discovery_candidates_v2"
    assert PTLEntitySourceIdentifierV2.__tablename__ == "ttl_ptl_entity_source_identifiers_v2"
    assert not {"updated_at", "updated_by_user_id"} & set(PTLEntityDiscoveryDecisionV2.__table__.columns.keys())


def test_link_existing_subject_requires_a_target_subject():
    with pytest.raises(ValueError):
        EntityDiscoveryDecisionCreate(
            decision_id="11111111-1111-4111-8111-111111111111",
            expected_candidate_version=1,
            decision_type="LINK_EXISTING_SUBJECT",
            rationale="Link after reviewing the source evidence.",
        )


def test_candidate_merge_requires_a_distinct_target_and_expected_target_version():
    candidate_id = "11111111-1111-4111-8111-111111111111"
    with pytest.raises(ValueError):
        EntityDiscoveryDecisionCreate(
            decision_id="22222222-2222-4222-8222-222222222222",
            expected_candidate_version=1,
            decision_type="REQUEST_CANDIDATE_MERGE",
            rationale="Request a reviewer comparison between records.",
            target_candidate_id=candidate_id,
        )


def test_relationship_decisions_are_reserved_for_b3_2():
    with pytest.raises(ValueError):
        EntityDiscoveryDecisionCreate(
            decision_id="11111111-1111-4111-8111-111111111111",
            expected_candidate_version=1,
            decision_type="ACCEPT_SOURCE_RELATIONSHIP",
            rationale="This is a B3.2 relationship decision.",
        )


def test_b3_1_service_locks_candidates_checks_versions_and_uses_decision_uuid_idempotency():
    service_path = BACKEND_ROOT / "app/services/public_trust_layer_v2/services/entity_discovery_reconciliation_service.py"
    source = service_path.read_text(encoding="utf-8")
    assert ".with_for_update()" in source
    assert "expected_candidate_version" in source
    assert "expected_target_candidate_version" in source
    assert "_b3_1_request_sha256" in source
    assert "db.commit()" in source
    assert "db.rollback()" in source
    assert "PTLEntityDiscoveryDecisionV2(" in source
    # B3.1 never updates or creates a canonical PTL relationship.
    assert "PTLSubjectRelationshipV2" not in source
    assert "PTLSubjectRelationshipV2(" not in source


def test_b3_1_routes_use_existing_ptl_read_and_elevated_approve_write_policies():
    route_path = BACKEND_ROOT / "app/api/routes/ptl_entity_discovery_v2.py"
    tree = ast.parse(route_path.read_text(encoding="utf-8"), filename=str(route_path))
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    read = functions["get_ptl_entity_discovery_candidate_decisions"]
    write = functions["post_ptl_entity_discovery_candidate_decision"]
    def policy_ids_from_parameter_defaults(function):
        policy_ids = []
        defaults = [*function.args.defaults, *[item for item in function.args.kw_defaults if item is not None]]
        for default in defaults:
            for node in ast.walk(default):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                    continue
                if node.func.id != "Depends" or len(node.args) != 1:
                    continue
                dependency = node.args[0]
                if (
                    isinstance(dependency, ast.Call)
                    and isinstance(dependency.func, ast.Name)
                    and dependency.func.id == "require_route_policy"
                    and len(dependency.args) == 1
                    and isinstance(dependency.args[0], ast.Constant)
                    and isinstance(dependency.args[0].value, str)
                ):
                    policy_ids.append(dependency.args[0].value)
        return policy_ids

    assert policy_ids_from_parameter_defaults(read) == ["ptl.entity_discovery.candidates.read"]
    assert policy_ids_from_parameter_defaults(write) == ["ptl.entity_discovery.decisions.submit"]

    def dependency_names_from_parameter_defaults(function):
        defaults = [*function.args.defaults, *[item for item in function.args.kw_defaults if item is not None]]
        return {
            node.id
            for default in defaults
            for node in ast.walk(default)
            if isinstance(node, ast.Name)
        }

    read_names = dependency_names_from_parameter_defaults(read)
    write_names = dependency_names_from_parameter_defaults(write)
    assert "_PTL_PROFILE_PAGE" in read_names and "_PTL_IEC_PROFILE_READ" not in read_names
    assert "_PTL_PROFILE_PAGE" in write_names and "_PTL_IEC_PROFILE_READ" not in write_names
