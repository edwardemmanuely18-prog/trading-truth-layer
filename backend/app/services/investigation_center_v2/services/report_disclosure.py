from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from app.services.investigation_center_v2.contracts.report_disclosure import ReportDisclosureRequest
from app.services.investigation_center_v2.contracts.reporting import sha256_json
from app.services.investigation_center_v2.domain.report_disclosure import (
    ReportDisclosureConflict,
    ReportDisclosureValidationError,
    build_disclosure_projection,
)
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.policies.access_policy import require_case_access
from app.services.investigation_center_v2.repositories.reporting_repository import ReportRepository
from app.services.investigation_center_v2.repositories.report_assembly_repository import ReportAssemblyRepository
from app.services.investigation_center_v2.repositories.report_generation_repository import ReportGenerationRepository
from app.services.investigation_center_v2.repositories.report_disclosure_repository import ReportDisclosureRepository
from app.services.investigation_center_v2.services.report_assembly import ReportAssemblyService


class ReportDisclosureService:
    """Audience projection over exact immutable IIS report documents.

    This service never publishes, distributes, creates public URLs or overrides
    Authorization V2 / Public Trust Layer policy. It only persists an immutable,
    internally retrievable projection candidate with a reproducible redaction log.
    """

    VERSION = "1.0.0"
    DETAILED_ROLES = {"CASE_LEAD", "CASE_MANAGER", "INVESTIGATOR", "REVIEWER"}

    def __init__(self, db, *, report_repository=None, assembly_repository=None,
                 generation_repository=None, disclosure_repository=None, assembly_service=None) -> None:
        self.db = db
        self.report_repo = report_repository or ReportRepository(db)
        self.assembly_repo = assembly_repository or ReportAssemblyRepository(db)
        self.generation_repo = generation_repository or ReportGenerationRepository(db)
        self.repo = disclosure_repository or ReportDisclosureRepository(db)
        self.assembly_service = assembly_service or ReportAssemblyService(db, report_repository=self.report_repo, assembly_repository=self.assembly_repo)

    @staticmethod
    def _json_object(value: Any, field: str) -> dict[str, Any]:
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (TypeError, ValueError) as exc:
                raise ReportDisclosureConflict(f"Stored {field} is not valid JSON") from exc
        if not isinstance(value, Mapping):
            raise ReportDisclosureConflict(f"Stored {field} must be a JSON object")
        return dict(value)

    def _authorize(self, *, workspace_id: int, investigation_id: str, actor_id: str,
                   purpose: str, action: str, disclosure_layer: str | None = None,
                   recipient_class: str | None = None) -> dict[str, Any]:
        access = require_case_access(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_id), action=action, purpose=purpose,
        )
        role = str(access.get("role") or "").upper()
        if disclosure_layer == "DETAILED_WORKPAPERS" and role not in self.DETAILED_ROLES:
            raise PermissionError("Detailed workpaper projections require an assigned internal specialist or reviewer role")
        if recipient_class == "ALLOCATOR" and action != "MANAGE_REPORTS" and role not in self.DETAILED_ROLES | {"APPROVER", "OBSERVER"}:
            raise PermissionError("Allocator projection preview requires an authorized internal report reader")
        return access

    def _load_exact_source(self, *, workspace_id: int, investigation_id: str,
                           report_id: str, version_number: int, actor_id: str, purpose: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
        report = self.report_repo.get_report(workspace_id, investigation_id, report_id)
        version = self.report_repo.get_version(workspace_id, investigation_id, report_id, version_number)
        if str(version.get("workflow_status") or "").upper() != "APPROVED":
            raise ReportDisclosureConflict("Audience projections require an internally APPROVED immutable report version")
        if str(version.get("audience") or "").upper() not in {"INTERNAL_REVIEWER", "MANAGEMENT"}:
            raise ReportDisclosureConflict("Disclosure projections must originate from an internal reviewer or management source report")

        document_row = self.assembly_repo.get_document(workspace_id, investigation_id, report_id, version_number)
        if document_row is None:
            raise ReportDisclosureConflict("Disclosure requires the exact immutable report document assembled under IIS-08-03")
        document = self._json_object(document_row.get("document_json"), "document_json")
        document_hash = sha256_json(document)
        if document_hash != str(document_row.get("document_sha256") or "").lower():
            raise ReportDisclosureConflict("Immutable source report document failed SHA-256 verification")
        if (
            str(document_row.get("contract_hash") or "").lower() != str(version.get("contract_hash") or "").lower()
            or str(document_row.get("source_snapshot_sha256") or "").lower() != str(version.get("source_snapshot_sha256") or "").lower()
        ):
            raise ReportDisclosureConflict("Source document is not bound to the exact report contract and source snapshot")

        generation = self.generation_repo.get_for_version(workspace_id, investigation_id, report_id, version_number)
        if generation is None:
            raise ReportDisclosureConflict("Disclosure requires a completed IIS-08-04 generation-run ledger entry")
        if (
            str(generation.get("document_id") or "") != str(document_row.get("document_id") or "")
            or str(generation.get("document_sha256") or "").lower() != document_hash
            or str(generation.get("report_contract_hash") or "").lower() != str(version.get("contract_hash") or "").lower()
            or str(generation.get("source_snapshot_sha256") or "").lower() != str(version.get("source_snapshot_sha256") or "").lower()
        ):
            raise ReportDisclosureConflict("Generation ledger is not bound to the exact source report document and snapshot")

        artifact = self.assembly_repo.get_artifact_for_document(
            workspace_id, investigation_id, report_id, version_number, str(document_row["document_id"])
        )
        if artifact is None or str(artifact.get("artifact_status") or "") != "INTERNAL_REVIEW_COPY":
            raise ReportDisclosureConflict("Disclosure requires the exact internal PDF artifact created by IIS-08-03")
        if (
            str(artifact.get("artifact_id") or "") != str(generation.get("artifact_id") or "")
            or str(artifact.get("content_sha256") or "").lower() != str(generation.get("artifact_sha256") or "").lower()
            or int(artifact.get("byte_length") or 0) != int(generation.get("artifact_byte_length") or 0)
            or str(artifact.get("document_sha256") or "").lower() != document_hash
            or str(artifact.get("contract_hash") or "").lower() != str(version.get("contract_hash") or "").lower()
            or str(artifact.get("source_snapshot_sha256") or "").lower() != str(version.get("source_snapshot_sha256") or "").lower()
        ):
            raise ReportDisclosureConflict("Internal PDF artifact does not match the exact IIS-08-04 generation ledger and immutable source document")
        # Verify the actual persisted PDF bytes, not merely the artifact row. The shared
        # IIS-08-03 storage adapter checks SHA-256, byte length and PDF signature.
        checked_artifact, _ = self.assembly_service.read_artifact(
            workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
            version_number=version_number, artifact_id=str(artifact["artifact_id"]),
            actor_id=actor_id, purpose=purpose,
        )
        if str(checked_artifact.get("content_sha256") or "").lower() != str(generation.get("artifact_sha256") or "").lower():
            raise ReportDisclosureConflict("Shared renderer storage artifact differs from the IIS-08-04 generation record")
        return report, version, document_row, document

    @staticmethod
    def _response(row: Mapping[str, Any], *, include_projection: bool = True) -> dict[str, Any]:
        def parsed(value: Any) -> Any:
            if isinstance(value, str):
                try:
                    return json.loads(value)
                except ValueError:
                    return value
            return value
        result = {key: value for key, value in row.items() if key not in {"projection_json", "redaction_manifest_json", "policy_snapshot_json"}}
        if include_projection:
            result["projection"] = parsed(row.get("projection_json"))
            result["redaction_manifest"] = parsed(row.get("redaction_manifest_json"))
            result["policy_snapshot"] = parsed(row.get("policy_snapshot_json"))
        return result

    def _verify_row(self, *, workspace_id: int, investigation_id: str, report_id: str,
                    version_number: int, row: Mapping[str, Any]) -> dict[str, Any]:
        projection = self._json_object(row.get("projection_json"), "projection_json")
        redactions = self._json_object(row.get("redaction_manifest_json"), "redaction_manifest_json")
        policy = self._json_object(row.get("policy_snapshot_json"), "policy_snapshot_json")
        if sha256_json(projection) != str(row.get("projection_sha256") or "").lower():
            raise ReportDisclosureConflict("Stored disclosure projection failed SHA-256 integrity verification")
        if sha256_json(redactions) != str(row.get("redaction_manifest_sha256") or "").lower():
            raise ReportDisclosureConflict("Stored redaction manifest failed SHA-256 integrity verification")
        if sha256_json(policy) != str(row.get("policy_sha256") or "").lower():
            raise ReportDisclosureConflict("Stored disclosure policy snapshot failed SHA-256 integrity verification")
        document_row = self.assembly_repo.get_document(workspace_id, investigation_id, report_id, version_number)
        if document_row is None:
            raise ReportDisclosureConflict("Original immutable report document is unavailable")
        source_hash = sha256_json(self._json_object(document_row.get("document_json"), "document_json"))
        if (
            source_hash != str(row.get("document_sha256") or "").lower()
            or source_hash != str(document_row.get("document_sha256") or "").lower()
            or str(document_row.get("document_id") or "") != str(row.get("document_id") or "")
            or str(document_row.get("contract_hash") or "").lower() != str(row.get("contract_hash") or "").lower()
            or str(document_row.get("source_snapshot_sha256") or "").lower() != str(row.get("source_snapshot_sha256") or "").lower()
        ):
            raise ReportDisclosureConflict("Disclosure is no longer bound to the exact immutable source document")
        return {
            "disclosure_id": row.get("disclosure_id"),
            "integrity_verified": True,
            "projection_sha256": row.get("projection_sha256"),
            "redaction_manifest_sha256": row.get("redaction_manifest_sha256"),
            "policy_sha256": row.get("policy_sha256"),
            "source_document_sha256": source_hash,
            "publication_authorized": False,
            "publication_route": "NONE; PTL AUTHORIZATION REQUIRED FOR EXTERNAL RELEASE",
        }

    def create_projection(self, *, workspace_id: int, investigation_id: str, report_id: str,
                          version_number: int, payload: Mapping[str, Any], actor_id: str,
                          purpose: str) -> dict[str, Any]:
        try:
            request = ReportDisclosureRequest.model_validate(payload)
        except Exception as exc:
            raise ReportDisclosureValidationError(str(exc)) from exc
        access = self._authorize(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="MANAGE_REPORTS", disclosure_layer=request.disclosure_layer,
            recipient_class=request.recipient_class,
        )
        request_hash = sha256_json(request.model_dump(mode="json"))
        self.repo.lock_idempotency(workspace_id, investigation_id, request.idempotency_key)
        replay = self.repo.get_by_idempotency(workspace_id, investigation_id, request.idempotency_key)
        if replay:
            if str(replay.get("report_id") or "") != str(report_id) or int(replay.get("version_number") or 0) != int(version_number):
                raise ReportDisclosureConflict("Disclosure idempotency key is already bound to a different report version")
            if str(replay.get("created_by_user_id") or "") != str(actor_id):
                raise ReportDisclosureConflict("Disclosure idempotency key is already bound to a different actor")
            if str(replay.get("request_sha256") or "").lower() != request_hash:
                raise ReportDisclosureConflict("Disclosure idempotency key is already bound to a different projection request")
            self._verify_row(workspace_id=workspace_id, investigation_id=investigation_id,
                             report_id=report_id, version_number=version_number, row=replay)
            self.db.commit()
            return self._response(replay)

        try:
            _, version, document_row, document = self._load_exact_source(
                workspace_id=workspace_id, investigation_id=investigation_id,
                report_id=report_id, version_number=version_number,
                actor_id=str(actor_id), purpose=purpose,
            )
            disclosure_id = f"IIS-RPT-DISC-{uuid4()}"
            generated_at = datetime.now(timezone.utc).isoformat()
            projection, redaction_manifest, policy_snapshot = build_disclosure_projection(
                document=document, request=request, disclosure_id=disclosure_id,
                report_id=report_id, version_number=version_number,
                document_id=str(document_row["document_id"]),
                document_sha256=str(document_row["document_sha256"]).lower(),
                contract_hash=str(version["contract_hash"]).lower(),
                source_snapshot_sha256=str(version["source_snapshot_sha256"]).lower(),
                generated_at=generated_at,
            )
            projection_hash = sha256_json(projection)
            redaction_hash = sha256_json(redaction_manifest)
            policy_hash = sha256_json(policy_snapshot)
            event_payload = {
                "disclosure_id": disclosure_id,
                "report_id": report_id,
                "version_number": version_number,
                "document_id": str(document_row["document_id"]),
                "document_sha256": str(document_row["document_sha256"]).lower(),
                "contract_hash": str(version["contract_hash"]).lower(),
                "source_snapshot_sha256": str(version["source_snapshot_sha256"]).lower(),
                "disclosure_layer": request.disclosure_layer,
                "recipient_class": request.recipient_class,
                "projection_sha256": projection_hash,
                "redaction_manifest_sha256": redaction_hash,
                "policy_sha256": policy_hash,
                "redaction_count": int(redaction_manifest["redaction_count"]),
                "idempotency_key": request.idempotency_key,
                "publication_authorized": False,
            }
            case = self.report_repo.get_case(workspace_id, investigation_id)
            event = append_event(
                self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                investigation_id=investigation_id, event_type="INVESTIGATION_REPORT_DISCLOSURE_PROJECTED",
                actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                idempotency_key=f"iis-report-disclosure:{request.idempotency_key}", payload=event_payload,
            )
            values = {
                **event_payload,
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
                "projection_status": "PROJECTION_CREATED_NOT_PUBLISHED",
                "projection_json": projection,
                "redaction_manifest_json": redaction_manifest,
                "policy_snapshot_json": policy_snapshot,
                "request_sha256": request_hash,
                "rationale": request.rationale,
                "created_by_user_id": str(actor_id),
                "created_by_assignment_id": str(access["assignment_id"]),
                "disclosure_event_id": event["event_id"],
                "disclosure_event_hash": event["event_hash"],
            }
            self.repo.insert(values)
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            replay = self.repo.get_by_idempotency(workspace_id, investigation_id, request.idempotency_key)
            if replay is not None:
                same_binding = (
                    str(replay.get("report_id") or "") == str(report_id)
                    and int(replay.get("version_number") or 0) == int(version_number)
                    and str(replay.get("created_by_user_id") or "") == str(actor_id)
                    and str(replay.get("request_sha256") or "").lower() == request_hash
                )
                if not same_binding:
                    raise ReportDisclosureConflict(
                        "Disclosure idempotency key was concurrently committed with a different report, version, actor or request"
                    ) from exc
                self._verify_row(workspace_id=workspace_id, investigation_id=investigation_id,
                                 report_id=report_id, version_number=version_number, row=replay)
                return self._response(replay)
            raise
        row = self.repo.get(workspace_id, investigation_id, report_id, version_number, disclosure_id)
        return self._response(row or {"disclosure_id": disclosure_id, **values})

    def list_projections(self, *, workspace_id: int, investigation_id: str, report_id: str,
                         version_number: int, actor_id: str, purpose: str) -> list[dict[str, Any]]:
        self._authorize(workspace_id=workspace_id, investigation_id=investigation_id,
                        actor_id=actor_id, purpose=purpose, action="READ_REPORTS")
        self.report_repo.get_report(workspace_id, investigation_id, report_id)
        self.report_repo.get_version(workspace_id, investigation_id, report_id, version_number)
        return self.repo.list_for_version(workspace_id, investigation_id, report_id, version_number)

    def get_projection(self, *, workspace_id: int, investigation_id: str, report_id: str,
                       version_number: int, disclosure_id: str, actor_id: str,
                       purpose: str) -> dict[str, Any]:
        self._authorize(workspace_id=workspace_id, investigation_id=investigation_id,
                        actor_id=actor_id, purpose=purpose, action="READ_REPORTS")
        row = self.repo.get(workspace_id, investigation_id, report_id, version_number, disclosure_id)
        if row is None:
            raise KeyError("IIS report disclosure projection not found")
        if row.get("disclosure_layer") == "DETAILED_WORKPAPERS":
            self._authorize(workspace_id=workspace_id, investigation_id=investigation_id,
                            actor_id=actor_id, purpose=purpose, action="READ_REPORTS",
                            disclosure_layer="DETAILED_WORKPAPERS", recipient_class=str(row.get("recipient_class")))
        self._verify_row(workspace_id=workspace_id, investigation_id=investigation_id,
                         report_id=report_id, version_number=version_number, row=row)
        return self._response(row)

    def verify_projection(self, *, workspace_id: int, investigation_id: str, report_id: str,
                          version_number: int, disclosure_id: str, actor_id: str,
                          purpose: str) -> dict[str, Any]:
        self._authorize(workspace_id=workspace_id, investigation_id=investigation_id,
                        actor_id=actor_id, purpose=purpose, action="READ_REPORTS")
        row = self.repo.get(workspace_id, investigation_id, report_id, version_number, disclosure_id)
        if row is None:
            raise KeyError("IIS report disclosure projection not found")
        if row.get("disclosure_layer") == "DETAILED_WORKPAPERS":
            self._authorize(workspace_id=workspace_id, investigation_id=investigation_id,
                            actor_id=actor_id, purpose=purpose, action="READ_REPORTS",
                            disclosure_layer="DETAILED_WORKPAPERS", recipient_class=str(row.get("recipient_class")))
        return self._verify_row(workspace_id=workspace_id, investigation_id=investigation_id,
                                report_id=report_id, version_number=version_number, row=row)


__all__ = ["ReportDisclosureService", "ReportDisclosureConflict", "ReportDisclosureValidationError"]
