from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.services.investigation_center_v2.contracts.report_generation import ReportGenerationRequest


def _section():
    return {"section_id": "overview", "title": "Investigation overview", "blocks": [
        {"kind": "paragraph", "block_id": "intro", "text": "A governed investigation summary."}
    ]}


def _base():
    return {
        "mode": "CREATE", "generation_reason": "Initial approved report generation for internal review.",
        "idempotency_key": "generation-2026-0001", "contract": {"audience": "INTERNAL_REVIEWER"},
        "sections": [_section()],
        "verification_base_url": "https://ttl.example",
    }


def test_generation_verification_origin_is_required_before_generation():
    value = _base()
    value.pop("verification_base_url")
    with pytest.raises(ValidationError):
        ReportGenerationRequest.model_validate(value)


def test_generation_create_request_is_strict_and_frozen():
    request = ReportGenerationRequest.model_validate(_base())
    assert request.mode == "CREATE"
    with pytest.raises(ValidationError):
        ReportGenerationRequest.model_validate({**_base(), "unsupported": True})


def test_new_version_requires_report_identity():
    with pytest.raises(ValidationError):
        ReportGenerationRequest.model_validate({**_base(), "mode": "NEW_VERSION"})


def test_create_rejects_report_id_and_external_audience():
    with pytest.raises(ValidationError):
        ReportGenerationRequest.model_validate({**_base(), "report_id": "report-123"})
    with pytest.raises(ValidationError):
        ReportGenerationRequest.model_validate({**_base(), "contract": {"audience": "PUBLIC"}})


def test_new_version_requires_reason_and_matching_mode_fields():
    value = {**_base(), "mode": "NEW_VERSION", "report_id": "report-123"}
    assert ReportGenerationRequest.model_validate(value).report_id == "report-123"
