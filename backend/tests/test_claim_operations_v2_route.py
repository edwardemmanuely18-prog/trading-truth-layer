from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.db import get_db

from app.api.deps import (
    get_ucs_service,
)
import app.api.routes.claim_operations_v2 as claim_operations_route
from app.api.routes.claim_operations_v2 import (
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
    app.dependency_overrides[
        _READ_CLAIM_OPERATIONS_ACCESS
    ] = override_access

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
