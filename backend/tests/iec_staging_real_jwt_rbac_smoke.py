"""Staging-only IEC API smoke using the application's real JWT and workspace RBAC.

No dependency overrides are used for authentication or membership. This creates
synthetic users/workspaces directly in staging, issues project-signed JWTs, calls
the real FastAPI routes, and cleans up the fixture rows. It does not perform
password-login, call a real provider, acquire evidence, or write the Registry.
"""
from __future__ import annotations

import os
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import make_url
from fastapi.testclient import TestClient

EXPECTED_HOST = os.environ.get(
    "IEC_EXPECTED_STAGING_HOST",
    "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech",
)
EXPECTED_DATABASE = os.environ.get("IEC_EXPECTED_STAGING_DATABASE", "neondb")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    raw_url = os.environ.get("DATABASE_URL")
    require(bool(raw_url), "DATABASE_URL was not supplied to the test process")
    provided_url = make_url(raw_url)
    require(provided_url.host == EXPECTED_HOST,
            f"Refusing to test unexpected host: {provided_url.host}")
    require(provided_url.database == EXPECTED_DATABASE,
            f"Refusing to test unexpected database: {provided_url.database}")

    # Import application only after the environment is set by the runner.
    from app.main import app
    from app.core.db import SessionLocal, engine
    from app.core.security import create_access_token
    from app.models.user import User
    from app.models.workspace import Workspace
    from app.models.workspace_membership import WorkspaceMembership
    from app.models.institutional_evidence_connectivity import (
        IECAuthorizationGrantModel,
        IECConnectionEventModel,
        IECCoverageSnapshotModel,
        IECInstitutionalProfileModel,
        IECSourceNodeModel,
        IECSourceRelationshipModel,
    )

    require(engine.url.host == provided_url.host,
            "Application engine does not use the supplied staging host")
    require(engine.url.database == provided_url.database,
            "Application engine does not use the supplied staging database")

    required_tables = {
        "users", "workspaces", "workspace_memberships",
        "iec_institutional_profiles", "iec_source_nodes",
        "iec_source_relationships", "iec_authorization_grants",
        "iec_connection_events", "iec_coverage_snapshots",
        "v2_evidence_registry",
    }

    with engine.connect() as conn:
        conn.execute(text("SELECT 1")).scalar_one()
        table_rows = conn.execute(text("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
        """)).scalars().all()
        missing = sorted(required_tables.difference(table_rows))
        require(not missing, f"Required staging tables are missing: {missing}")
        registry_before = conn.execute(text(
            "SELECT COUNT(*) FROM public.v2_evidence_registry"
        )).scalar_one()
        index = conn.execute(text("""
            SELECT ix.indisunique, ix.indisvalid, ix.indislive
            FROM pg_class t
            JOIN pg_namespace n ON n.oid = t.relnamespace
            JOIN pg_index ix ON ix.indrelid = t.oid
            JOIN pg_class i ON i.oid = ix.indexrelid
            WHERE n.nspname = 'public'
              AND t.relname = 'v2_evidence_registry'
              AND i.relname = 'uq_v2_evidence_registry_workspace_hash'
        """)).first()

    require(bool(index and index.indisunique and index.indisvalid and index.indislive),
            "Staging workspace-scoped Registry hash index is missing/invalid")
    print("DATABASE_HOST_MATCHES_STAGING: True")
    print("DATABASE_NAME_MATCHES: True")
    print("DATABASE_CONNECTION: PASS")
    print("REQUIRED_AUTH_AND_IEC_TABLES_FOUND:", len(required_tables))
    print("SCOPED_UNIQUE_INDEX_VALID: True")
    print("REGISTRY_ROWS_BEFORE:", registry_before)

    suffix = uuid4().hex
    owner_email = f"iec-jwt-owner-{suffix}@example.invalid"
    member_email = f"iec-jwt-member-{suffix}@example.invalid"
    owner_name = f"IEC JWT Smoke Owner {suffix[:8]}"
    member_name = f"IEC JWT Smoke Member {suffix[:8]}"
    workspace_name_a = f"IEC JWT Smoke Workspace A {suffix[:8]}"
    workspace_name_b = f"IEC JWT Smoke Workspace B {suffix[:8]}"

    owner_user_id = member_user_id = workspace_a_id = workspace_b_id = None
    profile_id: str | None = None
    owner_token: str | None = None
    member_token: str | None = None
    client = None
    succeeded = False

    try:
        # Create temporary identity and membership fixtures through the real ORM.
        with SessionLocal() as db:
            owner = User(
                email=owner_email, name=owner_name, role="member",
                password_hash=None, email_verified=True,
            )
            member = User(
                email=member_email, name=member_name, role="member",
                password_hash=None, email_verified=True,
            )
            workspace_a = Workspace(name=workspace_name_a)
            workspace_b = Workspace(name=workspace_name_b)
            db.add_all([owner, member, workspace_a, workspace_b])
            db.flush()
            db.add_all([
                WorkspaceMembership(
                    workspace_id=workspace_a.id, user_id=owner.id, role="owner"
                ),
                WorkspaceMembership(
                    workspace_id=workspace_a.id, user_id=member.id, role="member"
                ),
            ])
            db.commit()
            owner_user_id, member_user_id = owner.id, member.id
            workspace_a_id, workspace_b_id = workspace_a.id, workspace_b.id

        # Use the project's actual JWT signing function; API uses the actual
        # get_current_user dependency and database-backed membership guards.
        owner_token = create_access_token(str(owner_user_id))
        member_token = create_access_token(str(member_user_id))
        owner_headers = {"Authorization": f"Bearer {owner_token}"}
        member_headers = {"Authorization": f"Bearer {member_token}"}

        require(not app.dependency_overrides,
                "Application already contains dependency overrides; refusing test")
        client = TestClient(app)  # Intentionally no context manager: skip startup jobs.

        base_a = f"/api/workspaces/{workspace_a_id}/institutional-evidence-connectivity"
        base_b = f"/api/workspaces/{workspace_b_id}/institutional-evidence-connectivity"

        no_auth = client.get(f"{base_a}/profiles")
        require(no_auth.status_code == 401,
                f"Missing JWT should return 401, got {no_auth.status_code}")
        print("API_MISSING_JWT_DENIED: PASS")

        bad_auth = client.get(
            f"{base_a}/profiles",
            headers={"Authorization": "Bearer invalid.jwt.token"},
        )
        require(bad_auth.status_code == 401,
                f"Invalid JWT should return 401, got {bad_auth.status_code}")
        print("API_INVALID_JWT_DENIED: PASS")

        created = client.post(
            f"{base_a}/profiles",
            headers=owner_headers,
            json={
                "legal_name": f"Synthetic authenticated IEC profile {suffix[:8]}",
                "institution_type": "TEST",
                "jurisdiction": "TEST",
                "operating_model": "REAL_JWT_RBAC_SMOKE",
                "metadata": {"synthetic": True, "purpose": "real_jwt_rbac_smoke"},
            },
        )
        require(created.status_code == 201,
                f"Owner JWT profile create expected 201, got {created.status_code}: {created.text[:400]}")
        profile_id = created.json().get("institutional_profile_id")
        require(bool(profile_id), "Profile creation returned no profile identifier")
        print("API_REAL_JWT_OWNER_CREATE: PASS")

        owner_list = client.get(f"{base_a}/profiles", headers=owner_headers)
        require(owner_list.status_code == 200,
                f"Owner profile list expected 200, got {owner_list.status_code}")
        require(any(p.get("institutional_profile_id") == profile_id
                    for p in owner_list.json().get("profiles", [])),
                "Owner list did not return the newly created profile")
        print("API_REAL_JWT_USER_LOOKUP_AND_READBACK: PASS")

        event_response = client.get(
            f"{base_a}/profiles/{profile_id}/events", headers=owner_headers
        )
        require(event_response.status_code == 200,
                f"Owner event read expected 200, got {event_response.status_code}")
        require(any(e.get("event_type") == "INSTITUTIONAL_PROFILE_CREATED"
                    for e in event_response.json().get("events", [])),
                "Profile creation event was not found through the API")
        print("API_REAL_JWT_EVENT_READBACK: PASS")

        member_list = client.get(f"{base_a}/profiles", headers=member_headers)
        require(member_list.status_code == 200,
                f"Workspace member read expected 200, got {member_list.status_code}")
        member_create = client.post(
            f"{base_a}/profiles",
            headers=member_headers,
            json={
                "legal_name": f"Member mutation must be denied {suffix[:8]}",
                "institution_type": "TEST",
            },
        )
        require(member_create.status_code == 403,
                f"Member mutation should return 403, got {member_create.status_code}")
        print("API_REAL_RBAC_MEMBER_READ_ALLOWED: PASS")
        print("API_REAL_RBAC_MEMBER_MUTATION_DENIED: PASS")

        cross_workspace = client.get(
            f"{base_b}/profiles/{profile_id}", headers=owner_headers
        )
        require(cross_workspace.status_code == 403,
                f"Cross-workspace access should return 403, got {cross_workspace.status_code}")
        print("API_REAL_RBAC_CROSS_WORKSPACE_DENIED: PASS")

        unknown_field = client.post(
            f"{base_a}/profiles",
            headers=owner_headers,
            json={
                "legal_name": f"Unknown field rejection {suffix[:8]}",
                "institution_type": "TEST",
                "unexpected_field": "must_not_be_accepted",
            },
        )
        require(unknown_field.status_code == 422,
                f"Unknown field should return 422, got {unknown_field.status_code}")
        print("API_UNKNOWN_FIELD_REJECTED: PASS")

        topology = client.get(
            f"{base_a}/profiles/{profile_id}", headers=owner_headers
        )
        require(topology.status_code == 200, "Profile topology read failed")
        require(topology.json().get("acquisition_enabled") is False,
                "Public profile contract must not advertise general acquisition as enabled")

        # The dedicated claim-scoped route is now mounted but must remain fail-closed
        # under this preflight runner. Force the activation flag off for this one
        # request regardless of the caller's inherited shell environment.
        paths = [getattr(route, "path", "") for route in app.routes]
        iec_paths = [p for p in paths if "institutional-evidence-connectivity" in p]
        expected_acquisition_path = (
            "/api/workspaces/{workspace_id}/institutional-evidence-connectivity"
            "/profiles/{profile_id}/institutional-sources/{system_connection_id}"
            "/claims/{claim_id}/versions/{claim_version_number}/acquisitions"
        )
        require(expected_acquisition_path in paths,
                "Dedicated claim-scoped acquisition route is not mounted")

        old_acquisition_flag = os.environ.get("TTL_IEC_CLAIM_ACQUISITION_ENABLED")
        os.environ["TTL_IEC_CLAIM_ACQUISITION_ENABLED"] = "false"
        try:
            disabled_probe = client.post(
                f"{base_a}/profiles/{profile_id}/institutional-sources/disabled-preflight-probe"
                "/claims/1/versions/1/acquisitions",
                headers=owner_headers,
                json={"idempotency_key": f"iec-disabled-probe-{suffix[:16]}"},
            )
            require(
                disabled_probe.status_code == 503,
                "Mounted claim-acquisition route must return 503 while disabled; "
                f"got {disabled_probe.status_code}: {disabled_probe.text[:300]}",
            )
            detail = disabled_probe.json().get("detail", {})
            require(
                isinstance(detail, dict)
                and detail.get("code") == "IEC_CLAIM_ACQUISITION_DISABLED",
                "Disabled route did not return the stable fail-closed contract",
            )
        finally:
            if old_acquisition_flag is None:
                os.environ.pop("TTL_IEC_CLAIM_ACQUISITION_ENABLED", None)
            else:
                os.environ["TTL_IEC_CLAIM_ACQUISITION_ENABLED"] = old_acquisition_flag

        print("API_ACQUISITION_REMAINS_DISABLED: True")
        print("API_CLAIM_ACQUISITION_ROUTE_MOUNTED: PASS")
        print("API_CLAIM_ACQUISITION_ROUTE_DISABLED_503: PASS")
        print("API_IEC_ROUTES_MOUNTED:", len(iec_paths))
        succeeded = True

    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass

        # Cleanup is scoped to generated IDs. Child IEC rows are explicitly
        # removed in dependency order; evidence Registry is never modified.
        with SessionLocal() as db:
            if profile_id and workspace_a_id is not None:
                db.query(IECSourceRelationshipModel).filter_by(
                    workspace_id=workspace_a_id,
                    institutional_profile_id=profile_id,
                ).delete(synchronize_session=False)
                db.query(IECAuthorizationGrantModel).filter_by(
                    workspace_id=workspace_a_id,
                    institutional_profile_id=profile_id,
                ).delete(synchronize_session=False)
                db.query(IECConnectionEventModel).filter_by(
                    workspace_id=workspace_a_id,
                    institutional_profile_id=profile_id,
                ).delete(synchronize_session=False)
                db.query(IECCoverageSnapshotModel).filter_by(
                    workspace_id=workspace_a_id,
                    institutional_profile_id=profile_id,
                ).delete(synchronize_session=False)
                db.query(IECSourceNodeModel).filter_by(
                    workspace_id=workspace_a_id,
                    institutional_profile_id=profile_id,
                ).delete(synchronize_session=False)
                db.query(IECInstitutionalProfileModel).filter_by(
                    workspace_id=workspace_a_id,
                    institutional_profile_id=profile_id,
                ).delete(synchronize_session=False)

            workspace_ids = [i for i in (workspace_a_id, workspace_b_id) if i is not None]
            user_ids = [i for i in (owner_user_id, member_user_id) if i is not None]
            if workspace_ids:
                db.query(WorkspaceMembership).filter(
                    WorkspaceMembership.workspace_id.in_(workspace_ids)
                ).delete(synchronize_session=False)
            if user_ids:
                db.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)
            if workspace_ids:
                db.query(Workspace).filter(Workspace.id.in_(workspace_ids)).delete(synchronize_session=False)
            db.commit()

        with engine.connect() as conn:
            registry_after = conn.execute(text(
                "SELECT COUNT(*) FROM public.v2_evidence_registry"
            )).scalar_one()
            leftovers = conn.execute(text("""
                SELECT COUNT(*)
                FROM public.iec_institutional_profiles
                WHERE institutional_profile_id = :profile_id
            """), {"profile_id": profile_id}).scalar_one() if profile_id else 0
        require(registry_after == registry_before,
                f"Registry row count changed: before={registry_before}, after={registry_after}")
        require(leftovers == 0, f"Synthetic IEC profile cleanup left {leftovers} rows")
        print("API_SYNTHETIC_CLEANUP:", "PASS" if leftovers == 0 else "FAIL")
        print("REGISTRY_ROWS_AFTER:", registry_after)
        print("REGISTRY_UNCHANGED:", registry_after == registry_before)

    if succeeded:
        print("IEC_STAGING_REAL_JWT_RBAC_SMOKE_TEST: PASS")
        print("AUTHENTICATION_SCOPE: Real project JWT signing/decoding, DB user lookup, and DB-backed workspace membership/role guards; password-login endpoint not exercised.")
        print("ACQUISITION_SCOPE: No provider acquisition and no Evidence Registry writes were performed.")


if __name__ == "__main__":
    main()
