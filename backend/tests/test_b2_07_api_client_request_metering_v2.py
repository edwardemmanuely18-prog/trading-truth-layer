from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest

from app.services.api_clients_v2 import request_metering as meter


CLIENT_ID = "11111111-2222-4333-8444-555555555555"
WORKSPACE_ID = 2
KEY = "idem-acceptance-0001"
BODY = {"idempotency_key": KEY, "correlation_id": "corr-acceptance-0001"}


class _Mappings:
    def __init__(self, row):
        self._row = row

    def first(self):
        return self._row

    def one(self):
        if self._row is None:
            raise AssertionError("expected one row")
        return self._row


class _Result:
    def __init__(self, row=None):
        self._row = row

    def mappings(self):
        return _Mappings(self._row)


class _FakeDB:
    def __init__(self):
        self.rows_by_identity = {}
        self.rows_by_id = {}
        self.events = []
        self.commit_calls = 0
        self.rollback_calls = 0

    def execute(self, statement, params=None):
        sql = str(statement)
        args = dict(params or {})
        if "b2_07_api_request:lock_identity" in sql:
            return _Result()
        if "b2_07_api_request:existing" in sql:
            key = (
                int(args["workspace_id"]), str(args["api_client_id"]),
                str(args["request_identity_kind"]), str(args["request_identity"]),
            )
            return _Result(self.rows_by_identity.get(key))
        if "b2_07_api_request:insert" in sql:
            row = {
                "api_request_id": str(args["api_request_id"]),
                "workspace_id": int(args["workspace_id"]),
                "api_client_id": str(args["api_client_id"]),
                "request_identity_kind": str(args["request_identity_kind"]),
                "request_identity": str(args["request_identity"]),
                "request_body_sha256": str(args["request_body_sha256"]),
                "operation_key": str(args["operation_key"]),
                "route_key": str(args["route_key"]),
                "http_method": str(args["http_method"]),
                "request_status": "reserved",
                "metering_status": "reserved",
                "usage_reservation_id": str(args["usage_reservation_id"]),
                "usage_event_id": None,
                "accepted_at": None,
                "completed_at": None,
                "response_status_code": None,
                "result_reference": None,
            }
            self.rows_by_identity[(
                row["workspace_id"], row["api_client_id"],
                row["request_identity_kind"], row["request_identity"],
            )] = row
            self.rows_by_id[row["api_request_id"]] = row
            return _Result({"api_request_id": row["api_request_id"]})
        if "b2_07_api_request:event" in sql:
            identity = (int(args["workspace_id"]), str(args["api_request_id"]), str(args["event_identity"]))
            if not any((e["workspace_id"], e["api_request_id"], e["event_identity"]) == identity for e in self.events):
                self.events.append({**args, "workspace_id": identity[0], "api_request_id": identity[1], "event_identity": identity[2]})
            return _Result()
        if "b2_07_api_request:accept" in sql:
            row = self.rows_by_id[str(args["api_request_id"])]
            if row["request_status"] != "reserved" or row["metering_status"] != "reserved":
                return _Result()
            row.update({
                "request_status": "accepted",
                "metering_status": "committed",
                "usage_event_id": str(args["usage_event_id"]),
                "accepted_at": args["now"],
            })
            return _Result({"api_request_id": row["api_request_id"]})
        if "b2_07_api_request:load_for_update" in sql:
            row = self.rows_by_id.get(str(args["api_request_id"]))
            if row and row["workspace_id"] == int(args["workspace_id"]) and row["api_client_id"] == str(args["api_client_id"]):
                return _Result(row)
            return _Result()
        if "b2_07_api_request:processing" in sql:
            row = self.rows_by_id[str(args["api_request_id"])]
            if row["request_status"] != "accepted":
                return _Result()
            row["request_status"] = "processing"
            return _Result({"api_request_id": row["api_request_id"]})
        if "b2_07_api_request:finalize" in sql:
            row = self.rows_by_id[str(args["api_request_id"])]
            if row["request_status"] not in {"accepted", "processing"}:
                return _Result()
            row.update({
                "request_status": str(args["request_status"]),
                "completed_at": args["now"],
                "response_status_code": int(args["response_status_code"]),
                "result_reference": args["result_reference"],
            })
            return _Result({"api_request_id": row["api_request_id"]})
        raise AssertionError(f"unexpected SQL in fake DB: {sql[:140]}")

    def commit(self):
        self.commit_calls += 1

    def rollback(self):
        self.rollback_calls += 1


def _enable_catalogue(monkeypatch, calls=None):
    calls = calls if calls is not None else []
    monkeypatch.setattr(meter, "context_values", lambda _db: {"workspace_id": str(WORKSPACE_ID), "api_client_id": CLIENT_ID, "user_id": ""})

    def mapping(db, **kwargs):
        calls.append(("mapping", kwargs))

    def reserve(db, **kwargs):
        calls.append(("reserve", kwargs))
        return {
            "usage_reservation_id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            "reservation_status": "reserved",
            "idempotent_replay": False,
            # Model reserve_quota's real contract: expiry is derived from the
            # same timezone-aware effective_at timestamp and requested TTL.
            "expires_at": kwargs["effective_at"] + timedelta(seconds=int(kwargs["ttl_seconds"])),
        }

    def commit(db, **kwargs):
        calls.append(("commit", kwargs))
        return {"usage_event_id": "99999999-8888-4777-8666-555555555555", "idempotent_replay": False}

    monkeypatch.setattr(meter, "require_validated_resource_mapping", mapping)
    monkeypatch.setattr(meter, "reserve_quota", reserve)
    monkeypatch.setattr(meter, "commit_quota_reservation", commit)
    return calls


def _accept(db, **overrides):
    args = {
        "workspace_id": WORKSPACE_ID,
        "api_client_id": CLIENT_ID,
        "operation_key": "iec.general_acquisition.create",
        "route_key": meter.get_external_api_operation("iec.general_acquisition.create").route_path,
        "http_method": "POST",
        "idempotency_key": KEY,
        "request_body": BODY,
    }
    args.update(overrides)
    return meter.accept_api_client_request(db, **args)


def test_first_accepted_request_reserves_commits_and_records_one_logical_unit(monkeypatch):
    calls = _enable_catalogue(monkeypatch)
    db = _FakeDB()
    result = _accept(db)

    assert result.request_status == "accepted"
    assert result.metering_status == "committed"
    assert result.usage_reservation_id == "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    assert result.usage_event_id == "99999999-8888-4777-8666-555555555555"
    assert result.idempotent_replay is False
    assert [name for name, _ in calls] == ["mapping", "reserve", "commit"]
    assert calls[0][1] == {
        "entitlement_key": "quota.api_requests.monthly",
        "resource_type": "operation",
        "resource_key": "api_client.external_api.accepted_request",
    }
    assert calls[1][1]["requested_quantity"] == 1
    assert calls[1][1]["effective_at"].tzinfo is not None
    assert calls[1][1]["ttl_seconds"] == 900
    assert calls[1][1]["effective_at"] + timedelta(seconds=calls[1][1]["ttl_seconds"]) > calls[1][1]["effective_at"]
    assert calls[1][1]["quota_key"] == "quota.api_requests.monthly"
    assert CLIENT_ID in calls[1][1]["idempotency_key"]
    assert calls[2][1]["committed_quantity"] == 1
    assert len(db.rows_by_id) == 1
    assert {event["event_type"] for event in db.events} == {"reserved", "accepted", "meter_committed"}
    # The service deliberately never commits: the route owns the acceptance boundary.
    assert db.commit_calls == 0


def test_same_client_key_and_same_body_replay_does_not_reserve_or_commit_again(monkeypatch):
    calls = _enable_catalogue(monkeypatch)
    db = _FakeDB()
    first = _accept(db)
    replay = _accept(db)

    assert replay.idempotent_replay is True
    assert replay.api_request_id == first.api_request_id
    assert replay.usage_event_id == first.usage_event_id
    assert [name for name, _ in calls] == ["mapping", "reserve", "commit"]
    assert sum(1 for event in db.events if event["event_type"] == "replayed") == 1
    assert len(db.rows_by_id) == 1


def test_same_client_key_with_different_body_hash_is_conflict_without_second_charge(monkeypatch):
    calls = _enable_catalogue(monkeypatch)
    db = _FakeDB()
    first = _accept(db)
    conflict = _accept(db, request_body={"idempotency_key": KEY, "different": True})

    assert first.api_request_id == conflict.api_request_id
    assert conflict.conflicting_replay is True
    assert conflict.idempotent_replay is False
    assert [name for name, _ in calls] == ["mapping", "reserve", "commit"]
    assert sum(1 for event in db.events if event["event_type"] == "conflicting_replay") == 1
    assert len(db.rows_by_id) == 1


def test_missing_validated_mapping_fails_closed_before_reservation_or_ledger(monkeypatch):
    db = _FakeDB()
    monkeypatch.setattr(meter, "context_values", lambda _db: {"workspace_id": str(WORKSPACE_ID), "api_client_id": CLIENT_ID, "user_id": ""})
    calls = []

    def missing_mapping(_db, **kwargs):
        calls.append(kwargs)
        raise RuntimeError("resource_mapping_not_exactly_validated")

    monkeypatch.setattr(meter, "require_validated_resource_mapping", missing_mapping)
    monkeypatch.setattr(meter, "reserve_quota", lambda *_a, **_k: pytest.fail("must not reserve"))
    with pytest.raises(meter.APIRequestMeteringError, match="api_request_quota_mapping_not_ready"):
        _accept(db)
    assert len(calls) == 1
    assert db.rows_by_id == {}
    assert db.events == []


def test_missing_effective_quota_grant_fails_closed_before_ledger_insert(monkeypatch):
    db = _FakeDB()
    monkeypatch.setattr(meter, "context_values", lambda _db: {"workspace_id": str(WORKSPACE_ID), "api_client_id": CLIENT_ID, "user_id": ""})
    calls = []
    monkeypatch.setattr(meter, "require_validated_resource_mapping", lambda *_a, **_k: calls.append("mapping"))

    def no_grant(*_args, **_kwargs):
        calls.append("reserve")
        raise RuntimeError("entitlement_not_granted:quota.api_requests.monthly")

    monkeypatch.setattr(meter, "reserve_quota", no_grant)
    with pytest.raises(meter.APIRequestMeteringError, match="api_request_quota_not_ready_or_unavailable"):
        _accept(db)
    assert calls == ["mapping", "reserve"]
    assert db.rows_by_id == {}
    assert db.events == []


def test_operation_route_and_method_are_bound_to_approved_registry(monkeypatch):
    db = _FakeDB()
    _enable_catalogue(monkeypatch)
    with pytest.raises(meter.APIRequestMeteringError, match="api_operation_route_contract_mismatch"):
        _accept(db, route_key="/api/external/v2/unapproved", http_method="POST")
    assert db.rows_by_id == {}


def test_processing_and_completion_are_append_only_state_transitions(monkeypatch):
    _enable_catalogue(monkeypatch)
    db = _FakeDB()
    accepted = _accept(db)
    processing = meter.mark_api_client_request_processing(
        db,
        workspace_id=WORKSPACE_ID,
        api_client_id=CLIENT_ID,
        api_request_id=accepted.api_request_id,
    )
    completed = meter.finalize_api_client_request(
        db,
        workspace_id=WORKSPACE_ID,
        api_client_id=CLIENT_ID,
        api_request_id=accepted.api_request_id,
        outcome="completed",
        response_status_code=200,
        result_reference="iec-request-reference-001",
    )
    assert processing.request_status == "processing"
    assert completed.request_status == "completed"
    assert completed.response_status_code == 200
    assert completed.result_reference == "iec-request-reference-001"
    assert {event["event_type"] for event in db.events} >= {
        "reserved", "accepted", "meter_committed", "processing", "completed"
    }


def test_failure_after_accept_does_not_release_or_reverse_the_committed_usage(monkeypatch):
    calls = _enable_catalogue(monkeypatch)
    db = _FakeDB()
    accepted = _accept(db)
    failed = meter.finalize_api_client_request(
        db,
        workspace_id=WORKSPACE_ID,
        api_client_id=CLIENT_ID,
        api_request_id=accepted.api_request_id,
        outcome="failed_after_accept",
        response_status_code=502,
        result_reference="iec-request-reference-002",
    )
    row = db.rows_by_id[accepted.api_request_id]
    assert failed.request_status == "failed_after_accept"
    assert row["metering_status"] == "committed"
    assert row["usage_event_id"] == accepted.usage_event_id
    assert [name for name, _ in calls] == ["mapping", "reserve", "commit"]


def test_finalize_replay_is_idempotent(monkeypatch):
    _enable_catalogue(monkeypatch)
    db = _FakeDB()
    accepted = _accept(db)
    first = meter.finalize_api_client_request(
        db, workspace_id=WORKSPACE_ID, api_client_id=CLIENT_ID,
        api_request_id=accepted.api_request_id, outcome="completed",
        response_status_code=200, result_reference="result-001",
    )
    second = meter.finalize_api_client_request(
        db, workspace_id=WORKSPACE_ID, api_client_id=CLIENT_ID,
        api_request_id=accepted.api_request_id, outcome="completed",
        response_status_code=200, result_reference="result-001",
    )
    assert first.request_status == "completed"
    assert second.idempotent_replay is True
    assert sum(1 for event in db.events if event["event_type"] == "completed") == 1


def test_human_or_mismatched_rls_context_is_rejected_without_database_mutation(monkeypatch):
    db = _FakeDB()
    monkeypatch.setattr(meter, "context_values", lambda _db: {"workspace_id": str(WORKSPACE_ID), "api_client_id": CLIENT_ID, "user_id": "2"})
    with pytest.raises(meter.APIRequestMeteringError, match="api_client_request_rls_context_mismatch"):
        _accept(db)
    assert db.rows_by_id == {}
    assert db.events == []


def test_non_billable_operation_is_rejected_without_database_mutation(monkeypatch):
    db = _FakeDB()
    operation = meter.get_external_api_operation("iec.general_acquisition.create")
    monkeypatch.setattr(meter, "get_external_api_operation", lambda _key: type("Operation", (), {
        "billable_api_request": False,
        "operation_key": operation.operation_key,
        "http_method": operation.http_method,
        "route_path": operation.route_path,
    })())
    with pytest.raises(meter.APIRequestMeteringError, match="api_operation_not_billable"):
        _accept(db)
    assert db.rows_by_id == {}
    assert db.events == []


def test_orphaned_quota_reservation_replay_fails_closed_without_ledger_write(monkeypatch):
    db = _FakeDB()
    _enable_catalogue(monkeypatch)
    monkeypatch.setattr(meter, "reserve_quota", lambda *_a, **_k: {
        "usage_reservation_id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
        "reservation_status": "reserved",
        "idempotent_replay": True,
        "expires_at": datetime.now(timezone.utc),
    })
    with pytest.raises(meter.APIRequestMeteringError, match="api_request_orphaned_usage_reservation"):
        _accept(db)
    assert db.rows_by_id == {}
    assert db.events == []


def test_orphaned_quota_commit_replay_leaves_acceptance_uncommitted_for_caller_rollback(monkeypatch):
    db = _FakeDB()
    _enable_catalogue(monkeypatch)
    monkeypatch.setattr(meter, "commit_quota_reservation", lambda *_a, **_k: {
        "usage_event_id": "99999999-8888-4777-8666-555555555555",
        "idempotent_replay": True,
    })
    with pytest.raises(meter.APIRequestMeteringError, match="api_request_orphaned_usage_commit"):
        _accept(db)
    assert len(db.rows_by_id) == 1
    row = next(iter(db.rows_by_id.values()))
    assert row["request_status"] == "reserved"
    assert row["metering_status"] == "reserved"
    assert row["usage_event_id"] is None
    # The caller owns rollback of this incomplete acceptance transaction.
    assert db.commit_calls == 0


def test_body_fingerprint_is_canonical_json():
    left = {"b": 2, "a": 1}
    right = {"a": 1, "b": 2}
    assert meter.canonical_request_body_sha256(left) == meter.canonical_request_body_sha256(right)
