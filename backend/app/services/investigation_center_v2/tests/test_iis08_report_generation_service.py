from __future__ import annotations

from unittest.mock import Mock, patch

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
        self.run = None
        self.inserted = None

    def lock_idempotency(self, *args):
        return None

    def get_by_idempotency(self, *args):
        return self.run

    def insert(self, values):
        self.inserted = dict(values)


class FakeReportRepository:
    def __init__(self, version):
        self.version = version

    def find_version_by_idempotency(self, *args):
        return self.version

    def lock_report(self, *args):
        return {"current_version": self.version["version_number"]}

    def get_version(self, *args):
        return self.version

    def get_case(self, *args):
        return {"correlation_id": "corr-1"}


class FakeAssemblyRepository:
    def get_document(self, *args):
        return {
            "document_id": "doc-1", "document_sha256": "a" * 64,
            "contract_hash": "b" * 64, "source_snapshot_sha256": "c" * 64,
        }

    def get_artifact_for_document(self, *args):
        return {
            "artifact_id": "artifact-1", "content_sha256": "d" * 64,
            "document_sha256": "a" * 64, "artifact_status": "INTERNAL_REVIEW_COPY",
            "byte_length": 1024, "file_name": "report-v1.pdf", "layout_id": "institutional_standard",
            "layout_version": "1.0", "renderer_id": "shared-pdf", "renderer_version": "1.0",
            "engine_version": "chromium", "contract_hash": "b" * 64,
            "source_snapshot_sha256": "c" * 64,
        }


class FakeContractService:
    def __init__(self, version):
        self.version = version
        self.calls = []

    def create_report(self, **kwargs):
        self.calls.append(("CREATE", kwargs))
        return {"report_id": self.version["report_id"]}

    def create_version(self, **kwargs):
        self.calls.append(("NEW_VERSION", kwargs))
        return {"report_id": self.version["report_id"]}


class FakeAssemblyService:
    def __init__(self):
        self.document_calls = 0
        self.pdf_calls = 0

    def assemble_document(self, **kwargs):
        self.document_calls += 1
        return {"document_id": "doc-1"}

    def render_pdf(self, **kwargs):
        self.pdf_calls += 1
        return {"artifact_id": "artifact-1"}


def _payload(mode="CREATE"):
    value = {
        "mode": mode,
        "generation_reason": "Initial internal generation for independent report review.",
        "idempotency_key": "top-level-generation-001",
        "contract": {"audience": "INTERNAL_REVIEWER", "idempotency_key": "client-contract-key"},
        "verification_base_url": "https://ttl.example",
        "sections": [{"section_id": "overview", "title": "Overview", "blocks": [
            {"kind": "paragraph", "block_id": "intro", "text": "An evidence-bounded report overview."}
        ]}],
    }
    if mode == "NEW_VERSION":
        value["report_id"] = "report-1"
    return value


def _service(mode="CREATE"):
    version_number = 2 if mode == "NEW_VERSION" else 1
    version = {
        "report_id": "report-1", "version_number": version_number, "workflow_status": "DRAFT",
        "contract_hash": "b" * 64, "source_snapshot_sha256": "c" * 64,
        "source_snapshot_json": {"snapshot_id": "snapshot-1"},
    }
    db = FakeDB()
    gen_repo = FakeGenerationRepository()
    report_repo = FakeReportRepository(version)
    assembly_repo = FakeAssemblyRepository()
    contracts = FakeContractService(version)
    assembly = FakeAssemblyService()
    service = ReportGenerationService(
        db, generation_repository=gen_repo, report_repository=report_repo,
        assembly_repository=assembly_repo, contract_service=contracts, assembly_service=assembly,
    )
    return service, db, gen_repo, contracts, assembly


def test_create_generation_orchestrates_existing_contract_document_and_pdf_services():
    service, db, gen_repo, contracts, assembly = _service()
    with patch("app.services.investigation_center_v2.services.report_generation.require_case_access", return_value={"assignment_id": "assignment-1"}), \
         patch("app.services.investigation_center_v2.services.report_generation.append_event", return_value={"event_id": "iis-event:1", "event_hash": "e" * 64}):
        result = service.generate(workspace_id=1, investigation_id="case-1", payload=_payload(), actor_id="user-1", purpose="Prepare internal report")
    assert contracts.calls[0][0] == "CREATE"
    assert assembly.document_calls == 1 and assembly.pdf_calls == 1
    assert assembly.pdf_calls == 1
    assert gen_repo.inserted["report_id"] == "report-1"
    assert gen_repo.inserted["version_number"] == 1
    assert gen_repo.inserted["document_sha256"] == "a" * 64
    assert gen_repo.inserted["artifact_sha256"] == "d" * 64
    assert db.commits == 1
    assert result["generation_mode"] == "CREATE"


def test_idempotent_generation_replay_returns_the_same_run_without_regeneration():
    service, db, gen_repo, contracts, assembly = _service()
    # Reproduce the exact request hash using the request model contract.
    from app.services.investigation_center_v2.contracts.report_generation import ReportGenerationRequest
    request = ReportGenerationRequest.model_validate(_payload())
    gen_repo.run = {
        "generation_run_id": "run-1", "created_by_user_id": "user-1",
        "request_sha256": service._request_hash(request), "generation_mode": "CREATE",
    }
    with patch("app.services.investigation_center_v2.services.report_generation.require_case_access", return_value={"assignment_id": "assignment-1"}):
        result = service.generate(workspace_id=1, investigation_id="case-1", payload=_payload(), actor_id="user-1", purpose="Prepare internal report")
    assert result["generation_run_id"] == "run-1"
    assert not contracts.calls
    assert assembly.document_calls == 0 and assembly.pdf_calls == 0
    assert db.commits == 1


def test_new_version_mode_uses_existing_successor_version_contract_service():
    service, db, gen_repo, contracts, assembly = _service("NEW_VERSION")
    with patch("app.services.investigation_center_v2.services.report_generation.require_case_access", return_value={"assignment_id": "assignment-1"}), \
         patch("app.services.investigation_center_v2.services.report_generation.append_event", return_value={"event_id": "iis-event:1", "event_hash": "e" * 64}):
        result = service.generate(workspace_id=1, investigation_id="case-1", payload=_payload("NEW_VERSION"), actor_id="user-1", purpose="Prepare revised report")
    assert contracts.calls[0][0] == "NEW_VERSION"
    assert contracts.calls[0][1]["report_id"] == "report-1"
    assert result["generation_mode"] == "NEW_VERSION"
