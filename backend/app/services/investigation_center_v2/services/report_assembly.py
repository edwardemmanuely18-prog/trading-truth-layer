from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4
from urllib.parse import quote, urlsplit

from app.services.investigation_center_v2.contracts.report_assembly import (
    ReportAssemblyConflict,
    ReportAssemblyRequest,
    ReportAssemblyValidationError,
    build_report_document,
)
from app.services.investigation_center_v2.contracts.reporting import sha256_json
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.policies.access_policy import require_case_access
from app.services.investigation_center_v2.repositories.report_assembly_repository import ReportAssemblyRepository
from app.services.investigation_center_v2.repositories.reporting_repository import ReportRepository
from app.services.investigation_center_v2.services.report_contracts import (
    ReportContractServiceConflict,
    ReportContractServiceValidationError,
)
from app.services.reporting_v2.contracts.report_sections import ReportSection
from app.services.reporting_v2.renderers.pdf_renderer import PDFRenderer
from app.services.reporting_v2.storage.artifact_storage import LocalArtifactStorage
from app.services.artifact_integrity_v2.iis_integration import (
    IISArtifactIntegrityError,
    IISReportPDFIntegrityContext,
    read_iis_artifact_bytes,
    register_and_store_iis_report_pdf,
    resolve_iis_runtime_for_registration,
)
from app.services.artifact_integrity_v2.verification import (
    ArtifactIntegrityVerificationError,
    verify_registered_artifact,
)


class ReportAssemblyServiceConflict(ReportContractServiceConflict):
    """The report assembly or artifact operation conflicts with governed IIS state."""


class ReportAssemblyServiceValidationError(ReportContractServiceValidationError):
    """The report assembly request or persisted document is invalid."""


class ReportAssemblyService:
    """IIS-08-03 assembly and internal PDF rendering over the shared Reporting V2 engine.

    This service never creates a second renderer, copies canonical evidence payloads,
    or authorizes external/public disclosure. Artifacts are immutable internal review
    copies only. Public Trust Layer publication remains a separate authorization and
    publication workflow outside IIS-08-03.
    """

    VERSION = "1.0.0"
    GENERATOR_LABEL = "Trading Truth Layer — Institutional Investigation Centre"
    INTERNAL_AUDIENCES = frozenset({"INTERNAL_REVIEWER", "MANAGEMENT"})

    def __init__(
        self,
        db,
        *,
        report_repository: ReportRepository | None = None,
        assembly_repository: ReportAssemblyRepository | None = None,
        renderer=None,
        storage=None,
    ) -> None:
        self.db = db
        self.report_repo = report_repository or ReportRepository(db)
        self.repo = assembly_repository or ReportAssemblyRepository(db)
        self.renderer = renderer or PDFRenderer()
        if storage is None:
            configured_root = os.environ.get("TTL_IIS_REPORT_ARTIFACT_ROOT")
            root = Path(configured_root).expanduser() if configured_root else (
                Path(__file__).resolve().parents[4] / "storage" / "iis_report_artifacts"
            )
            storage = LocalArtifactStorage(root)
        self.storage = storage

    def _authorized_case(
        self, *, workspace_id: int, investigation_id: str, actor_id: str,
        purpose: str, action: str, write: bool,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        access = require_case_access(
            self.db,
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            principal_id=str(actor_id),
            action=action,
            purpose=purpose,
        )
        case = self.report_repo.get_case(workspace_id, investigation_id, for_update=write)
        if write:
            if str(case.get("authority_status") or "").upper() != "AUTHORIZED":
                raise ReportAssemblyServiceConflict("Report assembly requires an authorized IIS mandate")
            if str(case.get("status") or "").upper() in {"CLOSED", "RESOLVED", "CANCELLED"}:
                raise ReportAssemblyServiceConflict("Closed, resolved or cancelled investigations cannot assemble or render reports")
        return access, case

    @staticmethod
    def _stored_json(value: Any, field: str) -> dict[str, Any]:
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except (TypeError, ValueError) as exc:
                raise ReportAssemblyServiceValidationError(f"Stored {field} is not valid JSON") from exc
        if not isinstance(value, Mapping):
            raise ReportAssemblyServiceValidationError(f"Stored {field} must be an object")
        return dict(value)

    def _load_version(self, workspace_id: int, investigation_id: str, report_id: str, version_number: int):
        report = self.report_repo.lock_report(workspace_id, investigation_id, report_id)
        version = self.report_repo.get_version(workspace_id, investigation_id, report_id, version_number, for_update=True)
        if int(report["current_version"]) != int(version_number):
            raise ReportAssemblyServiceConflict("Only the current IIS report version can be assembled or rendered")
        return report, version

    def _validate_exact_report_source(self, workspace_id: int, investigation_id: str, version: Mapping[str, Any]) -> None:
        contract = self._stored_json(version.get("contract_json"), "contract_json")
        source_snapshot = self._stored_json(version.get("source_snapshot_json"), "source_snapshot_json")
        current_scope = self.report_repo.get_current_approved_scope(workspace_id, investigation_id)
        if (
            str(version.get("scope_version_id") or "") != str(current_scope.get("scope_version_id") or "")
            or int(version.get("scope_version_number") or 0) != int(current_scope.get("version_number") or 0)
            or str(source_snapshot.get("scope_version_id") or "") != str(current_scope.get("scope_version_id") or "")
            or int(source_snapshot.get("scope_version_number") or 0) != int(current_scope.get("version_number") or 0)
        ):
            raise ReportAssemblyServiceConflict("Report version no longer references the current approved IIS scope; create a new governed report version")
        explicit_sources = contract.get("source_references")
        if not isinstance(explicit_sources, list):
            raise ReportAssemblyServiceValidationError("Report contract does not contain a canonical source-reference list")
        try:
            self.report_repo.verify_iis_source_references(
                workspace_id, investigation_id, explicit_sources, current_scope
            )
        except (ValueError, RuntimeError) as exc:
            raise ReportAssemblyServiceConflict(f"Canonical IIS source revalidation failed: {exc}") from exc

    def assemble_document(
        self, *, workspace_id: int, investigation_id: str, report_id: str, version_number: int,
        payload: Mapping[str, Any], actor_id: str, purpose: str,
    ) -> dict[str, Any]:
        access, case = self._authorized_case(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="MANAGE_REPORTS", write=True,
        )
        try:
            request = ReportAssemblyRequest.model_validate(payload)
        except Exception as exc:
            raise ReportAssemblyServiceValidationError(str(exc)) from exc

        self.repo.lock_idempotency(workspace_id, investigation_id, "DOCUMENT", request.idempotency_key)
        replay = self.repo.find_document_by_idempotency(workspace_id, investigation_id, request.idempotency_key)
        if replay:
            if (
                str(replay["report_id"]) != report_id
                or int(replay["version_number"]) != version_number
            ):
                raise ReportAssemblyServiceConflict("Document idempotency key is already bound to another report version")
            _, version = self._load_version(workspace_id, investigation_id, report_id, version_number)
            if (
                str(replay.get("contract_hash") or "").lower() != str(version.get("contract_hash") or "").lower()
                or str(replay.get("source_snapshot_sha256") or "").lower() != str(version.get("source_snapshot_sha256") or "").lower()
            ):
                raise ReportAssemblyServiceConflict("Stored idempotent document is not bound to the immutable report contract and source snapshot")

            # Compare only the originally submitted sections. Server-generated methodology,
            # metadata labels and document ordering may evolve between releases; an idempotent
            # replay must return the exact historical immutable document without rebuilding it.
            try:
                stored_document = self._stored_json(replay.get("document_json"), "replay.document_json")
                stored_section_rows = stored_document.get("sections")
                if not isinstance(stored_section_rows, list):
                    raise ValueError("stored document sections are unavailable")
                stored_authored_sections = [
                    ReportSection.model_validate(item).model_dump(mode="json")
                    for item in stored_section_rows
                    if str(item.get("section_id") or "") != "iis-methodology"
                ]
                requested_sections = [section.model_dump(mode="json") for section in request.sections]
            except Exception as exc:
                raise ReportAssemblyServiceConflict(f"Stored idempotent document cannot be reconciled to its original request: {exc}") from exc

            if sha256_json(stored_document) != str(replay.get("document_sha256") or "").lower():
                raise ReportAssemblyServiceConflict("Stored idempotent document hash verification failed")
            if sha256_json(stored_authored_sections) != sha256_json(requested_sections):
                raise ReportAssemblyServiceConflict("Document idempotency key is already bound to different section content")
            self.db.commit()
            return replay

        try:
            report, version = self._load_version(workspace_id, investigation_id, report_id, version_number)
            if str(version.get("workflow_status") or "").upper() != "DRAFT":
                raise ReportAssemblyServiceConflict("Report document assembly is permitted only for an unsubmitted DRAFT version")
            self._validate_exact_report_source(workspace_id, investigation_id, version)
            try:
                document, built = build_report_document(
                    report=report,
                    version=version,
                    snapshot_value=version["source_snapshot_json"],
                    methodology_value=version["methodology_json"],
                    section_values=request.sections,
                    generated_by=self.GENERATOR_LABEL,
                )
            except ReportAssemblyConflict as exc:
                raise ReportAssemblyServiceConflict(str(exc)) from exc
            except (ReportAssemblyValidationError, ValueError) as exc:
                raise ReportAssemblyServiceValidationError(str(exc)) from exc

            existing = self.repo.get_document(workspace_id, investigation_id, report_id, version_number)
            if existing is not None:
                raise ReportAssemblyServiceConflict("This immutable report version already has an assembled document; create a new report version to change content")

            document_id = f"IIS-RPT-DOC-{uuid4()}"
            event_payload = {
                "report_id": report_id,
                "version_number": version_number,
                "document_id": document_id,
                "document_sha256": built["document_sha256"],
                "contract_hash": built["contract_hash"],
                "source_snapshot_sha256": built["source_snapshot_sha256"],
                "idempotency_key": request.idempotency_key,
                "audience": version["audience"],
                "classification": version["classification"],
                "section_count": built["section_count"],
            }
            append_event(
                self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                investigation_id=investigation_id, event_type="INVESTIGATION_REPORT_DOCUMENT_ASSEMBLED",
                actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                idempotency_key=f"iis-report-document:{request.idempotency_key}", payload=event_payload,
            )
            self.repo.insert_document({
                "document_id": document_id,
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
                "report_id": report_id,
                "version_number": version_number,
                "document_json": built["document_json"],
                "document_sha256": built["document_sha256"],
                "contract_hash": built["contract_hash"],
                "source_snapshot_sha256": built["source_snapshot_sha256"],
                "section_count": built["section_count"],
                "created_by_user_id": str(actor_id),
                "created_by_assignment_id": str(access["assignment_id"]),
                "idempotency_key": request.idempotency_key,
            })
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

        result = self.repo.get_document(workspace_id, investigation_id, report_id, version_number)
        return result or {"document_id": document_id, **event_payload}

    @staticmethod
    def _verification_uri(
        *, base_url: str | None, workspace_id: int, investigation_id: str,
        report_id: str, version_number: int, artifact_id: str,
    ) -> str | None:
        if not base_url:
            return None
        parsed = urlsplit(str(base_url).strip())
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ReportAssemblyServiceValidationError(
                "Report verification base URL must be an HTTP(S) origin without credentials, path, query or fragment"
            )
        hostname = (parsed.hostname or "").casefold()
        if parsed.scheme == "http" and hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ReportAssemblyServiceValidationError("Non-local report verification origins must use HTTPS")
        origin = f"{parsed.scheme}://{parsed.netloc}"
        case_segment = quote(str(investigation_id), safe="")
        query = (
            f"verifyReport={quote(str(report_id), safe='')}"
            f"&verifyVersion={int(version_number)}"
            f"&verifyArtifact={quote(str(artifact_id), safe='')}"
        )
        return (
            f"{origin}/workspace/{int(workspace_id)}/institutional-investigation-v2/"
            f"cases/{case_segment}/reporting-closure?{query}"
        )

    def _assert_integrity_record_link(
        self, *, workspace_id: int, artifact: Mapping[str, Any], required: bool = False,
    ) -> dict[str, Any] | None:
        """Verify the exact IIS-linked AIV2 record through its independent session."""
        artifact_id = artifact.get("integrity_artifact_id")
        artifact_version = artifact.get("integrity_artifact_version")
        manifest_sha256 = artifact.get("integrity_manifest_sha256")
        signing_key_id = artifact.get("integrity_signing_key_id")
        values = (artifact_id, artifact_version, manifest_sha256, signing_key_id)
        if all(value is None for value in values):
            if required:
                raise ReportAssemblyServiceConflict(
                    "IIS artifact has no shared integrity registration; submission is blocked in ENFORCE mode"
                )
            return None
        if any(value is None for value in values):
            raise ReportAssemblyServiceConflict("IIS artifact has an incomplete shared integrity record link")

        runtime = resolve_iis_runtime_for_registration(self.db, workspace_id)
        if runtime is None or getattr(runtime, "integrity_session", None) is None:
            raise ReportAssemblyServiceConflict(
                "IIS shared integrity verification requires the request-bound independent AIV2 session"
            )

        expected_fields = {
            "artifact_version": int(artifact.get("version_number") or 0),
            "producer_domain": "INSTITUTIONAL_INVESTIGATION",
            "producer_kind": "IIS_REPORT_PDF",
            "producer_artifact_ref": str(artifact.get("artifact_id") or ""),
            "producer_version": "IIS-08-03/1.0.0",
            "artifact_role": "IIS_INTERNAL_REVIEW_REPORT",
            "classification": str(artifact.get("classification") or "").upper(),
            "file_name": str(artifact.get("file_name") or ""),
            "media_type": str(artifact.get("media_type") or "").lower(),
            "byte_length": int(artifact.get("byte_length") or 0),
            "content_sha256": str(artifact.get("content_sha256") or "").lower(),
            "signing_key_id": str(signing_key_id),
        }
        try:
            proof = verify_registered_artifact(
                runtime.integrity_session,
                workspace_id=workspace_id,
                artifact_id=str(artifact_id),
                artifact_version=int(artifact_version),
                expected_manifest_sha256=str(manifest_sha256).strip().lower(),
                expected_fields=expected_fields,
            )
        except ArtifactIntegrityVerificationError as exc:
            raise ReportAssemblyServiceConflict(
                "IIS artifact failed exact AIV2 manifest, record or signing-key verification"
            ) from exc

        if proof.get("verification_status") != "VERIFIED":
            raise ReportAssemblyServiceConflict(
                "IIS artifact signature is not valid and trusted under the AIV2 signing-key lifecycle"
            )
        return proof

    def _read_artifact_bytes(self, *, workspace_id: int, storage_key: str) -> bytes:
        try:
            return read_iis_artifact_bytes(
                storage_key,
                workspace_id=workspace_id,
                session=self.db,
                legacy_storage=self.storage,
            )
        except IISArtifactIntegrityError as exc:
            raise ReportAssemblyServiceConflict(str(exc)) from exc

    def render_pdf(
        self, *, workspace_id: int, investigation_id: str, report_id: str, version_number: int,
        idempotency_key: str, actor_id: str, purpose: str,
        verification_base_url: str | None = None,
    ) -> dict[str, Any]:
        access, case = self._authorized_case(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="MANAGE_REPORTS", write=True,
        )
        if not isinstance(idempotency_key, str) or not 8 <= len(idempotency_key.strip()) <= 256:
            raise ReportAssemblyServiceValidationError("idempotency_key must contain 8 to 256 characters")
        idempotency_key = idempotency_key.strip()
        self.repo.lock_idempotency(workspace_id, investigation_id, "PDF", idempotency_key)
        integrity_runtime = resolve_iis_runtime_for_registration(self.db, workspace_id)

        replay = self.repo.find_artifact_by_idempotency(workspace_id, investigation_id, idempotency_key)
        if replay:
            if str(replay["report_id"]) != report_id or int(replay["version_number"]) != version_number:
                raise ReportAssemblyServiceConflict("Artifact idempotency key is already bound to another report version")
            if integrity_runtime is not None:
                self._assert_integrity_record_link(workspace_id=workspace_id, artifact=replay, required=True)
            self.db.commit()
            return replay

        stored_key: str | None = None
        shared_storage_write = False
        try:
            report, version = self._load_version(workspace_id, investigation_id, report_id, version_number)
            if str(version.get("workflow_status") or "").upper() != "DRAFT":
                raise ReportAssemblyServiceConflict("IIS-08-03 creates internal review PDFs only for DRAFT report versions")
            # The document registry is append-only; _load_version locks the governed parent rows.
            document_row = self.repo.get_document(workspace_id, investigation_id, report_id, version_number)
            if document_row is None:
                raise ReportAssemblyServiceConflict("An immutable report document must be assembled before PDF rendering")
            if str(version.get("audience") or "").upper() not in self.INTERNAL_AUDIENCES:
                raise ReportAssemblyServiceConflict("Only INTERNAL_REVIEWER and MANAGEMENT report audiences may be rendered in IIS-08-03")

            document_json = self._stored_json(document_row.get("document_json"), "document_json")
            document_hash = sha256_json(document_json)
            if document_hash != str(document_row.get("document_sha256") or "").lower():
                raise ReportAssemblyServiceConflict("Assembled document hash verification failed")
            if (
                str(document_row.get("contract_hash") or "").lower() != str(version.get("contract_hash") or "").lower()
                or str(document_row.get("source_snapshot_sha256") or "").lower() != str(version.get("source_snapshot_sha256") or "").lower()
            ):
                raise ReportAssemblyServiceConflict("Assembled document is not bound to the exact immutable report contract and source snapshot")

            from app.services.reporting_v2.contracts.report_document import ReportDocument
            from pydantic import ValidationError
            try:
                document = ReportDocument.model_validate(document_json)
            except ValidationError as exc:
                raise ReportAssemblyServiceValidationError(f"Stored Reporting V2 document contract is invalid: {exc}") from exc

            existing = self.repo.get_artifact_for_document(
                workspace_id, investigation_id, report_id, version_number, str(document_row["document_id"])
            )
            if existing is not None:
                raise ReportAssemblyServiceConflict("This immutable report document already has its one PDF artifact; use its existing artifact record")

            artifact_id = f"IIS-RPT-ART-{uuid4()}"
            verify_base = verification_base_url or os.environ.get("TTL_IIS_REPORT_VERIFICATION_BASE_URL")
            if not verify_base and callable(getattr(self.renderer, "render_with_verification", None)):
                raise ReportAssemblyServiceValidationError(
                    "Report PDF generation requires the same-origin verification base URL. "
                    "The Reporting & Closure UI supplies it automatically; direct API callers must provide it."
                )
            verification_uri = self._verification_uri(
                base_url=verify_base,
                workspace_id=workspace_id,
                investigation_id=investigation_id,
                report_id=report_id,
                version_number=version_number,
                artifact_id=artifact_id,
            )
            if verification_uri and hasattr(self.renderer, "render_with_verification"):
                rendered = self.renderer.render_with_verification(
                    document, verification_uri=verification_uri, verification_ref=artifact_id,
                )
            elif verification_uri and self.renderer.__class__.__name__ == "PDFRenderer":
                raise ReportAssemblyServiceValidationError(
                    "The configured shared PDF renderer does not support governed verification QR rendering"
                )
            else:
                rendered = self.renderer.render(document)
            if rendered.media_type != "application/pdf" or not rendered.content.startswith(b"%PDF-"):
                raise ReportAssemblyServiceValidationError("Shared Reporting V2 renderer did not return a valid PDF")
            artifact_hash = rendered.sha256.lower()
            storage_key = (
                f"iis-reports/{report_id}/v{version_number:06d}/"
                f"{artifact_hash[:20]}-{artifact_id.rsplit('-', 1)[-1]}.pdf"
            )
            integrity_registration = None
            if integrity_runtime is not None:
                integrity_context = IISReportPDFIntegrityContext(
                    workspace_id=workspace_id,
                    investigation_id=investigation_id,
                    report_id=report_id,
                    version_number=version_number,
                    document_id=str(document_row["document_id"]),
                    artifact_id=artifact_id,
                    document_sha256=document_hash,
                    contract_hash=str(version["contract_hash"]).lower(),
                    source_snapshot_sha256=str(version["source_snapshot_sha256"]).lower(),
                    classification=str(version["classification"]),
                    audience=str(version["audience"]),
                    disclosure_layer=str(version["disclosure_layer"]),
                    actor_id=actor_id,
                    renderer_id=str(rendered.renderer_id),
                    renderer_version=str(rendered.renderer_version),
                    engine_version=str(rendered.engine_version),
                )
                logical_identity = "|".join((
                    str(workspace_id), str(investigation_id), str(report_id),
                    str(version_number), str(document_row["document_id"]), str(artifact_id),
                ))
                logical_key = f"iis-reports/{hashlib.sha256(logical_identity.encode('utf-8')).hexdigest()}/original.pdf"
                try:
                    stored, integrity_registration = register_and_store_iis_report_pdf(
                        integrity_runtime, rendered, document, integrity_context, logical_key,
                    )
                except IISArtifactIntegrityError as exc:
                    raise ReportAssemblyServiceConflict(str(exc)) from exc
                storage_key = stored.key
                stored_key = stored.key
                shared_storage_write = True
            else:
                stored = self.storage.put(storage_key, rendered.content, rendered.media_type)
                stored_key = stored.key
                storage_key = stored.key

            if stored.sha256.lower() != artifact_hash or int(stored.byte_length) != int(rendered.byte_length):
                raise ReportAssemblyServiceConflict("Stored PDF bytes do not match the renderer's immutable artifact hash")

            event_payload = {
                "report_id": report_id,
                "version_number": version_number,
                "document_id": str(document_row["document_id"]),
                "artifact_id": artifact_id,
                "document_sha256": document_hash,
                "content_sha256": artifact_hash,
                "contract_hash": str(version["contract_hash"]),
                "source_snapshot_sha256": str(version["source_snapshot_sha256"]),
                "audience": str(version["audience"]).upper(),
                "disclosure_layer": str(version["disclosure_layer"]).upper(),
                "artifact_status": "INTERNAL_REVIEW_COPY",
                "idempotency_key": idempotency_key,
            }
            if integrity_registration is not None:
                event_payload.update({
                    "integrity_artifact_id": str(integrity_registration.artifact_id),
                    "integrity_artifact_version": int(integrity_registration.artifact_version),
                    "integrity_manifest_sha256": str(integrity_registration.manifest_sha256),
                    "integrity_signing_key_id": str(integrity_registration.signing_key_id),
                })
            append_event(
                self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                investigation_id=investigation_id, event_type="INVESTIGATION_REPORT_ARTIFACT_RENDERED",
                actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                idempotency_key=f"iis-report-artifact:{idempotency_key}", payload=event_payload,
            )
            artifact_values = {
                "artifact_id": artifact_id,
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
                "report_id": report_id,
                "version_number": version_number,
                "document_id": str(document_row["document_id"]),
                "artifact_format": "PDF",
                "audience": str(version["audience"]).upper(),
                "disclosure_layer": str(version["disclosure_layer"]).upper(),
                "classification": str(version["classification"]).upper(),
                "layout_id": rendered.layout_id,
                "layout_version": rendered.layout_version,
                "renderer_id": rendered.renderer_id,
                "renderer_version": rendered.renderer_version,
                "engine_version": rendered.engine_version,
                "media_type": rendered.media_type,
                "file_name": rendered.file_name,
                "storage_key": storage_key,
                "content_sha256": artifact_hash,
                "document_sha256": document_hash,
                "contract_hash": str(version["contract_hash"]),
                "source_snapshot_sha256": str(version["source_snapshot_sha256"]),
                "byte_length": int(rendered.byte_length),
                "artifact_status": "INTERNAL_REVIEW_COPY",
                "created_by_user_id": str(actor_id),
                "created_by_assignment_id": str(access["assignment_id"]),
                "idempotency_key": idempotency_key,
            }
            if integrity_registration is not None:
                artifact_values.update({
                    "integrity_artifact_id": str(integrity_registration.artifact_id),
                    "integrity_artifact_version": int(integrity_registration.artifact_version),
                    "integrity_manifest_sha256": str(integrity_registration.manifest_sha256),
                    "integrity_signing_key_id": str(integrity_registration.signing_key_id),
                })
            self.repo.insert_artifact(artifact_values)
            self.db.commit()
        except Exception:
            self.db.rollback()
            # Shared originals are write-once preserved objects. A failed SQL
            # transaction may leave an unreferenced CAS object for later orphan
            # reconciliation; it must never delete or mutate the original bytes.
            if stored_key and not shared_storage_write:
                try:
                    self.storage.delete(stored_key)
                except Exception:
                    # Preserve the original failure; orphan cleanup remains separate.
                    pass
            raise

        artifact = self.repo.get_artifact_for_document(
            workspace_id, investigation_id, report_id, version_number, str(document_row["document_id"])
        )
        return artifact or {"artifact_id": artifact_id, **event_payload, "storage_key": storage_key}

    def assert_artifact_ready_for_submission(
        self, *, workspace_id: int, investigation_id: str, report_id: str, version_number: int,
        expected_contract_hash: str, expected_source_snapshot_sha256: str,
    ) -> dict[str, Any]:
        """Re-read and verify the exact persisted PDF bytes before report submission."""
        document_row = self.repo.get_document(
            workspace_id, investigation_id, report_id, version_number
        )
        if document_row is None:
            raise ReportAssemblyServiceConflict(
                "Report submission requires an immutable assembled document"
            )
        document_json = self._stored_json(document_row.get("document_json"), "document_json")
        document_hash = sha256_json(document_json)
        if document_hash != str(document_row.get("document_sha256") or "").lower():
            raise ReportAssemblyServiceConflict(
                "Stored assembled document bytes failed integrity verification"
            )
        if (
            str(document_row.get("contract_hash") or "").lower() != expected_contract_hash.lower()
            or str(document_row.get("source_snapshot_sha256") or "").lower()
                != expected_source_snapshot_sha256.lower()
        ):
            raise ReportAssemblyServiceConflict(
                "Stored document is not bound to the exact report contract and source snapshot"
            )

        artifact = self.repo.get_artifact_for_document(
            workspace_id, investigation_id, report_id, version_number,
            str(document_row["document_id"]),
        )
        if artifact is None:
            raise ReportAssemblyServiceConflict(
                "Report submission requires a PDF artifact rendered from the exact assembled document"
            )
        if str(artifact.get("artifact_status") or "") != "INTERNAL_REVIEW_COPY":
            raise ReportAssemblyServiceConflict(
                "Only an internal review PDF artifact can satisfy report submission"
            )
        if (
            str(artifact.get("document_sha256") or "").lower() != document_hash
            or str(artifact.get("contract_hash") or "").lower() != expected_contract_hash.lower()
            or str(artifact.get("source_snapshot_sha256") or "").lower()
                != expected_source_snapshot_sha256.lower()
        ):
            raise ReportAssemblyServiceConflict(
                "PDF artifact is not bound to the exact assembled document, contract and source snapshot"
            )
        integrity_runtime = resolve_iis_runtime_for_registration(self.db, workspace_id)
        if integrity_runtime is not None:
            self._assert_integrity_record_link(workspace_id=workspace_id, artifact=artifact, required=True)
        elif artifact.get("integrity_artifact_id") is not None:
            self._assert_integrity_record_link(workspace_id=workspace_id, artifact=artifact, required=False)
        try:
            content = self._read_artifact_bytes(workspace_id=workspace_id, storage_key=str(artifact["storage_key"]))
        except Exception as exc:
            raise ReportAssemblyServiceConflict(
                "Stored PDF artifact is unavailable; report submission is blocked"
            ) from exc
        digest = hashlib.sha256(content).hexdigest()
        if (
            digest != str(artifact.get("content_sha256") or "").lower()
            or len(content) != int(artifact.get("byte_length") or 0)
            or not content.startswith(b"%PDF-")
        ):
            raise ReportAssemblyServiceConflict(
                "Stored PDF artifact failed byte-level integrity verification; report submission is blocked"
            )
        return artifact

    def list_artifacts(
        self, *, workspace_id: int, investigation_id: str, report_id: str, version_number: int,
        actor_id: str, purpose: str,
    ) -> list[dict[str, Any]]:
        self._authorized_case(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="READ_REPORTS", write=False,
        )
        self.report_repo.get_report(workspace_id, investigation_id, report_id)
        self.report_repo.get_version(workspace_id, investigation_id, report_id, version_number)
        return self.repo.list_artifacts(workspace_id, investigation_id, report_id, version_number)

    def read_artifact(
        self, *, workspace_id: int, investigation_id: str, report_id: str, version_number: int,
        artifact_id: str, actor_id: str, purpose: str,
    ) -> tuple[dict[str, Any], bytes]:
        self._authorized_case(
            workspace_id=workspace_id, investigation_id=investigation_id, actor_id=actor_id,
            purpose=purpose, action="READ_REPORTS", write=False,
        )
        artifact = self.repo.get_artifact(workspace_id, investigation_id, report_id, version_number, artifact_id)
        if artifact is None:
            raise KeyError("IIS report artifact not found")
        if str(artifact.get("artifact_status") or "") != "INTERNAL_REVIEW_COPY":
            raise ReportAssemblyServiceConflict("Artifact is not an authorized internal review copy")
        integrity_runtime = resolve_iis_runtime_for_registration(self.db, workspace_id)
        if integrity_runtime is not None or artifact.get("integrity_artifact_id") is not None:
            self._assert_integrity_record_link(
                workspace_id=workspace_id,
                artifact=artifact,
                required=integrity_runtime is not None,
            )
        content = self._read_artifact_bytes(workspace_id=workspace_id, storage_key=str(artifact["storage_key"]))
        digest = hashlib.sha256(content).hexdigest()
        if digest != str(artifact["content_sha256"]).lower() or len(content) != int(artifact["byte_length"]):
            raise ReportAssemblyServiceConflict("Stored artifact integrity verification failed")
        if not content.startswith(b"%PDF-"):
            raise ReportAssemblyServiceConflict("Stored artifact does not contain a valid PDF signature")
        return artifact, content

    def verify_artifact(
        self, *, workspace_id: int, investigation_id: str, report_id: str, version_number: int,
        artifact_id: str, actor_id: str, purpose: str,
    ) -> dict[str, Any]:
        """Recompute the exact stored PDF digest under normal IIS case-read authorization."""
        artifact, content = self.read_artifact(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            report_id=report_id,
            version_number=version_number,
            artifact_id=artifact_id,
            actor_id=actor_id,
            purpose=purpose,
        )
        report = self.report_repo.get_report(workspace_id, investigation_id, report_id)
        version = self.report_repo.get_version(workspace_id, investigation_id, report_id, version_number)
        actual_digest = hashlib.sha256(content).hexdigest()
        stored_digest = str(artifact.get("content_sha256") or "").lower()
        if actual_digest != stored_digest:
            raise ReportAssemblyServiceConflict("Stored PDF bytes do not match the registered artifact digest")
        integrity_runtime = resolve_iis_runtime_for_registration(self.db, workspace_id)
        integrity_proof = self._assert_integrity_record_link(
            workspace_id=workspace_id,
            artifact=artifact,
            required=integrity_runtime is not None,
        ) if (integrity_runtime is not None or artifact.get("integrity_artifact_id") is not None) else None
        return {
            "integrity_verified": True,
            "verification_method": (
                "SERVER_SIDE_PDF_SHA256_AND_AIV2_ED25519_SIGNATURE"
                if integrity_proof else "SERVER_SIDE_STORED_PDF_SHA256_ONLY"
            ),
            "independently_signed_proof_verified": bool(integrity_proof and integrity_proof.get("verification_status") == "VERIFIED"),
            "report_id": str(report_id),
            "version_number": int(version_number),
            "artifact_id": str(artifact_id),
            "artifact_status": str(artifact.get("artifact_status") or ""),
            "classification": str(artifact.get("classification") or ""),
            "workflow_status": str(version.get("workflow_status") or ""),
            "version_position": (
                "CURRENT" if int(report.get("current_version") or 0) == int(version_number) else "SUPERSEDED"
            ),
            "content_sha256": actual_digest,
            "document_sha256": str(artifact.get("document_sha256") or "").lower(),
            "contract_hash": str(artifact.get("contract_hash") or "").lower(),
            "source_snapshot_sha256": str(artifact.get("source_snapshot_sha256") or "").lower(),
            "integrity_registered": artifact.get("integrity_artifact_id") is not None,
            "integrity_artifact_id": str(artifact.get("integrity_artifact_id") or "") or None,
            "integrity_artifact_version": artifact.get("integrity_artifact_version"),
            "integrity_manifest_sha256": str(artifact.get("integrity_manifest_sha256") or "").strip().lower() or None,
            "integrity_signing_key_id": str(artifact.get("integrity_signing_key_id") or "") or None,
            "signature_valid": integrity_proof.get("signature_valid") if integrity_proof else None,
            "signing_key_trusted_at_issuance": integrity_proof.get("signing_key_trusted_at_issuance") if integrity_proof else None,
            "signature_algorithm": integrity_proof.get("signature_algorithm") if integrity_proof else None,
            "verification_status": integrity_proof.get("verification_status") if integrity_proof else "NOT_REGISTERED",
            "byte_length": len(content),
            "rendered_at": artifact.get("rendered_at"),
        }


__all__ = ["ReportAssemblyService", "ReportAssemblyServiceConflict", "ReportAssemblyServiceValidationError"]
