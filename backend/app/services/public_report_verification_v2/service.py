from __future__ import annotations

import os
import re
from typing import Any, Callable, Mapping
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.services.artifact_integrity_v2.canonical import canonical_json_sha256
from app.services.artifact_integrity_v2.runtime_configuration import PUBLIC_REPORT_VERIFICATION_MODE_ENV
from app.services.artifact_integrity_v2.verification import (
    ArtifactIntegrityVerificationError,
    verify_registered_artifact,
)

from app.core.rls_context import context_values

from .contracts import validate_public_report_id


_PUBLIC_REPORT_MODE_ENV = PUBLIC_REPORT_VERIFICATION_MODE_ENV
_LEGACY_PUBLIC_REPORT_MODE_ENV = "TTL_PUBLIC_REPORT_VERIFICATION_V2_MODE"

_SELECT_PUBLIC_REPORT = text("""
SELECT r.workspace_id, r.report_id, r.report_series_id, r.report_type,
       r.report_title, r.report_version, r.public_summary, r.disclosure_mode,
       r.integrity_artifact_id, r.integrity_artifact_version,
       r.integrity_manifest_sha256, r.source_producer_domain,
       r.source_producer_kind, r.source_producer_artifact_ref,
       r.source_producer_version, r.source_artifact_role,
       r.created_at AS generated_at, published.created_at AS published_at
FROM public.ttl_public_report_registry_v2 AS r
JOIN LATERAL (
    SELECT e.created_at
    FROM public.ttl_public_report_registry_events_v2 AS e
    WHERE e.workspace_id = r.workspace_id
      AND e.report_id = r.report_id
      AND e.event_type = 'PUBLISHED'
    ORDER BY e.created_at ASC, e.event_id ASC
    LIMIT 1
) AS published ON TRUE
WHERE r.report_id = :report_id
  AND EXISTS (
      SELECT 1 FROM public.ttl_public_report_registry_events_v2 AS e
      WHERE e.workspace_id = r.workspace_id
        AND e.report_id = r.report_id AND e.event_type = 'PUBLISHED'
  )
  AND NOT EXISTS (
      SELECT 1 FROM public.ttl_public_report_registry_events_v2 AS e
      WHERE e.workspace_id = r.workspace_id
        AND e.report_id = r.report_id AND e.event_type = 'REVOKED'
  )
LIMIT 2
""")

_SELECT_AIV2_REVOCATION = text("""
SELECT EXISTS (
    SELECT 1
    FROM public.ttl_artifact_integrity_events_v2 AS e
    WHERE e.workspace_id = :workspace_id
      AND e.artifact_id = :artifact_id
      AND e.artifact_version = :artifact_version
      AND e.event_type = 'REVOKED'
) AS revoked
""")

_SELECT_REPORT_REVOCATION = text("""
SELECT EXISTS (
    SELECT 1
    FROM public.ttl_public_report_registry_events_v2 AS e
    WHERE e.workspace_id = :workspace_id
      AND e.report_id = :report_id
      AND e.event_type = 'REVOKED'
) AS revoked
""")

_SELECT_AIV2_CLASSIFICATION = text("""
SELECT classification
FROM public.ttl_artifact_integrity_records_v2
WHERE workspace_id = :workspace_id
  AND artifact_id = :artifact_id
  AND artifact_version = :artifact_version
""")

_INSERT_REPORT = text("""
INSERT INTO public.ttl_public_report_registry_v2 (
    workspace_id, report_id, report_series_id, report_type, report_title,
    report_version, public_summary, disclosure_mode, source_classification,
    integrity_artifact_id, integrity_artifact_version, integrity_manifest_sha256,
    source_producer_domain, source_producer_kind, source_producer_artifact_ref,
    source_producer_version, source_artifact_role, created_by_user_id
) VALUES (
    :workspace_id, :report_id, :report_series_id, :report_type, :report_title,
    :report_version, :public_summary, :disclosure_mode, :source_classification,
    :integrity_artifact_id, :integrity_artifact_version, :integrity_manifest_sha256,
    :source_producer_domain, :source_producer_kind, :source_producer_artifact_ref,
    :source_producer_version, :source_artifact_role, :created_by_user_id
)
""")

_INSERT_REPORT_EVENT = text("""
INSERT INTO public.ttl_public_report_registry_events_v2 (
    workspace_id, event_id, report_id, event_type, reason,
    publication_authorization_ref, publication_authorization_sha256,
    actor_user_id, event_sha256
) VALUES (
    :workspace_id, :event_id, :report_id, :event_type, :reason,
    :publication_authorization_ref, :publication_authorization_sha256,
    :actor_user_id, :event_sha256
)
""")

_LOCK_REPORT_LIFECYCLE = text("""
SELECT pg_advisory_xact_lock(
    hashtextextended(
        'ttl.public_report_registry_v2:' || CAST(:workspace_id AS text) || ':' || :report_id,
        0
    )
)
""")

_SELECT_REPORT_FOR_LIFECYCLE = text("""
SELECT r.workspace_id, r.report_id, r.report_series_id, r.report_type,
       r.report_title, r.report_version, r.public_summary, r.disclosure_mode,
       r.source_classification, r.integrity_artifact_id, r.integrity_artifact_version,
       r.integrity_manifest_sha256, r.source_producer_domain,
       r.source_producer_kind, r.source_producer_artifact_ref,
       r.source_producer_version, r.source_artifact_role,
       EXISTS (SELECT 1 FROM public.ttl_public_report_registry_events_v2 e
               WHERE e.workspace_id = r.workspace_id AND e.report_id = r.report_id
                 AND e.event_type = 'REGISTERED') AS registered,
       EXISTS (SELECT 1 FROM public.ttl_public_report_registry_events_v2 e
               WHERE e.workspace_id = r.workspace_id AND e.report_id = r.report_id
                 AND e.event_type = 'PUBLISHED') AS published,
       EXISTS (SELECT 1 FROM public.ttl_public_report_registry_events_v2 e
               WHERE e.workspace_id = r.workspace_id AND e.report_id = r.report_id
                 AND e.event_type = 'REVOKED') AS revoked
FROM public.ttl_public_report_registry_v2 r
WHERE r.workspace_id = :workspace_id AND r.report_id = :report_id
""")

_REPORT_TYPE_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class PublicReportVerificationUnavailable(RuntimeError):
    """The public report verification store or AIV2 proof service is unavailable."""


def public_report_verification_enabled() -> bool:
    """Return whether the canonical AIV2 public-verification mode is enabled.

    The canonical flag is shared with durable AIV2 runtime configuration.
    A legacy alias is accepted only when the canonical key is absent; an
    explicitly configured canonical DISABLED (or blank) value always wins.
    """
    mode = os.getenv(_PUBLIC_REPORT_MODE_ENV)
    if mode is None:
        mode = os.getenv(_LEGACY_PUBLIC_REPORT_MODE_ENV, "DISABLED")
    return str(mode).strip().upper() == "ENABLED"


def _iso(value: Any) -> str:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _first_row(result: Any) -> Mapping[str, Any] | None:
    rows = result.mappings().all()
    if not rows:
        return None
    if len(rows) > 1:
        raise PublicReportVerificationUnavailable("A public report identity resolved to multiple registry rows.")
    return rows[0]


def resolve_public_report_verification(
    session: Session,
    *,
    report_id: str,
) -> dict[str, Any] | None:
    """Resolve a published V2 report and verify its exact linked AIV2 artifact.

    The RPT2 UUIDv4 report ID is a bearer locator. The only RLS capability
    established here is that exact report identity; no workspace or user
    identity is attached to the public verification session.
    """
    if not public_report_verification_enabled():
        return None
    normalized_report_id = validate_public_report_id(report_id)
    try:
        session.execute(
            text("SELECT set_config('ttl.public_report_verification_id', :report_id, true)"),
            {"report_id": normalized_report_id},
        )
        row = _first_row(session.execute(_SELECT_PUBLIC_REPORT, {"report_id": normalized_report_id}))
        if row is None:
            return None

        proof: dict[str, Any]
        try:
            verified = verify_registered_artifact(
                session,
                workspace_id=int(row["workspace_id"]),
                artifact_id=row["integrity_artifact_id"],
                artifact_version=int(row["integrity_artifact_version"]),
                expected_manifest_sha256=str(row["integrity_manifest_sha256"]),
                expected_fields={
                    "producer_domain": row["source_producer_domain"],
                    "producer_kind": row["source_producer_kind"],
                    "producer_artifact_ref": row["source_producer_artifact_ref"],
                    "producer_version": row["source_producer_version"],
                    "artifact_role": row["source_artifact_role"],
                },
            )
            proof = {
                "verification_status": (
                    "VERIFIED" if verified.get("verification_status") == "VERIFIED" else "NOT_VERIFIED"
                ),
                "signature_valid": bool(verified.get("signature_valid")),
                "signing_key_trusted_at_issuance": bool(verified.get("signing_key_trusted_at_issuance")),
                "signature_algorithm": verified.get("signature_algorithm"),
                "manifest_sha256": verified.get("manifest_sha256"),
                "content_sha256": verified.get("content_sha256"),
                "byte_length": verified.get("byte_length"),
                "media_type": verified.get("media_type"),
                "artifact_role": verified.get("artifact_role"),
                "artifact_status": "NOT_REVOKED",
            }
        except ArtifactIntegrityVerificationError:
            proof = {
                "verification_status": "NOT_VERIFIED",
                "signature_valid": None,
                "signing_key_trusted_at_issuance": None,
                "signature_algorithm": None,
                "manifest_sha256": str(row["integrity_manifest_sha256"]).strip().lower(),
                "content_sha256": None,
                "byte_length": None,
                "media_type": None,
                "artifact_role": None,
                "artifact_status": "UNRESOLVED",
            }

        # Recheck lifecycle state after cryptographic verification so a
        # concurrent report/AIV2 revocation is not masked by the first read.
        report_revocation = session.execute(_SELECT_REPORT_REVOCATION, {
            "workspace_id": int(row["workspace_id"]),
            "report_id": str(row["report_id"]),
        }).mappings().first()
        if report_revocation and report_revocation.get("revoked"):
            return None
        artifact_revocation = session.execute(_SELECT_AIV2_REVOCATION, {
            "workspace_id": int(row["workspace_id"]),
            "artifact_id": row["integrity_artifact_id"],
            "artifact_version": int(row["integrity_artifact_version"]),
        }).mappings().first()
        artifact_revoked = bool(artifact_revocation and artifact_revocation.get("revoked"))
        proof["artifact_status"] = "REVOKED" if artifact_revoked else proof["artifact_status"]
        if artifact_revoked:
            proof["verification_status"] = "NOT_VERIFIED"

        return {
            "report": {
                "report_id": str(row["report_id"]),
                "report_series_id": str(row["report_series_id"]),
                "report_type": str(row["report_type"]),
                "report_title": str(row["report_title"]),
                "report_version": int(row["report_version"]),
                "public_summary": str(row["public_summary"]),
                "disclosure_mode": str(row["disclosure_mode"]),
                "generated_at": _iso(row["generated_at"]),
                "published_at": _iso(row["published_at"]),
            },
            "publication": {
                "status": "PUBLISHED",
                "disclosure_mode": str(row["disclosure_mode"]),
                "document_access": "NOT_AUTHORIZED",
            },
            "artifact_integrity": proof,
            "notices": [
                "This page verifies the exact registered artifact manifest, signature and signing-key trust state.",
                "Publication status confirms an authorized disclosure event; it does not certify the truth of the report conclusions.",
                "The original report document is not made available by this verification page.",
            ] + ([] if proof["verification_status"] == "VERIFIED" else [
                "The report is registered as published, but its artifact-integrity verification could not be established."
            ]),
        }
    except SQLAlchemyError as exc:
        raise PublicReportVerificationUnavailable("The public report verification store is unavailable.") from exc


def new_public_report_id() -> str:
    """Create a version-specific, non-claim RPT2 UUIDv4 public identity."""
    return f"RPT2-{uuid4().hex}"


def _validate_workspace_actor(session: Session, *, workspace_id: int, actor_user_id: int) -> None:
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
        raise ValueError("workspace_id must be a positive integer")
    if isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int) or actor_user_id <= 0:
        raise ValueError("actor_user_id must be a positive integer")
    scope = context_values(session)
    if scope.get("workspace_id") != str(workspace_id) or scope.get("user_id") != str(actor_user_id):
        raise PermissionError("A verified matching user/workspace RLS context is required")
    if scope.get("api_client_id"):
        raise PermissionError("Public report publication lifecycle requires an authenticated human actor")


def _validate_event_reason(reason: str) -> str:
    normalized = str(reason or "").strip()
    if not normalized or len(normalized) > 500:
        raise ValueError("reason must contain 1-500 characters")
    return normalized


def _report_event_hash(
    *, workspace_id: int, event_id: UUID, report_id: str, event_type: str,
    reason: str, publication_authorization_ref: str | None,
    publication_authorization_sha256: str | None, actor_user_id: int,
) -> str:
    return canonical_json_sha256({
        "schema_id": "ttl.public-report-verification-v2.event",
        "schema_version": 2,
        "workspace_id": workspace_id,
        "event_id": str(event_id),
        "report_id": report_id,
        "event_type": event_type,
        "reason": reason,
        "publication_authorization_ref": publication_authorization_ref,
        "publication_authorization_sha256": publication_authorization_sha256,
        "actor_user_id": actor_user_id,
    })


def _append_report_event(
    session: Session, *, workspace_id: int, report_id: str, event_type: str,
    reason: str, actor_user_id: int, publication_authorization_ref: str | None = None,
    publication_authorization_sha256: str | None = None,
) -> UUID:
    event_id = uuid4()
    event_type = event_type.strip().upper()
    if event_type == "PUBLISHED":
        if not publication_authorization_ref or not _SHA256_RE.fullmatch(str(publication_authorization_sha256 or "").strip().lower()):
            raise ValueError("PUBLISHED events require the source-domain authorization reference and SHA-256 decision digest")
        publication_authorization_sha256 = str(publication_authorization_sha256).strip().lower()
    elif publication_authorization_ref is not None or publication_authorization_sha256 is not None:
        raise ValueError("Only PUBLISHED events may carry a publication authorization reference and digest")
    digest = _report_event_hash(
        workspace_id=workspace_id, event_id=event_id, report_id=report_id,
        event_type=event_type, reason=reason,
        publication_authorization_ref=publication_authorization_ref,
        publication_authorization_sha256=publication_authorization_sha256,
        actor_user_id=actor_user_id,
    )
    session.execute(_INSERT_REPORT_EVENT, {
        "workspace_id": workspace_id, "event_id": event_id, "report_id": report_id,
        "event_type": event_type, "reason": reason,
        "publication_authorization_ref": publication_authorization_ref,
        "publication_authorization_sha256": publication_authorization_sha256,
        "actor_user_id": actor_user_id, "event_sha256": digest,
    })
    return event_id


def register_public_report_v2(
    session: Session, *, workspace_id: int, actor_user_id: int,
    integrity_artifact_id: UUID | str, integrity_artifact_version: int,
    source_classification: str, report_type: str, report_title: str,
    public_summary: str, disclosure_mode: str = "SUMMARY_ONLY",
    report_version: int = 1, report_series_id: UUID | str | None = None,
    report_id: str | None = None, reason: str = "Registered public-safe report projection",
) -> dict[str, Any]:
    """Register one immutable, non-claim report version against an exact AIV2 record.

    The caller owns the transaction and must already have attached a verified
    workspace RLS context to this AIV2 Session. Registration never publishes
    the report; a separate domain-authorized publish call is required.
    """
    _validate_workspace_actor(session, workspace_id=workspace_id, actor_user_id=actor_user_id)
    normalized_type = str(report_type or "").strip().upper()
    if not _REPORT_TYPE_RE.fullmatch(normalized_type):
        raise ValueError("report_type must be a bounded uppercase domain identifier")
    normalized_title = str(report_title or "").strip()
    normalized_summary = str(public_summary or "").strip()
    if not normalized_title or len(normalized_title) > 240:
        raise ValueError("report_title must contain 1-240 characters")
    if not normalized_summary or len(normalized_summary) > 4000:
        raise ValueError("public_summary must contain 1-4000 characters")
    normalized_disclosure = str(disclosure_mode or "").strip().upper()
    if normalized_disclosure not in {"SUMMARY_ONLY", "REDACTED_SUMMARY"}:
        raise ValueError("disclosure_mode must be SUMMARY_ONLY or REDACTED_SUMMARY")
    normalized_classification = str(source_classification or "").strip().upper()
    if normalized_classification not in {"INTERNAL", "CONFIDENTIAL", "RESTRICTED"}:
        raise ValueError("source_classification is invalid")
    if normalized_type in {"CLAIM", "CLAIM_REPORT", "CLAIM_VERIFICATION", "VERIFICATION_CERTIFICATE"}:
        raise ValueError("Claim verification records must use the claim-specific identity domain")
    if isinstance(report_version, bool) or not isinstance(report_version, int) or report_version < 1:
        raise ValueError("report_version must be a positive integer")
    normalized_reason = _validate_event_reason(reason)
    normalized_report_id = validate_public_report_id(new_public_report_id() if report_id is None else report_id)
    series_id = UUID(str(report_series_id)) if report_series_id is not None else uuid4()
    if series_id.version != 4:
        raise ValueError("report_series_id must be a UUIDv4")
    artifact_id = UUID(str(integrity_artifact_id))
    if isinstance(integrity_artifact_version, bool) or not isinstance(integrity_artifact_version, int) or integrity_artifact_version < 1:
        raise ValueError("integrity_artifact_version must be a positive integer")

    proof = verify_registered_artifact(
        session, workspace_id=workspace_id, artifact_id=artifact_id,
        artifact_version=integrity_artifact_version,
    )
    producer_domain = str(proof.get("producer_domain") or "").strip().upper()
    producer_kind = str(proof.get("producer_kind") or "").strip().upper()
    artifact_role = str(proof.get("artifact_role") or "").strip().upper()
    # Claim certificates and PTL institutional claim reports must use the
    # claim-verification identity domain, never the non-claim report registry.
    if producer_domain == "PUBLIC_TRUST_LAYER" and producer_kind in {
        "VERIFICATION_CERTIFICATE", "INSTITUTIONAL_CLAIM_REPORT"
    }:
        raise ValueError("Claim-scoped PTL artifacts must use claim verification, not the report registry")
    if artifact_role == "IIS_INTERNAL_REVIEW_REPORT":
        raise ValueError("An IIS internal review copy cannot be published as a public report artifact")
    if proof.get("verification_status") != "VERIFIED":
        raise ValueError("The exact AIV2 source artifact must verify before report registration")
    revoked_row = session.execute(_SELECT_AIV2_REVOCATION, {
        "workspace_id": workspace_id, "artifact_id": artifact_id,
        "artifact_version": integrity_artifact_version,
    }).mappings().first()
    if revoked_row and revoked_row.get("revoked"):
        raise ValueError("A revoked AIV2 artifact cannot be registered as a public report")

    classification_row = session.execute(_SELECT_AIV2_CLASSIFICATION, {
        "workspace_id": workspace_id, "artifact_id": artifact_id,
        "artifact_version": integrity_artifact_version,
    }).mappings().first()
    if classification_row is None or str(classification_row["classification"]).strip().upper() != normalized_classification:
        raise ValueError("source_classification must match the exact AIV2 artifact classification")

    session.execute(_INSERT_REPORT, {
        "workspace_id": workspace_id, "report_id": normalized_report_id,
        "report_series_id": series_id, "report_type": normalized_type,
        "report_title": normalized_title, "report_version": report_version,
        "public_summary": normalized_summary, "disclosure_mode": normalized_disclosure,
        "source_classification": normalized_classification,
        "integrity_artifact_id": artifact_id,
        "integrity_artifact_version": integrity_artifact_version,
        "integrity_manifest_sha256": str(proof["manifest_sha256"]).strip().lower(),
        "source_producer_domain": producer_domain, "source_producer_kind": producer_kind,
        "source_producer_artifact_ref": str(proof["producer_artifact_ref"]),
        "source_producer_version": str(proof["producer_version"]),
        "source_artifact_role": artifact_role,
        "created_by_user_id": actor_user_id,
    })
    registered_event_id = _append_report_event(
        session, workspace_id=workspace_id, report_id=normalized_report_id,
        event_type="REGISTERED", reason=normalized_reason, actor_user_id=actor_user_id,
    )
    return {
        "report_id": normalized_report_id, "report_series_id": str(series_id),
        "report_version": report_version, "registration_event_id": str(registered_event_id),
        "publication_status": "NOT_PUBLISHED",
    }


def publish_public_report_v2(
    session: Session, *, workspace_id: int, actor_user_id: int, report_id: str,
    publication_authorization_ref: str, publication_authorization_sha256: str,
    authorization_verifier: Callable[[Session, Mapping[str, Any], str, int], bool], reason: str,
) -> dict[str, Any]:
    """Append publication only after an upstream domain authorization is verified.

    ``authorization_verifier`` is mandatory. It must verify the exact report
    projection (including its summary, version, classification and producer
    identity) against the source domain's immutable publication decision.
    The supplied reference is only a locator; a non-empty string is not proof.
    The caller owns commit/rollback.
    """
    _validate_workspace_actor(session, workspace_id=workspace_id, actor_user_id=actor_user_id)
    normalized_report_id = validate_public_report_id(report_id)
    auth_ref = str(publication_authorization_ref or "").strip()
    if not auth_ref or len(auth_ref) > 160:
        raise ValueError("publication_authorization_ref must contain 1-160 characters")
    auth_sha256 = str(publication_authorization_sha256 or "").strip().lower()
    if not _SHA256_RE.fullmatch(auth_sha256):
        raise ValueError("publication_authorization_sha256 must be a 64-character SHA-256 digest")
    if not callable(authorization_verifier):
        raise ValueError("authorization_verifier must verify the source domain's immutable publication decision")
    normalized_reason = _validate_event_reason(reason)
    session.execute(_LOCK_REPORT_LIFECYCLE, {
        "workspace_id": workspace_id, "report_id": normalized_report_id,
    })
    row = session.execute(_SELECT_REPORT_FOR_LIFECYCLE, {
        "workspace_id": workspace_id, "report_id": normalized_report_id,
    }).mappings().first()
    if row is None or not row["registered"]:
        raise ValueError("The report is not registered in this workspace")
    if row["revoked"]:
        raise ValueError("A revoked report identity cannot be republished")
    if row["published"]:
        raise ValueError("The report is already published")
    authorization_context = dict(row)
    if authorization_verifier(session, authorization_context, auth_ref, actor_user_id) is not True:
        raise PermissionError("The source domain did not authorize this exact public report projection")
    proof = verify_registered_artifact(
        session, workspace_id=workspace_id,
        artifact_id=row["integrity_artifact_id"],
        artifact_version=int(row["integrity_artifact_version"]),
        expected_manifest_sha256=str(row["integrity_manifest_sha256"]),
        expected_fields={
            "producer_domain": row["source_producer_domain"],
            "producer_kind": row["source_producer_kind"],
            "producer_artifact_ref": row["source_producer_artifact_ref"],
            "producer_version": row["source_producer_version"],
            "artifact_role": row["source_artifact_role"],
        },
    )
    if proof.get("verification_status") != "VERIFIED":
        raise ValueError("The linked AIV2 artifact must verify before publication")
    revoked_row = session.execute(_SELECT_AIV2_REVOCATION, {
        "workspace_id": workspace_id,
        "artifact_id": row["integrity_artifact_id"],
        "artifact_version": int(row["integrity_artifact_version"]),
    }).mappings().first()
    if revoked_row and revoked_row.get("revoked"):
        raise ValueError("A revoked AIV2 artifact cannot be published")
    event_id = _append_report_event(
        session, workspace_id=workspace_id, report_id=normalized_report_id,
        event_type="PUBLISHED", reason=normalized_reason, actor_user_id=actor_user_id,
        publication_authorization_ref=auth_ref,
        publication_authorization_sha256=auth_sha256,
    )
    return {"report_id": normalized_report_id, "publication_status": "PUBLISHED", "event_id": str(event_id)}


def revoke_public_report_v2(
    session: Session, *, workspace_id: int, actor_user_id: int, report_id: str, reason: str,
) -> dict[str, Any]:
    """Append an irreversible public report revocation event; never delete the record."""
    _validate_workspace_actor(session, workspace_id=workspace_id, actor_user_id=actor_user_id)
    normalized_report_id = validate_public_report_id(report_id)
    normalized_reason = _validate_event_reason(reason)
    session.execute(_LOCK_REPORT_LIFECYCLE, {
        "workspace_id": workspace_id, "report_id": normalized_report_id,
    })
    row = session.execute(_SELECT_REPORT_FOR_LIFECYCLE, {
        "workspace_id": workspace_id, "report_id": normalized_report_id,
    }).mappings().first()
    if row is None or not row["registered"]:
        raise ValueError("The report is not registered in this workspace")
    if not row["published"]:
        raise ValueError("Only a published report can be revoked")
    if row["revoked"]:
        raise ValueError("The report is already revoked")
    event_id = _append_report_event(
        session, workspace_id=workspace_id, report_id=normalized_report_id,
        event_type="REVOKED", reason=normalized_reason, actor_user_id=actor_user_id,
    )
    return {"report_id": normalized_report_id, "publication_status": "REVOKED", "event_id": str(event_id)}


__all__ = [
    "PublicReportVerificationUnavailable",
    "public_report_verification_enabled",
    "resolve_public_report_verification",
    "new_public_report_id",
    "register_public_report_v2",
    "publish_public_report_v2",
    "revoke_public_report_v2",
]
