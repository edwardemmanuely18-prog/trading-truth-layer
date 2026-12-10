"""Staging-only synthetic MT5 DEAL -> desktop raw adapter -> UEA -> Registry proof.

This intentionally creates one clearly labeled synthetic evidence record in a
unique workspace namespace, verifies a durable receipt and idempotent replay,
then removes only that exact synthetic staging record. It never calls MT5 or a
provider API and must not be run against production.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import func, text
from sqlalchemy.engine import make_url

EXPECTED_HOST = os.environ.get("IEC_EXPECTED_STAGING_HOST", "").strip()
EXPECTED_DATABASE = os.environ.get("IEC_EXPECTED_STAGING_DATABASE", "neondb").strip()
LOCAL_TEST_MODE = os.environ.get("IEC_LOCAL_TEST_MODE") == "1"

raw_url = os.environ.get("DATABASE_URL")
if not raw_url:
    raise SystemExit("DATABASE_URL_MISSING: provide the staging URL through the secure runner")
provided_url = make_url(raw_url)
del raw_url

if not LOCAL_TEST_MODE:
    if not EXPECTED_HOST or provided_url.host != EXPECTED_HOST:
        raise SystemExit("DATABASE_HOST_MATCHES_STAGING: False; refusing to run")
    if provided_url.database != EXPECTED_DATABASE:
        raise SystemExit("DATABASE_NAME_MATCHES_STAGING: False; refusing to run")

from app.core.db import Base, SessionLocal, engine
from app.models.evidence_registry import EvidenceRegistryModel

if not LOCAL_TEST_MODE and (engine.url.host != EXPECTED_HOST or engine.url.database != EXPECTED_DATABASE):
    raise SystemExit("ENGINE_TARGET_MATCHES_STAGING: False; refusing to run")
if LOCAL_TEST_MODE:
    EvidenceRegistryModel.__table__.create(engine, checkfirst=True)

# Import the real IEC->UEA registration port and canonical Desktop raw adapter.
from app.services.institutional_evidence_connectivity.contracts.common import (
    AcquisitionPurpose,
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
from app.services.institutional_evidence_connectivity.contracts.route import AcquisitionRoute
from app.services.institutional_evidence_connectivity.integrations.uea_registration import (
    UEARegistryRegistrationPort,
)
from app.services.institutional_evidence_connectivity.services.engine_dispatch import (
    EngineAcquisitionPayload,
)
from app.services.evidence_acquisition.desktop_trading_engine.models import (
    AccountEvidence,
    AccountState,
    DealEvidence,
    DesktopEvidencePackage,
    EvidenceIdentity,
    PlatformType,
    TerminalEvidence,
)
from app.services.evidence_acquisition.desktop_trading_engine.raw_evidence_adapter import (
    DesktopPackageRawEvidenceAdapter,
)
from app.services.universal_evidence_adapter.domain.transport.raw_evidence import EvidenceType
from app.services.universal_evidence_adapter.domain.transport.raw_metadata_builder import raw_metadata_builder
from app.services.evidence_registry_v2.persistence.database import database_evidence_registry_persistence


def fail(message: str) -> None:
    raise RuntimeError(message)


def registry_count(session) -> int:
    return int(session.query(func.count(EvidenceRegistryModel.canonical_evidence_id)).scalar() or 0)


def main() -> int:
    print("DATABASE_HOST_MATCHES_STAGING:", LOCAL_TEST_MODE or provided_url.host == EXPECTED_HOST)
    print("DATABASE_NAME_MATCHES:", LOCAL_TEST_MODE or provided_url.database == EXPECTED_DATABASE)

    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
        print("DATABASE_CONNECTION: PASS")
        registry_rows_before = int(
            connection.execute(text("SELECT COUNT(*) FROM v2_evidence_registry")).scalar_one()
        )
    print("REGISTRY_ROWS_BEFORE:", registry_rows_before)

    # Unique positive workspace namespace avoids collisions with actual staging
    # workspaces. The existing registry schema deliberately stores workspace_id
    # as an integer without a database FK; this record is temporary and test-only.
    workspace_id = 1_900_000_000 + (uuid4().int % 90_000_000)
    account_id = f"IEC_STAGING_SYNTHETIC_ACCOUNT_{uuid4().hex[:12]}"
    profile_id = f"iec-staging-synthetic-profile-{uuid4().hex}"
    source_node_id = f"iec-staging-synthetic-source-{uuid4().hex}"
    psc_id = f"iec-staging-synthetic-psc-{uuid4().hex}"
    connection_id = f"iec-staging-synthetic-connection-{uuid4().hex}"
    grant_id = f"iec-staging-synthetic-grant-{uuid4().hex}"
    capability_id = f"iec-staging-synthetic-capability-{uuid4().hex}"
    request_id = f"iec-staging-uea-request-{uuid4().hex}"
    now = datetime.now(timezone.utc)
    event_time = now - timedelta(minutes=2)
    deal_id = f"IEC_STAGING_TEST_ONLY_{uuid4().hex}"

    db = SessionLocal()
    try:
        workspace_collision_count = db.query(func.count(EvidenceRegistryModel.canonical_evidence_id)).filter(
            EvidenceRegistryModel.workspace_id == workspace_id
        ).scalar()
        if workspace_collision_count:
            fail("SYNTHETIC_WORKSPACE_NAMESPACE_COLLISION")
    finally:
        db.close()

    package = DesktopEvidencePackage(
        terminal=TerminalEvidence(
            identity=EvidenceIdentity(
                provider_name="Synthetic IEC Test Provider",
                platform_name=PlatformType.MT5,
                platform_version="synthetic-test",
            ),
            terminal_name="IEC staging synthetic terminal",
            session_id=f"iec-stage-session-{uuid4().hex}",
        ),
        account=AccountEvidence(
            broker_account_id=account_id,
            account_name="IEC staging synthetic account",
            account_state=AccountState.DEMO,
            currency="USD",
        ),
        deals=[
            DealEvidence(
                identity=EvidenceIdentity(
                    provider_name="Synthetic IEC Test Provider",
                    platform_name=PlatformType.MT5,
                    account_id=account_id,
                ),
                deal_id=deal_id,
                order_id=f"{deal_id}-ORDER",
                side="BUY",
                deal_type="BUY",
                symbol="EURUSD",
                asset_class="FX",
                quantity=0.01,
                price=1.1000,
                realized_pnl=1.25,
                commission=-0.03,
                swap=0.0,
                fee=0.0,
                deal_time=event_time,
            )
        ],
        connector_name="MetaTrader 5",
        connector_version="IEC_STAGING_SYNTHETIC_PROOF",
    )

    raw_items = DesktopPackageRawEvidenceAdapter().adapt(
        package,
        workspace_id=workspace_id,
        provider_source_context_id=psc_id,
    )
    deal_items = [item for item in raw_items if item.evidence_type == EvidenceType.DEAL]
    if len(deal_items) != 1:
        fail(f"EXPECTED_ONE_DEAL_RAW_RECORD: found {len(deal_items)}")
    evidence = deal_items[0]
    if any(item.evidence_type != EvidenceType.DEAL for item in deal_items):
        fail("NON_DEAL_RECORD_CROSSED_INTO_TEST_PAYLOAD")

    # Mirror the scoped handler's projection: only requested source fields cross
    # the UEA boundary. Preserve timestamp as an explicit UTC ISO string.
    projected_fields = {
        "deal_id": deal_id,
        "deal_time": event_time.isoformat(),
        "symbol": "EURUSD",
        "realized_pnl": 1.25,
        "commission": -0.03,
    }
    evidence.raw_payload = projected_fields
    evidence.metadata.transport.payload_hash = raw_metadata_builder.hash_payload(projected_fields)
    evidence.metadata.transport.evidence_hash = evidence.metadata.transport.payload_hash
    evidence.metadata.transport.payload_size = raw_metadata_builder.payload_size(projected_fields)
    if evidence.metadata.workspace.workspace_id != workspace_id:
        fail("RAW_EVIDENCE_WORKSPACE_MISMATCH")
    if evidence.custom_fields.get("provider_source_context_id") != psc_id:
        fail("RAW_EVIDENCE_PSC_LINEAGE_MISSING")

    time_scope = TimeScope(start=now - timedelta(minutes=10), end=now)
    scope = EvidenceScope(account_ids=(account_id,), instrument_ids=("EURUSD",))
    requirement = EvidenceRequirement(
        requirement_id="iec-staging-deal-proof",
        pillar_refs=(Pillar.TRADING,),
        claim_family="IEC_STAGING_INTEGRATION_TEST",
        evidence_family="TRADING_ACTIVITY",
        record_types=("DEAL",),
        required_fields=("deal_id", "deal_time", "symbol", "realized_pnl"),
        optional_fields=("commission",),
        granularity="transaction",
        evidence_role="SUPPORTING",
        scope=scope,
        time_scope=time_scope,
        source_acquisition_required=True,
    )
    request = EvidenceAcquisitionRequest(
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        purpose=AcquisitionPurpose.CLAIM_EVIDENCE,
        requirements=(requirement,),
        request_id=request_id,
        idempotency_key=f"iec-staging-idem-{uuid4().hex}",
        correlation_id=f"iec-staging-correlation-{uuid4().hex}",
        scope=scope,
        eligible_source_ids=(source_node_id,),
    )
    route = AcquisitionRoute(
        route_id=f"iec-staging-route-{uuid4().hex}",
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        request_id=request_id,
        requirement_id=requirement.requirement_id,
        source_node_id=source_node_id,
        psc_id=psc_id,
        connection_id=connection_id,
        engine_name="desktop_trading_engine",
        adapter_ref="mt5-scoped-deals-v1",
        authorization_grant_ref=grant_id,
        capability_ref=capability_id,
        capability_evidence_basis="TESTED",
        selected_by_policy="IEC_STAGING_TEST_ONLY",
        selection_explanation=("Synthetic test payload; no provider connection was called.",),
        requested_scope={"account_ids": [account_id], "instrument_ids": ["EURUSD"]},
        requested_time_scope=time_scope,
        requested_fields=tuple(projected_fields.keys()),
        requested_record_types=("DEAL",),
    )
    payload = EngineAcquisitionPayload(
        transport_outcome=TransportOutcome.SUCCEEDED,
        availability_state="AVAILABLE",
        requested_scope={"account_ids": [account_id], "instrument_ids": ["EURUSD"]},
        returned_scope={
            "account_ids": [account_id],
            "instrument_ids": ["EURUSD"],
            "record_types": ["DEAL"],
            "record_count": 1,
            "field_names": sorted(projected_fields),
        },
        registration_payload=(evidence,),
        returned_time_scope=TimeScope(start=event_time, end=event_time),
        started_at=now - timedelta(seconds=1),
        completed_at=now,
        metadata={"test_only": True, "source": "synthetic_mt5_deal"},
    )

    persistence = database_evidence_registry_persistence
    created_canonical_id: str | None = None
    original_error: BaseException | None = None

    try:
        registration = UEARegistryRegistrationPort()
        receipt = registration.register(request=request, route=route, payload=payload)
        if receipt.outcome != RegistrationOutcome.REGISTERED:
            fail(f"UEA_REGISTRATION_OUTCOME_NOT_REGISTERED: {receipt.outcome.value}; errors={receipt.errors!r}")
        if len(receipt.registered_evidence_refs) != 1:
            fail(f"EXPECTED_ONE_CANONICAL_RECEIPT: {receipt.registered_evidence_refs!r}")
        if not receipt.uea_synchronization_id:
            fail("UEA_SYNCHRONIZATION_ID_MISSING")

        evidence_hash = evidence.evidence_hash
        row = persistence.get_by_evidence_hash(evidence_hash, workspace_id=workspace_id)
        if row is None:
            fail("DURABLE_REGISTRY_ROW_NOT_READ_BACK")
        created_canonical_id = str(row.canonical_evidence_id)
        if created_canonical_id != receipt.registered_evidence_refs[0]:
            fail("RECEIPT_CANONICAL_ID_DOES_NOT_MATCH_DURABLE_ROW")
        if row.workspace_id != workspace_id or row.evidence_hash != evidence_hash:
            fail("DURABLE_ROW_WORKSPACE_OR_HASH_MISMATCH")
        print("UEA_SYNCHRONIZE_AND_REGISTER: PASS")
        print("DURABLE_REGISTRY_READBACK: PASS")
        print("REGISTRATION_RECEIPT_MATCHES_CANONICAL_ID: PASS")
        print("WORKSPACE_SCOPED_RECEIPT: PASS")
        print("UEA_SYNCHRONIZATION_ID_PRESENT: PASS")

        # Inspect canonical and provenance payloads through the real ORM model.
        db = SessionLocal()
        try:
            stored = db.query(EvidenceRegistryModel).filter(
                EvidenceRegistryModel.workspace_id == workspace_id,
                EvidenceRegistryModel.evidence_hash == evidence_hash,
                EvidenceRegistryModel.canonical_evidence_id == created_canonical_id,
            ).one_or_none()
            if stored is None:
                fail("DURABLE_ORM_ROW_NOT_FOUND")
            if not stored.canonical_payload:
                fail("CANONICAL_PAYLOAD_NOT_PERSISTED")
            if not stored.provenance_payload:
                fail("PROVENANCE_PAYLOAD_NOT_PERSISTED")
            print("CANONICAL_PAYLOAD_PERSISTED: PASS")
            print("PROVENANCE_PAYLOAD_PERSISTED: PASS")
        finally:
            db.close()

        # Replay the exact payload through the registration port. It must resolve
        # to the same canonical evidence, not create a second workspace row.
        replay_receipt = registration.register(request=request, route=route, payload=payload)
        if replay_receipt.outcome != RegistrationOutcome.REGISTERED:
            fail(f"REPLAY_DID_NOT_RESOLVE_TO_REGISTERED_RECEIPT: {replay_receipt.outcome.value}")
        if replay_receipt.registered_evidence_refs != receipt.registered_evidence_refs:
            fail("IDEMPOTENT_REPLAY_RETURNED_DIFFERENT_CANONICAL_IDS")
        db = SessionLocal()
        try:
            replay_count = db.query(func.count(EvidenceRegistryModel.canonical_evidence_id)).filter(
                EvidenceRegistryModel.workspace_id == workspace_id,
                EvidenceRegistryModel.evidence_hash == evidence_hash,
            ).scalar()
            if replay_count != 1:
                fail(f"IDEMPOTENT_REPLAY_ROW_COUNT_NOT_ONE: {replay_count}")
        finally:
            db.close()
        print("IDEMPOTENT_REPLAY_SAME_RECEIPT: PASS")
        print("IDEMPOTENT_REPLAY_NO_DUPLICATE: PASS")

    except BaseException as exc:
        original_error = exc
        raise
    finally:
        # The row is synthetic, staging-only and not real source evidence. Delete
        # only this test's unique workspace/hash/canonical ID; never clean up any
        # pre-existing evidence record.
        if created_canonical_id is not None:
            db = SessionLocal()
            try:
                deleted = db.query(EvidenceRegistryModel).filter(
                    EvidenceRegistryModel.workspace_id == workspace_id,
                    EvidenceRegistryModel.evidence_hash == evidence.evidence_hash,
                    EvidenceRegistryModel.canonical_evidence_id == created_canonical_id,
                    EvidenceRegistryModel.original_deal_id == deal_id,
                ).delete(synchronize_session=False)
                db.commit()
                if deleted != 1 and original_error is None:
                    fail(f"SYNTHETIC_REGISTRY_CLEANUP_UNEXPECTED_ROW_COUNT: {deleted}")
            except Exception:
                db.rollback()
                if original_error is None:
                    raise
            finally:
                db.close()
        elif original_error is not None:
            # The synchronizer may persist before a receipt readback error. Search
            # only this test's unique workspace/hash/deal triple; never delete any
            # unrelated row. This fallback exists only for test cleanup in staging.
            db = SessionLocal()
            try:
                db.query(EvidenceRegistryModel).filter(
                    EvidenceRegistryModel.workspace_id == workspace_id,
                    EvidenceRegistryModel.evidence_hash == evidence.evidence_hash,
                    EvidenceRegistryModel.original_deal_id == deal_id,
                ).delete(synchronize_session=False)
                db.commit()
            except Exception:
                db.rollback()
            finally:
                db.close()

    with engine.connect() as connection:
        registry_rows_after = int(
            connection.execute(text("SELECT COUNT(*) FROM v2_evidence_registry")).scalar_one()
        )
    print("SYNTHETIC_REGISTRY_CLEANUP: PASS")
    print("REGISTRY_ROWS_AFTER:", registry_rows_after)
    print("REGISTRY_UNCHANGED:", registry_rows_before == registry_rows_after)
    if registry_rows_before != registry_rows_after:
        fail("REGISTRY_ROW_COUNT_CHANGED_AFTER_TEST_CLEANUP")
    print("IEC_STAGING_UEA_REGISTRY_PROOF: PASS")
    print("ACQUISITION_SCOPE: Synthetic MT5 DEAL only; no terminal/provider API call.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print("IEC_STAGING_UEA_REGISTRY_PROOF: FAIL", file=sys.stderr)
        print(f"ERROR_TYPE: {type(error).__name__}", file=sys.stderr)
        print(f"ERROR: {error}", file=sys.stderr)
        raise
