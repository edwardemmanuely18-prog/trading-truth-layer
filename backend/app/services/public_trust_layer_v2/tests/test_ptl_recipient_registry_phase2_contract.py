from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4
from types import SimpleNamespace

BACKEND_ROOT = Path(__file__).resolve().parents[4]
REPO_ROOT = BACKEND_ROOT.parent


def test_recipient_registry_service_is_exported_and_uses_canonical_evidence():
    source = (
        BACKEND_ROOT
        / "app/services/public_trust_layer_v2/services/recipient_registry_service.py"
    ).read_text(encoding="utf-8")

    for name in (
        "list_recipient_registrations",
        "create_recipient_registration",
        "verify_recipient_registration",
        "suspend_recipient_registration",
        "revoke_recipient_registration",
    ):
        assert f'"{name}"' in source

    assert "public.v2_evidence_registry" in source
    assert "upper(e.evidence_type) = 'INSTITUTIONAL_SOURCE_RECORD'" in source
    assert "evidence_version" in source
    assert "evidence_hash" in source
    assert "workspace_id = :workspace_id" in source
    assert "registration creator cannot independently verify" in source
    assert "exact opaque-reference lookup" in source
    assert "not a directory API" in source


def test_recipient_registry_routes_are_policy_bound_and_workspace_scoped():
    inventory = json.loads(
        (
            BACKEND_ROOT
            / "app/services/authorization_v2/route_policy_inventory.json"
        ).read_text(encoding="utf-8")
    )
    expected = {
        ("GET", "get_ptl_recipient_registrations", "ptl.recipient_registry.registrations.list"),
        ("POST", "post_ptl_recipient_registration", "ptl.recipient_registry.registrations.create"),
        ("POST", "post_ptl_recipient_registration_verify", "ptl.recipient_registry.registrations.verify"),
        ("POST", "post_ptl_recipient_registration_suspend", "ptl.recipient_registry.registrations.suspend"),
        ("POST", "post_ptl_recipient_registration_revoke", "ptl.recipient_registry.registrations.revoke"),
    }
    rows = {
        (row["method"], row["endpoint"], row["policy_id"])
        for row in inventory["routes"]
        if row.get("module") == "app.api.routes.ptl_governance_v2"
        and str(row.get("endpoint", "")).startswith(("get_ptl_recipient_registrations", "post_ptl_recipient_registration"))
    }
    assert rows == expected
    assert all(
        row["scope_kind"] == "workspace"
        and row["required_domain"] == "public_trust_layer"
        and row["coverage_status"] == "v2_route_policy_registry"
        for row in inventory["routes"]
        if str(row.get("policy_id") or "").startswith("ptl.recipient_registry.registrations.")
    )


def test_grants_and_successful_access_events_have_nullable_registration_link_without_plaintext():
    from app.models.public_trust_layer_v2 import PTLRecipientGrantV2, PTLRecipientAccessEventV2

    grant_columns = set(PTLRecipientGrantV2.__table__.columns.keys())
    access_columns = set(PTLRecipientAccessEventV2.__table__.columns.keys())

    assert "recipient_registration_id" in grant_columns
    assert "recipient_registration_id" in access_columns
    assert PTLRecipientGrantV2.__table__.c.recipient_registration_id.nullable is True
    assert PTLRecipientAccessEventV2.__table__.c.recipient_registration_id.nullable is True
    assert not {"recipient_token", "recipient_reference", "client_ip", "user_agent"} & access_columns


def test_recipient_lifecycle_event_orm_keeps_exact_evidence_version_and_hash_chain():
    from app.models.ptl_recipient_registry_v2 import (
        PTLWorkspaceRecipientEventV2,
        PTLWorkspaceRecipientRegistrationV2,
    )

    registration_columns = set(PTLWorkspaceRecipientRegistrationV2.__table__.columns.keys())
    event_columns = set(PTLWorkspaceRecipientEventV2.__table__.columns.keys())
    assert {"evidence_reference", "evidence_version", "evidence_sha256"} <= registration_columns
    assert {
        "event_sequence", "evidence_reference", "evidence_version",
        "evidence_sha256", "previous_event_sha256", "event_sha256",
    } <= event_columns


def test_registration_event_hash_chain_detects_tampering():
    from app.services.public_trust_layer_v2.services.recipient_registry_service import (
        _canonical,
        _verify_registration_event_chain,
    )
    import hashlib
    from datetime import datetime, timezone

    event = SimpleNamespace(
        event_id=uuid4(),
        workspace_id=44,
        registration_id=uuid4(),
        event_sequence=1,
        event_type="REGISTERED",
        previous_state=None,
        new_state="PENDING_VERIFICATION",
        actor_user_id=9001,
        reason="Initial workspace registration",
        evidence_source_type=None,
        evidence_reference=None,
        evidence_version=None,
        evidence_sha256=None,
        previous_event_sha256=None,
        created_at=datetime.now(timezone.utc),
    )
    document = {
        "event_id": event.event_id,
        "workspace_id": event.workspace_id,
        "registration_id": event.registration_id,
        "event_sequence": event.event_sequence,
        "event_type": event.event_type,
        "previous_state": event.previous_state,
        "new_state": event.new_state,
        "actor_user_id": event.actor_user_id,
        "reason": event.reason,
        "evidence_source_type": event.evidence_source_type,
        "evidence_reference": event.evidence_reference,
        "evidence_version": event.evidence_version,
        "evidence_sha256": event.evidence_sha256,
        "previous_event_sha256": event.previous_event_sha256,
        "created_at": event.created_at,
    }
    event.event_sha256 = hashlib.sha256(_canonical(document).encode("utf-8")).hexdigest()
    assert _verify_registration_event_chain([event]) is True
    event.reason = "Tampered event reason"
    assert _verify_registration_event_chain([event]) is False


def test_recipient_verification_binds_evidence_to_identity_and_trusted_source_context():
    source = (
        BACKEND_ROOT
        / "app/services/public_trust_layer_v2/services/recipient_registry_service.py"
    ).read_text(encoding="utf-8")

    assert "institutional_source_fields" in source
    assert "source_context_environment" in source
    assert "source_context_state" in source
    assert 'environment not in {"PROD", "PRODUCTION", "LIVE"}' in source
    assert "INDEPENDENTLY_VERIFIED" in source
    assert "registry_reference" in source
    assert 'legacy_document.pop("evidence_version", None)' in source


def test_registration_event_hash_chain_accepts_legacy_null_evidence_version_hashes():
    from app.services.public_trust_layer_v2.services.recipient_registry_service import (
        _canonical,
        _verify_registration_event_chain,
    )
    import hashlib
    from datetime import datetime, timezone

    event = SimpleNamespace(
        event_id=uuid4(), workspace_id=44, registration_id=uuid4(),
        event_sequence=1, event_type="REGISTERED", previous_state=None,
        new_state="PENDING_VERIFICATION", actor_user_id=9001,
        reason="Legacy event without evidence version", evidence_source_type=None,
        evidence_reference=None, evidence_version=None, evidence_sha256=None,
        previous_event_sha256=None, created_at=datetime.now(timezone.utc),
    )
    document = {
        "event_id": event.event_id,
        "workspace_id": event.workspace_id,
        "registration_id": event.registration_id,
        "event_sequence": event.event_sequence,
        "event_type": event.event_type,
        "previous_state": event.previous_state,
        "new_state": event.new_state,
        "actor_user_id": event.actor_user_id,
        "reason": event.reason,
        "evidence_source_type": event.evidence_source_type,
        "evidence_reference": event.evidence_reference,
        "evidence_sha256": event.evidence_sha256,
        "previous_event_sha256": event.previous_event_sha256,
        "created_at": event.created_at,
    }
    event.event_sha256 = hashlib.sha256(_canonical(document).encode("utf-8")).hexdigest()
    assert _verify_registration_event_chain([event]) is True
    event.evidence_version = 1
    assert _verify_registration_event_chain([event]) is False
