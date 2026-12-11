from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.api_clients_v2 import provider_dispatch_reconciliation as reconciliation


WORKSPACE_ID = 42
ACTOR_USER_ID = 73
ATTEMPT_ID = str(uuid4())
OUTBOX_ID = str(uuid4())
RESERVATION_ID = str(uuid4())
USAGE_EVENT_ID = str(uuid4())
EVIDENCE_REF = "PROVIDER-TRACE-000184"
NOW = datetime(2026, 12, 4, 6, 0, tzinfo=timezone.utc)
STARTED = NOW - timedelta(minutes=4)
SENT_AT = NOW - timedelta(minutes=2)


class FakeResult:
    def __init__(self, row=None):
        self.row = row

    def mappings(self):
        return self

    def first(self):
        return self.row


class FakeSession:
    def __init__(self, *, state=None, existing_event=None, context=None):
        self.state = state or {
            "dispatch_attempt_id": ATTEMPT_ID,
            "outbox_event_id": OUTBOX_ID,
            "attempt_number": 1,
            "attempt_status": "unknown_after_send",
            "metering_status": "reconciliation_hold",
            "usage_reservation_id": RESERVATION_ID,
            "usage_event_id": None,
            "dispatch_started_at": STARTED,
            "provider_sent_at": None,
            "provider_status_code": None,
            "dispatch_status": "reconciliation_required",
        }
        self.existing_event = existing_event
        self.info = {
            "ttl_rls_context": {
                "workspace_id": str(WORKSPACE_ID),
                "user_id": str(ACTOR_USER_ID),
                "api_client_id": "",
            }
        }
        if context:
            self.info["ttl_rls_context"].update(context)
        self.calls = []
        self.committed = False
        self.rolled_back = False

    def execute(self, statement, params=None):
        sql = str(statement)
        params = dict(params or {})
        self.calls.append((sql, params))
        if "load_for_update" in sql:
            return FakeResult(dict(self.state))
        if "load_event" in sql:
            return FakeResult(dict(self.existing_event) if self.existing_event else None)
        if "attempt_sent" in sql or "attempt_not_sent" in sql:
            self.state["attempt_status"] = "reconciled_sent" if "attempt_sent" in sql else "reconciled_not_sent"
            self.state["metering_status"] = "committed" if "attempt_sent" in sql else "released"
            self.state.update(params)
            return FakeResult({"dispatch_attempt_id": ATTEMPT_ID})
        if "outbox_sent" in sql or "outbox_not_sent" in sql:
            self.state["dispatch_status"] = "completed" if "outbox_sent" in sql else "dead_letter"
            return FakeResult({"outbox_event_id": OUTBOX_ID})
        if "insert_event" in sql:
            return FakeResult({"dispatch_attempt_event_id": str(uuid4())})
        raise AssertionError(f"Unexpected SQL: {sql}")

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True


def _call(db, *, outcome="confirmed_sent", **overrides):
    args = {
        "workspace_id": WORKSPACE_ID,
        "dispatch_attempt_id": ATTEMPT_ID,
        "actor_user_id": ACTOR_USER_ID,
        "outcome": outcome,
        "evidence_reference": EVIDENCE_REF,
        "reason": "Reviewed provider request trace and dispatch receipt.",
        "provider_sent_at": SENT_AT if outcome == "confirmed_sent" else None,
        "provider_status_code": 202 if outcome == "confirmed_sent" else None,
    }
    args.update(overrides)
    return reconciliation.reconcile_provider_dispatch_attempt(db, **args)


def test_confirmed_sent_commits_held_reservation_and_completes_outbox(monkeypatch):
    db = FakeSession()
    settlement = {}

    def commit_reservation(session, **kwargs):
        settlement.update(kwargs)
        return {"reservation_status": "committed", "usage_event_id": USAGE_EVENT_ID}

    monkeypatch.setattr(reconciliation, "commit_quota_reservation", commit_reservation)
    monkeypatch.setattr(reconciliation, "_utcnow", lambda: NOW)

    result = _call(db)

    assert settlement["reservation_id"] == RESERVATION_ID
    assert settlement["actor_user_id"] == ACTOR_USER_ID
    assert settlement["allow_expired_reconciliation_hold"] is True
    assert settlement["occurred_at"] == NOW
    assert settlement["usage_occurred_at"] == SENT_AT
    assert result["attempt_status"] == "reconciled_sent"
    assert result["metering_status"] == "committed"
    assert result["dispatch_status"] == "completed"
    assert db.committed is True
    assert db.rolled_back is False

    attempt_update = next(params for sql, params in db.calls if "attempt_sent" in sql)
    assert attempt_update["usage_event_id"] == USAGE_EVENT_ID
    assert attempt_update["provider_sent_at"] == SENT_AT
    event_insert = next(params for sql, params in db.calls if "insert_event" in sql)
    assert event_insert["event_type"] == "reconciled_sent"
    assert event_insert["reconciliation_outcome"] == "confirmed_sent"
    assert event_insert["evidence_reference"] == EVIDENCE_REF
    assert event_insert["actor_reference"] == str(ACTOR_USER_ID)


def test_confirmed_not_sent_releases_reservation_and_dead_letters_outbox(monkeypatch):
    db = FakeSession()
    settlement = {}

    def release_reservation(session, **kwargs):
        settlement.update(kwargs)
        return {"reservation_status": "released"}

    monkeypatch.setattr(reconciliation, "release_quota_reservation", release_reservation)
    monkeypatch.setattr(reconciliation, "_utcnow", lambda: NOW)

    result = _call(db, outcome="confirmed_not_sent")

    assert settlement["reservation_id"] == RESERVATION_ID
    assert settlement["actor_user_id"] == ACTOR_USER_ID
    assert result["attempt_status"] == "reconciled_not_sent"
    assert result["metering_status"] == "released"
    assert result["dispatch_status"] == "dead_letter"
    assert db.committed is True

    attempt_update = next(params for sql, params in db.calls if "attempt_not_sent" in sql)
    assert "provider_sent_at" not in attempt_update
    event_insert = next(params for sql, params in db.calls if "insert_event" in sql)
    assert event_insert["event_type"] == "reconciled_not_sent"
    assert event_insert["reconciliation_outcome"] == "confirmed_not_sent"


def test_reconciliation_rejects_workspace_or_actor_mismatch_before_database_access():
    db = FakeSession(context={"workspace_id": "99"})
    with pytest.raises(reconciliation.ProviderDispatchReconciliationError, match="workspace_scope_mismatch"):
        _call(db)
    assert db.calls == []

    db = FakeSession(context={"user_id": "81"})
    with pytest.raises(reconciliation.ProviderDispatchReconciliationError, match="requires_internal_user"):
        _call(db)
    assert db.calls == []

    db = FakeSession(context={"api_client_id": str(uuid4())})
    with pytest.raises(reconciliation.ProviderDispatchReconciliationError, match="requires_internal_user"):
        _call(db)
    assert db.calls == []


def test_reconciliation_rejects_bad_sent_timestamp_and_not_sent_provider_fields(monkeypatch):
    db = FakeSession()
    monkeypatch.setattr(reconciliation, "_utcnow", lambda: NOW)
    with pytest.raises(reconciliation.ProviderDispatchReconciliationError, match="sent_timestamp_outside_attempt_window"):
        _call(db, provider_sent_at=STARTED - timedelta(seconds=1))
    assert db.committed is False

    db = FakeSession()
    with pytest.raises(reconciliation.ProviderDispatchReconciliationError, match="not_sent_must_not_include_provider_response"):
        _call(db, outcome="confirmed_not_sent", provider_status_code=503)
    assert db.calls == []


def test_reconciliation_requires_opaque_evidence_and_reason_without_contact_data():
    db = FakeSession()
    with pytest.raises(reconciliation.ProviderDispatchReconciliationError, match="evidence_reference_invalid"):
        _call(db, evidence_reference="person@example.com")
    assert db.calls == []

    db = FakeSession()
    with pytest.raises(reconciliation.ProviderDispatchReconciliationError, match="reason_must_not_contain_contact_or_url_data"):
        _call(db, reason="Provider emailed admin@example.com; see https://example.invalid")
    assert db.calls == []


def test_same_reconciliation_replay_is_idempotent_and_opposite_outcome_conflicts():
    same_event = {
        "event_type": "reconciled_sent",
        "reconciliation_outcome": "confirmed_sent",
        "evidence_reference": EVIDENCE_REF,
        "actor_reference": str(ACTOR_USER_ID),
    }
    db = FakeSession(
        state={
            "dispatch_attempt_id": ATTEMPT_ID,
            "outbox_event_id": OUTBOX_ID,
            "attempt_number": 1,
            "attempt_status": "reconciled_sent",
            "metering_status": "committed",
            "usage_reservation_id": RESERVATION_ID,
            "usage_event_id": USAGE_EVENT_ID,
            "dispatch_started_at": STARTED,
            "provider_sent_at": SENT_AT,
            "provider_status_code": 202,
            "dispatch_status": "completed",
        },
        existing_event=same_event,
    )
    result = _call(db)
    assert result["idempotent_replay"] is True
    assert db.committed is False

    db = FakeSession(
        state={
            "dispatch_attempt_id": ATTEMPT_ID,
            "outbox_event_id": OUTBOX_ID,
            "attempt_number": 1,
            "attempt_status": "reconciled_sent",
            "metering_status": "committed",
            "usage_reservation_id": RESERVATION_ID,
            "usage_event_id": USAGE_EVENT_ID,
            "dispatch_started_at": STARTED,
            "provider_sent_at": SENT_AT,
            "provider_status_code": 202,
            "dispatch_status": "completed",
        },
        existing_event=same_event,
    )
    with pytest.raises(reconciliation.ProviderDispatchReconciliationError, match="already_reconciled_differently"):
        _call(db, outcome="confirmed_not_sent")
    assert db.committed is False


def test_route_is_human_authorized_and_registered_as_workspace_scoped_policy():
    import json

    repo = Path(__file__).resolve().parents[1]
    route = (repo / "app/api/routes/iec_general_acquisition.py").read_text(encoding="utf-8")
    inventory = json.loads((repo / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8"))

    assert 'require_route_policy("iec.provider_dispatch.reconcile")' in route
    assert "require_v2_capability(EVIDENCE_ACQUISITION_MANAGE)" in route
    assert "@with_workspace_rls_context" in route
    assert "api_client_access" not in route

    matches = [r for r in inventory["routes"] if r.get("policy_id") == "iec.provider_dispatch.reconcile"]
    assert len(matches) == 1
    assert matches[0]["required_domain"] == "evidence_acquisition"
    assert matches[0]["minimum_level"] == "operating"
    assert matches[0]["security_class"] == "workspace_user"
