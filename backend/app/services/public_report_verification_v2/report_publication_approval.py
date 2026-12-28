"""Independent PTL report-level publication review for non-claim reports.

This ledger is deliberately separate from PTL subject/profile publication
(`ttl_ptl_publications_v2`) and from the V2 public report registry.  It records
the exact proposed public summary and requires two independent approvals:
1) disclosure review, then 2) publication authorization.

The caller owns the transaction for publish_report_from_approved_review_v2.
Create/decision operations commit their immutable snapshot/event pair together.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import re
from typing import Any, Mapping
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.rls_context import context_values
from app.services.administration_v2.access_catalog import WORKSPACE_OWNER_BASELINE_CODES
from app.services.artifact_integrity_v2.canonical import canonical_json_sha256

from .publication_authorization import (
    PublicReportAuthorizationDecision,
    PublicReportAuthorizationError,
    public_report_decision_sha256,
    public_report_projection_sha256,
    publish_authorized_public_report_v2,
)
from .source_adapters import ReportSourceAssessment


class PTLReportReviewError(RuntimeError):
    """Base error for report-publication review operations."""


class PTLReportReviewNotFound(PTLReportReviewError):
    """The exact review identity was not found in the authorized workspace."""


class PTLReportReviewConflict(PTLReportReviewError):
    """The requested report-review transition conflicts with its immutable state."""


class PTLReportReviewValidationError(ValueError):
    """The request does not satisfy the report-publication review contract."""


_REPORT_TYPE_BY_SOURCE = {
    "ALLOCATOR_DUE_DILIGENCE_REPORT": "ALLOCATOR_DUE_DILIGENCE_REPORT",
    "INVESTIGATION_REPORT_PROJECTION": "IIS_INVESTIGATION_REPORT",
}
_DISCLOSURE_MODES = frozenset({"SUMMARY_ONLY", "REDACTED_SUMMARY"})
_DECISIONS = frozenset({"APPROVED", "REJECTED"})
_STAGES = frozenset({"DISCLOSURE_REVIEW", "PUBLICATION_AUTHORIZATION"})
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_SELECT_REVIEW = text("""
SELECT workspace_id, review_id, public_report_id, source_domain, source_type, source_reference,
       source_version, ptl_artifact_id, ptl_artifact_version,
       integrity_artifact_id, integrity_artifact_version, integrity_manifest_sha256,
       source_classification, report_type, report_title, report_version,
       report_series_id, public_summary, disclosure_mode, projection_sha256,
       submitted_by_user_id, created_at
FROM public.ttl_ptl_report_publication_reviews_v2
WHERE workspace_id=:workspace_id AND review_id=:review_id
LIMIT 2
""")

_SELECT_EVENTS = text("""
SELECT workspace_id, event_id, review_id, event_sequence, event_type,
       approval_stage, decision, reason, actor_user_id,
       previous_event_sha256, event_sha256, created_at
FROM public.ttl_ptl_report_publication_review_events_v2
WHERE workspace_id=:workspace_id AND review_id=:review_id
ORDER BY event_sequence ASC
""")

_SELECT_REVIEW_IDS = text("""
SELECT review_id
FROM public.ttl_ptl_report_publication_reviews_v2
WHERE workspace_id=:workspace_id
ORDER BY created_at DESC, review_id DESC
LIMIT :limit OFFSET :offset
""")

_COUNT_REVIEWS = text("""
SELECT count(*) AS total
FROM public.ttl_ptl_report_publication_reviews_v2
WHERE workspace_id=:workspace_id
""")

_SELECT_REPORT_PUBLICATION_STATE = text("""
SELECT
    EXISTS (
        SELECT 1 FROM public.ttl_public_report_registry_events_v2
        WHERE workspace_id=:workspace_id AND report_id=:public_report_id AND event_type='PUBLISHED'
    ) AS published,
    EXISTS (
        SELECT 1 FROM public.ttl_public_report_registry_events_v2
        WHERE workspace_id=:workspace_id AND report_id=:public_report_id AND event_type='REVOKED'
    ) AS revoked
""")


_SELECT_SERIES_MAX_VERSION = text("""
SELECT GREATEST(
    COALESCE((SELECT MAX(report_version)
              FROM public.ttl_ptl_report_publication_reviews_v2
              WHERE workspace_id=:workspace_id AND report_series_id=:report_series_id), 0),
    COALESCE((SELECT MAX(report_version)
              FROM public.ttl_public_report_registry_v2
              WHERE workspace_id=:workspace_id AND report_series_id=:report_series_id), 0)
) AS max_version
""")

_INSERT_REVIEW = text("""
INSERT INTO public.ttl_ptl_report_publication_reviews_v2 (
    workspace_id, review_id, public_report_id, source_domain, source_type, source_reference,
    source_version, ptl_artifact_id, ptl_artifact_version,
    integrity_artifact_id, integrity_artifact_version, integrity_manifest_sha256,
    source_classification, report_type, report_title, report_version,
    report_series_id, public_summary, disclosure_mode, projection_sha256,
    submitted_by_user_id, created_at
) VALUES (
    :workspace_id, :review_id, :public_report_id, :source_domain, :source_type, :source_reference,
    :source_version, :ptl_artifact_id, :ptl_artifact_version,
    :integrity_artifact_id, :integrity_artifact_version, :integrity_manifest_sha256,
    :source_classification, :report_type, :report_title, :report_version,
    :report_series_id, :public_summary, :disclosure_mode, :projection_sha256,
    :submitted_by_user_id, :created_at
)
""")

_INSERT_EVENT = text("""
INSERT INTO public.ttl_ptl_report_publication_review_events_v2 (
    workspace_id, event_id, review_id, event_sequence, event_type,
    approval_stage, decision, reason, actor_user_id,
    previous_event_sha256, event_sha256, created_at
) VALUES (
    :workspace_id, :event_id, :review_id, :event_sequence, :event_type,
    :approval_stage, :decision, :reason, :actor_user_id,
    :previous_event_sha256, :event_sha256, :created_at
)
""")

_LOCK_REVIEW = text("""
SELECT pg_advisory_xact_lock(
    hashtextextended(
        'ttl.ptl_report_review_v2:' || CAST(:workspace_id AS text) || ':' || CAST(:review_id AS text),
        0
    )
)
""")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _first_row(result: Any, *, label: str) -> Mapping[str, Any] | None:
    rows = result.mappings().all()
    if len(rows) > 1:
        raise PTLReportReviewConflict(f"The {label} identity resolved to multiple rows.")
    return rows[0] if rows else None


def _rows(result: Any) -> list[Mapping[str, Any]]:
    return list(result.mappings().all())


def _require_workspace_owner_assignment(
    assignment: Any | None,
    *,
    workspace_id: int,
    membership_id: int,
    assignment_id: int,
) -> None:
    """Require the active, canonical owner-baseline assignment for final publication."""
    if (
        assignment is None
        or int(getattr(assignment, "id", 0) or 0) != int(assignment_id)
        or int(getattr(assignment, "workspace_id", 0) or 0) != int(workspace_id)
        or int(getattr(assignment, "membership_id", 0) or 0) != int(membership_id)
        or str(getattr(assignment, "status", "") or "").strip().lower() != "active"
        or str(getattr(assignment, "baseline_code", "") or "").strip().lower()
        not in WORKSPACE_OWNER_BASELINE_CODES
    ):
        raise PermissionError(
            "Final PTL report publication is reserved for the designated active Workspace Owner assignment."
        )


def _require_independent_workspace_owner_publisher(
    review: Mapping[str, Any],
    events: list[Mapping[str, Any]],
    *,
    actor_user_id: int,
) -> None:
    """Keep the final Workspace Owner publisher independent from all prior actors."""
    if len(events) != 3 or _status_from_events(events) != "APPROVED_FOR_PUBLICATION":
        raise PTLReportReviewConflict(
            "Both independent report-publication approval stages must be APPROVED before publishing."
        )
    prior_actor_ids = {
        int(review["submitted_by_user_id"]),
        int(events[1]["actor_user_id"]),
        int(events[2]["actor_user_id"]),
    }
    if len(prior_actor_ids) != 3:
        raise PTLReportReviewConflict(
            "The submission, disclosure review and publication authorization must have three distinct actors."
        )
    if int(actor_user_id) in prior_actor_ids:
        raise PermissionError(
            "The Workspace Owner publisher must be different from the report submitter, disclosure reviewer and publication authorizer."
        )


def _validate_workspace_actor(session: Session, *, workspace_id: int, actor_user_id: int) -> None:
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id < 1:
        raise PTLReportReviewValidationError("workspace_id must be a positive integer")
    if isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int) or actor_user_id < 1:
        raise PTLReportReviewValidationError("actor_user_id must be a positive integer")
    scope = context_values(session)
    if scope.get("workspace_id") != str(workspace_id) or scope.get("user_id") != str(actor_user_id):
        raise PermissionError("A verified matching human user/workspace RLS context is required")
    if scope.get("api_client_id"):
        raise PermissionError("Report-publication approvals require an authenticated human actor")


def _review_eligible(assessment: ReportSourceAssessment) -> None:
    if assessment.source_domain != "PUBLIC_TRUST_LAYER":
        raise PTLReportReviewValidationError("Only exact PTL non-claim report projections can enter the PTL report review workflow")
    if assessment.source_type not in _REPORT_TYPE_BY_SOURCE:
        raise PTLReportReviewValidationError("This source type is not supported by the PTL report-publication review workflow")
    if assessment.aiv2_verification_status != "VERIFIED" or not _SHA256_RE.fullmatch(assessment.manifest_sha256):
        raise PTLReportReviewValidationError("The exact source AIV2 registration must verify before report review")
    if not assessment.review_eligible or assessment.publication_ready:
        raise PTLReportReviewValidationError("The source adapter did not establish an eligible internal report-preview review candidate")


def _projection_digest(
    *, assessment: ReportSourceAssessment, report_type: str, report_title: str,
    report_version: int, report_series_id: UUID, public_summary: str, disclosure_mode: str,
) -> str:
    return canonical_json_sha256({
        "schema_id": "ttl.public-report-verification-v2.approved-projection",
        "schema_version": 2,
        "source_domain": assessment.source_domain,
        "source_type": assessment.source_type,
        "source_reference": assessment.source_reference,
        "source_version": assessment.source_version,
        "public_report_id": assessment.public_report_id,
        "artifact_id": str(assessment.artifact_id),
        "artifact_version": assessment.artifact_version,
        "manifest_sha256": assessment.manifest_sha256.lower(),
        "source_classification": assessment.classification.upper(),
        "report_type": report_type,
        "report_title": report_title,
        "report_version": report_version,
        "report_series_id": str(report_series_id),
        "public_summary": public_summary,
        "disclosure_mode": disclosure_mode,
    })


def _event_digest(
    *, workspace_id: int, event_id: UUID, review_id: UUID, event_sequence: int,
    event_type: str, approval_stage: str | None, decision: str | None,
    reason: str, actor_user_id: int, previous_event_sha256: str | None,
    created_at: datetime,
) -> str:
    return canonical_json_sha256({
        "schema_id": "ttl.ptl-report-publication-review-event-v2",
        "schema_version": 1,
        "workspace_id": workspace_id,
        "event_id": str(event_id),
        "review_id": str(review_id),
        "event_sequence": event_sequence,
        "event_type": event_type,
        "approval_stage": approval_stage,
        "decision": decision,
        "reason": reason,
        "actor_user_id": actor_user_id,
        "previous_event_sha256": previous_event_sha256,
        "created_at": created_at,
    })


def _verify_event_chain(review: Mapping[str, Any], events: list[Mapping[str, Any]]) -> bool:
    previous_hash: str | None = None
    expected_sequence = 1
    submitter = int(review["submitted_by_user_id"])
    prior_stage1_actor: int | None = None
    prior_stage1_decision: str | None = None
    for event in events:
        if (
            int(event["workspace_id"]) != int(review["workspace_id"])
            or UUID(str(event["review_id"])) != UUID(str(review["review_id"]))
        ):
            return False
        event_id = UUID(str(event["event_id"]))
        created_at = event["created_at"]
        if isinstance(created_at, str):
            created_at = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            return False
        sequence = int(event["event_sequence"])
        event_type = str(event["event_type"])
        stage = str(event["approval_stage"]) if event["approval_stage"] is not None else None
        decision = str(event["decision"]) if event["decision"] is not None else None
        actor = int(event["actor_user_id"])
        reason = str(event["reason"])
        if sequence != expected_sequence or event.get("previous_event_sha256") != previous_hash:
            return False
        if sequence == 1:
            if event_type != "SUBMITTED" or actor != submitter or stage is not None or decision is not None:
                return False
        elif sequence == 2:
            if event_type != "DECISION_RECORDED" or stage != "DISCLOSURE_REVIEW" or decision not in _DECISIONS or actor == submitter:
                return False
            prior_stage1_actor = actor
            prior_stage1_decision = decision
        elif sequence == 3:
            if (event_type != "DECISION_RECORDED" or stage != "PUBLICATION_AUTHORIZATION"
                    or decision not in _DECISIONS or actor == submitter
                    or actor == prior_stage1_actor or prior_stage1_decision != "APPROVED"):
                return False
        else:
            return False
        expected_hash = _event_digest(
            workspace_id=int(event["workspace_id"]), event_id=event_id,
            review_id=UUID(str(event["review_id"])), event_sequence=sequence,
            event_type=event_type, approval_stage=stage, decision=decision,
            reason=reason, actor_user_id=actor,
            previous_event_sha256=event.get("previous_event_sha256"), created_at=created_at,
        )
        observed_hash = str(event["event_sha256"]).strip().lower()
        if expected_hash != observed_hash:
            return False
        previous_hash = observed_hash
        expected_sequence += 1
    return bool(events) and expected_sequence == len(events) + 1


def _load_review(session: Session, *, workspace_id: int, review_id: UUID) -> tuple[Mapping[str, Any], list[Mapping[str, Any]]]:
    row = _first_row(session.execute(_SELECT_REVIEW, {"workspace_id": workspace_id, "review_id": review_id}), label="PTL report review")
    if row is None:
        raise PTLReportReviewNotFound("PTL report-publication review was not found in this workspace")
    events = _rows(session.execute(_SELECT_EVENTS, {"workspace_id": workspace_id, "review_id": review_id}))
    if not _verify_event_chain(row, events):
        raise PTLReportReviewConflict("The PTL report-publication review event chain did not verify")
    return row, events


def _append_event(
    session: Session, *, workspace_id: int, review_id: UUID, event_type: str,
    approval_stage: str | None, decision: str | None, reason: str,
    actor_user_id: int,
) -> Mapping[str, Any]:
    session.execute(_LOCK_REVIEW, {"workspace_id": workspace_id, "review_id": review_id})
    parent = _first_row(
        session.execute(_SELECT_REVIEW, {"workspace_id": workspace_id, "review_id": review_id}),
        label="PTL report review",
    )
    if parent is None:
        raise PTLReportReviewNotFound("PTL report-publication review was not found in this workspace")
    events = _rows(session.execute(_SELECT_EVENTS, {"workspace_id": workspace_id, "review_id": review_id}))
    if events and not _verify_event_chain(parent, events):
        raise PTLReportReviewConflict("The PTL report-publication review event chain did not verify")
    event_sequence = len(events) + 1
    previous_hash = str(events[-1]["event_sha256"]).lower() if events else None
    event_id = uuid4()
    created_at = _utcnow()
    digest = _event_digest(
        workspace_id=workspace_id, event_id=event_id, review_id=review_id,
        event_sequence=event_sequence, event_type=event_type,
        approval_stage=approval_stage, decision=decision, reason=reason,
        actor_user_id=actor_user_id, previous_event_sha256=previous_hash,
        created_at=created_at,
    )
    session.execute(_INSERT_EVENT, {
        "workspace_id": workspace_id, "event_id": event_id,
        "review_id": review_id, "event_sequence": event_sequence,
        "event_type": event_type, "approval_stage": approval_stage,
        "decision": decision, "reason": reason,
        "actor_user_id": actor_user_id,
        "previous_event_sha256": previous_hash,
        "event_sha256": digest, "created_at": created_at,
    })
    return {
        "workspace_id": workspace_id, "event_id": event_id, "review_id": review_id,
        "event_sequence": event_sequence, "event_type": event_type,
        "approval_stage": approval_stage, "decision": decision,
        "reason": reason, "actor_user_id": actor_user_id,
        "previous_event_sha256": previous_hash, "event_sha256": digest,
        "created_at": created_at,
    }


def create_report_publication_review_v2(
    session: Session,
    *, assessment: ReportSourceAssessment,
    workspace_id: int, actor_user_id: int,
    ptl_artifact_id: UUID | str, ptl_artifact_version: int,
    report_title: str, public_summary: str, disclosure_mode: str,
    report_series_id: UUID | str | None = None, report_version: int = 1,
) -> dict[str, Any]:
    """Submit an immutable public-summary proposal for independent PTL review."""
    _validate_workspace_actor(session, workspace_id=workspace_id, actor_user_id=actor_user_id)
    _review_eligible(assessment)
    if assessment.workspace_id != workspace_id:
        raise PermissionError("The inspected report source belongs to another workspace")
    try:
        ptl_id = UUID(str(ptl_artifact_id))
        series_id = UUID(str(report_series_id)) if report_series_id is not None else uuid4()
    except (TypeError, ValueError) as exc:
        raise PTLReportReviewValidationError("The PTL artifact or report-series identity is invalid") from exc
    if series_id.version != 4:
        raise PTLReportReviewValidationError("report_series_id must be a UUIDv4")
    if isinstance(ptl_artifact_version, bool) or not isinstance(ptl_artifact_version, int) or ptl_artifact_version < 1:
        raise PTLReportReviewValidationError("ptl_artifact_version must be a positive integer")
    if isinstance(report_version, bool) or not isinstance(report_version, int) or report_version < 1:
        raise PTLReportReviewValidationError("report_version must be a positive integer")
    title = str(report_title or "").strip()
    summary = str(public_summary or "").strip()
    mode = str(disclosure_mode or "").strip().upper()
    if not title or len(title) > 240:
        raise PTLReportReviewValidationError("report_title must contain 1-240 characters")
    if not summary or len(summary) > 4000:
        raise PTLReportReviewValidationError("public_summary must contain 1-4000 characters")
    if mode not in _DISCLOSURE_MODES:
        raise PTLReportReviewValidationError("disclosure_mode must be SUMMARY_ONLY or REDACTED_SUMMARY")
    if assessment.classification.strip().upper() in {"CONFIDENTIAL", "RESTRICTED"} and mode != "REDACTED_SUMMARY":
        raise PTLReportReviewValidationError(
            "CONFIDENTIAL and RESTRICTED source artifacts require REDACTED_SUMMARY disclosure review"
        )
    if "\x00" in title or "\x00" in summary:
        raise PTLReportReviewValidationError("report title and public summary cannot contain NUL characters")
    report_type = _REPORT_TYPE_BY_SOURCE[assessment.source_type]
    if assessment.source_type == "ALLOCATOR_DUE_DILIGENCE_REPORT":
        expected_source_ref = f"PTL_ARTIFACT:{ptl_id}"
        expected_source_version = str(ptl_artifact_version)
    else:
        expected_source_ref = assessment.source_reference
        expected_source_version = assessment.source_version
        if not expected_source_ref.startswith("PTL_IIS_HANDOFF:IIS-RPT-DIST-"):
            raise PTLReportReviewValidationError("The IIS report assessment lacks its exact accepted PTL handoff identity")
    if assessment.source_reference != expected_source_ref or assessment.source_version != expected_source_version:
        raise PTLReportReviewValidationError("The report source reference/version does not match the freshly inspected PTL artifact or IIS handoff")

    max_result = session.execute(_SELECT_SERIES_MAX_VERSION, {
        "workspace_id": workspace_id, "report_series_id": series_id,
    })
    max_row = _first_row(max_result, label="report series version")
    max_version = int(max_row["max_version"] if max_row else 0)
    if report_version != max_version + 1:
        raise PTLReportReviewConflict(f"Report version must be the next immutable version ({max_version + 1}) in this series")

    review_id = uuid4()
    created_at = _utcnow()
    projection_hash = _projection_digest(
        assessment=assessment, report_type=report_type, report_title=title,
        report_version=report_version, report_series_id=series_id,
        public_summary=summary, disclosure_mode=mode,
    )
    try:
        session.execute(_INSERT_REVIEW, {
            "workspace_id": workspace_id, "review_id": review_id,
            "public_report_id": assessment.public_report_id,
            "source_domain": assessment.source_domain,
            "source_type": assessment.source_type,
            "source_reference": assessment.source_reference,
            "source_version": assessment.source_version,
            "ptl_artifact_id": ptl_id,
            "ptl_artifact_version": ptl_artifact_version,
            "integrity_artifact_id": assessment.artifact_id,
            "integrity_artifact_version": assessment.artifact_version,
            "integrity_manifest_sha256": assessment.manifest_sha256.lower(),
            "source_classification": assessment.classification.upper(),
            "report_type": report_type, "report_title": title,
            "report_version": report_version, "report_series_id": series_id,
            "public_summary": summary, "disclosure_mode": mode,
            "projection_sha256": projection_hash,
            "submitted_by_user_id": actor_user_id, "created_at": created_at,
        })
        _append_event(
            session, workspace_id=workspace_id, review_id=review_id,
            event_type="SUBMITTED", approval_stage=None, decision=None,
            reason="Submitted for independent PTL report disclosure and publication review",
            actor_user_id=actor_user_id,
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise PTLReportReviewConflict("The report-series version or exact source identity conflicts with an existing review") from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise PTLReportReviewError("The PTL report-publication review could not be persisted") from exc
    except Exception:
        session.rollback()
        raise
    return {
        "review_id": str(review_id), "workspace_id": workspace_id,
        "public_report_id": assessment.public_report_id,
        "report_type": report_type, "report_title": title,
        "report_version": report_version, "report_series_id": str(series_id),
        "projection_sha256": projection_hash,
        "review_status": "PENDING_DISCLOSURE_REVIEW",
        "publication_authorized": False, "public_url_created": False,
    }


def record_report_publication_review_decision_v2(
    session: Session,
    *, workspace_id: int, review_id: UUID | str,
    approval_stage: str, decision: str, reason: str,
    actor_user_id: int,
) -> dict[str, Any]:
    """Record one immutable approval stage with submitter/reviewer separation."""
    _validate_workspace_actor(session, workspace_id=workspace_id, actor_user_id=actor_user_id)
    try:
        parsed_review_id = UUID(str(review_id))
    except (TypeError, ValueError) as exc:
        raise PTLReportReviewValidationError("review_id is invalid") from exc
    stage = str(approval_stage or "").strip().upper()
    result = str(decision or "").strip().upper()
    normalized_reason = str(reason or "").strip()
    if stage not in _STAGES or result not in _DECISIONS:
        raise PTLReportReviewValidationError("approval_stage or decision is unsupported")
    if not normalized_reason or len(normalized_reason) > 1000:
        raise PTLReportReviewValidationError("A decision reason of 1-1000 characters is required")
    try:
        session.execute(_LOCK_REVIEW, {"workspace_id": workspace_id, "review_id": parsed_review_id})
        review, events = _load_review(session, workspace_id=workspace_id, review_id=parsed_review_id)
        if not events or events[0]["event_type"] != "SUBMITTED":
            raise PTLReportReviewConflict("The report review is not in a submitted state")
        if actor_user_id == int(review["submitted_by_user_id"]):
            raise PermissionError("The report-review submitter cannot approve their own report")
        next_sequence = len(events) + 1
        if next_sequence == 2 and stage != "DISCLOSURE_REVIEW":
            raise PTLReportReviewConflict("Disclosure Review must be completed before Publication Authorization")
        if next_sequence == 3:
            prior = events[1]
            if prior.get("approval_stage") != "DISCLOSURE_REVIEW" or prior.get("decision") != "APPROVED":
                raise PTLReportReviewConflict("Publication Authorization requires an approved Disclosure Review")
            if stage != "PUBLICATION_AUTHORIZATION":
                raise PTLReportReviewConflict("Publication Authorization is the only remaining review stage")
            if actor_user_id == int(prior["actor_user_id"]):
                raise PermissionError("The two report-publication approval stages require different reviewers")
        if next_sequence > 3:
            raise PTLReportReviewConflict("The report-publication review has reached a terminal state")
        event = _append_event(
            session, workspace_id=workspace_id, review_id=parsed_review_id,
            event_type="DECISION_RECORDED", approval_stage=stage,
            decision=result, reason=normalized_reason, actor_user_id=actor_user_id,
        )
        session.commit()
    except (PTLReportReviewError, PermissionError, PTLReportReviewValidationError):
        session.rollback()
        raise
    except IntegrityError as exc:
        session.rollback()
        raise PTLReportReviewConflict("An immutable decision already exists for this report-review stage") from exc
    except SQLAlchemyError as exc:
        session.rollback()
        raise PTLReportReviewError("The report-publication decision could not be persisted") from exc
    return {
        "review_id": str(parsed_review_id), "event_id": str(event["event_id"]),
        "event_sequence": int(event["event_sequence"]),
        "approval_stage": stage, "decision": result,
        "actor_user_id": actor_user_id,
        "review_status": _status_from_events(events + [event]),
        "publication_authorized": False,
    }


def _status_from_events(events: list[Mapping[str, Any]]) -> str:
    if not events:
        return "NOT_SUBMITTED"
    if len(events) == 1:
        return "PENDING_DISCLOSURE_REVIEW"
    first = events[1]
    if first.get("decision") == "REJECTED":
        return "REJECTED_AT_DISCLOSURE_REVIEW"
    if len(events) == 2:
        return "PENDING_PUBLICATION_AUTHORIZATION"
    second = events[2]
    if second.get("decision") == "REJECTED":
        return "REJECTED_AT_PUBLICATION_AUTHORIZATION"
    return "APPROVED_FOR_PUBLICATION"


def list_report_publication_reviews_v2(
    session: Session, *, workspace_id: int, actor_user_id: int,
    limit: int = 50, offset: int = 0,
) -> dict[str, Any]:
    """List workspace-scoped reviews and verify every immutable event chain."""
    _validate_workspace_actor(session, workspace_id=workspace_id, actor_user_id=actor_user_id)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise PTLReportReviewValidationError("limit must be an integer between 1 and 100")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise PTLReportReviewValidationError("offset must be a non-negative integer")
    count_row = _first_row(
        session.execute(_COUNT_REVIEWS, {"workspace_id": workspace_id}),
        label="PTL report review count",
    )
    total = int(count_row["total"] if count_row else 0)
    rows = _rows(session.execute(_SELECT_REVIEW_IDS, {
        "workspace_id": workspace_id, "limit": limit, "offset": offset,
    }))
    items = [
        get_report_publication_review_v2(
            session, workspace_id=workspace_id,
            review_id=row["review_id"], actor_user_id=actor_user_id,
        )
        for row in rows
    ]
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


def get_report_publication_review_v2(
    session: Session, *, workspace_id: int, review_id: UUID | str, actor_user_id: int,
) -> dict[str, Any]:
    _validate_workspace_actor(session, workspace_id=workspace_id, actor_user_id=actor_user_id)
    try:
        parsed = UUID(str(review_id))
    except (TypeError, ValueError) as exc:
        raise PTLReportReviewValidationError("review_id is invalid") from exc
    review, events = _load_review(session, workspace_id=workspace_id, review_id=parsed)
    publication_state = _first_row(
        session.execute(_SELECT_REPORT_PUBLICATION_STATE, {
            "workspace_id": workspace_id,
            "public_report_id": str(review["public_report_id"]),
        }),
        label="public report publication state",
    ) or {}
    publication_status = (
        "REVOKED" if publication_state.get("revoked")
        else "PUBLISHED" if publication_state.get("published")
        else "NOT_PUBLISHED"
    )
    return {
        "publication_status": publication_status,
        "review_id": str(review["review_id"]),
        "public_report_id": str(review["public_report_id"]),
        "report_type": review["report_type"],
        "report_title": review["report_title"],
        "report_version": int(review["report_version"]),
        "report_series_id": str(review["report_series_id"]),
        "source_type": review["source_type"],
        "source_reference": review["source_reference"],
        "source_version": review["source_version"],
        "ptl_artifact_id": str(review["ptl_artifact_id"]),
        "ptl_artifact_version": int(review["ptl_artifact_version"]),
        "integrity_artifact_id": str(review["integrity_artifact_id"]),
        "integrity_artifact_version": int(review["integrity_artifact_version"]),
        "integrity_manifest_sha256": review["integrity_manifest_sha256"],
        "source_classification": review["source_classification"],
        "public_summary": review["public_summary"],
        "disclosure_mode": review["disclosure_mode"],
        "projection_sha256": review["projection_sha256"],
        "submitted_by_user_id": int(review["submitted_by_user_id"]),
        "review_status": _status_from_events(events),
        "publication_authorized": _status_from_events(events) == "APPROVED_FOR_PUBLICATION",
        "events": [{
            "event_id": str(e["event_id"]), "event_sequence": int(e["event_sequence"]),
            "event_type": e["event_type"], "approval_stage": e["approval_stage"],
            "decision": e["decision"], "reason": e["reason"],
            "actor_user_id": int(e["actor_user_id"]),
            "event_sha256": e["event_sha256"],
            "created_at": e["created_at"].isoformat() if hasattr(e["created_at"], "isoformat") else str(e["created_at"]),
        } for e in events],
    }


def get_published_report_distribution_binding_v2(
    session: Session, *, workspace_id: int, review_id: UUID | str,
) -> dict[str, Any]:
    """Resolve the immutable report approval ledger and current publication state for a redeemed file grant.

    This deliberately does not require an authenticated workspace actor: it is
    called only after the recipient bearer capability has been atomically
    redeemed and the database has installed that exact grant's workspace RLS
    context. It still verifies the full review event hash chain and the live
    public-report registry state on every download.
    """
    try:
        parsed = UUID(str(review_id))
    except (TypeError, ValueError) as exc:
        raise PTLReportReviewValidationError("review_id is invalid") from exc

    review, events = _load_review(session, workspace_id=workspace_id, review_id=parsed)
    review_status = _status_from_events(events)
    state = _first_row(
        session.execute(_SELECT_REPORT_PUBLICATION_STATE, {
            "workspace_id": workspace_id,
            "public_report_id": str(review["public_report_id"]),
        }),
        label="public report publication state",
    ) or {}

    if (
        review_status != "APPROVED_FOR_PUBLICATION"
        or len(events) != 3
        or state.get("published") is not True
        or state.get("revoked") is True
    ):
        raise PTLReportReviewConflict(
            "The exact report is no longer approved and actively published for recipient distribution."
        )
    if (
        str(review["source_type"]).upper() != "ALLOCATOR_DUE_DILIGENCE_REPORT"
        or str(review["report_type"]).upper() != "ALLOCATOR_DUE_DILIGENCE_REPORT"
    ):
        raise PTLReportReviewConflict(
            "This report source type is not enabled for private allocator PDF distribution."
        )

    return {
        "workspace_id": int(workspace_id),
        "review_id": str(review["review_id"]),
        "public_report_id": str(review["public_report_id"]),
        "report_type": str(review["report_type"]),
        "report_title": str(review["report_title"]),
        "report_version": int(review["report_version"]),
        "source_type": str(review["source_type"]),
        "ptl_artifact_id": str(review["ptl_artifact_id"]),
        "ptl_artifact_version": int(review["ptl_artifact_version"]),
        "integrity_artifact_id": str(review["integrity_artifact_id"]),
        "integrity_artifact_version": int(review["integrity_artifact_version"]),
        "integrity_manifest_sha256": str(review["integrity_manifest_sha256"]).strip().lower(),
        "source_classification": str(review["source_classification"]).strip().upper(),
        "review_status": review_status,
        "publication_status": "PUBLISHED",
        "approval_ledger_sha256": str(events[-1]["event_sha256"]).strip().lower(),
    }


def get_approved_report_authorization_decision_v2(
    session: Session, *, workspace_id: int, review_id: UUID | str,
    actor_user_id: int,
) -> PublicReportAuthorizationDecision:
    """Build the strict Slice 2 authorization contract from the verified PTL ledger."""
    _validate_workspace_actor(session, workspace_id=workspace_id, actor_user_id=actor_user_id)
    parsed = UUID(str(review_id))
    review, events = _load_review(session, workspace_id=workspace_id, review_id=parsed)
    if _status_from_events(events) != "APPROVED_FOR_PUBLICATION" or len(events) != 3:
        raise PTLReportReviewConflict("Both independent report-publication approval stages must be APPROVED")
    _require_independent_workspace_owner_publisher(
        review, events, actor_user_id=actor_user_id,
    )
    final_event = events[2]
    head_hash = str(final_event["event_sha256"]).strip().lower()
    if not _SHA256_RE.fullmatch(head_hash):
        raise PTLReportReviewConflict("The PTL report approval ledger head is malformed")

    decision = PublicReportAuthorizationDecision(
        decision_ref=f"PTL-REPORT-REVIEW:{parsed}",
        decision_status="APPROVED",
        report_id=str(review["public_report_id"]),
        source_domain=str(review["source_domain"]),
        source_type=str(review["source_type"]),
        source_reference=str(review["source_reference"]),
        source_version=str(review["source_version"]),
        artifact_id=UUID(str(review["integrity_artifact_id"])),
        artifact_version=int(review["integrity_artifact_version"]),
        manifest_sha256=str(review["integrity_manifest_sha256"]).strip().lower(),
        source_classification=str(review["source_classification"]).strip().upper(),
        report_type=str(review["report_type"]),
        report_title=str(review["report_title"]),
        public_summary=str(review["public_summary"]),
        disclosure_mode=str(review["disclosure_mode"]),
        report_version=int(review["report_version"]),
        report_series_id=UUID(str(review["report_series_id"])),
        projection_sha256="0" * 64,
        decision_sha256="0" * 64,
        approval_ledger_sha256=head_hash,
        authorized_by_user_id=int(final_event["actor_user_id"]),
        approved_at=final_event["created_at"],
    )
    decision = decision.model_copy(update={"projection_sha256": public_report_projection_sha256(decision)})
    decision = decision.model_copy(update={"decision_sha256": public_report_decision_sha256(decision)})
    if decision.projection_sha256 != str(review["projection_sha256"]).strip().lower():
        raise PTLReportReviewConflict("The report projection changed after its independent approval decisions")
    return decision


def verify_report_publication_decision_v2(
    session: Session, *, workspace_id: int, decision: PublicReportAuthorizationDecision,
    actor_user_id: int,
) -> bool:
    """Re-resolve and re-verify the exact immutable approval chain for publication."""
    prefix = "PTL-REPORT-REVIEW:"
    if not decision.decision_ref.startswith(prefix):
        return False
    try:
        review_id = UUID(decision.decision_ref[len(prefix):])
        current = get_approved_report_authorization_decision_v2(
            session, workspace_id=workspace_id, review_id=review_id,
            actor_user_id=actor_user_id,
        )
    except (ValueError, PTLReportReviewError, PublicReportAuthorizationError):
        return False
    try:
        _validate_workspace_actor(
            session, workspace_id=workspace_id, actor_user_id=actor_user_id,
        )
    except (PermissionError, PTLReportReviewValidationError):
        return False
    return (
        current.model_dump(mode="json") == decision.model_dump(mode="json")
        and decision.decision_sha256 == public_report_decision_sha256(decision)
        and decision.projection_sha256 == public_report_projection_sha256(decision)
    )


def publish_report_from_approved_review_v2(
    session: Session, *, authorization_session: Session | None = None,
    workspace_id: int, actor_user_id: int, review_id: UUID | str,
    assessment: ReportSourceAssessment, public_origin: str, reason: str,
) -> dict[str, Any]:
    """Publish only after independently verifying the two-stage PTL approval chain.

    The assessment must have been freshly re-read by the caller's PTL/IIS source
    adapter and linked to the exact artifact. Only the known governance blockers
    are lifted, and only after the immutable review ledger fully verifies.
    """
    approval_session = authorization_session or session
    decision = get_approved_report_authorization_decision_v2(
        approval_session, workspace_id=workspace_id, review_id=review_id,
        actor_user_id=actor_user_id,
    )
    if not assessment.review_eligible or assessment.publication_ready:
        raise PTLReportReviewValidationError("A freshly inspected, review-eligible source assessment is required")
    if not verify_report_publication_decision_v2(
        approval_session, workspace_id=workspace_id, decision=decision, actor_user_id=actor_user_id,
    ):
        raise PermissionError("The two-stage PTL report approval ledger did not authorize this publishing actor")
    publishable_assessment = replace(assessment, publication_ready=True, blockers=())
    return publish_authorized_public_report_v2(
        session,
        assessment=publishable_assessment,
        decision=decision,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        decision_verifier=lambda _current_session, current_decision, current_actor: verify_report_publication_decision_v2(
            approval_session,
            workspace_id=workspace_id,
            decision=current_decision,
            actor_user_id=current_actor,
        ),
        public_origin=public_origin,
        reason=reason,
    )


__all__ = [
    "PTLReportReviewError",
    "PTLReportReviewNotFound",
    "PTLReportReviewConflict",
    "PTLReportReviewValidationError",
    "create_report_publication_review_v2",
    "record_report_publication_review_decision_v2",
    "get_report_publication_review_v2",
    "get_published_report_distribution_binding_v2",
    "list_report_publication_reviews_v2",
    "get_approved_report_authorization_decision_v2",
    "verify_report_publication_decision_v2",
    "publish_report_from_approved_review_v2",
]
