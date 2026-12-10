
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Any, Mapping

from .claim_context import (
    CanonicalClaimInputs,
    ClaimContextBuilder,
    validate_authority_model,
    validate_claim_context,
    build_claim_output_profile,
    validate_claim_scope,
)
from .models import (
    AuthorityModel,
    CanonicalClaim,
    ClaimAuditEvent,
    ClaimIdentity,
    ClaimLifecycle,
    ClaimLineage,
    ClaimOperationResult,
    ClaimScope,
    LifecycleCompatibilityProfile,
    LifecycleCompatibilityResult,
    LifecycleState,
    ClaimSpecification,
    ClaimType,
    ClaimVisibility,
    ConsumerProfile,
    FreshnessRevalidationPolicy,
    MaterialityContext,
    ReliabilityPolicy,
    SufficiencyRule,
    VerificationMethod,
    VersionRelationship,
)


_HASH_COMPATIBILITY_UNSET = object()


class ClaimOperationsEngine:
    """
    Canonical UCS V2 claim engine.

    The engine owns claim-definition construction and lifecycle transitions.
    It does not acquire evidence or recalculate TPS/TVS.
    """

    VERSION = "2.0"

    _TRANSITIONS = {
        ClaimLifecycle.DRAFT: ClaimLifecycle.VERIFIED,
        ClaimLifecycle.VERIFIED: ClaimLifecycle.PUBLISHED,
        ClaimLifecycle.PUBLISHED: ClaimLifecycle.LOCKED,
    }

    _STATE_POLICY = {
        ClaimLifecycle.DRAFT: (
            ClaimVisibility.PRIVATE,
            True,
            False,
        ),
        ClaimLifecycle.VERIFIED: (
            ClaimVisibility.PRIVATE,
            False,
            False,
        ),
        ClaimLifecycle.PUBLISHED: (
            ClaimVisibility.UNLISTED,
            False,
            False,
        ),
        ClaimLifecycle.LOCKED: (
            ClaimVisibility.PUBLIC,
            False,
            True,
        ),
    }

    def __init__(
        self,
        *,
        context_builder: ClaimContextBuilder | None = None,
        lifecycle_profile: LifecycleCompatibilityProfile | None = None,
    ) -> None:
        self.context_builder = (
            context_builder
            or ClaimContextBuilder()
        )
        self.lifecycle_profile = (
            lifecycle_profile
            or LifecycleCompatibilityProfile()
        )

    def _state(
        self,
        lifecycle: ClaimLifecycle,
    ) -> LifecycleState:
        """
        Build the canonical lifecycle state exclusively from the injected
        compatibility profile.

        The previous implementation duplicated the profile in a second static
        policy table. That allowed a custom LifecycleCompatibilityProfile to
        disagree with the actual transition state. V2 must have one authority.
        """
        profile = self.lifecycle_profile
        visibility = {
            ClaimLifecycle.DRAFT: profile.draft_visibility,
            ClaimLifecycle.VERIFIED: profile.verified_visibility,
            ClaimLifecycle.PUBLISHED: profile.published_visibility,
            ClaimLifecycle.LOCKED: profile.locked_visibility,
        }[lifecycle]
        mutable = {
            ClaimLifecycle.DRAFT: profile.draft_mutable,
            ClaimLifecycle.VERIFIED: profile.verified_mutable,
            ClaimLifecycle.PUBLISHED: profile.published_mutable,
            ClaimLifecycle.LOCKED: profile.locked_mutable,
        }[lifecycle]
        terminal = {
            ClaimLifecycle.DRAFT: profile.draft_terminal,
            ClaimLifecycle.VERIFIED: profile.verified_terminal,
            ClaimLifecycle.PUBLISHED: profile.published_terminal,
            ClaimLifecycle.LOCKED: profile.locked_terminal,
        }[lifecycle]
        return LifecycleState(
            lifecycle=lifecycle,
            visibility=visibility,
            mutable=mutable,
            terminal=terminal,
        )

    def build_specification(
        self,
        *,
        workspace_id: int,
        claim_type: ClaimType,
        name: str,
        institutional_question: str | None = None,
        purpose: str | None = None,
        business_context: str | None = None,
        decision_context: str | None = None,
        scope: ClaimScope | None = None,
        authority: AuthorityModel | None = None,
        consumers: ConsumerProfile | None = None,
        reliability: ReliabilityPolicy | None = None,
        sufficiency_rules: SufficiencyRule | None = None,
        materiality_context: MaterialityContext | None = None,
        freshness_revalidation: FreshnessRevalidationPolicy | None = None,
        verification_method: VerificationMethod | None = None,
        canonical_inputs: CanonicalClaimInputs | None = None,
        canonical_state=None,
        methodology_notes: str | None = None,
        claim_id: int | None = None,
        claim_number: int | None = None,
        root_claim_id: int | None = None,
        parent_claim_id: int | None = None,
        version_number: int = 1,
        version_relationship: VersionRelationship = (
            VersionRelationship.ROOT
        ),
    ) -> ClaimSpecification:
        context = self.context_builder.build(
            claim_type=claim_type,
            scope=scope,
            authority=authority,
            consumers=consumers,
            reliability=reliability,
            sufficiency_rules=sufficiency_rules,
            materiality_context=materiality_context,
            freshness_revalidation=freshness_revalidation,
            verification_method=verification_method,
            canonical_inputs=canonical_inputs,
            canonical_state=canonical_state,
        )

        validate_claim_context(context)
        validate_claim_scope(
            context.requested_scope
        )
        validate_authority_model(
            context.requested_authority
        )

        definition = (
            context.claim_type_profile.definition
        )

        clean_institutional_question = (
            str(institutional_question).strip()
            if institutional_question is not None
            else ""
        )
        resolved_institutional_question = (
            clean_institutional_question
            or definition.institutional_question
        )
        if not resolved_institutional_question:
            raise ValueError(
                "Institutional question is required."
            )

        return ClaimSpecification(
            identity=ClaimIdentity(
                claim_id=claim_id,
                workspace_id=workspace_id,
                claim_number=claim_number,
                root_claim_id=(
                    root_claim_id
                    if root_claim_id is not None
                    else claim_id
                ),
                parent_claim_id=parent_claim_id,
                version_number=version_number,
                version_relationship=version_relationship,
            ),
            name=name,
            claim_type=claim_type,
            layer=definition.layer,
            pillar_number=definition.number,
            purpose=(
                purpose
                or definition.purpose
            ),
            institutional_question=(
                resolved_institutional_question
            ),
            business_context=business_context,
            decision_context=decision_context,
            scope=context.requested_scope,
            evidence_requirements=(
                context.evidence_requirements
            ),
            authority_model=(
                context.requested_authority
            ),
            reliability_policy=(
                context.requested_reliability
            ),
            consumers=(
                context.requested_consumers
            ),
            sufficiency_rules=(
                context.sufficiency_rules
            ),
            materiality_context=(
                context.materiality_context
            ),
            freshness_revalidation=(
                context.freshness_revalidation
            ),
            verification_method=(
                context.verification_method
            ),
            output_profile=(
                context.output_profile
            ),
            canonical_state=(
                context.canonical_state
            ),
            methodology_notes=methodology_notes,
        )

    def create_claim(
        self,
        specification: ClaimSpecification,
        *,
        actor_id: str | None = None,
        now: str | None = None,
    ) -> ClaimOperationResult:
        if specification.identity.version_number <= 0:
            raise ValueError(
                "version_number must be positive."
            )

        timestamp = now or self._now()

        claim = CanonicalClaim(
            specification=specification,
            lifecycle=self._state(
                ClaimLifecycle.DRAFT
            ),
            lineage=ClaimLineage(
                root_claim_id=(
                    specification.identity.root_claim_id
                ),
                parent_claim_id=(
                    specification.identity.parent_claim_id
                ),
                version_number=(
                    specification.identity.version_number
                ),
                previous_claim_hash=None,
                claim_hash=None,
            ),
            created_at=timestamp,
            updated_at=timestamp,
            created_by=actor_id,
        )

        claim = replace(
            claim,
            lineage=replace(
                claim.lineage,
                claim_hash=self.compute_claim_hash(claim),
            ),
        )

        event = ClaimAuditEvent(
            event_type="claim_created",
            claim_id=(
                specification.identity.claim_id
            ),
            workspace_id=(
                specification.identity.workspace_id
            ),
            old_state=None,
            new_state=ClaimLifecycle.DRAFT,
            old_visibility=None,
            new_visibility=ClaimVisibility.PRIVATE,
            actor_id=actor_id,
            reason=(
                "Canonical UCS V2 claim created as draft."
            ),
            claim_hash=self.compute_claim_hash(
                claim
            ),
        )

        return ClaimOperationResult(
            claim=claim,
            audit_event=event,
            message=(
                "Claim created as DRAFT with PRIVATE visibility."
            ),
        )


    def transition(
        self,
        claim: CanonicalClaim,
        target: ClaimLifecycle,
        *,
        actor_id: str | None = None,
        reason: str | None = None,
        now: str | None = None,
    ) -> ClaimOperationResult:
        """
        Execute one canonical lifecycle transition.

        This method is deliberately the *state-machine* boundary only. It does
        not acquire evidence or calculate TVS/TPS. Application-level lifecycle
        gates must run before this method when substantive verification,
        publication, or locking conditions are required.
        """
        current = claim.lifecycle.lifecycle

        # Never transition a claim whose current lifecycle tuple is already
        # internally inconsistent.
        compatibility = self.validate_lifecycle_compatibility(claim)
        if not compatibility.compatible:
            raise ValueError(
                "Cannot transition a claim with lifecycle compatibility "
                "violations: " + ", ".join(compatibility.violations)
            )

        allowed = set(self.lifecycle_profile.allowed_transitions)
        if (current, target) not in allowed:
            raise ValueError(
                f"Invalid lifecycle transition: "
                f"{current.value} -> {target.value}."
            )

        state = self._state(target)

        # Validate the profile itself against the transition target.
        profile_visibility = {
            ClaimLifecycle.DRAFT: self.lifecycle_profile.draft_visibility,
            ClaimLifecycle.VERIFIED: self.lifecycle_profile.verified_visibility,
            ClaimLifecycle.PUBLISHED: self.lifecycle_profile.published_visibility,
            ClaimLifecycle.LOCKED: self.lifecycle_profile.locked_visibility,
        }[target]
        if state.visibility is not profile_visibility:
            raise ValueError(
                f"Lifecycle compatibility violation for {target.value}: "
                f"expected visibility {profile_visibility.value}, "
                f"got {state.visibility.value}."
            )

        profile_mutable = {
            ClaimLifecycle.DRAFT: self.lifecycle_profile.draft_mutable,
            ClaimLifecycle.VERIFIED: self.lifecycle_profile.verified_mutable,
            ClaimLifecycle.PUBLISHED: self.lifecycle_profile.published_mutable,
            ClaimLifecycle.LOCKED: self.lifecycle_profile.locked_mutable,
        }[target]
        profile_terminal = {
            ClaimLifecycle.DRAFT: self.lifecycle_profile.draft_terminal,
            ClaimLifecycle.VERIFIED: self.lifecycle_profile.verified_terminal,
            ClaimLifecycle.PUBLISHED: self.lifecycle_profile.published_terminal,
            ClaimLifecycle.LOCKED: self.lifecycle_profile.locked_terminal,
        }[target]
        if state.mutable is not profile_mutable or state.terminal is not profile_terminal:
            raise ValueError(
                f"Lifecycle compatibility violation for {target.value}: "
                f"profile/state mismatch."
            )

        # Detect silent corruption before changing the claim hash.
        stored_hash = claim.lineage.claim_hash
        if stored_hash is not None:
            computed_current_hash = self.compute_claim_hash(claim)
            if computed_current_hash != stored_hash:
                raise ValueError(
                    "Claim integrity check failed: stored claim_hash does not "
                    "match the canonical claim payload."
                )

        timestamp = now or self._now()

        # Lifecycle timestamps are monotonic. A caller cannot create a new
        # state with a timestamp earlier than an already-issued lifecycle event.
        current_ts = {
            ClaimLifecycle.VERIFIED: claim.verified_at,
            ClaimLifecycle.PUBLISHED: claim.published_at,
            ClaimLifecycle.LOCKED: claim.locked_at,
        }
        for prior_state, prior_timestamp in current_ts.items():
            if not prior_timestamp:
                continue
            try:
                previous_dt = datetime.fromisoformat(
                    prior_timestamp.replace("Z", "+00:00")
                )
                new_dt = datetime.fromisoformat(
                    timestamp.replace("Z", "+00:00")
                )
            except ValueError as exc:
                raise ValueError(
                    f"Invalid lifecycle timestamp format for {prior_state.value}."
                ) from exc
            if new_dt < previous_dt:
                raise ValueError(
                    f"Lifecycle timestamp for {target.value} cannot precede "
                    f"{prior_state.value} timestamp."
                )

        changes: dict[str, Any] = {
            "lifecycle": state,
            "updated_at": timestamp,
        }

        if target is ClaimLifecycle.VERIFIED:
            changes.update(
                verified_at=timestamp,
                verified_by=actor_id,
            )
        elif target is ClaimLifecycle.PUBLISHED:
            changes.update(
                published_at=timestamp,
                published_by=actor_id,
            )
        elif target is ClaimLifecycle.LOCKED:
            changes.update(
                locked_at=timestamp,
                locked_by=actor_id,
            )

        updated = replace(
            claim,
            **changes,
        )

        updated = replace(
            updated,
            lineage=replace(
                updated.lineage,
                claim_hash=self.compute_claim_hash(
                    updated
                ),
            ),
        )

        event = ClaimAuditEvent(
            event_type=f"claim_{target.value.lower()}",
            claim_id=claim.specification.identity.claim_id,
            workspace_id=claim.specification.identity.workspace_id,
            old_state=current,
            new_state=target,
            old_visibility=claim.lifecycle.visibility,
            new_visibility=state.visibility,
            actor_id=actor_id,
            reason=reason,
            claim_hash=updated.lineage.claim_hash,
            metadata={
                "previous_claim_hash": claim.lineage.claim_hash,
                "new_claim_hash": updated.lineage.claim_hash,
                "transition": f"{current.value}->{target.value}",
                "terminal": state.terminal,
                "mutable": state.mutable,
            },
        )

        return ClaimOperationResult(
            claim=updated,
            audit_event=event,
            message=(
                f"Claim transitioned from {current.value} "
                f"to {target.value}."
            ),
        )

    def validate_lifecycle_compatibility(
        self,
        claim: CanonicalClaim,
    ) -> LifecycleCompatibilityResult:
        lifecycle = claim.lifecycle.lifecycle
        profile = self.lifecycle_profile

        expected_visibility = {
            ClaimLifecycle.DRAFT: profile.draft_visibility,
            ClaimLifecycle.VERIFIED: profile.verified_visibility,
            ClaimLifecycle.PUBLISHED: profile.published_visibility,
            ClaimLifecycle.LOCKED: profile.locked_visibility,
        }[lifecycle]

        expected_mutable = {
            ClaimLifecycle.DRAFT: profile.draft_mutable,
            ClaimLifecycle.VERIFIED: profile.verified_mutable,
            ClaimLifecycle.PUBLISHED: profile.published_mutable,
            ClaimLifecycle.LOCKED: profile.locked_mutable,
        }[lifecycle]

        expected_terminal = {
            ClaimLifecycle.DRAFT: profile.draft_terminal,
            ClaimLifecycle.VERIFIED: profile.verified_terminal,
            ClaimLifecycle.PUBLISHED: profile.published_terminal,
            ClaimLifecycle.LOCKED: profile.locked_terminal,
        }[lifecycle]

        violations: list[str] = []

        if claim.lifecycle.visibility is not expected_visibility:
            violations.append(
                "visibility_mismatch"
            )

        if claim.lifecycle.mutable is not expected_mutable:
            violations.append(
                "mutability_mismatch"
            )

        if claim.lifecycle.terminal is not expected_terminal:
            violations.append(
                "terminality_mismatch"
            )

        return LifecycleCompatibilityResult(
            lifecycle=lifecycle,
            visibility=claim.lifecycle.visibility,
            mutable=claim.lifecycle.mutable,
            terminal=claim.lifecycle.terminal,
            compatible=not violations,
            violations=tuple(violations),
        )


    def revise(
        self,
        claim: CanonicalClaim,
        *,
        actor_id: str | None = None,
        now: str | None = None,
    ) -> ClaimOperationResult:
        compatibility = self.validate_lifecycle_compatibility(
            claim
        )

        if not compatibility.compatible:
            raise ValueError(
                "Cannot revise a claim with lifecycle compatibility violations: "
                + ", ".join(
                    compatibility.violations
                )
            )

        if not claim.lifecycle.terminal:
            raise ValueError(
                "Revision requires a finalized claim version."
            )

        if claim.lifecycle.lifecycle is not ClaimLifecycle.LOCKED:
            raise ValueError(
                "Revision is only allowed from LOCKED claims."
            )

        identity = claim.specification.identity

        if identity.version_number < 1:
            raise ValueError(
                "Claim version_number must be positive."
            )

        timestamp = now or self._now()

        root_claim_id = (
            identity.root_claim_id
            or identity.claim_id
            or identity.parent_claim_id
        )

        # Persisted revisions use the finalized claim ID as parent.
        # In-memory/test revisions may not yet have a claim ID; in that case
        # preserve the stable lineage anchor already carried by the identity.
        parent_claim_id = (
            identity.claim_id
            or identity.parent_claim_id
            or root_claim_id
        )

        if root_claim_id is None:
            raise ValueError(
                "Revision requires a stable root claim lineage identifier."
            )

        new_identity = ClaimIdentity(
            claim_id=None,
            workspace_id=identity.workspace_id,
            claim_number=identity.claim_number,
            root_claim_id=root_claim_id,
            parent_claim_id=parent_claim_id,
            version_number=identity.version_number + 1,
            version_relationship=VersionRelationship.REVISION,
        )

        # Rebuild the revision specification through the canonical context
        # builder so the new immutable version consumes the current V2 claim
        # contract from CLAIM_EVIDENCE_MATRIX / PILLAR_DEFINITIONS.  A revision
        # must not carry forward stale evidence requirements merely because its
        # parent version had an older contract.  Authored claim context is
        # preserved explicitly; contract-derived fields are refreshed from the
        # current canonical builder.
        previous_specification = claim.specification
        new_specification = self.build_specification(
            workspace_id=identity.workspace_id,
            claim_type=previous_specification.claim_type,
            name=previous_specification.name,
            institutional_question=previous_specification.institutional_question,
            purpose=previous_specification.purpose,
            business_context=previous_specification.business_context,
            decision_context=previous_specification.decision_context,
            scope=previous_specification.scope,
            authority=previous_specification.authority_model,
            consumers=previous_specification.consumers,
            reliability=previous_specification.reliability_policy,
            # Intentionally allow the canonical V2 builder to recompute
            # sufficiency from the refreshed evidence requirement profile.
            sufficiency_rules=None,
            materiality_context=previous_specification.materiality_context,
            freshness_revalidation=previous_specification.freshness_revalidation,
            verification_method=previous_specification.verification_method,
            canonical_state=previous_specification.canonical_state,
            methodology_notes=previous_specification.methodology_notes,
            claim_id=None,
            claim_number=identity.claim_number,
            root_claim_id=root_claim_id,
            parent_claim_id=parent_claim_id,
            version_number=identity.version_number + 1,
            version_relationship=VersionRelationship.REVISION,
        )

        draft_state = self._state(
            ClaimLifecycle.DRAFT
        )

        draft = CanonicalClaim(
            specification=new_specification,
            lifecycle=draft_state,
            lineage=ClaimLineage(
                root_claim_id=root_claim_id,
                parent_claim_id=parent_claim_id,
                version_number=identity.version_number + 1,
                previous_claim_hash=claim.lineage.claim_hash
                or self.compute_claim_hash(claim),
                claim_hash=None,
            ),
            created_at=timestamp,
            updated_at=timestamp,
            created_by=actor_id,
        )

        draft = replace(
            draft,
            lineage=replace(
                draft.lineage,
                claim_hash=self.compute_claim_hash(draft),
            ),
        )

        event = ClaimAuditEvent(
            event_type="claim_revision_created",
            claim_id=None,
            workspace_id=identity.workspace_id,
            old_state=claim.lifecycle.lifecycle,
            new_state=ClaimLifecycle.DRAFT,
            old_visibility=claim.lifecycle.visibility,
            new_visibility=ClaimVisibility.PRIVATE,
            actor_id=actor_id,
            reason=(
                "New draft revision created from a locked claim."
            ),
            claim_hash=draft.lineage.claim_hash,
            metadata={
                "parent_claim_id": parent_claim_id,
                "root_claim_id": root_claim_id,
                "parent_version": identity.version_number,
                "new_version": identity.version_number + 1,
            },
        )

        return ClaimOperationResult(
            claim=draft,
            audit_event=event,
            message=(
                "New claim revision created as DRAFT "
                "with PRIVATE visibility."
            ),
        )


    @staticmethod
    def _normalize(value: Any) -> Any:
        """
        Convert claim-domain objects into deterministic JSON-safe structures
        for canonical hashing.

        This is an integrity helper only; it does not mutate domain state.
        """
        from dataclasses import fields, is_dataclass
        from enum import Enum

        if value is None:
            return None

        if isinstance(value, Enum):
            return value.value

        if is_dataclass(value):
            # V16 added optional policy/terminology fields to existing canonical
            # dataclasses. Older persisted claims were hashed before those fields
            # existed, so serializing their default None values would make every
            # legacy claim appear corrupted even though its stored payload had
            # not changed. Keep the old hash schema when these additive fields
            # are unset, while including every explicitly populated value.
            legacy_unset_fields = {
                "EvidenceRequirementProfile": {
                    "authority_applicability",
                    "authority_requirement_reason",
                },
                "AuthorityModel": {"applicability"},
                "AuthorityBasis": {
                    "native_authority_type",
                    "authority_instrument",
                    "native_authority_instrument",
                },
            }.get(type(value).__name__, set())
            persisted_hash_fields = getattr(value, "_persisted_hash_fields", None)
            persisted_hash_values = {
                name: (original, normalized_value)
                for name, original, normalized_value in (
                    getattr(value, "_persisted_hash_values", None) or ()
                )
            }
            normalized = {}
            for field in fields(value):
                if field.metadata.get("canonical_hash") is False:
                    continue
                field_value = getattr(value, field.name)
                legacy_value = persisted_hash_values.get(field.name)
                if legacy_value is not None:
                    original_value, expected_normalized_value = legacy_value
                    current_value = getattr(field_value, "value", field_value)
                    if current_value == expected_normalized_value:
                        # Verify the immutable historical representation, while
                        # current domain logic continues to consume the canonical enum.
                        field_value = original_value
                if field.name in legacy_unset_fields and field_value is None:
                    continue
                compatibility_default = field.metadata.get(
                    "hash_compatibility_default",
                    _HASH_COMPATIBILITY_UNSET,
                )
                if (
                    persisted_hash_fields is not None
                    and compatibility_default is not _HASH_COMPATIBILITY_UNSET
                    and field.name not in persisted_hash_fields
                    and field_value == compatibility_default
                ):
                    # An additive field absent from the persisted JSON must stay
                    # absent from its historical hash. If it later becomes
                    # non-default, it is included and therefore hash-protected.
                    continue
                normalized[field.name] = ClaimOperationsEngine._normalize(field_value)
            return normalized

        if isinstance(value, Mapping):
            return {
                str(key): ClaimOperationsEngine._normalize(item)
                for key, item in sorted(
                    value.items(),
                    key=lambda item: str(item[0]),
                )
            }

        if isinstance(value, (list, tuple)):
            return [
                ClaimOperationsEngine._normalize(item)
                for item in value
            ]

        if isinstance(value, set):
            normalized = [
                ClaimOperationsEngine._normalize(item)
                for item in value
            ]
            return sorted(
                normalized,
                key=lambda item: json.dumps(
                    item,
                    sort_keys=True,
                    separators=(",", ":"),
                    default=str,
                ),
            )

        if isinstance(value, bytes):
            return value.hex()

        if hasattr(value, "isoformat"):
            try:
                return value.isoformat()
            except Exception:
                pass

        if isinstance(
            value,
            (str, int, float, bool),
        ):
            return value

        return str(value)

    def compute_claim_hash(
        self,
        claim: CanonicalClaim,
    ) -> str:
        """
        Compute a deterministic canonical hash of the claim.

        The claim_hash field itself is deliberately excluded from the
        hashed payload so that the hash is not self-referential.
        """
        lineage = claim.lineage

        specification_payload = self._normalize(claim.specification)
        if isinstance(specification_payload, dict):
            identity_payload = specification_payload.get("identity")
            if isinstance(identity_payload, dict):
                # ``claim_number`` is a workspace-local human identifier. It is
                # deliberately excluded from the canonical cryptographic hash so
                # backfilling numbering cannot rewrite historical claim hashes.
                identity_payload.pop("claim_number", None)

        payload = {
            "specification": specification_payload,
            "lineage": {
                "root_claim_id": lineage.root_claim_id,
                "parent_claim_id": lineage.parent_claim_id,
                "version_number": lineage.version_number,
                "previous_claim_hash": lineage.previous_claim_hash,
            },
            "lifecycle": self._normalize(
                claim.lifecycle
            ),
            "timestamps": {
                "created_at": claim.created_at,
                "updated_at": claim.updated_at,
                "verified_at": claim.verified_at,
                "published_at": claim.published_at,
                "locked_at": claim.locked_at,
            },
        }

        canonical = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")

        return sha256(canonical).hexdigest()

    def _now(self):
        return datetime.now(
            timezone.utc
        ).isoformat()


__all__ = [
    "ClaimOperationsEngine",
]
