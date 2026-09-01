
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

    @staticmethod
    def _state(
        lifecycle: ClaimLifecycle,
    ) -> LifecycleState:
        visibility, mutable, terminal = ClaimOperationsEngine._STATE_POLICY[
            lifecycle
        ]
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

        return ClaimSpecification(
            identity=ClaimIdentity(
                claim_id=claim_id,
                workspace_id=workspace_id,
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
                definition.institutional_question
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
        current = claim.lifecycle.lifecycle

        allowed = set(
            self.lifecycle_profile.allowed_transitions
        )

        if (current, target) not in allowed:
            raise ValueError(
                f"Invalid lifecycle transition: "
                f"{current.value} -> {target.value}."
            )

        # Enforce the canonical V1-compatible state model.
        state = self._state(target)
        expected_visibility = {
            ClaimLifecycle.DRAFT: self.lifecycle_profile.draft_visibility,
            ClaimLifecycle.VERIFIED: self.lifecycle_profile.verified_visibility,
            ClaimLifecycle.PUBLISHED: self.lifecycle_profile.published_visibility,
            ClaimLifecycle.LOCKED: self.lifecycle_profile.locked_visibility,
        }[target]

        if state.visibility is not expected_visibility:
            raise ValueError(
                f"Lifecycle compatibility violation for {target.value}: "
                f"expected visibility {expected_visibility.value}, "
                f"got {state.visibility.value}."
            )

        timestamp = now or self._now()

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
            root_claim_id=root_claim_id,
            parent_claim_id=parent_claim_id,
            version_number=identity.version_number + 1,
            version_relationship=VersionRelationship.REVISION,
        )

        new_specification = replace(
            claim.specification,
            identity=new_identity,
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
            return {
                field.name: ClaimOperationsEngine._normalize(
                    getattr(value, field.name)
                )
                for field in fields(value)
            }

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

        payload = {
            "specification": self._normalize(
                claim.specification
            ),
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
