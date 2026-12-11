from datetime import datetime, timedelta, timezone

from institutional_evidence_connectivity.contracts.authorization import AuthorizationGrant
from institutional_evidence_connectivity.contracts.capability import CapabilityProfile, SourceMetricCapability
from institutional_evidence_connectivity.contracts.common import (
    AcquisitionPurpose, CapabilityEvidenceBasis, MetricPolicy, Pillar, RouteSelectionMode,
)
from institutional_evidence_connectivity.contracts.request import (
    EvidenceAcquisitionRequest, EvidenceRequirement, EvidenceScope, RoutePolicy, TimeScope,
)
from institutional_evidence_connectivity.contracts.topology import InstitutionalProfile, SourceNode

NOW = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)


def make_requirement(**overrides):
    values = dict(
        requirement_id="trading-records",
        pillar_refs=(Pillar.TRADING,),
        claim_family="TRADING_PERFORMANCE",
        evidence_family="TRADING_ACTIVITY",
        record_types=("TRADE",),
        required_fields=("trade_id", "account_id"),
        optional_fields=("commission",),
        granularity="transaction",
        evidence_role="PRIMARY_SUPPORT",
        scope=EvidenceScope(account_ids=("acct-1",)),
        time_scope=TimeScope(start=NOW - timedelta(days=30), end=NOW),
        minimum_coverage_ratio=1.0,
        minimum_independent_sources=1,
        source_metric_policy=MetricPolicy.RAW_EVIDENCE_REQUIRED,
    )
    values.update(overrides)
    return EvidenceRequirement(**values)


def make_request(requirement=None, **overrides):
    values = dict(
        workspace_id=7,
        institutional_profile_id="institution-7",
        purpose=AcquisitionPurpose.CLAIM_EVIDENCE,
        requirements=(requirement or make_requirement(),),
        request_id="request-001",
        idempotency_key="idem-001",
        correlation_id="corr-001",
        scope=EvidenceScope(account_ids=("acct-1",)),
        eligible_source_ids=(),
        route_policy=RoutePolicy(selection_mode=RouteSelectionMode.ALL_ELIGIBLE),
        allow_partial_results=False,
        created_at=NOW,
    )
    values.update(overrides)
    return EvidenceAcquisitionRequest(**values)


def make_profile():
    return InstitutionalProfile(
        institutional_profile_id="institution-7",
        workspace_id=7,
        legal_name="Example Capital",
        institution_type="FUND",
        jurisdiction="TZ",
        created_at=NOW,
        updated_at=NOW,
    )


def make_source(source_id="source-a", psc_id="psc-a", **overrides):
    values = dict(
        source_node_id=source_id,
        workspace_id=7,
        institutional_profile_id="institution-7",
        psc_id=psc_id,
        source_label=f"Provider {source_id}",
        source_category="TRADING",
        connection_id=f"connection-{source_id}",
        state="ACTIVE",
        created_at=NOW,
        updated_at=NOW,
    )
    values.update(overrides)
    return SourceNode(**values)


def make_capability(source=None, **overrides):
    source = source or make_source()
    values = dict(
        capability_id=f"capability-{source.source_node_id}",
        workspace_id=7,
        institutional_profile_id="institution-7",
        source_node_id=source.source_node_id,
        psc_id=source.psc_id,
        evidence_families=("TRADING_ACTIVITY",),
        record_types=("TRADE",),
        fields=("trade_id", "account_id", "commission"),
        granularities=("transaction",),
        historical_start=NOW - timedelta(days=365),
        historical_end=NOW,
        source_metrics=(),
        acquisition_engines=("provider_reporting_engine",),
        transport_methods=("API",),
        authentication_methods=("OAUTH2",),
        license_state="ACTIVE",
        requires_license=False,
        state="AVAILABLE",
        evidence_basis=CapabilityEvidenceBasis.TESTED,
        discovered_at=NOW - timedelta(hours=1),
        last_tested_at=NOW - timedelta(minutes=5),
        metadata={"adapter_ref": "existing-reporting-adapter:v1"},
    )
    values.update(overrides)
    return CapabilityProfile(**values)


def make_grant(source=None, **overrides):
    source = source or make_source()
    values = dict(
        grant_id=f"grant-{source.source_node_id}",
        workspace_id=7,
        institutional_profile_id="institution-7",
        source_node_ids=(source.source_node_id,),
        psc_ids=(source.psc_id,),
        operations=("READ_EVIDENCE",),
        evidence_families=("TRADING_ACTIVITY",),
        record_types=("TRADE",),
        fields=("trade_id", "account_id", "commission"),
        source_metric_keys=(),
        authorized_scope={"account_ids": ["acct-1"]},
        authorized_time_scope=TimeScope(start=NOW - timedelta(days=365), end=NOW + timedelta(days=2)),
        read_only=True,
        state="ACTIVE",
        effective_from=NOW - timedelta(days=1),
        expires_at=NOW + timedelta(days=1),
        license_state="ACTIVE",
        created_at=NOW if "created_at" in overrides else None,
    )
    values.pop("created_at", None)
    values.update(overrides)
    return AuthorizationGrant(**values)
