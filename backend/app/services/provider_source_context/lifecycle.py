from __future__ import annotations

from dataclasses import dataclass

from .models.enums import PSCState


class LifecycleTransitionError(ValueError):
    pass


_ALLOWED: dict[PSCState, frozenset[PSCState]] = {
    PSCState.DRAFT: frozenset({PSCState.DISCOVERING, PSCState.ARCHIVED}),
    PSCState.DISCOVERING: frozenset({PSCState.ESTABLISHING, PSCState.DEGRADED, PSCState.SUSPENDED}),
    PSCState.ESTABLISHING: frozenset({PSCState.ESTABLISHED, PSCState.DEGRADED, PSCState.SUSPENDED}),
    PSCState.ESTABLISHED: frozenset({PSCState.ACTIVE, PSCState.DEGRADED, PSCState.SUSPENDED, PSCState.REVOKED}),
    PSCState.ACTIVE: frozenset({PSCState.REFRESHING, PSCState.DEGRADED, PSCState.SUSPENDED, PSCState.REVOKED, PSCState.ARCHIVED}),
    PSCState.REFRESHING: frozenset({PSCState.ACTIVE, PSCState.DEGRADED, PSCState.SUSPENDED, PSCState.REVOKED}),
    PSCState.DEGRADED: frozenset({PSCState.REFRESHING, PSCState.ACTIVE, PSCState.SUSPENDED, PSCState.REVOKED}),
    PSCState.SUSPENDED: frozenset({PSCState.ESTABLISHING, PSCState.ACTIVE, PSCState.REVOKED, PSCState.ARCHIVED}),
    PSCState.REVOKED: frozenset({PSCState.ARCHIVED}),
    PSCState.ARCHIVED: frozenset(),
}


@dataclass(frozen=True, slots=True)
class LifecycleDecision:
    allowed: bool
    current: PSCState
    target: PSCState
    reason: str


def evaluate_transition(current: PSCState, target: PSCState) -> LifecycleDecision:
    if current == target:
        return LifecycleDecision(True, current, target, "No-op transition.")
    allowed = target in _ALLOWED.get(current, frozenset())
    return LifecycleDecision(
        allowed=allowed,
        current=current,
        target=target,
        reason=(
            "Transition permitted."
            if allowed
            else f"Transition {current.value} -> {target.value} is not permitted."
        ),
    )


def require_transition(current: PSCState, target: PSCState) -> None:
    decision = evaluate_transition(current, target)
    if not decision.allowed:
        raise LifecycleTransitionError(decision.reason)


__all__ = ["LifecycleDecision", "LifecycleTransitionError", "evaluate_transition", "require_transition"]
