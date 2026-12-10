"""Synthetic risk-core loopback integration through the real IEC acquisition path.

This test runs the real institutional HTTP transport/validator, raw-evidence
translator, route planner, authorization facade, checkpoint-aware orchestrator,
UEA registration port, and source-metric Registry adapter. The HTTP endpoint and
Registry persistence/synchronizer are deterministic test doubles; this is not a
live SQL or FastAPI staging acceptance test.
"""
from __future__ import annotations

import json
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any

import pytest

from institutional_evidence_connectivity.contracts.capability import SourceMetricCapability
from institutional_evidence_connectivity.contracts.common import (
    AcquisitionDispatchFamily,
    CapabilityEvidenceBasis,
    HistoryCoverageState,
    MetricPolicy,
    Pillar,
    RegistrationOutcome,
    TransportOutcome,
)
from institutional_evidence_connectivity.contracts.request import EvidenceScope, TimeScope
from institutional_evidence_connectivity.integrations.institutional_api import (
    _allowed_fixture_loopback_ports,
    local_ui_http_api_request_scope,
)
from institutional_evidence_connectivity.integrations.institutional_source_acquisition import (
    InstitutionalSourceAcquisitionHandler,
    INSTITUTIONAL_SOURCE_ADAPTER_REF,
)
from institutional_evidence_connectivity.integrations.institutional_uea_adapter import InstitutionalRawEvidenceAdapter
from institutional_evidence_connectivity.integrations.uea_metric_registry import UEASourceMetricRegistry
from institutional_evidence_connectivity.integrations.uea_registration import UEARegistryRegistrationPort
from institutional_evidence_connectivity.pagination_checkpoint import IECCheckpointSnapshot, IECPageCommit
from institutional_evidence_connectivity.services.acquisition_orchestrator import AcquisitionOrchestrator
from institutional_evidence_connectivity.services.authorization_facade import AuthorizationFacade
from institutional_evidence_connectivity.services.capability_resolver import CapabilityResolver
from institutional_evidence_connectivity.services.engine_dispatch import EngineDispatch
from institutional_evidence_connectivity.services.route_planner import RoutePlanner
from .helpers import NOW, make_capability, make_grant, make_request, make_requirement, make_source
from .test_institutional_checkpoint_orchestration import InMemoryCheckpointRepository

FIXTURE_URL = "http://127.0.0.1:8877"
FIXTURE_PATH = "/api/v1/ttl/acquire"
SOURCE_SNAPSHOT = "risk-snapshot-fixture-20261016"
CURSOR_PAGE_2 = "risk-cursor-page-2"


class MemoryRegistryPersistence:
    """Workspace-scoped Registry test double used by the real IEC registration adapters."""

    def __init__(self, *, fail_metric_source_id: str | None = None) -> None:
        self.by_workspace_hash: dict[tuple[int, str], Any] = {}
        self.by_workspace_canonical: dict[tuple[int, str], dict[str, Any]] = {}
        self.fail_metric_source_id = fail_metric_source_id
        self.write_count = 0

    def store(self, workspace_id: int, evidence: Any) -> None:
        custom = dict(getattr(evidence, "custom_fields", None) or {})
        evidence_type = str(getattr(getattr(evidence, "evidence_type", None), "value", getattr(evidence, "evidence_type", ""))).upper()
        if evidence_type == "SOURCE_METRIC" and custom.get("source_metric_id") == self.fail_metric_source_id:
            return

        if evidence_type == "SOURCE_METRIC":
            native_id = str(custom.get("source_metric_id") or getattr(getattr(evidence, "provider_ids", None), "external_id", "metric"))
            prefix = "metric"
            typed_doc = custom.get("source_metric")
            metadata = {"source_metric": typed_doc} if isinstance(typed_doc, dict) else {}
        else:
            native_id = str(custom.get("institutional_source_record_id") or "unknown-native-record")
            prefix = "raw"
            metadata = {
                key: custom.get(key) for key in (
                    "institutional_source_system_id", "institutional_source_record_id",
                    "institutional_source_record_type", "institutional_source_schema_version",
                    "source_schema_version", "institutional_source_environment",
                    "institutional_source_environment_label", "institutional_profile_id",
                    "source_node_id", "psc_id", "institutional_source_connection_id",
                    "institutional_source_raw_payload", "institutional_source_fields",
                    "institutional_source_scope", "raw_payload_hash", "source_native_payload_hash",
                    "source_native_observed_at", "source_native_effective_at",
                ) if custom.get(key) is not None
            }
        canonical_id = f"registry:{prefix}:{native_id}"
        row = SimpleNamespace(
            workspace_id=workspace_id,
            evidence_hash=str(evidence.evidence_hash),
            canonical_evidence_id=canonical_id,
            evidence_type=evidence_type,
        )
        self.by_workspace_hash[(workspace_id, row.evidence_hash)] = row
        detail = {
            "workspace_id": workspace_id,
            "canonical_evidence_id": canonical_id,
            "evidence_type": evidence_type,
            "evidence_hash": str(evidence.evidence_hash),
            "payload_hash": str(getattr(getattr(getattr(evidence, "metadata", None), "transport", None), "payload_hash", "") or ""),
            "registered_at_utc": "2026-10-16T12:00:00Z",
            "registered_at_timezone": "UTC",
            "provenance_payload": {"marker": "SYNTHETIC_FIXTURE_ONLY"},
            "canonical_payload": {
                "identity": {"canonical_evidence_id": canonical_id},
                "metadata": metadata,
            },
        }
        self.by_workspace_canonical[(workspace_id, canonical_id)] = detail
        self.write_count += 1

    def get_by_evidence_hash(self, evidence_hash: str, *, workspace_id: int):
        return self.by_workspace_hash.get((workspace_id, evidence_hash))

    def get_detail(self, workspace_id: int, canonical_ref: str):
        return self.by_workspace_canonical.get((workspace_id, canonical_ref))


class MemoryUEASynchronizer:
    def __init__(self, persistence: MemoryRegistryPersistence) -> None:
        self.persistence = persistence

    def synchronize_batch(self, evidence_batch):
        for evidence in evidence_batch:
            metadata = getattr(evidence, "metadata", None)
            workspace = getattr(getattr(metadata, "workspace", None), "workspace_id", None)
            if not isinstance(workspace, int) or workspace <= 0:
                # Source metrics and raw records should both be produced with the
                # workspace metadata populated by their respective UEA adapters.
                workspace = 7
            self.persistence.store(workspace, evidence)
        return SimpleNamespace(
            synchronization_id="synthetic-uea-sync",
            errors=(),
            metrics=SimpleNamespace(failed=0),
        )


class RiskCoreFixtureState:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.idempotency_keys: list[str] = []


def _risk_document(request_doc: dict[str, Any], page: int) -> dict[str, Any]:
    observed_at = "2026-10-12T08:30:00Z" if page == 1 else "2026-10-12T08:45:00Z"
    native_id = f"risk-row-{page}"
    next_cursor = CURSOR_PAGE_2 if page == 1 else None
    complete = page == 2
    scope = {"account_id": "acct-1", "portfolio_id": "portfolio-1", "currency": "USD"}
    fields = {
        "portfolio_id": "portfolio-1",
        "observed_at": observed_at,
        "gross_exposure": 125000.0 + (page * 1000.0),
    }
    return {
        "contract": "TTL_INSTITUTIONAL_ACQUISITION_RESULT",
        "version": "1.0",
        "system_id": "risk-core",
        "schema_version": "risk-v1",
        "request_id": request_doc["request_id"],
        "records": [{
            "record_type": "RISK_SNAPSHOT",
            "source_record_id": native_id,
            "observed_at": observed_at,
            "effective_at": observed_at,
            "scope": scope,
            "fields": fields,
            "raw_payload": dict(fields),
        }],
        "source_metrics": [{
            "metric_key": "var_99_1d",
            "source_metric_id": f"var-native-{page}",
            "value": 4200.0 + (page * 100.0),
            "unit": "USD",
            "currency": "USD",
            "period_start": "2026-10-12T08:00:00Z",
            "period_end": observed_at,
            "granularity": "1d",
            "producer": "risk-core",
            "producer_version": "4.2",
            "methodology_name": "Historical simulation",
            "methodology_version": "2",
            "input_basis": "SOURCE_RECORDS",
            "source_input_refs": [{
                "source_system_id": "risk-core",
                "record_type": "RISK_SNAPSHOT",
                "schema_version": "risk-v1",
                "source_record_id": native_id,
                "scope": {"account_id": "acct-1", "portfolio_id": "portfolio-1"},
            }],
            "reported_at": NOW.isoformat().replace("+00:00", "Z"),
            "scope": scope,
            "limitations": [],
        }],
        "coverage": {
            "complete": complete,
            "pagination_complete": complete,
            "expected_record_count": 1,
            "returned_record_count": 1,
            "returned_period_start": "2026-10-12T08:00:00Z",
            "returned_period_end": observed_at,
            "limitations": [],
            "reason_codes": [],
            "source_snapshot_id": SOURCE_SNAPSHOT,
        },
        "next_cursor": next_cursor,
    }


def _server(state: RiskCoreFixtureState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_POST(self):
            if self.path != FIXTURE_PATH:
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            try:
                request_doc = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception:
                self.send_error(400)
                return
            state.requests.append(request_doc)
            state.idempotency_keys.append(self.headers.get("Idempotency-Key", ""))
            cursor = request_doc.get("cursor")
            if cursor is None:
                page = 1
            elif cursor == CURSOR_PAGE_2:
                page = 2
            else:
                self.send_error(400, "unexpected synthetic cursor")
                return
            response = _risk_document(request_doc, page)
            body = json.dumps(response, separators=(",", ":"), allow_nan=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 8877), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def _build_runtime(*, persistence: MemoryRegistryPersistence, checkpoint=None):
    source = make_source(
        "risk-core-node", "psc-risk-core",
        source_category="INSTITUTIONAL_RISK",
        connection_id="risk-core-connection",
        metadata={"institutional_source_environment": "TEST"},
    )
    scope = EvidenceScope(account_ids=("acct-1",), portfolio_ids=("portfolio-1",))
    requirement = make_requirement(
        requirement_id="risk-snapshot-plus-var",
        pillar_refs=(Pillar.RISK,),
        claim_family="RISK_CONTROLS",
        evidence_family="RISK",
        record_types=("RISK_SNAPSHOT",),
        required_fields=("portfolio_id", "gross_exposure"),
        optional_fields=("observed_at",),
        granularity="1d",
        scope=scope,
        time_scope=TimeScope(start=NOW - timedelta(days=30), end=NOW),
        source_metric_policy=MetricPolicy.RAW_AND_SOURCE_METRIC,
        accepted_source_metric_keys=("var_99_1d",),
    )
    request = make_request(
        requirement,
        request_id="risk-core-e2e-request",
        idempotency_key="risk-core-e2e-idem",
        correlation_id="risk-core-e2e-correlation",
        scope=scope,
    )
    grant = make_grant(
        source,
        operations=("READ_EVIDENCE",),
        evidence_families=("RISK",),
        record_types=("RISK_SNAPSHOT",),
        fields=("portfolio_id", "gross_exposure", "observed_at"),
        source_metric_keys=("var_99_1d",),
        authorized_scope={"account_ids": ["acct-1"], "portfolio_ids": ["portfolio-1"]},
        authorized_time_scope=TimeScope(start=NOW - timedelta(days=30), end=NOW + timedelta(days=1)),
    )
    capability = make_capability(
        source,
        evidence_families=("RISK",),
        record_types=("RISK_SNAPSHOT",),
        fields=("portfolio_id", "gross_exposure", "observed_at"),
        granularities=("1d",),
        historical_start=NOW - timedelta(days=30),
        historical_end=NOW,
        history_coverage_state=HistoryCoverageState.BOUNDED,
        source_metrics=(SourceMetricCapability(
            metric_key="var_99_1d", unit="USD",
            history_start=NOW - timedelta(days=30), history_end=NOW,
            history_coverage_state=HistoryCoverageState.BOUNDED,
        ),),
        acquisition_engines=(),
        transport_methods=("HTTPS_JSON_API",),
        authentication_methods=("NONE",),
        license_state="ACTIVE",
        requires_license=False,
        state="AVAILABLE",
        evidence_basis=CapabilityEvidenceBasis.SOURCE_DOCUMENTED,
        metadata={"adapter_ref": INSTITUTIONAL_SOURCE_ADAPTER_REF},
        dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
    )
    plan = RoutePlanner(
        AuthorizationFacade(clock=lambda: NOW),
        CapabilityResolver(clock=lambda: NOW),
        id_factory=lambda: "risk-core-loopback-route",
    ).plan(request=request, sources=(source,), capabilities=(capability,), grants=(grant,))
    assert len(plan.routes) == 1, plan.rejections
    route = plan.routes[0]
    connection = {
        "system_connection_id": route.connection_id,
        "workspace_id": request.workspace_id,
        "institutional_profile_id": request.institutional_profile_id,
        "source_node_id": route.source_node_id,
        "psc_id": route.psc_id,
        "system_key": "risk-core",
        "system_name": "Synthetic Risk Core",
        # Model the persisted connection after a successful health check and
        # capability discovery. The adapter must consume the API-declared system_id
        # pinned by discovery; a local IEC system_key is not a substitute.
        "state": "CAPABILITIES_DISCOVERED",
        "last_test_at": NOW,
        "last_http_status": 200,
        "last_error_code": None,
        "last_discovery_at": NOW,
        "discovered_capabilities_json": {"system_id": "risk-core"},
        "auth_mode": "NONE",
        "credential_reference": None,
        "environment": "TEST",
        "base_url": FIXTURE_URL,
        "acquisition_path": FIXTURE_PATH,
        "expected_schema_version": "risk-v1",
    }
    handler = InstitutionalSourceAcquisitionHandler(
        connection_resolver=lambda workspace_id, profile_id, connection_id: (
            connection if (workspace_id, profile_id, connection_id) == (
                request.workspace_id, request.institutional_profile_id, route.connection_id
            ) else None
        ),
        raw_evidence_adapter=InstitutionalRawEvidenceAdapter(),
        clock=lambda: NOW,
    )
    dispatch = EngineDispatch()
    dispatch.register_institutional_source_adapter(INSTITUTIONAL_SOURCE_ADAPTER_REF, handler)

    sync_factory = lambda: MemoryUEASynchronizer(persistence)
    metric_registry = UEASourceMetricRegistry(
        synchronizer_factory=sync_factory,
        registry_persistence=persistence,
    )
    registration = UEARegistryRegistrationPort(
        synchronizer_factory=sync_factory,
        registry_persistence=persistence,
        source_metric_registry=metric_registry,
    )
    orchestrator = AcquisitionOrchestrator(
        authorization=AuthorizationFacade(clock=lambda: NOW),
        engine_dispatch=dispatch,
        registration_port=registration,
        clock=lambda: NOW,
        checkpoint_repository=checkpoint or InMemoryCheckpointRepository(),
        source_metric_reader=metric_registry,
    )
    return request, source, grant, plan, orchestrator, metric_registry




def test_transport_loopback_exception_is_scoped_to_exact_test_ports(monkeypatch):
    # The direct-adapter regression path must reach the original Risk fixture
    # without a FastAPI request ContextVar, but test-process flags must not add
    # the separate MCC fixture port.
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE", "true")
    monkeypatch.setenv("TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV", "true")
    assert _allowed_fixture_loopback_ports() == frozenset({8877})

    monkeypatch.setenv("TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE", "false")
    assert _allowed_fixture_loopback_ports() == frozenset()

    # Only the local UI request scope may authorize the two exact synthetic
    # ports in development; leaving the scope immediately removes permission.
    monkeypatch.setenv("ENVIRONMENT", "development")
    with local_ui_http_api_request_scope(enabled=True):
        assert _allowed_fixture_loopback_ports() == frozenset({8877, 8878})
    assert _allowed_fixture_loopback_ports() == frozenset()

    # Staging and production never inherit either local exception.
    monkeypatch.setenv("ENVIRONMENT", "production")
    with local_ui_http_api_request_scope(enabled=True):
        assert _allowed_fixture_loopback_ports() == frozenset()


@pytest.fixture
def risk_core_loopback(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE", "true")
    monkeypatch.setenv("TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV", "true")
    state = RiskCoreFixtureState()
    try:
        server, thread = _server(state)
    except OSError as exc:
        pytest.fail(
            "The fixed approved IEC test fixture address 127.0.0.1:8877 is unavailable; "
            "stop other fixture/staging processes before running this test. "
            f"({type(exc).__name__})"
        )
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_risk_core_loopback_two_pages_register_raw_and_var_and_replay_without_reacquisition(risk_core_loopback):
    persistence = MemoryRegistryPersistence()
    checkpoint = InMemoryCheckpointRepository()
    request, source, grant, plan, orchestrator, metric_registry = _build_runtime(
        persistence=persistence, checkpoint=checkpoint,
    )

    result = orchestrator.execute(request=request, plan=plan, sources=(source,), grants=(grant,))

    assert result.transport_outcome == TransportOutcome.SUCCEEDED
    assert result.registration_outcome == RegistrationOutcome.REGISTERED
    assert checkpoint.state == "COMPLETED"
    assert checkpoint.pages == 2
    assert checkpoint.records == 2
    assert checkpoint.metrics == 2
    assert result.registered_evidence_refs == (
        "registry:raw:risk-row-1", "registry:raw:risk-row-2",
    )
    assert result.registered_source_metric_refs == (
        "registry:metric:var-native-1", "registry:metric:var-native-2",
    )
    assert result.metadata["claim_sufficiency_evaluated"] is False
    assert CURSOR_PAGE_2 not in repr(result)
    assert len(risk_core_loopback.requests) == 2
    assert [item.get("cursor") for item in risk_core_loopback.requests] == [None, CURSOR_PAGE_2]
    assert len(set(risk_core_loopback.idempotency_keys)) == 2
    assert all(key for key in risk_core_loopback.idempotency_keys)

    # Confirm the typed source metric was canonically linked to the raw record
    # registered in the same page. The real metric Registry implementation reads
    # back through the injected workspace-scoped persistence test double.
    rehydrated = metric_registry.read_source_metrics_by_canonical_refs(
        workspace_id=request.workspace_id,
        canonical_refs=result.registered_source_metric_refs,
    )
    assert len(rehydrated) == 2
    assert rehydrated[0].metric_key == "var_99_1d"
    assert rehydrated[0].producer == "risk-core"
    assert rehydrated[0].source_system_id == "risk-core"
    assert rehydrated[0].input_basis.value == "SOURCE_RECORDS"
    assert rehydrated[0].value == 4300.0
    assert rehydrated[0].input_evidence_refs == ("registry:raw:risk-row-1",)
    assert rehydrated[1].input_evidence_refs == ("registry:raw:risk-row-2",)
    assert rehydrated[0].source_input_refs[0].source_record_id == "risk-row-1"
    assert rehydrated[1].source_input_refs[0].source_record_id == "risk-row-2"
    assert persistence.write_count == 4

    # The same completed request must replay verified canonical references and
    # metric values without another HTTP source request or a duplicate UEA write.
    writes_before_replay = persistence.write_count
    replay = orchestrator.execute(request=request, plan=plan, sources=(source,), grants=(grant,))
    assert len(risk_core_loopback.requests) == 2
    assert persistence.write_count == writes_before_replay
    assert replay.registration_outcome == RegistrationOutcome.REGISTERED
    assert replay.registered_evidence_refs == result.registered_evidence_refs
    assert replay.registered_source_metric_refs == result.registered_source_metric_refs
    route_result = replay.route_results[0]
    assert route_result.metadata["checkpoint_replay_of_completed_request"] is True
    assert route_result.metadata["source_metric_values_rehydrated_from_registry"] == 2
    assert route_result.metadata["raw_evidence_payloads_rehydrated_from_registry"] == 2
    assert "RAW_EVIDENCE_PAYLOADS_NOT_REHYDRATED_FROM_CANONICAL_REGISTRY" not in route_result.limitations
    assert len(route_result.institutional_source_records) == 2
    assert [record.source_system_id for record in route_result.institutional_source_records] == [
        "risk-core", "risk-core",
    ]
    assert [record.record_type for record in route_result.institutional_source_records] == [
        "RISK_SNAPSHOT", "RISK_SNAPSHOT",
    ]
    assert [record.raw_payload["gross_exposure"] for record in route_result.institutional_source_records] == [
        126000.0, 127000.0,
    ]


def test_risk_core_metric_registry_failure_does_not_commit_next_cursor(risk_core_loopback):
    persistence = MemoryRegistryPersistence(fail_metric_source_id="var-native-1")
    checkpoint = InMemoryCheckpointRepository()
    request, source, grant, plan, orchestrator, _metric_registry = _build_runtime(
        persistence=persistence, checkpoint=checkpoint,
    )

    result = orchestrator.execute(request=request, plan=plan, sources=(source,), grants=(grant,))

    assert len(risk_core_loopback.requests) == 1
    assert risk_core_loopback.requests[0].get("cursor") is None
    assert checkpoint.pages == 0
    assert checkpoint.cursor is None
    assert checkpoint.state == "PARTIAL"
    assert result.transport_outcome == TransportOutcome.PARTIAL
    assert result.registration_outcome in {RegistrationOutcome.PARTIAL, RegistrationOutcome.FAILED}
    assert "INSTITUTIONAL_PAGE_REGISTRATION_NOT_DURABLE_OR_INCOMPLETE" in result.route_results[0].limitations
    assert not any(event[0] == "commit" for event in checkpoint.events)
