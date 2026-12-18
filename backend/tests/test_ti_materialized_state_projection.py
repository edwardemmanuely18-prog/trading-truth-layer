from __future__ import annotations

import hashlib

import pytest

from app.services.trust_intelligence_v2.materialized_state_projection import (
    GRAPH_FIELDS,
    TI_MATERIALIZED_STATE_CACHE_MAX_BYTES,
    TI_MATERIALIZED_STATE_CACHE_MAX_ENTRIES,
    TI_MATERIALIZED_STATE_CACHE_MAX_ENTRY_BYTES,
    TI_MATERIALIZED_STATE_CACHE_TTL_SECONDS,
    TI_MATERIALIZED_STATE_PAYLOAD_CACHE,
    TIBoundedRawPayloadCache,
    build_ti_materialized_state_payload,
    build_ti_materialized_state_projection_values,
    decode_ti_materialized_state_payload,
    overview_projection_from_payload,
    subdomain_projection_from_payload,
)


def _source_payload():
    manifest = {
        "projection_version": 13,
        "trust_intelligence": {
            "state": "STABLE",
            "confidence": 0.91,
            "institutional_confidence_index": 88.5,
        },
        "canonical_state": {"state": "MANIFEST_STATE"},
        "subdomains": {
            "TI-01": {"pillar_rows": [{"pillar": 1, "score": 80}]},
            # Explicit JSON null must suppress bundle fallback for this exact key.
            "TI-02": None,
        },
        "pillar_relationships": [{"source": "TI-01", "target": "TI-02"}],
        "dependency_manifest": {"nodes": ["TI-01", "TI-02"]},
        "temporal_context": {"as_of": "2026-12-15"},
        "elite_analytics": {
            "metadata": {"contract": "elite-v3"},
            "methodology_version": "3.2",
            "basis": {"source": "governed"},
            "limitations": ["illustrative"],
            "graphs": {
                "dependency_graph": {"nodes": 4},
                "pillar_coverage_heatmap_graph": {"cells": 11},
                "verification_coverage_graph": {"coverage": 0.9},
            },
            "state_determination": {"state": "STABLE"},
            "institutional_confidence_index": {"value": 88.5},
        },
    }
    bundle_ti = {
        "canonical_state": {"state": "BUNDLE_STATE"},
        "subdomains": {
            "TI-01": {"pillar_rows": [{"pillar": 1, "score": 1}]},
            "TI-02": {"must_not_fallback": True},
            "TI-03": {"materiality": "HIGH"},
            "TI-04": {"verification": "READY"},
            "TI-08": {"decision": "APPROVE"},
        },
        "pillar_relationships": [{"source": "BUNDLE", "target": "FALLBACK"}],
        "dependency_manifest": {"nodes": ["bundle"]},
        "temporal_context": {"as_of": "bundle"},
        "elite_analytics": {
            "metadata": {"contract": "bundle-elite"},
            "graphs": {"dependency_graph": {"nodes": 99}},
        },
    }
    bundle_elite = {
        "subdomains": {
            "TI-04": {"verification": "ELITE_FALLBACK"},
            "TI-05": {"stability": "HIGH"},
        },
        "metadata": {"contract": "elite-fallback"},
        "graphs": {"trust_stability_timeline": {"points": 6}},
    }
    return manifest, bundle_ti, bundle_elite


def test_builder_preserves_overview_and_per_key_subdomain_fallback_semantics():
    manifest, bundle_ti, bundle_elite = _source_payload()
    payload, missing = build_ti_materialized_state_payload(
        composite_snapshot_id="ucs-v2:61:1:registry",
        generated_at="2026-12-15T07:00:00+03:00",
        trust_projection_json=manifest,
        canonical_trust_intelligence=bundle_ti,
        canonical_elite_fallback=bundle_elite,
    )

    assert missing == []
    assert payload["overview_fields"]["state"] == "STABLE"
    assert payload["canonical_state"] == {"state": "MANIFEST_STATE"}
    # Overview selects the first non-empty subdomain root.
    assert payload["subdomains"]["TI-01"]["pillar_rows"][0]["score"] == 80
    # Exact-key subdomain reader coalesces each key independently.
    assert payload["subdomains_by_key"]["TI-03"] == {"materiality": "HIGH"}
    assert payload["subdomains_by_key"]["TI-04"] == {"verification": "READY"}
    assert payload["subdomains_by_key"]["TI-05"] == {"stability": "HIGH"}
    # Explicit manifest JSON null blocks fallback for TI-02.
    assert "TI-02" not in payload["subdomains_by_key"]
    assert payload["pillar_relationships"] == [{"source": "TI-01", "target": "TI-02"}]
    assert payload["elite_analytics"]["metadata"] == {"contract": "elite-v3"}
    assert payload["elite_analytics"]["dependency_graph"] == {"nodes": 4}
    assert payload["elite_analytics"]["pillar_coverage_heatmap_graph"] == {"cells": 11}


def test_ti04_special_graph_is_cached_without_leaking_into_other_subdomain_contracts():
    assert "pillar_coverage_heatmap_graph" not in GRAPH_FIELDS
    all_envelope_graphs = GRAPH_FIELDS + ("pillar_coverage_heatmap_graph",)
    manifest = {"elite_analytics": {"graphs": {field: {"field": field} for field in all_envelope_graphs}}}
    payload, missing = build_ti_materialized_state_payload(
        composite_snapshot_id="snapshot-2",
        generated_at=None,
        trust_projection_json=manifest,
        canonical_trust_intelligence={"canonical_state": {}, "subdomains": {"TI-04": {}}},
        canonical_elite_fallback={},
    )
    assert "pillar_coverage_heatmap_graph" not in missing
    assert payload["elite_analytics"]["pillar_coverage_heatmap_graph"] == {"field": "pillar_coverage_heatmap_graph"}
    ti04 = subdomain_projection_from_payload(payload, "TI-04")
    assert ti04["elite_analytics"]["pillar_coverage_heatmap_graph"] == {"field": "pillar_coverage_heatmap_graph"}
    ti05 = subdomain_projection_from_payload(payload, "TI-05")
    assert "pillar_coverage_heatmap_graph" not in ti05["elite_analytics"]


def test_overview_reconstruction_uses_overview_root_and_rebuilds_pillar_intelligence():
    manifest, bundle_ti, bundle_elite = _source_payload()
    payload, _ = build_ti_materialized_state_payload(
        composite_snapshot_id="snapshot-overview",
        generated_at="2026-12-15T00:00:00Z",
        trust_projection_json=manifest,
        canonical_trust_intelligence=bundle_ti,
        canonical_elite_fallback=bundle_elite,
    )
    seen = {}

    def pillar_builder(subdomains):
        seen["subdomains"] = subdomains
        return {"reconstructed_from": sorted(subdomains)}

    result = overview_projection_from_payload(payload, pillar_builder)
    ti = result["trust_intelligence"]
    assert result["composite_snapshot_id"] == "snapshot-overview"
    assert result["projection_version"] == 13
    assert ti["subdomains"]["TI-01"]["pillar_rows"][0]["score"] == 80
    assert seen["subdomains"] == ti["subdomains"]
    assert ti["pillar_intelligence"] == {"reconstructed_from": ["TI-01", "TI-02"]}
    assert ti["canonical_state"] == {"state": "MANIFEST_STATE"}
    assert ti["elite_analytics"]["metadata"] == {"contract": "elite-v3"}


def test_subdomain_reconstruction_retains_ti04_graphs_and_ti08_decision_context():
    manifest, bundle_ti, bundle_elite = _source_payload()
    payload, _ = build_ti_materialized_state_payload(
        composite_snapshot_id="snapshot-subdomain",
        generated_at=None,
        trust_projection_json=manifest,
        canonical_trust_intelligence=bundle_ti,
        canonical_elite_fallback=bundle_elite,
    )
    ti04 = subdomain_projection_from_payload(payload, "TI-04")
    assert ti04["subdomain"] == {"verification": "READY"}
    assert "pillar_coverage_heatmap_graph" in ti04["elite_analytics"]
    assert "trust_stability_timeline" not in ti04["elite_analytics"]
    ti08 = subdomain_projection_from_payload(payload, "TI-08")
    assert ti08["subdomain"] == {"decision": "APPROVE"}
    assert ti08["elite_analytics"]["state_determination"] == {"state": "STABLE"}
    assert ti08["elite_analytics"]["institutional_confidence_index"] == {"value": 88.5}


def test_explicit_null_in_manifest_canonical_state_and_elite_blocks_bundle_fallback():
    manifest = {"canonical_state": None, "elite_analytics": None}
    bundle_ti = {
        "canonical_state": {"must_not_fallback": True},
        "subdomains": {"TI-01": {"present": True}},
        "elite_analytics": {"metadata": {"must_not_fallback": True}},
    }
    bundle_elite = {"metadata": {"must_not_fallback": True}}
    payload, missing = build_ti_materialized_state_payload(
        composite_snapshot_id="snapshot-explicit-null",
        generated_at=None,
        trust_projection_json=manifest,
        canonical_trust_intelligence=bundle_ti,
        canonical_elite_fallback=bundle_elite,
    )
    assert payload["canonical_state"] == {}
    assert "metadata" not in payload["elite_analytics"]
    assert "canonical_state" in missing
    assert "elite_analytics" in missing


def test_compressed_envelope_is_deterministic_and_checksum_verified():
    values = build_ti_materialized_state_projection_values(
        workspace_id=1,
        claim_id=61,
        version_number=1,
        composite_snapshot_id="snapshot-compressed",
        snapshot_revision_id=None,
        source_kind="LEGACY_SNAPSHOT",
        source_claim_hash=None,
        trust_projection_json={"projection_version": 13},
        canonical_trust_intelligence={
            "canonical_state": {"state": "STABLE"},
            "subdomains": {"TI-01": {"payload": "x" * 2048}},
            "elite_analytics": {"metadata": {"methodology": "v1"}},
        },
        canonical_elite_fallback={},
        generated_at="2026-12-15T00:00:00Z",
    )
    values2 = build_ti_materialized_state_projection_values(
        workspace_id=1,
        claim_id=61,
        version_number=1,
        composite_snapshot_id="snapshot-compressed",
        snapshot_revision_id=None,
        source_kind="LEGACY_SNAPSHOT",
        source_claim_hash=None,
        trust_projection_json={"projection_version": 13},
        canonical_trust_intelligence={
            "canonical_state": {"state": "STABLE"},
            "subdomains": {"TI-01": {"payload": "x" * 2048}},
            "elite_analytics": {"metadata": {"methodology": "v1"}},
        },
        canonical_elite_fallback={},
        generated_at="2026-12-15T00:00:00Z",
    )
    assert values["payload_zlib"] == values2["payload_zlib"]
    assert values["payload_sha256"] == hashlib.sha256(
        __import__("zlib").decompress(values["payload_zlib"])
    ).hexdigest()
    decoded = decode_ti_materialized_state_payload(
        values["payload_zlib"],
        expected_sha256=values["payload_sha256"],
        expected_uncompressed_bytes=values["payload_uncompressed_bytes"],
    )
    assert decoded["composite_snapshot_id"] == "snapshot-compressed"
    assert values["payload_compressed_bytes"] < values["payload_uncompressed_bytes"]


def test_checksum_and_payload_size_corruption_are_rejected():
    values = build_ti_materialized_state_projection_values(
        workspace_id=1, claim_id=61, version_number=1,
        composite_snapshot_id="snapshot-invalid", snapshot_revision_id=None,
        source_kind="LEGACY_SNAPSHOT", source_claim_hash=None,
        canonical_trust_intelligence={"subdomains": {"TI-01": {"x": 1}}},
    )
    with pytest.raises(ValueError, match="checksum"):
        decode_ti_materialized_state_payload(
            values["payload_zlib"],
            expected_sha256="0" * 64,
            expected_uncompressed_bytes=values["payload_uncompressed_bytes"],
        )
    with pytest.raises(ValueError, match="size metadata"):
        decode_ti_materialized_state_payload(
            values["payload_zlib"],
            expected_sha256=values["payload_sha256"],
            expected_uncompressed_bytes=64 * 1024 * 1024 + 1,
        )


def test_immutable_and_legacy_provenance_are_distinct_and_validated():
    immutable = build_ti_materialized_state_projection_values(
        workspace_id=1, claim_id=61, version_number=2,
        composite_snapshot_id="revision-snapshot",
        snapshot_revision_id="revision-uuid",
        source_kind="IMMUTABLE_REVISION",
        source_claim_hash="A" * 64,
        canonical_trust_intelligence={"subdomains": {"TI-01": {}}},
    )
    assert immutable["source_hash_verified"] is True
    assert immutable["source_claim_hash"] == "a" * 64
    legacy = build_ti_materialized_state_projection_values(
        workspace_id=1, claim_id=61, version_number=1,
        composite_snapshot_id="legacy-snapshot",
        snapshot_revision_id=None,
        source_kind="LEGACY_SNAPSHOT",
        source_claim_hash=None,
        canonical_trust_intelligence={"subdomains": {"TI-01": {}}},
    )
    assert legacy["source_hash_verified"] is False
    assert legacy["source_claim_hash"] is None
    with pytest.raises(ValueError, match="SHA-256"):
        build_ti_materialized_state_projection_values(
            workspace_id=1, claim_id=61, version_number=3,
            composite_snapshot_id="bad-revision",
            snapshot_revision_id="revision-uuid",
            source_kind="IMMUTABLE_REVISION",
            source_claim_hash="not-a-hash",
        )


def test_null_overview_fields_are_omitted_and_missing_subdomain_metadata_stays_absent():
    payload, _ = build_ti_materialized_state_payload(
        composite_snapshot_id="snapshot-null-fields",
        generated_at=None,
        trust_projection_json={"trust_intelligence": {"state": None, "confidence": 0.8},
                               "subdomains": {"TI-01": {"pillars": []}}},
        canonical_trust_intelligence={},
        canonical_elite_fallback={"subdomains": {"TI-01": {"pillars": []}}},
    )
    assert "state" not in payload["overview_fields"]
    assert payload["overview_fields"]["confidence"] == 0.8
    subdomain = subdomain_projection_from_payload(payload, "TI-01")
    assert "metadata" not in subdomain["elite_analytics"]



def test_raw_payload_cache_is_tenant_and_revision_scoped_and_returns_immutable_bytes():
    cache = TIBoundedRawPayloadCache(max_entries=8, max_bytes=128, max_entry_bytes=64, ttl_seconds=30)
    workspace_a_key = ("db-a", 10, 500, 1, "snapshot-a", "revision-a", "sha-a")
    workspace_b_key = ("db-a", 11, 500, 1, "snapshot-a", "revision-a", "sha-a")
    revision_b_key = ("db-a", 10, 500, 1, "snapshot-b", "revision-b", "sha-b")
    original = b'{"state":"CURRENT"}'

    assert cache.put(workspace_a_key, original) is True
    assert cache.get(workspace_a_key) == original
    assert cache.get(workspace_b_key) is None
    assert cache.get(revision_b_key) is None
    assert cache.stats()["hits"] == 1
    assert cache.stats()["misses"] == 2


def test_raw_payload_cache_enforces_entry_and_total_byte_limits_with_lru_eviction():
    cache = TIBoundedRawPayloadCache(max_entries=2, max_bytes=8, max_entry_bytes=6, ttl_seconds=30)
    assert cache.put(("a",), b"1234") is True
    assert cache.put(("b",), b"5678") is True
    assert cache.get(("a",)) == b"1234"  # a becomes most-recently used
    assert cache.put(("c",), b"abcd") is True
    assert cache.get(("b",)) is None
    assert cache.get(("a",)) == b"1234"
    assert cache.stats()["evictions"] == 1
    assert cache.put(("oversize",), b"1234567") is False


def test_raw_payload_cache_clear_removes_values_and_resets_metrics():
    cache = TIBoundedRawPayloadCache(max_entries=2, max_bytes=32, max_entry_bytes=16, ttl_seconds=30)
    cache.put(("key",), b"payload")
    assert cache.get(("key",)) == b"payload"
    cache.clear()
    assert cache.get(("key",)) is None
    stats = cache.stats()
    assert stats["entries"] == 0
    assert stats["bytes"] == 0
    assert stats["hits"] == 0
    assert stats["misses"] == 1


def test_raw_payload_cache_expires_entries(monkeypatch):
    import app.services.trust_intelligence_v2.materialized_state_projection as projection

    now = [100.0]
    monkeypatch.setattr(projection, "monotonic", lambda: now[0])
    cache = TIBoundedRawPayloadCache(max_entries=2, max_bytes=32, max_entry_bytes=16, ttl_seconds=5)
    key = ("tenant", 22, 900, 1, "revision", "checksum")
    assert cache.put(key, b"verified-json") is True
    assert cache.get(key) == b"verified-json"
    now[0] += 6
    assert cache.get(key) is None
    assert cache.stats()["entries"] == 0



def test_raw_payload_cache_serializes_cold_loads_for_the_same_key():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Lock
    from time import sleep

    cache = TIBoundedRawPayloadCache(max_entries=8, max_bytes=128, max_entry_bytes=64, ttl_seconds=30)
    key = ("db", 31, 700, 2, "snapshot", "revision", "checksum")
    load_lock = Lock()
    load_count = [0]

    def load_once():
        cached = cache.get(key)
        if cached is not None:
            return cached
        with cache.lock_for(key):
            cached = cache.get(key, record_miss=False)
            if cached is not None:
                return cached
            with load_lock:
                load_count[0] += 1
            sleep(0.02)
            payload = b'{"state":"READY"}'
            cache.put(key, payload)
            return payload

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: load_once(), range(8)))

    assert results == [b'{"state":"READY"}'] * 8
    assert load_count[0] == 1
    assert cache.stats()["entries"] == 1


def test_production_ti_payload_cache_stays_within_free_instance_budget():
    assert TI_MATERIALIZED_STATE_CACHE_MAX_ENTRIES == 32
    assert TI_MATERIALIZED_STATE_CACHE_MAX_BYTES == 16 * 1024 * 1024
    assert TI_MATERIALIZED_STATE_CACHE_MAX_ENTRY_BYTES == 8 * 1024 * 1024
    assert TI_MATERIALIZED_STATE_CACHE_TTL_SECONDS == 45.0
    assert TI_MATERIALIZED_STATE_PAYLOAD_CACHE.max_bytes <= TI_MATERIALIZED_STATE_CACHE_MAX_BYTES
    assert TI_MATERIALIZED_STATE_PAYLOAD_CACHE.max_entry_bytes <= TI_MATERIALIZED_STATE_CACHE_MAX_ENTRY_BYTES


def test_ti_materialized_state_cache_rejects_entries_above_configured_limit():
    cache = TIBoundedRawPayloadCache(
        max_entries=4,
        max_bytes=16,
        max_entry_bytes=8,
        ttl_seconds=45,
    )
    assert cache.put(("small",), b"12345678") is True
    assert cache.put(("large",), b"123456789") is False
    assert cache.stats()["entries"] == 1
    assert cache.stats()["bytes"] == 8
