from __future__ import annotations

import os

os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest

from app.services.billing_v2.processor.contracts import ManualReviewRequired
from app.services.billing_v2.processor import worker


PRICE_ID = "pri_" + "a" * 26
PRODUCT_ID = "pro_" + "b" * 26


class _Client:
    def __init__(self, price):
        self.price = price
        self.requested = []

    def get_price(self, price_id):
        self.requested.append(price_id)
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


def _price(**overrides):
    price = {
        "id": PRICE_ID,
        "product_id": PRODUCT_ID,
        "status": "active",
        "unit_price": {"amount": "99900", "currency_code": "USD"},
        "billing_cycle": {"interval": "month", "frequency": 1},
        # A free trial is intentionally not compared to the recurring amount.
        "trial_period": {
            "interval": "day",
            "frequency": 30,
            "requires_payment_method": True,
            "unit_price": None,
        },
    }
    price.update(overrides)
    return price


def test_exact_active_recurring_price_matches_catalogue_with_free_trial():
    client = _Client(_price())

    worker._assert_paddle_price_matches_catalogue(client, _checkout())

    assert client.requested == [PRICE_ID]


@pytest.mark.parametrize(
    ("price", "checkout", "error"),
    [
        (_price(id="pri_" + "c" * 26), _checkout(), "provider_price_identity_mismatch"),
        (_price(product_id="pro_" + "d" * 26), _checkout(), "provider_price_product_mismatch"),
        (
            _price(unit_price={"amount": "0", "currency_code": "USD"}),
            _checkout(),
            "provider_price_amount_mismatch",
        ),
        (
            _price(unit_price={"amount": "99900", "currency_code": "EUR"}),
            _checkout(),
            "provider_price_currency_mismatch",
        ),
        (
            _price(billing_cycle={"interval": "year", "frequency": 1}),
            _checkout(),
            "provider_price_billing_cycle_mismatch",
        ),
        (_price(status="archived"), _checkout(), "provider_price_not_active"),
        (
            _price(unit_price={"amount": "99900.00", "currency_code": "USD"}),
            _checkout(),
            "provider_price_amount_invalid",
        ),
    ],
)
def test_price_binding_mismatches_fail_closed(price, checkout, error):
    client = _Client(price)

    with pytest.raises(ManualReviewRequired, match=error):
        worker._assert_paddle_price_matches_catalogue(client, checkout)


def test_missing_or_invalid_local_catalogue_amount_fails_before_provider_lookup():
    client = _Client(_price())

    with pytest.raises(ManualReviewRequired, match="checkout_catalogue_amount_invalid"):
        worker._assert_paddle_price_matches_catalogue(
            client,
            _checkout(amount_minor=None),
        )

    assert client.requested == []


def test_free_trial_amount_is_not_used_as_recurring_price():
    client = _Client(_price(
        unit_price={"amount": "99900", "currency_code": "USD"},
        trial_period={
            "interval": "day",
            "frequency": 30,
            "requires_payment_method": True,
            "unit_price": None,
        },
    ))

    worker._assert_paddle_price_matches_catalogue(client, _checkout())

    assert client.requested == [PRICE_ID]
