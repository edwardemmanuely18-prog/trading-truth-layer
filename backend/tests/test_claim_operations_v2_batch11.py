from app.services.claim_operations_v2 import (
    ClaimLifecycle,
    ClaimOperationsEngine,
    ClaimOperationsService,
    ClaimType,
    ClaimVisibility,
)


def _claim():
    engine = ClaimOperationsEngine()
    specification = engine.build_specification(
        workspace_id=1,
        claim_type=ClaimType.TRADING,
        name="Trading Claim",
        claim_id=1,
    )
    return engine.create_claim(
        specification
    ).claim


def test_draft_starts_private_and_mutable():
    claim = _claim()

    assert claim.lifecycle.lifecycle is ClaimLifecycle.DRAFT
    assert claim.lifecycle.visibility is ClaimVisibility.PRIVATE
    assert claim.lifecycle.mutable is True
    assert claim.lifecycle.terminal is False


def test_verified_remains_private_and_becomes_immutable():
    engine = ClaimOperationsEngine()
    claim = _claim()

    verified = engine.transition(
        claim,
        ClaimLifecycle.VERIFIED,
        actor_id="tester",
    ).claim

    assert verified.lifecycle.lifecycle is ClaimLifecycle.VERIFIED
    assert verified.lifecycle.visibility is ClaimVisibility.PRIVATE
    assert verified.lifecycle.mutable is False
    assert verified.lifecycle.terminal is False


def test_published_is_unlisted_and_immutable():
    engine = ClaimOperationsEngine()
    claim = engine.transition(
        engine.transition(
            _claim(),
            ClaimLifecycle.VERIFIED,
        ).claim,
        ClaimLifecycle.PUBLISHED,
    ).claim

    assert claim.lifecycle.lifecycle is ClaimLifecycle.PUBLISHED
    assert claim.lifecycle.visibility is ClaimVisibility.UNLISTED
    assert claim.lifecycle.mutable is False


def test_locked_is_public_immutable_and_terminal():
    engine = ClaimOperationsEngine()
    claim = _claim()

    claim = engine.transition(
        claim,
        ClaimLifecycle.VERIFIED,
    ).claim
    claim = engine.transition(
        claim,
        ClaimLifecycle.PUBLISHED,
    ).claim
    claim = engine.transition(
        claim,
        ClaimLifecycle.LOCKED,
    ).claim

    assert claim.lifecycle.lifecycle is ClaimLifecycle.LOCKED
    assert claim.lifecycle.visibility is ClaimVisibility.PUBLIC
    assert claim.lifecycle.mutable is False
    assert claim.lifecycle.terminal is True

    compatibility = engine.validate_lifecycle_compatibility(
        claim
    )
    assert compatibility.compatible is True
    assert compatibility.violations == ()


def test_invalid_lifecycle_shortcuts_are_rejected():
    engine = ClaimOperationsEngine()
    claim = _claim()

    for target in (
        ClaimLifecycle.PUBLISHED,
        ClaimLifecycle.LOCKED,
    ):
        try:
            engine.transition(
                claim,
                target,
            )
        except ValueError as exc:
            assert "Invalid lifecycle transition" in str(exc)
        else:
            raise AssertionError(
                f"Expected DRAFT -> {target.value} to fail."
            )


def test_locked_claim_can_create_only_the_next_revision():
    engine = ClaimOperationsEngine()
    claim = _claim()

    for target in (
        ClaimLifecycle.VERIFIED,
        ClaimLifecycle.PUBLISHED,
        ClaimLifecycle.LOCKED,
    ):
        claim = engine.transition(
            claim,
            target,
        ).claim

    revision = engine.revise(
        claim,
        actor_id="reviewer",
    ).claim

    assert revision.lifecycle.lifecycle is ClaimLifecycle.DRAFT
    assert revision.lifecycle.visibility is ClaimVisibility.PRIVATE
    assert revision.lifecycle.mutable is True

    assert revision.specification.identity.parent_claim_id == 1
    assert revision.specification.identity.root_claim_id == 1
    assert revision.specification.identity.version_number == 2
    assert revision.lineage.previous_claim_hash is not None


def test_unfinalized_claim_cannot_be_revised():
    engine = ClaimOperationsEngine()

    try:
        engine.revise(
            _claim(),
        )
    except ValueError as exc:
        assert "finalized" in str(exc)
    else:
        raise AssertionError(
            "Expected draft revision to be rejected."
        )


def test_service_exposes_one_lifecycle_compatibility_boundary():
    service = ClaimOperationsService()
    claim = _claim()

    result = service.validate_claim_lifecycle(
        claim
    )

    assert result.compatible is True
    assert result.lifecycle is ClaimLifecycle.DRAFT
    assert result.visibility is ClaimVisibility.PRIVATE


def test_lifecycle_hash_changes_when_state_changes():
    engine = ClaimOperationsEngine()
    claim = _claim()

    draft_hash = engine.compute_claim_hash(
        claim
    )

    verified = engine.transition(
        claim,
        ClaimLifecycle.VERIFIED,
    ).claim

    verified_hash = engine.compute_claim_hash(
        verified
    )

    assert draft_hash != verified_hash


def test_revision_lineage_preserves_original_root():
    engine = ClaimOperationsEngine()

    claim = _claim()
    for target in (
        ClaimLifecycle.VERIFIED,
        ClaimLifecycle.PUBLISHED,
        ClaimLifecycle.LOCKED,
    ):
        claim = engine.transition(
            claim,
            target,
        ).claim

    revision_2 = engine.revise(
        claim,
    ).claim

    # Finalize revision 2.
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
        revision_2,
    ).claim

    assert revision_3.specification.identity.root_claim_id == 1
    assert revision_3.specification.identity.parent_claim_id == 1
    assert revision_3.specification.identity.version_number == 3
