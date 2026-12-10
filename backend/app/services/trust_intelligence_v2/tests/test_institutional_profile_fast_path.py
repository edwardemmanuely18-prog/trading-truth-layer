from __future__ import annotations

from app.services.trust_intelligence_v2 import domain_resolver


def _materialized_payload(*, workspace_id: int, claim_id: int, version_number: int):
    return {
        "workspace_id": workspace_id,
        "claim_id": claim_id,
        "version_number": version_number,
        "metadata": {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "generated_at": "2026-11-20T08:31:42Z",
            "methodology_version": "TI-ELITE-V2-STATE-1.0",
        },
        "trust_intelligence": {
            "canonical_state": {"state_id": f"ti-state-{claim_id}-{version_number}"},
            "subdomains": {
                "cross_pillar_state": {"state": "LIMITED"},
                "institutional_state": {"state": "LIMITED"},
            },
        },
    }


def test_exact_claim_projection_does_not_enumerate_workspace_ti_claims(monkeypatch):
    calls = []

    class FakeUcs:
        def list_claims_for_types(self, **kwargs):
            raise AssertionError("Exact claim projection must not enumerate workspace TI claims.")

    def materialized_loader(*, workspace_id, claim_id, version_number):
        calls.append((workspace_id, claim_id, version_number))
        return _materialized_payload(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )

    monkeypatch.setattr(
        domain_resolver,
        "build_institutional_domain_payload",
        lambda payload: payload,
    )

    result = domain_resolver.resolve_trust_intelligence_domain(
        workspace_id=7,
        ucs=FakeUcs(),
        claim_id=61,
        version_number=3,
        materialized_loader=materialized_loader,
        include_workspace_claim_monitoring=False,
    )

    assert calls == [(7, 61, 3)]
    assert result["workspace_id"] == 7
    assert result["claim_id"] == 61
    assert result["version_number"] == 3
    assert result["canonical_state"]["state_id"] == "ti-state-61-3"
    assert result["subdomains"]["cross_pillar_state"]["state"] == "LIMITED"
    assert "workspace_claim_monitoring" not in result


def test_latest_exact_claim_projection_uses_resolved_materialized_version(monkeypatch):
    calls = []

    class FakeUcs:
        def list_claims_for_types(self, **kwargs):
            raise AssertionError("An exact claim request must not enumerate workspace TI claims.")

    def materialized_loader(*, workspace_id, claim_id, version_number):
        calls.append((workspace_id, claim_id, version_number))
        # The canonical loader resolves the latest version when the caller omits it.
        return _materialized_payload(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=5,
        )

    monkeypatch.setattr(
        domain_resolver,
        "build_institutional_domain_payload",
        lambda payload: payload,
    )

    result = domain_resolver.resolve_trust_intelligence_domain(
        workspace_id=7,
        ucs=FakeUcs(),
        claim_id=61,
        version_number=None,
        materialized_loader=materialized_loader,
        include_workspace_claim_monitoring=False,
    )

    assert calls == [(7, 61, None)]
    assert result["version_number"] == 5
    assert result["metadata"]["version_number"] == 5


def test_full_workspace_overview_keeps_workspace_claim_monitoring(monkeypatch):
    calls = []

    class FakeClaim:
        specification = type(
            "Specification",
            (),
            {
                "identity": type("Identity", (), {"claim_id": 61, "version_number": 5})(),
                "claim_type": type("ClaimType", (), {"value": "TRUST_INTELLIGENCE"})(),
            },
        )()

    class FakeUcs:
        def list_claims_for_types(self, **kwargs):
            calls.append(kwargs)
            return (FakeClaim(),)

    def materialized_loader(*, workspace_id, claim_id, version_number):
        return _materialized_payload(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )

    def attach_monitoring(*, payload, workspace_id, ucs):
        result = dict(payload)
        result["workspace_claim_monitoring"] = {
            "source": "CANONICAL_UCS_WORKSPACE_CLAIM_PROJECTION",
            "total_workspace_claims": 123,
        }
        return result

    monkeypatch.setattr(domain_resolver, "_attach_workspace_claim_monitoring", attach_monitoring)
    monkeypatch.setattr(
        domain_resolver,
        "build_institutional_domain_payload",
        lambda payload: payload,
    )

    result = domain_resolver.resolve_trust_intelligence_domain(
        workspace_id=7,
        ucs=FakeUcs(),
        materialized_loader=materialized_loader,
    )

    assert len(calls) == 1
    assert result["workspace_claim_monitoring"]["total_workspace_claims"] == 123


def test_trust_intelligence_route_binds_profile_projection_to_exact_claim_version():
    from pathlib import Path

    backend_root = Path(__file__).resolve().parents[4]
    route_source = (
        backend_root / "app" / "api" / "routes" / "trust_intelligence_v2.py"
    ).read_text(encoding="utf-8")

    assert "profile_projection: bool = Query(default=False)" in route_source
    assert "if profile_projection and (claim_id is None or version_number is None)" in route_source

    # The institutional profile uses a dedicated exact-version fast path. It
    # intentionally bypasses the workspace-wide domain resolver and its claim /
    # temporal monitoring expansions rather than passing profile flags through
    # the full Overview resolver.
    endpoint_start = route_source.index("def get_trust_intelligence_domain(")
    endpoint_end = route_source.index('@router.get("/workspace-claims")', endpoint_start)
    endpoint_source = route_source[endpoint_start:endpoint_end]
    assert "if profile_projection:" in endpoint_source
    assert "return _get_institutional_profile_ti_projection(" in endpoint_source

    helper_start = route_source.index("def _get_institutional_profile_ti_projection(")
    helper_end = route_source.index("\ndef _resolve_domain(", helper_start)
    profile_helper = route_source[helper_start:helper_end]
    assert "ucs.load_claim_state(" in profile_helper
    assert "load_snapshot=False" in profile_helper
    assert "ucs.load_materialized_trust_intelligence_profile(" in profile_helper
    assert "resolve_trust_intelligence_domain(" not in profile_helper
    assert "list_claims_for_types(" not in profile_helper
    assert "_build_revalidation_workspace_operations(" not in profile_helper

    # The ordinary detailed Overview path continues to retain workspace-wide
    # claim and temporal monitoring; only the profile fast path omits it.
    assert "include_workspace_claim_monitoring=True" in endpoint_source
    assert "include_workspace_temporal_monitoring=True" in endpoint_source
