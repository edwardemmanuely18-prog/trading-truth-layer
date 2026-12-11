from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from app.services.analytics_v2.analytics_context import AnalyticsContext
from app.services.analytics_v2.models import AnalyticsScope
from app.services.currency_v2.registry_adapter import CurrencyEvidenceRegistryAdapter
from app.services.source_native_contract_v2 import MappingRule, SourceNativeMappingCatalog
from app.services.institutional_evidence_connectivity.contracts.metrics import SourceMetric
from app.services.institutional_evidence_connectivity.contracts.source_environment import (
    normalize_source_environment,
)
from app.services.institutional_evidence_connectivity.integrations.institutional_uea_adapter import (
    InstitutionalRawEvidenceAdapter,
)


def test_source_environment_normalizes_aliases_and_retains_unknown_label() -> None:
    assert normalize_source_environment("prod-live") == ("PRODUCTION", "prod-live")
    assert normalize_source_environment("paper trading") == ("DEMO", "paper trading")
    assert normalize_source_environment("quality assurance") == ("TEST", "quality assurance")
    assert normalize_source_environment("QuantLab-Blue") == ("OTHER", "QuantLab-Blue")
    assert normalize_source_environment(None) == ("UNKNOWN", None)


def test_source_metric_carries_canonical_source_environment_separately_from_label() -> None:
    metric = SourceMetric(
        metric_id="metric-1",
        metric_key="var_99_1d",
        value=125000.0,
        unit="USD",
        currency="USD",
        period_start=None,
        period_end=None,
        granularity="DAILY",
        producer="Risk Platform",
        producer_version="4.2",
        source_metric_id="native-var-1",
        methodology_name="Historical VaR",
        methodology_version="2",
        methodology_reference=None,
        source_environment="prod-live",
        source_environment_label="production-eu-1",
    )
    assert metric.source_environment == "PRODUCTION"
    assert metric.source_environment_label == "production-eu-1"


def test_raw_institutional_evidence_persists_environment_and_separates_it_from_generic_environment() -> None:
    now = datetime.now(timezone.utc)
    adapter = InstitutionalRawEvidenceAdapter()
    evidence = adapter.adapt_records(
        records=(
            {
                "record_type": "RISK_SNAPSHOT",
                "source_record_id": "risk-snapshot-001",
                "observed_at": now,
                "effective_at": now,
                "scope": {"portfolio_id": "portfolio-1", "currency": "USD"},
                "fields": {"gross_exposure": 125000.0, "currency": "USD"},
                "raw_payload": {"riskSnapshotId": "risk-snapshot-001", "grossExposure": 125000.0},
            },
        ),
        workspace_id=42,
        institutional_profile_id="institution:test-profile",
        source_node_id="source-node:risk",
        psc_id="psc:risk-prod",
        connection_id="iec-connection:risk-prod",
        source_system_id="RISK_ENGINE_PROD",
        source_schema_version="1.2",
        acquired_at=now,
        source_environment="prod-live",
        source_environment_label="production-eu-1",
    )
    assert len(evidence) == 1
    fields = evidence[0].custom_fields
    assert fields["institutional_source_environment"] == "PRODUCTION"
    assert fields["institutional_source_environment_label"] == "production-eu-1"
    assert fields["institutional_source_environment_classification_version"] == "1.0"
    assert "environment" not in fields or fields["environment"] != "institutional_source"
    assert fields["institutional_source_record_type"] == "RISK_SNAPSHOT"


def test_cns_requires_approved_typed_mapping_for_native_risk_fields() -> None:
    record = {
        "canonical_evidence_id": "canonical-risk-001",
        "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
        "institutional_source_record_type": "RISK_SNAPSHOT",
        "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
        "source_schema_version": "1.2",
        "metadata": {
            "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
            "institutional_source_environment": "PRODUCTION",
            "institutional_source_fields": {"gross_exposure": 125000.0},
            "institutional_source_scope": {"portfolio_id": "portfolio-1", "currency": "EUR"},
        },
    }
    # Without an exact approved field/dimension rule, source-native amounts
    # remain discoverable but are not guessed into the currency pipeline.
    assert CurrencyEvidenceRegistryAdapter().extract_observations([record]) == []
    rule = MappingRule(
        source_adapter_family="INSTITUTIONAL_SOURCE_ADAPTER",
        source_schema_version="1.2",
        native_object_kind="INSTITUTIONAL_SOURCE_RECORD",
        native_key="RISK_SNAPSHOT",
        target_semantic_type="RISK_SNAPSHOT",
        mapping_version="risk-map-1",
        approved=True,
        field_dimensions=(("gross_exposure", "MONETARY"),),
        currency_policy="FX_NORMALIZE",
        domain_views=("CNS", "RISK"),
        claim_types=("RISK",),
    )
    adapter = CurrencyEvidenceRegistryAdapter(
        source_native_mapping_catalog=SourceNativeMappingCatalog(rules=(rule,))
    )
    observations = adapter.extract_observations([record])
    assert len(observations) == 1
    observation = observations[0]
    assert observation["evidence_id"] == "canonical-risk-001"
    assert observation["field"] == "gross_exposure"
    assert observation["currency"] == "EUR"
    assert observation["amount"] == Decimal("125000.0")


def test_cns_extracts_source_metric_value_by_canonical_id_and_declared_currency() -> None:
    adapter = CurrencyEvidenceRegistryAdapter()
    observations = adapter.extract_observations(
        [
            {
                "canonical_evidence_id": "canonical-metric-001",
                "evidence_type": "SOURCE_METRIC",
                "source_metric_key": "var_99_1d",
                "source_metric_value": 250000.0,
                "source_metric_unit": "USD",
                "source_metric_currency": "USD",
                "metadata": {
                    "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                    "institutional_source_environment": "PRODUCTION",
                },
            }
        ]
    )
    assert len(observations) == 1
    observation = observations[0]
    assert observation["evidence_id"] == "canonical-metric-001"
    assert observation["field"] == "source_metric_value"
    assert observation["currency"] == "USD"
    assert observation["amount"] == Decimal("250000.0")


def test_cns_does_not_guess_institutional_metric_currency_from_provider_account_default() -> None:
    adapter = CurrencyEvidenceRegistryAdapter()
    observations = adapter.extract_observations(
        [
            {
                "canonical_evidence_id": "canonical-metric-no-currency",
                "evidence_type": "SOURCE_METRIC",
                "source_metric_key": "var_99_1d",
                "source_metric_value": 250000.0,
                "provider": {"account_currency": "USD"},
                "metadata": {"source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER"},
            }
        ]
    )
    assert observations == []


def test_das_context_preserves_institutional_native_semantics_and_source_metrics() -> None:
    context = AnalyticsContext(
        scope=AnalyticsScope(workspace_id=42, claim_id=7),
        evidence={
            "RISK_SNAPSHOT": ({"id": "risk-1"},),
            "RISK_LIMIT_BREACH": ({"id": "breach-1"},),
            "SOURCE_METRIC": ({"source_metric_key": "var_99_1d"},),
            "INSTITUTIONAL_SOURCE_RECORD": ({"id": "unknown-native-record"},),
        },
        metadata={"institutional_source_environment_context": {"environments": ("PRODUCTION",)}},
    )
    assert len(context.get("risk_snapshots")) == 1
    assert len(context.get("risk_limit_breaches")) == 1
    assert len(context.get("source_metrics")) == 1
    assert len(context.get("institutional_source_records")) == 1
    assert context.metadata["institutional_source_environment_context"]["environments"] == ("PRODUCTION",)


def test_registry_observed_scope_counts_source_environments_and_detects_mixing() -> None:
    from app.services.evidence_registry_v2_service import _build_observed_scope

    scope = _build_observed_scope(
        [
            {
                "canonical_evidence_id": "raw-1",
                "evidence_type": "INSTITUTIONAL_SOURCE_RECORD",
                "metadata": {
                    "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                    "acquisition_type": "INSTITUTIONAL_SOURCE",
                    "evidence_kind": "RAW_EVIDENCE",
                    "institutional_source_environment": "PRODUCTION",
                    "institutional_source_environment_label": "prod-eu-1",
                },
            },
            {
                "canonical_evidence_id": "metric-1",
                "evidence_type": "SOURCE_METRIC",
                "metadata": {
                    "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                    "acquisition_type": "INSTITUTIONAL_SOURCE",
                    "evidence_kind": "SOURCE_METRIC",
                    "institutional_source_environment": "DEMO",
                    "institutional_source_environment_label": "paper",
                },
            },
        ]
    )
    assert scope["institutional_source_environment_counts"] == {"PRODUCTION": 1, "DEMO": 1}
    assert scope["institutional_source_object_count"] == 2
    assert scope["institutional_source_evidence_count"] == 1
    assert scope["institutional_source_raw_evidence_count"] == 1
    assert scope["institutional_source_metric_count"] == 1
    assert scope["mixed_institutional_source_environments"] is True
    assert scope["institutional_source_environment_state"] == "MIXED"


def test_registry_projection_promotes_institutional_fields_without_flattening_raw_payload() -> None:
    from types import SimpleNamespace
    from app.services.evidence_registry_v2_service import _serialize_record

    record = SimpleNamespace(
        canonical_evidence_id="canonical-risk-002",
        evidence_type="INSTITUTIONAL_SOURCE_RECORD",
        workspace_id=42,
        provider_id="RISK_ENGINE_PROD",
        evidence_hash="a" * 64,
        evidence_version=1,
        lifecycle="REGISTERED",
        synchronization_batch="batch-1",
        synchronization_session="session-1",
        registered_at=datetime.now(timezone.utc),
        provider=SimpleNamespace(
            provider_name="Risk Engine",
            provider_platform="INSTITUTIONAL_SOURCE_HTTPS_JSON",
            broker_server=None,
            broker_account_id=None,
            broker_account_name=None,
            account_state="INSTITUTIONAL",
            account_currency="USD",
            original_ticket_id=None,
            original_deal_id=None,
            original_order_id=None,
            original_position_id=None,
            original_execution_id=None,
        ),
        metadata={
            "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
            "acquisition_type": "INSTITUTIONAL_SOURCE",
            "institutional_source_environment": "PRODUCTION",
            "institutional_source_environment_label": "prod-eu-1",
            "institutional_source_record_type": "RISK_SNAPSHOT",
            "institutional_source_fields": {"gross_exposure": 125000.0, "currency": "USD"},
            "institutional_source_raw_payload": {"opaque": "raw-source-payload"},
        },
    )
    serialized = _serialize_record(record)
    assert serialized["institutional_source_environment"] == "PRODUCTION"
    assert serialized["institutional_source_environment_label"] == "prod-eu-1"
    assert serialized["gross_exposure"] == 125000.0
    assert serialized["currency"] == "USD"
    # Raw source data is retained under metadata and not splatted into the record.
    assert "opaque" not in serialized
    assert serialized["metadata"]["institutional_source_raw_payload"] == {"opaque": "raw-source-payload"}


def test_environment_label_changes_do_not_change_raw_observation_identity() -> None:
    now = datetime(2026, 10, 13, 3, 0, tzinfo=timezone.utc)
    record = {
        "record_type": "RISK_SNAPSHOT",
        "source_record_id": "risk-snapshot-stable-001",
        "observed_at": now,
        "effective_at": now,
        "scope": {"portfolio_id": "portfolio-1", "currency": "USD"},
        "fields": {"gross_exposure": 125000.0, "currency": "USD"},
        "raw_payload": {"riskSnapshotId": "risk-snapshot-stable-001", "grossExposure": 125000.0},
    }
    common = {
        "records": (record,),
        "workspace_id": 42,
        "institutional_profile_id": "institution:test-profile",
        "source_node_id": "source-node:risk",
        "psc_id": "psc:risk-prod",
        "connection_id": "iec-connection:risk-prod",
        "source_system_id": "RISK_ENGINE_PROD",
        "source_schema_version": "1.2",
        "acquired_at": now,
    }
    adapter = InstitutionalRawEvidenceAdapter()
    first = adapter.adapt_records(
        **common, source_environment="prod-live", source_environment_label="prod-live"
    )[0]
    second = adapter.adapt_records(
        **common, source_environment="production", source_environment_label="production-eu-1"
    )[0]
    assert first.metadata.transport.evidence_hash == second.metadata.transport.evidence_hash
    assert first.custom_fields["institutional_source_environment"] == "PRODUCTION"
    assert second.custom_fields["institutional_source_environment_label"] == "production-eu-1"


def test_environment_label_changes_do_not_change_source_metric_identity() -> None:
    from app.services.institutional_evidence_connectivity.contracts.common import (
        AcquisitionDispatchFamily,
        MetricInputBasis,
        Pillar,
    )
    from app.services.institutional_evidence_connectivity.contracts.request import EvidenceRequirement
    from app.services.institutional_evidence_connectivity.contracts.route import AcquisitionRoute
    from app.services.institutional_evidence_connectivity.integrations.institutional_source_acquisition import (
        _parse_source_metric,
    )

    now = datetime(2026, 10, 13, 3, 0, tzinfo=timezone.utc)
    route = AcquisitionRoute(
        route_id="route:risk-1",
        workspace_id=42,
        institutional_profile_id="institution:test-profile",
        request_id="request:risk-1",
        requirement_id="risk-var",
        source_node_id="source-node:risk",
        psc_id="psc:risk-prod",
        connection_id="iec-connection:risk-prod",
        engine_name=None,
        adapter_ref="institutional-https-json-v1",
        authorization_grant_ref="grant:risk-read",
        capability_ref="capability:risk-var",
        capability_evidence_basis="TESTED",
        selected_by_policy="EXACT_CAPABILITY_MATCH",
        selection_explanation=("Source supports requested risk metric",),
        dispatch_family=AcquisitionDispatchFamily.INSTITUTIONAL_SOURCE_ADAPTER,
    )
    requirement = EvidenceRequirement(
        requirement_id="risk-var",
        pillar_refs=(Pillar.RISK,),
        claim_family="RISK",
        evidence_family="RISK",
    )
    item = {
        "metric_key": "var_99_1d",
        "source_metric_id": "risk-var-native-001",
        "value": 250000.0,
        "unit": "USD",
        "currency": "USD",
        "input_basis": MetricInputBasis.SOURCE_INTERNAL_CALCULATION.value,
        "reported_at": now,
        "period_start": now,
        "period_end": now,
        "scope": {"portfolio_id": "portfolio-1"},
    }
    common = {
        "item": item,
        "workspace_id": 42,
        "institutional_profile_id": "institution:test-profile",
        "psc_id": "psc:risk-prod",
        "system_key": "RISK_ENGINE_PROD",
        "system_name": "Risk Engine",
        "route": route,
        "requirement": requirement,
        "source_environment": "PRODUCTION",
    }
    first = _parse_source_metric(**common, source_environment_label="prod-live")
    second = _parse_source_metric(**common, source_environment_label="production-eu-1")
    assert first.metric_id == second.metric_id
    assert first.source_environment == second.source_environment == "PRODUCTION"
    assert first.source_environment_label != second.source_environment_label
