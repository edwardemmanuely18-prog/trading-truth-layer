from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from app.services.claim_operations_v2.claim_materialization import ClaimMaterializationService
from app.services.claim_operations_v2.evidence_eligibility import ClaimEvidenceEligibilityResolver
from app.services.claim_operations_v2.evidence_taxonomy import canonical_evidence_type
from app.services.claim_operations_v2.models import ClaimScope, ClaimType


def test_registry_rollup_does_not_define_observed_claim_window() -> None:
    scope = ClaimScope(period_start="2026-10-01", period_end="2026-10-31")
    older_interval = {
        "canonical_evidence_id": "metric-1",
        "evidence_type": "LEGAL_ENTITIES",
        "evidence_period_start": "2026-03-19",
        "evidence_period_end": "2026-10-21",
        "institutional_source_connection_id": "parent-api-1",
    }
    october_event = {
        "canonical_evidence_id": "evidence-2",
        "evidence_type": "ACCOUNT_IDENTITIES",
        "effective_at": "2026-10-05T12:00:00Z",
        "institutional_source_connection_id": "parent-api-1",
    }
    eligibility = SimpleNamespace(
        eligible_evidence={
            "LEGAL_ENTITY": (older_interval,),
            "ACCOUNT_IDENTITY": (october_event,),
        },
        claim_evidence={
            "LEGAL_ENTITY": (older_interval,),
            "ACCOUNT_IDENTITY": (october_event,),
        },
    )
    registry_context = {
        "observed_scope": {
            "period_start": "2026-03-19T00:00:00Z",
            "period_end": "2026-10-21T08:28:45Z",
            "evidence_count": 1523,
            "source_ids": ["registry-wide-source-rollup"],
        }
    }

    result = ClaimMaterializationService._build_observed_evidence_scope(
        registry_context=registry_context,
        eligibility=eligibility,
        scope=scope,
        generated_at="2026-10-22T08:00:00Z",
    )

    assert result.period_start is not None
    assert result.period_end is not None
    assert result.period_start.startswith("2026-10-01")
    assert result.period_end.startswith("2026-10-21")
    assert result.evidence_count == 2
    assert set(result.registry_evidence_ids) == {"metric-1", "evidence-2"}
    assert result.source_ids == ("parent-api-1",)
    assert "registry-wide-source-rollup" not in result.source_ids


def test_source_metric_period_fields_are_temporal_coverage() -> None:
    resolver = ClaimEvidenceEligibilityResolver()
    obj = {
        "source_metric_period_start": "2026-09-01",
        "source_metric_period_end": "2026-09-30",
    }
    start, end, explicit = resolver._evidence_coverage_interval(obj)
    assert explicit is True
    assert start == datetime(2026, 9, 1)
    assert end == datetime(2026, 9, 30)


def test_source_metric_period_must_be_contained_in_claim_window() -> None:
    resolver = ClaimEvidenceEligibilityResolver()
    scope = ClaimScope(period_start="2026-10-01", period_end="2026-10-31")
    march_to_october_metric = {
        "evidence_type": "SOURCE_METRIC",
        "source_metric_key": "monthly_return",
        "source_metric_period_start": "2026-03-19",
        "source_metric_period_end": "2026-10-21",
    }
    october_metric = {
        "evidence_type": "SOURCE_METRIC",
        "source_metric_key": "october_return",
        "source_metric_period_start": "2026-10-01",
        "source_metric_period_end": "2026-10-21",
    }

    assert resolver._scope_exclusion_reason(march_to_october_metric, scope) == "SOURCE_METRIC_PERIOD_START_OUTSIDE_SCOPE"
    assert resolver._scope_exclusion_reason(october_metric, scope) is None


def test_claim_period_does_not_fall_back_to_registry_lifecycle_timestamps() -> None:
    resolver = ClaimEvidenceEligibilityResolver()
    assert resolver._timestamp({"created_at": "2026-10-05T12:00:00Z"}) is None
    assert resolver._timestamp({"updated_at": "2026-10-05T12:00:00Z"}) is None
    parsed = resolver._timestamp({
        "timestamp": "not-a-date",
        "effective_at": "2026-10-05T12:00:00Z",
    })
    assert parsed == datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)


def test_identity_source_metric_aliases_collapse_to_one_canonical_class() -> None:
    assert canonical_evidence_type("SOURCE_METRIC") == "SOURCE_METRIC"
    assert canonical_evidence_type("SOURCE_METRICS") == "SOURCE_METRIC"
    assert canonical_evidence_type("ACCOUNT_IDENTITIES") == "ACCOUNT_IDENTITY"
    assert canonical_evidence_type("LEGAL_ENTITIES") == "LEGAL_ENTITY"
    assert canonical_evidence_type("OWNERSHIP_RECORDS") == "OWNERSHIP_RECORD"
    assert ClaimType.IDENTITY.value == "IDENTITY"



def test_observed_scope_unwraps_explicit_member_asset_and_symbol_fields() -> None:
    scope = ClaimScope(period_start="2026-10-01", period_end="2026-10-31")
    record = {
        "canonical_evidence_id": "identity-scope-record",
        "evidence_type": "ACCOUNT_IDENTITIES",
        "effective_at": "2026-10-21T07:30:00Z",
        "member_ids": [{"member_id": "MEMBER-7"}],
        "member_names": [{"member_name": "Operations Lead"}],
        "asset_classes": [{"asset_class": "FX"}],
        "symbols": [{"symbol": "EURUSD"}],
    }
    eligibility = SimpleNamespace(
        eligible_evidence={"ACCOUNT_IDENTITY": (record,)},
        claim_evidence={"ACCOUNT_IDENTITY": (record,)},
    )
    result = ClaimMaterializationService._build_observed_evidence_scope(
        registry_context={},
        eligibility=eligibility,
        scope=scope,
        generated_at="2026-10-22T08:00:00Z",
    )

    assert result.member_ids == ("MEMBER-7", "Operations Lead")
    assert result.asset_classes == ("FX",)
    assert result.symbols == ("EURUSD",)


def test_observed_scope_preserves_timezone_naive_source_time_without_utc_inference() -> None:
    scope = ClaimScope(period_start="2026-10-01", period_end="2026-10-31")
    record = {
        "canonical_evidence_id": "identity-naive-time-record",
        "evidence_type": "ACCOUNT_IDENTITIES",
        "effective_at": "2026-10-21T07:30:00",
        "registered_at": "2026-10-24T04:00:00Z",
        "institutional_source_system_id": "test-identity-source",
        "institutional_source_connection_id": "identity-connection-1",
    }
    eligibility = SimpleNamespace(
        eligible_evidence={"ACCOUNT_IDENTITY": (record,)},
        claim_evidence={"ACCOUNT_IDENTITY": (record,)},
    )

    result = ClaimMaterializationService._build_observed_evidence_scope(
        registry_context={},
        eligibility=eligibility,
        scope=scope,
        generated_at="2026-10-24T05:00:00Z",
    )

    event = result.timeline_events[0]
    assert event["source_event_time"] == "2026-10-21T07:30:00"
    assert event["source_event_time_utc"] is None
    assert event["source_event_timezone_state"] == "TIMEZONE_NOT_PROVIDED_BY_SOURCE"
    assert event["ingested_at"] == "2026-10-24T04:00:00Z"
    assert result.period_timezone_state == "TIMEZONE_NOT_PROVIDED_BY_SOURCE"


def test_observed_scope_preserves_date_only_source_time_as_calendar_date() -> None:
    scope = ClaimScope(period_start="2026-10-01", period_end="2026-10-31")
    record = {
        "canonical_evidence_id": "identity-date-only-record",
        "evidence_type": "ACCOUNT_IDENTITIES",
        "effective_at": "2026-10-21",
        "registered_at": "2026-10-24T04:00:00Z",
    }
    eligibility = SimpleNamespace(
        eligible_evidence={"ACCOUNT_IDENTITY": (record,)},
        claim_evidence={"ACCOUNT_IDENTITY": (record,)},
    )

    result = ClaimMaterializationService._build_observed_evidence_scope(
        registry_context={},
        eligibility=eligibility,
        scope=scope,
        generated_at="2026-10-24T05:00:00Z",
    )

    event = result.timeline_events[0]
    assert event["source_event_time"] == "2026-10-21"
    assert event["source_event_time_utc"] is None
    assert event["source_event_timezone_state"] == "DATE_ONLY_NO_INSTANT"
    assert result.period_start == "2026-10-21"
    assert result.period_end == "2026-10-21"
    assert result.period_timezone_state == "DATE_ONLY_NO_INSTANT"
