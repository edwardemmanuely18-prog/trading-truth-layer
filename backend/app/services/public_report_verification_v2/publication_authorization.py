"""Domain authorization contract and guarded V2 report publication pipeline.

The registry is not a publication authority. A source-domain verifier must
resolve an immutable approval decision and compare it to the exact report
projection and AIV2 artifact identity before this module appends PUBLISHED.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Callable, Mapping
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.services.artifact_integrity_v2.canonical import canonical_json_sha256

from .service import publish_public_report_v2, register_public_report_v2
from .source_adapters import ReportSourceAssessment
from .verification_urls import build_public_report_verification_url


class PublicReportAuthorizationError(RuntimeError):
    """The source-domain publication decision is missing, stale or inconsistent."""


class PublicReportAuthorizationDecision(BaseModel):
    """Strict payload resolved from a source-domain immutable authorization ledger."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    decision_ref: str = Field(min_length=1, max_length=160)
    report_id: str
    decision_status: str
    source_domain: str = Field(min_length=1, max_length=96)
    source_type: str = Field(min_length=2, max_length=96)
    source_reference: str = Field(min_length=1, max_length=256)
    source_version: str = Field(min_length=1, max_length=128)
    artifact_id: UUID
    artifact_version: int = Field(strict=True, ge=1)
    manifest_sha256: str
    source_classification: str
    report_type: str = Field(min_length=2, max_length=64)
    report_title: str = Field(min_length=1, max_length=240)
    public_summary: str = Field(min_length=1, max_length=4000)
    disclosure_mode: str
    report_version: int = Field(default=1, strict=True, ge=1)
    report_series_id: UUID
    projection_sha256: str
    decision_sha256: str
    approval_ledger_sha256: str
    authorized_by_user_id: int = Field(strict=True, ge=1)
    approved_at: datetime

    @field_validator("report_id")
    @classmethod
    def _report_id_v2_only(cls, value: str) -> str:
        from .contracts import validate_public_report_id

        return validate_public_report_id(value)

    @field_validator("decision_status")
    @classmethod
    def _approved_only(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized != "APPROVED":
            raise ValueError("only an APPROVED source-domain decision can authorize public report publication")
        return normalized

    @field_validator("source_domain", "source_type", "report_type")
    @classmethod
    def _normalize_domain_identifiers(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,95}", normalized):
            raise ValueError("source and report types must be bounded uppercase identifiers")
        return normalized

    @field_validator("manifest_sha256", "projection_sha256", "decision_sha256", "approval_ledger_sha256")
    @classmethod
    def _sha256_only(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", normalized):
            raise ValueError("authorization fingerprints must be SHA-256 hex digests")
        return normalized

    @field_validator("source_classification")
    @classmethod
    def _source_classification_supported(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in {"INTERNAL", "CONFIDENTIAL", "RESTRICTED"}:
            raise ValueError("source_classification is not a supported AIV2 classification")
        return normalized

    @field_validator("decision_ref", "source_reference", "source_version", "report_title", "public_summary")
    @classmethod
    def _trim_bounded_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("authorization text fields must not be blank")
        return normalized

    @field_validator("disclosure_mode")
    @classmethod
    def _disclosure_mode_supported(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in {"SUMMARY_ONLY", "REDACTED_SUMMARY"}:
            raise ValueError("unsupported public report disclosure mode")
        return normalized

    @field_validator("report_series_id")
    @classmethod
    def _report_series_uuid4(cls, value: UUID) -> UUID:
        if value.version != 4:
            raise ValueError("report_series_id must be a UUIDv4")
        return value

    @field_validator("approved_at")
    @classmethod
    def _timestamp_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("approved_at must be timezone-aware")
        return value


def public_report_projection_sha256(decision: PublicReportAuthorizationDecision) -> str:
    """Hash only the exact public projection and the AIV2 source binding."""
    return canonical_json_sha256({
        "schema_id": "ttl.public-report-verification-v2.approved-projection",
        "schema_version": 2,
        "source_domain": decision.source_domain,
        "source_type": decision.source_type,
        "source_reference": decision.source_reference,
        "source_version": decision.source_version,
        "artifact_id": str(decision.artifact_id),
        "artifact_version": decision.artifact_version,
        "manifest_sha256": decision.manifest_sha256,
        "source_classification": decision.source_classification,
        "public_report_id": decision.report_id,
        "report_type": decision.report_type,
        "report_title": decision.report_title.strip(),
        "report_version": decision.report_version,
        "report_series_id": str(decision.report_series_id) if decision.report_series_id else None,
        "public_summary": decision.public_summary.strip(),
        "disclosure_mode": decision.disclosure_mode,
    })


def public_report_decision_sha256(decision: PublicReportAuthorizationDecision) -> str:
    """Hash the immutable approval decision envelope, excluding its own digest."""
    return canonical_json_sha256({
        "schema_id": "ttl.public-report-verification-v2.authorization-decision",
        "schema_version": 2,
        "decision_ref": decision.decision_ref,
        "report_id": decision.report_id,
        "decision_status": decision.decision_status,
        "authorized_by_user_id": decision.authorized_by_user_id,
        "approved_at": decision.approved_at.isoformat(),
        "projection_sha256": decision.projection_sha256,
        "approval_ledger_sha256": decision.approval_ledger_sha256,
        "source_domain": decision.source_domain,
        "source_type": decision.source_type,
        "source_reference": decision.source_reference,
        "source_version": decision.source_version,
        "artifact_id": str(decision.artifact_id),
        "artifact_version": decision.artifact_version,
        "manifest_sha256": decision.manifest_sha256,
        "source_classification": decision.source_classification,
    })


def validate_decision_binding(
    assessment: ReportSourceAssessment,
    decision: PublicReportAuthorizationDecision,
) -> None:
    """Require exact source/AIV2 identity and an internally consistent projection digest."""
    expected = {
        "source_domain": assessment.source_domain,
        "source_type": assessment.source_type,
        "source_reference": assessment.source_reference,
        "source_version": assessment.source_version,
        "artifact_id": assessment.artifact_id,
        "artifact_version": assessment.artifact_version,
        "manifest_sha256": assessment.manifest_sha256,
        "source_classification": assessment.classification,
    }
    observed = {
        "source_domain": decision.source_domain,
        "source_type": decision.source_type,
        "source_reference": decision.source_reference,
        "source_version": decision.source_version,
        "artifact_id": decision.artifact_id,
        "artifact_version": decision.artifact_version,
        "manifest_sha256": decision.manifest_sha256,
        "source_classification": decision.source_classification,
    }
    if expected != observed:
        raise PublicReportAuthorizationError("The publication decision is not bound to the exact inspected source and AIV2 artifact version.")
    if decision.report_id != assessment.public_report_id:
        raise PublicReportAuthorizationError("The approved RPT2 identity does not match the exact QR locator embedded in the source artifact.")
    if decision.projection_sha256 != public_report_projection_sha256(decision):
        raise PublicReportAuthorizationError("The approved public report projection hash does not match its exact title, summary and source binding.")
    if decision.decision_sha256 != public_report_decision_sha256(decision):
        raise PublicReportAuthorizationError("The immutable source-domain authorization decision hash is invalid.")
    if not assessment.publication_ready:
        blockers = ", ".join(assessment.blockers)
        raise PublicReportAuthorizationError(f"The source adapter has not established publication readiness: {blockers}")


def publish_authorized_public_report_v2(
    session: Session,
    *,
    assessment: ReportSourceAssessment,
    decision: PublicReportAuthorizationDecision,
    workspace_id: int,
    actor_user_id: int,
    decision_verifier: Callable[[Session, PublicReportAuthorizationDecision, int], bool],
    public_origin: str,
    reason: str,
) -> dict[str, Any]:
    """Register and publish one exact report projection under a source decision.

    The caller owns transaction commit/rollback. ``decision_verifier`` must
    read the authoritative source-domain decision (not accept a caller-supplied
    boolean). It is invoked before registration and again at publication.
    """
    if not callable(decision_verifier):
        raise ValueError("decision_verifier is mandatory")
    if workspace_id != assessment.workspace_id:
        raise PermissionError("source assessment workspace does not match publication workspace")
    validate_decision_binding(assessment, decision)
    if decision_verifier(session, decision, actor_user_id) is not True:
        raise PermissionError("The source-domain publication decision could not be independently verified")

    registered = register_public_report_v2(
        session,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        integrity_artifact_id=assessment.artifact_id,
        integrity_artifact_version=assessment.artifact_version,
        report_id=decision.report_id,
        source_classification=assessment.classification,
        report_type=decision.report_type,
        report_title=decision.report_title,
        public_summary=decision.public_summary,
        disclosure_mode=decision.disclosure_mode,
        report_version=decision.report_version,
        report_series_id=decision.report_series_id,
        reason=f"Approved source-domain publication decision {decision.decision_ref}",
    )

    def _verify_against_source(
        current_session: Session,
        row: Mapping[str, Any],
        authorization_ref: str,
        publishing_actor_id: int,
    ) -> bool:
        if authorization_ref != decision.decision_ref or publishing_actor_id != actor_user_id:
            return False
        if (
            str(row.get("source_producer_domain") or "").upper() != assessment.source_domain
            or str(row.get("source_producer_kind") or "").upper() != assessment.source_type
            or str(row.get("source_producer_artifact_ref") or "") != str(assessment.artifact_id)
            or str(row.get("source_producer_version") or "") != "PTL_ARTIFACT_SERVICE/1.0.0"
            or str(row.get("source_artifact_role") or "").upper() != "PTL_INTERNAL_ARTIFACT"
            or str(row.get("integrity_manifest_sha256") or "").strip().lower() != assessment.manifest_sha256
            or str(row.get("source_classification") or "").upper() != decision.source_classification
            or str(row.get("report_title") or "") != decision.report_title
            or str(row.get("public_summary") or "") != decision.public_summary
            or str(row.get("report_type") or "") != decision.report_type
            or int(row.get("report_version") or 0) != decision.report_version
            or str(row.get("report_series_id") or "") != str(decision.report_series_id)
            or str(row.get("disclosure_mode") or "").upper() != decision.disclosure_mode
            or str(row.get("integrity_artifact_id") or "") != str(decision.artifact_id)
            or int(row.get("integrity_artifact_version") or 0) != decision.artifact_version
        ):
            return False
        return decision_verifier(current_session, decision, actor_user_id) is True

    published = publish_public_report_v2(
        session,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        report_id=registered["report_id"],
        publication_authorization_ref=decision.decision_ref,
        publication_authorization_sha256=decision.decision_sha256,
        authorization_verifier=_verify_against_source,
        reason=reason,
    )
    return {
        "report_id": registered["report_id"],
        "report_series_id": registered["report_series_id"],
        "report_version": registered["report_version"],
        "publication_status": published["publication_status"],
        "registration_event_id": registered["registration_event_id"],
        "publication_event_id": published["event_id"],
        "verification_url": build_public_report_verification_url(public_origin, registered["report_id"]),
        "document_access": "NOT_AUTHORIZED",
    }


__all__ = [
    "PublicReportAuthorizationDecision",
    "PublicReportAuthorizationError",
    "publish_authorized_public_report_v2",
    "public_report_decision_sha256",
    "public_report_projection_sha256",
    "validate_decision_binding",
]
