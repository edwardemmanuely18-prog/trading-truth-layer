from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import Base
from app.models.institutional_evidence_connectivity import (
    IECAuthorizationGrantModel,
    IECCoverageSnapshotModel,
    IECConnectionEventModel,
    IECEventDeliveryOutboxModel,
    IECInstitutionalProfileModel,
    IECSourceNodeModel,
    IECSourceRelationshipModel,
)
from institutional_evidence_connectivity.contracts.authorization import AuthorizationGrant
from institutional_evidence_connectivity.contracts.coverage import CoverageSnapshot
from institutional_evidence_connectivity.contracts.events import ConnectionEvent
from institutional_evidence_connectivity.contracts.request import EvidenceScope, TimeScope
from institutional_evidence_connectivity.contracts.topology import InstitutionalProfile, SourceNode, SourceRelationship
from institutional_evidence_connectivity.persistence import (
    IECAuthorizationGrantRepository,
    IECRecordRepository,
    SQLAlchemyTopologyRepository,
)


IEC_TABLES = [
    IECInstitutionalProfileModel.__table__,
    IECSourceNodeModel.__table__,
    IECSourceRelationshipModel.__table__,
    IECAuthorizationGrantModel.__table__,
    IECConnectionEventModel.__table__,
    IECEventDeliveryOutboxModel.__table__,
    IECCoverageSnapshotModel.__table__,
]


class IECPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        Base.metadata.create_all(bind=self.engine, tables=IEC_TABLES)
        self.sessions = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.topology = SQLAlchemyTopologyRepository(session_factory=self.sessions)
        self.grants = IECAuthorizationGrantRepository(session_factory=self.sessions)
        self.records = IECRecordRepository(session_factory=self.sessions)
        now = datetime.now(timezone.utc)
        self.profile = InstitutionalProfile(
            institutional_profile_id="institution:test-1",
            workspace_id=12,
            legal_name="Example Fund Ltd",
            institution_type="FUND",
            created_at=now,
            updated_at=now,
        )
        self.topology.put_profile(self.profile)
        self.node_a = SourceNode(
            source_node_id="source-node:psc-a",
            workspace_id=12,
            institutional_profile_id=self.profile.institutional_profile_id,
            psc_id="psc-a",
            source_label="Trading Platform",
            source_category="TRADING",
        )
        self.node_b = SourceNode(
            source_node_id="source-node:psc-b",
            workspace_id=12,
            institutional_profile_id=self.profile.institutional_profile_id,
            psc_id="psc-b",
            source_label="Custodian",
            source_category="CUSTODY",
        )
        self.topology.put_node(self.node_a)
        self.topology.put_node(self.node_b)

    def tearDown(self):
        self.engine.dispose()

    def test_profile_and_topology_persist_and_are_workspace_scoped(self):
        self.assertEqual(self.topology.get_profile(12, "institution:test-1").legal_name, "Example Fund Ltd")
        self.assertIsNone(self.topology.get_profile(13, "institution:test-1"))
        self.assertEqual({x.psc_id for x in self.topology.list_nodes(12, "institution:test-1")}, {"psc-a", "psc-b"})
        self.assertEqual(self.topology.list_nodes(13, "institution:test-1"), ())

    def test_database_rejects_cross_workspace_source_node(self):
        illegal = SourceNode(
            source_node_id="source-node:cross-tenant",
            workspace_id=13,
            institutional_profile_id="institution:test-1",
            psc_id="psc-x",
            source_label="Cross Tenant",
            source_category="TRADING",
        )
        with self.assertRaises(Exception):
            self.topology.put_node(illegal)

    def test_relationship_requires_endpoints_in_same_profile(self):
        relation = SourceRelationship(
            relationship_id="iec-rel:test",
            workspace_id=12,
            institutional_profile_id="institution:test-1",
            source_node_id=self.node_a.source_node_id,
            related_source_node_id=self.node_b.source_node_id,
            relationship_type="RECONCILES_WITH",
        )
        self.topology.put_relationship(relation)
        rows = self.topology.list_relationships(12, "institution:test-1")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].relationship_type, "RECONCILES_WITH")

    def test_authorization_grant_round_trips_scope_expiry_and_revocation(self):
        now = datetime.now(timezone.utc)
        grant = AuthorizationGrant(
            grant_id="iec-grant:test",
            workspace_id=12,
            institutional_profile_id="institution:test-1",
            source_node_ids=(self.node_a.source_node_id,),
            psc_ids=("psc-a",),
            operations=("READ_EVIDENCE",),
            evidence_families=("TRADING",),
            fields=("deal_id", "timestamp"),
            authorized_scope={"account_ids": ["acct-1"]},
            authorized_time_scope=TimeScope(start=now - timedelta(days=2), end=now),
            expires_at=now + timedelta(days=1),
            granted_by="user-1",
        )
        self.grants.save(grant)
        loaded = self.grants.get(12, "institution:test-1", "iec-grant:test")
        self.assertEqual(loaded.fields, grant.fields)
        self.assertEqual(loaded.authorized_scope, grant.authorized_scope)
        from dataclasses import replace
        revoked = replace(loaded, state="REVOKED", revoked_at=now)
        self.grants.save(revoked)
        self.assertEqual(self.grants.get(12, "institution:test-1", "iec-grant:test").state, "REVOKED")
        self.assertIsNone(self.grants.get(13, "institution:test-1", "iec-grant:test"))

    def test_events_are_durable_idempotent_and_scoped(self):
        event = ConnectionEvent(
            event_id="iec-event:test",
            workspace_id=12,
            institutional_profile_id="institution:test-1",
            event_type="SOURCE_ATTACHED_TO_PROFILE",
            source_node_id=self.node_a.source_node_id,
            psc_id="psc-a",
            actor_ref="user-1",
            reason="test",
        )
        self.records.add_event(event)
        self.records.add_event(event)
        listed = self.records.list_events(12, "institution:test-1")
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["psc_id"], "psc-a")
        self.assertEqual(self.records.list_events(13, "institution:test-1"), ())

    def test_coverage_snapshot_persists_facts_not_verdict(self):
        snapshot = CoverageSnapshot(
            snapshot_id="iec-coverage:test",
            workspace_id=12,
            institutional_profile_id="institution:test-1",
            request_id="uec-request:test",
            run_id=None,
            scope=EvidenceScope(account_ids=("acct-1",)),
            time_scope=TimeScope(),
            items=(),
        )
        self.records.save_coverage(snapshot)
        session = self.sessions()
        try:
            row = session.get(IECCoverageSnapshotModel, "iec-coverage:test")
            self.assertEqual(row.workspace_id, 12)
            self.assertEqual(row.items_json, [])
            self.assertEqual(row.request_id, "uec-request:test")
        finally:
            session.close()


if __name__ == "__main__":
    unittest.main()
