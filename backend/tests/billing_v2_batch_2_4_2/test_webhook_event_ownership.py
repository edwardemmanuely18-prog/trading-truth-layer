from __future__ import annotations

from datetime import datetime, timezone
import os

# The worker module loads application settings at import time. Tests use a
# syntactically valid, non-routable placeholder when no test DB is configured.
os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest

from app.services.billing_v2.paddle.ownership import (
    EventOwnership,
    classify_v2_event_ownership,
)
from app.services.billing_v2.processor.contracts import ManualReviewRequired
from app.services.billing_v2.processor import worker


SUB = "sub_" + "s" * 26
TXN = "txn_" + "t" * 26
CTM = "ctm_" + "c" * 26
PRO = "pro_" + "p" * 26
PRI = "pri_" + "r" * 26
CHECKOUT = "c02160ba-dfab-4971-8586-3eb8f8747a0c"
BILLING = "b02160ba-dfab-4971-8586-3eb8f8747a0c"
PLAN = "c02160ba-dfab-4971-8586-3eb8f8747a0c"
PRICE = "d02160ba-dfab-4971-8586-3eb8f8747a0c"


class _Result:
    def __init__(self, *, row=None, scalar=False):
        self.row = row
        self.scalar = scalar

    def mappings(self):
        return self

    def first(self):
        return self.row

    def scalar_one(self):
        return self.scalar


class _DB:
    """Small deterministic SQL responder; it does not emulate PostgreSQL."""

    def __init__(self, *, subscriptions=None, transactions=None, prices=None,
                 products=None, customers=None, checkouts=None, plan_prices=None):
        self.subscriptions = subscriptions or {}
        self.transactions = transactions or set()
        self.prices = prices or {}
        self.products = products or set()
        self.customers = customers or {}
        self.checkouts = checkouts or {}
        self.plan_prices = plan_prices or {}
        self.calls = []

    def execute(self, statement, params=None):
        sql = str(statement)
        params = params or {}
        self.calls.append((sql, params))
        if "FROM public.ttl_subscriptions_v2" in sql:
            key = params.get("subscription_id")
            return _Result(row=self.subscriptions.get(key))
        if "FROM public.ttl_billing_transactions_v2" in sql:
            return _Result(scalar=params.get("transaction_id") in self.transactions)
        if "FROM public.ttl_price_versions_v2 pr" in sql:
            return _Result(row=self.prices.get(params.get("price_id")))
        if "SELECT EXISTS (SELECT 1 FROM public.ttl_plan_versions_v2" in sql:
            return _Result(scalar=params.get("product_id") in self.products)
        if "FROM public.ttl_paddle_customers_v2" in sql:
            return _Result(row=self.customers.get(params.get("customer_id")))
        if "FROM public.ttl_checkout_attempts_v2 c" in sql:
            return _Result(row=self.checkouts.get(params.get("checkout_attempt_id")))
        if "FROM public.ttl_billing_accounts_v2 a" in sql:
            key = (
                params.get("billing_account_id"),
                params.get("plan_version_id"),
                params.get("price_version_id"),
            )
            return _Result(row=self.plan_prices.get(key))
        raise AssertionError(f"Unexpected ownership query: {sql}")


def _price_row():
    return {
        "price_version_id": PRICE,
        "plan_version_id": PLAN,
        "paddle_price_id": PRI,
        "paddle_product_id": PRO,
        "plan_key": "professional",
    }


def _checkout_row():
    return {
        "checkout_attempt_id": CHECKOUT,
        "billing_account_id": BILLING,
        "plan_version_id": PLAN,
        "price_version_id": PRICE,
        "paddle_price_id": PRI,
        "paddle_product_id": PRO,
    }


def test_legacy_v1_subscription_is_ignored_without_entering_retry_path():
    db = _DB()
    result = classify_v2_event_ownership(
        db,
        event_type="subscription.updated",
        data={"id": SUB, "customer_id": CTM, "items": [{"price": {"id": "pri_" + "v" * 26, "product_id": "pro_" + "v" * 26}}]},
    )
    assert result == EventOwnership(False, "ignored_non_v2", "no_v2_resource_mapping")


def test_existing_v2_subscription_is_authoritative_ownership_evidence():
    db = _DB(subscriptions={SUB: {"subscription_id": "local-subscription"}})
    result = classify_v2_event_ownership(
        db, event_type="subscription.updated", data={"id": SUB, "status": "active"}
    )
    assert result.is_v2 is True
    assert result.result_code == "v2_existing_subscription"


def test_subscription_created_can_be_correlated_by_originating_v2_transaction():
    db = _DB(transactions={TXN})
    result = classify_v2_event_ownership(
        db,
        event_type="subscription.created",
        data={"id": SUB, "transaction_id": TXN, "status": "active"},
    )
    assert result.is_v2 is True
    assert result.result_code == "v2_originating_transaction"


def test_v2_transaction_custom_data_maps_to_database_owned_checkout():
    db = _DB(checkouts={CHECKOUT: _checkout_row()})
    result = classify_v2_event_ownership(
        db,
        event_type="transaction.completed",
        data={
            "id": TXN,
            "customer_id": CTM,
            "custom_data": {
                "ttl_checkout_attempt_id": CHECKOUT,
                "ttl_billing_account_ref": BILLING,
                "ttl_plan_version_ref": PLAN,
                "ttl_price_version_ref": PRICE,
            },
            "items": [{"price": {"id": PRI, "product_id": PRO}}],
        },
    )
    assert result.is_v2 is True
    assert result.result_code == "v2_checkout_reference"


def test_v2_subscription_custom_data_copied_from_transaction_is_accepted():
    db = _DB(checkouts={CHECKOUT: _checkout_row()})
    result = classify_v2_event_ownership(
        db,
        event_type="subscription.created",
        data={
            "id": SUB,
            "transaction_id": TXN,
            "customer_id": CTM,
            "custom_data": {
                "ttl_checkout_attempt_id": CHECKOUT,
                "ttl_billing_account_ref": BILLING,
                "ttl_plan_version_ref": PLAN,
                "ttl_price_version_ref": PRICE,
            },
            "items": [{"price": {"id": PRI, "product_id": PRO}}],
        },
    )
    assert result.is_v2 is True


def test_partial_or_unresolvable_ttl_marker_requires_manual_review():
    db = _DB()
    with pytest.raises(ManualReviewRequired, match="v2_webhook_custom_data_incomplete"):
        classify_v2_event_ownership(
            db,
            event_type="transaction.completed",
            data={"id": TXN, "custom_data": {"ttl_billing_account_ref": BILLING}},
        )


def test_invalid_checkout_reference_requires_manual_review():
    db = _DB()
    with pytest.raises(ManualReviewRequired, match="v2_webhook_ttl_checkout_attempt_id_invalid"):
        classify_v2_event_ownership(
            db,
            event_type="transaction.completed",
            data={"id": TXN, "custom_data": {"ttl_checkout_attempt_id": "not-a-uuid"}},
        )


def test_v2_price_and_v2_customer_mapping_jointly_prove_ownership():
    db = _DB(
        prices={PRI: _price_row()},
        customers={CTM: {"billing_account_id": BILLING}},
    )
    result = classify_v2_event_ownership(
        db,
        event_type="transaction.completed",
        data={"id": TXN, "customer_id": CTM, "items": [{"price": {"id": PRI, "product_id": PRO}}]},
    )
    assert result.is_v2 is True
    assert result.result_code == "v2_mapped_price_customer"


def test_v2_price_without_v2_customer_mapping_is_not_accepted_or_silently_ignored():
    db = _DB(prices={PRI: _price_row()})
    with pytest.raises(ManualReviewRequired, match="v2_provider_price_customer_unresolved"):
        classify_v2_event_ownership(
            db,
            event_type="transaction.completed",
            data={"id": TXN, "customer_id": CTM, "items": [{"price": {"id": PRI, "product_id": PRO}}]},
        )


def test_v2_product_with_unmapped_price_requires_manual_review():
    db = _DB(products={PRO})
    with pytest.raises(ManualReviewRequired, match="v2_provider_product_price_unresolved"):
        classify_v2_event_ownership(
            db,
            event_type="subscription.created",
            data={"id": SUB, "items": [{"price": {"id": "pri_" + "x" * 26, "product_id": PRO}}]},
        )


def test_provider_product_mismatch_for_mapped_price_requires_review():
    db = _DB(prices={PRI: _price_row()}, customers={CTM: {"billing_account_id": BILLING}})
    with pytest.raises(ManualReviewRequired, match="v2_provider_price_product_mismatch"):
        classify_v2_event_ownership(
            db,
            event_type="transaction.completed",
            data={"id": TXN, "customer_id": CTM, "items": [{"price": {"id": PRI, "product_id": "pro_" + "x" * 26}}]},
        )


def test_v2_customer_with_unknown_price_requires_review_not_legacy_ignore():
    db = _DB(customers={CTM: {"billing_account_id": BILLING}})
    with pytest.raises(ManualReviewRequired, match="v2_provider_customer_price_unresolved"):
        classify_v2_event_ownership(
            db,
            event_type="transaction.past_due",
            data={"id": TXN, "customer_id": CTM, "items": [{"price": {"id": "pri_" + "x" * 26}}]},
        )


def test_known_customer_custom_data_account_mismatch_requires_review():
    db = _DB(
        checkouts={CHECKOUT: _checkout_row()},
        customers={CTM: {"billing_account_id": "e02160ba-dfab-4971-8586-3eb8f8747a0c"}},
    )
    with pytest.raises(ManualReviewRequired, match="v2_webhook_customer_billing_account_mismatch"):
        classify_v2_event_ownership(
            db,
            event_type="transaction.completed",
            data={
                "id": TXN,
                "customer_id": CTM,
                "custom_data": {
                    "ttl_checkout_attempt_id": CHECKOUT,
                    "ttl_billing_account_ref": BILLING,
                    "ttl_plan_version_ref": PLAN,
                    "ttl_price_version_ref": PRICE,
                },
                "items": [{"price": {"id": PRI, "product_id": PRO}}],
            },
        )


def test_multi_item_event_containing_v2_price_requires_manual_review():
    db = _DB(prices={PRI: _price_row()})
    with pytest.raises(ManualReviewRequired, match="v2_multi_item_provider_event_requires_reconciliation"):
        classify_v2_event_ownership(
            db,
            event_type="transaction.completed",
            data={
                "id": TXN,
                "customer_id": CTM,
                "items": [
                    {"price": {"id": PRI, "product_id": PRO}},
                    {"price": {"id": "pri_" + "x" * 26, "product_id": "pro_" + "x" * 26}},
                ],
            },
        )


def test_worker_records_legacy_event_as_ignored_without_calling_mutation_handler(monkeypatch):
    monkeypatch.setattr(
        worker,
        "classify_v2_event_ownership",
        lambda *args, **kwargs: EventOwnership(False, "ignored_non_v2", "no_v2_resource_mapping"),
    )
    monkeypatch.setattr(
        worker,
        "_subscription_event",
        lambda *args, **kwargs: pytest.fail("V1 event must not reach V2 subscription mutation"),
    )
    result = worker._process_event(
        _DB(),
        {
            "event_type": "subscription.updated",
            "paddle_event_id": "evt_" + "e" * 26,
            "occurred_at": datetime.now(timezone.utc),
            "payload_json": {"data": {"id": SUB}},
        },
    )
    assert result == "ignored_non_v2"


def test_worker_ignores_unsupported_provider_event_without_classification(monkeypatch):
    monkeypatch.setattr(
        worker,
        "classify_v2_event_ownership",
        lambda *args, **kwargs: pytest.fail("Unsupported events must not enter ownership resolver"),
    )
    result = worker._process_event(
        _DB(),
        {
            "event_type": "customer.updated",
            "paddle_event_id": "evt_" + "e" * 26,
            "occurred_at": datetime.now(timezone.utc),
            "payload_json": {"data": {"id": CTM}},
        },
    )
    assert result == "ignored_unsupported_event"
