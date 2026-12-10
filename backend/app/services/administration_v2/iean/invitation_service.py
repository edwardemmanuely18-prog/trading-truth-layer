from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import generate_secure_token, hash_token
from app.core.rls_context import (
    set_rls_iean_invitation_scope,
    set_rls_iean_invitation_token_context,
)
from app.models.external_participant import ExternalParticipant
from app.models.iean_evidence_request import IEANEvidenceRequest
from app.models.iean_invitation import IEANInvitation
from app.models.iean_submission_session import IEANSubmissionSession

from .authorization_service import IEANAuthorizationService
from .contracts import InvitationStatus, ParticipantStatus, RequestStatus
from .errors import (
    InvitationExpired,
    InvitationNotFound,
    InvitationRevoked,
    ParticipantNotFound,
    RequestNotFound,
)
from .lifecycle_service import IEANLifecycleService


class InvitationService:
    """Issue and validate short-lived, request-scoped IEAN invitations."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.authorization = IEANAuthorizationService(db)
        self.lifecycle = IEANLifecycleService()

    def issue_invitation(
        self,
        *,
        workspace_id: int,
        request_id: str,
        issued_by_user_id: int,
    ) -> dict[str, str | int]:
        """Issue an IEAN invitation under the selected transaction contract.

        The new SQL-owned transaction and encrypted outbox remain dark until
        D4A's dedicated setting is explicitly enabled after its isolated DB
        preflight/apply/postcheck. The default preserves existing behavior.
        """
        if bool(getattr(settings, "TTL_IEAN_INVITATION_DISPATCH_ENABLED", False)):
            return self._issue_invitation_transactional(
                workspace_id=workspace_id,
                request_id=request_id,
                issued_by_user_id=issued_by_user_id,
            )
        return self._issue_invitation_legacy(
            workspace_id=workspace_id,
            request_id=request_id,
            issued_by_user_id=issued_by_user_id,
        )

    def _issue_invitation_legacy(
        self,
        *,
        workspace_id: int,
        request_id: str,
        issued_by_user_id: int,
    ) -> dict[str, str | int]:
        request_seed = (
            self.db.query(IEANEvidenceRequest)
            .filter(
                IEANEvidenceRequest.workspace_id == workspace_id,
                IEANEvidenceRequest.request_id == request_id,
            )
            .first()
        )
        if request_seed is None:
            raise RequestNotFound(request_id)

        # Lock order is participant -> request -> invitation -> session. The same
        # order is used by participant suspension and invitation acceptance so
        # these transitions serialize without creating lock-order inversions.
        participant = (
            self.db.query(ExternalParticipant)
            .filter(
                ExternalParticipant.workspace_id == workspace_id,
                ExternalParticipant.participant_id == request_seed.participant_id,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
        if participant is None:
            raise ParticipantNotFound(request_seed.participant_id)

        request = (
            self.db.query(IEANEvidenceRequest)
            .filter(
                IEANEvidenceRequest.workspace_id == workspace_id,
                IEANEvidenceRequest.request_id == request_id,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
        if request is None:
            raise RequestNotFound(request_id)
        if request.participant_id != participant.participant_id:
            raise RequestNotFound(request_id)
        if participant.status != ParticipantStatus.ACTIVE.value:
            raise ValueError("External participant is not active")

        now = datetime.now(timezone.utc)
        if request.expires_at <= now:
            self._expire_request(request, now)
            self.db.commit()
            raise InvitationExpired(request_id)

        if request.status not in {
            RequestStatus.AUTHORIZED.value,
            RequestStatus.ISSUED.value,
        }:
            raise ValueError(f"Request cannot be issued from {request.status}")

        # A new invitation supersedes any still-usable invitation for this request.
        active = (
            self.db.query(IEANInvitation)
            .filter(
                IEANInvitation.request_id == request_id,
                IEANInvitation.status.in_([
                    InvitationStatus.ISSUED.value,
                    InvitationStatus.ACCEPTED.value,
                ]),
            )
            .order_by(IEANInvitation.invitation_id.asc())
            .populate_existing()
            .with_for_update()
            .all()
        )
        for prior in active:
            if prior.status != InvitationStatus.REVOKED.value:
                try:
                    self.lifecycle.validate_invitation_status(
                        prior.status,
                        InvitationStatus.REVOKED,
                    )
                except Exception:
                    pass
                prior.status = InvitationStatus.REVOKED.value
                prior.revoked_at = now
                prior_sessions = (
                    self.db.query(IEANSubmissionSession)
                    .filter(
                        IEANSubmissionSession.invitation_id == prior.invitation_id,
                        IEANSubmissionSession.status == "ACTIVE",
                    )
                    .order_by(IEANSubmissionSession.session_id.asc())
                    .populate_existing()
                    .with_for_update()
                    .all()
                )
                for prior_session in prior_sessions:
                    prior_session.status = "REVOKED"
                    prior_session.revoked_at = now
                self._revoke_grants(prior.invitation_id, workspace_id, issued_by_user_id, "Invitation superseded")

        raw_token = generate_secure_token()
        token_hash = hash_token(raw_token)
        expires_at = min(
            request.expires_at,
            now + timedelta(
                hours=max(1, int(getattr(settings, "IEAN_INVITATION_EXPIRE_HOURS", 168)))
            ),
        )

        invitation = IEANInvitation(
            invitation_id=f"INV-{uuid4().hex.upper()}",
            request_id=request.request_id,
            participant_id=participant.participant_id,
            issued_by_user_id=issued_by_user_id,
            token_hash=token_hash,
            status=InvitationStatus.ISSUED.value,
            issued_at=now,
            expires_at=expires_at,
        )
        self.db.add(invitation)
        self.db.flush()

        if request.status == RequestStatus.AUTHORIZED.value:
            self.lifecycle.transition_request(request.status, RequestStatus.ISSUED)
        request.status = RequestStatus.ISSUED.value
        request.issued_at = request.issued_at or now
        request.updated_at = now
        request.revision += 1

        self.authorization.issue_external_request_grants(
            participant=participant,
            request=request,
            invitation=invitation,
            issued_by_user_id=issued_by_user_id,
            expires_at=expires_at,
        )

        # Grant persistence commits the current unit of work.
        self.db.refresh(invitation)

        base = str(getattr(settings, "FRONTEND_BASE_URL", "http://localhost:3000")).rstrip("/")
        return {
            "invitation_id": invitation.invitation_id,
            "request_id": request.request_id,
            "participant_id": participant.participant_id,
            "invitation_url": f"{base}/external/iean/redeem#token={raw_token}",
            "expires_at": expires_at.isoformat(),
            "delivery_state": "ISSUED_NOT_DELIVERED",
        }

    def _issue_invitation_transactional(
        self,
        *,
        workspace_id: int,
        request_id: str,
        issued_by_user_id: int,
    ) -> dict[str, str | int]:
        """Atomically issue an invitation and enqueue external email delivery.

        The API role intentionally has no direct write access to IEAN invitation,
        participant, authorization-grant, or dispatch-outbox tables. Narrow
        SECURITY DEFINER functions validate the verified workspace/actor and
        perform the complete lifecycle write unit inside this Session's outer
        transaction. The outbox stores authenticated encryption envelopes only.
        """
        from sqlalchemy import text

        from .delivery_crypto import (
            encrypt_dispatch_value,
            recipient_email_sha256,
        )

        try:
            if isinstance(workspace_id, bool) or int(workspace_id) <= 0:
                raise ValueError("IEAN_WORKSPACE_ID_INVALID")
            if isinstance(issued_by_user_id, bool) or int(issued_by_user_id) <= 0:
                raise ValueError("IEAN_ISSUER_ID_INVALID")
            normalized_request_id = str(request_id or "").strip()
            if not normalized_request_id or len(normalized_request_id) > 64:
                raise ValueError("IEAN_REQUEST_ID_INVALID")

            context = self.db.execute(
                text(
                    "SELECT request_id, participant_id, request_status, "
                    "participant_status, request_expires_at, participant_email "
                    "FROM public.ttl_iean_invitation_issue_context_v2("
                    ":workspace_id, :request_id, :issued_by_user_id)"
                ),
                {
                    "workspace_id": int(workspace_id),
                    "request_id": normalized_request_id,
                    "issued_by_user_id": int(issued_by_user_id),
                },
            ).mappings().one_or_none()
            if context is None:
                raise RequestNotFound(normalized_request_id)

            # This preliminary read avoids generating a token for an obviously
            # ineligible request. The issue function repeats every check under
            # authoritative participant/request/invitation/session row locks.
            if str(context["participant_status"]).upper() != ParticipantStatus.ACTIVE.value:
                raise ValueError("External participant is not active")
            if str(context["request_status"]).upper() not in {
                RequestStatus.AUTHORIZED.value,
                RequestStatus.ISSUED.value,
            }:
                raise ValueError(
                    f"Request cannot be issued from {context['request_status']}"
                )

            request_expires_at = context["request_expires_at"]
            if request_expires_at is None:
                raise RequestNotFound(normalized_request_id)
            if request_expires_at.tzinfo is None:
                request_expires_at = request_expires_at.replace(tzinfo=timezone.utc)

            now = datetime.now(timezone.utc)
            expires_at = min(
                request_expires_at,
                now + timedelta(
                    hours=max(1, int(getattr(settings, "IEAN_INVITATION_EXPIRE_HOURS", 168)))
                ),
            )
            raw_token = generate_secure_token()
            token_hash = hash_token(raw_token)
            invitation_id = f"INV-{uuid4().hex.upper()}"

            raw_email = str(context["participant_email"] or "").strip().lower()
            if raw_email and request_expires_at > now:
                # Reserve before the SECURITY DEFINER issue function writes the
                # invitation/outbox. Both operations use this same Session and
                # outer transaction, so issue failure rolls the reservation back.
                from app.services.entitlements_v2.contracts import UsageReservationError
                from app.services.entitlements_v2.resource_mappings import (
                    IEAN_ENTITLEMENT_RESOURCE_MAPPINGS,
                    require_validated_resource_mapping,
                )
                from app.services.entitlements_v2.usage import reserve_quota

                quota_key = "quota.iean.external_requests.monthly"
                resource_type, resource_key = IEAN_ENTITLEMENT_RESOURCE_MAPPINGS[quota_key]
                require_validated_resource_mapping(
                    self.db,
                    entitlement_key=quota_key,
                    resource_type=resource_type,
                    resource_key=resource_key,
                )
                reservation = reserve_quota(
                    self.db,
                    workspace_id=int(workspace_id),
                    quota_key=quota_key,
                    requested_quantity=1,
                    idempotency_key=(
                        f"iean.request.issue:{int(workspace_id)}:{normalized_request_id}"
                    ),
                    operation_key="iean.request.issue",
                    operation_reference=normalized_request_id,
                    actor_user_id=int(issued_by_user_id),
                    ttl_seconds=3600,
                    effective_at=now,
                )
                reservation_status = str(reservation.get("reservation_status") or "")
                if reservation_status not in {"reserved", "committed"}:
                    raise UsageReservationError(
                        f"iean_external_request_reservation_not_open:{reservation_status or 'missing'}"
                    )
                reservation_expiry = reservation.get("expires_at")
                if reservation_status == "reserved":
                    if reservation_expiry is None:
                        raise UsageReservationError("iean_external_request_reservation_expiry_missing")
                    if reservation_expiry.tzinfo is None:
                        reservation_expiry = reservation_expiry.replace(tzinfo=timezone.utc)
                    if reservation_expiry <= now:
                        raise UsageReservationError("iean_external_request_reservation_expired")
                    if reservation.get("committed_event_id"):
                        raise UsageReservationError("iean_reservation_event_state_conflict")
                elif not reservation.get("committed_event_id"):
                    raise UsageReservationError("iean_committed_reservation_event_missing")

            if raw_email:
                email_hash = recipient_email_sha256(raw_email)
                email_ciphertext = encrypt_dispatch_value(raw_email)
                token_ciphertext = encrypt_dispatch_value(raw_token)
            else:
                # Manual-link invitations remain supported. They do not represent
                # an external dispatch and are not billable in the IEAN meter.
                email_hash = None
                email_ciphertext = None
                token_ciphertext = None

            result = self.db.execute(
                text(
                    "SELECT result_code, expires_at, delivery_state "
                    "FROM public.ttl_iean_issue_invitation_v2("
                    ":workspace_id, :request_id, :issued_by_user_id, "
                    ":invitation_id, :token_hash, :expires_at, "
                    ":recipient_email_sha256, :recipient_email_ciphertext, "
                    ":invitation_token_ciphertext)"
                ),
                {
                    "workspace_id": int(workspace_id),
                    "request_id": normalized_request_id,
                    "issued_by_user_id": int(issued_by_user_id),
                    "invitation_id": invitation_id,
                    "token_hash": token_hash,
                    "expires_at": expires_at,
                    "recipient_email_sha256": email_hash,
                    "recipient_email_ciphertext": email_ciphertext,
                    "invitation_token_ciphertext": token_ciphertext,
                },
            ).mappings().one()
            if str(result["result_code"]) == "REQUEST_EXPIRED":
                # The function has made the authoritative expiry transition.
                # Commit that terminal state before raising the domain error.
                self.db.commit()
                raise InvitationExpired(normalized_request_id)

            # Exactly one commit persists the invitation, superseded invitation
            # revocations, sessions/grants, request state and encrypted outbox row.
            self.db.commit()
        except InvitationExpired:
            raise
        except Exception:
            self.db.rollback()
            raise

        base = str(getattr(settings, "FRONTEND_BASE_URL", "http://localhost:3000")).rstrip("/")
        return {
            "invitation_id": invitation_id,
            "request_id": normalized_request_id,
            "participant_id": str(context["participant_id"]),
            "invitation_url": f"{base}/external/iean/redeem#token={raw_token}",
            "expires_at": result["expires_at"].isoformat(),
            "delivery_state": str(result["delivery_state"]),
        }

    def _revoke_grants(
        self,
        invitation_id: str,
        workspace_id: int,
        actor_user_id: int,
        reason: str,
    ) -> None:
        self.authorization.revoke_invitation_grants(
            invitation_id=invitation_id,
            actor_user_id=actor_user_id,
            workspace_id=workspace_id,
            reason=reason,
        )

    def _expire_request(self, request: IEANEvidenceRequest, now: datetime) -> None:
        if request.status not in {
            RequestStatus.EXPIRED.value,
            RequestStatus.CANCELLED.value,
            RequestStatus.REVOKED.value,
            RequestStatus.REGISTERED.value,
        }:
            if request.status == RequestStatus.ISSUED.value:
                self.lifecycle.transition_request(request.status, RequestStatus.EXPIRED)
            elif request.status == RequestStatus.ACCEPTED.value:
                self.lifecycle.transition_request(request.status, RequestStatus.EXPIRED)
            elif request.status == RequestStatus.DRAFT.value:
                # Expiry before issuance is terminal operational state; the existing
                # IEAN contract permits this automatic expiration behavior.
                pass
            request.status = RequestStatus.EXPIRED.value
            request.updated_at = now
            request.revision += 1

    def _invitation(self, raw_token: str, *, allow_expired: bool = False) -> IEANInvitation:
        token = str(raw_token or "").strip()
        if not token:
            raise InvitationNotFound("Invalid invitation")

        token_hash = hash_token(token)
        # The invitation hash is a one-row external bootstrap key. It is
        # deliberately distinct from the internal browser session hash and is
        # promoted immediately after a successful lookup.
        set_rls_iean_invitation_token_context(self.db, token_hash)
        invitation = (
            self.db.query(IEANInvitation)
            .filter(IEANInvitation.token_hash == token_hash)
            .first()
        )
        if invitation is None:
            raise InvitationNotFound("Invalid invitation")

        set_rls_iean_invitation_scope(
            self.db,
            invitation_id=invitation.invitation_id,
            request_id=invitation.request_id,
            participant_id=invitation.participant_id,
        )

        now = datetime.now(timezone.utc)
        if invitation.status == InvitationStatus.REVOKED.value:
            raise InvitationRevoked(invitation.invitation_id)
        if invitation.status == InvitationStatus.EXPIRED.value:
            raise InvitationExpired(invitation.invitation_id)
        if invitation.status == InvitationStatus.DECLINED.value:
            raise InvitationRevoked(invitation.invitation_id)
        if invitation.expires_at <= now and not allow_expired:
            # Resolution is read-only. State normalization occurs only in the
            # locked acceptance/reconciliation write path.
            raise InvitationExpired(invitation.invitation_id)
        return invitation

    def _workspace_for_request(self, request_id: str) -> int:
        request = (
            self.db.query(IEANEvidenceRequest.workspace_id)
            .filter(IEANEvidenceRequest.request_id == request_id)
            .scalar()
        )
        if request is None:
            raise RequestNotFound(request_id)
        return int(request)

    def resolve(self, raw_token: str) -> IEANInvitation:
        return self._invitation(raw_token)

    def accept(self, raw_token: str) -> dict[str, str]:
        """Redeem an ISSUED invitation exactly once and create one session.

        The token lookup first establishes the C2.4A invitation scope. Lifecycle
        locks then follow the stable participant -> request -> invitation ->
        session order. The invitation row lock serializes competing accept calls;
        the partial unique database index provides a second line of defense.
        """
        token = str(raw_token or "").strip()
        if len(token) < 20:
            raise InvitationNotFound("Invalid invitation")
        token_hash = hash_token(token)

        # Resolve the exact token and promote to its persisted parent scope.
        invitation_seed = self._invitation(token, allow_expired=True)
        request_seed = (
            self.db.query(IEANEvidenceRequest)
            .filter(IEANEvidenceRequest.request_id == invitation_seed.request_id)
            .first()
        )
        if request_seed is None:
            raise RequestNotFound(invitation_seed.request_id)

        participant = (
            self.db.query(ExternalParticipant)
            .filter(
                ExternalParticipant.workspace_id == request_seed.workspace_id,
                ExternalParticipant.participant_id == invitation_seed.participant_id,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
        if participant is None:
            raise ParticipantNotFound(invitation_seed.participant_id)

        request = (
            self.db.query(IEANEvidenceRequest)
            .filter(
                IEANEvidenceRequest.workspace_id == request_seed.workspace_id,
                IEANEvidenceRequest.request_id == invitation_seed.request_id,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
        if request is None:
            raise RequestNotFound(invitation_seed.request_id)

        invitation = (
            self.db.query(IEANInvitation)
            .filter(
                IEANInvitation.invitation_id == invitation_seed.invitation_id,
                IEANInvitation.token_hash == token_hash,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
        if invitation is None:
            raise InvitationNotFound("Invalid invitation")
        if (
            invitation.request_id != request.request_id
            or invitation.participant_id != participant.participant_id
            or request.participant_id != participant.participant_id
        ):
            raise InvitationRevoked("Invitation parent binding is invalid")

        now = datetime.now(timezone.utc)
        if invitation.status != InvitationStatus.ISSUED.value:
            # ACCEPTED, REVOKED, DECLINED and EXPIRED invitations are never
            # reusable to mint a replacement session.
            raise InvitationRevoked("Invitation is no longer redeemable")
        if invitation.expires_at <= now:
            invitation.status = InvitationStatus.EXPIRED.value
            self.db.commit()
            raise InvitationExpired(invitation.invitation_id)
        if request.expires_at <= now:
            if request.status in {RequestStatus.ISSUED.value, RequestStatus.ACCEPTED.value}:
                self._expire_request(request, now)
            invitation.status = InvitationStatus.EXPIRED.value
            self.db.commit()
            raise InvitationExpired(request.request_id)
        if participant.status != ParticipantStatus.ACTIVE.value:
            invitation.status = InvitationStatus.REVOKED.value
            invitation.revoked_at = now
            self.db.commit()
            raise InvitationRevoked("External participant is not active")
        if request.status != RequestStatus.ISSUED.value:
            raise InvitationRevoked("Evidence request is not in an issuable acceptance state")

        active_sessions = (
            self.db.query(IEANSubmissionSession)
            .filter(
                IEANSubmissionSession.invitation_id == invitation.invitation_id,
                IEANSubmissionSession.status == "ACTIVE",
            )
            .order_by(IEANSubmissionSession.session_id.asc())
            .populate_existing()
            .with_for_update()
            .all()
        )
        if active_sessions:
            # Do not silently revoke a possibly valid session and mint another.
            # C2.4B's data reconciliation must have resolved stale ACTIVE rows.
            raise InvitationRevoked("An active session already exists for this invitation")

        self.lifecycle.validate_invitation_status(
            invitation.status,
            InvitationStatus.ACCEPTED,
        )
        invitation.status = InvitationStatus.ACCEPTED.value
        invitation.accepted_at = now

        self.lifecycle.transition_request(request.status, RequestStatus.ACCEPTED)
        request.status = RequestStatus.ACCEPTED.value
        request.accepted_at = now
        request.updated_at = now
        request.revision += 1

        session_raw = generate_secure_token()
        expires_at = min(
            invitation.expires_at,
            now + timedelta(
                minutes=max(5, int(getattr(settings, "IEAN_SESSION_EXPIRE_MINUTES", 60)))
            ),
        )
        if expires_at <= now:
            raise InvitationExpired(invitation.invitation_id)

        session = IEANSubmissionSession(
            session_id=f"SES-{uuid4().hex.upper()}",
            invitation_id=invitation.invitation_id,
            participant_id=invitation.participant_id,
            session_token_hash=hash_token(session_raw),
            status="ACTIVE",
            created_at=now,
            authenticated_at=now,
            last_seen_at=now,
            expires_at=expires_at,
        )
        self.db.add(session)
        self.db.commit()
        self.db.refresh(session)
        return {
            "session_token": session_raw,
            "session_id": session.session_id,
            "request_id": invitation.request_id,
            "participant_id": invitation.participant_id,
            "expires_at": session.expires_at.isoformat(),
        }

    def revoke(
        self,
        *,
        invitation_id: str,
        actor_user_id: int | None = None,
        reason: str = "Invitation revoked",
    ) -> None:
        invitation = (
            self.db.query(IEANInvitation)
            .filter(IEANInvitation.invitation_id == invitation_id)
            .populate_existing()
            .with_for_update()
            .first()
        )
        if invitation is None:
            raise InvitationNotFound(invitation_id)
        if invitation.status in {
            InvitationStatus.REVOKED.value,
            InvitationStatus.EXPIRED.value,
            InvitationStatus.DECLINED.value,
        }:
            return

        now = datetime.now(timezone.utc)
        self.lifecycle.validate_invitation_status(invitation.status, InvitationStatus.REVOKED)
        invitation.status = InvitationStatus.REVOKED.value
        invitation.revoked_at = now

        sessions = (
            self.db.query(IEANSubmissionSession)
            .filter(
                IEANSubmissionSession.invitation_id == invitation_id,
                IEANSubmissionSession.status == "ACTIVE",
            )
            .order_by(IEANSubmissionSession.session_id.asc())
            .populate_existing()
            .with_for_update()
            .all()
        )
        for session in sessions:
            session.status = "REVOKED"
            session.revoked_at = now

        workspace_id = self._workspace_for_request(invitation.request_id)
        self._revoke_grants(
            invitation_id,
            workspace_id,
            actor_user_id or invitation.issued_by_user_id,
            reason,
        )
        self.db.commit()
