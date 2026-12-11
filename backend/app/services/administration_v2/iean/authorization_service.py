from __future__ import annotations

"""IEAN adapter over the canonical Authorization V2 domain."""

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.external_participant import ExternalParticipant
from app.models.iean_evidence_request import IEANEvidenceRequest
from app.models.iean_invitation import IEANInvitation
from app.models.iean_submission import IEANSubmission
from app.models.workspace_membership import WorkspaceMembership
from app.core.rls_context import set_rls_workspace_context
from app.services.authorization_v2.authorization_context import AuthorizationContext
from app.services.authorization_v2.authorization_service import AuthorizationService
from app.services.authorization_v2.capabilities import (
    IEAN_PARTICIPANT_MANAGE,
    IEAN_PARTICIPANT_READ,
    IEAN_REQUEST_CREATE,
    IEAN_REQUEST_MANAGE,
    IEAN_REQUEST_READ,
    IEAN_REQUEST_REVOKE,
    IEAN_SUBMISSION_CREATE,
    IEAN_SUBMISSION_READ,
    IEAN_SUBMISSION_REVIEW,
)
from app.services.authorization_v2.contracts import (
    AuthorizationGrant,
    AuthorizationRequest,
    GrantStatus,
    PrincipalKind,
    PrincipalRef,
    ResourceKind,
    ResourceRef,
    ResourceScope,
    ScopeKind,
)
from app.services.authorization_v2.errors import AuthorizationV2Error
from app.services.authorization_v2.external_context import build_external_participant_context
from app.services.authorization_v2.legacy_adapter import build_internal_context
from app.services.authorization_v2.sqlalchemy_grant_store import (
    SQLAlchemyAuthorizationGrantStore,
)

from .contracts import EvidenceClass, ParticipantStatus, ParticipantType
from .errors import AuthorizationDenied, ParticipantNotFound, ScopeViolation


_EXTERNAL_ROLE_BY_PARTICIPANT_TYPE: dict[str, str] = {
    ParticipantType.REVIEWER.value: "external_reviewer",
    ParticipantType.REFERENCE_PROVIDER.value: "reference_provider",
    ParticipantType.COUNTERPARTY_REPRESENTATIVE.value: "counterparty_representative",
    # Transitional compatibility for legacy persisted rows; Neon migration removes it.
    "COUNTERPARTY": "counterparty_representative",
    ParticipantType.EXTERNAL_VALIDATOR.value: "external_validator",
}


@dataclass(frozen=True, slots=True)
class IEANActorContext:
    workspace_id: int
    user_id: int
    role: str
    responsibilities: frozenset[str]
    capabilities: frozenset[str]
    evaluated_at: datetime


class IEANAuthorizationService:
    """IEAN control-plane authorization adapter.

    Internal actors use WorkspaceMembership translated through Authorization V2.
    External participants receive no effective workspace capability; their
    operations require explicit, persisted, request-scoped V2 grants.
    """

    def __init__(self, db: Session) -> None:
        self.db = db
        self.grant_store = SQLAlchemyAuthorizationGrantStore(db)
        self._authorization = AuthorizationService(grant_store=self.grant_store)

    def actor(self, *, workspace_id: int, user_id: int) -> IEANActorContext:
        if workspace_id <= 0 or user_id <= 0:
            raise AuthorizationDenied("Invalid IEAN authorization principal or workspace.")

        membership = (
            self.db.query(WorkspaceMembership)
            .filter(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == user_id,
            )
            .first()
        )
        if membership is None:
            raise AuthorizationDenied("User is not a member of this workspace.")
        if str(getattr(membership, "membership_status", "") or "").strip().lower() != "active":
            raise AuthorizationDenied("Inactive workspace memberships cannot authorize IEAN operations.")

        role = str(membership.role or "").strip().lower()
        if not role:
            raise AuthorizationDenied("Workspace membership has no effective authorization role.")

        # Promote to internal workspace scope only after the membership row has
        # been resolved under the already-authenticated user context. This is
        # required before Authorization V2 grant-store reads and IEAN workspace
        # table reads are evaluated by PostgreSQL RLS.
        set_rls_workspace_context(self.db, user_id=user_id, workspace_id=workspace_id)

        context = build_internal_context(
            user_id=user_id,
            workspace_id=workspace_id,
            membership_role=role,
            attributes={
                "authorization_surface": "IEAN",
                "authorization_source": "workspace_membership",
            },
        )

        return IEANActorContext(
            workspace_id=workspace_id,
            user_id=user_id,
            role=role,
            responsibilities=frozenset(context.responsibilities),
            capabilities=frozenset(context.capabilities),
            evaluated_at=context.evaluated_at,
        )

    def _context(
        self,
        *,
        workspace_id: int,
        user_id: int,
    ) -> tuple[IEANActorContext, AuthorizationContext]:
        actor = self.actor(workspace_id=workspace_id, user_id=user_id)
        context = build_internal_context(
            user_id=user_id,
            workspace_id=workspace_id,
            membership_role=actor.role,
            attributes={
                "authorization_surface": "IEAN",
                "authorization_source": "workspace_membership",
            },
        )
        return actor, context

    def require(self, *, workspace_id: int, user_id: int, capability: str) -> IEANActorContext:
        actor, context = self._context(workspace_id=workspace_id, user_id=user_id)
        try:
            self._authorization.require_capability(context, capability)
        except PermissionError as exc:
            raise AuthorizationDenied(str(exc)) from exc
        except AuthorizationV2Error as exc:
            raise AuthorizationDenied("IEAN authorization policy could not be evaluated.") from exc
        return actor

    def require_participant_read(self, *, workspace_id: int, user_id: int) -> IEANActorContext:
        return self.require(workspace_id=workspace_id, user_id=user_id, capability=IEAN_PARTICIPANT_READ)

    def require_participant_manage(self, *, workspace_id: int, user_id: int) -> IEANActorContext:
        return self.require(workspace_id=workspace_id, user_id=user_id, capability=IEAN_PARTICIPANT_MANAGE)

    def require_request_read(self, *, workspace_id: int, user_id: int) -> IEANActorContext:
        return self.require(workspace_id=workspace_id, user_id=user_id, capability=IEAN_REQUEST_READ)

    def require_request_create(self, *, workspace_id: int, user_id: int) -> IEANActorContext:
        return self.require(workspace_id=workspace_id, user_id=user_id, capability=IEAN_REQUEST_CREATE)

    def require_request_manage(self, *, workspace_id: int, user_id: int) -> IEANActorContext:
        return self.require(workspace_id=workspace_id, user_id=user_id, capability=IEAN_REQUEST_MANAGE)

    def require_request_revoke(self, *, workspace_id: int, user_id: int) -> IEANActorContext:
        return self.require(workspace_id=workspace_id, user_id=user_id, capability=IEAN_REQUEST_REVOKE)

    def require_submission_review(self, *, workspace_id: int, user_id: int) -> IEANActorContext:
        return self.require(workspace_id=workspace_id, user_id=user_id, capability=IEAN_SUBMISSION_REVIEW)

    def require_scoped(
        self,
        *,
        workspace_id: int,
        user_id: int,
        capability: str,
        resource_kind: ResourceKind,
        resource_id: str,
        scope: ResourceScope,
    ):
        actor, context = self._context(workspace_id=workspace_id, user_id=user_id)
        if scope.workspace_id != workspace_id:
            raise ScopeViolation("IEAN authorization scope belongs to another workspace.")

        principal = PrincipalRef(
            kind=PrincipalKind.INTERNAL_USER,
            principal_id=str(user_id),
            workspace_id=workspace_id,
        )
        if context.principal != principal:
            raise AuthorizationDenied("Authorization principal could not be bound to the workspace actor.")

        request = AuthorizationRequest(
            principal=principal,
            capability=capability,
            resource=ResourceRef(
                kind=resource_kind,
                resource_id=str(resource_id),
                workspace_id=workspace_id,
            ),
            scope=scope,
            metadata={"authorization_surface": "IEAN"},
        )

        try:
            return self._authorization.require(context, request)
        except PermissionError as exc:
            raise AuthorizationDenied(str(exc)) from exc
        except AuthorizationV2Error as exc:
            raise AuthorizationDenied("IEAN scoped authorization policy could not be evaluated.") from exc

    def _external_participant_context(
        self,
        participant: ExternalParticipant,
    ) -> AuthorizationContext:
        if participant.status != ParticipantStatus.ACTIVE.value:
            raise AuthorizationDenied("External participant is not active.")
        role = _EXTERNAL_ROLE_BY_PARTICIPANT_TYPE.get(participant.participant_type)
        if role is None:
            raise AuthorizationDenied(
                f"Unsupported IEAN external participant type: {participant.participant_type}"
            )
        return build_external_participant_context(
            participant_id=participant.participant_id,
            workspace_id=participant.workspace_id,
            role=role,
            attributes={
                "authorization_surface": "IEAN_EXTERNAL",
                "participant_type": participant.participant_type,
                "identity_assurance_level": participant.identity_assurance_level,
            },
        )

    def _require_external_request_capability(
        self,
        *,
        participant: ExternalParticipant,
        request: IEANEvidenceRequest,
        capability: str,
        submission_id: str | None = None,
        invitation_id: str | None = None,
        session_id: str | None = None,
    ):
        if participant.workspace_id != request.workspace_id:
            raise ScopeViolation("External participant and request belong to different workspaces.")

        context = self._external_participant_context(participant)
        scope = ResourceScope(
            workspace_id=request.workspace_id,
            scope_kind=ScopeKind.REQUEST,
            claim_id=request.claim_id,
            claim_version=request.claim_version,
            evidence_class=request.evidence_class,
            request_id=request.request_id,
            expires_at=request.expires_at,
        )
        request_context = AuthorizationRequest(
            principal=context.principal,
            capability=capability,
            # External IEAN authority is granted on the request resource. The
            # individual submission is a contained execution of that request,
            # and its ID is carried only as audit metadata at this boundary.
            resource=ResourceRef(
                kind=ResourceKind.IEAN_REQUEST,
                resource_id=request.request_id,
                workspace_id=request.workspace_id,
            ),
            scope=scope,
            metadata={
                "authorization_surface": "IEAN_EXTERNAL",
                "invitation_id": invitation_id,
                "session_id": session_id,
            },
        )
        try:
            return self._authorization.require(context, request_context)
        except PermissionError as exc:
            raise AuthorizationDenied(str(exc)) from exc
        except AuthorizationV2Error as exc:
            raise AuthorizationDenied("IEAN external authorization could not be evaluated.") from exc

    def require_external_submission(
        self,
        *,
        participant: ExternalParticipant,
        request: IEANEvidenceRequest,
        session_id: str,
        invitation_id: str,
        submission_id: str | None = None,
    ):
        return self._require_external_request_capability(
            participant=participant,
            request=request,
            capability=IEAN_SUBMISSION_CREATE,
            submission_id=submission_id,
            invitation_id=invitation_id,
            session_id=session_id,
        )

    def require_external_submission_read(
        self,
        *,
        participant: ExternalParticipant,
        request: IEANEvidenceRequest,
        session_id: str,
        invitation_id: str,
        submission_id: str,
    ):
        return self._require_external_request_capability(
            participant=participant,
            request=request,
            capability=IEAN_SUBMISSION_READ,
            submission_id=submission_id,
            invitation_id=invitation_id,
            session_id=session_id,
        )

    def issue_external_request_grants(
        self,
        *,
        participant: ExternalParticipant,
        request: IEANEvidenceRequest,
        invitation: IEANInvitation,
        issued_by_user_id: int,
        expires_at: datetime,
    ) -> tuple[AuthorizationGrant, ...]:
        if participant.workspace_id != request.workspace_id:
            raise ScopeViolation("Participant/request workspace mismatch.")
        if request.request_id != invitation.request_id or participant.participant_id != invitation.participant_id:
            raise ScopeViolation("Invitation is not bound to the requested participant and request.")

        principal = PrincipalRef(
            kind=PrincipalKind.EXTERNAL_PARTICIPANT,
            principal_id=participant.participant_id,
            workspace_id=request.workspace_id,
        )
        issuer = PrincipalRef(
            kind=PrincipalKind.INTERNAL_USER,
            principal_id=str(issued_by_user_id),
            workspace_id=request.workspace_id,
        )
        scope = ResourceScope(
            workspace_id=request.workspace_id,
            scope_kind=ScopeKind.REQUEST,
            claim_id=request.claim_id,
            claim_version=request.claim_version,
            evidence_class=request.evidence_class,
            request_id=request.request_id,
            expires_at=expires_at,
        )

        grants: list[AuthorizationGrant] = []
        for capability in (IEAN_SUBMISSION_CREATE, IEAN_SUBMISSION_READ):
            grant = AuthorizationGrant(
                grant_id=f"IEAN-GRANT-{__import__('uuid').uuid4().hex.upper()}",
                principal=principal,
                capability=capability,
                resource=ResourceRef(
                    kind=ResourceKind.IEAN_REQUEST,
                    resource_id=request.request_id,
                    workspace_id=request.workspace_id,
                ),
                scope=scope,
                issued_at=datetime.now(timezone.utc),
                effective_at=datetime.now(timezone.utc),
                expires_at=expires_at,
                status=GrantStatus.ACTIVE,
                issued_by=issuer,
                reason="Scoped IEAN invitation authorization",
                metadata={
                    "authorization_surface": "IEAN",
                    "invitation_id": invitation.invitation_id,
                    "request_id": request.request_id,
                    "participant_id": participant.participant_id,
                },
            )
            self._authorization.grant(grant)
            grants.append(grant)

        return tuple(grants)

    def revoke_invitation_grants(
        self,
        *,
        invitation_id: str,
        actor_user_id: int,
        workspace_id: int,
        reason: str,
    ) -> int:
        actor = PrincipalRef(
            kind=PrincipalKind.INTERNAL_USER,
            principal_id=str(actor_user_id),
            workspace_id=workspace_id,
        )
        revoked = 0
        # Read all IEAN active grants in this workspace through the persistence model
        # because a grant's invitation binding is carried in metadata.
        from app.models.authorization_v2_grant import AuthorizationV2Grant
        import json

        rows = (
            self.db.query(AuthorizationV2Grant)
            .filter(
                AuthorizationV2Grant.workspace_id == workspace_id,
                AuthorizationV2Grant.status == GrantStatus.ACTIVE.value,
            )
            .all()
        )
        for row in rows:
            metadata = {}
            if row.metadata_json:
                try:
                    metadata = json.loads(row.metadata_json)
                except (TypeError, ValueError):
                    metadata = {}
            if metadata.get("invitation_id") != invitation_id:
                continue
            self._authorization.revoke(
                grant_id=row.grant_id,
                actor=actor,
                reason=reason,
            )
            revoked += 1
        return revoked

    @staticmethod
    def assert_request_scope(*, actor: IEANActorContext, request_workspace_id: int) -> None:
        if actor.workspace_id != request_workspace_id:
            raise ScopeViolation("IEAN request belongs to another workspace.")


__all__ = ["IEANActorContext", "IEANAuthorizationService"]
