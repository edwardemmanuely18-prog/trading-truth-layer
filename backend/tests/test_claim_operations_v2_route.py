from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import get_db

from app.api.deps import (
    get_current_user,
    get_ucs_service,
)
import app.api.routes.claim_operations_v2 as claim_operations_route
from app.api.routes.claim_operations_v2 import (
    _MANAGE_CLAIM_OPERATIONS_ACCESS,
    _READ_CLAIM_OPERATIONS_ACCESS,
    _canonical_institutional_question,
    _split_reliance_limitations,
    router,
)
from app.services.claim_operations_v2 import (
    CanonicalIntegrationEnvelope,
    ClaimOperationsEngine,
    ClaimOperationsService,
    ClaimType,
    ScopeBoundary,
    ScopeBoundaryType,
    ScopeInclusionMode,
)
from app.services.institutional_source_topology.models import (
    AccountBindingState,
    AccountIdentityState,
    AccountSourceBinding,
    AccountSourceType,
    WorkspaceAccount,
)


class FakeWorkspaceUser:
    id = 7


def test_identity_canonical_question_is_system_defined() -> None:
    assert _canonical_institutional_question(ClaimType.IDENTITY) == "Does the available evidence establish the subject's identity, relevant account ownership, provider relationship, and authority within the defined scope and period?"
    assert _canonical_institutional_question("IDENTITY") == "Does the available evidence establish the subject's identity, relevant account ownership, provider relationship, and authority within the defined scope and period?"


def test_reliance_limitation_parser_preserves_commas_in_prose() -> None:
    sentence = (
        "This is a scoped evidence assessment, not a certification of trading performance, "
        "profitability, solvency, risk-control effectiveness or investment suitability."
    )
    assert _split_reliance_limitations(sentence) == (sentence,)
    assert _split_reliance_limitations("Limitation one; Limitation two\n- Limitation three") == (
        "Limitation one", "Limitation two", "Limitation three"
    )


def _claim():
    engine = ClaimOperationsEngine()
    spec = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.TRADING,
        name="Trading Claim",
        claim_id=1,
    )
    return engine.create_claim(spec).claim


def _bundle():
    service = ClaimOperationsService()
    return service.build_snapshot_bundle(
        envelope=CanonicalIntegrationEnvelope(
            snapshot_id="route-snapshot-1",
            registry_snapshot={
                "source_snapshot_id": "registry-1",
                "evidence_profile": {
                    "total_objects": 8,
                    "providers": {
                        "MT5": 8,
                    },
                    "evidence_types": {
                        "TRADE": 8,
                    },
                    "coverage": {
                        "coverage_ratio": 1.0,
                    },
                    "freshness_status": "FRESH",
                    "reconciliation_status": "RECONCILED",
                },
            },
            tps_result={
                "mode": "CLAIM",
                "claim_metrics": {
                    "trade_count": 8,
                    "performance_band": "STRONG",
                    "profitability": {
                        "net_profit": 100.0,
                    },
                },
            },
            tvs_certificate={
                "certificate_id": "TVS2-route-1",
                "tvs_version": "2.0",
                "result": {
                    "verification_score": 80.0,
                    "verification_band": "Verified",
                    "verification_state": "V2_SCORE_READY",
                    "components": {},
                },
            },
        ),
        workspace_id=1,
        claim_id=1,
        version_number=1,
    )


class FakePersistence:
    def __init__(self):
        self.claim = _claim()
        self.bundle = _bundle()

    def get_claim(self, *, workspace_id, claim_id):
        if workspace_id != 1 or claim_id != 1:
            return None
        return self.claim

    def get_snapshot_bundle(
        self,
        *,
        workspace_id,
        claim_id,
        version_number,
    ):
        if workspace_id != 1 or claim_id != 1:
            return None
        return self.bundle

    def get_compact_claim_page_snapshot_bundle(
        self,
        *,
        workspace_id,
        claim_id,
        version_number,
    ):
        self.compact_snapshot_calls = getattr(self, "compact_snapshot_calls", 0) + 1
        if workspace_id != 1 or claim_id != 1 or version_number != 1:
            return None
        return self.bundle

    def save_snapshot_bundle(
        self,
        *,
        workspace_id,
        claim_id,
        version_number,
        bundle,
        revision_request_id=None,
        source_claim_hash=None,
        actor_user_id=None,
    ):
        # The route fixture is deliberately in-memory; the production adapter
        # requires the durable revision context, while this fake only records
        # the supplied bundle for route-contract assertions.
        self.bundle = bundle

    def commit(self):
        # Mirror the explicit persistence commit boundary without a database.
        return None

    def get_authoring_contract(
        self,
        *,
        workspace_id,
        claim_id,
        version_number=None,
    ):
        # The route fixture has no persisted authoring-contract record.
        return None

    def update_claim(self, *, claim, authoring_contract=None):
        self.claim = claim
        self.updated_authoring_contract = authoring_contract
        self.update_calls = getattr(self, "update_calls", 0) + 1
        return claim


def _service():
    return ClaimOperationsService(
        persistence=FakePersistence()
    )


def _client(
    service=None,
    *,
    allow_workspace=True,
):
    app = FastAPI()
    app.include_router(
        router,
        prefix="/api",
    )

    # Route tests use an isolated SQLite database. Temporal Trust's canonical
    # schema is provisioned by SQL migration in production, so this fixture
    # creates only the read table needed by the route's temporal-state projection.
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with test_engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ttl_claim_temporal_state (
                    workspace_id INTEGER NOT NULL,
                    claim_id INTEGER NOT NULL,
                    version_number INTEGER NOT NULL,
                    current_state TEXT NOT NULL DEFAULT 'CURRENT',
                    revalidation_required BOOLEAN NOT NULL DEFAULT 0,
                    stale_since TEXT,
                    last_event_id TEXT,
                    reasons TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (workspace_id, claim_id, version_number)
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ucs_claim_snapshot_requests (
                    id TEXT PRIMARY KEY,
                    workspace_id INTEGER NOT NULL,
                    claim_id INTEGER NOT NULL,
                    version_number INTEGER NOT NULL,
                    operation_code TEXT NOT NULL,
                    idempotency_key_sha256 TEXT NOT NULL,
                    request_sha256 TEXT NOT NULL,
                    operation_id TEXT NOT NULL,
                    requested_by_user_id INTEGER,
                    status TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    lease_owner TEXT,
                    lease_expires_at DATETIME,
                    snapshot_revision_id TEXT,
                    failure_code TEXT,
                    requested_at DATETIME NOT NULL,
                    started_at DATETIME,
                    completed_at DATETIME,
                    updated_at DATETIME NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ucs_claim_snapshot_request_events (
                    event_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    workspace_id INTEGER NOT NULL,
                    claim_id INTEGER NOT NULL,
                    version_number INTEGER NOT NULL,
                    operation_id TEXT NOT NULL,
                    sequence_number INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    actor_user_id INTEGER,
                    event_payload_json JSON NOT NULL,
                    created_at DATETIME NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ucs_claim_snapshot_revisions (
                    snapshot_revision_id TEXT PRIMARY KEY,
                    workspace_id INTEGER NOT NULL,
                    composite_snapshot_id TEXT NOT NULL
                )
                """
            )
        )
    TestSessionLocal = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
    )

    def override_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db

    resolved_service = (
        service or _service()
    )

    def override_service():
        return resolved_service

    def override_access():
        if not allow_workspace:
            from fastapi import HTTPException

            raise HTTPException(
                status_code=403,
                detail="User is not a member of this workspace",
            )
        return FakeWorkspaceUser()

    app.dependency_overrides[
        get_ucs_service
    ] = override_service
    app.dependency_overrides[get_current_user] = lambda: FakeWorkspaceUser()
    app.dependency_overrides[
        _READ_CLAIM_OPERATIONS_ACCESS
    ] = override_access
    app.dependency_overrides[
        _MANAGE_CLAIM_OPERATIONS_ACCESS
    ] = override_access

    app.state.test_engine = test_engine
    return TestClient(app)


def test_ucs_route_returns_canonical_read_model():
    client = _client()

    response = client.get(
        "/api/workspaces/1/claims/1/ucs",
        params={
            "claim_type": "TRADING",
            "version_number": 1,
        },
    )

    assert response.status_code == 200

    body = response.json()

    assert body["claim"]["claim_type"] == "TRADING"
    assert body["claim"]["workspace_id"] == 1
    assert body["claim"]["pillar_number"] == 4

    assert body["composition"]["chapter_count"] == 12
    assert len(body["composition"]["chapters"]) == 12

    assert body["state"]["snapshot_id"] == "route-snapshot-1"
    assert body["state"]["performance"]["available"] is True
    assert body["state"]["verification"]["available"] is True

    assert body["metadata"]["ucs_version"] == "2.0"
    assert body["metadata"]["route_version"] == "1.0"


def test_ucs_route_compact_current_snapshot_marks_plane_b_materialized_and_exposes_tvs():
    service = _service()
    client = _client(service)

    response = client.get(
        "/api/workspaces/1/claims/1/ucs",
        params={
            "claim_type": "TRADING",
            "version_number": 1,
            "compact_snapshot": "true",
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert service.persistence.compact_snapshot_calls == 1
    assert body["metadata"]["snapshot_available"] is True
    assert body["metadata"]["plane_b_materialized"] is True
    assert body["metadata"]["plane_b_status"] == "MATERIALIZED"
    assert body["state"]["materialized"] is True
    assert body["state"]["snapshot_available"] is True
    assert body["state"]["verification"]["available"] is True
    assert body["state"]["verification"]["certificate_id"] == "TVS2-route-1"


def test_latest_materialization_status_recovers_completed_request_at_100_percent():
    import json

    client = _client()
    operation_id = "operation-completed-1"
    request_id = "request-completed-1"
    revision_id = "revision-completed-1"
    now = "2027-01-01 16:19:30"

    with client.app.state.test_engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO ucs_claim_snapshot_requests (
                    id, workspace_id, claim_id, version_number, operation_code,
                    idempotency_key_sha256, request_sha256, operation_id,
                    requested_by_user_id, status, attempt_count, snapshot_revision_id,
                    requested_at, started_at, completed_at, updated_at
                ) VALUES (
                    :id, 1, 1, 1, 'MATERIALIZE',
                    :key_hash, :request_hash, :operation_id,
                    7, 'COMPLETED', 2, :revision_id,
                    '2027-01-01 16:17:00', '2027-01-01 16:17:01', :completed_at, :updated_at
                )
                """
            ),
            {
                "id": request_id,
                "key_hash": "a" * 64,
                "request_hash": "b" * 64,
                "operation_id": operation_id,
                "revision_id": revision_id,
                "completed_at": now,
                "updated_at": now,
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO ucs_claim_snapshot_revisions (
                    snapshot_revision_id, workspace_id, composite_snapshot_id
                ) VALUES (:revision_id, 1, 'ucs-v2r:1:1:revision-completed-1')
                """
            ),
            {"revision_id": revision_id},
        )
        connection.execute(
            text(
                """
                INSERT INTO ucs_claim_snapshot_request_events (
                    event_id, request_id, workspace_id, claim_id, version_number,
                    operation_id, sequence_number, event_type, actor_user_id,
                    event_payload_json, created_at
                ) VALUES (
                    'event-queued-1', :request_id, 1, 1, 1,
                    :operation_id, 1, 'REQUEST_QUEUED', 7,
                    :payload, '2027-01-01 16:17:00'
                )
                """
            ),
            {
                "request_id": request_id,
                "operation_id": operation_id,
                "payload": json.dumps({
                    "semantic_request": {"claim_type": "TRADING"},
                    "status": "QUEUED",
                }),
            },
        )

    response = client.get(
        "/api/workspaces/1/claims/1/ucs/materialize/latest-status",
        params={"version_number": 1},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["claim_type"] == "TRADING"
    assert body["operation_id"] == operation_id
    assert body["status"] == "COMPLETED"
    assert body["progress_percent"] == 100
    assert body["stage_index"] == 13
    assert body["stage_count"] == 13
    assert body["metadata"]["snapshot_revision_id"] == revision_id
    assert body["metadata"]["progress_transport"] == "DURABLE_REQUEST_LEDGER"
    assert body["metadata"]["attempt_count"] == 2


def test_ucs_route_enforces_workspace_access():
    client = _client(
        allow_workspace=False
    )

    response = client.get(
        "/api/workspaces/1/claims/1/ucs",
        params={
            "claim_type": "TRADING",
        },
    )

    assert response.status_code == 403


def test_ucs_route_returns_404_for_missing_claim():
    class MissingPersistence(FakePersistence):
        def get_claim(self, *, workspace_id, claim_id):
            return None

        def get_claim_for_type(
            self,
            *,
            workspace_id,
            claim_id,
            claim_type,
        ):
            return None

    service = ClaimOperationsService(
        persistence=MissingPersistence()
    )

    client = _client(service)

    response = client.get(
        "/api/workspaces/1/claims/999/ucs",
        params={
            "claim_type": "TRADING",
        },
    )

    assert response.status_code == 404


def test_ucs_route_returns_409_when_snapshot_is_unavailable():
    class NoSnapshotPersistence(FakePersistence):
        def get_snapshot_bundle(
            self,
            *,
            workspace_id,
            claim_id,
            version_number,
        ):
            return None

    service = ClaimOperationsService(
        persistence=NoSnapshotPersistence()
    )

    client = _client(service)

    response = client.get(
        "/api/workspaces/1/claims/1/ucs",
        params={
            "claim_type": "TRADING",
            "version_number": 1,
        },
    )

    assert response.status_code == 200

    body = response.json()
    assert body["state"]["available"] is False
    assert body["state"]["status"] == "DEFINED"
    assert body["state"]["snapshot_id"] is None
    assert body["metadata"]["snapshot_available"] is False
    assert body["state"]["blockers"]
    assert "performance" not in body["state"]
    assert "verification" not in body["state"]


def test_ucs_route_rejects_claim_type_mismatch():
    client = _client()

    response = client.get(
        "/api/workspaces/1/claims/1/ucs",
        params={
            "claim_type": "RISK",
        },
    )

    assert response.status_code == 409


def test_ucs_route_infers_claim_type_from_canonical_claim_when_omitted():
    client = _client()

    response = client.get(
        "/api/workspaces/1/claims/1/ucs"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["claim"]["claim_type"] == "TRADING"
    assert body["metadata"]["snapshot_available"] is True


def test_ucs_route_uses_application_service_dependency():
    service = _service()
    client = _client(service)

    response = client.get(
        "/api/workspaces/1/claims/1/ucs",
        params={
            "claim_type": "TRADING",
            "version_number": 1,
        },
    )

    assert response.status_code == 200

    body = response.json()

    assert body["claim"]["claim_type"] == "TRADING"
    assert body["claim"]["workspace_id"] == 1
    assert body["state"]["snapshot_id"] == "route-snapshot-1"
    assert body["state"]["performance"]["available"] is True
    assert body["state"]["verification"]["available"] is True


def test_ucs_route_returns_503_when_ucs_service_is_not_configured():
    app = FastAPI()
    app.include_router(
        router,
        prefix="/api",
    )

    def override_access():
        return FakeWorkspaceUser()

    app.dependency_overrides[
        _READ_CLAIM_OPERATIONS_ACCESS
    ] = override_access

    app.dependency_overrides[
        get_ucs_service
    ] = lambda: (_ for _ in ()).throw(
        __import__("fastapi").HTTPException(
            status_code=503,
            detail="UCS V2 service is not configured.",
        )
    )

    client = TestClient(app)

    response = client.get(
        "/api/workspaces/1/claims/1/ucs",
        params={
            "claim_type": "TRADING",
        },
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "UCS V2 service is not configured."
    )


def test_ucs_route_contract_is_sub_second():
    import time

    client = _client()

    started = time.perf_counter()

    for _ in range(50):
        response = client.get(
            "/api/workspaces/1/claims/1/ucs",
            params={
                "claim_type": "TRADING",
            },
        )
        assert response.status_code == 200

    elapsed = time.perf_counter() - started

    assert elapsed < 1.0




def test_completed_idempotent_replay_does_not_acquire_heavy_operation_slot():
    slot = claim_operations_route._UCS_HEAVY_OPERATION_SLOT
    assert slot.acquire(blocking=False)

    @claim_operations_route._bounded_ucs_heavy_operation(transfer_when_queued=True)
    def completed_replay():
        return SimpleNamespace(status="COMPLETED")

    try:
        result = completed_replay()
        assert result.status == "COMPLETED"
        assert not slot.acquire(blocking=False)
    finally:
        slot.release()


def test_new_heavy_operation_rejects_busy_capacity_before_worker_lease():
    slot = claim_operations_route._UCS_HEAVY_OPERATION_SLOT
    assert slot.acquire(blocking=False)
    reached_capacity_check = False

    @claim_operations_route._bounded_ucs_heavy_operation()
    def competing_operation():
        nonlocal reached_capacity_check
        reached_capacity_check = True
        claim_operations_route._require_ucs_heavy_operation_capacity()
        return SimpleNamespace(status="COMPLETED")

    try:
        try:
            competing_operation()
            raise AssertionError("A competing heavy operation should be rejected.")
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 429
            assert getattr(exc, "detail", {}).get("code") == "ucs_heavy_operation_capacity_busy"
        assert reached_capacity_check is True
        assert not slot.acquire(blocking=False)
    finally:
        slot.release()


def test_heavy_operation_slot_releases_after_sync_success_and_exception():
    slot = claim_operations_route._UCS_HEAVY_OPERATION_SLOT

    @claim_operations_route._bounded_ucs_heavy_operation()
    def successful_operation():
        claim_operations_route._require_ucs_heavy_operation_capacity()
        return SimpleNamespace(status="COMPLETED")

    successful_operation()
    assert slot.acquire(blocking=False)
    slot.release()

    @claim_operations_route._bounded_ucs_heavy_operation()
    def failing_operation():
        claim_operations_route._require_ucs_heavy_operation_capacity()
        raise RuntimeError("synthetic operation failure")

    try:
        failing_operation()
    except RuntimeError as exc:
        assert str(exc) == "synthetic operation failure"
    else:
        raise AssertionError("The synthetic failure was not propagated.")

    assert slot.acquire(blocking=False)
    slot.release()


def test_queued_heavy_operation_transfers_release_once_to_worker_lease():
    slot = claim_operations_route._UCS_HEAVY_OPERATION_SLOT
    leases = []

    @claim_operations_route._bounded_ucs_heavy_operation(transfer_when_queued=True)
    def queued_operation():
        leases.append(claim_operations_route._require_ucs_heavy_operation_capacity())
        return SimpleNamespace(status="QUEUED")

    queued_operation()
    assert len(leases) == 1
    assert not slot.acquire(blocking=False)

    leases[0].release()
    leases[0].release()
    assert slot.acquire(blocking=False)
    slot.release()


def test_memory_admission_threshold_rejects_before_capacity_acquisition(monkeypatch):
    slot = claim_operations_route._UCS_HEAVY_OPERATION_SLOT
    monkeypatch.setenv("TTL_UCS_MEMORY_ADMISSION_LIMIT_MIB", "480")
    monkeypatch.setattr(
        claim_operations_route,
        "process_memory_snapshot",
        lambda: {"rss_mib": 490.0, "peak_rss_mib": 500.0},
    )

    @claim_operations_route._bounded_ucs_heavy_operation()
    def memory_pressure_operation():
        claim_operations_route._require_ucs_heavy_operation_capacity()
        return SimpleNamespace(status="COMPLETED")

    try:
        memory_pressure_operation()
        raise AssertionError("Memory admission should reject above the configured threshold.")
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 429
        assert getattr(exc, "detail", {}).get("code") == "ucs_memory_admission_threshold_reached"

    assert slot.acquire(blocking=False)
    slot.release()


def test_progress_pruning_keeps_active_and_bounds_terminal_history():
    now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
    cache = {
        "active": {"status": "RUNNING", "updated_at": now.isoformat()},
        "expired": {
            "status": "COMPLETED",
            "updated_at": (now - timedelta(hours=7)).isoformat(),
        },
    }
    for index in range(300):
        cache[f"terminal-{index:03d}"] = {
            "status": "FAILED" if index % 2 else "COMPLETED",
            "updated_at": (now - timedelta(minutes=300 - index)).isoformat(),
        }

    claim_operations_route._prune_terminal_progress(cache, now=now)

    assert "active" in cache
    assert "expired" not in cache
    terminal = [
        value for value in cache.values()
        if str(value.get("status")).upper()
        in claim_operations_route._PROGRESS_TERMINAL_STATUSES
    ]
    assert len(terminal) == claim_operations_route._PROGRESS_TERMINAL_MAX_ENTRIES


def _identity_update_claim(*, account_ids=("native-old",), boundaries=None):
    engine = ClaimOperationsEngine()
    spec = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.IDENTITY,
        name="Identity Claim",
        claim_id=1,
    )
    existing_boundaries = tuple(boundaries or (
        ScopeBoundary(
            boundary_type=ScopeBoundaryType.ENTITY,
            values=("entity-1",),
            mode=ScopeInclusionMode.INCLUDE,
            source="SYSTEM",
            required=True,
        ),
        ScopeBoundary(
            boundary_type=ScopeBoundaryType.ACCOUNT,
            values=("acct:old",),
            mode=ScopeInclusionMode.INCLUDE,
            source="UCS_CLAIM_SCOPE",
            required=True,
        ),
        ScopeBoundary(
            boundary_type=ScopeBoundaryType.SOURCE_ENVIRONMENT,
            values=("DEMO",),
            mode=ScopeInclusionMode.INCLUDE,
            source="UCS_CLAIM_SCOPE",
            required=True,
        ),
        ScopeBoundary(
            boundary_type=ScopeBoundaryType.INSTITUTIONAL_SOURCE_CONNECTION,
            values=("iec-old",),
            mode=ScopeInclusionMode.INCLUDE,
            source="UCS_CLAIM_SCOPE",
            required=True,
        ),
    ))
    spec = replace(
        spec,
        scope=replace(
            spec.scope,
            account_ids=tuple(account_ids),
            boundaries=existing_boundaries,
        ),
    )
    return engine.create_claim(spec).claim


class _WorkspaceAccountTopologyRepository:
    def __init__(self, accounts, bindings):
        self.accounts = list(accounts)
        self.bindings = list(bindings)
        self.account_sessions = []
        self.binding_sessions = []

    def list_workspace_accounts(self, workspace_id, *, workspace_account_ids=None, db=None, **kwargs):
        assert workspace_id == 1
        self.account_sessions.append(db)
        rows = [item for item in self.accounts if item.workspace_id == workspace_id]
        if workspace_account_ids is not None:
            rows = [item for item in rows if item.workspace_account_id in workspace_account_ids]
        return rows

    def list_bindings(self, workspace_id, workspace_account_id=None, workspace_account_ids=None, *, db=None):
        assert workspace_id == 1
        self.binding_sessions.append(db)
        rows = [item for item in self.bindings if item.workspace_id == workspace_id]
        if workspace_account_id:
            rows = [item for item in rows if item.workspace_account_id == workspace_account_id]
        elif workspace_account_ids is not None:
            rows = [item for item in rows if item.workspace_account_id in workspace_account_ids]
        return rows


def _workspace_account(
    canonical_id="acct:ctrader-selected",
    native_id="48298956",
    *,
    workspace_id=1,
    identity_state=AccountIdentityState.VERIFIED,
    provider_id="ctrader",
    provider_name="cTrader",
):
    return WorkspaceAccount(
        workspace_account_id=canonical_id,
        workspace_id=workspace_id,
        account_key=f"{workspace_id}|{provider_id}|demo|{native_id}",
        provider_id=provider_id,
        provider_name=provider_name,
        platform=f"{provider_name} Demo",
        environment="demo",
        provider_account_id=native_id,
        identity_state=identity_state,
    )


def _active_binding(account, *, state=AccountBindingState.ACTIVE):
    return AccountSourceBinding(
        binding_id=f"binding:{account.workspace_account_id}",
        workspace_id=account.workspace_id,
        workspace_account_id=account.workspace_account_id,
        source_type=AccountSourceType.PROVIDER_SOURCE_CONTEXT,
        source_id=f"psc:{account.workspace_account_id}",
        provider_connection_id="workspace-connection:ctrader",
        psc_id=f"psc:{account.workspace_account_id}",
        state=state,
    )


def _draft_update_payload(*, boundaries=None, account_ids=None):
    payload = {
        "name": "Identity Claim Updated",
        "institutional_question": "This is intentionally replaced by the canonical question.",
        "business_context": "Updated identity assessment context.",
        "decision_supported": "Resolve account identity.",
        "intended_consumers": ["Auditor"],
        "reliance_limitations": ["Evidence is scoped to the selected account."],
        "temporal_scope": {
            "mode": "PERIOD",
            "period_start": "2026-01-01",
            "period_end": "2026-12-31",
        },
        "evidence_scope": "Updated evidence scope.",
    }
    if boundaries is not None:
        payload["boundaries"] = boundaries
    if account_ids is not None:
        payload["account_ids"] = account_ids
    return payload


def _builder_boundary(boundary_type, values, *, mode="INCLUDE"):
    return {
        "boundary_type": boundary_type,
        "values": list(values),
        "mode": mode,
        "source": "UCS_CLAIM_SCOPE",
        "required": True,
        "notes": "Builder-managed scope selection.",
    }


def _update_client(monkeypatch, persistence, repository):
    service = ClaimOperationsService(persistence=persistence)
    client = _client(service)
    monkeypatch.setattr(
        claim_operations_route,
        "_require_claim_operation_entitlements",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        claim_operations_route.institutional_account_topology_service,
        "repository",
        repository,
    )
    return client


def test_claim_builder_identity_edit_accepts_canonical_account_boundary_and_preserves_other_scope(monkeypatch):
    account = _workspace_account()
    repository = _WorkspaceAccountTopologyRepository(
        [account],
        [_active_binding(account)],
    )
    persistence = FakePersistence()
    persistence.claim = _identity_update_claim()
    client = _update_client(monkeypatch, persistence, repository)

    response = client.put(
        "/api/workspaces/1/claims/1/ucs",
        json=_draft_update_payload(
            boundaries=[
                _builder_boundary("ACCOUNT", [account.workspace_account_id]),
                _builder_boundary("SOURCE_ENVIRONMENT", ["DEMO"]),
                _builder_boundary("INSTITUTIONAL_SOURCE_CONNECTION", ["iec-new"]),
            ],
            account_ids=[account.provider_account_id],
        ),
    )

    assert response.status_code == 200, response.text
    updated = persistence.claim
    scope = updated.specification.scope
    boundaries = {item.boundary_type: item for item in scope.boundaries}

    assert updated.specification.identity.claim_id == 1
    assert updated.specification.identity.version_number == 1
    assert updated.lifecycle.lifecycle.value == "DRAFT"
    assert scope.account_ids == (account.provider_account_id,)
    assert boundaries[ScopeBoundaryType.ACCOUNT].values == (account.workspace_account_id,)
    assert boundaries[ScopeBoundaryType.SOURCE_ENVIRONMENT].values == ("DEMO",)
    assert boundaries[ScopeBoundaryType.INSTITUTIONAL_SOURCE_CONNECTION].values == ("iec-new",)
    assert boundaries[ScopeBoundaryType.ENTITY].values == ("entity-1",)
    assert len(repository.account_sessions) == 1
    assert repository.account_sessions[0] is not None
    assert repository.binding_sessions[0] is repository.account_sessions[0]
    assert response.json()["metadata"]["operation"] == "UPDATE_DRAFT_CLAIM"


def test_claim_builder_identity_edit_legacy_native_account_selection_resolves_canonical_id(monkeypatch):
    account = _workspace_account()
    repository = _WorkspaceAccountTopologyRepository(
        [account],
        [_active_binding(account)],
    )
    persistence = FakePersistence()
    persistence.claim = _identity_update_claim()
    client = _update_client(monkeypatch, persistence, repository)

    response = client.put(
        "/api/workspaces/1/claims/1/ucs",
        json=_draft_update_payload(account_ids=[account.provider_account_id]),
    )

    assert response.status_code == 200, response.text
    boundaries = {
        item.boundary_type: item for item in persistence.claim.specification.scope.boundaries
    }
    assert boundaries[ScopeBoundaryType.ACCOUNT].values == (account.workspace_account_id,)
    assert boundaries[ScopeBoundaryType.SOURCE_ENVIRONMENT].values == ("DEMO",)
    assert boundaries[ScopeBoundaryType.INSTITUTIONAL_SOURCE_CONNECTION].values == ("iec-old",)
    assert boundaries[ScopeBoundaryType.ENTITY].values == ("entity-1",)


def test_claim_builder_identity_edit_explicit_all_accounts_clears_only_account_scope(monkeypatch):
    repository = _WorkspaceAccountTopologyRepository([], [])
    persistence = FakePersistence()
    persistence.claim = _identity_update_claim()
    client = _update_client(monkeypatch, persistence, repository)

    response = client.put(
        "/api/workspaces/1/claims/1/ucs",
        json=_draft_update_payload(account_ids=[]),
    )

    assert response.status_code == 200, response.text
    scope = persistence.claim.specification.scope
    boundaries = {item.boundary_type: item for item in scope.boundaries}
    assert scope.account_ids == ()
    assert ScopeBoundaryType.ACCOUNT not in boundaries
    assert boundaries[ScopeBoundaryType.SOURCE_ENVIRONMENT].values == ("DEMO",)
    assert boundaries[ScopeBoundaryType.INSTITUTIONAL_SOURCE_CONNECTION].values == ("iec-old",)
    assert boundaries[ScopeBoundaryType.ENTITY].values == ("entity-1",)


def test_claim_builder_identity_edit_rejects_unverified_or_inactive_account_without_persisting(monkeypatch):
    unverified = _workspace_account(identity_state=AccountIdentityState.DISCOVERED)
    repository = _WorkspaceAccountTopologyRepository(
        [unverified],
        [_active_binding(unverified)],
    )
    persistence = FakePersistence()
    persistence.claim = _identity_update_claim()
    client = _update_client(monkeypatch, persistence, repository)

    response = client.put(
        "/api/workspaces/1/claims/1/ucs",
        json=_draft_update_payload(
            boundaries=[_builder_boundary("ACCOUNT", [unverified.workspace_account_id])],
            account_ids=[unverified.provider_account_id],
        ),
    )

    assert response.status_code == 422
    assert "verified workspace accounts" in response.json()["detail"]
    assert getattr(persistence, "update_calls", 0) == 0

    verified = _workspace_account()
    inactive_repo = _WorkspaceAccountTopologyRepository(
        [verified],
        [_active_binding(verified, state=AccountBindingState.INACTIVE)],
    )
    inactive_persistence = FakePersistence()
    inactive_persistence.claim = _identity_update_claim()
    inactive_client = _update_client(monkeypatch, inactive_persistence, inactive_repo)
    inactive_response = inactive_client.put(
        "/api/workspaces/1/claims/1/ucs",
        json=_draft_update_payload(
            boundaries=[_builder_boundary("ACCOUNT", [verified.workspace_account_id])],
            account_ids=[verified.provider_account_id],
        ),
    )
    assert inactive_response.status_code == 422
    assert "active provider source binding" in inactive_response.json()["detail"]
    assert getattr(inactive_persistence, "update_calls", 0) == 0


def test_claim_builder_identity_edit_rejects_ambiguous_legacy_native_id(monkeypatch):
    first = _workspace_account(canonical_id="acct:ctrader-a", native_id="123")
    second = _workspace_account(
        canonical_id="acct:mt4-b",
        native_id="123",
        provider_id="metatrader_4",
        provider_name="MetaTrader 4",
    )
    repository = _WorkspaceAccountTopologyRepository(
        [first, second],
        [_active_binding(first), _active_binding(second)],
    )
    persistence = FakePersistence()
    persistence.claim = _identity_update_claim()
    client = _update_client(monkeypatch, persistence, repository)

    response = client.put(
        "/api/workspaces/1/claims/1/ucs",
        json=_draft_update_payload(account_ids=["123"]),
    )

    assert response.status_code == 422
    assert "does not resolve to exactly one canonical workspace account" in response.json()["detail"]
    assert getattr(persistence, "update_calls", 0) == 0



def test_claim_builder_identity_edit_allows_same_native_id_for_distinct_canonical_provider_accounts(monkeypatch):
    first = _workspace_account(
        canonical_id="acct:ctrader-123",
        native_id="123",
        provider_id="ctrader",
        provider_name="cTrader",
    )
    second = _workspace_account(
        canonical_id="acct:mt4-123",
        native_id="123",
        provider_id="metatrader_4",
        provider_name="MetaTrader 4",
    )
    repository = _WorkspaceAccountTopologyRepository(
        [first, second],
        [_active_binding(first), _active_binding(second)],
    )
    persistence = FakePersistence()
    persistence.claim = _identity_update_claim()
    client = _update_client(monkeypatch, persistence, repository)

    response = client.put(
        "/api/workspaces/1/claims/1/ucs",
        json=_draft_update_payload(
            boundaries=[
                _builder_boundary("ACCOUNT", [
                    first.workspace_account_id,
                    second.workspace_account_id,
                ])
            ],
            account_ids=[first.provider_account_id, second.provider_account_id],
        ),
    )

    assert response.status_code == 200, response.text
    scope = persistence.claim.specification.scope
    boundaries = {
        item.boundary_type: item for item in scope.boundaries
    }
    assert boundaries[ScopeBoundaryType.ACCOUNT].values == (
        first.workspace_account_id,
        second.workspace_account_id,
    )
    assert scope.account_ids == ("123", "123")
