from __future__ import annotations

from app.services.billing_v2.processor.contracts import (
    ManualReviewRequired,
    PermanentProcessorError,
    RetryableProcessorError,
)


def test_permanent_processor_error_preserves_specific_code() -> None:
    error = PermanentProcessorError("paddle_customer_create_rejected:invalid_api_key")

    assert error.code == "paddle_customer_create_rejected:invalid_api_key"
    assert str(error) == "paddle_customer_create_rejected:invalid_api_key"


def test_retryable_processor_error_preserves_specific_code() -> None:
    error = RetryableProcessorError("ambiguous_customer_create_lookup_temporarily_unavailable")

    assert error.code == "ambiguous_customer_create_lookup_temporarily_unavailable"


def test_manual_review_error_preserves_specific_code() -> None:
    error = ManualReviewRequired("checkout_billing_contact_missing")

    assert error.code == "checkout_billing_contact_missing"


def test_processor_error_defaults_remain_stable() -> None:
    assert PermanentProcessorError().code == "processor_permanent_error"
    assert RetryableProcessorError().code == "processor_retryable_error"
    assert ManualReviewRequired().code == "processor_manual_review_required"


def test_processor_error_code_is_sanitized_and_bounded() -> None:
    error = PermanentProcessorError("Invalid Paddle response: " + ("X" * 120))

    assert len(error.code) <= 80
    assert " " not in error.code
    assert error.code.startswith("invalid_paddle_response")
