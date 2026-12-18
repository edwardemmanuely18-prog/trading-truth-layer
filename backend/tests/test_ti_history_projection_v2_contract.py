from __future__ import annotations

import json
import zlib

from app.services.trust_intelligence_v2.history_projection import (
    TI_HISTORY_PROJECTION_SCHEMA_VERSION,
    build_ti_history_projection_values,
    compact_claim_intelligence,
)


def test_v2_uses_bundle_claim_intelligence_when_manifest_key_is_absent():
    source_ci = {
        "analytical_interpretations": [{"summary": "Interpretation"}],
        "relationships": [{"target": "claim-2", "relationship": "supports"}],
        "confidence": 0.91,
        "institutional_verdict": "SUPPORTED",
        "context": {"scope": "workspace"},
        "evidence_posture": "ADEQUATE",
        "analytical_posture": "POSITIVE",
        "temporal_posture": "CURRENT",
        "limitations": ["bounded"],
        "unused_payload": "not transported",
    }
    values = build_ti_history_projection_values(
        workspace_id=12,
        claim_id=47,
        version_number=3,
        composite_snapshot_id="snap-47-3",
        snapshot_revision_id=None,
        source_kind="LEGACY_SNAPSHOT",
        source_claim_hash=None,
        bundle_json={
            "analytics": {"available": True, "domain_outputs": {"risk": {"score": 0.7}}},
            "performance": {"available": True, "trade_count": 22},
            "verification": {"verification_score": 88},
            "claim_intelligence": source_ci,
        },
        trust_projection_json={"projection_version": 2, "analytics": {"available": True}},
        generated_at=None,
    )

    assert TI_HISTORY_PROJECTION_SCHEMA_VERSION == 2
    assert values["projection_schema_version"] == 2
    assert values["claim_intelligence_json"] == compact_claim_intelligence(source_ci)

    envelope = json.loads(zlib.decompress(values["payload_zlib"]).decode("utf-8"))
    assert envelope["claim_intelligence"] == values["claim_intelligence_json"]
    assert envelope["analytics"] == values["analytics_json"]
    assert envelope["performance"] == values["performance_json"]
    assert envelope["verification"] == values["verification_json"]
    assert envelope["analytics_available"] is True


def test_v2_preserves_explicit_manifest_json_null_instead_of_falling_back():
    values = build_ti_history_projection_values(
        workspace_id=12,
        claim_id=47,
        version_number=3,
        composite_snapshot_id="snap-47-3",
        snapshot_revision_id=None,
        source_kind="LEGACY_SNAPSHOT",
        source_claim_hash=None,
        bundle_json={
            "analytics": {"available": True},
            "performance": {"available": True},
            "verification": {"verification_score": 88},
            "claim_intelligence": {"confidence": 0.99, "institutional_verdict": "SUPPORTED"},
        },
        trust_projection_json={"projection_version": 2, "claim_intelligence": None},
        generated_at=None,
    )
    assert values["claim_intelligence_json"] == {}


def test_v2_compressed_payload_is_smaller_than_expanded_json():
    repeated = {"metric": "metric-name", "unit": "ratio", "state": "AVAILABLE", "value": 0.78}
    items = [dict(repeated, observation=i, explanation="Repeated explanatory content" * 5) for i in range(500)]
    values = build_ti_history_projection_values(
        workspace_id=12,
        claim_id=47,
        version_number=3,
        composite_snapshot_id="snap-47-3",
        snapshot_revision_id=None,
        source_kind="LEGACY_SNAPSHOT",
        source_claim_hash=None,
        bundle_json={"analytics": {"available": True, "metrics": items}},
        trust_projection_json={"projection_version": 2},
        generated_at=None,
    )
    envelope = json.loads(zlib.decompress(values["payload_zlib"]).decode("utf-8"))
    expanded_size = len(json.dumps(envelope, separators=(",", ":")).encode("utf-8"))
    assert len(values["payload_zlib"]) < expanded_size
