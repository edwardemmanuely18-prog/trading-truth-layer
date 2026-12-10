from app.services.claim_operations_v2 import (
    ClaimLifecycle,
    ClaimOperationsEngine,
    ClaimType,
)


def test_transition_changes_canonical_claim_hash():
    engine = ClaimOperationsEngine()

    claim = engine.create_claim(
        engine.build_specification(
            workspace_id=1,
            claim_type=ClaimType.TRADING,
            name="Trading Claim",
            claim_id=1,
        )
    ).claim

    before = engine.compute_claim_hash(claim)

    verified = engine.transition(
        claim,
        ClaimLifecycle.VERIFIED,
    ).claim

    after = engine.compute_claim_hash(verified)

    assert before != after


def test_revision_can_continue_before_database_id_is_materialized():
    engine = ClaimOperationsEngine()

    claim = engine.create_claim(
        engine.build_specification(
            workspace_id=1,
            claim_type=ClaimType.TRADING,
            name="Trading Claim",
            claim_id=1,
        )
    ).claim

    for target in (
        ClaimLifecycle.VERIFIED,
        ClaimLifecycle.PUBLISHED,
        ClaimLifecycle.LOCKED,
    ):
        claim = engine.transition(
            claim,
            target,
        ).claim

    revision_2 = engine.revise(claim).claim

    for target in (
        ClaimLifecycle.VERIFIED,
        ClaimLifecycle.PUBLISHED,
        ClaimLifecycle.LOCKED,
    ):
        revision_2 = engine.transition(
            revision_2,
            target,
        ).claim

    revision_3 = engine.revise(
        revision_2
    ).claim

    assert revision_3.specification.identity.root_claim_id == 1
    assert revision_3.specification.identity.parent_claim_id == 1
    assert revision_3.specification.identity.version_number == 3
