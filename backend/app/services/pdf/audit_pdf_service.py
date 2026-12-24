from app.services.pdf.common.institutional_payload_report import build_payload_report_pdf
from app.services.report_registry.models import ReportType
from app.services.reports.audit_report_service import build_audit_report_payload


def build_audit_pdf(workspace_id, db):
    return build_payload_report_pdf(
        workspace_id=workspace_id,
        db=db,
        payload_builder=build_audit_report_payload,
        report_type=ReportType.AUDIT,
        report_title="Institutional Audit Report",
        report_subtitle="Governance and Integrity Oversight",
        classification="CONFIDENTIAL — INSTITUTIONAL AUDIT REPORT",
        file_prefix="audit_report",
    )
