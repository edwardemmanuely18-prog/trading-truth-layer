from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from pypdf import PdfReader
from reportlab.platypus import Paragraph

from app.services.pdf.common import institutional_payload_report as payload_report
from app.services.pdf.common.institutional_tables import build_table
from app.services.report_registry.verification_page import build_verification_page
from app.services.report_registry.models import ReportType
from app.services.report_registry.registry import _PREFIX


def _write_acceptance_pdf(filename: str, pdf_bytes: bytes) -> None:
    output_dir = os.getenv("TTL_REPORT_ACCEPTANCE_ARTIFACT_DIR")
    if not output_dir:
        return
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / filename).write_bytes(pdf_bytes)


def test_institutional_tables_wrap_text_repeat_headers_and_reject_ragged_rows() -> None:
    long_value = "Evidence provenance " * 30
    table = build_table(
        [
            ["Reference", "Description"],
            ["EV-001", long_value],
        ]
    )

    assert table.repeatRows == 1
    assert isinstance(table._cellvalues[0][0], Paragraph)
    assert isinstance(table._cellvalues[1][1], Paragraph)

    with pytest.raises(ValueError, match="expected 2"):
        build_table([["Reference", "Description"], ["EV-001"]])


def test_new_report_types_have_stable_registry_prefixes() -> None:
    assert _PREFIX[ReportType.AUDIT] == "AUD"
    assert _PREFIX[ReportType.DUE_DILIGENCE] == "DDL"
    assert _PREFIX[ReportType.VERIFICATION] == "VRF"


def test_report_center_payload_pdf_is_registered_and_contains_final_verification_page(monkeypatch) -> None:
    class FakeRegistry:
        def __init__(self, _db) -> None:
            self.finalized = None

        def reserve_report(self, *, report_type, workspace_id):
            assert report_type is ReportType.AUDIT
            assert workspace_id == 41
            return SimpleNamespace(
                report_id="AUD-20261224-AB12CD34",
                verification_url="https://reports.example.test/report/AUD-20261224-AB12CD34/private",
            )

        def finalize_report(self, **kwargs):
            self.finalized = kwargs
            return SimpleNamespace(
                report_id="AUD-20261224-AB12CD34",
                sha256=sha256(kwargs["pdf_bytes"]).hexdigest(),
            )

    registry = FakeRegistry(object())
    monkeypatch.setattr(payload_report, "ReportRegistryService", lambda _db: registry)

    source_payload = {
        "report_metadata": {"report_type": "AUDIT", "version": "1.0"},
        "summary": {"claims": 3, "audit_events": 1, "governance_score": 100},
        "audit_events": [
            {
                "id": 42,
                "event_type": "CLAIM_LOCKED",
                "entity_type": "CLAIM",
                "entity_id": "CLM-42",
                "detail": "Canonical lifecycle event",
            }
        ],
        "additional_section": {"retention": "365 days"},
    }

    pdf_buffer, filename = payload_report.build_payload_report_pdf(
        workspace_id=41,
        db=object(),
        payload_builder=lambda _workspace_id, _db: source_payload,
        report_type=ReportType.AUDIT,
        report_title="Institutional Audit Report",
        report_subtitle="Governance and Integrity Oversight",
        classification="CONFIDENTIAL — INSTITUTIONAL AUDIT REPORT",
        file_prefix="audit_report",
    )

    pdf_bytes = pdf_buffer.getvalue()
    _write_acceptance_pdf("reportlab-audit-report-sample.pdf", pdf_bytes)
    assert filename == "audit_report_41.pdf"
    assert pdf_bytes.startswith(b"%PDF-")
    assert registry.finalized is not None
    assert registry.finalized["pdf_bytes"] == pdf_bytes
    assert registry.finalized["metadata"]["source_snapshot_sha256"] == sha256(
        json.dumps(
            source_payload,
            default=str,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()

    reader = PdfReader(BytesIO(pdf_bytes), strict=True)
    assert len(reader.pages) >= 3
    assert len(reader.pages[0].images) >= 1
    assert len(reader.pages[-1].images) >= 1
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Institutional Audit Report" in text
    assert "CLAIM_LOCKED" in text
    assert "Canonical lifecycle event" in text
    assert "AUD-20261224-AB12CD34" in text
    assert "https://reports.example.test/report/AUD-20261224-AB12CD34/private" in text
    assert "Independent report verification" in text



def test_private_registry_page_exposes_only_identity_and_fingerprint() -> None:
    restricted_report = SimpleNamespace(
        metadata_json={
            "public_access": False,
            "classification": "CONFIDENTIAL",
            "internal_finding": "PRIVATE_FINDING_DO_NOT_EXPOSE",
            "investigation_summary": "PRIVATE_SUMMARY_DO_NOT_EXPOSE",
        },
        report_id="AUD-20261224-PRIVATE01",
        report_title="Institutional Audit Report",
        report_type="AUDIT",
        status="GENERATED",
        workspace_id=41,
        generated_at=None,
        sha256="a" * 64,
        file_size=2048,
    )

    html = build_verification_page(restricted_report, include_download=False)

    assert "AUD-20261224-PRIVATE01" in html
    assert "a" * 64 in html
    assert "PRIVATE_FINDING_DO_NOT_EXPOSE" not in html
    assert "PRIVATE_SUMMARY_DO_NOT_EXPOSE" not in html
    assert "CONFIDENTIAL" not in html
    assert "/download" not in html
    assert "Download Registered PDF" not in html


def test_new_registry_reservations_are_private_unless_explicitly_public(monkeypatch) -> None:
    import app.services.report_registry.report_registry_service as service_module
    from app.services.report_registry.models import ReportType
    from app.services.report_registry.report_registry_service import ReportRegistryService

    monkeypatch.setattr(service_module, "generate_report_id", lambda _kind: "AUD-20261224-PRIVATE01")
    monkeypatch.setattr(
        service_module,
        "build_private_report_verification_url",
        lambda *, report_id: f"https://ttl.example.test/report/{report_id}/private",
    )
    monkeypatch.setattr(
        service_module,
        "build_report_verification_url",
        lambda *, report_id: f"https://ttl.example.test/report/{report_id}",
    )

    service = ReportRegistryService(object())
    private_report = service.reserve_report(report_type=ReportType.AUDIT, workspace_id=41)
    public_report = service.reserve_report(
        report_type=ReportType.CLAIM,
        workspace_id=41,
        public_access=True,
    )

    assert private_report.metadata["public_access"] is False
    assert private_report.verification_url.endswith("/private")
    assert public_report.metadata["public_access"] is True
    assert not public_report.verification_url.endswith("/private")

def test_shared_pdf_footer_remains_family_neutral_for_guidebook_publications() -> None:
    from app.services.pdf.common.institutional_header_footer import _draw_footer_page

    class RecordingCanvas:
        def __init__(self) -> None:
            self.text: list[str] = []

        def setFont(self, *_args, **_kwargs) -> None:
            pass

        def setFillColor(self, *_args, **_kwargs) -> None:
            pass

        def drawRightString(self, _x, _y, value: str) -> None:
            self.text.append(value)

    canvas = RecordingCanvas()
    _draw_footer_page(canvas, 2)

    assert canvas.text == ["TTL  |  Page 2"]
    assert "INSTITUTIONAL REPORT" not in canvas.text[0]
    assert "TTL VERIFIED" not in canvas.text[0]
