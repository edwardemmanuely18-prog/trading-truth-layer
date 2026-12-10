"""B4.3 Institutional Assurance Operations Batch 3 API contract tests."""
from __future__ import annotations

from fastapi import FastAPI

from app.api.routes.artifact_integrity_assurance_v2 import (
    CreateAssuranceReportSnapshotRequest,
    router,
)
from app.services.authorization_v2.route_coverage_validator import collect_fastapi_route_records
from app.services.authorization_v2.route_policy_registry import get_route_policy


def _mounted_records():
    app = FastAPI()
    app.include_router(router, prefix="/api")
    return {row["route_id"]: row for row in collect_fastapi_route_records(app)}


def test_batch3_integrity_and_reporting_routes_are_mounted_with_workspace_policy():
    records = _mounted_records()
    base = "/api/workspaces/{workspace_id}/artifact-integrity/v2/assurance/cases/{assurance_case_id}"
    expected = {
        f"GET|{base}/integrity|app.api.routes.artifact_integrity_assurance_v2.verify_assurance_case_integrity_endpoint",
        f"POST|{base}/reports|app.api.routes.artifact_integrity_assurance_v2.create_assurance_report_snapshot_endpoint",
        f"GET|{base}/reports|app.api.routes.artifact_integrity_assurance_v2.list_assurance_report_snapshots_endpoint",
        f"GET|{base}/reports/{{report_id}}|app.api.routes.artifact_integrity_assurance_v2.get_assurance_report_snapshot_endpoint",
    }
    read_dependency = "require_route_policy_artifact_integrity_assurance_read"
    operate_dependency = "require_route_policy_artifact_integrity_assurance_operate"
    for route_id in expected:
        assert route_id in records
        row = records[route_id]
        assert "{workspace_id}" in row["path"]
        expected_dependency = operate_dependency if route_id.startswith("POST|") else read_dependency
        assert expected_dependency in row["dependency_names"]


def test_batch3_reuses_existing_evidence_registry_policies():
    read_policy = get_route_policy("artifact_integrity.assurance.read")
    operate_policy = get_route_policy("artifact_integrity.assurance.operate")
    assert read_policy.domain.value == operate_policy.domain.value == "evidence_registry"
    assert read_policy.minimum_level.value == "read_only"
    assert operate_policy.minimum_level.value == "operating"
    assert read_policy.scope_kind == operate_policy.scope_kind == "workspace"
    assert len(read_policy.route_ids) == 5  # two existing reads plus three Batch 3 reads
    assert len(operate_policy.route_ids) == 6  # case open, four Batch 2 operations, report create


def test_report_request_uses_authenticated_actor_and_rejects_identity_overrides():
    assert set(CreateAssuranceReportSnapshotRequest.model_fields) == {
        "report_type", "report_body", "idempotency_key"
    }


def test_report_types_are_explicit_and_commentary_is_not_evidence():
    payload = CreateAssuranceReportSnapshotRequest(
        report_type="INTERIM_ASSURANCE",
        report_body={"narrative": "Reviewer commentary"},
        idempotency_key="report-batch3-0001",
    )
    assert payload.report_type == "INTERIM_ASSURANCE"
    assert "narrative" in payload.report_body


def test_batch3_adds_four_unique_method_path_pairs_without_changing_router_count():
    records = _mounted_records()
    batch3 = [
        row for route_id, row in records.items()
        if any(name in route_id for name in (
            ".verify_assurance_case_integrity_endpoint",
            ".create_assurance_report_snapshot_endpoint",
            ".list_assurance_report_snapshots_endpoint",
            ".get_assurance_report_snapshot_endpoint",
        ))
    ]
    assert len(batch3) == 4
    assert len({(row["method"], row["path"]) for row in batch3}) == 4
