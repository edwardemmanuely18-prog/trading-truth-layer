from datetime import date, datetime, timezone

import pytest

from app.services.event_intelligence_v2.service import (
    APPEND_ONLY_WRITE_STATEMENTS,
    LIST_EVENTS,
    LIST_IDENTITY_ADJUDICATIONS,
    LIST_IDENTITY_CANDIDATES,
    validate_adjudication_event_scope,
    validate_adjudication_successor_slot,
    normalize_source_identity,
    require_aware_datetime,
    validate_adjudication_revision,
    validate_relationship_revision,
    resolve_observation_time_fields,
    sha256_fingerprint,
    validate_time_contract,
)


def test_source_native_identity_is_normalized_without_fuzzy_matching():
    assert normalize_source_identity(
        " market_environment ", " market_context ", " series:USDJPY ", " event-0007 "
    ) == ("MARKET_ENVIRONMENT", "MARKET_CONTEXT", "series:USDJPY", "event-0007")


def test_identity_fingerprint_is_stable_and_sha256_prefixed():
    payload = {
        "identity_basis": "SOURCE_NATIVE_ID",
        "source_owner_domain": "MARKET_ENVIRONMENT",
        "source_object_type": "MARKET_CONTEXT",
        "source_canonical_id": "series:USDJPY",
        "source_event_id": "release-2026-12",
    }
    assert sha256_fingerprint(payload) == sha256_fingerprint(dict(reversed(list(payload.items()))))
    assert sha256_fingerprint(payload).startswith("sha256:")
    assert len(sha256_fingerprint(payload)) == 71


def test_time_precision_instant_requires_one_aware_timestamp():
    instant = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    assert validate_time_contract("INSTANT", instant=instant) == "INSTANT"
    with pytest.raises(ValueError):
        validate_time_contract("INSTANT", instant=instant, date_only=date(2026, 12, 18))


def test_time_precision_interval_requires_ordered_aware_bounds():
    start = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    end = datetime(2026, 12, 18, 11, 0, tzinfo=timezone.utc)
    assert validate_time_contract("INTERVAL", period_start=start, period_end=end) == "INTERVAL"
    with pytest.raises(ValueError):
        validate_time_contract("INTERVAL", period_start=end, period_end=start)


def test_non_null_timestamps_must_be_timezone_aware():
    require_aware_datetime(datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc), "created_at")
    with pytest.raises(ValueError):
        require_aware_datetime(datetime(2026, 12, 18, 10, 0), "created_at")


def test_runtime_write_contract_is_insert_only():
    assert len(APPEND_ONLY_WRITE_STATEMENTS) == 4
    for statement in APPEND_ONLY_WRITE_STATEMENTS:
        normalized = " ".join(statement.upper().split())
        assert normalized.lstrip().startswith("INSERT INTO")
        assert " UPDATE " not in f" {normalized} "
        assert " DELETE " not in f" {normalized} "


def test_observation_time_defaults_to_matching_canonical_precision():
    instant = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    precision, source_time, source_date, start, end = resolve_observation_time_fields(
        {"occurred_at": instant, "observation_time_precision": None},
        "INSTANT",
    )
    assert precision == "INSTANT"
    assert source_time == instant
    assert source_date is None
    assert start is None and end is None


def test_explicit_date_only_observation_does_not_inherit_canonical_instant():
    instant = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    observed_date = date(2026, 12, 18)
    precision, source_time, source_date, start, end = resolve_observation_time_fields(
        {
            "occurred_at": instant,
            "source_event_date": observed_date,
            "observation_time_precision": "DATE_ONLY",
        },
        "INSTANT",
    )
    assert precision == "DATE_ONLY"
    assert source_time is None
    assert source_date == observed_date
    assert start is None and end is None


def test_explicit_unknown_observation_does_not_inherit_canonical_time():
    instant = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    precision, source_time, source_date, start, end = resolve_observation_time_fields(
        {"occurred_at": instant, "observation_time_precision": "UNKNOWN"},
        "INSTANT",
    )
    assert precision == "UNKNOWN"
    assert all(value is None for value in (source_time, source_date, start, end))


def test_interval_observation_inherits_both_canonical_bounds():
    start = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    end = datetime(2026, 12, 18, 11, 0, tzinfo=timezone.utc)
    precision, source_time, source_date, actual_start, actual_end = resolve_observation_time_fields(
        {
            "period_start": start,
            "period_end": end,
            "observation_time_precision": None,
        },
        "INTERVAL",
    )
    assert precision == "INTERVAL"
    assert source_time is None and source_date is None
    assert (actual_start, actual_end) == (start, end)


def test_relationship_revision_must_preserve_logical_source_edge():
    predecessor = {
        "workspace_id": 3,
        "event_id": "00000000-0000-4000-8000-000000000001",
        "relationship_type": "CLASSIFIED_UNDER_PILLAR",
        "target_owner_domain": "CLAIM_OPERATIONS",
        "target_object_type": "TRUST_PILLAR",
        "target_canonical_id": "IDENTITY",
    }
    validate_relationship_revision(
        predecessor,
        workspace_id=3,
        event_id=__import__("uuid").UUID(predecessor["event_id"]),
        relationship_type="CLASSIFIED_UNDER_PILLAR",
        target_owner_domain="CLAIM_OPERATIONS",
        target_object_type="TRUST_PILLAR",
        target_canonical_id="IDENTITY",
    )
    with pytest.raises(ValueError):
        validate_relationship_revision(
            predecessor,
            workspace_id=3,
            event_id=__import__("uuid").UUID(predecessor["event_id"]),
            relationship_type="CLASSIFIED_UNDER_PILLAR",
            target_owner_domain="CLAIM_OPERATIONS",
            target_object_type="TRUST_PILLAR",
            target_canonical_id="RISK",
        )


def test_relationship_revision_rejects_cross_workspace_predecessor():
    predecessor = {
        "workspace_id": 4,
        "event_id": "00000000-0000-4000-8000-000000000001",
        "relationship_type": "CLASSIFIED_UNDER_PILLAR",
        "target_owner_domain": "CLAIM_OPERATIONS",
        "target_object_type": "TRUST_PILLAR",
        "target_canonical_id": "IDENTITY",
    }
    with pytest.raises(ValueError):
        validate_relationship_revision(
            predecessor,
            workspace_id=3,
            event_id=__import__("uuid").UUID(predecessor["event_id"]),
            relationship_type="CLASSIFIED_UNDER_PILLAR",
            target_owner_domain="CLAIM_OPERATIONS",
            target_object_type="TRUST_PILLAR",
            target_canonical_id="IDENTITY",
        )


def test_adjudication_revision_must_preserve_ordered_event_pair():
    left = __import__("uuid").UUID("00000000-0000-4000-8000-000000000001")
    right = __import__("uuid").UUID("00000000-0000-4000-8000-000000000002")
    predecessor = {
        "workspace_id": 3,
        "left_event_id": left,
        "right_event_id": right,
    }
    validate_adjudication_revision(
        predecessor,
        workspace_id=3,
        left_event_id=left,
        right_event_id=right,
    )
    with pytest.raises(ValueError):
        validate_adjudication_revision(
            predecessor,
            workspace_id=3,
            left_event_id=left,
            right_event_id=__import__("uuid").UUID("00000000-0000-4000-8000-000000000003"),
        )



def test_optional_event_list_filters_are_explicitly_typed_for_postgres():
    event_sql = " ".join(LIST_EVENTS.text.split())
    adjudication_sql = " ".join(LIST_IDENTITY_ADJUDICATIONS.text.split())

    assert "CAST(:event_type AS TEXT) IS NULL" in event_sql
    assert "event_type=CAST(:event_type AS TEXT)" in event_sql
    assert "CAST(:identity_state AS TEXT) IS NULL" in event_sql
    assert "identity_state=CAST(:identity_state AS TEXT)" in event_sql
    assert "CAST(:decision_state AS TEXT) IS NULL" in adjudication_sql
    assert "decision_state=CAST(:decision_state AS TEXT)" in adjudication_sql



def test_candidate_discovery_requires_exact_event_type_title_and_time_and_excludes_adjudicated_pairs():
    sql = " ".join(LIST_IDENTITY_CANDIDATES.text.upper().split())
    assert "A.EVENT_TYPE=B.EVENT_TYPE" in sql
    assert "LOWER(TRIM(A.TITLE))=LOWER(TRIM(B.TITLE))" in sql
    assert "A.OCCURRED_AT=B.OCCURRED_AT" in sql
    assert "A.OCCURRENCE_DATE=B.OCCURRENCE_DATE" in sql
    assert "A.PERIOD_START=B.PERIOD_START" in sql
    assert "A.PERIOD_END=B.PERIOD_END" in sql
    assert "NOT EXISTS" in sql
    assert "TTL_EVENT_IDENTITY_ADJUDICATIONS_V2" in sql
    assert "INSERT INTO" not in sql and "UPDATE " not in sql and "DELETE " not in sql


def test_adjudication_event_scope_requires_both_events_in_same_workspace():
    from uuid import UUID

    left = UUID("00000000-0000-4000-8000-000000000001")
    right = UUID("00000000-0000-4000-8000-000000000002")
    validate_adjudication_event_scope([left, right], left_event_id=left, right_event_id=right)
    with pytest.raises(ValueError, match="requested workspace"):
        validate_adjudication_event_scope([left], left_event_id=left, right_event_id=right)


def test_adjudication_successor_chain_cannot_branch():
    with pytest.raises(ValueError, match="already has a successor"):
        validate_adjudication_successor_slot({"adjudication_id": "existing-successor"})
    validate_adjudication_successor_slot(None)
