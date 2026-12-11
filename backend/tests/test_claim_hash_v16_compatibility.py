from __future__ import annotations

from dataclasses import replace, fields, is_dataclass
from datetime import datetime, timezone
from enum import Enum
from hashlib import sha256
import json
from typing import Any, Mapping

from app.services.claim_operations_v2.claim_engine import ClaimOperationsEngine
from app.services.claim_operations_v2.claim_service import _canonical_from_json, _canonical_to_json
from app.services.claim_operations_v2.models import (
    AuthorityApplicability,
    AuthorityBasis,
    AuthorityModel,
    AuthorityType,
    AuthorityStatus,
    CanonicalClaim,
    ClaimIdentity,
    ClaimLifecycle,
    ClaimLineage,
    ClaimSpecification,
    ClaimType,
    ClaimVisibility,
    ConsumerProfile,
    EvidenceRequirementProfile,
    EvidenceRequirement,
    EvidenceRequirementLevel,
    EvidenceRole,
    EvidenceOrigin,
    FreshnessRevalidationPolicy,
    LifecycleState,
    MaterialityContext,
    ReliabilityPolicy,
    SufficiencyRule,
    TrustLayer,
    VerificationMethod,
)


def _claim(*, applicability=None, reason=None, native_type=None) -> CanonicalClaim:
    authority_basis = AuthorityBasis(
        authority_type=AuthorityType.PERSON,
        source_id="authority-source-1",
        source_name="Test source",
        basis="Declared mandate",
        native_authority_type=native_type,
    )
    authority_model = AuthorityModel(
        authority_bases=(authority_basis,),
        status=AuthorityStatus.NOT_REQUIRED,
        applicability=applicability,
    )
    profile = EvidenceRequirementProfile(
        claim_type=ClaimType.IDENTITY,
        requirements=(),
        authority_applicability=None,
        authority_requirement_reason=reason,
    )
    spec = ClaimSpecification(
        identity=ClaimIdentity(
            claim_id=50,
            workspace_id=1,
            claim_number=50,
            root_claim_id=50,
            parent_claim_id=None,
            version_number=1,
        ),
        name="Identity claim 50",
        claim_type=ClaimType.IDENTITY,
        layer=TrustLayer.LAYER_I_FOUNDATIONAL,
        pillar_number=1,
        purpose="Establish identity",
        institutional_question="Who is the subject?",
        authority_model=authority_model,
        evidence_requirements=profile,
    )
    return CanonicalClaim(
        specification=spec,
        lifecycle=LifecycleState(
            lifecycle=ClaimLifecycle.DRAFT,
            visibility=ClaimVisibility.PRIVATE,
            mutable=True,
            terminal=False,
        ),
        lineage=ClaimLineage(
            root_claim_id=50,
            parent_claim_id=None,
            version_number=1,
            previous_claim_hash=None,
            claim_hash=None,
        ),
        created_at="2026-10-26T10:00:00+00:00",
        updated_at="2026-10-26T10:00:00+00:00",
        created_by="test-actor",
    )


def _pre_v16_hash(engine: ClaimOperationsEngine, claim: CanonicalClaim) -> str:
    """Reproduce the canonical payload shape before the V16 fields existed."""
    def normalize(value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, Enum):
            return value.value
        if is_dataclass(value):
            omitted = {
                "EvidenceRequirementProfile": {
                    "authority_applicability", "authority_requirement_reason"
                },
                # These two fields were added after the original evidence-requirement
                # payloads were hashed. A legacy payload did not contain either key.
                "EvidenceRequirement": {
                    "source_metric_alternatives_mode", "lifecycle_enforcement"
                },
                "AuthorityModel": {"applicability"},
                "AuthorityBasis": {
                    "native_authority_type", "authority_instrument", "native_authority_instrument"
                },
            }.get(type(value).__name__, set())
            return {
                item.name: normalize(getattr(value, item.name))
                for item in fields(value)
                if item.name not in omitted
                and item.metadata.get("canonical_hash") is not False
            }
        if isinstance(value, Mapping):
            return {str(k): normalize(v) for k, v in sorted(value.items(), key=lambda pair: str(pair[0]))}
        if isinstance(value, (list, tuple)):
            return [normalize(v) for v in value]
        if isinstance(value, set):
            values = [normalize(v) for v in value]
            return sorted(values, key=lambda v: json.dumps(v, sort_keys=True, separators=(",", ":"), default=str))
        if isinstance(value, bytes):
            return value.hex()
        if hasattr(value, "isoformat"):
            try:
                return value.isoformat()
            except Exception:
                pass
        if isinstance(value, (str, int, float, bool)):
            return value
        return str(value)

    lineage = claim.lineage
    specification_payload = normalize(claim.specification)
    identity_payload = specification_payload.get("identity")
    if isinstance(identity_payload, dict):
        identity_payload.pop("claim_number", None)
    payload = {
        "specification": specification_payload,
        "lineage": {
            "root_claim_id": lineage.root_claim_id,
            "parent_claim_id": lineage.parent_claim_id,
            "version_number": lineage.version_number,
            "previous_claim_hash": lineage.previous_claim_hash,
        },
        "lifecycle": normalize(claim.lifecycle),
        "timestamps": {
            "created_at": claim.created_at,
            "updated_at": claim.updated_at,
            "verified_at": claim.verified_at,
            "published_at": claim.published_at,
            "locked_at": claim.locked_at,
        },
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return sha256(canonical).hexdigest()


def test_unset_v16_additive_fields_preserve_pre_v16_claim_hash_and_verify_transition() -> None:
    engine = ClaimOperationsEngine()
    claim = _claim()
    stored_legacy_hash = _pre_v16_hash(engine, claim)
    legacy_claim = replace(
        claim,
        lineage=replace(claim.lineage, claim_hash=stored_legacy_hash),
    )

    # This exact condition reproduces the runtime integrity check: legacy stored
    # hash plus current model classes whose newly added optional fields default None.
    assert engine.compute_claim_hash(legacy_claim) == stored_legacy_hash
    transitioned = engine.transition(
        legacy_claim,
        ClaimLifecycle.VERIFIED,
        actor_id="test-actor",
        reason="hash compatibility regression test",
        now="2026-10-27T05:00:00+00:00",
    )
    assert transitioned.claim.lifecycle.lifecycle is ClaimLifecycle.VERIFIED
    assert transitioned.claim.lineage.claim_hash != stored_legacy_hash
    assert engine.compute_claim_hash(transitioned.claim) == transitioned.claim.lineage.claim_hash


def test_explicit_v16_policy_and_native_terminology_remain_hash_protected() -> None:
    engine = ClaimOperationsEngine()
    baseline = _claim()
    baseline_hash = engine.compute_claim_hash(baseline)

    explicit_policy = _claim(applicability=AuthorityApplicability.REQUIRED)
    assert engine.compute_claim_hash(explicit_policy) != baseline_hash

    explicit_reason = _claim(reason="Authority is required for this assertion.")
    assert engine.compute_claim_hash(explicit_reason) != baseline_hash

    native_type = _claim(native_type="AUTHORIZED_SIGNATORY")
    assert engine.compute_claim_hash(native_type) != baseline_hash



def _claim_with_requirements(count: int = 16) -> CanonicalClaim:
    claim = _claim()
    profile = claim.specification.evidence_requirements
    requirements = tuple(
        EvidenceRequirement(
            evidence_type=f"source_class_{index}",
            level=EvidenceRequirementLevel.REQUIRED,
            role=EvidenceRole.PRIMARY,
            origin=EvidenceOrigin.ACQUISITION,
        )
        for index in range(count)
    )
    updated_profile = replace(profile, requirements=requirements)
    return replace(
        claim,
        specification=replace(claim.specification, evidence_requirements=updated_profile),
    )


def test_legacy_evidence_requirement_additive_defaults_preserve_hash_and_json_shape() -> None:
    engine = ClaimOperationsEngine()
    claim = _claim_with_requirements(16)
    legacy_payload = _canonical_to_json(claim)

    # Recreate a payload written before the two EvidenceRequirement fields existed.
    requirement_rows = legacy_payload["specification"]["evidence_requirements"]["requirements"]
    for row in requirement_rows:
        row.pop("source_metric_alternatives_mode", None)
        row.pop("lifecycle_enforcement", None)

    legacy_hash = _pre_v16_hash(engine, _canonical_from_json(legacy_payload))
    legacy_payload["lineage"]["claim_hash"] = legacy_hash
    legacy_claim = _canonical_from_json(legacy_payload)

    assert engine.compute_claim_hash(legacy_claim) == legacy_hash
    roundtrip_payload = _canonical_to_json(legacy_claim)
    assert roundtrip_payload == legacy_payload
    roundtrip_rows = roundtrip_payload["specification"]["evidence_requirements"]["requirements"]
    assert all("source_metric_alternatives_mode" not in row for row in roundtrip_rows)
    assert all("lifecycle_enforcement" not in row for row in roundtrip_rows)

    transitioned = engine.transition(
        legacy_claim,
        ClaimLifecycle.VERIFIED,
        actor_id="test-actor",
        reason="legacy additive-field hash compatibility",
        now="2026-10-30T06:00:00+00:00",
    )
    persisted_after_transition = _canonical_to_json(transitioned.claim)
    reloaded_after_transition = _canonical_from_json(persisted_after_transition)
    assert engine.compute_claim_hash(reloaded_after_transition) == transitioned.claim.lineage.claim_hash


def test_modern_evidence_requirement_fields_remain_included_and_hash_protected() -> None:
    engine = ClaimOperationsEngine()
    modern_claim = _claim_with_requirements(2)
    modern_payload = _canonical_to_json(modern_claim)
    modern_reloaded = _canonical_from_json(modern_payload)

    assert engine.compute_claim_hash(modern_reloaded) == engine.compute_claim_hash(modern_claim)

    profile = modern_claim.specification.evidence_requirements
    first = profile.requirements[0]
    explicit = replace(
        first,
        source_metric_alternatives_mode="CATALOG_DEFAULTS",
        lifecycle_enforcement="REQUIRED",
    )
    explicit_profile = replace(profile, requirements=(explicit,) + profile.requirements[1:])
    explicit_claim = replace(
        modern_claim,
        specification=replace(modern_claim.specification, evidence_requirements=explicit_profile),
    )
    assert engine.compute_claim_hash(explicit_claim) != engine.compute_claim_hash(modern_claim)
