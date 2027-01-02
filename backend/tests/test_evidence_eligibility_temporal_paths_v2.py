from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.services.claim_operations_v2.evidence_eligibility import (
    ClaimEvidenceEligibilityResolver,
)
from app.services.claim_operations_v2.models import ClaimType


@pytest.fixture
def resolver():
    # Tests the shared resolver methods without opening a database or invoking
    # the materialization service.
    return ClaimEvidenceEligibilityResolver.__new__(ClaimEvidenceEligibilityResolver)


def _scope(start="2026-10-01", end="2026-10-31"):
    return SimpleNamespace(
        period_start=start,
        period_end=end,
        boundaries=(),
        member_ids=(),
        account_ids=(),
        symbols=(),
        strategies=(),
        currencies=(),
        jurisdictions=(),
    )


@pytest.mark.parametrize(
    "record,expected",
    [
        ({"raw_payload": {"fields": {"event_time": "2026-10-12T09:30:00Z"}}},
         datetime(2026, 10, 12, 9, 30, tzinfo=timezone.utc)),
        ({"raw_payload": {"source_record": {"fields": {"eventTime": "2026-10-13T10:00:00Z"}}}},
         datetime(2026, 10, 13, 10, 0, tzinfo=timezone.utc)),
        ({"canonical_payload": {"attributes": {"source_event_timestamp": "2026-10-14T11:00:00Z"}}},
         datetime(2026, 10, 14, 11, 0, tzinfo=timezone.utc)),
        ({"institutional_source_fields": {"fields": {"reportedAt": "2026-10-15T12:00:00Z"}}},
         datetime(2026, 10, 15, 12, 0, tzinfo=timezone.utc)),
    ],
)
def test_timestamp_recognizes_supported_nested_source_fields(resolver, record, expected):
    assert resolver._timestamp(record) == expected


def test_lifecycle_fields_never_substitute_for_source_event_time(resolver):
    record = {
        "created_at": "2026-10-12T09:30:00Z",
        "updated_at": "2026-10-13T09:30:00Z",
        "raw_payload": {"fields": {"captured_at": "2026-10-14T09:30:00Z"}},
    }
    assert resolver._timestamp(record) is None
    assert resolver._scope_exclusion_reason(record, _scope()) == "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE"


def test_explicit_nested_period_is_recognized(resolver):
    record = {
        "raw_payload": {
            "source_record": {
                "fields": {
                    "coveragePeriodStart": "2026-10-03",
                    "coveragePeriodEnd": "2026-10-20",
                }
            }
        }
    }
    start, end, explicit = resolver._evidence_coverage_interval(record)
    assert explicit is True
    assert start == datetime(2026, 10, 3)
    assert end == datetime(2026, 10, 20)
    assert resolver._scope_exclusion_reason(record, _scope()) is None


def test_incomplete_explicit_period_fails_closed(resolver):
    record = {"raw_payload": {"fields": {"period_start": "2026-10-03"}}}
    assert resolver._scope_exclusion_reason(record, _scope()) == "EVIDENCE_PERIOD_UNRESOLVED"


def test_malformed_explicit_period_fails_closed(resolver):
    record = {
        "raw_payload": {
            "fields": {
                "period_start": "not-a-date",
                "period_end": "2026-10-20",
            }
        }
    }
    assert resolver._scope_exclusion_reason(record, _scope()) == "EVIDENCE_PERIOD_UNRESOLVED"


def test_in_scope_nested_event_timestamp_is_eligible_for_temporal_gate(resolver):
    record = {
        "evidence_type": "ACCOUNT",
        "raw_payload": {"fields": {"event_time": "2026-10-12T09:30:00Z"}},
    }
    assert resolver._scope_exclusion_reason(record, _scope()) is None


def test_out_of_scope_nested_event_timestamp_remains_excluded(resolver):
    record = {
        "evidence_type": "ACCOUNT",
        "raw_payload": {"fields": {"event_time": "2026-11-02T09:30:00Z"}},
    }
    assert resolver._scope_exclusion_reason(record, _scope()) == "OUTSIDE_TEMPORAL_SCOPE"


def test_nested_source_metric_period_requires_both_bounds(resolver):
    record = {
        "evidence_type": "SOURCE_METRIC",
        "raw_payload": {
            "fields": {
                "source_metric_period_start": "2026-10-03",
            }
        },
    }
    assert resolver._scope_exclusion_reason(record, _scope()) == "SOURCE_METRIC_PERIOD_UNRESOLVED"


def _as_of_scope():
    return _scope(start="2026-11-01", end="2026-11-01")


def _as_of_contract(as_of="2026-11-01"):
    return {"mode": "AS_OF", "as_of_date": as_of}


def test_as_of_accepts_prior_event_timestamp_and_same_calendar_day(resolver):
    temporal = _as_of_contract()
    prior = {"evidence_type": "EVIDENCE_RECORD", "timestamp": "2026-10-15T08:30:00Z"}
    same_day = {"evidence_type": "EVIDENCE_RECORD", "timestamp": "2026-11-01T23:59:59Z"}
    assert resolver._scope_exclusion_reason(prior, _as_of_scope(), temporal_scope=temporal) is None
    assert resolver._scope_exclusion_reason(same_day, _as_of_scope(), temporal_scope=temporal) is None


def test_as_of_rejects_future_event_timestamp(resolver):
    record = {"evidence_type": "EVIDENCE_RECORD", "timestamp": "2026-11-02T00:00:00Z"}
    assert resolver._scope_exclusion_reason(
        record, _as_of_scope(), temporal_scope=_as_of_contract()
    ) == "AFTER_AS_OF_DATE"


def test_as_of_requires_temporal_basis_when_no_period_is_declared(resolver):
    record = {"evidence_type": "EVIDENCE_RECORD", "evidence_id": "ev-1"}
    assert resolver._scope_exclusion_reason(
        record, _as_of_scope(), temporal_scope=_as_of_contract()
    ) == "TIMESTAMP_REQUIRED_FOR_AS_OF_SCOPE"


def test_as_of_accepts_historical_reporting_period_that_ended_before_date(resolver):
    record = {
        "evidence_type": "EVIDENCE_RECORD",
        "period_start": "2026-10-01",
        "period_end": "2026-10-31",
        "timestamp": "2026-10-31T23:59:00Z",
    }
    assert resolver._scope_exclusion_reason(
        record, _as_of_scope(), temporal_scope=_as_of_contract()
    ) is None


def test_as_of_rejects_future_or_extending_reporting_period(resolver):
    future = {"period_start": "2026-11-02", "period_end": "2026-11-03"}
    extending = {"period_start": "2026-10-20", "period_end": "2026-11-02"}
    assert resolver._scope_exclusion_reason(
        future, _as_of_scope(), temporal_scope=_as_of_contract()
    ) == "EVIDENCE_PERIOD_AFTER_AS_OF_DATE"
    assert resolver._scope_exclusion_reason(
        extending, _as_of_scope(), temporal_scope=_as_of_contract()
    ) == "EVIDENCE_PERIOD_EXTENDS_BEYOND_AS_OF_DATE"


def test_as_of_checks_artifact_validity_interval_independently(resolver):
    active = {
        "valid_from": "2026-01-01",
        "valid_to": "2026-12-31",
        "timestamp": "2026-05-01T00:00:00Z",
    }
    not_yet_effective = {
        "valid_from": "2026-11-02",
        "valid_to": "2027-01-01",
        "timestamp": "2026-11-02T00:00:00Z",
    }
    expired = {
        "valid_from": "2026-01-01",
        "valid_to": "2026-10-31",
        "timestamp": "2026-10-01T00:00:00Z",
    }
    assert resolver._scope_exclusion_reason(
        active, _as_of_scope(), temporal_scope=_as_of_contract()
    ) is None
    assert resolver._scope_exclusion_reason(
        not_yet_effective, _as_of_scope(), temporal_scope=_as_of_contract()
    ) == "NOT_YET_EFFECTIVE_AS_OF_DATE"
    assert resolver._scope_exclusion_reason(
        expired, _as_of_scope(), temporal_scope=_as_of_contract()
    ) == "EXPIRED_BEFORE_AS_OF_DATE"


def test_as_of_rejects_partial_validity_interval(resolver):
    record = {"valid_from": "2026-01-01", "timestamp": "2026-10-01T00:00:00Z"}
    assert resolver._scope_exclusion_reason(
        record, _as_of_scope(), temporal_scope=_as_of_contract()
    ) == "VALIDITY_INTERVAL_UNRESOLVED"


def test_as_of_rejects_registry_record_registered_after_assessment_date(resolver):
    record = {
        "timestamp": "2026-10-31T09:00:00Z",
        "registered_at": "2026-11-02T09:00:00Z",
    }
    assert resolver._scope_exclusion_reason(
        record, _as_of_scope(), temporal_scope=_as_of_contract()
    ) == "REGISTERED_AFTER_AS_OF_DATE"


def test_period_mode_preserves_existing_strict_interval_behavior(resolver):
    temporal = {"mode": "PERIOD", "period_start": "2026-10-01", "period_end": "2026-10-31"}
    inside = {"timestamp": "2026-10-15T12:00:00Z"}
    before = {"timestamp": "2026-09-30T12:00:00Z"}
    assert resolver._scope_exclusion_reason(inside, _scope(), temporal_scope=temporal) is None
    assert resolver._scope_exclusion_reason(before, _scope(), temporal_scope=temporal) == "OUTSIDE_TEMPORAL_SCOPE"


def test_lookback_uses_authored_month_window_and_inclusive_boundaries(resolver):
    temporal = {
        "mode": "LOOKBACK",
        "as_of_date": "2026-11-01",
        "lookback_value": 1,
        "lookback_unit": "MONTH",
    }
    lower_boundary = {"timestamp": "2026-10-01T00:00:00Z"}
    before_boundary = {"timestamp": "2026-09-30T23:59:59Z"}
    upper_boundary = {"timestamp": "2026-11-01T23:59:59Z"}
    after_boundary = {"timestamp": "2026-11-02T00:00:00Z"}
    assert resolver._scope_exclusion_reason(lower_boundary, _as_of_scope(), temporal_scope=temporal) is None
    assert resolver._scope_exclusion_reason(upper_boundary, _as_of_scope(), temporal_scope=temporal) is None
    assert resolver._scope_exclusion_reason(before_boundary, _as_of_scope(), temporal_scope=temporal) == "OUTSIDE_TEMPORAL_SCOPE"
    assert resolver._scope_exclusion_reason(after_boundary, _as_of_scope(), temporal_scope=temporal) == "OUTSIDE_TEMPORAL_SCOPE"


def test_lookback_fails_closed_when_window_is_not_fully_authored(resolver):
    temporal = {"mode": "LOOKBACK", "as_of_date": "2026-11-01", "lookback_unit": "MONTH"}
    record = {"timestamp": "2026-10-15T12:00:00Z"}
    assert resolver._scope_exclusion_reason(record, _as_of_scope(), temporal_scope=temporal) == "LOOKBACK_WINDOW_UNRESOLVED"


def test_ongoing_mode_does_not_invent_a_date_window(resolver):
    temporal = {"mode": "ONGOING"}
    ongoing_scope = _scope(start=None, end=None)
    assert resolver._scope_exclusion_reason({}, ongoing_scope, temporal_scope=temporal) is None


def test_unknown_temporal_mode_fails_closed(resolver):
    assert resolver._scope_exclusion_reason(
        {"timestamp": "2026-10-15"}, _as_of_scope(), temporal_scope={"mode": "SOMETHING_ELSE"}
    ) == "UNSUPPORTED_TEMPORAL_SCOPE_MODE"


def test_temporal_policy_is_claim_type_agnostic_for_all_claim_types(resolver):
    from app.services.claim_operations_v2.models import ClaimType

    record = {"evidence_type": "EVIDENCE_RECORD", "timestamp": "2026-10-20T12:00:00Z"}
    for _claim_type in ClaimType:
        assert resolver._scope_exclusion_reason(
            record, _as_of_scope(), temporal_scope=_as_of_contract()
        ) is None


@pytest.mark.parametrize("claim_type_name", [
    "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK", "GOVERNANCE",
    "DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY", "COMPLIANCE", "REPUTATION",
    "TRUST_INTELLIGENCE",
])
def test_resolver_applies_as_of_semantics_to_every_claim_type(claim_type_name):
    from app.services.claim_operations_v2.evidence_eligibility import ClaimEvidenceEligibilityResolver
    from app.services.claim_operations_v2.models import (
        ClaimScope, ClaimType, EvidenceOrigin, EvidenceRequirement,
        EvidenceRequirementLevel, EvidenceRole,
    )

    claim_type = ClaimType[claim_type_name]
    required = EvidenceRequirement(
        evidence_type="EVIDENCE_RECORD",
        level=EvidenceRequirementLevel.REQUIRED,
        role=EvidenceRole.PRIMARY,
        origin=EvidenceOrigin.REGISTRY_DERIVED,
    )
    resolver = ClaimEvidenceEligibilityResolver(
        evidence_matrix={candidate: (required,) for candidate in ClaimType}
    )
    result = resolver.resolve(
        claim_type=claim_type,
        scope=ClaimScope(period_start="2026-11-01", period_end="2026-11-01"),
        registry_context={
            "evidence": {
                "evidence_record": ({
                    "evidence_id": "evidence:historical-1",
                    "evidence_type": "EVIDENCE_RECORD",
                    "origin": "REGISTRY_DERIVED",
                    "timestamp": "2026-10-15T08:30:00Z",
                },)
            }
        },
        temporal_scope={"mode": "AS_OF", "as_of_date": "2026-11-01"},
    )
    assert len(result.records) == 1
    assert result.records[0].eligible is True
    assert result.missing_required_requirements == ()
    assert result.metadata["temporal_scope"]["mode"] == "AS_OF"
    assert result.metadata["temporal_scope_diagnostics"]["temporal_exclusion_counts"] == {}


def test_as_of_accepts_validity_interval_as_temporal_basis_without_event_timestamp(resolver):
    record = {"valid_from": "2026-01-01", "valid_to": "2026-12-31"}
    assert resolver._scope_exclusion_reason(
        record, _as_of_scope(), temporal_scope=_as_of_contract()
    ) is None


def test_as_of_metric_period_requires_completed_explicit_period(resolver):
    as_of = _as_of_contract()
    complete_historical = {"period_start": "2026-10-01", "period_end": "2026-10-31"}
    future = {"period_start": "2026-10-01", "period_end": "2026-11-02"}
    incomplete = {"period_start": "2026-10-01"}
    assert resolver._as_of_metric_period_covered(complete_historical, as_of) == (
        True, "SOURCE_METRIC_PERIOD_ENDS_ON_OR_BEFORE_AS_OF_DATE"
    )
    assert resolver._as_of_metric_period_covered(future, as_of) == (
        False, "SOURCE_METRIC_PERIOD_AFTER_AS_OF_DATE"
    )
    assert resolver._as_of_metric_period_covered(incomplete, as_of) == (
        False, "SOURCE_METRIC_PERIOD_UNRESOLVED"
    )


def test_lookback_month_arithmetic_clamps_to_last_valid_calendar_day(resolver):
    bounds = resolver._lookback_bounds(
        scope=_scope(start="2026-03-31", end="2026-03-31"),
        temporal_scope={
            "mode": "LOOKBACK",
            "as_of_date": "2026-03-31",
            "lookback_value": 1,
            "lookback_unit": "MONTH",
        },
    )
    assert bounds == ("2026-02-28", "2026-03-31")


def test_as_of_uses_registry_owned_availability_time_from_metadata(resolver):
    record = {
        "timestamp": "2026-10-31T09:00:00Z",
        "metadata": {"registered_at": "2026-11-02T09:00:00Z"},
    }
    assert resolver._scope_exclusion_reason(
        record, _as_of_scope(), temporal_scope=_as_of_contract()
    ) == "REGISTERED_AFTER_AS_OF_DATE"


def _canonical_ctrader_deal_with_stale_completeness():
    return {
        "canonical_evidence_id": "CE-CTRADER-DEAL-1",
        "evidence_type": "DEAL",
        "workspace_id": 2,
        "origin": "ACQUISITION",
        "source_engine": "DESKTOP_TRADING_ENGINE",
        "metadata": {
            "account_id": "48298956",
            "provider_account_id": "48298956",
            "provider": "ctrader",
            "environment": "demo",
            "evidence_completeness": {
                "missing_required_fields": ["price", "deal_time"],
                "missing_conditional_fields": ["position_id"],
                "present_fields": ["deal_id", "side", "quantity", "symbol", "order_id"],
            },
        },
        "canonical_payload": {
            "identity": {
                "canonical_evidence_id": "CE-CTRADER-DEAL-1",
                "original_deal_id": "deal-1001",
                "original_order_id": "order-1001",
                "original_position_id": "position-1001",
            },
            "timing": {
                "executed_at": "2026-12-26T18:50:00Z",
            },
            "execution": {
                "deal_id": "deal-1001",
                "order_id": "order-1001",
                "position_id": "position-1001",
                "side": "BUY",
                "volume": 0.2,
                "entry_price": 1.08345,
                "executed_at": "2026-12-26T18:50:00Z",
            },
            "instrument": {
                "symbol": "EURUSD",
            },
        },
    }


def test_canonical_deal_payload_corrects_legacy_missing_price_and_deal_time_diagnostics(resolver):
    record = _canonical_ctrader_deal_with_stale_completeness()

    assert resolver._first_value(record, "price") == 1.08345
    assert resolver._first_value(record, "deal_time") == "2026-12-26T18:50:00Z"
    assert resolver._first_value(record, "position_id") == "position-1001"
    assert resolver._field_state(record, "price") == "PRESENT"
    assert resolver._field_state(record, "deal_time") == "PRESENT"
    assert resolver._field_state(record, "position_id") == "PRESENT"
    assert resolver._declared_missing_fields(record) == ()


def test_canonical_deal_payload_does_not_clear_a_genuinely_absent_price(resolver):
    record = _canonical_ctrader_deal_with_stale_completeness()
    record["canonical_payload"]["execution"].pop("entry_price")

    assert resolver._field_state(record, "price") == "NOT_PROVIDED"
    assert "price" in resolver._declared_missing_fields(record)


def test_claim_detail_projection_uses_canonical_deal_price_and_event_time(resolver):
    record = _canonical_ctrader_deal_with_stale_completeness()

    details, summary = resolver._map_evidence_details(
        obj=record,
        claim_type=ClaimType.TRADING,
        evidence_type="DEAL",
        matches=(),
        custom_surface=None,
    )

    by_field = {item["field"]: item for item in details}
    assert by_field["price"]["state"] == "PRESENT"
    assert by_field["deal_time"]["state"] == "PRESENT"
    assert summary["declared_missing_required_field_count"] == 0

@pytest.mark.parametrize("claim_type", tuple(ClaimType), ids=lambda item: item.value)
def test_canonical_deal_fields_are_read_consistently_for_every_claim_type(resolver, claim_type):
    record = _canonical_ctrader_deal_with_stale_completeness()

    details, summary = resolver._map_evidence_details(
        obj=record,
        claim_type=claim_type,
        evidence_type="DEAL",
        matches=(),
        custom_surface=None,
    )

    by_field = {item["field"]: item for item in details}
    assert by_field["price"]["state"] == "PRESENT"
    assert by_field["deal_time"]["state"] == "PRESENT"
    assert by_field["position_id"]["state"] == "PRESENT"
    assert summary["declared_missing_required_field_count"] == 0
