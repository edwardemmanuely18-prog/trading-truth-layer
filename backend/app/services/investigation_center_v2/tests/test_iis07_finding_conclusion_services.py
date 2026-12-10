from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.investigation_center_v2.services import findings_conclusions as module
from app.services.investigation_center_v2.repositories.finding_repository import FindingRepository
from app.services.investigation_center_v2.services.findings_conclusions import (
    FindingServiceConflict,
    FindingServiceValidationError,
    FindingsConclusionsService,
)


WORKSPACE_ID = 41
INVESTIGATION_ID = "iis-case-001"
SCOPE_ID = "scope-v3"
SCOPE_NUMBER = 3


def materiality(assessment_id: str = "mat-finding-001"):
    return {
        "assessment_id": assessment_id,
        "assessment_version": 1,
        "assessment": "MATERIAL",
        "scope_version_id": SCOPE_ID,
        "scope_version_number": SCOPE_NUMBER,
        "reason_codes": ["DECISION_IMPACT"],
        "rationale": "The issue may affect a decision within the approved investigation scope.",
        "policy_code": "IIS_MATERIALITY",
        "policy_version": "1.0",
        "assessed_at": "2026-11-10T12:30:00+03:00",
    }


def evidence_relationship(canonical_id: str = "ev-001"):
    return {
        "relationship_type": "SUPPORTS",
        "canonical_reference": {
            "domain": "EVIDENCE_REGISTRY",
            "object_type": "EVIDENCE_RECORD",
            "canonical_id": canonical_id,
            "version": "4",
            "snapshot_id": "registry-snapshot-4",
        },
        "rationale": "The exact registered evidence version is relevant to this finding.",
    }


def finding_payload(**overrides):
    value = {
        "finding_id": "finding-001",
        "finding_version": 1,
        "investigation_id": INVESTIGATION_ID,
        "scope_version_id": SCOPE_ID,
        "scope_version_number": SCOPE_NUMBER,
        "finding_type": "EVIDENCE_GAP",
        "title": "Evidence coverage is incomplete",
        "statement": "The available records do not establish complete coverage of the approved period.",
        "subject_reference": {"type": "INSTITUTION", "id": "subject-001"},
        "scope_statement": "The assessment is limited to the approved investigation period.",
        "criteria": ["Approved evidence coverage requirement"],
        "epistemic_support": "OBSERVED",
        "evidence_condition": "PARTIAL",
        "outcome": "PARTIALLY_ESTABLISHED",
        "workflow_status": "DRAFT",
        "materiality_assessment": materiality(),
        "evidence_relationships": [evidence_relationship()],
        "limitations": ["The available source collection is incomplete."],
        "unresolved_matters": ["Additional source records may change the assessment."],
        "claim_verification_reference": None,
        "idempotency_key": "finding-create-key-001",
    }
    value.update(overrides)
    return value


def conclusion_payload(**overrides):
    value = {
        "conclusion_id": "conclusion-001",
        "conclusion_version": 1,
        "investigation_id": INVESTIGATION_ID,
        "scope_version_id": SCOPE_ID,
        "scope_version_number": SCOPE_NUMBER,
        "title": "Investigation conclusion",
        "statement": "The investigation establishes only part of the matter within its approved scope.",
        "conclusion_basis": "The conclusion follows from the exact finding versions and their recorded limitations.",
        "finding_references": [{"finding_id": "finding-001", "finding_version": 1}],
        "outcome": "PARTIALLY_ESTABLISHED",
        "workflow_status": "DRAFT",
        "materiality_assessment": materiality("mat-conclusion-001"),
        "limitations": ["The assessment is confined to the approved scope."],
        "unresolved_matters": ["Further evidence may affect the conclusion."],
        "claim_verification_reference": None,
        "idempotency_key": "conclusion-create-key-001",
    }
    value.update(overrides)
    return value


class FakeDB:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class FakeAnalysisRepository:
    def __init__(self, *, case=None, scope=None, plan=None):
        self.case = case or {
            "workspace_id": WORKSPACE_ID,
            "investigation_id": INVESTIGATION_ID,
            "authority_status": "AUTHORIZED",
            "status": "ANALYSIS",
            "initiated_by_user_id": "initiator-001",
            "claim_id": None,
            "version_number": None,
            "composite_snapshot_id": None,
        }
        self.scope = scope or {
            "scope_version_id": SCOPE_ID,
            "scope_version_number": SCOPE_NUMBER,
            "mandate_status": "APPROVED",
        }
        self.plan = plan or {
            "status": "APPROVED",
            "scope_version_number": SCOPE_NUMBER,
        }

    def get_case(self, workspace_id, investigation_id, *, for_update=False):
        assert workspace_id == WORKSPACE_ID
        assert investigation_id == INVESTIGATION_ID
        return dict(self.case)

    def get_scope(self, case):
        return dict(self.scope)

    def get_approved_workplan(self, case, scope):
        return dict(self.plan)


class FakeRegistryAdapter:
    def __init__(self, available=None):
        self.available = set({"ev-001"} if available is None else available)

    def get_identity(self, *, workspace_id, canonical_evidence_id, expected_version):
        if canonical_evidence_id not in self.available or expected_version != 4:
            raise KeyError("Registry identity/version not found")
        return SimpleNamespace(
            workspace_id=workspace_id, evidence_version=expected_version,
            evidence_hash="a" * 64, evidence_type="BROKER_STATEMENT",
        )


class FakeRepository:
    def __init__(self):
        self.findings = {}
        self.conclusions = {}
        self.linked_evidence = {("ev-001", 4)}
        self.accepted_references = set()

    def lock_idempotency(self, **kwargs):
        return None

    def find_finding_idempotency(self, workspace_id, investigation_id, key):
        for finding_id, versions in self.findings.items():
            for item in versions:
                if item["idempotency_key"] == key:
                    return {"finding_id": finding_id, "finding_version": item["finding_version"], "payload_hash": item["payload_hash"]}
        return None

    def find_conclusion_idempotency(self, workspace_id, investigation_id, key):
        for conclusion_id, versions in self.conclusions.items():
            for item in versions:
                if item["idempotency_key"] == key:
                    return {"conclusion_id": conclusion_id, "conclusion_version": item["conclusion_version"], "payload_hash": item["payload_hash"]}
        return None

    def insert_finding_anchor(self, *, finding_id, workspace_id, investigation_id, actor_id):
        if finding_id in self.findings:
            raise FindingServiceConflict("duplicate finding anchor")
        self.findings[finding_id] = []

    def insert_finding_version(self, *, workspace_id, actor_id, item, payload_hash):
        saved = deepcopy(dict(item))
        saved["payload_hash"] = payload_hash
        saved["created_by_user_id"] = actor_id
        saved["evidence_relationships"] = deepcopy(item["evidence_relationships"])
        saved["materiality_assessments"] = [deepcopy(item["materiality_assessment"])]
        self.findings.setdefault(item["finding_id"], []).append(saved)

    def insert_finding_relationships(self, **kwargs):
        return None

    def insert_finding_materiality(self, **kwargs):
        return None

    def update_finding_status(self, *, finding_id, finding_version, current_status, target_status, **kwargs):
        current = self.get_finding(1, INVESTIGATION_ID, finding_id, finding_version)
        if current["workflow_status"] != current_status:
            return False
        self._finding_item(finding_id, finding_version)["workflow_status"] = target_status
        return True

    def _finding_item(self, finding_id, version):
        return next(item for item in self.findings[finding_id] if item["finding_version"] == version)

    def get_finding(self, workspace_id, investigation_id, finding_id, finding_version=None, *, for_update=False):
        versions = self.findings.get(finding_id)
        if not versions:
            raise KeyError("Finding missing")
        item = versions[-1] if finding_version is None else self._finding_item(finding_id, finding_version)
        return deepcopy(item)

    def list_findings(self, workspace_id, investigation_id, limit=100):
        return [deepcopy(v[-1]) for v in self.findings.values()][:limit]

    def list_finding_versions(self, workspace_id, investigation_id, finding_id):
        return [deepcopy(item) for item in self.findings[finding_id]]

    def validate_case_evidence_link(self, *, canonical_evidence_id, evidence_version, **kwargs):
        if (canonical_evidence_id, evidence_version) not in self.linked_evidence:
            raise KeyError("Evidence version not linked to case")
        return {
            "canonical_evidence_id": canonical_evidence_id, "evidence_version": evidence_version,
            "evidence_hash": "a" * 64, "evidence_type": "BROKER_STATEMENT",
        }

    def validate_case_reference(self, *, reference, **kwargs):
        key = (reference["domain"], reference["object_type"], reference["canonical_id"], reference.get("version"))
        if self.accepted_references and key not in self.accepted_references:
            raise KeyError("Reference not found")
        return {"canonical_id": reference["canonical_id"]}

    def insert_conclusion_anchor(self, *, conclusion_id, workspace_id, investigation_id, actor_id):
        if conclusion_id in self.conclusions:
            raise FindingServiceConflict("duplicate conclusion anchor")
        self.conclusions[conclusion_id] = []

    def insert_conclusion_version(self, *, workspace_id, actor_id, item, payload_hash):
        saved = deepcopy(dict(item))
        saved["payload_hash"] = payload_hash
        saved["created_by_user_id"] = actor_id
        saved["finding_references"] = deepcopy(item["finding_references"])
        saved["materiality_assessments"] = [deepcopy(item["materiality_assessment"])]
        self.conclusions.setdefault(item["conclusion_id"], []).append(saved)

    def insert_conclusion_finding_refs(self, **kwargs):
        return None

    def insert_conclusion_materiality(self, **kwargs):
        return None

    def update_conclusion_status(self, *, conclusion_id, conclusion_version, current_status, target_status, **kwargs):
        current = self.get_conclusion(1, INVESTIGATION_ID, conclusion_id, conclusion_version)
        if current["workflow_status"] != current_status:
            return False
        self._conclusion_item(conclusion_id, conclusion_version)["workflow_status"] = target_status
        return True

    def _conclusion_item(self, conclusion_id, version):
        return next(item for item in self.conclusions[conclusion_id] if item["conclusion_version"] == version)

    def get_conclusion(self, workspace_id, investigation_id, conclusion_id, conclusion_version=None, *, for_update=False):
        versions = self.conclusions.get(conclusion_id)
        if not versions:
            raise KeyError("Conclusion missing")
        item = versions[-1] if conclusion_version is None else self._conclusion_item(conclusion_id, conclusion_version)
        return deepcopy(item)

    def get_finding_versions_for_conclusion(self, *, finding_references, **kwargs):
        result = []
        for reference in finding_references:
            item = self.get_finding(1, INVESTIGATION_ID, reference["finding_id"], reference["finding_version"])
            result.append({key: item.get(key) for key in (
                "finding_id", "finding_version", "workflow_status", "scope_version_id",
                "scope_version_number", "outcome", "payload_hash",
            )})
        return result

    def list_conclusions(self, workspace_id, investigation_id, limit=100):
        return [deepcopy(v[-1]) for v in self.conclusions.values()][:limit]


def make_service(monkeypatch, *, repository=None, analysis_repository=None, registry_adapter=None):
    db = FakeDB()
    monkeypatch.setattr(module, "require_case_access", lambda *args, **kwargs: {"role": "INVESTIGATOR"})
    monkeypatch.setattr(module, "append_event", lambda *args, **kwargs: {"event_id": "iis-event-001", "event_sequence": 1})
    service = FindingsConclusionsService(
        db,
        repository=repository or FakeRepository(),
        analysis_repository=analysis_repository or FakeAnalysisRepository(),
        evidence_registry_adapter=registry_adapter or FakeRegistryAdapter(),
    )
    return service, db, service.repo


def invoke(service, method, **extra):
    return getattr(service, method)(
        workspace_id=WORKSPACE_ID,
        investigation_id=INVESTIGATION_ID,
        actor_id="investigator-001",
        purpose="Investigative analysis and finding management within approved scope.",
        **extra,
    )


def test_create_finding_persists_draft_with_exact_scope_evidence_and_materiality(monkeypatch):
    service, db, repo = make_service(monkeypatch)
    result = invoke(service, "create_finding", payload=finding_payload())
    assert result["finding_id"] == "finding-001"
    assert result["finding_version"] == 1
    assert result["workflow_status"] == "DRAFT"
    assert result["scope_version_id"] == SCOPE_ID
    assert result["evidence_relationships"][0]["canonical_reference"]["canonical_id"] == "ev-001"
    assert result["materiality_assessments"][0]["policy_version"] == "1.0"
    assert result["event"]["event_id"] == "iis-event-001"
    assert db.commits == 1 and db.rollbacks == 0
    assert len(repo.findings["finding-001"]) == 1


def test_finding_create_is_idempotent_for_identical_payload(monkeypatch):
    service, db, repo = make_service(monkeypatch)
    first = invoke(service, "create_finding", payload=finding_payload())
    replay = invoke(service, "create_finding", payload=finding_payload())
    assert replay["payload_hash"] == first["payload_hash"]
    assert replay["replayed"] is True
    assert len(repo.findings["finding-001"]) == 1
    assert db.commits == 2


def test_idempotency_key_reuse_with_changed_content_is_rejected(monkeypatch):
    service, _db, _repo = make_service(monkeypatch)
    invoke(service, "create_finding", payload=finding_payload())
    altered = finding_payload(statement="The evidence establishes a materially different statement within the approved scope.")
    with pytest.raises(FindingServiceConflict, match="idempotency key"):
        invoke(service, "create_finding", payload=altered)


def test_finding_cannot_be_created_outside_current_approved_scope(monkeypatch):
    service, _db, repo = make_service(monkeypatch)
    payload = finding_payload(scope_version_number=2)
    payload["materiality_assessment"]["scope_version_number"] = 2
    with pytest.raises(FindingServiceValidationError, match="current approved scope"):
        invoke(service, "create_finding", payload=payload)
    assert repo.findings == {}


def test_new_finding_cannot_be_created_directly_under_review(monkeypatch):
    service, _db, repo = make_service(monkeypatch)
    with pytest.raises(FindingServiceValidationError, match="created in DRAFT"):
        invoke(service, "create_finding", payload=finding_payload(workflow_status="UNDER_REVIEW"))
    assert repo.findings == {}


def test_canonical_registry_evidence_must_be_linked_to_the_same_case(monkeypatch):
    repository = FakeRepository()
    repository.linked_evidence.clear()
    service, _db, _repo = make_service(monkeypatch, repository=repository)
    with pytest.raises(FindingServiceValidationError, match="not linked to this investigation"):
        invoke(service, "create_finding", payload=finding_payload())




def test_registry_evidence_hash_and_type_must_match_case_link(monkeypatch):
    repository = FakeRepository()
    repository.validate_case_evidence_link = lambda **kwargs: {
        "canonical_evidence_id": kwargs["canonical_evidence_id"],
        "evidence_version": kwargs["evidence_version"],
        "evidence_hash": "b" * 64,
        "evidence_type": "BROKER_STATEMENT",
    }
    service, _db, _repo = make_service(monkeypatch, repository=repository)
    with pytest.raises(FindingServiceValidationError, match="hash does not match"):
        invoke(service, "create_finding", payload=finding_payload())


def test_finding_submission_rolls_back_when_event_append_fails(monkeypatch):
    service, db, repo = make_service(monkeypatch)
    invoke(service, "create_finding", payload=finding_payload())
    monkeypatch.setattr(module, "append_event", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("event append failed")))
    with pytest.raises(RuntimeError, match="event append failed"):
        invoke(service, "submit_finding", finding_id="finding-001")
    assert db.rollbacks == 1


def test_conclusion_submission_rolls_back_when_event_append_fails(monkeypatch):
    service, db, repo = make_service(monkeypatch)
    invoke(service, "create_finding", payload=finding_payload())
    repo.findings["finding-001"][0]["workflow_status"] = "APPROVED"
    invoke(service, "create_conclusion", payload=conclusion_payload())
    monkeypatch.setattr(module, "append_event", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("event append failed")))
    with pytest.raises(RuntimeError, match="event append failed"):
        invoke(service, "submit_conclusion", conclusion_id="conclusion-001")
    assert db.rollbacks == 1


def test_unknown_registry_identity_is_rejected(monkeypatch):
    service, _db, repo = make_service(monkeypatch, registry_adapter=FakeRegistryAdapter(available=set()))
    with pytest.raises(FindingServiceValidationError, match="could not be verified"):
        invoke(service, "create_finding", payload=finding_payload())
    assert repo.findings == {}


def test_finding_submission_requires_evidence_and_moves_draft_to_review(monkeypatch):
    service, _db, repo = make_service(monkeypatch)
    invoke(service, "create_finding", payload=finding_payload())
    submitted = invoke(service, "submit_finding", finding_id="finding-001")
    assert submitted["workflow_status"] == "UNDER_REVIEW"
    assert repo.findings["finding-001"][0]["workflow_status"] == "UNDER_REVIEW"


def test_finding_without_relationships_remains_draft_but_cannot_submit(monkeypatch):
    service, _db, _repo = make_service(monkeypatch)
    payload = finding_payload(evidence_relationships=[])
    invoke(service, "create_finding", payload=payload)
    with pytest.raises(FindingServiceValidationError, match="at least one"):
        invoke(service, "submit_finding", finding_id="finding-001")


def test_draft_revision_withdraws_old_version_and_creates_new_draft(monkeypatch):
    service, _db, repo = make_service(monkeypatch)
    invoke(service, "create_finding", payload=finding_payload())
    payload = finding_payload(
        finding_version=2,
        supersedes_version=1,
        idempotency_key="finding-revision-key-002",
        title="Evidence coverage remains incomplete",
        statement="The available records still do not establish complete coverage of the approved period.",
        materiality_assessment=materiality("mat-finding-002"),
    )
    revised = invoke(service, "revise_finding", finding_id="finding-001", payload=payload)
    assert revised["finding_version"] == 2 and revised["workflow_status"] == "DRAFT"
    assert repo.findings["finding-001"][0]["workflow_status"] == "WITHDRAWN"
    assert repo.findings["finding-001"][1]["supersedes_version"] == 1


def test_approved_finding_revision_supersedes_previous_approved_version(monkeypatch):
    service, _db, repo = make_service(monkeypatch)
    invoke(service, "create_finding", payload=finding_payload())
    repo.findings["finding-001"][0]["workflow_status"] = "APPROVED"
    payload = finding_payload(
        finding_version=2, supersedes_version=1,
        idempotency_key="finding-revision-key-002",
        title="Approved finding revised",
        statement="The reviewed evidence supports the revised statement within the approved investigation scope.",
        materiality_assessment=materiality("mat-finding-002"),
    )
    revised = invoke(service, "revise_finding", finding_id="finding-001", payload=payload)
    assert revised["workflow_status"] == "DRAFT"
    assert repo.findings["finding-001"][0]["workflow_status"] == "SUPERSEDED"


def test_under_review_finding_cannot_be_revised_outside_review_gate(monkeypatch):
    service, _db, repo = make_service(monkeypatch)
    invoke(service, "create_finding", payload=finding_payload())
    repo.findings["finding-001"][0]["workflow_status"] = "UNDER_REVIEW"
    payload = finding_payload(finding_version=2, supersedes_version=1,
        idempotency_key="finding-revision-key-002", materiality_assessment=materiality("mat-finding-002"))
    with pytest.raises(FindingServiceConflict, match="under-review records"):
        invoke(service, "revise_finding", finding_id="finding-001", payload=payload)


def test_conclusion_creation_binds_exact_finding_version_and_scope(monkeypatch):
    service, _db, repo = make_service(monkeypatch)
    invoke(service, "create_finding", payload=finding_payload())
    result = invoke(service, "create_conclusion", payload=conclusion_payload())
    assert result["conclusion_id"] == "conclusion-001"
    assert result["workflow_status"] == "DRAFT"
    assert result["finding_references"] == [{"finding_id": "finding-001", "finding_version": 1}]
    assert len(repo.conclusions["conclusion-001"]) == 1


def test_conclusion_rejects_finding_version_from_different_scope(monkeypatch):
    service, _db, _repo = make_service(monkeypatch)
    invoke(service, "create_finding", payload=finding_payload())
    service.repo.findings["finding-001"][0]["scope_version_id"] = "scope-old"
    with pytest.raises(FindingServiceValidationError, match="same approved scope version"):
        invoke(service, "create_conclusion", payload=conclusion_payload())


def test_conclusion_submission_requires_every_referenced_finding_approved(monkeypatch):
    service, _db, repo = make_service(monkeypatch)
    invoke(service, "create_finding", payload=finding_payload())
    invoke(service, "create_conclusion", payload=conclusion_payload())
    with pytest.raises(FindingServiceConflict, match="independently approved"):
        invoke(service, "submit_conclusion", conclusion_id="conclusion-001")
    repo.findings["finding-001"][0]["workflow_status"] = "APPROVED"
    submitted = invoke(service, "submit_conclusion", conclusion_id="conclusion-001")
    assert submitted["workflow_status"] == "UNDER_REVIEW"


def test_conclusion_revision_preserves_identity_and_supersedes_prior_version(monkeypatch):
    service, _db, repo = make_service(monkeypatch)
    invoke(service, "create_finding", payload=finding_payload())
    repo.findings["finding-001"][0]["workflow_status"] = "APPROVED"
    invoke(service, "create_conclusion", payload=conclusion_payload())
    repo.conclusions["conclusion-001"][0]["workflow_status"] = "APPROVED"
    payload = conclusion_payload(
        conclusion_version=2, supersedes_version=1,
        idempotency_key="conclusion-revision-key-002",
        title="Revised investigation conclusion",
        statement="The revised investigation conclusion establishes only part of the matter within scope.",
        conclusion_basis="This version references the exact approved finding version and records remaining limitations.",
        materiality_assessment=materiality("mat-conclusion-002"),
    )
    revised = invoke(service, "revise_conclusion", conclusion_id="conclusion-001", payload=payload)
    assert revised["conclusion_version"] == 2
    assert repo.conclusions["conclusion-001"][0]["workflow_status"] == "SUPERSEDED"


def test_claim_verification_reference_must_match_exact_case_ucs_snapshot(monkeypatch):
    from app.services.investigation_center_v2.contracts.findings import normalize_finding

    class ExactUCS:
        @staticmethod
        def load_exact(db, **kwargs):
            return {"exact": True}

        @staticmethod
        def extract(**kwargs):
            return {"TVS": {"certificate_id": "certificate-9", "snapshot_id": "tvs-snapshot-9", "version": "4"}}

    case = dict(FakeAnalysisRepository().case)
    case.update({"claim_id": 9, "version_number": 4, "composite_snapshot_id": "ucs-snapshot-9"})
    service, _db, _repo = make_service(monkeypatch, analysis_repository=FakeAnalysisRepository(case=case))
    monkeypatch.setattr(module, "UCSAnalysisAdapter", ExactUCS)
    payload = finding_payload(claim_verification_reference={
        "domain": "TVS", "object_type": "VERIFICATION_CERTIFICATE",
        "canonical_id": "certificate-9", "version": "4", "snapshot_id": "tvs-snapshot-9",
    })
    normalized = normalize_finding(payload)
    service._validate_claim_verification_reference(
        workspace_id=WORKSPACE_ID, case=case,
        reference=normalized["claim_verification_reference"],
    )
    with pytest.raises(FindingServiceValidationError, match="exact case-linked"):
        service._validate_claim_verification_reference(
            workspace_id=WORKSPACE_ID, case=case,
            reference={**normalized["claim_verification_reference"], "canonical_id": "other-certificate"},
        )


def test_read_methods_use_read_authorization_and_return_versioned_records(monkeypatch):
    service, _db, _repo = make_service(monkeypatch)
    invoke(service, "create_finding", payload=finding_payload())
    item = invoke(service, "get_finding", finding_id="finding-001")
    rows = invoke(service, "list_findings")
    assert item["finding_version"] == 1
    assert len(rows) == 1




class RecordingMappings:
    def __init__(self, row):
        self.row = row

    def first(self):
        return self.row

    def all(self):
        return [self.row] if self.row is not None else []


class RecordingResult:
    def __init__(self, row=None):
        self.row = row

    def mappings(self):
        return RecordingMappings(self.row)

    def first(self):
        return self.row


class RecordingDB:
    def __init__(self, row=None):
        self.row = row or {
            "canonical_id": "canonical-001",
            "canonical_version": 4,
            "canonical_scope_version_id": SCOPE_ID,
            "canonical_scope_version_number": SCOPE_NUMBER,
        }
        self.calls = []

    def execute(self, statement, params=None):
        self.calls.append((str(statement), dict(params or {})))
        return RecordingResult(self.row)


def test_repository_binds_integer_versions_for_case_evidence_and_events():
    db = RecordingDB()
    repository = FindingRepository(db)
    repository.validate_case_reference(
        workspace_id=WORKSPACE_ID, investigation_id=INVESTIGATION_ID,
        reference={"domain": "IIS", "object_type": "EVIDENCE_LINK", "canonical_id": "link-001", "version": "4"},
    )
    evidence_sql, evidence_params = db.calls[-1]
    assert evidence_params["version"] == 4 and isinstance(evidence_params["version"], int)
    assert "workspace_id=:w AND investigation_id=:i" in evidence_sql

    repository.validate_case_reference(
        workspace_id=WORKSPACE_ID, investigation_id=INVESTIGATION_ID,
        reference={"domain": "IIS", "object_type": "CASE_EVENT", "canonical_id": "event-001", "version": "12"},
    )
    event_sql, event_params = db.calls[-1]
    assert event_params["version"] == 12 and isinstance(event_params["version"], int)
    assert event_params["aggregate_id"] == INVESTIGATION_ID
    assert "aggregate_type='CASE'" in event_sql


def test_repository_rejects_non_integer_version_for_integer_source():
    repository = FindingRepository(RecordingDB())
    with pytest.raises(ValueError, match="positive integer"):
        repository.validate_case_reference(
            workspace_id=WORKSPACE_ID, investigation_id=INVESTIGATION_ID,
            reference={"domain": "IIS", "object_type": "CASE_EVENT", "canonical_id": "event-001", "version": "sequence-x"},
        )


def test_repository_external_output_requires_exact_owner_type_version_and_scope():
    db = RecordingDB()
    repository = FindingRepository(db)
    result = repository.validate_case_reference(
        workspace_id=WORKSPACE_ID, investigation_id=INVESTIGATION_ID,
        reference={
            "domain": "TVS", "object_type": "VERIFICATION_CERTIFICATE",
            "canonical_id": "certificate-001", "version": "v4", "snapshot_id": "snapshot-004",
        },
        expected_scope_version_id=SCOPE_ID, expected_scope_version_number=SCOPE_NUMBER,
    )
    sql, params = db.calls[-1]
    assert params == {
        "w": WORKSPACE_ID, "i": INVESTIGATION_ID, "owner": "TVS",
        "otype": "VERIFICATION_CERTIFICATE", "id": "certificate-001",
        "version": "v4", "snapshot": "snapshot-004",
    }
    assert "r.output_version=:version" in sql and "r.snapshot_id=:snapshot" in sql
    assert result["canonical_id"] == "canonical-001"

    db.row = {
        "canonical_id": "certificate-001", "canonical_version": "v4",
        "canonical_scope_version_id": "old-scope", "canonical_scope_version_number": 2,
    }
    with pytest.raises(ValueError, match="different scope version"):
        repository.validate_case_reference(
            workspace_id=WORKSPACE_ID, investigation_id=INVESTIGATION_ID,
            reference={
                "domain": "TVS", "object_type": "VERIFICATION_CERTIFICATE",
                "canonical_id": "certificate-001", "version": "v4",
            },
            expected_scope_version_id=SCOPE_ID, expected_scope_version_number=SCOPE_NUMBER,
        )


def test_repository_source_is_scoped_and_never_writes_source_domain_records():
    root = Path(__file__).parents[1]
    repository = (root / "repositories" / "finding_repository.py").read_text(encoding="utf-8")
    service = (root / "services" / "findings_conclusions.py").read_text(encoding="utf-8")
    assert "workspace_id=:w AND investigation_id=:i" in repository
    assert "ttl_iis_analysis_output_refs_v2 r" in repository
    assert "w.scope_version_id AS canonical_scope_version_id" in repository
    assert "ttl_iis_findings_v2" in repository and "ttl_iis_conclusions_v2" in repository
    assert "UPDATE ttl_iis_hypotheses_v2" not in service
    assert "UPDATE ttl_ucs_claim_snapshots" not in service
    assert "UPDATE ttl_iis_evidence_links_v2" not in service
    assert "UPDATE ttl_iis_temporal_records_v2" not in service


def test_existing_router_exposes_findings_and_conclusions_without_parallel_router():
    root = Path(__file__).parents[3]
    routes_root = root / "api" / "routes"
    router = routes_root / "investigation_center_v2.py"
    assert router.is_file()
    source = router.read_text(encoding="utf-8")
    assert "FindingsConclusionsService" in source
    assert "FindingReviewService" in source
    assert "findings_conclusions" in source
    assert source.count("router = APIRouter(") == 1
    assert not (routes_root / "institutional_investigation_v2").exists()



def test_case_event_reference_read_is_case_scoped_and_returns_minimal_metadata():
    db = RecordingDB(row={
        "event_id": "event-001", "event_type": "FINDING_CREATED",
        "event_sequence": 12, "occurred_at": "2026-12-09T10:00:00+03:00",
    })
    repository = FindingRepository(db)
    rows = repository.list_case_events(WORKSPACE_ID, INVESTIGATION_ID, limit=200)

    sql, params = db.calls[-1]
    normalized_sql = " ".join(sql.split())
    assert "SELECT event_id, event_type, event_sequence, occurred_at" in normalized_sql
    assert "workspace_id=:w AND investigation_id=:i" in normalized_sql
    assert "aggregate_type='CASE' AND aggregate_id=:aggregate_id" in normalized_sql
    assert params == {"w": WORKSPACE_ID, "i": INVESTIGATION_ID, "aggregate_id": INVESTIGATION_ID, "lim": 200}
    assert rows == [{
        "event_id": "event-001", "event_type": "FINDING_CREATED",
        "event_sequence": 12, "occurred_at": "2026-12-09T10:00:00+03:00",
    }]
