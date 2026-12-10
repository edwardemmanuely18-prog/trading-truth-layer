from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[4]
REPO_ROOT = BACKEND_ROOT.parent
INVENTORY_PATH = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"


def _access(level: str = "read_only", elevated_actions=()):
    return SimpleNamespace(
        user_id=1701,
        effective_access=SimpleNamespace(
            domain_access={"public_trust_layer": level},
            elevated_actions=frozenset(elevated_actions),
        ),
    )


def test_ptl_route_policy_registry_has_one_unique_policy_for_each_internal_operation():
    import json

    from app.services.authorization_v2.route_policy_registry import ROUTE_POLICY_REGISTRY

    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    rows = [
        row for row in payload["routes"]
        if row.get("module") in {
            "app.api.routes.public_trust_layer_v2",
            "app.api.routes.ptl_governance_v2",
        }
        and row.get("endpoint") not in {
            "post_ptl_artifact_public_verification",
            "delete_ptl_artifact_public_verification",
        }
    ]
    assert len(rows) == 45
    assert len({row["policy_id"] for row in rows}) == 45

    linked_identity_rows = [
        row for row in rows
        if row.get("policy_id") == "ptl.subjects.create_linked_institution"
    ]
    assert len(linked_identity_rows) == 1

    linked_identity_route = linked_identity_rows[0]
    assert linked_identity_route["method"] == "POST"
    assert linked_identity_route["path"] == (
        "/api/workspaces/{workspace_id}/public-trust-layer/subjects/linked-institution"
    )
    assert linked_identity_route["endpoint"] == "post_ptl_linked_institution_subject"
    assert linked_identity_route["required_domain"] == "public_trust_layer"
    assert linked_identity_route["minimum_level"] == "operating"
    assert linked_identity_route["scope_kind"] == "workspace"
    assert linked_identity_route["elevated_action"] is None
    assert (
        "require_v2_capability_and_optional_entitlement"
        in linked_identity_route["dependencies"]
    )
    inventory_ptl_policy_ids = {
        row["policy_id"] for row in payload["routes"]
        if isinstance(row.get("policy_id"), str) and row["policy_id"].startswith("ptl.")
    }
    registry_ptl_policy_ids = {
        policy_id for policy_id in ROUTE_POLICY_REGISTRY if policy_id.startswith("ptl.")
    }
    assert inventory_ptl_policy_ids == registry_ptl_policy_ids
    activation_rows = [row for row in rows if row["policy_id"] == "ptl.subjects.activate"]
    assert len(activation_rows) == 1
    activation = activation_rows[0]
    assert activation["method"] == "POST"
    assert activation["path"] == "/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/activate"
    assert activation["minimum_level"] == "operating"
    assert activation["scope_kind"] == "workspace"
    assert activation["elevated_action"] is None
    assert "_PTL_PROFILE_PAGE" in activation["dependencies"]
    for row in rows:
        policy = ROUTE_POLICY_REGISTRY[row["policy_id"]]
        # One policy may intentionally protect multiple related routes.
        # Validate the complete inventory crosswalk for this policy rather
        # than requiring a singleton route tuple for each filtered row.
        policy_inventory_route_ids = {
            candidate["route_id"]
            for candidate in payload["routes"]
            if candidate.get("policy_id") == row["policy_id"]
            and isinstance(candidate.get("route_id"), str)
        }
        assert policy.route_ids
        assert len(policy.route_ids) == len(set(policy.route_ids))
        assert set(policy.route_ids) == policy_inventory_route_ids
        assert policy.domain.value == "public_trust_layer"
        assert policy.minimum_level.value == row["minimum_level"]
        assert (policy.elevated_action.value if policy.elevated_action else None) == row["elevated_action"]


def test_route_policy_enforces_operating_and_separate_elevated_actions():
    from app.api.route_policy_dependencies import (
        ElevatedRoutePermissionError,
        enforce_route_policy_effective_access,
    )
    from app.services.authorization_v2.route_policy_registry import get_route_policy
    from app.services.authorization_v2.member_access_resolver import MemberDomainAccessError

    enforce_route_policy_effective_access(_access("read_only").effective_access, get_route_policy("ptl.subjects.list"))
    with pytest.raises(MemberDomainAccessError):
        enforce_route_policy_effective_access(_access("read_only").effective_access, get_route_policy("ptl.subjects.create"))
    # Recipient registration is a pending-submission action: Operating may submit,
    # while verification remains a separate PTL Approve action below.
    create_registration_policy = get_route_policy("ptl.recipient_registry.registrations.create")
    assert create_registration_policy.minimum_level.value == "operating"
    assert create_registration_policy.elevated_action is None
    with pytest.raises(MemberDomainAccessError):
        enforce_route_policy_effective_access(_access("read_only").effective_access, create_registration_policy)
    enforce_route_policy_effective_access(_access("operating").effective_access, create_registration_policy)
    with pytest.raises(ElevatedRoutePermissionError):
        enforce_route_policy_effective_access(_access("operating").effective_access, get_route_policy("ptl.governance.publications.approve"))
    enforce_route_policy_effective_access(
        _access("operating", {("public_trust_layer", "approve")}).effective_access,
        get_route_policy("ptl.governance.publications.approve"),
    )
    with pytest.raises(ElevatedRoutePermissionError):
        enforce_route_policy_effective_access(
            _access("operating", {("public_trust_layer", "publish")}).effective_access,
            get_route_policy("ptl.governance.recipient_grants.revoke"),
        )
    enforce_route_policy_effective_access(
        _access("operating", {("public_trust_layer", "administer")}).effective_access,
        get_route_policy("ptl.governance.recipient_grants.revoke"),
    )
    for policy_id, action in (
        ("ptl.governance.recipient_grants.create", "administer"),
        ("ptl.governance.recipient_grants.revoke", "administer"),

        ("ptl.recipient_registry.registrations.verify", "approve"),
        ("ptl.recipient_registry.registrations.suspend", "administer"),
        ("ptl.recipient_registry.registrations.revoke", "administer"),
    ):
        with pytest.raises(ElevatedRoutePermissionError):
            enforce_route_policy_effective_access(
                _access("operating").effective_access,
                get_route_policy(policy_id),
            )
        enforce_route_policy_effective_access(
            _access("operating", {("public_trust_layer", action)}).effective_access,
            get_route_policy(policy_id),
        )


def test_internal_ptl_http_routes_enforce_domain_level_before_service_execution(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.authorization_v2_deps import get_v2_workspace_authorization
    from app.api.routes import public_trust_layer_v2 as profile_routes
    from app.core.db import get_db

    app = FastAPI()
    app.include_router(profile_routes.router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: object()
    state = {"access": _access("read_only")}
    app.dependency_overrides[get_v2_workspace_authorization] = lambda: state["access"]
    monkeypatch.setattr(profile_routes, "list_subjects", lambda *args, **kwargs: {"items": [], "page": 1, "page_size": 25, "total": 0, "has_more": False})
    created = []
    activated = []
    monkeypatch.setattr(profile_routes, "create_subject", lambda db, **kwargs: created.append(kwargs) or {"subject_id": "test-subject"})
    monkeypatch.setattr(profile_routes, "activate_subject", lambda db, **kwargs: activated.append(kwargs) or {"subject_id": str(kwargs["subject_id"]), "profile_status": "ACTIVE", "version": kwargs["expected_version"] + 1})
    subject_id = "3b8e2f68-7bf6-4b91-a4a1-11ea5e4c2e90"

    with TestClient(app) as client:
        read_response = client.get("/api/workspaces/11/public-trust-layer/subjects")
        assert read_response.status_code == 200

        denied_response = client.post(
            "/api/workspaces/11/public-trust-layer/subjects",
            json={"subject_type": "INSTITUTION", "subject_code": "PTL09-TEST", "display_name": "PTL Test"},
        )
        assert denied_response.status_code == 403
        assert created == []

        denied_activation_response = client.post(
            f"/api/workspaces/11/public-trust-layer/subjects/{subject_id}/activate",
            json={"expected_version": 1, "reason": "Reviewed for internal report eligibility"},
        )
        assert denied_activation_response.status_code == 403
        assert activated == []

        state["access"] = _access("operating")
        allowed_response = client.post(
            "/api/workspaces/11/public-trust-layer/subjects",
            json={"subject_type": "INSTITUTION", "subject_code": "PTL09-TEST", "display_name": "PTL Test"},
        )
        assert allowed_response.status_code == 201
        assert created and created[0]["actor_user_id"] == 1701

        allowed_activation_response = client.post(
            f"/api/workspaces/11/public-trust-layer/subjects/{subject_id}/activate",
            json={"expected_version": 1, "reason": "Reviewed for internal report eligibility"},
        )
        assert allowed_activation_response.status_code == 200
        assert activated and activated[0]["actor_user_id"] == 1701
        assert activated[0]["workspace_id"] == 11
        assert activated[0]["expected_version"] == 1


def test_public_recipient_http_contract_is_header_only_rate_limited_and_no_store(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from slowapi.errors import RateLimitExceeded
    from slowapi import _rate_limit_exceeded_handler

    from app.api.routes import ptl_recipient_access_v2 as recipient_routes
    from app.core.db import get_db
    from app.core.rate_limit import limiter

    app = FastAPI()
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.include_router(recipient_routes.router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: object()
    monkeypatch.setattr(recipient_routes, "resolve_recipient_content", lambda db, token, reference: {"subject": {"display_name": "Approved identity"}})

    with TestClient(app) as client:
        missing = client.get("/api/public-trust-layer/recipient-content")
        assert missing.status_code == 404
        query_only = client.get("/api/public-trust-layer/recipient-content?recipient_token=" + ("x" * 48))
        assert query_only.status_code == 404
        success = client.get(
            "/api/public-trust-layer/recipient-content",
            headers={"X-PTL-Recipient-Token": "x" * 48},
        )
        assert success.status_code == 200
        assert success.json() == {"subject": {"display_name": "Approved identity"}}
        assert "no-store" in success.headers.get("cache-control", "")
        assert success.headers.get("x-robots-tag") == "noindex, nofollow"
        assert success.headers.get("referrer-policy") == "no-referrer"

    source = (BACKEND_ROOT / "app/api/routes/ptl_recipient_access_v2.py").read_text(encoding="utf-8")
    assert '@limiter.limit("60/minute")' in source
    assert "get_remote_address" not in source  # key derivation remains centralized in the shared limiter


def test_recipient_resolver_commits_only_decoded_success_and_hashes_bearer_material():
    from app.services.public_trust_layer_v2.services.publication_governance_service import resolve_recipient_content

    class Result:
        def scalar_one_or_none(self):
            return {"subject": {"display_name": "Approved identity"}}

    class FakeSession:
        def __init__(self):
            self.params = None
            self.commits = 0
            self.rollbacks = 0

        def execute(self, statement, params):
            self.params = params
            return Result()

        def commit(self):
            self.commits += 1

        def rollback(self):
            self.rollbacks += 1

    token = "ptl09-secret-token-material-1234567890"
    session = FakeSession()
    assert resolve_recipient_content(session, token) == {"subject": {"display_name": "Approved identity"}}
    assert session.commits == 1
    assert session.rollbacks == 0
    assert session.params["token_sha256"] != token
    assert len(session.params["token_sha256"]) == 64


def test_sql_migration_enforces_actor_attribution_and_append_only_access_ledger():
    migration = (BACKEND_ROOT / "app/services/public_trust_layer_v2/sql/005_ptl_09_security_integration_apply.sql").read_text(encoding="utf-8")
    assert "AS RESTRICTIVE FOR INSERT TO ttl_app_runtime" in migration
    assert "AS RESTRICTIVE FOR UPDATE TO ttl_app_runtime" in migration
    assert migration.count("current_setting('ttl.user_id', true)") >= 9
    assert "ttl_ptl_recipient_access_events_v2" in migration
    assert "ttl_ptl08_reject_mutation_v2" in migration
    assert "GRANT SELECT ON TABLE public.ttl_ptl_recipient_access_events_v2 TO ttl_app_runtime" in migration
    assert "GRANT INSERT ON TABLE public.ttl_ptl_recipient_access_events_v2 TO ttl_app_runtime" not in migration
    assert "token_sha256" not in migration.split("CREATE TABLE public.ttl_ptl_recipient_access_events_v2", 1)[1].split(";", 1)[0]
    assert "client_ip" not in migration and "user_agent" not in migration



def test_actor_restrictive_policies_bind_each_ptl01_attribution_column():
    migration = (BACKEND_ROOT / "app/services/public_trust_layer_v2/sql/005_ptl_09_security_integration_apply.sql").read_text(encoding="utf-8")
    rules = {
        "ttl_ptl09_subject_insert_actor_v2": ("created_by_user_id", "updated_by_user_id"),
        "ttl_ptl09_subject_update_actor_v2": ("updated_by_user_id",),
        "ttl_ptl09_relationship_insert_actor_v2": ("created_by_user_id",),
        "ttl_ptl09_relationship_update_actor_v2": ("ended_by_user_id",),
        "ttl_ptl09_profile_config_insert_actor_v2": ("updated_by_user_id",),
        "ttl_ptl09_profile_config_update_actor_v2": ("updated_by_user_id",),
        "ttl_ptl09_publication_insert_actor_v2": ("created_by_user_id", "updated_by_user_id"),
        "ttl_ptl09_publication_update_actor_v2": ("updated_by_user_id",),
        "ttl_ptl09_snapshot_insert_actor_v2": ("created_by_user_id",),
    }
    assert set(rules) == {name for name in rules if f"CREATE POLICY {name}" in migration}
    for policy_name, actor_columns in rules.items():
        start = migration.index(f"CREATE POLICY {policy_name}")
        following = migration.find("CREATE POLICY ", start + len("CREATE POLICY "))
        block = migration[start: following if following >= 0 else migration.index("-- 3)", start)]
        assert "AS RESTRICTIVE" in block
        for actor_column in actor_columns:
            assert f"{actor_column} = NULLIF(current_setting('ttl.user_id', true), '')::integer" in block
    assert "DROP POLICY" not in migration


def test_recipient_access_ledger_orm_does_not_persist_bearer_or_client_identifiers():
    from app.models.public_trust_layer_v2 import PTLRecipientGrantV2, PTLRecipientAccessEventV2

    grant_columns = set(PTLRecipientGrantV2.__table__.columns.keys())
    column_names = set(PTLRecipientAccessEventV2.__table__.columns.keys())
    assert "recipient_registration_id" in grant_columns
    assert PTLRecipientGrantV2.__table__.c.recipient_registration_id.nullable is True
    assert {
        "event_id", "workspace_id", "publication_id", "grant_id",
        "disclosure_snapshot_id", "publication_version", "audience_class",
        "purpose_code", "recipient_reference_sha256", "recipient_registration_id",
        "accessed_at",
    } <= column_names
    assert PTLRecipientAccessEventV2.__table__.c.recipient_registration_id.nullable is True
    assert not {"token_sha256", "recipient_token", "recipient_reference", "client_ip", "user_agent"} & column_names


def test_recipient_access_register_has_frontend_type_and_governance_display():
    api = (REPO_ROOT / "frontend/src/lib/public-trust-layer-api.ts").read_text(encoding="utf-8")
    workspace = (REPO_ROOT / "frontend/src/components/public-trust-layer/PublicationGovernanceWorkspace.tsx").read_text(encoding="utf-8")
    assert "export type PTLRecipientAccessEvent" in api
    assert "recipient_access_events: PTLRecipientAccessEvent[]" in api
    assert "Successful recipient access register" in workspace
    assert "detail.recipient_access_events" in workspace
    assert "exclude bearer tokens, plaintext recipient references, client IP addresses" in workspace


def test_public_bearer_contract_inventory_records_ip_rate_limit_without_workspace_identity():
    import json

    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    row = next(row for row in payload["routes"] if row.get("module") == "app.api.routes.ptl_recipient_access_v2")
    assert row["coverage_status"] == "public_bearer_contract_verified"
    assert row["rate_limit"] == "60/minute"
    assert row["rate_limit_key"] == "remote_address"
    assert row["required_headers"] == ["X-PTL-Recipient-Token"]
    assert row["optional_headers"] == ["X-PTL-Recipient-Reference"]
    assert row["policy_id"] is None


def test_ptl09_sql_targets_correct_neon_database_and_reconciles_only_two_missing_ptl01_tables():
    sql_root = BACKEND_ROOT / "app/services/public_trust_layer_v2/sql"
    preflight = (sql_root / "004_ptl_09_security_preflight_read_only.sql").read_text(encoding="utf-8")
    apply_sql = (sql_root / "005_ptl_09_security_integration_apply.sql").read_text(encoding="utf-8")
    postcheck = (sql_root / "006_ptl_09_security_postcheck_read_only.sql").read_text(encoding="utf-8")

    for script in (preflight, apply_sql, postcheck):
        assert "ttl244_acceptance" in script
        assert "ttl-244-isolated-acceptance" in script
        assert "current_database() <> 'neondb'" not in script
    assert "current_database() <> 'ttl244_acceptance'" in preflight
    assert "current_database() <> 'ttl244_acceptance'" in apply_sql
    assert "current_database() <> 'ttl244_acceptance'" in postcheck

    assert "CREATE TABLE public.ttl_ptl_subject_relationships_v2" in apply_sql
    assert "CREATE TABLE public.ttl_ptl_profile_configurations_v2" in apply_sql
    assert "CREATE TABLE IF NOT EXISTS" not in apply_sql
    assert "uq_ttl_ptl_subject_workspace_id_v2" in preflight
    assert "uq_ttl_ptl_subject_workspace_id_v2" in apply_sql
    assert "uq_ttl_ptl_publication_workspace_id_v2" in preflight
    assert "uq_ttl_ptl08_grant_workspace_id_v2" in preflight
    assert "uq_ttl_ptl08_disclosure_workspace_id_v2" in preflight
    assert "ttl_ptl_relationships_workspace_scope_v2" in apply_sql
    assert "ttl_ptl_profile_configurations_workspace_scope_v2" in apply_sql
    assert "REVOKE ALL PRIVILEGES ON TABLE" in apply_sql
    assert "GRANT SELECT ON TABLE" in apply_sql
    assert "PTL09_POSTCHECK_PTL01_WORKSPACE_POLICIES_MISSING_OR_INVALID" in postcheck



def test_subject_activation_uses_controlled_postgres_transition_without_widening_runtime_privilege():
    service = (BACKEND_ROOT / "app/services/public_trust_layer_v2/services/profile_service.py").read_text(encoding="utf-8")
    migration = (BACKEND_ROOT / "app/services/public_trust_layer_v2/sql/007_ptl_subject_activation_function_apply.sql").read_text(encoding="utf-8")
    postcheck = (BACKEND_ROOT / "app/services/public_trust_layer_v2/sql/008_ptl_subject_activation_postcheck_read_only.sql").read_text(encoding="utf-8")

    assert "public.ttl_ptl_activate_subject_v2" in service
    assert 'dialect_name == "postgresql"' in service
    assert "db.refresh(row)" in service
    assert "session_user <> 'ttl_app_runtime'" in migration
    assert "current_user <> 'neondb_owner'" in migration
    assert "SET search_path TO 'pg_catalog'" in migration
    assert "current_setting('ttl.workspace_id', true)" in migration
    assert "current_setting('ttl.user_id', true)" in migration
    assert "membership_status='active'" in migration
    assert "u.email_verified IS TRUE" in migration
    assert "FOR UPDATE" in migration
    assert "p_expected_version" in migration
    assert "p_reason" in migration
    assert "GRANT EXECUTE ON FUNCTION public.ttl_ptl_activate_subject_v2" in migration
    assert "GRANT UPDATE (profile_status)" not in migration
    assert "runtime_status_update" in postcheck
    assert "public_can_execute" in postcheck
