from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import DBAPIError

from app.services.notifications_v2.source_projector import worker
from app.services.notifications_v2.source_projector.contracts import (
    ClaimedEvent,
    ProjectorFailure,
    RecipientSnapshot,
)


@pytest.fixture(autouse=True)
def reset_worker_stop_flag():
    worker._STOP_REQUESTED.clear()
    yield
    worker._STOP_REQUESTED.clear()


def _settings(*, enabled: bool = True, batch_size: int = 2, lease_seconds: int = 120):
    return SimpleNamespace(
        TTL_DATABASE_SERVICE="notifications_source_projector",
        TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED=enabled,
        TTL_NOTIFICATIONS_SOURCE_PROJECTOR_BATCH_SIZE=batch_size,
        TTL_NOTIFICATIONS_SOURCE_PROJECTOR_LEASE_SECONDS=lease_seconds,
    )


def _event(*, recipient_count: int = 2) -> ClaimedEvent:
    return ClaimedEvent(
        source_outbox_event_id="00000000-0000-4000-8000-000000000501",
        workspace_id=501,
        source_domain="market_environment",
        source_event_id="me-audit:501",
        idempotency_key="me-audit:501",
        schema_version=1,
        source_event_type="MARKET_ENVIRONMENT_ACQUISITION_COMPLETED",
        source_entity_type="acquisition_run",
        source_entity_id="501",
        occurred_at=datetime.now(timezone.utc),
        actor_kind="SERVICE",
        actor_id="market_environment_worker",
        severity="INFO",
        correlation_id="501",
        causation_id="me-audit:501",
        safe_context_json={},
        payload_sha256="a" * 64,
        recipient_policy_key="original_requester",
        resolver_version="me_original_requester_v1",
        recipient_snapshot_sha256="b" * 64,
        recipient_snapshot_count=recipient_count,
        processed_recipient_count=0,
        last_projected_recipient_user_id=None,
        attempt_count=1,
        fencing_token=1,
        lease_token="00000000-0000-4000-8000-000000000502",
        lease_expires_at=datetime.now(timezone.utc),
    )


def _snapshot(user_id: int) -> RecipientSnapshot:
    return RecipientSnapshot(
        recipient_user_id=user_id,
        membership_id=1000 + user_id,
        membership_version=3,
        resolver_policy_key="original_requester",
        resolver_version="me_original_requester_v1",
        resolution_method="active_requester_membership",
        access_assignment_id=None,
        access_scope_assignment_id=None,
        domain_access_grant_id=None,
        elevated_permission_grant_id=None,
        snapshot_sha256="c" * 64,
    )


def test_process_one_refuses_to_claim_when_disabled(monkeypatch):
    monkeypatch.setattr(worker, "settings", _settings(enabled=False))
    claim = lambda *_args, **_kwargs: pytest.fail("claim must not run while disabled")
    monkeypatch.setattr(worker, "_claim_one", claim)

    with pytest.raises(RuntimeError, match="NOTIFICATIONS_SOURCE_PROJECTOR_DISABLED"):
        worker.process_one()


def test_process_one_idle_poll_does_not_process_or_mutate(monkeypatch):
    monkeypatch.setattr(worker, "settings", _settings())
    monkeypatch.setattr(worker, "_claim_one", lambda lease: None)
    monkeypatch.setattr(
        worker,
        "_process_claim",
        lambda *_args, **_kwargs: pytest.fail("no event was claimed"),
    )

    assert worker.process_one() is False


def test_process_one_processes_at_most_one_claim(monkeypatch):
    event = _event()
    monkeypatch.setattr(worker, "settings", _settings(batch_size=7, lease_seconds=90))
    monkeypatch.setattr(worker, "_claim_one", lambda lease: event if lease == 90 else None)
    processed = []
    monkeypatch.setattr(
        worker,
        "_process_claim",
        lambda claimed, **kwargs: processed.append((claimed, kwargs)),
    )

    assert worker.process_one() is True
    assert processed == [(event, {"lease_seconds": 90, "batch_size": 7})]


def test_process_one_rejects_out_of_range_runtime_bounds_before_claim(monkeypatch):
    monkeypatch.setattr(worker, "settings", _settings(batch_size=101))
    monkeypatch.setattr(
        worker,
        "_claim_one",
        lambda *_args, **_kwargs: pytest.fail("claim must not run for invalid bounds"),
    )

    with pytest.raises(RuntimeError, match="NOTIFICATIONS_SOURCE_PROJECTOR_RUNTIME_RANGE_INVALID"):
        worker.process_one()


def test_process_claim_paginates_and_projects_each_page_under_lease_fencing(monkeypatch):
    event = _event(recipient_count=2)
    page1 = [_snapshot(701)]
    page2 = [_snapshot(702)]

    monkeypatch.setattr(worker, "validate_event_envelope", lambda _event: None)
    monkeypatch.setattr(worker, "validate_recipient_page", lambda _event, rows, *_args: rows)
    monkeypatch.setattr(worker, "recipient_is_authorized", lambda _event, snapshot: True)
    renewals = []

    def renew(_event, lease_seconds):
        renewals.append(( _event.source_outbox_event_id, lease_seconds))
        return True

    monkeypatch.setattr(worker, "_renew_lease", renew)
    fetched = iter([
        (page1, 1, 701, 2, 0),
        (page2, 1, 702, 2, 1),
    ])
    monkeypatch.setattr(worker, "_fetch_page", lambda _event, _size: next(fetched))
    projections = []

    def project(_event, authorized_ids, batch_size, last_user_id):
        projections.append((list(authorized_ids), batch_size, last_user_id))
        if len(projections) == 1:
            return {"result_code": "MORE_REMAINING", "processed_recipient_count": 1}
        return {"result_code": "PROJECTED", "processed_recipient_count": 2}

    monkeypatch.setattr(worker, "_project_page", project)
    monkeypatch.setattr(
        worker,
        "_record_failure",
        lambda *_args, **_kwargs: pytest.fail("successful paging must not record failure"),
    )

    worker._process_claim(event, lease_seconds=120, batch_size=1)

    assert len(renewals) == 4  # before fetch and again immediately before each page commit
    assert projections == [([701], 1, 701), ([702], 1, 702)]


def test_process_claim_zero_recipient_event_is_terminally_suppressed(monkeypatch):
    event = _event(recipient_count=0)
    monkeypatch.setattr(worker, "validate_event_envelope", lambda _event: None)
    monkeypatch.setattr(worker, "validate_recipient_page", lambda *_args: [])
    monkeypatch.setattr(worker, "_renew_lease", lambda *_args: True)
    monkeypatch.setattr(worker, "_fetch_page", lambda *_args: ([], 0, None, 0, 0))
    projected = []
    monkeypatch.setattr(
        worker,
        "_project_page",
        lambda _event, ids, _size, last: projected.append((ids, last))
        or {"result_code": "SUPPRESSED", "suppressed_recipient_count": 0},
    )

    worker._process_claim(event, lease_seconds=120, batch_size=25)

    assert projected == [([], None)]


def test_process_claim_stops_before_fetch_when_claim_lease_is_stale(monkeypatch):
    monkeypatch.setattr(worker, "validate_event_envelope", lambda _event: None)
    monkeypatch.setattr(worker, "_renew_lease", lambda *_args: False)
    monkeypatch.setattr(
        worker,
        "_fetch_page",
        lambda *_args: pytest.fail("a stale lease must not fetch a recipient page"),
    )
    monkeypatch.setattr(
        worker,
        "_project_page",
        lambda *_args: pytest.fail("a stale lease must not project"),
    )

    worker._process_claim(_event(), lease_seconds=120, batch_size=25)


def test_process_claim_rechecks_lease_immediately_before_projection(monkeypatch):
    renewals = iter([True, False])
    monkeypatch.setattr(worker, "validate_event_envelope", lambda _event: None)
    monkeypatch.setattr(worker, "validate_recipient_page", lambda _event, rows, *_args: rows)
    monkeypatch.setattr(worker, "recipient_is_authorized", lambda *_args: True)
    monkeypatch.setattr(worker, "_renew_lease", lambda *_args: next(renewals))
    monkeypatch.setattr(
        worker,
        "_fetch_page",
        lambda *_args: ([_snapshot(703)], 1, 703, 2, 0),
    )
    monkeypatch.setattr(
        worker,
        "_project_page",
        lambda *_args: pytest.fail("lease expiry between fetch and commit must fence projection"),
    )

    worker._process_claim(_event(), lease_seconds=120, batch_size=25)


def test_process_claim_records_only_sanitized_failure_code(monkeypatch):
    monkeypatch.setattr(worker, "validate_event_envelope", lambda _event: None)
    monkeypatch.setattr(worker, "_renew_lease", lambda *_args: True)
    monkeypatch.setattr(
        worker,
        "_fetch_page",
        lambda *_args: (_ for _ in ()).throw(ProjectorFailure("RECIPIENT_SNAPSHOT_INVALID")),
    )
    recorded = []
    monkeypatch.setattr(
        worker,
        "_record_failure",
        lambda _event, code, retry_delay_seconds: recorded.append((code, retry_delay_seconds)) or "RETRY",
    )

    worker._process_claim(_event(), lease_seconds=120, batch_size=25)

    assert recorded == [("RECIPIENT_SNAPSHOT_INVALID", 60)]


def test_process_claim_stale_projection_result_is_not_retried_as_success(monkeypatch):
    monkeypatch.setattr(worker, "validate_event_envelope", lambda _event: None)
    monkeypatch.setattr(worker, "validate_recipient_page", lambda _event, rows, *_args: rows)
    monkeypatch.setattr(worker, "recipient_is_authorized", lambda *_args: True)
    monkeypatch.setattr(worker, "_renew_lease", lambda *_args: True)
    monkeypatch.setattr(
        worker,
        "_fetch_page",
        lambda *_args: ([_snapshot(704)], 1, 704, 2, 0),
    )
    monkeypatch.setattr(
        worker,
        "_project_page",
        lambda *_args: {"result_code": "STALE_OR_EXPIRED_LEASE"},
    )
    monkeypatch.setattr(
        worker,
        "_record_failure",
        lambda *_args: pytest.fail("stale fencing response must not record a new failure"),
    )

    worker._process_claim(_event(), lease_seconds=120, batch_size=25)


def test_failure_mapping_is_finite_and_never_uses_driver_message():
    assert worker._failure_code(ProjectorFailure("SOURCE_EVENT_INVALID")) == "SOURCE_EVENT_INVALID"

    class SerializationConflict:
        sqlstate = "40001"

    error = DBAPIError("private statement", {}, SerializationConflict())
    assert worker._failure_code(error) == "TRANSIENT_DATABASE"


def test_runtime_inventory_sql_is_read_only_and_contains_no_mutation_statement():
    from pathlib import Path
    import re

    backend = Path(__file__).resolve().parents[2]
    sql_path = (
        backend
        / "app/services/notifications_v2/sql/026_notifications_source_projector_runtime_acceptance_inventory_read_only.sql"
    )
    sql = sql_path.read_text(encoding="utf-8")
    executable = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    assert "BEGIN TRANSACTION READ ONLY;" in executable
    assert "ROLLBACK;" in executable
    assert "transaction_read_only" in executable
    assert "ttl_notifications_source_projector_claim_v2(integer)" in executable
    assert "ttl_notifications_source_projector_project_v2(uuid,uuid,bigint,integer[],integer,integer)" in executable
    assert re.search(r"\b(CREATE|ALTER|GRANT|REVOKE|INSERT|UPDATE|DELETE|TRUNCATE|CALL|DO)\b", executable, re.IGNORECASE) is None
