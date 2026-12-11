from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.core.config import settings
from app.services.administration_v2.iean import dispatch_worker
from app.services.administration_v2.iean.delivery_crypto import (
    decrypt_dispatch_value,
    encrypt_dispatch_value,
)
from app.services.administration_v2.iean.errors import InvitationExpired
from app.services.administration_v2.iean.invitation_service import InvitationService


class _MappingResult:
    def __init__(self, value):
        self.value = value

    def mappings(self):
        return self

    def one_or_none(self):
        return self.value

    def one(self):
        return self.value


class _InvitationSession:
    def __init__(self, context, issue_result=None, issue_error=None):
        self.context = context
        self.issue_result = issue_result or {
            "result_code": "ISSUED",
            "expires_at": context["request_expires_at"],
            "delivery_state": "QUEUED" if context["participant_email"] else "MANUAL_DELIVERY_REQUIRED",
        }
        self.issue_error = issue_error
        self.calls = []
        self.commits = 0
        self.rollbacks = 0

    def execute(self, statement, parameters):
        sql = str(statement)
        self.calls.append((sql, parameters))
        if "ttl_iean_invitation_issue_context_v2" in sql:
            return _MappingResult(self.context)
        if "ttl_iean_issue_invitation_v2" in sql:
            if self.issue_error:
                raise self.issue_error
            return _MappingResult(self.issue_result)
        raise AssertionError(f"Unexpected SQL: {sql}")

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1



def _patch_iean_meter_helpers(monkeypatch, *, status="reserved"):
    from app.services.entitlements_v2 import resource_mappings, usage

    future = datetime.now(timezone.utc) + timedelta(hours=1)
    monkeypatch.setattr(
        resource_mappings,
        "require_validated_resource_mapping",
        lambda _db, **_kwargs: None,
    )
    monkeypatch.setattr(
        usage,
        "reserve_quota",
        lambda _db, **_kwargs: {
            "reservation_status": status,
            "expires_at": future,
            "committed_event_id": "usage-event-test" if status == "committed" else None,
        },
    )


def _context(*, email="reviewer@example.test", expiry=None):
    return {
        "request_id": "REQ-D4A-001",
        "participant_id": "EPN-D4A-001",
        "request_status": "AUTHORIZED",
        "participant_status": "ACTIVE",
        "request_expires_at": expiry or (datetime.now(timezone.utc) + timedelta(days=4)),
        "participant_email": email,
    }


def _enable_feature(monkeypatch):
    monkeypatch.setattr(settings, "TTL_IEAN_INVITATION_DISPATCH_ENABLED", True, raising=False)
    monkeypatch.setattr(
        settings,
        "TTL_IEAN_INVITATION_ENCRYPTION_KEY",
        SecretStr(Fernet.generate_key().decode("ascii")),
        raising=False,
    )
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", "https://example.test", raising=False)
    monkeypatch.setattr(settings, "RESEND_API_KEY", "test-resend-key", raising=False)
    monkeypatch.setattr(settings, "EMAIL_FROM", "TTL Test <no-reply@example.test>", raising=False)


def test_invitation_and_encrypted_email_outbox_are_enqueued_in_one_session_commit(monkeypatch):
    _enable_feature(monkeypatch)
    _patch_iean_meter_helpers(monkeypatch)
    db = _InvitationSession(_context())
    result = InvitationService(db).issue_invitation(
        workspace_id=41,
        request_id="REQ-D4A-001",
        issued_by_user_id=9,
    )

    assert result["delivery_state"] == "QUEUED"
    assert result["invitation_url"].startswith("https://example.test/external/iean/redeem#token=")
    assert len(db.calls) == 2
    assert "ttl_iean_invitation_issue_context_v2" in db.calls[0][0]
    issue_sql, params = db.calls[1]
    assert "ttl_iean_issue_invitation_v2" in issue_sql
    assert db.commits == 1
    assert db.rollbacks == 0
    assert params["recipient_email_sha256"]
    assert decrypt_dispatch_value(params["recipient_email_ciphertext"]) == "reviewer@example.test"
    raw_token = result["invitation_url"].split("#token=", 1)[1]
    assert decrypt_dispatch_value(params["invitation_token_ciphertext"]) == raw_token
    assert raw_token not in params["invitation_token_ciphertext"]
    assert "reviewer@example.test" not in params["recipient_email_ciphertext"]


def test_participant_without_email_uses_manual_delivery_and_does_not_create_email_envelope(monkeypatch):
    monkeypatch.setattr(settings, "TTL_IEAN_INVITATION_DISPATCH_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "TTL_IEAN_INVITATION_ENCRYPTION_KEY", None, raising=False)
    monkeypatch.setattr(settings, "FRONTEND_BASE_URL", "https://example.test", raising=False)
    db = _InvitationSession(_context(email=None))

    result = InvitationService(db).issue_invitation(
        workspace_id=41,
        request_id="REQ-D4A-001",
        issued_by_user_id=9,
    )

    assert result["delivery_state"] == "MANUAL_DELIVERY_REQUIRED"
    params = db.calls[1][1]
    assert params["recipient_email_sha256"] is None
    assert params["recipient_email_ciphertext"] is None
    assert params["invitation_token_ciphertext"] is None
    assert db.commits == 1


def test_expired_request_state_is_committed_before_expired_result_is_returned(monkeypatch):
    _enable_feature(monkeypatch)
    db = _InvitationSession(
        _context(expiry=datetime.now(timezone.utc) - timedelta(minutes=1)),
        issue_result={
            "result_code": "REQUEST_EXPIRED",
            "expires_at": datetime.now(timezone.utc) - timedelta(minutes=1),
            "delivery_state": "NOT_DISPATCHED",
        },
    )

    with pytest.raises(InvitationExpired):
        InvitationService(db).issue_invitation(
            workspace_id=41,
            request_id="REQ-D4A-001",
            issued_by_user_id=9,
        )

    assert db.commits == 1
    assert db.rollbacks == 0


def test_issue_database_error_rolls_back_whole_invitation_unit(monkeypatch):
    _enable_feature(monkeypatch)
    _patch_iean_meter_helpers(monkeypatch)
    db = _InvitationSession(_context(), issue_error=RuntimeError("synthetic database failure"))

    with pytest.raises(RuntimeError, match="synthetic database failure"):
        InvitationService(db).issue_invitation(
            workspace_id=41,
            request_id="REQ-D4A-001",
            issued_by_user_id=9,
        )

    assert db.commits == 0
    assert db.rollbacks == 1


def test_dark_default_preserves_legacy_invitation_path(monkeypatch):
    monkeypatch.setattr(settings, "TTL_IEAN_INVITATION_DISPATCH_ENABLED", False, raising=False)
    service = InvitationService(object())
    expected = {"delivery_state": "ISSUED_NOT_DELIVERED"}
    monkeypatch.setattr(service, "_issue_invitation_legacy", lambda **_kwargs: expected)

    result = service.issue_invitation(
        workspace_id=41,
        request_id="REQ-D4A-001",
        issued_by_user_id=9,
    )

    assert result is expected


class _WorkerSession:
    def __init__(self, row=None):
        self.row = row
        self.calls = []
        self.commits = 0
        self.rollbacks = 0

    def execute(self, statement, parameters):
        self.calls.append((str(statement), parameters))
        if "ttl_iean_claim_next_invitation_delivery_v2" in str(statement):
            return SimpleNamespace(mappings=lambda: SimpleNamespace(first=lambda: self.row))
        if "ttl_iean_complete_invitation_delivery_v2" in str(statement):
            return SimpleNamespace(scalar_one=lambda: True)
        raise AssertionError(str(statement))

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        pass


def test_dispatcher_decrypts_and_submits_one_email_then_persists_provider_acceptance(monkeypatch):
    _enable_feature(monkeypatch)
    monkeypatch.setattr(settings, "TTL_DATABASE_SERVICE", "notifications_dispatcher", raising=False)
    monkeypatch.setattr(settings, "TTL_NOTIFICATIONS_DISPATCHER_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "TTL_IEAN_INVITATION_DISPATCH_ENABLED", True, raising=False)
    token = "a" * 64
    claim = {
        "dispatch_id": uuid4(),
        "workspace_id": 41,
        "request_id": "REQ-D4A-001",
        "invitation_id": "INV-D4A-001",
        "attempt_id": uuid4(),
        "lease_token": uuid4(),
        "recipient_email_sha256": __import__(
            "app.services.administration_v2.iean.delivery_crypto",
            fromlist=["recipient_email_sha256"],
        ).recipient_email_sha256("reviewer@example.test"),
        "recipient_email_ciphertext": encrypt_dispatch_value("reviewer@example.test"),
        "invitation_token_ciphertext": encrypt_dispatch_value(token),
        "expires_at": datetime.now(timezone.utc) + timedelta(days=2),
    }
    claim_db = _WorkerSession(claim)
    complete_db = _WorkerSession()
    sessions = iter([claim_db, complete_db])
    monkeypatch.setattr(dispatch_worker, "SessionLocal", lambda: next(sessions))
    monkeypatch.setattr(dispatch_worker, "clear_rls_context", lambda _db: None)
    sent = []

    def send_email(recipient, subject, html_body):
        sent.append((recipient, subject, html_body))
        return SimpleNamespace(
            accepted=True,
            provider_message_id="resend-message-001",
            provider_status_code=202,
            error_type=None,
        )

    assert dispatch_worker.process_one_iean_invitation("worker-1", email_sender=send_email) is True
    assert sent[0][0] == "reviewer@example.test"
    assert f"#token={token}" in sent[0][2]
    assert "reviewer@example.test" not in sent[0][2]
    assert "resend-message-001" not in sent[0][2]
    assert claim_db.commits == 1 and complete_db.commits == 1
    assert complete_db.calls[0][1]["result_code"] == "ACCEPTED_BY_PROVIDER"
    assert complete_db.calls[0][1]["provider_message_id"] == "resend-message-001"



def test_dispatcher_rejects_email_ciphertext_hash_mismatch_before_provider_submission(monkeypatch):
    _enable_feature(monkeypatch)
    monkeypatch.setattr(settings, "TTL_DATABASE_SERVICE", "notifications_dispatcher", raising=False)
    monkeypatch.setattr(settings, "TTL_NOTIFICATIONS_DISPATCHER_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "TTL_IEAN_INVITATION_DISPATCH_ENABLED", True, raising=False)
    claim = {
        "dispatch_id": uuid4(),
        "workspace_id": 41,
        "request_id": "REQ-D4A-001",
        "invitation_id": "INV-D4A-001",
        "attempt_id": uuid4(),
        "lease_token": uuid4(),
        "recipient_email_sha256": "0" * 64,
        "recipient_email_ciphertext": encrypt_dispatch_value("reviewer@example.test"),
        "invitation_token_ciphertext": encrypt_dispatch_value("a" * 64),
        "expires_at": datetime.now(timezone.utc) + timedelta(days=2),
    }
    claim_db = _WorkerSession(claim)
    complete_db = _WorkerSession()
    sessions = iter([claim_db, complete_db])
    monkeypatch.setattr(dispatch_worker, "SessionLocal", lambda: next(sessions))
    monkeypatch.setattr(dispatch_worker, "clear_rls_context", lambda _db: None)
    sent = []

    def send_email(*args):
        sent.append(args)
        raise AssertionError("provider must not receive an invalid envelope")

    assert dispatch_worker.process_one_iean_invitation("worker-1", email_sender=send_email) is True
    assert sent == []
    assert complete_db.calls[0][1]["result_code"] == "PERMANENT_FAILURE"
    assert complete_db.calls[0][1]["error_type"] == "recipient_hash_mismatch"

def test_dispatcher_remains_dark_when_d4a_flag_is_false(monkeypatch):
    monkeypatch.setattr(settings, "TTL_DATABASE_SERVICE", "notifications_dispatcher", raising=False)
    monkeypatch.setattr(settings, "TTL_NOTIFICATIONS_DISPATCHER_ENABLED", True, raising=False)
    monkeypatch.setattr(settings, "TTL_IEAN_INVITATION_DISPATCH_ENABLED", False, raising=False)
    monkeypatch.setattr(dispatch_worker, "SessionLocal", lambda: (_ for _ in ()).throw(AssertionError("DB must not be opened")))

    assert dispatch_worker.process_one_iean_invitation("worker-1") is False


def test_provider_result_classification_retries_transient_failures_and_stops_permanent_failures():
    assert dispatch_worker._classify_provider_result(
        SimpleNamespace(accepted=False, error_type=None, provider_status_code=503)
    )[0] == "RETRYABLE_FAILURE"
    assert dispatch_worker._classify_provider_result(
        SimpleNamespace(accepted=False, error_type=None, provider_status_code=422)
    )[0] == "PERMANENT_FAILURE"
    assert dispatch_worker._classify_provider_result(
        SimpleNamespace(accepted=True, error_type=None, provider_status_code=202)
    )[0] == "ACCEPTED_BY_PROVIDER"



def test_expired_invitation_is_not_rendered_for_provider_dispatch(monkeypatch):
    _enable_feature(monkeypatch)
    with pytest.raises(ValueError, match="IEAN_INVITATION_EXPIRED_BEFORE_DISPATCH"):
        dispatch_worker._render_message(
            invitation_url="a" * 64,
            expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        )


def test_notifications_dispatcher_services_both_queues_per_pass(monkeypatch):
    from threading import Event
    from app.services.notifications_v2.dispatcher import worker as notifications_worker

    calls = []
    stop = Event()
    monkeypatch.setattr(notifications_worker, "_STOP_REQUESTED", stop)
    monkeypatch.setattr(notifications_worker, "_require_dispatcher_process", lambda: None)
    monkeypatch.setattr(settings, "TTL_NOTIFICATIONS_DISPATCHER_POLL_SECONDS", 1.0, raising=False)

    def process_iean(_worker):
        calls.append("iean")
        return True

    def process_workspace(_worker):
        calls.append("workspace")
        stop.set()
        return False

    monkeypatch.setattr(notifications_worker, "process_one_iean_invitation", process_iean)
    monkeypatch.setattr(notifications_worker, "process_one", process_workspace)
    notifications_worker.run_forever()

    assert calls == ["iean", "workspace"]

def test_migration_uses_owner_definer_functions_for_access_and_never_grants_table_access():
    from pathlib import Path

    sql = (
        Path(__file__).parents[2]
        / "app" / "services" / "administration_v2" / "iean" / "sql"
        / "02_apply_TTL244_ONLY.sql"
    ).read_text(encoding="utf-8").lower()
    assert "security definer" in sql
    assert "force row level security" in sql
    assert "grant execute on function public.ttl_iean_issue_invitation_v2" in sql
    assert "grant execute on function public.ttl_iean_claim_next_invitation_delivery_v2" in sql
    assert "grant select" not in sql
    assert "grant insert" not in sql
    assert "grant update" not in sql
    assert "current_database() <> 'ttl244_acceptance'" in sql
    assert "trg_ttl_iean_cancel_pending_invitation_delivery_v2" in sql
    assert "trg_ttl_iean_cancel_request_invitation_delivery_v2" in sql
    assert "trg_ttl_iean_cancel_participant_invitation_delivery_v2" in sql
    assert "i.status='issued' and r.status='issued' and upper(p.status)='active'" in sql
    assert "recipient_email_ciphertext=null" in sql
    assert "invitation_token_ciphertext=null" in sql
    assert "invitation_expired" in sql
    assert "limit 1\n     for update of d skip locked" in sql
    assert "v_row.lease_token is distinct from p_lease_token" in sql
    assert "old.status='issued' and new.status is distinct from 'issued'" in sql
    assert "recipient_email_sha256 varchar" in sql
    assert "r.workspace_id=d.workspace_id" in sql
