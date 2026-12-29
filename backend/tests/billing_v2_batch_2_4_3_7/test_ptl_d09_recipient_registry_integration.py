from __future__ import annotations

import json
import re
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent


def _read(relative: str) -> str:
    return (PROJECT_ROOT / relative).read_text(encoding="utf-8-sig")


def test_recipient_registry_api_is_workspace_scoped_and_has_separate_actor_policies():
    routes = _read("backend/app/api/routes/ptl_governance_v2.py")
    assert '"ptl.recipient_registry.registrations.list"' in routes
    assert '"ptl.recipient_registry.registrations.create"' in routes
    assert '"ptl.recipient_registry.registrations.verify"' in routes
    assert '"ptl.recipient_registry.registrations.suspend"' in routes
    assert '"ptl.recipient_registry.registrations.revoke"' in routes
    assert "access.user_id" in routes
    assert "create_recipient_registration" in routes
    assert "verify_recipient_registration" in routes
    assert "suspend_recipient_registration" in routes
    assert "revoke_recipient_registration" in routes


def test_registry_service_binds_workspace_audience_verification_and_append_only_history():
    service = _read("backend/app/services/public_trust_layer_v2/services/recipient_registry_service.py")
    assert "PTLWorkspaceRecipientRegistrationV2.workspace_id == workspace_id" in service
    assert "PTLWorkspaceRecipientRegistrationV2.audience_class == audience" in service
    assert 'lifecycle_state="PENDING_VERIFICATION"' in service
    assert 'actor_user_id=actor_user_id' in service
    assert "if int(row.created_by_user_id) == int(actor_user_id):" in service
    assert '"DOCUMENTED", "REGISTRY_CONFIRMED"' in service
    assert 'assurance == "REGISTRY_CONFIRMED"' in service
    assert 'entity.registry_authority' in service and 'entity.external_registry_reference' in service
    assert 'event_type="REGISTERED"' in service
    assert 'event_type=event_type' in service
    assert "previous_event_sha256" in service
    assert "event_sha256" in service
    assert "def _verify_registration_event_chain(" in service
    assert "if not _verify_registration_event_chain(existing_events):" in service
    assert "if not _verify_registration_event_chain(registration_events):" in service
    assert '"event_chain_integrity": "VERIFIED"' in service
    assert "SUSPENDED" in service and "REVOKED" in service


def test_external_grant_issue_uses_atomic_recipient_identity_attestation_and_exact_workspace_registration():
    service = _read("backend/app/services/public_trust_layer_v2/services/publication_governance_service.py")
    issue = service.split("def issue_recipient_grant(", 1)[1].split("def revoke_recipient_grant(", 1)[0]
    assert "PTLWorkspaceRecipientRegistrationV2.workspace_id == workspace_id" in issue
    assert 'PTLWorkspaceRecipientRegistrationV2.lifecycle_state.in_(("PENDING_VERIFICATION", "VERIFIED"))' in issue
    assert 'PTLWorkspaceRecipientRegistrationV2.audience_class == snapshot.audience_class' in issue
    assert "if candidate_registration.lifecycle_state != \"VERIFIED\":" not in issue
    assert "candidate_registration.identity_assurance_level not in" not in issue
    assert "attest_recipient_registration_for_grant(" in issue
    assert "recipient_identity_attested is not True" in issue
    assert "recipient_attestation_reason" in issue
    assert "attestation_sha256" in issue and "attestation_event_id" in issue
    assert "verified_by_user_id != PTLWorkspaceRecipientRegistrationV2.created_by_user_id" in issue
    assert "suspended_at.is_(None)" in issue and "revoked_at.is_(None)" in issue
    assert '"recipient_attestation_sha256": recipient_binding.get("attestation_sha256")' in issue
    assert '"recipient_attestation_event_id": recipient_binding.get("attestation_event_id")' in issue
    assert "request_fingerprint" in issue
    assert '"idempotent_replay": True' in issue
    assert '"recipient_token": None' in issue
    registry_service = _read("backend/app/services/public_trust_layer_v2/services/recipient_registry_service.py")
    attestation = registry_service.split("def attest_recipient_registration_for_grant(", 1)[1].split("def suspend_recipient_registration(", 1)[0]
    assert 'row.lifecycle_state = "VERIFIED"' in attestation
    assert 'row.identity_assurance_level = "APPROVER_ATTESTED"' in attestation
    assert 'row.evidence_source_type = "APPROVER_ATTESTATION"' in attestation
    assert 'event_type="GRANT_ATTESTED"' in attestation
    assert '_verify_registration_event_chain(events)' in attestation
    assert "db.flush()" in attestation and "db.commit() not in attestation" in attestation
    assert ".with_for_update(of=PTLWorkspaceRecipientRegistrationV2)" in issue
    assert ".with_for_update()" not in issue.split("candidate_registration = (", 1)[1].split("if candidate_registration is None:", 1)[0]



def test_recipient_reference_is_canonical_and_public_external_audiences_are_not_added():
    service = _read("backend/app/services/public_trust_layer_v2/services/publication_governance_service.py")
    schema = _read("backend/app/schemas/public_trust_layer_v2.py")
    sql = _read("backend/app/services/public_trust_layer_v2/sql/024_ptl_recipient_registry_authoritative_resolution_apply.sql")
    registry = _read("backend/app/services/public_trust_layer_v2/services/recipient_registry_service.py")
    assert "PTLR-[A-F0-9]{24}" in service
    assert "PUBLIC" not in service[service.index("AUDIENCE_PURPOSE_POLICY"):service.index("APPROVAL_STAGES")]
    assert "AUTHORIZED_EXTERNAL" not in service
    assert "PTLR-[A-F0-9]{24}" in schema
    # Exact recipient identity is resolved through the workspace-scoped
    # SECURITY DEFINER lookup, not a direct ORM identity search under RLS.
    assert "ttl_ptl_lookup_recipient_entity_by_reference_v2(" in registry
    assert '{"workspace_id": workspace_id, "recipient_reference": normalized_reference}' in registry
    assert "if found is None:" in registry
    resolver = sql.split("CREATE OR REPLACE FUNCTION public.ttl_ptl_resolve_recipient_access_v2", 1)[1]
    assert "created_in_workspace_id" not in resolver
    assert "g.audience_class IN ('ALLOCATOR','REGULATOR','INDEPENDENT_AUDITOR','MANAGEMENT_REPRESENTATIVE','INTERNAL_USER')" in resolver
    assert "AUTHORIZED_EXTERNAL" not in resolver


def test_active_phase2_resolver_binds_external_grants_to_the_issuance_version():
    sql = _read("backend/app/services/public_trust_layer_v2/sql/recipient_registry_phase2_integration_1_0_0/002_phase2_apply.sql")
    resolver = sql.split("CREATE OR REPLACE FUNCTION public.ttl_ptl_resolve_recipient_access_v2", 1)[1]
    service = _read("backend/app/services/public_trust_layer_v2/services/publication_governance_service.py")
    issue = service.split("def issue_recipient_grant(", 1)[1].split("def revoke_recipient_grant(", 1)[0]
    assert '"recipient_registration_id": str(registration.registration_id)' in issue
    assert '"registration_version": recipient_binding.get("registration_version")' in issue
    assert "issued.recipient_grant_id = grant_row.grant_id" in resolver
    assert "issued.event_type = 'RECIPIENT_GRANT_ISSUED'" in resolver
    assert "issued.event_payload->>'recipient_registration_id' = registration.registration_id::text" in resolver
    assert "issued.event_payload->>'registration_version' = registration.version_number::text" in resolver
    assert "registration.suspended_at IS NULL" in resolver
    assert "registration.revoked_at IS NULL" in resolver
    assert "grant_row.audience_class = 'INTERNAL_USER'" in resolver
    assert "membership.membership_status = 'active'" in resolver
    assert "revoke_event.event_type = 'REVOKED'" in resolver
    assert "INSERT INTO public.ttl_ptl_recipient_access_events_v2" in resolver


def test_access_event_trigger_rechecks_exact_registration_version_under_row_lock():
    sql = _read("backend/app/services/public_trust_layer_v2/sql/recipient_registry_phase2_integration_1_0_0/002_phase2_apply.sql")
    guard = sql.rsplit("CREATE OR REPLACE FUNCTION public.ttl_ptl_recipient_access_event_registration_guard_v2()", 1)[1]
    assert "registration.version_number" in guard
    assert "FOR SHARE OF registration" in guard
    assert "issued.event_payload->>'recipient_registration_id' = v_grant_registration_id::text" in guard
    assert "issued.event_payload->>'registration_version' = v_registration_version::text" in guard


def test_publication_governance_projection_selects_nullable_registration_ids_before_serializing():
    service = _read("backend/app/services/public_trust_layer_v2/services/publication_governance_service.py")
    projection = service.split("def get_publication_governance(", 1)[1].split("def resolve_recipient_content(", 1)[0]
    grant_query = projection.split("grants = db.query(", 1)[1].split(").filter(", 1)[0]
    access_query = projection.split("access_events = db.query(", 1)[1].split(").filter(", 1)[0]
    assert "PTLRecipientGrantV2.recipient_registration_id" in grant_query
    assert "PTLRecipientAccessEventV2.recipient_registration_id" in access_query
    assert "grant.recipient_registration_id" in projection
    assert "item.recipient_registration_id" in projection


def test_d09_actor_actions_separate_publication_from_recipient_admin():
    inventory = json.loads(_read("backend/app/services/authorization_v2/route_policy_inventory.json"))
    rows = {row["endpoint"]: row for row in inventory["routes"]}
    assert rows["post_ptl_publication_approval"]["elevated_action"] == "approve"
    assert rows["post_ptl_publication_publish"]["elevated_action"] == "publish"
    assert rows["post_ptl_recipient_grant"]["elevated_action"] == "administer"
    assert rows["post_ptl_recipient_grant_revoke"]["elevated_action"] == "administer"
    assert rows["post_ptl_recipient_grant"]["service_entitlement_keys"] == ["feature.public_trust.disclosure.manage"]
    assert rows["post_ptl_recipient_grant_revoke"]["service_entitlement_keys"] == []
    assert rows["post_ptl_recipient_registration_verify"]["elevated_action"] == "approve"
    assert rows["post_ptl_recipient_registration_revoke"]["elevated_action"] == "administer"


def test_d09_sql_migration_is_scoped_and_changes_no_registry_rows():
    apply = _read("backend/app/services/public_trust_layer_v2/sql/024_ptl_recipient_registry_authoritative_resolution_apply.sql")
    preflight = _read("backend/app/services/public_trust_layer_v2/sql/024_ptl_recipient_registry_authoritative_resolution_preflight_read_only.sql")
    postcheck = _read("backend/app/services/public_trust_layer_v2/sql/024_ptl_recipient_registry_authoritative_resolution_postcheck_read_only.sql")
    assert "br-round-dust-al1pfdjf" in apply and "delicate-cake-62865462" in apply
    assert "CREATE OR REPLACE FUNCTION public.ttl_ptl_resolve_recipient_access_v2" in apply
    assert "ttl_ptl_resolve_recipient_entity_reference_v2" not in apply
    assert "UPDATE public.ttl_ptl_workspace_recipient_registrations_v2" not in apply
    assert "INSERT INTO public.ttl_ptl_workspace_recipient_registrations_v2" not in apply
    assert "DELETE FROM" not in apply and "TRUNCATE" not in apply and "DROP " not in apply
    assert "SET TRANSACTION READ ONLY" in preflight and "SET TRANSACTION READ ONLY" in postcheck
    assert "PTL_D09_REGISTRY_PREFLIGHT_PASS" in preflight
    assert "PTL_D09_REGISTRY_POSTCHECK_PASS" in postcheck
    assert "FORCE ROW LEVEL SECURITY" not in apply


def test_ptl_recipient_admin_action_is_a_distinct_existing_authorization_v2_action():
    backend_catalog = _read("backend/app/services/administration_v2/access_catalog.py")
    frontend_catalog = _read("frontend/src/components/administration-access-v2/shared/elevatedPermissions.ts")
    assert '"public_trust_layer": frozenset({"approve", "publish", "export", "administer"})' in backend_catalog
    assert 'public_trust_layer: ["approve", "publish", "export", "administer"]' in frontend_catalog



def test_grant_issue_and_revoke_use_controlled_database_writers_not_direct_orm_inserts():
    service = _read("backend/app/services/public_trust_layer_v2/services/publication_governance_service.py")
    issue = service.split("def issue_recipient_grant(", 1)[1].split("def revoke_recipient_grant(", 1)[0]
    revoke = service.split("def revoke_recipient_grant(", 1)[1].split("def _serialize_publication(", 1)[0]
    assert "ttl_ptl_issue_recipient_grant_v2(" in issue
    assert "ttl_ptl_revoke_recipient_grant_v2(" in revoke
    assert "db.add(grant)" not in issue
    assert "db.add(row)" not in revoke
    assert "registration_version" in issue
    assert '"idempotent_replay": True' in issue
    assert "db.commit()" in issue and "_append_event(" in issue
    assert "db.commit()" in revoke and "_append_event(" in revoke
    assert "except Exception:" in issue and "except Exception:" in revoke
    assert "db.rollback()" in issue and "db.rollback()" in revoke


def test_controlled_writer_sql_is_workspace_actor_bound_and_removes_direct_runtime_insert():
    base = "backend/app/services/public_trust_layer_v2/sql/recipient_registry_phase2_integration_1_0_0/"
    apply = _read(base + "007_phase2_controlled_grant_writers_apply.sql")
    preflight = _read(base + "008_phase2_controlled_grant_writers_preflight_read_only.sql")
    postcheck = _read(base + "009_phase2_controlled_grant_writers_postcheck_read_only.sql")
    for name in ("ttl_ptl_issue_recipient_grant_v2", "ttl_ptl_revoke_recipient_grant_v2"):
        function = apply.split("CREATE FUNCTION public." + name, 1)[1]
        assert "SECURITY DEFINER" in function
    assert "current_setting('ttl.workspace_id'" in apply
    assert "current_setting('ttl.user_id'" in apply
    assert "email_verified IS TRUE" in apply
    assert "registration.version_number" in apply
    assert "v_evidence_sha IS NULL" in apply
    assert "v_identity_assurance IS NULL" in apply
    assert "CREATE OR REPLACE FUNCTION public.ttl_ptl_resolve_recipient_access_v2" in apply
    assert "CREATE OR REPLACE FUNCTION public.ttl_ptl_recipient_access_event_registration_guard_v2" in apply
    assert "pg_advisory_xact_lock" in apply
    assert "REVOKE INSERT ON TABLE public.ttl_ptl_recipient_grants_v2" in apply
    assert "REVOKE INSERT ON TABLE public.ttl_ptl_recipient_grant_events_v2" in apply
    assert "GRANT EXECUTE" in apply and "FROM PUBLIC" in apply
    assert "DELETE FROM" not in apply and "TRUNCATE" not in apply and "DROP " not in apply
    assert "SET TRANSACTION READ ONLY" in preflight
    assert "SET TRANSACTION READ ONLY" in postcheck
    assert "has_any_column_privilege" in postcheck
    assert "pg_trigger" in postcheck and "v_resolver_owner" in postcheck

def test_recipient_grant_idempotency_uses_portable_json_string_accessor():
    from sqlalchemy import Column, JSON, MetaData, Table, select
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.dialects.postgresql import JSONB

    json_type = JSON().with_variant(JSONB, "postgresql")
    events = Table(
        "ttl_ptl_publication_governance_events_v2",
        MetaData(),
        Column("event_payload", json_type),
    )
    statement = select(events).where(
        events.c.event_payload["request_fingerprint"].as_string() == "fingerprint"
    )
    compiled = str(statement.compile(dialect=postgresql.dialect()))
    assert "->>" in compiled

    service = _read("backend/app/services/public_trust_layer_v2/services/publication_governance_service.py")
    issue = service.split("def issue_recipient_grant(", 1)[1].split("def revoke_recipient_grant(", 1)[0]
    assert issue.count('.as_string() == request_fingerprint') == 2
    assert ".astext" not in issue


def test_external_grant_sql_contract_maps_trigger_conflicts_and_restores_attestation_guards():
    service = _read("backend/app/services/public_trust_layer_v2/services/publication_governance_service.py")
    issue = service.split("def issue_recipient_grant(", 1)[1].split("def revoke_recipient_grant(", 1)[0]
    assert '"P0001"' in issue

    migration = _read("backend/app/services/public_trust_layer_v2/sql/036_ptl_recipient_identity_attestation_guard_apply.sql")
    assert "CREATE OR REPLACE FUNCTION public.ttl_ptl_issue_recipient_grant_v2" in migration
    assert "CREATE OR REPLACE FUNCTION public.ttl_ptl_recipient_require_verified_grant_registration_v2" in migration
    assert "CREATE OR REPLACE FUNCTION public.ttl_ptl_recipient_access_event_registration_guard_v2" in migration
    assert "CREATE OR REPLACE FUNCTION public.ttl_ptl_resolve_recipient_access_v2" in migration
    assert "APPROVER_ATTESTATED" in migration
    assert "GRANT_ATTESTED" in migration
    assert "recipient_attestation_event_id" in migration
    assert "attestation.actor_user_id <> registration.created_by_user_id" in migration
    assert "attestation.actor_user_id <> v_created_by" in migration
    assert "PTL_RECIPIENT_REGISTRATION_NOT_VERIFIED" in migration
    assert "ERRCODE='55000'" in migration
    assert "DELETE FROM public.ttl_ptl_workspace_recipient_registrations_v2" not in migration
    assert "UPDATE public.ttl_ptl_workspace_recipient_registrations_v2" not in migration
    postcheck = _read("backend/app/services/public_trust_layer_v2/sql/037_ptl_recipient_identity_attestation_guard_postcheck_read_only.sql")
    assert "APPROVER_ATTESTATED" in postcheck
    assert "recipient_attestation_event_id" in postcheck


