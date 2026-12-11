from __future__ import annotations

from typing import Any

from app.services.trust_intelligence_v2 import domain_resolver


def _complete_profiles(identity_count: int = 0) -> dict[str, dict[str, Any]]:
    profiles = {
        pillar: {
            "claim_count": 0,
            "version_count": 0,
            "claim_series_count": 0,
            "claims": (),
            "claim_series": (),
        }
        for pillar in domain_resolver.TRUST_INTELLIGENCE_PILLARS
    }
    identity_rows = tuple(
        {"claim_id": claim_id, "version_number": 1, "series_id": claim_id}
        for claim_id in range(1, identity_count + 1)
    )
    profiles["IDENTITY"].update({
        "claim_count": identity_count,
        "version_count": identity_count,
        "claim_series_count": identity_count,
        "claims": identity_rows,
        "claim_series": identity_rows,
    })
    return profiles


def _patch_graph_builders(monkeypatch) -> None:
    monkeypatch.setattr(
        domain_resolver.TrustIntelligenceService,
        "workspace_claim_lineage_graph",
        classmethod(lambda cls, monitoring: {"graph": "workspace_claim_lineage"}),
    )
    monkeypatch.setattr(
        domain_resolver.TrustIntelligenceService,
        "pillar_trust_state_evolution_graph",
        classmethod(lambda cls, monitoring: {"graph": "pillar_state_evolution"}),
    )


def _patch_summary_builders(monkeypatch) -> None:
    monkeypatch.setattr(
        domain_resolver,
        "build_workspace_analytical_summary",
        lambda profiles, monitoring=None: {"summary_source": "canonical_workspace"},
    )
    monkeypatch.setattr(
        domain_resolver,
        "build_workspace_analytical_monitoring_timeline",
        lambda profiles, monitoring=None: {"timeline_source": "canonical_workspace"},
    )


def _patch_all_builders(monkeypatch) -> None:
    _patch_summary_builders(monkeypatch)
    _patch_graph_builders(monkeypatch)


def _canonical_identity(claim_id: int) -> dict[str, Any]:
    return {
        "specification": {
            "claim_type": domain_resolver.ClaimType.IDENTITY.value,
            "identity": {
                "claim_id": claim_id,
                "version_number": 1,
            },
        }
    }


def test_overview_loads_complete_live_population_in_bounded_projection_batches(monkeypatch):
    profiles = _complete_profiles(identity_count=105)
    claim_inventory = tuple(_canonical_identity(claim_id) for claim_id in range(1, 106))
    source_monitoring = {
        "total_workspace_claims": len(claim_inventory),
        "lower_pillar_claim_versions": len(claim_inventory),
        "claim_series_count": len(claim_inventory),
        "materialized_claim_versions": 105,
        "unresolved_claim_versions": 0,
    }
    calls: dict[str, Any] = {"projection_batches": []}

    class FakeUcs:
        def list_claims(self, *, workspace_id: int):
            calls["list_claims"] = workspace_id
            return claim_inventory

        def load_workspace_trust_intelligence_claim_projections(
            self,
            *,
            workspace_id: int,
            claim_versions: tuple[tuple[int, int], ...] | None = None,
        ):
            assert workspace_id == 7
            assert claim_versions is not None
            calls["projection_batches"].append(tuple(claim_versions))
            return {
                identity: {"analytics": {"available": True}}
                for identity in claim_versions
            }

    def build_history(*, claims, projections):
        calls["builder_claims"] = claims
        calls["builder_projections"] = projections
        return profiles, source_monitoring

    monkeypatch.setattr(
        domain_resolver,
        "build_workspace_pillar_claim_history",
        build_history,
    )
    _patch_all_builders(monkeypatch)

    payload = {
        "trust_intelligence": {"canonical_state": {"state_id": "canonical-ti-state"}},
        "pillar_intelligence": {
            "IDENTITY": {"canonical_ti_marker": "preserve-this-canonical-ti-payload"}
        },
        "workspace_claim_monitoring": {
            "claim_series_count": 999,
            "pillar_intelligence": {"IDENTITY": {"stale": True}},
        },
        "elite_analytics": {"existing_elite_value": "preserve"},
        "canonical_state": {"state_id": "canonical-ti-state"},
        "graphs": {"existing_canonical_graph": {"retained": True}},
        "overview_contract": {"existing_contract_value": "retained"},
    }

    result = domain_resolver._attach_workspace_claim_monitoring(
        payload=payload,
        workspace_id=7,
        ucs=FakeUcs(),
    )

    assert calls["list_claims"] == 7
    assert [len(batch) for batch in calls["projection_batches"]] == [100, 5]
    assert len({identity for batch in calls["projection_batches"] for identity in batch}) == 105
    assert calls["builder_claims"] == claim_inventory
    assert len(calls["builder_projections"]) == 105

    monitoring = result["workspace_claim_monitoring"]
    assert monitoring["claim_series_count"] == 105
    assert monitoring["projection_population_status"] == "COMPLETE"
    assert monitoring["projection_population_complete"] is True
    assert monitoring["projection_batch_count"] == 2
    assert "pillar_intelligence" not in monitoring
    assert result["pillar_intelligence"]["IDENTITY"]["claim_series"] == profiles["IDENTITY"]["claim_series"]
    assert "analytical_intelligence" not in monitoring
    assert monitoring["claim_series_count"] != 999
    assert (
        result["pillar_intelligence"]["IDENTITY"]["canonical_ti"]["canonical_ti_marker"]
        == "preserve-this-canonical-ti-payload"
    )

    assert result["analytical_intelligence"]["summary_source"] == "canonical_workspace"
    assert result["analytical_intelligence"]["monitoring_timeline"] == {
        "timeline_source": "canonical_workspace"
    }
    assert result["graphs"]["existing_canonical_graph"] == {"retained": True}
    assert result["graphs"]["workspace_claim_lineage_graph"] == {
        "graph": "workspace_claim_lineage"
    }
    assert result["graphs"]["pillar_trust_state_evolution_graph"] == {
        "graph": "pillar_state_evolution"
    }
    assert result["overview_contract"]["existing_contract_value"] == "retained"
    assert result["overview_contract"]["workspace_monitoring"][
        "projection_population_complete"
    ] is True

    public_result = domain_resolver.build_institutional_domain_payload(payload=result)
    assert public_result["workspace_claim_monitoring"]["projection_population_complete"] is True
    assert public_result["analytical_intelligence"]["summary_source"] == "canonical_workspace"
    assert (
        public_result["pillar_intelligence"]["IDENTITY"]["canonical_ti"]["canonical_ti_marker"]
        == "preserve-this-canonical-ti-payload"
    )
    assert public_result["graphs"]["workspace_claim_lineage_graph"] == {
        "graph": "workspace_claim_lineage"
    }
    assert public_result["graphs"]["institutional_analytical_monitoring_timeline"] == {
        "timeline_source": "canonical_workspace"
    }


def test_analytical_summary_failure_does_not_break_complete_claim_hierarchy(monkeypatch):
    profiles = _complete_profiles(identity_count=1)
    claim_inventory = (_canonical_identity(101),)
    source_monitoring = {
        "total_workspace_claims": 1,
        "lower_pillar_claim_versions": 1,
        "claim_series_count": 1,
        "materialized_claim_versions": 1,
        "unresolved_claim_versions": 0,
    }

    class FakeUcs:
        def list_claims(self, *, workspace_id: int):
            return claim_inventory

        def load_workspace_trust_intelligence_claim_projections(
            self,
            *,
            workspace_id: int,
            claim_versions: tuple[tuple[int, int], ...] | None = None,
        ):
            return {identity: {} for identity in (claim_versions or ())}

    monkeypatch.setattr(
        domain_resolver,
        "build_workspace_pillar_claim_history",
        lambda *, claims, projections: (profiles, source_monitoring),
    )
    monkeypatch.setattr(
        domain_resolver,
        "build_workspace_analytical_summary",
        lambda profiles, monitoring=None: (_ for _ in ()).throw(RuntimeError("private analytics error")),
    )
    monkeypatch.setattr(
        domain_resolver,
        "build_workspace_analytical_monitoring_timeline",
        lambda profiles, monitoring=None: {"timeline_source": "unexpected"},
    )
    _patch_graph_builders(monkeypatch)

    result = domain_resolver._attach_workspace_claim_monitoring(
        payload={},
        workspace_id=7,
        ucs=FakeUcs(),
    )

    assert result["workspace_claim_monitoring"]["projection_population_complete"] is True
    assert result["pillar_intelligence"]["IDENTITY"]["claim_count"] == 1
    assert result["pillar_intelligence"]["IDENTITY"]["claims"] == profiles["IDENTITY"]["claims"]
    assert result["analytical_intelligence"]["status"] == "UNAVAILABLE"
    assert result["analytical_intelligence"]["error_code"] == "WORKSPACE_ANALYTICS_UNAVAILABLE"
    assert result["graphs"]["workspace_claim_lineage_graph"]["graph"] == "workspace_claim_lineage"
    assert result["graphs"]["pillar_trust_state_evolution_graph"]["graph"] == "pillar_state_evolution"


def test_overview_does_not_mark_failed_workspace_population_complete(monkeypatch):
    _patch_all_builders(monkeypatch)

    class FailingUcs:
        def list_claims(self, *, workspace_id: int):
            raise RuntimeError("workspace inventory read failed")

        def load_workspace_trust_intelligence_claim_projections(
            self,
            *,
            workspace_id: int,
            claim_versions: tuple[tuple[int, int], ...] | None = None,
        ):
            raise AssertionError("Projection read must not run after inventory failure")

    result = domain_resolver._attach_workspace_claim_monitoring(
        payload={"trust_intelligence": {"canonical_state": {"state_id": "ti-1"}}},
        workspace_id=7,
        ucs=FailingUcs(),
    )

    monitoring = result["workspace_claim_monitoring"]
    assert monitoring["status"] == "UNAVAILABLE"
    assert monitoring["projection_population_status"] == "UNAVAILABLE"
    assert monitoring["projection_population_complete"] is False
    assert monitoring["error_code"] == "WORKSPACE_HISTORY_UNAVAILABLE"
    assert "workspace inventory read failed" not in monitoring["error"]
    assert result["analytical_intelligence"]["error_code"] == "WORKSPACE_HISTORY_UNAVAILABLE"
    assert result["analytical_intelligence"]["status"] == "UNAVAILABLE"
    assert result["analytical_intelligence"]["projection_population_complete"] is False
    assert result["analytical_monitoring_timeline"]["status"] == "UNAVAILABLE"
    assert "workspace inventory read failed" not in result["analytical_intelligence"]["error"]
