from __future__ import annotations

"""Shared, versioned claim-requirement policy for UCS lifecycle evaluation.

The evaluator keeps three separate concepts distinct:
1. claim-level authority applicability;
2. per-evidence requirement applicability; and
3. source-native terminology normalization.

An evidence type/authority instrument name never proves sufficiency by itself.
Only explicit claim policy or a governed, claim-specific requirement profile can
make a claim-level authority basis mandatory.
"""

from dataclasses import dataclass
import json
from typing import Any, Mapping

from .evidence_taxonomy import canonical_evidence_type
from .models import AuthorityApplicability

REQUIREMENT_POLICY_VERSION = "TTL-REQUIREMENT-POLICY-V3"


@dataclass(frozen=True, slots=True)
class AuthorityRequirementDecision:
    applicability: str
    required: bool | None
    state: str
    source: str
    reason: str
    conflicts: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RequirementPolicyDecision:
    """Policy result for a single canonical evidence requirement."""

    requirement_key: str
    canonical_evidence_type: str
    declared_level: str
    applicability: str
    required: bool | None
    state: str
    source: str
    reason: str


def _token(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip().upper()


def _profile_authority_mode(profile: Any) -> str:
    raw = getattr(profile, "authority_applicability", None) if profile is not None else None
    return _token(raw)


def resolve_authority_requirement(
    authority_model: Any,
    evidence_requirements: Any = None,
    sufficiency_rules: Any = None,
) -> AuthorityRequirementDecision:
    """Resolve whether a *claim-level authority basis* is a lifecycle control.

    REQUIRED is explicit in AuthorityModel or the profile-wide
    ``authority_applicability`` field. CONDITIONAL template vocabulary does not
    become a gate merely because a type default lists authority classes, and
    per-evidence ``EvidenceRequirement.authority`` values are not treated as a
    claim-wide authority mandate. They remain source/evidence-level controls.

    A contradiction between two explicit claim-level policy fields is
    UNRESOLVED and fails closed. ``SufficiencyRule.require_authority`` is not
    compared here because it is derived from per-evidence source-authority
    requirements in existing profiles; conflating it with the existence of a
    claim-level authority basis was the source of the Identity false block.
    """
    raw_model_mode = getattr(authority_model, "applicability", None)
    model_mode = _token(raw_model_mode)
    valid_modes = {item.value for item in AuthorityApplicability}
    if not model_mode:
        # Backward-compatible fallback for serialized models that predate the
        # applicability field. The context builder should normalize this using
        # the exact claim type; direct legacy consumers remain conservative and
        # treat unclassified template vocabulary as conditional, not required.
        model_mode = AuthorityApplicability.CONDITIONAL.value
    elif model_mode not in valid_modes:
        return AuthorityRequirementDecision(
            applicability=AuthorityApplicability.UNRESOLVED.value,
            required=None,
            state="UNRESOLVED_CLAIM_AUTHORITY_POLICY",
            source="CLAIM_AUTHORITY_MODEL",
            reason=f"Unknown AuthorityModel applicability value: {model_mode}.",
            conflicts=(f"authority_model_applicability={model_mode}",),
        )

    profile_mode = _profile_authority_mode(evidence_requirements)
    if profile_mode and profile_mode not in valid_modes:
        return AuthorityRequirementDecision(
            applicability=AuthorityApplicability.UNRESOLVED.value,
            required=None,
            state="UNRESOLVED_PROFILE_AUTHORITY_POLICY",
            source="EVIDENCE_REQUIREMENT_PROFILE",
            reason=f"Unknown profile authority_applicability value: {profile_mode}.",
            conflicts=(f"profile_authority_applicability={profile_mode}",),
        )

    if profile_mode and model_mode in {
        AuthorityApplicability.REQUIRED.value,
        AuthorityApplicability.NOT_REQUIRED.value,
    } and profile_mode != model_mode:
        return AuthorityRequirementDecision(
            applicability=AuthorityApplicability.UNRESOLVED.value,
            required=None,
            state="UNRESOLVED_POLICY_CONFLICT",
            source="CLAIM_AUTHORITY_MODEL_AND_REQUIREMENT_PROFILE",
            reason=(
                "The claim AuthorityModel and the profile-wide authority applicability "
                "field disagree. Resolve the policy before lifecycle authorization."
            ),
            conflicts=(
                f"authority_model_applicability={model_mode}",
                f"profile_authority_applicability={profile_mode}",
            ),
        )

    # An explicitly unresolved profile is not equivalent to conditional or
    # not-required. Preserve that distinction so lifecycle callers can explain
    # the policy uncertainty instead of silently downgrading it.
    if profile_mode == AuthorityApplicability.UNRESOLVED.value:
        return AuthorityRequirementDecision(
            applicability=AuthorityApplicability.UNRESOLVED.value,
            required=None,
            state="UNRESOLVED_APPLICABILITY",
            source="EVIDENCE_REQUIREMENT_PROFILE",
            reason="The evidence requirement profile explicitly leaves authority applicability unresolved.",
        )

    # A profile-level REQUIRED can activate the claim-template CONDITIONAL mode.
    if model_mode == AuthorityApplicability.UNRESOLVED.value:
        return AuthorityRequirementDecision(
            applicability=model_mode,
            required=None,
            state="UNRESOLVED_APPLICABILITY",
            source="CLAIM_AUTHORITY_MODEL",
            reason="The claim authority applicability is explicitly unresolved.",
        )

    if model_mode == AuthorityApplicability.REQUIRED.value or profile_mode == AuthorityApplicability.REQUIRED.value:
        return AuthorityRequirementDecision(
            applicability=AuthorityApplicability.REQUIRED.value,
            required=True,
            state="REQUIRED",
            source=(
                "EVIDENCE_REQUIREMENT_PROFILE"
                if profile_mode == AuthorityApplicability.REQUIRED.value
                else "EXPLICIT_CLAIM_AUTHORITY_POLICY"
            ),
            reason=(
                getattr(evidence_requirements, "authority_requirement_reason", None)
                or "The claim-specific policy explicitly requires an authority basis."
            ),
        )

    if model_mode == AuthorityApplicability.NOT_REQUIRED.value or profile_mode == AuthorityApplicability.NOT_REQUIRED.value:
        return AuthorityRequirementDecision(
            applicability=AuthorityApplicability.NOT_REQUIRED.value,
            required=False,
            state="NOT_REQUIRED",
            source=(
                "EVIDENCE_REQUIREMENT_PROFILE"
                if profile_mode == AuthorityApplicability.NOT_REQUIRED.value
                else "EXPLICIT_CLAIM_AUTHORITY_POLICY"
            ),
            reason=(
                getattr(evidence_requirements, "authority_requirement_reason", None)
                or "The claim-specific policy does not require a claim-level authority basis."
            ),
        )

    if profile_mode == AuthorityApplicability.CONDITIONAL.value:
        return AuthorityRequirementDecision(
            applicability=AuthorityApplicability.CONDITIONAL.value,
            required=False,
            state="CONDITIONAL_NOT_ACTIVATED",
            source="EVIDENCE_REQUIREMENT_PROFILE",
            reason=(
                "The profile identifies authority as conditional, but no explicit activation "
                "decision is present. It is not inferred from evidence names or template vectors."
            ),
        )

    return AuthorityRequirementDecision(
        applicability=AuthorityApplicability.CONDITIONAL.value,
        required=False,
        state="CONDITIONAL_NOT_ACTIVATED",
        source="CLAIM_REQUIREMENT_PROFILE",
        reason=(
            "The claim-type template supplies possible authority concepts, but the current "
            "claim does not explicitly activate authority as a lifecycle prerequisite."
        ),
    )




def _lifecycle_enforcement(requirement: Any) -> tuple[bool | None, str]:
    """Resolve whether one profile row is a lifecycle obligation.

    Missing enforcement metadata is retained as legacy behavior for detached
    compatibility objects. A real EvidenceRequirement has AUTO by default; AUTO
    acquisition rows are mapping targets, not universal blockers.
    """
    level = _token(getattr(requirement, "level", ""))
    raw_mode = getattr(requirement, "lifecycle_enforcement", None)
    if raw_mode is None:
        return level == "REQUIRED", "LEGACY_PROFILE_LEVEL"
    mode = _token(raw_mode) or "AUTO"
    origin = _token(getattr(requirement, "origin", ""))
    if mode == "REQUIRED":
        return level == "REQUIRED", "EXPLICIT_CLAIM_REQUIREMENT"
    if mode in {"ELIGIBILITY_ONLY", "NON_BLOCKING", "NOT_REQUIRED", "DISABLED"}:
        return False, mode
    if mode == "AUTO":
        if level == "REQUIRED" and origin == "ACQUISITION":
            return False, "SOURCE_CLASS_ELIGIBILITY_ONLY"
        if level == "REQUIRED":
            return True, "LEGACY_DERIVED_REQUIREMENT"
        return False, "NON_BLOCKING_LEVEL"
    return None, "UNRECOGNIZED_LIFECYCLE_ENFORCEMENT"


def _activation_value(activations: Mapping[str, Any] | None, evidence_type: str) -> bool | None:
    if not isinstance(activations, Mapping):
        return None
    canonical = canonical_evidence_type(evidence_type)
    raw = activations.get(evidence_type)
    if raw is None:
        raw = activations.get(canonical)
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, Mapping):
        for key in ("condition_activated", "activated", "applicable", "required"):
            candidate = raw.get(key)
            if isinstance(candidate, bool):
                return candidate
        raw = raw.get("applicability") or raw.get("decision") or raw.get("state")
    token = _token(raw)
    if token in {"TRUE", "YES", "ACTIVE", "ACTIVATED", "REQUIRED", "APPLICABLE", "APPLIES"}:
        return True
    if token in {"FALSE", "NO", "INACTIVE", "NOT_ACTIVATED", "NOT_REQUIRED", "NOT_APPLICABLE", "DOES_NOT_APPLY", "DOES_NOT_APPLY"}:
        return False
    return None


def evaluate_requirement_profile(
    profile: Any,
    *,
    activations: Mapping[str, Any] | None = None,
) -> tuple[RequirementPolicyDecision, ...]:
    """Evaluate REQUIRED / CONDITIONAL / NOT_REQUIRED evidence requirements.

    The evaluator never infers a conditional activation from a record's mere
    presence. Conditional requirements with no explicit activation state remain
    UNRESOLVED; consumers must display that state and apply the documented
    lifecycle consequence rather than silently counting it as satisfied.
    """
    if profile is None:
        return ()
    requirements = getattr(profile, "requirements", ()) or ()
    decisions: list[RequirementPolicyDecision] = []
    for requirement in requirements:
        raw_type = str(getattr(requirement, "evidence_type", "") or "").strip()
        canonical_type = canonical_evidence_type(raw_type) if raw_type else "UNKNOWN"
        level = _token(getattr(requirement, "level", ""))
        conditional = bool(getattr(requirement, "conditional_required", False))
        lifecycle_required, enforcement_source = _lifecycle_enforcement(requirement)
        base = {
            "requirement_key": raw_type or canonical_type,
            "canonical_evidence_type": canonical_type,
            "declared_level": level or "UNCLASSIFIED",
            "source": "CANONICAL_EVIDENCE_REQUIREMENT_PROFILE",
        }
        if lifecycle_required is None:
            decisions.append(RequirementPolicyDecision(
                **base,
                applicability="UNRESOLVED",
                required=None,
                state="UNRESOLVED_LIFECYCLE_ENFORCEMENT",
                reason=(
                    "The evidence requirement has an unrecognized lifecycle-enforcement mode. "
                    "Resolve the policy explicitly before lifecycle authorization."
                ),
            ))
        elif level == "REQUIRED" and lifecycle_required and not conditional:
            decisions.append(RequirementPolicyDecision(
                **{
                    **base,
                    "source": (
                        "EXPLICIT_CLAIM_REQUIREMENT"
                        if enforcement_source == "EXPLICIT_CLAIM_REQUIREMENT"
                        else base["source"]
                    ),
                },
                applicability="REQUIRED",
                required=True,
                state="REQUIRED",
                reason=(
                    "The claim contract explicitly declares this semantic obligation as lifecycle-required."
                    if enforcement_source == "EXPLICIT_CLAIM_REQUIREMENT"
                    else "The active requirement policy declares this non-acquisition obligation required."
                ),
            ))
        elif level == "REQUIRED" and not lifecycle_required:
            decisions.append(RequirementPolicyDecision(
                **base,
                applicability="NOT_REQUIRED",
                required=False,
                state="SOURCE_CLASS_ELIGIBILITY_ONLY" if enforcement_source == "SOURCE_CLASS_ELIGIBILITY_ONLY" else enforcement_source,
                reason=(
                    "This acquisition evidence class remains available for governed mapping and eligibility, "
                    "but its absence is not a standalone lifecycle blocker. A separately declared claim-specific "
                    "obligation may still require evidence proving the relevant assertion."
                    if enforcement_source == "SOURCE_CLASS_ELIGIBILITY_ONLY"
                    else "Lifecycle enforcement is not enabled for this evidence row."
                ),
            ))
        elif level == "REQUIRED" and conditional and lifecycle_required:
            activated = _activation_value(activations, raw_type or canonical_type)
            if activated is True:
                decisions.append(RequirementPolicyDecision(
                    **base,
                    applicability="REQUIRED",
                    required=True,
                    state="CONDITION_ACTIVATED",
                    reason="The materialized policy context explicitly activates this conditional requirement.",
                ))
            elif activated is False:
                decisions.append(RequirementPolicyDecision(
                    **base,
                    applicability="NOT_REQUIRED",
                    required=False,
                    state="CONDITION_NOT_ACTIVATED",
                    reason="The materialized policy context explicitly establishes that the condition does not apply.",
                ))
            else:
                decisions.append(RequirementPolicyDecision(
                    **base,
                    applicability="UNRESOLVED",
                    required=None,
                    state="CONDITION_UNRESOLVED",
                    reason=(
                        "The requirement is conditional but no explicit activation decision is present. "
                        "Absence of a record is not treated as a negative activation decision."
                    ),
                ))
        elif level in {"SUPPORTING", "OPTIONAL"}:
            decisions.append(RequirementPolicyDecision(
                **base,
                applicability="NOT_REQUIRED",
                required=False,
                state=level,
                reason=f"The profile declares this evidence class {level.lower()}, not unconditionally required.",
            ))
        else:
            decisions.append(RequirementPolicyDecision(
                **base,
                applicability="UNRESOLVED",
                required=None,
                state="UNRESOLVED_REQUIREMENT_LEVEL",
                reason=f"Unrecognized evidence requirement level: {level or 'NOT SUPPLIED'}.",
            ))
    return tuple(decisions)


def requirement_profile_summary(
    profile: Any,
    *,
    activations: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """JSON-safe summary for an immutable claim snapshot and audit trail."""
    decisions = evaluate_requirement_profile(profile, activations=activations)
    return {
        "policy_version": REQUIREMENT_POLICY_VERSION,
        "authority_applicability": _profile_authority_mode(profile) or "INHERIT_AUTHORITY_MODEL",
        "requirement_count": len(decisions),
        "required_count": sum(item.required is True for item in decisions),
        "not_required_count": sum(item.required is False for item in decisions),
        "unresolved_count": sum(item.required is None for item in decisions),
        "requirements": tuple({
            "requirement_key": item.requirement_key,
            "canonical_evidence_type": item.canonical_evidence_type,
            "declared_level": item.declared_level,
            "applicability": item.applicability,
            "required": item.required,
            "state": item.state,
            "source": item.source,
            "reason": item.reason,
        } for item in decisions),
    }


def requirement_profile_summary_matches(
    stored_summary: Any,
    profile: Any,
    *,
    activations: Mapping[str, Any] | None = None,
) -> bool:
    """Return whether a persisted requirement evaluation exactly matches current policy.

    Both lifecycle preflight and the lifecycle gate must use this same comparator.
    A matching policy-version marker alone is insufficient: the complete evaluated
    requirement profile, including explicit conditional activations, must match.
    """
    if not isinstance(stored_summary, Mapping):
        return False
    if stored_summary.get("policy_version") != REQUIREMENT_POLICY_VERSION:
        return False
    expected_summary = requirement_profile_summary(profile, activations=activations)
    try:
        stored_json = json.dumps(stored_summary, sort_keys=True, default=str, separators=(",", ":"))
        expected_json = json.dumps(expected_summary, sort_keys=True, default=str, separators=(",", ":"))
    except (TypeError, ValueError):
        return False
    return stored_json == expected_json


def is_qualifying_authority_status(status: Any) -> bool:
    return _token(status) in {
        "MATERIALIZED", "ESTABLISHED", "COMPLETED", "SATISFIED", "CANONICAL_SUPPLIED"
    }
