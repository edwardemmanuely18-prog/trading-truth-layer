"""Read-only source adapters for the V2 non-claim Public Report Registry.

These adapters prove source identity and AIV2 linkage. They deliberately do
not treat internal approval, a PTL handoff, an AIV2 signature, or a generated
preview as publication authorization.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Mapping
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.rls_context import attach_verified_workspace_rls_context, context_values
from .contracts import validate_public_report_id

from app.services.artifact_integrity_v2.verification import (
    ArtifactIntegrityVerificationError,
    verify_registered_artifact,
)

def get_ptl_iis_disclosure_handoff(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """Load the authoritative IIS-to-PTL handoff reader on demand.

    Keeping this import lazy avoids importing the entire PTL service package
    when claim verification or another unrelated V2 service imports this
    package. It does not weaken source validation: the canonical service is
    still the only implementation invoked.
    """
    from app.services.public_trust_layer_v2.services.investigation_disclosure_handoff_service import (
        get_ptl_iis_disclosure_handoff as _get_handoff,
    )

    return _get_handoff(*args, **kwargs)


class PublicReportSourceAdapterError(RuntimeError):
    """Base error for source verification and mapping failures."""


class PublicReportSourceNotFound(PublicReportSourceAdapterError):
    """The exact report source does not exist in the authorized workspace."""


class PublicReportSourceIntegrityError(PublicReportSourceAdapterError):
    """The source row and its exact AIV2 registration do not reconcile."""


class PublicReportSourceUnavailable(PublicReportSourceAdapterError):
    """The source domain could not be read safely."""


@dataclass(frozen=True)
class ReportSourceAssessment:
    """Internal-only source assessment; never serialize this as a public DTO."""

    source_domain: str
    source_type: str
    workspace_id: int
    source_reference: str
    source_version: str
    artifact_id: UUID
    artifact_version: int
    manifest_sha256: str
    classification: str
    title: str
    public_report_id: str
    aiv2_verification_status: str
    publication_ready: bool
    blockers: tuple[str, ...]
    review_eligible: bool = False

    def __post_init__(self) -> None:
        if self.publication_ready and self.blockers:
            raise ValueError("a publication-ready assessment cannot contain blockers")
        if not self.publication_ready and not self.blockers:
            raise ValueError("a blocked source assessment must explain its blockers")
        if not re.fullmatch(r"[0-9a-f]{64}", str(self.manifest_sha256).lower()):
            raise ValueError("manifest_sha256 must be a SHA-256 digest")
        validate_public_report_id(self.public_report_id)
        if self.aiv2_verification_status != "VERIFIED":
            raise ValueError("a source assessment requires a verified AIV2 registration")

    def internal_summary(self) -> dict[str, Any]:
        """Return bounded internal diagnostics, omitting storage and source payloads."""
        return {
            "source_domain": self.source_domain,
            "source_type": self.source_type,
            "source_reference": self.source_reference,
            "source_version": self.source_version,
            "artifact_id": str(self.artifact_id),
            "artifact_version": self.artifact_version,
            "manifest_sha256": self.manifest_sha256,
            "classification": self.classification,
            "title": self.title,
            "public_report_id": self.public_report_id,
            "aiv2_verification_status": self.aiv2_verification_status,
            "publication_ready": self.publication_ready,
            "blockers": list(self.blockers),
            "review_eligible": self.review_eligible,
        }


_PTL_ARTIFACT_SELECT = text("""
SELECT artifact_id, artifact_version, artifact_type, title, classification,
       intended_audience, purpose_code, artifact_status, artifact_metadata_json,
       source_lineage_json, publication_authorized, external_access_enabled,
       integrity_artifact_id, integrity_artifact_version,
       integrity_manifest_sha256, created_at
FROM public.ttl_ptl_artifacts_v2
WHERE workspace_id = :workspace_id
  AND artifact_id = :artifact_id
  AND artifact_version = :artifact_version
LIMIT 2
""")

_PTL_IIS_ARTIFACT_SELECT = text("""
SELECT artifact_id, artifact_version, artifact_type, title, classification,
       intended_audience, purpose_code, artifact_status, artifact_metadata_json,
       source_lineage_json, publication_authorized, external_access_enabled,
       integrity_artifact_id, integrity_artifact_version,
       integrity_manifest_sha256, created_at
FROM public.ttl_ptl_artifacts_v2
WHERE workspace_id = :workspace_id
  AND artifact_id = :artifact_id
  AND artifact_version = :artifact_version
  AND artifact_type = 'INVESTIGATION_REPORT_PROJECTION'
  AND artifact_metadata_json ->> 'handoff_id' = :handoff_id
  AND source_lineage_json -> 'internal_source_refs' ->> 'handoff_id' = :handoff_id
LIMIT 2
""")

_PTL_NON_CLAIM_REPORT_TYPES = frozenset({"ALLOCATOR_DUE_DILIGENCE_REPORT"})
_CLAIM_REPORT_TYPES = frozenset({"VERIFICATION_CERTIFICATE", "INSTITUTIONAL_CLAIM_REPORT"})


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError) as exc:
            raise PublicReportSourceIntegrityError(f"Stored {label} is malformed JSON.") from exc
    if not isinstance(value, Mapping):
        raise PublicReportSourceIntegrityError(f"Stored {label} must be a JSON object.")
    return dict(value)


def _public_report_id_from_metadata(value: Any) -> str:
    metadata = _mapping(value, "PTL artifact metadata")
    binding = metadata.get("public_report_verification_v2")
    if not isinstance(binding, Mapping):
        raise PublicReportSourceIntegrityError(
            "The immutable PTL artifact was not rendered with a V2 non-claim report verification identity; generate a new artifact version."
        )
    if str(binding.get("status") or "").strip().upper() != "PENDING_PUBLICATION":
        raise PublicReportSourceIntegrityError("The embedded V2 report locator is not in its pending-publication state.")
    if str(binding.get("qr_role") or "").strip().upper() != "PUBLIC_REPORT_VERIFICATION_LOCATOR_V2":
        raise PublicReportSourceIntegrityError("The embedded QR role is not the V2 public report locator.")
    report_id = validate_public_report_id(str(binding.get("report_id") or ""))
    expected_path = f"/verify/report/{report_id}"
    if str(binding.get("verification_path") or "") != expected_path:
        raise PublicReportSourceIntegrityError("The embedded RPT2 verification path does not match its report identity.")
    return report_id


def _positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise PublicReportSourceIntegrityError(f"{label} must be a positive integer.")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise PublicReportSourceIntegrityError(f"{label} must be a positive integer.") from exc
    if parsed < 1:
        raise PublicReportSourceIntegrityError(f"{label} must be a positive integer.")
    return parsed


def _verified_workspace_context(source_session: Session, integrity_session: Session, workspace_id: int) -> int:
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id < 1:
        raise ValueError("workspace_id must be a positive integer")
    scope = context_values(source_session)
    user_id = scope.get("user_id", "")
    if scope.get("workspace_id") != str(workspace_id) or not user_id:
        raise PermissionError("A verified human user/workspace RLS context is required for source assessment")
    if scope.get("api_client_id"):
        raise PermissionError("Source assessment requires an authenticated human actor")
    _positive_int(user_id, "verified user_id")
    if source_session is not integrity_session:
        attach_verified_workspace_rls_context(source_session, integrity_session, workspace_id=workspace_id)
    else:
        target_scope = context_values(integrity_session)
        if target_scope.get("workspace_id") != str(workspace_id) or target_scope.get("user_id") != user_id:
            raise PermissionError("The source and AIV2 session contexts do not match")
    return int(user_id)


def _verify_ptl_aiv2_link(
    *,
    integrity_session: Session,
    workspace_id: int,
    artifact_id: Any,
    artifact_version: Any,
    manifest_sha256: Any,
    artifact_type: str,
    classification: str,
) -> dict[str, Any]:
    if artifact_id is None or artifact_version is None or manifest_sha256 is None:
        raise PublicReportSourceIntegrityError("The PTL artifact is not linked to an exact AIV2 registration.")
    parsed_id = UUID(str(artifact_id))
    parsed_version = _positive_int(artifact_version, "integrity_artifact_version")
    normalized_hash = str(manifest_sha256).strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", normalized_hash):
        raise PublicReportSourceIntegrityError("The PTL artifact AIV2 manifest reference is malformed.")
    try:
        proof = verify_registered_artifact(
            integrity_session,
            workspace_id=workspace_id,
            artifact_id=parsed_id,
            artifact_version=parsed_version,
            expected_manifest_sha256=normalized_hash,
            expected_fields={
                "producer_domain": "PUBLIC_TRUST_LAYER",
                "producer_kind": artifact_type,
                "producer_artifact_ref": str(parsed_id),
                "producer_version": "PTL_ARTIFACT_SERVICE/1.0.0",
                "artifact_role": "PTL_INTERNAL_ARTIFACT",
                "classification": classification,
            },
        )
    except ArtifactIntegrityVerificationError as exc:
        raise PublicReportSourceIntegrityError("The exact PTL artifact AIV2 registration did not verify.") from exc
    if proof.get("verification_status") != "VERIFIED":
        raise PublicReportSourceIntegrityError("The exact PTL artifact AIV2 signature or signing-key trust did not verify.")
    return proof


def _one_row(result: Any, *, source_name: str) -> Mapping[str, Any]:
    rows = result.mappings().all()
    if not rows:
        raise PublicReportSourceNotFound(f"The exact {source_name} source was not found in this workspace.")
    if len(rows) != 1:
        raise PublicReportSourceIntegrityError(f"The {source_name} source identity resolved to multiple rows.")
    return rows[0]


class PTLNonClaimReportAdapter:
    """Assess PTL non-claim report artifacts without granting publication rights.

    PTL V2 currently constrains its artifact rows to GENERATED_INTERNAL_PREVIEW,
    publication_authorized=false and external_access_enabled=false. That is an
    intentional product boundary, not a temporary condition this adapter may
    override. The adapter validates the exact AIV2 record and returns the
    explicit source-governance blocker.
    """

    def inspect(
        self,
        source_session: Session,
        integrity_session: Session,
        *,
        workspace_id: int,
        artifact_id: UUID | str,
        artifact_version: int,
    ) -> ReportSourceAssessment:
        _verified_workspace_context(source_session, integrity_session, workspace_id)
        parsed_id = UUID(str(artifact_id))
        parsed_version = _positive_int(artifact_version, "artifact_version")
        try:
            row = _one_row(
                source_session.execute(_PTL_ARTIFACT_SELECT, {
                    "workspace_id": workspace_id,
                    "artifact_id": parsed_id,
                    "artifact_version": parsed_version,
                }),
                source_name="PTL artifact",
            )
        except SQLAlchemyError as exc:
            raise PublicReportSourceUnavailable("The PTL artifact source is temporarily unavailable.") from exc

        artifact_type = str(row.get("artifact_type") or "").strip().upper()
        if artifact_type in _CLAIM_REPORT_TYPES:
            raise PublicReportSourceIntegrityError("claim-scoped PTL artifacts must remain in claim verification.")
        if artifact_type not in _PTL_NON_CLAIM_REPORT_TYPES:
            if artifact_type == "EVIDENCE_BUNDLE":
                raise PublicReportSourceIntegrityError("Evidence bundles are artifact packages, not public report registry records.")
            raise PublicReportSourceIntegrityError("This PTL artifact type is not an eligible non-claim report source.")

        if str(row.get("artifact_status") or "").upper() != "GENERATED_INTERNAL_PREVIEW":
            raise PublicReportSourceIntegrityError("The PTL artifact status differs from its governed internal-preview contract.")
        if row.get("publication_authorized") is not False or row.get("external_access_enabled") is not False:
            raise PublicReportSourceIntegrityError("The PTL artifact publication flags differ from the governed internal-preview contract.")
        if str(row.get("intended_audience") or "").upper() not in {"ALLOCATOR", "INTERNAL_REVIEWER", "MANAGEMENT"}:
            raise PublicReportSourceIntegrityError("The PTL artifact audience is outside the supported report source contract.")

        classification = str(row.get("classification") or "").strip().upper()
        proof = _verify_ptl_aiv2_link(
            integrity_session=integrity_session,
            workspace_id=workspace_id,
            artifact_id=row.get("integrity_artifact_id"),
            artifact_version=row.get("integrity_artifact_version"),
            manifest_sha256=row.get("integrity_manifest_sha256"),
            artifact_type=artifact_type,
            classification=classification,
        )
        return ReportSourceAssessment(
            source_domain="PUBLIC_TRUST_LAYER",
            source_type=artifact_type,
            workspace_id=workspace_id,
            source_reference=f"PTL_ARTIFACT:{parsed_id}",
            source_version=str(parsed_version),
            artifact_id=UUID(str(proof["artifact_id"])),
            artifact_version=int(proof["artifact_version"]),
            manifest_sha256=str(proof["manifest_sha256"]).lower(),
            classification=classification,
            title=str(row.get("title") or "")[:240],
            public_report_id=_public_report_id_from_metadata(row.get("artifact_metadata_json")),
            aiv2_verification_status=str(proof["verification_status"]),
            publication_ready=False,
            review_eligible=True,
            blockers=(
                "PTL_REPORT_LEVEL_PUBLICATION_AUTHORIZATION_NOT_AVAILABLE",
                "PTL_ARTIFACT_REMAINS_INTERNAL_PREVIEW",
                "PTL_PUBLIC_SUMMARY_REQUIRES_AN_APPROVED_DISCLOSURE_PROJECTION",
            ),
        )


class IISReportHandoffAdapter:
    """Assess an IIS-to-PTL report handoff and its derived PTL AIV2 artifact.

    An accepted IIS handoff proves internal approval, redaction and transfer to
    PTL's review queue. It does not prove PTL publication authorization. This
    adapter keeps that distinction explicit and never turns the handoff into a
    public report on its own.
    """

    def inspect(
        self,
        source_session: Session,
        integrity_session: Session,
        *,
        workspace_id: int,
        handoff_id: str,
        ptl_artifact_id: UUID | str,
        artifact_version: int,
    ) -> ReportSourceAssessment:
        _verified_workspace_context(source_session, integrity_session, workspace_id)
        normalized_handoff_id = str(handoff_id or "").strip()
        if not normalized_handoff_id or not normalized_handoff_id.startswith("IIS-RPT-DIST-") or len(normalized_handoff_id) > 256:
            raise ValueError("handoff_id must be a bounded IIS report-distribution identity")
        parsed_artifact_id = UUID(str(ptl_artifact_id))
        parsed_version = _positive_int(artifact_version, "artifact_version")
        try:
            handoff = get_ptl_iis_disclosure_handoff(
                source_session,
                workspace_id=workspace_id,
                handoff_id=normalized_handoff_id,
            )
        except LookupError as exc:
            if type(exc).__name__ != "PTLIISHandoffNotFound":
                raise
            raise PublicReportSourceNotFound("The exact IIS-to-PTL report handoff was not found.") from exc
        except SQLAlchemyError as exc:
            raise PublicReportSourceUnavailable("The IIS-to-PTL handoff source is temporarily unavailable.") from exc
        except RuntimeError as exc:
            source_error = type(exc).__name__
            if source_error == "PTLIISHandoffSourceUnavailable":
                raise PublicReportSourceUnavailable("The IIS-to-PTL handoff source is temporarily unavailable.") from exc
            if source_error == "PTLIISHandoffIntegrityNotEstablished":
                raise PublicReportSourceIntegrityError("The IIS-to-PTL handoff could not be fully verified.") from exc
            raise

        expected_handoff_contract = (
            handoff.get("review_state") == "PENDING_PTL_INDEPENDENT_PUBLICATION_REVIEW"
            and handoff.get("publication_state") == "NOT_PUBLISHED"
            and handoff.get("publication_authorized") is False
            and handoff.get("public_url_created") is False
            and handoff.get("review_authority_required") == "PUBLIC_TRUST_LAYER:PUBLISH"
            and handoff.get("publication_performed") is False
        )
        if not expected_handoff_contract:
            raise PublicReportSourceIntegrityError("The IIS handoff does not match the accepted, unpublished PTL review contract.")
        if not isinstance(handoff.get("projection"), Mapping) or not isinstance(handoff.get("integrity"), Mapping):
            raise PublicReportSourceIntegrityError("The IIS handoff lacks its verified disclosure projection or integrity envelope.")

        try:
            row = _one_row(
                source_session.execute(_PTL_IIS_ARTIFACT_SELECT, {
                    "workspace_id": workspace_id,
                    "artifact_id": parsed_artifact_id,
                    "artifact_version": parsed_version,
                    "handoff_id": normalized_handoff_id,
                }),
                source_name="PTL IIS report projection artifact",
            )
        except SQLAlchemyError as exc:
            raise PublicReportSourceUnavailable("The PTL IIS report projection is temporarily unavailable.") from exc

        if str(row.get("artifact_status") or "").upper() != "GENERATED_INTERNAL_PREVIEW":
            raise PublicReportSourceIntegrityError("The PTL IIS projection is not in its governed internal-preview state.")
        if row.get("publication_authorized") is not False or row.get("external_access_enabled") is not False:
            raise PublicReportSourceIntegrityError("The PTL IIS projection publication flags differ from the internal-preview contract.")
        if str(row.get("classification") or "").upper() != "RESTRICTED":
            raise PublicReportSourceIntegrityError("The PTL IIS investigation projection must retain RESTRICTED classification.")
        if str(row.get("purpose_code") or "").upper() != "PUBLICATION_REVIEW":
            raise PublicReportSourceIntegrityError("The PTL IIS projection purpose is not PUBLICATION_REVIEW.")

        proof = _verify_ptl_aiv2_link(
            integrity_session=integrity_session,
            workspace_id=workspace_id,
            artifact_id=row.get("integrity_artifact_id"),
            artifact_version=row.get("integrity_artifact_version"),
            manifest_sha256=row.get("integrity_manifest_sha256"),
            artifact_type="INVESTIGATION_REPORT_PROJECTION",
            classification="RESTRICTED",
        )
        return ReportSourceAssessment(
            source_domain="PUBLIC_TRUST_LAYER",
            source_type="INVESTIGATION_REPORT_PROJECTION",
            workspace_id=workspace_id,
            source_reference=f"PTL_IIS_HANDOFF:{normalized_handoff_id}",
            source_version=str(_positive_int(handoff["report"]["version_number"], "IIS report version")),
            artifact_id=UUID(str(proof["artifact_id"])),
            artifact_version=int(proof["artifact_version"]),
            manifest_sha256=str(proof["manifest_sha256"]).lower(),
            classification="RESTRICTED",
            title=str(row.get("title") or "")[:240],
            public_report_id=_public_report_id_from_metadata(row.get("artifact_metadata_json")),
            aiv2_verification_status=str(proof["verification_status"]),
            publication_ready=False,
            review_eligible=True,
            blockers=(
                "IIS_HANDOFF_IS_NOT_A_PUBLICATION_DECISION",
                "PTL_INDEPENDENT_REPORT_PUBLICATION_REVIEW_REQUIRED",
                "PTL_REPORT_LEVEL_PUBLICATION_AUTHORIZATION_NOT_AVAILABLE",
            ),
        )


__all__ = [
    "IISReportHandoffAdapter",
    "PTLNonClaimReportAdapter",
    "PublicReportSourceAdapterError",
    "PublicReportSourceIntegrityError",
    "PublicReportSourceNotFound",
    "PublicReportSourceUnavailable",
    "ReportSourceAssessment",
]
