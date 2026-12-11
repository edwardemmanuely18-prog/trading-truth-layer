"""Workspace-scoped, non-destructive integrity reconciliation for TTL Artifact Integrity V2.

B4.2 compares one completed B4.1 provider inventory with the workspace's signed
integrity records. It never changes objects, manifests, keys, retention settings,
or caller transaction state. The caller owns commit/rollback.

Definitive absence/orphan conclusions require a stable provider snapshot that
explicitly includes all retained versions and delete markers. Exact-version
content hashing is optional but bounded; a run without that evidence is LIMITED.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Mapping, Protocol, Sequence
from uuid import UUID, uuid4

from sqlalchemy import text

from .canonical import canonical_json_bytes, canonical_json_sha256
from .contracts import (
    ArtifactIdentity,
    ArtifactManifest,
    CanonicalContentSnapshotReference,
    ComponentFingerprint,
    SignedArtifactManifest,
    SourceLineageReference,
    StorageReference,
)
from .inventory import InventoryObjectVersion, _inventory_digest
from .key_registry import SqlAlchemySigningKeyDirectory
from .signing import SignatureVerificationStatus, verify_signed_manifest


_SELECT_TRANSACTION_ISOLATION = text("""
SELECT current_setting('transaction_isolation')
""")

_SELECT_WORKSPACE = text("""
SELECT NULLIF(current_setting('ttl.workspace_id', true), '')::integer
""")

_SELECT_INVENTORY_RUN = text("""
SELECT workspace_id, inventory_run_id, provider_id, scope_prefix,
       inventory_status, inventory_consistency, provider_snapshot_id_sha256,
       object_count, page_count, inventory_digest_sha256, started_at,
       provider_write_once, provider_versioned_reads, provider_read_after_write,
       provider_retention_locked, provider_includes_all_versions,
       provider_includes_delete_markers, provider_version_inventory
FROM public.ttl_artifact_integrity_inventory_runs_v2
WHERE workspace_id = :workspace_id AND inventory_run_id = :inventory_run_id
""")

_SELECT_INVENTORY_OBJECTS = text("""
SELECT workspace_id, inventory_run_id, provider_id, object_key, version_id,
       byte_length, media_type, provider_checksum_sha256, provider_etag,
       last_modified_at, retention_mode, retention_until, legal_hold,
       is_latest, is_delete_marker
FROM public.ttl_artifact_integrity_inventory_objects_v2
WHERE workspace_id = :workspace_id AND inventory_run_id = :inventory_run_id
ORDER BY object_key, version_id
LIMIT :max_inventory_objects_plus_one
""")

_SELECT_INTEGRITY_RECORDS = text("""
SELECT workspace_id, artifact_id, artifact_version,
       producer_domain, producer_kind, producer_artifact_ref, producer_version,
       artifact_role, file_name, media_type, classification, byte_length,
       content_sha256, canonical_content_sha256, manifest_schema_id,
       manifest_schema_version, manifest_json, source_lineage_json,
       producer_metadata_json, manifest_sha256, signature_algorithm,
       signing_key_id, manifest_signature_base64, created_at, storage_provider,
       storage_key, storage_version_id, storage_immutable
FROM public.ttl_artifact_integrity_records_v2
WHERE workspace_id = :workspace_id
  AND (
      upper(storage_provider) = :provider_id
      OR upper(manifest_json #>> '{storage_reference,provider}') = :provider_id
      OR upper(manifest_json #>> '{canonical_snapshot,storage_reference,provider}') = :provider_id
  )
ORDER BY artifact_id, artifact_version
LIMIT :max_records_plus_one
""")

_SELECT_COMPONENTS = text("""
SELECT workspace_id, artifact_id, artifact_version, component_id,
       component_type, component_path, ordinal, byte_length, media_type,
       content_sha256, canonical_sha256, metadata_json
FROM public.ttl_artifact_integrity_components_v2
WHERE workspace_id = :workspace_id
  AND EXISTS (
      SELECT 1 FROM public.ttl_artifact_integrity_records_v2 r
      WHERE r.workspace_id = ttl_artifact_integrity_components_v2.workspace_id
        AND r.artifact_id = ttl_artifact_integrity_components_v2.artifact_id
        AND r.artifact_version = ttl_artifact_integrity_components_v2.artifact_version
        AND (
            upper(r.storage_provider) = :provider_id
            OR upper(r.manifest_json #>> '{storage_reference,provider}') = :provider_id
            OR upper(r.manifest_json #>> '{canonical_snapshot,storage_reference,provider}') = :provider_id
        )
  )
ORDER BY artifact_id, artifact_version, ordinal, component_id
LIMIT :max_components_plus_one
""")

_INSERT_RUN = text("""
INSERT INTO public.ttl_artifact_integrity_reconciliation_runs_v2 (
    workspace_id, reconciliation_run_id, inventory_run_id, provider_id,
    database_transaction_isolation, reference_catalog_cutoff_at,
    integrity_records_created_after_inventory_start_count,
    scope_prefix, result_status, inventory_consistency,
    provider_snapshot_id_sha256, provider_write_once, provider_versioned_reads,
    provider_read_after_write, provider_version_inventory,
    provider_retention_locked, provider_includes_all_versions,
    provider_includes_delete_markers, inventory_snapshot_integrity_complete,
    exact_version_content_checks_complete, signed_reference_catalog_complete,
    integrity_record_count, inventory_object_count, object_versions_hashed,
    bytes_hashed, object_versions_skipped, finding_count,
    critical_count, high_count, medium_count, informational_count,
    reconciliation_digest_sha256, started_at, completed_at, actor_user_id
) VALUES (
    :workspace_id, :reconciliation_run_id, :inventory_run_id, :provider_id,
    :database_transaction_isolation, :reference_catalog_cutoff_at,
    :integrity_records_created_after_inventory_start_count,
    :scope_prefix, :result_status, :inventory_consistency,
    :provider_snapshot_id_sha256, :provider_write_once, :provider_versioned_reads,
    :provider_read_after_write, :provider_version_inventory,
    :provider_retention_locked, :provider_includes_all_versions,
    :provider_includes_delete_markers, :inventory_snapshot_integrity_complete,
    :exact_version_content_checks_complete, :signed_reference_catalog_complete,
    :integrity_record_count, :inventory_object_count, :object_versions_hashed,
    :bytes_hashed, :object_versions_skipped, :finding_count,
    :critical_count, :high_count, :medium_count, :informational_count,
    :reconciliation_digest_sha256, :started_at, :completed_at, :actor_user_id
)
""")

_INSERT_FINDING = text("""
INSERT INTO public.ttl_artifact_integrity_reconciliation_findings_v2 (
    workspace_id, reconciliation_run_id, finding_id, sequence_number,
    finding_code, severity, certainty, provider_id, object_key, version_id,
    artifact_id, artifact_version, expected_sha256, observed_sha256,
    expected_byte_length, observed_byte_length, detail_json
) VALUES (
    :workspace_id, :reconciliation_run_id, :finding_id, :sequence_number,
    :finding_code, :severity, :certainty, :provider_id, :object_key, :version_id,
    :artifact_id, :artifact_version, :expected_sha256, :observed_sha256,
    :expected_byte_length, :observed_byte_length, CAST(:detail_json AS jsonb)
)
""")


class ExactVersionBoundedObjectReader(Protocol):
    """Provider adapter that streams an exact object version under a hard byte cap.

    Implementations must enforce ``max_bytes`` while reading from the provider,
    before materializing the full body in application memory. A plain ``get``
    returning unbounded bytes is intentionally insufficient for B4.2 content
    verification.
    """

    @property
    def provider_id(self) -> str: ...

    def get_bounded(self, key: str, version_id: str, *, max_bytes: int) -> bytes: ...


class ReconciliationError(RuntimeError):
    """A reconciliation cannot be performed safely in the supplied scope."""


class ReconciliationWorkspaceMismatch(ReconciliationError):
    """The caller transaction is not bound to the requested workspace."""


class ReconciliationInventoryNotFound(ReconciliationError):
    """The requested inventory run is not visible in the authorized workspace."""


class ReconciliationReadBudgetExceeded(ReconciliationError):
    """An exact-version body exceeded its configured verification byte budget."""


@dataclass(frozen=True, slots=True)
class ReconciliationFinding:
    finding_code: str
    severity: str
    certainty: str
    provider_id: str
    object_key: str | None = None
    version_id: str | None = None
    artifact_id: UUID | None = None
    artifact_version: int | None = None
    expected_sha256: str | None = None
    observed_sha256: str | None = None
    expected_byte_length: int | None = None
    observed_byte_length: int | None = None
    detail: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ReconciliationReceipt:
    workspace_id: int
    reconciliation_run_id: UUID
    inventory_run_id: UUID
    provider_id: str
    database_transaction_isolation: str
    reference_catalog_cutoff_at: datetime
    integrity_records_created_after_inventory_start_count: int
    result_status: str
    integrity_record_count: int
    inventory_object_count: int
    object_versions_hashed: int
    bytes_hashed: int
    object_versions_skipped: int
    inventory_snapshot_integrity_complete: bool
    exact_version_content_checks_complete: bool
    signed_reference_catalog_complete: bool
    finding_count: int
    critical_count: int
    high_count: int
    medium_count: int
    informational_count: int
    reconciliation_digest_sha256: str
    started_at: datetime
    completed_at: datetime


@dataclass(frozen=True, slots=True)
class _ExpectedObject:
    provider_id: str
    object_key: str
    version_id: str | None
    expected_sha256: str | None
    expected_byte_length: int | None
    object_role: str
    artifact_id: UUID
    artifact_version: int
    reference_created_after_inventory_start: bool = False

    @property
    def identity(self) -> tuple[str, str, str]:
        return (self.provider_id.upper(), self.object_key, self.version_id or "")


def _mapping(value: Any, label: str) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{label} is not valid JSON") from exc
        if isinstance(parsed, Mapping):
            return parsed
    raise ValueError(f"{label} must be a JSON object")


def _rows(result: Any) -> list[Mapping[str, Any]]:
    mapped = result.mappings() if callable(getattr(result, "mappings", None)) else result
    if callable(getattr(mapped, "all", None)):
        return list(mapped.all())
    return list(mapped)


def _scalar(result: Any) -> Any:
    scalar = getattr(result, "scalar_one_or_none", None)
    if callable(scalar):
        return scalar()
    scalar = getattr(result, "scalar", None)
    if callable(scalar):
        return scalar()
    return None


def _value(row: Mapping[str, Any], key: str) -> Any:
    try:
        return row[key]
    except (KeyError, TypeError):
        return getattr(row, key)


def _aware_datetime(value: Any, label: str) -> datetime:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        result = datetime.fromisoformat(raw)
    else:
        raise ValueError(f"{label} must be a timezone-aware timestamp")
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")
    return result.astimezone(timezone.utc)


def _build_signed_manifest(row: Mapping[str, Any]) -> SignedArtifactManifest:
    """Reconstruct the public contract from the canonical persisted manifest."""
    raw = _mapping(_value(row, "manifest_json"), "manifest_json")
    identity_raw = _mapping(raw.get("identity"), "manifest.identity")
    identity = ArtifactIdentity(
        workspace_id=int(identity_raw["workspace_id"]),
        artifact_id=UUID(str(identity_raw["artifact_id"])),
        artifact_version=int(identity_raw["artifact_version"]),
        producer_domain=str(identity_raw["producer_domain"]),
        producer_kind=str(identity_raw["producer_kind"]),
        producer_artifact_ref=str(identity_raw["producer_artifact_ref"]),
        producer_version=str(identity_raw["producer_version"]),
    )
    storage_raw = _mapping(raw.get("storage_reference"), "manifest.storage_reference")
    storage = StorageReference(
        provider=str(storage_raw["provider"]), key=str(storage_raw["key"]),
        version_id=storage_raw.get("version_id"), immutable=storage_raw.get("immutable", True),
    )
    canonical_snapshot = None
    canonical_raw = raw.get("canonical_snapshot")
    if canonical_raw is not None:
        canonical_map = _mapping(canonical_raw, "manifest.canonical_snapshot")
        canonical_storage_raw = _mapping(canonical_map.get("storage_reference"), "manifest.canonical_snapshot.storage_reference")
        canonical_snapshot = CanonicalContentSnapshotReference(
            storage_reference=StorageReference(
                provider=str(canonical_storage_raw["provider"]),
                key=str(canonical_storage_raw["key"]),
                version_id=canonical_storage_raw.get("version_id"),
                immutable=canonical_storage_raw.get("immutable", True),
            ),
            content_sha256=str(canonical_map["content_sha256"]),
            media_type=str(canonical_map["media_type"]),
            schema_id=str(canonical_map["schema_id"]),
            schema_version=int(canonical_map.get("schema_version", 1)),
        )
    source_lineage = tuple(
        SourceLineageReference(
            source_domain=str(item["source_domain"]), source_type=str(item["source_type"]),
            source_ref=str(item["source_ref"]), source_version=str(item["source_version"]),
            source_sha256=str(item["source_sha256"]), relationship=str(item["relationship"]),
        )
        for item in (raw.get("source_lineage") or [])
    )
    components = tuple(
        ComponentFingerprint(
            component_id=str(item["component_id"]), component_type=str(item["component_type"]),
            component_path=str(item.get("component_path") or ""), ordinal=int(item["ordinal"]),
            byte_length=int(item["byte_length"]), content_sha256=str(item["content_sha256"]),
            canonical_sha256=item.get("canonical_sha256"), media_type=item.get("media_type"),
            metadata=_mapping(item.get("metadata") or {}, "component.metadata"),
        )
        for item in (raw.get("components") or [])
    )
    manifest = ArtifactManifest(
        identity=identity, artifact_role=str(raw["artifact_role"]), file_name=str(raw["file_name"]),
        media_type=str(raw["media_type"]), classification=str(raw["classification"]),
        byte_length=int(raw["byte_length"]), content_sha256=str(raw["content_sha256"]),
        canonical_content_sha256=str(raw["canonical_content_sha256"]), storage_reference=storage,
        created_at=_aware_datetime(raw["created_at"], "manifest.created_at"),
        canonical_snapshot=canonical_snapshot, source_lineage=source_lineage, components=components,
        producer_metadata=_mapping(raw.get("producer_metadata") or {}, "manifest.producer_metadata"),
        canonicalization_id=str(raw.get("canonicalization_id", "TTL-CJSON-1")),
        schema_id=str(raw.get("schema_id", "ttl.artifact-integrity.manifest")),
        schema_version=int(raw.get("schema_version", 1)),
    )
    return SignedArtifactManifest(
        manifest=manifest,
        manifest_sha256=str(_value(row, "manifest_sha256")).strip().lower(),
        signature_algorithm=str(_value(row, "signature_algorithm")),
        signing_key_id=str(_value(row, "signing_key_id")),
        signature_base64=str(_value(row, "manifest_signature_base64")),
    )


def _record_consistency_findings(
    row: Mapping[str, Any], signed: SignedArtifactManifest, *, reconciliation_provider_id: str | None = None
) -> list[ReconciliationFinding]:
    manifest = signed.manifest
    identity = manifest.identity
    artifact_id = UUID(str(_value(row, "artifact_id")))
    artifact_version = int(_value(row, "artifact_version"))
    provider_id = str(reconciliation_provider_id or _value(row, "storage_provider") or "UNKNOWN").strip().upper()
    row_storage_provider = str(_value(row, "storage_provider") or "UNKNOWN").strip().upper()
    key = str(_value(row, "storage_key") or "")
    version_id = str(_value(row, "storage_version_id") or "") or None
    workspace_prefix = "workspaces/{}/".format(int(_value(row, "workspace_id")))
    attributed_key = key if row_storage_provider == provider_id and key.startswith(workspace_prefix) else None
    attributed_version_id = version_id if attributed_key is not None else None
    checks = {
        "workspace_id": (identity.workspace_id, int(_value(row, "workspace_id"))),
        "artifact_id": (identity.artifact_id, artifact_id),
        "artifact_version": (identity.artifact_version, artifact_version),
        "producer_domain": (identity.producer_domain, str(_value(row, "producer_domain")).upper()),
        "producer_kind": (identity.producer_kind, str(_value(row, "producer_kind")).upper()),
        "producer_artifact_ref": (identity.producer_artifact_ref, str(_value(row, "producer_artifact_ref"))),
        "producer_version": (identity.producer_version, str(_value(row, "producer_version"))),
        "artifact_role": (manifest.artifact_role, str(_value(row, "artifact_role")).upper()),
        "file_name": (manifest.file_name, str(_value(row, "file_name"))),
        "media_type": (manifest.media_type, str(_value(row, "media_type")).lower()),
        "classification": (manifest.classification, str(_value(row, "classification")).upper()),
        "byte_length": (manifest.byte_length, int(_value(row, "byte_length"))),
        "content_sha256": (manifest.content_sha256, str(_value(row, "content_sha256")).strip().lower()),
        "canonical_content_sha256": (manifest.canonical_content_sha256, str(_value(row, "canonical_content_sha256")).strip().lower()),
        "manifest_schema_id": (manifest.schema_id, str(_value(row, "manifest_schema_id"))),
        "manifest_schema_version": (manifest.schema_version, int(_value(row, "manifest_schema_version"))),
        "storage_provider": (manifest.storage_reference.provider.strip().upper(), row_storage_provider),
        "storage_key": (manifest.storage_reference.key, key),
        "storage_version_id": (manifest.storage_reference.version_id, version_id),
        "storage_immutable": (manifest.storage_reference.immutable, bool(_value(row, "storage_immutable"))),
    }
    mismatches = [name for name, (expected, observed) in checks.items() if expected != observed]
    try:
        source_lineage_rows = _value(row, "source_lineage_json")
        producer_metadata_row = _mapping(_value(row, "producer_metadata_json") or {}, "producer_metadata_json")
        if canonical_json_bytes(list(manifest.source_lineage)) != canonical_json_bytes(source_lineage_rows):
            mismatches.append("source_lineage_json")
        if canonical_json_bytes(dict(manifest.producer_metadata)) != canonical_json_bytes(dict(producer_metadata_row)):
            mismatches.append("producer_metadata_json")
    except Exception:
        mismatches.extend(["source_lineage_json", "producer_metadata_json"])
    if mismatches:
        return [ReconciliationFinding(
            finding_code="INTEGRITY_RECORD_MANIFEST_MISMATCH", severity="CRITICAL", certainty="CONFIRMED",
            provider_id=provider_id, object_key=attributed_key, version_id=attributed_version_id,
            artifact_id=artifact_id, artifact_version=artifact_version,
            expected_sha256=manifest.content_sha256, expected_byte_length=manifest.byte_length,
            detail={"mismatched_fields": sorted(mismatches)},
        )]
    if not bool(_value(row, "storage_immutable")):
        return [ReconciliationFinding(
            finding_code="INTEGRITY_STORAGE_NOT_MARKED_IMMUTABLE", severity="HIGH", certainty="CONFIRMED",
            provider_id=provider_id, object_key=attributed_key, version_id=attributed_version_id,
            artifact_id=artifact_id, artifact_version=artifact_version,
            detail={"field": "storage_immutable"},
        )]
    return []


def _manifest_object_references(
    row: Mapping[str, Any], provider_id: str, *, reference_created_after_inventory_start: bool = False
) -> list[_ExpectedObject]:
    """Collect both denormalized and signed-manifest object references.

    The database row's original pointer is retained even if the signed
    manifest is invalid, preventing a malformed manifest from making a
    physically referenced object look unregistered. The primary and canonical
    snapshot pointers from the manifest are also collected independently so a
    provider mismatch between a duplicated row column and signed manifest is
    visible to reconciliation. Such a mismatch makes the reference catalog
    incomplete and blocks definitive absence/orphan conclusions.
    """
    workspace_id = int(_value(row, "workspace_id"))
    artifact_id = UUID(str(_value(row, "artifact_id")))
    artifact_version = int(_value(row, "artifact_version"))
    target_provider = str(provider_id).strip().upper()
    expected: list[_ExpectedObject] = []

    def add_reference(
        ref_provider: Any,
        ref_key: Any,
        ref_version: Any,
        ref_sha256: Any,
        ref_length: Any,
        role: str,
    ) -> None:
        normalized_provider = str(ref_provider or "").strip().upper()
        key = str(ref_key or "")
        if normalized_provider != target_provider or not key:
            return
        version = str(ref_version or "") or None
        try:
            length = None if ref_length is None else int(ref_length)
            if length is not None and length < 0:
                length = None
        except (TypeError, ValueError):
            length = None
        digest = str(ref_sha256 or "").strip().lower() or None
        candidate = _ExpectedObject(
            normalized_provider, key, version, digest, length, role,
            artifact_id, artifact_version, reference_created_after_inventory_start,
        )
        if not any(
            item.identity == candidate.identity
            and item.expected_sha256 == candidate.expected_sha256
            and item.expected_byte_length == candidate.expected_byte_length
            and item.artifact_id == candidate.artifact_id
            and item.artifact_version == candidate.artifact_version
            and item.object_role == candidate.object_role
            and item.reference_created_after_inventory_start == candidate.reference_created_after_inventory_start
            for item in expected
        ):
            expected.append(candidate)

    # Immutable row pointer remains useful even when manifest parsing fails.
    add_reference(
        _value(row, "storage_provider"),
        _value(row, "storage_key"),
        _value(row, "storage_version_id"),
        _value(row, "content_sha256"),
        _value(row, "byte_length"),
        "ORIGINAL",
    )

    try:
        raw = _mapping(_value(row, "manifest_json"), "manifest_json")
    except Exception:
        return expected

    try:
        storage_raw = _mapping(raw.get("storage_reference"), "manifest.storage_reference")
        add_reference(
            storage_raw.get("provider"), storage_raw.get("key"), storage_raw.get("version_id"),
            raw.get("content_sha256"), raw.get("byte_length"), "SIGNED_ORIGINAL",
        )
    except Exception:
        # _build_signed_manifest emits the invalid-manifest finding and marks
        # the signed reference catalog incomplete.
        pass

    try:
        canonical_raw = raw.get("canonical_snapshot")
        if canonical_raw is not None:
            canonical_map = _mapping(canonical_raw, "canonical_snapshot")
            storage_raw = _mapping(
                canonical_map.get("storage_reference"),
                "canonical_snapshot.storage_reference",
            )
            producer_metadata = _mapping(raw.get("producer_metadata") or {}, "producer_metadata")
            add_reference(
                storage_raw.get("provider"), storage_raw.get("key"), storage_raw.get("version_id"),
                canonical_map.get("content_sha256"),
                producer_metadata.get("canonical_snapshot_byte_length"),
                "CANONICAL_SNAPSHOT",
            )
    except Exception:
        # _build_signed_manifest emits the invalid-manifest finding and marks
        # the signed reference catalog incomplete.
        pass
    return expected


def _component_findings(
    manifest: ArtifactManifest,
    component_rows: Sequence[Mapping[str, Any]],
    *, provider_id: str,
    artifact_id: UUID,
    artifact_version: int,
) -> list[ReconciliationFinding]:
    expected = {item.component_id: item for item in manifest.components}
    observed = {str(_value(item, "component_id")): item for item in component_rows}
    if set(expected) != set(observed):
        missing = sorted(set(expected) - set(observed))
        unexpected = sorted(set(observed) - set(expected))
        return [ReconciliationFinding(
            finding_code="COMPONENT_SET_MISMATCH", severity="HIGH", certainty="CONFIRMED",
            provider_id=provider_id, artifact_id=artifact_id, artifact_version=artifact_version,
            detail={
                "manifest_component_count": len(expected),
                "record_component_count": len(observed),
                "missing_component_count": len(missing),
                "unexpected_component_count": len(unexpected),
                "missing_component_ids_sample": missing[:20],
                "unexpected_component_ids_sample": unexpected[:20],
                "sample_truncated": len(missing) > 20 or len(unexpected) > 20,
            },
        )]
    mismatched: list[str] = []
    for component_id, item in expected.items():
        row = observed[component_id]
        try:
            metadata = _mapping(_value(row, "metadata_json") or {}, "component.metadata_json")
            checks = (
                (item.component_type, str(_value(row, "component_type")).upper()),
                (item.component_path, str(_value(row, "component_path") or "")),
                (item.ordinal, int(_value(row, "ordinal"))),
                (item.byte_length, int(_value(row, "byte_length"))),
                (item.media_type, None if _value(row, "media_type") is None else str(_value(row, "media_type")).strip().lower()),
                (item.content_sha256, str(_value(row, "content_sha256")).strip().lower()),
                (item.canonical_sha256, None if _value(row, "canonical_sha256") is None else str(_value(row, "canonical_sha256")).strip().lower()),
                (dict(item.metadata), dict(metadata)),
            )
        except Exception:
            mismatched.append(component_id)
            continue
        if any(left != right for left, right in checks):
            mismatched.append(component_id)
    if mismatched:
        return [ReconciliationFinding(
            finding_code="COMPONENT_RECORD_MISMATCH", severity="HIGH", certainty="CONFIRMED",
            provider_id=provider_id, artifact_id=artifact_id, artifact_version=artifact_version,
            detail={"mismatched_component_count": len(mismatched), "component_ids_sample": sorted(mismatched)[:20], "sample_truncated": len(mismatched) > 20},
        )]
    return []


def _is_ttl_content_object(object_key: str, workspace_id: int) -> bool:
    parts = object_key.split("/")
    return (
        len(parts) == 6
        and parts[0] == "workspaces"
        and parts[1] == str(workspace_id)
        and parts[2] in {"original", "canonical_snapshot"}
        and parts[3] == "sha256"
        and len(parts[4]) == 2
        and all(ch in "0123456789abcdef" for ch in parts[4])
        and len(parts[5]) == 64
        and all(ch in "0123456789abcdef" for ch in parts[5])
        and parts[5].startswith(parts[4])
    )


def _content_addressed_key_digest(object_key: str, workspace_id: int) -> str | None:
    if not _is_ttl_content_object(object_key, workspace_id):
        return None
    return object_key.split("/")[5]


def _inventory_coverage_complete(run: Mapping[str, Any]) -> bool:
    return (
        str(_value(run, "inventory_status")) == "COMPLETE"
        and bool(_value(run, "provider_version_inventory"))
        and str(_value(run, "inventory_consistency")) == "STABLE"
        and bool(_value(run, "provider_snapshot_id_sha256"))
        and bool(_value(run, "provider_includes_all_versions"))
        and bool(_value(run, "provider_includes_delete_markers"))
    )


def _inventory_snapshot_integrity_complete(
    inventory_run: Mapping[str, Any], computed_digest: str, observed_object_count: int
) -> bool:
    """Require persisted inventory rows to reproduce the provider run receipt."""
    return bool(
        str(_value(inventory_run, "inventory_digest_sha256")).strip().lower() == str(computed_digest).strip().lower()
        and int(_value(inventory_run, "object_count")) == int(observed_object_count)
    )


def _definitive_orphan_assessment_allowed(
    inventory_coverage_complete: bool, signed_reference_catalog_complete: bool
) -> bool:
    return bool(inventory_coverage_complete and signed_reference_catalog_complete)


def _finding_payload(finding: ReconciliationFinding) -> dict[str, Any]:
    # Explicit allowlist: never copy arbitrary provider metadata, URLs, credentials,
    # object bodies, or exception messages into the immutable assurance record.
    detail = dict(finding.detail or {})
    encoded = canonical_json_bytes(detail)
    if len(encoded) > 6000:
        raise ValueError("reconciliation finding detail exceeds the 6000-byte canonical limit")
    return detail


def _inventory_object_from_row(row: Mapping[str, Any]) -> InventoryObjectVersion:
    return InventoryObjectVersion(
        provider_id=str(_value(row, "provider_id")),
        object_key=str(_value(row, "object_key")),
        version_id=str(_value(row, "version_id")),
        byte_length=int(_value(row, "byte_length")),
        media_type=_value(row, "media_type"),
        provider_checksum_sha256=(None if _value(row, "provider_checksum_sha256") is None else str(_value(row, "provider_checksum_sha256")).strip().lower()),
        provider_etag=_value(row, "provider_etag"),
        last_modified_at=_value(row, "last_modified_at"),
        retention_mode=str(_value(row, "retention_mode") or "UNKNOWN"),
        retention_until=_value(row, "retention_until"),
        legal_hold=_value(row, "legal_hold"),
        is_latest=bool(_value(row, "is_latest")),
        is_delete_marker=bool(_value(row, "is_delete_marker")),
    )


def reconcile_workspace_inventory(
    session: Any,
    workspace_id: int,
    inventory_run_id: UUID,
    *,
    object_reader: ExactVersionBoundedObjectReader | None,
    actor_user_id: int | None = None,
    key_directory: Any | None = None,
    max_single_object_bytes: int = 64 * 1024 * 1024,
    max_total_bytes: int = 256 * 1024 * 1024,
    max_records: int = 100_000,
    max_inventory_objects: int = 250_000,
    max_components: int = 500_000,
) -> ReconciliationReceipt:
    """Reconcile one inventory run against signed workspace integrity records.

    ``result_status=COMPLETE`` means the requested coverage and exact-version
    reads completed; it does not mean that no discrepancies were found. Finding
    counts and severities carry the integrity assessment. ``LIMITED`` means the
    evidence coverage or a bounded exact-version read was incomplete.

    ``object_reader`` must implement the exact-version read contract for the
    same provider. No content is written. Reads are bounded by inventory byte
    metadata, per-object limits and a total byte budget. If not supplied, the
    service performs metadata/signature reconciliation only and returns LIMITED.
    The function inserts a run and findings at the end but never commits.
    """
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or not 1 <= workspace_id <= 2_147_483_647:
        raise ValueError("workspace_id must be a positive PostgreSQL INTEGER")
    if not isinstance(inventory_run_id, UUID):
        raise TypeError("inventory_run_id must be a UUID")
    if actor_user_id is not None and (isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int) or not 1 <= actor_user_id <= 2_147_483_647):
        raise ValueError("actor_user_id must be a positive PostgreSQL INTEGER or None")
    for value, label, minimum, maximum in (
        (max_single_object_bytes, "max_single_object_bytes", 1, 1_073_741_824),
        (max_total_bytes, "max_total_bytes", 1, 4_294_967_296),
        (max_records, "max_records", 1, 1_000_000),
        (max_inventory_objects, "max_inventory_objects", 1, 1_000_000),
        (max_components, "max_components", 1, 2_000_000),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
            raise ValueError(f"{label} is outside its permitted bound")
    if not callable(getattr(session, "execute", None)):
        raise TypeError("session must provide SQLAlchemy execute")

    started_at = datetime.now(timezone.utc)
    transaction_isolation = str(_scalar(session.execute(_SELECT_TRANSACTION_ISOLATION)) or "").strip().lower()
    if transaction_isolation not in {"repeatable read", "serializable"}:
        raise ReconciliationError(
            "reconciliation requires a REPEATABLE READ or SERIALIZABLE database transaction "
            "so inventory, immutable records, components, and signing-key lifecycle are evaluated from one database snapshot"
        )
    current_workspace = _scalar(session.execute(_SELECT_WORKSPACE))
    if current_workspace is None or int(current_workspace) != workspace_id:
        raise ReconciliationWorkspaceMismatch("transaction-local ttl.workspace_id is missing or differs from requested workspace")

    run_rows = _rows(session.execute(_SELECT_INVENTORY_RUN, {
        "workspace_id": workspace_id, "inventory_run_id": inventory_run_id,
    }))
    if len(run_rows) != 1:
        raise ReconciliationInventoryNotFound("completed inventory run is not visible in the authorized workspace")
    inventory_run = run_rows[0]
    if int(_value(inventory_run, "workspace_id")) != workspace_id:
        raise ReconciliationWorkspaceMismatch("inventory run workspace does not match the authorized workspace")
    if str(_value(inventory_run, "inventory_status")) != "COMPLETE":
        raise ReconciliationError("only complete inventory runs can be reconciled")

    inventory_provider_id = str(_value(inventory_run, "provider_id")).strip()
    provider_id = inventory_provider_id.upper()
    if not provider_id:
        raise ReconciliationError("inventory provider_id is empty")
    scope_prefix = str(_value(inventory_run, "scope_prefix"))
    expected_prefix = f"workspaces/{workspace_id}/"
    if scope_prefix != expected_prefix:
        raise ReconciliationError("inventory scope does not equal the authorized workspace prefix")
    reference_catalog_cutoff_at = _aware_datetime(
        _value(inventory_run, "started_at"), "inventory_run.started_at"
    )
    if object_reader is not None:
        reader_provider = str(getattr(object_reader, "provider_id", "") or "").strip().upper()
        if reader_provider != provider_id or not callable(getattr(object_reader, "get_bounded", None)):
            raise ReconciliationError(
                "object reader must expose get_bounded(key, version_id, max_bytes=...) "
                "for the exact inventory provider"
            )

    inventory_rows = _rows(session.execute(_SELECT_INVENTORY_OBJECTS, {
        "workspace_id": workspace_id, "inventory_run_id": inventory_run_id,
        "max_inventory_objects_plus_one": max_inventory_objects + 1,
    }))
    if len(inventory_rows) > max_inventory_objects:
        raise ReconciliationError("inventory object count exceeds the configured reconciliation limit")
    inventory_items = [_inventory_object_from_row(row) for row in inventory_rows]
    if any(item.provider_id.upper() != provider_id or not item.object_key.startswith(expected_prefix) for item in inventory_items):
        raise ReconciliationError("inventory contains an object outside the authorized workspace/provider scope")

    computed_inventory_digest = _inventory_digest(inventory_items)
    inventory_digest = str(_value(inventory_run, "inventory_digest_sha256")).strip().lower()
    findings: list[ReconciliationFinding] = []
    if computed_inventory_digest != inventory_digest:
        findings.append(ReconciliationFinding(
            finding_code="INVENTORY_DIGEST_MISMATCH", severity="CRITICAL", certainty="CONFIRMED",
            provider_id=provider_id, detail={"expected_inventory_digest": inventory_digest, "recomputed_inventory_digest": computed_inventory_digest},
        ))
    if int(_value(inventory_run, "object_count")) != len(inventory_items):
        findings.append(ReconciliationFinding(
            finding_code="INVENTORY_OBJECT_COUNT_MISMATCH", severity="CRITICAL", certainty="CONFIRMED",
            provider_id=provider_id, detail={"run_object_count": int(_value(inventory_run, "object_count")), "observed_row_count": len(inventory_items)},
        ))

    inventory_snapshot_integrity_complete = _inventory_snapshot_integrity_complete(
        inventory_run, computed_inventory_digest, len(inventory_items)
    )
    coverage_complete = _inventory_coverage_complete(inventory_run)
    if str(_value(inventory_run, "inventory_consistency")) != "STABLE":
        findings.append(ReconciliationFinding(
            finding_code="INVENTORY_SNAPSHOT_NOT_STABLE", severity="INFORMATIONAL", certainty="OBSERVED",
            provider_id=provider_id, detail={"inventory_consistency": str(_value(inventory_run, "inventory_consistency"))},
        ))
    if not bool(_value(inventory_run, "provider_includes_all_versions")):
        findings.append(ReconciliationFinding(
            finding_code="INVENTORY_VERSION_COVERAGE_INCOMPLETE", severity="INFORMATIONAL", certainty="OBSERVED",
            provider_id=provider_id, detail={"provider_includes_all_versions": False},
        ))
    if not bool(_value(inventory_run, "provider_includes_delete_markers")):
        findings.append(ReconciliationFinding(
            finding_code="INVENTORY_DELETE_MARKER_COVERAGE_INCOMPLETE", severity="INFORMATIONAL", certainty="OBSERVED",
            provider_id=provider_id, detail={"provider_includes_delete_markers": False},
        ))
    if not bool(_value(inventory_run, "provider_retention_locked")):
        findings.append(ReconciliationFinding(
            finding_code="PROVIDER_RETENTION_LOCK_NOT_CONFIRMED", severity="HIGH", certainty="OBSERVED",
            provider_id=provider_id, detail={"provider_retention_locked": False},
        ))

    record_rows = _rows(session.execute(_SELECT_INTEGRITY_RECORDS, {
        "workspace_id": workspace_id, "provider_id": provider_id,
        "max_records_plus_one": max_records + 1,
    }))
    if len(record_rows) > max_records:
        raise ReconciliationError("integrity record count exceeds the configured reconciliation limit")
    component_rows = _rows(session.execute(_SELECT_COMPONENTS, {
        "workspace_id": workspace_id, "provider_id": provider_id,
        "max_components_plus_one": max_components + 1,
    }))
    if len(component_rows) > max_components:
        raise ReconciliationError("integrity component count exceeds the configured reconciliation limit")
    components_by_identity: dict[tuple[str, int], list[Mapping[str, Any]]] = {}
    for component in component_rows:
        key = (str(_value(component, "artifact_id")), int(_value(component, "artifact_version")))
        components_by_identity.setdefault(key, []).append(component)

    expected_objects: dict[tuple[str, str, str], list[_ExpectedObject]] = {}
    unversioned_reference_keys: set[tuple[str, str]] = set()
    integrity_record_count = 0
    integrity_records_created_after_inventory_start_count = 0
    object_versions_skipped = 0
    signed_reference_catalog_complete = True
    key_directory = key_directory if key_directory is not None else SqlAlchemySigningKeyDirectory(session)
    for record in record_rows:
        # The SQL selects records referencing this provider through either the
        # original object or canonical snapshot pointer. Do not discard a row
        # merely because its primary object uses a different provider.
        integrity_record_count += 1
        record_created_at = _aware_datetime(_value(record, "created_at"), "integrity_record.created_at")
        reference_created_after_inventory_start = record_created_at > reference_catalog_cutoff_at
        if reference_created_after_inventory_start:
            integrity_records_created_after_inventory_start_count += 1
        refs = _manifest_object_references(
            record, provider_id,
            reference_created_after_inventory_start=reference_created_after_inventory_start,
        )
        for ref in refs:
            if not ref.object_key.startswith(expected_prefix):
                signed_reference_catalog_complete = False
                findings.append(ReconciliationFinding(
                    finding_code="STORAGE_REFERENCE_OUTSIDE_WORKSPACE", severity="CRITICAL", certainty="CONFIRMED",
                    provider_id=provider_id, object_key=None,
                    version_id=None, artifact_id=ref.artifact_id,
                    artifact_version=ref.artifact_version,
                    detail={"reference_role": ref.object_role, "reason": "REFERENCE_PREFIX_DOES_NOT_MATCH_AUTHORIZED_WORKSPACE"},
                ))
                continue
            key_digest = _content_addressed_key_digest(ref.object_key, workspace_id)
            if key_digest is not None and ref.expected_sha256 and key_digest != ref.expected_sha256:
                findings.append(ReconciliationFinding(
                    finding_code="CONTENT_ADDRESSED_KEY_DIGEST_MISMATCH", severity="CRITICAL", certainty="CONFIRMED",
                    provider_id=provider_id, object_key=ref.object_key, version_id=ref.version_id,
                    artifact_id=ref.artifact_id, artifact_version=ref.artifact_version,
                    expected_sha256=ref.expected_sha256, observed_sha256=key_digest,
                    detail={"verification_source": "SIGNED_CONTENT_ADDRESS_KEY"},
                ))
            if not ref.version_id:
                unversioned_reference_keys.add((ref.provider_id.upper(), ref.object_key))
                object_versions_skipped += 1
                findings.append(ReconciliationFinding(
                    finding_code="STORAGE_VERSION_REFERENCE_MISSING", severity="HIGH", certainty="OBSERVED",
                    provider_id=provider_id, object_key=ref.object_key,
                    artifact_id=ref.artifact_id, artifact_version=ref.artifact_version,
                    detail={"reference_role": ref.object_role, "reason": "EXACT_VERSION_ID_NOT_PINNED"},
                ))
                continue
            expected_objects.setdefault(ref.identity, []).append(ref)
        artifact_id = UUID(str(_value(record, "artifact_id")))
        artifact_version = int(_value(record, "artifact_version"))
        try:
            signed = _build_signed_manifest(record)
        except Exception as exc:
            signed_reference_catalog_complete = False
            findings.append(ReconciliationFinding(
                finding_code="SIGNED_MANIFEST_INVALID", severity="CRITICAL", certainty="CONFIRMED",
                provider_id=provider_id,
                object_key=(next((ref.object_key for ref in refs if ref.object_key.startswith(expected_prefix)), None)),
                version_id=(next((ref.version_id for ref in refs if ref.object_key.startswith(expected_prefix)), None)),
                artifact_id=artifact_id, artifact_version=artifact_version,
                expected_sha256=str(_value(record, "manifest_sha256") or "").strip().lower() or None,
                detail={"failure_type": type(exc).__name__},
            ))
            continue
        record_consistency_findings = _record_consistency_findings(
            record, signed, reconciliation_provider_id=provider_id
        )
        if any(item.finding_code == "INTEGRITY_RECORD_MANIFEST_MISMATCH" for item in record_consistency_findings):
            signed_reference_catalog_complete = False
        findings.extend(record_consistency_findings)
        component_key = (str(artifact_id), artifact_version)
        findings.extend(_component_findings(
            signed.manifest,
            components_by_identity.get(component_key, []),
            provider_id=provider_id, artifact_id=artifact_id, artifact_version=artifact_version,
        ))
        try:
            signature_result = verify_signed_manifest(signed, key_directory)
        except Exception as exc:
            signed_reference_catalog_complete = False
            findings.append(ReconciliationFinding(
                finding_code="SIGNATURE_VERIFICATION_ERROR", severity="CRITICAL", certainty="CONFIRMED",
                provider_id=provider_id, artifact_id=artifact_id, artifact_version=artifact_version,
                expected_sha256=signed.manifest_sha256,
                detail={"failure_type": type(exc).__name__},
            ))
        else:
            if signature_result.status is SignatureVerificationStatus.INVALID_SIGNATURE:
                signed_reference_catalog_complete = False
                findings.append(ReconciliationFinding(
                    finding_code="MANIFEST_SIGNATURE_INVALID", severity="CRITICAL", certainty="CONFIRMED",
                    provider_id=provider_id, artifact_id=artifact_id, artifact_version=artifact_version,
                    expected_sha256=signed.manifest_sha256,
                    detail={"signature_status": signature_result.status.value},
                ))
            elif not signature_result.trusted:
                signed_reference_catalog_complete = False
                findings.append(ReconciliationFinding(
                    finding_code="MANIFEST_SIGNING_KEY_UNTRUSTED", severity="HIGH", certainty="CONFIRMED",
                    provider_id=provider_id, artifact_id=artifact_id, artifact_version=artifact_version,
                    expected_sha256=signed.manifest_sha256,
                    detail={"signature_status": signature_result.status.value, "signature_valid": signature_result.signature_valid},
                ))

    inventory_by_identity: dict[tuple[str, str, str], InventoryObjectVersion] = {
        (item.provider_id.upper(), item.object_key, item.version_id): item for item in inventory_items
    }
    object_versions_hashed = 0
    bytes_hashed = 0
    content_hash_cache: dict[tuple[str, str, str], tuple[str | None, int | None, str | None]] = {}

    for identity, references in sorted(expected_objects.items()):
        provider, object_key, version_id = identity
        item = inventory_by_identity.get(identity)
        primary_ref = references[0]
        if item is None:
            pre_inventory_start_references = [
                ref for ref in references if not ref.reference_created_after_inventory_start
            ]
            if not pre_inventory_start_references:
                findings.append(ReconciliationFinding(
                    finding_code="REFERENCE_CREATED_AFTER_INVENTORY_START_NOT_IN_SNAPSHOT",
                    severity="INFORMATIONAL", certainty="PROVISIONAL",
                    provider_id=provider, object_key=object_key, version_id=version_id or None,
                    artifact_id=primary_ref.artifact_id, artifact_version=primary_ref.artifact_version,
                    expected_sha256=primary_ref.expected_sha256, expected_byte_length=primary_ref.expected_byte_length,
                    detail={
                        "reference_catalog_cutoff": "B4_1_INVENTORY_STARTED_AT",
                        "reference_created_after_inventory_start": True,
                        "absence_is_not_inferred": True,
                    },
                ))
            elif coverage_complete and inventory_snapshot_integrity_complete and signed_reference_catalog_complete:
                findings.append(ReconciliationFinding(
                    finding_code="REGISTERED_OBJECT_VERSION_MISSING", severity="CRITICAL", certainty="CONFIRMED",
                    provider_id=provider, object_key=object_key, version_id=version_id or None,
                    artifact_id=pre_inventory_start_references[0].artifact_id,
                    artifact_version=pre_inventory_start_references[0].artifact_version,
                    expected_sha256=pre_inventory_start_references[0].expected_sha256,
                    expected_byte_length=pre_inventory_start_references[0].expected_byte_length,
                    detail={"absence_basis": "STABLE_ALL_VERSIONS_AND_DELETE_MARKERS", "reference_catalog_cutoff": "B4_1_INVENTORY_STARTED_AT"},
                ))
            else:
                findings.append(ReconciliationFinding(
                    finding_code="REGISTERED_OBJECT_VERSION_NOT_OBSERVED", severity="INFORMATIONAL", certainty="PROVISIONAL",
                    provider_id=provider, object_key=object_key, version_id=version_id or None,
                    artifact_id=pre_inventory_start_references[0].artifact_id,
                    artifact_version=pre_inventory_start_references[0].artifact_version,
                    expected_sha256=pre_inventory_start_references[0].expected_sha256,
                    expected_byte_length=pre_inventory_start_references[0].expected_byte_length,
                    detail={"absence_basis": "INVENTORY_OR_REFERENCE_COVERAGE_INSUFFICIENT", "reference_catalog_cutoff": "B4_1_INVENTORY_STARTED_AT"},
                ))
            continue
        if item.is_delete_marker:
            object_versions_skipped += 1
            findings.append(ReconciliationFinding(
                finding_code="PINNED_OBJECT_REFERENCE_RESOLVES_TO_DELETE_MARKER", severity="HIGH", certainty="CONFIRMED",
                provider_id=provider, object_key=object_key, version_id=version_id,
                artifact_id=primary_ref.artifact_id, artifact_version=primary_ref.artifact_version,
                detail={"is_latest": item.is_latest, "pinned_version_read_is_separate": True},
            ))
            continue
        if bool(_value(inventory_run, "provider_retention_locked")) and item.retention_mode not in {"COMPLIANCE", "GOVERNANCE"}:
            findings.append(ReconciliationFinding(
                finding_code="OBJECT_RETENTION_MODE_NOT_CONFIRMED", severity="HIGH", certainty="OBSERVED",
                provider_id=provider, object_key=object_key, version_id=version_id,
                artifact_id=primary_ref.artifact_id, artifact_version=primary_ref.artifact_version,
                detail={"provider_claims_retention_lock": True, "observed_retention_mode": item.retention_mode},
            ))
        elif item.retention_mode in {"COMPLIANCE", "GOVERNANCE"} and item.retention_until is None:
            findings.append(ReconciliationFinding(
                finding_code="OBJECT_RETENTION_EXPIRY_NOT_REPORTED", severity="INFORMATIONAL", certainty="OBSERVED",
                provider_id=provider, object_key=object_key, version_id=version_id,
                artifact_id=primary_ref.artifact_id, artifact_version=primary_ref.artifact_version,
                detail={"observed_retention_mode": item.retention_mode},
            ))
        for ref in references:
            if ref.expected_byte_length is not None and item.byte_length != ref.expected_byte_length:
                findings.append(ReconciliationFinding(
                    finding_code="OBJECT_METADATA_BYTE_LENGTH_MISMATCH", severity="HIGH", certainty="OBSERVED",
                    provider_id=provider, object_key=object_key, version_id=version_id,
                    artifact_id=ref.artifact_id, artifact_version=ref.artifact_version,
                    expected_sha256=ref.expected_sha256, observed_sha256=item.provider_checksum_sha256,
                    expected_byte_length=ref.expected_byte_length, observed_byte_length=item.byte_length,
                    detail={"metadata_source": "B4_1_PROVIDER_INVENTORY"},
                ))
            if ref.expected_sha256 and item.provider_checksum_sha256 and item.provider_checksum_sha256 != ref.expected_sha256:
                findings.append(ReconciliationFinding(
                    finding_code="PROVIDER_CHECKSUM_METADATA_MISMATCH", severity="HIGH", certainty="OBSERVED",
                    provider_id=provider, object_key=object_key, version_id=version_id,
                    artifact_id=ref.artifact_id, artifact_version=ref.artifact_version,
                    expected_sha256=ref.expected_sha256, observed_sha256=item.provider_checksum_sha256,
                    detail={"checksum_semantics": "PROVIDER_DECLARED_SHA256"},
                ))

        if object_reader is None:
            object_versions_skipped += 1
            findings.append(ReconciliationFinding(
                finding_code="EXACT_VERSION_CONTENT_CHECK_UNAVAILABLE", severity="INFORMATIONAL", certainty="OBSERVED",
                provider_id=provider, object_key=object_key, version_id=version_id,
                artifact_id=primary_ref.artifact_id, artifact_version=primary_ref.artifact_version,
                expected_sha256=primary_ref.expected_sha256, expected_byte_length=primary_ref.expected_byte_length,
                observed_byte_length=item.byte_length,
                detail={"reason": "NO_EXACT_VERSION_OBJECT_READER_INJECTED"},
            ))
            continue
        if item.byte_length > max_single_object_bytes or (bytes_hashed + item.byte_length) > max_total_bytes:
            object_versions_skipped += 1
            findings.append(ReconciliationFinding(
                finding_code="EXACT_VERSION_CONTENT_CHECK_SKIPPED_BUDGET", severity="INFORMATIONAL", certainty="OBSERVED",
                provider_id=provider, object_key=object_key, version_id=version_id,
                artifact_id=primary_ref.artifact_id, artifact_version=primary_ref.artifact_version,
                expected_sha256=primary_ref.expected_sha256, expected_byte_length=primary_ref.expected_byte_length,
                observed_byte_length=item.byte_length,
                detail={"max_single_object_bytes": max_single_object_bytes, "max_total_bytes": max_total_bytes},
            ))
            continue
        cached = content_hash_cache.get(identity)
        if cached is None:
            try:
                read_limit = min(max_single_object_bytes, max_total_bytes - bytes_hashed)
                content = object_reader.get_bounded(object_key, version_id, max_bytes=read_limit)
                if not isinstance(content, bytes):
                    raise TypeError("provider bounded exact-version reader did not return bytes")
                observed_length = len(content)
                if observed_length > read_limit:
                    raise ReconciliationReadBudgetExceeded("provider bounded reader exceeded the configured byte limit")
                observed_hash = sha256(content).hexdigest()
                error_type = None
            except Exception as exc:
                observed_hash = None
                observed_length = None
                error_type = type(exc).__name__
            content_hash_cache[identity] = (observed_hash, observed_length, error_type)
            cached = content_hash_cache[identity]
            if error_type is None:
                object_versions_hashed += 1
                bytes_hashed += int(observed_length or 0)
            else:
                object_versions_skipped += 1
        observed_hash, observed_length, error_type = cached
        for ref in references:
            if error_type is not None:
                budget_exceeded = error_type == ReconciliationReadBudgetExceeded.__name__
                findings.append(ReconciliationFinding(
                    finding_code="EXACT_VERSION_READ_EXCEEDED_BUDGET" if budget_exceeded else "EXACT_VERSION_READ_FAILED",
                    severity="INFORMATIONAL" if budget_exceeded else "HIGH",
                    certainty="OBSERVED",
                    provider_id=provider, object_key=object_key, version_id=version_id,
                    artifact_id=ref.artifact_id, artifact_version=ref.artifact_version,
                    expected_sha256=ref.expected_sha256, expected_byte_length=ref.expected_byte_length,
                    observed_byte_length=item.byte_length,
                    detail={"failure_type": error_type, "automatic_disposition": False},
                ))
                continue
            if ref.expected_byte_length is not None and observed_length != ref.expected_byte_length:
                findings.append(ReconciliationFinding(
                    finding_code="EXACT_VERSION_BYTE_LENGTH_MISMATCH", severity="CRITICAL", certainty="CONFIRMED",
                    provider_id=provider, object_key=object_key, version_id=version_id,
                    artifact_id=ref.artifact_id, artifact_version=ref.artifact_version,
                    expected_byte_length=ref.expected_byte_length, observed_byte_length=observed_length,
                    expected_sha256=ref.expected_sha256, observed_sha256=observed_hash,
                    detail={"verification_source": "EXACT_PINNED_VERSION_READ"},
                ))
            if ref.expected_sha256 and observed_hash != ref.expected_sha256:
                findings.append(ReconciliationFinding(
                    finding_code="EXACT_VERSION_CONTENT_SHA256_MISMATCH", severity="CRITICAL", certainty="CONFIRMED",
                    provider_id=provider, object_key=object_key, version_id=version_id,
                    artifact_id=ref.artifact_id, artifact_version=ref.artifact_version,
                    expected_sha256=ref.expected_sha256, observed_sha256=observed_hash,
                    expected_byte_length=ref.expected_byte_length, observed_byte_length=observed_length,
                    detail={"verification_source": "EXACT_PINNED_VERSION_READ"},
                ))

    referenced_identities = set(expected_objects)
    referenced_keys = {(identity[0], identity[1]) for identity in referenced_identities}
    for item in inventory_items:
        identity = (item.provider_id.upper(), item.object_key, item.version_id)
        if item.is_delete_marker:
            if item.is_latest and (identity[0], identity[1]) in referenced_keys:
                findings.append(ReconciliationFinding(
                    finding_code="LATEST_DELETE_MARKER_PRESENT", severity="INFORMATIONAL", certainty="OBSERVED",
                    provider_id=provider_id, object_key=item.object_key, version_id=item.version_id,
                    detail={"pinned_version_reference_may_still_be_readable": True},
                ))
            continue
        if identity in referenced_identities or (identity[0], identity[1]) in unversioned_reference_keys or not _is_ttl_content_object(item.object_key, workspace_id):
            continue
        key_has_other_registered_version = (identity[0], identity[1]) in referenced_keys
        key_digest = _content_addressed_key_digest(item.object_key, workspace_id)
        if key_digest is not None and item.provider_checksum_sha256 and item.provider_checksum_sha256 != key_digest:
            findings.append(ReconciliationFinding(
                finding_code="CONTENT_ADDRESS_KEY_PROVIDER_CHECKSUM_MISMATCH", severity="HIGH", certainty="OBSERVED",
                provider_id=provider_id, object_key=item.object_key, version_id=item.version_id,
                expected_sha256=key_digest, observed_sha256=item.provider_checksum_sha256,
                observed_byte_length=item.byte_length,
                detail={"checksum_semantics": "PROVIDER_DECLARED_SHA256", "automatic_disposition": False},
            ))
        if _definitive_orphan_assessment_allowed(
            coverage_complete and inventory_snapshot_integrity_complete,
            signed_reference_catalog_complete,
        ):
            findings.append(ReconciliationFinding(
                finding_code="UNREGISTERED_OBJECT_VERSION_CANDIDATE" if key_has_other_registered_version else "UNREGISTERED_OBJECT_CANDIDATE",
                severity="HIGH", certainty="CANDIDATE",
                provider_id=provider_id, object_key=item.object_key, version_id=item.version_id,
                observed_sha256=item.provider_checksum_sha256, observed_byte_length=item.byte_length,
                detail={"candidate_basis": "COMPLETE_STABLE_INVENTORY_WITH_VERSION_AND_DELETE_MARKER_COVERAGE", "same_key_has_registered_version": key_has_other_registered_version, "automatic_disposition": False},
            ))
        else:
            findings.append(ReconciliationFinding(
                finding_code="UNREGISTERED_OBJECT_VERSION_OBSERVED" if key_has_other_registered_version else "UNREFERENCED_OBJECT_OBSERVED",
                severity="INFORMATIONAL", certainty="PROVISIONAL",
                provider_id=provider_id, object_key=item.object_key, version_id=item.version_id,
                observed_sha256=item.provider_checksum_sha256, observed_byte_length=item.byte_length,
                detail={"candidate_basis": "INVENTORY_OR_SIGNED_REFERENCE_COVERAGE_INSUFFICIENT", "same_key_has_registered_version": key_has_other_registered_version, "signed_reference_catalog_complete": signed_reference_catalog_complete, "automatic_disposition": False},
            ))

    # If the inventory is not a complete, stable all-version snapshot, or any
    # content read was skipped, the result cannot be presented as fully reconciled.
    exact_version_content_checks_complete = object_reader is not None and object_versions_skipped == 0
    result_status = (
        "COMPLETE"
        if coverage_complete and inventory_snapshot_integrity_complete
        and exact_version_content_checks_complete and signed_reference_catalog_complete
        else "LIMITED"
    )
    completed_at = datetime.now(timezone.utc)
    severity_counts = {
        "CRITICAL": sum(1 for item in findings if item.severity == "CRITICAL"),
        "HIGH": sum(1 for item in findings if item.severity == "HIGH"),
        "MEDIUM": sum(1 for item in findings if item.severity == "MEDIUM"),
        "INFORMATIONAL": sum(1 for item in findings if item.severity == "INFORMATIONAL"),
    }
    digest_payload = {
        "workspace_id": workspace_id,
        "inventory_run_id": str(inventory_run_id),
        "provider_id": inventory_provider_id,
        "database_transaction_isolation": transaction_isolation.upper(),
        "reference_catalog_cutoff_at": reference_catalog_cutoff_at.isoformat(),
        "integrity_records_created_after_inventory_start_count": integrity_records_created_after_inventory_start_count,
        "scope_prefix": scope_prefix,
        "result_status": result_status,
        "inventory_consistency": str(_value(inventory_run, "inventory_consistency")),
        "provider_snapshot_id_sha256": _value(inventory_run, "provider_snapshot_id_sha256"),
        "provider_write_once": bool(_value(inventory_run, "provider_write_once")),
        "provider_versioned_reads": bool(_value(inventory_run, "provider_versioned_reads")),
        "provider_read_after_write": bool(_value(inventory_run, "provider_read_after_write")),
        "provider_version_inventory": bool(_value(inventory_run, "provider_version_inventory")),
        "provider_retention_locked": bool(_value(inventory_run, "provider_retention_locked")),
        "provider_includes_all_versions": bool(_value(inventory_run, "provider_includes_all_versions")),
        "provider_includes_delete_markers": bool(_value(inventory_run, "provider_includes_delete_markers")),
        "inventory_coverage_complete": coverage_complete,
        "inventory_snapshot_integrity_complete": inventory_snapshot_integrity_complete,
        "exact_version_content_checks_complete": exact_version_content_checks_complete,
        "signed_reference_catalog_complete": signed_reference_catalog_complete,
        "inventory_digest_sha256": inventory_digest,
        "integrity_record_count": integrity_record_count,
        "inventory_object_count": len(inventory_items),
        "object_versions_hashed": object_versions_hashed,
        "bytes_hashed": bytes_hashed,
        "object_versions_skipped": object_versions_skipped,
        "severity_counts": severity_counts,
        "findings": [
            {
                "finding_code": item.finding_code,
                "severity": item.severity,
                "certainty": item.certainty,
                "provider_id": item.provider_id,
                "object_key": item.object_key,
                "version_id": item.version_id,
                "artifact_id": str(item.artifact_id) if item.artifact_id else None,
                "artifact_version": item.artifact_version,
                "expected_sha256": item.expected_sha256,
                "observed_sha256": item.observed_sha256,
                "expected_byte_length": item.expected_byte_length,
                "observed_byte_length": item.observed_byte_length,
                "detail": dict(item.detail or {}),
            }
            for item in findings
        ],
    }
    digest = canonical_json_sha256(digest_payload)
    reconciliation_run_id = uuid4()

    session.execute(_INSERT_RUN, {
        "workspace_id": workspace_id,
        "reconciliation_run_id": reconciliation_run_id,
        "inventory_run_id": inventory_run_id,
        "provider_id": inventory_provider_id,
        "database_transaction_isolation": transaction_isolation.upper(),
        "reference_catalog_cutoff_at": reference_catalog_cutoff_at,
        "integrity_records_created_after_inventory_start_count": integrity_records_created_after_inventory_start_count,
        "scope_prefix": scope_prefix,
        "result_status": result_status,
        "inventory_consistency": str(_value(inventory_run, "inventory_consistency")),
        "provider_snapshot_id_sha256": _value(inventory_run, "provider_snapshot_id_sha256"),
        "provider_write_once": bool(_value(inventory_run, "provider_write_once")),
        "provider_versioned_reads": bool(_value(inventory_run, "provider_versioned_reads")),
        "provider_read_after_write": bool(_value(inventory_run, "provider_read_after_write")),
        "provider_version_inventory": bool(_value(inventory_run, "provider_version_inventory")),
        "provider_retention_locked": bool(_value(inventory_run, "provider_retention_locked")),
        "provider_includes_all_versions": bool(_value(inventory_run, "provider_includes_all_versions")),
        "provider_includes_delete_markers": bool(_value(inventory_run, "provider_includes_delete_markers")),
        "inventory_snapshot_integrity_complete": inventory_snapshot_integrity_complete,
        "exact_version_content_checks_complete": exact_version_content_checks_complete,
        "signed_reference_catalog_complete": signed_reference_catalog_complete,
        "integrity_record_count": integrity_record_count,
        "inventory_object_count": len(inventory_items),
        "object_versions_hashed": object_versions_hashed,
        "bytes_hashed": bytes_hashed,
        "object_versions_skipped": object_versions_skipped,
        "finding_count": len(findings),
        "critical_count": severity_counts["CRITICAL"],
        "high_count": severity_counts["HIGH"],
        "medium_count": severity_counts["MEDIUM"],
        "informational_count": severity_counts["INFORMATIONAL"],
        "reconciliation_digest_sha256": digest,
        "started_at": started_at,
        "completed_at": completed_at,
        "actor_user_id": actor_user_id,
    })

    for sequence, finding in enumerate(findings, start=1):
        session.execute(_INSERT_FINDING, {
            "workspace_id": workspace_id,
            "reconciliation_run_id": reconciliation_run_id,
            "finding_id": uuid4(),
            "sequence_number": sequence,
            "finding_code": finding.finding_code,
            "severity": finding.severity,
            "certainty": finding.certainty,
            "provider_id": finding.provider_id,
            "object_key": finding.object_key,
            "version_id": finding.version_id,
            "artifact_id": finding.artifact_id,
            "artifact_version": finding.artifact_version,
            "expected_sha256": finding.expected_sha256,
            "observed_sha256": finding.observed_sha256,
            "expected_byte_length": finding.expected_byte_length,
            "observed_byte_length": finding.observed_byte_length,
            "detail_json": json.dumps(_finding_payload(finding), ensure_ascii=False, separators=(",", ":")),
        })

    return ReconciliationReceipt(
        workspace_id=workspace_id,
        reconciliation_run_id=reconciliation_run_id,
        inventory_run_id=inventory_run_id,
        provider_id=inventory_provider_id,
        database_transaction_isolation=transaction_isolation.upper(),
        reference_catalog_cutoff_at=reference_catalog_cutoff_at,
        integrity_records_created_after_inventory_start_count=integrity_records_created_after_inventory_start_count,
        result_status=result_status,
        integrity_record_count=integrity_record_count,
        inventory_object_count=len(inventory_items),
        object_versions_hashed=object_versions_hashed,
        bytes_hashed=bytes_hashed,
        object_versions_skipped=object_versions_skipped,
        inventory_snapshot_integrity_complete=inventory_snapshot_integrity_complete,
        exact_version_content_checks_complete=exact_version_content_checks_complete,
        signed_reference_catalog_complete=signed_reference_catalog_complete,
        finding_count=len(findings),
        critical_count=severity_counts["CRITICAL"],
        high_count=severity_counts["HIGH"],
        medium_count=severity_counts["MEDIUM"],
        informational_count=severity_counts["INFORMATIONAL"],
        reconciliation_digest_sha256=digest,
        started_at=started_at,
        completed_at=completed_at,
    )


__all__ = [
    "ExactVersionBoundedObjectReader",
    "ReconciliationError",
    "ReconciliationFinding",
    "ReconciliationInventoryNotFound",
    "ReconciliationReadBudgetExceeded",
    "ReconciliationReceipt",
    "ReconciliationWorkspaceMismatch",
    "reconcile_workspace_inventory",
]
