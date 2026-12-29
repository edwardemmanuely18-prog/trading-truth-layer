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
    assert {"token_sha256", "consumed_at", "revoked_at"} <= set(grant.columns.keys())
    assert "event_sha256" in event.columns and "previous_event_sha256" in event.columns
    assert event.c.event_payload.type.__class__.__name__ == "JSONB"
    assert any("60 minutes" in str(item.sqltext) for item in grant.constraints if hasattr(item, "sqltext"))
    assert any("consumed_at IS NOT NULL AND revoked_at IS NOT NULL" in str(item.sqltext) for item in grant.constraints if hasattr(item, "sqltext"))


def test_file_access_service_requires_independent_approval_and_verified_allocator_recipient():
    source = (BACKEND_ROOT / "app/services/public_trust_layer_v2/services/recipient_file_access_service.py").read_text()
    assert "requester_user_id == approver_user_id" in source
    assert 'registration.lifecycle_state != "VERIFIED"' in source
    assert 'registration.audience_class != "ALLOCATOR"' in source
    assert '"DOCUMENTED", "REGISTRY_CONFIRMED"' in source
    assert '"APPROVER_ATTESTED"' in source
    assert '"APPROVER_ATTESTATION"' in source
    assert 'event.event_type == "GRANT_ATTESTED"' in source
    assert "_verify_registration_event_chain(events)" in source
    assert "registration.evidence_version != registration.version_number" in source
    assert "verified_by_user_id == registration.created_by_user_id" in source
    assert "validity_minutes) <= 60" in source
    assert "secrets.token_urlsafe(48)" in source
    assert "hashlib.sha256(token.encode()).hexdigest()" in source
    assert "ttl_ptl_consume_recipient_file_grant_v2" in source
    # Raw bearer is passed only to the narrow DB SECURITY DEFINER resolver;
    # persisted token hashes are never returned by list or decision projections.
    assert '"recipient_file_token": raw' in source
    assert '"token_sha256"' not in source[source.index("def list_file_access_requests"):source.index("def decide_file_access_request")]
    assert "token_sha256" not in source[source.index("def list_file_access_requests"):source.index("def decide_file_access_request")]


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


def test_recipient_ready_bundle_is_explicit_opt_in_and_sanitizes_manifest():
    schema = (BACKEND_ROOT / "app/schemas/ptl_artifacts_v2.py").read_text()
    service = (BACKEND_ROOT / "app/services/public_trust_layer_v2/services/artifact_service.py").read_text()
    assert "recipient_access_ready: bool = False" in schema
    assert "recipient_access_ready=payload.recipient_access_ready" in service
    assert "AIV2-linked allocator due-diligence PDF artifacts" in service
    assert 'if recipient_access_ready:' in service
    assert '"source_lineage": _json_safe(row.source_lineage_json)' in service  # internal bundles only
    assert 'metadata.get("recipient_access_ready") is not True' in service


def test_private_report_distribution_routes_replace_request_queue_and_preserve_bearer_boundary():
    inventory = json.loads((BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text())
    rows = [r for r in inventory["routes"] if "/recipient-file-distribution/" in r.get("path", "")]
    assert len(rows) == 4
    by_endpoint = {r["endpoint"]: r for r in rows}
    assert by_endpoint["get_ptl_private_distribution_eligible_reports"]["policy_id"] == "ptl.governance.publications.list"
    assert by_endpoint["get_ptl_private_report_distribution_grants"]["policy_id"] == "ptl.governance.publications.list"
    assert by_endpoint["post_ptl_private_report_distribution_grant"]["policy_id"] == "ptl.governance.publications.publish"
    assert by_endpoint["post_ptl_private_report_distribution_grant_revoke"]["policy_id"] == "ptl.governance.recipient_grants.revoke"
    assert all(r["scope_kind"] == "workspace" for r in rows)
    assert all(r["required_domain"] == "public_trust_layer" for r in rows)
    assert by_endpoint["post_ptl_private_report_distribution_grant"]["elevated_action"] == "publish"
    assert by_endpoint["post_ptl_private_report_distribution_grant"]["service_gate_constant"] == "PTL_REPORTS_PUBLISH_KEY"
    assert by_endpoint["post_ptl_private_report_distribution_grant_revoke"]["elevated_action"] == "administer"

    assert not [r for r in inventory["routes"] if "/recipient-file-access/" in r.get("path", "")]
    retired = [r for r in inventory["retired_routes"] if "/recipient-file-access/" in r.get("path", "")]
    assert len(retired) == 4
    assert {r["endpoint"] for r in retired} == {
        "get_ptl_recipient_file_access_requests",
        "post_ptl_recipient_file_access_request",
        "post_ptl_recipient_file_access_decision",
        "post_ptl_recipient_file_access_grant_revoke",
    }

    public_route = [r for r in inventory["routes"] if r.get("endpoint") == "get_ptl_recipient_file"]
    assert len(public_route) == 1
    assert public_route[0]["security_class"] == "public_token_bearer"
    assert public_route[0]["required_headers"] == ["X-PTL-Recipient-File-Token", "X-PTL-Recipient-Reference"]
    route_source = (BACKEND_ROOT / "app/api/routes/ptl_recipient_access_v2.py").read_text()
    assert 'alias="X-PTL-Recipient-File-Token"' in route_source
    assert 'alias="X-PTL-Recipient-Reference"' in route_source
    assert "consume_file_access_token" in route_source
    assert "_load_review(" in route_source
    assert "_status_from_events(review_events)" in route_source
    assert "ttl_public_report_registry_events_v2" in route_source
    assert "integrity_manifest_sha256" in route_source
    assert "load_recipient_artifact_bytes" in route_source
    assert "get_artifact_integrity_session" in route_source
    assert "close_artifact_integrity_session" in route_source


def test_published_report_distribution_migration_is_additive_and_rechecks_publication_and_aiv2():
    sql_dir = BACKEND_ROOT / "app/services/public_trust_layer_v2/sql"
    apply = (sql_dir / "028_ptl_published_report_distribution_apply.sql").read_text()
    postcheck = (sql_dir / "029_ptl_published_report_distribution_postcheck_read_only.sql").read_text()

    assert "ADD COLUMN publication_review_id uuid" in apply
    assert "fk_ptl_file_request_publication_review_v2" in apply
    assert "'DIRECT_AUTHORIZED'" in apply
    assert "'DISTRIBUTION_AUTHORIZED'" in apply
    assert "PTL_LEGACY_FILE_ACCESS_REQUEST_CREATION_RETIRED" in apply
    assert "PTL_DISTRIBUTION_REQUIRES_EXACT_ACTIVE_PUBLISHED_REPORT" in apply
    assert "e2.approval_stage='DISCLOSURE_REVIEW'" in apply
    assert "e3.approval_stage='PUBLICATION_AUTHORIZATION'" in apply
    assert "p.event_type='PUBLISHED'" in apply
    assert "p.event_type='REVOKED'" in apply
    assert "ttl_ptl_consume_recipient_file_grant_v2" in apply
    assert "request_status='DIRECT_AUTHORIZED'" in apply
    assert "rr.lifecycle_state='VERIFIED'" in apply
    assert "consumed_at=statement_timestamp()" in apply
    assert "PTL_PUBLISHED_REPORT_DISTRIBUTION_POSTCHECK_PASS" in postcheck
    assert "DO $postcheck$" in postcheck
    assert "UPDATE public.ttl_ptl_artifacts_v2" not in apply
    assert "DELETE FROM public.ttl_ptl_artifacts_v2" not in apply


def test_distribution_service_uses_canonical_review_chain_and_trusted_aiv2_proof():
    source = (BACKEND_ROOT / "app/services/public_trust_layer_v2/services/recipient_file_access_service.py").read_text()
    assert "list_private_report_distribution_eligible_reports" in source
    assert "issue_private_report_distribution_grant" in source
    assert "_load_review(" in source
    assert "_status_from_events(review_events)" in source
    assert "verify_registered_artifact(" in source
    assert 'proof.get("signature_valid") is not True' in source
    assert 'proof.get("signing_key_trusted_at_issuance") is not True' in source
    assert 'str(row["integrity_manifest_sha256"])' in source
    assert 'registration.lifecycle_state != "VERIFIED"' in source
    assert 'registration.audience_class != "ALLOCATOR"' in source
    assert 'event_type="DISTRIBUTION_AUTHORIZED"' in source
    assert 'event_type="GRANT_ISSUED"' in source
    assert '"DIRECT_AUTHORIZED"' in source

def test_distribution_eligibility_sql_is_closed_and_has_only_workspace_bind():
    from app.services.public_trust_layer_v2.services.recipient_file_access_service import (
        _PRIVATE_REPORT_DISTRIBUTION_ELIGIBILITY_SQL,
    )

    sql = str(_PRIVATE_REPORT_DISTRIBUTION_ELIGIBILITY_SQL)
    assert set(_PRIVATE_REPORT_DISTRIBUTION_ELIGIBILITY_SQL._bindparams) == {"workspace_id"}
    assert "AND a.integrity_manifest_sha256 ~ '^[0-9a-f]{64}$'" in sql
    assert "ORDER BY a.title, r.ptl_artifact_version DESC" in sql
    assert "def revoke_file_access_grant" not in sql
    assert "def consume_file_access_token" not in sql
    assert "ttl_ptl_revoke_recipient_file_grant_v2" not in sql
    assert "grant_id" not in _PRIVATE_REPORT_DISTRIBUTION_ELIGIBILITY_SQL._bindparams


def test_distribution_service_definitions_are_unique_and_grant_register_binds_artifact():
    source = (BACKEND_ROOT / "app/services/public_trust_layer_v2/services/recipient_file_access_service.py").read_text()
    assert source.count("def consume_file_access_token(") == 1
    assert source.count("def revoke_file_access_grant(") == 1
    assert source.count("__all__ =") == 1
    assert "PTLArtifactV2.artifact_version == PTLArtifactAccessRequestV2.artifact_version" in source
    assert '"artifact_title": artifact.title' in source
    assert '"publication_review_id": str(req.publication_review_id)' in source


def test_raw_bearer_is_hashed_inside_security_definer_and_single_use_is_atomic():
    apply = (BACKEND_ROOT / "app/services/public_trust_layer_v2/sql/026_ptl_recipient_file_access_governance_apply.sql").read_text()
    consumer = apply[apply.index("CREATE OR REPLACE FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2"):]
    assert "p_recipient_file_token text" in consumer
    assert "p_recipient_reference text" in consumer
    assert "sha256(convert_to(p_recipient_file_token" in consumer
    assert "sha256(convert_to(upper(btrim(p_recipient_reference))" in consumer
    assert "consumed_at=statement_timestamp()" in consumer
    assert "expires_at>statement_timestamp()" in consumer
    assert "revoked_at IS NULL" in consumer
    assert "rr.lifecycle_state='VERIFIED'" in consumer
    assert "PERFORM set_config('ttl.user_id','',true)" in consumer
    assert "PERFORM set_config('ttl.workspace_id',v_workspace_id::text,true)" in consumer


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
    assert "ttl_ptl_consume_recipient_file_grant_v2(text,text)" in postcheck
    assert "ttl_ptl_revoke_recipient_file_grant_v2(integer,uuid,integer,text)" in postcheck
    for trigger in (
        "trg_ptl_file_access_event_immutable_v2",
        "trg_ptl_file_access_event_prepare_v2",
        "trg_ptl_file_access_request_insert_guard_v2",
        "trg_ptl_file_access_request_guard_v2",
        "trg_ptl_file_access_grant_insert_guard_v2",
        "trg_ptl_file_access_grant_guard_v2",
    ):
        assert trigger in apply
        assert trigger in postcheck
    assert "UPDATE public.ttl_ptl_artifacts_v2" not in apply
    assert "DELETE FROM public.ttl_ptl_artifacts_v2" not in apply
    assert "DO $postcheck$" in postcheck


def test_attested_recipient_private_distribution_projection_includes_verified_event_count():
    registry = (BACKEND_ROOT / "app/services/public_trust_layer_v2/services/recipient_registry_service.py").read_text()
    projection = registry[registry.index("def list_recipient_registrations("):registry.index("\ndef create_recipient_registration(")]
    assert '"event_chain_integrity": "VERIFIED"' in projection
    assert '"event_count": len(registration_events)' in projection
    assert '"events": [' in projection
    assert "event.event_type" in projection
    assert "event.event_sha256" in projection


def test_private_distribution_attestation_and_60_minute_migration_is_guarded():
    sql_dir = BACKEND_ROOT / "app/services/public_trust_layer_v2/sql"
    apply = (sql_dir / "038_ptl_private_distribution_attestation_60m_apply.sql").read_text()
    preflight = (sql_dir / "038_ptl_private_distribution_attestation_60m_preflight_read_only.sql").read_text()
    postcheck = (sql_dir / "039_ptl_private_distribution_attestation_60m_postcheck_read_only.sql").read_text()

    assert "current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'" in apply
    assert "current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462'" in apply
    assert "interval '60 minutes'" in apply
    assert "APPROVER_ATTESTED" in apply and "APPROVER_ATTESTATION" in apply
    assert "GRANT_ATTESTED" in apply and "attestation.actor_user_id=rr.verified_by_user_id" in apply
    assert "attestation.evidence_version=rr.version_number" in apply
    assert "CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_grant_insert_guard_v2()" in apply
    assert "CREATE OR REPLACE FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2" in apply
    assert "interval '60 minutes'" in apply
    consumer = apply[apply.index("CREATE OR REPLACE FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2"):]
    migration_setup = apply[:apply.index("CREATE OR REPLACE FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2")]
    assert "UPDATE public.ttl_ptl_workspace_recipient_registrations_v2" not in apply
    assert "DELETE FROM public.ttl_ptl_workspace_recipient_registrations_v2" not in apply
    assert "UPDATE public.ttl_ptl_artifact_access_requests_v2" not in apply
    assert "UPDATE public.ttl_ptl_artifact_access_grants_v2" in consumer
    assert "UPDATE public.ttl_ptl_artifact_access_grants_v2" not in migration_setup

    assert "SET TRANSACTION READ ONLY" in preflight
    assert "00:15:00" in preflight
    assert "SET TRANSACTION READ ONLY" in postcheck
    assert "01:00:00" in postcheck


def test_private_distribution_request_guard_supports_exact_approver_attestation_and_isolated_event_read():
    sql_dir = BACKEND_ROOT / "app/services/public_trust_layer_v2/sql"
    apply = (sql_dir / "040_ptl_private_request_attestation_guard_apply.sql").read_text()
    preflight = (sql_dir / "040_ptl_private_request_attestation_guard_preflight_read_only.sql").read_text()
    postcheck = (sql_dir / "041_ptl_private_request_attestation_guard_postcheck_read_only.sql").read_text()

    assert "ttl_ptl_file_access_request_insert_guard_v2()" in apply
    assert "SET LOCAL ROLE ttl_ptl_file_access_definer" in apply
    assert "GRANT SELECT ON TABLE public.ttl_ptl_workspace_recipient_events_v2" in apply
    assert "FOR SELECT TO ttl_ptl_file_access_definer" in apply
    assert "current_user='ttl_ptl_file_access_definer'" in apply
    assert "APPROVER_ATTESTED" in apply and "APPROVER_ATTESTATION" in apply
    assert "GRANT_ATTESTED" in apply
    assert "attestation.actor_user_id=rr.verified_by_user_id" in apply
    assert "attestation.actor_user_id<>rr.created_by_user_id" in apply
    assert "attestation.evidence_reference=rr.evidence_reference" in apply
    assert "attestation.evidence_version=rr.version_number" in apply
    assert "attestation.evidence_sha256=rr.evidence_sha256" in apply
    assert "PTL_LEGACY_FILE_ACCESS_REQUEST_CREATION_RETIRED" in apply
    assert "NEW.request_status='DIRECT_AUTHORIZED'" in apply
    assert "UPDATE public.ttl_ptl_artifact_access_requests_v2" not in apply
    assert "DELETE FROM public.ttl_ptl_artifact_access_requests_v2" not in apply
    assert "SET TRANSACTION READ ONLY" in preflight
    assert "SET TRANSACTION READ ONLY" in postcheck
    assert "ttl_ptl_file_consumer_event_read_v2" in postcheck
    assert "v_definer boolean" in apply
    assert "ttl_ptl_file_access_definer" in apply
    assert "ttl_app_runtime" not in apply[apply.index("GRANT SELECT ON TABLE public.ttl_ptl_workspace_recipient_events_v2"):apply.index("SET LOCAL ROLE ttl_ptl_file_access_definer")]
    request_function = apply[apply.index("CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_request_insert_guard_v2"):apply.index("COMMENT ON FUNCTION")]
    assert "APPROVER_ATTESTED" in request_function
    assert "attestation.evidence_version=rr.version_number" in request_function
    # Preserve both exact evidence digests and the complete SQL function block.
    assert "AND rr.evidence_sha256 ~ '^[0-9a-f]{64}$'" in request_function
    assert "AND rr.evidence_reference ~ '^[0-9a-f]{64}$'" in request_function
    assert request_function.count("RETURN NEW;") == 1
    assert request_function.count("$function$") == 2
    assert "SET LOCAL ROLE ttl_ptl_file_access_definer" in apply[:apply.index("CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_request_insert_guard_v2")]
    assert "ttl_app_runtime" not in postcheck[postcheck.index("DO $postcheck$"):postcheck.index("$postcheck$;")]


def test_private_distribution_request_trigger_database_conflicts_return_controlled_http_409():
    route = (BACKEND_ROOT / "app/api/routes/ptl_governance_v2.py").read_text()
    assert "from sqlalchemy.exc import DBAPIError" in route
    assert "def _is_private_distribution_database_conflict" in route
    assert "PTL_FILE_ACCESS_REQUEST_RECIPIENT_NOT_VERIFIED" in route
    assert "PTL_DISTRIBUTION_REQUIRES_EXACT_ACTIVE_PUBLISHED_REPORT" in route
    assert 'status_code=409' in route
    assert "Refresh the register and retry." in route


def test_approver_attested_private_distribution_gate_is_workspace_agnostic(monkeypatch):
    """The shared eligibility helper binds event lookup to each registration's workspace."""
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from uuid import uuid4

    from app.models.ptl_recipient_registry_v2 import PTLWorkspaceRecipientEventV2
    from app.services.public_trust_layer_v2.services import recipient_registry_service
    from app.services.public_trust_layer_v2.services.recipient_file_access_service import (
        _is_verified_active_allocator,
    )

    for workspace_id in (1, 7319):
        registration_id = uuid4()
        evidence = "a" * 64
        registration = SimpleNamespace(
            workspace_id=workspace_id, registration_id=registration_id,
            lifecycle_state="VERIFIED", suspended_at=None, revoked_at=None,
            audience_class="ALLOCATOR", verified_by_user_id=42, created_by_user_id=21,
            verified_at=datetime.now(timezone.utc), identity_assurance_level="APPROVER_ATTESTED",
            evidence_source_type="APPROVER_ATTESTATION", evidence_reference=evidence,
            evidence_sha256=evidence, evidence_version=3, version_number=3,
        )
        event = SimpleNamespace(
            workspace_id=workspace_id, registration_id=registration_id,
            event_type="GRANT_ATTESTED", new_state="VERIFIED", actor_user_id=42,
            evidence_source_type="APPROVER_ATTESTATION", evidence_reference=evidence,
            evidence_version=3, evidence_sha256=evidence,
        )

        class Query:
            def __init__(self, rows):
                self.rows = rows
                self.criteria = ()

            def filter(self, *criteria):
                self.criteria = criteria
                return self

            def order_by(self, *_args):
                return self

            def all(self):
                assert len(self.criteria) == 2
                scoped_values = tuple(item.right.value for item in self.criteria)
                assert scoped_values == (workspace_id, registration_id)
                return [
                    row for row in self.rows
                    if row.workspace_id == workspace_id and row.registration_id == registration_id
                ]

        class FakeDB:
            def __init__(self, rows):
                self.rows = rows

            def query(self, model):
                assert model is PTLWorkspaceRecipientEventV2
                return Query(self.rows)

        monkeypatch.setattr(
            recipient_registry_service,
            "_verify_registration_event_chain",
            lambda events: bool(events) and all(item.workspace_id == workspace_id for item in events),
        )
        assert _is_verified_active_allocator(FakeDB([event]), registration) is True

        foreign_event = SimpleNamespace(**{**event.__dict__, "workspace_id": workspace_id + 1})
        assert _is_verified_active_allocator(FakeDB([foreign_event]), registration) is False


def test_private_recipient_download_separates_credentials_from_integrity_and_publication_failures():
    route = (BACKEND_ROOT / "app/api/routes/ptl_recipient_access_v2.py").read_text()
    assert 'stage = "CREDENTIAL_REDEMPTION"' in route
    assert 'stage = "AIV2_VERIFICATION"' in route
    assert 'stage = "PRIVATE_OBJECT_READ"' in route
    assert 'status_code=409' in route
    assert 'status_code=503' in route
    assert "PTL recipient download failed: stage=%s error_type=%s" in route
    assert "ptl_recipient_file_credentials_unavailable" in route
    assert "ptl_recipient_file_integrity_unavailable" in route


def test_approver_attested_sql_guards_are_workspace_scoped_for_request_grant_and_redemption():
    sql_dir = BACKEND_ROOT / "app/services/public_trust_layer_v2/sql"
    request_apply = (sql_dir / "040_ptl_private_request_attestation_guard_apply.sql").read_text()
    distribution_apply = (sql_dir / "038_ptl_private_distribution_attestation_60m_apply.sql").read_text()

    request_fn = request_apply[
        request_apply.index("CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_request_insert_guard_v2"):
        request_apply.index("COMMENT ON FUNCTION public.ttl_ptl_file_access_request_insert_guard_v2")
    ]
    grant_fn = distribution_apply[
        distribution_apply.index("CREATE OR REPLACE FUNCTION public.ttl_ptl_file_access_grant_insert_guard_v2"):
        distribution_apply.index("CREATE OR REPLACE FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2")
    ]
    consume_fn = distribution_apply[
        distribution_apply.index("CREATE OR REPLACE FUNCTION public.ttl_ptl_consume_recipient_file_grant_v2"):
        distribution_apply.index("COMMENT ON FUNCTION public.ttl_ptl_file_access_grant_insert_guard_v2")
    ]

    for function in (request_fn, grant_fn, consume_fn):
        assert "APPROVER_ATTESTED" in function
        assert "APPROVER_ATTESTATION" in function
        assert "GRANT_ATTESTED" in function
        assert "attestation.workspace_id=rr.workspace_id" in function
        assert "attestation.registration_id=rr.registration_id" in function
        assert "attestation.actor_user_id=rr.verified_by_user_id" in function
        assert "attestation.actor_user_id<>rr.created_by_user_id" in function
        assert "attestation.evidence_reference=rr.evidence_reference" in function
        assert "attestation.evidence_version=rr.version_number" in function
        assert "attestation.evidence_sha256=rr.evidence_sha256" in function
        assert "workspace_id=1" not in function


def test_recipient_redemption_diagnostic_migration_returns_only_internal_denial_codes():
    sql_path = BACKEND_ROOT / "app/services/public_trust_layer_v2/sql/041_ptl_recipient_redemption_diagnostic_codes_apply.sql"
    source = sql_path.read_text()
    service = (BACKEND_ROOT / "app/services/public_trust_layer_v2/services/recipient_file_access_service.py").read_text()

    expected_codes = (
        "CALLER_OR_CREDENTIAL_FORMAT_INVALID",
        "TOKEN_DIGEST_NOT_FOUND",
        "GRANT_TERMINAL_OR_EXPIRED",
        "REQUEST_NOT_DIRECT_AUTHORIZED",
        "RECIPIENT_REFERENCE_OR_ATTESTATION_MISMATCH",
        "GRANT_REDEMPTION_RACE",
    )
    for code in expected_codes:
        assert code in source
    assert "ttl_ptl_file_access_definer" in source
    assert "SECURITY DEFINER" in source
    assert "RETURN jsonb_build_object('_ptl_denial_code'" in source
    assert "logger.warning(\"PTL recipient redemption rejected: reason=%s\"" in service
    assert "recipient_file_token" not in source.split("COMMENT ON FUNCTION", 1)[1]
    assert "raw_token" not in source


def test_recipient_redemption_diagnostic_migration_is_pinned_to_production_neon_target():
    source = (
        BACKEND_ROOT
        / "app/services/public_trust_layer_v2/sql/041_ptl_recipient_redemption_diagnostic_codes_apply.sql"
    ).read_text()
    assert "current_user<>'neondb_owner'" in source
    assert "session_user<>'neondb_owner'" in source
    assert "current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'" in source
    assert "current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462'" in source
    assert "SET LOCAL ROLE ttl_ptl_file_access_definer" in source
    assert "RESET ROLE" in source


def test_recipient_redemption_row_lock_migration_is_least_privilege_and_preserves_immutability():
    source = (
        BACKEND_ROOT
        / "app/services/public_trust_layer_v2/sql/042_ptl_recipient_registration_redemption_lock_policy_apply.sql"
    ).read_text()

    assert "GRANT UPDATE (registration_id)" in source
    assert "FOR UPDATE TO ttl_ptl_file_access_definer" in source
    assert "CURRENT_USER='ttl_ptl_file_access_definer'" in source
    assert "relforcerowsecurity" in source
    assert "trg_ttl_ptl_recipient_registration_guard_v2" in source
    assert "NEW.registration_id IS DISTINCT FROM OLD.registration_id" in source
    assert "NEW.version_number <> OLD.version_number + 1" in source
    assert "has_table_privilege('ttl_ptl_file_access_definer'" in source
    assert "has_column_privilege('ttl_ptl_file_access_definer'" in source
    assert "lifecycle_state','UPDATE'" in source
    assert "suspended_at','UPDATE'" in source
    assert "revoked_at','UPDATE'" in source
    assert "evidence_sha256','UPDATE'" in source
    assert "version_number','UPDATE'" in source
    assert "current_setting('neon.branch_id',true) IS DISTINCT FROM 'br-wandering-sky-alilqrvr'" in source
    assert "current_setting('neon.project_id',true) IS DISTINCT FROM 'delicate-cake-62865462'" in source
