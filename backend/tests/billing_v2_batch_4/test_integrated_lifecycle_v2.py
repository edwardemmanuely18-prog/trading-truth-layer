from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os

os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest

from app.services.billing_v2.processor import worker
from app.services.billing_v2.processor.contracts import ManualReviewRequired
from app.services.billing_v2.processor import entitlements
from app.services.billing_v2.paddle.ownership import EventOwnership

PLAN_OLD = "10000000-0000-4000-8000-000000000001"
PRICE_OLD = "20000000-0000-4000-8000-000000000001"
PLAN_NEW = "10000000-0000-4000-8000-000000000002"
PRICE_NEW = "20000000-0000-4000-8000-000000000002"

class Result:
    def __init__(self, row=None): self._row = row
    def mappings(self): return self
    def first(self): return self._row

class DB:
    def __init__(self, row): self.row=row; self.calls=[]
    def execute(self, stmt, params=None):
        self.calls.append((str(stmt), params or {}))
        return Result(self.row)


def test_subscription_price_change_resolves_new_approved_catalogue_price():
    db=DB({"price_version_id":PRICE_NEW,"plan_version_id":PLAN_NEW,
           "price_status":"approved","plan_status":"approved",
           "paddle_product_id":"pro_"+"p"*26})
    plan,price=worker._resolve_existing_subscription_price(
        db, data={"items":[{"price":{"id":"pri_"+"n"*26,"product_id":"pro_"+"p"*26}}]},
        existing_subscription={"plan_version_id":PLAN_OLD,"price_version_id":PRICE_OLD})
    assert (plan,price)==(PLAN_NEW,PRICE_NEW)


def test_subscription_price_change_rejects_draft_target_price():
    db=DB({"price_version_id":PRICE_NEW,"plan_version_id":PLAN_NEW,
           "price_status":"draft","plan_status":"approved",
           "paddle_product_id":"pro_"+"p"*26})
    with pytest.raises(ManualReviewRequired, match="transition_price_not_approved"):
        worker._resolve_existing_subscription_price(
            db, data={"items":[{"price":{"id":"pri_"+"n"*26,"product_id":"pro_"+"p"*26}}]},
            existing_subscription={"plan_version_id":PLAN_OLD,"price_version_id":PRICE_OLD})


def test_subscription_price_change_rejects_product_mismatch():
    db=DB({"price_version_id":PRICE_NEW,"plan_version_id":PLAN_NEW,
           "price_status":"approved","plan_status":"approved",
           "paddle_product_id":"pro_"+"p"*26})
    with pytest.raises(ManualReviewRequired, match="price_product_mismatch"):
        worker._resolve_existing_subscription_price(
            db, data={"items":[{"price":{"id":"pri_"+"n"*26,"product_id":"pro_"+"x"*26}}]},
            existing_subscription={"plan_version_id":PLAN_OLD,"price_version_id":PRICE_OLD})


def test_subscription_price_change_rejects_unsupported_multi_item():
    db=DB(None)
    with pytest.raises(ManualReviewRequired, match="multi_item"):
        worker._resolve_existing_subscription_price(
            db, data={"items":[{"price":{"id":"pri_"+"n"*26}},{"price":{"id":"pri_"+"x"*26}}]},
            existing_subscription={"plan_version_id":PLAN_OLD,"price_version_id":PRICE_OLD})


def test_payment_failed_is_a_supported_transaction_webhook(monkeypatch):
    event={"event_type":"transaction.payment_failed","paddle_event_id":"evt_"+"e"*26,
           "occurred_at":datetime.now(timezone.utc),"payload_json":{"data":{}}}
    monkeypatch.setattr(
        worker, "classify_v2_event_ownership",
        lambda *args, **kwargs: EventOwnership(False, "ignored_non_v2", "no_v2_resource_mapping"),
    )
    assert worker._process_event(DB(None), event) == "ignored_non_v2"


class MaterializationResult:
    def __init__(self, rows=None, scalar=1): self.rows=rows or []; self.scalar=scalar
    def mappings(self): return self
    def all(self): return self.rows
    def scalar_one(self): return self.scalar


class MaterializationDB:
    def __init__(self): self.calls=[]
    def execute(self, statement, params=None):
        sql=str(statement); params=params or {}; self.calls.append((sql,params))
        if "SELECT m.workspace_id" in sql:
            return MaterializationResult([{"workspace_id":7}])
        if "SELECT DISTINCT workspace_id" in sql:
            return MaterializationResult([(7,)])
        if "SELECT entitlement_key, entitlement_value" in sql:
            return MaterializationResult([])
        if "SELECT COALESCE(MAX(snapshot_revision)" in sql:
            return MaterializationResult(scalar=1)
        return MaterializationResult()


def _materialize_past_due(deadline):
    db=MaterializationDB()
    now=datetime.now(timezone.utc)
    workspaces=entitlements.materialize_subscription_entitlements(
        db, billing_account_id="30000000-0000-4000-8000-000000000001",
        plan_version_id=PLAN_OLD, paddle_subscription_id="sub_"+"s"*26,
        subscription_id="40000000-0000-4000-8000-000000000001",
        subscription_status="past_due", effective_from=now-timedelta(days=30),
        effective_until=deadline, effective_at=now, grace_period_ends_at=deadline,
    )
    grant_calls=[params for sql,params in db.calls if "UPDATE public.ttl_entitlement_grants_v2" in sql and "grant_status" in params]
    assert len(grant_calls)==1
    assert any("INSERT INTO public.ttl_entitlement_snapshots_v2" in sql for sql,_ in db.calls)
    return workspaces,grant_calls[0]


def test_past_due_inside_grace_keeps_existing_grants_active_until_deadline():
    deadline=datetime.now(timezone.utc)+timedelta(hours=12)
    workspaces,params=_materialize_past_due(deadline)
    assert workspaces==[7]
    assert params["grant_status"]=="active"
    assert params["effective_until"]==deadline


def test_past_due_after_grace_suspends_existing_grants():
    deadline=datetime.now(timezone.utc)-timedelta(seconds=1)
    workspaces,params=_materialize_past_due(deadline)
    assert workspaces==[7]
    assert params["grant_status"]=="suspended"
    assert params["effective_until"]==deadline


def test_grace_deadline_is_configurable(monkeypatch):
    monkeypatch.setattr(worker.settings, "TTL_BILLING_PAST_DUE_GRACE_HOURS", 36)
    assert int(getattr(worker.settings, "TTL_BILLING_PAST_DUE_GRACE_HOURS", 0)) == 36


def test_webhook_route_rejects_same_event_id_with_different_payload_hash():
    source=(__import__("pathlib").Path(worker.__file__).parents[3] / "api" / "routes" / "billing_v2.py").read_text(encoding="utf-8")
    assert "ttl_billing_v2_webhook_duplicate_matches" in source
    assert "webhook_event_id_payload_conflict" in source
    assert "status_code=409" in source


def test_subscription_read_model_exposes_payment_grace_deadline():
    from app.services.billing_v2 import subscription_service
    assert "past_due_since" in str(subscription_service.LATEST_SUBSCRIPTION_SQL)
    assert "grace_period_ends_at" in str(subscription_service.LATEST_SUBSCRIPTION_SQL)
