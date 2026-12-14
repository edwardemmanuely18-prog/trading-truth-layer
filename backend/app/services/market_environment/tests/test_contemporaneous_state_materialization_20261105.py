from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from app.services.market_environment.context.market_scope import (
    canonical_scope_descriptor,
    scope_code_for_descriptor,
    scope_identity,
    series_is_applicable_to_scope,
)
from app.services.market_environment.state.contemporaneous_materialization import (
    ContemporaneousDimensionStateMaterializer,
    DEFAULT_SCHEDULED_TIME_UTC,
)


def _claim(**overrides):
    values = {
        "jurisdictions": ("US",),
        "asset_classes": ("FX",),
        "symbols": ("EURUSD",),
        "currencies": ("USD", "EUR"),
        "strategies": (),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_scope_identity_is_deterministic_and_order_independent():
    first = _claim(jurisdictions=("US", "GB"), currencies=("USD", "EUR"))
    second = _claim(jurisdictions=("gb", "us"), currencies=("eur", "usd"))
    assert scope_identity(first)[0] == scope_identity(second)[0]
    assert scope_identity(first)[0].startswith("SCOPE:")


def test_empty_canonical_scope_resolves_to_global():
    claim = _claim(jurisdictions=(), asset_classes=(), symbols=(), currencies=(), strategies=())
    descriptor = canonical_scope_descriptor(claim)
    assert descriptor["scope_type"] == "GLOBAL"
    assert scope_code_for_descriptor(descriptor) == "GLOBAL"


def test_scoped_series_requires_explicit_scope_profile():
    descriptor = canonical_scope_descriptor(_claim())
    series = SimpleNamespace(series_metadata={})
    assert series_is_applicable_to_scope(series, descriptor) is False


def test_scoped_series_with_matching_profile_is_included():
    descriptor = canonical_scope_descriptor(_claim())
    series = SimpleNamespace(series_metadata={"market_scope": {"jurisdictions": ["US"], "asset_classes": ["FX"]}})
    assert series_is_applicable_to_scope(series, descriptor) is True


def test_scoped_series_with_conflicting_profile_is_excluded():
    descriptor = canonical_scope_descriptor(_claim())
    series = SimpleNamespace(series_metadata={"market_scope": {"jurisdictions": ["US"], "asset_classes": ["METALS"]}})
    assert series_is_applicable_to_scope(series, descriptor) is False


def test_global_profile_is_explicitly_universal():
    descriptor = canonical_scope_descriptor(_claim())
    series = SimpleNamespace(series_metadata={"market_scope": "GLOBAL"})
    assert series_is_applicable_to_scope(series, descriptor) is True


def test_raw_scope_tag_is_supported():
    descriptor = canonical_scope_descriptor(_claim())
    series = SimpleNamespace(series_metadata={"scope_applicability": ["JURISDICTION:US", "ASSET_CLASS:FX"]})
    assert series_is_applicable_to_scope(series, descriptor) is True


def test_daily_schedule_defaults_to_2330_utc():
    assert DEFAULT_SCHEDULED_TIME_UTC.isoformat() == "23:30:00"


class _Result:
    def __init__(self, scalar=None, rows=None):
        self.scalar = scalar
        self.rows = rows or []

    def scalar_one_or_none(self):
        return self.scalar

    def scalars(self):
        return self

    def all(self):
        return self.rows


class _FakeDB:
    def __init__(self, results):
        self.results = list(results)
        self.flush = Mock()

    def execute(self, _statement):
        return self.results.pop(0)


def test_materialization_is_idempotent_for_same_scope_and_utc_date():
    generated = datetime.now(timezone.utc)
    scope_payload = {
        "scope_descriptor": {"scope_type": "GLOBAL"},
        "scope_mapping": {"applicable_series_count": 1},
        "temporal_eligibility": {"eligible": 1, "unknown": 0, "future": 0},
    }
    existing = SimpleNamespace(
        snapshot_id="snapshot-existing",
        generated_at=generated,
        dimension_code="MONETARY_POLICY",
        state_payload=scope_payload,
    )
    second = SimpleNamespace(
        snapshot_id="snapshot-existing",
        dimension_code="MONETARY_POLICY",
        state_payload=scope_payload,
    )
    db = _FakeDB([
        _Result(rows=["MONETARY_POLICY"]),
        _Result(scalar=existing),
        _Result(rows=[existing, second]),
    ])
    materializer = ContemporaneousDimensionStateMaterializer(db)
    materializer.snapshot_service.create_snapshot = Mock()
    profile = SimpleNamespace(
        scope_code="GLOBAL",
        scope_definition={"scope_type": "GLOBAL"},
        dimension_codes=["MONETARY_POLICY"],
        last_materialized_date=None,
        last_materialized_at=None,
        last_snapshot_id=None,
        last_status="NOT_RUN",
        last_error=None,
        scheduled_time_utc=DEFAULT_SCHEDULED_TIME_UTC,
    )

    result = materializer.materialize_profile(profile, now=generated)

    assert result["status"] == "ALREADY_MATERIALIZED"
    assert result["already_materialized"] is True
    assert result["state_record_count"] == 2
    assert profile.last_materialized_date == generated.date()
    materializer.snapshot_service.create_snapshot.assert_not_called()


def test_materializer_requests_only_current_utc_date_and_marks_old_claim_ineligible():
    now = datetime.now(timezone.utc)
    db = _FakeDB([_Result(rows=["MONETARY_POLICY"]), _Result(scalar=None)])
    materializer = ContemporaneousDimensionStateMaterializer(db)
    materializer.snapshot_service.create_snapshot = Mock(return_value={
        "snapshot_id": "snapshot-current",
        "generated_at": now.isoformat(),
        "dimension_count": 1,
        "state_record_count": 1,
        "temporal_eligibility": {"eligible": 4, "unknown": 2, "future": 0},
        "methodology_version": "ME-STATE-1.0",
    })
    profile = SimpleNamespace(
        id="profile-1",
        scope_code="GLOBAL",
        scope_definition={"scope_type": "GLOBAL"},
        dimension_codes=["MONETARY_POLICY"],
        last_materialized_date=None,
        last_materialized_at=None,
        last_snapshot_id=None,
        last_status="NOT_RUN",
        last_error=None,
        scheduled_time_utc=DEFAULT_SCHEDULED_TIME_UTC,
    )

    result = materializer.materialize_profile(profile, now=now)
    call = materializer.snapshot_service.create_snapshot.call_args.kwargs

    assert result["status"] == "MATERIALIZED"
    assert call["as_of_date"] == now.date()
    assert call["contemporaneous"] is True
    assert profile.last_materialized_date == now.date()


def test_claim_context_scope_resolution_does_not_fall_back_to_global_state():
    from datetime import date
    from app.services.market_environment.context.context_resolver import ClaimMarketContextResolver
    from app.services.market_environment.models import (
        MarketEnvironmentDimension,
        MarketEnvironmentSeries,
        MarketEnvironmentObservation,
        MarketEnvironmentDataset,
        MarketEnvironmentSource,
        MarketEnvironmentRelease,
        MarketEnvironmentState,
    )

    dimension = SimpleNamespace(dimension_code="MONETARY_POLICY", display_name="Monetary Policy")
    series = SimpleNamespace(id="series-1", dimension_code="MONETARY_POLICY", dataset_id=None)
    global_state = SimpleNamespace(
        id="state-global", snapshot_id="snapshot-global", scope_code="GLOBAL",
        dimension_code="MONETARY_POLICY", as_of_date=date(2026, 10, 30),
        generated_at=datetime(2026, 10, 30, 22, 0, tzinfo=timezone.utc),
        state_label="OBSERVED", directional_state="NOT_ASSESSED", confidence_band="NOT_ESTABLISHED",
        series_observed=1, series_expected=1, freshness_status="OBSERVED",
        coherence_status="NOT_ASSESSED", methodology_version="ME-STATE-1.0",
    )

    class _ScopeAwareDB:
        def execute(self, statement):
            entity = statement.column_descriptions[0].get("entity")
            if entity is MarketEnvironmentDimension:
                rows = [dimension]
            elif entity is MarketEnvironmentSeries:
                rows = [series]
            elif entity is MarketEnvironmentObservation:
                rows = []
            elif entity is MarketEnvironmentDataset:
                rows = []
            elif entity is MarketEnvironmentSource:
                rows = []
            elif entity is MarketEnvironmentRelease:
                rows = []
            elif entity is MarketEnvironmentState:
                params = statement.compile().params
                requested_scope = next((value for value in params.values() if isinstance(value, str) and value.startswith("SCOPE:")), None)
                rows = [global_state] if requested_scope == "GLOBAL" else []
            else:
                rows = []
            return _Result(rows=rows)

    claim = _claim()
    claim.period_start = date(2026, 10, 1)
    claim.period_end = date(2026, 10, 31)
    resolved = ClaimMarketContextResolver(_ScopeAwareDB()).resolve(
        claim,
        {"status": "RESOLVED", "dimension_codes": ["MONETARY_POLICY"], "limitations": []},
    )

    assert resolved["states"] == []
    assert resolved["scope_resolution"]["status"] == "NO_EXACT_SCOPE_STATE"
    assert resolved["scope_resolution"]["global_fallback_used"] is False
    assert resolved["scope_resolution"]["requested_scope_code"].startswith("SCOPE:")


def test_global_claim_context_resolves_global_state():
    from datetime import date
    from app.services.market_environment.context.context_resolver import ClaimMarketContextResolver
    from app.services.market_environment.models import (
        MarketEnvironmentDimension,
        MarketEnvironmentSeries,
        MarketEnvironmentObservation,
        MarketEnvironmentDataset,
        MarketEnvironmentSource,
        MarketEnvironmentRelease,
        MarketEnvironmentState,
    )

    dimension = SimpleNamespace(dimension_code="MONETARY_POLICY", display_name="Monetary Policy")
    series = SimpleNamespace(id="series-1", dimension_code="MONETARY_POLICY", dataset_id=None)
    global_state = SimpleNamespace(
        id="state-global", snapshot_id="snapshot-global", scope_code="GLOBAL",
        dimension_code="MONETARY_POLICY", as_of_date=date(2026, 10, 30),
        generated_at=datetime(2026, 10, 30, 22, 0, tzinfo=timezone.utc),
        state_label="OBSERVED", directional_state="NOT_ASSESSED", confidence_band="NOT_ESTABLISHED",
        series_observed=1, series_expected=1, freshness_status="OBSERVED",
        coherence_status="NOT_ASSESSED", methodology_version="ME-STATE-1.0",
    )

    class _GlobalDB:
        def execute(self, statement):
            entity = statement.column_descriptions[0].get("entity")
            if entity is MarketEnvironmentDimension:
                rows = [dimension]
            elif entity is MarketEnvironmentSeries:
                rows = [series]
            elif entity is MarketEnvironmentState:
                rows = [global_state]
            elif entity in {MarketEnvironmentObservation, MarketEnvironmentDataset, MarketEnvironmentSource, MarketEnvironmentRelease}:
                rows = []
            else:
                rows = []
            return _Result(rows=rows)

    claim = _claim(jurisdictions=(), asset_classes=(), symbols=(), currencies=(), strategies=())
    claim.period_start = date(2026, 10, 1)
    claim.period_end = date(2026, 10, 31)
    resolved = ClaimMarketContextResolver(_GlobalDB()).resolve(
        claim,
        {"status": "RESOLVED", "dimension_codes": ["MONETARY_POLICY"], "limitations": []},
    )

    assert resolved["scope_resolution"]["requested_scope_code"] == "GLOBAL"
    assert resolved["scope_resolution"]["status"] == "MATCHED"
    assert len(resolved["states"]) == 1


def test_scope_descriptor_type_cannot_be_spoofed_to_global():
    descriptor = {
        "schema_version": 1,
        "scope_type": "GLOBAL",
        "jurisdictions": ["US"],
        "asset_classes": [],
        "symbols": [],
        "currencies": [],
        "strategies": [],
    }
    code = scope_code_for_descriptor(descriptor)
    assert code.startswith("SCOPE:")
    assert code != "GLOBAL"


def test_scope_profile_tag_matching_handles_asset_class_and_currency_labels():
    descriptor = canonical_scope_descriptor(_claim())
    assert series_is_applicable_to_scope(
        SimpleNamespace(series_metadata={"scope_applicability": ["ASSET_CLASS:FX"]}), descriptor
    ) is True
    assert series_is_applicable_to_scope(
        SimpleNamespace(series_metadata={"scope_applicability": ["CURRENCY:USD"]}), descriptor
    ) is True


def test_scope_profile_rejects_declared_constraint_missing_from_claim():
    descriptor = canonical_scope_descriptor(
        _claim(asset_classes=(), symbols=(), currencies=(), strategies=())
    )
    series = SimpleNamespace(series_metadata={
        "market_scope": {"jurisdictions": ["US"], "asset_classes": ["FX"]}
    })
    assert series_is_applicable_to_scope(series, descriptor) is False


def test_scope_snapshot_service_rejects_scope_descriptor_type_mismatch_before_database_access():
    import pytest
    from app.services.market_environment.state.snapshot_service import EnvironmentSnapshotService

    db = Mock()
    descriptor = {
        "schema_version": 1,
        "scope_type": "GLOBAL",
        "jurisdictions": ["US"],
        "asset_classes": [],
        "symbols": [],
        "currencies": [],
        "strategies": [],
    }
    with pytest.raises(ValueError, match="scope code does not match"):
        EnvironmentSnapshotService(db).create_snapshot(
            scope_code="GLOBAL",
            scope_descriptor=descriptor,
            dimension_codes=["MONETARY_POLICY"],
            contemporaneous=True,
        )
    db.execute.assert_not_called()


def test_materializer_refreshes_pre_schedule_preview_after_daily_cutoff():
    from datetime import date

    now = datetime(2026, 11, 5, 23, 45, tzinfo=timezone.utc)
    existing = SimpleNamespace(
        snapshot_id="snapshot-preview",
        generated_at=datetime(2026, 11, 5, 18, 0, tzinfo=timezone.utc),
    )
    db = _FakeDB([_Result(rows=["MONETARY_POLICY"]), _Result(scalar=existing)])
    materializer = ContemporaneousDimensionStateMaterializer(db)
    materializer.snapshot_service.create_snapshot = Mock(return_value={
        "snapshot_id": "snapshot-after-cutoff",
        "generated_at": now.isoformat(),
        "dimension_count": 1,
        "state_record_count": 1,
        "temporal_eligibility": {"eligible": 2, "unknown": 0, "future": 0},
        "scope_mapping_summary": {"dimensions_total": 1, "dimensions_with_applicable_series": 1,
                                   "dimensions_without_applicable_series": 0, "applicable_series_total": 1},
        "methodology_version": "ME-STATE-1.0",
    })
    profile = SimpleNamespace(
        id="profile-1",
        scope_code="GLOBAL",
        scope_definition={"scope_type": "GLOBAL"},
        dimension_codes=["MONETARY_POLICY"],
        last_materialized_date=date(2026, 11, 5),
        last_materialized_at=existing.generated_at,
        last_snapshot_id=existing.snapshot_id,
        last_status="MATERIALIZED",
        last_error=None,
        scheduled_time_utc=DEFAULT_SCHEDULED_TIME_UTC,
    )

    result = materializer.materialize_profile(profile, now=now)

    assert result["status"] == "MATERIALIZED"
    assert result["snapshot_id"] == "snapshot-after-cutoff"
    assert profile.last_materialized_at == now
    assert materializer.snapshot_service.create_snapshot.call_args.kwargs["contemporaneous"] is True


def test_context_resolver_uses_one_coherent_state_snapshot_not_mixed_snapshots():
    from datetime import date
    from app.services.market_environment.context.context_resolver import ClaimMarketContextResolver
    from app.services.market_environment.models import (
        MarketEnvironmentDimension, MarketEnvironmentSeries, MarketEnvironmentObservation,
        MarketEnvironmentDataset, MarketEnvironmentSource, MarketEnvironmentRelease,
        MarketEnvironmentState,
    )

    dimensions = [
        SimpleNamespace(dimension_code="MONETARY_POLICY", display_name="Monetary Policy"),
        SimpleNamespace(dimension_code="SOVEREIGN_RATES", display_name="Sovereign Rates"),
    ]
    latest_a = SimpleNamespace(
        id="state-latest-a", snapshot_id="snapshot-latest", scope_code="GLOBAL",
        dimension_code="MONETARY_POLICY", as_of_date=date(2026, 10, 31),
        generated_at=datetime(2026, 10, 31, 23, 35, tzinfo=timezone.utc),
        state_label="OBSERVED", directional_state="NOT_ASSESSED", confidence_band="NOT_ESTABLISHED",
        series_observed=1, series_expected=1, freshness_status="OBSERVED",
        coherence_status="NOT_ASSESSED", methodology_version="ME-STATE-1.0", state_payload={},
    )
    older_a = SimpleNamespace(
        id="state-older-a", snapshot_id="snapshot-older", scope_code="GLOBAL",
        dimension_code="MONETARY_POLICY", as_of_date=date(2026, 10, 30),
        generated_at=datetime(2026, 10, 30, 23, 35, tzinfo=timezone.utc),
        state_label="OBSERVED", directional_state="NOT_ASSESSED", confidence_band="NOT_ESTABLISHED",
        series_observed=1, series_expected=1, freshness_status="OBSERVED",
        coherence_status="NOT_ASSESSED", methodology_version="ME-STATE-1.0", state_payload={},
    )
    older_b = SimpleNamespace(
        id="state-older-b", snapshot_id="snapshot-older", scope_code="GLOBAL",
        dimension_code="SOVEREIGN_RATES", as_of_date=date(2026, 10, 30),
        generated_at=datetime(2026, 10, 30, 23, 35, tzinfo=timezone.utc),
        state_label="OBSERVED", directional_state="NOT_ASSESSED", confidence_band="NOT_ESTABLISHED",
        series_observed=1, series_expected=1, freshness_status="OBSERVED",
        coherence_status="NOT_ASSESSED", methodology_version="ME-STATE-1.0", state_payload={},
    )

    class _CoherentDB:
        def execute(self, statement):
            entity = statement.column_descriptions[0].get("entity")
            if entity is MarketEnvironmentDimension:
                rows = dimensions
            elif entity is MarketEnvironmentState:
                rows = [latest_a, older_a, older_b]
            elif entity in {MarketEnvironmentSeries, MarketEnvironmentObservation, MarketEnvironmentDataset,
                            MarketEnvironmentSource, MarketEnvironmentRelease}:
                rows = []
            else:
                rows = []
            return _Result(rows=rows)

    claim = _claim(jurisdictions=(), asset_classes=(), symbols=(), currencies=(), strategies=())
    claim.period_start = date(2026, 10, 1)
    claim.period_end = date(2026, 10, 31)
    result = ClaimMarketContextResolver(_CoherentDB()).resolve(
        claim,
        {"status": "RESOLVED", "dimension_codes": ["MONETARY_POLICY", "SOVEREIGN_RATES"], "limitations": []},
    )

    assert [row["snapshot_id"] for row in result["states"]] == ["snapshot-latest"]
    assert [row["dimension_code"] for row in result["states"]] == ["MONETARY_POLICY"]
    assert result["scope_resolution"]["status"] == "PARTIALLY_MATCHED"
    assert result["scope_resolution"]["missing_dimension_codes"] == ["SOVEREIGN_RATES"]
    assert result["scope_resolution"]["matched_snapshot_id"] == "snapshot-latest"


def test_linked_release_vintage_can_establish_temporal_eligibility_without_ingestion_substitution():
    from app.services.market_environment.normalization.vintages import (
        attach_linked_release_timing, latest_available_observations,
    )
    from datetime import date

    observation = SimpleNamespace(
        id=101, series_id="series-1", observation_period_start=date(2026, 9, 1),
        vintage_date=None, released_at=None, release_id="release-1",
        temporal_availability_basis="UNKNOWN", revision_number=1,
    )
    release = SimpleNamespace(
        id="release-1", vintage_date=date(2026, 10, 15), published_at=None,
    )
    attach_linked_release_timing([observation], {"release-1": release})
    selected, counts = latest_available_observations([observation], date(2026, 10, 31))

    assert selected == [observation]
    assert counts == {"eligible": 1, "unknown": 0, "future": 0}


def test_linked_release_after_claim_cutoff_is_not_eligible():
    from app.services.market_environment.normalization.vintages import (
        attach_linked_release_timing, latest_available_observations,
    )
    from datetime import date

    observation = SimpleNamespace(
        id=102, series_id="series-1", observation_period_start=date(2026, 9, 1),
        vintage_date=None, released_at=None, release_id="release-future",
        temporal_availability_basis="UNKNOWN", revision_number=1,
    )
    release = SimpleNamespace(
        id="release-future", vintage_date=date(2026, 11, 2), published_at=None,
    )
    attach_linked_release_timing([observation], {"release-future": release})
    selected, counts = latest_available_observations([observation], date(2026, 10, 31))

    assert selected == []
    assert counts == {"eligible": 0, "unknown": 0, "future": 1}


def test_same_day_snapshot_is_refreshed_when_scope_profile_expands_dimensions():
    """A same-scope claim may add dimensions; old same-day rows cannot hide them."""
    generated = datetime(2026, 11, 5, 18, 0, tzinfo=timezone.utc)
    now = datetime(2026, 11, 5, 19, 0, tzinfo=timezone.utc)
    existing = SimpleNamespace(snapshot_id="snapshot-before-expansion", generated_at=generated)
    existing_row = SimpleNamespace(
        dimension_code="MONETARY_POLICY",
        state_payload={
            "scope_descriptor": {"scope_type": "GLOBAL"},
            "scope_mapping": {"applicable_series_count": 1},
        },
    )
    enabled_global_dimensions = [
        "MONETARY_POLICY", "SOVEREIGN_RATES", "REAL_RATES_INFLATION_EXPECTATIONS",
        "INFLATION_PRICE_PRESSURE", "GROWTH_ACTIVITY", "LABOR_MARKET",
        "CREDIT_FINANCIAL_CONDITIONS", "FUNDING_MARKET_LIQUIDITY",
        "VOLATILITY_RISK_APPETITE", "FX_CONDITIONS", "COMMODITIES_SUPPLY",
        "SYSTEMIC_CROSS_MARKET_STRESS",
    ]
    db = _FakeDB([
        _Result(rows=enabled_global_dimensions),
        _Result(scalar=existing),
        _Result(rows=[existing_row]),
    ])
    materializer = ContemporaneousDimensionStateMaterializer(db)
    materializer.snapshot_service.create_snapshot = Mock(return_value={
        "snapshot_id": "snapshot-after-expansion",
        "generated_at": now.isoformat(),
        "dimension_count": 12,
        "state_record_count": 12,
        "temporal_eligibility": {"eligible": 3, "unknown": 0, "future": 0},
        "scope_mapping_summary": {
            "dimensions_total": 2,
            "dimensions_with_applicable_series": 2,
            "dimensions_without_applicable_series": 0,
            "applicable_series_total": 2,
        },
        "methodology_version": "ME-STATE-1.0",
    })
    profile = SimpleNamespace(
        id="profile-expanded",
        scope_code="GLOBAL",
        scope_definition={"scope_type": "GLOBAL"},
        dimension_codes=["MONETARY_POLICY", "SOVEREIGN_RATES"],
        last_materialized_date=now.date(),
        last_materialized_at=generated,
        last_snapshot_id=existing.snapshot_id,
        last_status="MATERIALIZED",
        last_error=None,
        scheduled_time_utc=DEFAULT_SCHEDULED_TIME_UTC,
    )

    result = materializer.materialize_profile(profile, now=now)

    assert result["status"] == "MATERIALIZED"
    assert result["snapshot_id"] == "snapshot-after-expansion"
    assert materializer.snapshot_service.create_snapshot.call_args.kwargs["dimension_codes"] == enabled_global_dimensions
    assert profile.dimension_codes == enabled_global_dimensions


def test_legacy_same_day_snapshot_without_scope_lineage_is_refreshed():
    generated = datetime(2026, 11, 5, 18, 0, tzinfo=timezone.utc)
    now = datetime(2026, 11, 5, 19, 0, tzinfo=timezone.utc)
    legacy = SimpleNamespace(snapshot_id="legacy-snapshot", generated_at=generated)
    legacy_row = SimpleNamespace(dimension_code="MONETARY_POLICY", state_payload={})
    db = _FakeDB([
        _Result(rows=["MONETARY_POLICY"]),
        _Result(scalar=legacy),
        _Result(rows=[legacy_row]),
    ])
    materializer = ContemporaneousDimensionStateMaterializer(db)
    materializer.snapshot_service.create_snapshot = Mock(return_value={
        "snapshot_id": "scope-aware-snapshot",
        "generated_at": now.isoformat(),
        "dimension_count": 1,
        "state_record_count": 1,
        "temporal_eligibility": {"eligible": 0, "unknown": 0, "future": 0},
        "scope_mapping_summary": {
            "dimensions_total": 1,
            "dimensions_with_applicable_series": 1,
            "dimensions_without_applicable_series": 0,
            "applicable_series_total": 1,
        },
        "methodology_version": "ME-STATE-1.0",
    })
    profile = SimpleNamespace(
        id="profile-global",
        scope_code="GLOBAL",
        scope_definition={"scope_type": "GLOBAL"},
        dimension_codes=["MONETARY_POLICY"],
        last_materialized_date=now.date(),
        last_materialized_at=generated,
        last_snapshot_id=legacy.snapshot_id,
        last_status="MATERIALIZED",
        last_error=None,
        scheduled_time_utc=DEFAULT_SCHEDULED_TIME_UTC,
    )

    result = materializer.materialize_profile(profile, now=now)

    assert result["status"] == "MATERIALIZED"
    assert result["snapshot_id"] == "scope-aware-snapshot"
    materializer.snapshot_service.create_snapshot.assert_called_once()


def test_dimension_engine_does_not_treat_observation_presence_as_freshness():
    from app.services.market_environment.analytics.dimension_engine import DimensionEngine

    dimension = SimpleNamespace(dimension_code="MONETARY_POLICY")
    series = SimpleNamespace(id="series-1", dimension_code="MONETARY_POLICY")
    observation = SimpleNamespace(id="observation-1")

    result = DimensionEngine().build_dimension_payload(
        [dimension],
        [series],
        {"series-1": [observation]},
    )

    assert result[0]["state_label"] == "OBSERVED"
    assert result[0]["series_observed"] == 1
    assert result[0]["series_expected"] == 1
    assert result[0]["freshness_status"] == "NOT_ASSESSED"
