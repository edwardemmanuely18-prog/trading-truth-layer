"""Shared runtime and Reporting V2 producer-registration bridge.

The application supplies an approved private-key signer and an immutable blob
provider. This module never creates signing keys, chooses a storage provider, or
enables ENFORCE mode. Producer adapters explicitly commit only the independent
Artifact Integrity transaction; Production transaction ownership stays upstream.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from .integration_mode import ArtifactIntegrityConfigurationError, ArtifactIntegrityCoordinator, ArtifactIntegrityMode
from .preservation import ArtifactPreservationService
from .registration import ArtifactIntegrityRegistrationService, ProducerArtifactRegistration
from .storage_adapter import ContentAddressedArtifactStorage, IntegrityBackedArtifactStorage
from .contracts import SourceLineageReference

RUNTIME_SESSION_INFO_KEY = "ttl_artifact_integrity_producer_runtime_v2"


class ProducerRuntimeError(RuntimeError):
    """Producer runtime is absent, mis-scoped, or incompatible with enforcement."""


@dataclass(frozen=True, slots=True)
class ReportArtifactRegistrationContext:
    """Explicit producer identity required before a Reporting V2 artifact is registered."""

    workspace_id: int
    artifact_version: int
    artifact_role: str = "REPORT_OUTPUT"
    classification: str | None = None
    producer_domain: str | None = None
    producer_kind: str | None = None
    producer_artifact_ref: str | None = None
    producer_version: str | None = None
    actor_user_id: int | None = None
    producer_metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if isinstance(self.workspace_id, bool) or not isinstance(self.workspace_id, int) or self.workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer")
        if isinstance(self.artifact_version, bool) or not isinstance(self.artifact_version, int) or self.artifact_version <= 0:
            raise ValueError("artifact_version must be a positive integer")
        if self.actor_user_id is not None and (
            isinstance(self.actor_user_id, bool) or not isinstance(self.actor_user_id, int) or self.actor_user_id <= 0
        ):
            raise ValueError("actor_user_id must be a positive integer or None")
        if not isinstance(self.producer_metadata, Mapping):
            raise TypeError("producer_metadata must be a mapping")


def _identifier(value: Any, label: str) -> str:
    raw = str(value or "").strip()
    normalized = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw).strip("_.-").upper()
    if not normalized or not re.fullmatch(r"[A-Z][A-Z0-9_.-]{0,95}", normalized):
        raise ValueError(f"{label} cannot be normalized to a TTL producer identifier")
    return normalized


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip().upper()


def build_report_registration_request(rendered: Any, document: Any, context: ReportArtifactRegistrationContext) -> ProducerArtifactRegistration:
    """Map a rendered Reporting V2 artifact to the canonical producer contract.

    Only source references with authoritative SHA-256 values enter signed source
    lineage. Unhashed lineage count is retained as a non-secret completeness
    indicator; source content is never copied into producer metadata.
    """
    if not isinstance(context, ReportArtifactRegistrationContext):
        raise TypeError("context must be ReportArtifactRegistrationContext")
    metadata = document.metadata
    classification = context.classification or _enum_value(metadata.classification)
    if classification not in {"INTERNAL", "CONFIDENTIAL", "RESTRICTED"}:
        raise ValueError("TTL-issued integrity registration does not permit PUBLIC classification")

    lineage_contract = document.source_lineage
    lineage: list[SourceLineageReference] = []
    unhashed_count = 0
    for source in tuple(getattr(lineage_contract, "sources", ()) or ()):
        digest = getattr(source, "content_sha256", None)
        if not digest:
            unhashed_count += 1
            continue
        lineage.append(SourceLineageReference(
            source_domain=_identifier(getattr(source, "source_domain", ""), "source_domain"),
            source_type=_identifier(getattr(source, "object_type", "SOURCE"), "source_type"),
            source_ref=str(source.source_ref),
            source_version=str(source.source_version),
            source_sha256=str(digest).lower(),
            relationship=_identifier(getattr(source, "relationship", "SUPPORTS"), "relationship"),
        ))

    snapshot_ref = str(getattr(lineage_contract, "snapshot_ref", "") or "").strip()
    snapshot_sha256 = getattr(lineage_contract, "snapshot_sha256", None)
    if snapshot_sha256:
        lineage.append(SourceLineageReference(
            source_domain=_identifier(getattr(metadata, "domain", "REPORTING"), "source_domain"),
            source_type="CANONICAL_SNAPSHOT",
            source_ref=snapshot_ref,
            source_version="1",
            source_sha256=str(snapshot_sha256).lower(),
            relationship="DERIVED_FROM",
        ))

    producer_metadata = dict(context.producer_metadata)
    producer_metadata.update({
        "report_type": str(metadata.report_type),
        "report_domain": str(metadata.domain),
        "layout_id": str(document.layout_id),
        "layout_version": str(document.layout_version),
        "report_schema_version": str(document.schema_version),
        "source_snapshot_ref": snapshot_ref,
        "unhashed_source_reference_count": int(unhashed_count),
    })
    if snapshot_sha256:
        producer_metadata["source_snapshot_sha256"] = str(snapshot_sha256).lower()

    return ProducerArtifactRegistration(
        workspace_id=context.workspace_id,
        producer_domain=_identifier(context.producer_domain or metadata.domain, "producer_domain"),
        producer_kind=_identifier(context.producer_kind or metadata.report_type, "producer_kind"),
        producer_artifact_ref=str(context.producer_artifact_ref or metadata.report_id),
        producer_version=str(context.producer_version or (
            f"REPORTING_V2/{document.schema_version}/{document.layout_id}/{document.layout_version}"
        )),
        artifact_version=context.artifact_version,
        artifact_role=context.artifact_role,
        file_name=str(rendered.file_name),
        media_type=str(rendered.media_type),
        classification=classification,
        content=rendered.content,
        actor_user_id=context.actor_user_id,
        source_lineage=tuple(lineage),
        producer_metadata=producer_metadata,
        created_at=rendered.rendered_at,
    )


@dataclass(frozen=True, slots=True)
class ArtifactIntegrityProducerRuntime:
    """Session- and workspace-bound registration/storage runtime for V2 producers."""

    # ``session`` is the authenticated Production request session used only as
    # the exact request-binding key. ``integrity_session`` owns AIV2 persistence.
    session: Any
    workspace_id: int
    registrar: ArtifactIntegrityRegistrationService
    storage: IntegrityBackedArtifactStorage
    coordinator: ArtifactIntegrityCoordinator
    integrity_session: Any | None = None

    def __post_init__(self) -> None:
        if isinstance(self.workspace_id, bool) or not isinstance(self.workspace_id, int) or self.workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer")
        if getattr(self.session, "info", None) is None:
            raise TypeError("runtime request session must expose SQLAlchemy Session.info")
        if self.integrity_session is None:
            # Compatibility for existing read-only runtime bindings and unit
            # doubles that bind only the request Session. ENFORCE-mode request
            # bootstrap separately requires an explicit independent SQLAlchemy
            # Session before it can construct a production runtime.
            object.__setattr__(self, "integrity_session", self.session)
        elif not callable(getattr(self.integrity_session, "execute", None)):
            raise TypeError("runtime integrity session must provide SQLAlchemy execute")
        if not callable(getattr(self.registrar, "register", None)):
            raise TypeError("registrar must implement register")
        if not isinstance(self.storage, IntegrityBackedArtifactStorage):
            raise TypeError("storage must be IntegrityBackedArtifactStorage")
        if not isinstance(self.coordinator, ArtifactIntegrityCoordinator) or not self.coordinator.enabled:
            raise ValueError("producer runtime requires an ENFORCE ArtifactIntegrityCoordinator")

    def commit_integrity(self) -> None:
        """Commit only the independent AIV2 transaction.

        This is intentionally not an atomic commit with Production. A preserved
        registration may remain if a later Production commit fails; such records
        are immutable evidence and must be handled by explicit reconciliation.
        """
        commit = getattr(self.integrity_session, "commit", None)
        if not callable(commit):
            raise ProducerRuntimeError("Artifact Integrity persistence Session cannot commit")
        commit()

    def rollback_integrity(self) -> None:
        rollback = getattr(self.integrity_session, "rollback", None)
        if callable(rollback):
            rollback()

    def register(self, request: ProducerArtifactRegistration):
        if request.workspace_id != self.workspace_id:
            raise ProducerRuntimeError("producer request workspace does not match the bound runtime")
        return self.coordinator.register(request)

    def register_and_store(self, request: ProducerArtifactRegistration, logical_storage_key: str):
        """Register first, then preserve bytes; caller explicitly commits AIV2 independently."""
        result = self.register(request)
        stored = self.storage.put(logical_storage_key, request.content, request.media_type)
        if stored.sha256.lower() != result_content_sha256(request.content) or stored.byte_length != len(request.content):
            raise ProducerRuntimeError("shared storage adapter returned bytes inconsistent with registered artifact")
        return stored, result


def result_content_sha256(content: bytes) -> str:
    from hashlib import sha256
    return sha256(content).hexdigest()


def create_artifact_integrity_producer_runtime(
    session: Any,
    workspace_id: int,
    *,
    immutable_store: Any,
    signer: Any,
    legacy_storage: Any,
    allow_application_append_only: bool = False,
    integrity_session: Any | None = None,
) -> ArtifactIntegrityProducerRuntime:
    """Compose a workspace runtime around application-supplied storage and signer.

    Production callers must supply a provider-retention-locked store. This
    builder never creates key material or mutates key lifecycle records.
    """
    from .registration import ArtifactIntegrityRegistrationService

    shared = ContentAddressedArtifactStorage(
        workspace_id, immutable_store, allow_application_append_only=allow_application_append_only,
    )
    preservation = ArtifactPreservationService(
        immutable_store, allow_application_append_only=allow_application_append_only,
    )
    persistence_session = integrity_session if integrity_session is not None else session
    registrar = ArtifactIntegrityRegistrationService(
        persistence_session, preservation=preservation, signer=signer,
    )
    storage = IntegrityBackedArtifactStorage(shared, legacy_storage)
    coordinator = ArtifactIntegrityCoordinator(ArtifactIntegrityMode.ENFORCE, registrar)
    return ArtifactIntegrityProducerRuntime(
        session, workspace_id, registrar, storage, coordinator,
        integrity_session=persistence_session,
    )


def bind_artifact_integrity_runtime(session: Any, runtime: ArtifactIntegrityProducerRuntime) -> None:
    """Bind one exact session/workspace runtime; conflicting rebinding is refused."""
    if not isinstance(runtime, ArtifactIntegrityProducerRuntime) or runtime.session is not session:
        raise ProducerRuntimeError("runtime must be constructed for the exact SQLAlchemy session")
    current = session.info.get(RUNTIME_SESSION_INFO_KEY)
    if current is not None and current is not runtime:
        if current.workspace_id != runtime.workspace_id:
            raise ProducerRuntimeError("session is already bound to a different workspace runtime")
        raise ProducerRuntimeError("session runtime cannot be silently replaced")
    session.info[RUNTIME_SESSION_INFO_KEY] = runtime


def resolve_artifact_integrity_runtime(session: Any, workspace_id: int) -> ArtifactIntegrityProducerRuntime | None:
    """Resolve the request-bound runtime according to the global mode flag."""
    raw_mode = os.environ.get("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED").strip().upper()
    try:
        mode = ArtifactIntegrityMode(raw_mode)
    except ValueError as exc:
        raise ArtifactIntegrityConfigurationError(
            "TTL_ARTIFACT_INTEGRITY_V2_MODE must be DISABLED or ENFORCE"
        ) from exc
    if mode is ArtifactIntegrityMode.DISABLED:
        return None
    info = getattr(session, "info", None)
    runtime = info.get(RUNTIME_SESSION_INFO_KEY) if isinstance(info, dict) else None
    if runtime is None:
        raise ArtifactIntegrityConfigurationError(
            "ENFORCE mode requires a request-bound retention-locked artifact integrity runtime"
        )
    if not isinstance(runtime, ArtifactIntegrityProducerRuntime):
        raise ArtifactIntegrityConfigurationError("bound artifact integrity runtime has an unsupported type")
    if runtime.session is not session or runtime.workspace_id != workspace_id:
        raise ArtifactIntegrityConfigurationError("bound artifact integrity runtime session/workspace mismatch")
    return runtime


__all__ = [
    "ArtifactIntegrityProducerRuntime", "ProducerRuntimeError", "RUNTIME_SESSION_INFO_KEY",
    "ReportArtifactRegistrationContext", "bind_artifact_integrity_runtime",
    "build_report_registration_request", "create_artifact_integrity_producer_runtime",
    "resolve_artifact_integrity_runtime",
]
