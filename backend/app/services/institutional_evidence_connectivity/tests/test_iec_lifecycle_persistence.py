from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import Base
from app.models.institutional_evidence_connectivity import (
    IECAuthorizationGrantModel,
    IECInstitutionalAcquisitionCheckpointModel,
    IECInstitutionalProfileModel,
    IECInstitutionalSystemConnectionModel,
    IECSourceNodeModel,
)
from app.services.institutional_evidence_connectivity.contracts.authorization import AuthorizationGrant
from app.services.institutional_evidence_connectivity.contracts.common import ContractValidationError
from app.services.institutional_evidence_connectivity.contracts.request import TimeScope
from app.services.institutional_evidence_connectivity.contracts.topology import InstitutionalProfile, SourceNode
from app.services.institutional_evidence_connectivity.institutional_system_repository import IECInstitutionalSystemRepository
from app.services.institutional_evidence_connectivity.persistence import IECAuthorizationGrantRepository, SQLAlchemyTopologyRepository


IEC_LIFECYCLE_TABLES = [
    IECInstitutionalProfileModel.__table__,
    IECSourceNodeModel.__table__,
    IECAuthorizationGrantModel.__table__,
    IECInstitutionalSystemConnectionModel.__table__,
    IECInstitutionalAcquisitionCheckpointModel.__table__,
]


class IECLifecyclePersistenceTests(unittest.TestCase):
    def setUp(self) -> None:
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

        Base.metadata.create_all(bind=self.engine, tables=IEC_LIFECYCLE_TABLES)
        self.sessions = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.topology = SQLAlchemyTopologyRepository(session_factory=self.sessions)
        self.systems = IECInstitutionalSystemRepository(session_factory=self.sessions)
        self.grants = IECAuthorizationGrantRepository(session_factory=self.sessions)
        self.now = datetime.now(timezone.utc)
        self.profile = InstitutionalProfile(
            institutional_profile_id="institution:lifecycle-test",
            workspace_id=41,
            legal_name="Lifecycle Test Institution",
            institution_type="FUND",
            created_at=self.now,
            updated_at=self.now,
        )
        self.topology.put_profile(self.profile)
        self.node = SourceNode(
            source_node_id="iec-source:lifecycle-test",
            workspace_id=41,
            institutional_profile_id=self.profile.institutional_profile_id,
            psc_id="psc:lifecycle-test",
            source_label="Lifecycle Test System",
            source_category="INSTITUTIONAL_TECHNOLOGY",
            connection_id="iec-system:lifecycle-test",
            state="DECLARED",
            created_at=self.now,
            updated_at=self.now,
        )
        self.topology.put_node(self.node)

    def tearDown(self) -> None:
        self.engine.dispose()

    def _create_system(self):
        return self.systems.create({
            "system_connection_id": "iec-system:lifecycle-test",
            "workspace_id": 41,
            "institutional_profile_id": self.profile.institutional_profile_id,
            "source_node_id": self.node.source_node_id,
            "psc_id": self.node.psc_id,
            "system_key": "lifecycle-test-system",
            "system_name": "Lifecycle Test System",
            "vendor_name": "Lifecycle Test Institution",
            "source_role": "TECHNOLOGY",
            "environment": "TEST",
            "transport_type": "HTTPS_JSON_API",
            "base_url": "https://example.invalid",
            "health_path": "/health",
            "capabilities_path": "/.well-known/ttl-capabilities",
            "acquisition_path": "/api/v1/ttl/acquire",
            "auth_mode": "NONE",
            "declared_evidence_families_json": [],
            "declared_record_types_json": [],
            "declared_fields_json": [],
            "declared_source_metric_keys_json": [],
            "discovered_capabilities_json": {},
            "state": "DECLARED",
            "created_at": self.now,
            "updated_at": self.now,
        })

    def test_profile_retirement_round_trip_is_non_destructive_and_terminal(self) -> None:
        retired = self.topology.retire_profile(
            41,
            self.profile.institutional_profile_id,
            retired_by="user:lifecycle-test",
            reason="Institution permanently ceased operations",
            retired_at=self.now,
        )
        self.assertIsNotNone(retired)
        self.assertEqual(retired.lifecycle_status, "RETIRED")
        self.assertEqual(retired.retired_by, "user:lifecycle-test")
        self.assertEqual(retired.retirement_reason, "Institution permanently ceased operations")
        self.assertEqual(self.topology.list_nodes(41, self.profile.institutional_profile_id)[0].source_node_id, self.node.source_node_id)

        with self.assertRaises(ContractValidationError):
            self.topology.retire_profile(
                41,
                self.profile.institutional_profile_id,
                retired_by="user:lifecycle-test",
                reason="Repeated retirement",
                retired_at=self.now + timedelta(seconds=1),
            )
        with self.assertRaises(ContractValidationError):
            self.topology.put_profile(retired)
        with self.assertRaises(ContractValidationError):
            self.topology.put_node(self.node)

    def test_profile_cannot_retire_until_system_is_decommissioned(self) -> None:
        created = self._create_system()
        self.assertEqual(created["lifecycle_status"], "ACTIVE")

        with self.assertRaisesRegex(ContractValidationError, "decommission active internal systems"):
            self.topology.retire_profile(
                41,
                self.profile.institutional_profile_id,
                retired_by="user:lifecycle-test",
                reason="Institution closure",
                retired_at=self.now,
            )

        decommissioned = self.systems.decommission(
            41,
            self.profile.institutional_profile_id,
            "iec-system:lifecycle-test",
            actor_id="user:lifecycle-test",
            reason="Institution-owned system was formally decommissioned",
            decommissioned_at=self.now,
        )
        self.assertEqual(decommissioned["lifecycle_status"], "DECOMMISSIONED")
        self.assertEqual(decommissioned["decommissioned_by"], "user:lifecycle-test")
        self.assertEqual(decommissioned["system_connection_id"], created["system_connection_id"])
        self.assertEqual(self.systems.list(41, self.profile.institutional_profile_id)[0]["lifecycle_status"], "DECOMMISSIONED")

        with self.assertRaises(ContractValidationError):
            self.systems.decommission(
                41,
                self.profile.institutional_profile_id,
                "iec-system:lifecycle-test",
                actor_id="user:lifecycle-test",
                reason="Repeated decommission",
                decommissioned_at=self.now + timedelta(seconds=1),
            )
        with self.assertRaises(ContractValidationError):
            self.systems.update_health(
                41,
                self.profile.institutional_profile_id,
                "iec-system:lifecycle-test",
                state="HEALTHY",
                tested_at=self.now,
                http_status=200,
                error_code=None,
            )

        retired = self.topology.retire_profile(
            41,
            self.profile.institutional_profile_id,
            retired_by="user:lifecycle-test",
            reason="Institution permanently ceased operations",
            retired_at=self.now,
        )
        self.assertEqual(retired.lifecycle_status, "RETIRED")

    def test_profile_cannot_retire_while_an_effective_grant_remains(self) -> None:
        grant = AuthorizationGrant(
            grant_id="iec-grant:lifecycle-test",
            workspace_id=41,
            institutional_profile_id=self.profile.institutional_profile_id,
            source_node_ids=(self.node.source_node_id,),
            psc_ids=(self.node.psc_id,),
            operations=("READ_EVIDENCE",),
            evidence_families=("TRADING",),
            authorized_scope={},
            authorized_time_scope=TimeScope(),
            read_only=True,
            effective_from=self.now - timedelta(minutes=1),
            granted_by="user:lifecycle-test",
        )
        self.grants.save(grant)
        with self.assertRaisesRegex(ContractValidationError, "effective authorization grants"):
            self.topology.retire_profile(
                41,
                self.profile.institutional_profile_id,
                retired_by="user:lifecycle-test",
                reason="Institution closure",
                retired_at=self.now,
            )

        from dataclasses import replace
        self.grants.save(replace(grant, state="REVOKED", revoked_at=self.now))
        retired = self.topology.retire_profile(
            41,
            self.profile.institutional_profile_id,
            retired_by="user:lifecycle-test",
            reason="Institution permanently ceased operations",
            retired_at=self.now,
        )
        self.assertEqual(retired.lifecycle_status, "RETIRED")

    def test_decommission_is_blocked_while_a_resumable_checkpoint_exists(self) -> None:
        self._create_system()
        db = self.sessions()
        try:
            db.add(IECInstitutionalAcquisitionCheckpointModel(
                checkpoint_key="checkpoint:lifecycle-test",
                workspace_id=41,
                institutional_profile_id=self.profile.institutional_profile_id,
                source_node_id=self.node.source_node_id,
                psc_id=self.node.psc_id,
                connection_id="iec-system:lifecycle-test",
                authorization_grant_ref="grant:lifecycle-test",
                request_id="request:lifecycle-test",
                requirement_id="requirement:lifecycle-test",
                dataset_key="trading",
                seen_cursor_fingerprints_json=[],
                pages_committed=0,
                records_committed=0,
                metrics_committed=0,
                bytes_committed=0,
                state="IN_PROGRESS",
                page_retry_count=0,
                started_at=self.now,
                updated_at=self.now,
                expires_at=self.now + timedelta(hours=1),
                version=1,
            ))
            db.commit()
        finally:
            db.close()

        with self.assertRaisesRegex(ContractValidationError, "acquisition checkpoints"):
            self.systems.decommission(
                41,
                self.profile.institutional_profile_id,
                "iec-system:lifecycle-test",
                actor_id="user:lifecycle-test",
                reason="Formal system retirement",
                decommissioned_at=self.now,
            )

        db = self.sessions()
        try:
            checkpoint = db.get(IECInstitutionalAcquisitionCheckpointModel, "checkpoint:lifecycle-test")
            checkpoint.state = "COMPLETED"
            checkpoint.completed_at = self.now
            db.commit()
        finally:
            db.close()
        result = self.systems.decommission(
            41,
            self.profile.institutional_profile_id,
            "iec-system:lifecycle-test",
            actor_id="user:lifecycle-test",
            reason="Formal system retirement",
            decommissioned_at=self.now,
        )
        self.assertEqual(result["lifecycle_status"], "DECOMMISSIONED")


if __name__ == "__main__":
    unittest.main()
