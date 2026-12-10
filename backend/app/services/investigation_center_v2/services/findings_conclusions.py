from __future__ import annotations

from typing import Any, Mapping
from app.services.investigation_center_v2.contracts.analysis import sha256_json
from app.services.investigation_center_v2.contracts.findings import (
    FindingContractError,
    normalize_conclusion,
    normalize_finding,
)
from app.services.investigation_center_v2.domain.analysis import AnalysisConflict, require_analysis_ready
from app.services.investigation_center_v2.domain.findings import (
    FindingLifecycleConflict,
    validate_conclusion_revision,
    validate_finding_revision,
    validate_record_transition,
)
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.integrations.evidence_registry import (
    EvidenceRegistryAdapter,
    EvidenceRegistryUnavailable,
)
from app.services.investigation_center_v2.integrations.ucs_analysis import (
    UCSAnalysisAdapter,
    UCSAnalysisUnavailable,
)
from app.services.investigation_center_v2.policies.access_policy import require_case_access
from app.services.investigation_center_v2.repositories.analysis_repository import AnalysisRepository
from app.services.investigation_center_v2.repositories.finding_repository import FindingRepository


class FindingServiceValidationError(ValueError):
    """A finding/conclusion service request violates IIS domain ownership or scope."""


class FindingServiceConflict(RuntimeError):
    """A finding/conclusion write conflicts with current governed record state."""


class FindingsConclusionsService:
    """Create, submit, retrieve, revise and supersede IIS-07 findings/conclusions.

    Independent review, approval, recommendations/actions and API routing are
    deliberately outside this service batch. The service does not issue or
    mutate TVS verification decisions or source-domain canonical records.
    """

    VERSION = "1.0.0"

    def __init__(self, db, *, repository=None, analysis_repository=None,
                 evidence_registry_adapter=None):
        self.db = db
        self.repo = repository or FindingRepository(db)
        self.analysis_repo = analysis_repository or AnalysisRepository(db)
        self.evidence_registry_adapter = evidence_registry_adapter

    def _context(self, *, workspace_id: int, investigation_id: str, actor_id: str,
                 purpose: str, action: str, for_update: bool = False,
                 require_current_plan: bool = True):
        access = require_case_access(
            self.db,
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            principal_id=str(actor_id),
            action=action,
            purpose=purpose,
        )
        case = self.analysis_repo.get_case(
            workspace_id, investigation_id, for_update=for_update
        )
        if require_current_plan:
            scope = self.analysis_repo.get_scope(case)
            workplan = self.analysis_repo.get_approved_workplan(case, scope)
            try:
                require_analysis_ready(case, scope, workplan)
            except AnalysisConflict as exc:
                raise FindingServiceConflict(str(exc)) from exc
            return case, scope, workplan, access
        return case, None, None, access

    @staticmethod
    def _assert_payload_case(item: Mapping[str, Any], investigation_id: str) -> None:
        if str(item.get("investigation_id")) != str(investigation_id):
            raise FindingServiceValidationError("Record investigation_id must match the authorized investigation")

    @staticmethod
    def _assert_scope(item: Mapping[str, Any], scope: Mapping[str, Any]) -> None:
        if (str(item.get("scope_version_id")) != str(scope.get("scope_version_id"))
                or int(item.get("scope_version_number") or 0) != int(scope.get("scope_version_number") or 0)):
            raise FindingServiceValidationError(
                "Finding/conclusion must bind to the exact current approved scope version"
            )

    def _registry_adapter(self):
        if self.evidence_registry_adapter is None:
            self.evidence_registry_adapter = EvidenceRegistryAdapter()
        return self.evidence_registry_adapter

    def _validate_claim_verification_reference(
        self, *, workspace_id: int, case: Mapping[str, Any], reference: Mapping[str, Any] | None
    ) -> None:
        if reference is None:
            return
        claim_id = case.get("claim_id")
        claim_version = case.get("version_number")
        composite_snapshot_id = case.get("composite_snapshot_id")
        if claim_id is None or claim_version is None or not composite_snapshot_id:
            raise FindingServiceValidationError(
                "An IIS case without an exact case-linked UCS claim snapshot cannot introduce a TVS claim-verification reference"
            )
        try:
            snapshot = UCSAnalysisAdapter.load_exact(
                self.db,
                workspace_id=workspace_id,
                claim_id=int(claim_id),
                version_number=int(claim_version),
                composite_snapshot_id=str(composite_snapshot_id),
            )
            safe = UCSAnalysisAdapter.extract(
                snapshot=snapshot,
                workspace_id=workspace_id,
                claim_id=int(claim_id),
                version_number=int(claim_version),
                composite_snapshot_id=str(composite_snapshot_id),
            )
        except (UCSAnalysisUnavailable, ValueError) as exc:
            raise FindingServiceValidationError(
                "The case's exact canonical UCS/TVS lineage could not be verified"
            ) from exc
        tvs = safe.get("TVS") if isinstance(safe.get("TVS"), Mapping) else {}
        exact_ids = {str(tvs.get("certificate_id") or ""), str(tvs.get("snapshot_id") or "")}
        exact_ids.discard("")
        if str(reference.get("canonical_id")) not in exact_ids:
            raise FindingServiceValidationError(
                "TVS verification reference must identify the certificate/snapshot in the exact case-linked UCS snapshot"
            )
        expected_snapshot = tvs.get("snapshot_id")
        if reference.get("snapshot_id") is not None and str(reference["snapshot_id"]) != str(expected_snapshot or ""):
            raise FindingServiceValidationError("TVS snapshot_id does not match the exact case-linked verification snapshot")
        if reference.get("version") is not None:
            expected_version = tvs.get("version")
            if expected_version is None or str(reference["version"]) != str(expected_version):
                raise FindingServiceValidationError("TVS verification version does not match the exact case-linked certificate")

    def _validate_finding_source_references(
        self, *, workspace_id: int, investigation_id: str, case: Mapping[str, Any], item: Mapping[str, Any]
    ) -> None:
        for relationship in item["evidence_relationships"]:
            reference = relationship["canonical_reference"]
            domain = str(reference["domain"]).upper()
            object_type = str(reference["object_type"]).upper()
            if (domain, object_type) == ("EVIDENCE_REGISTRY", "EVIDENCE_RECORD"):
                version = reference.get("version")
                if version is None or not str(version).isdigit() or int(version) < 1:
                    raise FindingServiceValidationError(
                        "Canonical Evidence Registry references must identify an exact positive evidence version"
                    )
                try:
                    identity = self._registry_adapter().get_identity(
                        workspace_id=workspace_id,
                        canonical_evidence_id=str(reference["canonical_id"]),
                        expected_version=int(version),
                    )
                except (KeyError, ValueError, EvidenceRegistryUnavailable) as exc:
                    raise FindingServiceValidationError(
                        "Canonical Evidence Registry record/version could not be verified in this workspace"
                    ) from exc
                if int(identity.workspace_id) != int(workspace_id):
                    raise FindingServiceValidationError("Canonical Evidence Registry reference is outside this workspace")
                try:
                    linked = self.repo.validate_case_evidence_link(
                        workspace_id=workspace_id, investigation_id=investigation_id,
                        canonical_evidence_id=str(reference["canonical_id"]),
                        evidence_version=int(version),
                    )
                except KeyError as exc:
                    raise FindingServiceValidationError(
                        "Canonical Evidence Registry version is not linked to this investigation"
                    ) from exc
                if int(linked.get("evidence_version") or 0) != int(identity.evidence_version):
                    raise FindingServiceValidationError(
                        "Investigation evidence link does not preserve the exact Registry evidence version"
                    )
                if str(linked.get("evidence_hash") or "").lower() != str(identity.evidence_hash or "").lower():
                    raise FindingServiceValidationError(
                        "Investigation evidence link hash does not match the canonical Registry evidence hash"
                    )
                if str(linked.get("evidence_type") or "").upper() != str(identity.evidence_type or "").upper():
                    raise FindingServiceValidationError(
                        "Investigation evidence link type does not match the canonical Registry evidence type"
                    )
                continue
            try:
                self.repo.validate_case_reference(
                    workspace_id=workspace_id,
                    investigation_id=investigation_id,
                    reference=reference,
                    expected_scope_version_id=str(item["scope_version_id"]),
                    expected_scope_version_number=int(item["scope_version_number"]),
                )
            except (KeyError, ValueError) as exc:
                raise FindingServiceValidationError(str(exc)) from exc

        self._validate_claim_verification_reference(
            workspace_id=workspace_id,
            case=case,
            reference=item.get("claim_verification_reference"),
        )

    @staticmethod
    def _request_hash(item: Mapping[str, Any]) -> str:
        return sha256_json({key: value for key, value in item.items() if key != "idempotency_key"})

    def _insert_finding_version(
        self, *, workspace_id: int, actor_id: str, item: Mapping[str, Any], payload_hash: str
    ) -> None:
        self.repo.insert_finding_version(
            workspace_id=workspace_id, actor_id=str(actor_id), item=item, payload_hash=payload_hash
        )
        self.repo.insert_finding_relationships(
            workspace_id=workspace_id,
            actor_id=str(actor_id),
            item=item,
            relationships=item["evidence_relationships"],
        )
        self.repo.insert_finding_materiality(
            workspace_id=workspace_id, actor_id=str(actor_id), item=item, payload_hash=payload_hash
        )

    def create_finding(
        self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any],
        actor_id: str, purpose: str
    ) -> dict[str, Any]:
        case, scope, _plan, _access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="MANAGE_ANALYSIS", for_update=True,
        )
        try:
            item = normalize_finding(payload)
        except FindingContractError as exc:
            raise FindingServiceValidationError(str(exc)) from exc
        self._assert_payload_case(item, investigation_id)
        self._assert_scope(item, scope)
        if item["finding_version"] != 1 or item["supersedes_version"] is not None:
            raise FindingServiceValidationError("A new finding must start at version 1 without a superseded version")
        if item["workflow_status"] != "DRAFT":
            raise FindingServiceValidationError("A new finding must be created in DRAFT; submission is a separate operation")
        request_hash = self._request_hash(item)
        self.repo.lock_idempotency(
            workspace_id=workspace_id, investigation_id=investigation_id,
            key=item["idempotency_key"], record_type="FINDING",
        )
        existing = self.repo.find_finding_idempotency(workspace_id, investigation_id, item["idempotency_key"])
        if existing:
            if str(existing["payload_hash"]) != request_hash:
                raise FindingServiceConflict("Finding idempotency key was reused with a different request")
            replay = self.repo.get_finding(
                workspace_id, investigation_id, str(existing["finding_id"]), int(existing["finding_version"])
            )
            self.db.commit()
            replay["replayed"] = True
            return replay

        self._validate_finding_source_references(
            workspace_id=workspace_id, investigation_id=investigation_id, case=case, item=item
        )
        try:
            self.repo.insert_finding_anchor(
                finding_id=item["finding_id"], workspace_id=workspace_id,
                investigation_id=investigation_id, actor_id=str(actor_id),
            )
            self._insert_finding_version(
                workspace_id=workspace_id, actor_id=actor_id, item=item, payload_hash=request_hash
            )
            event = append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="FINDING_CREATED",
                payload={"finding_id": item["finding_id"], "finding_version": 1,
                         "scope_version_id": item["scope_version_id"],
                         "scope_version_number": item["scope_version_number"],
                         "relationship_count": len(item["evidence_relationships"]),
                         "payload_hash": request_hash},
                actor_id=str(actor_id), idempotency_key=f"finding-created:{item['idempotency_key']}",
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        result = self.repo.get_finding(workspace_id, investigation_id, item["finding_id"], 1)
        result["event"] = event
        return result

    def submit_finding(
        self, *, workspace_id: int, investigation_id: str, finding_id: str,
        actor_id: str, purpose: str
    ) -> dict[str, Any]:
        case, scope, _plan, _access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="MANAGE_ANALYSIS", for_update=True,
        )
        current = self.repo.get_finding(workspace_id, investigation_id, finding_id, for_update=True)
        self._assert_scope(current, scope)
        if current["workflow_status"] != "DRAFT":
            raise FindingServiceConflict("Only a DRAFT finding can be submitted for independent review")
        if not current.get("evidence_relationships"):
            raise FindingServiceValidationError("A finding requires at least one verified canonical evidence relationship before submission")
        try:
            validate_record_transition("DRAFT", "UNDER_REVIEW")
        except FindingLifecycleConflict as exc:
            raise FindingServiceConflict(str(exc)) from exc
        try:
            if not self.repo.update_finding_status(
                workspace_id=workspace_id, investigation_id=investigation_id,
                finding_id=finding_id, finding_version=int(current["finding_version"]),
                current_status="DRAFT", target_status="UNDER_REVIEW",
            ):
                raise FindingServiceConflict("Finding changed concurrently; reload before submission")
            event = append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="FINDING_SUBMITTED_FOR_REVIEW",
                payload={"finding_id": finding_id, "finding_version": int(current["finding_version"]),
                         "payload_hash": str(current["payload_hash"])},
                actor_id=str(actor_id),
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        result = self.repo.get_finding(workspace_id, investigation_id, finding_id, int(current["finding_version"]))
        result["event"] = event
        return result

    def revise_finding(
        self, *, workspace_id: int, investigation_id: str, finding_id: str,
        payload: Mapping[str, Any], actor_id: str, purpose: str
    ) -> dict[str, Any]:
        case, scope, _plan, _access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="MANAGE_ANALYSIS", for_update=True,
        )
        try:
            item = normalize_finding(payload)
        except FindingContractError as exc:
            raise FindingServiceValidationError(str(exc)) from exc
        self._assert_payload_case(item, investigation_id)
        self._assert_scope(item, scope)
        if item["finding_id"] != finding_id or item["workflow_status"] != "DRAFT":
            raise FindingServiceValidationError("A finding revision must preserve identity and start as DRAFT")
        request_hash = self._request_hash(item)
        self.repo.lock_idempotency(
            workspace_id=workspace_id, investigation_id=investigation_id,
            key=item["idempotency_key"], record_type="FINDING",
        )
        existing = self.repo.find_finding_idempotency(workspace_id, investigation_id, item["idempotency_key"])
        if existing:
            if str(existing["payload_hash"]) != request_hash or str(existing["finding_id"]) != finding_id:
                raise FindingServiceConflict("Finding revision idempotency key was reused with a different request")
            replay = self.repo.get_finding(
                workspace_id, investigation_id, finding_id, int(existing["finding_version"])
            )
            self.db.commit()
            replay["replayed"] = True
            return replay
        previous = self.repo.get_finding(workspace_id, investigation_id, finding_id, for_update=True)
        try:
            validate_finding_revision(previous, item)
        except FindingLifecycleConflict as exc:
            raise FindingServiceValidationError(str(exc)) from exc
        old_status = str(previous["workflow_status"])
        if old_status not in {"DRAFT", "APPROVED"}:
            raise FindingServiceConflict("Only a DRAFT or APPROVED finding can be revised; under-review records must first be returned through independent review")
        target_old_status = "WITHDRAWN" if old_status == "DRAFT" else "SUPERSEDED"
        try:
            validate_record_transition(old_status, target_old_status)
        except FindingLifecycleConflict as exc:
            raise FindingServiceConflict(str(exc)) from exc
        self._validate_finding_source_references(
            workspace_id=workspace_id, investigation_id=investigation_id, case=case, item=item
        )
        try:
            if not self.repo.update_finding_status(
                workspace_id=workspace_id, investigation_id=investigation_id,
                finding_id=finding_id, finding_version=int(previous["finding_version"]),
                current_status=old_status, target_status=target_old_status,
            ):
                raise FindingServiceConflict("Finding changed concurrently; reload before revision")
            self._insert_finding_version(
                workspace_id=workspace_id, actor_id=actor_id, item=item, payload_hash=request_hash
            )
            event = append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="FINDING_REVISED",
                payload={"finding_id": finding_id, "prior_version": int(previous["finding_version"]),
                         "finding_version": int(item["finding_version"]),
                         "prior_workflow_status": old_status, "prior_terminal_status": target_old_status,
                         "scope_version_id": item["scope_version_id"], "payload_hash": request_hash},
                actor_id=str(actor_id), idempotency_key=f"finding-revised:{item['idempotency_key']}",
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        result = self.repo.get_finding(workspace_id, investigation_id, finding_id, int(item["finding_version"]))
        result["event"] = event
        return result

    def supersede_finding(self, **kwargs) -> dict[str, Any]:
        """Create a replacement version and supersede/withdraw the prior version atomically."""
        return self.revise_finding(**kwargs)

    def list_case_events(
        self, *, workspace_id: int, investigation_id: str,
        actor_id: str, purpose: str, limit: int = 250
    ) -> list[dict[str, Any]]:
        self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="READ",
            require_current_plan=False,
        )
        return self.repo.list_case_events(workspace_id, investigation_id, limit)

    def get_finding(
        self, *, workspace_id: int, investigation_id: str, finding_id: str,
        actor_id: str, purpose: str, finding_version: int | None = None
    ) -> dict[str, Any]:
        self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="READ",
            require_current_plan=False,
        )
        return self.repo.get_finding(workspace_id, investigation_id, finding_id, finding_version)

    def list_findings(
        self, *, workspace_id: int, investigation_id: str,
        actor_id: str, purpose: str, limit: int = 100
    ) -> list[dict[str, Any]]:
        self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="READ",
            require_current_plan=False,
        )
        return self.repo.list_findings(workspace_id, investigation_id, limit)

    def _validate_conclusion_finding_refs(
        self, *, workspace_id: int, investigation_id: str, scope: Mapping[str, Any],
        finding_references: list[dict[str, Any]], require_approved: bool
    ) -> list[dict[str, Any]]:
        rows = self.repo.get_finding_versions_for_conclusion(
            workspace_id=workspace_id, investigation_id=investigation_id,
            finding_references=finding_references,
        )
        for row in rows:
            if (str(row.get("scope_version_id")) != str(scope.get("scope_version_id"))
                    or int(row.get("scope_version_number") or 0) != int(scope.get("scope_version_number") or 0)):
                raise FindingServiceValidationError(
                    "Conclusion references must use exact finding versions from the same approved scope version"
                )
            if require_approved and str(row.get("workflow_status")) != "APPROVED":
                raise FindingServiceConflict(
                    "A conclusion can be submitted only when every exact referenced finding version is independently approved"
                )
        return rows

    def _insert_conclusion_version(
        self, *, workspace_id: int, actor_id: str, item: Mapping[str, Any], payload_hash: str
    ) -> None:
        self.repo.insert_conclusion_version(
            workspace_id=workspace_id, actor_id=str(actor_id), item=item, payload_hash=payload_hash
        )
        self.repo.insert_conclusion_finding_refs(
            workspace_id=workspace_id, actor_id=str(actor_id),
            item=item, finding_refs=item["finding_references"],
        )
        self.repo.insert_conclusion_materiality(
            workspace_id=workspace_id, actor_id=str(actor_id), item=item, payload_hash=payload_hash
        )

    def create_conclusion(
        self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any],
        actor_id: str, purpose: str
    ) -> dict[str, Any]:
        case, scope, _plan, _access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="MANAGE_ANALYSIS", for_update=True,
        )
        try:
            item = normalize_conclusion(payload)
        except FindingContractError as exc:
            raise FindingServiceValidationError(str(exc)) from exc
        self._assert_payload_case(item, investigation_id)
        self._assert_scope(item, scope)
        if item["conclusion_version"] != 1 or item["supersedes_version"] is not None:
            raise FindingServiceValidationError("A new conclusion must start at version 1 without a superseded version")
        if item["workflow_status"] != "DRAFT":
            raise FindingServiceValidationError("A new conclusion must be created in DRAFT; submission is a separate operation")
        request_hash = self._request_hash(item)
        self.repo.lock_idempotency(
            workspace_id=workspace_id, investigation_id=investigation_id,
            key=item["idempotency_key"], record_type="CONCLUSION",
        )
        existing = self.repo.find_conclusion_idempotency(workspace_id, investigation_id, item["idempotency_key"])
        if existing:
            if str(existing["payload_hash"]) != request_hash:
                raise FindingServiceConflict("Conclusion idempotency key was reused with a different request")
            replay = self.repo.get_conclusion(
                workspace_id, investigation_id, str(existing["conclusion_id"]), int(existing["conclusion_version"])
            )
            self.db.commit()
            replay["replayed"] = True
            return replay
        self._validate_conclusion_finding_refs(
            workspace_id=workspace_id, investigation_id=investigation_id, scope=scope,
            finding_references=item["finding_references"], require_approved=False,
        )
        self._validate_claim_verification_reference(
            workspace_id=workspace_id, case=case,
            reference=item.get("claim_verification_reference"),
        )
        try:
            self.repo.insert_conclusion_anchor(
                conclusion_id=item["conclusion_id"], workspace_id=workspace_id,
                investigation_id=investigation_id, actor_id=str(actor_id),
            )
            self._insert_conclusion_version(
                workspace_id=workspace_id, actor_id=actor_id, item=item, payload_hash=request_hash
            )
            event = append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="CONCLUSION_CREATED",
                payload={"conclusion_id": item["conclusion_id"], "conclusion_version": 1,
                         "scope_version_id": item["scope_version_id"],
                         "scope_version_number": item["scope_version_number"],
                         "finding_reference_count": len(item["finding_references"]),
                         "payload_hash": request_hash},
                actor_id=str(actor_id), idempotency_key=f"conclusion-created:{item['idempotency_key']}",
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        result = self.repo.get_conclusion(workspace_id, investigation_id, item["conclusion_id"], 1)
        result["event"] = event
        return result

    def submit_conclusion(
        self, *, workspace_id: int, investigation_id: str, conclusion_id: str,
        actor_id: str, purpose: str
    ) -> dict[str, Any]:
        _case, scope, _plan, _access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="MANAGE_ANALYSIS", for_update=True,
        )
        current = self.repo.get_conclusion(workspace_id, investigation_id, conclusion_id, for_update=True)
        self._assert_scope(current, scope)
        if current["workflow_status"] != "DRAFT":
            raise FindingServiceConflict("Only a DRAFT conclusion can be submitted")
        self._validate_conclusion_finding_refs(
            workspace_id=workspace_id, investigation_id=investigation_id, scope=scope,
            finding_references=current["finding_references"], require_approved=True,
        )
        try:
            validate_record_transition("DRAFT", "UNDER_REVIEW")
        except FindingLifecycleConflict as exc:
            raise FindingServiceConflict(str(exc)) from exc
        try:
            if not self.repo.update_conclusion_status(
                workspace_id=workspace_id, investigation_id=investigation_id,
                conclusion_id=conclusion_id, conclusion_version=int(current["conclusion_version"]),
                current_status="DRAFT", target_status="UNDER_REVIEW",
            ):
                raise FindingServiceConflict("Conclusion changed concurrently; reload before submission")
            event = append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="CONCLUSION_SUBMITTED_FOR_REVIEW",
                payload={"conclusion_id": conclusion_id,
                         "conclusion_version": int(current["conclusion_version"]),
                         "finding_reference_count": len(current["finding_references"]),
                         "payload_hash": str(current["payload_hash"])},
                actor_id=str(actor_id),
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        result = self.repo.get_conclusion(workspace_id, investigation_id, conclusion_id, int(current["conclusion_version"]))
        result["event"] = event
        return result

    def revise_conclusion(
        self, *, workspace_id: int, investigation_id: str, conclusion_id: str,
        payload: Mapping[str, Any], actor_id: str, purpose: str
    ) -> dict[str, Any]:
        case, scope, _plan, _access = self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="MANAGE_ANALYSIS", for_update=True,
        )
        try:
            item = normalize_conclusion(payload)
        except FindingContractError as exc:
            raise FindingServiceValidationError(str(exc)) from exc
        self._assert_payload_case(item, investigation_id)
        self._assert_scope(item, scope)
        if item["conclusion_id"] != conclusion_id or item["workflow_status"] != "DRAFT":
            raise FindingServiceValidationError("A conclusion revision must preserve identity and start as DRAFT")
        request_hash = self._request_hash(item)
        self.repo.lock_idempotency(
            workspace_id=workspace_id, investigation_id=investigation_id,
            key=item["idempotency_key"], record_type="CONCLUSION",
        )
        existing = self.repo.find_conclusion_idempotency(workspace_id, investigation_id, item["idempotency_key"])
        if existing:
            if str(existing["payload_hash"]) != request_hash or str(existing["conclusion_id"]) != conclusion_id:
                raise FindingServiceConflict("Conclusion revision idempotency key was reused with a different request")
            replay = self.repo.get_conclusion(
                workspace_id, investigation_id, conclusion_id, int(existing["conclusion_version"])
            )
            self.db.commit()
            replay["replayed"] = True
            return replay
        previous = self.repo.get_conclusion(workspace_id, investigation_id, conclusion_id, for_update=True)
        try:
            validate_conclusion_revision(previous, item)
        except FindingLifecycleConflict as exc:
            raise FindingServiceValidationError(str(exc)) from exc
        old_status = str(previous["workflow_status"])
        if old_status not in {"DRAFT", "APPROVED"}:
            raise FindingServiceConflict("Only a DRAFT or APPROVED conclusion can be revised; under-review records must first be returned through independent review")
        target_old_status = "WITHDRAWN" if old_status == "DRAFT" else "SUPERSEDED"
        try:
            validate_record_transition(old_status, target_old_status)
        except FindingLifecycleConflict as exc:
            raise FindingServiceConflict(str(exc)) from exc
        self._validate_conclusion_finding_refs(
            workspace_id=workspace_id, investigation_id=investigation_id, scope=scope,
            finding_references=item["finding_references"], require_approved=False,
        )
        self._validate_claim_verification_reference(
            workspace_id=workspace_id, case=case,
            reference=item.get("claim_verification_reference"),
        )
        try:
            if not self.repo.update_conclusion_status(
                workspace_id=workspace_id, investigation_id=investigation_id,
                conclusion_id=conclusion_id, conclusion_version=int(previous["conclusion_version"]),
                current_status=old_status, target_status=target_old_status,
            ):
                raise FindingServiceConflict("Conclusion changed concurrently; reload before revision")
            self._insert_conclusion_version(
                workspace_id=workspace_id, actor_id=actor_id, item=item, payload_hash=request_hash
            )
            event = append_event(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                aggregate_type="CASE", aggregate_id=investigation_id,
                event_type="CONCLUSION_REVISED",
                payload={"conclusion_id": conclusion_id,
                         "prior_version": int(previous["conclusion_version"]),
                         "conclusion_version": int(item["conclusion_version"]),
                         "prior_workflow_status": old_status,
                         "prior_terminal_status": target_old_status,
                         "scope_version_id": item["scope_version_id"],
                         "payload_hash": request_hash},
                actor_id=str(actor_id), idempotency_key=f"conclusion-revised:{item['idempotency_key']}",
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        result = self.repo.get_conclusion(workspace_id, investigation_id, conclusion_id, int(item["conclusion_version"]))
        result["event"] = event
        return result

    def supersede_conclusion(self, **kwargs) -> dict[str, Any]:
        """Create a replacement conclusion version and supersede the previous version."""
        return self.revise_conclusion(**kwargs)

    def get_conclusion(
        self, *, workspace_id: int, investigation_id: str, conclusion_id: str,
        actor_id: str, purpose: str, conclusion_version: int | None = None
    ) -> dict[str, Any]:
        self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="READ",
            require_current_plan=False,
        )
        return self.repo.get_conclusion(workspace_id, investigation_id, conclusion_id, conclusion_version)

    def list_conclusions(
        self, *, workspace_id: int, investigation_id: str,
        actor_id: str, purpose: str, limit: int = 100
    ) -> list[dict[str, Any]]:
        self._context(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, purpose=purpose, action="READ",
            require_current_plan=False,
        )
        return self.repo.list_conclusions(workspace_id, investigation_id, limit)


__all__ = [
    "FindingServiceConflict",
    "FindingServiceValidationError",
    "FindingsConclusionsService",
]
