"""Staging-only integration proof for persisted IEC topology/grants -> scoped MT5 -> UEA -> Registry.

Uses a synthetic MT5 payload and an in-process connection adapter. It reads/writes
real IEC profile/source/grant repositories and the real UEA/Registry persistence,
but makes no terminal, broker, or external provider API call. It is NOT a public
acquisition endpoint and must never run against production.
"""
from __future__ import annotations

import os
import secrets
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import func, inspect, text
from sqlalchemy.engine import make_url

EXPECTED_HOST = os.environ.get("IEC_EXPECTED_STAGING_HOST", "").strip()
EXPECTED_DATABASE = os.environ.get("IEC_EXPECTED_STAGING_DATABASE", "neondb").strip()
raw_url = os.environ.get("DATABASE_URL", "").strip()
if not raw_url:
    raise SystemExit("DATABASE_URL_MISSING: supply the staging URL through the secure runner")
provided_url = make_url(raw_url)
del raw_url
if not EXPECTED_HOST or provided_url.host != EXPECTED_HOST:
    raise SystemExit("DATABASE_HOST_MATCHES_STAGING: False; refusing to run")
if provided_url.database != EXPECTED_DATABASE:
    raise SystemExit("DATABASE_NAME_MATCHES_STAGING: False; refusing to run")

from app.core.db import SessionLocal, engine
from app.models.evidence_registry import EvidenceRegistryModel
from app.models.institutional_evidence_connectivity import (
    IECAuthorizationGrantModel,
    IECCoverageSnapshotModel,
    IECConnectionEventModel,
    IECInstitutionalProfileModel,
    IECSourceNodeModel,
    IECSourceRelationshipModel,
)
from app.services.evidence_registry_v2.persistence.database import database_evidence_registry_persistence
from app.services.evidence_acquisition.desktop_trading_engine.normalizer import desktop_evidence_normalizer
from app.services.evidence_acquisition.desktop_trading_engine.raw_evidence_adapter import DesktopPackageRawEvidenceAdapter
from app.services.evidence_acquisition.desktop_trading_engine.translators import DesktopTranslator, TranslationPipeline
from app.services.institutional_evidence_connectivity.contracts.authorization import AuthorizationGrant
from app.services.institutional_evidence_connectivity.contracts.capability import CapabilityProfile
from app.services.institutional_evidence_connectivity.contracts.common import (
    AcquisitionPurpose,
    AuthorizationDenied,
    CapabilityEvidenceBasis,
    Pillar,
    RegistrationOutcome,
    TransportOutcome,
)
from app.services.institutional_evidence_connectivity.contracts.request import (
    EvidenceAcquisitionRequest,
    EvidenceRequirement,
    EvidenceScope,
    TimeScope,
)
from app.services.institutional_evidence_connectivity.contracts.topology import InstitutionalProfile, SourceNode
from app.services.institutional_evidence_connectivity.integrations.persisted_runtime import build_persisted_scoped_mt5_iec_runtime
from app.services.institutional_evidence_connectivity.persistence import (
    IECAuthorizationGrantRepository,
    IECRecordRepository,
    SQLAlchemyTopologyRepository,
)
from app.services.universal_evidence_adapter.domain.transport.raw_evidence import EvidenceType


def fail(message: str) -> None:
    print("IEC_STAGING_PERSISTED_RUNTIME_PROOF_FAIL:", message)
    raise RuntimeError(message)


def registry_count() -> int:
    with SessionLocal() as db:
        return int(db.query(func.count(EvidenceRegistryModel.canonical_evidence_id)).scalar() or 0)


class SyntheticMT5Adapter:
    provider_name = "MetaTrader 5"

    def __init__(self, payload, account_id: str):
        self.payload = payload
        self.account_id = account_id
        self.calls = []

    def acquire_scoped_deals(self, *, account_id, start_time, end_time):
        self.calls.append((account_id, start_time, end_time))
        if account_id != self.account_id:
            raise PermissionError("synthetic account mismatch")
        return self.payload


class SyntheticProviderConnectionsService:
    """Test adapter for the scoped existing connection contract; no real provider call."""

    def __init__(self, runtime):
        self.runtime = runtime
        self.calls = []

    def _load_connection(self, *, workspace_id, connection_id, connect=True):
        self.calls.append((workspace_id, connection_id, connect))
        if not connect:
            raise RuntimeError("test expects explicit connect=True on the scoped read")
        if self.runtime.connection.workspace_id != workspace_id or self.runtime.connection.id != connection_id:
            raise PermissionError("synthetic connection scope mismatch")
        return self.runtime


class CapturingRawAdapter:
    def __init__(self):
        self.delegate = DesktopPackageRawEvidenceAdapter()
        self.records = ()

    def adapt(self, package, *, workspace_id, provider_source_context_id):
        self.records = tuple(self.delegate.adapt(
            package,
            workspace_id=workspace_id,
            provider_source_context_id=provider_source_context_id,
        ))
        return list(self.records)


def main() -> int:
    if engine.url.host != EXPECTED_HOST or engine.url.database != EXPECTED_DATABASE:
        fail("SQLAlchemy engine does not match the staging target")

    print("DATABASE_HOST_MATCHES_STAGING:", provided_url.host == EXPECTED_HOST and engine.url.host == EXPECTED_HOST)
    print("DATABASE_NAME_MATCHES:", provided_url.database == EXPECTED_DATABASE and engine.url.database == EXPECTED_DATABASE)
    with engine.connect() as conn:
        conn.execute(text("SELECT 1")).scalar_one()
        print("DATABASE_CONNECTION: PASS")
        registry_before = int(conn.execute(text("SELECT COUNT(*) FROM public.v2_evidence_registry")).scalar_one())
    print("REGISTRY_ROWS_BEFORE:", registry_before)

    required_tables = {
        "iec_institutional_profiles", "iec_source_nodes", "iec_authorization_grants",
        "v2_evidence_registry",
    }
    public_tables = set(inspect(engine).get_table_names(schema="public"))
    missing = sorted(required_tables - public_tables)
    if missing:
        fail("required tables missing: " + ", ".join(missing))
    print("PERSISTED_RUNTIME_TABLES_READY: PASS")

    suffix = uuid.uuid4().hex
    workspace_id = 1_900_000_000 + secrets.randbelow(80_000_000)
    profile_id = f"iec-runtime-smoke-profile-{suffix}"
    source_node_id = f"iec-runtime-smoke-source-{suffix}"
    psc_id = f"iec-runtime-smoke-psc-{suffix}"
    connection_id = f"iec-runtime-smoke-connection-{suffix}"
    grant_id = f"iec-runtime-smoke-grant-{suffix}"
    capability_id = f"iec-runtime-smoke-cap-{suffix}"
    request_id = f"iec-runtime-smoke-request-{suffix}"
    account_id = f"IEC_SYNTHETIC_ACCOUNT_{suffix[:12]}"
    deal_id = f"IEC_RUNTIME_SYNTHETIC_DEAL_{suffix}"

    now = datetime.now(timezone.utc)
    event_time = now - timedelta(minutes=3)
    request_start = now - timedelta(minutes=10)
    request_end = now - timedelta(minutes=1)
    time_scope = TimeScope(start=request_start, end=request_end)
    scope = EvidenceScope(account_ids=(account_id,), instrument_ids=("EURUSD",))

    profile = InstitutionalProfile(
        institutional_profile_id=profile_id,
        workspace_id=workspace_id,
        legal_name="Synthetic IEC Persisted Runtime Proof",
        institution_type="TEST",
        jurisdiction="TEST",
        operating_model="SYNTHETIC_MT5_RUNTIME",
        metadata={"synthetic": True, "test_id": suffix},
        created_at=now,
        updated_at=now,
    )
    source = SourceNode(
        source_node_id=source_node_id,
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        psc_id=psc_id,
        source_label="Synthetic MT5 source (persisted-runtime test)",
        source_category="TRADING",
        connection_id=connection_id,
        state="ACTIVE",
        metadata={"synthetic": True, "test_id": suffix},
        created_at=now,
        updated_at=now,
    )
    grant = AuthorizationGrant(
        grant_id=grant_id,
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        source_node_ids=(source_node_id,),
        psc_ids=(psc_id,),
        operations=("READ_EVIDENCE",),
        evidence_families=("TRADING_ACTIVITY",),
        record_types=("DEAL",),
        fields=("deal_id", "deal_time", "symbol", "realized_pnl", "commission"),
        authorized_scope={"account_ids": [account_id], "instrument_ids": ["EURUSD"]},
        authorized_time_scope=TimeScope(start=now - timedelta(days=365), end=now + timedelta(minutes=30)),
        secret_reference=f"provider-connection:{connection_id}",
        authorization_scope_ref=f"iec-runtime-smoke:{suffix}",
        read_only=True,
        state="ACTIVE",
        effective_from=now - timedelta(minutes=1),
        expires_at=now + timedelta(minutes=20),
        license_state="ACTIVE",
        granted_by="synthetic-test-actor",
        consent_reference=f"synthetic-consent:{suffix}",
        metadata={"synthetic": True, "test_id": suffix},
    )

    requirement = EvidenceRequirement(
        requirement_id=f"iec-runtime-smoke-req-{suffix}",
        pillar_refs=(Pillar.TRADING,),
        claim_family="IEC_STAGING_PERSISTED_RUNTIME_TEST",
        evidence_family="TRADING_ACTIVITY",
        record_types=("DEAL",),
        required_fields=("deal_id", "deal_time", "symbol", "realized_pnl"),
        optional_fields=("commission",),
        granularity="transaction",
        evidence_role="SUPPORTING",
        scope=scope,
        time_scope=time_scope,
        source_acquisition_required=True,
        metadata={"synthetic_test_only": True},
    )
    request = EvidenceAcquisitionRequest(
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        purpose=AcquisitionPurpose.CLAIM_EVIDENCE,
        requirements=(requirement,),
        request_id=request_id,
        idempotency_key=f"iec-runtime-idem-{suffix}",
        correlation_id=f"iec-runtime-correlation-{suffix}",
        scope=scope,
        eligible_source_ids=(source_node_id,),
        authorization_scope_ref=grant.authorization_scope_ref,
        created_at=now,
        metadata={"synthetic_test_only": True},
    )
    capability = CapabilityProfile(
        capability_id=capability_id,
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        source_node_id=source_node_id,
        psc_id=psc_id,
        evidence_families=("TRADING_ACTIVITY",),
        record_types=("DEAL",),
        fields=("deal_id", "deal_time", "symbol", "realized_pnl", "commission"),
        granularities=("transaction",),
        historical_start=now - timedelta(days=365),
        historical_end=now,
        acquisition_engines=("desktop_trading_engine",),
        state="AVAILABLE",
        evidence_basis=CapabilityEvidenceBasis.TESTED,
        discovered_at=now - timedelta(minutes=2),
        last_tested_at=now - timedelta(minutes=1),
        license_state="ACTIVE",
        metadata={"adapter_ref": "mt5-scoped-deals-v1", "synthetic_test_only": True},
    )

    adapter_payload = desktop_evidence_normalizer.normalize({
        "connector_name": "MetaTrader 5",
        "connector_version": "IEC_STAGING_PERSISTED_RUNTIME_PROOF",
        "schema_version": "1.0",
        "terminal": {},
        "user": None,
        "broker": None,
        "server": None,
        "account": {"login": account_id},
        "financial": {},
        "symbols": [],
        "prices": [],
        "orders": [],
        "executions": [],
        "deals": [{
            "deal_id": deal_id,
            "order_id": f"{deal_id}-ORDER",
            "execution_id": f"{deal_id}-EXECUTION",
            "position_id": f"{deal_id}-POSITION",
            "deal_type": "BUY",
            "side": "BUY",
            "symbol": "EURUSD",
            "asset_class": "FX",
            "volume": 0.01,
            "price": 1.1000,
            "value": 1100.0,
            "realized_pnl": 1.25,
            "commission": -0.03,
            "swap": 0.0,
            "fee": 0.0,
            "deal_time": event_time,
            "external_reference": f"synthetic:{suffix}",
        }],
        "trades": [],
        "positions": [],
        "history": [],
        "activity": [],
    })
    synthetic_adapter = SyntheticMT5Adapter(adapter_payload, account_id)
    provider = SimpleNamespace(
        connected=True,
        connector=SimpleNamespace(
            adapter=synthetic_adapter,
            pipeline=TranslationPipeline(DesktopTranslator()),
        ),
    )
    connection = SimpleNamespace(
        id=connection_id,
        workspace_id=workspace_id,
        configuration={"provider_source_context_id": psc_id},
    )
    provider_connections = SyntheticProviderConnectionsService(SimpleNamespace(connection=connection, provider=provider))
    raw_adapter = CapturingRawAdapter()

    topology_repo = SQLAlchemyTopologyRepository()
    grants_repo = IECAuthorizationGrantRepository()
    registry_persistence = database_evidence_registry_persistence
    created_profile = False
    created_registry_id = None
    created_evidence_hash = None
    created_deal_id = deal_id
    original_error = None

    try:
        topology_repo.put_profile(profile)
        created_profile = True
        topology_repo.put_node(source)
        grants_repo.save(grant)
        print("PERSISTED_PROFILE_READBACK: PASS" if topology_repo.get_profile(workspace_id, profile_id) else "PERSISTED_PROFILE_READBACK: FAIL")
        if topology_repo.get_profile(workspace_id, profile_id) is None:
            fail("profile not readable through persistent topology repository")
        if len(topology_repo.list_nodes(workspace_id, profile_id)) != 1:
            fail("source node not readable through persistent topology repository")
        if len(grants_repo.list(workspace_id, profile_id)) != 1:
            fail("authorization grant not readable through persistent grant repository")
        print("PERSISTED_SOURCE_NODE_READBACK: PASS")
        print("PERSISTED_GRANT_READBACK: PASS")

        runtime = build_persisted_scoped_mt5_iec_runtime(
            provider_connections_service=provider_connections,
            raw_evidence_adapter=raw_adapter,
        )
        plan = runtime.plan_acquisition(request=request, capabilities=(capability,))
        if len(plan.routes) != 1:
            fail(f"expected exactly one eligible route, got {len(plan.routes)}")
        print("ROUTE_PLANNED_FROM_PERSISTED_TOPOLOGY_AND_GRANT: PASS")

        # Revoke after planning. The persistent facade must reload the grant
        # immediately before execution and deny acquisition without invoking adapter.
        revoked = replace(grant, state="REVOKED", revoked_at=now)
        grants_repo.save(revoked)
        denied = False
        try:
            runtime.acquire(request=request, plan=plan)
        except AuthorizationDenied:
            denied = True
        if not denied:
            fail("revoked persisted grant was not enforced immediately before execution")
        if synthetic_adapter.calls:
            fail("source adapter was called after persisted grant revocation")
        print("PERSISTED_GRANT_REVOCATION_RECHECK: PASS")

        # Restore the grant only for the synthetic positive proof.
        grants_repo.save(grant)
        plan = runtime.plan_acquisition(request=request, capabilities=(capability,))
        result = runtime.acquire(request=request, plan=plan)
        if result.transport_outcome != TransportOutcome.SUCCEEDED:
            fail(f"synthetic acquisition transport was not successful: {result.transport_outcome}")
        if result.registration_outcome != RegistrationOutcome.REGISTERED:
            fail(f"UEA/Registry registration did not complete: {result.registration_outcome}")
        if len(result.registered_evidence_refs) != 1:
            fail(f"expected one canonical evidence receipt, got {result.registered_evidence_refs!r}")
        if not result.route_results or not result.route_results[0].metadata.get("uea_synchronization_id"):
            fail("UEA synchronization ID missing from acquisition result")
        print("SCOPED_SYNTHETIC_MT5_ACQUISITION: PASS")
        print("UEA_REGISTRY_DURABLE_RECEIPT: PASS")
        print("UEA_SYNCHRONIZATION_ID_PRESENT: PASS")
        if result.metadata.get("claim_sufficiency_evaluated") is not False:
            fail("IEC result must not evaluate claim sufficiency")
        print("CLAIM_SUFFICIENCY_NOT_EVALUATED: PASS")

        deal_records = [item for item in raw_adapter.records if item.evidence_type == EvidenceType.DEAL]
        if len(deal_records) != 1:
            fail(f"expected one DEAL in raw adapter output, got {len(deal_records)}")
        deal_evidence = deal_records[0]
        created_evidence_hash = deal_evidence.evidence_hash
        # The persistence port returns an EvidenceRegistryRecord domain object.
        # Canonical/provenance JSON columns belong to EvidenceRegistryModel, so
        # verify identity through the domain port and payloads through an ORM
        # readback in the same workspace instead of dereferencing ORM-only
        # attributes on the domain object.
        stored = registry_persistence.get_by_evidence_hash(
            created_evidence_hash,
            workspace_id=workspace_id,
        )
        if stored is None:
            fail("registered evidence was not read back by workspace/hash from actual Registry persistence")
        created_registry_id = str(stored.canonical_evidence_id)
        if created_registry_id not in result.registered_evidence_refs:
            fail("durable canonical ID does not match IEC result receipt")
        print("RECEIPT_MATCHES_PERSISTED_CANONICAL_ID: PASS")
        with SessionLocal() as db:
            stored_row = db.query(EvidenceRegistryModel).filter(
                EvidenceRegistryModel.workspace_id == workspace_id,
                EvidenceRegistryModel.canonical_evidence_id == created_registry_id,
                EvidenceRegistryModel.evidence_hash == created_evidence_hash,
            ).one_or_none()
            if stored_row is None:
                fail("canonical Registry ORM row could not be read back in the selected workspace")
            if not stored_row.canonical_payload or not stored_row.provenance_payload:
                fail("canonical or provenance payload missing from durable Registry ORM row")
        print("CANONICAL_AND_PROVENANCE_PERSISTED: PASS")

        replay = runtime.acquire(request=request, plan=plan)
        if replay.registration_outcome != RegistrationOutcome.REGISTERED or replay.registered_evidence_refs != result.registered_evidence_refs:
            fail("idempotent replay did not return the same registered canonical reference")
        with SessionLocal() as db:
            one_row = db.query(func.count(EvidenceRegistryModel.canonical_evidence_id)).filter(
                EvidenceRegistryModel.workspace_id == workspace_id,
                EvidenceRegistryModel.evidence_hash == created_evidence_hash,
            ).scalar()
        if int(one_row or 0) != 1:
            fail(f"idempotent replay created an unexpected registry row count: {one_row}")
        print("IDEMPOTENT_REPLAY_SAME_CANONICAL_ID: PASS")
        print("IDEMPOTENT_REPLAY_NO_DUPLICATE: PASS")

    except BaseException as exc:
        original_error = exc
        raise
    finally:
        # Only the uniquely tagged synthetic record and synthetic profile are cleaned up.
        with SessionLocal() as db:
            if created_evidence_hash is None:
                # Defensive cleanup if the synchronizer persisted evidence but a later
                # receipt assertion failed before assigning the canonical ID.
                synthetic_deals = [item for item in raw_adapter.records if item.evidence_type == EvidenceType.DEAL]
                for candidate in synthetic_deals:
                    candidate_hash = getattr(candidate, "evidence_hash", None)
                    if not candidate_hash:
                        continue
                    leaked = db.query(EvidenceRegistryModel).filter(
                        EvidenceRegistryModel.workspace_id == workspace_id,
                        EvidenceRegistryModel.evidence_hash == candidate_hash,
                        EvidenceRegistryModel.original_deal_id == created_deal_id,
                    ).one_or_none()
                    if leaked is not None:
                        created_registry_id = str(leaked.canonical_evidence_id)
                        created_evidence_hash = candidate_hash
                        break
            if created_registry_id and created_evidence_hash:
                db.query(EvidenceRegistryModel).filter(
                    EvidenceRegistryModel.workspace_id == workspace_id,
                    EvidenceRegistryModel.canonical_evidence_id == created_registry_id,
                    EvidenceRegistryModel.evidence_hash == created_evidence_hash,
                    EvidenceRegistryModel.original_deal_id == created_deal_id,
                ).delete(synchronize_session=False)
            db.query(IECSourceRelationshipModel).filter(
                IECSourceRelationshipModel.workspace_id == workspace_id,
                IECSourceRelationshipModel.institutional_profile_id == profile_id,
            ).delete(synchronize_session=False)
            db.query(IECAuthorizationGrantModel).filter(
                IECAuthorizationGrantModel.workspace_id == workspace_id,
                IECAuthorizationGrantModel.institutional_profile_id == profile_id,
            ).delete(synchronize_session=False)
            db.query(IECCoverageSnapshotModel).filter(
                IECCoverageSnapshotModel.workspace_id == workspace_id,
                IECCoverageSnapshotModel.institutional_profile_id == profile_id,
            ).delete(synchronize_session=False)
            db.query(IECConnectionEventModel).filter(
                IECConnectionEventModel.workspace_id == workspace_id,
                IECConnectionEventModel.institutional_profile_id == profile_id,
            ).delete(synchronize_session=False)
            db.query(IECSourceNodeModel).filter(
                IECSourceNodeModel.workspace_id == workspace_id,
                IECSourceNodeModel.institutional_profile_id == profile_id,
            ).delete(synchronize_session=False)
            if created_profile:
                db.query(IECInstitutionalProfileModel).filter(
                    IECInstitutionalProfileModel.workspace_id == workspace_id,
                    IECInstitutionalProfileModel.institutional_profile_id == profile_id,
                ).delete(synchronize_session=False)
            db.commit()

        registry_after = registry_count()
        print("SYNTHETIC_RUNTIME_CLEANUP: PASS")
        print("REGISTRY_ROWS_AFTER:", registry_after)
        print("REGISTRY_UNCHANGED:", registry_before == registry_after)
        if registry_before != registry_after and original_error is None:
            fail("registry count changed after cleanup")

    if provider_connections.calls != [(workspace_id, connection_id, True), (workspace_id, connection_id, True)]:
        # Expected: one call for successful acquisition + one for idempotent replay;
        # revoked attempt must be blocked before dispatch.
        fail("unexpected provider resolver call sequence")
    if len(synthetic_adapter.calls) != 2:
        fail(f"expected two synthetic scoped reads (initial + replay), got {len(synthetic_adapter.calls)}")

    print("IEC_STAGING_PERSISTED_RUNTIME_PROOF: PASS")
    print("ACQUISITION_SCOPE: Synthetic MT5 DEAL only; adapter/connection service are test doubles; UEA and Registry persistence are real.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:
        # Keep diagnostics credential-safe: print traceback frame locations but
        # not exception text, since database drivers can embed URLs in errors.
        print("IEC_STAGING_PERSISTED_RUNTIME_PROOF: FAIL", type(exc).__name__)
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            print(f"TRACE_FRAME: {os.path.basename(frame.filename)}:{frame.lineno} in {frame.name}")
        raise SystemExit(1)
