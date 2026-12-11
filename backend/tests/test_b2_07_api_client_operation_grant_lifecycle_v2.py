from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.api_clients_v2 import operation_grants as grants


class _FakeQuery:
    def __init__(self, result=None):
        self.result = result
        self.filters = []

    def filter(self, *criteria):
        self.filters.extend(criteria)
        return self

    def order_by(self, *criteria):
        return self

    def offset(self, value):
        return self

    def limit(self, value):
        return self

    def first(self):
        return self.result

    def all(self):
        return self.result or []


class _FakeMappings:
    def __init__(self, row):
        self.row = row

    def one(self):
        return self.row


class _FakeResult:
    def __init__(self, row):
        self.row = row

    def mappings(self):
        return _FakeMappings(self.row)


class _FakeDB:
    def __init__(self, *, client=None, function_result=None):
        self.info = {"ttl_rls_context": {"workspace_id": "7", "user_id": "42", "api_client_id": ""}}
        self.client = client
        self.function_result = function_result
        self.executed = []
        self.queries = []

    def query(self, model):
        result = self.client if model.__name__ == "TTLAPIClientV2" else []
        query = _FakeQuery(result)
        self.queries.append(query)
        return query

    def execute(self, statement, params):
        self.executed.append((str(statement), params))
        return _FakeResult(self.function_result)


@pytest.fixture
def active_client():
    return type("Client", (), {"client_status": "active"})()


def test_issue_requires_tz_aware_future_expiry():
    naive = datetime.now() + timedelta(hours=1)
    with pytest.raises(grants.APIClientOperationGrantError, match="timezone"):
        grants._validate_expiry(naive)
    with pytest.raises(grants.APIClientOperationGrantError, match="future"):
        grants._validate_expiry(datetime.now(timezone.utc) - timedelta(seconds=1))


def test_issue_checks_human_workspace_context_and_rejects_api_client_context():
    db = _FakeDB()
    db.info["ttl_rls_context"]["api_client_id"] = str(uuid4())
    with pytest.raises(grants.APIClientOperationGrantError, match="human_principal"):
        grants._require_human_workspace_context(db, workspace_id=7, actor_user_id=42)
    db.info["ttl_rls_context"]["api_client_id"] = ""
    grants._require_human_workspace_context(db, workspace_id=7, actor_user_id=42)


def test_issue_calls_narrow_db_function_and_appends_audit_in_same_transaction(monkeypatch, active_client):
    client_id = uuid4()
    expires = datetime.now(timezone.utc) + timedelta(days=30)
    db = _FakeDB(
        client=active_client,
        function_result={"result_grant_id": "api-client-operation:abc", "result_expires_at": expires},
    )
    audit_calls = []
    monkeypatch.setattr(grants, "log_audit_event", lambda db, **kwargs: audit_calls.append(kwargs))
    result = grants.issue_api_client_operation_grant(
        db, workspace_id=7, api_client_id=client_id, actor_user_id=42,
        expires_at=expires, reason="Approved integration access",
    )
    assert len(db.executed) == 1
    statement, params = db.executed[0]
    assert "ttl_b207_issue_api_client_operation_grant_v2" in statement
    assert params["workspace_id"] == 7
    assert params["api_client_id"] == client_id
    assert params["actor_user_id"] == 42
    assert params["expires_at"].tzinfo is not None
    assert result["operation_key"] == grants.OPERATION_KEY
    assert audit_calls[0]["commit"] is False
    assert audit_calls[0]["event_type"] == "api_client_operation_grant_issued"


def test_revoke_records_audit_only_when_function_changes_grant(monkeypatch, active_client):
    client_id = uuid4()
    db = _FakeDB(
        client=active_client,
        function_result={
            "result_grant_id": "api-client-operation:abc", "changed": True,
            "previous_status": "active", "current_status": "revoked",
        },
    )
    audit_calls = []
    monkeypatch.setattr(grants, "log_audit_event", lambda db, **kwargs: audit_calls.append(kwargs))
    result = grants.revoke_api_client_operation_grant(
        db, workspace_id=7, api_client_id=client_id,
        grant_id="api-client-operation:abc", actor_user_id=42,
        reason="Integration access no longer required",
    )
    assert result["changed"] is True
    assert "ttl_b207_revoke_api_client_operation_grant_v2" in db.executed[0][0]
    assert len(audit_calls) == 1
    assert audit_calls[0]["event_type"] == "api_client_operation_grant_revoked"
    assert audit_calls[0]["commit"] is False


def test_repeated_revoke_does_not_append_duplicate_audit(monkeypatch, active_client):
    db = _FakeDB(
        client=active_client,
        function_result={
            "result_grant_id": "api-client-operation:abc", "changed": False,
            "previous_status": "revoked", "current_status": "revoked",
        },
    )
    audit_calls = []
    monkeypatch.setattr(grants, "log_audit_event", lambda db, **kwargs: audit_calls.append(kwargs))
    result = grants.revoke_api_client_operation_grant(
        db, workspace_id=7, api_client_id=uuid4(),
        grant_id="api-client-operation:abc", actor_user_id=42,
        reason="Repeated revoke request accepted",
    )
    assert result["changed"] is False
    assert audit_calls == []


def test_function_sqlstate_and_marker_errors_are_safely_translated():
    class Orig:
        sqlstate = "23505"
        pgcode = "23505"
        diag = None

    class DBError(Exception):
        orig = Orig()

    translated = grants._translate_function_error(DBError("duplicate"))
    assert translated is not None
    assert translated.status_code == 409
    assert translated.code == "api_client_operation_grant_conflict"


def test_list_contract_is_workspace_and_operation_scoped():
    assert grants.OPERATION_KEY == "iec.general_acquisition.create"
    assert grants.OPERATION_CAPABILITY == "evidence.acquisition.manage"
    route_source = Path(__file__).parents[1] / "app/api/routes/api_client_management_v2.py"
    source = route_source.read_text(encoding="utf-8")
    assert "operation-grants" in source
    assert "Depends(_API_CLIENT_MANAGE)" in source
    assert "Depends(_API_CLIENT_READ)" in source
    assert "commit=False" in (Path(__file__).parents[1] / "app/services/api_clients_v2/operation_grants.py").read_text(encoding="utf-8")
