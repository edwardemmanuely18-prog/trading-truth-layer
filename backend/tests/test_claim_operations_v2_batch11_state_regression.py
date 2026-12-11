from app.services.claim_operations_v2 import (
    ClaimLifecycle,
    ClaimOperationsEngine,
    ClaimType,
    ClaimVisibility,
    LifecycleState,
)


def test_state_helper_is_canonical_and_complete():
    engine = ClaimOperationsEngine()

    draft = engine._state(ClaimLifecycle.DRAFT)
    verified = engine._state(ClaimLifecycle.VERIFIED)
    published = engine._state(ClaimLifecycle.PUBLISHED)
    locked = engine._state(ClaimLifecycle.LOCKED)

    assert isinstance(draft, LifecycleState)
    assert draft.visibility is ClaimVisibility.PRIVATE
    assert draft.mutable is True
    assert draft.terminal is False

    assert verified.visibility is ClaimVisibility.PRIVATE
    assert verified.mutable is False
    assert verified.terminal is False

    assert published.visibility is ClaimVisibility.UNLISTED
    assert published.mutable is False
    assert published.terminal is False

    assert locked.visibility is ClaimVisibility.PUBLIC
    assert locked.mutable is False
    assert locked.terminal is True
