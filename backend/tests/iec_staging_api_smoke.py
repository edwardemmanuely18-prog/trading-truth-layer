"""Staging-only IEC HTTP API smoke test.

This test exercises the real FastAPI router and its SQLAlchemy repositories against
Neon staging. A synthetic actor and test-only membership/role guards are injected
because the schema-only branch has no seeded application users/workspaces. It does
NOT validate JWT/session authentication or the implementation of production RBAC.
No provider acquisition is performed and the Evidence Registry is read-only.
"""
from __future__ import annotations

from collections import Counter
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

EXPECTED_STAGING_HOST = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
EXPECTED_DATABASE = "neondb"
SYNTHETIC_WORKSPACE_ID = 2_147_483_000


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    import os

    raw_url = os.environ.get("DATABASE_URL")
    if not raw_url:
        raise RuntimeError("DATABASE_URL is required. Use the staging runner script.")
    supplied_url = make_url(raw_url)

    # Fail closed before application startup if the configured endpoint is not the
    # staging branch that was explicitly reviewed for this test.
    require(supplied_url.host == EXPECTED_STAGING_HOST,
            "Safety stop: supplied URL is not the reviewed iec-staging host")
    require(supplied_url.database == EXPECTED_DATABASE,
            "Safety stop: supplied URL is not the reviewed staging database")

    from app.core.db import SessionLocal, engine
    from app.models.institutional_evidence_connectivity import (
        IECAuthorizationGrantModel,
        IECCoverageSnapshotModel,
        IECConnectionEventModel,
        IECInstitutionalProfileModel,
        IECSourceNodeModel,
        IECSourceRelationshipModel,
    )
    from app.api.routes import institutional_evidence_connectivity as iec_routes
    from app.main import app

    require(engine.url.host == EXPECTED_STAGING_HOST,
            "Safety stop: application engine host does not match staging")
    require(engine.url.database == EXPECTED_DATABASE,
            "Safety stop: application engine database does not match staging")

    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
        registry_before = conn.execute(
            text("SELECT COUNT(*) FROM public.v2_evidence_registry")
        ).scalar_one()
        table_count = conn.execute(text("""
            SELECT COUNT(*)
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_type = 'BASE TABLE'
              AND table_name IN (
                'iec_institutional_profiles', 'iec_source_nodes',
                'iec_source_relationships', 'iec_authorization_grants',
                'iec_connection_events', 'iec_coverage_snapshots',
                'v2_evidence_registry'
              )
        """)).scalar_one()
        index = conn.execute(text("""
            SELECT ix.indisunique, ix.indisvalid
            FROM pg_class t
            JOIN pg_namespace n ON n.oid = t.relnamespace
            JOIN pg_index ix ON ix.indrelid = t.oid
            JOIN pg_class i ON i.oid = ix.indexrelid
            WHERE n.nspname = 'public'
              AND t.relname = 'v2_evidence_registry'
              AND i.relname = 'uq_v2_evidence_registry_workspace_hash'
        """)).first()

    require(table_count == 7, f"Expected 7 IEC/Registry tables; found {table_count}")
    require(bool(index and index.indisunique and index.indisvalid),
            "Staging workspace-scoped unique index is missing or invalid")

    print("DATABASE_HOST_MATCHES_STAGING: True")
    print("DATABASE_NAME_MATCHES: True")
    print("DATABASE_CONNECTION: PASS")
    print("EXPECTED_TABLES_FOUND:", table_count)
    print("SCOPED_UNIQUE_INDEX_VALID: True")
    print("REGISTRY_ROWS_BEFORE:", registry_before)

    # Use the real FastAPI endpoints and durable repositories, while replacing only
    # membership/role resolution with deterministic synthetic test guards. This
    # avoids seeding identity/workspace data into a schema-only staging branch.
    role_state = {"role": "owner", "workspace_id": SYNTHETIC_WORKSPACE_ID}
    actor_counter = Counter()

    def actor_dependency():
        actor_counter["calls"] += 1
        return SimpleNamespace(
            id="iec-staging-api-smoke-actor",
            role=role_state["role"],
            workspace_id=role_state["workspace_id"],
        )

    def test_member_guard(workspace_id, current_user, db):
        if int(getattr(current_user, "workspace_id", -1)) != int(workspace_id):
            raise HTTPException(status_code=403, detail="Synthetic workspace membership denied")

    def test_operator_guard(workspace_id, current_user, db):
        test_member_guard(workspace_id, current_user, db)
        if str(getattr(current_user, "role", "")).lower() not in {"owner", "operator"}:
            raise HTTPException(status_code=403, detail="Synthetic operator permission denied")

    original_member_guard = iec_routes._check_workspace_member
    original_operator_guard = iec_routes._check_workspace_operator
    previous_overrides = dict(app.dependency_overrides)
    profile_id: str | None = None
    workspace_id = SYNTHETIC_WORKSPACE_ID
    client = None

    try:
        iec_routes._check_workspace_member = test_member_guard
        iec_routes._check_workspace_operator = test_operator_guard
        app.dependency_overrides[iec_routes.get_current_user] = actor_dependency
        # Do not enter TestClient as a context manager: this API test must not run
        # application lifespan/startup jobs that could mutate the staging schema.
        client = TestClient(app)
        base = f"/api/workspaces/{workspace_id}/institutional-evidence-connectivity"

        create = client.post(f"{base}/profiles", json={
            "legal_name": f"Synthetic IEC API smoke {uuid4().hex[:10]}",
            "institution_type": "TEST",
            "jurisdiction": "TEST",
            "operating_model": "API_SMOKE",
            "metadata": {"synthetic": True, "purpose": "route_repository_validation"},
        })
        require(create.status_code == 201,
                f"Owner profile create expected 201; got {create.status_code}: {create.text[:500]}")
        body = create.json()
        profile_id = body.get("institutional_profile_id")
        require(isinstance(profile_id, str) and profile_id,
                "Create profile response did not include institutional_profile_id")
        print("API_OWNER_CREATE_PROFILE: PASS")

        listed = client.get(f"{base}/profiles")
        require(listed.status_code == 200,
                f"List profiles expected 200; got {listed.status_code}: {listed.text[:300]}")
        require(any(p.get("institutional_profile_id") == profile_id
                    for p in listed.json().get("profiles", [])),
                "Created profile was not visible in list endpoint")
        print("API_LIST_PROFILES_READBACK: PASS")

        detail = client.get(f"{base}/profiles/{profile_id}")
        require(detail.status_code == 200,
                f"Get profile expected 200; got {detail.status_code}: {detail.text[:300]}")
        detail_body = detail.json()
        require(detail_body.get("profile", {}).get("institutional_profile_id") == profile_id,
                "Profile detail endpoint returned the wrong profile")
        require(detail_body.get("acquisition_enabled") is False,
                "Acquisition must remain disabled until the real grants/UEA/Registry bridge is wired")
        print("API_GET_PROFILE_TOPOLOGY: PASS")
        print("API_ACQUISITION_REMAINS_DISABLED: True")

        events = client.get(f"{base}/profiles/{profile_id}/events")
        require(events.status_code == 200,
                f"List events expected 200; got {events.status_code}: {events.text[:300]}")
        require(any(e.get("event_type") == "INSTITUTIONAL_PROFILE_CREATED"
                    for e in events.json().get("events", [])),
                "Profile-created event not present in event endpoint")
        print("API_EVENT_READBACK: PASS")

        # A workspace member may read but must not mutate topology.
        role_state["role"] = "member"
        member_list = client.get(f"{base}/profiles")
        require(member_list.status_code == 200,
                f"Member profile listing expected 200; got {member_list.status_code}")
        member_create = client.post(f"{base}/profiles", json={
            "legal_name": "Must be denied", "institution_type": "TEST"
        })
        require(member_create.status_code == 403,
                f"Member profile create should be 403; got {member_create.status_code}")
        print("API_MEMBER_READ_ALLOWED: PASS")
        print("API_MEMBER_MUTATION_DENIED: PASS")

        # A user from another workspace cannot read this profile through its id.
        role_state["role"] = "owner"
        role_state["workspace_id"] = workspace_id + 1
        cross_workspace = client.get(f"/api/workspaces/{workspace_id}/institutional-evidence-connectivity/profiles/{profile_id}")
        require(cross_workspace.status_code == 403,
                f"Cross-workspace request should be 403; got {cross_workspace.status_code}")
        print("API_CROSS_WORKSPACE_DENIED: PASS")

        # Schema must reject undeclared client fields.
        role_state["workspace_id"] = workspace_id
        malformed = client.post(f"{base}/profiles", json={
            "legal_name": "Synthetic invalid payload",
            "institution_type": "TEST",
            "unexpected_field": "reject_me",
        })
        require(malformed.status_code == 422,
                f"Unknown field should be 422; got {malformed.status_code}")
        print("API_UNKNOWN_FIELD_REJECTED: PASS")

        paths = [getattr(route, "path", "") for route in app.routes]
        iec_paths = [path for path in paths if "institutional-evidence-connectivity" in path]
        require(len(iec_paths) == 10,
                f"Expected 10 mounted IEC routes; found {len(iec_paths)}")
        require(not any("acquis" in path.lower() for path in iec_paths),
                "A public acquisition endpoint was unexpectedly mounted")
        print("API_IEC_ROUTES_MOUNTED:", len(iec_paths))
        print("API_PUBLIC_ACQUISITION_ROUTE_ABSENT: True")

    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
        iec_routes._check_workspace_member = original_member_guard
        iec_routes._check_workspace_operator = original_operator_guard

        if profile_id:
            with SessionLocal() as db:
                row = db.query(IECInstitutionalProfileModel).filter(
                    IECInstitutionalProfileModel.workspace_id == workspace_id,
                    IECInstitutionalProfileModel.institutional_profile_id == profile_id,
                ).first()
                if row is not None:
                    db.delete(row)
                    db.commit()

            with SessionLocal() as db:
                leftovers = {
                    "profiles": db.query(IECInstitutionalProfileModel).filter_by(
                        workspace_id=workspace_id, institutional_profile_id=profile_id).count(),
                    "nodes": db.query(IECSourceNodeModel).filter_by(
                        workspace_id=workspace_id, institutional_profile_id=profile_id).count(),
                    "relationships": db.query(IECSourceRelationshipModel).filter_by(
                        workspace_id=workspace_id, institutional_profile_id=profile_id).count(),
                    "grants": db.query(IECAuthorizationGrantModel).filter_by(
                        workspace_id=workspace_id, institutional_profile_id=profile_id).count(),
                    "events": db.query(IECConnectionEventModel).filter_by(
                        workspace_id=workspace_id, institutional_profile_id=profile_id).count(),
                    "coverage": db.query(IECCoverageSnapshotModel).filter_by(
                        workspace_id=workspace_id, institutional_profile_id=profile_id).count(),
                }
            require(all(value == 0 for value in leftovers.values()),
                    f"Synthetic profile cleanup failed: {leftovers}")
            print("API_SYNTHETIC_CLEANUP: PASS")

    with engine.connect() as conn:
        registry_after = conn.execute(
            text("SELECT COUNT(*) FROM public.v2_evidence_registry")
        ).scalar_one()
    require(registry_after == registry_before,
            "Evidence Registry row count changed during the API smoke test")
    print("REGISTRY_ROWS_AFTER:", registry_after)
    print("REGISTRY_UNCHANGED:", registry_after == registry_before)
    print("IEC_STAGING_API_SMOKE_TEST: PASS")
    print("AUTHENTICATION_SCOPE: Test actor and test membership/operator guards were injected; real JWT/RBAC identity was not tested.")


if __name__ == "__main__":
    main()
