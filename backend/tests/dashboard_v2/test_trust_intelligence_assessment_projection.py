from __future__ import annotations

from datetime import datetime, timezone

from app.services.dashboard_v2.domain_adapters import (
    _build_ti_subdomain_summaries,
    _compact_ti_pillar_intelligence,
    _compact_ti_temporal_monitoring,
    _compact_ti_assessment_graphs,
)
from app.services.trust_intelligence_v2.domain_contract import PUBLIC_SUBDOMAINS
from app.services.trust_intelligence_v2.profiles import TRUST_INTELLIGENCE_PILLARS


def _by_id(summaries: list[dict[str, object]], subdomain_id: str) -> dict[str, object]:
    return next(item for item in summaries if item["subdomain_id"] == subdomain_id)


def test_dashboard_catalogue_contains_all_eight_canonical_subdomains_and_owners() -> None:
    summaries = _build_ti_subdomain_summaries(
        {},
        subdomain_read_models_included=None,
    )

    assert len(summaries) == 8
    assert [item["subdomain_id"] for item in summaries] == [
        item["internal_key"] for item in PUBLIC_SUBDOMAINS
    ]
    assert [item["key"] for item in summaries] == [
        item["key"] for item in PUBLIC_SUBDOMAINS
    ]
    assert _by_id(summaries, "TI-07")["owner"] == "TEMPORAL_TRUST"
    assert all(
        item["owner"] == "TRUST_INTELLIGENCE"
        for item in summaries
        if item["subdomain_id"] != "TI-07"
    )


def test_core_projection_marks_all_subdomains_commercially_restricted_not_missing() -> None:
    summaries = _build_ti_subdomain_summaries(
        {},
        subdomain_read_models_included=False,
    )

    assert len(summaries) == 8
    for summary in summaries:
        assert summary["status"] == "commercially_restricted"
        assert summary["materialized"] is None
        assert summary["highlights"] == []
        message = str(summary["availability_message"]).lower()
        assert "not mean" in message
        assert "missing" in message
        assert "unmaterialized" in message
        assert "failed" in message


def test_advanced_projection_returns_only_allowlisted_scalar_highlights() -> None:
    generated_at = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
    summaries = _build_ti_subdomain_summaries(
        {
            "institutional-state": {
                "availability": {
                    "status": "AVAILABLE",
                    "materialized": True,
                    "reason": "CANONICAL",
                    "message": "Canonical state is available.",
                },
                "current_state": "SUPPORTED",
                "confidence": "HIGH",
                "readiness": "READY",
                "stability": "STABLE",
                "trend": "UNCHANGED",
                "state_basis": "CONSTRAINT_PRIORITY",
                "driver_register": [{"secret_detail": "must not enter Dashboard"}],
                "raw_payload": {"large": ["specialist", "register"]},
                "provenance": {"generated_at": generated_at},
            }
        },
        subdomain_read_models_included=True,
    )

    summary = _by_id(summaries, "TI-02")
    assert summary["status"] == "available"
    assert summary["materialized"] is True
    assert summary["summary"] is None
    assert summary["generated_at"] == generated_at
    rendered = " ".join(
        f"{item['label']}={item['value']}" for item in summary["highlights"]
    )
    assert "SUPPORTED" in rendered
    assert "HIGH" in rendered
    assert "READY" in rendered
    assert "driver_register" not in rendered
    assert "raw_payload" not in rendered
    assert "secret_detail" not in rendered


def test_advanced_projection_does_not_call_an_absent_model_missing_or_unmaterialized() -> None:
    summaries = _build_ti_subdomain_summaries(
        {},
        subdomain_read_models_included=True,
    )

    for summary in summaries:
        assert summary["status"] == "not_reported"
        assert summary["materialized"] is None
        assert summary["highlights"] == []
        assert summary["availability_reason"] == "CANONICAL_SUBDOMAIN_MODEL_NOT_RETURNED"


def test_not_established_is_distinct_from_unavailable() -> None:
    summaries = _build_ti_subdomain_summaries(
        {
            "institutional-state": {
                "availability": {
                    "status": "NOT_ESTABLISHED",
                    "materialized": False,
                    "reason": "REQUIRED_INPUTS_NOT_ESTABLISHED",
                    "message": "The institutional state is not established.",
                },
                "current_state": "NOT_ESTABLISHED",
                "confidence": "LIMITED",
            },
            "stability-trend": {
                "availability": {
                    "status": "UNAVAILABLE",
                    "materialized": False,
                    "reason": "SOURCE_UNAVAILABLE",
                    "message": "Source unavailable.",
                },
            },
        },
        subdomain_read_models_included=True,
    )

    assert _by_id(summaries, "TI-02")["status"] == "not_established"
    assert _by_id(summaries, "TI-05")["status"] == "unavailable"


def test_pillar_projection_excludes_non_summary_payloads() -> None:
    result = _compact_ti_pillar_intelligence(
        {
            "IDENTITY": {
                "pillar": "IDENTITY",
                "state": {
                    "current": "SUPPORTED",
                    "confidence": "HIGH",
                    "readiness": "READY",
                    "full_history": [{"state": "OLD"}],
                },
                "verification": {"state": "VERIFIED", "band": "HIGH", "register": [1, 2]},
                "raw_claims": [{"claim_id": 42}],
            }
        }
    )

    assert result["IDENTITY"]["state"] == {
        "current": "SUPPORTED",
        "confidence": "HIGH",
        "readiness": "READY",
    }
    assert result["IDENTITY"]["verification"] == {
        "state": "VERIFIED",
        "band": "HIGH",
    }
    assert "raw_claims" not in result["IDENTITY"]


def test_pillar_projection_normalizes_workspace_merged_profiles_for_all_eleven_pillars() -> None:
    workspace_profiles = {
        pillar: {
            "lifecycle": "LOCKED",
            "snapshot_state": "CURRENT",
            "verification_state": "VERIFIED",
            "verification_band": "HIGH",
            "canonical_ti": {
                "pillar": pillar,
                "state": {
                    "posture": "SUPPORTED",
                    "dependency_health": "CURRENT_ESTABLISHED",
                    "confidence": "MODERATE",
                    "readiness": "CONDITIONAL",
                },
                "verification": {
                    "state": "VERIFIED",
                    "band": "HIGH",
                    "register": [{"verification_id": "must-not-enter-dashboard"}],
                },
                "raw_history": [{"state": "OLD"}],
            },
            "claims": [{"claim_id": 9001}],
            "claim_series": [{"series_id": 9001}],
        }
        for pillar in TRUST_INTELLIGENCE_PILLARS
    }

    result = _compact_ti_pillar_intelligence(workspace_profiles)

    assert tuple(result) == TRUST_INTELLIGENCE_PILLARS
    assert len(result) == 11

    for pillar in TRUST_INTELLIGENCE_PILLARS:
        assert result[pillar]["pillar"] == pillar
        assert result[pillar]["state"] == {
            "posture": "SUPPORTED",
            "dependency_health": "CURRENT_ESTABLISHED",
            "confidence": "MODERATE",
            "readiness": "CONDITIONAL",
            "snapshot_state": "CURRENT",
            "lifecycle": "LOCKED",
        }
        assert result[pillar]["verification"] == {
            "state": "VERIFIED",
            "band": "HIGH",
        }
        assert "canonical_ti" not in result[pillar]
        assert "claims" not in result[pillar]
        assert "claim_series" not in result[pillar]


def test_temporal_summary_keeps_workspace_counts_but_excludes_registers() -> None:
    result = _compact_ti_temporal_monitoring(
        {
            "workspace_id": 1,
            "owner": "TEMPORAL_TRUST",
            "status": "AVAILABLE",
            "determination_state": "SUPPORTED",
            "trigger_event_count": 3,
            "material_event_count": 2,
            "open_request_count": 1,
            "events": [{"event_id": "secret"}],
            "requests": [{"request_id": "secret"}],
        }
    )

    assert result["workspace_id"] == 1
    assert result["trigger_event_count"] == 3
    assert result["material_event_count"] == 2
    assert result["open_request_count"] == 1
    assert "events" not in result
    assert "requests" not in result



def test_not_materialized_is_distinct_from_not_established() -> None:
    summaries = _build_ti_subdomain_summaries(
        {
            "institutional-state": {
                "availability": {
                    "status": "NOT_MATERIALIZED",
                    "materialized": False,
                    "reason": "SUBDOMAIN_PROJECTION_NOT_MATERIALIZED",
                    "message": "The subdomain projection is not materialized.",
                },
            }
        },
        subdomain_read_models_included=True,
    )

    assert _by_id(summaries, "TI-02")["status"] == "not_materialized"



def test_nested_highlight_values_use_only_the_approved_scalar_allowlist() -> None:
    summaries = _build_ti_subdomain_summaries(
        {
            "institutional-state": {
                "availability": {"status": "AVAILABLE", "materialized": True},
                "current_state": {
                    "state": "SUPPORTED",
                    "confidence": "HIGH",
                    "internal_debug_token": "must-not-appear",
                },
            }
        },
        subdomain_read_models_included=True,
    )

    summary = _by_id(summaries, "TI-02")
    rendered = " ".join(
        f"{item['label']}={item['value']}" for item in summary["highlights"]
    )
    assert "SUPPORTED" in rendered
    assert "HIGH" in rendered
    assert "internal_debug_token" not in rendered
    assert "must-not-appear" not in rendered


def test_assessment_graph_projection_retains_only_canonical_state_trace() -> None:
    trace = {"nodes": [{"id": "selected-state"}]}
    result = _compact_ti_assessment_graphs({
        "trust_state_determination_trace_graph": trace,
        "trust_driver_interaction_graph": {"nodes": [{"secret": "not for Dashboard"}]},
        "institutional_trust_state_timeline": {"events": [{"event_id": "private"}]},
    })

    assert result == {"trust_state_determination_trace_graph": trace}


def test_assessment_graph_projection_rejects_oversized_trace() -> None:
    oversized = {"nodes": [{"id": str(index)} for index in range(13)]}
    assert _compact_ti_assessment_graphs({
        "trust_state_determination_trace_graph": oversized,
    }) == {}


def test_assessment_graph_projection_allowlists_node_and_edge_fields() -> None:
    result = _compact_ti_assessment_graphs({
        "trust_state_determination_trace_graph": {
            "graph_id": "TI_STATE_DETERMINATION_TRACE_GRAPH",
            "nodes": [{
                "id": "selected-state",
                "kind": "TRACE_STAGE",
                "label": "Supported",
                "raw_claims": [{"claim_id": 99}],
                "details": {"selection_rule": "constraint-priority", "raw_payload": {"secret": True}},
            }],
            "edges": [{"source": "a", "relation": "FEEDS", "target": "b", "private_register": [1]}],
            "private_payload": {"secret": True},
        }
    })

    graph = result["trust_state_determination_trace_graph"]
    assert graph["graph_id"] == "TI_STATE_DETERMINATION_TRACE_GRAPH"
    assert graph["nodes"] == [{
        "id": "selected-state",
        "kind": "TRACE_STAGE",
        "label": "Supported",
        "details": {"selection_rule": "constraint-priority"},
    }]
    assert graph["edges"] == [{"source": "a", "relation": "FEEDS", "target": "b"}]
    assert "private_payload" not in graph


def test_pillar_projection_reads_materialized_overview_summary_fields() -> None:
    result = _compact_ti_pillar_intelligence(
        {
            "IDENTITY": {
                "pillar": "IDENTITY",
                "state": {"current": "SUPPORTED"},
                "lifecycle": "LOCKED",
                "freshness_state": "CURRENT",
                "coverage_state": "SUPPORTED",
                "verification_state": "VERIFIED",
                "verification_band": "HIGH",
                "analytics": {"signals": [{"private": "must-not-enter-dashboard"}]},
            }
        }
    )

    assert result["IDENTITY"]["state"] == {
        "current": "SUPPORTED",
        "snapshot_state": "CURRENT",
        "lifecycle": "LOCKED",
        "coverage_state": "SUPPORTED",
    }
    assert result["IDENTITY"]["verification"] == {
        "state": "VERIFIED",
        "band": "HIGH",
    }
    assert "analytics" not in result["IDENTITY"]



def test_pillar_projection_normalizes_canonical_ti_builder_profile_without_analytics_leakage() -> None:
    result = _compact_ti_pillar_intelligence(
        {
            "IDENTITY": {
                "pillar": "IDENTITY",
                "state": {
                    "posture": "SUPPORTED",
                    "snapshot_state": "CURRENT",
                    "lifecycle": "LOCKED",
                    "dependency_health": "HEALTHY",
                },
                "verification": {"state": "VERIFIED", "band": "HIGH"},
                "claim_verdict": "PASS",
                "analytics": {"signals": [{"metric": "sensitive"}]},
                "relationships": [{"target": "private-register"}],
            },
            "INFRASTRUCTURE": {
                "pillar": "INFRASTRUCTURE",
                "canonical_ti": {
                    "state": {"posture": "LIMITED", "snapshot_state": "CURRENT"},
                    "verification": {"state": "PARTIAL", "band": "MODERATE"},
                },
                "freshness_state": "CURRENT",
                "coverage_state": "SUPPORTED",
            },
        }
    )

    assert result["IDENTITY"]["state"]["posture"] == "SUPPORTED"
    assert result["IDENTITY"]["state"]["snapshot_state"] == "CURRENT"
    assert result["IDENTITY"]["state"]["lifecycle"] == "LOCKED"
    assert result["IDENTITY"]["verification"] == {"state": "VERIFIED", "band": "HIGH"}
    assert "analytics" not in result["IDENTITY"]
    assert "relationships" not in result["IDENTITY"]

    assert result["INFRASTRUCTURE"]["state"]["posture"] == "LIMITED"
    assert result["INFRASTRUCTURE"]["state"]["snapshot_state"] == "CURRENT"
    assert result["INFRASTRUCTURE"]["state"]["coverage_state"] == "SUPPORTED"
    assert result["INFRASTRUCTURE"]["verification"] == {"state": "PARTIAL", "band": "MODERATE"}
