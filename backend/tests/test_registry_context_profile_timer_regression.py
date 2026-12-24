from __future__ import annotations

from app.services import evidence_registry_v2_service as registry_service


def test_claim_registry_context_initializes_total_profile_timer(monkeypatch, capsys):
    monkeypatch.setattr(
        registry_service,
        "_registered_at_scope_bounds",
        lambda scope: (None, None),
    )
    monkeypatch.setattr(
        registry_service,
        "_iter_claim_workspace_records",
        lambda workspace_id, **kwargs: iter(()),
    )
    monkeypatch.setattr(
        registry_service,
        "_project_claim_registry_records",
        lambda records: ([], {}, {}, {}, 0),
    )
    monkeypatch.setattr(
        registry_service,
        "_build_provenance_summary",
        lambda records: {},
    )
    monkeypatch.setattr(
        registry_service,
        "_build_observed_scope",
        lambda records: {},
    )

    context = registry_service.get_v2_claim_registry_context(
        17,
        claim_id=59,
        claim_type="TRADING",
        required_evidence_types=("TRADE",),
    )

    assert context["workspace_id"] == 17
    assert context["claim_id"] == 59
    assert context["claim_type"] == "TRADING"
    assert context["metadata"]["query_mode"] == "CLAIM_SCOPED_EVIDENCE_TYPES"

    output = capsys.readouterr().out
    assert "[UCS DEBUG][REGISTRY][CLAIM_CONTEXT_PROFILE]" in output
    assert "total_seconds" in output
