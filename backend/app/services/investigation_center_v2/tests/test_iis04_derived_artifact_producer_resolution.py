from __future__ import annotations

import json

import pytest

from app.services.investigation_center_v2.contracts.evidence import (
    EvidenceValidationError,
    normalize_derived_artifact_request,
)
from app.services.investigation_center_v2.services.evidence_coordination import (
    EvidenceCoordinationConflict,
    EvidenceCoordinationService,
)


class _MappingsResult:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return list(self.rows or [])

    def first(self):
        return (self.rows or [None])[0]


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return _MappingsResult(self.rows)


class _FakeDB:
    def __init__(self, responses):
        self.responses = list(responses)
        self.statements = []
        self.parameters = []

    def execute(self, statement, parameters=None):
        self.statements.append(str(statement))
        self.parameters.append(parameters or {})
        if not self.responses:
            raise AssertionError("Unexpected database execution")
        return _Result(self.responses.pop(0))


def _valid_payload(**overrides):
    payload = {
        "artifact_type": "RECONCILIATION_REPORT",
        "title": "Balance and position reconciliation evidence report",
        "producer": "Case Investigator",
        "producer_version": "workspace-membership-v4",
        "methodology_name": "Balance and Position Reconciliation",
        "methodology_version": "3",
        "producer_assignment_id": "iis-case-assignment-001",
        "producer_membership_version": 4,
        "methodology_source_workpaper_id": "iis-analysis-workpaper-001",
        "methodology_source_workpaper_hash": "b" * 64,
        "methodology_source_workplan_id": "iis-workplan-001",
        "methodology_source_workplan_version": 3,
        "methodology_source_workplan_hash": "a" * 64,
        "input_evidence_link_ids": ["iis-evidence-link-001"],
        "limitations": [],
        "access_policy": {"classification": "CONFIDENTIAL", "audience": [], "restrictions": []},
        "rationale": "Register an evidence-derived artifact for the approved case reconciliation work.",
        "idempotency_key": "iis-derived-request-key-001",
    }
    payload.update(overrides)
    return payload


def _workpaper_row(*, workpaper_id="workpaper-1", methodology_name="Balance and Position Reconciliation",
                   procedure_code="BALANCE_POSITION_RECONCILIATION", supported_artifact_types=None,
                   methodology_version=None, workpaper_hash="b" * 64, workplan_hash="a" * 64,
                   workplan_version=3):
    """Build a reviewed-workpaper row tied to an exact approved-workplan procedure."""
    supported = supported_artifact_types if supported_artifact_types is not None else ["RECONCILIATION_REPORT"]
    return {
        "workpaper_id": workpaper_id,
        "workplan_id": f"workplan-{workplan_version}",
        "workplan_version": workplan_version,
        "methodology_name": methodology_name,
        "methodology_version": methodology_version or f"WORKPLAN-{workplan_version}/{procedure_code}",
        "workpaper_hash": workpaper_hash,
        "workplan_hash": workplan_hash,
        "workplan_payload_json": json.dumps({
            "procedures": [{
                "procedure_code": procedure_code,
                "title": methodology_name,
                "supported_artifact_types": supported,
            }]
        }),
    }


def test_normalizer_preserves_authoritative_producer_and_reviewed_workpaper_provenance():
    normalized = normalize_derived_artifact_request(_valid_payload())
    assert normalized["producer_assignment_id"] == "iis-case-assignment-001"
    assert normalized["producer_membership_version"] == 4
    assert normalized["producer_version"] == "workspace-membership-v4"
    assert normalized["methodology_name"] == "Balance and Position Reconciliation"
    assert normalized["methodology_version"] == "3"
    assert normalized["methodology_source_workpaper_id"] == "iis-analysis-workpaper-001"
    assert normalized["methodology_source_workpaper_hash"] == "b" * 64
    assert normalized["methodology_source_workplan_id"] == "iis-workplan-001"
    assert normalized["methodology_source_workplan_version"] == 3
    assert normalized["methodology_source_workplan_hash"] == "a" * 64


def test_normalizer_rejects_partial_provenance_snapshot():
    with pytest.raises(EvidenceValidationError, match="provenance must be complete"):
        normalize_derived_artifact_request(_valid_payload(methodology_source_workpaper_hash=None))


def test_normalizer_rejects_non_sha256_workpaper_hash():
    with pytest.raises(EvidenceValidationError, match="SHA-256"):
        normalize_derived_artifact_request(_valid_payload(methodology_source_workpaper_hash="not-a-digest"))


def test_producer_context_is_case_scoped_and_requires_inputs_for_methodology_resolution():
    db = _FakeDB([[
        {"assignment_id": "assignment-1", "producer_name": "Investigator One",
         "role": "INVESTIGATOR", "clearance_level": "CONFIDENTIAL", "membership_version": 4},
        {"assignment_id": "assignment-invalid", "producer_name": "Invalid Member",
         "role": "OBSERVER", "clearance_level": "INTERNAL", "membership_version": 0},
    ]])
    service = EvidenceCoordinationService(db)
    context = service._load_derived_artifact_provenance_context(
        workspace_id=1,
        investigation_id="iis-case-001",
        case={"current_workplan_version": 3, "case_classification": "CONFIDENTIAL"},
        scope={"scope_version_id": "scope-2", "mandate_id": "mandate-1", "mandate_version": 2},
    )

    assert len(context["producers"]) == 1
    producer = context["producers"][0]
    assert producer["assignment_id"] == "assignment-1"
    assert producer["producer_name"] == "Investigator One"
    assert producer["producer_version"] == "workspace-membership-v4"
    assert context["methodology"] is None
    assert context["methodology_resolution"]["status"] == "INPUTS_REQUIRED"

    producer_sql = db.statements[0]
    assert "a.workspace_id=:workspace_id" in producer_sql
    assert "a.investigation_id=:investigation_id" in producer_sql
    assert "a.principal_type='INTERNAL_USER'" in producer_sql
    assert "workspace_memberships" in producer_sql
    assert "ttl_iis_case_conflicts_v2" in producer_sql
    assert "a.expires_at > NOW()" in producer_sql
    assert "CASE UPPER(a.clearance_level)" in producer_sql
    assert db.parameters[0]["case_classification"] == "CONFIDENTIAL"


def test_methodology_resolves_from_one_reviewed_workpaper_matching_every_selected_input():
    db = _FakeDB([
        [{"evidence_link_id": "link-1"}, {"evidence_link_id": "link-2"}],
        [_workpaper_row()]
    ])
    service = EvidenceCoordinationService(db)
    result, resolution = service._resolve_reviewed_workpaper_methodology(
        workspace_id=1, investigation_id="iis-case-001",
        case={"current_workplan_version": 3},
        scope={"scope_version_id": "scope-2", "mandate_id": "mandate-1", "mandate_version": 2},
        input_evidence_link_ids=["link-1", "link-2"], artifact_type="RECONCILIATION_REPORT", lock=True,
    )
    assert result["methodology_name"] == "Balance and Position Reconciliation"
    assert result["methodology_version"] == "WORKPLAN-3/BALANCE_POSITION_RECONCILIATION"
    assert result["procedure_code"] == "BALANCE_POSITION_RECONCILIATION"
    assert result["supported_artifact_type"] == "RECONCILIATION_REPORT"
    assert result["workpaper_id"] == "workpaper-1"
    assert result["workpaper_hash"] == "b" * 64
    assert result["workplan_id"] == "workplan-3"
    assert result["workplan_version"] == 3
    assert result["workplan_hash"] == "a" * 64
    assert resolution["status"] == "RESOLVED"
    assert "ttl_iis_evidence_links_v2" in db.statements[0]
    assert db.parameters[0]["input_link_ids"] == ["link-1", "link-2"]
    sql = db.statements[1]
    assert "ttl_iis_analysis_workpapers_v2" in sql
    assert "ttl_iis_analysis_input_refs_v2" in sql
    assert "w.status='REVIEWED'" in sql
    assert "w.reviewed_by_user_id IS NOT NULL" in sql
    assert "w.reviewed_at IS NOT NULL" in sql
    assert "reference_type='EVIDENCE_LINK'" in sql
    assert "FOR SHARE OF w, p" in sql
    assert json.loads(db.parameters[1]["input_link_ids"]) == ["link-1", "link-2"]


def test_methodology_resolution_fails_closed_when_no_reviewed_workpaper_matches():
    db = _FakeDB([[{"evidence_link_id": "link-1"}], []])
    service = EvidenceCoordinationService(db)
    result, resolution = service._resolve_reviewed_workpaper_methodology(
        workspace_id=1, investigation_id="iis-case-001",
        case={"current_workplan_version": 3},
        scope={"scope_version_id": "scope-2", "mandate_id": "mandate-1", "mandate_version": 2},
        input_evidence_link_ids=["link-1"], artifact_type="RECONCILIATION_REPORT", lock=False,
    )
    assert result is None
    assert resolution["status"] == "NO_REVIEWED_WORKPAPER_MATCH"
    assert "will not invent methodology metadata" in resolution["message"]


def test_methodology_resolution_fails_closed_when_reviewed_workpaper_match_is_ambiguous():
    ambiguous_rows = [
        _workpaper_row(workpaper_id="workpaper-1", methodology_name="Method A",
                       procedure_code="METHOD_A", workpaper_hash="b" * 64),
        _workpaper_row(workpaper_id="workpaper-2", methodology_name="Method B",
                       procedure_code="METHOD_B", workpaper_hash="c" * 64),
    ]
    # Both workpapers join to the same approved workplan record and therefore
    # must expose the same authoritative procedure collection.
    shared_workplan_payload = json.dumps({"procedures": [
        {"procedure_code": "METHOD_A", "title": "Method A",
         "supported_artifact_types": ["RECONCILIATION_REPORT"]},
        {"procedure_code": "METHOD_B", "title": "Method B",
         "supported_artifact_types": ["RECONCILIATION_REPORT"]},
    ]})
    for row in ambiguous_rows:
        row["workplan_payload_json"] = shared_workplan_payload
    db = _FakeDB([
        [{"evidence_link_id": "link-1"}, {"evidence_link_id": "link-2"}],
        ambiguous_rows,
    ])
    service = EvidenceCoordinationService(db)
    result, resolution = service._resolve_reviewed_workpaper_methodology(
        workspace_id=1, investigation_id="iis-case-001",
        case={"current_workplan_version": 3},
        scope={"scope_version_id": "scope-2", "mandate_id": "mandate-1", "mandate_version": 2},
        input_evidence_link_ids=["link-1"], artifact_type="RECONCILIATION_REPORT", lock=False,
    )
    assert result is None
    assert resolution["status"] == "AMBIGUOUS_REVIEWED_WORKPAPER_MATCH"


def test_methodology_resolution_fails_closed_when_procedure_does_not_support_artifact_type():
    db = _FakeDB([
        [{"evidence_link_id": "link-1"}],
        [_workpaper_row(supported_artifact_types=["EVIDENCE_BUNDLE"])],
    ])
    service = EvidenceCoordinationService(db)
    result, resolution = service._resolve_reviewed_workpaper_methodology(
        workspace_id=1, investigation_id="iis-case-001",
        case={"current_workplan_version": 3},
        scope={"scope_version_id": "scope-2", "mandate_id": "mandate-1", "mandate_version": 2},
        input_evidence_link_ids=["link-1"], artifact_type="RECONCILIATION_REPORT", lock=False,
    )
    assert result is None
    assert resolution["status"] == "WORKPAPER_PROCEDURE_DOES_NOT_SUPPORT_ARTIFACT_TYPE"


def test_methodology_resolution_requires_current_approved_workplan():
    db = _FakeDB([])
    service = EvidenceCoordinationService(db)
    result, resolution = service._resolve_reviewed_workpaper_methodology(
        workspace_id=1, investigation_id="iis-case-001",
        case={"current_workplan_version": None},
        scope={"scope_version_id": "scope-2", "mandate_id": "mandate-1", "mandate_version": 2},
        input_evidence_link_ids=["link-1"], artifact_type="RECONCILIATION_REPORT", lock=False,
    )
    assert result is None
    assert resolution["status"] == "NO_CURRENT_APPROVED_WORKPLAN"
    assert db.statements == []


def test_write_time_producer_revalidation_rejects_revoked_or_conflicted_assignment():
    db = _FakeDB([[]])
    service = EvidenceCoordinationService(db)
    with pytest.raises(EvidenceCoordinationConflict, match="no longer an active, unconflicted member"):
        service._resolve_derived_artifact_producer(
            workspace_id=1, investigation_id="iis-case-001", assignment_id="assignment-revoked",
            case_classification="CONFIDENTIAL",
        )
    sql = db.statements[0]
    assert "a.assignment_id=:assignment_id" in sql
    assert "FOR SHARE OF a, wm" in sql
    assert "ttl_iis_case_conflicts_v2" in sql
    assert "wm.membership_version" in sql
    assert "CASE UPPER(a.clearance_level)" in sql


def test_methodology_resolution_fails_closed_when_workpaper_methodology_is_incomplete():
    db = _FakeDB([
        [{"evidence_link_id": "link-1"}],
        [_workpaper_row(methodology_name="", procedure_code=("P" * 100))],
    ])
    service = EvidenceCoordinationService(db)
    result, resolution = service._resolve_reviewed_workpaper_methodology(
        workspace_id=1, investigation_id="iis-case-001",
        case={"current_workplan_version": 3},
        scope={"scope_version_id": "scope-2", "mandate_id": "mandate-1", "mandate_version": 2},
        input_evidence_link_ids=["link-1"], artifact_type="RECONCILIATION_REPORT", lock=False,
    )
    assert result is None
    assert resolution["status"] == "INCOMPLETE_WORKPAPER_METHODOLOGY"
    assert "cannot fabricate missing values" in resolution["message"]


def test_methodology_resolution_fails_closed_when_source_hash_is_invalid():
    db = _FakeDB([
        [{"evidence_link_id": "link-1"}],
        [_workpaper_row(workpaper_hash="invalid")],
    ])
    service = EvidenceCoordinationService(db)
    result, resolution = service._resolve_reviewed_workpaper_methodology(
        workspace_id=1, investigation_id="iis-case-001",
        case={"current_workplan_version": 3},
        scope={"scope_version_id": "scope-2", "mandate_id": "mandate-1", "mandate_version": 2},
        input_evidence_link_ids=["link-1"], artifact_type="RECONCILIATION_REPORT", lock=False,
    )
    assert result is None
    assert resolution["status"] == "INVALID_WORKPAPER_PROVENANCE_HASH"
    assert "valid SHA-256 digest" in resolution["message"]
