"""Unit proofs for per-page checkpoint advancement after canonical registration.

The repository is an in-memory test double. These tests prove orchestration order
and contracts, not live SQL/migration or staging acceptance.
"""
from datetime import timedelta
from types import SimpleNamespace

from institutional_evidence_connectivity.contracts.common import (
    AcquisitionDispatchFamily, CapabilityEvidenceBasis, HistoryCoverageState,
    MetricInputBasis, MetricPolicy, Pillar, RegistrationOutcome, TransportOutcome,
)
from institutional_evidence_connectivity.contracts.metrics import SourceMetric
from institutional_evidence_connectivity.contracts.capability import SourceMetricCapability
from institutional_evidence_connectivity.pagination_checkpoint import (
    IECCheckpointSnapshot, IECPageCommit,
)
from institutional_evidence_connectivity.services.acquisition_orchestrator import AcquisitionOrchestrator
from institutional_evidence_connectivity.services.authorization_facade import AuthorizationFacade
from institutional_evidence_connectivity.services.capability_resolver import CapabilityResolver
from institutional_evidence_connectivity.services.engine_dispatch import (
    EngineAcquisitionPayload, EngineDispatch, EvidenceRegistrationPort,
    InstitutionalAcquisitionPageResult, RegistrationReceipt,
)
from institutional_evidence_connectivity.services.route_planner import RoutePlanner
from .helpers import NOW, make_capability, make_grant, make_request, make_requirement, make_source

ADAPTER_REF = "institutional-https-json-v1"
SNAPSHOT = "risk-snapshot-2026-10-16T12:00:00Z"


class InMemoryCheckpointRepository:
    def __init__(self):
        self.state = "IN_PROGRESS"
        self.cursor = None
        self.pages = 0
        self.records = 0
        self.metrics = 0
        self.bytes = 0
        self.lease_owner = None
        self.lease_expires_at = None
        self.source_snapshot_id = None
        self.registered_evidence_refs = []
        self.registered_source_metric_refs = []
        self.seen_cursors = []
        self.last_error_code = None
        self.events = []
        self.get_calls = 0

    def _snapshot(self, identity):
        return IECCheckpointSnapshot(
            checkpoint_key=identity.checkpoint_key,
            state=self.state,
            page_number_next=self.pages + 1,
            pages_committed=self.pages,
            records_committed=self.records,
            metrics_committed=self.metrics,
            bytes_committed=self.bytes,
            current_cursor=self.cursor,
            source_snapshot_id=self.source_snapshot_id,
            expires_at=NOW + timedelta(days=1),
            lease_expires_at=self.lease_expires_at,
            registered_evidence_refs=tuple(self.registered_evidence_refs),
            registered_source_metric_refs=tuple(self.registered_source_metric_refs),
            last_error_code=self.last_error_code,
        )

    def get(self, identity):
        self.get_calls += 1
        return self._snapshot(identity)

    def start_or_resume(self, identity, *, lease_owner, limits, now):
        self.lease_owner = lease_owner
        self.lease_expires_at = now + timedelta(seconds=limits.lease_seconds)
        self.events.append(("start", self.pages))
        return self._snapshot(identity)

    def assert_page_allowed(self, identity, *, lease_owner, page_number, records_count=0, metrics_count=0, bytes_count=0, limits, now):
        assert lease_owner == self.lease_owner
        assert page_number == self.pages + 1
        assert self.records + records_count <= limits.max_records
        assert self.metrics + metrics_count <= limits.max_metrics
        assert self.bytes + bytes_count <= limits.max_bytes

    def commit_page(self, identity, page: IECPageCommit, *, lease_owner, limits, now):
        assert lease_owner == self.lease_owner
        assert page.page_number == self.pages + 1
        assert page.consumed_cursor == self.cursor
        if self.source_snapshot_id is not None:
            assert page.source_snapshot_id == self.source_snapshot_id
        if page.source_snapshot_id is not None:
            self.source_snapshot_id = page.source_snapshot_id
        if page.next_cursor and page.next_cursor in self.seen_cursors:
            self.state = "FAILED"
            self.cursor = None
            self.lease_owner = None
            self.lease_expires_at = None
            self.last_error_code = "CURSOR_CYCLE_DETECTED"
            self.events.append(("cycle", self.pages + 1))
            raise RuntimeError("synthetic cursor cycle detected")
        if page.next_cursor:
            self.seen_cursors.append(page.next_cursor)
        self.registered_evidence_refs.extend(ref for ref in page.registered_evidence_refs if ref not in self.registered_evidence_refs)
        self.registered_source_metric_refs.extend(ref for ref in page.registered_source_metric_refs if ref not in self.registered_source_metric_refs)
        self.pages += 1
        self.records += page.records_count
        self.metrics += page.metrics_count
        self.bytes += page.bytes_count
        self.cursor = page.next_cursor
        self.events.append(("commit", self.pages))
        if page.next_cursor is None and page.pagination_complete:
            self.state = "COMPLETED"
            self.lease_owner = None
            self.lease_expires_at = None
        else:
            self.state = "IN_PROGRESS" if page.next_cursor else "PARTIAL"
            self.lease_expires_at = now + timedelta(seconds=limits.lease_seconds) if page.next_cursor else None
            if not page.next_cursor:
                self.lease_owner = None
        return self._snapshot(identity)

    def increment_page_retry(self, *args, **kwargs):
        self.events.append(("retry", self.pages))
        return 1

    def release_for_retry(self, identity, *, lease_owner, error_code, now):
        self.events.append(("release", error_code))
        if self.lease_owner == lease_owner:
            self.state = "PARTIAL"
            self.lease_owner = None
            self.lease_expires_at = None


class RegisterEachPage(EvidenceRegistrationPort):
    def __init__(self, events, *, fail_metric_page=None):
        self.events = events
        self.calls = 0
        self.fail_metric_page = fail_metric_page

    def register(self, *, request, route, payload):
        self.calls += 1
        page = int(payload.metadata.get("institutional_page_number", self.calls))
        self.events.append(("register", page))
        evidence_refs = (f"canonical-evidence-page-{page}",)
        if self.fail_metric_page == page and payload.source_metrics:
            return RegistrationReceipt(
                outcome=RegistrationOutcome.PARTIAL,
                registered_evidence_refs=evidence_refs,
                source_metric_registration_outcome=RegistrationOutcome.FAILED,
                errors=({"stage": "SOURCE_METRIC_REGISTRATION", "reason": "SYNTHETIC_METRIC_FAILURE"},),
            )
        metric_refs = (f"canonical-metric-page-{page}",) if payload.source_metrics else ()
        return RegistrationReceipt(
            outcome=RegistrationOutcome.REGISTERED,
            registered_evidence_refs=evidence_refs,
            registered_source_metric_refs=metric_refs,
            source_metric_registration_outcome=(
                RegistrationOutcome.REGISTERED if metric_refs else RegistrationOutcome.NOT_ATTEMPTED
            ),
            source_metric_registration_durable_verified=bool(metric_refs),
        )


def _source_metric(page):
    return SourceMetric(
        metric_id=f"var-metric-{page}",
        metric_key="var_99_1d",
        value=4200.0 + page,
        unit="USD",
        currency="USD",
        period_start=NOW - timedelta(hours=1),
        period_end=NOW,
        granularity="1d",
        producer="risk-core",
        producer_version="4.2",
        source_metric_id=f"var-native-{page}",
        methodology_name="Historical simulation",
        methodology_version="2",
        methodology_reference=None,
        input_basis=MetricInputBasis.SOURCE_RECORDS,
        source_input_refs=(f"risk-row-{page}",),
        reported_at=NOW,
        scope={"account_id": "acct-1"},
        source_schema_version="risk-v1",
        source_system_id="risk-core",
    )


def _fixture(*, checkpoint=None, fail_metric_page=None, cycle_page=None, metric_reader=None, split_metric_input_pages=False, failed_transport_page=None, omit_metric_page=None):
    source = make_source("risk-system", "psc-risk", source_category="INSTITUTIONAL_RISK")
    selected_record_types = ("RISK_POSITION", "RISK_SNAPSHOT") if split_metric_input_pages else ("RISK_SNAPSHOT",)
    selected_fields = (
        ("portfolio_id", "observed_at", "gross_exposure", "instrument_id", "net_exposure")
        if split_metric_input_pages else ("portfolio_id", "observed_at", "gross_exposure")
    )
    requirement_metadata = (
        {"source_metric_input_record_types_by_key": {"var_99_1d": ["RISK_SNAPSHOT"]}}
        if split_metric_input_pages else {}
    )
    requirement = make_requirement(
        requirement_id="risk-with-var",
        pillar_refs=(Pillar.RISK,),
        claim_family="RISK_CONTROLS",
        evidence_family="RISK",
        record_types=selected_record_types,
        required_fields=("portfolio_id", "observed_at", "gross_exposure"),
        optional_fields=(),
        source_metric_policy=MetricPolicy.RAW_AND_SOURCE_METRIC,
        accepted_source_metric_keys=("var_99_1d",),
        metadata=requirement_metadata,
    )
    request = make_request(requirement)
    grant = make_grant(
        source,
        evidence_families=("RISK",),
        record_types=selected_record_types,
        fields=selected_fields,
        source_metric_keys=("var_99_1d",),
    )
    capability = make_capability(
        source,
        dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
        acquisition_engines=(),
        transport_methods=("HTTPS_JSON_API",),
        authentication_methods=("BEARER_ENV_REF",),
        evidence_basis=CapabilityEvidenceBasis.SOURCE_DOCUMENTED,
        evidence_families=("RISK",),
        record_types=selected_record_types,
        fields=selected_fields,
        source_metrics=(SourceMetricCapability(
            metric_key="var_99_1d", unit="USD", history_start=NOW - timedelta(days=30),
            history_end=NOW, history_coverage_state=HistoryCoverageState.BOUNDED,
        ),),
        metadata={"adapter_ref": ADAPTER_REF},
    )
    plan = RoutePlanner(
        AuthorizationFacade(clock=lambda: NOW), CapabilityResolver(clock=lambda: NOW),
        id_factory=lambda: "route-risk-checkpoint",
    ).plan(request=request, sources=(source,), capabilities=(capability,), grants=(grant,))
    assert len(plan.routes) == 1, plan.rejections
    route = plan.routes[0]

    events = []
    dispatch = EngineDispatch()
    def handler(req, selected_route, selected_grant, *, page_context=None):
        assert page_context is not None
        page = page_context.page_number
        events.append(("acquire", page, page_context.cursor))
        if failed_transport_page == page:
            return EngineAcquisitionPayload(
                transport_outcome=TransportOutcome.FAILED,
                availability_state="EXTRACTION_FAILED",
                requested_scope={},
                returned_scope={},
                errors=({"stage": "INSTITUTIONAL_SOURCE_ACQUISITION", "reason": "SOURCE_REQUIRED_FIELD_PROJECTION_INCOMPLETE"},),
                limitations=("INSTITUTIONAL_SOURCE_ACQUISITION_FAILED",),
                started_at=NOW,
                completed_at=NOW,
                metadata={"source_record_count": 0, "institutional_page_number": page},
                institutional_page=None,
            )
        next_cursor = "cursor-page-2" if page == 1 else None
        page_complete = page == 2
        if cycle_page == page:
            next_cursor = page_context.cursor or "cursor-page-2"
            page_complete = False
        record_type = (
            ("RISK_POSITION" if page == 1 else "RISK_SNAPSHOT")
            if split_metric_input_pages else "RISK_SNAPSHOT"
        )
        page_metrics = () if (split_metric_input_pages and page == 1) or omit_metric_page == page else (_source_metric(page),)
        return EngineAcquisitionPayload(
            transport_outcome=TransportOutcome.PARTIAL if next_cursor else TransportOutcome.SUCCEEDED,
            availability_state="AVAILABLE",
            requested_scope={},
            returned_scope={"source_system_id": "risk-core", "schema_version": "risk-v1"},
            registration_payload=(object(),),
            source_metrics=page_metrics,
            started_at=NOW,
            completed_at=NOW,
            metadata={
                "source_record_count": 1,
                "observed_record_types": [record_type],
                "observed_fields": ["gross_exposure", "portfolio_id"],
                "source_schema_version": "risk-v1",
                "institutional_page_number": page,
            },
            institutional_page=InstitutionalAcquisitionPageResult(
                page_number=page,
                consumed_cursor=page_context.cursor,
                next_cursor=next_cursor,
                pagination_complete=page_complete,
                source_snapshot_id=SNAPSHOT,
                response_bytes=512,
            ),
        )
    dispatch.register_institutional_source_adapter(ADAPTER_REF, handler)
    checkpoint = checkpoint or InMemoryCheckpointRepository()
    registry = RegisterEachPage(events, fail_metric_page=fail_metric_page)
    orchestrator = AcquisitionOrchestrator(
        authorization=AuthorizationFacade(clock=lambda: NOW),
        engine_dispatch=dispatch,
        registration_port=registry,
        id_factory=lambda prefix: f"{prefix}-test",
        clock=lambda: NOW,
        checkpoint_repository=checkpoint,
        source_metric_reader=metric_reader,
    )
    result = orchestrator.execute(request=request, plan=plan, sources=(source,), grants=(grant,))
    return result, checkpoint, events, registry


def test_checkpoint_advances_only_after_both_raw_and_metric_registration_per_page():
    result, checkpoint, events, registry = _fixture()
    assert checkpoint.state == "COMPLETED"
    assert checkpoint.get_calls == 0
    assert checkpoint.pages == 2
    assert checkpoint.records == 2
    assert checkpoint.metrics == 2
    assert registry.calls == 2
    assert events == [
        ("acquire", 1, None),
        ("register", 1),
        ("acquire", 2, "cursor-page-2"),
        ("register", 2),
    ]
    assert result.transport_outcome == TransportOutcome.SUCCEEDED
    assert result.registration_outcome == RegistrationOutcome.REGISTERED
    assert result.registered_evidence_refs == (
        "canonical-evidence-page-1", "canonical-evidence-page-2",
    )
    assert result.registered_source_metric_refs == (
        "canonical-metric-page-1", "canonical-metric-page-2",
    )
    metadata = result.route_results[0].metadata
    assert metadata["source_cursor_persisted"] is True
    assert metadata["checkpoint_state"] == "COMPLETED"
    assert metadata["checkpoint_pages_committed_this_run"] == 2
    assert "cursor-page-2" not in repr(metadata)


def test_failed_metric_registration_does_not_advance_the_current_page_cursor():
    result, checkpoint, events, registry = _fixture(fail_metric_page=1)
    assert checkpoint.state == "PARTIAL"
    assert checkpoint.pages == 0
    assert checkpoint.cursor is None
    assert registry.calls == 1
    assert events[:2] == [("acquire", 1, None), ("register", 1)]
    assert not any(event[0] == "commit" for event in checkpoint.events)
    assert result.transport_outcome == TransportOutcome.PARTIAL
    assert result.registration_outcome == RegistrationOutcome.PARTIAL
    assert result.route_results[0].metadata["source_cursor_persisted"] is False
    assert "INSTITUTIONAL_PAGE_REGISTRATION_NOT_DURABLE_OR_INCOMPLETE" in result.route_results[0].limitations


def test_committed_cursor_cycle_refreshes_checkpoint_state_in_result():
    result, checkpoint, events, registry = _fixture(cycle_page=2)
    assert registry.calls == 2
    assert checkpoint.pages == 1
    assert checkpoint.state == "FAILED"
    assert checkpoint.cursor is None
    assert checkpoint.last_error_code == "CURSOR_CYCLE_DETECTED"
    assert checkpoint.get_calls == 1
    route_result = result.route_results[0]
    assert route_result.metadata["checkpoint_state"] == "FAILED"
    assert "CURSOR_CYCLE_DETECTED" in route_result.limitations
    assert "cursor-page-2" not in repr(route_result.metadata)


def test_resume_returns_registry_refs_for_previously_committed_pages():
    first_result, checkpoint, first_events, _first_registry = _fixture(fail_metric_page=2)
    assert first_result.transport_outcome == TransportOutcome.PARTIAL
    assert checkpoint.state == "PARTIAL"
    assert checkpoint.pages == 1
    assert checkpoint.cursor == "cursor-page-2"
    assert checkpoint.registered_evidence_refs == ["canonical-evidence-page-1"]
    assert checkpoint.registered_source_metric_refs == ["canonical-metric-page-1"]

    resumed_result, checkpoint, resumed_events, resumed_registry = _fixture(checkpoint=checkpoint)
    assert checkpoint.state == "COMPLETED"
    assert checkpoint.pages == 2
    assert resumed_registry.calls == 1
    assert resumed_events == [("acquire", 2, "cursor-page-2"), ("register", 2)]
    # Registration can complete while the assembled prior-page payload view is
    # incomplete. Without a Registry reader, transport must remain PARTIAL.
    assert resumed_result.transport_outcome == TransportOutcome.PARTIAL
    assert resumed_result.registration_outcome == RegistrationOutcome.REGISTERED
    assert resumed_result.registered_evidence_refs == (
        "canonical-evidence-page-1", "canonical-evidence-page-2",
    )
    assert resumed_result.registered_source_metric_refs == (
        "canonical-metric-page-1", "canonical-metric-page-2",
    )
    assert resumed_result.route_results[0].metadata["checkpoint_prior_pages_committed"] == 1
    assert resumed_result.route_results[0].metadata["checkpoint_pages_committed_total"] == 2
    assert "PRIOR_PAGE_SOURCE_METRIC_VALUES_NOT_REHYDRATED_FROM_CANONICAL_REGISTRY" in resumed_result.route_results[0].limitations


class FakeCanonicalMetricReader:
    def __init__(self, by_reference, *, fail_raw_read=False):
        self.by_reference = by_reference
        self.fail_raw_read = fail_raw_read
        self.calls = []
        self.verify_calls = []
        self.raw_calls = []

    def read_source_metrics_by_canonical_refs(self, *, workspace_id, canonical_refs):
        self.calls.append((workspace_id, tuple(canonical_refs)))
        assert workspace_id == 7
        return tuple(self.by_reference[ref] for ref in canonical_refs)

    def read_institutional_raw_evidence_by_canonical_refs(self, *, workspace_id, canonical_refs):
        self.raw_calls.append((workspace_id, tuple(canonical_refs)))
        assert workspace_id == 7
        assert all(ref.startswith("canonical-evidence-") for ref in canonical_refs)
        if self.fail_raw_read:
            from institutional_evidence_connectivity.contracts.common import ContractValidationError
            raise ContractValidationError("synthetic raw readback unavailable")
        return tuple(SimpleNamespace(
            canonical_evidence_id=ref,
            workspace_id=workspace_id,
            source_record_id=ref.removeprefix("canonical-evidence-"),
            raw_payload={"resumed_from_registry": True, "native_ref": ref},
        ) for ref in canonical_refs)

    def verify_registered_raw_evidence_refs(self, *, workspace_id, canonical_refs):
        self.verify_calls.append((workspace_id, tuple(canonical_refs)))
        assert workspace_id == 7
        assert all(ref.startswith("canonical-evidence-") for ref in canonical_refs)


def test_resume_rehydrates_prior_metric_values_from_canonical_registry():
    first_result, checkpoint, _first_events, _first_registry = _fixture(fail_metric_page=2)
    assert first_result.transport_outcome == TransportOutcome.PARTIAL
    assert checkpoint.pages == 1

    reader = FakeCanonicalMetricReader({
        "canonical-metric-page-1": _source_metric(1),
    })
    resumed_result, checkpoint, resumed_events, resumed_registry = _fixture(
        checkpoint=checkpoint, metric_reader=reader,
    )

    assert checkpoint.state == "COMPLETED"
    assert resumed_registry.calls == 1
    assert resumed_events == [("acquire", 2, "cursor-page-2"), ("register", 2)]
    route_result = resumed_result.route_results[0]
    assert [metric.value for metric in route_result.source_metrics] == [4201.0, 4202.0]
    assert route_result.metadata["checkpoint_prior_metric_values_rehydrated_count"] == 1
    assert "PRIOR_PAGE_SOURCE_METRIC_VALUES_NOT_REHYDRATED_FROM_CANONICAL_REGISTRY" not in route_result.limitations
    assert reader.calls == [(7, ("canonical-metric-page-1",))]


def test_completed_checkpoint_retry_replays_registry_refs_without_source_or_registration():
    first_result, checkpoint, _first_events, _first_registry = _fixture()
    assert first_result.registration_outcome == RegistrationOutcome.REGISTERED
    assert checkpoint.state == "COMPLETED"
    reader = FakeCanonicalMetricReader({
        "canonical-metric-page-1": _source_metric(1),
        "canonical-metric-page-2": _source_metric(2),
    })

    retry_result, checkpoint, retry_events, retry_registry = _fixture(
        checkpoint=checkpoint, metric_reader=reader,
    )

    assert retry_events == []
    assert retry_registry.calls == 0
    assert retry_result.transport_outcome == TransportOutcome.SUCCEEDED
    assert retry_result.registration_outcome == RegistrationOutcome.REGISTERED
    assert retry_result.registered_evidence_refs == (
        "canonical-evidence-page-1", "canonical-evidence-page-2",
    )
    assert retry_result.registered_source_metric_refs == (
        "canonical-metric-page-1", "canonical-metric-page-2",
    )
    route_result = retry_result.route_results[0]
    assert route_result.metadata["checkpoint_replay_of_completed_request"] is True
    assert route_result.metadata["source_metric_values_rehydrated_from_registry"] == 2
    assert [metric.value for metric in route_result.source_metrics] == [4201.0, 4202.0]
    assert "RAW_EVIDENCE_PAYLOADS_NOT_REHYDRATED_FROM_CANONICAL_REGISTRY" not in route_result.limitations
    assert route_result.metadata["raw_evidence_payloads_rehydrated_from_registry"] == 2
    assert len(route_result.institutional_source_records) == 2
    assert [record.raw_payload["native_ref"] for record in route_result.institutional_source_records] == [
        "canonical-evidence-page-1", "canonical-evidence-page-2",
    ]
    assert reader.calls == [(7, ("canonical-metric-page-1", "canonical-metric-page-2"))]
    assert reader.raw_calls == [(7, ("canonical-evidence-page-1", "canonical-evidence-page-2"))]
    assert reader.verify_calls == []


def test_resume_does_not_report_succeeded_when_prior_raw_payload_readback_fails():
    first_result, checkpoint, _first_events, _first_registry = _fixture(fail_metric_page=2)
    assert first_result.transport_outcome == TransportOutcome.PARTIAL
    assert checkpoint.pages == 1

    reader = FakeCanonicalMetricReader({
        "canonical-metric-page-1": _source_metric(1),
    }, fail_raw_read=True)
    resumed_result, checkpoint, _events, _registry = _fixture(
        checkpoint=checkpoint, metric_reader=reader,
    )

    assert checkpoint.state == "COMPLETED"
    assert resumed_result.transport_outcome == TransportOutcome.PARTIAL
    route_result = resumed_result.route_results[0]
    assert "PRIOR_PAGE_RAW_EVIDENCE_PAYLOADS_NOT_REHYDRATED_FROM_CANONICAL_REGISTRY" in route_result.limitations
    assert route_result.metadata["checkpoint_state"] == "COMPLETED"


def test_source_native_page_without_its_metric_commits_and_later_metric_page_completes():
    result, checkpoint, events, registry = _fixture(split_metric_input_pages=True)
    assert checkpoint.state == "COMPLETED"
    assert checkpoint.pages == 2
    assert checkpoint.records == 2
    assert checkpoint.metrics == 1
    assert registry.calls == 2
    assert events == [
        ("acquire", 1, None),
        ("register", 1),
        ("acquire", 2, "cursor-page-2"),
        ("register", 2),
    ]
    assert result.transport_outcome == TransportOutcome.SUCCEEDED
    assert result.registration_outcome == RegistrationOutcome.REGISTERED
    assert result.registered_evidence_refs == (
        "canonical-evidence-page-1", "canonical-evidence-page-2",
    )
    assert result.registered_source_metric_refs == ("canonical-metric-page-2",)
    metadata = result.route_results[0].metadata
    assert metadata["checkpoint_state"] == "COMPLETED"
    assert metadata["source_record_count_returned"] == 2
    assert metadata["source_record_count_committed"] == 2
    assert metadata["source_metric_count_returned"] == 1
    assert metadata["source_metric_count_committed"] == 1


def test_terminal_source_native_page_does_not_complete_when_applicable_metric_is_missing():
    result, checkpoint, events, registry = _fixture(
        split_metric_input_pages=True, omit_metric_page=2,
    )
    assert checkpoint.state == "PARTIAL"
    assert checkpoint.pages == 1
    assert checkpoint.cursor == "cursor-page-2"
    assert registry.calls == 2
    assert result.transport_outcome == TransportOutcome.PARTIAL
    assert result.registration_outcome == RegistrationOutcome.PARTIAL
    assert "REQUIRED_SOURCE_METRIC_KEYS_NOT_RETURNED" in result.route_results[0].limitations
    metadata = result.route_results[0].metadata
    assert metadata["source_record_count_returned"] == 2
    assert metadata["source_record_count_committed"] == 1


def test_transport_error_is_preserved_instead_of_being_misreported_as_invalid_page_receipt():
    result, checkpoint, events, registry = _fixture(failed_transport_page=1)
    assert checkpoint.state == "PARTIAL"
    assert checkpoint.pages == 0
    assert registry.calls == 0
    route_result = result.route_results[0]
    reasons = {str(item.get("reason")) for item in route_result.errors if isinstance(item, dict)}
    assert "SOURCE_REQUIRED_FIELD_PROJECTION_INCOMPLETE" in reasons
    assert "PAGE_RECEIPT_INVALID" not in reasons
    assert "INSTITUTIONAL_PAGE_RECEIPT_MISSING_OR_MISMATCHED" not in route_result.limitations
