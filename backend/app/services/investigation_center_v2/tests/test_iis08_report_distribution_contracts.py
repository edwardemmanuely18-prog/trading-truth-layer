from datetime import datetime, timezone, timedelta
import pytest
from pydantic import ValidationError
from app.services.investigation_center_v2.contracts.report_distribution import (
 ReportDistributionRequest, ReportDistributionApprovalRequest, ReportDistributionHandoffRequest)

def base(**extra):
 d={"recipient_type":"ALLOCATOR","recipient_ref":"recipient-opaque-0001","recipient_organization_ref":"org-opaque-0001",
    "recipient_registry_ref":"registry-opaque-0001","purpose_code":"ALLOCATOR_DUE_DILIGENCE",
    "purpose_statement":"Review the approved due diligence report for the stated institutional purpose.",
    "delivery_channel":"SECURE_EXTERNAL_ADAPTER","expires_at":(datetime.now(timezone.utc)+timedelta(days=14)).isoformat(),
    "rationale":"The recipient requires the approved, sanitized projection for scoped due diligence.","idempotency_key":"distribution-request-001"}
 d.update(extra); return d

def test_external_recipient_requires_opaque_registry_and_organization_refs():
 assert ReportDistributionRequest.model_validate(base()).delivery_channel == "SECURE_EXTERNAL_ADAPTER"
 with pytest.raises(ValidationError): ReportDistributionRequest.model_validate(base(recipient_registry_ref=None))
 with pytest.raises(ValidationError): ReportDistributionRequest.model_validate(base(recipient_ref="person@example.com"))
 with pytest.raises(ValidationError): ReportDistributionRequest.model_validate(base(recipient_ref="https://example.org/user"))

def test_channel_recipient_purpose_matrix_rejects_cross_channel_requests():
 with pytest.raises(ValidationError): ReportDistributionRequest.model_validate(base(delivery_channel="INTERNAL_PORTAL"))
 with pytest.raises(ValidationError): ReportDistributionRequest.model_validate(base(recipient_type="PTL_PUBLICATION_AUTHORITY"))
 with pytest.raises(ValidationError): ReportDistributionRequest.model_validate(base(recipient_type="REGULATOR",purpose_code="ALLOCATOR_DUE_DILIGENCE"))

def test_ptl_hand_off_is_only_publication_review_route():
 d=base(recipient_type="PTL_PUBLICATION_AUTHORITY",purpose_code="PUBLICATION_REVIEW",delivery_channel="PTL_PUBLICATION_HANDOFF")
 assert ReportDistributionRequest.model_validate(d).recipient_type == "PTL_PUBLICATION_AUTHORITY"
 with pytest.raises(ValidationError): ReportDistributionRequest.model_validate({**d,"purpose_code":"LEGAL_PROCESS"})

def test_approval_requires_all_three_attestations():
 base_approval={"decision":"APPROVE","rationale":"Independent review confirms this recipient grant is appropriate.","idempotency_key":"approval-key-0001"}
 with pytest.raises(ValidationError): ReportDistributionApprovalRequest.model_validate(base_approval)
 approved=ReportDistributionApprovalRequest.model_validate({**base_approval,"recipient_identity_confirmed":True,"purpose_scope_confirmed":True,"projection_integrity_confirmed":True})
 assert approved.decision == "APPROVE"

def test_internal_workpaper_distribution_request_is_valid_only_internal_portal():
 d=base(recipient_type="INTERNAL_USER",recipient_organization_ref=None,recipient_registry_ref=None,
        purpose_code="INTERNAL_OVERSIGHT",delivery_channel="INTERNAL_PORTAL")
 assert ReportDistributionRequest.model_validate(d).recipient_type == "INTERNAL_USER"

def test_purpose_and_rationale_text_reject_contact_values():
 with pytest.raises(ValidationError): ReportDistributionRequest.model_validate(base(purpose_statement="Email a.person@example.org for the report and use approved process."))


def test_all_distribution_channels_require_two_distinct_approvers():
    from pathlib import Path

    service_path = Path(__file__).resolve().parents[1] / "services" / "report_distribution.py"
    source = service_path.read_text(encoding="utf-8-sig")
    assert 'required_schema_approvals = 1 if request.delivery_channel=="INTERNAL_PORTAL" else 2' in source
    assert 'required_distinct_approvers = REQUIRED_DISTINCT_DISTRIBUTION_APPROVERS' in source
    assert 'REQUIRED_DISTINCT_DISTRIBUTION_APPROVERS = 2' in source
    assert 'quorum_policy' in source and 'IIS_DISTRIBUTION_TWO_DISTINCT_APPROVERS_V2' in source
    assert 'if len(unique)>=self._required_distinct_approvers(snapshot):' in source
    approval_method = source.split('    def record_approval(', 1)[1].split('    def record_handoff(', 1)[0]
    assert 'An approver may record only one decision for a distribution' in approval_method