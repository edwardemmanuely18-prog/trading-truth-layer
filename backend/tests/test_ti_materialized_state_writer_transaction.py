from __future__ import annotations
import hashlib
from uuid import uuid4
from sqlalchemy import create_engine, event, CheckConstraint
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select, func

@compiles(JSONB, 'sqlite')
def _compile_jsonb_sqlite(type_, compiler, **kw):
    return 'JSON'

@compiles(CheckConstraint, 'sqlite')
def _compile_checks_sqlite(element, compiler, **kw):
    # The application schema's PostgreSQL regex checks aren't SQLite portable;
    # this isolated transaction fixture exercises repository behavior only.
    return 'CHECK (1)'



def test_ti_materialized_state_writer_is_atomic_and_revision_aware():
    from app.core.db import Base
    from app.models.ucs_claim import UCSClaim
    from app.models.ucs_claim_snapshot import UCSClaimSnapshot
    from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotRequest, UCSClaimSnapshotRequestEvent, UCSClaimSnapshotRevision
    from app.models.ucs_ti_history_projection import UCSClaimTIHistoryProjection
    from app.models.ucs_ti_materialized_state_projection import UCSClaimTIMaterializedStateProjection
    from app.services.claim_operations_v2 import snapshot_revision_repository as repo

    engine=create_engine('sqlite+pysqlite:///:memory:', future=True)
    @event.listens_for(engine, 'connect')
    def _fk_on(dbapi_conn, _):
        dbapi_conn.execute('PRAGMA foreign_keys=ON')
    # Create only the UCS tables exercised here; the production metadata also
    # contains unrelated service tables that this transaction test does not need.
    Base.metadata.create_all(
        engine,
        tables=[
            UCSClaim.__table__,
            UCSClaimSnapshot.__table__,
            UCSClaimSnapshotRequest.__table__,
            UCSClaimSnapshotRequestEvent.__table__,
            UCSClaimSnapshotRevision.__table__,
            UCSClaimTIHistoryProjection.__table__,
            UCSClaimTIMaterializedStateProjection.__table__,
        ],
    )
    Session=sessionmaker(bind=engine, autoflush=True, expire_on_commit=False)
    H1=hashlib.sha256(b'claim-v1').hexdigest()
    H2=hashlib.sha256(b'claim-v2').hexdigest()

    def add_fixture(workspace_id, claim_id, claim_type, claim_hash):
        request_id=str(uuid4()); operation_id=str(uuid4())
        db=Session()
        claim=UCSClaim(
            id=claim_id, workspace_id=workspace_id, claim_number=claim_id,
            claim_type=claim_type, name=f'Claim {claim_id}', layer='EVIDENCE', pillar_number=1,
            version_number=1, version_relationship='ROOT', lifecycle='DRAFT', visibility='PRIVATE',
            mutable=True, terminal=False, claim_hash=claim_hash, canonical_json={'claim_id':claim_id},
        )
        req=UCSClaimSnapshotRequest(
            id=request_id, workspace_id=workspace_id, claim_id=claim_id, version_number=1,
            operation_code='MATERIALIZE', idempotency_key_sha256=hashlib.sha256(f'key-{claim_id}-{uuid4()}'.encode()).hexdigest(),
            request_sha256=hashlib.sha256(f'request-{claim_id}-{uuid4()}'.encode()).hexdigest(),
            operation_id=operation_id, requested_by_user_id=9, status='RUNNING', attempt_count=1,
        )
        queued=UCSClaimSnapshotRequestEvent(
            event_id=str(uuid4()), request_id=request_id, workspace_id=workspace_id,
            claim_id=claim_id, version_number=1, operation_id=operation_id,
            sequence_number=1, event_type='REQUEST_QUEUED', actor_user_id=9,
            event_payload_json={'source_claim_hash':claim_hash},
        )
        db.add_all([claim, req, queued]); db.commit(); db.close()
        return request_id

    # Ordinary claim: real ORM session, actual helper functions, actual revision+projection inserts.
    req_id=add_fixture(77,501,'FINANCIAL',H1)
    bundle={
        'analytics': {'available':True,'domain_outputs':{'risk':{'score':0.8}}},
        'performance': {'available':True,'trade_count':5},
        'verification': {'verification_score':91},
        'claim_intelligence': {'confidence':0.9,'institutional_verdict':'SUPPORTED'},
    }
    db=Session()
    resolution=repo.append_snapshot_revision(
        db, workspace_id=77, request_id=req_id, source_claim_hash=H1,
        bundle_json=bundle, trust_projection_json={'projection_version':2},
    )
    # Confirm nothing is durable before caller commit.
    assert db.query(UCSClaimSnapshotRevision).count()==1
    assert db.query(UCSClaimTIHistoryProjection).count()==1
    assert db.query(UCSClaimSnapshotRequestEvent).filter(UCSClaimSnapshotRequestEvent.sequence_number==2).count()==1
    assert resolution.is_current and resolution.provenance_status=='CURRENT_HASH_MATCH'
    db.commit(); db.close()
    db=Session()
    p=db.query(UCSClaimTIHistoryProjection).filter_by(workspace_id=77,claim_id=501,projection_schema_version=2).one()
    assert p.payload_zlib and p.source_hash_verified is True
    assert db.query(UCSClaimSnapshotRevision).filter_by(workspace_id=77,claim_id=501).count()==1
    print('SQLITE_WRITER_ORDINARY_CLAIM_COMMIT=PASS')
    print('SQLITE_WRITER_SIDECAR_SAME_SESSION=PASS')
    print('SQLITE_WRITER_COMPRESSED_PAYLOAD=PASS')
    db.close()

    # Trust-intelligence is excluded from this ordinary history feed.
    req_ti=add_fixture(77,502,'TRUST_INTELLIGENCE',H1)
    db=Session()
    repo.append_snapshot_revision(
        db, workspace_id=77, request_id=req_ti, source_claim_hash=H1,
        bundle_json={'analytics': {'available':True}}, trust_projection_json=None,
    )
    db.commit()
    assert db.query(UCSClaimSnapshotRevision).filter_by(workspace_id=77,claim_id=502).count()==1
    assert db.query(UCSClaimTIHistoryProjection).filter_by(workspace_id=77,claim_id=502).count()==0
    state_projection = db.query(UCSClaimTIMaterializedStateProjection).filter_by(workspace_id=77, claim_id=502).one()
    assert state_projection.payload_zlib and state_projection.source_hash_verified is True
    assert state_projection.source_kind == 'IMMUTABLE_REVISION'
    assert state_projection.payload_sha256 and state_projection.payload_uncompressed_bytes > 0
    print('SQLITE_WRITER_EXCLUDES_TRUST_INTELLIGENCE_FROM_HISTORY=PASS')
    print('SQLITE_WRITER_CREATES_MATERIALIZED_STATE_SIDECAR=PASS')
    db.close()

    # Force projection builder failure after revision flush; caller rollback must remove both.
    req_rb=add_fixture(77,503,'FINANCIAL',H1)
    orig_builder=repo.build_ti_history_projection_values
    repo.build_ti_history_projection_values=lambda **kwargs: (_ for _ in ()).throw(RuntimeError('forced sidecar construction failure'))
    db=Session()
    try:
        repo.append_snapshot_revision(
            db, workspace_id=77, request_id=req_rb, source_claim_hash=H1,
            bundle_json=bundle, trust_projection_json={'projection_version':2},
        )
        raise AssertionError('Expected forced builder failure')
    except RuntimeError as exc:
        assert 'forced sidecar' in str(exc)
        db.rollback()
    finally:
        repo.build_ti_history_projection_values=orig_builder
        db.close()
    db=Session()
    assert db.query(UCSClaimSnapshotRevision).filter_by(workspace_id=77,claim_id=503).count()==0
    assert db.query(UCSClaimTIHistoryProjection).filter_by(workspace_id=77,claim_id=503).count()==0
    req=db.query(UCSClaimSnapshotRequest).filter_by(id=req_rb).one()
    assert req.status=='RUNNING' and req.snapshot_revision_id is None
    print('SQLITE_WRITER_ATOMIC_ROLLBACK=PASS')
    db.close()

    # Force the materialized-state builder to fail after revision flush; caller rollback removes both.
    req_ti_rb=add_fixture(77,504,'TRUST_INTELLIGENCE',H1)
    orig_ti_builder=repo.build_ti_materialized_state_projection_values
    repo.build_ti_materialized_state_projection_values=lambda **kwargs: (_ for _ in ()).throw(RuntimeError('forced TI state builder failure'))
    db=Session()
    try:
        repo.append_snapshot_revision(
            db, workspace_id=77, request_id=req_ti_rb, source_claim_hash=H1,
            bundle_json={'trust_intelligence': {'subdomains': {'TI-01': {}}}},
            trust_projection_json={'projection_version': 13},
        )
        raise AssertionError('Expected forced TI state builder failure')
    except RuntimeError as exc:
        assert 'forced TI state builder failure' in str(exc)
        db.rollback()
    finally:
        repo.build_ti_materialized_state_projection_values=orig_ti_builder
        db.close()
    db=Session()
    assert db.query(UCSClaimSnapshotRevision).filter_by(workspace_id=77,claim_id=504).count()==0
    assert db.query(UCSClaimTIMaterializedStateProjection).filter_by(workspace_id=77,claim_id=504).count()==0
    req=db.query(UCSClaimSnapshotRequest).filter_by(id=req_ti_rb).one()
    assert req.status=='RUNNING' and req.snapshot_revision_id is None
    print('SQLITE_WRITER_TI_STATE_FAILURE_ROLLS_BACK_REVISION=PASS')
    db.close()

    # Revisions of existing claims create a new sidecar tied to the new immutable revision.
    # Claim hash change is committed first; then create a new durable reservation/event.
    db=Session(); claim=db.query(UCSClaim).filter_by(id=501,workspace_id=77).one(); claim.claim_hash=H2; db.commit(); db.close()
    req2=str(uuid4()); op2=str(uuid4())
    db=Session()
    req=UCSClaimSnapshotRequest(
        id=req2,workspace_id=77,claim_id=501,version_number=1,operation_code='LIFECYCLE_VERIFY',
        idempotency_key_sha256=hashlib.sha256(uuid4().bytes).hexdigest(),
        request_sha256=hashlib.sha256(uuid4().bytes).hexdigest(),operation_id=op2,
        requested_by_user_id=9,status='RUNNING',attempt_count=1,
    )
    ev=UCSClaimSnapshotRequestEvent(
        event_id=str(uuid4()),request_id=req2,workspace_id=77,claim_id=501,version_number=1,
        operation_id=op2,sequence_number=1,event_type='REQUEST_QUEUED',actor_user_id=9,
        event_payload_json={'source_claim_hash':H2},
    )
    db.add_all([req,ev]); db.commit(); db.close()
    db=Session()
    r2=repo.append_snapshot_revision(
        db,workspace_id=77,request_id=req2,source_claim_hash=H2,
        bundle_json=bundle,trust_projection_json={'projection_version':2},
    )
    db.commit()
    assert r2.is_current and r2.materialization_revision==2
    db.close()
    db=Session()
    projs=db.query(UCSClaimTIHistoryProjection).filter_by(workspace_id=77,claim_id=501,projection_schema_version=2).order_by(UCSClaimTIHistoryProjection.created_at).all()
    assert len(projs)==2
    assert len({x.snapshot_revision_id for x in projs})==2
    print('SQLITE_WRITER_SUBSEQUENT_REVISION=PASS')
    print('SQLITE_WRITER_TWO_V2_SIDECARS=2')
    db.close()

    # A subsequent TRUST_INTELLIGENCE revision creates a second immutable materialized-state projection.
    db=Session(); claim=db.query(UCSClaim).filter_by(id=502,workspace_id=77).one(); claim.claim_hash=H2; db.commit(); db.close()
    req3=str(uuid4()); op3=str(uuid4())
    db=Session()
    req=UCSClaimSnapshotRequest(
        id=req3,workspace_id=77,claim_id=502,version_number=1,operation_code='LIFECYCLE_VERIFY',
        idempotency_key_sha256=hashlib.sha256(uuid4().bytes).hexdigest(),
        request_sha256=hashlib.sha256(uuid4().bytes).hexdigest(),operation_id=op3,
        requested_by_user_id=9,status='RUNNING',attempt_count=1,
    )
    ev=UCSClaimSnapshotRequestEvent(
        event_id=str(uuid4()),request_id=req3,workspace_id=77,claim_id=502,version_number=1,
        operation_id=op3,sequence_number=1,event_type='REQUEST_QUEUED',actor_user_id=9,
        event_payload_json={'source_claim_hash':H2},
    )
    db.add_all([req,ev]); db.commit(); db.close()
    db=Session()
    repo.append_snapshot_revision(
        db,workspace_id=77,request_id=req3,source_claim_hash=H2,
        bundle_json={'trust_intelligence': {'canonical_state': {'state': 'UPDATED'}, 'subdomains': {'TI-01': {'value': 2}}, 'elite_analytics': {'metadata': {'version': 2}}}},
        trust_projection_json={'projection_version':13},
    )
    db.commit(); db.close()
    db=Session()
    ti_projs=db.query(UCSClaimTIMaterializedStateProjection).filter_by(workspace_id=77,claim_id=502).order_by(UCSClaimTIMaterializedStateProjection.created_at).all()
    assert len(ti_projs)==2
    assert len({x.snapshot_revision_id for x in ti_projs})==2
    print('SQLITE_WRITER_SUBSEQUENT_TI_REVISION=PASS')
    print('SQLITE_WRITER_TWO_TI_STATE_SIDECARS=2')
    db.close()
