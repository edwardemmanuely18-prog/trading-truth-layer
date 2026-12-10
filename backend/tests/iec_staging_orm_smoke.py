"""Staging-only smoke test for the real IEC SQLAlchemy repositories.

This script inserts synthetic IEC metadata only, verifies repository read-back,
then deletes the exact synthetic profile (DB FK cascades remove its children).
It never writes to v2_evidence_registry or invokes an acquisition engine.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import text

from app.core.db import SessionLocal, engine
from app.models.institutional_evidence_connectivity import (
    IECAuthorizationGrantModel,
    IECCoverageSnapshotModel,
    IECConnectionEventModel,
    IECInstitutionalProfileModel,
    IECSourceNodeModel,
    IECSourceRelationshipModel,
)
from app.services.institutional_evidence_connectivity.contracts.authorization import AuthorizationGrant
from app.services.institutional_evidence_connectivity.contracts.coverage import CoverageItem, CoverageSnapshot
from app.services.institutional_evidence_connectivity.contracts.events import ConnectionEvent
from app.services.institutional_evidence_connectivity.contracts.request import EvidenceScope, TimeScope
from app.services.institutional_evidence_connectivity.contracts.topology import (
    InstitutionalProfile,
    SourceNode,
    SourceRelationship,
)
from app.services.institutional_evidence_connectivity.persistence import (
    IECAuthorizationGrantRepository,
    IECRecordRepository,
    SQLAlchemyTopologyRepository,
)

EXPECTED_STAGING_HOST = "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech"
EXPECTED_DATABASE = "neondb"
SYNTHETIC_WORKSPACE_ID = 2_147_483_000


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    actual_host = engine.url.host
    actual_database = engine.url.database
    print("DATABASE_HOST_MATCHES_STAGING:", actual_host == EXPECTED_STAGING_HOST)
    print("DATABASE_NAME_MATCHES:", actual_database == EXPECTED_DATABASE)
    if actual_host != EXPECTED_STAGING_HOST or actual_database != EXPECTED_DATABASE:
        raise RuntimeError(
            "Safety stop: configured engine is not the expected iec-staging endpoint. "
            "No writes were attempted."
        )

    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
        registry_before = conn.execute(
            text("SELECT COUNT(*) FROM public.v2_evidence_registry")
        ).scalar_one()
    print("DATABASE_CONNECTION: PASS")
    print("REGISTRY_ROWS_BEFORE:", registry_before)

    suffix = uuid4().hex
    workspace_id = SYNTHETIC_WORKSPACE_ID
    profile_id = f"iec-orm-smoke-profile:{suffix}"
    node_a_id = f"iec-orm-smoke-node-a:{suffix}"
    node_b_id = f"iec-orm-smoke-node-b:{suffix}"
    psc_a_id = f"iec-orm-smoke-psc-a:{suffix}"
    psc_b_id = f"iec-orm-smoke-psc-b:{suffix}"
    relationship_id = f"iec-orm-smoke-relationship:{suffix}"
    grant_id = f"iec-orm-smoke-grant:{suffix}"
    event_id = f"iec-orm-smoke-event:{suffix}"
    snapshot_id = f"iec-orm-smoke-snapshot:{suffix}"
    now = datetime.now(timezone.utc)
    profile_created = False

    topology = SQLAlchemyTopologyRepository()
    grants = IECAuthorizationGrantRepository()
    records = IECRecordRepository()

    try:
        profile = InstitutionalProfile(
            institutional_profile_id=profile_id,
            workspace_id=workspace_id,
            legal_name="Synthetic IEC ORM Persistence Test",
            institution_type="TEST",
            jurisdiction="TEST",
            operating_model="STAGING_SMOKE",
            metadata={"synthetic": True, "purpose": "orm_persistence_validation"},
            created_at=now,
            updated_at=now,
        )
        topology.put_profile(profile)
        profile_created = True
        assert_true(topology.get_profile(workspace_id, profile_id) is not None,
                    "Profile did not read back through topology repository")

        node_a = SourceNode(
            source_node_id=node_a_id,
            workspace_id=workspace_id,
            institutional_profile_id=profile_id,
            psc_id=psc_a_id,
            source_label="Synthetic trading source",
            source_category="TRADING",
            metadata={"synthetic": True},
            created_at=now,
            updated_at=now,
        )
        node_b = SourceNode(
            source_node_id=node_b_id,
            workspace_id=workspace_id,
            institutional_profile_id=profile_id,
            psc_id=psc_b_id,
            source_label="Synthetic risk source",
            source_category="RISK",
            metadata={"synthetic": True},
            created_at=now,
            updated_at=now,
        )
        topology.put_node(node_a)
        topology.put_node(node_b)
        assert_true(len(topology.list_nodes(workspace_id, profile_id)) == 2,
                    "Source nodes did not read back")

        relationship = SourceRelationship(
            relationship_id=relationship_id,
            workspace_id=workspace_id,
            institutional_profile_id=profile_id,
            source_node_id=node_a_id,
            related_source_node_id=node_b_id,
            relationship_type="SYNTHETIC_TEST_LINK",
            effective_from=now,
            declared_by="iec-staging-orm-smoke",
            evidence_refs=(),
            metadata={"synthetic": True},
        )
        topology.put_relationship(relationship)
        assert_true(len(topology.list_relationships(workspace_id, profile_id)) == 1,
                    "Source relationship did not read back")

        grant = AuthorizationGrant(
            grant_id=grant_id,
            workspace_id=workspace_id,
            institutional_profile_id=profile_id,
            source_node_ids=(node_a_id,),
            psc_ids=(psc_a_id,),
            operations=("READ",),
            evidence_families=("TRADING",),
            record_types=("DEAL",),
            fields=("ticket", "time"),
            authorized_scope={"synthetic": True, "account_ids": ["synthetic-account"]},
            authorized_time_scope=TimeScope(start=now - timedelta(days=1), end=now),
            read_only=True,
            state="ACTIVE",
            effective_from=now,
            expires_at=now + timedelta(hours=1),
            license_state="UNKNOWN",
            granted_by="iec-staging-orm-smoke",
            metadata={"synthetic": True},
        )
        grants.save(grant)
        read_grant = grants.get(workspace_id, profile_id, grant_id)
        assert_true(read_grant is not None and read_grant.read_only,
                    "Read-only authorization grant did not read back")

        event = ConnectionEvent(
            event_id=event_id,
            workspace_id=workspace_id,
            institutional_profile_id=profile_id,
            event_type="IEC_STAGING_ORM_SMOKE_TEST",
            occurred_at=now,
            actor_type="SYSTEM",
            actor_ref="synthetic-test",
            source_node_id=node_a_id,
            psc_id=psc_a_id,
            authorization_grant_ref=grant_id,
            reason="Validate IEC ORM repository write/read/cleanup in staging.",
            correlation_id=suffix,
            metadata={"synthetic": True},
        )
        records.add_event(event)
        events = records.list_events(workspace_id, profile_id)
        assert_true(any(item["event_id"] == event_id for item in events),
                    "Connection event did not read back")

        snapshot = CoverageSnapshot(
            snapshot_id=snapshot_id,
            workspace_id=workspace_id,
            institutional_profile_id=profile_id,
            request_id=f"iec-orm-smoke-request:{suffix}",
            run_id=f"iec-orm-smoke-run:{suffix}",
            scope=EvidenceScope(account_ids=("synthetic-account",)),
            time_scope=TimeScope(start=now - timedelta(days=1), end=now),
            items=(CoverageItem(
                requirement_id="synthetic-deal-history",
                evidence_family="TRADING",
                availability_state="NOT_OBSERVED",
                requested=True,
                capability_supported=True,
                access_authorized=True,
                returned=False,
                registered=False,
                expected_fields=("ticket", "time"),
                expected_record_types=("DEAL",),
                requested_period=TimeScope(start=now - timedelta(days=1), end=now),
                request_scope=EvidenceScope(account_ids=("synthetic-account",)),
                reason_codes=("SYNTHETIC_PERSISTENCE_TEST",),
                limitations=("No provider acquisition was performed",),
                source_node_id=node_a_id,
            ),),
            computed_at=now,
            version=1,
            metadata={"synthetic": True},
        )
        records.save_coverage(snapshot)
        with SessionLocal() as db:
            stored_snapshot = db.get(IECCoverageSnapshotModel, snapshot_id)
            assert_true(stored_snapshot is not None,
                        "Coverage snapshot did not read back from database")
            assert_true(stored_snapshot.workspace_id == workspace_id,
                        "Coverage snapshot workspace changed")

        print("ORM_PROFILE_WRITE_READ: PASS")
        print("ORM_SOURCE_NODES_WRITE_READ: PASS")
        print("ORM_RELATIONSHIP_WRITE_READ: PASS")
        print("ORM_GRANT_WRITE_READ: PASS")
        print("ORM_EVENT_WRITE_READ: PASS")
        print("ORM_COVERAGE_WRITE_READ: PASS")
    finally:
        if profile_created:
            db = SessionLocal()
            try:
                row = db.get(IECInstitutionalProfileModel, profile_id)
                if row is not None:
                    db.delete(row)
                    db.commit()
            except Exception:
                db.rollback()
                raise
            finally:
                db.close()

    with SessionLocal() as db:
        remaining = {
            "profiles": db.query(IECInstitutionalProfileModel).filter_by(
                workspace_id=workspace_id, institutional_profile_id=profile_id
            ).count(),
            "nodes": db.query(IECSourceNodeModel).filter_by(
                workspace_id=workspace_id, institutional_profile_id=profile_id
            ).count(),
            "relationships": db.query(IECSourceRelationshipModel).filter_by(
                workspace_id=workspace_id, institutional_profile_id=profile_id
            ).count(),
            "grants": db.query(IECAuthorizationGrantModel).filter_by(
                workspace_id=workspace_id, institutional_profile_id=profile_id
            ).count(),
            "events": db.query(IECConnectionEventModel).filter_by(
                workspace_id=workspace_id, institutional_profile_id=profile_id
            ).count(),
            "coverage": db.query(IECCoverageSnapshotModel).filter_by(
                workspace_id=workspace_id, institutional_profile_id=profile_id
            ).count(),
        }
        assert_true(all(count == 0 for count in remaining.values()),
                    f"Synthetic IEC records remain after cleanup: {remaining}")

    with engine.connect() as conn:
        registry_after = conn.execute(
            text("SELECT COUNT(*) FROM public.v2_evidence_registry")
        ).scalar_one()
    assert_true(registry_after == registry_before,
                "Evidence Registry row count changed; this smoke test must not write evidence")

    print("ORM_CLEANUP: PASS")
    print("REGISTRY_ROWS_AFTER:", registry_after)
    print("REGISTRY_UNCHANGED:", registry_after == registry_before)
    print("IEC_STAGING_ORM_SMOKE_TEST: PASS")


if __name__ == "__main__":
    main()
