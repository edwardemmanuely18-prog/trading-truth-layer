"""Static/API contract tests for B4.3 Institutional Assurance Operations Batch 1."""
from __future__ import annotations

from fastapi import FastAPI

from app.api.routes.artifact_integrity_assurance_v2 import OpenAssuranceCaseRequest, router
from app.services.authorization_v2.route_coverage_validator import collect_fastapi_route_records
from app.services.authorization_v2.route_policy_registry import get_route_policy


def _mounted_records():
    app = FastAPI()
    app.include_router(router, prefix="/api")
    return collect_fastapi_route_records(app)


def test_assurance_operations_routes_are_mounted_and_policy_bound():
    records = {row["route_id"]: row for row in _mounted_records()}
    expected = {
        "GET|/api/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases|app.api.routes.artifact_integrity_assurance_v2.list_assurance_cases": "artifact_integrity.assurance.read",
        "POST|/api/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases|app.api.routes.artifact_integrity_assurance_v2.open_assurance_case_endpoint": "artifact_integrity.assurance.operate",
        "GET|/api/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases/{assurance_case_id}|app.api.routes.artifact_integrity_assurance_v2.get_assurance_case": "artifact_integrity.assurance.read",
    }
    for route_id, policy_id in expected.items():
        assert route_id in records
        dependency = "require_route_policy_" + policy_id.replace(".", "_")
        assert dependency in records[route_id]["dependency_names"]


def test_existing_evidence_registry_domain_policies_are_reused():
    read_policy = get_route_policy("artifact_integrity.assurance.read")
    operate_policy = get_route_policy("artifact_integrity.assurance.operate")
    assert read_policy.domain.value == "evidence_registry"
    assert read_policy.minimum_level.value == "read_only"
    assert operate_policy.domain.value == "evidence_registry"
    assert operate_policy.minimum_level.value == "operating"
    assert read_policy.elevated_action is None
    assert operate_policy.elevated_action is None


def test_open_case_payload_does_not_accept_actor_or_workspace_identity():
    assert set(OpenAssuranceCaseRequest.model_fields) == {
        "reconciliation_run_id",
        "idempotency_key",
    }


def test_assurance_list_and_detail_paths_are_workspace_scoped():
    paths = {row["path"] for row in _mounted_records()}
    assert "/api/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases" in paths
    assert "/api/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases/{assurance_case_id}" in paths
