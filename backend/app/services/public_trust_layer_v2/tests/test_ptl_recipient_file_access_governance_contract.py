from __future__ import annotations

import json
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[4]


def test_recipient_file_access_models_bind_exact_workspace_artifact_and_registration():
    from app.models.ptl_recipient_file_access_v2 import (
        PTLArtifactAccessEventV2,
        PTLArtifactAccessGrantV2,
        PTLArtifactAccessRequestV2,
    )

    request = PTLArtifactAccessRequestV2.__table__
    grant = PTLArtifactAccessGrantV2.__table__
    event = PTLArtifactAccessEventV2.__table__
    assert {"workspace_id", "artifact_id", "artifact_version", "recipient_registration_id"} <= set(request.columns.keys())
    assert request.c.request_status.server_default is not None
    assert "token_sha256" in grant.columns and "consumed_at" in grant.columns and "revoked_at" in grant.columns
    assert "event_sha256" in event.columns and "previous_event_sha256" in event.columns
    assert event.c.event_payload.type.__class__.__name__ == "JSONB"


def test_file_access_service_enforces_independent_approval_and_single_use_token_hash():
    source = (BACKEND_ROOT / "app/services/public_trust_layer_v2/services/recipient_file_access_service.py").read_text()
    assert "requester_user_id == approver_user_id" in source
    assert "lifecycle_state != \"VERIFIED\"" in source
    assert "identity_assurance_level not in {\"DOCUMENTED\", \"REGISTRY_CONFIRMED\"}" in source
    assert "secrets.token_urlsafe(48)" in source
    assert "hashlib.sha256(token.encode()).hexdigest()" in source
    assert "ttl_ptl_consume_recipient_file_grant_v2" in source
    assert "expires_at" in source and "revoked_at" in source and "consumed_at" in source


def test_recipient_file_download_reuses_private_storage_integrity_path_without_member_entitlement():
    source = (BACKEND_ROOT / "app/services/public_trust_layer_v2/services/artifact_service.py").read_text()
    start = source.index("def load_recipient_artifact_bytes(")
    end = source.index("\ndef _build_claim_report(", start)
    loader = source[start:end]
    assert "_revalidate_restricted_sources" in loader
    assert "read_ptl_artifact_bytes" in loader
    assert "_sha256(content)" in loader
    assert "row.byte_length" in loader
    assert "storage_key" not in loader[loader.index("return _serialize(row), content"):]
    assert "@ptl_features_required" not in loader


def test_private_file_routes_are_policy_bound_and_public_bearer_is_separate():
    inventory = json.loads((BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text())
    rows = [r for r in inventory["routes"] if "/recipient-file-access/" in r.get("path", "")]
    assert len(rows) == 3
    assert all(r["scope_kind"] == "workspace" for r in rows)
    assert all(r["required_domain"] == "public_trust_layer" for r in rows)
    assert all(r["elevated_action"] == "administer" for r in rows)

    public_route = [r for r in inventory["routes"] if r.get("endpoint") == "get_ptl_recipient_file"]
    assert public_route == []  # public bearer routes remain outside workspace policy inventory
    route_source = (BACKEND_ROOT / "app/api/routes/ptl_recipient_access_v2.py").read_text()
    assert 'alias="X-PTL-Recipient-File-Token"' in route_source
    assert "consume_file_access_token" in route_source
    assert "load_recipient_artifact_bytes" in route_source


def test_file_access_migration_is_additive_rls_guarded_and_has_read_only_postcheck():
    sql_dir = BACKEND_ROOT / "app/services/public_trust_layer_v2/sql"
    apply = (sql_dir / "026_ptl_recipient_file_access_governance_apply.sql").read_text()
    postcheck = (sql_dir / "027_ptl_recipient_file_access_governance_postcheck_read_only.sql").read_text()
    for table in (
        "ttl_ptl_artifact_access_requests_v2",
        "ttl_ptl_artifact_access_grants_v2",
        "ttl_ptl_artifact_access_events_v2",
    ):
        assert f"CREATE TABLE public.{table}" in apply
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY" in apply
        assert f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY" in apply
        assert table in postcheck
    assert "ttl_ptl_consume_recipient_file_grant_v2" in apply
    assert "CREATE TRIGGER trg_ptl_file_access_event_immutable_v2" in apply
    assert "CREATE TRIGGER trg_ptl_file_access_request_guard_v2" in apply
    assert "CREATE TRIGGER trg_ptl_file_access_grant_guard_v2" in apply
    assert "UPDATE public.ttl_ptl_artifacts_v2" not in apply
    assert "DELETE FROM public.ttl_ptl_artifacts_v2" not in apply
    assert "DO $postcheck$" in postcheck
