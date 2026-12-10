from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.rls_context import set_rls_workspace_context
from app.api.routes import institutional_evidence_connectivity as route


WORKSPACE_ID = 941201
PROFILE_ID = "profile-route-regression"
CONNECTION_ID = "connection-route-regression"


class FakeCapabilities:
    schema_version = "synthetic-schema-1"
    evidence_families = ("TRADING",)
    record_types = ("TRADE_EVENT",)
    fields = ("symbol",)
    source_metrics = ()
    family_capabilities = ()

    def to_dict(self):
        return {
            "contract": "TTL_INSTITUTIONAL_SOURCE_API",
            "version": "1.0",
            "system_id": "remote-api-source-id",
            "schema_version": self.schema_version,
            "evidence_families": list(self.evidence_families),
            "record_types": list(self.record_types),
            "fields": list(self.fields),
            "source_metrics": [],
        }


class StatefulRepository:
    """Test-only persistence double; no application database is used."""

    def __init__(self):
        self.row = SimpleNamespace(
            system_connection_id=CONNECTION_ID,
            workspace_id=WORKSPACE_ID,
            institutional_profile_id=PROFILE_ID,
            lifecycle_status="ACTIVE",
            source_node_id="source-route-regression",
            psc_id="psc-route-regression",
            system_key="synthetic-local-key",
            system_name="Synthetic Route Source",
            vendor_name="TTL Test Fixture",
            source_role="TRADING",
            environment="TEST",
            base_url="http://127.0.0.1:8877",
            health_path="/health",
            capabilities_path="/.well-known/ttl-capabilities",
            auth_mode="NONE",
            credential_reference=None,
            expected_schema_version="synthetic-schema-1",
            declared_source_metric_keys_json=[],
            discovered_capabilities_json={},
            state="DECLARED",
            last_test_at=None,
            last_discovery_at=None,
            last_http_status=None,
            last_error_code=None,
        )
        self.health_requested_states = []

    def get_model(self, workspace_id, profile_id, connection_id):
        if (
            workspace_id != WORKSPACE_ID
            or profile_id != PROFILE_ID
            or connection_id != CONNECTION_ID
        ):
            return None
        return SimpleNamespace(**vars(self.row))

    def update_health(
        self, workspace_id, profile_id, connection_id, *,
        state, tested_at, http_status, error_code
    ):
        self.health_requested_states.append(state)
        self.row.state = state
        self.row.last_test_at = tested_at
        self.row.last_http_status = http_status
        self.row.last_error_code = error_code
        return self._payload()

    def update_discovery(
        self, workspace_id, profile_id, connection_id, *,
        capabilities, schema_version, discovered_at
    ):
        self.row.discovered_capabilities_json = capabilities
        self.row.expected_schema_version = schema_version
        self.row.last_discovery_at = discovered_at
        self.row.state = "CAPABILITIES_DISCOVERED"
        self.row.last_error_code = None
        return self._payload()

    def _payload(self):
        return {
            "system_connection_id": self.row.system_connection_id,
            "state": self.row.state,
            "last_test_at": (
                self.row.last_test_at.isoformat()
                if self.row.last_test_at else None
            ),
            "last_discovery_at": (
                self.row.last_discovery_at.isoformat()
                if self.row.last_discovery_at else None
            ),
            "last_http_status": self.row.last_http_status,
            "last_error_code": self.row.last_error_code,
            "acquisition_enabled": False,
        }


def test_successful_health_discovery_final_health_preserves_readiness(monkeypatch, request):
    repository = StatefulRepository()
    user = SimpleNamespace(id=9412)

    # Isolate authorization, topology, events and PSC lifecycle.
    monkeypatch.setattr(
        route, "institutional_system_repository", repository
    )
    monkeypatch.setattr(
        route, "_authorized_and_release", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        route, "_profile_or_404", lambda *args, **kwargs: SimpleNamespace(lifecycle_status="ACTIVE")
    )
    monkeypatch.setattr(
        route, "_refresh_institutional_source_environment",
        lambda **kwargs: "TEST",
    )
    monkeypatch.setattr(
        route, "_record_event", lambda **kwargs: None
    )
    monkeypatch.setattr(
        route, "check_health",
        lambda *args, **kwargs: {"http_status": 200},
    )
    discovered_expected_ids = []

    def fake_discover_capabilities(*args, **kwargs):
        discovered_expected_ids.append(kwargs.get("system_id"))
        return FakeCapabilities()

    monkeypatch.setattr(
        route, "discover_capabilities", fake_discover_capabilities
    )

    def unavailable_psc(**kwargs):
        raise RuntimeError("Isolated route test: PSC service not used")

    monkeypatch.setattr(
        route.provider_source_context_service, "get", unavailable_psc
    )

    # FastAPI authorization is isolated in this direct-handler test; supply the
    # verified request-session scope that the real route dependencies establish.
    engine = create_engine("sqlite+pysqlite:///:memory:")
    db = Session(bind=engine)
    request.addfinalizer(db.close)
    request.addfinalizer(engine.dispose)
    set_rls_workspace_context(db, user_id=user.id, workspace_id=WORKSPACE_ID)

    # 1. Initial successful health test: DECLARED -> HEALTHY.
    first_test = route.test_institutional_system(
        workspace_id=WORKSPACE_ID,
        profile_id=PROFILE_ID,
        system_connection_id=CONNECTION_ID,
        request=None,
        http_request=None,
        db=db,
        current_user=user,
    )
    assert repository.row.state == "HEALTHY"
    assert first_test["evidence_acquired"] is False
    assert first_test["acquisition_enabled"] is False

    # 2. Discovery: HEALTHY -> CAPABILITIES_DISCOVERED.
    discovery = route.discover_institutional_system_capabilities(
        workspace_id=WORKSPACE_ID,
        profile_id=PROFILE_ID,
        system_connection_id=CONNECTION_ID,
        request=None,
        http_request=None,
        db=db,
        current_user=user,
    )
    assert repository.row.state == "CAPABILITIES_DISCOVERED"
    assert repository.row.last_discovery_at is not None
    assert repository.row.discovered_capabilities_json["system_id"] == "remote-api-source-id"
    assert discovered_expected_ids == [None]
    assert discovery["evidence_acquired"] is False
    assert discovery["acquisition_enabled"] is False

    discovered_at = repository.row.last_discovery_at

    # 3. Final successful health test must retain discovery readiness.
    final_test = route.test_institutional_system(
        workspace_id=WORKSPACE_ID,
        profile_id=PROFILE_ID,
        system_connection_id=CONNECTION_ID,
        request=None,
        http_request=None,
        db=db,
        current_user=user,
    )

    # This asserts the actual argument selected by the route handler.
    assert repository.health_requested_states == [
        "HEALTHY",
        "CAPABILITIES_DISCOVERED",
    ]

    # Re-read as the acquisition route does.
    persisted = repository.get_model(
        WORKSPACE_ID, PROFILE_ID, CONNECTION_ID
    )
    assert persisted.state == "CAPABILITIES_DISCOVERED"
    assert persisted.last_discovery_at == discovered_at
    assert persisted.last_http_status == 200
    assert persisted.last_error_code is None

    # Exact acquisition readiness predicate.
    assert (
        str(persisted.state or "").upper() == "CAPABILITIES_DISCOVERED"
        and persisted.last_discovery_at is not None
    )
    assert final_test["evidence_acquired"] is False
    assert final_test["acquisition_enabled"] is False

    # 4. A later discovery pins/validates the remote API ID, which is intentionally
    # distinct from the IEC-local system_key.
    second_discovery = route.discover_institutional_system_capabilities(
        workspace_id=WORKSPACE_ID,
        profile_id=PROFILE_ID,
        system_connection_id=CONNECTION_ID,
        request=None,
        http_request=None,
        db=db,
        current_user=user,
    )
    assert discovered_expected_ids == [None, "remote-api-source-id"]
    assert second_discovery["capabilities"]["system_id"] == "remote-api-source-id"
    assert second_discovery["evidence_acquired"] is False
    assert second_discovery["acquisition_enabled"] is False
