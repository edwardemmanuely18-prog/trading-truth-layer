from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Mapping

from sqlalchemy.orm import Session

from app.models.claim_governance import UCSClaimGovernanceRecord

from .audit_service import UCSSAuditService


class ClaimGovernanceError(ValueError):
    """Raised when a V2 claim-governance command is invalid."""


class ClaimGovernanceService:
    """
    Canonical V2 producer for claim review, dispute, challenge, approval and
    audit history.

    This service owns governance-record persistence and deterministic workflow
    validation. Exact repeated submissions are idempotent at the canonical
    record-hash boundary. It does not calculate TVS component scores. TVS
    consumes the structured governance state and remains the sole scoring
    authority.
    """

    AUDIT = "AUDIT"
    REVIEW = "REVIEW"
    DISPUTE = "DISPUTE"
    CHALLENGE = "CHALLENGE"
    APPROVAL = "APPROVAL"

    REVIEW_STATUSES = {
        "PENDING",
        "APPROVED",
        "VERIFIED",
        "ACCEPTED",
        "POSITIVE",
        "NEUTRAL",
        "NEGATIVE",
        "REJECTED",
        "REVOKED",
    }
    DISPUTE_STATUSES = {
        "OPEN",
        "UNDER_REVIEW",
        "RESOLVED",
        "REJECTED",
        "WITHDRAWN",
    }
    CHALLENGE_STATUSES = {
        "OPEN",
        "UNDER_REVIEW",
        "RESOLVED",
        "REJECTED",
        "WITHDRAWN",
    }
    APPROVAL_STATUSES = {
        "PENDING",
        "APPROVED",
        "REJECTED",
        "REVOKED",
    }

    REVIEW_ASSESSMENTS = {
        "SUPPORTS_CLAIM",
        "PARTIALLY_SUPPORTS_CLAIM",
        "INCONCLUSIVE",
        "PARTIALLY_CONTRADICTS_CLAIM",
        "CONTRADICTS_CLAIM",
    }

    REVIEW_ASSESSMENT_TO_STATUS = {
        "SUPPORTS_CLAIM": "POSITIVE",
        "PARTIALLY_SUPPORTS_CLAIM": "POSITIVE",
        "INCONCLUSIVE": "NEUTRAL",
        "PARTIALLY_CONTRADICTS_CLAIM": "NEGATIVE",
        "CONTRADICTS_CLAIM": "NEGATIVE",
    }

    TERMINAL_STATUSES = {
        "RESOLVED",
        "REJECTED",
        "WITHDRAWN",
        "APPROVED",
        "REVOKED",
    }

    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def _payload(payload: Mapping[str, Any] | None) -> dict[str, Any]:
        return dict(payload or {})

    @staticmethod
    def _serialize(
        row: UCSClaimGovernanceRecord,
    ) -> dict[str, Any]:
        try:
            payload = json.loads(
                row.payload_json or "{}",
            )
        except json.JSONDecodeError:
            payload = {}

        return {
            "id": row.id,
            "workspace_id": row.workspace_id,
            "claim_id": row.claim_id,
            "version_number": row.version_number,
            "record_type": row.record_type,
            "status": row.status,
            "actor_id": row.actor_id,
            "title": row.title,
            "summary": row.summary,
            "reason": row.reason,
            "outcome": row.outcome,
            "parent_record_id": row.parent_record_id,
            "payload": payload,
            "record_hash": row.record_hash,
            "created_at": (
                row.created_at.isoformat()
                if row.created_at
                else None
            ),
            "updated_at": (
                row.updated_at.isoformat()
                if row.updated_at
                else None
            ),
            "resolved_at": (
                row.resolved_at.isoformat()
                if row.resolved_at
                else None
            ),
        }

    @staticmethod
    def _now() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _normalized_review_assessment(
        value: Any,
    ) -> str | None:
        if value is None:
            return None

        token = str(value).strip().upper()
        token = token.replace("-", "_").replace(" ", "_")

        aliases = {
            "SUPPORTS": "SUPPORTS_CLAIM",
            "PARTIALLY_SUPPORTS": "PARTIALLY_SUPPORTS_CLAIM",
            "INCONCLUSIVE": "INCONCLUSIVE",
            "PARTIALLY_CONTRADICTS": (
                "PARTIALLY_CONTRADICTS_CLAIM"
            ),
            "CONTRADICTS": "CONTRADICTS_CLAIM",
        }

        return aliases.get(
            token,
            token,
        )

    @classmethod
    def _prepare_review_payload(
        cls,
        payload: Mapping[str, Any] | None,
        status: str,
    ) -> tuple[dict[str, Any], str]:
        prepared = cls._payload(payload)
        review = prepared.get("review")

        if not isinstance(review, Mapping):
            # Preserve legacy records which only expose status.
            return prepared, status

        review_payload = dict(review)
        assessment = cls._normalized_review_assessment(
            review_payload.get("assessment")
        )

        if assessment is None:
            raise ClaimGovernanceError(
                "Structured reviews require an explicit assessment."
            )

        if assessment not in cls.REVIEW_ASSESSMENTS:
            raise ClaimGovernanceError(
                f"Unsupported review assessment: {assessment}"
            )

        confidence = review_payload.get("confidence")
        if confidence is None:
            raise ClaimGovernanceError(
                "Structured reviews require an explicit confidence "
                "between 0 and 100."
            )

        try:
            confidence_value = float(confidence)
        except (TypeError, ValueError) as exc:
            raise ClaimGovernanceError(
                "Review confidence must be numeric."
            ) from exc

        if not 0.0 <= confidence_value <= 100.0:
            raise ClaimGovernanceError(
                "Review confidence must be between 0 and 100."
            )

        reviewer = review_payload.get("reviewer")
        reviewer = (
            dict(reviewer)
            if isinstance(reviewer, Mapping)
            else {}
        )

        reviewer_name = str(
            reviewer.get("name") or ""
        ).strip()
        reviewer_title = str(
            reviewer.get("title") or ""
        ).strip()

        if not reviewer_name:
            raise ClaimGovernanceError(
                "Reviewer name is required."
            )

        if not reviewer_title:
            raise ClaimGovernanceError(
                "Reviewer professional title is required."
            )

        reviewer["name"] = reviewer_name
        reviewer["title"] = reviewer_title

        if reviewer.get("organization"):
            reviewer["organization"] = str(
                reviewer["organization"]
            ).strip()

        if reviewer.get("type"):
            reviewer["type"] = str(
                reviewer["type"]
            ).strip().upper()

        if reviewer.get("independence_status"):
            reviewer["independence_status"] = str(
                reviewer["independence_status"]
            ).strip().upper()

        prepared["review"] = {
            **review_payload,
            "assessment": assessment,
            "confidence": round(
                confidence_value,
                4,
            ),
            "reviewer": reviewer,
        }

        derived_status = cls.REVIEW_ASSESSMENT_TO_STATUS[
            assessment
        ]

        return prepared, derived_status

    def _create_record(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        record_type: str,
        status: str,
        actor_id: str | None,
        title: str | None,
        summary: str,
        reason: str | None,
        outcome: str | None,
        payload: Mapping[str, Any] | None,
        parent_record_id: int | None = None,
    ) -> dict[str, Any]:
        p = self._payload(payload)

        record_hash = UCSClaimGovernanceRecord.compute_hash(
            record_type=record_type,
            status=status,
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            actor_id=actor_id,
            title=title,
            summary=summary,
            reason=reason,
            outcome=outcome,
            parent_record_id=parent_record_id,
            payload=p,
        )

        # V2 governance submissions are idempotent for an exact canonical
        # event fingerprint. A browser retry/double-submit must not create a
        # second governance event with the same semantic content.
        existing = (
            self.db.query(UCSClaimGovernanceRecord)
            .filter(
                UCSClaimGovernanceRecord.workspace_id == workspace_id,
                UCSClaimGovernanceRecord.claim_id == claim_id,
                UCSClaimGovernanceRecord.version_number == version_number,
                UCSClaimGovernanceRecord.record_type == record_type,
                UCSClaimGovernanceRecord.record_hash == record_hash,
            )
            .order_by(
                UCSClaimGovernanceRecord.id.asc(),
            )
            .first()
        )

        if existing is not None:
            return self._serialize(existing)

        now = self._now()

        row = UCSClaimGovernanceRecord(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            record_type=record_type,
            status=status,
            actor_id=actor_id,
            title=title,
            summary=summary,
            reason=reason,
            outcome=outcome,
            parent_record_id=parent_record_id,
            payload_json=json.dumps(
                p,
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            ),
            record_hash=record_hash,
            resolved_at=(
                now
                if status in self.TERMINAL_STATUSES
                else None
            ),
        )

        self.db.add(row)
        self.db.flush()

        return self._serialize(row)

    def record_audit(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        actor_id: str | None,
        event_type: str,
        summary: str,
        reason: str | None = None,
        payload: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        audit_payload = {
            "event_type": event_type,
            **self._payload(payload),
        }

        record = self._create_record(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            record_type=self.AUDIT,
            status="RECORDED",
            actor_id=actor_id,
            title=event_type,
            summary=summary,
            reason=reason,
            outcome=None,
            payload=audit_payload,
        )

        governance_record_id = audit_payload.get("record_id")
        governance_record_type = audit_payload.get("record_type")

        UCSSAuditService(self.db).record_event(
            event_category="GOVERNANCE",
            event_type=event_type,
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            entity_type=(
                "ucs_claim_governance"
                if governance_record_id is not None
                else "ucs_claim"
            ),
            entity_id=(
                governance_record_id
                if governance_record_id is not None
                else claim_id
            ),
            actor_id=actor_id,
            actor_type="USER" if actor_id else None,
            reason=reason,
            summary=summary,
            source_system="TTL_UCS_V2",
            source_event_id=f"governance_audit:{record['id']}",
            metadata={
                **audit_payload,
                "governance_audit_record_id": record["id"],
                "governance_record_type": governance_record_type,
            },
            commit=False,
        )

        return record

    @classmethod
    def _prepare_actor_identity_payload(
        cls,
        payload: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        """Validate and preserve declared professional identity.

        Authenticated ``actor_id`` remains the system identity. The declared
        identity is required for user-created governance workflow records so
        the history has an explicit professional attribution.
        """
        prepared = cls._payload(payload)
        raw_identity = prepared.get("actor_identity")

        if not isinstance(raw_identity, Mapping):
            raise ClaimGovernanceError(
                "Governance records require the actor's name and professional title."
            )

        identity = dict(raw_identity)
        name = str(identity.get("name") or "").strip()
        title = str(identity.get("title") or "").strip()

        if not name:
            raise ClaimGovernanceError(
                "Governance actor name is required."
            )

        if not title:
            raise ClaimGovernanceError(
                "Governance actor professional title is required."
            )

        identity["name"] = name
        identity["title"] = title

        if identity.get("organization"):
            identity["organization"] = str(identity["organization"]).strip()

        prepared["actor_identity"] = identity
        return prepared

    @staticmethod
    def _resolution_metadata(record_type: str, status: str) -> dict[str, Any] | None:
        """Describe future adjudication ownership without creating an IIS dependency."""
        normalized = str(status).strip().upper()
        if record_type not in {ClaimGovernanceService.DISPUTE, ClaimGovernanceService.CHALLENGE}:
            return None
        if normalized not in {"OPEN", "UNDER_REVIEW", "OPENED", "ACTIVE", "PENDING"}:
            return None
        return {
            "resolution_owner": "INVESTIGATION_CENTER",
            "resolution_state": "AWAITING_INVESTIGATION",
            "note": (
                "Governance records the active issue; canonical adjudication and "
                "resolution are owned by the future Investigation Center."
            ),
        }

    def _create_workflow(
        self,
        *,
        record_type: str,
        allowed_lifecycles: set[str] | None,
        lifecycle: str,
        status: str,
        payload: Mapping[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        lifecycle = str(
            lifecycle
        ).strip().upper()

        if lifecycle not in {
            "DRAFT",
            "VERIFIED",
            "PUBLISHED",
            "LOCKED",
        }:
            raise ClaimGovernanceError(
                "Unsupported canonical claim lifecycle: "
                f"{lifecycle}"
            )

        if (
            allowed_lifecycles is not None
            and lifecycle not in allowed_lifecycles
        ):
            raise ClaimGovernanceError(
                f"{record_type.title()} records may only be submitted "
                f"for {', '.join(sorted(allowed_lifecycles))} claims."
            )

        normalized = str(
            status
        ).strip().upper()

        prepared_payload = self._prepare_actor_identity_payload(payload)

        if record_type == self.REVIEW:
            prepared_payload, normalized = (
                self._prepare_review_payload(
                    prepared_payload,
                    normalized,
                )
            )
        else:
            resolution_metadata = self._resolution_metadata(
                record_type,
                normalized,
            )
            if resolution_metadata is not None:
                prepared_payload["resolution"] = resolution_metadata

        allowed = {
            self.REVIEW: self.REVIEW_STATUSES,
            self.DISPUTE: self.DISPUTE_STATUSES,
            self.CHALLENGE: self.CHALLENGE_STATUSES,
            self.APPROVAL: self.APPROVAL_STATUSES,
        }[record_type]

        if normalized not in allowed:
            raise ClaimGovernanceError(
                f"Unsupported {record_type.lower()} status: "
                f"{status}"
            )

        record = self._create_record(
            record_type=record_type,
            status=normalized,
            payload=prepared_payload,
            **kwargs,
        )

        self.record_audit(
            workspace_id=kwargs["workspace_id"],
            claim_id=kwargs["claim_id"],
            version_number=kwargs["version_number"],
            actor_id=kwargs["actor_id"],
            event_type=(
                f"governance_{record_type.lower()}_created"
            ),
            summary=(
                f"{record_type.title()} record "
                f"{record['id']} created."
            ),
            payload={
                "record_id": record["id"],
                "record_type": record_type,
                "status": normalized,
            },
        )

        return record

    def create_review(
        self,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return self._create_workflow(
            record_type=self.REVIEW,
            allowed_lifecycles={
                "VERIFIED",
                "PUBLISHED",
                "LOCKED",
            },
            **kwargs,
        )

    def create_dispute(
        self,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return self._create_workflow(
            record_type=self.DISPUTE,
            allowed_lifecycles={
                "VERIFIED",
                "PUBLISHED",
                "LOCKED",
            },
            **kwargs,
        )

    def create_challenge(
        self,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return self._create_workflow(
            record_type=self.CHALLENGE,
            allowed_lifecycles={
                "VERIFIED",
                "PUBLISHED",
                "LOCKED",
            },
            **kwargs,
        )

    def create_approval(
        self,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return self._create_workflow(
            record_type=self.APPROVAL,
            allowed_lifecycles=None,
            **kwargs,
        )

    def update_status(
        self,
        *,
        record_id: int,
        workspace_id: int,
        actor_id: str | None,
        status: str,
        outcome: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        row = (
            self.db.query(
                UCSClaimGovernanceRecord
            )
            .filter(
                UCSClaimGovernanceRecord.id == record_id,
                UCSClaimGovernanceRecord.workspace_id == workspace_id,
            )
            .first()
        )

        if row is None:
            raise ClaimGovernanceError(
                "Governance record not found."
            )

        normalized = str(
            status
        ).strip().upper()

        allowed = {
            self.REVIEW: self.REVIEW_STATUSES,
            self.DISPUTE: self.DISPUTE_STATUSES,
            self.CHALLENGE: self.CHALLENGE_STATUSES,
            self.APPROVAL: self.APPROVAL_STATUSES,
            self.AUDIT: {"RECORDED"},
        }[row.record_type]

        if normalized not in allowed:
            raise ClaimGovernanceError(
                f"Unsupported {row.record_type.lower()} status: "
                f"{status}"
            )

        if row.record_type == self.REVIEW:
            try:
                payload = json.loads(
                    row.payload_json or "{}"
                )
            except json.JSONDecodeError:
                payload = {}

            assessment = self._normalized_review_assessment(
                (
                    payload.get("review", {}).get("assessment")
                    if isinstance(
                        payload.get("review"),
                        Mapping,
                    )
                    else None
                )
            )

            if assessment is not None:
                expected_status = (
                    self.REVIEW_ASSESSMENT_TO_STATUS.get(
                        assessment
                    )
                )
                if expected_status != normalized:
                    raise ClaimGovernanceError(
                        "Review status is derived from the "
                        "structured review assessment and cannot "
                        "be changed independently."
                    )

        old_status = row.status
        row.status = normalized

        if outcome is not None:
            row.outcome = outcome

        if reason is not None:
            row.reason = reason

        if normalized in self.TERMINAL_STATUSES:
            row.resolved_at = self._now()
        else:
            row.resolved_at = None

        # Status is part of the canonical hash. Recompute it whenever the
        # persisted governance record changes.
        try:
            payload = json.loads(
                row.payload_json or "{}"
            )
        except json.JSONDecodeError:
            payload = {}

        row.record_hash = UCSClaimGovernanceRecord.compute_hash(
            record_type=row.record_type,
            status=row.status,
            workspace_id=row.workspace_id,
            claim_id=row.claim_id,
            version_number=row.version_number,
            actor_id=row.actor_id,
            title=row.title,
            summary=row.summary,
            reason=row.reason,
            outcome=row.outcome,
            parent_record_id=row.parent_record_id,
            payload=payload,
        )

        self.db.flush()

        result = self._serialize(row)

        audit_record = self.record_audit(
            workspace_id=workspace_id,
            claim_id=row.claim_id,
            version_number=row.version_number,
            actor_id=actor_id,
            event_type="governance_record_status_changed",
            summary=(
                f"Governance record {record_id} changed from "
                f"{old_status} to {normalized}."
            ),
            payload={
                "record_id": record_id,
                "record_type": row.record_type,
                "old_status": old_status,
                "new_status": normalized,
            },
        )
        # Internal route handoff; the API handler removes this field before response.
        result["_notification_audit_source_event_id"] = f"governance_audit:{int(audit_record['id'])}"

        return result

    def list_history(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> dict[str, Any]:
        rows = (
            self.db.query(
                UCSClaimGovernanceRecord
            )
            .filter(
                UCSClaimGovernanceRecord.workspace_id == workspace_id,
                UCSClaimGovernanceRecord.claim_id == claim_id,
                UCSClaimGovernanceRecord.version_number == version_number,
            )
            .order_by(
                UCSClaimGovernanceRecord.created_at.asc(),
                UCSClaimGovernanceRecord.id.asc(),
            )
            .all()
        )

        grouped = {
            self.AUDIT: [],
            self.REVIEW: [],
            self.DISPUTE: [],
            self.CHALLENGE: [],
            self.APPROVAL: [],
        }

        for row in rows:
            grouped.setdefault(
                row.record_type,
                [],
            ).append(
                self._serialize(row)
            )

        return {
            "materialization_status": (
                "MATERIALIZED"
                if rows
                else "MATERIALIZED_EMPTY"
            ),
            "audit_timeline": grouped[self.AUDIT],
            "reviews": grouped[self.REVIEW],
            "disputes": grouped[self.DISPUTE],
            "challenges": grouped[self.CHALLENGE],
            "approvals": grouped[self.APPROVAL],
            "record_count": len(rows),
            "generated_at": self._now().isoformat(),
        }

    def build_tvs_context(
        self,
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> dict[str, Any]:
        """
        Project persisted governance history into the exact TVS context
        boundaries consumed by Governance, Independent Review and Dispute
        Resolution.

        TVS scoring is not performed here.
        """
        history = self.list_history(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )

        return {
            "review_context": {
                "reviews": history["reviews"],
            },
            "dispute_context": {
                "disputes": history["disputes"],
            },
            "governance_context": {
                "approvals": history["approvals"],
                "audit_events": history["audit_timeline"],
                "challenges": history["challenges"],
            },
            "governance_history": history,
        }


__all__ = [
    "ClaimGovernanceError",
    "ClaimGovernanceService",
]
