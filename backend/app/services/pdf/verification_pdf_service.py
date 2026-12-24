from app.services.pdf.common.institutional_payload_report import build_payload_report_pdf
from app.services.report_registry.models import ReportType
from app.services.reports.verification_report_service import build_verification_report_payload


def build_verification_pdf(workspace_id, db):
    return build_payload_report_pdf(
        workspace_id=workspace_id,
        db=db,
        payload_builder=build_verification_report_payload,
        report_type=ReportType.VERIFICATION,
        report_title="Institutional Verification Report",
        report_subtitle="Canonical Claim and Evidence Verification",
        classification="CONFIDENTIAL — INSTITUTIONAL VERIFICATION REPORT",
        file_prefix="verification_report",
    )
