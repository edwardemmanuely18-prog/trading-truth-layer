from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.services.data_governance_v2 import service as dg05


def _capture_audit(monkeypatch):
    events: list[dict] = []
    monkeypatch.setattr(dg05, "_audit", lambda _db, **kwargs: events.append(kwargs))
    return events


WORKSPACE_ID = 1
POLICY_ID = "598f04bf-a9c5-4786-bdd3-0488d2c2ff0c"
VERSION_ID = "5c5811ec-15b6-4b0a-82ac-d641d45ba440"
SUBMISSION_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
DECISION_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
ACTIVATION_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
NOW = datetime(2026, 12, 13, 9, 0, tzinfo=timezone.utc)


class FakeRow:
    def __init__(self, values: dict):
        self._mapping = values

    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self._mapping.values())[key]
        return self._mapping[key]


class FakeResult:
    def __init__(self, first=None, scalar=None):
        self._first = FakeRow(first) if isinstance(first, dict) else first
        self._scalar = scalar

    def mappings(self):
        return self

    def first(self):
        return self._first

    def scalar(self):
        return self._scalar


class FakeSession:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.commits = 0
        self.rollbacks = 0

    @staticmethod
    def _row(**values):
        return FakeRow(values)

    def execute(self, statement, params=None):
        sql = str(statement)
        params = params or {}
        self.calls.append((sql, params))

        if "pg_advisory_xact_lock" in sql:
            return FakeResult()

        if "SELECT policy_id::text AS policy_id, policy_key, record_type_code" in sql:
            return FakeResult(first={
                "policy_id": POLICY_ID,
                "policy_key": "dg03-acceptance-institutional-profile-20261130",
                "record_type_code": "INSTITUTIONAL_PROFILE",
            })

        if "SELECT policy_key, record_type_code FROM public.ttl_dg_retention_policies_v2" in sql:
            return FakeResult(first={
                "policy_key": "dg03-acceptance-institutional-profile-20261130",
                "record_type_code": "INSTITUTIONAL_PROFILE",
            })

        if "FROM public.ttl_dg_record_catalogue_v2" in sql:
            return FakeResult(first={
                "record_type_code": "INSTITUTIONAL_PROFILE",
                "scope_kind": "WORKSPACE",
                "is_currently_effective": True,
            })

        if "SELECT policy_version_id::text AS policy_version_id" in sql and "FOR SHARE" in sql:
            return FakeResult(first={
                "policy_version_id": VERSION_ID,
                "policy_id": POLICY_ID,
                "workspace_id": WORKSPACE_ID,
                "version_number": 2,
                "policy_name": "DG-03 Acceptance Test — Institutional Profile Retention",
                "policy_description": "Synthetic acceptance-test draft only.",
                "retention_mode": "FIXED_PERIOD",
                "retention_period_days": 366,
                "retention_start_event": "RECORD_CREATED",
                "basis_type": "OPERATIONAL",
                "basis_reference": "DG03-TEST-ONLY: No approved retention authority.",
                "basis_description": "Synthetic fixture; not approved for operational enforcement.",
                "status": "DRAFT",
                "effective_from": None,
                "change_reason": "DG03 test fixture; no record action authorized.",
                "created_by_user_id": 1,
                "created_at": NOW,
            })

        if "SELECT COALESCE(MAX(version_number),0) AS latest_version" in sql:
            return FakeResult(first=(2,))

        if "SELECT COALESCE(MAX(version_number),0) FROM public.ttl_dg_retention_policy_versions_v2" in sql:
            return FakeResult(scalar=2)

        if "SELECT submission_id::text AS submission_id" in sql:
            return FakeResult(first=None)

        if "SELECT s.submission_id::text AS submission_id, s.policy_version_id::text AS policy_version_id" in sql:
            return FakeResult(first={
                "submission_id": SUBMISSION_ID,
                "policy_version_id": VERSION_ID,
                "version_number": 2,
                "policy_author_user_id": 1,
                "submitted_by_user_id": 4,
                "decision_id": DECISION_ID,
                "decision_code": "APPROVED",
                "decided_by_user_id": 17,
                "effective_from": None,
                "record_type_code": "INSTITUTIONAL_PROFILE",
            })

        if (
            "FROM public.ttl_dg_retention_policy_submissions_v2 s" in sql
            and "JOIN public.ttl_dg_retention_policy_versions_v2 v" in sql
        ):
            return FakeResult(first={
                "submission_id": SUBMISSION_ID,
                "policy_id": POLICY_ID,
                "policy_version_id": VERSION_ID,
                "version_number": 2,
                "policy_author_user_id": 1,
                "submitted_by_user_id": 4,
                "policy_key": "dg03-acceptance-institutional-profile-20261130",
                "record_type_code": "INSTITUTIONAL_PROFILE",
                "version_status": "DRAFT",
            })

        if (
            "FROM public.ttl_dg_retention_policy_submissions_v2 s" in sql
            and "JOIN public.ttl_dg_retention_policies_v2 p" in sql
        ):
            return FakeResult(first={
                "policy_id": POLICY_ID,
                "record_type_code": "INSTITUTIONAL_PROFILE",
            })

        if "SELECT decision_id FROM public.ttl_dg_retention_policy_decisions_v2" in sql:
            return FakeResult(first=None)

        if "SELECT policy_id::text AS policy_id, activation_event_id::text AS activation_event_id" in sql:
            return FakeResult(first=None)

        if "INSERT INTO public.ttl_dg_retention_policy_submissions_v2" in sql:
            assert params["policy_author_user_id"] == 1
            assert params["submitted_by_user_id"] == 4
            assert len(params["submission_sha256"]) == 64
            return FakeResult(first={
                "submission_id": SUBMISSION_ID,
                "workspace_id": WORKSPACE_ID,
                "policy_id": POLICY_ID,
                "policy_version_id": VERSION_ID,
                "version_number": 2,
                "policy_author_user_id": 1,
                "submitted_by_user_id": 4,
                "submission_reason": params["submission_reason"],
                "submission_sha256": params["submission_sha256"],
                "submitted_at": NOW,
            })

        if "INSERT INTO public.ttl_dg_retention_policy_decisions_v2" in sql:
            assert params["policy_author_user_id"] == 1
            assert params["submitted_by_user_id"] == 4
            assert params["decided_by_user_id"] == 17
            return FakeResult(first={
                "decision_id": DECISION_ID,
                "workspace_id": WORKSPACE_ID,
                "policy_id": POLICY_ID,
                "submission_id": SUBMISSION_ID,
                "policy_author_user_id": 1,
                "submitted_by_user_id": 4,
                "decided_by_user_id": params["decided_by_user_id"],
                "decision_code": params["decision_code"],
                "decision_reason": params["decision_reason"],
                "decided_at": NOW,
            })

        if "INSERT INTO public.ttl_dg_retention_policy_activation_events_v2" in sql:
            assert params["policy_author_user_id"] == 1
            assert params["submitted_by_user_id"] == 4
            assert params["decided_by_user_id"] == 17
            assert params["activated_by_user_id"] == 14
            return FakeResult(first={
                "activation_event_id": ACTIVATION_ID,
                "workspace_id": WORKSPACE_ID,
                "policy_id": POLICY_ID,
                "record_type_code": "INSTITUTIONAL_PROFILE",
                "submission_id": SUBMISSION_ID,
                "decision_id": DECISION_ID,
                "policy_version_id": VERSION_ID,
                "version_number": 2,
                "activated_by_user_id": 14,
                "supersedes_policy_id": None,
                "supersedes_activation_event_id": None,
                "activation_reason": params["activation_reason"],
                "activated_at": NOW,
            })

        if "INSERT INTO public.ttl_dg_retention_policy_current_v2" in sql:
            assert params["activated_by_user_id"] == 14
            return FakeResult(first={
                "workspace_id": WORKSPACE_ID,
                "record_type_code": "INSTITUTIONAL_PROFILE",
                "policy_id": POLICY_ID,
                "activation_event_id": ACTIVATION_ID,
                "policy_version_id": VERSION_ID,
                "version_number": 2,
                "activated_by_user_id": 14,
                "activated_at": NOW,
                "updated_at": NOW,
            })

        raise AssertionError(f"Unexpected SQL in isolated DG05 test: {sql[:240]}")

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def _submit(db, actor=4):
    return dg05.submit_retention_policy_version(
        db,
        workspace_id=WORKSPACE_ID,
        actor_user_id=actor,
        policy_id=POLICY_ID,
        policy_version_id=VERSION_ID,
        expected_latest_version=2,
        submission_reason="Acceptance-only lifecycle exercise; no record action authorized.",
    )


def test_submission_succeeds_for_user4_and_hashes_immutable_snapshot(monkeypatch):
    audit_events = _capture_audit(monkeypatch)
    db = FakeSession()
    result = _submit(db, actor=4)
    assert result["submitted_by_user_id"] == 4
    assert result["policy_author_user_id"] == 1
    assert len(result["submission_sha256"]) == 64
    assert db.commits == 1 and db.rollbacks == 0
    assert audit_events[-1]["actor_user_id"] == 4


def test_policy_author_cannot_submit_own_version(monkeypatch):
    _capture_audit(monkeypatch)
    db = FakeSession()
    with pytest.raises(dg05.DataGovernanceConflict, match="author cannot submit"):
        _submit(db, actor=1)
    assert db.commits == 0 and db.rollbacks == 1
    assert not any("INSERT INTO public.ttl_dg_retention_policy_submissions_v2" in sql for sql, _ in db.calls)


def test_independent_reviewer_user17_can_approve_user4_submission(monkeypatch):
    audit_events = _capture_audit(monkeypatch)
    db = FakeSession()
    result = dg05.decide_retention_policy_submission(
        db,
        workspace_id=WORKSPACE_ID,
        actor_user_id=17,
        submission_id=SUBMISSION_ID,
        decision_code="APPROVED",
        decision_reason="Independent acceptance review of the synthetic fixture only.",
    )
    assert result["decided_by_user_id"] == 17
    assert result["submitted_by_user_id"] == 4
    assert result["policy_author_user_id"] == 1
    assert db.commits == 1 and db.rollbacks == 0
    assert audit_events[-1]["actor_user_id"] == 17


@pytest.mark.parametrize("actor", [1, 4])
def test_author_or_submitter_cannot_review_own_submission(actor, monkeypatch):
    _capture_audit(monkeypatch)
    db = FakeSession()
    with pytest.raises(dg05.DataGovernanceConflict, match="Independent review is required"):
        dg05.decide_retention_policy_submission(
            db,
            workspace_id=WORKSPACE_ID,
            actor_user_id=actor,
            submission_id=SUBMISSION_ID,
            decision_code="APPROVED",
            decision_reason="Invalid self-review attempt for the test fixture.",
        )
    assert db.commits == 0 and db.rollbacks == 1
    assert not any("INSERT INTO public.ttl_dg_retention_policy_decisions_v2" in sql for sql, _ in db.calls)


def test_distinct_activator_user14_activates_approved_version_without_record_disposition(monkeypatch):
    audit_events = _capture_audit(monkeypatch)
    db = FakeSession()
    result = dg05.activate_retention_policy_version(
        db,
        workspace_id=WORKSPACE_ID,
        actor_user_id=14,
        policy_id=POLICY_ID,
        policy_version_id=VERSION_ID,
        activation_reason="Acceptance-only manual activation; no record action authorized.",
    )
    assert result["activated_by_user_id"] == 14
    assert result["current"]["policy_version_id"] == VERSION_ID
    assert db.commits == 1 and db.rollbacks == 0
    assert audit_events[-1]["actor_user_id"] == 14
    executed_sql = "\n".join(sql for sql, _ in db.calls).lower()
    assert "delete from" not in executed_sql
    assert "update public." not in executed_sql
    assert "archiv" not in executed_sql
    assert "disposition" not in executed_sql


@pytest.mark.parametrize("actor", [1, 4, 17])
def test_author_submitter_or_reviewer_cannot_activate(actor, monkeypatch):
    _capture_audit(monkeypatch)
    db = FakeSession()
    with pytest.raises(dg05.DataGovernanceConflict, match="activator must be distinct"):
        dg05.activate_retention_policy_version(
            db,
            workspace_id=WORKSPACE_ID,
            actor_user_id=actor,
            policy_id=POLICY_ID,
            policy_version_id=VERSION_ID,
            activation_reason="Invalid actor-separation test attempt.",
        )
    assert db.commits == 0 and db.rollbacks == 1
    assert not any("INSERT INTO public.ttl_dg_retention_policy_activation_events_v2" in sql for sql, _ in db.calls)
