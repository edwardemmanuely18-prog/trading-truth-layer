from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID


SUBJECT_ID = UUID("00000000-0000-0000-0000-000000000123")


def _db_session():
    from app.core.rls_context import RLS_CONTEXT_INFO_KEY

    return SimpleNamespace(
        info={
            RLS_CONTEXT_INFO_KEY: {
                "user_id": "1",
                "workspace_id": "1",
            }
        }
    )


def _claim(claim_type: str = "COMPLIANCE", pillar_number: int = 10):
    return SimpleNamespace(
        specification=SimpleNamespace(
            identity=SimpleNamespace(claim_number=59),
            claim_type=SimpleNamespace(value=claim_type),
            pillar_number=pillar_number,
            name="Institutional Regulatory Compliance and Control Assessment",
        ),
        lineage=SimpleNamespace(claim_hash="a" * 64),
    )


def _snapshot_row(*, source_hash: str | None = None, provenance: str = "CURRENT_HASH_MATCH"):
    return (
        "revision-59-v1",
        "ucs-v2r:59:1:revision-59-v1",
        source_hash or "a" * 64,
        provenance,
        datetime(2026, 12, 24, tzinfo=timezone.utc),
        {
            "available": True,
            "domain_outputs": {"compliance_control_coverage": 0.72},
            "domain_output_states": {"compliance_control_coverage": "COMPUTED"},
            "domain_output_metadata": {"compliance_control_coverage": {"unit": "ratio"}},
            "domain_output_count": 4,
            "domain_computed_count": 3,
            "domain_unavailable_count": 1,
            "analytical_coverage_ratio": 0.75,
            "metrics": [],
            "warnings": ["One applicable control output was unavailable."],
        },
        {"available": False},
        {"registry_evidence_ids": ["ev-1", "ev-2"]},
        {"evidence_count": 2, "eligible_count": 1, "excluded_count": 1},
        {
            "materialization_status": "MATERIALIZED",
            "depends_on": [{"claim_id": 12, "version_number": 1}],
            "relationship_edges": [{"edge_type": "DEPENDS_ON", "target_claim_id": 12}],
            "intelligence_version": "2.0",
        },
    )


def test_native_analytics_projection_is_exact_version_hash_matched(monkeypatch):
    from app.api.routes import institutional_profile_intelligence_v2 as route

    claim = _claim()
    row = _snapshot_row()
    monkeypatch.setattr(route, "_load_exact_subject_claim_version", lambda **kwargs: claim)
    monkeypatch.setattr(route, "_profile_current_snapshot_row", lambda *args, **kwargs: row)

    result = route.get_institutional_subject_claim_version_analytics(
        workspace_id=1,
        subject_id=SUBJECT_ID,
        claim_id=59,
        version_number=1,
        db=_db_session(),
        ucs=object(),
    )

    assert result["availability"] == "AVAILABLE"
    assert result["claim"]["pillar_number"] == 10
    assert result["authority"]["expected_owners"] == ["DAS"]
    assert result["analytics"]["das"]["outputs"]["compliance_control_coverage"] == 0.72
    assert result["analytics"]["das"]["coverage_ratio"] == 0.75
    assert result["analytics"]["tps"]["availability"] == "NOT_APPLICABLE"
    assert result["provenance"]["snapshot_revision_id"] == "revision-59-v1"


def test_native_analytics_withholds_a_snapshot_whose_claim_hash_does_not_match(monkeypatch):
    from app.api.routes import institutional_profile_intelligence_v2 as route

    claim = _claim()
    row = _snapshot_row(source_hash="b" * 64)
    monkeypatch.setattr(route, "_load_exact_subject_claim_version", lambda **kwargs: claim)
    monkeypatch.setattr(route, "_profile_current_snapshot_row", lambda *args, **kwargs: row)

    result = route.get_institutional_subject_claim_version_analytics(
        workspace_id=1,
        subject_id=SUBJECT_ID,
        claim_id=59,
        version_number=1,
        db=_db_session(),
        ucs=object(),
    )

    assert result["availability"] == "NO_CURRENT_HASH_MATCH"
    assert result["analytics"] is None
    assert "Stale analytical values are withheld." in result["notice"]


def test_tps_is_only_declared_for_applicable_financial_trading_and_risk_claims(monkeypatch):
    from app.api.routes import institutional_profile_intelligence_v2 as route

    for claim_type, pillar_number in (("FINANCIAL", 3), ("TRADING", 4), ("RISK", 5)):
        _assert_tps_ownership(route, claim_type, pillar_number, monkeypatch)


def _assert_tps_ownership(route, claim_type: str, pillar_number: int, monkeypatch):
    claim = _claim(claim_type, pillar_number)
    row = _snapshot_row()
    row = (*row[:6], {"available": True, "net_profit": 125.0, "trade_count": 8}, *row[7:])
    monkeypatch.setattr(route, "_load_exact_subject_claim_version", lambda **kwargs: claim)
    monkeypatch.setattr(route, "_profile_current_snapshot_row", lambda *args, **kwargs: row)

    result = route.get_institutional_subject_claim_version_analytics(
        workspace_id=1,
        subject_id=SUBJECT_ID,
        claim_id=59,
        version_number=1,
        db=_db_session(),
        ucs=object(),
    )

    assert result["authority"]["expected_owners"] == ["TPS", "DAS"]
    assert result["analytics"]["tps"]["availability"] == "AVAILABLE"
    assert result["analytics"]["tps"]["performance"]["net_profit"] == 125.0


def test_evidence_dependency_projection_withholds_stale_hash_mismatch(monkeypatch):
    from app.api.routes import institutional_profile_intelligence_v2 as route

    monkeypatch.setattr(route, "_load_exact_subject_claim_version", lambda **kwargs: _claim())
    monkeypatch.setattr(
        route,
        "_profile_current_snapshot_row",
        lambda *args, **kwargs: _snapshot_row(source_hash="b" * 64),
    )

    result = route.get_institutional_subject_claim_version_evidence_market_dependencies(
        workspace_id=1,
        subject_id=SUBJECT_ID,
        claim_id=59,
        version_number=1,
        db=_db_session(),
        ucs=object(),
    )

    assert result["availability"] == "NO_CURRENT_HASH_MATCH"
    assert result["evidence"]["availability"] == "NOT_AVAILABLE"
    assert result["dependencies"]["availability"] == "NOT_AVAILABLE"


def test_market_context_is_separately_gated_and_exact_version_scoped(monkeypatch):
    from app.api.routes import institutional_profile_intelligence_v2 as route

    class Query:
        def filter(self, *args):
            return self

        def order_by(self, *args):
            return self

        def limit(self, *args):
            return self

        def first(self):
            return None

    class DB:
        def __init__(self):
            self.info = _db_session().info

        def query(self, *args):
            return Query()

    monkeypatch.setattr(route, "_load_exact_subject_claim_version", lambda **kwargs: _claim())
    result = route.get_institutional_subject_claim_version_market_context(
        workspace_id=1,
        subject_id=SUBJECT_ID,
        claim_id=59,
        version_number=1,
        db=DB(),
        ucs=object(),
    )

    assert result["availability"] == "NOT_MATERIALIZED"
    assert result["owner"] == "MARKET_ENVIRONMENT"
    assert result["claim_id"] == 59
    assert result["version_number"] == 1



def test_market_context_projects_bounded_source_observation_and_state_references(monkeypatch):
    from app.api.routes import institutional_profile_intelligence_v2 as route

    row = (
        "market-context-1",
        3,
        "a" * 64,
        "AVAILABLE",
        "SYMBOL_SCOPE",
        datetime(2026, 12, 1, tzinfo=timezone.utc).date(),
        datetime(2026, 12, 24, tzinfo=timezone.utc).date(),
        ["RATES", "VOLATILITY"],
        2,
        1,
        datetime(2026, 12, 24, tzinfo=timezone.utc),
        {"status": "RESOLVED", "global_fallback_used": False},
        [
            {
                "observation_id": 71,
                "series_id": "series-1",
                "dimension_code": "RATES",
                "dimension_name": "Rates",
                "series_code": "POLICY_RATE",
                "series_name": "Policy rate",
                "provider_code": "CENTRAL_BANK",
                "provider_name": "Central bank",
                "period": "2026-12-01",
                "period_end": "2026-12-01",
                "value": "3.25",
                "unit": "%",
                "temporal_availability_basis": "SOURCE_VINTAGE",
                "evidence_timestamp_source": "LINKED_RELEASE",
                "release_id": "release-1",
                "release_published_at": "2026-12-02T08:00:00+00:00",
                "release_vintage_date": "2026-12-02",
                "revision_number": 2,
                "raw_source_payload": {"private": "must not be projected"},
            },
            {
                "observation_id": 72,
                "series_id": "series-2",
                "dimension_code": "VOLATILITY",
                "series_code": "VOL_INDEX",
                "period": "2026-12-03",
                "value": "17.5",
                "unit": "index",
            },
        ],
        [
            {
                "id": "state-1",
                "snapshot_id": "snapshot-1",
                "scope_code": "SYMBOL_SCOPE",
                "dimension_code": "RATES",
                "dimension_name": "Rates",
                "as_of_date": "2026-12-24",
                "generated_at": "2026-12-24T11:00:00+00:00",
                "state_label": "ELEVATED",
                "directional_state": "UP",
                "confidence_band": "MODERATE",
                "series_observed": 3,
                "series_expected": 4,
                "freshness_status": "CURRENT",
                "coherence_status": "COHERENT",
                "methodology_version": "2.1",
                "scope_mapping": {"scope_type": "SYMBOL", "symbol_count": 1},
                "private_payload": "must not be projected",
            },
        ],
    )

    class Query:
        def filter(self, *args):
            return self

        def order_by(self, *args):
            return self

        def limit(self, *args):
            return self

        def first(self):
            return row

    class DB:
        def __init__(self):
            self.info = _db_session().info

        def query(self, *args):
            return Query()

    monkeypatch.setattr(route, "_load_exact_subject_claim_version", lambda **kwargs: _claim())

    result = route.get_institutional_subject_claim_version_market_context(
        workspace_id=1,
        subject_id=SUBJECT_ID,
        claim_id=59,
        version_number=1,
        db=DB(),
        ucs=object(),
    )

    market = result["market_context"]
    assert result["availability"] == "AVAILABLE"
    assert result["claim_id"] == 59
    assert result["version_number"] == 1
    assert [item["observation_id"] for item in market["observation_references"]] == [71, 72]
    first = market["observation_references"][0]
    assert first["provider_name"] == "Central bank"
    assert first["value"] == "3.25"
    assert first["release_published_at"] == "2026-12-02T08:00:00+00:00"
    assert first["evidence_timestamp_source"] == "LINKED_RELEASE"
    assert "raw_source_payload" not in first
    assert len(market["environment_state_references"]) == 1
    state = market["environment_state_references"][0]
    assert state["snapshot_id"] == "snapshot-1"
    assert state["scope_mapping"]["scope_type"] == "SYMBOL"
    assert "private_payload" not in state
    assert market["observation_references_truncated"] is False
    assert market["environment_state_references_truncated"] is False


def test_claim_bound_iis_projection_filters_exact_claim_subject_and_version(monkeypatch):
    from app.api.routes import institutional_profile_intelligence_v2 as route

    profile = SimpleNamespace(institutional_profile_id="iec-profile-100")
    exact_candidate = {
        "investigation_id": "iis-case-1",
        "claim_id": 59,
        "version_number": 1,
        "subject_reference_json": {"type": "INSTITUTION", "id": "iec-profile-100"},
        "title": "Compliance review",
        "status": "OPEN",
        "case_classification": "INTERNAL",
        "case_type": "REGULATORY",
        "detected_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
    }
    wrong_version = {**exact_candidate, "investigation_id": "iis-case-2", "version_number": 2}
    wrong_subject = {
        **exact_candidate,
        "investigation_id": "iis-case-3",
        "subject_reference_json": {"type": "INSTITUTION", "id": "another-profile"},
    }

    class FakeIIS:
        def __init__(self, db):
            pass

        def list_accessible(self, **kwargs):
            assert kwargs["claim_id"] == 59
            assert kwargs["version_number"] == 1
            assert kwargs["subject_reference"] == {"type": "INSTITUTION", "id": "iec-profile-100"}
            return [exact_candidate, wrong_version, wrong_subject]

        def get_case_detail(self, **kwargs):
            assert kwargs["investigation_id"] == "iis-case-1"
            return {
                "case": exact_candidate,
                "findings": [{"finding_id": "finding-1", "title": "Missing control record", "severity": "MEDIUM", "actor_user_id": 44}],
                "remediations": [{"remediation_id": "action-1", "title": "Obtain control record"}],
                "events": [{"event_id": "event-1", "event_type": "CASE_UPDATED", "actor_user_id": "user-unsafe"}],
            }

    monkeypatch.setattr(route, "_active_institution_subject", lambda *args, **kwargs: (object(), profile))
    monkeypatch.setattr(route, "_load_exact_subject_claim_version", lambda **kwargs: _claim())
    monkeypatch.setattr(route, "InvestigationCenterService", FakeIIS)
    monkeypatch.setattr(route, "require_case_access", lambda *args, **kwargs: True)

    result = route.get_institutional_subject_claim_version_investigations(
        workspace_id=1,
        subject_id=SUBJECT_ID,
        claim_id=59,
        version_number=1,
        access_purpose="Review exact claim version for PTL acceptance.",
        authorization=SimpleNamespace(user_id="user-100"),
        db=_db_session(),
        ucs=object(),
    )

    assert result["investigation_count"] == 1
    assert result["investigations"][0]["case"]["investigation_id"] == "iis-case-1"
    assert result["investigations"][0]["findings"][0]["finding_id"] == "finding-1"
    assert "actor_user_id" not in result["investigations"][0]["findings"][0]
    assert result["investigations"][0]["events"][0]["event_type"] == "CASE_UPDATED"
    assert "actor_user_id" not in result["investigations"][0]["events"][0]


def test_claim_bound_iis_temporal_projection_uses_exact_subject_version_and_canonical_windows(monkeypatch):
    from app.api.routes import institutional_profile_intelligence_v2 as route

    profile = SimpleNamespace(institutional_profile_id="iec-profile-100")
    exact_candidate = {
        "investigation_id": "iis-case-1",
        "claim_id": 59,
        "version_number": 1,
        "subject_reference_json": {"type": "INSTITUTION", "id": "iec-profile-100"},
        "title": "Compliance review",
        "status": "OPEN",
        "case_classification": "INTERNAL",
        "case_type": "REGULATORY",
        "detected_at": datetime(2026, 12, 24, tzinfo=timezone.utc),
    }
    wrong_version = {**exact_candidate, "investigation_id": "iis-case-2", "version_number": 2}
    wrong_subject = {
        **exact_candidate,
        "investigation_id": "iis-case-3",
        "subject_reference_json": {"type": "INSTITUTION", "id": "another-profile"},
    }

    class FakeIIS:
        def __init__(self, db):
            pass

        def list_accessible(self, **kwargs):
            assert kwargs["claim_id"] == 59
            assert kwargs["version_number"] == 1
            assert kwargs["subject_reference"] == {"type": "INSTITUTION", "id": "iec-profile-100"}
            return [exact_candidate, wrong_version, wrong_subject]

    class FakeTemporal:
        def __init__(self, db):
            pass

        def get_timeline(self, **kwargs):
            assert kwargs["workspace_id"] == 1
            assert kwargs["investigation_id"] == "iis-case-1"
            assert kwargs["actor_id"] == "user-100"
            assert kwargs["purpose"] == "Validate P10 event windows and exact claim history."
            return {
                "episode_windows": [
                    {
                        "window_id": "private-window-id",
                        "window_type": "PRE_EVENT",
                        "starts_at": datetime(2026, 10, 1, tzinfo=timezone.utc),
                        "ends_at": datetime(2026, 10, 3, tzinfo=timezone.utc),
                        "timezone": "UTC",
                        "calendar_code": "UTC_24X7",
                        "boundary_semantics": "START_INCLUSIVE_END_EXCLUSIVE",
                        "methodology_name": "Stress event review",
                        "methodology_version": "1.0",
                    },
                    {
                        "window_id": "private-window-id-2",
                        "window_type": "DURING_EVENT",
                        "starts_at": datetime(2026, 10, 3, tzinfo=timezone.utc),
                        "ends_at": datetime(2026, 10, 5, tzinfo=timezone.utc),
                        "timezone": "UTC",
                        "calendar_code": "UTC_24X7",
                        "boundary_semantics": "START_INCLUSIVE_END_EXCLUSIVE",
                        "methodology_name": "Stress event review",
                        "methodology_version": "1.0",
                    },
                    {
                        "window_id": "private-window-id-3",
                        "window_type": "POST_EVENT",
                        "starts_at": datetime(2026, 10, 5, tzinfo=timezone.utc),
                        "ends_at": datetime(2026, 10, 10, tzinfo=timezone.utc),
                        "timezone": "UTC",
                        "calendar_code": "UTC_24X7",
                        "boundary_semantics": "START_INCLUSIVE_END_EXCLUSIVE",
                        "methodology_name": "Stress event review",
                        "methodology_version": "1.0",
                    },
                ],
                "temporal_records": [
                    {
                        "temporal_record_id": "private-record-id",
                        "record_type": "OBSERVED_EVENT",
                        "title": "Market disruption observed",
                        "description": "Source-reported disruption event.",
                        "source_domain": "MARKET_ENVIRONMENT",
                        "source_timezone": "UTC",
                        "event_time_precision": "EXACT",
                        "event_occurred_at": datetime(2026, 10, 4, tzinfo=timezone.utc),
                        "canonical_reference_json": {"canonical_id": "private-source-id"},
                        "safe_context_json": {"event_category": "MARKET_DISRUPTION", "source_hash": "private-hash"},
                    }
                ],
            }

    monkeypatch.setattr(route, "_active_institution_subject", lambda *args, **kwargs: (object(), profile))
    monkeypatch.setattr(route, "_load_exact_subject_claim_version", lambda **kwargs: _claim())
    monkeypatch.setattr(route, "InvestigationCenterService", FakeIIS)
    monkeypatch.setattr(route, "TemporalReconstructionService", FakeTemporal)

    result = route.get_institutional_subject_claim_version_investigation_timeline(
        workspace_id=1,
        subject_id=SUBJECT_ID,
        claim_id=59,
        version_number=1,
        access_purpose="Validate P10 event windows and exact claim history.",
        authorization=SimpleNamespace(user_id="user-100"),
        db=_db_session(),
        ucs=object(),
    )

    assert result["pillar_number"] == 10
    assert result["investigation_count"] == 1
    assert len(result["investigations"][0]["episode_windows"]) == 3
    assert [item["window_type"] for item in result["investigations"][0]["episode_windows"]] == [
        "PRE_EVENT", "DURING_EVENT", "POST_EVENT",
    ]
    assert result["investigations"][0]["temporal_records"][0]["title"] == "Market disruption observed"
    rendered = repr(result)
    assert "private-window-id" not in rendered
    assert "private-record-id" not in rendered
    assert "private-source-id" not in rendered
    assert "private-hash" not in rendered


def test_claim_bound_iis_temporal_projection_preserves_missing_authority_state(monkeypatch):
    from app.api.routes import institutional_profile_intelligence_v2 as route

    profile = SimpleNamespace(institutional_profile_id="iec-profile-100")
    candidate = {
        "investigation_id": "iis-case-1",
        "claim_id": 59,
        "version_number": 1,
        "subject_reference_json": {"type": "INSTITUTION", "id": "iec-profile-100"},
        "title": "Compliance review",
    }

    class FakeIIS:
        def __init__(self, db):
            pass

        def list_accessible(self, **kwargs):
            return [candidate]

    class FakeTemporal:
        def __init__(self, db):
            pass

        def get_timeline(self, **kwargs):
            raise ValueError("Current approved mandate and scope records could not be resolved")

    monkeypatch.setattr(route, "_active_institution_subject", lambda *args, **kwargs: (object(), profile))
    monkeypatch.setattr(route, "_load_exact_subject_claim_version", lambda **kwargs: _claim())
    monkeypatch.setattr(route, "InvestigationCenterService", FakeIIS)
    monkeypatch.setattr(route, "TemporalReconstructionService", FakeTemporal)

    result = route.get_institutional_subject_claim_version_investigation_timeline(
        workspace_id=1,
        subject_id=SUBJECT_ID,
        claim_id=59,
        version_number=1,
        access_purpose="Validate P10 event windows and exact claim history.",
        authorization=SimpleNamespace(user_id="user-100"),
        db=_db_session(),
        ucs=object(),
    )

    case = result["investigations"][0]
    assert case["temporal_availability"] == "TEMPORAL_AUTHORITY_NOT_ESTABLISHED"
    assert case["episode_windows"] == []
    assert case["temporal_records"] == []



def test_profile_safe_relationship_edge_projection_preserves_the_complete_bounded_graph():
    from app.api.routes import institutional_profile_intelligence_v2 as route

    edges = [
        {
            "relationship": "SOURCE_METRIC_LINEAGE",
            "relationship_group": "SOURCE_METRIC_LINEAGE",
            "relationship_label": "Declares source evidence reference",
            "state": "OBSERVED",
            "source_label": f"Source {index}",
            "target_label": f"Metric {index}",
        }
        for index in range(106)
    ]

    default_projection = route._profile_safe_value(edges)
    complete_projection = route._profile_safe_value(edges, max_list_items=160)

    assert len(default_projection) == 40
    assert len(complete_projection) == 106
    assert complete_projection[0]["target_label"] == "Metric 0"
    assert complete_projection[-1]["target_label"] == "Metric 105"
