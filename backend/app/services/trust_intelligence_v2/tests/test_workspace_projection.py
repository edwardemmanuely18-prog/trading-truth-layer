from __future__ import annotations

import json
from datetime import timezone

from types import SimpleNamespace
from typing import Any

import pytest

from app.services.trust_intelligence_v2 import workspace_projection as projection


PILLARS = (
    "IDENTITY", "INFRASTRUCTURE", "FINANCIAL", "TRADING", "RISK",
    "GOVERNANCE", "DUE_DILIGENCE", "TRANSPARENCY", "INTEGRITY",
    "COMPLIANCE", "REPUTATION",
)


class FakeUcs:
    def __init__(self, claims: tuple[Any, ...], projections: dict[Any, Any] | None = None):
        self.persistence = SimpleNamespace(db=object())
        self._claims = claims
        self._projections = projections or {}
        self.calls: list[tuple[Any, ...]] = []

    def list_claim_inventory(self, *, workspace_id: int):
        self.calls.append(("inventory", workspace_id))
        return self._claims

    def load_workspace_trust_intelligence_claim_projections(
        self,
        *,
        workspace_id: int,
        claim_versions: tuple[tuple[int, int], ...] | None = None,
    ):
        self.calls.append(("projections", workspace_id, claim_versions))
        if claim_versions is None:
            return self._projections
        selected = set(claim_versions)
        return {
            identity: value
            for identity, value in self._projections.items()
            if identity in selected
        }


def _profiles() -> dict[str, dict[str, Any]]:
    result = {
        pillar: {
            "claim_count": 0,
            "version_count": 0,
            "claim_series_count": 0,
            "claims": (),
            "claim_series": (),
        }
        for pillar in PILLARS
    }
    result["IDENTITY"] = {
        "claim_count": 1,
        "version_count": 1,
        "claim_series_count": 1,
        "claims": ({"claim_id": 77, "version_number": 1},),
        "claim_series": ({"series_id": 77},),
    }
    return result


def _monitoring() -> dict[str, Any]:
    return {
        "total_workspace_claims": 1,
        "lower_pillar_claim_versions": 1,
        "claim_series_count": 1,
        "materialized_claim_versions": 1,
        "unresolved_claim_versions": 0,
        "revalidation_required_claim_versions": 0,
        "latest_observed_at": "2026-12-18T12:00:00Z",
    }


def _install_builders(monkeypatch, *, claims, projection_map):
    monkeypatch.setattr(
        projection,
        "build_workspace_pillar_claim_history",
        lambda *, claims, projections: (_profiles(), _monitoring()),
    )
    monkeypatch.setattr(
        projection,
        "build_workspace_claim_series_directory",
        lambda *, claims: {
            "monitoring": {
                "claim_series_count": 1,
                "lower_pillar_claim_versions": 1,
                "unmapped_claim_count": 0,
                "per_pillar": {
                    pillar: {
                        "claim_series_count": 1 if pillar == "IDENTITY" else 0,
                        "linked_succession_series_count": 0,
                        "independent_series_count": 1 if pillar == "IDENTITY" else 0,
                        "historical_version_count": 0,
                    }
                    for pillar in PILLARS
                },
            }
        },
    )
    analytical_inputs: list[tuple[Any, Any]] = []

    def summary(profiles, *, monitoring=None):
        analytical_inputs.append((profiles, monitoring))
        return {"status": "AVAILABLE", "summary": "canonical"}

    monkeypatch.setattr(projection, "build_workspace_analytical_summary", summary)
    monkeypatch.setattr(
        projection,
        "build_workspace_analytical_monitoring_timeline",
        lambda profiles, *, monitoring=None: {"status": "AVAILABLE", "points": []},
    )
    monkeypatch.setattr(
        projection.TrustIntelligenceService,
        "workspace_claim_lineage_graph",
        staticmethod(lambda monitoring: {"graph": "lineage"}),
    )
    monkeypatch.setattr(
        projection.TrustIntelligenceService,
        "pillar_trust_state_evolution_graph",
        staticmethod(lambda monitoring: {"graph": "state-evolution"}),
    )
    monkeypatch.setattr(
        projection,
        "_latest_market_context_references",
        lambda db, *, workspace_id: {
            "owner": "MARKET_ENVIRONMENT",
            "status": "NOT_MATERIALIZED",
            "snapshot_count": 0,
            "claim_version_count_with_snapshot": 0,
            "available_snapshot_count": 0,
            "observation_reference_count": 0,
            "environment_state_reference_count": 0,
        },
    )
    return analytical_inputs


def test_workspace_projection_reuses_canonical_builders_and_reconciles_population(monkeypatch):
    claims = ({"specification": {"identity": {"claim_id": 77, "version_number": 1}}},)
    ucs = FakeUcs(claims, {(77, 1): {"analytics": {"available": True}}})
    analytical_inputs = _install_builders(monkeypatch, claims=claims, projection_map=ucs._projections)

    payload = projection.build_workspace_projection_payload(workspace_id=9, ucs=ucs)

    assert ucs.calls == [
        ("inventory", 9),
        ("projections", 9, ((77, 1),)),
    ]
    assert payload["workspace_id"] == 9
    assert payload["projection_population_complete"] is True
    assert payload["pillar_intelligence"]["IDENTITY"]["claim_count"] == 1
    assert payload["analytical_intelligence"]["summary"] == "canonical"
    assert payload["graphs"]["workspace_claim_lineage_graph"] == {"graph": "lineage"}
    assert payload["graphs"]["pillar_trust_state_evolution_graph"] == {"graph": "state-evolution"}
    assert payload["market_context"]["owner"] == "MARKET_ENVIRONMENT"
    assert payload["build_diagnostics"]["canonical_claim_inventory_count"] == 1
    assert payload["build_diagnostics"]["unique_lower_pillar_claim_count"] == 1

    # Analytics receives the same raw canonical profiles and the full original
    # monitoring envelope used by the live (pre-prematerialized) Overview path.
    assert analytical_inputs[0][0]["IDENTITY"]["claim_count"] == 1
    assert analytical_inputs[0][1]["pillar_intelligence"]["IDENTITY"]["claim_count"] == 1


def test_workspace_projection_refuses_incomplete_or_non_reconciling_profiles(monkeypatch):
    claims = ({"specification": {"identity": {"claim_id": 77, "version_number": 1}}},)
    ucs = FakeUcs(claims)
    _install_builders(monkeypatch, claims=claims, projection_map={})
    monkeypatch.setattr(
        projection,
        "build_workspace_pillar_claim_history",
        lambda *, claims, projections: (
            {**_profiles(), "REPUTATION": None},
            _monitoring(),
        ),
    )

    with pytest.raises(ValueError, match="all eleven"):
        projection.build_workspace_projection_payload(workspace_id=9, ucs=ucs)


def test_workspace_projection_rejects_population_mismatch(monkeypatch):
    claims = ({"specification": {"identity": {"claim_id": 77, "version_number": 1}}},)
    ucs = FakeUcs(claims)
    _install_builders(monkeypatch, claims=claims, projection_map={})
    bad_monitoring = {**_monitoring(), "total_workspace_claims": 2}
    monkeypatch.setattr(
        projection,
        "build_workspace_pillar_claim_history",
        lambda *, claims, projections: (_profiles(), bad_monitoring),
    )

    with pytest.raises(ValueError, match="does not match canonical inventory"):
        projection.build_workspace_projection_payload(workspace_id=9, ucs=ucs)


def test_workspace_projection_payload_checksum_is_verified():
    payload = {"workspace_id": 9, "projection_population_complete": True, "values": [1, 2, 3]}
    compressed, digest, original_bytes = projection.encode_workspace_projection(payload)

    # Very small JSON documents can grow slightly after zlib framing;
    # verify the reported source size and round-trip instead of assuming a
    # compression ratio for every possible workspace payload.
    assert original_bytes > 0
    assert compressed
    assert projection.decode_workspace_projection(compressed, digest) == payload
    with pytest.raises(ValueError, match="HASH_MISMATCH"):
        projection.decode_workspace_projection(compressed, "0" * 64)


def test_refresh_request_is_a_noop_when_rollout_flag_is_disabled(monkeypatch):
    monkeypatch.delenv("TTL_TI_WORKSPACE_PROJECTION_ENABLED", raising=False)

    class NoTouchSession:
        def execute(self, *_args, **_kwargs):
            raise AssertionError("Disabled rollout must not touch the optional projection schema.")

    assert projection.request_workspace_projection_refresh(NoTouchSession(), workspace_id=9) is None


def test_disabled_projection_read_is_a_noop(monkeypatch):
    monkeypatch.delenv("TTL_TI_WORKSPACE_PROJECTION_ENABLED", raising=False)

    class NoTouchSession:
        def execute(self, *_args, **_kwargs):
            raise AssertionError("Disabled rollout must not query projection tables.")

    assert projection.load_workspace_projection(NoTouchSession(), workspace_id=9) == {
        "projection_status": "NOT_CONFIGURED",
        "payload": None,
        "metadata": {"workspace_id": 9},
    }



def test_workspace_projection_excludes_trust_intelligence_claim_from_lower_pillar_history(monkeypatch):
    claims = (
        {
            "specification": {
                "claim_type": "TRUST_INTELLIGENCE",
                "identity": {"claim_id": 900, "version_number": 4},
            }
        },
        {
            "specification": {
                "claim_type": "IDENTITY",
                "identity": {"claim_id": 77, "version_number": 1},
            }
        },
    )
    ucs = FakeUcs(claims, {(77, 1): {"analytics": {"available": True}}})
    captured: list[tuple[tuple[int, int], ...]] = []

    def capture(*, claims, projections):
        captured.append(tuple(sorted(projections.keys())))
        return _profiles(), {
            **_monitoring(),
            "total_workspace_claims": len(claims),
        }

    _install_builders(monkeypatch, claims=claims, projection_map=ucs._projections)
    monkeypatch.setattr(projection, "build_workspace_pillar_claim_history", capture)

    payload = projection.build_workspace_projection_payload(workspace_id=9, ucs=ucs)

    assert captured == [((77, 1),)]
    assert ucs.calls[1] == ("projections", 9, ((77, 1),))
    assert payload["build_diagnostics"]["canonical_claim_inventory_count"] == 2
    assert payload["build_diagnostics"]["unique_lower_pillar_claim_count"] == 1

def test_workspace_projection_storage_compaction_round_trips_exact_public_shape():
    first_claim = {
        "claim_id": 77,
        "version_number": 1,
        "name": "Original canonical claim",
        "lifecycle": "SUPERSEDED",
        "verification": {"state": "VERIFIED", "components": [{"component": "INTEGRITY"}]},
        "analytics": {
            "analytical_profile": {"observations": [{"key": "metric", "value": 12}]},
            "source_metric_inventory": {
                "items": [{"evidence_id": f"evidence-{index}", "label": "source metric"} for index in range(100)],
            },
        },
    }
    current_claim = {
        "claim_id": 78,
        "version_number": 2,
        "name": "Current canonical claim",
        "lifecycle": "ACTIVE",
        "verification": {"state": "VERIFIED", "components": [{"component": "INTEGRITY"}]},
        "analytics": {
            "analytical_profile": {"observations": [{"key": "metric", "value": 13}]},
            "source_metric_inventory": {
                "items": [{"evidence_id": f"current-evidence-{index}", "label": "current source metric"} for index in range(100)],
            },
        },
    }
    series = {
        "series_id": 77,
        "claim_type": "IDENTITY",
        "claim_count": 2,
        "version_count": 2,
        "current_claim_id": 78,
        "current_version_number": 2,
        "linked_version_lineage": True,
        "lineage_class": "VERSION_LINEAGE",
        "versions": (dict(first_claim), dict(current_claim)),
        "current": dict(current_claim),
    }
    timeline = {
        "graph_id": "institutional_analytical_monitoring_timeline",
        "observation_count": 2,
        "pillars": ({"pillar": "IDENTITY", "points": ({"timestamp": "2026-12-19T12:00:00Z", "value": 12},)},),
        "iec_source_metrics": {
            "status": "AVAILABLE",
            "items": ({"evidence_id": "evidence-77", "source_reported_not_independently_verified": True},),
        },
    }
    iec_source_metrics = {
        "status": "AVAILABLE",
        "items": ({"evidence_id": "evidence-77", "source_reported_not_independently_verified": True},),
    }
    payload = {
        "workspace_id": 9,
        "pillar_intelligence": {
            "IDENTITY": {
                "claim_count": 2,
                "version_count": 2,
                "claims": (dict(first_claim), dict(current_claim)),
                "claim_series": (series,),
            }
        },
        "analytical_intelligence": {
            "status": "AVAILABLE",
            "iec_source_metrics": iec_source_metrics,
            "monitoring_timeline": timeline,
        },
        "analytical_monitoring_timeline": timeline,
        "graphs": {
            "institutional_analytical_monitoring_timeline": timeline,
            "other_graph": {"status": "AVAILABLE"},
        },
    }

    normalized_expected = json.loads(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
    )
    compact = projection._compact_workspace_projection_for_storage(payload)

    assert compact["__ttl_workspace_projection_storage__"]["format"] == (
        "TTL_TI_WORKSPACE_PROJECTION_COMPACT_V1"
    )
    assert compact["pillar_intelligence"]["IDENTITY"]["claim_series"][0]["__ttl_version_refs"] == [0, 1]
    assert compact["pillar_intelligence"]["IDENTITY"]["claim_series"][0]["__ttl_current_ref"] == 1
    assert "versions" not in compact["pillar_intelligence"]["IDENTITY"]["claim_series"][0]
    assert "current" not in compact["pillar_intelligence"]["IDENTITY"]["claim_series"][0]
    assert "monitoring_timeline" not in compact["analytical_intelligence"]
    assert "institutional_analytical_monitoring_timeline" not in compact["graphs"]
    assert "iec_source_metrics" not in compact["analytical_monitoring_timeline"]

    raw_original = json.dumps(
        normalized_expected,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    raw_compact = json.dumps(
        compact,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    assert len(raw_compact) < len(raw_original)

    compressed, digest, raw_bytes = projection.encode_workspace_projection(payload)
    decoded = projection.decode_workspace_projection(compressed, digest)

    assert raw_bytes == len(raw_compact)
    assert decoded == normalized_expected
    assert decoded["pillar_intelligence"]["IDENTITY"]["claim_series"][0]["versions"] == [
        decoded["pillar_intelligence"]["IDENTITY"]["claims"][0],
        decoded["pillar_intelligence"]["IDENTITY"]["claims"][1],
    ]
    assert decoded["pillar_intelligence"]["IDENTITY"]["claim_series"][0]["current"] == (
        decoded["pillar_intelligence"]["IDENTITY"]["claims"][1]
    )
    assert decoded["analytical_intelligence"]["monitoring_timeline"] == (
        decoded["analytical_monitoring_timeline"]
    )
    assert decoded["graphs"]["institutional_analytical_monitoring_timeline"] == (
        decoded["analytical_monitoring_timeline"]
    )
    assert decoded["analytical_monitoring_timeline"]["iec_source_metrics"] == (
        decoded["analytical_intelligence"]["iec_source_metrics"]
    )
    assert decoded["analytical_monitoring_timeline"]["iec_source_metrics"] == (
        normalized_expected["analytical_monitoring_timeline"]["iec_source_metrics"]
    )


def test_workspace_projection_decode_remains_backward_compatible_with_legacy_storage():
    legacy_payload = {
        "workspace_id": 9,
        "pillar_intelligence": {
            "IDENTITY": {
                "claims": [{"claim_id": 77, "version_number": 1}],
                "claim_series": [{
                    "series_id": 77,
                    "versions": [{"claim_id": 77, "version_number": 1}],
                    "current": {"claim_id": 77, "version_number": 1},
                }],
            }
        },
    }
    raw = json.dumps(
        legacy_payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    compressed = projection.zlib.compress(raw, level=6)
    digest = projection.hashlib.sha256(raw).hexdigest()

    assert projection.decode_workspace_projection(compressed, digest) == legacy_payload


def test_workspace_projection_compaction_rejects_invalid_series_reference():
    stored_payload = {
        "__ttl_workspace_projection_storage__": {
            "format": "TTL_TI_WORKSPACE_PROJECTION_COMPACT_V1",
            "compacted_pillars": ["IDENTITY"],
            "analytical_timeline_alias": False,
            "graph_timeline_alias": False,
            "timeline_iec_source_metrics_alias": False,
        },
        "pillar_intelligence": {
            "IDENTITY": {
                "claims": [{"claim_id": 77, "version_number": 1}],
                "claim_series": [{
                    "series_id": 77,
                    "__ttl_version_refs": [3],
                    "__ttl_current_ref": 0,
                }],
            }
        },
    }

    with pytest.raises(ValueError, match="VERSION_REF_INVALID"):
        projection._expand_workspace_projection_from_storage(stored_payload)




def test_workspace_projection_transport_returns_compact_blob_without_expanding(monkeypatch):
    payload = {
        "workspace_id": 1,
        "projection_population_complete": True,
        "pillar_intelligence": {
            "IDENTITY": {
                "claim_count": 1,
                "claims": [{"claim_id": 77, "version_number": 1}],
                "claim_series": [{
                    "series_id": 77,
                    "versions": [{"claim_id": 77, "version_number": 1}],
                    "current": {"claim_id": 77, "version_number": 1},
                }],
            }
        },
    }
    compressed, digest, uncompressed_bytes = projection.encode_workspace_projection(payload)
    built_at = projection.datetime.now(timezone.utc)
    row = {
        "generation": 1,
        "projection_schema_version": 1,
        "head_payload_sha256": digest,
        "built_at": built_at,
        "source_claim_inventory_count": 61,
        "source_projection_count": 52,
        "payload_zlib": compressed,
        "payload_sha256": digest,
        "payload_uncompressed_bytes": uncompressed_bytes,
        "payload_compressed_bytes": len(compressed),
        "requested_generation": 1,
        "completed_generation": 1,
        "queue_status": "READY",
        "last_error_code": None,
    }

    class FakeMappings:
        def first(self):
            return row

    class FakeResult:
        def mappings(self):
            return FakeMappings()

    class FakeDb:
        def execute(self, statement, params):
            assert params == {"workspace_id": 1}
            return FakeResult()

    monkeypatch.setattr(projection, "workspace_projection_enabled", lambda: True)
    monkeypatch.setattr(
        projection,
        "decode_workspace_projection",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("legacy decoder must not run")),
    )

    transport = projection.load_workspace_projection_transport(FakeDb(), workspace_id=1)

    assert transport["projection_status"] == "CURRENT"
    assert transport["payload"] is None
    assert transport["payload_transport"]["encoding"] == "ZLIB_BASE64"
    assert transport["payload_transport"]["storage_format"] == "TTL_TI_WORKSPACE_PROJECTION_COMPACT_V1"
    assert projection.base64.b64decode(transport["payload_transport"]["data_base64"]) == compressed
    assert transport["payload_transport"]["payload_sha256"] == digest
    assert transport["metadata"]["generation"] == 1
    assert transport["metadata"]["source_claim_inventory_count"] == 61
    assert transport["metadata"]["source_projection_count"] == 52


def test_workspace_projection_transport_rejects_head_payload_hash_mismatch(monkeypatch):
    compressed, digest, uncompressed_bytes = projection.encode_workspace_projection({"workspace_id": 1})
    row = {
        "generation": 1,
        "projection_schema_version": 1,
        "head_payload_sha256": "0" * 64,
        "built_at": None,
        "source_claim_inventory_count": 1,
        "source_projection_count": 1,
        "payload_zlib": compressed,
        "payload_sha256": digest,
        "payload_uncompressed_bytes": uncompressed_bytes,
        "payload_compressed_bytes": len(compressed),
        "requested_generation": 1,
        "completed_generation": 1,
        "queue_status": "READY",
        "last_error_code": None,
    }

    class FakeMappings:
        def first(self):
            return row

    class FakeResult:
        def mappings(self):
            return FakeMappings()

    class FakeDb:
        def execute(self, statement, params):
            return FakeResult()

    monkeypatch.setattr(projection, "workspace_projection_enabled", lambda: True)

    with pytest.raises(RuntimeError, match="TRANSPORT_METADATA_INVALID"):
        projection.load_workspace_projection_transport(FakeDb(), workspace_id=1)
