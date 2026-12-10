from app.services.trust_intelligence_v2.analytical_projection import (
    build_analytical_profile,
    build_metric_history,
    source_metric_history_key,
)
from app.services.trust_intelligence_v2.cross_pillar_state import build_continuity_projection
from app.services.trust_intelligence_v2.models import TIPillarState
from app.services.trust_intelligence_v2.cross_pillar_state import project as project_cross_pillar_state


def _iec_item(*, evidence_id="ev-1", value_disclosed=True, scope_eligible=True, reported_at=None):
    return {
        "evidence_id": evidence_id,
        "source_system_id": "provider-a",
        "source_schema_version": "2.1",
        "metric_definition_id": "nav-definition",
        "native_key": "net_asset_value",
        "source_metric_key": "NAV",
        "quantity_dimension": "currency",
        "source_reported_unit": "USD",
        "source_reported_currency": "USD",
        "period_semantics": "POINT_IN_TIME",
        "reported_at": reported_at,
        "value_disclosed": value_disclosed,
        "scope_eligible": scope_eligible,
        "source_reported_value": 125.5,
        "mapping_status": "MAPPED",
        "scope_status": "IN_SCOPE",
        "claim_disposition": "SUPPORTING",
        "methodology_version": "1.0",
    }


def test_iec_inventory_remains_separate_and_disclosure_gated():
    profile = build_analytical_profile({
        "claim_id": 101,
        "version_number": 1,
        "claim_type": "FINANCIAL",
        "analytics": {
            "metrics": [{"key": "profit_factor", "value": 1.6, "owner": "TPS", "unit": "MULTIPLE", "methodology": "TPS-v1"}],
            "domain_computed_count": 20,
            "domain_output_count": 100,
            "analytical_coverage_ratio": 0.20,
            "source_metric_inventory": {
                "contract_version": "TTL_SOURCE_METRIC_INVENTORY_V3",
                "items": [
                    _iec_item(evidence_id="ev-disclosed", reported_at="2026-11-01T10:00:00Z"),
                    _iec_item(evidence_id="ev-withheld", value_disclosed=False, reported_at="2026-11-02T10:00:00Z"),
                ],
            },
        },
    })

    assert profile["observation_count"] == 1
    assert profile["owners"] == {"TPS": 1}
    assert profile["domain_computed_count"] == 20
    assert profile["domain_output_count"] == 100
    assert profile["analytical_coverage_basis"] == "CLAIM_OPERATIONS_DOMAIN_COMPUTED_OVER_DECLARED_OUTPUTS"
    assert len(profile["source_reported_metrics"]) == 2
    disclosed, withheld = profile["source_reported_metrics"]
    assert disclosed["source_reported_value"] == 125.5
    assert disclosed["value"] == 125.5
    assert "source_reported_value" not in withheld
    assert withheld["value"] is None
    assert profile["source_reported_metric_summary"]["record_count"] == 2


def test_iec_history_uses_source_timestamp_and_does_not_leak_withheld_value():
    disclosed = _iec_item(evidence_id="ev-disclosed", reported_at="2026-11-01T10:00:00Z")
    withheld = _iec_item(evidence_id="ev-withheld", value_disclosed=False, reported_at=None)
    key = source_metric_history_key(disclosed)
    result = build_metric_history(
        rows=[
            {
                "claim_id": 101,
                "version_number": 1,
                "claim_type": "FINANCIAL",
                "generated_at": "2026-11-06T00:00:00Z",
                "analytics": {"source_metric_inventory": {"items": [disclosed]}},
            },
            {
                "claim_id": 102,
                "version_number": 1,
                "claim_type": "FINANCIAL",
                "generated_at": "2026-11-07T00:00:00Z",
                "analytics": {"source_metric_inventory": {"items": [withheld]}},
            },
        ],
        metric_key=key,
        owner="IEC",
    )

    assert result["owner"] == "IEC"
    assert result["observation_count"] == 2
    points = [point for series in result["series"] for point in series["points"]]
    by_claim = {point["claim_id"]: point for point in points}
    assert by_claim[101]["timestamp"] == "2026-11-01T10:00:00Z"
    assert by_claim[101]["timestamp_basis"] == "SOURCE_REPORTED_AT"
    assert by_claim[101]["value"] == 125.5
    assert by_claim[102]["timestamp"] is None
    assert by_claim[102]["timestamp_basis"] == "NOT_SUPPLIED"
    assert by_claim[102]["value"] is None
    assert "source_reported_value" not in by_claim[102]
    assert all(not series["comparable"] for series in result["series"])


def test_tps_das_history_does_not_substitute_generated_at_for_observation_time():
    result = build_metric_history(
        rows=[
            {
                "claim_id": 501,
                "version_number": 1,
                "claim_type": "TRADING",
                "version_relationship": "ROOT",
                "root_claim_id": 501,
                "generated_at": "2026-11-06T12:00:00Z",
                "analytics": {
                    "metrics": [{"key": "profit_factor", "value": 1.4, "owner": "TPS", "unit": "MULTIPLE", "methodology": "TPS-v1"}]
                },
            }
        ],
        metric_key="profit_factor",
        owner="TPS",
    )
    point = result["series"][0]["points"][0]
    assert point["timestamp"] is None
    assert point["timestamp_basis"] == "NOT_SUPPLIED"
    assert point["generated_at"] == "2026-11-06T12:00:00Z"
    assert result["series"][0]["comparable"] is False


def test_claim_history_requires_explicit_root_and_revision_for_lineage():
    rows = [
        {
            "claim_id": 601,
            "version_number": 1,
            "claim_type": "TRADING",
            "version_relationship": "REVISION",
            "root_claim_id": 600,
            "analytics": {"metrics": [{"key": "profit_factor", "value": 1.1, "owner": "TPS", "unit": "MULTIPLE", "methodology": "TPS-v1", "observed_at": "2026-10-01T00:00:00Z"}]},
        },
        {
            "claim_id": 602,
            "version_number": 2,
            "claim_type": "TRADING",
            "version_relationship": "REVISION",
            "root_claim_id": 600,
            "analytics": {"metrics": [{"key": "profit_factor", "value": 1.2, "owner": "TPS", "unit": "MULTIPLE", "methodology": "TPS-v1", "observed_at": "2026-10-02T00:00:00Z"}]},
        },
    ]
    result = build_metric_history(rows=rows, metric_key="profit_factor", owner="TPS")
    assert result["series_count"] == 2
    assert all(series["connected"] is False for series in result["series"])


def test_continuity_projection_never_uses_snapshot_generation_as_observation_time():
    result = build_continuity_projection(
        {
            "FINANCIAL": {
                "pillar": "FINANCIAL",
                "claim_series": [
                    {
                        "series_id": "claim-701",
                        "lineage_class": "INDEPENDENT_CLAIM_SERIES",
                        "linked_version_lineage": False,
                        "versions": [
                            {
                                "claim_id": 701,
                                "version_number": 1,
                                "is_latest_version": False,
                                "snapshot_state": "CURRENT",
                                "snapshot_generated_at": "2026-11-05T10:00:00Z",
                                "created_at": "2026-10-01T10:00:00Z",
                            },
                            {
                                "claim_id": 701,
                                "version_number": 2,
                                "is_latest_version": True,
                                "snapshot_state": "CURRENT",
                                "snapshot_generated_at": "2026-11-06T10:00:00Z",
                                "created_at": "2026-10-02T10:00:00Z",
                            },
                        ],
                    }
                ],
            }
        },
        {},
    )
    points = result["pillars"][0]["points"]
    assert len(points) == 2
    assert all(point["timestamp"] is None for point in points)
    assert all(point["timestamp_basis"] == "NOT_SUPPLIED" for point in points)
    assert points[0]["projection_generated_at"] == "2026-11-05T10:00:00Z"
    assert result["pillars"][0]["current_observation_count"] == 1
    assert result["pillars"][0]["historical_observation_count"] == 1
    assert result["pillars"][0]["materialized_observation_count"] == 2
    assert result["pillars"][0]["unresolved_observation_count"] == 0


def test_cross_pillar_project_keeps_dependency_and_projection_availability_separate():
    state = TIPillarState(
        pillar="FINANCIAL",
        claim_id=801,
        version_number=1,
        lifecycle="LOCKED",
        snapshot_id="snap-801",
        snapshot_generated_at="2026-11-06T10:00:00Z",
        snapshot_state="CURRENT",
        verification_state="ESTABLISHMENT_READY",
        verification_band="DEVELOPING",
        certificate_id=None,
        verified_at=None,
        analytics_materialized=True,
        dependency_health="CURRENT_LIMITED",
        pillar_posture="LIMITED",
        intelligence={"source_freshness_state": "STALE"},
        limitations=("Verification posture remains conditional.",),
        freshness_state="CURRENT",
        dependency_state="CURRENT",
    )
    result = project_cross_pillar_state([state])
    row = result["pillars"][0]
    assert row["dependency_health"] == "CURRENT_LIMITED"
    assert row["dependency_state"] == "CURRENT"
    assert row["projection_availability"] == "CURRENT"
    assert row["source_freshness_state"] == "STALE"
    limitation = result["reliance_limitation_register"][0]
    assert limitation["pillar"] == "FINANCIAL"
    assert limitation["claim_id"] == 801
    assert limitation["version_number"] == 1
    assert limitation["snapshot_id"] == "snap-801"
    assert limitation["limitation"] == "Verification posture remains conditional."


def test_ti01_compact_continuity_serializes_claim_record_and_snapshot_timestamps():
    result = project_cross_pillar_state(
        [],
        continuity_graph={
            "series": [
                {
                    "pillar": "FINANCIAL",
                    "series_count": 1,
                    "observation_count": 1,
                    "latest_record_at": "2026-11-05T10:00:00Z",
                    "latest_record_timestamp_basis": "CLAIM_UPDATED_AT",
                    "latest_observed_at": None,
                    "latest_snapshot_generated_at": "2026-11-06T10:00:00Z",
                    "points": [
                        {
                            "timestamp": None,
                            "timestamp_basis": "NOT_SUPPLIED",
                            "observation_timestamp": None,
                            "record_timestamp": "2026-11-05T10:00:00Z",
                            "record_timestamp_basis": "CLAIM_UPDATED_AT",
                            "claim_created_at": "2026-11-01T10:00:00Z",
                            "claim_updated_at": "2026-11-05T10:00:00Z",
                            "projection_generated_at": "2026-11-06T10:00:00Z",
                            "claim_id": 901,
                            "version_number": 1,
                            "snapshot_state": "CURRENT",
                            "current": True,
                        }
                    ],
                }
            ]
        },
    )
    continuity = result["continuity"]
    assert continuity["latest_observed_at"] is None
    assert continuity["latest_record_at"] == "2026-11-05T10:00:00Z"
    assert continuity["latest_record_timestamp_basis"] == "CLAIM_UPDATED_AT"
    assert continuity["latest_snapshot_generated_at"] == "2026-11-06T10:00:00Z"
    point = continuity["pillars"][0]["points"][0]
    assert point["record_timestamp"] == "2026-11-05T10:00:00Z"
    assert point["claim_created_at"] == "2026-11-01T10:00:00Z"
    assert point["claim_updated_at"] == "2026-11-05T10:00:00Z"
    assert point["projection_generated_at"] == "2026-11-06T10:00:00Z"


def test_tps_history_exposes_claim_record_time_without_promoting_it_to_observation_time():
    result = build_metric_history(
        rows=[
            {
                "claim_id": 951,
                "version_number": 1,
                "claim_type": "TRADING",
                "created_at": "2026-10-01T09:00:00Z",
                "updated_at": "2026-11-01T09:00:00Z",
                "generated_at": "2026-11-06T10:00:00Z",
                "analytics": {
                    "metrics": [
                        {"key": "profit_factor", "value": 1.45, "owner": "TPS", "unit": "MULTIPLE"}
                    ]
                },
            }
        ],
        metric_key="profit_factor",
        owner="TPS",
    )
    point = result["series"][0]["points"][0]
    assert point["timestamp"] is None
    assert point["timestamp_basis"] == "NOT_SUPPLIED"
    assert point["record_timestamp"] == "2026-11-01T09:00:00Z"
    assert point["record_timestamp_basis"] == "CLAIM_UPDATED_AT"
    assert point["claim_created_at"] == "2026-10-01T09:00:00Z"
    assert point["claim_updated_at"] == "2026-11-01T09:00:00Z"
    assert point["producer_generated_at"] == "2026-11-06T10:00:00Z"


def test_iec_history_reads_inventory_from_compact_ti_wrapper_fallback():
    item = _iec_item(evidence_id="ev-wrapper", reported_at="2026-11-02T12:00:00Z")
    key = source_metric_history_key(item)
    result = build_metric_history(
        rows=[
            {
                "claim_id": 981,
                "version_number": 1,
                "claim_type": "FINANCIAL",
                "created_at": "2026-10-10T10:00:00Z",
                "analytics": {},
                "_ti_read_analytics": {
                    "source_metric_inventory": {"items": [item]}
                },
            }
        ],
        metric_key=key,
        owner="IEC",
    )
    assert result["observation_count"] == 1
    point = result["series"][0]["points"][0]
    assert point["owner"] == "IEC"
    assert point["timestamp"] == "2026-11-02T12:00:00Z"
    assert point["timestamp_basis"] == "SOURCE_REPORTED_AT"
    assert point["record_timestamp"] == "2026-10-10T10:00:00Z"
    assert point["record_timestamp_basis"] == "CLAIM_CREATED_AT"
