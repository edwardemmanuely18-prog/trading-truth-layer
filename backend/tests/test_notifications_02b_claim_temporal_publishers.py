from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.claim_operations_v2 import notifications as claim_notifications
from app.services.temporal_trust_v2 import notifications as temporal_notifications


class FakePublication:
    def __init__(self, event_type: str, source_event_id: str):
        self.source_event_type = event_type
        self.source_event_id = source_event_id
        self.receipt_id = "receipt-test"
        self.enqueue_result = SimpleNamespace(result_code="ENQUEUED")


def capture(monkeypatch, module):
    calls = []

    def fake_publish(db, **kwargs):
        calls.append(kwargs)
        return FakePublication(kwargs["source_event_type"], kwargs["source_event_id"])

    monkeypatch.setattr(module, "publish_source_event_notification", fake_publish)
    return calls


def test_claim_lifecycle_event_mapping_stable_id_and_safe_context(monkeypatch):
    calls = capture(monkeypatch, claim_notifications)
    args = dict(
        workspace_id=11, claim_id=42, version_number=3,
        claim_type="FINANCIAL", lifecycle="VERIFIED", visibility="WORKSPACE",
        action="verify", audit_source_event_id="claim_verified:11:42:3:abc123", actor_user_id=7,
    )
    first = claim_notifications.publish_claim_lifecycle_notification(object(), **args)
    second = claim_notifications.publish_claim_lifecycle_notification(object(), **args)
    assert first.event_type == "CLAIM_VERIFIED"
    assert calls[0]["source_event_id"] == calls[1]["source_event_id"]
    assert calls[0]["source_domain"] == "claim_operations"
    assert calls[0]["source_entity_type"] == "ucs_claim"
    assert calls[0]["actor_user_id"] == 7
    assert calls[0]["safe_context_json"] == {
        "claim_id": 42, "version_number": 3, "claim_type": "FINANCIAL",
        "lifecycle": "VERIFIED", "visibility": "WORKSPACE", "action": "VERIFY",
    }
    assert "reason" not in calls[0]["safe_context_json"]


@pytest.mark.parametrize("action, expected", [
    ("verify", "CLAIM_VERIFIED"), ("publish", "CLAIM_PUBLISHED"), ("lock", "CLAIM_LOCKED"),
])
def test_claim_lifecycle_actions_are_allowlisted(monkeypatch, action, expected):
    calls = capture(monkeypatch, claim_notifications)
    claim_notifications.publish_claim_lifecycle_notification(
        object(), workspace_id=1, claim_id=2, version_number=1,
        claim_type="PUBLIC", lifecycle="PUBLISHED", visibility="PUBLIC",
        action=action, audit_source_event_id="source-audit-id", actor_user_id=9,
    )
    assert calls[0]["source_event_type"] == expected


def test_claim_lifecycle_rejects_unregistered_action(monkeypatch):
    capture(monkeypatch, claim_notifications)
    with pytest.raises(ValueError, match="LIFECYCLE_ACTION_UNSUPPORTED"):
        claim_notifications.publish_claim_lifecycle_notification(
            object(), workspace_id=1, claim_id=2, version_number=1,
            claim_type="PUBLIC", lifecycle="DRAFT", visibility="WORKSPACE",
            action="delete", audit_source_event_id="evt", actor_user_id=9,
        )


def governance_record(**overrides):
    data = {
        "id": 91, "workspace_id": 11, "claim_id": 42, "version_number": 3,
        "record_type": "REVIEW", "status": "NEGATIVE", "actor_id": "7",
        "record_hash": "a" * 64,
        "title": "Private reviewer title", "summary": "Private review summary",
        "reason": "Confidential reason", "payload": {"secret": "do-not-render"},
    }
    data.update(overrides)
    return data


def test_governance_record_uses_canonical_hash_and_redacts_free_text(monkeypatch):
    calls = capture(monkeypatch, claim_notifications)
    result = claim_notifications.publish_claim_governance_record_notification(
        object(), workspace_id=11, record=governance_record(), actor_user_id=7,
    )
    assert result.event_type == "CLAIM_REVIEW_RECORDED"
    call = calls[0]
    assert call["source_event_id"] == f"claim-governance:91:{'a' * 32}"
    assert call["severity"] == "HIGH"
    assert call["safe_context_json"]["record_type"] == "REVIEW"
    assert "summary" not in call["safe_context_json"]
    assert "reason" not in call["safe_context_json"]
    assert "Private" not in call["summary_text"]
    assert "Confidential" not in call["summary_text"]


@pytest.mark.parametrize("record_type,status,severity", [
    ("REVIEW", "POSITIVE", "INFO"), ("REVIEW", "NEGATIVE", "HIGH"),
    ("DISPUTE", "OPEN", "HIGH"), ("CHALLENGE", "UNDER_REVIEW", "HIGH"),
    ("APPROVAL", "PENDING", "MEDIUM"), ("APPROVAL", "APPROVED", "INFO"),
    ("APPROVAL", "REJECTED", "HIGH"),
])
def test_governance_severity_is_controlled(monkeypatch, record_type, status, severity):
    calls = capture(monkeypatch, claim_notifications)
    claim_notifications.publish_claim_governance_record_notification(
        object(), workspace_id=11, record=governance_record(record_type=record_type, status=status), actor_user_id=7,
    )
    assert calls[0]["severity"] == severity


def test_governance_record_fails_closed_on_actor_and_workspace_mismatch(monkeypatch):
    capture(monkeypatch, claim_notifications)
    with pytest.raises(ValueError, match="ACTOR_MISMATCH"):
        claim_notifications.publish_claim_governance_record_notification(
            object(), workspace_id=11, record=governance_record(actor_id="8"), actor_user_id=7,
        )
    with pytest.raises(ValueError, match="WORKSPACE_MISMATCH"):
        claim_notifications.publish_claim_governance_record_notification(
            object(), workspace_id=12, record=governance_record(), actor_user_id=7,
        )


def test_governance_status_change_uses_canonical_audit_row_id(monkeypatch):
    calls = capture(monkeypatch, claim_notifications)
    result = claim_notifications.publish_claim_governance_status_notification(
        object(), workspace_id=11, record=governance_record(status="APPROVED"),
        old_status="PENDING", audit_source_event_id="governance_audit:991", actor_user_id=7,
    )
    assert result.event_type == "CLAIM_GOVERNANCE_STATUS_CHANGED"
    assert calls[0]["source_event_id"] == "governance_audit:991"
    assert calls[0]["safe_context_json"]["previous_status"] == "PENDING"
    assert calls[0]["safe_context_json"]["status"] == "APPROVED"


def test_governance_status_update_can_be_performed_by_different_authorized_actor(monkeypatch):
    calls = capture(monkeypatch, claim_notifications)
    record = governance_record(status="APPROVED", actor_id="5")
    result = claim_notifications.publish_claim_governance_status_notification(
        object(), workspace_id=11, record=record,
        old_status="PENDING", audit_source_event_id="governance_audit:992", actor_user_id=7,
    )
    assert result.event_type == "CLAIM_GOVERNANCE_STATUS_CHANGED"
    assert calls[0]["actor_user_id"] == 7


def test_governance_status_noop_does_not_publish(monkeypatch):
    calls = capture(monkeypatch, claim_notifications)
    result = claim_notifications.publish_claim_governance_status_notification(
        object(), workspace_id=11, record=governance_record(status="PENDING"),
        old_status="PENDING", audit_source_event_id="governance_audit:991", actor_user_id=7,
    )
    assert result is None
    assert calls == []


def temporal_result(*, materiality="MATERIAL", source_type="BROKER_SOURCE", event_type="PROVIDER_SOURCE_CHANGED", requests=None):
    return SimpleNamespace(
        event=SimpleNamespace(
            event_id="tevt:0123456789abcdef", workspace_id=11,
            event_type=event_type, source_type=source_type, materiality=materiality,
        ),
        materiality_requires_revalidation=materiality in {"MATERIAL", "UNKNOWN"},
        affected_claims=tuple(requests or ()),
    )


def request(claim_id=42, version_number=3, workspace_id=11):
    return SimpleNamespace(claim_id=claim_id, version_number=version_number, workspace_id=workspace_id)


def test_temporal_material_change_publishes_aggregate_notification(monkeypatch):
    calls = capture(monkeypatch, temporal_notifications)
    result = temporal_notifications.publish_temporal_revalidation_notification(
        object(), workspace_id=11, actor_user_id=7,
        result=temporal_result(requests=[request(42, 3), request(42, 3), request(43, 1)]),
    )
    assert result.affected_claim_version_count == 2
    assert result.revalidation_request_count == 3
    call = calls[0]
    assert call["source_event_type"] == "TEMPORAL_REVALIDATION_REQUIRED"
    assert call["severity"] == "HIGH"
    assert call["safe_context_json"]["affected_claim_version_count"] == 2
    assert "before_state" not in call["safe_context_json"]
    assert "after_state" not in call["safe_context_json"]


def test_temporal_unknown_materiality_uses_medium_severity(monkeypatch):
    calls = capture(monkeypatch, temporal_notifications)
    temporal_notifications.publish_temporal_revalidation_notification(
        object(), workspace_id=11, actor_user_id=7,
        result=temporal_result(materiality="UNKNOWN", requests=[request()]),
    )
    assert calls[0]["severity"] == "MEDIUM"


@pytest.mark.parametrize("result", [
    temporal_result(materiality="NON_MATERIAL", requests=[request()]),
    temporal_result(materiality="MATERIAL", requests=[]),
    temporal_result(materiality="MATERIAL", source_type="TRUST_INTELLIGENCE", requests=[request()]),
    temporal_result(materiality="MATERIAL", event_type="TI_PILLAR_SNAPSHOT_UPDATED", requests=[request()]),
    temporal_result(materiality="MATERIAL", source_type="IEC_EVENT", requests=[request()]),
    temporal_result(materiality="MATERIAL", source_type="IIS_CASE_EVENT", requests=[request()]),
])
def test_temporal_suppresses_nonmaterial_empty_ti_and_deferred_source_events(monkeypatch, result):
    calls = capture(monkeypatch, temporal_notifications)
    assert temporal_notifications.publish_temporal_revalidation_notification(
        object(), workspace_id=11, actor_user_id=7, result=result,
    ) is None
    assert calls == []


def test_temporal_cross_workspace_request_fails_closed(monkeypatch):
    capture(monkeypatch, temporal_notifications)
    with pytest.raises(ValueError, match="REQUEST_WORKSPACE_MISMATCH"):
        temporal_notifications.publish_temporal_revalidation_notification(
            object(), workspace_id=11, actor_user_id=7,
            result=temporal_result(requests=[request(workspace_id=12)]),
        )


def test_route_publication_occurs_after_canonical_source_success_and_not_in_shared_temporal_service():
    root = Path(__file__).resolve().parents[1]
    claim_route = (root / "app/api/routes/claim_operations_v2.py").read_text(encoding="utf-8")
    temporal_route = (root / "app/api/routes/temporal_trust_v2.py").read_text(encoding="utf-8")
    temporal_service = (root / "app/services/temporal_trust_v2/service.py").read_text(encoding="utf-8")
    governance_service = (root / "app/services/claim_operations_v2/claim_governance.py").read_text(encoding="utf-8")

    lifecycle_start = claim_route.index("def _apply_ucs_lifecycle_transition(")
    lifecycle_end = claim_route.index('@router.post(\n    "/workspaces/{workspace_id}/claims/{claim_id}/ucs/verify"', lifecycle_start)
    lifecycle = claim_route[lifecycle_start:lifecycle_end]
    assert lifecycle.index("ucs.persist_claim(") < lifecycle.index("materializer.materialize(")
    assert lifecycle.index("materializer.materialize(") < lifecycle.index("publish_claim_lifecycle_notification")

    governance_start = claim_route.index("def _create_governance_record(")
    governance_end = claim_route.index('@router.get("/workspaces/{workspace_id}/claims/{claim_id}/ucs/governance/history"', governance_start)
    governance = claim_route[governance_start:governance_end]
    assert governance.index("db.commit()") < governance.index("publish_claim_governance_record_notification")

    status_start = claim_route.index("def update_ucs_claim_governance_record(")
    status = claim_route[status_start:]
    assert status.index("result.pop(") < status.index("db.commit()")
    assert status.index("db.commit()") < status.index("publish_claim_governance_status_notification")

    temporal_start = temporal_route.index("def record_temporal_change_event(")
    temporal_end = temporal_route.index("@router.get(", temporal_start)
    temporal = temporal_route[temporal_start:temporal_end]
    assert temporal.index("service.record_event(") < temporal.index("_publish_temporal_notification_best_effort")
    assert "publish_temporal_revalidation_notification" not in temporal_service
    assert "_notification_audit_source_event_id" in governance_service
    completion_start = temporal_route.index("def complete_claim_revalidation(")
    assert "publish_temporal_revalidation_notification" not in temporal_route[completion_start:]
