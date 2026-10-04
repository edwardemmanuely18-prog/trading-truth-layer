from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.external_participant import ExternalParticipant
from app.models.iean_evidence_request import IEANEvidenceRequest

from .contracts import (
    EvidenceClass,
    EvidenceRequestContract,
    EvidenceRequestScope,
    ParticipantStatus,
    ParticipantType,
    RequestStatus,
)
from .errors import ParticipantNotFound, RequestNotFound
from .lifecycle_service import IEANLifecycleService


_EXPECTED_PARTICIPANT_TYPE: dict[EvidenceClass, ParticipantType] = {
    EvidenceClass.REVIEW: ParticipantType.REVIEWER,
    EvidenceClass.REFERENCE: ParticipantType.REFERENCE_PROVIDER,
    EvidenceClass.COUNTERPARTY_RECORD: ParticipantType.COUNTERPARTY_REPRESENTATIVE,
    EvidenceClass.EXTERNAL_VALIDATION: ParticipantType.EXTERNAL_VALIDATOR,
}

# Transitional read compatibility for legacy rows while Neon constraints are
# being migrated from COUNTERPARTY to COUNTERPARTY_REPRESENTATIVE.
_LEGACY_PARTICIPANT_TYPE_ALIASES: dict[str, frozenset[str]] = {
    ParticipantType.COUNTERPARTY_REPRESENTATIVE.value: frozenset({"COUNTERPARTY"}),
}


def _participant_type_matches(
    actual: str,
    expected: ParticipantType,
) -> bool:
    normalized_actual = str(actual or "").strip().upper()
    if normalized_actual == expected.value:
        return True
    return normalized_actual in _LEGACY_PARTICIPANT_TYPE_ALIASES.get(
        expected.value,
        frozenset(),
    )


class EvidenceRequestService:
    """Create and govern claim-scoped IEAN evidence requests."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.lifecycle = IEANLifecycleService()

    @staticmethod
    def _contract(row: IEANEvidenceRequest) -> EvidenceRequestContract:
        return EvidenceRequestContract(
            request_id=row.request_id,
            workspace_id=row.workspace_id,
            requested_by_user_id=row.requested_by_user_id,
            participant_id=row.participant_id,
            scope=EvidenceRequestScope(
                claim_id=row.claim_id,
                claim_version=row.claim_version,
                evidence_class=EvidenceClass(row.evidence_class),
                period_start=row.period_start,
                period_end=row.period_end,
                scope=dict(row.scope_json or {}),
            ),
            purpose=row.purpose,
            instructions=row.instructions,
            status=RequestStatus(row.status),
            issued_at=row.issued_at,
            expires_at=row.expires_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def create_request(
        self,
        *,
        workspace_id: int,
        requested_by_user_id: int,
        participant_id: str,
        scope: EvidenceRequestScope,
        purpose: str,
        instructions: str | None,
        expires_in_days: int = 7,
    ) -> EvidenceRequestContract:
        participant = (
            self.db.query(ExternalParticipant)
            .filter(
                ExternalParticipant.workspace_id == workspace_id,
                ExternalParticipant.participant_id == participant_id,
            )
            .first()
        )
        if participant is None:
            raise ParticipantNotFound(participant_id)
        if participant.status != ParticipantStatus.ACTIVE.value:
            raise ValueError("External participant is not active")

        expected_type = _EXPECTED_PARTICIPANT_TYPE[scope.evidence_class]
        if not _participant_type_matches(
            participant.participant_type,
            expected_type,
        ):
            raise ValueError(
                f"Participant type {participant.participant_type} cannot satisfy "
                f"{scope.evidence_class.value}; expected {expected_type.value}."
            )

        purpose = purpose.strip()
        if not purpose:
            raise ValueError("purpose is required")
        if len(purpose) > 4000:
            raise ValueError("purpose exceeds 4000 characters")
        if scope.claim_id <= 0 or scope.claim_version <= 0:
            raise ValueError("claim_id and claim_version must be positive")
        if scope.period_start and scope.period_end and scope.period_start > scope.period_end:
            raise ValueError("period_start cannot be after period_end")
        if expires_in_days < 1 or expires_in_days > 30:
            raise ValueError("expires_in_days must be between 1 and 30")

        existing = (
            self.db.query(IEANEvidenceRequest)
            .filter(
                IEANEvidenceRequest.workspace_id == workspace_id,
                IEANEvidenceRequest.claim_id == scope.claim_id,
                IEANEvidenceRequest.claim_version == scope.claim_version,
                IEANEvidenceRequest.evidence_class == scope.evidence_class.value,
                IEANEvidenceRequest.participant_id == participant_id,
                IEANEvidenceRequest.status.in_([
                    RequestStatus.DRAFT.value,
                    RequestStatus.AUTHORIZED.value,
                    RequestStatus.ISSUED.value,
                    RequestStatus.ACCEPTED.value,
                    RequestStatus.SUBMITTED.value,
                    RequestStatus.PRESERVED.value,
                    RequestStatus.ASSURED.value,
                    RequestStatus.CANONICALIZATION_PENDING.value,
                ]),
            )
            .first()
        )
        if existing:
            return self._contract(existing)

        now = datetime.now(timezone.utc)
        row = IEANEvidenceRequest(
            request_id=f"REQ-{uuid4().hex.upper()}",
            workspace_id=workspace_id,
            requested_by_user_id=requested_by_user_id,
            participant_id=participant_id,
            claim_id=scope.claim_id,
            claim_version=scope.claim_version,
            evidence_class=scope.evidence_class.value,
            scope_json=dict(scope.scope),
            purpose=purpose,
            instructions=instructions.strip() if instructions else None,
            period_start=scope.period_start,
            period_end=scope.period_end,
            # Creation establishes the request as authorized by the authenticated
            # control-plane actor; invitation issuance advances it to ISSUED.
            status=RequestStatus.AUTHORIZED.value,
            issued_at=None,
            expires_at=now + timedelta(days=expires_in_days),
            created_at=now,
            updated_at=now,
            revision=1,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return self._contract(row)

    def get_request(self, *, workspace_id: int, request_id: str) -> EvidenceRequestContract:
        row = (
            self.db.query(IEANEvidenceRequest)
            .filter(
                IEANEvidenceRequest.workspace_id == workspace_id,
                IEANEvidenceRequest.request_id == request_id,
            )
            .first()
        )
        if row is None:
            raise RequestNotFound(request_id)
        self._expire_if_needed(row)
        return self._contract(row)

    def get_row(self, request_id: str) -> IEANEvidenceRequest:
        row = (
            self.db.query(IEANEvidenceRequest)
            .filter(IEANEvidenceRequest.request_id == request_id)
            .first()
        )
        if row is None:
            raise RequestNotFound(request_id)
        return row

    def list_requests(
        self,
        *,
        workspace_id: int,
        status: RequestStatus | None = None,
    ) -> list[EvidenceRequestContract]:
        query = self.db.query(IEANEvidenceRequest).filter(
            IEANEvidenceRequest.workspace_id == workspace_id
        )
        if status:
            query = query.filter(IEANEvidenceRequest.status == status.value)
        rows = query.order_by(IEANEvidenceRequest.created_at.desc()).all()
        changed = False
        for row in rows:
            changed = self._expire_if_needed(row) or changed
        if changed:
            self.db.commit()
        return [self._contract(row) for row in rows]

    def issue(self, *, workspace_id: int, request_id: str) -> EvidenceRequestContract:
        row = self.get_row(request_id)
        if row.workspace_id != workspace_id:
            raise RequestNotFound(request_id)
        self._expire_if_needed(row)
        if row.status in {
            RequestStatus.EXPIRED.value,
            RequestStatus.CANCELLED.value,
            RequestStatus.REVOKED.value,
            RequestStatus.FAILED.value,
        }:
            raise ValueError("Request is no longer issuable")
        if row.status == RequestStatus.AUTHORIZED.value:
            self.lifecycle.transition_request(row.status, RequestStatus.ISSUED)
        now = datetime.now(timezone.utc)
        row.status = RequestStatus.ISSUED.value
        row.issued_at = now
        row.updated_at = now
        row.revision += 1
        self.db.commit()
        self.db.refresh(row)
        return self._contract(row)

    def accept(self, *, request_id: str) -> IEANEvidenceRequest:
        row = self.get_row(request_id)
        self._expire_if_needed(row)
        if row.status == RequestStatus.ACCEPTED.value:
            return row
        self.lifecycle.transition_request(row.status, RequestStatus.ACCEPTED)
        now = datetime.now(timezone.utc)
        row.status = RequestStatus.ACCEPTED.value
        row.accepted_at = now
        row.updated_at = now
        row.revision += 1
        self.db.commit()
        self.db.refresh(row)
        return row

    def set_status(self, *, request_id: str, status: RequestStatus) -> IEANEvidenceRequest:
        row = self.get_row(request_id)
        if row.status == status.value:
            return row

        if status == RequestStatus.REVOKED and row.status == RequestStatus.AUTHORIZED.value:
            # The existing Administration V2 endpoint exposes a revoke action even
            # before invitation issuance. Preserve that endpoint semantics while
            # keeping all later lifecycle transitions strict.
            pass
        else:
            self.lifecycle.transition_request(row.status, status)

        now = datetime.now(timezone.utc)
        row.status = status.value
        row.updated_at = now
        row.revision += 1
        if status is RequestStatus.CANCELLED:
            row.cancelled_at = now
        elif status is RequestStatus.REVOKED:
            row.revoked_at = now
        self.db.commit()
        self.db.refresh(row)
        return row

    def _expire_if_needed(self, row: IEANEvidenceRequest) -> bool:
        if row.status in {
            RequestStatus.CANCELLED.value,
            RequestStatus.REVOKED.value,
            RequestStatus.EXPIRED.value,
            RequestStatus.REGISTERED.value,
            RequestStatus.FAILED.value,
        }:
            return False
        now = datetime.now(timezone.utc)
        if row.expires_at and row.expires_at <= now:
            if row.status in {
                RequestStatus.ISSUED.value,
                RequestStatus.ACCEPTED.value,
            }:
                self.lifecycle.transition_request(row.status, RequestStatus.EXPIRED)
            row.status = RequestStatus.EXPIRED.value
            row.updated_at = now
            row.revision += 1
            return True
        return False
