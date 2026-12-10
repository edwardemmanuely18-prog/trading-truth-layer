from app.services.investigation_center_v2.service import _trigger_key


def test_trigger_key_is_deterministic():
    args = dict(
        workspace_id=1,
        claim_id=2,
        version_number=3,
        calculation_run_id="calc:1",
        conflicts=[
            {
                "conflict_id": "c1",
                "dimension": "financial",
                "evidence_ids": ["e1", "e2"],
            }
        ],
    )
    assert _trigger_key(**args) == _trigger_key(**args)
