from __future__ import annotations

import pytest

from app.services.billing_v2.processor import worker
from app.services.billing_v2.processor.contracts import (
    ManualReviewRequired,
    RetryableProcessorError,
)


PRICE_ID = "pri_" + "a" * 26
PRODUCT_ID = "pro_" + "b" * 26


class _Client:
    def __init__(self, price=None, error=None):
        self.price = price or {
            "id": PRICE_ID,
            "product_id": PRODUCT_ID,
            "status": "active",
            "unit_price": {"amount": "99900", "currency_code": "USD"},
            "billing_cycle": {"interval": "month", "frequency": 1},
            # A free initial trial must not be confused with a zero recurring price.
            "trial_period": {
                "interval": "day",
                "frequency": 30,
                "requires_payment_method": True,
                "unit_price": None,
            },
        }
        self.error = error
        self.calls = []

    def get_price(self, price_id):
        self.calls.append(price_id)
        if self.error:
            raise self.error
        return {"data": self.price}


def _checkout(**overrides):
    row = {
        "paddle_price_id": PRICE_ID,
        "paddle_product_id": PRODUCT_ID,
        "amount_minor": 99900,
        "currency": "USD",
        "billing_interval": "month",
    }
    row.update(overrides)
    return row


def test_live_paddle_price_matches_published_ttl_snapshot():
    client = _Client()

    result = worker._assert_paddle_price_matches_catalogue(client, _checkout())

    assert result is None
    assert client.calls == [PRICE_ID]


def test_free_trial_zero_initial_due_does_not_fail_recurring_price_validation():
    client = _Client()

    worker._assert_paddle_price_matches_catalogue(client, _checkout())


@pytest.mark.parametrize(
    ("patch", "expected_code"),
    [
        ({"id": "pri_" + "z" * 26}, "provider_price_identity_mismatch"),
        ({"product_id": "pro_" + "z" * 26}, "provider_price_product_mismatch"),
        ({"status": "archived"}, "provider_price_not_active"),
        ({"unit_price": {"amount": "0", "currency_code": "USD"}}, "provider_price_amount_mismatch"),
        ({"unit_price": {"amount": "99900", "currency_code": "EUR"}}, "provider_price_currency_mismatch"),
        ({"billing_cycle": {"interval": "year", "frequency": 1}}, "provider_price_billing_cycle_mismatch"),
        ({"billing_cycle": {"interval": "month", "frequency": 12}}, "provider_price_billing_cycle_mismatch"),
    ],
)
def test_live_provider_price_mismatch_fails_closed(patch, expected_code):
    price = {
        "id": PRICE_ID,
        "product_id": PRODUCT_ID,
        "status": "active",
        "unit_price": {"amount": "99900", "currency_code": "USD"},
        "billing_cycle": {"interval": "month", "frequency": 1},
        "trial_period": None,
    }
    price.update(patch)
    client = _Client(price=price)

    with pytest.raises(ManualReviewRequired) as raised:
        worker._assert_paddle_price_matches_catalogue(client, _checkout())

    assert raised.value.code == expected_code


def test_invalid_ttl_catalogue_amount_fails_before_paddle_lookup():
    client = _Client()

    with pytest.raises(ManualReviewRequired, match="checkout_catalogue_amount_invalid"):
        worker._assert_paddle_price_matches_catalogue(
            client,
            _checkout(amount_minor=None),
        )

    assert client.calls == []


def test_provider_price_not_found_requires_manual_review():
    from app.services.billing_v2.paddle.client import PaddleV2APIError

    client = _Client(error=PaddleV2APIError(404, "price_not_found"))

    with pytest.raises(ManualReviewRequired, match="provider_price_lookup_rejected"):
        worker._assert_paddle_price_matches_catalogue(client, _checkout())


def test_provider_price_transport_failure_is_retryable():
    from app.services.billing_v2.paddle.client import PaddleV2APIError

    client = _Client(error=PaddleV2APIError(0, "provider_transport_error"))

    with pytest.raises(RetryableProcessorError, match="provider_price_lookup_unavailable"):
        worker._assert_paddle_price_matches_catalogue(client, _checkout())
