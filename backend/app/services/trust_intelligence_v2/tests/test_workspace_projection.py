from __future__ import annotations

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
