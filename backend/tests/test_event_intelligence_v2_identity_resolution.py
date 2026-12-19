from __future__ import annotations

from uuid import UUID

import pytest

from app.services.event_intelligence_v2 import service


LEFT = UUID("00000000-0000-4000-8000-000000000001")
RIGHT = UUID("00000000-0000-4000-8000-000000000002")


class _Mappings:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None

    def one(self):
        if len(self._rows) != 1:
            raise AssertionError("expected one result row")
        return self._rows[0]


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return _Mappings(self._rows)


class _AdjudicationDB:
    def __init__(self, *, event_ids=(LEFT, RIGHT), existing_pair=None, existing_successor=None, predecessor=None):
        self.event_ids = event_ids
        self.existing_pair = existing_pair
        self.existing_successor = existing_successor
        self.predecessor = predecessor
        self.calls = []

    def execute(self, statement, params):
        sql = statement.text
        self.calls.append((sql, params))
        if statement is service.ADJUDICATION_PAIR_TRANSACTION_LOCK:
            return _Result([])
        if statement is service.ADJUDICATION_EVENT_SCOPE_READ:
            return _Result([{"event_id": item} for item in self.event_ids])
        if statement is service.ADJUDICATION_PAIR_READ:
            return _Result([self.existing_pair] if self.existing_pair else [])
        if statement is service.ADJUDICATION_REVISION_READ:
            return _Result([self.predecessor] if self.predecessor else [])
        if statement is service.ADJUDICATION_SUCCESSOR_EXISTS:
            return _Result([self.existing_successor] if self.existing_successor else [])
        if statement is service.ADJUDICATION_INSERT:
            return _Result([{"adjudication_id": "new-adjudication", **params}])
        raise AssertionError(f"unexpected SQL: {sql[:120]}")


def _payload(**overrides):
    payload = {
        "left_event_id": LEFT,
        "right_event_id": RIGHT,
        "decision": "UNRESOLVED",
        "decision_state": "PROPOSED",
        "basis": "HUMAN_REVIEW",
        "rationale": "Reviewer has not established whether these observations share an occurrence.",
        "canonical_event_id": None,
        "supersedes_adjudication_id": None,
    }
    payload.update(overrides)
    return payload


def test_identity_candidate_discovery_returns_review_only_suggestions():
    row = {
        "left_event_id": LEFT,
        "right_event_id": RIGHT,
        "event_type": "CORPORATE_ACTION",
        "title": "Dividend declared",
        "left_source_owner_domain": "CUSTODIAN_A",
        "right_source_owner_domain": "EXCHANGE_B",
    }

    class CandidateDB:
        def execute(self, statement, params):
            assert statement is service.LIST_IDENTITY_CANDIDATES
            assert params == {"workspace_id": 7, "limit": 25}
            return _Result([row])

    result = service.list_identity_candidates(CandidateDB(), workspace_id=7, limit=25)
    assert result[0]["review_state"] == "AWAITING_HUMAN_REVIEW"
    assert "OCCURRENCE_TIME_EXACT" in result[0]["match_signals"]
    assert result[0]["event_type"] == "CORPORATE_ACTION"


def test_identity_candidate_discovery_rejects_invalid_workspace():
    with pytest.raises(ValueError, match="workspace_id"):
        service.list_identity_candidates(object(), workspace_id=0)


def test_adjudication_requires_both_events_in_the_requested_workspace():
    db = _AdjudicationDB(event_ids=(LEFT,))
    with pytest.raises(ValueError, match="requested workspace"):
        service.create_identity_adjudication(db, workspace_id=7, payload=_payload())
    assert not any("INSERT INTO public.ttl_event_identity_adjudications_v2" in sql for sql, _ in db.calls)


def test_duplicate_root_adjudication_is_rejected_and_successor_is_required():
    db = _AdjudicationDB(existing_pair={"adjudication_id": "prior"})
    with pytest.raises(ValueError, match="append a successor"):
        service.create_identity_adjudication(db, workspace_id=7, payload=_payload())
    assert not any("INSERT INTO public.ttl_event_identity_adjudications_v2" in sql for sql, _ in db.calls)


def test_successor_must_be_latest_and_must_not_branch():
    predecessor = {
        "workspace_id": 7,
        "left_event_id": LEFT,
        "right_event_id": RIGHT,
    }
    db = _AdjudicationDB(
        predecessor=predecessor,
        existing_successor={"adjudication_id": "already-superseded"},
    )
    payload = _payload(supersedes_adjudication_id=UUID("00000000-0000-4000-8000-000000000003"))
    with pytest.raises(ValueError, match="already has a successor"):
        service.create_identity_adjudication(db, workspace_id=7, payload=payload)
    assert not any("INSERT INTO public.ttl_event_identity_adjudications_v2" in sql for sql, _ in db.calls)


def test_revocation_must_be_a_successor_record():
    db = _AdjudicationDB()
    with pytest.raises(ValueError, match="must identify the predecessor"):
        service.create_identity_adjudication(
            db,
            workspace_id=7,
            payload=_payload(decision_state="REVOKED"),
            adjudicator_reference={
                "adjudicator_owner_domain": "AUTHORIZATION_V2",
                "adjudicator_object_type": "INTERNAL_USER",
                "adjudicator_canonical_id": "reviewer-1",
            },
        )
    assert not any("INSERT INTO public.ttl_event_identity_adjudications_v2" in sql for sql, _ in db.calls)



def test_valid_proposal_is_appended_without_adjudicator_identity():
    db = _AdjudicationDB()
    result = service.create_identity_adjudication(db, workspace_id=7, payload=_payload())
    assert isinstance(result["adjudication_id"], UUID)
    assert result["workspace_id"] == 7
    assert result["decision_state"] == "PROPOSED"
    assert result["adjudicator_canonical_id"] is None


def test_final_approved_same_occurrence_requires_authenticated_reviewer_and_canonical_event():
    db = _AdjudicationDB()
    result = service.create_identity_adjudication(
        db,
        workspace_id=7,
        payload=_payload(
            decision="SAME_OCCURRENCE",
            decision_state="APPROVED",
            canonical_event_id=LEFT,
        ),
        adjudicator_reference={
            "adjudicator_owner_domain": "AUTHORIZATION_V2",
            "adjudicator_object_type": "INTERNAL_USER",
            "adjudicator_canonical_id": "reviewer-1",
        },
    )
    assert result["decision_state"] == "APPROVED"
    assert result["canonical_event_id"] == LEFT
    assert result["adjudicator_canonical_id"] == "reviewer-1"


def test_final_decision_without_authenticated_reviewer_is_rejected():
    db = _AdjudicationDB()
    with pytest.raises(ValueError, match="authenticated adjudicator"):
        service.create_identity_adjudication(
            db,
            workspace_id=7,
            payload=_payload(decision_state="REJECTED"),
        )
    assert not any("INSERT INTO public.ttl_event_identity_adjudications_v2" in sql for sql, _ in db.calls)



def test_postgresql_adjudication_uses_transaction_scoped_pair_lock():
    from types import SimpleNamespace

    db = _AdjudicationDB()
    db.get_bind = lambda: SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

    result = service.create_identity_adjudication(
        db, workspace_id=7, payload=_payload(),
    )

    assert isinstance(result["adjudication_id"], UUID)
    assert result["workspace_id"] == 7
    assert db.calls[0][0] == service.ADJUDICATION_PAIR_TRANSACTION_LOCK.text
    assert isinstance(db.calls[0][1]["lock_key"], int)
