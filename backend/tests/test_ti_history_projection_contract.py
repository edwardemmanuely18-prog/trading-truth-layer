from __future__ import annotations

from copy import deepcopy
import pytest

from app.services.trust_intelligence_v2.history_projection import (
    TI_HISTORY_PROJECTION_SCHEMA_VERSION, build_ti_history_projection_values,
    compact_claim_intelligence, compact_source_metric_inventory,
)


def _build(bundle, manifest=None, *, kind="IMMUTABLE_REVISION", revision="rev-123", claim_hash="a"*64):
    return build_ti_history_projection_values(
        workspace_id=12, claim_id=47, version_number=3, composite_snapshot_id="snap-47-3",
        snapshot_revision_id=revision, source_kind=kind, source_claim_hash=claim_hash,
        bundle_json=bundle, trust_projection_json=manifest or {}, generated_at=None,
    )


def test_matching_domain_metadata_retained_unmatched_elite_payload_excluded_and_source_unchanged():
    elite = {"subdomains": ["payload"]*1000}
    bundle = {
        "analytics": {
            "available": True, "domain_outputs": {"financial_health": {"score": .82}, "risk": {"score": .7}},
            "domain_output_metadata": {
                "financial_health": {"label": "Financial health", "unit": "score", "methodology": "DAS"},
                "trust_intelligence_elite": elite,
            },
            "domain_output_states": {"financial_health": "COMPUTED"},
            "metrics": [{"key": "capital_ratio", "value": .2}], "metric_contexts": {"capital_ratio": {"unit": "ratio"}},
        },
        "performance": {"available": True, "trade_count": 18, "derived_outputs": {"expectancy": 2.1}},
        "verification": {"verification_score": 92, "components": [{"name": "identity", "state": "PASS"}]},
        "claim_intelligence": {"intelligence_summary": "Stable", "unused": "x"},
    }
    before = deepcopy(bundle)
    result = _build(bundle, {"projection_version": 13, "source_metric_inventory": {"contract_version": "iec-v2", "items": []},
                             "verification": {"verification_score": 92}, "claim_intelligence": {"intelligence_summary": "Stable"}})
    assert result["projection_schema_version"] == TI_HISTORY_PROJECTION_SCHEMA_VERSION
    assert set(result["analytics_json"]["domain_output_metadata"]) == {"financial_health"}
    assert result["analytics_json"]["domain_output_metadata"]["financial_health"]["methodology"] == "DAS"
    assert result["coverage_json"]["domain_output_metadata_missing_keys"] == ["risk"]
    assert result["coverage_json"]["domain_output_metadata_excluded_unmatched_keys"] == ["trust_intelligence_elite"]
    assert result["performance_json"]["trade_count"] == 18
    assert result["claim_intelligence_json"] == {"intelligence_summary": "Stable"}
    assert bundle == before


def test_legacy_projection_uses_manifest_values_and_falls_back_to_canonical_fields():
    result = _build(
        {"analytics": {"available": False, "domain_outputs": {"canonical": 3}},
         "performance": {"trade_count": 10, "profit_factor": 1.4},
         "verification": {"verification_score": 77}, "claim_intelligence": {"confidence": .71}},
        {"projection_version": 12, "analytics": {"available": True, "domain_outputs": {"projected": 8},
                                                         "performance": {"available": True, "trade_count": 15}},
         "verification": {"verification_score": 88}, "claim_intelligence": {"confidence": .91}},
        kind="LEGACY_SNAPSHOT", revision=None, claim_hash=None,
    )
    assert result["source_kind"] == "LEGACY_SNAPSHOT" and not result["source_hash_verified"]
    assert result["analytics_json"]["domain_outputs"] == {"projected": 8}
    assert result["performance_json"]["trade_count"] == 15
    assert result["performance_json"]["profit_factor"] == 1.4
    assert result["verification_json"]["verification_score"] == 88
    assert result["claim_intelligence_json"]["confidence"] == .91


def test_jsonb_coalesce_preserves_explicit_json_null_from_manifest_path():
    result = _build(
        {"analytics": {"available": False, "domain_outputs": {"x": 1}}, "performance": {"trade_count": 10}},
        {"projection_version": 12, "analytics": {"domain_outputs": None, "performance": {"trade_count": None}}},
    )
    assert result["analytics_json"]["domain_outputs"] == {}
    assert result["performance_json"]["trade_count"] is None


def test_inventory_compaction_obeys_disclosure_rule():
    result = compact_source_metric_inventory({"contract_version": "iec-v2", "items": [
        {"native_key": "shown", "value_disclosed": True, "source_reported_value": 10},
        {"native_key": "hidden", "value_disclosed": False, "source_reported_value": 900},
    ]})
    assert result["items"][0]["source_reported_value"] == 10
    assert "source_reported_value" not in result["items"][1]


def test_inventory_compaction_retains_previous_total_and_truncation_marker():
    result = compact_source_metric_inventory({
        "status": "AVAILABLE", "contract_version": "iec-v2", "owner": "IEC_CLAIM_OPERATIONS",
        "source_reported_not_independently_verified": True,
        "items": [{"native_key": f"m{i}", "value_disclosed": True, "source_reported_value": i} for i in range(200)],
        "items_total": 547, "items_truncated": True,
    })
    assert result["items_returned"] == 200 and result["items_total"] == 547 and result["items_truncated"]


def test_not_yet_materialized_inventory_status_is_not_rewritten_as_partial():
    result = compact_source_metric_inventory({
        "status": "NOT_YET_MATERIALIZED", "contract_version": None, "items": [], "items_total": 0,
        "items_truncated": False, "owner": "IEC_CLAIM_OPERATIONS",
        "source_reported_not_independently_verified": True,
    })
    assert result["status"] == "NOT_YET_MATERIALIZED"


def test_claim_intelligence_compaction_keeps_only_consumed_fields():
    result = compact_claim_intelligence({"analytical_interpretations": ["A"], "relationships": [{"to": "B"}],
        "confidence": .9, "institutional_verdict": "SUPPORTED", "context": "scope", "unused": "secret"})
    assert result == {"analytical_interpretations": ["A"], "relationships": [{"to": "B"}],
                     "confidence": .9, "institutional_verdict": "SUPPORTED", "context": "scope"}


def test_revision_projection_requires_64_hex_source_hash_and_revision_identity():
    with pytest.raises(ValueError, match="revision identity and verified source claim hash"):
        _build({}, {}, kind="IMMUTABLE_REVISION", revision="rev-123", claim_hash="bad")


def test_legacy_projection_cannot_claim_revision_or_hash_provenance():
    with pytest.raises(ValueError, match="Legacy projections must not claim"):
        _build({}, {}, kind="LEGACY_SNAPSHOT", revision="rev-123", claim_hash=None)


def test_missing_roots_are_explicitly_reported_as_partial():
    result = _build({}, {}, kind="LEGACY_SNAPSHOT", revision=None, claim_hash=None)
    assert result["projection_status"] == "PARTIAL"
    assert set(result["missing_fields"]) == {"analytics", "performance", "verification", "claim_intelligence"}
    assert result["analytics_json"]["source_metric_inventory"]["status"] == "NOT_YET_MATERIALIZED"
