"""Tests for type-safe source-native metric input lineage resolution."""

from institutional_evidence_connectivity.contracts.metrics import SourceInputReference
from institutional_evidence_connectivity.integrations.uea_registration import (
    _resolve_source_input_reference,
)


def lineage(*, canonical_id, record_type, schema_version="risk-v1", scope=None):
    return {
        "source_native_id": "native-1",
        "source_system_id": "risk-core",
        "source_record_type": record_type,
        "source_schema_version": schema_version,
        "source_scope": scope or {"portfolio_id": "portfolio-1"},
        "canonical_evidence_id": canonical_id,
    }


def typed_ref(**overrides):
    values = {
        "source_system_id": "risk-core",
        "record_type": "RISK_SNAPSHOT",
        "schema_version": "risk-v1",
        "source_record_id": "native-1",
        "scope": {"portfolio_id": "portfolio-1"},
    }
    values.update(overrides)
    return SourceInputReference(**values)


def test_legacy_native_id_resolves_only_when_unique():
    rows = [lineage(canonical_id="canonical-risk", record_type="RISK_SNAPSHOT")]
    assert _resolve_source_input_reference("native-1", rows) == ("canonical-risk", None)


def test_legacy_native_id_is_not_attached_when_type_or_schema_makes_it_ambiguous():
    rows = [
        lineage(canonical_id="canonical-risk", record_type="RISK_SNAPSHOT"),
        lineage(canonical_id="canonical-trade", record_type="TRADE", schema_version="trade-v1"),
    ]
    assert _resolve_source_input_reference("native-1", rows) == (None, "AMBIGUOUS")


def test_typed_reference_matches_full_source_type_schema_and_scope_identity():
    rows = [
        lineage(canonical_id="canonical-trade", record_type="TRADE", schema_version="trade-v1"),
        lineage(canonical_id="canonical-risk", record_type="RISK_SNAPSHOT"),
    ]
    assert _resolve_source_input_reference(typed_ref(), rows) == ("canonical-risk", None)


def test_typed_reference_with_schema_or_scope_mismatch_remains_unresolved():
    rows = [lineage(canonical_id="canonical-risk", record_type="RISK_SNAPSHOT")]
    wrong_schema = typed_ref(schema_version="risk-v2")
    wrong_scope = typed_ref(scope={"portfolio_id": "portfolio-outside"})
    assert _resolve_source_input_reference(wrong_schema, rows) == (None, "UNRESOLVED")
    assert _resolve_source_input_reference(wrong_scope, rows) == (None, "UNRESOLVED")


def test_typed_reference_does_not_cross_source_identity():
    rows = [lineage(canonical_id="canonical-risk", record_type="RISK_SNAPSHOT")]
    assert _resolve_source_input_reference(typed_ref(source_system_id="other-risk-core"), rows) == (None, "UNRESOLVED")


def test_registration_port_resolves_typed_reference_and_keeps_ambiguous_legacy_reference_unlinked():
    """Exercise the real registration bridge with two native record types sharing one ID."""
    from datetime import timedelta
    from types import SimpleNamespace

    from institutional_evidence_connectivity.contracts.common import (
        AcquisitionDispatchFamily,
        MetricInputBasis,
        MetricPolicy,
        RegistrationOutcome,
        TransportOutcome,
    )
    from institutional_evidence_connectivity.contracts.metrics import SourceMetric
    from institutional_evidence_connectivity.contracts.request import EvidenceScope
    from institutional_evidence_connectivity.contracts.route import AcquisitionRoute
    from institutional_evidence_connectivity.integrations.uea_registration import UEARegistryRegistrationPort
    from institutional_evidence_connectivity.services.engine_dispatch import (
        EngineAcquisitionPayload,
        SourceMetricRegistrationReceipt,
    )
    from institutional_evidence_connectivity.tests.helpers import NOW, make_requirement, make_request, make_source

    requirement = make_requirement(
        record_types=("RISK_SNAPSHOT", "TRADE"),
        required_fields=("portfolio_id",),
        optional_fields=(),
        scope=EvidenceScope(portfolio_ids=("portfolio-1",)),
        source_metric_policy=MetricPolicy.RAW_AND_SOURCE_METRIC,
        accepted_source_metric_keys=("var_99_1d",),
    )
    request = make_request(requirement, scope=EvidenceScope(portfolio_ids=("portfolio-1",)))
    source = make_source()
    route = AcquisitionRoute(
        route_id="route-lineage-test",
        workspace_id=7,
        institutional_profile_id="institution-7",
        request_id=request.request_id,
        requirement_id=requirement.requirement_id,
        source_node_id=source.source_node_id,
        psc_id=source.psc_id,
        connection_id="connection-risk-core",
        engine_name=None,
        adapter_ref="institutional-https-json-v1",
        authorization_grant_ref="grant-source-a",
        capability_ref="capability-risk-core",
        capability_evidence_basis="TESTED",
        selected_by_policy="ALL_ELIGIBLE",
        selection_explanation=("typed lineage regression",),
        requested_time_scope=requirement.time_scope,
        requested_fields=("portfolio_id",),
        requested_record_types=("RISK_SNAPSHOT", "TRADE"),
        requested_metric_keys=("var_99_1d",),
        dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
    )

    raw_records = []
    for index, record_type in enumerate(("RISK_SNAPSHOT", "TRADE")):
        raw_records.append(SimpleNamespace(
            evidence_hash=str(index + 1) * 64,
            evidence_type=SimpleNamespace(value="INSTITUTIONAL_SOURCE_RECORD"),
            metadata=SimpleNamespace(workspace=SimpleNamespace(workspace_id=7), account=SimpleNamespace(broker_account_id=None)),
            instrument=SimpleNamespace(symbol=None),
            timing=SimpleNamespace(observed_at=NOW - timedelta(hours=1)),
            raw_payload={"portfolio_id": "portfolio-1"},
            custom_fields={
                "provider_source_context_id": route.psc_id,
                "source_node_id": route.source_node_id,
                "institutional_source_connection_id": route.connection_id,
                "institutional_source_system_id": "risk-core",
                "institutional_source_record_id": "native-1",
                "institutional_source_record_type": record_type,
                "institutional_source_schema_version": "risk-v1",
                "institutional_source_scope": {"portfolio_id": "portfolio-1"},
            },
        ))

    class Persistence:
        def __init__(self):
            self.rows = {}

        def get_by_evidence_hash(self, evidence_hash, *, workspace_id=None):
            return self.rows.get(evidence_hash)

    persistence = Persistence()

    class Synchronizer:
        def synchronize_batch(self, records):
            for index, evidence in enumerate(records):
                persistence.rows[evidence.evidence_hash] = SimpleNamespace(
                    workspace_id=7,
                    evidence_hash=evidence.evidence_hash,
                    canonical_evidence_id=("canonical-risk" if index == 0 else "canonical-trade"),
                )
            return SimpleNamespace(errors=[], metrics=SimpleNamespace(failed=0), synchronization_id="sync-lineage")

    class MetricRegistry:
        def __init__(self):
            self.received_metrics = ()

        def register_source_metrics(self, *, request, route, metrics, registered_evidence_lineage):
            self.received_metrics = tuple(metrics)
            return SourceMetricRegistrationReceipt(
                outcome=RegistrationOutcome.REGISTERED,
                registered_source_metric_refs=("canonical-var",),
                durable_verified=True,
            )

    metric_registry = MetricRegistry()
    port = UEARegistryRegistrationPort(
        synchronizer_factory=Synchronizer,
        registry_persistence=persistence,
        source_metric_registry=metric_registry,
    )
    metric = SourceMetric(
        metric_id="var:portfolio-1",
        metric_key="var_99_1d",
        value=4200.0,
        unit="USD",
        currency="USD",
        period_start=NOW - timedelta(days=1),
        period_end=NOW,
        granularity="1d",
        producer="risk-core",
        producer_version="risk-v1",
        source_metric_id="var-native-1",
        methodology_name="Historical simulation",
        methodology_version="1",
        methodology_reference=None,
        input_basis=MetricInputBasis.SOURCE_RECORDS,
        input_evidence_refs=(),
        reported_at=NOW,
        scope={"portfolio_id": "portfolio-1"},
        source_input_refs=("native-1", typed_ref()),
        source_schema_version="risk-v1",
        source_system_id="risk-core",
    )
    payload = EngineAcquisitionPayload(
        transport_outcome=TransportOutcome.SUCCEEDED,
        availability_state="AVAILABLE",
        requested_scope={"portfolio_ids": ["portfolio-1"]},
        returned_scope={"portfolio_ids": ["portfolio-1"]},
        registration_payload=tuple(raw_records),
        source_metrics=(metric,),
    )

    receipt = port.register(request=request, route=route, payload=payload)
    assert receipt.outcome is RegistrationOutcome.REGISTERED
    registered_metric = metric_registry.received_metrics[0]
    assert registered_metric.input_evidence_refs == ("canonical-risk",)
    assert "SOURCE_INPUT_REFERENCES_NOT_ALL_RESOLVED_IN_CURRENT_ACQUISITION" in registered_metric.limitations
    assert "SOURCE_INPUT_REFERENCES_AMBIGUOUS" in registered_metric.limitations


def test_typed_reference_survives_source_metric_normalization_and_hash_material():
    from institutional_evidence_connectivity.contracts.common import (
        AcquisitionDispatchFamily,
        MetricPolicy,
    )
    from institutional_evidence_connectivity.contracts.request import EvidenceScope
    from institutional_evidence_connectivity.contracts.route import AcquisitionRoute
    from institutional_evidence_connectivity.integrations.institutional_source_acquisition import _parse_source_metric
    from institutional_evidence_connectivity.integrations.institutional_api import validate_acquisition_document
    from institutional_evidence_connectivity.tests.helpers import NOW, make_requirement, make_request, make_source
    from datetime import timedelta

    requirement = make_requirement(
        record_types=("RISK_SNAPSHOT",),
        required_fields=("portfolio_id",),
        optional_fields=(),
        scope=EvidenceScope(portfolio_ids=("portfolio-1",)),
        source_metric_policy=MetricPolicy.RAW_AND_SOURCE_METRIC,
        accepted_source_metric_keys=("var_99_1d",),
    )
    request = make_request(requirement, scope=EvidenceScope(portfolio_ids=("portfolio-1",)))
    source = make_source()
    route = AcquisitionRoute(
        route_id="route-parser-lineage",
        workspace_id=7,
        institutional_profile_id="institution-7",
        request_id=request.request_id,
        requirement_id=requirement.requirement_id,
        source_node_id=source.source_node_id,
        psc_id=source.psc_id,
        connection_id="connection-risk-core",
        engine_name=None,
        adapter_ref="institutional-https-json-v1",
        authorization_grant_ref="grant-source-a",
        capability_ref="capability-risk-core",
        capability_evidence_basis="TESTED",
        selected_by_policy="ALL_ELIGIBLE",
        selection_explanation=("typed metric parser regression",),
        requested_time_scope=requirement.time_scope,
        requested_fields=("portfolio_id",),
        requested_record_types=("RISK_SNAPSHOT",),
        requested_metric_keys=("var_99_1d",),
        dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
    )
    from institutional_evidence_connectivity.tests.test_institutional_api_acquisition_contract import response

    document = response()
    document["source_metrics"][0]["input_evidence_refs"] = []
    document["source_metrics"][0]["metric_definition_id"] = "risk.var.99.1d"
    document["source_metrics"][0]["period_semantics"] = "PERIOD_MAXIMUM"
    document["source_metrics"][0]["quantity_dimension"] = "MONETARY"
    document["source_metrics"][0]["source_input_refs"] = [{
        "source_system_id": "risk-core",
        "record_type": "RISK_SNAPSHOT",
        "schema_version": "risk-v1",
        "source_record_id": "risk-row-1",
        "scope": {"portfolio_id": "portfolio-1"},
    }]
    validated = validate_acquisition_document(
        document,
        expected_system_id="risk-core",
        expected_schema_version="risk-v1",
        expected_request_id="request-1",
        requested_record_types=("RISK_SNAPSHOT",),
        requested_fields=("portfolio_id", "gross_exposure"),
        requested_metric_keys=("var_99_1d",),
        required_fields=("portfolio_id", "gross_exposure"),
    )
    # Validation normalizes internal coverage timestamps without mutating the
    # original provider-shaped response, which may be audited/revalidated later.
    assert isinstance(document["coverage"]["returned_period_start"], str)
    assert isinstance(document["coverage"]["returned_period_end"], str)
    assert "source_native_payload" not in document["source_metrics"][0]
    parsed = _parse_source_metric(
        validated.source_metrics[0],
        workspace_id=7,
        institutional_profile_id="institution-7",
        psc_id=route.psc_id,
        system_key="risk-core",
        system_name="Risk Core",
        route=route,
        requirement=requirement,
    )
    assert isinstance(parsed.source_input_refs[0], SourceInputReference)
    assert parsed.source_input_refs[0].source_record_id == "risk-row-1"
    assert parsed.metric_definition_id == "risk.var.99.1d"
    assert parsed.period_semantics == "PERIOD_MAXIMUM"
    assert parsed.quantity_dimension == "MONETARY"

    # A semantic contract change must produce a distinct immutable observation identity.
    # Use the untouched provider-shaped source object, not the normalized internal object,
    # because source_native_payload is internal-only and must remain rejected on the wire.
    changed_document = dict(document)
    changed_document["source_metrics"] = [dict(document["source_metrics"][0])]
    changed_document["source_metrics"][0]["period_semantics"] = "PERIOD_AVERAGE"
    changed_validated = validate_acquisition_document(
        changed_document,
        expected_system_id="risk-core",
        expected_schema_version="risk-v1",
        expected_request_id="request-1",
        requested_record_types=("RISK_SNAPSHOT",),
        requested_fields=("portfolio_id", "gross_exposure"),
        requested_metric_keys=("var_99_1d",),
        required_fields=("portfolio_id", "gross_exposure"),
    )
    changed = _parse_source_metric(
        changed_validated.source_metrics[0],
        workspace_id=7,
        institutional_profile_id="institution-7",
        psc_id=route.psc_id,
        system_key="risk-core",
        system_name="Risk Core",
        route=route,
        requirement=requirement,
    )
    assert changed.period_semantics == "PERIOD_AVERAGE"
    assert changed.metric_id != parsed.metric_id


def test_unrecognized_source_metric_input_basis_is_preserved_without_dropping_metric():
    """Unknown source-native basis remains reportable but is not semantically guessed."""
    from types import SimpleNamespace

    from institutional_evidence_connectivity.contracts.common import MetricInputBasis, MetricPolicy
    from institutional_evidence_connectivity.contracts.request import EvidenceScope
    from institutional_evidence_connectivity.integrations.institutional_source_acquisition import _parse_source_metric
    from institutional_evidence_connectivity.integrations.institutional_api import validate_acquisition_document
    from institutional_evidence_connectivity.tests.helpers import make_requirement
    from institutional_evidence_connectivity.tests.test_institutional_api_acquisition_contract import response

    original_basis = "VENDOR_PRIVATE_ENGINE_CALCULATION_V7"
    document = response()
    document["source_metrics"][0]["input_basis"] = original_basis
    document["source_metrics"][0]["source_input_refs"] = []
    validated = validate_acquisition_document(
        document,
        expected_system_id="risk-core",
        expected_schema_version="risk-v1",
        expected_request_id="request-1",
        requested_record_types=("RISK_SNAPSHOT",),
        requested_fields=("portfolio_id", "gross_exposure"),
        requested_metric_keys=("var_99_1d",),
        required_fields=("portfolio_id", "gross_exposure"),
    )
    requirement = make_requirement(
        record_types=("RISK_SNAPSHOT",),
        required_fields=("portfolio_id",),
        optional_fields=(),
        scope=EvidenceScope(portfolio_ids=("portfolio-1",)),
        source_metric_policy=MetricPolicy.RAW_AND_SOURCE_METRIC,
        accepted_source_metric_keys=("var_99_1d",),
    )
    parsed = _parse_source_metric(
        validated.source_metrics[0],
        workspace_id=7,
        institutional_profile_id="institution-7",
        psc_id="psc-risk-core",
        system_key="risk-core",
        system_name="Risk Core",
        route=SimpleNamespace(route_id="route-unknown-basis"),
        requirement=requirement,
    )

    assert parsed.metric_key == "var_99_1d"
    assert parsed.value == 4200.0
    assert parsed.input_basis is MetricInputBasis.UNKNOWN
    assert "SOURCE_INPUT_BASIS_UNRECOGNIZED; ORIGINAL_RETAINED_IN_SOURCE_NATIVE_PAYLOAD" in parsed.limitations
    assert parsed.source_native_payload["input_basis"] == original_basis
