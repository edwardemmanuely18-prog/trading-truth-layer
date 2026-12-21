from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


BACKEND_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = BACKEND_ROOT / "scripts" / "configure_ttl_billing_v2_free_trials.py"
SPEC = importlib.util.spec_from_file_location("ttl_billing_v2_free_trial_audit", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)


def _catalogue_row(*, amount_minor: int = 99900, currency: str = "USD") -> dict:
    return {
        "plan_key": "institutional",
        "billing_interval": "month",
        "paddle_price_id": "pri_" + "a" * 26,
        "paddle_product_id": "pro_" + "b" * 26,
        "amount_minor": amount_minor,
        "currency": currency,
    }


def _provider_price(
    *,
    amount: str = "99900",
    currency_code: str = "USD",
    product_id: str = "pro_" + "b" * 26,
    interval: str = "month",
    frequency: int = 1,
    trial_period=None,
) -> dict:
    return {
        "id": "pri_" + "a" * 26,
        "product_id": product_id,
        "status": "active",
        "billing_cycle": {"interval": interval, "frequency": frequency},
        "unit_price": {"amount": amount, "currency_code": currency_code},
        "trial_period": trial_period,
    }


def test_usd_999_provider_price_matches_ttl_minor_units_without_scaling():
    state = AUDIT._validate_remote_price(
        _catalogue_row(amount_minor=99900),
        _provider_price(amount="99900"),
    )
    assert state == "missing"


def test_configured_free_trial_is_recognized_without_changing_recurring_price():
    trial = {
        "interval": "day",
        "frequency": 30,
        "requires_payment_method": True,
        "unit_price": None,
    }
    state = AUDIT._validate_remote_price(
        _catalogue_row(amount_minor=99900),
        _provider_price(amount="99900", trial_period=trial),
    )
    assert state == "configured"


@pytest.mark.parametrize(
    ("row", "price", "message"),
    [
        (_catalogue_row(amount_minor=99900), _provider_price(amount="0"), "amount mismatch"),
        (_catalogue_row(amount_minor=99900), _provider_price(amount="999"), "amount mismatch"),
        (_catalogue_row(amount_minor=99900), _provider_price(currency_code="EUR"), "currency mismatch"),
        (_catalogue_row(amount_minor=99900), _provider_price(interval="year"), "billing cycle mismatch"),
        (_catalogue_row(amount_minor=99900), _provider_price(product_id="pro_" + "c" * 26), "product binding mismatch"),
    ],
)
def test_provider_price_mismatches_fail_closed(row, price, message):
    with pytest.raises(RuntimeError, match=message):
        AUDIT._validate_remote_price(row, price)


def test_trial_state_accepts_only_the_expected_payment_method_required_trial():
    assert AUDIT._trial_state({
        "trial_period": {
            "interval": "day",
            "frequency": 30,
            "requires_payment_method": True,
            "unit_price": None,
        }
    }) == "configured"

    with pytest.raises(RuntimeError, match="different trial configuration"):
        AUDIT._trial_state({
            "trial_period": {
                "interval": "day",
                "frequency": 30,
                "requires_payment_method": False,
                "unit_price": None,
            }
        })
