"""B4.3 Institutional Assurance Operations Batch 2 API contract tests."""
from __future__ import annotations

from fastapi import FastAPI

from app.api.routes.artifact_integrity_assurance_v2 import (
    CloseAssuranceCaseRequest,
    DecideAssuranceDispositionRequest,
    ProposeAssuranceDispositionRequest,
    SubmitAssuranceReviewRequest,
    router,
)
from app.services.authorization_v2.route_coverage_validator import collect_fastapi_route_records
from app.services.authorization_v2.route_policy_registry import get_route_policy


def _mounted_records():
    app = FastAPI()
    app.include_router(router, prefix="/api")
    return {row["route_id"]: row for row in collect_fastapi_route_records(app)}


def test_batch2_operations_are_mounted_and_bound_to_existing_operating_policy():
    records = _mounted_records()
    base = "/api/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases/{assurance_case_id}"
    expected = {
        f"POST|{base}/reviews|app.api.routes.artifact_integrity_assurance_v2.submit_assurance_review_endpoint",
        f"POST|{base}/dispositions|app.api.routes.artifact_integrity_assurance_v2.propose_assurance_disposition_endpoint",
        f"POST|{base}/dispositions/{{proposal_event_id}}/decision|app.api.routes.artifact_integrity_assurance_v2.decide_assurance_disposition_endpoint",
        f"POST|{base}/close|app.api.routes.artifact_integrity_assurance_v2.close_assurance_case_endpoint",
    }
    dependency = "require_route_policy_artifact_integrity_assurance_operate"
    for route_id in expected:
        assert route_id in records
        assert dependency in records[route_id]["dependency_names"]


def test_batch2_reuses_existing_evidence_registry_operating_policy():
    policy = get_route_policy("artifact_integrity.assurance.operate")
    assert policy.domain.value == "evidence_registry"
    assert policy.minimum_level.value == "operating"
    assert policy.scope_kind == "workspace"
    assert policy.elevated_action is None
    assert len(policy.route_ids) == 6  # case-open, four Batch 2 operations, and Batch 3 report creation


def test_review_request_does_not_accept_actor_or_workspace_identity():
    assert set(SubmitAssuranceReviewRequest.model_fields) == {
        "decision", "rationale", "assessment", "idempotency_key"
    }


def test_proposal_request_does_not_accept_actor_or_workspace_identity():
    assert set(ProposeAssuranceDispositionRequest.model_fields) == {
        "finding_id", "disposition_code", "rationale", "idempotency_key"
    }


def test_decision_request_does_not_accept_approver_identity():
    assert set(DecideAssuranceDispositionRequest.model_fields) == {
        "decision", "rationale", "idempotency_key"
    }


def test_close_request_does_not_accept_actor_or_workspace_identity():
    assert set(CloseAssuranceCaseRequest.model_fields) == {
        "outcome", "rationale", "idempotency_key"
    }


def test_all_batch2_routes_are_workspace_scoped_and_use_authenticated_actor():
    records = _mounted_records()
    batch2 = [
        row for route_id, row in records.items()
        if ".submit_assurance_review_endpoint" in route_id
        or ".propose_assurance_disposition_endpoint" in route_id
        or ".decide_assurance_disposition_endpoint" in route_id
        or ".close_assurance_case_endpoint" in route_id
    ]
    assert len(batch2) == 4
    assert all("{workspace_id}" in row["path"] for row in batch2)
    assert all("require_route_policy_artifact_integrity_assurance_operate" in row["dependency_names"] for row in batch2)
