from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotAvailable
from app.services.market_environment.models.claim_context import MarketEnvironmentClaimContextSnapshot
import app.services.public_trust_layer_v2.commercial_entitlements as ptl_commercial_entitlements
from app.services.public_trust_layer_v2.services.historical_profile_intelligence_service import (
    PTLHistoricalIntelligenceNotFound,
    PTLHistoricalIntelligenceSourceUnavailable,
    _snapshot_integrity,
    get_public_claim_historical_profile_intelligence,
)
from app.services.temporal_trust_v2 import TemporalTrustService





@pytest.fixture(autouse=True)
def _use_fake_db_without_commercial_entitlement_io(monkeypatch):
    """Keep these service-projection tests independent of the entitlement database.

    The entitlement contract has dedicated integration and route-policy tests.
    This module intentionally supplies a focused ORM fake for UCS, Market
    Environment and Temporal Trust projection behavior, not an entitlement
    snapshot/grant database. Production entitlement enforcement remains enabled
    in the P03 workflow and is exercised by its dedicated contract coverage.
    """
    monkeypatch.setattr(ptl_commercial_entitlements, "entitlements_v2_enabled", lambda: False)


class FakeQuery:
    def __init__(self, value):
        self.value = value
        self.filters = []

    def filter(self, *args, **kwargs):
        self.filters.append((args, kwargs))
        return self

    def order_by(self, *args, **kwargs):
        return self

    def limit(self, *args, **kwargs):
        return self

    def first(self):
        if isinstance(self.value, list):
            return self.value[0] if self.value else None
        return self.value

    def all(self):
        return list(self.value or [])


class FakeDB:
    def __init__(self, claim, snapshot, market_rows=None):
        self.claim = claim
        self.snapshot = snapshot
        self.market_rows = list(market_rows or [])
        self.queried = []

    def query(self, *models):
        if len(models) > 1:
            # Mirror the compact JSONB objects produced by the query. Retain the
            # selected SQL expressions so a test can guard against whole-member reads.
            self.queried.append(UCSClaimSnapshotAvailable)
            self.snapshot_projection_expressions = models
            if self.snapshot is None:
                return FakeQuery(None)
            bundle = self.snapshot.bundle_json or {}

            def selected_member(name, fields):
                value = bundle.get(name)
                if not isinstance(value, dict):
                    return {}
                return {field: value.get(field) for field in fields}

            projected = SimpleNamespace(
                workspace_id=getattr(self.snapshot, "workspace_id", None),
                claim_id=getattr(self.snapshot, "claim_id", None),
                version_number=getattr(self.snapshot, "version_number", None),
                composite_snapshot_id=getattr(self.snapshot, "composite_snapshot_id", None),
                generated_at=getattr(self.snapshot, "generated_at", None),
                performance_snapshot_id=getattr(self.snapshot, "performance_snapshot_id", None),
                evidence_snapshot_id=getattr(self.snapshot, "evidence_snapshot_id", None),
                snapshot_revision_id=getattr(self.snapshot, "snapshot_revision_id", None),
                source_relation=getattr(self.snapshot, "source_relation", None),
                provenance_status=getattr(self.snapshot, "provenance_status", None),
                is_current=getattr(self.snapshot, "is_current", False),
                source_claim_hash=getattr(self.snapshot, "source_claim_hash", None),
                bundle_composite_snapshot_id=bundle.get("composite_snapshot_id"),
                claim_intelligence=selected_member("claim_intelligence", ("period_start", "period_end")),
                observed_scope=selected_member("observed_scope", (
                    "period_start", "period_end", "resolution_status",
                    "registry_evidence_ids", "timeline_events",
                )),
                analytics=selected_member("analytics", (
                    "domain_output_states", "domain_outputs", "domain_output_metadata",
                    "analytics_version", "generated_at",
                )),
                evidence=selected_member("evidence", (
                    "required_evidence_coverage_ratio", "eligible_evidence_class_coverage_ratio",
                    "object_coverage_ratio", "reconciliation_status", "freshness_status",
                    "missing_required_requirement_count", "required_requirement_count",
                    "registered_object_count", "evidence_count", "eligible_count", "coverage_basis",
                )),
                performance=selected_member("performance", ("available", "version", "generated_at")),
            )
            return FakeQuery(projected)
        model = models[0]
        self.queried.append(model)
        if model is UCSClaim:
            claim = self.claim
            if claim is not None and not (
                int(getattr(claim, "workspace_id", -1)) == 7
                and int(getattr(claim, "id", -1)) == 41
                and int(getattr(claim, "version_number", -1)) == 3
                and str(getattr(claim, "lifecycle", "")).upper() == "LOCKED"
                and str(getattr(claim, "visibility", "")).upper() == "PUBLIC"
            ):
                claim = None
            return FakeQuery(claim)
        if model is MarketEnvironmentClaimContextSnapshot:
            return FakeQuery(self.market_rows)
        raise AssertionError(f"Unexpected query model: {model}")


def _claim(**overrides):
    values = {
        "workspace_id": 7,
        "id": 41,
        "version_number": 3,
        "name": "Institutional Track Record",
        "claim_type": "TRADING",
        "lifecycle": "LOCKED",
        "visibility": "PUBLIC",
        "canonical_json": {
            "scope": {
                "period_start": "2025-01-01",
                "period_end": "2025-12-31",
                "strategies": ["strategy-alpha"],
                "account_ids": ["acct-opaque-1"],
            }
        },
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _temporal_event(**overrides):
    value = {
        "event_id": "opaque-temporal-event-id",
        "event_type": "ANALYTICAL_OUTPUT_CHANGE_OBSERVED",
        "source_type": "DAS",
        "effective_at": "2025-10-01T11:00:00+00:00",
        "observed_at": "2025-10-01T11:01:00+00:00",
        "before_state": {"timestamp": "2025-09-30T11:00:00+00:00", "value": -0.02, "unit": "%"},
        "after_state": {"timestamp": "2025-10-01T11:00:00+00:00", "value": -0.05, "unit": "%"},
        "metadata": {
            "claim_id": 41,
            "version_number": 3,
            "metric_key": "drawdown_series",
            "owner": "DAS",
            "observation_origin": "CANONICAL_NATIVE_SERIES",
            "comparison_basis": "EXPLICIT_SOURCE_TIMESTAMPS_WITHIN_ONE_NATIVE_SERIES",
            "materiality_assessment": "NOT_ASSESSED",
            "observation_only": True,
            "measurement": {"unit": "%", "display_unit": "%", "methodology": "Source-native drawdown series."},
        },
    }
    value.update(overrides)
    return value


def _market_payload(*, workspace_id=7, claim_id=41, version_number=3, global_fallback=False):
    return {
        "claim": {"workspace_id": workspace_id, "claim_id": claim_id, "version_number": version_number},
        "relevance": {"status": "RESOLVED"},
        "market_context": {
            "status": "AVAILABLE",
            "scope_resolution": {"status": "EXACT_SCOPE", "global_fallback_used": global_fallback},
            "states": [
                {
                    "dimension_name": "Inflation conditions",
                    "state_label": "ELEVATED",
                    "directional_state": "RISING",
                    "confidence_band": "MEDIUM",
                    "as_of_date": "2025-06-30",
                    "generated_at": "2025-07-01T08:00:00+00:00",
                    "series_observed": 8,
                    "series_expected": 10,
                    "freshness_status": "CURRENT",
                    "coherence_status": "COHERENT",
                    "methodology_version": "ME-STATE-2.1",
                    "state_id": "private-state-id",
                }
            ],
            "observations": [
                {
                    "series_name": "Consumer price index",
                    "dimension_name": "Inflation",
                    "provider_name": "Official Statistics Provider",
                    "dataset_name": "CPI monthly",
                    "period": "2025-06-01",
                    "period_end": "2025-06-30",
                    "observed_at": "2025-07-01T07:30:00+00:00",
                    "value": "5.2",
                    "unit": "% y/y",
                    "vintage_date": "2025-07-01",
                    "released_at": "2025-07-01T07:00:00+00:00",
                    "revision_number": 2,
                    "observation_id": "private-observation-id",
                }
            ],
            "limitations": ["Market context is scoped to the selected claim period."],
            "causal_attribution": None,
        },
        "universal_market_score": None,
        "causal_attribution": None,
    }


def _market_row(payload=None, *, workspace_id=7, claim_id=41, version_number=3, snapshot_version=2, stored_hash=None):
    payload = payload or _market_payload()
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")).hexdigest()
    return SimpleNamespace(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        snapshot_version=snapshot_version,
        context_payload=payload,
        snapshot_hash=stored_hash or digest,
        context_status="AVAILABLE",
        scope_period_start=date(2025, 1, 1),
        scope_period_end=date(2025, 12, 31),
        created_at=datetime(2025, 7, 1, tzinfo=timezone.utc),
    )


def _snapshot(bundle_overrides=None):
    bundle = {
        "composite_snapshot_id": "opaque-composite-snapshot",
        "generated_at": "2025-12-31T23:00:00+00:00",
        "claim_intelligence": {"period_start": "2025-01-01", "period_end": "2025-12-31"},
        "observed_scope": {
            "period_start": "2025-01-01",
            "period_end": "2025-12-30",
            "resolution_status": "OBSERVED",
            "registry_evidence_ids": ["registry-object-1"],
            "timeline_summary": {"records_with_timeline_temporal_basis": 1},
            "timeline_events": [
                {
                    "registry_object_id": "registry-object-1",
                    "title": "Statement received",
                    "event_kind": "STATEMENT_RECEIVED",
                    "evidence_type": "FINANCIAL_STATEMENT",
                    "source_system_id": "private-source-system-id",
                    "source_connection_id": "private-connection-id",
                    "source_event_time": "2025-04-02T09:00:00+00:00",
                    "source_observed_at": "2025-04-02T09:05:00+00:00",
                    "evidence_period_start": "2025-04-01",
                    "evidence_period_end": "2025-04-30",
                    "ingested_at": "2025-04-02T09:10:00+00:00",
                    "temporal_basis": "SOURCE_EVENT_TIME",
                    "temporal_confidence": "SOURCE_DECLARED",
                    "eligibility_state": "ELIGIBLE_IN_MATERIALIZED_SCOPE",
                },
                {
                    "registry_object_id": "registry-object-not-linked",
                    "title": "Should not be shown",
                    "source_event_time": "2025-04-03T09:00:00+00:00",
                },
            ],
        },
        "analytics": {
            "analytics_version": "DAS-2.4",
            "generated_at": "2025-12-31T22:30:00+00:00",
            "domain_output_states": {
                "capital_base_series": "COMPUTED",
                "drawdown_series": "COMPUTED",
                "drawdown_duration": "COMPUTED",
            },
            "domain_outputs": {
                "capital_base_series": [
                    {"timestamp": "2025-01-01T00:00:00+00:00", "value": 100000},
                    {"timestamp": "2025-02-01T00:00:00+00:00", "value": 98000},
                ],
                "drawdown_series": [
                    {"timestamp": "2025-01-01T00:00:00+00:00", "value": 0},
                    {"timestamp": "2025-02-01T00:00:00+00:00", "value": -0.02},
                ],
                "drawdown_duration": 31,
            },
            "domain_output_metadata": {
                "capital_base_series": {
                    "source": "DAS",
                    "unit": "CURRENCY",
                    "methodology": "Timestamp-aligned capital base observations.",
                    "required_inputs": ["EQUITY"],
                    "source_evidence": ["EQUITY"],
                },
                "drawdown_series": {
                    "source": "DAS",
                    "unit": "%",
                    "display_unit": "%",
                    "methodology": "Equity-to-running-peak drawdown over explicit equity timestamps.",
                    "required_inputs": ["EQUITY"],
                    "source_evidence": ["EQUITY"],
                },
                "drawdown_duration": {
                    "source": "DAS",
                    "unit": "DAYS",
                    "methodology": "Duration within canonical drawdown observations.",
                },
            },
        },
        "evidence": {
            "required_evidence_coverage_ratio": 0.8,
            "eligible_evidence_class_coverage_ratio": 0.75,
            "object_coverage_ratio": 0.9,
            "reconciliation_status": "PARTIAL",
            "missing_required_requirement_count": 1,
            "required_requirement_count": 5,
            "evidence_count": 1,
            "registered_object_count": 1,
            "eligible_count": 1,
            "coverage_basis": "CANONICAL_UCS_REQUIRED_REQUIREMENT_COVERAGE",
        },
        "performance": {"available": True, "version": "TPS-3.0", "generated_at": "2025-12-31T22:00:00+00:00", "net_profit": 2500},
    }
    if bundle_overrides:
        for key, value in bundle_overrides.items():
            bundle[key] = value
    return SimpleNamespace(
        workspace_id=7,
        claim_id=41,
        version_number=3,
        composite_snapshot_id="opaque-composite-snapshot",
        generated_at=datetime(2025, 12, 31, tzinfo=timezone.utc),
        performance_snapshot_id="private-performance-snapshot-id",
        evidence_snapshot_id="private-evidence-snapshot-id",
        snapshot_revision_id="revision-41-v3",
        source_relation="REVISION",
        provenance_status="CURRENT_HASH_MATCH",
        is_current=True,
        source_claim_hash="a" * 64,
        bundle_json=bundle,
    )


def _call(monkeypatch, *, claim=None, snapshot=None, market_rows=None, temporal_events=None, **kwargs):
    claim = claim or _claim()
    snapshot = snapshot or _snapshot()
    db = FakeDB(claim, snapshot, market_rows if market_rows is not None else [_market_row()])
    events = list(temporal_events if temporal_events is not None else [_temporal_event()])
    monkeypatch.setattr(TemporalTrustService, "list_trust_intelligence_events", lambda self, **filters: tuple(events))
    return get_public_claim_historical_profile_intelligence(
        db,
        workspace_id=7,
        claim_id=41,
        version_number=3,
        **kwargs,
    ), db


def test_snapshot_hash_is_verified_without_display_text_redaction():
    payload = _market_payload()
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")).hexdigest()
    assert len(digest) == 64
    assert _snapshot_integrity(payload, digest) is True
    assert _snapshot_integrity(payload, "f" * 64) is False


def test_snapshot_query_selects_only_consumed_jsonb_member_fields(monkeypatch):
    _, db = _call(monkeypatch)
    expressions = db.snapshot_projection_expressions
    compiled = [
        str(expression.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        ))
        for expression in expressions
    ]
    compact_objects = [item for item in compiled if "jsonb_build_object" in item]
    assert len(compact_objects) == 5

    # The five member projections are appended in the fixed query order:
    # claim intelligence, observed scope, analytics, evidence, performance.
    claim_intelligence_sql, observed_scope_sql, analytics_sql, evidence_sql, performance_sql = compact_objects

    assert "'period_start'" in claim_intelligence_sql
    assert "'period_end'" in claim_intelligence_sql
    assert "'timeline_events'" in observed_scope_sql
    assert "'registry_evidence_ids'" in observed_scope_sql
    assert "'timeline_summary'" not in observed_scope_sql
    assert "'domain_outputs'" in analytics_sql
    assert "'domain_output_metadata'" in analytics_sql
    assert "'domain_output_states'" in analytics_sql
    assert "'required_evidence_coverage_ratio'" in evidence_sql
    assert "'coverage_basis'" in evidence_sql
    assert "'available'" in performance_sql
    assert "'version'" in performance_sql


def test_historical_projection_uses_exact_claim_version_and_builds_five_distinct_tracks(monkeypatch):
    result, db = _call(monkeypatch)
    assert db.queried == [UCSClaim, UCSClaimSnapshotAvailable, MarketEnvironmentClaimContextSnapshot]
    assert result["claim"]["claim_id"] == 41
    assert result["claim"]["version_number"] == 3
    assert result["claim"]["lifecycle"] == "LOCKED"
    assert result["claim"]["visibility"] == "PUBLIC"
    assert set(result["tracks"]) == {"market_state", "strategy_performance", "drawdown_recovery", "material_events", "evidence_coverage"}
    assert result["tracks"]["market_state"]["status"] == "AVAILABLE"
    assert result["tracks"]["drawdown_recovery"]["series"][0]["status"] == "AVAILABLE"
    assert result["tracks"]["evidence_coverage"]["required_evidence_coverage_ratio"] == 0.8


def test_capital_observations_are_not_mislabelled_as_performance_returns(monkeypatch):
    result, _ = _call(monkeypatch)
    track = result["tracks"]["strategy_performance"]
    assert track["status"] == "PERFORMANCE_SERIES_NOT_ESTABLISHED"
    assert track["capital_base_observations"]["metric_key"] == "capital_base_series"
    assert track["return_series"] == []
    assert track["return_basis"] == "NOT_ESTABLISHED_BY_THIS_SNAPSHOT_PROJECTION"
    assert track["scalar_performance_values_disclosed"] is False
    assert result["interpretation_guardrails"]["twr_mwr_interchangeable"] is False


def test_market_snapshot_hash_and_payload_identity_are_both_required(monkeypatch):
    valid = _market_row()
    altered = _market_row(stored_hash="0" * 64)
    mismatch_payload = _market_payload(claim_id=42)
    mismatch = _market_row(payload=mismatch_payload)
    result, _ = _call(monkeypatch, market_rows=[valid, altered, mismatch])
    assert result["tracks"]["market_state"]["snapshot_integrity_failures"] == 2
    assert result["tracks"]["market_state"]["status"] == "AVAILABLE"
    assert result["tracks"]["market_state"]["points"]
    assert result["tracks"]["market_state"]["snapshot_versions"] == [2, 2, 2]


def test_global_fallback_market_context_is_not_disclosed(monkeypatch):
    row = _market_row(payload=_market_payload(global_fallback=True))
    result, _ = _call(monkeypatch, market_rows=[row])
    assert result["tracks"]["market_state"]["status"] == "EXACT_SCOPE_NOT_ESTABLISHED"
    assert result["tracks"]["market_state"]["points"] == []


def test_unlinked_source_timeline_records_and_opaque_source_ids_are_withheld(monkeypatch):
    result, _ = _call(monkeypatch)
    items = result["register"]["items"]
    source_items = [item for item in items if item["record_type"] == "SOURCE_EVIDENCE_OBSERVATION"]
    assert len(source_items) == 1
    assert source_items[0]["title"] == "Statement received"
    assert source_items[0]["registered_at"] == "2025-04-02T09:10:00+00:00"
    rendered = repr(result)
    assert "registry-object-1" not in rendered
    assert "private-source-system-id" not in rendered
    assert "private-connection-id" not in rendered
    assert "Should not be shown" not in rendered


def test_source_metric_reports_keep_their_source_category_and_measurement_fields(monkeypatch):
    snapshot = _snapshot()
    snapshot.bundle_json["observed_scope"]["registry_evidence_ids"].append("registry-metric-1")
    snapshot.bundle_json["observed_scope"]["timeline_events"].append({
        "registry_object_id": "registry-metric-1",
        "title": "Source metric: filing_completion_ratio",
        "category": "SOURCE_METRIC_REPORT",
        "evidence_type": "SOURCE_METRIC",
        "source_metric_key": "filing_completion_ratio",
        "source_metric_value": "0.93",
        "source_metric_unit": "ratio",
        "source_metric_dimension": "regulatory filings",
        "source_event_time": "2025-04-04T09:00:00+00:00",
        "source_observed_at": "2025-04-04T09:01:00+00:00",
        "ingested_at": "2025-04-04T09:05:00+00:00",
        "temporal_basis": "SOURCE_EVENT_TIME",
        "temporal_confidence": "SOURCE_DECLARED",
        "eligibility_state": "ELIGIBLE_IN_MATERIALIZED_SCOPE",
    })
    result, _ = _call(monkeypatch, snapshot=snapshot)
    item = next(item for item in result["register"]["items"] if item["record_type"] == "SOURCE_METRIC_REPORT")
    assert item["source_category"] == "SOURCE_METRIC_REPORT"
    assert item["event_kind"] == "SOURCE_METRIC_REPORT"
    assert item["source_metric_key"] == "filing_completion_ratio"
    assert item["source_metric_value"] == 0.93
    assert item["source_metric_unit"] == "ratio"
    assert item["source_metric_dimension"] == "regulatory filings"
    assert item["support_kind"] == "SOURCE_REPORTED_METRIC"
    assert item["materiality"] == "NOT_ASSESSED"
    assert item["claim_verification"] == "NOT_A_TVS_VERIFICATION_RESULT"
    assert result["tracks"]["material_events"]["source_observation_count"] == 2
    assert result["tracks"]["material_events"]["source_evidence_observation_count"] == 1
    assert result["tracks"]["material_events"]["source_metric_report_count"] == 1


def test_market_observation_remains_a_distinct_source_observation_not_causal_evidence(monkeypatch):
    result, _ = _call(monkeypatch)
    item = next(item for item in result["register"]["items"] if item["record_type"] == "MARKET_OBSERVATION")
    assert item["value"] == 5.2
    assert item["unit"] == "% y/y"
    assert item["support_kind"] == "SOURCE_REPORTED_OBSERVATION"
    assert item["causal_attribution"] == "NOT_ESTABLISHED"
    assert item["claim_verification"] == "NOT_A_TVS_VERIFICATION_RESULT"


def test_temporal_events_are_exact_claim_version_and_allowlist_filtered(monkeypatch):
    wrong_claim = _temporal_event(metadata={"claim_id": 99, "version_number": 3, "metric_key": "drawdown_series", "owner": "DAS"})
    wrong_version = _temporal_event(metadata={"claim_id": 41, "version_number": 9, "metric_key": "drawdown_series", "owner": "DAS"})
    wrong_metric = _temporal_event(metadata={"claim_id": 41, "version_number": 3, "metric_key": "private_metric", "owner": "DAS"})
    result, _ = _call(monkeypatch, temporal_events=[_temporal_event(), wrong_claim, wrong_version, wrong_metric])
    records = [item for item in result["register"]["items"] if item["record_type"] == "ANALYTICAL_OUTPUT_CHANGE_OBSERVED"]
    assert len(records) == 1
    assert records[0]["metric_key"] == "drawdown_series"
    assert records[0]["materiality_assessment"] == "NOT_ASSESSED"
    assert records[0]["causal_attribution"] == "NOT_ESTABLISHED"


def test_timeline_filters_are_applied_consistently_to_all_tracks(monkeypatch):
    result, _ = _call(monkeypatch, start_date=date(2025, 4, 1), end_date=date(2025, 4, 30))
    assert result["time_axis"]["selected_start_date"] == "2025-04-01"
    assert result["time_axis"]["selected_end_date"] == "2025-04-30"
    assert all(item["record_type"] != "MARKET_OBSERVATION" for item in result["register"]["items"])
    assert result["tracks"]["strategy_performance"]["capital_base_observations"] is None
    assert result["tracks"]["strategy_performance"]["capital_base_observations_status"] == "NO_POINTS_IN_SELECTED_TIME_WINDOW"


def test_register_record_type_filter_and_pagination_are_bounded(monkeypatch):
    result, _ = _call(monkeypatch, record_type="SOURCE_EVIDENCE_OBSERVATION", page=1, page_size=1)
    assert result["register"]["filters"]["record_type"] == "SOURCE_EVIDENCE_OBSERVATION"
    assert len(result["register"]["items"]) == 1
    assert result["register"]["pagination"]["total_filtered_records"] == 1
    with pytest.raises(ValueError):
        _call(monkeypatch, record_type="UNRECOGNIZED_RECORD")
    with pytest.raises(ValueError):
        _call(monkeypatch, page_size=101)


def test_non_locked_or_non_public_claim_version_is_not_found(monkeypatch):
    with pytest.raises(PTLHistoricalIntelligenceNotFound):
        _call(monkeypatch, claim=_claim(visibility="INTERNAL"))
    with pytest.raises(PTLHistoricalIntelligenceNotFound):
        _call(monkeypatch, claim=_claim(lifecycle="DRAFT"))


def test_missing_or_mismatched_ucs_snapshot_is_source_unavailable(monkeypatch):
    with pytest.raises(PTLHistoricalIntelligenceSourceUnavailable):
        _call(monkeypatch, snapshot=SimpleNamespace(bundle_json={}, composite_snapshot_id="x"))
    mismatched = _snapshot({"composite_snapshot_id": "another-snapshot"})
    with pytest.raises(PTLHistoricalIntelligenceSourceUnavailable):
        _call(monkeypatch, snapshot=mismatched)


def test_projection_never_creates_episode_windows_materiality_or_publication(monkeypatch):
    result, _ = _call(monkeypatch)
    assert result["episode_windows"]["status"] == "NOT_ESTABLISHED"
    assert result["episode_windows"]["windows"] == []
    assert result["historical_findings"]["status"] == "NOT_ESTABLISHED_AS_MATERIAL_FINDINGS"
    assert result["disclosure"]["external_access_enabled"] is False
    assert result["disclosure"]["publication_snapshot_created"] is False
    assert result["disclosure"]["recipient_grant_created"] is False
    assert result["interpretation_guardrails"]["ptl_calculated_metrics"] is False


def test_market_snapshot_history_is_kept_in_chronological_order(monkeypatch):
    rows = [_market_row(snapshot_version=4), _market_row(snapshot_version=2), _market_row(snapshot_version=3)]
    result, _ = _call(monkeypatch, market_rows=rows)
    assert result["tracks"]["market_state"]["snapshot_versions"] == [2, 3, 4]


def test_invalid_ratio_and_count_values_do_not_become_coverage_or_zero(monkeypatch):
    snapshot = _snapshot({"evidence": {
        "required_evidence_coverage_ratio": 1.5,
        "eligible_evidence_class_coverage_ratio": -0.1,
        "object_coverage_ratio": "NaN",
        "reconciliation_status": "NOT_ASSESSED",
        "required_requirement_count": -5,
        "missing_required_requirement_count": None,
    }})
    result, _ = _call(monkeypatch, snapshot=snapshot)
    coverage = result["tracks"]["evidence_coverage"]
    assert coverage["status"] == "NOT_ASSESSED"
    assert coverage["required_evidence_coverage_ratio"] is None
    assert coverage["eligible_evidence_class_coverage_ratio"] is None
    assert coverage["object_coverage_ratio"] is None
    assert coverage["required_requirement_count"] is None
    assert coverage["missing_required_requirement_count"] is None


def test_claim_scope_identifiers_are_not_disclosed_as_lists(monkeypatch):
    result, _ = _call(monkeypatch)
    assert "declared_strategy_scope" not in result["claim"]
    assert "strategy-alpha" not in repr(result)
    assert "acct-opaque-1" not in repr(result)
    assert result["claim"]["declared_strategy_scope_count"] == 1
    assert result["claim"]["declared_account_scope_disclosed"] is False


def test_chronology_precision_discloses_mixed_timestamp_basis(monkeypatch):
    row = _market_row()
    row.context_payload = _market_payload()
    row.context_payload["market_context"]["observations"][0]["period"] = "2025-06-01"
    row.snapshot_hash = hashlib.sha256(json.dumps(row.context_payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")).hexdigest()
    result, _ = _call(monkeypatch, market_rows=[row])
    assert result["time_axis"]["chronology_precision"] == "MIXED_EXPLICIT_INSTANTS_AND_SOURCE_LOCAL_OR_DATE_ONLY_VALUES"


def test_uuid_registry_scope_membership_is_compared_without_display_redaction(monkeypatch):
    registry_id = "11111111-2222-4333-8444-555555555555"
    snapshot = _snapshot()
    snapshot.bundle_json["observed_scope"]["registry_evidence_ids"] = [registry_id]
    snapshot.bundle_json["observed_scope"]["timeline_events"][0]["registry_object_id"] = registry_id
    result, _ = _call(monkeypatch, snapshot=snapshot)
    source_items = [item for item in result["register"]["items"] if item["record_type"] == "SOURCE_EVIDENCE_OBSERVATION"]
    assert len(source_items) == 1
    assert registry_id not in repr(result)


def test_distinct_uuid_composite_snapshot_ids_do_not_compare_equal_after_redaction(monkeypatch):
    snapshot = _snapshot({"composite_snapshot_id": "11111111-2222-4333-8444-555555555555"})
    snapshot.composite_snapshot_id = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    with pytest.raises(PTLHistoricalIntelligenceSourceUnavailable):
        _call(monkeypatch, snapshot=snapshot)
