from __future__ import annotations

import json
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[4]


def test_recipient_distribution_models_bind_review_artifact_and_verified_recipient():
    from app.models.ptl_recipient_file_access_v2 import (
        PTLArtifactAccessEventV2,
        PTLArtifactAccessGrantV2,
        PTLArtifactAccessRequestV2,
    )

    request = PTLArtifactAccessRequestV2.__table__
    grant = PTLArtifactAccessGrantV2.__table__
    event = PTLArtifactAccessEventV2.__table__
    assert {
        "workspace_id", "artifact_id", "artifact_version",
        "recipient_registration_id", "publication_review_id",
    } <= set(request.columns.keys())
    assert request.c.request_status.server_default is not None
    assert "DIRECT_AUTHORIZED" in str(next(
        item.sqltext for item in request.constraints if getattr(item, "name", None) == "ck_ptl_file_request_status_v2"
    ))
    assert "DIRECT_AUTHORIZED" in str(next(
        item.sqltext for item in request.constraints if getattr(item, "name", None) == "ck_ptl_file_request_direct_publication_binding_v2"
    ))
    assert {"token_sha256", "consumed_at", "revoked_at"} <= set(grant.columns.keys())
    assert "event_sha256" in event.columns and "previous_event_sha256" in event.columns
    assert event.c.event_payload.type.__class__.__name__ == "JSONB"
    assert "DISTRIBUTION_AUTHORIZED" in str(next(
        item.sqltext for item in event.constraints if getattr(item, "name", None) == "ck_ptl_file_event_type_v2"
    ))
    assert any("15 minutes" in str(item.sqltext) for item in grant.constraints if hasattr(item, "sqltext"))
    assert any("consumed_at IS NOT NULL AND revoked_at IS NOT NULL" in str(item.sqltext) for item in grant.constraints if hasattr(item, "sqltext"))


def test_private_report_distribution_reuses_publication_authority_without_file_approval_queue():
    service = (BACKEND_ROOT / "app/services/public_trust_layer_v2/services/recipient_file_access_service.py").read_text()
    routes = (BACKEND_ROOT / "app/api/routes/ptl_governance_v2.py").read_text()
    assert "def issue_published_report_file_grant(" in service
    assert "get_published_report_distribution_binding_v2(" in service
    assert "_validate_workspace_actor(db" in service
    assert "assessment: Any" in service
    assert "aiv2_verification_status" in service
    assert "advisory_xact_lock" in service
    assert "DISTRIBUTION_AUTHORIZED" in service
    assert "secrets.token_urlsafe(48)" in service
    assert "hashlib.sha256(token.encode()).hexdigest()" in service
    assert "ttl_ptl_consume_recipient_file_grant_v2" in service
    assert "def create_file_access_request(" not in service
    assert "def decide_file_access_request(" not in service
    assert "/recipient-file-access/requests" not in routes
    assert "/recipient-file-access/requests/{request_id}/decision" not in routes
    assert "/recipient-file-distribution/eligible-reports" in routes
    assert "/recipient-file-distribution/grants" in routes
    assert "/recipient-file-distribution/reports/{review_id}/grants" in routes
    assert "require_route_policy(\"ptl.governance.publications.publish\")" in routes
    assert "_require_workspace_owner_assignment(" in routes
    assert "_require_independent_workspace_owner_publisher(" in routes
    assert "PTL_REPORTS_PUBLISH_KEY" in routes
    assert "publication_review_id" in service
    assert 'request_status="DIRECT_AUTHORIZED"' not in routes
    assert "Retired private-file approval record" in (BACKEND_ROOT.parent / "frontend/src/components/public-trust-layer/PTLRecipientFileAccessWorkspace.tsx").read_text()



def test_distribution_register_lists_only_three_gate_published_aiv2_report_sources():
    routes = (BACKEND_ROOT / "app/api/routes/ptl_governance_v2.py").read_text()
    helper = (BACKEND_ROOT / "app/services/public_report_verification_v2/report_publication_approval.py").read_text()
    assert 'review.get("review_status") != "APPROVED_FOR_PUBLICATION"' in routes
    assert 'review.get("publication_status") != "PUBLISHED"' in routes
    assert 'review.get("publication_authorized") is not True' in routes
    assert 'review.get("source_type") != "ALLOCATOR_DUE_DILIGENCE_REPORT"' in routes
    assert 'assessment.aiv2_verification_status != "VERIFIED"' in routes
    assert "get_published_report_distribution_binding_v2" in helper
    assert "_load_review(session" in helper
    assert "_verify_event_chain" in helper
    assert 'state.get("published") is not True' in helper
    assert 'state.get("revoked") is True' in helper


def test_recipient_file_download_revalidates_exact_aiv2_and_private_bytes():
    source = (BACKEND_ROOT / "app/services/public_trust_layer_v2/services/artifact_service.py").read_text()
    start = source.index("def load_recipient_artifact_bytes(")
    end = source.index("\ndef _build_claim_report(", start)
    loader = source[start:end]
    assert "verify_registered_artifact(" in loader
    assert "signature_valid" in loader
    assert "signing_key_trusted_at_issuance" in loader
    assert "_revalidate_restricted_sources" in loader
    assert "ContentAddressedArtifactStorage" in loader
    assert "_storage().get(" in loader
    assert "_sha256(content)" in loader
    assert "row.byte_length" in loader
    assert "recipient_access_ready" in loader
    assert "@ptl_features_required" not in loader


def test_distribution_migration_is_additive_and_fail_closed():
    sql_dir = BACKEND_ROOT / "app/services/public_trust_layer_v2/sql"
    apply = (sql_dir / "028_ptl_published_report_distribution_apply.sql").read_text()
    postcheck = (sql_dir / "029_ptl_published_report_distribution_postcheck_read_only.sql").read_text()
    assert "ADD COLUMN publication_review_id uuid" in apply
    assert "fk_ptl_file_request_publication_review_v2" in apply
    assert "'DIRECT_AUTHORIZED'" in apply
    assert "'DISTRIBUTION_AUTHORIZED'" in apply
    assert "PTL_LEGACY_FILE_ACCESS_REQUEST_CREATION_RETIRED" in apply
    consumer = apply[apply.index("CREATE OR REPLACE FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2"):]
    assert "request_status='DIRECT_AUTHORIZED'" in consumer
    assert "request_status IN ('APPROVED','DIRECT_AUTHORIZED')" not in consumer

    assert "PTL_FILE_ACCESS_REQUEST_RECORD_IMMUTABLE" in apply    assert "NEW.requester_user_id<>e3.actor_user_id" in apply
    assert "e2.approval_stage='DISCLOSURE_REVIEW'" in apply
    assert "e3.approval_stage='PUBLICATION_AUTHORIZATION'" in apply
    assert "e2.decision='APPROVED'" in apply
    assert "e3.decision='APPROVED'" in apply
    assert "event_type='PUBLISHED'" in apply
    assert "event_type='REVOKED'" in apply
    assert "NEW.requester_user_id<>e3.actor_user_id" in apply
    assert "publication_review_id" in postcheck
    assert "PTL_PUBLISHED_REPORT_DISTRIBUTION_POSTCHECK_PASS" in postcheck
    assert "UPDATE public.ttl_ptl_artifacts_v2" not in apply
    assert "DELETE FROM public.ttl_ptl_artifacts_v2" not in apply


def test_distribution_routes_are_policy_bound_and_public_bearer_is_separate():
    inventory = json.loads((BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text())
    rows = [r for r in inventory["routes"] if "/recipient-file-distribution/" in r.get("path", "")]
    assert len(rows) == 4
    by_endpoint = {r["endpoint"]: r for r in rows}
    assert by_endpoint["get_ptl_private_distribution_eligible_reports"]["policy_id"] == "ptl.governance.publications.list"
    assert by_endpoint["get_ptl_private_report_distribution_grants"]["policy_id"] == "ptl.governance.publications.list"
    assert by_endpoint["post_ptl_private_report_distribution_grant"]["policy_id"] == "ptl.governance.publications.publish"
    assert by_endpoint["post_ptl_private_report_distribution_grant"]["elevated_action"] == "publish"
    assert by_endpoint["post_ptl_private_report_distribution_grant"]["additional_commercial_entitlement_key"] == "feature.public_trust.institutional_reports.publish"
    assert by_endpoint["post_ptl_private_report_distribution_grant_revoke"]["policy_id"] == "ptl.governance.recipient_grants.revoke"
    assert all(r["scope_kind"] == "workspace" for r in rows)
    assert all(r["required_domain"] == "public_trust_layer" for r in rows)

    retired = [r for r in inventory["retired_routes"] if "/recipient-file-access/" in r.get("path", "")]
    assert len(retired) == 4
    assert all(r["retirement_status"] == "replaced_by_published_report_direct_distribution" for r in retired)

    public_route = [r for r in inventory["routes"] if r.get("endpoint") == "get_ptl_recipient_file"]
    assert len(public_route) == 1
    assert public_route[0]["security_class"] == "public_token_bearer"
    route_source = (BACKEND_ROOT / "app/api/routes/ptl_recipient_access_v2.py").read_text()
    assert 'alias="X-PTL-Recipient-File-Token"' in route_source
    assert 'alias="X-PTL-Recipient-Reference"' in route_source
    assert "get_published_report_distribution_binding_v2" in route_source
    assert "consume_file_access_token" in route_source
    assert "load_recipient_artifact_bytes" in route_source
    assert "get_artifact_integrity_session" in route_source
    assert "close_artifact_integrity_session" in route_source
