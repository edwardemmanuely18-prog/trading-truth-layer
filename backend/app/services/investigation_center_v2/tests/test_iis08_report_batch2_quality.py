from __future__ import annotations

from app.services.investigation_center_v2.contracts import report_assembly as contract_assembly_module
from app.services.investigation_center_v2.services import report_assembly as service_assembly_module
from app.services.investigation_center_v2.contracts.reporting import sha256_json
from app.services.investigation_center_v2.services.report_assembly import ReportAssemblyService
from app.services.reporting_v2.contracts.report_sections import ReportSection


def test_methodology_is_placed_after_executive_summary_and_approved_scope():
    executive = ReportSection(
        section_id="executive_summary",
        title="Executive Summary",
        blocks=({"kind": "paragraph", "block_id": "summary-p", "text": "A bounded executive summary."},),
    )
    scope = ReportSection(
        section_id="scope_and_methodology",
        title="Approved Scope",
        blocks=({"kind": "paragraph", "block_id": "scope-p", "text": "The approved scope is limited."},),
    )
    findings = ReportSection(
        section_id="findings_and_analysis",
        title="Findings and Analysis",
        blocks=({"kind": "paragraph", "block_id": "findings-p", "text": "The recorded findings remain evidence bounded."},),
    )
    methodology = ReportSection(
        section_id="iis-methodology",
        title="Methodology and Assessment Criteria",
        blocks=({"kind": "paragraph", "block_id": "method-p", "text": "The approved method is described here."},),
    )

    ordered = contract_assembly_module._order_iis_report_sections(
        [executive, scope, findings], methodology
    )

    assert [section.section_id for section in ordered] == [
        "executive_summary",
        "scope_and_methodology",
        "iis-methodology",
        "findings_and_analysis",
    ]


def test_legacy_contract_without_executive_summary_keeps_methodology_first():
    assessment = ReportSection(
        section_id="assessment",
        title="Assessment",
        blocks=({"kind": "paragraph", "block_id": "assessment-p", "text": "A bounded assessment statement."},),
    )
    methodology = ReportSection(
        section_id="iis-methodology",
        title="Methodology and Assessment Criteria",
        blocks=({"kind": "paragraph", "block_id": "method-p", "text": "The approved method is described here."},),
    )

    ordered = contract_assembly_module._order_iis_report_sections([assessment], methodology)

    assert [section.section_id for section in ordered] == ["iis-methodology", "assessment"]


class _FakeDatabase:
    def __init__(self):
        self.committed = False

    def commit(self):
        self.committed = True

    def rollback(self):
        self.committed = False


class _FakeReportRepository:
    def __init__(self):
        self.report = {"report_id": "IIS-RPT-BATCH2", "current_version": 1}
        self.version = {
            "report_id": "IIS-RPT-BATCH2",
            "version_number": 1,
            "workflow_status": "DRAFT",
            "audience": "INTERNAL_REVIEWER",
            "classification": "CONFIDENTIAL",
            "contract_hash": "b" * 64,
            "source_snapshot_sha256": "c" * 64,
            "source_snapshot_json": {"snapshot_id": "snapshot-test"},
            "methodology_json": {},
        }

    def lock_report(self, *args, **kwargs):
        return self.report

    def get_version(self, *args, **kwargs):
        return self.version


class _FakeAssemblyRepository:
    def __init__(self):
        self.document = None

    def lock_idempotency(self, *args, **kwargs):
        return None

    def find_document_by_idempotency(self, *args, **kwargs):
        return None

    def get_document(self, *args, **kwargs):
        return self.document

    def insert_document(self, row):
        self.document = dict(row)


def test_iis_pdf_generator_identity_is_system_label_while_authenticated_creator_is_preserved(monkeypatch):
    captured = {}

    def fake_build_report_document(**kwargs):
        captured["generated_by"] = kwargs["generated_by"]
        return None, {
            "document_json": {"test": "document"},
            "document_sha256": "a" * 64,
            "contract_hash": "b" * 64,
            "source_snapshot_sha256": "c" * 64,
            "section_count": 1,
        }

    monkeypatch.setattr(service_assembly_module, "build_report_document", fake_build_report_document)
    monkeypatch.setattr(service_assembly_module, "append_event", lambda *args, **kwargs: None)

    service = ReportAssemblyService.__new__(ReportAssemblyService)
    service.db = _FakeDatabase()
    service.report_repo = _FakeReportRepository()
    service.repo = _FakeAssemblyRepository()
    service._authorized_case = lambda **kwargs: (
        {"assignment_id": "case-assignment-batch2"},
        {"correlation_id": "case-correlation-batch2"},
    )
    service._validate_exact_report_source = lambda *args, **kwargs: None

    result = service.assemble_document(
        workspace_id=7,
        investigation_id="IIS-CASE-BATCH2",
        report_id="IIS-RPT-BATCH2",
        version_number=1,
        payload={
            "idempotency_key": "batch2-generator-identity-test",
            "sections": [{
                "section_id": "executive_summary",
                "title": "Executive Summary",
                "blocks": [{
                    "kind": "paragraph",
                    "block_id": "summary-paragraph",
                    "text": "A bounded summary for generator attribution testing.",
                }],
            }],
        },
        actor_id="1",
        purpose="INTERNAL_REVIEW",
    )

    assert captured["generated_by"] == ReportAssemblyService.GENERATOR_LABEL
    assert result["created_by_user_id"] == "1"
    assert result["created_by_assignment_id"] == "case-assignment-batch2"
    assert service.db.committed is True


class _ReplayAssemblyRepository:
    def __init__(self, replay):
        self.replay = replay

    def lock_idempotency(self, *args, **kwargs):
        return None

    def find_document_by_idempotency(self, *args, **kwargs):
        return self.replay


def test_idempotent_replay_preserves_historical_document_without_rebuilding_it(monkeypatch):
    authored = ReportSection(
        section_id="executive_summary",
        title="Executive Summary",
        blocks=({"kind": "paragraph", "block_id": "summary-p", "text": "The original immutable summary remains unchanged."},),
    )
    historical_methodology = ReportSection(
        section_id="iis-methodology",
        title="Methodology, criteria and limitations",
        blocks=({"kind": "paragraph", "block_id": "method-p", "text": "The historical server-owned methodology remains byte-for-byte preserved."},),
    )
    historical_document = {
        "metadata": {"generated_by": "1"},
        "sections": [
            historical_methodology.model_dump(mode="json"),
            authored.model_dump(mode="json"),
        ],
    }
    replay = {
        "report_id": "IIS-RPT-BATCH2",
        "version_number": 1,
        "document_sha256": sha256_json(historical_document),
        "contract_hash": "b" * 64,
        "source_snapshot_sha256": "c" * 64,
        "created_by_user_id": "1",
        "document_json": historical_document,
    }
    service = ReportAssemblyService.__new__(ReportAssemblyService)
    service.db = _FakeDatabase()
    service.report_repo = _FakeReportRepository()
    service.repo = _ReplayAssemblyRepository(replay)
    service._authorized_case = lambda **kwargs: ({"assignment_id": "assignment"}, {"correlation_id": "correlation"})

    def fail_rebuild(**kwargs):
        raise AssertionError("Historical idempotent replay must not rebuild its immutable document")

    monkeypatch.setattr(service_assembly_module, "build_report_document", fail_rebuild)
    result = service.assemble_document(
        workspace_id=7,
        investigation_id="IIS-CASE-BATCH2",
        report_id="IIS-RPT-BATCH2",
        version_number=1,
        payload={
            "idempotency_key": "batch2-historical-replay-key",
            "sections": [authored.model_dump(mode="json")],
        },
        actor_id="99",
        purpose="INTERNAL_REVIEW",
    )

    assert result is replay
    assert result["document_json"]["metadata"]["generated_by"] == "1"
    assert result["created_by_user_id"] == "1"
    assert service.db.committed is True
