"""Append-only SQLAlchemy repository for shared artifact integrity records.

The caller owns the SQLAlchemy transaction and must already have established
an authenticated, verified workspace RLS context. This repository never sets
or elevates RLS context and never commits a transaction itself.
"""
from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

from .canonical import canonical_json_bytes, canonical_json_sha256
from .contracts import SignedArtifactManifest


_EVENT_TYPE_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")


_INSERT_RECORD = text("""
INSERT INTO public.ttl_artifact_integrity_records_v2 (
    workspace_id, artifact_id, artifact_version, registration_key,
    producer_domain, producer_kind, producer_artifact_ref, producer_version,
    artifact_role, file_name, media_type, classification, byte_length,
    content_sha256, canonical_content_sha256, manifest_schema_id,
    manifest_schema_version, manifest_json, manifest_sha256,
    signature_algorithm, signing_key_id, manifest_signature_base64,
    storage_provider, storage_key, storage_version_id, storage_immutable,
    source_lineage_json, producer_metadata_json, actor_user_id
) VALUES (
    :workspace_id, :artifact_id, :artifact_version, :registration_key,
    :producer_domain, :producer_kind, :producer_artifact_ref, :producer_version,
    :artifact_role, :file_name, :media_type, :classification, :byte_length,
    :content_sha256, :canonical_content_sha256, :manifest_schema_id,
    :manifest_schema_version, CAST(:manifest_json AS jsonb), :manifest_sha256,
    :signature_algorithm, :signing_key_id, :manifest_signature_base64,
    :storage_provider, :storage_key, :storage_version_id, TRUE,
    CAST(:source_lineage_json AS jsonb), CAST(:producer_metadata_json AS jsonb), :actor_user_id
)
""")

_INSERT_COMPONENT = text("""
INSERT INTO public.ttl_artifact_integrity_components_v2 (
    workspace_id, artifact_id, artifact_version, component_id,
    component_type, component_path, ordinal, byte_length, media_type,
    content_sha256, canonical_sha256, metadata_json
) VALUES (
    :workspace_id, :artifact_id, :artifact_version, :component_id,
    :component_type, :component_path, :ordinal, :byte_length, :media_type,
    :content_sha256, :canonical_sha256, CAST(:metadata_json AS jsonb)
)
""")

_INSERT_EVENT = text("""
INSERT INTO public.ttl_artifact_integrity_events_v2 (
    event_id, workspace_id, artifact_id, artifact_version, event_type,
    event_payload_json, event_sha256, actor_user_id
) VALUES (
    :event_id, :workspace_id, :artifact_id, :artifact_version, :event_type,
    CAST(:event_payload_json AS jsonb), :event_sha256, :actor_user_id
)
""")


class ArtifactIntegrityRepository:
    """Persist a manifest and its component fingerprints in one caller transaction."""

    def __init__(self, session: Session) -> None:
        if not callable(getattr(session, "execute", None)):
            raise TypeError("session must provide the synchronous SQLAlchemy execute interface")
        self._session = session

    def insert_registration(
        self,
        signed_manifest: SignedArtifactManifest,
        *,
        registration_key: UUID,
        actor_user_id: int | None,
    ) -> UUID:
        if not isinstance(signed_manifest, SignedArtifactManifest):
            raise TypeError("signed_manifest must be a SignedArtifactManifest")
        if not isinstance(registration_key, UUID):
            raise TypeError("registration_key must be a UUID")
        if actor_user_id is not None and (isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int) or actor_user_id <= 0):
            raise ValueError("actor_user_id must be a positive integer or None")

        manifest = signed_manifest.manifest
        identity = manifest.identity
        manifest_dict = json.loads(canonical_json_bytes(manifest).decode("utf-8"))
        recomputed_manifest_hash = canonical_json_sha256(manifest)
        if recomputed_manifest_hash != signed_manifest.manifest_sha256:
            raise ValueError("manifest_sha256 does not match the canonical manifest payload")

        source_lineage = [json.loads(canonical_json_bytes(item).decode("utf-8")) for item in manifest.source_lineage]
        self._session.execute(_INSERT_RECORD, {
            "workspace_id": identity.workspace_id,
            "artifact_id": identity.artifact_id,
            "artifact_version": identity.artifact_version,
            "registration_key": registration_key,
            "producer_domain": identity.producer_domain,
            "producer_kind": identity.producer_kind,
            "producer_artifact_ref": identity.producer_artifact_ref,
            "producer_version": identity.producer_version,
            "artifact_role": manifest.artifact_role,
            "file_name": manifest.file_name,
            "media_type": manifest.media_type,
            "classification": manifest.classification,
            "byte_length": manifest.byte_length,
            "content_sha256": manifest.content_sha256,
            "canonical_content_sha256": manifest.canonical_content_sha256,
            "manifest_schema_id": manifest.schema_id,
            "manifest_schema_version": manifest.schema_version,
            "manifest_json": json.dumps(manifest_dict, ensure_ascii=False, separators=(",", ":")),
            "manifest_sha256": signed_manifest.manifest_sha256,
            "signature_algorithm": signed_manifest.signature_algorithm,
            "signing_key_id": signed_manifest.signing_key_id,
            "manifest_signature_base64": signed_manifest.signature_base64,
            "storage_provider": manifest.storage_reference.provider,
            "storage_key": manifest.storage_reference.key,
            "storage_version_id": manifest.storage_reference.version_id,
            "source_lineage_json": json.dumps(source_lineage, ensure_ascii=False, separators=(",", ":")),
            "producer_metadata_json": json.dumps(dict(manifest.producer_metadata), ensure_ascii=False, separators=(",", ":")),
            "actor_user_id": actor_user_id,
        })

        for component in manifest.components:
            self._session.execute(_INSERT_COMPONENT, {
                "workspace_id": identity.workspace_id,
                "artifact_id": identity.artifact_id,
                "artifact_version": identity.artifact_version,
                "component_id": component.component_id,
                "component_type": component.component_type,
                "component_path": component.component_path,
                "ordinal": component.ordinal,
                "byte_length": component.byte_length,
                "media_type": component.media_type,
                "content_sha256": component.content_sha256,
                "canonical_sha256": component.canonical_sha256,
                "metadata_json": json.dumps(dict(component.metadata), ensure_ascii=False, separators=(",", ":")),
            })

        event_id = uuid4()
        event_payload = {
            "registration_key": str(registration_key),
            "manifest_sha256": signed_manifest.manifest_sha256,
            "signing_key_id": signed_manifest.signing_key_id,
            "component_count": len(manifest.components),
        }
        event_hash_payload = {
            "event_id": str(event_id),
            "workspace_id": identity.workspace_id,
            "artifact_id": str(identity.artifact_id),
            "artifact_version": identity.artifact_version,
            "event_type": "REGISTERED",
            "event_payload": event_payload,
            "actor_user_id": actor_user_id,
        }
        self._session.execute(_INSERT_EVENT, {
            "event_id": event_id,
            "workspace_id": identity.workspace_id,
            "artifact_id": identity.artifact_id,
            "artifact_version": identity.artifact_version,
            "event_type": "REGISTERED",
            "event_payload_json": json.dumps(event_payload, separators=(",", ":")),
            "event_sha256": canonical_json_sha256(event_hash_payload),
            "actor_user_id": actor_user_id,
        })
        return event_id

    def append_event(
        self,
        *,
        workspace_id: int,
        artifact_id: UUID,
        artifact_version: int,
        event_type: str,
        event_payload: dict[str, Any],
        actor_user_id: int | None,
    ) -> UUID:
        if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
            raise ValueError("workspace_id must be a positive integer")
        if not isinstance(artifact_id, UUID):
            raise TypeError("artifact_id must be a UUID")
        if isinstance(artifact_version, bool) or not isinstance(artifact_version, int) or artifact_version <= 0:
            raise ValueError("artifact_version must be a positive integer")
        if actor_user_id is not None and (isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int) or actor_user_id <= 0):
            raise ValueError("actor_user_id must be a positive integer or None")
        if not isinstance(event_type, str):
            raise TypeError("event_type must be a string")
        normalized_type = event_type.strip().upper()
        if not _EVENT_TYPE_RE.fullmatch(normalized_type):
            raise ValueError("event_type must match the database format: 3-64 uppercase letters, digits or underscores")
        if not isinstance(event_payload, dict):
            raise TypeError("event_payload must be a dictionary")
        event_id = uuid4()
        payload = {
            "event_id": str(event_id),
            "workspace_id": workspace_id,
            "artifact_id": str(artifact_id),
            "artifact_version": artifact_version,
            "event_type": normalized_type,
            "event_payload": event_payload,
            "actor_user_id": actor_user_id,
        }
        self._session.execute(_INSERT_EVENT, {
            "event_id": event_id,
            "workspace_id": workspace_id,
            "artifact_id": artifact_id,
            "artifact_version": artifact_version,
            "event_type": normalized_type,
            "event_payload_json": json.dumps(event_payload, ensure_ascii=False, separators=(",", ":")),
            "event_sha256": canonical_json_sha256(payload),
            "actor_user_id": actor_user_id,
        })
        return event_id
