from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr

from app.services.administration_v2.iean import delivery_crypto, invitation_service
from app.services.administration_v2.iean.errors import InvitationExpired
from app.services.administration_v2.iean.invitation_service import InvitationService
from app.services.entitlements_v2 import resource_mappings, usage


class _Result:
    def __init__(self, value): self.value=value
    def mappings(self): return self
    def one_or_none(self): return self.value
    def one(self): return self.value


class _Db:
    def __init__(self, context, issue_result=None, issue_error=None):
        self.context=context
        self.issue_result=issue_result or {
            "result_code":"ISSUED", "expires_at":context["request_expires_at"],
            "delivery_state":"QUEUED" if context["participant_email"] else "MANUAL_DELIVERY_REQUIRED"
        }
        self.issue_error=issue_error
        self.calls=[]; self.commits=0; self.rollbacks=0
    def execute(self, statement, params):
        sql=str(statement); self.calls.append((sql,params))
        if "ttl_iean_invitation_issue_context_v2" in sql: return _Result(self.context)
        if "ttl_iean_issue_invitation_v2" in sql:
            if self.issue_error: raise self.issue_error
            return _Result(self.issue_result)
        raise AssertionError(sql)
    def commit(self): self.commits+=1
    def rollback(self): self.rollbacks+=1


def _ctx(email="person@example.test", expiry=None):
    return {
        "request_id":"REQ-D4B-001", "participant_id":"EPN-D4B-001",
        "request_status":"AUTHORIZED", "participant_status":"ACTIVE",
        "request_expires_at":expiry or datetime.now(timezone.utc)+timedelta(days=2),
        "participant_email":email,
    }


def _enable(monkeypatch):
    test_settings=SimpleNamespace(
        TTL_IEAN_INVITATION_DISPATCH_ENABLED=True,
        TTL_IEAN_INVITATION_ENCRYPTION_KEY=SecretStr(Fernet.generate_key().decode("ascii")),
        FRONTEND_BASE_URL="https://ttl.example.test",
        IEAN_INVITATION_EXPIRE_HOURS=168,
    )
    # Patch module-local settings rather than mutating the frozen Pydantic
    # application settings object; this is stable across supported Pydantic versions.
    monkeypatch.setattr(invitation_service,"settings",test_settings)
    monkeypatch.setattr(delivery_crypto,"settings",test_settings)


def _meter(monkeypatch, *, status="reserved", expiry=None, mapping_error=None, reserve_error=None):
    calls=[]
    def mapping(db, **kwargs):
        calls.append(("mapping",kwargs))
        if mapping_error: raise mapping_error
    def reserve(db, **kwargs):
        calls.append(("reserve",kwargs))
        if reserve_error: raise reserve_error
        return {
            "reservation_status":status,
            "expires_at":expiry or datetime.now(timezone.utc)+timedelta(minutes=45),
            "committed_event_id":"usage-event-1" if status=="committed" else None,
        }
    monkeypatch.setattr(resource_mappings,"require_validated_resource_mapping",mapping)
    monkeypatch.setattr(usage,"reserve_quota",reserve)
    return calls


def test_code_declares_exact_iean_operation_mapping_without_seeding_database():
    assert resource_mappings.IEAN_ENTITLEMENT_RESOURCE_MAPPINGS == {
        "quota.iean.external_requests.monthly": (
            "operation", "iean_evidence_requests.first_provider_accepted_dispatch"
        )
    }
    assert "IEAN_ENTITLEMENT_RESOURCE_MAPPINGS" in resource_mappings.__all__


def test_email_invitation_reserves_one_request_with_stable_identity_before_outbox_call(monkeypatch):
    _enable(monkeypatch)
    calls=_meter(monkeypatch)
    db=_Db(_ctx())
    result=InvitationService(db).issue_invitation(workspace_id=41,request_id="REQ-D4B-001",issued_by_user_id=9)
    assert result["delivery_state"]=="QUEUED"
    assert [x[0] for x in calls]==["mapping","reserve"]
    assert calls[0][1]=={
        "entitlement_key":"quota.iean.external_requests.monthly",
        "resource_type":"operation",
        "resource_key":"iean_evidence_requests.first_provider_accepted_dispatch",
    }
    assert calls[1][1]["quota_key"]=="quota.iean.external_requests.monthly"
    assert calls[1][1]["requested_quantity"]==1
    assert calls[1][1]["idempotency_key"]=="iean.request.issue:41:REQ-D4B-001"
    assert calls[1][1]["operation_key"]=="iean.request.issue"
    assert calls[1][1]["operation_reference"]=="REQ-D4B-001"
    assert calls[1][1]["actor_user_id"]==9
    assert calls[1][1]["ttl_seconds"]==3600
    assert len(db.calls)==2 and "ttl_iean_issue_invitation_v2" in db.calls[1][0]
    assert db.commits==1 and db.rollbacks==0


def test_manual_link_invitation_does_not_reserve_or_require_email_mapping(monkeypatch):
    _enable(monkeypatch)
    calls=_meter(monkeypatch)
    db=_Db(_ctx(email=""))
    result=InvitationService(db).issue_invitation(workspace_id=41,request_id="REQ-D4B-001",issued_by_user_id=9)
    assert result["delivery_state"]=="MANUAL_DELIVERY_REQUIRED"
    assert calls==[]
    assert len(db.calls)==2 and db.commits==1


def test_expired_request_is_marked_without_creating_a_meter_reservation(monkeypatch):
    _enable(monkeypatch)
    calls=_meter(monkeypatch)
    past=datetime.now(timezone.utc)-timedelta(minutes=2)
    db=_Db(_ctx(expiry=past),issue_result={"result_code":"REQUEST_EXPIRED","expires_at":past,"delivery_state":"NOT_DISPATCHED"})
    with pytest.raises(InvitationExpired):
        InvitationService(db).issue_invitation(workspace_id=41,request_id="REQ-D4B-001",issued_by_user_id=9)
    assert calls==[]
    assert db.commits==1 and db.rollbacks==0


@pytest.mark.parametrize("status",["expired","released","unknown","committed_without_event"])
def test_non_open_or_unverifiable_reservation_fails_closed_before_issue(monkeypatch,status):
    _enable(monkeypatch)
    _meter(monkeypatch,status=status,expiry=datetime.now(timezone.utc)+timedelta(minutes=5))
    db=_Db(_ctx())
    with pytest.raises(Exception,match="iean_"):
        InvitationService(db).issue_invitation(workspace_id=41,request_id="REQ-D4B-001",issued_by_user_id=9)
    assert len(db.calls)==1
    assert db.commits==0 and db.rollbacks==1


def test_expired_reservation_fails_closed_before_outbox_issue(monkeypatch):
    _enable(monkeypatch)
    _meter(monkeypatch,status="reserved",expiry=datetime.now(timezone.utc)-timedelta(seconds=1))
    db=_Db(_ctx())
    with pytest.raises(Exception,match="reservation_expired"):
        InvitationService(db).issue_invitation(workspace_id=41,request_id="REQ-D4B-001",issued_by_user_id=9)
    assert len(db.calls)==1 and db.rollbacks==1 and db.commits==0


def test_mapping_validation_failure_rolls_back_and_never_calls_issue_function(monkeypatch):
    _enable(monkeypatch)
    _meter(monkeypatch,mapping_error=RuntimeError("mapping_not_validated"))
    db=_Db(_ctx())
    with pytest.raises(RuntimeError,match="mapping_not_validated"):
        InvitationService(db).issue_invitation(workspace_id=41,request_id="REQ-D4B-001",issued_by_user_id=9)
    assert len(db.calls)==1 and db.rollbacks==1 and db.commits==0


def test_issue_failure_rolls_back_the_meter_reservation_and_outbox_unit(monkeypatch):
    _enable(monkeypatch)
    calls=_meter(monkeypatch)
    db=_Db(_ctx(),issue_error=RuntimeError("synthetic issue write failure"))
    with pytest.raises(RuntimeError,match="synthetic issue write failure"):
        InvitationService(db).issue_invitation(workspace_id=41,request_id="REQ-D4B-001",issued_by_user_id=9)
    assert [x[0] for x in calls]==["mapping","reserve"]
    assert db.commits==0 and db.rollbacks==1


def test_committed_request_replay_is_reused_without_reserving_a_second_unit(monkeypatch):
    _enable(monkeypatch)
    calls=_meter(monkeypatch,status="committed")
    db=_Db(_ctx())
    result=InvitationService(db).issue_invitation(workspace_id=41,request_id="REQ-D4B-001",issued_by_user_id=9)
    assert result["delivery_state"]=="QUEUED"
    assert len(calls)==2
    assert calls[1][1]["idempotency_key"]=="iean.request.issue:41:REQ-D4B-001"
    assert db.commits==1


def test_sql_guards_reserve_and_provider_accepted_commit_transaction_boundaries():
    sql=(Path(__file__).parents[2]/"app"/"services"/"administration_v2"/"iean"/"sql"/"06_d4b_apply_TTL244_ONLY.sql").read_text(encoding="utf-8").lower()
    issue=sql[sql.index("create or replace function public.ttl_iean_issue_invitation_v2"):sql.index("create or replace function public.ttl_iean_claim_next_invitation_delivery_v2")]
    claim=sql[sql.index("create or replace function public.ttl_iean_claim_next_invitation_delivery_v2"):sql.index("create or replace function public.ttl_iean_complete_invitation_delivery_v2")]
    complete=sql[sql.index("create or replace function public.ttl_iean_complete_invitation_delivery_v2"):sql.index("revoke all on function public.ttl_iean_assert_external_request_reservation_v2")]
    assert "ttl_iean_assert_external_request_reservation_v2" in issue
    assert issue.index("ttl_iean_assert_external_request_reservation_v2") < issue.index("insert into public.iean_invitations")
    assert "ttl_usage_reservations_v2" in claim and "reservation_status='reserved'" in claim
    assert "ttl_iean_commit_external_request_usage_v2" in complete
    assert complete.index("if p_result_code='accepted_by_provider' then") < complete.index("ttl_iean_commit_external_request_usage_v2") < complete.index("update public.ttl_iean_invitation_delivery_outbox_v2")


def test_sql_uses_stable_request_reservation_and_reservation_commit_idempotency_keys():
    sql=(Path(__file__).parents[2]/"app"/"services"/"administration_v2"/"iean"/"sql"/"06_d4b_apply_TTL244_ONLY.sql").read_text(encoding="utf-8").lower()
    assert "iean.request.issue:" in sql
    assert "reservation:'||v_res.usage_reservation_id::text||':commit" in sql
    assert "on conflict (workspace_id, quota_key, idempotency_key) do nothing" in sql
    assert "reservation_status in ('reserved','expired')" in sql


def test_manual_sql_is_scoped_and_does_not_seed_or_activate_commercial_records():
    sql=(Path(__file__).parents[2]/"app"/"services"/"administration_v2"/"iean"/"sql"/"06_d4b_apply_TTL244_ONLY.sql").read_text(encoding="utf-8").lower()
    assert "current_database()<>'ttl244_acceptance'" in sql
    assert "current_user<>'neondb_owner'" in sql
    for forbidden in ["insert into public.ttl_entitlement_definitions_v2","insert into public.ttl_entitlement_resource_mappings_v2","insert into public.ttl_entitlement_grants_v2","insert into public.ttl_subscriptions_v2","update public.ttl_entitlement_definitions_v2","update public.ttl_entitlement_grants_v2","update public.ttl_subscriptions_v2","alter table public.ttl_usage_reservations_v2 disable row level security"]:
        assert forbidden not in sql
    assert "grant select" not in sql and "grant insert" not in sql and "grant update" not in sql
    assert "revoke all on function public.ttl_iean_commit_external_request_usage_v2" in sql


def test_database_preflight_and_rollback_are_manual_and_fail_closed():
    base=Path(__file__).parents[2]/"app"/"services"/"administration_v2"/"iean"/"sql"
    pre=(base/"05_d4b_preflight_read_only.sql").read_text(encoding="utf-8").lower()
    post=(base/"07_d4b_postcheck_read_only.sql").read_text(encoding="utf-8").lower()
    rb_raw=(base/"08_d4b_rollback_TTL244_ONLY.sql").read_text(encoding="utf-8")
    rb=rb_raw.lower()
    assert "begin transaction read only" in pre and "rollback;" in pre
    assert "begin transaction read only" in post and "rollback;" in post
    assert "d4b_activity_exists_rollback_refused" in rb
    assert "drop function public.ttl_iean_assert_external_request_reservation_v2" in rb
    assert "drop function public.ttl_iean_commit_external_request_usage_v2" in rb
    d4a_base=(Path(__file__).parents[2]/"app"/"services"/"administration_v2"/"iean"/"sql"/"02_apply_TTL244_ONLY.sql").read_text(encoding="utf-8")
    import re
    for function_name in ("ttl_iean_issue_invitation_v2","ttl_iean_claim_next_invitation_delivery_v2","ttl_iean_complete_invitation_delivery_v2"):
        baseline=re.search(rf"CREATE FUNCTION public\.{function_name}\(.*?\n\$function\$;",d4a_base,re.S|re.I).group(0).replace("CREATE FUNCTION","CREATE OR REPLACE FUNCTION",1)
        restored=re.search(rf"CREATE OR REPLACE FUNCTION public\.{function_name}\(.*?\n\$function\$;",rb_raw,re.S|re.I).group(0)
        assert restored == baseline
        assert "ttl_iean_assert_external_request_reservation_v2" not in restored
        assert "ttl_iean_commit_external_request_usage_v2" not in restored
