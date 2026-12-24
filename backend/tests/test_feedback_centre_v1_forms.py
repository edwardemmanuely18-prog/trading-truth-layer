from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.feedback_centre_v1 import FeedbackCreateRequest
from app.services.feedback_centre_v1.forms import (
    FORM_VERSION,
    get_feedback_form_catalogue,
    validate_form_answers,
    validate_form_version,
)


def _base_payload(**overrides):
    payload = {
        "feedback_type_code": "positive_feedback",
        "sentiment_code": "positive",
        "product_area_code": "dashboard",
        "title": "Helpful dashboard",
        "description": "The overview is easier to understand.",
    }
    payload.update(overrides)
    return payload


def test_feedback_request_accepts_versioned_form_answers():
    request = FeedbackCreateRequest.model_validate(
        _base_payload(
            route_key="dashboard.overview",
            release_identifier="2.4.0",
            form_answers={
                "what_worked_well": "Clearer status summary",
                "benefit": "Less time spent finding recent activity.",
            },
        )
    )

    assert request.form_answers == {
        "what_worked_well": "Clearer status summary",
        "benefit": "Less time spent finding recent activity.",
    }
    assert request.route_key == "dashboard.overview"
    assert request.release_identifier == "2.4.0"


@pytest.mark.parametrize(
    "answers",
    [
        {"unknown_field": "not allowed"},
        {"what_worked_well": 12},
        {"what_worked_well": "x" * 2001},
    ],
)
def test_feedback_request_rejects_invalid_dynamic_answers(answers):
    with pytest.raises((ValidationError, ValueError)):
        FeedbackCreateRequest.model_validate(
            _base_payload(form_answers=answers)
        )


def test_feedback_request_rejects_answers_for_another_feedback_type():
    with pytest.raises(ValidationError):
        FeedbackCreateRequest.model_validate(
            _base_payload(
                feedback_type_code="positive_feedback",
                form_answers={"issue_summary": "This belongs to negative experience."},
            )
        )


def test_bug_report_requires_expected_actual_and_reproduction_fields():
    with pytest.raises(ValidationError) as exc:
        FeedbackCreateRequest.model_validate(
            _base_payload(
                feedback_type_code="bug_report",
                title="Save action fails",
                description="The save action does not complete.",
            )
        )

    assert "FEEDBACK_BUG_REPORT_REQUIRED_FIELDS" in str(exc.value)


def test_bug_report_accepts_required_common_fields_and_type_specific_answers():
    request = FeedbackCreateRequest.model_validate(
        _base_payload(
            feedback_type_code="bug_report",
            title="Save action fails",
            description="The save action does not complete.",
            expected_outcome="The record should save.",
            actual_outcome="The page shows an error.",
            reproduction_steps="1. Open the record. 2. Select Save.",
            form_answers={"workaround": "Refresh the page and retry."},
        )
    )

    assert request.feedback_type_code == "bug_report"
    assert request.form_answers["workaround"] == "Refresh the page and retry."


@pytest.mark.parametrize(
    "route_key",
    [
        "https://example.com/dashboard",
        "dashboard.overview?token=secret",
        "../admin",
        "unknown.surface",
    ],
)
def test_feedback_request_rejects_unapproved_context_route(route_key):
    with pytest.raises(ValidationError):
        FeedbackCreateRequest.model_validate(
            _base_payload(route_key=route_key)
        )


@pytest.mark.parametrize(
    "release_identifier",
    [
        "2.4.0?secret=abc",
        "release/2.4",
        "../prod",
        "x" * 81,
    ],
)
def test_feedback_request_rejects_unsafe_release_identifiers(release_identifier):
    with pytest.raises(ValidationError):
        FeedbackCreateRequest.model_validate(
            _base_payload(release_identifier=release_identifier)
        )


def test_security_privacy_submission_is_rejected_from_ordinary_intake():
    with pytest.raises(ValidationError) as exc:
        FeedbackCreateRequest.model_validate(
            _base_payload(feedback_type_code="security_privacy")
        )

    assert "restricted intake flow" in str(exc.value)


def test_form_version_is_explicit_and_unknown_versions_fail_closed():
    assert FORM_VERSION == "1.0"
    assert validate_form_version("1.0") == "1.0"

    with pytest.raises(ValueError, match="FEEDBACK_FORM_VERSION_UNSUPPORTED"):
        validate_form_version("2.0")


def test_form_answers_are_bounded_by_field_count_and_individual_field_length():
    with pytest.raises(ValueError, match="at most 12"):
        validate_form_answers(
            "positive_feedback",
            {f"field_{index}": "x" for index in range(13)},
        )

    with pytest.raises(ValueError, match="FEEDBACK_FORM_FIELD_TOO_LONG:what_worked_well"):
        validate_form_answers(
            "positive_feedback",
            {"what_worked_well": "x" * 2001},
        )


def test_catalogue_declares_version_and_keeps_attachments_disabled():
    catalogue = get_feedback_form_catalogue()

    assert catalogue["version"] == "1.0"
    assert catalogue["attachments"]["enabled"] is False
    assert catalogue["context_capture"]["capture_query_strings"] is False
    assert catalogue["context_capture"]["capture_page_content"] is False
    assert catalogue["security_privacy"]["ordinary_intake_available"] is False
