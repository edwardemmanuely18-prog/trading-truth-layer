"""DG-09 record-level archival workflow.

A DG-09 archive is an independently signed AIV2 manifest pinning one explicit
record identity, one exact current expired DG-07 evaluation, and one exact
immutable source artifact version. It never mutates source records or executes
disposition. Provider inventory without a stable snapshot remains unverified.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid5, NAMESPACE_URL

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.services.artifact_integrity_v2.canonical import canonical_json_bytes
from app.services.artifact_integrity_v2.contracts import SourceLineageReference
from app.services.artifact_integrity_v2.inventory import (
    inventory_workspace_objects,
)
from app.services.artifact_integrity_v2.registration import ProducerArtifactRegistration
from app.services.data_governance_v2.adapter_registry import get_adapter_contract_definition


class ArchiveNotFound(LookupError):
    pass


class ArchiveConflict(RuntimeError):
    pass


class ArchiveNotReady(ArchiveConflict):
    pass


def _sha256(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()


def _event(
    db: Session, *, workspace_id: int, archive_id: UUID, actor_user_id: int,
    event_type: str, payload: dict[str, Any],
) -> dict[str, Any]:
    db.execute(
        text("""SELECT archive_id FROM public.ttl_dg_archives_v2
        WHERE workspace_id=:w AND archive_id=:a FOR UPDATE"""),
        {"w": workspace_id, "a": archive_id},
    ).first()
    last = db.execute(text("""
        SELECT sequence_number,event_sha256
        FROM public.ttl_dg_archive_events_v2
        WHERE workspace_id=:w AND archive_id=:a
        ORDER BY sequence_number DESC LIMIT 1
    """), {"w": workspace_id, "a": archive_id}).mappings().first()
    sequence = int(last["sequence_number"]) + 1 if last else 1
    previous = str(last["event_sha256"]) if last else None
    digest = db.execute(text("""
        SELECT encode(sha256(convert_to(jsonb_build_object(
          'workspace_id',:w,'archive_id',:a::text,'sequence_number',:s,
          'event_type',:t,'actor_user_id',:actor,
          'event_payload',CAST(:p AS jsonb),
          'previous_event_sha256',:prev
        )::text,'UTF8')),'hex')
    """), {
        "w": workspace_id, "a": str(archive_id), "s": sequence,
        "t": event_type, "actor": actor_user_id, "p": json.dumps(payload), "prev": previous,
    }).scalar()
    row = db.execute(text("""
        INSERT INTO public.ttl_dg_archive_events_v2
          (workspace_id,archive_id,sequence_number,event_type,actor_user_id,
           event_payload,previous_event_sha256,event_sha256)
        VALUES (:w,:a,:s,:t,:actor,CAST(:p AS jsonb),:prev,:digest)
        RETURNING event_id::text,event_type,sequence_number,event_sha256,created_at
    """), {
        "w": workspace_id, "a": archive_id, "s": sequence, "t": event_type,
        "actor": actor_user_id, "p": json.dumps(payload), "prev": previous, "digest": digest,
    }).mappings().one()
    return dict(row)


def _serialize(row: dict[str, Any]) -> dict[str, Any]:
    result = dict(row)
    source_key = result.pop("source_record_key", None)
    if source_key is not None:
        result["source_record_key_sha256"] = hashlib.sha256(
            str(source_key).encode("utf-8")
        ).hexdigest()
    for key, value in list(result.items()):
        if isinstance(value, UUID):
            result[key] = str(value)
        elif hasattr(value, "isoformat"):
            result[key] = value.isoformat()
    return result


def _archive_id(workspace_id: int, record_type_code: str, source_relation: str,
                source_record_key: str, evaluation_id: UUID) -> UUID:
    identity = "|".join((
        str(workspace_id), record_type_code, source_relation, source_record_key, str(evaluation_id)
    ))
    return uuid5(NAMESPACE_URL, "ttl.dg09.archive.v2|" + identity)


def _source_binding(
    db: Session, *, workspace_id: int, record_type_code: str,
    source_relation: str, source_record_key: str, evaluation_id: UUID,
    source_artifact_id: UUID, source_artifact_version: int,
) -> dict[str, Any]:
    contract = get_adapter_contract_definition(record_type_code)
    if contract is None or source_relation not in {item.relation_name for item in contract.relations}:
        raise ArchiveNotReady("The source relation is not part of the platform-controlled Data Governance adapter contract.")
    row = db.execute(text("""
        SELECT
          e.evaluation_id,e.evaluation_sha256,e.version_number,e.record_status,e.retention_mode,
          e.expires_at,e.evaluated_at,e.record_type_code,e.source_relation,e.source_record_key,
          c.evaluation_id AS current_evaluation_id,c.record_status AS current_record_status,
          a.artifact_id,a.artifact_version,a.producer_domain,a.producer_kind,
          a.producer_artifact_ref,a.content_sha256,a.manifest_sha256,a.storage_provider,
          a.storage_key,a.storage_version_id,a.byte_length,a.media_type,a.classification,
          a.storage_immutable,a.manifest_json
        FROM public.ttl_dg_retention_evaluations_v2 e
        JOIN public.ttl_dg_retention_current_v2 c
          ON c.workspace_id=e.workspace_id
         AND c.record_type_code=e.record_type_code
         AND c.source_relation=e.source_relation
         AND c.source_record_key=e.source_record_key
         AND c.evaluation_id=e.evaluation_id
         AND c.evaluation_sha256=e.evaluation_sha256
        JOIN public.ttl_artifact_integrity_records_v2 a
          ON a.workspace_id=e.workspace_id
         AND a.artifact_id=:artifact_id
         AND a.artifact_version=:artifact_version
        WHERE e.workspace_id=:workspace_id
          AND e.record_type_code=:record_type_code
          AND e.source_relation=:source_relation
          AND e.source_record_key=:source_record_key
          AND e.evaluation_id=:evaluation_id
          AND e.retention_mode='FIXED_PERIOD'
          AND e.record_status='EXPIRY_REACHED'
          AND c.record_status='EXPIRY_REACHED'
          AND e.expires_at IS NOT NULL
          AND e.expires_at<=clock_timestamp()
        FOR UPDATE OF c
    """), {
        "workspace_id": workspace_id, "record_type_code": record_type_code,
        "source_relation": source_relation, "source_record_key": source_record_key,
        "evaluation_id": evaluation_id, "artifact_id": source_artifact_id,
        "artifact_version": source_artifact_version,
    }).mappings().first()
    if row is None:
        raise ArchiveNotReady("The selected source artifact and exact DG-07 evaluation do not resolve together in this workspace.")
    result = dict(row)
    if result["record_status"] != "EXPIRY_REACHED" or result["current_record_status"] != "EXPIRY_REACHED":
        raise ArchiveNotReady("Archival requires the exact evaluation to remain the current EXPIRY_REACHED projection.")
    expiry = result.get("expires_at")
    if expiry is None or expiry > datetime.now(timezone.utc):
        raise ArchiveNotReady("The selected record's retention expiry has not been reached.")
    if result["retention_mode"] != "FIXED_PERIOD":
        raise ArchiveNotReady("Only a fixed-period retention evaluation with an authoritative expiry can be archived.")
    if result["storage_immutable"] is not True or not result.get("storage_version_id"):
        raise ArchiveNotReady("The selected source artifact is not pinned to an immutable provider version.")
    if result["producer_domain"] == "DG_ARCHIVAL" and result["producer_kind"] == "RECORD_ARCHIVE_MANIFEST":
        raise ArchiveConflict("An archive manifest cannot itself be selected as the source record.")
    manifest = result["manifest_json"]
    if isinstance(manifest, str):
        manifest = json.loads(manifest)
    reference = manifest.get("storage_reference") if isinstance(manifest, dict) else None
    if not isinstance(reference, dict):
        raise ArchiveNotReady("The source AIV2 manifest has no authoritative storage reference.")
    if (
        reference.get("immutable") is not True
        or reference.get("provider") != result["storage_provider"]
        or reference.get("key") != result["storage_key"]
        or reference.get("version_id") != result["storage_version_id"]
    ):
        raise ArchiveNotReady("The source AIV2 manifest and persisted storage reference do not agree exactly.")
    return result


def _assert_no_hold(db: Session, *, workspace_id: int, record_type_code: str,
                    source_relation: str, source_record_key: str) -> None:
    row = db.execute(text("""
        SELECT hold_id FROM public.ttl_dg_legal_holds_v2
        WHERE workspace_id=:w AND status IN ('ACTIVE','RELEASE_PENDING')
          AND (
            scope_kind='WORKSPACE'
            OR (scope_kind='RECORD_FAMILY' AND record_type_code=:code)
            OR (scope_kind='EXACT_RECORD' AND record_type_code=:code
                AND source_relation=:relation AND source_record_key=:key)
          )
        LIMIT 1
    """), {"w": workspace_id, "code": record_type_code,
           "relation": source_relation, "key": source_record_key}).first()
    if row is not None:
        raise ArchiveNotReady("An active or release-pending DG-08 legal hold blocks archival.")




_MAX_ARCHIVE_READ_BYTES = 100 * 1024 * 1024


def _is_sha256(value: str) -> bool:
    return len(value) == 64 and all(ch in "0123456789abcdef" for ch in value)


def _aiv2_object_versions(record: dict[str, Any], *, label: str) -> list[dict[str, Any]]:
    """Resolve both exact immutable AIV2 object versions from its signed manifest."""
    manifest = record.get("manifest_json")
    if isinstance(manifest, str):
        manifest = json.loads(manifest)
    if not isinstance(manifest, dict):
        raise ArchiveNotReady(f"The {label} AIV2 manifest is unavailable or malformed.")
    root = manifest.get("storage_reference")
    snapshot = manifest.get("canonical_snapshot")
    snapshot_ref = snapshot.get("storage_reference") if isinstance(snapshot, dict) else None
    if not isinstance(root, dict) or not isinstance(snapshot, dict) or not isinstance(snapshot_ref, dict):
        raise ArchiveNotReady(f"The {label} must have original and canonical-snapshot immutable storage references.")
    provider_id = str(record.get("storage_provider") or "")
    original = {
        "kind": "ORIGINAL", "key": str(record.get("storage_key") or ""),
        "version_id": str(record.get("storage_version_id") or ""),
        "digest": str(record.get("content_sha256") or "").strip(),
        "length": int(record.get("byte_length") or 0), "canonical": False,
    }
    if (
        root.get("immutable") is not True or root.get("provider") != provider_id
        or root.get("key") != original["key"] or root.get("version_id") != original["version_id"]
    ):
        raise ArchiveNotReady(f"The {label} root storage columns do not match its signed manifest reference.")
    metadata = manifest.get("producer_metadata") or {}
    snapshot_length = metadata.get("_integrity_canonical_snapshot_byte_length")
    if isinstance(snapshot_length, bool) or not isinstance(snapshot_length, int) or snapshot_length <= 0:
        raise ArchiveNotReady(f"The {label} canonical snapshot has no authoritative byte length in its signed manifest.")
    snapshot_item = {
        "kind": "CANONICAL_SNAPSHOT", "key": snapshot_ref.get("key"),
        "version_id": snapshot_ref.get("version_id"),
        "digest": str(snapshot.get("content_sha256") or "").strip(),
        "length": snapshot_length, "canonical": True,
    }
    for item in (original, snapshot_item):
        if (
            not item["key"] or not item["version_id"] or not _is_sha256(item["digest"])
            or item["length"] <= 0 or item["length"] > _MAX_ARCHIVE_READ_BYTES
        ):
            raise ArchiveNotReady(f"The {label} contains an invalid exact object reference or exceeds the DG-09 verification byte budget.")
    if snapshot_ref.get("immutable") is not True or snapshot_ref.get("provider") != provider_id:
        raise ArchiveNotReady(f"The {label} canonical snapshot is not in the same immutable provider.")
    return [original, snapshot_item]


def _verify_exact_object(provider: Any, reference: dict[str, Any]) -> None:
    reader = getattr(provider, "get_bounded", None)
    if not callable(reader):
        raise ArchiveNotReady("The immutable provider does not implement bounded exact-version reads.")
    content = reader(reference["key"], reference["version_id"], max_bytes=reference["length"])
    if not isinstance(content, bytes) or len(content) != reference["length"]:
        raise ArchiveConflict("An exact immutable object version failed the registered byte-length check.")
    if hashlib.sha256(content).hexdigest() != reference["digest"]:
        raise ArchiveConflict("An exact immutable object version failed the registered SHA-256 check.")
    if reference["canonical"]:
        try:
            parsed = json.loads(content.decode("utf-8", errors="strict"))
            if canonical_json_bytes(parsed) != content:
                raise ValueError("canonical bytes differ")
        except Exception as exc:
            raise ArchiveConflict("An AIV2 canonical snapshot failed exact canonical-byte verification.") from exc


def create_record_archive(
    db: Session, runtime: Any, *,
    workspace_id: int, actor_user_id: int,
    record_type_code: str, source_relation: str, source_record_key: str,
    evaluation_id: UUID, source_artifact_id: UUID, source_artifact_version: int,
    binding_reason: str,
) -> dict[str, Any]:
    """Prepare, sign, register and inventory an archive; caller must use an ENFORCE runtime."""
    if runtime is None or not callable(getattr(runtime, "register", None)):
        raise ArchiveNotReady("A request-bound ENFORCE Artifact Integrity V2 runtime is required.")
    if getattr(runtime, "workspace_id", None) != workspace_id:
        raise ArchiveConflict("Archive workspace does not match the bound Artifact Integrity runtime.")
    if isinstance(workspace_id, bool) or workspace_id <= 0 or isinstance(actor_user_id, bool) or actor_user_id <= 0:
        raise ValueError("Positive workspace and actor IDs are required.")
    code = str(record_type_code or "").strip().upper()
    relation = str(source_relation or "").strip()
    record_key = str(source_record_key or "").strip()
    reason = str(binding_reason or "").strip()
    if len(code) < 3 or len(code) > 64 or len(relation) < 1 or len(relation) > 128:
        raise ValueError("A valid record type and static source relation are required.")
    if not record_key or len(record_key) > 512 or "\x00" in record_key:
        raise ValueError("A bounded, explicit source record key is required.")
    if len(reason) < 10 or len(reason) > 1000:
        raise ValueError("A substantive source-to-artifact binding explanation is required.")
    if isinstance(source_artifact_version, bool) or not isinstance(source_artifact_version, int) or source_artifact_version <= 0:
        raise ValueError("source_artifact_version must be a positive integer.")
    archive_id = _archive_id(workspace_id, code, relation, record_key, evaluation_id)
    binding = _source_binding(
        db, workspace_id=workspace_id, record_type_code=code, source_relation=relation,
        source_record_key=record_key, evaluation_id=evaluation_id,
        source_artifact_id=source_artifact_id, source_artifact_version=source_artifact_version,
    )
    _assert_no_hold(
        db, workspace_id=workspace_id, record_type_code=code,
        source_relation=relation, source_record_key=record_key,
    )
    reason_digest = hashlib.sha256(reason.encode("utf-8")).hexdigest()
    existing = db.execute(text("""
        SELECT * FROM public.ttl_dg_archives_v2
        WHERE workspace_id=:w AND record_type_code=:code AND source_relation=:relation
          AND source_record_key=:key AND evaluation_id=:evaluation_id
        FOR UPDATE
    """), {
        "w": workspace_id, "code": code, "relation": relation,
        "key": record_key, "evaluation_id": evaluation_id,
    }).mappings().first()
    if existing is None:
        try:
            inserted = db.execute(text("""
                INSERT INTO public.ttl_dg_archives_v2 (
                  archive_id,workspace_id,record_type_code,source_relation,source_record_key,
                  evaluation_id,evaluation_sha256,source_artifact_id,source_artifact_version,
                  source_content_sha256,source_manifest_sha256,source_storage_provider,
                  source_storage_key,source_storage_version_id,source_byte_length,source_media_type,
                  source_classification,binding_method,binding_reason_sha256,archive_status,
                  requested_by_user_id,updated_by_user_id
                ) VALUES (
                  :archive_id,:w,:code,:relation,:key,:evaluation_id,:evaluation_sha256,
                  :artifact_id,:artifact_version,:content_sha256,:manifest_sha256,:provider,
                  :storage_key,:storage_version,:byte_length,:media_type,:classification,
                  'AUTHORIZED_EXPLICIT',:reason_hash,'PREPARING',:actor,:actor
                ) RETURNING *
            """), {
                "archive_id": archive_id, "w": workspace_id, "code": code,
                "relation": relation, "key": record_key, "evaluation_id": evaluation_id,
                "evaluation_sha256": str(binding["evaluation_sha256"]).strip(),
                "artifact_id": source_artifact_id, "artifact_version": source_artifact_version,
                "content_sha256": str(binding["content_sha256"]).strip(),
                "manifest_sha256": str(binding["manifest_sha256"]).strip(),
                "provider": binding["storage_provider"], "storage_key": binding["storage_key"],
                "storage_version": binding["storage_version_id"], "byte_length": int(binding["byte_length"]),
                "media_type": binding["media_type"], "classification": binding["classification"],
                "reason_hash": reason_digest, "actor": actor_user_id,
            }).mappings().one()
            _event(db, workspace_id=workspace_id, archive_id=archive_id, actor_user_id=actor_user_id,
                   event_type="ARCHIVE_PREPARED", payload={
                       "record_type_code": code, "source_relation": relation,
                       "source_record_key_sha256": hashlib.sha256(record_key.encode()).hexdigest(),
                       "evaluation_id": str(evaluation_id), "evaluation_sha256": str(binding["evaluation_sha256"]).strip(),
                       "source_artifact_id": str(source_artifact_id),
                       "source_artifact_version": source_artifact_version,
                       "binding_reason_sha256": reason_digest,
                   })
            db.commit()
            archive = dict(inserted)
        except SQLAlchemyError as exc:
            db.rollback()
            raise ArchiveConflict("An archive with this record/evaluation identity already exists or a database authority guard rejected it.") from exc
    else:
        archive = dict(existing)
        if (
            UUID(str(archive["archive_id"])) != archive_id
            or archive["source_artifact_id"] != source_artifact_id
            or int(archive["source_artifact_version"]) != source_artifact_version
            or str(archive["binding_reason_sha256"]).strip() != reason_digest
        ):
            raise ArchiveConflict("The existing archive identity is bound to different immutable source material or rationale.")

    if archive["archive_status"] in {"PREPARING", "ARCHIVED_UNVERIFIED", "RECONCILIATION_REQUIRED"}:
        # Re-evaluate the authoritative hold register on every retry, immediately
        # before immutable manifest creation; DB update trigger repeats this guard.
        _assert_no_hold(
            db, workspace_id=workspace_id, record_type_code=code,
            source_relation=relation, source_record_key=record_key,
        )
        manifest_payload = {
            "schema": "ttl.dg09.record-archive-manifest",
            "schema_version": 1,
            "archive_id": str(archive_id),
            "workspace_id": workspace_id,
            "record": {
                "record_type_code": code,
                "source_relation": relation,
                "source_record_key_sha256": hashlib.sha256(record_key.encode()).hexdigest(),
            },
            "retention": {
                "evaluation_id": str(evaluation_id),
                "evaluation_sha256": str(binding["evaluation_sha256"]).strip(),
                "expired_at": binding["expires_at"].astimezone(timezone.utc).isoformat(),
            },
            "source_artifact": {
                "artifact_id": str(source_artifact_id),
                "artifact_version": source_artifact_version,
                "content_sha256": str(binding["content_sha256"]).strip(),
                "manifest_sha256": str(binding["manifest_sha256"]).strip(),
                "byte_length": int(binding["byte_length"]),
                "media_type": str(binding["media_type"]),
                "classification": str(binding["classification"]),
                "storage_provider": str(binding["storage_provider"]),
                "storage_key": str(binding["storage_key"]),
                "storage_version_id": str(binding["storage_version_id"]),
                "immutable": True,
            },
            "binding": {
                "method": "AUTHORIZED_EXPLICIT",
                "reason_sha256": reason_digest,
            },
            "prepared_at": archive["created_at"].astimezone(timezone.utc).isoformat(),
            "disposition_enabled": False,
        }
        manifest_bytes = canonical_json_bytes(manifest_payload)
        registration = ProducerArtifactRegistration(
            workspace_id=workspace_id,
            producer_domain="DG_ARCHIVAL",
            producer_kind="RECORD_ARCHIVE_MANIFEST",
            producer_artifact_ref=str(archive_id),
            producer_version="DG09-1.0.0",
            artifact_version=1,
            artifact_role="ARCHIVE_MANIFEST",
            file_name=f"archive-{str(archive_id)}.json",
            media_type="application/json",
            classification=str(binding["classification"]),
            content=manifest_bytes,
            actor_user_id=actor_user_id,
            source_lineage=(
                SourceLineageReference(
                    source_domain="DG07",
                    source_type="RETENTION_EVALUATION",
                    source_ref=str(evaluation_id),
                    source_version=str(binding["version_number"]),
                    source_sha256=str(binding["evaluation_sha256"]).strip(),
                    relationship="PRESERVES",
                ),
                SourceLineageReference(
                    source_domain="AIV2",
                    source_type="SOURCE_ARTIFACT",
                    source_ref=str(source_artifact_id),
                    source_version=str(source_artifact_version),
                    source_sha256=str(binding["content_sha256"]).strip(),
                    relationship="PRESERVES",
                ),
            ),
            producer_metadata={
                "archive_id": str(archive_id),
                "source_artifact_id": str(source_artifact_id),
                "source_artifact_version": source_artifact_version,
                "source_content_sha256": str(binding["content_sha256"]).strip(),
                "source_storage_provider": str(binding["storage_provider"]),
                "source_storage_key": str(binding["storage_key"]),
                "source_storage_version_id": str(binding["storage_version_id"]),
                "retention_evaluation_id": str(evaluation_id),
                "retention_evaluation_sha256": str(binding["evaluation_sha256"]).strip(),
                "archive_manifest_schema": "ttl.dg09.record-archive-manifest",
            },
            created_at=archive["created_at"],
        )
        result = runtime.register(registration)
        runtime.commit_integrity()

        inventory_session = getattr(runtime, "integrity_session", None)
        immutable_store = getattr(getattr(runtime, "registrar", None), "_preservation", None)
        provider = getattr(immutable_store, "_store", None)
        if inventory_session is None or provider is None or not callable(getattr(provider, "list_versions", None)):
            raise ArchiveNotReady("The bound immutable provider does not expose version inventory; archive remains PREPARING.")
        manifest_row = inventory_session.execute(text("""
            SELECT storage_key,storage_version_id,byte_length,content_sha256,manifest_sha256,
                   storage_provider,storage_immutable,manifest_json
            FROM public.ttl_artifact_integrity_records_v2
            WHERE workspace_id=:w AND artifact_id=:artifact_id AND artifact_version=:version
        """), {"w": workspace_id, "artifact_id": result.artifact_id, "version": result.artifact_version}).mappings().first()
        if manifest_row is None or manifest_row["storage_immutable"] is not True or not manifest_row["storage_version_id"]:
            raise ArchiveNotReady("The signed archive manifest did not resolve to an exact immutable AIV2 object version.")
        inventory = inventory_workspace_objects(
            inventory_session, workspace_id, provider, actor_user_id=actor_user_id,
            page_size=500, max_objects=50000, max_pages=1000,
        )
        inventory_session.commit()
        required = _aiv2_object_versions(binding, label="source artifact")
        required.extend(_aiv2_object_versions(dict(manifest_row), label="archive manifest"))
        observed = {
            (str(x["object_key"]), str(x["version_id"])): dict(x)
            for x in inventory_session.execute(text("""
                SELECT object_key,version_id,byte_length,provider_checksum_sha256,
                       retention_mode,retention_until,legal_hold,is_delete_marker
                FROM public.ttl_artifact_integrity_inventory_objects_v2
                WHERE workspace_id=:w AND inventory_run_id=:run_id
            """), {"w": workspace_id, "run_id": inventory.inventory_run_id}).mappings().all()
        }
        exact_versions_found = True
        exact_metadata_verified = True
        for expectation in required:
            key, version = expectation["key"], expectation["version_id"]
            found = observed.get((key, version))
            if (
                found is None
                or found["is_delete_marker"] is True
                or int(found["byte_length"]) != expectation["length"]
            ):
                exact_versions_found = False
                exact_metadata_verified = False
                continue
            if (
                found["retention_mode"] != "COMPLIANCE"
                or found["retention_until"] is None
                or found["retention_until"] <= datetime.now(timezone.utc)
                or found["legal_hold"] is not False
                or (
                    found["provider_checksum_sha256"] is not None
                    and str(found["provider_checksum_sha256"]).strip() != expectation["digest"]
                )
            ):
                exact_metadata_verified = False
            _verify_exact_object(provider, expectation)
        inventory_has_stable_guarantees = (
            inventory.inventory_consistency == "STABLE"
            and inventory.provider_retention_locked is True
            and inventory.provider_includes_all_versions is True
            and inventory.provider_includes_delete_markers is True
        )
        if not exact_versions_found or not exact_metadata_verified:
            status = "RECONCILIATION_REQUIRED"
            event_type = "RECONCILIATION_REQUIRED"
        elif inventory_has_stable_guarantees:
            status = "VERIFIED"
            event_type = "INVENTORY_RECONCILED"
        else:
            status = "ARCHIVED_UNVERIFIED"
            event_type = "INVENTORY_RECONCILED"
        verified_at = datetime.now(timezone.utc) if status == "VERIFIED" else None
        try:
            db.execute(text("""
                UPDATE public.ttl_dg_archives_v2
                SET archive_status=:status,
                    archive_manifest_artifact_id=:manifest_id,
                    archive_manifest_artifact_version=:manifest_version,
                    archive_manifest_sha256=:manifest_sha,
                    archive_manifest_registered_at=clock_timestamp(),
                    last_inventory_run_id=:inventory_id,
                    inventory_consistency=:consistency,
                    verified_at=:verified_at,
                    updated_by_user_id=:actor,
                    updated_at=clock_timestamp(),
                    version=version+1
                WHERE workspace_id=:w AND archive_id=:archive_id
            """), {
                "status": status, "manifest_id": result.artifact_id,
                "manifest_version": result.artifact_version, "manifest_sha": result.manifest_sha256,
                "inventory_id": inventory.inventory_run_id, "consistency": inventory.inventory_consistency,
                "verified_at": verified_at, "actor": actor_user_id,
                "w": workspace_id, "archive_id": archive_id,
            })
            _event(
                db, workspace_id=workspace_id, archive_id=archive_id, actor_user_id=actor_user_id,
                event_type=event_type,
                payload={
                    "archive_manifest_artifact_id": str(result.artifact_id),
                    "archive_manifest_artifact_version": int(result.artifact_version),
                    "archive_manifest_sha256": result.manifest_sha256,
                    "inventory_run_id": str(inventory.inventory_run_id),
                    "inventory_consistency": inventory.inventory_consistency,
                    "inventory_object_count": int(inventory.object_count),
                    "inventory_consistency_guarantees": {
                        "stable_snapshot": inventory.inventory_consistency == "STABLE",
                        "provider_retention_locked": inventory.provider_retention_locked,
                        "all_versions": inventory.provider_includes_all_versions,
                        "delete_markers": inventory.provider_includes_delete_markers,
                    },
                    "expected_object_versions": len(required),
                    "exact_object_versions_found": exact_versions_found,
                    "exact_object_metadata_verified": exact_metadata_verified,
                    "archive_status": status,
                },
            )
            db.commit()
        except SQLAlchemyError as exc:
            db.rollback()
            raise ArchiveConflict(
                "The archive state transition was rejected by the current retention, legal-hold, or inventory authority."
            ) from exc
        archive = db.execute(text("""
            SELECT * FROM public.ttl_dg_archives_v2
            WHERE workspace_id=:w AND archive_id=:a
        """), {"w": workspace_id, "a": archive_id}).mappings().one()
        inventory_session.rollback()
    return get_record_archive(db, workspace_id=workspace_id, archive_id=archive_id)


def get_record_archive(db: Session, *, workspace_id: int, archive_id: UUID) -> dict[str, Any]:
    row = db.execute(text("""
        SELECT * FROM public.ttl_dg_archives_v2
        WHERE workspace_id=:w AND archive_id=:a
    """), {"w": workspace_id, "a": archive_id}).mappings().first()
    if row is None:
        raise ArchiveNotFound("Archive was not found in this workspace.")
    events = db.execute(text("""
        SELECT event_id::text,event_type,sequence_number,actor_user_id,event_payload,
               previous_event_sha256,event_sha256,created_at
        FROM public.ttl_dg_archive_events_v2
        WHERE workspace_id=:w AND archive_id=:a
        ORDER BY sequence_number
    """), {"w": workspace_id, "a": archive_id}).mappings().all()
    return {**_serialize(dict(row)), "events": [_serialize(dict(x)) for x in events],
            "disposition_enabled": False}


def list_record_archives(
    db: Session, *, workspace_id: int, archive_status: str | None = None,
    record_type_code: str | None = None, page_size: int = 50, offset: int = 0,
) -> dict[str, Any]:
    if not 1 <= page_size <= 100 or not 0 <= offset <= 100000:
        raise ValueError("Invalid archive pagination.")
    params: dict[str, Any] = {"w": workspace_id, "limit": page_size + 1, "offset": offset}
    where = ["workspace_id=:w"]
    if archive_status:
        status = archive_status.strip().upper()
        if status not in {"PREPARING", "ARCHIVED_UNVERIFIED", "VERIFIED", "RECONCILIATION_REQUIRED"}:
            raise ValueError("Unsupported archive status.")
        where.append("archive_status=:status")
        params["status"] = status
    if record_type_code:
        where.append("record_type_code=:code")
        params["code"] = record_type_code.strip().upper()
    clause = " AND ".join(where)
    total = db.execute(text(f"SELECT count(*) FROM public.ttl_dg_archives_v2 WHERE {clause}"), params).scalar()
    rows = db.execute(text(f"""
        SELECT archive_id::text,record_type_code,source_relation,
               encode(sha256(convert_to(source_record_key,'UTF8')),'hex') AS source_record_key_sha256,
               evaluation_id::text,evaluation_sha256,source_artifact_id::text,source_artifact_version,
               source_content_sha256,archive_status,archive_manifest_artifact_id::text,
               archive_manifest_artifact_version,archive_manifest_sha256,inventory_consistency,
               verified_at,created_at,updated_at,version
        FROM public.ttl_dg_archives_v2
        WHERE {clause}
        ORDER BY created_at DESC,archive_id
        LIMIT :limit OFFSET :offset
    """), params).mappings().all()
    items = [_serialize(dict(x)) for x in rows[:page_size]]
    has_more = len(rows) > page_size
    return {
        "workspace_id": workspace_id, "items": items,
        "pagination": {"offset": offset, "page_size": page_size, "total_items": int(total or 0),
                       "has_more": has_more, "next_offset": offset + page_size if has_more else None},
        "disposition_enabled": False,
    }


__all__ = [
    "ArchiveNotFound", "ArchiveConflict", "ArchiveNotReady",
    "create_record_archive", "get_record_archive", "list_record_archives",
]
