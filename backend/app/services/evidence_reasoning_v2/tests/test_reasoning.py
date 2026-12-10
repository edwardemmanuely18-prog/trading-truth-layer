from app.services.evidence_reasoning_v2.service import EvidenceReasoningService


class Scope:
    workspace_id = 1
    account_ids = ("A",)
    member_ids = ()
    entity_ids = ()
    symbols = ("X",)
    strategy_tags = ()
    period_start = None
    period_end = None
    jurisdictions = ()


def test_reasoning_preserves_conflict_without_verdict():
    result = EvidenceReasoningService().evaluate(
        workspace_id=1,
        claim_id=2,
        claim_scope=Scope(),
        registry_context={
            "metadata": {"registry_snapshot_id": "reg-1"},
            "evidence": {
                "deals": [
                    {"evidence_id": "e1", "provider_source_context_id": "psc-a", "order_id": "o1", "quantity": 1},
                    {"evidence_id": "e2", "provider_source_context_id": "psc-b", "order_id": "o1", "quantity": 2},
                ]
            },
        },
        normalized_calculation_context=type("C", (), {
            "calculation_run_id": "run-1",
            "registry_snapshot_id": "reg-1",
            "normalization_id": "norm-1",
        })(),
    )
    assert result.reconciliation_context.status == "CONFLICT"
    assert len(result.conflicts) == 1
    assert result.authority_context.status == "UNKNOWN"
    assert result.evidence_graph.nodes
