from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Mapping
from uuid import uuid4

from app.services.investigation_center_v2.contracts.report_generation import (
    ReportGenerationRequest,
    ReportGenerationRecoveryRequest,
)
from app.services.investigation_center_v2.contracts.reporting import canonical_json, sha256_json
from app.services.investigation_center_v2.domain.report_generation import (
    ReportGenerationConflict,
    ReportGenerationValidationError,
    compare_document_sections,
    json_object,
    source_reference_set,
)
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.policies.access_policy import require_case_access
from app.services.investigation_center_v2.repositories.report_assembly_repository import ReportAssemblyRepository
from app.services.investigation_center_v2.repositories.report_generation_repository import ReportGenerationRepository
from app.services.investigation_center_v2.repositories.reporting_repository import ReportRepository
from app.services.investigation_center_v2.services.report_assembly import ReportAssemblyService
from app.services.investigation_center_v2.services.report_contracts import ReportContractService


class ReportGenerationService:
    """Orchestrate IIS-08-02 immutable versions and IIS-08-03 document/PDF services.

    This service owns generation orchestration and its successful-run index only. It
    does not create a second report-version model, renderer, evidence repository,
    approval workflow, distribution grant or publication channel.
    """

    VERSION = "1.0.0"
    GENERATOR_ID = "TTL_IIS_REPORT_GENERATION_ORCHESTRATOR"
    RECOVERY_GENERATOR_ID = "TTL_IIS_REPORT_GENERATION_RECOVERY"

    def __init__(self, db, *, generation_repository=None, report_repository=None,
                 assembly_repository=None, contract_service=None, assembly_service=None):
        self.db = db
        self.repo = generation_repository or ReportGenerationRepository(db)
        self.report_repo = report_repository or ReportRepository(db)
        self.assembly_repo = assembly_repository or ReportAssemblyRepository(db)
        self.contracts = contract_service or ReportContractService(db, repository=self.report_repo)
        self.assembly = assembly_service or ReportAssemblyService(
            db, report_repository=self.report_repo, assembly_repository=self.assembly_repo
        )

    @staticmethod
    def _subkey(purpose: str, key: str) -> str:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return f"iis0804-{purpose}-{digest}"

    @staticmethod
    def _read_json(value: Any, field: str) -> dict[str, Any]:
        return json_object(value, field)

    @staticmethod
    def _request_hash(request: ReportGenerationRequest) -> str:
        normalized = request.model_dump(mode="json")
        return sha256_json(normalized)

    @staticmethod
    def _replay(run: Mapping[str, Any], *, actor_id: str, request_hash: str) -> dict[str, Any]:
        if str(run.get("created_by_user_id") or "") != str(actor_id):
            raise ReportGenerationConflict("Generation idempotency key is already bound to another actor")
        if str(run.get("request_sha256") or "").lower() != request_hash:
            raise ReportGenerationConflict("Generation idempotency key is already bound to a different request")
        return dict(run)

    def generate(self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any],
                 actor_id: str, purpose: str) -> dict[str, Any]:
        try:
            request = ReportGenerationRequest.model_validate(payload)
        except Exception as exc:
            raise ReportGenerationValidationError(str(exc)) from exc
        request_hash = self._request_hash(request)
        access = require_case_access(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_id), action="MANAGE_REPORTS", purpose=purpose,
        )
        self.repo.lock_idempotency(workspace_id, investigation_id, request.idempotency_key)
        replay = self.repo.get_by_idempotency(workspace_id, investigation_id, request.idempotency_key)
        if replay:
            result = self._replay(replay, actor_id=actor_id, request_hash=request_hash)
            self.db.commit()
            return result

        contract_payload = dict(request.contract)
        contract_key = self._subkey("contract", request.idempotency_key)
        document_key = self._subkey("document", request.idempotency_key)
        artifact_key = self._subkey("artifact", request.idempotency_key)
        contract_payload["idempotency_key"] = contract_key

        if str(contract_payload.get("audience") or "").upper() not in {"INTERNAL_REVIEWER", "MANAGEMENT"}:
            raise ReportGenerationValidationError(
                "IIS-08-04 currently generates internal reviewer or management reports only; external disclosure requires a separate authorization gate"
            )

        try:
            if request.mode == "CREATE":
                report = self.contracts.create_report(
                    workspace_id=workspace_id, investigation_id=investigation_id,
                    payload=contract_payload, actor_id=str(actor_id), purpose=purpose,
                )
                report_id = str(report["report_id"])
            else:
                report_id = str(request.report_id)
                self.contracts.create_version(
                    workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
                    payload=contract_payload, actor_id=str(actor_id), purpose=purpose,
                )

            # Resolve the immutable version by its derived idempotency key. The
            # report's current-version pointer may have advanced during a retry.
            version = self.report_repo.find_version_by_idempotency(
                workspace_id, investigation_id, contract_key
            )
            if not version or str(version.get("report_id")) != report_id:
                raise ReportGenerationConflict("The exact immutable report version could not be recovered after contract creation")
            version_number = int(version["version_number"])
            if str(version.get("workflow_status") or "").upper() != "DRAFT":
                raise ReportGenerationConflict("Only a current unsubmitted DRAFT report version can be generated")
            report_identity = self.report_repo.lock_report(workspace_id, investigation_id, report_id)
            if int(report_identity.get("current_version") or 0) != version_number:
                raise ReportGenerationConflict("The generated version is no longer the current report version")

            assembly_payload = {
                "idempotency_key": document_key,
                "sections": [section.model_dump(mode="python") for section in request.sections],
            }
            document = self.assembly.assemble_document(
                workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
                version_number=version_number, payload=assembly_payload,
                actor_id=str(actor_id), purpose=purpose,
            )
            artifact = self.assembly.render_pdf(
                workspace_id=workspace_id, investigation_id=investigation_id, report_id=report_id,
                version_number=version_number, idempotency_key=artifact_key,
                actor_id=str(actor_id), purpose=purpose,
                verification_base_url=request.verification_base_url,
            )

            # Re-read exact immutable records after render. Persist no evidence
            # payloads; only canonical references and cryptographic identities.
            version = self.report_repo.get_version(
                workspace_id, investigation_id, report_id, version_number
            )
            document_row = self.assembly_repo.get_document(
                workspace_id, investigation_id, report_id, version_number
            )
            if document_row is None:
                raise ReportGenerationConflict("The immutable report document disappeared after assembly")
            document_id = str(document_row["document_id"])
            artifact_row = self.assembly_repo.get_artifact_for_document(
                workspace_id, investigation_id, report_id, version_number, document_id
            )
            if artifact_row is None:
                raise ReportGenerationConflict("The exact internal PDF artifact is missing after rendering")
            if (
                str(document_row.get("document_sha256") or "").lower() != str(artifact_row.get("document_sha256") or "").lower()
                or str(document_row.get("contract_hash") or "").lower() != str(version.get("contract_hash") or "").lower()
                or str(document_row.get("source_snapshot_sha256") or "").lower() != str(version.get("source_snapshot_sha256") or "").lower()
                or str(artifact_row.get("content_sha256") or "").lower() == ""
            ):
                raise ReportGenerationConflict("Generated document and PDF artifact do not share the exact immutable report version, contract and source snapshot")

            snapshot = self._read_json(version.get("source_snapshot_json"), "source_snapshot_json")
            event_payload = {
                "generation_mode": request.mode,
                "generation_reason": request.generation_reason,
                "generation_run_id": f"IIS-RPT-GEN-{uuid4()}",
                "report_id": report_id,
                "version_number": version_number,
                "request_sha256": request_hash,
                "report_contract_hash": str(version["contract_hash"]).lower(),
                "source_snapshot_id": str(snapshot.get("snapshot_id") or ""),
                "source_snapshot_sha256": str(version["source_snapshot_sha256"]).lower(),
                "document_id": document_id,
                "document_sha256": str(document_row["document_sha256"]).lower(),
                "artifact_id": str(artifact_row["artifact_id"]),
                "artifact_sha256": str(artifact_row["content_sha256"]).lower(),
                "artifact_byte_length": int(artifact_row["byte_length"]),
                "idempotency_key": request.idempotency_key,
            }
            case_record = self.report_repo.get_case(workspace_id, investigation_id)
            event = append_event(
                self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                investigation_id=investigation_id, event_type="INVESTIGATION_REPORT_GENERATION_COMPLETED",
                actor_id=str(actor_id), correlation_id=case_record.get("correlation_id"),
                idempotency_key=f"iis-report-generation:{request.idempotency_key}",
                payload=event_payload,
            )
            values = {
                **event_payload,
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
                "layout_id": str(artifact_row["layout_id"]),
                "layout_version": str(artifact_row["layout_version"]),
                "renderer_id": str(artifact_row["renderer_id"]),
                "renderer_version": str(artifact_row["renderer_version"]),
                "engine_version": str(artifact_row["engine_version"]),
                "generator_id": self.GENERATOR_ID,
                "generator_version": self.VERSION,
                "created_by_user_id": str(actor_id),
                "created_by_assignment_id": str(access["assignment_id"]),
                "generation_event_id": event["event_id"],
                "generation_event_hash": event["event_hash"],
                "file_name": str(artifact_row["file_name"]),
                "artifact_byte_length": int(artifact_row["byte_length"]),
                "report_contract_hash": str(version["contract_hash"]).lower(),
                "source_snapshot_id": str(snapshot.get("snapshot_id") or ""),
                "source_snapshot_sha256": str(version["source_snapshot_sha256"]).lower(),
                "document_sha256": str(document_row["document_sha256"]).lower(),
                "artifact_sha256": str(artifact_row["content_sha256"]).lower(),
                "idempotency_key": request.idempotency_key,
                "request_sha256": request_hash,
                "report_id": report_id,
                "version_number": version_number,
            }
            self.repo.insert(values)
            self.db.commit()
            return self.repo.get_by_idempotency(workspace_id, investigation_id, request.idempotency_key) or {
                "generation_run_id": event_payload["generation_run_id"], **values,
            }
        except Exception:
            self.db.rollback()
            # A concurrent identical request may have committed the immutable run
            # after our preflight lookup. Re-read after rollback and return it only
            # when the exact actor and canonical request hash match.
            concurrent_replay = self.repo.get_by_idempotency(
                workspace_id, investigation_id, request.idempotency_key
            )
            if concurrent_replay:
                return self._replay(concurrent_replay, actor_id=actor_id, request_hash=request_hash)
            # Generation is a resumable orchestration. IIS-08-02 and 08-03 retain
            # each successfully committed immutable step; retrying this request
            # with the same key replays those steps and completes the generation
            # ledger without overwriting or deleting prior artifacts.
            raise

    @staticmethod
    def _recovery_idempotency_key(
        workspace_id: int, investigation_id: str, report_id: str, version_number: int,
    ) -> str:
        identity = f"{workspace_id}|{investigation_id}|{report_id}|{version_number}|existing-document-recovery"
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        return f"iis0804-recovery-{digest}"

    def recover_existing_document(
        self, *, workspace_id: int, investigation_id: str, report_id: str,
        version_number: int, payload: Mapping[str, Any], actor_id: str, purpose: str,
    ) -> dict[str, Any]:
        """Complete PDF and generation lineage for an existing immutable document.

        This operation never creates a report, report version or document. It
        verifies the original document/version idempotency-key derivation, renders
        or reuses the exact PDF, and records a separately identified recovery run.
        The original random generation-request key/hash is not reconstructed.
        """
        if version_number < 1:
            raise ReportGenerationValidationError("version_number must be a positive integer")
        try:
            request = ReportGenerationRecoveryRequest.model_validate(payload)
        except Exception as exc:
            raise ReportGenerationValidationError(str(exc)) from exc

        recovery_key = self._recovery_idempotency_key(
            workspace_id, investigation_id, report_id, version_number
        )
        document_id = ""
        document_hash = ""
        artifact_id = ""
        artifact_hash = ""
        try:
            # Serialize recovery attempts for this exact report version. The
            # parent case/report/version rows are also locked and revalidated.
            self.repo.lock_idempotency(workspace_id, investigation_id, recovery_key)
            access = require_case_access(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                principal_id=str(actor_id), action="MANAGE_REPORTS", purpose=purpose,
            )
            case = self.report_repo.get_case(workspace_id, investigation_id, for_update=True)
            if str(case.get("authority_status") or "").upper() != "AUTHORIZED":
                raise ReportGenerationConflict("Report-generation recovery requires an authorized IIS mandate")
            if str(case.get("status") or "").upper() in {"CLOSED", "RESOLVED", "CANCELLED"}:
                raise ReportGenerationConflict("Closed, resolved or cancelled investigations cannot recover report generation")

            report = self.report_repo.lock_report(workspace_id, investigation_id, report_id)
            version = self.report_repo.get_version(
                workspace_id, investigation_id, report_id, version_number, for_update=True
            )
            if int(report.get("current_version") or 0) != version_number:
                raise ReportGenerationConflict("Only the current IIS report version can recover generation")
            if str(version.get("workflow_status") or "").upper() != "DRAFT":
                raise ReportGenerationConflict("Generation recovery is permitted only for the current unsubmitted DRAFT version")
            if str(version.get("audience") or "").upper() not in {"INTERNAL_REVIEWER", "MANAGEMENT"}:
                raise ReportGenerationConflict("Generation recovery is restricted to internal reviewer or management reports")

            document_row = self.assembly_repo.get_document(
                workspace_id, investigation_id, report_id, version_number
            )
            if document_row is None:
                raise ReportGenerationConflict("No existing immutable report document was found; recovery will not create one")
            document_id = str(document_row.get("document_id") or "")
            document_json = self._read_json(document_row.get("document_json"), "document_json")
            document_hash = sha256_json(document_json)
            contract_hash = str(version.get("contract_hash") or "").lower()
            source_snapshot_hash = str(version.get("source_snapshot_sha256") or "").lower()
            if not re.fullmatch(r"[0-9a-f]{64}", contract_hash) or not re.fullmatch(r"[0-9a-f]{64}", source_snapshot_hash):
                raise ReportGenerationConflict("Immutable report contract or source-snapshot hash is not a canonical SHA-256")
            if document_hash != str(document_row.get("document_sha256") or "").lower():
                raise ReportGenerationConflict("Existing immutable document failed its canonical SHA-256 verification")
            if (
                not document_id
                or str(document_row.get("contract_hash") or "").lower() != contract_hash
                or str(document_row.get("source_snapshot_sha256") or "").lower() != source_snapshot_hash
            ):
                raise ReportGenerationConflict("Existing immutable document is not bound to the exact report contract and source snapshot")

            # Both keys are derived from the same original random request key.
            # Its SHA-256 digest is sufficient to reproduce the PDF sub-key;
            # it is not sufficient to reconstruct or claim the original request.
            document_key = str(document_row.get("idempotency_key") or "")
            match = re.fullmatch(r"iis0804-document-([0-9a-f]{64})", document_key)
            if not match:
                raise ReportGenerationConflict("Existing document does not carry the expected IIS-08-04 document idempotency-key derivation")
            original_key_digest = match.group(1)
            expected_contract_key = f"iis0804-contract-{original_key_digest}"
            if str(version.get("idempotency_key") or "") != expected_contract_key:
                raise ReportGenerationConflict("Immutable report version and document do not share the same original generation-key derivation")
            artifact_key = f"iis0804-artifact-{original_key_digest}"

            snapshot = self._read_json(version.get("source_snapshot_json"), "source_snapshot_json")
            source_snapshot_id = str(snapshot.get("snapshot_id") or "")
            stored_snapshot_hash = str(snapshot.get("snapshot_sha256") or "").lower()
            snapshot_body = dict(snapshot)
            snapshot_body.pop("snapshot_sha256", None)
            if (
                not source_snapshot_id
                or stored_snapshot_hash != source_snapshot_hash
                or sha256_json(snapshot_body) != source_snapshot_hash
            ):
                raise ReportGenerationConflict("The immutable report source-snapshot manifest failed its canonical SHA-256 verification")

            # A normal generation run, if another request completed concurrently,
            # is authoritative. Reuse it only when it references this exact doc.
            existing_run = self.repo.get_for_version(
                workspace_id, investigation_id, report_id, version_number
            )
            if existing_run:
                if (
                    str(existing_run.get("document_id") or "") != document_id
                    or str(existing_run.get("document_sha256") or "").lower() != document_hash
                    or str(existing_run.get("report_contract_hash") or "").lower() != contract_hash
                    or str(existing_run.get("source_snapshot_sha256") or "").lower() != source_snapshot_hash
                ):
                    raise ReportGenerationConflict("A generation run already exists for this version but does not match its immutable document")
                artifact = self.assembly.assert_artifact_ready_for_submission(
                    workspace_id=workspace_id, investigation_id=investigation_id,
                    report_id=report_id, version_number=version_number,
                    expected_contract_hash=contract_hash,
                    expected_source_snapshot_sha256=source_snapshot_hash,
                )
                if (
                    str(existing_run.get("artifact_id") or "") != str(artifact.get("artifact_id") or "")
                    or str(existing_run.get("artifact_sha256") or "").lower() != str(artifact.get("content_sha256") or "").lower()
                    or int(existing_run.get("artifact_byte_length") or 0) != int(artifact.get("byte_length") or 0)
                    or str(existing_run.get("file_name") or "") != str(artifact.get("file_name") or "")
                ):
                    raise ReportGenerationConflict("Existing generation run does not reference the verified PDF artifact")
                self.db.commit()
                return {**existing_run, "recovery_outcome": "ALREADY_COMPLETE"}

            artifact = self.assembly_repo.get_artifact_for_document(
                workspace_id, investigation_id, report_id, version_number, document_id
            )
            if artifact is None:
                # The renderer itself verifies document/version bindings and
                # commits the immutable PDF artifact plus its render event.
                self.assembly.render_pdf(
                    workspace_id=workspace_id, investigation_id=investigation_id,
                    report_id=report_id, version_number=version_number,
                    idempotency_key=artifact_key, actor_id=str(actor_id), purpose=purpose,
                    verification_base_url=request.verification_base_url,
                )

            # render_pdf commits its artifact transaction, releasing this
            # transaction's advisory lock. Reacquire it before checking/inserting
            # the one-per-version generation ledger row.
            self.repo.lock_idempotency(workspace_id, investigation_id, recovery_key)

            # Re-authorize and re-lock after render_pdf's own commit. This protects
            # against case closure, version movement or assignment changes while
            # PDF bytes were being rendered and stored.
            access = require_case_access(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                principal_id=str(actor_id), action="MANAGE_REPORTS", purpose=purpose,
            )
            case = self.report_repo.get_case(workspace_id, investigation_id, for_update=True)
            if str(case.get("authority_status") or "").upper() != "AUTHORIZED":
                raise ReportGenerationConflict("IIS mandate changed while recovering report generation")
            if str(case.get("status") or "").upper() in {"CLOSED", "RESOLVED", "CANCELLED"}:
                raise ReportGenerationConflict("Investigation closed while recovering report generation")
            report = self.report_repo.lock_report(workspace_id, investigation_id, report_id)
            version = self.report_repo.get_version(
                workspace_id, investigation_id, report_id, version_number, for_update=True
            )
            if int(report.get("current_version") or 0) != version_number or str(version.get("workflow_status") or "").upper() != "DRAFT":
                raise ReportGenerationConflict("Report version changed while PDF recovery was in progress; no generation run was recorded")

            # Verify PDF storage bytes, not merely the presence of an artifact row.
            artifact = self.assembly.assert_artifact_ready_for_submission(
                workspace_id=workspace_id, investigation_id=investigation_id,
                report_id=report_id, version_number=version_number,
                expected_contract_hash=contract_hash,
                expected_source_snapshot_sha256=source_snapshot_hash,
            )
            artifact_id = str(artifact.get("artifact_id") or "")
            artifact_hash = str(artifact.get("content_sha256") or "").lower()
            artifact_byte_length = int(artifact.get("byte_length") or 0)
            file_name = str(artifact.get("file_name") or "")
            if str(artifact.get("idempotency_key") or "") != artifact_key:
                raise ReportGenerationConflict("Existing PDF artifact is not bound to the original generation request's derived artifact idempotency key")
            if (
                not artifact_id
                or not re.fullmatch(r"[0-9a-f]{64}", artifact_hash)
                or not 1 <= artifact_byte_length <= 52_428_800
                or not file_name
            ):
                raise ReportGenerationConflict("Verified PDF artifact metadata is incomplete or exceeds the IIS-08-04 artifact-size limit")

            # Recheck the unique per-version ledger after the renderer commit and
            # under the parent locks. A concurrently completed normal generation
            # is returned rather than duplicated.
            existing_run = self.repo.get_for_version(
                workspace_id, investigation_id, report_id, version_number
            )
            if existing_run:
                if (
                    str(existing_run.get("document_id") or "") != document_id
                    or str(existing_run.get("document_sha256") or "").lower() != document_hash
                    or str(existing_run.get("artifact_id") or "") != artifact_id
                    or str(existing_run.get("artifact_sha256") or "").lower() != artifact_hash
                ):
                    raise ReportGenerationConflict("A concurrent generation run was recorded for different immutable artifacts")
                self.db.commit()
                return {**existing_run, "recovery_outcome": "ALREADY_COMPLETE"}

            generation_mode = "CREATE" if version_number == 1 else "NEW_VERSION"
            recovery_manifest = {
                "recovery_type": "EXISTING_IMMUTABLE_DOCUMENT",
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
                "report_id": report_id,
                "version_number": version_number,
                "generation_mode": generation_mode,
                "document_id": document_id,
                "document_sha256": document_hash,
                "document_idempotency_key": document_key,
                "artifact_id": artifact_id,
                "artifact_sha256": artifact_hash,
                "artifact_byte_length": artifact_byte_length,
                "report_contract_hash": contract_hash,
                "source_snapshot_id": source_snapshot_id,
                "source_snapshot_sha256": source_snapshot_hash,
                "artifact_idempotency_key": str(artifact.get("idempotency_key") or artifact_key),
                "recovery_reason": request.recovery_reason,
            }
            recovery_manifest_hash = sha256_json(recovery_manifest)
            generation_run_id = f"IIS-RPT-GEN-{uuid4()}"
            ledger_reason = f"RECOVERY: {request.recovery_reason}"
            event_payload = {
                "generation_mode": generation_mode,
                "generation_reason": ledger_reason,
                "generation_run_id": generation_run_id,
                "report_id": report_id,
                "version_number": version_number,
                # This is the hash of the explicit recovery manifest, NOT a
                # reconstructed hash of the unavailable original generation request.
                "request_sha256": recovery_manifest_hash,
                "report_contract_hash": contract_hash,
                "source_snapshot_id": source_snapshot_id,
                "source_snapshot_sha256": source_snapshot_hash,
                "document_id": document_id,
                "document_sha256": document_hash,
                "artifact_id": artifact_id,
                "artifact_sha256": artifact_hash,
                "artifact_byte_length": artifact_byte_length,
                "idempotency_key": recovery_key,
            }
            event = append_event(
                self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                investigation_id=investigation_id, event_type="INVESTIGATION_REPORT_GENERATION_COMPLETED",
                actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                idempotency_key=f"iis-report-generation:{recovery_key}",
                payload=event_payload,
            )
            values = {
                "generation_run_id": generation_run_id,
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
                "report_id": report_id,
                "version_number": version_number,
                "generation_mode": generation_mode,
                "generation_reason": ledger_reason,
                "request_sha256": recovery_manifest_hash,
                "report_contract_hash": contract_hash,
                "source_snapshot_id": source_snapshot_id,
                "source_snapshot_sha256": source_snapshot_hash,
                "document_id": document_id,
                "document_sha256": document_hash,
                "artifact_id": artifact_id,
                "artifact_sha256": artifact_hash,
                "artifact_byte_length": artifact_byte_length,
                "file_name": file_name,
                "layout_id": str(artifact.get("layout_id") or ""),
                "layout_version": str(artifact.get("layout_version") or ""),
                "renderer_id": str(artifact.get("renderer_id") or ""),
                "renderer_version": str(artifact.get("renderer_version") or ""),
                "engine_version": str(artifact.get("engine_version") or ""),
                "generator_id": self.RECOVERY_GENERATOR_ID,
                "generator_version": self.VERSION,
                "created_by_user_id": str(actor_id),
                "created_by_assignment_id": str(access["assignment_id"]),
                "idempotency_key": recovery_key,
                "generation_event_id": event["event_id"],
                "generation_event_hash": event["event_hash"],
            }
            provenance_limits = {
                "file_name": 200, "layout_id": 64, "layout_version": 32,
                "renderer_id": 96, "renderer_version": 64, "engine_version": 256,
                "created_by_user_id": 128, "created_by_assignment_id": 256,
            }
            for field, maximum in provenance_limits.items():
                value = str(values.get(field) or "")
                if not value or len(value) > maximum:
                    raise ReportGenerationConflict(
                        f"Verified PDF generation provenance field {field} is missing or exceeds its {maximum}-character ledger limit"
                    )
            self.repo.insert(values)
            self.db.commit()
            saved = self.repo.get_by_idempotency(workspace_id, investigation_id, recovery_key)
            return {**(saved or {"generation_run_id": generation_run_id, **values}), "recovery_outcome": "RECOVERED"}
        except Exception:
            self.db.rollback()
            # A concurrent request may have committed the one permitted run for
            # this version. Return it only when it is bound to this exact document.
            try:
                concurrent = self.repo.get_for_version(
                    workspace_id, investigation_id, report_id, version_number
                )
                if concurrent and document_id and (
                    str(concurrent.get("document_id") or "") == document_id
                    and str(concurrent.get("document_sha256") or "").lower() == document_hash
                ):
                    # A replay still requires current authorization and a live,
                    # exact DRAFT/version/artifact binding before returning data.
                    require_case_access(
                        self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                        principal_id=str(actor_id), action="MANAGE_REPORTS", purpose=purpose,
                    )
                    replay_case = self.report_repo.get_case(workspace_id, investigation_id, for_update=True)
                    replay_report = self.report_repo.lock_report(workspace_id, investigation_id, report_id)
                    replay_version = self.report_repo.get_version(
                        workspace_id, investigation_id, report_id, version_number, for_update=True
                    )
                    if (
                        str(replay_case.get("authority_status") or "").upper() == "AUTHORIZED"
                        and str(replay_case.get("status") or "").upper() not in {"CLOSED", "RESOLVED", "CANCELLED"}
                        and int(replay_report.get("current_version") or 0) == version_number
                        and str(replay_version.get("workflow_status") or "").upper() == "DRAFT"
                    ):
                        replay_artifact = self.assembly.assert_artifact_ready_for_submission(
                            workspace_id=workspace_id, investigation_id=investigation_id,
                            report_id=report_id, version_number=version_number,
                            expected_contract_hash=str(replay_version.get("contract_hash") or ""),
                            expected_source_snapshot_sha256=str(replay_version.get("source_snapshot_sha256") or ""),
                        )
                        if (
                            str(concurrent.get("artifact_id") or "") == str(replay_artifact.get("artifact_id") or "")
                            and str(concurrent.get("artifact_sha256") or "").lower() == str(replay_artifact.get("content_sha256") or "").lower()
                        ):
                            self.db.commit()
                            return {**concurrent, "recovery_outcome": "ALREADY_COMPLETE"}
            except Exception:
                self.db.rollback()
            raise

    def list_generation_runs(self, *, workspace_id: int, investigation_id: str, report_id: str,
                             actor_id: str, purpose: str) -> list[dict[str, Any]]:
        require_case_access(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_id), action="READ_REPORTS", purpose=purpose,
        )
        self.report_repo.get_report(workspace_id, investigation_id, report_id)
        return self.repo.list_for_report(workspace_id, investigation_id, report_id)

    def compare_versions(self, *, workspace_id: int, investigation_id: str, report_id: str,
                         from_version: int, to_version: int, actor_id: str, purpose: str) -> dict[str, Any]:
        require_case_access(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_id), action="READ_REPORTS", purpose=purpose,
        )
        if from_version < 1 or to_version < 1 or from_version == to_version:
            raise ReportGenerationValidationError("from_version and to_version must be distinct positive version numbers")
        self.report_repo.get_report(workspace_id, investigation_id, report_id)
        left = self.report_repo.get_version(workspace_id, investigation_id, report_id, from_version)
        right = self.report_repo.get_version(workspace_id, investigation_id, report_id, to_version)
        left_contract = self._read_json(left.get("contract_json"), "from contract")
        right_contract = self._read_json(right.get("contract_json"), "to contract")
        left_refs = source_reference_set(left_contract)
        right_refs = source_reference_set(right_contract)
        left_doc = self.assembly_repo.get_document(workspace_id, investigation_id, report_id, from_version)
        right_doc = self.assembly_repo.get_document(workspace_id, investigation_id, report_id, to_version)
        left_doc_json = self._read_json(left_doc["document_json"], "from document") if left_doc else None
        right_doc_json = self._read_json(right_doc["document_json"], "to document") if right_doc else None
        left_artifact = self.assembly_repo.get_artifact_for_document(
            workspace_id, investigation_id, report_id, from_version, str(left_doc["document_id"])
        ) if left_doc else None
        right_artifact = self.assembly_repo.get_artifact_for_document(
            workspace_id, investigation_id, report_id, to_version, str(right_doc["document_id"])
        ) if right_doc else None
        fields = (
            "title", "purpose", "audience", "disclosure_layer", "classification",
            "scope_version_id", "scope_version_number", "layout_id", "layout_version",
        )
        changed_fields = {
            key: {"from": left_contract.get(key), "to": right_contract.get(key)}
            for key in fields if left_contract.get(key) != right_contract.get(key)
        }
        methodology_changed = left_contract.get("methodology") != right_contract.get("methodology")
        refs_added = sorted(set(right_refs) - set(left_refs))
        refs_removed = sorted(set(left_refs) - set(right_refs))
        refs_changed = sorted(
            key for key in set(left_refs) & set(right_refs)
            if left_refs[key] != right_refs[key]
        )
        return {
            "report_id": report_id,
            "from_version": {
                "version_number": from_version, "supersedes_version": left.get("supersedes_version"),
                "workflow_status": left.get("workflow_status"), "contract_hash": left.get("contract_hash"),
                "source_snapshot_sha256": left.get("source_snapshot_sha256"),
                "document_id": left_doc.get("document_id") if left_doc else None,
                "document_sha256": left_doc.get("document_sha256") if left_doc else None,
                "artifact_id": left_artifact.get("artifact_id") if left_artifact else None,
                "artifact_sha256": left_artifact.get("content_sha256") if left_artifact else None,
            },
            "to_version": {
                "version_number": to_version, "supersedes_version": right.get("supersedes_version"),
                "workflow_status": right.get("workflow_status"), "contract_hash": right.get("contract_hash"),
                "source_snapshot_sha256": right.get("source_snapshot_sha256"),
                "document_id": right_doc.get("document_id") if right_doc else None,
                "document_sha256": right_doc.get("document_sha256") if right_doc else None,
                "artifact_id": right_artifact.get("artifact_id") if right_artifact else None,
                "artifact_sha256": right_artifact.get("content_sha256") if right_artifact else None,
            },
            "contract_fields_changed": changed_fields,
            "methodology_changed": methodology_changed,
            "source_snapshot_changed": str(left.get("source_snapshot_sha256")) != str(right.get("source_snapshot_sha256")),
            "source_references_added": [right_refs[key] for key in refs_added],
            "source_references_removed": [left_refs[key] for key in refs_removed],
            "source_references_changed": [
                {"identity": key, "from": left_refs[key], "to": right_refs[key]}
                for key in refs_changed
            ],
            "document_sections": compare_document_sections(left_doc_json, right_doc_json),
            "comparison_semantics": "IMMUTABLE_VERSION_METADATA_AND_SECTION_DIGESTS_ONLY; NO_CANONICAL_SOURCE_PAYLOADS_COPIED",
        }


__all__ = ["ReportGenerationService", "ReportGenerationConflict", "ReportGenerationValidationError"]
