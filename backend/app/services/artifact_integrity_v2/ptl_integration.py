"""PTL V2 bridge to the shared TTL artifact-integrity producer runtime.

PTL remains the authority for its internal artifact lifecycle, audience,
classification, approval and transaction. This adapter only registers the exact
final PDF/ZIP bytes and resolves shared immutable pointers on authorized reads.
It never publishes, shares, generates keys, commits a transaction or deletes a
preserved content-addressed original.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

from sqlalchemy import text
from uuid import UUID

from .contracts import SourceLineageReference
from .producer_runtime import (
    ArtifactIntegrityProducerRuntime,
    RUNTIME_SESSION_INFO_KEY,
    resolve_artifact_integrity_runtime,
)
from .storage_adapter import ContentAddressedArtifactStorage
from .registration import ProducerArtifactRegistration


class PTLArtifactIntegrityError(RuntimeError):
    """PTL artifact could not be safely registered or retrieved."""


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _safe_domain(value: Any, label: str) -> str:
    raw = str(value or "").strip().upper()
    normalized = re.sub(r"[^A-Z0-9_.-]+", "_", raw).strip("_.-")
    if not normalized or not re.match(r"^[A-Z][A-Z0-9_.-]{0,95}$", normalized):
        normalized = "PTL_" + _sha256_text(raw or label)[:24].upper()
    return normalized


def _safe_version(value: Any) -> str:
    raw = str(value or "").strip()
    if raw and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", raw):
        return raw
    return "V-" + _sha256_text(raw or "UNSPECIFIED")[:32]


def _source_ref_token(value: Any) -> str:
    # PTL display references often contain spaces, punctuation and Unicode.
    # The shared contract intentionally accepts opaque ASCII reference tokens.
    # Retain an irreversible stable digest without copying display text into the
    # signed lineage metadata.
    return "PTLREF-" + _sha256_text(str(value or "UNSPECIFIED"))


def build_ptl_registration_request(
    *,
    workspace_id: int,
    artifact_id: UUID,
    artifact_version: int,
    artifact_type: str,
    classification: str,
    actor_user_id: int,
    file_name: str,
    media_type: str,
    content: bytes,
    lineage: Mapping[str, Any] | None,
    renderer_metadata: Mapping[str, Any] | None = None,
    created_at: datetime | None = None,
) -> ProducerArtifactRegistration:
    """Build a strict producer request for one final PTL-issued deliverable.

    Only hash-pinned source references and the canonical PTL render snapshot
    enter the manifest lineage. Original source display labels/content remain in
    PTL's private source-lineage JSON and are not copied into manifest metadata.
    """
    artifact_type = str(artifact_type or "").strip().upper()
    if artifact_type not in {
        "VERIFICATION_CERTIFICATE",
        "ALLOCATOR_DUE_DILIGENCE_REPORT",
        "INSTITUTIONAL_CLAIM_REPORT",
        "EVIDENCE_BUNDLE",
        "INVESTIGATION_REPORT_PROJECTION",
    }:
        raise ValueError("unsupported PTL artifact type")
    if not isinstance(artifact_id, UUID):
        raise TypeError("artifact_id must be a UUID")
    if not isinstance(content, bytes) or not content:
        raise ValueError("PTL final artifact bytes must be non-empty")
    media = str(media_type or "").split(";", 1)[0].strip().lower()
    if media == "application/pdf" and not content.startswith(b"%PDF-"):
        raise ValueError("PTL PDF output does not begin with a PDF signature")
    if media == "application/zip" and not content.startswith(b"PK\x03\x04"):
        raise ValueError("PTL evidence bundle does not begin with a ZIP local-file signature")
    if media not in {"application/pdf", "application/zip"}:
        raise ValueError("PTL integrity registration supports only its PDF and ZIP deliverables")
    if isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int) or actor_user_id <= 0:
        raise ValueError("actor_user_id must be a positive TTL user id")

    source_lineage: list[SourceLineageReference] = []
    source_label_digests: list[str] = []
    unhashed_source_count = 0
    source_rows = (lineage or {}).get("sources", ()) if isinstance(lineage, Mapping) else ()
    if not isinstance(source_rows, (list, tuple)):
        raise TypeError("PTL source lineage sources must be a sequence")
    for source in source_rows:
        if not isinstance(source, Mapping):
            continue
        digest = source.get("content_sha256")
        if not digest:
            unhashed_source_count += 1
            continue
        digest = str(digest).strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("PTL source lineage contains a malformed SHA-256 digest")
        raw_ref = str(source.get("source_ref") or "UNSPECIFIED")
        source_label_digests.append(_sha256_text(raw_ref))
        source_lineage.append(SourceLineageReference(
            source_domain=_safe_domain(source.get("source_domain"), "PTL_SOURCE"),
            source_type=_safe_domain(source.get("object_type"), "PTL_SOURCE_OBJECT"),
            source_ref=_source_ref_token(raw_ref),
            source_version=_safe_version(source.get("source_version")),
            source_sha256=digest,
            relationship=_safe_domain(source.get("relationship"), "SUPPORTS"),
        ))

    snapshot_sha256 = None
    if isinstance(lineage, Mapping):
        snapshot_sha256 = lineage.get("snapshot_sha256")
    if snapshot_sha256:
        snapshot_sha256 = str(snapshot_sha256).strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", snapshot_sha256):
            raise ValueError("PTL canonical render snapshot hash is malformed")
        snapshot_ref = str(lineage.get("snapshot_ref") or f"PTL-ARTIFACT-{artifact_id}-V{artifact_version}")
        source_label_digests.append(_sha256_text(snapshot_ref))
        source_lineage.append(SourceLineageReference(
            source_domain="PUBLIC_TRUST_LAYER",
            source_type="CANONICAL_RENDER_SNAPSHOT",
            source_ref=_source_ref_token(snapshot_ref),
            source_version="1",
            source_sha256=snapshot_sha256,
            relationship="DERIVED_FROM",
        ))

    metadata: dict[str, Any] = {
        "ptl_artifact_type": artifact_type,
        "ptl_artifact_status": "GENERATED_INTERNAL_PREVIEW",
        "ptl_publication_authorized": False,
        "ptl_external_access_enabled": False,
        "ptl_source_reference_count": len(source_rows),
        "ptl_hash_pinned_source_count": len(source_lineage) - (1 if snapshot_sha256 else 0),
        "ptl_unhashed_source_reference_count": int(unhashed_source_count),
        "ptl_source_reference_label_sha256": sorted(source_label_digests),
        "ptl_render_input_sha256": snapshot_sha256 or "",
    }
    if renderer_metadata:
        # Only allow a bounded set of non-sensitive renderer facts.
        for key in ("renderer_id", "renderer_version", "engine_version", "layout_id", "layout_version"):
            value = renderer_metadata.get(key)
            if value is not None:
                metadata[f"ptl_{key}"] = str(value)[:256]

    return ProducerArtifactRegistration(
        workspace_id=workspace_id,
        producer_domain="PUBLIC_TRUST_LAYER",
        producer_kind=artifact_type,
        producer_artifact_ref=str(artifact_id),
        producer_version="PTL_ARTIFACT_SERVICE/1.0.0",
        artifact_version=artifact_version,
        artifact_role="PTL_INTERNAL_ARTIFACT",
        file_name=file_name,
        media_type=media,
        classification=classification,
        content=content,
        actor_user_id=actor_user_id,
        artifact_id=artifact_id,
        source_lineage=tuple(source_lineage),
        producer_metadata=metadata,
        created_at=created_at or datetime.now(timezone.utc),
    )



# PTL_AIV2_CROSS_DATABASE_REFERENCE_V1_0_0
_AIV2_PTL_REFERENCE_SELECT = text("""
    SELECT
        workspace_id,
        artifact_id,
        artifact_version,
        producer_domain,
        producer_kind,
        producer_artifact_ref,
        producer_version,
        artifact_role,
        classification,
        file_name,
        media_type,
        content_sha256,
        byte_length,
        manifest_sha256,
        signing_key_id,
        storage_provider,
        storage_key,
        storage_version_id,
        storage_immutable,
        actor_user_id
    FROM public.ttl_artifact_integrity_records_v2
    WHERE workspace_id = :workspace_id
      AND artifact_id = CAST(:artifact_id AS uuid)
      AND artifact_version = :artifact_version
      AND producer_domain = 'PUBLIC_TRUST_LAYER'
      AND producer_version = 'PTL_ARTIFACT_SERVICE/1.0.0'
      AND artifact_role = 'PTL_INTERNAL_ARTIFACT'
""")


def _mapping_value(row: Any, key: str) -> Any:
    try:
        return row[key]
    except (KeyError, TypeError):
        return getattr(row, key)


def _validate_ptl_aiv2_registration(
    runtime: ArtifactIntegrityProducerRuntime,
    request: ProducerArtifactRegistration,
    stored: Any,
    registration: Any,
) -> None:
    """Verify the exact AIV2 record on its own database before PTL can reference it.

    This is the cross-database integrity boundary. It deliberately reads through
    runtime.integrity_session, never through the PTL/Production session. The
    registration is checked while its AIV2 transaction and workspace RLS context
    are still active; the caller commits AIV2 only after this check succeeds.
    """
    if runtime.integrity_session is None or runtime.integrity_session is runtime.session:
        raise PTLArtifactIntegrityError(
            "PTL enforcement requires a distinct AIV2 persistence session"
        )
    if request.workspace_id != runtime.workspace_id:
        raise PTLArtifactIntegrityError("PTL workspace does not match the bound AIV2 runtime")
    if request.producer_domain != "PUBLIC_TRUST_LAYER":
        raise PTLArtifactIntegrityError("PTL registration has an invalid producer domain")
    if request.producer_version != "PTL_ARTIFACT_SERVICE/1.0.0":
        raise PTLArtifactIntegrityError("PTL registration has an unsupported producer contract version")
    if request.producer_artifact_ref != str(request.artifact_id):
        raise PTLArtifactIntegrityError("PTL producer reference does not match its artifact identity")
    if request.artifact_id is None:
        raise PTLArtifactIntegrityError("PTL registration requires its domain-owned artifact UUID")
    if request.artifact_role != "PTL_INTERNAL_ARTIFACT":
        raise PTLArtifactIntegrityError("PTL registration has an invalid artifact role")
    if not request.actor_user_id or int(request.actor_user_id) <= 0:
        raise PTLArtifactIntegrityError("PTL registration requires an authenticated actor identity")

    expected_sha256 = hashlib.sha256(request.content).hexdigest()
    expected_aiv2_storage_key = (
        f"workspaces/{request.workspace_id}/original/sha256/"
        f"{expected_sha256[:2]}/{expected_sha256}"
    )

    # The returned registration is not trusted merely because the storage call
    # returned. Verify its identity and signed-manifest reference first.
    try:
        registration_workspace = int(registration.workspace_id)
        registration_artifact_id = str(registration.artifact_id)
        registration_version = int(registration.artifact_version)
        manifest_sha256 = str(registration.manifest_sha256).strip().lower()
        signing_key_id = str(registration.signing_key_id).strip()
    except (AttributeError, TypeError, ValueError) as exc:
        raise PTLArtifactIntegrityError(
            "AIV2 registration response is incomplete or malformed"
        ) from exc

    if (
        registration_workspace != request.workspace_id
        or registration_artifact_id != str(request.artifact_id)
        or registration_version != request.artifact_version
    ):
        raise PTLArtifactIntegrityError(
            "AIV2 registration identity does not match the PTL workspace/artifact/version"
        )
    if not re.fullmatch(r"[0-9a-f]{64}", manifest_sha256):
        raise PTLArtifactIntegrityError("AIV2 returned a malformed signed-manifest SHA-256")
    if not signing_key_id or len(signing_key_id) > 96:
        raise PTLArtifactIntegrityError("AIV2 returned an invalid signing-key identity")

    # The shared storage pointer is opaque to PTL but must resolve to an immutable
    # CAS reference whose bytes are exactly the bytes registered by AIV2.
    pointer = str(getattr(stored, "key", "") or "")
    if not ContentAddressedArtifactStorage.is_shared_reference(pointer):
        raise PTLArtifactIntegrityError(
            "AIV2 storage did not return a shared content-addressed reference"
        )
    if not pointer.startswith("ttlcas1-") or ":" in pointer or "\\" in pointer or len(pointer) > 700:
        raise PTLArtifactIntegrityError("AIV2 returned a malformed PTL shared-storage reference")
    try:
        shared_storage = runtime.storage.shared
        pointer_reference = shared_storage._decode_pointer(pointer)
    except Exception as exc:
        raise PTLArtifactIntegrityError(
            "PTL shared-storage pointer could not be verified against the configured immutable provider"
        ) from exc
    if (
        pointer_reference.key != expected_aiv2_storage_key
        or not pointer_reference.version_id
        or pointer_reference.immutable is not True
    ):
        raise PTLArtifactIntegrityError(
            "PTL shared-storage pointer does not pin the exact workspace/content-addressed immutable object"
        )
    try:
        stored_sha256 = str(stored.sha256).strip().lower()
        stored_byte_length = int(stored.byte_length)
    except (AttributeError, TypeError, ValueError) as exc:
        raise PTLArtifactIntegrityError("AIV2 storage receipt is incomplete") from exc
    if stored_sha256 != expected_sha256 or stored_byte_length != len(request.content):
        raise PTLArtifactIntegrityError(
            "AIV2 storage receipt does not match the exact PTL final bytes"
        )

    # Read the newly registered row back from the AIV2 transaction itself. This
    # query is subject to AIV2 workspace RLS and cannot see the Production branch.
    result = runtime.integrity_session.execute(
        _AIV2_PTL_REFERENCE_SELECT,
        {
            "workspace_id": request.workspace_id,
            "artifact_id": str(request.artifact_id),
            "artifact_version": request.artifact_version,
        },
    )
    mappings = result.mappings() if callable(getattr(result, "mappings", None)) else result
    row = mappings.one_or_none() if callable(getattr(mappings, "one_or_none", None)) else None
    if row is None:
        raise PTLArtifactIntegrityError(
            "AIV2 registration is not visible in its own workspace-scoped persistence transaction"
        )

    expected = {
        "workspace_id": request.workspace_id,
        "artifact_id": str(request.artifact_id),
        "artifact_version": request.artifact_version,
        "producer_domain": "PUBLIC_TRUST_LAYER",
        "producer_kind": request.producer_kind,
        "producer_artifact_ref": str(request.artifact_id),
        "producer_version": "PTL_ARTIFACT_SERVICE/1.0.0",
        "artifact_role": "PTL_INTERNAL_ARTIFACT",
        "classification": request.classification,
        "file_name": request.file_name,
        "media_type": request.media_type,
        "content_sha256": expected_sha256,
        "byte_length": len(request.content),
        "manifest_sha256": manifest_sha256,
        "signing_key_id": signing_key_id,
        "storage_provider": str(pointer_reference.provider),
        "storage_key": expected_aiv2_storage_key,
        "storage_version_id": str(pointer_reference.version_id),
        "storage_immutable": True,
        "actor_user_id": request.actor_user_id,
    }
    mismatches: list[str] = []
    for field, expected_value in expected.items():
        observed = _mapping_value(row, field)
        if field in {"workspace_id", "artifact_version", "byte_length", "actor_user_id"} and observed is not None:
            observed = int(observed)
        elif field in {
            "artifact_id", "manifest_sha256", "signing_key_id", "content_sha256",
            "producer_domain", "producer_kind", "producer_artifact_ref",
            "producer_version", "artifact_role", "classification", "file_name",
            "media_type", "storage_provider", "storage_key", "storage_version_id",
        } and observed is not None:
            observed = str(observed).strip()
        if field in {"manifest_sha256", "content_sha256"} and observed is not None:
            observed = observed.lower()
        if field == "storage_immutable" and observed is not None:
            observed = bool(observed)
        if observed != expected_value:
            mismatches.append(field)
    if mismatches:
        raise PTLArtifactIntegrityError(
            "AIV2 committed-reference precondition failed for fields: " + ", ".join(mismatches)
        )


@dataclass(frozen=True, slots=True)
class PTLCrossDatabaseReferenceFinding:
    finding_code: str
    workspace_id: int
    artifact_id: str | None
    artifact_version: int | None
    integrity_artifact_id: str | None
    mismatched_fields: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PTLCrossDatabaseReconciliationReport:
    """Read-only comparison of one authorized workspace's PTL links to AIV2 records."""

    workspace_id: int
    ptl_linked_count: int
    aiv2_ptl_registration_count: int
    matched_count: int
    legacy_unlinked_count: int
    findings: tuple[PTLCrossDatabaseReferenceFinding, ...]

    @property
    def clean(self) -> bool:
        return not self.findings


def reconcile_ptl_aiv2_cross_database_references(
    ptl_session: Any,
    integrity_session: Any,
    *,
    workspace_id: int,
    runtime: ArtifactIntegrityProducerRuntime,
) -> PTLCrossDatabaseReconciliationReport:
    """Read-only reconciliation of one workspace across the two database sessions.

    The runtime binds the exact PTL session, AIV2 session, workspace and
    configured shared-storage provider. Both caller-owned transactions must be
    read-only REPEATABLE READ or SERIALIZABLE snapshots with matching verified
    ``ttl.workspace_id`` values. The caller retains transaction ownership.
    """
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
        raise ValueError("workspace_id must be a positive integer")
    if ptl_session is integrity_session:
        raise PTLArtifactIntegrityError("Cross-database reconciliation requires independent sessions")
    if not isinstance(runtime, ArtifactIntegrityProducerRuntime):
        raise PTLArtifactIntegrityError("Cross-database reconciliation requires its request-bound AIV2 runtime")
    if (
        runtime.session is not ptl_session
        or runtime.integrity_session is not integrity_session
        or runtime.workspace_id != workspace_id
    ):
        raise PTLArtifactIntegrityError("Cross-database reconciliation runtime/session/workspace binding mismatch")
    ptl_info = getattr(ptl_session, "info", None)
    if not isinstance(ptl_info, dict) or ptl_info.get(RUNTIME_SESSION_INFO_KEY) is not runtime:
        raise PTLArtifactIntegrityError("PTL session does not contain the supplied verified AIV2 runtime binding")
    shared_storage = getattr(runtime.storage, "shared", None)
    if not callable(getattr(shared_storage, "_decode_pointer", None)):
        raise PTLArtifactIntegrityError("Cross-database reconciliation has no approved shared-pointer decoder")

    # Both databases must expose a verified transaction-local workspace scope.
    # A matching function argument alone is not authorization: RLS context must
    # independently bind each session to the same workspace. Repeatable-read
    # snapshots prevent each database from changing midway through its scan.
    for label, session in (("PTL", ptl_session), ("AIV2", integrity_session)):
        scope = session.execute(text("""
            SELECT
                NULLIF(current_setting('ttl.workspace_id', true), '')::integer AS workspace_id,
                current_setting('transaction_isolation') AS transaction_isolation,
                current_setting('transaction_read_only') AS transaction_read_only
        """)).mappings().one()
        if scope["workspace_id"] is None or int(scope["workspace_id"]) != workspace_id:
            raise PTLArtifactIntegrityError(
                f"{label} reconciliation session is not bound to the requested workspace"
            )
        if str(scope["transaction_isolation"]).strip().lower() not in {
            "repeatable read", "serializable"
        }:
            raise PTLArtifactIntegrityError(
                f"{label} reconciliation requires a REPEATABLE READ or SERIALIZABLE transaction"
            )
        if str(scope["transaction_read_only"]).strip().lower() != "on":
            raise PTLArtifactIntegrityError(
                f"{label} reconciliation requires a READ ONLY transaction"
            )

    from app.models.public_trust_layer_v2 import PTLArtifactV2

    ptl_rows = (
        ptl_session.query(PTLArtifactV2)
        .filter(PTLArtifactV2.workspace_id == workspace_id)
        .all()
    )
    # Query only the authorized workspace's PTL producer registrations from
    # the independently RLS-bound AIV2 session.
    aiv2_result = integrity_session.execute(text("""
        SELECT workspace_id, artifact_id, artifact_version, producer_domain,
               producer_kind, producer_artifact_ref, producer_version, artifact_role,
               classification, file_name, media_type, content_sha256, byte_length,
               manifest_sha256, signing_key_id, storage_provider, storage_key,
               storage_version_id, storage_immutable, actor_user_id
        FROM public.ttl_artifact_integrity_records_v2
        WHERE workspace_id = :workspace_id
          AND producer_domain = 'PUBLIC_TRUST_LAYER'
          AND producer_version = 'PTL_ARTIFACT_SERVICE/1.0.0'
          AND artifact_role = 'PTL_INTERNAL_ARTIFACT'
        ORDER BY artifact_id, artifact_version
    """), {"workspace_id": workspace_id})
    mapped = aiv2_result.mappings()
    aiv2_rows = list(mapped.all())

    def _row_key(row: Any) -> tuple[str, int]:
        return str(_mapping_value(row, "artifact_id")), int(_mapping_value(row, "artifact_version"))

    aiv2_by_key = {_row_key(row): row for row in aiv2_rows}
    referenced_keys: set[tuple[str, int]] = set()
    findings: list[PTLCrossDatabaseReferenceFinding] = []
    linked_count = 0
    legacy_unlinked_count = 0
    matched_count = 0

    for ptl_row in ptl_rows:
        link_values = (
            ptl_row.integrity_artifact_id,
            ptl_row.integrity_artifact_version,
            ptl_row.integrity_manifest_sha256,
            ptl_row.integrity_signing_key_id,
        )
        if all(value is None for value in link_values):
            legacy_unlinked_count += 1
            continue
        linked_count += 1
        if any(value is None for value in link_values):
            findings.append(PTLCrossDatabaseReferenceFinding(
                "PTL_PARTIAL_INTEGRITY_REFERENCE",
                workspace_id, str(ptl_row.artifact_id), int(ptl_row.artifact_version),
                str(ptl_row.integrity_artifact_id) if ptl_row.integrity_artifact_id else None,
            ))
            continue

        key = (str(ptl_row.integrity_artifact_id), int(ptl_row.integrity_artifact_version))
        referenced_keys.add(key)
        record = aiv2_by_key.get(key)
        if record is None:
            findings.append(PTLCrossDatabaseReferenceFinding(
                "PTL_REFERENCE_MISSING_AIV2_REGISTRATION",
                workspace_id, str(ptl_row.artifact_id), int(ptl_row.artifact_version), key[0],
            ))
            continue

        pointer_reference = None
        try:
            pointer_reference = shared_storage._decode_pointer(str(ptl_row.storage_key or ""))
        except Exception:
            pass

        expected = {
            "workspace_id": workspace_id,
            "artifact_id": key[0],
            "artifact_version": key[1],
            "producer_domain": "PUBLIC_TRUST_LAYER",
            "producer_kind": ptl_row.artifact_type,
            "producer_artifact_ref": str(ptl_row.artifact_id),
            "producer_version": "PTL_ARTIFACT_SERVICE/1.0.0",
            "artifact_role": "PTL_INTERNAL_ARTIFACT",
            "classification": ptl_row.classification,
            "file_name": ptl_row.file_name,
            "media_type": ptl_row.media_type,
            "content_sha256": str(ptl_row.content_sha256).strip().lower(),
            "byte_length": int(ptl_row.byte_length),
            "manifest_sha256": str(ptl_row.integrity_manifest_sha256).strip().lower(),
            "signing_key_id": str(ptl_row.integrity_signing_key_id).strip(),
            "storage_provider": str(getattr(pointer_reference, "provider", "") or ""),
            "storage_key": (
                f"workspaces/{workspace_id}/original/sha256/"
                f"{str(ptl_row.content_sha256).strip().lower()[:2]}/"
                f"{str(ptl_row.content_sha256).strip().lower()}"
            ),
            "storage_version_id": str(getattr(pointer_reference, "version_id", "") or ""),
            "storage_immutable": True,
            "actor_user_id": int(ptl_row.created_by_user_id),
        }
        mismatch_fields: list[str] = []
        # AIV2 artifact_id is resolved through the explicit PTL link. It is not
        # assumed to equal the PTL domain artifact UUID; the authoritative
        # producer_artifact_ref binds the AIV2 row back to the PTL artifact.
        for field, expected_value in expected.items():
            observed = _mapping_value(record, field)
            if field in {"workspace_id", "artifact_version", "byte_length", "actor_user_id"} and observed is not None:
                observed = int(observed)
            elif observed is not None:
                observed = str(observed).strip()
            if field in {"content_sha256", "manifest_sha256"} and observed is not None:
                observed = observed.lower()
            if field == "storage_immutable" and observed is not None:
                observed = bool(observed)
            if observed != expected_value:
                mismatch_fields.append(field)
        if pointer_reference is None or not str(ptl_row.storage_key or "").startswith("ttlcas1-"):
            mismatch_fields.append("ptl_storage_key")
        if mismatch_fields:
            findings.append(PTLCrossDatabaseReferenceFinding(
                "PTL_AIV2_REFERENCE_METADATA_MISMATCH",
                workspace_id, str(ptl_row.artifact_id), int(ptl_row.artifact_version),
                key[0], tuple(sorted(set(mismatch_fields))),
            ))
        else:
            matched_count += 1

    for record in aiv2_rows:
        key = _row_key(record)
        if key not in referenced_keys:
            findings.append(PTLCrossDatabaseReferenceFinding(
                "AIV2_PTL_REGISTRATION_WITHOUT_PTL_REFERENCE",
                workspace_id,
                str(_mapping_value(record, "producer_artifact_ref") or "") or None,
                int(_mapping_value(record, "artifact_version")),
                key[0],
            ))

    return PTLCrossDatabaseReconciliationReport(
        workspace_id=workspace_id,
        ptl_linked_count=linked_count,
        aiv2_ptl_registration_count=len(aiv2_rows),
        matched_count=matched_count,
        legacy_unlinked_count=legacy_unlinked_count,
        findings=tuple(findings),
    )


def register_and_store_ptl_artifact(
    runtime: ArtifactIntegrityProducerRuntime,
    request: ProducerArtifactRegistration,
    logical_storage_key: str,
):
    """Register, verify on the AIV2 database, then commit and return the PTL pointer.

    PTL and AIV2 are intentionally separate PostgreSQL transactions/branches.
    The AIV2 registration is authoritative; exact linkage is verified through
    its own RLS-bound session before the Production PTL row stores the reference.
    """
    if not isinstance(runtime, ArtifactIntegrityProducerRuntime):
        raise TypeError("runtime must be ArtifactIntegrityProducerRuntime")
    if request.workspace_id != runtime.workspace_id:
        raise PTLArtifactIntegrityError("PTL workspace does not match the bound integrity runtime")
    try:
        stored, registration = runtime.register_and_store(request, logical_storage_key)
        _validate_ptl_aiv2_registration(runtime, request, stored, registration)
        # The independently committed immutable AIV2 registration is verified
        # before the PTL transaction is allowed to persist its cross-database link.
        runtime.commit_integrity()
    except Exception:
        runtime.rollback_integrity()
        raise
    return stored, registration


def resolve_ptl_runtime_for_registration(session: Any, workspace_id: int):
    """Resolve the request-bound runtime; ENFORCE fails closed when absent."""
    return resolve_artifact_integrity_runtime(session, workspace_id)


def read_ptl_artifact_bytes(
    storage_key: str,
    *,
    workspace_id: int,
    session: Any,
    legacy_storage: Any,
) -> bytes:
    """Read shared pointers only through the matching bound runtime.

    Historical PTL-local storage keys continue to use the legacy adapter.
    A shared pointer is never passed to LocalArtifactStorage, including when the
    global write mode is disabled, because a stored shared reference requires
    the exact original immutable provider/version.
    """
    if ContentAddressedArtifactStorage.is_shared_reference(storage_key):
        info = getattr(session, "info", None)
        runtime = info.get(RUNTIME_SESSION_INFO_KEY) if isinstance(info, dict) else None
        if runtime is None:
            raise PTLArtifactIntegrityError("shared PTL artifact pointer requires its bound integrity storage runtime")
        if not isinstance(runtime, ArtifactIntegrityProducerRuntime):
            raise PTLArtifactIntegrityError("bound PTL integrity runtime has an unsupported type")
        if runtime.session is not session or runtime.workspace_id != workspace_id:
            raise PTLArtifactIntegrityError("bound PTL integrity runtime session/workspace mismatch")
        try:
            return runtime.storage.get(storage_key)
        except Exception as exc:
            raise PTLArtifactIntegrityError("shared PTL artifact original bytes are unavailable") from exc
    return legacy_storage.get(storage_key)


def is_shared_ptl_pointer(storage_key: str) -> bool:
    return ContentAddressedArtifactStorage.is_shared_reference(storage_key)


__all__ = [
    "PTLArtifactIntegrityError",
    "build_ptl_registration_request",
    "register_and_store_ptl_artifact",
    "resolve_ptl_runtime_for_registration",
    "read_ptl_artifact_bytes",
    "is_shared_ptl_pointer",
    "PTLCrossDatabaseReferenceFinding",
    "PTLCrossDatabaseReconciliationReport",
    "reconcile_ptl_aiv2_cross_database_references",
]
