from app.services.pdf.common.institutional_payload_report import build_payload_report_pdf
from app.services.report_registry.models import ReportType
from app.services.reports.due_diligence_report_service import build_due_diligence_report_payload


def build_due_diligence_pdf(workspace_id, db):
    return build_payload_report_pdf(
        workspace_id=workspace_id,
        db=db,
        payload_builder=build_due_diligence_report_payload,
        report_type=ReportType.DUE_DILIGENCE,
        report_title="Institutional Due Diligence Report",
        report_subtitle="Workspace Trust, Evidence and Risk Assessment",
        classification="CONFIDENTIAL — INSTITUTIONAL DUE DILIGENCE REPORT",
        file_prefix="due_diligence_report",
    )
