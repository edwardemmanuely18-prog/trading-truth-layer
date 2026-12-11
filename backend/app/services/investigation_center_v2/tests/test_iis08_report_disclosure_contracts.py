import pytest
from pydantic import ValidationError
from app.services.investigation_center_v2.contracts.report_disclosure import ReportDisclosureRequest

def _payload(**overrides):
    value = {"disclosure_layer":"EXECUTIVE_SUMMARY", "recipient_class":"ALLOCATOR", "rationale":"Prepare an authorized allocator-facing review projection.", "idempotency_key":"disclosure-key-0001"}
    value.update(overrides)
    return value

def test_detailed_workpapers_are_internal_reviewer_only():
    with pytest.raises(ValidationError):
        ReportDisclosureRequest.model_validate(_payload(disclosure_layer="DETAILED_WORKPAPERS", recipient_class="MANAGEMENT"))

def test_rfc6901_additional_redaction_pointer_is_validated():
    request = ReportDisclosureRequest.model_validate(_payload(additional_redactions=[{"pointer":"/sections/0/body", "reason_code":"OTHER", "rationale":"Remove a sensitive excerpt from this projection."}]))
    assert request.additional_redactions[0].pointer == "/sections/0/body"
    with pytest.raises(ValidationError):
        ReportDisclosureRequest.model_validate(_payload(additional_redactions=[{"pointer":"/sections/~2bad", "reason_code":"OTHER", "rationale":"Remove a sensitive excerpt from this projection."}]))

def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        ReportDisclosureRequest.model_validate(_payload(uncontrolled_publication=True))
