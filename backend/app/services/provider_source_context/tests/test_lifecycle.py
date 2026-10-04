from provider_source_context.lifecycle import LifecycleTransitionError, evaluate_transition, require_transition
from provider_source_context.models.enums import PSCState


def test_valid_transition():
    decision = evaluate_transition(PSCState.DRAFT, PSCState.DISCOVERING)
    assert decision.allowed is True


def test_terminal_archived_state():
    decision = evaluate_transition(PSCState.ARCHIVED, PSCState.ACTIVE)
    assert decision.allowed is False


def test_invalid_transition_fails_closed():
    try:
        require_transition(PSCState.DRAFT, PSCState.ACTIVE)
    except LifecycleTransitionError:
        return
    raise AssertionError("expected LifecycleTransitionError")
