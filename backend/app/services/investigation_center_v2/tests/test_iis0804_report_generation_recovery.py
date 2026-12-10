from __future__ import annotations

from copy import deepcopy
from unittest.mock import patch

from app.services.investigation_center_v2.contracts.reporting import sha256_json
from app.services.investigation_center_v2.services.report_generation import ReportGenerationService


class FakeDB:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class FakeGenerationRepository:
    def __init__(self):
        self.runs_by_version = {}
        self.runs_by_key = {}
        self.inserted = None
        self.locked = []

    def lock_idempotency(self, workspace_id, investigation_id, key):
        self.locked.append((workspace_id, investigation_id, key))

    def get_for_version(self, workspace_id, investigation_id, report_id, version_number):
        return self.runs_by_version.get((workspace_id, investigation_id, report_id, version_number))

    def get_by_idempotency(self, workspace_id, investigation_id, key):
        return self.runs_by_key.get((workspace_id, investigation_id, key))

    def insert(self, values):
        self.inserted = dict(values)
        row = dict(values)
        self.runs_by_version[(values["workspace_id"], values["investigation_id"], values["report_id"], values["version_number"])] = row
        self.runs_by_key[(values["workspace_id"], values["investigation_id"], values["idempotency_key"])] = row


class FakeReportRepository:
    def __init__(self, version):
        self.version = version
        self.case = {
            "status": "ACTIVE",
            "authority_status": "AUTHORIZED",
            "correlation_id": "corr-iis-recovery-1",
        }
        self.current_version = version["version_number"]
        self.version_reads = 0

    def get_case(self, workspace_id, investigation_id, *, for_update=False):
        return dict(self.case)

    def lock_report(self, workspace_id, investigation_id, report_id):
        return {"report_id": report_id, "current_version": self.current_version}

    def get_version(self, workspace_id, investigation_id, report_id, version_number, *, for_update=False):
        self.version_reads += 1
        assert report_id == self.version["report_id"]
        assert version_number == self.version["version_number"]
        return dict(self.version)


class FakeAssemblyRepository:
    def __init__(self, document, artifact=None):
        self.document = document
        self.artifact = artifact

    def get_document(self, workspace_id, investigation_id, report_id, version_number):
        return dict(self.document) if self.document is not None else None

    def get_artifact_for_document(self, workspace_id, investigation_id, report_id, version_number, document_id):
        if self.artifact is None:
            return None
        assert document_id == self.document["document_id"]
        return dict(self.artifact)


class FakeAssemblyService:
    def __init__(self, assembly_repository):
        self.repo = assembly_repository
        self.render_calls = []
        self.verify_calls = 0

    def render_pdf(self, **kwargs):
        self.render_calls.append(kwargs)
        self.repo.artifact = _artifact(self.repo.document)
        self.repo.artifact["idempotency_key"] = kwargs["idempotency_key"]
        return dict(self.repo.artifact)

    def assert_artifact_ready_for_submission(self, **kwargs):
        self.verify_calls += 1
        assert self.repo.artifact is not None
        artifact = self.repo.artifact
        assert artifact["document_sha256"] == self.repo.document["document_sha256"]
        assert artifact["contract_hash"] == kwargs["expected_contract_hash"]
        assert artifact["source_snapshot_sha256"] == kwargs["expected_source_snapshot_sha256"]
        return dict(artifact)


def _fixture(*, artifact_exists=False, version_number=1):
    digest = "a" * 64
    document_key = f"iis0804-document-{digest}"
    version = {
        "report_id": "IIS-RPT-recovery-test",
        "version_number": version_number,
        "workflow_status": "DRAFT",
        "audience": "INTERNAL_REVIEWER",
        "contract_hash": "b" * 64,
        "source_snapshot_sha256": "",
        "source_snapshot_json": {"snapshot_id": "IIS-SNAPSHOT-1"},
        "idempotency_key": f"iis0804-contract-{digest}",
    }
    version["source_snapshot_sha256"] = sha256_json(version["source_snapshot_json"])
    version["source_snapshot_json"]["snapshot_sha256"] = version["source_snapshot_sha256"]
    document_json = {
        "document_id": "IIS-RPT-DOC-recovery-test",
        "sections": [{"section_id": "executive_summary", "text": "Evidence-bounded recovery test."}],
    }
    document = {
        "document_id": "IIS-RPT-DOC-recovery-test",
        "document_json": document_json,
        "document_sha256": sha256_json(document_json),
        "contract_hash": version["contract_hash"],
        "source_snapshot_sha256": version["source_snapshot_sha256"],
        "idempotency_key": document_key,
    }
    artifact = _artifact(document) if artifact_exists else None
    if artifact is not None:
        artifact["idempotency_key"] = f"iis0804-artifact-{digest}"
    db = FakeDB()
    generation_repo = FakeGenerationRepository()
    report_repo = FakeReportRepository(version)
    assembly_repo = FakeAssemblyRepository(document, artifact)
    assembly = FakeAssemblyService(assembly_repo)
    service = ReportGenerationService(
        db,
        generation_repository=generation_repo,
        report_repository=report_repo,
        assembly_repository=assembly_repo,
        contract_service=object(),
        assembly_service=assembly,
    )
    return service, db, generation_repo, report_repo, assembly_repo, assembly


def _artifact(document):
    return {
        "artifact_id": "IIS-RPT-ART-recovery-test",
        "document_id": document["document_id"],
        "content_sha256": "d" * 64,
        "document_sha256": document["document_sha256"],
        "contract_hash": document["contract_hash"],
        "source_snapshot_sha256": document["source_snapshot_sha256"],
        "byte_length": 2048,
        "file_name": "IIS-Report-Recovery-Test.pdf",
        "artifact_status": "INTERNAL_REVIEW_COPY",
        "layout_id": "institutional_standard",
        "layout_version": "1.0.0",
        "renderer_id": "shared-pdf-renderer",
        "renderer_version": "1.0.0",
        "engine_version": "chromium-test",
        "idempotency_key": "",
    }


def _recover(
    service,
    reason="Recover the interrupted report PDF and generation lineage.",
    version_number=1,
):
    return service.recover_existing_document(
        workspace_id=7,
        investigation_id="iis:recovery-test-case",
        report_id="IIS-RPT-recovery-test",
        version_number=version_number,
        payload={"recovery_reason": reason, "verification_base_url": "https://ttl.example"},
        actor_id="user-recovery-test",
        purpose="Recover interrupted internal report generation",
    )


def test_recovery_renders_pdf_and_records_explicit_recovery_lineage_without_reassembling_document():
    service, db, generation_repo, _, document_repo, assembly = _fixture()
    with patch(
        "app.services.investigation_center_v2.services.report_generation.require_case_access",
        return_value={"assignment_id": "assignment-recovery-test"},
    ), patch(
        "app.services.investigation_center_v2.services.report_generation.append_event",
        return_value={"event_id": "iis-event:recovery-test", "event_hash": "e" * 64},
    ) as append:
        result = _recover(service)

    assert len(assembly.render_calls) == 1
    assert assembly.render_calls[0]["idempotency_key"] == "iis0804-artifact-" + "a" * 64
    assert assembly.render_calls[0]["verification_base_url"] == "https://ttl.example"
    assert assembly.verify_calls == 1
    assert generation_repo.inserted["generation_mode"] == "CREATE"
    assert generation_repo.inserted["generator_id"] == "TTL_IIS_REPORT_GENERATION_RECOVERY"
    assert generation_repo.inserted["document_id"] == document_repo.document["document_id"]
    assert generation_repo.inserted["artifact_id"] == document_repo.artifact["artifact_id"]
    assert generation_repo.inserted["request_sha256"] == append.call_args.kwargs["payload"]["request_sha256"]
    assert append.call_args.kwargs["payload"]["generation_reason"].startswith("RECOVERY: ")
    assert generation_repo.inserted["generation_reason"].startswith("RECOVERY: ")
    assert result["recovery_outcome"] == "RECOVERED"
    assert db.commits == 1


def test_recovery_replay_returns_existing_run_without_rerendering_or_duplicate_event():
    service, _, _, _, _, assembly = _fixture()
    with patch(
        "app.services.investigation_center_v2.services.report_generation.require_case_access",
        return_value={"assignment_id": "assignment-recovery-test"},
    ), patch(
        "app.services.investigation_center_v2.services.report_generation.append_event",
        return_value={"event_id": "iis-event:recovery-test", "event_hash": "e" * 64},
    ) as append:
        first = _recover(service)
        second = _recover(service)

    assert first["generation_run_id"] == second["generation_run_id"]
    assert second["recovery_outcome"] == "ALREADY_COMPLETE"
    assert len(assembly.render_calls) == 1
    assert append.call_count == 1


def test_recovery_refuses_to_create_a_document_when_immutable_document_is_missing():
    service, db, _, _, assembly_repo, assembly = _fixture()
    assembly_repo.document = None
    with patch(
        "app.services.investigation_center_v2.services.report_generation.require_case_access",
        return_value={"assignment_id": "assignment-recovery-test"},
    ):
        try:
            _recover(service)
        except Exception as exc:
            assert "No existing immutable report document" in str(exc)
        else:
            raise AssertionError("Recovery unexpectedly accepted a missing immutable document")

    assert not assembly.render_calls
    assert not assembly_repo.artifact
    assert db.rollbacks == 1


def test_recovery_refuses_document_and_contract_keys_from_different_generation_requests():
    service, db, _, _, assembly_repo, assembly = _fixture()
    service.report_repo.version["idempotency_key"] = "iis0804-contract-" + "f" * 64
    with patch(
        "app.services.investigation_center_v2.services.report_generation.require_case_access",
        return_value={"assignment_id": "assignment-recovery-test"},
    ):
        try:
            _recover(service)
        except Exception as exc:
            assert "do not share the same original generation-key derivation" in str(exc)
        else:
            raise AssertionError("Recovery unexpectedly accepted mismatched original key derivations")

    assert not assembly.render_calls
    assert assembly_repo.artifact is None
    assert db.rollbacks == 1


def test_recovery_reuses_an_existing_exact_pdf_and_records_missing_generation_run():
    service, _, generation_repo, _, _, assembly = _fixture(artifact_exists=True)
    original_artifact_key = "iis0804-artifact-" + "a" * 64
    service.assembly_repo.artifact["idempotency_key"] = original_artifact_key
    with patch(
        "app.services.investigation_center_v2.services.report_generation.require_case_access",
        return_value={"assignment_id": "assignment-recovery-test"},
    ), patch(
        "app.services.investigation_center_v2.services.report_generation.append_event",
        return_value={"event_id": "iis-event:recovery-test", "event_hash": "e" * 64},
    ):
        result = _recover(service)

    assert not assembly.render_calls
    assert assembly.verify_calls == 1
    assert generation_repo.inserted["artifact_id"] == "IIS-RPT-ART-recovery-test"
    assert result["recovery_outcome"] == "RECOVERED"




def test_recovery_refuses_a_source_snapshot_manifest_with_a_mismatched_digest():
    service, _, repo, _, assembly_repo, assembly = _fixture()
    assembly_repo.document["source_snapshot_sha256"] = "f" * 64

    with patch(
        "app.services.investigation_center_v2.services.report_generation.require_case_access",
        return_value={"assignment_id": "assignment-recovery-test"},
    ):
        try:
            _recover(service)
        except Exception as exc:
            assert "exact report contract and source snapshot" in str(exc) or "source-snapshot manifest" in str(exc)
        else:
            raise AssertionError("Recovery accepted a document with a mismatched source-snapshot digest")

    assert repo.inserted is None
    assert assembly.render_calls == []

def test_recovery_refuses_an_existing_pdf_not_bound_to_the_original_artifact_subkey():
    service, db, repo, report_repo, assembly_repo, assembly = _fixture(artifact_exists=True)
    assembly_repo.artifact["idempotency_key"] = "iis0804-artifact-" + "f" * 64

    with patch(
        "app.services.investigation_center_v2.services.report_generation.require_case_access",
        return_value={"assignment_id": "assignment-recovery-test"},
    ):
        try:
            _recover(service)
        except Exception as exc:
            assert "derived artifact idempotency key" in str(exc)
        else:
            raise AssertionError("Recovery accepted a PDF artifact with a different idempotency-key derivation")

    assert repo.inserted is None
    assert assembly.render_calls == []

def test_recovery_uses_successor_generation_mode_for_versions_after_the_first():
    service, _, generation_repo, _, _, assembly = _fixture(version_number=2)
    with patch(
        "app.services.investigation_center_v2.services.report_generation.require_case_access",
        return_value={"assignment_id": "assignment-recovery-test"},
    ), patch(
        "app.services.investigation_center_v2.services.report_generation.append_event",
        return_value={"event_id": "iis-event:recovery-test-v2", "event_hash": "e" * 64},
    ):
        result = _recover(service, version_number=2)

    assert generation_repo.inserted["version_number"] == 2
    assert generation_repo.inserted["generation_mode"] == "NEW_VERSION"
    assert result["recovery_outcome"] == "RECOVERED"
    assert len(assembly.render_calls) == 1
