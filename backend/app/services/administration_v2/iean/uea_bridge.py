from __future__ import annotations

"""The sole IEAN -> UEA canonicalization boundary."""

from datetime import datetime, timezone
from typing import Any, Mapping

from app.models.external_participant import ExternalParticipant
from app.models.iean_evidence_request import IEANEvidenceRequest
from app.models.iean_invitation import IEANInvitation
from app.models.iean_submission import IEANSubmission
from app.models.iean_submission_session import IEANSubmissionSession
from app.services.universal_evidence_adapter.domain.transport.raw_evidence import (
    EvidenceStatus,
    EvidenceType,
    ProviderIdentifiers,
    RawEvidence,
)
from app.services.universal_evidence_adapter.domain.transport.raw_metadata_builder import (
    RawMetadataBuilder,
)
from app.services.universal_evidence_adapter.synchronization.synchronizer import (
    UniversalEvidenceSynchronizer,
)

from .contracts import (
    EvidenceClass,
    build_iean_authority_context,
)
from .errors import CanonicalizationUnavailable


class IEANUEABridge:
    """Translate one assured IEAN submission into a UEA RawEvidence item."""

    _SOURCE_ENGINE = "IEAN_EXTERNAL_ACQUISITION"

    @staticmethod
    def prepare_handoff(
        *,
        submission_id: str,
        workspace_id: int,
        claim_id: int,
        claim_version: int,
        evidence_class: EvidenceClass,
        participant_id: str,
        content_hash: str,
        attestation_payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        return {
            "handoff_type": "IEAN_EXTERNAL_ATTESTATION",
            "submission_id": submission_id,
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "claim_version": claim_version,
            "semantic_evidence_class": evidence_class.value,
            "participant_id": participant_id,
            "content_hash": content_hash,
            "prepared_at": datetime.now(timezone.utc).isoformat(),
            "canonicalization_authority": "UEA",
            "publication_authority": "EVIDENCE_REGISTRY",
            "attestation": dict(attestation_payload),
        }

    @classmethod
    def synchronize_submission(
        cls,
        *,
        submission: IEANSubmission,
        request: IEANEvidenceRequest,
        invitation: IEANInvitation,
        session: IEANSubmissionSession,
        participant: ExternalParticipant,
        raw_payload: Mapping[str, Any],
        attestation_payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        if not submission.content_hash:
            raise CanonicalizationUnavailable("IEAN submission has no content hash.")

        evidence_class = EvidenceClass(request.evidence_class)
        content_hash = submission.content_hash
        now = datetime.now(timezone.utc)

        # Explicit IEAN authority is materialized here, before the payload
        # crosses the UEA boundary, and then persisted in the durable Registry
        # metadata through RawMetadataBuilder.additional_metadata.
        #
        # A non-qualifying reviewer/request produces an empty context. That is
        # intentional: the downstream lifecycle remains fail-closed.
        authority_context = build_iean_authority_context(
            participant_id=participant.participant_id,
            participant_type=participant.participant_type,
            participant_display_name=participant.display_name,
            participant_organization=participant.organization_name,
            participant_status=participant.status,
            identity_assurance_level=participant.identity_assurance_level,
            evidence_class=evidence_class,
            workspace_id=request.workspace_id,
            claim_id=request.claim_id,
            claim_version=request.claim_version,
            request_id=request.request_id,
            request_status=request.status,
            invitation_id=invitation.invitation_id,
            session_id=session.session_id,
            period_start=(
                request.period_start.isoformat()
                if request.period_start
                else None
            ),
            period_end=(
                request.period_end.isoformat()
                if request.period_end
                else None
            ),
            scope=request.scope_json or {},
        )

        governance_metadata = {
            "source_engine": cls._SOURCE_ENGINE,
            "origin": "REGISTRY_DERIVED",
            "evidence_origin": "REGISTRY_DERIVED",
            "acquisition_type": "IEAN_EXTERNAL",
            "iean_submission_id": submission.submission_id,
            "iean_request_id": request.request_id,
            "iean_invitation_id": invitation.invitation_id,
            "iean_session_id": session.session_id,
            "participant_id": participant.participant_id,
            "participant_type": participant.participant_type,
            "participant_display_name": participant.display_name,
            "participant_organization": participant.organization_name,
            "participant_identity_assurance_level": (
                participant.identity_assurance_level
            ),
            "claim_id": request.claim_id,
            "claim_version": request.claim_version,
            "semantic_evidence_class": evidence_class.value,
            "iean_scope": dict(request.scope_json or {}),
            "iean_purpose": request.purpose,
            "iean_instructions": request.instructions,
            "iean_period_start": (
                request.period_start.isoformat()
                if request.period_start
                else None
            ),
            "iean_period_end": (
                request.period_end.isoformat()
                if request.period_end
                else None
            ),
            "iean_submitted_at": (
                submission.submitted_at.isoformat()
                if submission.submitted_at
                else now.isoformat()
            ),
            "provider_reference": submission.submission_id,
            # Explicit IEAN authority declaration. Empty when the IEAN contract
            # cannot legitimately establish this role; downstream gating then
            # remains fail-closed.
            "authority_context": authority_context,
        }
        governance_metadata = {
            key: value
            for key, value in governance_metadata.items()
            if value is not None
        }

        print(
            "[UCS DEBUG][IEAN][AUTHORITY_HANDOFF]",
            {
                "claim_id": request.claim_id,
                "claim_version": request.claim_version,
                "request_id": request.request_id,
                "participant_id": participant.participant_id,
                "evidence_class": evidence_class.value,
                "authority_status": authority_context.get("status"),
                "authority_basis_count": len(
                    authority_context.get("authority_bases") or ()
                ),
            },
            flush=True,
        )

        builder = RawMetadataBuilder()
        payload_size = cls._canonical_payload_size(raw_payload)
        metadata = builder.build_external_participant(
            workspace_id=request.workspace_id,
            workspace_name=None,
            organization_id=None,
            content_hash=content_hash,
            payload_size=payload_size,
            synchronization_method="iean_external",
            synchronization_session=session.session_id,
            synchronization_batch=submission.submission_id,
            synchronization_sequence=1,
            additional_metadata=governance_metadata,
        )

        raw = RawEvidence(
            evidence_type=EvidenceType(evidence_class.value),
            metadata=metadata,
            status=EvidenceStatus.NEW,
            provider_ids=ProviderIdentifiers(external_id=submission.submission_id),
            raw_payload=dict(raw_payload),
            custom_fields={
                **dict(attestation_payload),
                **governance_metadata,
            },
            tags=["IEAN", "EXTERNAL_ATTESTATION", evidence_class.value],
        )
        raw.timing.created_at = submission.submitted_at or now
        raw.timing.observed_at = submission.submitted_at or now
        raw.timing.synchronized_at = now

        result = UniversalEvidenceSynchronizer().synchronize_one(
            raw,
            persist=True,
        )
        if result.has_errors or not result.succeeded:
            details = "; ".join(
                f"{error.stage}: {error.error}" for error in result.errors
            ) or "UEA synchronization did not produce a successful result."
            raise CanonicalizationUnavailable(details)

        if result.registry_records:
            canonical_evidence_id = result.registry_records[0].canonical_evidence_id
            registered_at = result.registry_records[0].registered_at
        else:
            # UEA may legitimately deduplicate against an already durable Registry
            # row. Resolve that existing canonical identity rather than treating a
            # successful deduplication as an IEAN failure.
            from app.services.evidence_registry_v2.persistence.database import (
                database_evidence_registry_persistence,
            )

            existing = database_evidence_registry_persistence.get_by_evidence_hash(
                content_hash,
                workspace_id=request.workspace_id,
            )
            if existing is None:
                raise CanonicalizationUnavailable(
                    "UEA returned no canonical Registry record for the IEAN submission."
                )
            canonical_evidence_id = existing.canonical_evidence_id
            registered_at = existing.registered_at

        return {
            "handoff_type": "IEAN_EXTERNAL_ATTESTATION",
            "submission_id": submission.submission_id,
            "request_id": request.request_id,
            "workspace_id": request.workspace_id,
            "claim_id": request.claim_id,
            "claim_version": request.claim_version,
            "semantic_evidence_class": evidence_class.value,
            "participant_id": participant.participant_id,
            "content_hash": content_hash,
            "canonical_evidence_id": canonical_evidence_id,
            "canonicalization_authority": "UEA",
            "publication_authority": "EVIDENCE_REGISTRY",
            "synchronization_id": result.synchronization_id,
            "registered_at": registered_at.isoformat(),
            "attestation": dict(attestation_payload),
        }

    @staticmethod
    def _canonical_payload_size(payload: Mapping[str, Any]) -> int:
        import json

        return len(
            json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                default=str,
            ).encode("utf-8")
        )


__all__ = ["IEANUEABridge"]
