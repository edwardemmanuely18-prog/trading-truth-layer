from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.services.administration_v2.iean.contracts import RequestStatus
from app.services.administration_v2.iean.request_service import EvidenceRequestService


class FakeQuery:
    def __init__(self, rows):
        self.rows = list(rows)
        self.lock_calls = 0

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def all(self):
        return list(self.rows)

    def first(self):
        return self.rows[0] if self.rows else None

    def populate_existing(self):
        return self

    def with_for_update(self):
        self.lock_calls += 1
        raise AssertionError("Read path must not acquire FOR UPDATE locks")


class FakeDB:
    def __init__(self, rows):
        self.query_obj = FakeQuery(rows)
        self.commits = 0
        self.refreshes = 0

    def query(self, model):
        return self.query_obj

    def commit(self):
        self.commits += 1

    def refresh(self, row):
        self.refreshes += 1


def expired_request():
    now = datetime.now(timezone.utc)
    return SimpleNamespace(
        request_id="REQ-READ-ONLY-1",
        workspace_id=17,
        requested_by_user_id=9,
        participant_id="EPN-READ-ONLY-1",
        claim_id=42,
        claim_version=3,
        evidence_class="REVIEW",
        period_start=None,
        period_end=None,
        scope_json={},
        purpose="Read-only expiry contract test",
        instructions=None,
        status=RequestStatus.ISSUED.value,
        issued_at=now - timedelta(days=4),
        expires_at=now - timedelta(minutes=1),
        created_at=now - timedelta(days=5),
        updated_at=now - timedelta(days=4),
        revision=2,
    )


def test_list_requests_projects_expiry_without_writes_or_locks():
    row = expired_request()
    db = FakeDB([row])
    service = EvidenceRequestService(db)

    result = service.list_requests(workspace_id=17, status=RequestStatus.EXPIRED)

    assert len(result) == 1
    assert result[0].status is RequestStatus.EXPIRED
    assert row.status == RequestStatus.ISSUED.value
    assert row.revision == 2
    assert db.commits == 0
    assert db.refreshes == 0
    assert db.query_obj.lock_calls == 0


def test_get_request_projects_expiry_without_mutating_persisted_state():
    row = expired_request()
    db = FakeDB([row])
    service = EvidenceRequestService(db)

    result = service.get_request(workspace_id=17, request_id=row.request_id)

    assert result.status is RequestStatus.EXPIRED
    assert row.status == RequestStatus.ISSUED.value
    assert row.revision == 2
    assert db.commits == 0
    assert db.refreshes == 0
    assert db.query_obj.lock_calls == 0


def test_nonexpired_and_terminal_states_are_not_reclassified():
    now = datetime.now(timezone.utc)
    future = expired_request()
    future.expires_at = now + timedelta(days=1)
    terminal = expired_request()
    terminal.status = RequestStatus.CANCELLED.value

    assert EvidenceRequestService._effective_status(future, now=now) is RequestStatus.ISSUED
    assert EvidenceRequestService._effective_status(terminal, now=now) is RequestStatus.CANCELLED


def test_declined_request_remains_terminal_after_expiry():
    row = expired_request()
    row.status = RequestStatus.DECLINED.value

    assert EvidenceRequestService._effective_status(row, now=datetime.now(timezone.utc)) is RequestStatus.DECLINED
