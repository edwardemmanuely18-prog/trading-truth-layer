from __future__ import annotations

from types import SimpleNamespace

from app.services.claim_operations_v2.authority_ontology import (
    normalize_authority_instrument,
    normalize_authority_type,
)
from app.services.claim_operations_v2.models import AuthorityApplicability
from app.services.claim_operations_v2.requirement_policy import (
    REQUIREMENT_POLICY_VERSION,
    evaluate_requirement_profile,
    resolve_authority_requirement,
)


def _requirement(evidence_type: str, level: str, *, conditional: bool = False, authority: str = "NOT_REQUIRED"):
    return SimpleNamespace(
        evidence_type=evidence_type,
        level=level,
        conditional_required=conditional,
        authority=authority,
        notes=None,
    )


def test_identity_template_authority_vocabulary_does_not_create_a_global_gate():
    authority = SimpleNamespace(
        applicability=AuthorityApplicability.CONDITIONAL,
        required_authority_classes=("IDENTITY", "OWNERSHIP", "ACCOUNT_CONTROL"),
        required_authority_types=("PERSON", "ORGANIZATION"),
        independent_authority_required=False,
    )
    # Per-evidence source-authority semantics and the legacy derived sufficiency
    # flag must not be conflated with a claim-wide authority-basis requirement.
    profile = SimpleNamespace(
        authority_applicability=None,
        requirements=(_requirement("account", "REQUIRED", authority="REQUIRED"),),
    )
    sufficiency = SimpleNamespace(require_authority=True)

    decision = resolve_authority_requirement(authority, profile, sufficiency)

    assert decision.required is False
    assert decision.state == "CONDITIONAL_NOT_ACTIVATED"
    assert decision.applicability == "CONDITIONAL"


def test_explicit_claim_level_authority_requirement_is_enforced():
    authority = SimpleNamespace(
        applicability=AuthorityApplicability.REQUIRED,
        required_authority_classes=("ACCOUNT_CONTROL",),
        required_authority_types=("PERSON",),
        independent_authority_required=False,
    )
    decision = resolve_authority_requirement(authority, SimpleNamespace(authority_applicability=None), None)
    assert decision.required is True
    assert decision.state == "REQUIRED"
    assert decision.source == "EXPLICIT_CLAIM_AUTHORITY_POLICY"


def test_profile_wide_required_authority_activates_conditional_template():
    authority = SimpleNamespace(applicability=AuthorityApplicability.CONDITIONAL)
    profile = SimpleNamespace(
        authority_applicability=AuthorityApplicability.REQUIRED,
        authority_requirement_reason="The claim asserts delegated account control.",
        requirements=(),
    )
    decision = resolve_authority_requirement(authority, profile, None)
    assert decision.required is True
    assert "delegated account control" in decision.reason
    assert decision.source == "EVIDENCE_REQUIREMENT_PROFILE"


def test_conflicting_explicit_claim_and_profile_authority_policies_fail_closed():
    authority = SimpleNamespace(applicability=AuthorityApplicability.NOT_REQUIRED)
    profile = SimpleNamespace(authority_applicability=AuthorityApplicability.REQUIRED, requirements=())
    decision = resolve_authority_requirement(authority, profile, None)
    assert decision.required is None
    assert decision.state == "UNRESOLVED_POLICY_CONFLICT"
    assert decision.conflicts


def test_explicitly_unresolved_profile_authority_applicability_remains_unresolved():
    authority = SimpleNamespace(applicability=AuthorityApplicability.CONDITIONAL)
    profile = SimpleNamespace(authority_applicability=AuthorityApplicability.UNRESOLVED, requirements=())
    decision = resolve_authority_requirement(authority, profile, None)
    assert decision.required is None
    assert decision.state == "UNRESOLVED_APPLICABILITY"
    assert decision.source == "EVIDENCE_REQUIREMENT_PROFILE"


def test_invalid_explicit_authority_model_applicability_fails_closed():
    authority = SimpleNamespace(applicability="MAYBE")
    profile = SimpleNamespace(authority_applicability=None, requirements=())
    decision = resolve_authority_requirement(authority, profile, None)
    assert decision.required is None
    assert decision.state == "UNRESOLVED_CLAIM_AUTHORITY_POLICY"


def test_conditional_evidence_requirement_is_not_silently_marked_satisfied_or_inactive():
    profile = SimpleNamespace(requirements=(
        _requirement("account", "REQUIRED"),
        _requirement("audit_event", "REQUIRED", conditional=True),
        _requirement("legal_entity", "SUPPORTING"),
    ))
    decisions = evaluate_requirement_profile(profile)
    by_type = {item.canonical_evidence_type: item for item in decisions}
    assert by_type["ACCOUNT"].required is True
    assert by_type["AUDIT_EVENT"].required is None
    assert by_type["AUDIT_EVENT"].state == "CONDITION_UNRESOLVED"
    assert by_type["LEGAL_ENTITY"].required is False


def test_conditional_evidence_activation_requires_explicit_policy_context():
    profile = SimpleNamespace(requirements=(
        _requirement("audit_event", "REQUIRED", conditional=True),
    ))
    active = evaluate_requirement_profile(profile, activations={"AUDIT_EVENT": {"condition_activated": True}})[0]
    inactive = evaluate_requirement_profile(profile, activations={"audit_event": {"condition_activated": False}})[0]
    assert active.required is True and active.state == "CONDITION_ACTIVATED"
    assert inactive.required is False and inactive.state == "CONDITION_NOT_ACTIVATED"


def test_native_authority_terminology_maps_without_conflating_instrument_and_holder():
    assert normalize_authority_type("Authorized Signatory") == "PERSON"
    assert normalize_authority_type("Legal Entity") == "ORGANIZATION"
    assert normalize_authority_instrument("Board Resolution") == "BOARD_RESOLUTION"
    # A document name describes an instrument, not the holder's canonical type.
    assert normalize_authority_type("Board Resolution") is None


def test_requirement_policy_is_versioned_for_snapshot_revalidation():
    assert REQUIREMENT_POLICY_VERSION == "TTL-REQUIREMENT-POLICY-V3"


def test_default_authority_templates_do_not_create_universal_gates_for_any_claim_type():
    from app.services.claim_operations_v2.claim_context import _default_authority
    from app.services.claim_operations_v2.models import CLAIM_EVIDENCE_MATRIX, ClaimType, EvidenceRequirementProfile

    for claim_type in ClaimType:
        authority = _default_authority(claim_type)
        profile = EvidenceRequirementProfile(
            claim_type=claim_type,
            requirements=tuple(CLAIM_EVIDENCE_MATRIX[claim_type]),
        )
        decision = resolve_authority_requirement(authority, profile, None)
        assert decision.required is False, f"Default {claim_type.value} vocabulary unexpectedly activated a gate"


def test_legacy_identity_default_authority_vectors_migrate_to_conditional():
    from dataclasses import replace
    from app.services.claim_operations_v2.claim_context import ClaimContextBuilder, _default_authority
    from app.services.claim_operations_v2.models import CLAIM_EVIDENCE_MATRIX, AuthorityStatus, ClaimType, EvidenceRequirementProfile

    claim_type = ClaimType.IDENTITY
    profile = EvidenceRequirementProfile(
        claim_type=claim_type,
        requirements=tuple(CLAIM_EVIDENCE_MATRIX[claim_type]),
    )
    sufficiency = ClaimContextBuilder._default_sufficiency_rules(claim_type, profile)
    legacy = replace(
        _default_authority(claim_type),
        applicability=None,
        status=AuthorityStatus.REQUIRED,
        authority_notes=None,
    )
    normalized = ClaimContextBuilder.normalize_existing_authority(
        claim_type,
        legacy,
        profile,
        sufficiency,
    )
    decision = resolve_authority_requirement(normalized, profile, sufficiency)
    assert normalized.applicability is AuthorityApplicability.CONDITIONAL
    assert decision.required is False
