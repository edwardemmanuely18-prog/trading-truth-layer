from __future__ import annotations

from pathlib import Path

from app.services.entitlements_v2.resource_mappings import PTL_ENTITLEMENT_RESOURCE_MAPPINGS

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent
ACCOUNT_SUBJECT_KEY = "feature.public_trust.account_subject.manage"
ACCOUNT_SUBJECT_RESOURCE = ("operation", "public_trust_layer:account_subject.manage")


def _read_backend(relative: str) -> str:
    return (BACKEND_ROOT / relative).read_text(encoding="utf-8")


def _read_project(relative: str) -> str:
    return (PROJECT_ROOT / relative).read_text(encoding="utf-8")


def test_account_subject_operation_has_one_exact_resource_mapping():
    assert PTL_ENTITLEMENT_RESOURCE_MAPPINGS[ACCOUNT_SUBJECT_KEY] == ACCOUNT_SUBJECT_RESOURCE


def test_account_subject_entitlement_migration_is_workspace_one_only():
    apply_sql = _read_backend("sql/billing_v2/batch_2_4_3_9/01_ptl_account_subject_operation_apply.sql")
    assert "current_database() <> 'neondb'" in apply_sql
    assert "current_user <> 'neondb_owner'" in apply_sql
    assert "workspace_id = 1" in apply_sql
    assert "VALUES (\n    1," in apply_sql
    assert "'manual_comp'" in apply_sql
    assert "'active'" in apply_sql
    assert "'true'::jsonb" in apply_sql
    assert "'feature.public_trust.account_subject.manage'" in apply_sql
    assert "'public_trust_layer:account_subject.manage'" in apply_sql
    assert "workspace_id <> 1" in apply_sql
    assert "ttl_plan_entitlement_values_v2" in apply_sql
    assert "INSERT INTO public.ttl_entitlement_grants_v2" in apply_sql
    assert "UPDATE public.ttl_plan_entitlement_values_v2" not in apply_sql
    assert "UPDATE public.ttl_plan_versions_v2" not in apply_sql
    assert "UPDATE public.ttl_subscriptions" not in apply_sql
    assert "UPDATE public.workspace_accounts" not in apply_sql
    assert "UPDATE public.workspace_account_source_bindings" not in apply_sql
    assert "INSERT INTO public.workspace_accounts" not in apply_sql
    assert "INSERT INTO public.workspace_account_source_bindings" not in apply_sql
    assert "INSERT INTO public.ttl_ptl_subjects_v2" not in apply_sql


def test_preflight_and_postcheck_are_read_only_and_report_workspace_scope():
    preflight = _read_backend("sql/billing_v2/batch_2_4_3_9/00_ptl_account_subject_operation_preflight_read_only.sql")
    postcheck = _read_backend("sql/billing_v2/batch_2_4_3_9/02_ptl_account_subject_operation_postcheck_read_only.sql")
    for sql in (preflight, postcheck):
        assert "BEGIN TRANSACTION READ ONLY" in sql
        assert "feature.public_trust.account_subject.manage" in sql
        assert "workspace_id = 1" in sql
        assert "ttl_plan_entitlement_values_v2" in sql
        assert "workspace_account_source_bindings" in sql
    assert "INSERT INTO" not in preflight.upper()
    assert "UPDATE " not in preflight.upper()
    assert "DELETE FROM" not in preflight.upper()
    assert "INSERT INTO" not in postcheck.upper()
    assert "UPDATE " not in postcheck.upper()
    assert "DELETE FROM" not in postcheck.upper()


def test_linker_keeps_source_topology_and_verified_active_binding_gates():
    profile = _read_backend("app/services/public_trust_layer_v2/services/profile_service.py")
    assert "PTL_ACCOUNT_SUBJECT_MANAGE_KEY" in profile
    assert "def list_account_subject_candidates(" in profile
    assert "def create_account_subject(" in profile
    assert 'identity["identity_state"] != "VERIFIED"' in profile
    assert 'identity["active_authoritative_binding_count"] < 1' in profile
    assert "INSTITUTIONAL_SOURCE_TOPOLOGY" in profile
    assert "@ptl_features_required(" in profile
    assert "require_ptl_feature_entitlement(" in profile


def test_account_activation_rechecks_identity_without_touching_provider_records():
    profile = _read_backend("app/services/public_trust_layer_v2/services/profile_service.py")
    activation = profile.split("def activate_subject(", 1)[1].split("\ndef ", 1)[0]
    assert "row.subject_type == \"ACCOUNT\"" in activation
    assert "PTL_ACCOUNT_SUBJECT_MANAGE_KEY" in activation
    assert 'identity["identity_state"] != "VERIFIED"' in activation
    assert 'identity["active_authoritative_binding_count"] < 1' in activation
    assert "ttl_ptl_activate_subject_v2" in activation


def test_account_profile_and_bulk_link_flow_preserve_eight_sections_and_partial_failure():
    rules = _read_backend("app/services/public_trust_layer_v2/domain/subject_rules.py")
    account_rules = rules.split('"ACCOUNT": (', 1)[1].split("),", 1)[0]
    assert account_rules.count('"account_') == 8

    workspace = _read_project("frontend/src/components/public-trust-layer/ProfileFoundationWorkspace.tsx")
    assert "listPTLAccountSubjectCandidates" in workspace
    assert "linkAllEligibleAccountSubjects" in workspace
    assert "for (const candidate of candidates)" in workspace
    assert "await createPTLAccountSubject" in workspace
    assert "await activatePTLSubject" in workspace
    assert "leftInDraft" in workspace
    assert "partial" in workspace.lower()

    directory = _read_project("frontend/src/components/public-trust-layer/PTLPillarProfileDirectory.tsx")
    pillar = _read_project("frontend/src/components/public-trust-layer/PTLPillarProfileWorkspace.tsx")
    assert "No institutional claim data is inherited." in directory
    assert "does not inherit institutional claims or provider data" in pillar
