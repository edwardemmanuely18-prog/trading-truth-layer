from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services.billing_v2.processor import worker
from app.services.billing_v2.processor.contracts import ManualReviewRequired


class _Mappings:
    def __init__(self, value):
        self.value = value

    def first(self):
        return self.value


class _Result:
    def __init__(self, value):
        self.value = value

    def mappings(self):
        return _Mappings(self.value)


class _ReservationSession:
    def __init__(self, prior_request):
        self.prior_request = prior_request
        self.committed = False
        self.closed = False

    def execute(self, statement, _params=None):
        sql = str(statement)
        if "SELECT paddle_customer_create_started_at" in sql:
            return _Result({"paddle_customer_create_started_at": self.prior_request})
        raise AssertionError("Unexpected reservation SQL in this test")

    def commit(self):
        self.committed = True

    def rollback(self):
        raise AssertionError("Reservation should not roll back")

    def close(self):
        self.closed = True


class _PaddleClient:
    def __init__(self, customers):
        self.customers = customers
        self.lookups = []

    def list_customers_by_email(self, email):
        self.lookups.append(email)
        return {"data": self.customers, "meta": {"pagination": {"has_more": False}}}


def _customer(customer_id, email, custom_data=None):
    return {
        "id": customer_id,
        "email": email,
        "custom_data": custom_data or {},
    }


def _checkout():
    return {
        "billing_account_id": "da8468fd-fbc2-4c0b-917b-61e5e577c35b",
        "workspace_id": 2,
        "provider_custom_data": {
            "ttl_customer_email": "eduely250@gmail.com",
            "ttl_customer_name": "Workspace Billing Contact",
        },
    }


def _patch_existing_account(monkeypatch, prior_request=None):
    session = _ReservationSession(
        prior_request or datetime.now(timezone.utc) - timedelta(hours=1)
    )
    monkeypatch.setattr(worker, "_assert_account_workspace_scope", lambda *_a, **_k: None)
    monkeypatch.setattr(worker, "_load_customer_mapping", lambda _account_id: None)
    monkeypatch.setattr(worker, "_session", lambda: session)
    monkeypatch.setattr(worker, "_close_session", lambda db: db.close())
    monkeypatch.setattr(
        worker,
        "_persist_customer_mapping",
        lambda _account_id, customer, **_kwargs: customer["id"],
    )
    return session


def test_unique_exact_email_legacy_customer_is_adopted_without_provider_write(monkeypatch):
    session = _patch_existing_account(monkeypatch)
    customer = _customer("ctm_12345678901234567890123456", "eduely250@gmail.com")
    client = _PaddleClient([customer])

    result = worker._ensure_paddle_customer(client, _checkout())

    assert result == customer["id"]
    assert client.lookups == ["eduely250@gmail.com"]
    assert session.committed is True
    assert session.closed is True


def test_exact_ttl_reference_match_takes_precedence(monkeypatch):
    _patch_existing_account(monkeypatch)
    customer = _customer(
        "ctm_12345678901234567890123457",
        "eduely250@gmail.com",
        {"ttl_billing_account_ref": "da8468fd-fbc2-4c0b-917b-61e5e577c35b"},
    )
    client = _PaddleClient([customer])

    result = worker._ensure_paddle_customer(client, _checkout())

    assert result == customer["id"]


def test_customer_bound_to_another_ttl_account_is_not_adopted(monkeypatch):
    _patch_existing_account(monkeypatch)
    customer = _customer(
        "ctm_12345678901234567890123458",
        "eduely250@gmail.com",
        {"ttl_billing_account_ref": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"},
    )
    client = _PaddleClient([customer])

    with pytest.raises(
        ManualReviewRequired,
        match="provider_customer_bound_to_other_billing_account",
    ):
        worker._ensure_paddle_customer(client, _checkout())


def test_multiple_exact_email_customers_are_not_adopted(monkeypatch):
    _patch_existing_account(monkeypatch)
    client = _PaddleClient([
        _customer("ctm_12345678901234567890123459", "eduely250@gmail.com"),
        _customer("ctm_12345678901234567890123460", "eduely250@gmail.com"),
    ])

    with pytest.raises(
        ManualReviewRequired,
        match="provider_customer_email_not_unique_for_billing_account",
    ):
        worker._ensure_paddle_customer(client, _checkout())


def test_provider_email_results_are_filtered_to_exact_email(monkeypatch):
    _patch_existing_account(monkeypatch)
    client = _PaddleClient([
        _customer("ctm_12345678901234567890123461", "eduely250@gmail.com"),
        _customer("ctm_12345678901234567890123462", "other-eduely250@gmail.com"),
    ])

    result = worker._ensure_paddle_customer(client, _checkout())

    assert result == "ctm_12345678901234567890123461"
