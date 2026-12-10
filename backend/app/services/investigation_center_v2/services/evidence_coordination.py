from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from secrets import token_hex
from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy import text

from app.models.workspace_access_scope_assignment import WorkspaceAccessScopeAssignment
from app.models.workspace_domain_access_grant import WorkspaceDomainAccessGrant
from app.models.workspace_elevated_permission_grant import WorkspaceElevatedPermissionGrant
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.models.workspace_membership import WorkspaceMembership

from app.services.investigation_center_v2.contracts.derived_artifact_types import normalize_derived_artifact_type
from app.services.investigation_center_v2.contracts.evidence import (
    EvidenceValidationError, normalize_evidence_requirement, normalize_evidence_link,
    normalize_preservation, normalize_derived_artifact_request,
)
from app.services.investigation_center_v2.contracts.referral import canonical_json
from app.services.investigation_center_v2.domain.evidence import RegistryEvidenceIdentity
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.integrations.evidence_registry import (
    EvidenceRegistryAdapter, EvidenceRegistryUnavailable,
)
from app.services.investigation_center_v2.integrations.institutional_evidence_connectivity import (
    IECRequestValidationError, InstitutionalEvidenceConnectivityAdapter,
)
from app.services.investigation_center_v2.policies.access_policy import (
    case_action_is_permitted,
    require_case_access,
)
from app.services.investigation_center_v2.policies.evidence_policy import (
    EvidencePolicyConflict, require_authorized_case, require_scope_bound_requirement,
    require_registry_lifecycle_linkable, require_preservation_verifier,
)
from app.services.investigation_center_v2.repositories.evidence_repository import EvidenceRepository


class EvidenceCoordinationConflict(RuntimeError):
    pass


class EvidenceCoordinationService:
    VERSION = "1.0.0"

    def __init__(self, db, *, registry_adapter: EvidenceRegistryAdapter | None = None,
                 iec_adapter: InstitutionalEvidenceConnectivityAdapter | None = None) -> None:
        self.db = db
        self.repo = EvidenceRepository(db)
        self.registry = registry_adapter or EvidenceRegistryAdapter(db=db)
        self.iec = iec_adapter or InstitutionalEvidenceConnectivityAdapter()

    def _case(self, *, workspace_id: int, investigation_id: str, for_update: bool = False) -> dict:
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=for_update)
        require_authorized_case(case)
        return case

    def _access(self, *, workspace_id: int, investigation_id: str, actor_id: str,
                action: str, purpose: str) -> dict:
        return require_case_access(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_id), action=action, purpose=purpose,
        )

    def _current_scope(self, *, workspace_id: int, investigation_id: str, case: Mapping[str, Any]) -> dict:
        scope = self.repo.get_scope(
            workspace_id=workspace_id, investigation_id=investigation_id,
            version_number=int(case["current_scope_version"]),
        )
        if int(scope["mandate_version"]) != int(case["current_mandate_version"]):
            raise EvidenceCoordinationConflict("Current scope is not bound to the current approved mandate")
        return scope

    def _load_derived_artifact_provenance_context(
        self, *, workspace_id: int, investigation_id: str, case: Mapping[str, Any],
        scope: Mapping[str, Any], input_evidence_link_ids: list[str] | None = None,
        artifact_type: str | None = None,
    ) -> dict[str, Any]:
        """Return eligible case producers and methodology resolved from one reviewed IIS-06 workpaper."""
        producers = self.db.execute(text("""
            SELECT a.assignment_id, a.role, a.clearance_level,
                   u.name AS producer_name, wm.membership_version
            FROM ttl_iis_case_access_v2 a
            JOIN users u
              ON u.id::text = a.principal_id
            JOIN workspace_memberships wm
              ON wm.workspace_id = a.workspace_id
             AND wm.user_id = u.id
             AND LOWER(wm.membership_status) = 'active'
             AND (wm.activated_at IS NULL OR wm.activated_at <= NOW())
             AND wm.revoked_at IS NULL
             AND wm.suspended_at IS NULL
            WHERE a.workspace_id=:workspace_id
              AND a.investigation_id=:investigation_id
              AND a.principal_type='INTERNAL_USER'
              AND a.revoked_at IS NULL
              AND a.effective_at <= NOW()
              AND (a.expires_at IS NULL OR a.expires_at > NOW())
              AND CASE UPPER(a.clearance_level)
                    WHEN 'INTERNAL' THEN 1
                    WHEN 'CONFIDENTIAL' THEN 2
                    WHEN 'RESTRICTED' THEN 3
                    ELSE 0
                  END >= CASE UPPER(:case_classification)
                    WHEN 'INTERNAL' THEN 1
                    WHEN 'CONFIDENTIAL' THEN 2
                    WHEN 'RESTRICTED' THEN 3
                    ELSE 3
                  END
              AND NOT EXISTS (
                  SELECT 1
                  FROM ttl_iis_case_conflicts_v2 c
                  WHERE c.workspace_id=a.workspace_id
                    AND c.investigation_id=a.investigation_id
                    AND c.principal_type='INTERNAL_USER'
                    AND c.principal_id=a.principal_id
                    AND c.conflict_status IN ('DECLARED','UNDER_REVIEW','RECUSAL_REQUIRED','RECUSAL_ACCEPTED')
              )
            ORDER BY LOWER(u.name), a.role, a.assignment_id
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "case_classification": str(case.get("case_classification") or "RESTRICTED"),
        }).mappings().all()

        methodology, methodology_resolution = self._resolve_reviewed_workpaper_methodology(
            workspace_id=workspace_id, investigation_id=investigation_id, case=case, scope=scope,
            input_evidence_link_ids=input_evidence_link_ids or [], artifact_type=artifact_type, lock=False,
        )

        normalized_producers = []
        for item in producers:
            name = str(item.get("producer_name") or "").strip()
            assignment_id = str(item.get("assignment_id") or "").strip()
            membership_version = item.get("membership_version")
            if not name or not assignment_id or isinstance(membership_version, bool):
                continue
            try:
                membership_version = int(membership_version)
            except (TypeError, ValueError):
                continue
            if membership_version < 1:
                continue
            normalized_producers.append({
                "assignment_id": assignment_id,
                "producer_name": name,
                "role": str(item.get("role") or ""),
                "clearance_level": str(item.get("clearance_level") or ""),
                "membership_version": membership_version,
                "producer_version": f"workspace-membership-v{membership_version}",
            })

        return {
            "producers": normalized_producers,
            "methodology": methodology,
            "methodology_resolution": methodology_resolution,
        }

    def _resolve_derived_artifact_producer(
        self, *, workspace_id: int, investigation_id: str, assignment_id: str,
        case_classification: str,
    ) -> dict[str, Any]:
        """Revalidate the exact producer assignment and current workspace membership at write time."""
        row = self.db.execute(text("""
            SELECT a.assignment_id, a.role, a.clearance_level,
                   u.name AS producer_name, wm.membership_version
            FROM ttl_iis_case_access_v2 a
            JOIN users u ON u.id::text = a.principal_id
            JOIN workspace_memberships wm
              ON wm.workspace_id=a.workspace_id
             AND wm.user_id=u.id
             AND LOWER(wm.membership_status)='active'
             AND (wm.activated_at IS NULL OR wm.activated_at <= NOW())
             AND wm.revoked_at IS NULL
             AND wm.suspended_at IS NULL
            WHERE a.workspace_id=:workspace_id
              AND a.investigation_id=:investigation_id
              AND a.assignment_id=:assignment_id
              AND a.principal_type='INTERNAL_USER'
              AND a.revoked_at IS NULL
              AND a.effective_at <= NOW()
              AND (a.expires_at IS NULL OR a.expires_at > NOW())
              AND CASE UPPER(a.clearance_level)
                    WHEN 'INTERNAL' THEN 1
                    WHEN 'CONFIDENTIAL' THEN 2
                    WHEN 'RESTRICTED' THEN 3
                    ELSE 0
                  END >= CASE UPPER(:case_classification)
                    WHEN 'INTERNAL' THEN 1
                    WHEN 'CONFIDENTIAL' THEN 2
                    WHEN 'RESTRICTED' THEN 3
                    ELSE 3
                  END
              AND NOT EXISTS (
                  SELECT 1
                  FROM ttl_iis_case_conflicts_v2 c
                  WHERE c.workspace_id=a.workspace_id
                    AND c.investigation_id=a.investigation_id
                    AND c.principal_type='INTERNAL_USER'
                    AND c.principal_id=a.principal_id
                    AND c.conflict_status IN ('DECLARED','UNDER_REVIEW','RECUSAL_REQUIRED','RECUSAL_ACCEPTED')
              )
            LIMIT 1
            FOR SHARE OF a, wm, u
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "assignment_id": assignment_id,
            "case_classification": case_classification,
        }).mappings().first()
        if row is None:
            raise EvidenceCoordinationConflict(
                "The selected producer is no longer an active, unconflicted member assigned to this investigation. Refresh the producer list and select an eligible case member."
            )
        membership_version = int(row["membership_version"])
        if membership_version < 1 or not str(row.get("producer_name") or "").strip():
            raise EvidenceCoordinationConflict("The selected case member has incomplete identity provenance and cannot be used as a producer.")
        return {
            "assignment_id": str(row["assignment_id"]),
            "producer_name": str(row["producer_name"]).strip(),
            "role": str(row.get("role") or ""),
            "membership_version": membership_version,
            "producer_version": f"workspace-membership-v{membership_version}",
        }

    def _resolve_reviewed_workpaper_methodology(
        self, *, workspace_id: int, investigation_id: str, case: Mapping[str, Any],
        scope: Mapping[str, Any], input_evidence_link_ids: list[str], artifact_type: str | None, lock: bool,
    ) -> tuple[dict[str, Any] | None, dict[str, str]]:
        """Resolve one accepted workpaper whose approved procedure permits this output type."""
        if not input_evidence_link_ids:
            return None, {
                "status": "INPUTS_REQUIRED",
                "message": "Select evidence inputs. TTL will locate the independently reviewed IIS-06 workpaper that references every selected evidence link.",
            }
        if not artifact_type:
            return None, {
                "status": "ARTIFACT_TYPE_REQUIRED",
                "message": "Select the type of derived output. TTL will only accept a reviewed workpaper whose approved procedure declares support for that output type.",
            }
        try:
            normalized_artifact_type = normalize_derived_artifact_type(artifact_type)
        except ValueError as exc:
            raise EvidenceValidationError(str(exc)) from exc
        if len(input_evidence_link_ids) > 100 or len(input_evidence_link_ids) != len(set(input_evidence_link_ids)):
            raise EvidenceValidationError("Methodology resolution requires 1–100 distinct IIS evidence-link IDs")
        if any(not isinstance(link_id, str) or not link_id.strip() or len(link_id) > 256 for link_id in input_evidence_link_ids):
            raise EvidenceValidationError("Each selected IIS evidence-link ID must be non-empty and at most 256 characters")
        if case.get("current_workplan_version") is None:
            return None, {
                "status": "NO_CURRENT_APPROVED_WORKPLAN",
                "message": "This investigation has no current approved workplan. TTL cannot resolve methodology provenance.",
            }

        linked_rows = self.db.execute(text("""
            SELECT evidence_link_id
            FROM ttl_iis_evidence_links_v2
            WHERE workspace_id=:workspace_id
              AND investigation_id=:investigation_id
              AND evidence_link_id = ANY(:input_link_ids)
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "input_link_ids": input_evidence_link_ids,
        }).mappings().all()
        linked_ids = {str(row["evidence_link_id"]) for row in linked_rows}
        missing_ids = set(input_evidence_link_ids) - linked_ids
        if missing_ids:
            raise EvidenceCoordinationConflict(
                "One or more selected evidence links are no longer available in this investigation. Refresh the evidence register and select the inputs again."
            )

        lock_clause = "FOR SHARE OF w, p" if lock else ""
        rows = self.db.execute(text(f"""
            SELECT w.workpaper_id, w.workplan_id, w.workplan_version,
                   w.methodology_name, w.methodology_version, w.payload_hash AS workpaper_hash,
                   p.plan_hash AS workplan_hash, p.workplan_payload_json
            FROM ttl_iis_analysis_workpapers_v2 w
            JOIN ttl_iis_workplans_v2 p
              ON p.workspace_id=w.workspace_id
             AND p.investigation_id=w.investigation_id
             AND p.workplan_id=w.workplan_id
             AND p.version_number=w.workplan_version
            WHERE w.workspace_id=:workspace_id
              AND w.investigation_id=:investigation_id
              AND w.mandate_id=:mandate_id
              AND w.mandate_version=:mandate_version
              AND w.scope_version_id=:scope_version_id
              AND w.workplan_id=(
                  SELECT current_workplan.workplan_id
                  FROM ttl_iis_workplans_v2 current_workplan
                  WHERE current_workplan.workspace_id=:workspace_id
                    AND current_workplan.investigation_id=:investigation_id
                    AND current_workplan.scope_version_id=:scope_version_id
                    AND current_workplan.mandate_id=:mandate_id
                    AND current_workplan.mandate_version=:mandate_version
                    AND current_workplan.version_number=:current_workplan_version
                    AND current_workplan.status='APPROVED'
                  LIMIT 1
              )
              AND w.workplan_version=:current_workplan_version
              AND p.status='APPROVED'
              AND w.status='REVIEWED'
              AND w.reviewed_by_user_id IS NOT NULL
              AND w.reviewed_at IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM jsonb_array_elements_text(CAST(:input_link_ids AS JSONB)) selected(reference_id)
                  WHERE NOT EXISTS (
                      SELECT 1
                      FROM ttl_iis_analysis_input_refs_v2 input_ref
                      WHERE input_ref.workspace_id=w.workspace_id
                        AND input_ref.investigation_id=w.investigation_id
                        AND input_ref.workpaper_id=w.workpaper_id
                        AND input_ref.reference_type='EVIDENCE_LINK'
                        AND input_ref.reference_id=selected.reference_id
                  )
              )
            ORDER BY w.reviewed_at DESC, w.workpaper_id
            LIMIT 101
            {lock_clause}
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "mandate_id": scope["mandate_id"],
            "mandate_version": scope["mandate_version"],
            "scope_version_id": scope["scope_version_id"],
            "current_workplan_version": int(case["current_workplan_version"]),
            "input_link_ids": self._json(input_evidence_link_ids),
        }).mappings().all()

        if not rows:
            return None, {
                "status": "NO_REVIEWED_WORKPAPER_MATCH",
                "message": "No independently accepted IIS-06 analytical workpaper in the current approved workplan references every selected evidence link. TTL will not invent methodology metadata.",
            }
        if len(rows) > 100:
            return None, {
                "status": "TOO_MANY_REVIEWED_WORKPAPER_CANDIDATES",
                "message": "More than 100 accepted workpapers cover the selected inputs. Narrow the input set or resolve duplicate workpapers before TTL can certify a unique derivation method.",
            }

        eligible: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
        exact_procedure_seen = False
        for row in rows:
            workplan_payload = row.get("workplan_payload_json")
            if isinstance(workplan_payload, str):
                try:
                    workplan_payload = json.loads(workplan_payload)
                except (TypeError, ValueError):
                    workplan_payload = None
            if not isinstance(workplan_payload, Mapping):
                continue
            methodology_name = str(row.get("methodology_name") or "").strip()
            methodology_version = str(row.get("methodology_version") or "").strip()
            expected_prefix = f"WORKPLAN-{int(row.get('workplan_version') or 0)}/"
            if not methodology_version.startswith(expected_prefix):
                continue
            procedure_code = methodology_version[len(expected_prefix):]
            if not procedure_code or "/" in procedure_code:
                continue
            procedures = workplan_payload.get("procedures") or []
            procedure = next((item for item in procedures if isinstance(item, Mapping)
                              and str(item.get("procedure_code") or "") == procedure_code
                              and str(item.get("title") or "").strip() == methodology_name), None)
            if procedure is None:
                continue
            exact_procedure_seen = True
            supported = procedure.get("supported_artifact_types") or []
            if normalized_artifact_type in {str(value).strip().upper() for value in supported}:
                eligible.append((row, procedure))

        if not eligible:
            if exact_procedure_seen:
                return None, {
                    "status": "WORKPAPER_PROCEDURE_DOES_NOT_SUPPORT_ARTIFACT_TYPE",
                    "message": "The accepted workpaper covers the selected evidence, but its approved procedure does not authorize this Derived Artifact output type. Amend the workplan through its governed successor-version process and obtain independent approval before creating the workpaper.",
                }
            return None, {
                "status": "WORKPAPER_PROCEDURE_PROVENANCE_INVALID",
                "message": "The reviewed workpaper methodology cannot be matched to an exact procedure in its current approved workplan. TTL will not infer or substitute a methodology.",
            }
        if len(eligible) > 1:
            return None, {
                "status": "AMBIGUOUS_REVIEWED_WORKPAPER_MATCH",
                "message": "More than one independently reviewed IIS-06 workpaper supports this output type and references all selected inputs. Methodology provenance is ambiguous; narrow the inputs or resolve the duplicate approved workpapers.",
            }

        row, procedure = eligible[0]
        methodology_name = str(row.get("methodology_name") or "").strip()
        methodology_version = str(row.get("methodology_version") or "").strip()
        workpaper_hash = str(row.get("workpaper_hash") or "").strip().lower()
        workplan_hash = str(row.get("workplan_hash") or "").strip().lower()
        if not methodology_name or len(methodology_name) > 200 or not methodology_version or len(methodology_version) > 96:
            return None, {
                "status": "INCOMPLETE_WORKPAPER_METHODOLOGY",
                "message": "The matched reviewed workpaper has incomplete methodology metadata. TTL cannot fabricate missing values.",
            }
        for digest, label in ((workpaper_hash, "workpaper"), (workplan_hash, "workplan")):
            if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
                return None, {
                    "status": "INVALID_WORKPAPER_PROVENANCE_HASH",
                    "message": f"The matched reviewed {label} has no valid SHA-256 digest. TTL cannot certify methodology provenance.",
                }
        resolved = {
            "methodology_name": methodology_name,
            "methodology_version": methodology_version,
            "procedure_code": str(procedure.get("procedure_code") or ""),
            "supported_artifact_type": normalized_artifact_type,
            "workpaper_id": str(row["workpaper_id"]),
            "workpaper_hash": workpaper_hash,
            "workplan_id": str(row["workplan_id"]),
            "workplan_version": int(row["workplan_version"]),
            "workplan_hash": workplan_hash,
        }
        return resolved, {"status": "RESOLVED", "message": "Methodology provenance resolved from one independently accepted IIS-06 workpaper whose approved procedure explicitly supports this output type."}

    def get_derived_artifact_registration_context(
        self, *, workspace_id: int, investigation_id: str, actor_id: str, purpose: str,
        input_evidence_link_ids: list[str] | None = None, artifact_type: str | None = None,
    ) -> dict[str, Any]:
        """Provide eligible case producers and output-type-compatible methodology provenance."""
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="MANAGE_DERIVED_EVIDENCE", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id)
        scope = self._current_scope(workspace_id=workspace_id, investigation_id=investigation_id, case=case)
        selected_input_ids = list(input_evidence_link_ids or [])
        normalized_artifact_type = None
        if artifact_type:
            try:
                normalized_artifact_type = normalize_derived_artifact_type(artifact_type)
            except ValueError as exc:
                raise EvidenceValidationError(str(exc)) from exc
        return {
            "investigation_id": investigation_id,
            "input_evidence_link_ids": selected_input_ids,
            "artifact_type": normalized_artifact_type,
            **self._load_derived_artifact_provenance_context(
                workspace_id=workspace_id, investigation_id=investigation_id, case=case, scope=scope,
                input_evidence_link_ids=selected_input_ids, artifact_type=normalized_artifact_type,
            ),
        }

    def _validate_planning_anchor(self, *, workspace_id: int, investigation_id: str,
                                  case: Mapping[str, Any], question_id: str | None,
                                  hypothesis_id: str | None, claim_requirement_ref: str | None) -> None:
        if question_id:
            q = self.db.execute(text("""
                SELECT question_id FROM ttl_iis_questions_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND scope_version_id=(SELECT scope_version_id FROM ttl_iis_scope_versions_v2
                      WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                        AND version_number=:scope_version AND status='APPROVED')
                  AND question_id=:question_id AND record_status='ACTIVE'
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                    "scope_version": int(case["current_scope_version"]), "question_id": question_id}).first()
            if q is None:
                raise EvidenceCoordinationConflict("Evidence requirement question must belong to the current approved scope")
        if hypothesis_id:
            h = self.db.execute(text("""
                SELECT hypothesis_id FROM ttl_iis_hypotheses_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND scope_version_id=(SELECT scope_version_id FROM ttl_iis_scope_versions_v2
                      WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                        AND version_number=:scope_version AND status='APPROVED')
                  AND hypothesis_id=:hypothesis_id
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                    "scope_version": int(case["current_scope_version"]), "hypothesis_id": hypothesis_id}).first()
            if h is None:
                raise EvidenceCoordinationConflict("Evidence requirement hypothesis must belong to the current approved scope")
        if claim_requirement_ref and case.get("claim_id") is None:
            raise EvidenceCoordinationConflict("Canonical claim-requirement references are only valid for claim-linked investigations")

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)

    @staticmethod
    def _hash(value: Any) -> str:
        return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()

    def get_matrix(self, *, workspace_id: int, investigation_id: str,
                   actor_id: str, purpose: str, include_acquisitions: bool = True) -> dict:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="READ", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id)
        matrix = self.repo.list_matrix(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            include_acquisitions=include_acquisitions,
        )
        return {"investigation_id": investigation_id,
                "current_mandate_version": case.get("current_mandate_version"),
                "current_scope_version": case.get("current_scope_version"), **matrix}

    def list_iec_acquisition_requests(
        self, *, workspace_id: int, investigation_id: str, page: int, page_size: int,
        actor_id: str, purpose: str,
    ) -> dict:
        """Read one page of the case's IIS-owned IEC acquisition register."""
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="READ", purpose=purpose)
        self._case(workspace_id=workspace_id, investigation_id=investigation_id)
        result = self.repo.list_acquisition_requests_page(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            page=page,
            page_size=page_size,
        )
        return {"investigation_id": investigation_id, **result}

    def get_evidence_context(self, *, workspace_id: int, investigation_id: str,
                            actor_id: str, purpose: str) -> dict:
        """Expose only the approved-scope and planning anchors needed by IIS-04 forms."""
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="READ", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id)
        scope = self._current_scope(workspace_id=workspace_id, investigation_id=investigation_id, case=case)
        scope_payload = scope.get("scope_payload_json") or {}
        if isinstance(scope_payload, str):
            scope_payload = json.loads(scope_payload)
        approved_scope = {
            "included_subjects": list(scope_payload.get("included_subjects") or []),
            "jurisdictions": list(scope_payload.get("jurisdictions") or []),
            "time_window": {
                "start_at": (scope_payload.get("time_window") or {}).get("start_at"),
                "end_at": (scope_payload.get("time_window") or {}).get("end_at"),
            },
        }
        questions = self.db.execute(text("""
            SELECT question_id, question_code, question_text
            FROM ttl_iis_questions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND scope_version_id=:scope_version_id AND record_status='ACTIVE'
            ORDER BY question_code
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "scope_version_id": scope["scope_version_id"]}).mappings().all()
        hypotheses = self.db.execute(text("""
            SELECT hypothesis_id, hypothesis_code, title, hypothesis_text, question_id
            FROM ttl_iis_hypotheses_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND scope_version_id=:scope_version_id
            ORDER BY hypothesis_code
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "scope_version_id": scope["scope_version_id"]}).mappings().all()
        return {
            "investigation_id": investigation_id,
            "claim_id": case.get("claim_id"),
            "current_mandate_version": int(case["current_mandate_version"]),
            "current_scope_version": int(scope["version_number"]),
            "current_workplan_version": case.get("current_workplan_version"),
            "approved_scope": approved_scope,
            "questions": [dict(item) for item in questions],
            "hypotheses": [dict(item) for item in hypotheses],
        }

    def get_registry_source_options(self, *, workspace_id: int, investigation_id: str,
                                    source_category: str, actor_id: str, purpose: str) -> dict:
        """Return safe, case-scoped parent-source options from the canonical Registry."""
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="READ", purpose=purpose)
        self._case(workspace_id=workspace_id, investigation_id=investigation_id)
        parents = self.registry.list_source_parents(
            workspace_id=workspace_id, source_category=source_category, limit=200,
        )
        return {
            "investigation_id": investigation_id,
            "source_category": str(source_category).upper(),
            "parents": parents,
        }

    def search_registry_candidates(self, *, workspace_id: int, investigation_id: str,
                                   query: str, evidence_type: str | None,
                                   exclude_evidence_type: str | None = None,
                                   source_category: str = "ALL",
                                   parent_source_ref: str | None = None,
                                   requirement_id: str | None = None,
                                   limit: int = 25, offset: int = 0,
                                   cursor: str | None = None, direction: str = "next",
                                   actor_id: str, purpose: str) -> dict:
        """Search Registry records against an optional case-bound evidence requirement.

        The Registry remains authoritative for identity/version/lifecycle. This
        service adds only an investigative relevance projection; the link mutation
        still repeats the canonical identity and case authorization checks.
        """
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="READ", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id)
        requirement = None
        if requirement_id:
            requirement = self.repo.get_requirement(
                workspace_id=workspace_id, investigation_id=investigation_id,
                requirement_id=requirement_id,
            )
            require_scope_bound_requirement(requirement, case)
        result = self.registry.search_discovery_candidates(
            workspace_id=workspace_id, query=query, evidence_type=evidence_type,
            exclude_evidence_type=exclude_evidence_type, source_category=source_category,
            parent_source_ref=parent_source_ref, requirement=requirement,
            limit=limit, offset=offset, cursor=cursor, direction=direction,
        )
        return {"investigation_id": investigation_id, **result}

    def create_requirement(self, *, workspace_id: int, investigation_id: str,
                           payload: Mapping[str, Any], actor_id: str, purpose: str) -> dict:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="MANAGE_EVIDENCE", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        scope = self._current_scope(workspace_id=workspace_id, investigation_id=investigation_id, case=case)
        normalized = normalize_evidence_requirement(payload, scope["scope_payload_json"])
        self._validate_planning_anchor(
            workspace_id=workspace_id, investigation_id=investigation_id, case=case,
            question_id=normalized["question_id"], hypothesis_id=normalized["hypothesis_id"],
            claim_requirement_ref=normalized["claim_requirement_ref"],
        )
        request_doc = {**normalized, "mandate_id": scope["mandate_id"],
                       "mandate_version": int(scope["mandate_version"]),
                       "scope_version_id": scope["scope_version_id"],
                       "scope_version_number": int(scope["version_number"])}
        request_hash = self._hash(request_doc)
        existing = self.db.execute(text("""
            SELECT evidence_requirement_id, request_hash FROM ttl_iis_evidence_requirements_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND idempotency_key=:idempotency_key
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "idempotency_key": normalized["idempotency_key"]}).mappings().first()
        if existing:
            if existing["request_hash"] != request_hash:
                raise EvidenceCoordinationConflict("Evidence requirement idempotency key was reused with a different payload")
            return self.repo.get_requirement(workspace_id=workspace_id, investigation_id=investigation_id,
                                             requirement_id=existing["evidence_requirement_id"])

        requirement_id = f"iis-evidence-req:{uuid4()}"
        try:
            self.db.execute(text("""
                INSERT INTO ttl_iis_evidence_requirements_v2
                    (evidence_requirement_id, workspace_id, investigation_id,
                     mandate_id, mandate_version, scope_version_id, scope_version_number,
                     requirement_code, title, purpose, evidence_family, record_types_json,
                     required_fields_json, scope_json, question_id, hypothesis_id,
                     claim_requirement_ref, minimum_coverage_ratio, minimum_independent_sources,
                     independence_expectation, limitations_json, next_action, coordination_status,
                     assessment_status, request_hash, idempotency_key, created_by_user_id,
                     created_at, updated_at)
                VALUES
                    (:requirement_id, :workspace_id, :investigation_id,
                     :mandate_id, :mandate_version, :scope_version_id, :scope_version_number,
                     :requirement_code, :title, :purpose, :evidence_family, CAST(:record_types AS JSONB),
                     CAST(:required_fields AS JSONB), CAST(:scope AS JSONB), :question_id, :hypothesis_id,
                     :claim_requirement_ref, :minimum_coverage_ratio, :minimum_independent_sources,
                     :independence_expectation, CAST(:limitations AS JSONB), :next_action, 'OPEN',
                     'NOT_ASSESSED', :request_hash, :idempotency_key, :actor_id, NOW(), NOW())
            """), {
                "requirement_id": requirement_id, "workspace_id": workspace_id,
                "investigation_id": investigation_id, "mandate_id": scope["mandate_id"],
                "mandate_version": int(scope["mandate_version"]), "scope_version_id": scope["scope_version_id"],
                "scope_version_number": int(scope["version_number"]), "requirement_code": normalized["requirement_code"],
                "title": normalized["title"], "purpose": normalized["purpose"],
                "evidence_family": normalized["evidence_family"], "record_types": self._json(normalized["record_types"]),
                "required_fields": self._json(normalized["required_fields"]), "scope": self._json(normalized["scope"]),
                "question_id": normalized["question_id"], "hypothesis_id": normalized["hypothesis_id"],
                "claim_requirement_ref": normalized["claim_requirement_ref"],
                "minimum_coverage_ratio": normalized["minimum_coverage_ratio"],
                "minimum_independent_sources": normalized["minimum_independent_sources"],
                "independence_expectation": normalized["independence_expectation"],
                "limitations": self._json(normalized["limitations"]), "next_action": normalized["next_action"],
                "request_hash": request_hash, "idempotency_key": normalized["idempotency_key"],
                "actor_id": str(actor_id),
            })
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                         investigation_id=investigation_id, event_type="EVIDENCE_REQUIREMENT_CREATED",
                         payload={"evidence_requirement_id": requirement_id, "requirement_code": normalized["requirement_code"],
                                  "evidence_family": normalized["evidence_family"], "scope_version": int(scope["version_number"])},
                         actor_id=str(actor_id), correlation_id=str(case.get("correlation_id") or ""),
                         idempotency_key=f"evidence-requirement:{normalized['idempotency_key']}")
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_requirement(workspace_id=workspace_id, investigation_id=investigation_id,
                                         requirement_id=requirement_id)

    def assess_requirement(self, *, workspace_id: int, investigation_id: str,
                           requirement_id: str, assessment_status: str, rationale: str,
                           next_action: str | None, actor_id: str, purpose: str) -> dict:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="MANAGE_EVIDENCE", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        requirement = self.repo.get_requirement(workspace_id=workspace_id, investigation_id=investigation_id,
                                                requirement_id=requirement_id, for_update=True)
        require_scope_bound_requirement(requirement, case)
        status = str(assessment_status).upper().strip()
        if status not in {"MET", "PARTIALLY_MET", "NOT_MET", "INCONCLUSIVE", "NOT_REQUIRED"}:
            raise EvidenceValidationError("Unsupported evidence assessment status")
        if len(str(rationale or "").strip()) < 16:
            raise EvidenceValidationError("Evidence assessment rationale must contain at least 16 characters")
        if status == "MET":
            count = self.db.execute(text("""
                SELECT COUNT(*) FROM ttl_iis_evidence_links_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND evidence_requirement_id=:requirement_id
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                    "requirement_id": requirement_id}).scalar_one()
            if int(count or 0) < 1:
                raise EvidenceCoordinationConflict("An evidence requirement cannot be assessed MET without a canonical Registry link")
        if status == "NOT_REQUIRED" and requirement.get("coordination_status") == "REQUESTED":
            raise EvidenceCoordinationConflict("Cancel or reconcile outstanding IEC requests before marking a requirement NOT_REQUIRED")
        try:
            self.db.execute(text("""
                UPDATE ttl_iis_evidence_requirements_v2
                SET assessment_status=:status, assessment_rationale=:rationale,
                    next_action=COALESCE(:next_action,next_action), assessed_by_user_id=:actor_id,
                    assessed_at=NOW(), coordination_status=CASE WHEN :status='NOT_REQUIRED' THEN 'NOT_REQUIRED' ELSE coordination_status END,
                    updated_at=NOW()
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND evidence_requirement_id=:requirement_id
            """), {"status": status, "rationale": str(rationale).strip(),
                    "next_action": str(next_action).strip() if next_action else None,
                    "actor_id": str(actor_id), "workspace_id": workspace_id,
                    "investigation_id": investigation_id, "requirement_id": requirement_id})
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                         investigation_id=investigation_id, event_type="EVIDENCE_REQUIREMENT_ASSESSED",
                         payload={"evidence_requirement_id": requirement_id, "assessment_status": status,
                                  "rationale": str(rationale).strip()}, actor_id=str(actor_id),
                         correlation_id=str(case.get("correlation_id") or ""))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_requirement(workspace_id=workspace_id, investigation_id=investigation_id,
                                         requirement_id=requirement_id)

    def link_registry_evidence(self, *, workspace_id: int, investigation_id: str,
                               requirement_id: str, payload: Mapping[str, Any],
                               actor_id: str, purpose: str) -> dict:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="LINK_EVIDENCE", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        requirement = self.repo.get_requirement(workspace_id=workspace_id, investigation_id=investigation_id,
                                                requirement_id=requirement_id, for_update=True)
        require_scope_bound_requirement(requirement, case)
        normalized = normalize_evidence_link(payload)
        if normalized["target_type"] == "EVIDENCE_REQUIREMENT":
            normalized["target_id"] = requirement_id
        elif normalized["target_type"] == "CASE":
            normalized["target_id"] = investigation_id
        elif normalized["target_type"] == "CLAIM_REQUIREMENT":
            normalized["target_id"] = requirement.get("claim_requirement_ref")
        if requirement["coordination_status"] in {"NOT_REQUIRED", "CANCELLED"}:
            raise EvidenceCoordinationConflict("Evidence cannot be linked to a NOT_REQUIRED or CANCELLED requirement")
        identity = self.registry.get_identity(
            workspace_id=workspace_id, canonical_evidence_id=normalized["canonical_evidence_id"],
            expected_version=normalized["expected_evidence_version"],
        )
        require_registry_lifecycle_linkable(identity.lifecycle)
        # Recompute against the canonical Registry under verified workspace RLS.
        # Never trust a browser-supplied relevance assessment for an audit event.
        relevance_assessment = self.registry.assess_identity_relevance(
            workspace_id=workspace_id,
            canonical_evidence_id=identity.canonical_evidence_id,
            requirement=requirement,
        )
        self._validate_relationship_target(workspace_id, investigation_id, requirement, normalized)
        link_id = f"iis-evidence-link:{uuid4()}"
        snapshot = identity.snapshot()
        try:
            self.db.execute(text("""
                INSERT INTO ttl_iis_evidence_links_v2
                    (evidence_link_id, workspace_id, investigation_id, evidence_requirement_id,
                     canonical_evidence_id, evidence_version, evidence_type, evidence_hash,
                     registry_lifecycle, registry_identity_snapshot_json, relationship_type,
                     target_type, target_id, independence_status, independence_basis,
                     dependency_group, relevance_rationale, linked_by_user_id, linked_at)
                VALUES
                    (:link_id, :workspace_id, :investigation_id, :requirement_id,
                     :canonical_id, :evidence_version, :evidence_type, :evidence_hash,
                     :lifecycle, CAST(:snapshot AS JSONB), :relationship_type,
                     :target_type, :target_id, :independence_status, :independence_basis,
                     :dependency_group, :relevance_rationale, :actor_id, NOW())
            """), {"link_id": link_id, "workspace_id": workspace_id,
                    "investigation_id": investigation_id, "requirement_id": requirement_id,
                    "canonical_id": identity.canonical_evidence_id, "evidence_version": identity.evidence_version,
                    "evidence_type": identity.evidence_type, "evidence_hash": identity.evidence_hash,
                    "lifecycle": identity.lifecycle, "snapshot": self._json(snapshot),
                    "relationship_type": normalized["relationship_type"], "target_type": normalized["target_type"],
                    "target_id": normalized["target_id"],
                    "independence_status": normalized["independence_status"],
                    "independence_basis": normalized["independence_basis"],
                    "dependency_group": normalized["dependency_group"],
                    "relevance_rationale": normalized["relevance_rationale"], "actor_id": str(actor_id)})
            self.db.execute(text("""
                UPDATE ttl_iis_evidence_requirements_v2
                SET coordination_status='EVIDENCE_LINKED', updated_at=NOW()
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND evidence_requirement_id=:requirement_id
                  AND coordination_status IN ('OPEN','REQUESTED','PARTIAL','UNAVAILABLE','EVIDENCE_LINKED')
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                    "requirement_id": requirement_id})
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                         investigation_id=investigation_id, event_type="CANONICAL_EVIDENCE_LINKED",
                         payload={"evidence_link_id": link_id, "evidence_requirement_id": requirement_id,
                                  "canonical_evidence_id": identity.canonical_evidence_id,
                                  "evidence_version": identity.evidence_version, "evidence_type": identity.evidence_type,
                                  "relationship_type": normalized["relationship_type"],
                                  "registry_lifecycle": identity.lifecycle,
                                  "relevance_assessment_version": relevance_assessment.get("methodology_version"),
                                  "relevance_assessment_snapshot": relevance_assessment,
                                  "relevance_requirement_scope_version_id": (
                                      str(requirement.get("scope_version_id"))
                                      if requirement.get("scope_version_id") is not None else None
                                  )}, actor_id=str(actor_id),
                         correlation_id=str(case.get("correlation_id") or ""))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_evidence_link(workspace_id=workspace_id, investigation_id=investigation_id,
                                           evidence_link_id=link_id)

    def _validate_relationship_target(self, workspace_id: int, investigation_id: str,
                                      requirement: Mapping[str, Any], payload: Mapping[str, Any]) -> None:
        target_type, target_id = payload["target_type"], payload["target_id"]
        if target_type == "EVIDENCE_REQUIREMENT":
            if target_id and target_id != requirement["evidence_requirement_id"]:
                raise EvidenceCoordinationConflict("Evidence-requirement relationship must point to the requirement receiving the link")
        elif target_type == "CASE":
            if target_id and target_id != investigation_id:
                raise EvidenceCoordinationConflict("Case relationship must point to the current investigation")
        elif target_type == "CLAIM_REQUIREMENT":
            if not requirement.get("claim_requirement_ref"):
                raise EvidenceCoordinationConflict("Claim requirement evidence link requires a canonical claim requirement reference on the requirement")
            if target_id and target_id != requirement.get("claim_requirement_ref"):
                raise EvidenceCoordinationConflict("Claim requirement relationship must use the exact canonical requirement reference")
        if target_type in {"QUESTION", "HYPOTHESIS"} and not target_id:
            raise EvidenceValidationError(f"{target_type} relationship requires target_id")
        if target_type == "QUESTION":
            exists = self.db.execute(text("""
                SELECT 1 FROM ttl_iis_questions_v2 WHERE workspace_id=:workspace_id
                  AND investigation_id=:investigation_id AND question_id=:target_id
                  AND scope_version_id=:scope_version_id
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                    "target_id": target_id, "scope_version_id": requirement["scope_version_id"]}).first()
            if not exists:
                raise EvidenceCoordinationConflict("Evidence relationship question is outside the requirement's approved scope")
        elif target_type == "HYPOTHESIS":
            exists = self.db.execute(text("""
                SELECT 1 FROM ttl_iis_hypotheses_v2 WHERE workspace_id=:workspace_id
                  AND investigation_id=:investigation_id AND hypothesis_id=:target_id
                  AND scope_version_id=:scope_version_id
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                    "target_id": target_id, "scope_version_id": requirement["scope_version_id"]}).first()
            if not exists:
                raise EvidenceCoordinationConflict("Evidence relationship hypothesis is outside the requirement's approved scope")
        elif target_type == "FINDING":
            # IIS-07 owns findings. Preserve the reference shape, but do not assert it exists before that gate is installed.
            if not target_id:
                raise EvidenceValidationError("FINDING relationship requires target_id")

    def create_iec_acquisition_request(self, *, workspace_id: int, investigation_id: str,
                                       requirement_id: str, institutional_profile_id: str,
                                       system_connection_id: str, actor_id: str, purpose: str) -> dict:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="COORDINATE_EVIDENCE", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        requirement = self.repo.get_requirement(workspace_id=workspace_id, investigation_id=investigation_id,
                                                requirement_id=requirement_id, for_update=True)
        require_scope_bound_requirement(requirement, case)
        if requirement["coordination_status"] in {"NOT_REQUIRED", "CANCELLED"}:
            raise EvidenceCoordinationConflict("Cannot request acquisition for a NOT_REQUIRED or CANCELLED evidence requirement")
        if case.get("current_workplan_version") is None:
            raise EvidenceCoordinationConflict("IEC acquisition requests require an approved IIS-03 workplan")
        approved_plan = self.db.execute(text("""
            SELECT 1 FROM ttl_iis_workplans_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND version_number=:version_number AND status='APPROVED'
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "version_number": int(case["current_workplan_version"])}).first()
        if approved_plan is None:
            raise EvidenceCoordinationConflict("Current workplan is not approved; no IEC request intent was created")
        pending = self.db.execute(text("""
            SELECT * FROM ttl_iis_evidence_acquisition_requests_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND evidence_requirement_id=:requirement_id
              AND institutional_profile_id=:profile_id AND system_connection_id=:connection_id
              AND request_status IN ('READY_FOR_IEC','SUBMITTED')
            ORDER BY created_at DESC LIMIT 1
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "requirement_id": requirement_id, "profile_id": institutional_profile_id,
                "connection_id": system_connection_id}).mappings().first()
        if pending:
            return dict(pending)
        intent = self.iec.prepare_general_acquisition(
            workspace_id=workspace_id, profile_id=institutional_profile_id,
            system_connection_id=system_connection_id,
        )
        request_id = f"iis-iec-request:{uuid4()}"
        request_body = dict(intent.request_body)
        try:
            self.db.execute(text("""
                INSERT INTO ttl_iis_evidence_acquisition_requests_v2
                    (acquisition_request_id, workspace_id, investigation_id, evidence_requirement_id,
                     institutional_profile_id, system_connection_id, iec_method, iec_endpoint_path,
                     iec_request_body_json, idempotency_key, correlation_id, request_status,
                     limitations_json, created_by_user_id, created_at)
                VALUES (:request_id, :workspace_id, :investigation_id, :requirement_id,
                        :profile_id, :connection_id, :method, :endpoint_path, CAST(:body AS JSONB),
                        :idempotency_key, :correlation_id, 'READY_FOR_IEC', '[]'::jsonb, :actor_id, NOW())
            """), {"request_id": request_id, "workspace_id": workspace_id,
                    "investigation_id": investigation_id, "requirement_id": requirement_id,
                    "profile_id": institutional_profile_id, "connection_id": system_connection_id,
                    "method": intent.method, "endpoint_path": intent.endpoint_path,
                    "body": self._json(request_body), "idempotency_key": request_body["idempotency_key"],
                    "correlation_id": request_body["correlation_id"], "actor_id": str(actor_id)})
            self.db.execute(text("""
                UPDATE ttl_iis_evidence_requirements_v2
                SET coordination_status='REQUESTED', updated_at=NOW()
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND evidence_requirement_id=:requirement_id
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                    "requirement_id": requirement_id})
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                         investigation_id=investigation_id, event_type="IEC_EVIDENCE_REQUEST_PREPARED",
                         payload={"acquisition_request_id": request_id, "evidence_requirement_id": requirement_id,
                                  "iec_endpoint_path": intent.endpoint_path, "execution_owner": intent.execution_owner,
                                  "dispatch_performed_by_iis": False}, actor_id=str(actor_id),
                         correlation_id=request_body["correlation_id"])
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_acquisition_request(workspace_id=workspace_id, investigation_id=investigation_id,
                                                 request_id=request_id)

    def mark_iec_submitted(self, *, workspace_id: int, investigation_id: str,
                           request_id: str, iec_request_id: str, correlation_id: str,
                           actor_id: str, purpose: str) -> dict:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="COORDINATE_EVIDENCE", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        request = self.repo.get_acquisition_request(workspace_id=workspace_id, investigation_id=investigation_id,
                                                    request_id=request_id, for_update=True)
        supplied_id = str(iec_request_id or "").strip()
        supplied_correlation = str(correlation_id or "").strip()
        if len(supplied_id) < 3 or supplied_correlation != str(request.get("correlation_id") or ""):
            raise EvidenceValidationError("IEC request ID and exact prepared correlation ID are required")
        if request["request_status"] == "SUBMITTED":
            if request.get("iec_request_id") == supplied_id:
                return request
            raise EvidenceCoordinationConflict("IIS acquisition request was already submitted under another IEC request ID")
        if request["request_status"] != "READY_FOR_IEC":
            raise EvidenceCoordinationConflict("Only READY_FOR_IEC requests can be marked SUBMITTED")
        try:
            self.db.execute(text("""
                UPDATE ttl_iis_evidence_acquisition_requests_v2
                SET request_status='SUBMITTED', iec_request_id=:iec_request_id,
                    submitted_at=NOW(), updated_at=NOW()
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND acquisition_request_id=:request_id
            """), {"iec_request_id": supplied_id, "workspace_id": workspace_id,
                    "investigation_id": investigation_id, "request_id": request_id})
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                         investigation_id=investigation_id, event_type="IEC_EVIDENCE_REQUEST_SUBMITTED",
                         payload={"acquisition_request_id": request_id, "iec_request_id": supplied_id,
                                  "correlation_id": supplied_correlation}, actor_id=str(actor_id),
                         correlation_id=supplied_correlation)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_acquisition_request(workspace_id=workspace_id, investigation_id=investigation_id,
                                                 request_id=request_id)

    def correlate_iec_response(self, *, workspace_id: int, investigation_id: str,
                               request_id: str, payload: Mapping[str, Any], actor_id: str,
                               purpose: str) -> dict:
        """Correlate an actual IEC v1.1 response and reconcile it in one IIS transaction."""
        return self.reconcile_iec_result(
            workspace_id=workspace_id, investigation_id=investigation_id,
            request_id=request_id, payload=payload, actor_id=actor_id,
            purpose=purpose, auto_correlate=True,
        )

    def reconcile_iec_result(self, *, workspace_id: int, investigation_id: str,
                             request_id: str, payload: Mapping[str, Any], actor_id: str,
                             purpose: str, auto_correlate: bool = False) -> dict:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="COORDINATE_EVIDENCE", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        req = self.repo.get_acquisition_request(workspace_id=workspace_id, investigation_id=investigation_id,
                                                request_id=request_id, for_update=True)
        requirement = self.repo.get_requirement(workspace_id=workspace_id, investigation_id=investigation_id,
                                                requirement_id=req["evidence_requirement_id"], for_update=True)
        status = str(payload.get("status") or "").upper()
        if status not in {"COMPLETED", "PARTIAL", "FAILED"}:
            raise EvidenceValidationError("IEC result status must be COMPLETED, PARTIAL or FAILED")
        iec_request_id = str(payload.get("request_id") or payload.get("iec_request_id") or "").strip()
        # IEC's current GeneralSourceAcquisitionResponse has a durable request_id
        # and correlation_id, but no result_id. Do not fabricate an IEC result ID.
        iec_result_id_value = payload.get("result_id") or payload.get("iec_result_id")
        iec_result_id = str(iec_result_id_value).strip() if iec_result_id_value else None
        correlation_id = str(payload.get("correlation_id") or "").strip()
        response_workspace_id = payload.get("workspace_id")
        response_profile_id = str(payload.get("institutional_profile_id") or "").strip()
        response_connection_id = str(payload.get("system_connection_id") or "").strip()
        if len(iec_request_id) < 3 or not correlation_id:
            raise EvidenceValidationError("IEC request_id and correlation_id are required for reconciliation")
        if response_workspace_id is None or int(response_workspace_id) != int(workspace_id):
            raise EvidenceCoordinationConflict("IEC response workspace is missing or does not match the investigation workspace")
        if response_profile_id != str(req.get("institutional_profile_id")):
            raise EvidenceCoordinationConflict("IEC response profile does not match the prepared acquisition request")
        if response_connection_id != str(req.get("system_connection_id")):
            raise EvidenceCoordinationConflict("IEC response system connection does not match the prepared acquisition request")
        if correlation_id != str(req.get("correlation_id") or ""):
            raise EvidenceCoordinationConflict("IEC result correlation_id does not match the prepared IIS acquisition request")
        current_request_status = str(req.get("request_status") or "").upper()
        if auto_correlate:
            body = req.get("iec_request_body_json") or {}
            if isinstance(body, str):
                try:
                    body = json.loads(body)
                except (TypeError, ValueError):
                    body = {}
            client_key = body.get("idempotency_key") if isinstance(body, Mapping) else None
            try:
                self.iec.validate_general_acquisition_response_identity(
                    response=payload, workspace_id=workspace_id,
                    profile_id=str(req.get("institutional_profile_id") or ""),
                    system_connection_id=str(req.get("system_connection_id") or ""),
                    client_idempotency_key=str(client_key or ""),
                    correlation_id=str(req.get("correlation_id") or ""),
                )
            except IECRequestValidationError as exc:
                raise EvidenceCoordinationConflict(str(exc)) from exc
            if current_request_status not in {"READY_FOR_IEC", "SUBMITTED", "COMPLETED", "PARTIAL", "FAILED"}:
                raise EvidenceCoordinationConflict("Only READY_FOR_IEC or an existing IEC request can accept an automated IEC response")
            if current_request_status in {"SUBMITTED", "COMPLETED", "PARTIAL", "FAILED"} and str(req.get("iec_request_id") or "") != iec_request_id:
                raise EvidenceCoordinationConflict("IEC response request ID does not match the previously correlated IEC request")
        else:
            if current_request_status != "SUBMITTED" or not req.get("iec_request_id"):
                raise EvidenceCoordinationConflict("IEC request must be recorded as SUBMITTED before result reconciliation")
            if str(req.get("iec_request_id") or "") != iec_request_id:
                raise EvidenceCoordinationConflict("IEC result request ID does not match the submitted IEC request")
        refs = payload.get("registered_evidence_refs", [])
        if not isinstance(refs, list) or len(refs) > 250 or any(not isinstance(v, str) or not v.strip() for v in refs):
            raise EvidenceValidationError("registered_evidence_refs must be a list of at most 250 canonical IDs")
        refs = list(dict.fromkeys(v.strip() for v in refs))
        limitations = payload.get("limitations", [])
        if not isinstance(limitations, list) or any(not isinstance(v, str) for v in limitations):
            raise EvidenceValidationError("limitations must be a list of text values")
        metric_refs = payload.get("registered_source_metric_refs", [])
        if not isinstance(metric_refs, list) or len(metric_refs) > 250 or any(not isinstance(v, str) or not v.strip() for v in metric_refs):
            raise EvidenceValidationError("registered_source_metric_refs must be a list of at most 250 source-metric references")
        metric_refs = list(dict.fromkeys(v.strip() for v in metric_refs))
        errors = payload.get("errors", [])
        if not isinstance(errors, list) or len(errors) > 100:
            raise EvidenceValidationError("IEC errors must be a list of at most 100 structured error items")
        normalized_errors: list[dict[str, str]] = []
        for item in errors:
            if not isinstance(item, Mapping):
                raise EvidenceValidationError("Each IEC error must contain a stage and reason")
            stage = str(item.get("stage") or "").strip()[:80]
            reason = str(item.get("reason") or "").strip()[:240]
            if not stage or not reason:
                raise EvidenceValidationError("Each IEC error must contain a non-empty stage and reason")
            normalized_errors.append({"stage": stage, "reason": reason})
        if status == "FAILED" and (refs or metric_refs):
            raise EvidenceValidationError("FAILED IEC results cannot claim registered evidence or source-metric references")
        if status == "COMPLETED" and not (refs or metric_refs):
            raise EvidenceValidationError("COMPLETED IEC results must provide canonical evidence or source-metric references")
        if status == "PARTIAL" and not (refs or metric_refs) and not (limitations or normalized_errors):
            raise EvidenceValidationError("A PARTIAL IEC result without registered references must preserve at least one IEC limitation or error")
        identities = [self.registry.get_identity(workspace_id=workspace_id, canonical_evidence_id=ref) for ref in refs]
        metric_identities = [self.registry.get_identity(workspace_id=workspace_id, canonical_evidence_id=ref) for ref in metric_refs]
        for identity in identities:
            if identity.evidence_type == "SOURCE_METRIC":
                raise EvidenceValidationError("Source metrics must be supplied through registered_source_metric_refs")
            require_registry_lifecycle_linkable(identity.lifecycle)
        for identity in metric_identities:
            if identity.evidence_type != "SOURCE_METRIC":
                raise EvidenceValidationError("registered_source_metric_refs must identify canonical SOURCE_METRIC records")
            require_registry_lifecycle_linkable(identity.lifecycle)
        result_summary = {
            "status": status, "iec_request_id": iec_request_id, "iec_result_id": iec_result_id,
            "correlation_id": correlation_id,
            "response_contract": payload.get("contract") if auto_correlate else None,
            "response_contract_version": payload.get("contract_version") if auto_correlate else None,
            "iec_idempotency_key": payload.get("idempotency_key") if auto_correlate else None,
            "source_node_id": payload.get("source_node_id") if auto_correlate else None,
            "psc_id": payload.get("psc_id") if auto_correlate else None,
            "source_environment": payload.get("source_environment") if auto_correlate else None,
            "source_contract_id": payload.get("source_contract_id") if auto_correlate else None,
            "source_contract_version": payload.get("source_contract_version") if auto_correlate else None,
            "source_contract_requirement_count": payload.get("source_contract_requirement_count") if auto_correlate else None,
            "transport_outcome": payload.get("transport_outcome") if auto_correlate else None,
            "registration_outcome": payload.get("registration_outcome") if auto_correlate else None,
            "canonical_availability_state": payload.get("canonical_availability_state") if auto_correlate else None,
            "registered_evidence_refs": refs, "registered_source_metric_refs": metric_refs,
            "limitations": [str(v)[:1000] for v in limitations[:100]],
            "iec_errors": normalized_errors if auto_correlate else [],
            "registry_versions": {i.canonical_evidence_id: i.evidence_version for i in [*identities, *metric_identities]},
        }
        result_hash = self._hash(result_summary)
        if req["request_status"] in {"COMPLETED", "PARTIAL", "FAILED", "CANCELLED"}:
            if req.get("result_hash") == result_hash:
                return req
            raise EvidenceCoordinationConflict("IEC acquisition request already has a different terminal reconciliation result")
        if requirement.get("coordination_status") in {"NOT_REQUIRED", "CANCELLED"}:
            raise EvidenceCoordinationConflict("The linked evidence requirement is no longer eligible for IEC result reconciliation")
        try:
            if auto_correlate and current_request_status == "READY_FOR_IEC":
                append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                             investigation_id=investigation_id, event_type="IEC_EVIDENCE_REQUEST_SUBMITTED",
                             payload={"acquisition_request_id": request_id, "iec_request_id": iec_request_id,
                                      "correlation_id": correlation_id, "automatic_correlation_version": "1.0",
                                      "idempotency_key_verified": True}, actor_id=str(actor_id),
                             correlation_id=correlation_id)
            for identity in identities:
                snap = identity.snapshot()
                self.db.execute(text("""
                    INSERT INTO ttl_iis_evidence_links_v2
                        (evidence_link_id, workspace_id, investigation_id, evidence_requirement_id,
                         canonical_evidence_id, evidence_version, evidence_type, evidence_hash,
                         registry_lifecycle, registry_identity_snapshot_json, relationship_type,
                         target_type, target_id, independence_status, relevance_rationale,
                         linked_by_user_id, linked_at)
                    VALUES (:link_id, :workspace_id, :investigation_id, :requirement_id,
                            :canonical_id, :version, :evidence_type, :evidence_hash,
                            :lifecycle, CAST(:snapshot AS JSONB), 'REQUIRED_FOR',
                            'EVIDENCE_REQUIREMENT', :requirement_id, 'NOT_ASSESSED',
                            'Evidence registered by IEC for this case requirement', :actor_id, NOW())
                    ON CONFLICT DO NOTHING
                """), {"link_id": f"iis-evidence-link:{uuid4()}", "workspace_id": workspace_id,
                        "investigation_id": investigation_id, "requirement_id": requirement["evidence_requirement_id"],
                        "canonical_id": identity.canonical_evidence_id, "version": identity.evidence_version,
                        "evidence_type": identity.evidence_type, "evidence_hash": identity.evidence_hash,
                        "lifecycle": identity.lifecycle, "snapshot": self._json(snap),
                        "actor_id": str(actor_id)})
            self.db.execute(text("""
                UPDATE ttl_iis_evidence_acquisition_requests_v2
                SET request_status=:status, iec_request_id=:iec_request_id, iec_result_id=:iec_result_id,
                    registered_evidence_refs_json=CAST(:refs AS JSONB),
                    registered_source_metric_refs_json=CAST(:metric_refs AS JSONB),
                    limitations_json=CAST(:limitations AS JSONB),
                    result_summary_json=CAST(:summary AS JSONB), result_hash=:result_hash,
                    reconciled_by_user_id=:actor_id, submitted_at=COALESCE(submitted_at,NOW()),
                    completed_at=NOW()
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND acquisition_request_id=:request_id
            """), {"status": status, "iec_request_id": iec_request_id, "iec_result_id": iec_result_id,
                    "refs": self._json(refs), "metric_refs": self._json(metric_refs),
                    "limitations": self._json(limitations),
                    "summary": self._json(result_summary), "result_hash": result_hash,
                    "actor_id": str(actor_id), "workspace_id": workspace_id,
                    "investigation_id": investigation_id, "request_id": request_id})
            new_state = ("UNAVAILABLE" if status == "FAILED" else
                         ("PARTIAL" if status == "PARTIAL" or not refs else "EVIDENCE_LINKED"))
            self.db.execute(text("""
                UPDATE ttl_iis_evidence_requirements_v2
                SET coordination_status=CASE WHEN coordination_status='EVIDENCE_LINKED' AND :new_state='UNAVAILABLE'
                                             THEN coordination_status ELSE :new_state END,
                    limitations_json=limitations_json || CAST(:limitations AS JSONB), updated_at=NOW()
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND evidence_requirement_id=:requirement_id
            """), {"new_state": new_state, "limitations": self._json(limitations),
                    "workspace_id": workspace_id, "investigation_id": investigation_id,
                    "requirement_id": requirement["evidence_requirement_id"]})
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                         investigation_id=investigation_id, event_type="IEC_EVIDENCE_RESULT_RECONCILED",
                         payload={"acquisition_request_id": request_id, "iec_request_id": iec_request_id,
                                  "iec_result_id": iec_result_id, "status": status,
                                  "registered_evidence_count": len(refs), "canonical_evidence_ids": refs,
                                  "registered_source_metric_refs": metric_refs,
                                  "result_hash": result_hash}, actor_id=str(actor_id),
                         correlation_id=str(req.get("correlation_id") or ""))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_acquisition_request(workspace_id=workspace_id, investigation_id=investigation_id,
                                                 request_id=request_id)

    def create_preservation(self, *, workspace_id: int, investigation_id: str,
                            evidence_link_id: str, payload: Mapping[str, Any], actor_id: str,
                            purpose: str) -> dict:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="PRESERVE_EVIDENCE", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        link = self.repo.get_evidence_link(workspace_id=workspace_id, investigation_id=investigation_id,
                                           evidence_link_id=evidence_link_id)
        current_identity = self.registry.get_identity(
            workspace_id=workspace_id,
            canonical_evidence_id=link["canonical_evidence_id"],
            expected_version=int(link["evidence_version"]),
        )
        require_registry_lifecycle_linkable(current_identity.lifecycle)
        if current_identity.evidence_hash != str(link["evidence_hash"]).lower():
            raise EvidenceCoordinationConflict("Canonical Registry evidence hash changed; preservation must be based on a current registered version")
        normalized = normalize_preservation(payload)
        prior = self.db.execute(text("""
            SELECT * FROM ttl_iis_preservation_records_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND idempotency_key=:idempotency_key
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "idempotency_key": normalized["idempotency_key"]}).mappings().first()
        if prior:
            prior = dict(prior)
            same = (prior.get("evidence_link_id") == evidence_link_id
                    and prior.get("action_type") == normalized["action_type"]
                    and prior.get("reason") == normalized["reason"]
                    and prior.get("handling_instruction") == normalized["handling_instruction"]
                    and prior.get("transfer_from") == normalized["transfer_from"]
                    and prior.get("transfer_to") == normalized["transfer_to"]
                    and prior.get("transfer_occurred_at") == normalized["transfer_occurred_at"]
                    and prior.get("restricted_access_requirements_json") == normalized["restricted_access_requirements"]
                    and str(prior.get("integrity_hash") or "") == str(normalized["integrity_hash"] or ""))
            if not same:
                raise EvidenceCoordinationConflict("Preservation idempotency key was reused with a different request")
            return prior
        if normalized["action_type"] == "HOLD_RELEASE":
            active = self.db.execute(text("""
                SELECT 1 FROM ttl_iis_preservation_records_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND evidence_link_id=:evidence_link_id
                  AND action_type IN ('PRESERVATION_INSTRUCTION','ACCESS_RESTRICTION')
                  AND record_status IN ('RECORDED','VERIFIED')
                  AND released_at IS NULL LIMIT 1
            """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                    "evidence_link_id": evidence_link_id}).first()
            if active is None:
                raise EvidenceCoordinationConflict("HOLD_RELEASE requires an existing recorded preservation/access-restriction instruction")
        preservation_id = f"iis-preservation:{uuid4()}"
        try:
            self.db.execute(text("""
                INSERT INTO ttl_iis_preservation_records_v2
                    (preservation_record_id, workspace_id, investigation_id, evidence_link_id,
                     canonical_evidence_id, evidence_version, canonical_evidence_hash, action_type, reason, handling_instruction,
                     restricted_access_requirements_json, transfer_from, transfer_to,
                     transfer_occurred_at, integrity_status, integrity_hash, record_status,
                     idempotency_key, created_by_user_id, created_at)
                VALUES (:preservation_id, :workspace_id, :investigation_id, :evidence_link_id,
                        :canonical_id, :evidence_version, :canonical_hash, :action_type, :reason, :handling_instruction,
                        CAST(:restrictions AS JSONB), :transfer_from, :transfer_to,
                        :transfer_occurred_at, :integrity_status, :integrity_hash, 'REQUESTED',
                        :idempotency_key, :actor_id, NOW())
            """), {"preservation_id": preservation_id, "workspace_id": workspace_id,
                    "investigation_id": investigation_id, "evidence_link_id": evidence_link_id,
                    "canonical_id": link["canonical_evidence_id"], "evidence_version": link["evidence_version"],
                    "canonical_hash": link["evidence_hash"],
                    "action_type": normalized["action_type"], "reason": normalized["reason"],
                    "handling_instruction": normalized["handling_instruction"],
                    "restrictions": self._json(normalized["restricted_access_requirements"]),
                    "transfer_from": normalized["transfer_from"], "transfer_to": normalized["transfer_to"],
                    "transfer_occurred_at": normalized["transfer_occurred_at"],
                    "integrity_status": normalized["integrity_status"], "integrity_hash": normalized["integrity_hash"],
                    "idempotency_key": normalized["idempotency_key"], "actor_id": str(actor_id)})
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                         investigation_id=investigation_id, event_type="EVIDENCE_PRESERVATION_REQUESTED",
                         payload={"preservation_record_id": preservation_id, "evidence_link_id": evidence_link_id,
                                  "canonical_evidence_id": link["canonical_evidence_id"],
                                  "evidence_version": link["evidence_version"], "action_type": normalized["action_type"],
                                  "record_status": "REQUESTED"}, actor_id=str(actor_id),
                         correlation_id=str(case.get("correlation_id") or ""))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_preservation(workspace_id=workspace_id, investigation_id=investigation_id,
                                          preservation_id=preservation_id)

    def update_preservation(self, *, workspace_id: int, investigation_id: str,
                            preservation_id: str, status: str, action_detail: str,
                            integrity_status: str | None, integrity_hash: str | None,
                            actor_id: str, purpose: str) -> dict:
        target_status = str(status).upper().strip()
        action = "VERIFY_PRESERVATION" if target_status == "VERIFIED" else "PRESERVE_EVIDENCE"
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action=action, purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        record = self.repo.get_preservation(workspace_id=workspace_id, investigation_id=investigation_id,
                                            preservation_id=preservation_id, for_update=True)
        allowed = {
            "REQUESTED": {"RECORDED", "NOT_APPLIED"},
            "RECORDED": {"VERIFIED", "NOT_APPLIED"},
            "VERIFIED": {"RELEASED"},
            "NOT_APPLIED": set(), "RELEASED": set(),
        }
        current = str(record["record_status"]).upper()
        if target_status not in allowed.get(current, set()):
            raise EvidenceCoordinationConflict(f"Invalid preservation transition {current} -> {target_status}")
        if target_status == "VERIFIED":
            require_preservation_verifier(created_by=record["created_by_user_id"], verified_by=str(actor_id))
        if target_status == "RELEASED" and record["action_type"] != "HOLD_RELEASE":
            raise EvidenceCoordinationConflict("Only a HOLD_RELEASE record can complete with RELEASED status")
        if target_status == "VERIFIED" and record["action_type"] == "COPY_VERIFICATION":
            if str(integrity_status or "").upper() not in {"MATCHED", "NOT_APPLICABLE"}:
                raise EvidenceCoordinationConflict("COPY_VERIFICATION requires MATCHED or NOT_APPLICABLE integrity status")
            if str(integrity_status).upper() == "MATCHED":
                if not integrity_hash:
                    raise EvidenceCoordinationConflict("MATCHED integrity verification requires the observed SHA-256")
                if str(integrity_hash).lower() != str(record.get("canonical_evidence_hash") or "").lower():
                    raise EvidenceCoordinationConflict("Observed integrity hash does not match the canonical Registry evidence hash")
        detail = str(action_detail or "").strip()
        if len(detail) < 12:
            raise EvidenceValidationError("Preservation action detail must contain at least 12 characters")
        try:
            self.db.execute(text("""
                UPDATE ttl_iis_preservation_records_v2
                SET record_status=CAST(:status AS text), action_detail=:detail,
                    integrity_status=COALESCE(:integrity_status,integrity_status),
                    integrity_hash=COALESCE(:integrity_hash,integrity_hash),
                    verified_by_user_id=CASE WHEN CAST(:status AS text)='VERIFIED' THEN :actor_id ELSE verified_by_user_id END,
                    verified_at=CASE WHEN CAST(:status AS text)='VERIFIED' THEN NOW() ELSE verified_at END,
                    released_at=CASE WHEN CAST(:status AS text)='RELEASED' THEN NOW() ELSE released_at END,
                    updated_at=NOW()
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND preservation_record_id=:preservation_id
            """), {"status": target_status, "detail": detail, "integrity_status": integrity_status,
                    "integrity_hash": integrity_hash.lower() if integrity_hash else None,
                    "actor_id": str(actor_id), "workspace_id": workspace_id,
                    "investigation_id": investigation_id, "preservation_id": preservation_id})
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                         investigation_id=investigation_id, event_type="EVIDENCE_PRESERVATION_STATUS_CHANGED",
                         payload={"preservation_record_id": preservation_id, "evidence_link_id": record["evidence_link_id"],
                                  "previous_status": current, "new_status": target_status,
                                  "integrity_status": integrity_status}, actor_id=str(actor_id),
                         correlation_id=str(case.get("correlation_id") or ""))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_preservation(workspace_id=workspace_id, investigation_id=investigation_id,
                                          preservation_id=preservation_id)

    def get_derived_artifact_approval_access_context(
        self, *, workspace_id: int, investigation_id: str, actor_id: str,
        purpose: str, effective_access: Any,
    ) -> dict[str, Any]:
        """Return a non-authoritative UI projection of case approval eligibility.

        This read endpoint deliberately does not call the producer-management
        resolver. Reviewers must be able to see the independent-approval workflow
        without requesting MANAGE_DERIVED_EVIDENCE.
        """
        can_read_case = case_action_is_permitted(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_id), action="READ", purpose=purpose,
        )
        if not can_read_case:
            return {
                "investigation_id": investigation_id,
                "can_manage_derived_evidence": False,
                "can_request_approval": False,
                "can_approve_derived_evidence": False,
                "approval_access_status": "NOT_ELIGIBLE",
                "pending_grant_id": None,
            }

        self._case(workspace_id=workspace_id, investigation_id=investigation_id)
        can_manage = case_action_is_permitted(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_id), action="MANAGE_DERIVED_EVIDENCE", purpose=purpose,
        )
        reviewer_eligible = case_action_is_permitted(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_id), action="APPROVE_DERIVED_EVIDENCE", purpose=purpose,
        )
        workspace_granted = ("iis", "approve") in effective_access.elevated_actions
        scoped_key = ("iis", "approve", "investigation", "investigation", str(investigation_id))
        investigation_granted = scoped_key in effective_access.resource_scoped_actions

        now = datetime.now(timezone.utc)
        pending = (
            self.db.query(WorkspaceElevatedPermissionGrant)
            .join(
                WorkspaceAccessScopeAssignment,
                WorkspaceAccessScopeAssignment.id == WorkspaceElevatedPermissionGrant.scope_assignment_id,
            )
            .filter(
                WorkspaceElevatedPermissionGrant.assignment_id == int(effective_access.assignment_id),
                WorkspaceElevatedPermissionGrant.workspace_id == int(workspace_id),
                WorkspaceElevatedPermissionGrant.domain_key == "iis",
                WorkspaceElevatedPermissionGrant.action_key == "approve",
                WorkspaceElevatedPermissionGrant.status == "pending_approval",
                (WorkspaceElevatedPermissionGrant.expires_at.is_(None) | (WorkspaceElevatedPermissionGrant.expires_at > now)),
                WorkspaceAccessScopeAssignment.assignment_id == int(effective_access.assignment_id),
                WorkspaceAccessScopeAssignment.workspace_id == int(workspace_id),
                WorkspaceAccessScopeAssignment.domain_key == "iis",
                WorkspaceAccessScopeAssignment.scope_kind == "investigation",
                WorkspaceAccessScopeAssignment.resource_kind == "investigation",
                WorkspaceAccessScopeAssignment.resource_id == str(investigation_id),
                (WorkspaceAccessScopeAssignment.effective_at.is_(None) | (WorkspaceAccessScopeAssignment.effective_at <= now)),
                (WorkspaceAccessScopeAssignment.expires_at.is_(None) | (WorkspaceAccessScopeAssignment.expires_at > now)),
            )
            .order_by(WorkspaceElevatedPermissionGrant.id.desc())
            .first()
        )

        if workspace_granted:
            status = "WORKSPACE_GRANTED"
        elif investigation_granted:
            status = "INVESTIGATION_GRANTED"
        elif pending is not None:
            status = "PENDING_APPROVAL"
        elif reviewer_eligible:
            status = "REQUEST_REQUIRED"
        else:
            status = "NOT_ELIGIBLE"

        has_approval_grant = workspace_granted or investigation_granted
        return {
            "investigation_id": investigation_id,
            "can_manage_derived_evidence": bool(can_manage),
            "can_request_approval": bool(reviewer_eligible and not has_approval_grant and pending is None),
            "can_approve_derived_evidence": bool(reviewer_eligible and has_approval_grant),
            "approval_access_status": status,
            "pending_grant_id": int(pending.id) if pending is not None else None,
        }

    def request_derived_artifact_approval_access(
        self, *, workspace_id: int, investigation_id: str, actor_id: str,
        membership_id: int, assignment_id: int, workspace_iis_access: str,
        effective_access: Any, reason: str, purpose: str,
    ) -> dict[str, Any]:
        """Create a pending IIS approve grant bound to one investigation.

        The request is available only to an active independent case Reviewer.
        It adds a same-level investigation-scoped IIS base grant (never stronger
        than the actor's current workspace IIS access) because Administration
        V2 requires the elevated grant and its base grant to share an exact scope.
        The approval action itself remains pending until an independent workspace
        Authorization administrator approves it through Roles & Permissions.
        """
        self._access(
            workspace_id=workspace_id, investigation_id=investigation_id,
            actor_id=actor_id, action="APPROVE_DERIVED_EVIDENCE", purpose=purpose,
        )
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        normalized_reason = str(reason or "").strip()
        if len(normalized_reason) < 16:
            raise EvidenceValidationError(
                "Investigation-scoped approval access requests require a reason of at least 16 characters"
            )
        base_level = str(workspace_iis_access or "").strip().lower()
        if base_level not in {"read_only", "operating"}:
            raise EvidenceCoordinationConflict(
                "An active workspace IIS Read-only or Operating grant is required before requesting case-scoped approval."
            )
        try:
            actor_user_id = int(actor_id)
        except (TypeError, ValueError) as exc:
            raise EvidenceCoordinationConflict("The authenticated internal user identity is invalid.") from exc

        membership = (
            self.db.query(WorkspaceMembership)
            .filter(
                WorkspaceMembership.id == int(membership_id),
                WorkspaceMembership.workspace_id == int(workspace_id),
                WorkspaceMembership.user_id == actor_user_id,
                WorkspaceMembership.membership_status == "active",
            )
            .with_for_update()
            .first()
        )
        if membership is None:
            raise EvidenceCoordinationConflict("An active workspace membership is required to request investigation-scoped approval.")

        assignment = (
            self.db.query(WorkspaceMemberAccessAssignment)
            .filter(
                WorkspaceMemberAccessAssignment.id == int(assignment_id),
                WorkspaceMemberAccessAssignment.workspace_id == int(workspace_id),
                WorkspaceMemberAccessAssignment.membership_id == int(membership_id),
                WorkspaceMemberAccessAssignment.status == "active",
            )
            .with_for_update()
            .first()
        )
        if assignment is None:
            raise EvidenceCoordinationConflict("The current active V2 workspace access assignment could not be revalidated.")
        now = datetime.now(timezone.utc)
        if assignment.starts_at is not None:
            starts_at = assignment.starts_at if assignment.starts_at.tzinfo else assignment.starts_at.replace(tzinfo=timezone.utc)
            if starts_at > now:
                raise EvidenceCoordinationConflict("The current workspace access assignment is not yet effective.")
        if assignment.expires_at is not None:
            expires_at = assignment.expires_at if assignment.expires_at.tzinfo else assignment.expires_at.replace(tzinfo=timezone.utc)
            if expires_at <= now:
                raise EvidenceCoordinationConflict("The current workspace access assignment has expired.")

        # The resolver exposes only currently effective workspace grants here.
        # Retain compatibility with a separately approved workspace-wide grant.
        if ("iis", "approve") in effective_access.elevated_actions:
            return {
                "workspace_id": int(workspace_id),
                "investigation_id": investigation_id,
                "status": "ALREADY_AUTHORIZED",
                "scope_kind": "workspace",
                "grant_id": None,
                "message": "An active workspace-wide IIS approval grant already exists. Case-level Reviewer eligibility remains mandatory.",
            }

        # Bind every investigation-scoped grant to the actual effective
        # workspace IIS base grant, including its expiry. An assignment can
        # outlive one of its domain grants; using assignment.expires_at alone
        # would otherwise let the new scoped base/elevated grant outlive the
        # workspace IIS authority from which it was derived.
        workspace_base_rows = (
            self.db.query(WorkspaceDomainAccessGrant, WorkspaceAccessScopeAssignment)
            .join(
                WorkspaceAccessScopeAssignment,
                WorkspaceAccessScopeAssignment.id == WorkspaceDomainAccessGrant.scope_assignment_id,
            )
            .filter(
                WorkspaceDomainAccessGrant.assignment_id == int(assignment.id),
                WorkspaceDomainAccessGrant.workspace_id == int(workspace_id),
                WorkspaceDomainAccessGrant.domain_key == "iis",
                WorkspaceDomainAccessGrant.status == "active",
                WorkspaceDomainAccessGrant.access_level.in_(["read_only", "operating"]),
                (WorkspaceDomainAccessGrant.expires_at.is_(None) | (WorkspaceDomainAccessGrant.expires_at > now)),
                WorkspaceAccessScopeAssignment.assignment_id == int(assignment.id),
                WorkspaceAccessScopeAssignment.workspace_id == int(workspace_id),
                WorkspaceAccessScopeAssignment.scope_kind == "workspace",
                WorkspaceAccessScopeAssignment.resource_kind.is_(None),
                WorkspaceAccessScopeAssignment.resource_id.is_(None),
                (WorkspaceAccessScopeAssignment.domain_key.is_(None) | (WorkspaceAccessScopeAssignment.domain_key == "iis")),
                (WorkspaceAccessScopeAssignment.effective_at.is_(None) | (WorkspaceAccessScopeAssignment.effective_at <= now)),
                (WorkspaceAccessScopeAssignment.expires_at.is_(None) | (WorkspaceAccessScopeAssignment.expires_at > now)),
            )
            .with_for_update()
            .all()
        )
        if len(workspace_base_rows) != 1:
            raise EvidenceCoordinationConflict(
                "The current workspace IIS base grant is missing or ambiguous; investigation-scoped approval cannot be derived safely."
            )
        workspace_base_grant, workspace_base_scope = workspace_base_rows[0]
        if str(workspace_base_grant.access_level or "").strip().lower() != base_level:
            raise EvidenceCoordinationConflict(
                "The effective workspace IIS base level changed during this request. Refresh access and retry."
            )

        def _utc_expiry(value):
            if value is None:
                return None
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)

        expiry_candidates = [
            _utc_expiry(assignment.expires_at),
            _utc_expiry(workspace_base_grant.expires_at),
            _utc_expiry(workspace_base_scope.expires_at),
        ]
        approval_expires_at = min((value for value in expiry_candidates if value is not None), default=None)

        scopes = (
            self.db.query(WorkspaceAccessScopeAssignment)
            .filter(
                WorkspaceAccessScopeAssignment.assignment_id == int(assignment.id),
                WorkspaceAccessScopeAssignment.workspace_id == int(workspace_id),
                WorkspaceAccessScopeAssignment.domain_key == "iis",
                WorkspaceAccessScopeAssignment.scope_kind == "investigation",
                WorkspaceAccessScopeAssignment.resource_kind == "investigation",
                WorkspaceAccessScopeAssignment.resource_id == str(investigation_id),
            )
            .with_for_update()
            .all()
        )
        effective_scopes = []
        for candidate in scopes:
            starts_at = candidate.effective_at
            expires_at = candidate.expires_at
            starts_at = starts_at if starts_at is None or starts_at.tzinfo else starts_at.replace(tzinfo=timezone.utc)
            expires_at = expires_at if expires_at is None or expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
            if (starts_at is None or starts_at <= now) and (expires_at is None or expires_at > now):
                effective_scopes.append(candidate)
        if len(effective_scopes) > 1:
            raise EvidenceCoordinationConflict("Multiple active IIS scope records exist for this investigation; authorization request stopped for reconciliation.")

        scope = effective_scopes[0] if effective_scopes else None
        if scope is None:
            scope = WorkspaceAccessScopeAssignment(
                scope_key=token_hex(24),
                assignment_id=int(assignment.id),
                workspace_id=int(workspace_id),
                scope_kind="investigation",
                resource_kind="investigation",
                resource_id=str(investigation_id),
                domain_key="iis",
                effective_at=now,
                expires_at=approval_expires_at,
            )
            self.db.add(scope)
            self.db.flush()

        base_grants = (
            self.db.query(WorkspaceDomainAccessGrant)
            .filter(
                WorkspaceDomainAccessGrant.assignment_id == int(assignment.id),
                WorkspaceDomainAccessGrant.workspace_id == int(workspace_id),
                WorkspaceDomainAccessGrant.domain_key == "iis",
                WorkspaceDomainAccessGrant.scope_assignment_id == int(scope.id),
            )
            .with_for_update()
            .all()
        )
        if len(base_grants) > 1:
            levels = {str(item.access_level).strip().lower() for item in base_grants}
            if len(levels) != 1:
                raise EvidenceCoordinationConflict("Conflicting IIS base grant history exists for this investigation; authorization request stopped for reconciliation.")
            raise EvidenceCoordinationConflict("Duplicate IIS base grant history exists for this investigation; authorization request stopped for reconciliation.")
        if base_grants and str(base_grants[0].status or "").strip().lower() != "active":
            raise EvidenceCoordinationConflict(
                "A revoked, suspended or expired IIS base grant is retained on this investigation scope. The request was stopped to preserve that decision; an authorized administrator must reconcile the historical scope before a new approval request."
            )
        if base_grants:
            existing_level = str(base_grants[0].access_level or "").strip().lower()
            rank = {"no_access": 0, "read_only": 1, "operating": 2}
            base_expiry = _utc_expiry(base_grants[0].expires_at)
            if base_expiry is not None and base_expiry <= now:
                raise EvidenceCoordinationConflict("An expired investigation-scoped IIS base grant exists. Reconcile its lifecycle before requesting approval.")
            if existing_level not in {"read_only", "operating"} or rank[existing_level] > rank[base_level]:
                raise EvidenceCoordinationConflict("The existing investigation-scoped IIS base grant is not compatible with the member's current workspace IIS access.")
            expiry_candidates.append(_utc_expiry(scope.expires_at))
            expiry_candidates.append(base_expiry)
            approval_expires_at = min((value for value in expiry_candidates if value is not None), default=None)
        else:
            expiry_candidates.append(_utc_expiry(scope.expires_at))
            approval_expires_at = min((value for value in expiry_candidates if value is not None), default=None)
            base_grant = WorkspaceDomainAccessGrant(
                grant_key=token_hex(24),
                assignment_id=int(assignment.id),
                workspace_id=int(workspace_id),
                domain_key="iis",
                access_level=base_level,
                grant_source="manual",
                profile_domain_grant_id=None,
                scope_assignment_id=int(scope.id),
                status="active",
                reason=(
                    "Investigation-scoped IIS base access prerequisite for a separately approved derived-evidence action; "
                    "access level does not exceed the member's existing workspace IIS grant."
                ),
                issued_by_user_id=actor_user_id,
                expires_at=approval_expires_at,
            )
            self.db.add(base_grant)
            self.db.flush()

        existing_requests = (
            self.db.query(WorkspaceElevatedPermissionGrant)
            .filter(
                WorkspaceElevatedPermissionGrant.assignment_id == int(assignment.id),
                WorkspaceElevatedPermissionGrant.workspace_id == int(workspace_id),
                WorkspaceElevatedPermissionGrant.domain_key == "iis",
                WorkspaceElevatedPermissionGrant.action_key == "approve",
                WorkspaceElevatedPermissionGrant.scope_assignment_id == int(scope.id),
                WorkspaceElevatedPermissionGrant.status.in_(["active", "pending_approval"]),
                (WorkspaceElevatedPermissionGrant.effective_at.is_(None) | (WorkspaceElevatedPermissionGrant.effective_at <= now)),
                (WorkspaceElevatedPermissionGrant.expires_at.is_(None) | (WorkspaceElevatedPermissionGrant.expires_at > now)),
            )
            .with_for_update()
            .all()
        )
        active_requests = [item for item in existing_requests if item.status == "active"]
        pending_requests = [item for item in existing_requests if item.status == "pending_approval"]
        if len(active_requests) > 1 or len(pending_requests) > 1:
            raise EvidenceCoordinationConflict("Duplicate active or pending IIS approval grants exist for this investigation; request stopped for reconciliation.")
        if active_requests:
            return {
                "workspace_id": int(workspace_id),
                "investigation_id": investigation_id,
                "status": "ALREADY_AUTHORIZED",
                "scope_kind": "investigation",
                "grant_id": int(active_requests[0].id),
                "message": "An active investigation-scoped IIS approval grant already exists. Case-level Reviewer eligibility remains mandatory.",
            }
        if pending_requests:
            return {
                "workspace_id": int(workspace_id),
                "investigation_id": investigation_id,
                "status": "PENDING_APPROVAL",
                "scope_kind": "investigation",
                "grant_id": int(pending_requests[0].id),
                "message": "An investigation-scoped IIS approval request is already awaiting independent workspace Authorization approval.",
            }

        grant = WorkspaceElevatedPermissionGrant(
            grant_key=token_hex(24),
            assignment_id=int(assignment.id),
            workspace_id=int(workspace_id),
            domain_key="iis",
            action_key="approve",
            scope_assignment_id=int(scope.id),
            status="pending_approval",
            requested_by_user_id=actor_user_id,
            reason=normalized_reason,
            expires_at=approval_expires_at,
        )
        self.db.add(grant)
        self.db.flush()
        try:
            append_event(
                self.db,
                workspace_id=workspace_id,
                aggregate_type="CASE",
                aggregate_id=investigation_id,
                investigation_id=investigation_id,
                event_type="DERIVED_ARTIFACT_APPROVAL_ACCESS_REQUESTED",
                payload={
                    "permission_grant_id": int(grant.id),
                    "domain": "iis",
                    "action": "approve",
                    "scope_kind": "investigation",
                    "resource_kind": "investigation",
                    "resource_id": investigation_id,
                    "request_status": "pending_approval",
                },
                actor_id=str(actor_id),
                correlation_id=str(case.get("correlation_id") or ""),
            )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return {
            "workspace_id": int(workspace_id),
            "investigation_id": investigation_id,
            "status": "PENDING_APPROVAL",
            "scope_kind": "investigation",
            "grant_id": int(grant.id),
            "message": "The investigation-scoped IIS approval request was submitted for independent workspace Authorization approval. It is not active yet.",
        }

    def create_derived_artifact_request(self, *, workspace_id: int, investigation_id: str,
                                        payload: Mapping[str, Any], actor_id: str, purpose: str) -> dict:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="MANAGE_DERIVED_EVIDENCE", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        scope = self._current_scope(workspace_id=workspace_id, investigation_id=investigation_id, case=case)

        assignment_id = str(payload.get("producer_assignment_id") or "").strip()
        if not assignment_id:
            raise EvidenceCoordinationConflict("Select an active producer from the members assigned to this investigation.")
        producer = self._resolve_derived_artifact_producer(
            workspace_id=workspace_id, investigation_id=investigation_id, assignment_id=assignment_id,
            case_classification=str(case.get("case_classification") or "RESTRICTED"),
        )
        input_evidence_link_ids = [str(item).strip() for item in payload.get("input_evidence_link_ids", [])]
        methodology, methodology_resolution = self._resolve_reviewed_workpaper_methodology(
            workspace_id=workspace_id, investigation_id=investigation_id, case=case, scope=scope,
            input_evidence_link_ids=input_evidence_link_ids,
            artifact_type=str(payload.get("artifact_type") or "").strip(), lock=True,
        )
        if methodology is None:
            raise EvidenceCoordinationConflict(methodology_resolution["message"])
        resolved_payload = dict(payload)
        resolved_payload.update({
            "producer": producer["producer_name"],
            # A human producer has no software release. This value is the exact
            # workspace-membership identity version associated with the selected
            # case assignment; the separate typed column preserves its semantics.
            "producer_version": producer["producer_version"],
            "producer_assignment_id": producer["assignment_id"],
            "producer_membership_version": producer["membership_version"],
            "methodology_name": methodology["methodology_name"],
            "methodology_version": methodology["methodology_version"],
            "methodology_source_workpaper_id": methodology["workpaper_id"],
            "methodology_source_workpaper_hash": methodology["workpaper_hash"],
            "methodology_source_workplan_id": methodology["workplan_id"],
            "methodology_source_workplan_version": methodology["workplan_version"],
            "methodology_source_workplan_hash": methodology["workplan_hash"],
        })
        normalized = normalize_derived_artifact_request(resolved_payload)
        # The request's access policy may tighten the case classification but may
        # never weaken it. The server is authoritative; a crafted client payload
        # cannot lower the derived artifact below its investigation's classification.
        classification_rank = {"INTERNAL": 1, "CONFIDENTIAL": 2, "RESTRICTED": 3}
        case_classification = str(case.get("case_classification") or "RESTRICTED").strip().upper()
        minimum_classification = case_classification if case_classification in classification_rank else "RESTRICTED"
        requested_classification = normalized["access_policy"]["classification"]
        if classification_rank[requested_classification] < classification_rank[minimum_classification]:
            normalized["access_policy"]["classification"] = minimum_classification
        for link_id in normalized["input_evidence_link_ids"]:
            self.repo.get_evidence_link(workspace_id=workspace_id, investigation_id=investigation_id,
                                        evidence_link_id=link_id)
        existing = self.db.execute(text("""
            SELECT derived_request_id, request_payload_hash FROM ttl_iis_derived_artifact_requests_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND idempotency_key=:idempotency_key
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "idempotency_key": normalized["idempotency_key"]}).mappings().first()
        if existing:
            request_hash = self._hash(normalized)
            if existing["request_payload_hash"] != request_hash:
                raise EvidenceCoordinationConflict("Derived artifact idempotency key was reused with a different payload")
            return self.repo.get_derived(workspace_id=workspace_id, investigation_id=investigation_id,
                                         request_id=existing["derived_request_id"])
        request_id = f"iis-derived-evidence:{uuid4()}"
        request_hash = self._hash(normalized)
        try:
            self.db.execute(text("""
                INSERT INTO ttl_iis_derived_artifact_requests_v2
                    (derived_request_id, workspace_id, investigation_id,
                     mandate_id, mandate_version, scope_version_id, artifact_type, title,
                     producer, producer_version, producer_assignment_id, producer_membership_version,
                     methodology_name, methodology_version, methodology_source_workpaper_id,
                     methodology_source_workpaper_hash, methodology_source_workplan_id,
                     methodology_source_workplan_version, methodology_source_workplan_hash, input_evidence_link_ids_json,
                     limitations_json, access_policy_json, rationale, request_payload_hash,
                     idempotency_key, request_status, created_by_user_id, created_at)
                VALUES (:request_id, :workspace_id, :investigation_id,
                        :mandate_id, :mandate_version, :scope_version_id, :artifact_type, :title,
                        :producer, :producer_version, :producer_assignment_id, :producer_membership_version,
                        :methodology_name, :methodology_version, :methodology_source_workpaper_id,
                        :methodology_source_workpaper_hash, :methodology_source_workplan_id,
                        :methodology_source_workplan_version, :methodology_source_workplan_hash, CAST(:inputs AS JSONB),
                        CAST(:limitations AS JSONB), CAST(:access_policy AS JSONB), :rationale,
                        :request_hash, :idempotency_key, 'DRAFT', :actor_id, NOW())
            """), {"request_id": request_id, "workspace_id": workspace_id,
                    "investigation_id": investigation_id, "mandate_id": scope["mandate_id"],
                    "mandate_version": scope["mandate_version"], "scope_version_id": scope["scope_version_id"],
                    "artifact_type": normalized["artifact_type"], "title": normalized["title"],
                    "producer": normalized["producer"], "producer_version": normalized["producer_version"],
                    "producer_assignment_id": normalized["producer_assignment_id"],
                    "producer_membership_version": normalized["producer_membership_version"],
                    "methodology_name": normalized["methodology_name"],
                    "methodology_version": normalized["methodology_version"],
                    "methodology_source_workpaper_id": normalized["methodology_source_workpaper_id"],
                    "methodology_source_workpaper_hash": normalized["methodology_source_workpaper_hash"],
                    "methodology_source_workplan_id": normalized["methodology_source_workplan_id"],
                    "methodology_source_workplan_version": normalized["methodology_source_workplan_version"],
                    "methodology_source_workplan_hash": normalized["methodology_source_workplan_hash"],
                    "inputs": self._json(normalized["input_evidence_link_ids"]),
                    "limitations": self._json(normalized["limitations"]), "access_policy": self._json(normalized["access_policy"]),
                    "rationale": normalized["rationale"], "request_hash": request_hash,
                    "idempotency_key": normalized["idempotency_key"], "actor_id": str(actor_id)})
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                         investigation_id=investigation_id, event_type="DERIVED_ARTIFACT_REGISTRATION_REQUESTED",
                         payload={"derived_request_id": request_id, "artifact_type": normalized["artifact_type"],
                                  "producer_assignment_id": normalized["producer_assignment_id"],
                                  "producer_membership_version": normalized["producer_membership_version"],
                                  "methodology_source_workpaper_id": normalized["methodology_source_workpaper_id"],
                                  "methodology_source_workpaper_hash": normalized["methodology_source_workpaper_hash"],
                                  "methodology_source_workplan_id": normalized["methodology_source_workplan_id"],
                                  "methodology_source_workplan_version": normalized["methodology_source_workplan_version"],
                                  "methodology_source_workplan_hash": normalized["methodology_source_workplan_hash"],
                                  "input_evidence_link_count": len(normalized["input_evidence_link_ids"]),
                                  "request_hash": request_hash}, actor_id=str(actor_id),
                         correlation_id=str(case.get("correlation_id") or ""))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_derived(workspace_id=workspace_id, investigation_id=investigation_id,
                                     request_id=request_id)

    def approve_derived_artifact_request(self, *, workspace_id: int, investigation_id: str,
                                         request_id: str, rationale: str, actor_id: str,
                                         purpose: str) -> dict:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="APPROVE_DERIVED_EVIDENCE", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        item = self.repo.get_derived(workspace_id=workspace_id, investigation_id=investigation_id,
                                     request_id=request_id, for_update=True)
        if item["request_status"] != "DRAFT":
            raise EvidenceCoordinationConflict("Only a DRAFT derived-artifact request can be approved")
        if str(item["created_by_user_id"]) == str(actor_id):
            raise EvidenceCoordinationConflict("Derived artifact request approval must be performed by a different principal")
        rationale = str(rationale or "").strip()
        if len(rationale) < 16:
            raise EvidenceValidationError("Derived artifact approval rationale must contain at least 16 characters")
        try:
            self.db.execute(text("""
                UPDATE ttl_iis_derived_artifact_requests_v2
                SET request_status='READY_FOR_REGISTRY', approved_by_user_id=:actor_id,
                    approved_at=NOW(), approval_rationale=:rationale, updated_at=NOW()
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND derived_request_id=:request_id
            """), {"actor_id": str(actor_id), "rationale": rationale,
                    "workspace_id": workspace_id, "investigation_id": investigation_id, "request_id": request_id})
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                         investigation_id=investigation_id, event_type="DERIVED_ARTIFACT_REGISTRATION_APPROVED",
                         payload={"derived_request_id": request_id, "approval_rationale": rationale},
                         actor_id=str(actor_id), correlation_id=str(case.get("correlation_id") or ""))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_derived(workspace_id=workspace_id, investigation_id=investigation_id,
                                     request_id=request_id)

    def reconcile_derived_artifact_registration(self, *, workspace_id: int, investigation_id: str,
                                                request_id: str, canonical_evidence_id: str,
                                                expected_version: int | None, actor_id: str,
                                                purpose: str) -> dict:
        self._access(workspace_id=workspace_id, investigation_id=investigation_id,
                     actor_id=actor_id, action="COORDINATE_EVIDENCE", purpose=purpose)
        case = self._case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        item = self.repo.get_derived(workspace_id=workspace_id, investigation_id=investigation_id,
                                     request_id=request_id, for_update=True)
        inputs = item.get("input_evidence_link_ids_json") or []
        if isinstance(inputs, str):
            inputs = json.loads(inputs)
        canonical_input_ids = set()
        for link_id in inputs:
            input_link = self.repo.get_evidence_link(workspace_id=workspace_id, investigation_id=investigation_id,
                                                     evidence_link_id=link_id)
            canonical_input_ids.add(str(input_link["canonical_evidence_id"]))
        if item["request_status"] == "REGISTERED":
            # The Registry registration may be retried after a client timeout.
            # Re-read the canonical Registry identity and verify its lineage
            # against the original declared inputs before returning the receipt.
            # Never create a second evidence link for one derived-artifact request.
            identity = self.registry.validate_derived_lineage(
                workspace_id=workspace_id, canonical_evidence_id=canonical_evidence_id,
                expected_version=expected_version, required_input_ids=canonical_input_ids,
            )
            require_registry_lifecycle_linkable(identity.lifecycle)
            if (str(item.get("canonical_evidence_id")) != identity.canonical_evidence_id
                    or int(item.get("evidence_version") or 0) != identity.evidence_version
                    or str(item.get("evidence_hash") or "").lower() != identity.evidence_hash):
                raise EvidenceCoordinationConflict("Registered derived-artifact receipt does not match the supplied canonical Registry identity")
            return item
        if item["request_status"] != "READY_FOR_REGISTRY":
            raise EvidenceCoordinationConflict("Derived artifact must be approved and READY_FOR_REGISTRY before reconciliation")
        identity = self.registry.validate_derived_lineage(
            workspace_id=workspace_id, canonical_evidence_id=canonical_evidence_id,
            expected_version=expected_version, required_input_ids=canonical_input_ids,
        )
        require_registry_lifecycle_linkable(identity.lifecycle)
        evidence_link_id = f"iis-evidence-link:{uuid4()}"
        snapshot = identity.snapshot()
        try:
            self.db.execute(text("""
                INSERT INTO ttl_iis_evidence_links_v2
                    (evidence_link_id, workspace_id, investigation_id, evidence_requirement_id,
                     canonical_evidence_id, evidence_version, evidence_type, evidence_hash,
                     registry_lifecycle, registry_identity_snapshot_json, relationship_type,
                     target_type, target_id, independence_status, relevance_rationale,
                     linked_by_user_id, linked_at, derived_request_id)
                VALUES (:link_id, :workspace_id, :investigation_id, NULL,
                        :canonical_id, :version, :evidence_type, :evidence_hash,
                        :lifecycle, CAST(:snapshot AS JSONB), 'DERIVED_FROM',
                        'CASE', :investigation_id, 'NOT_ASSESSED',
                        'Approved derived artifact reconciled to its canonical Registry identity',
                        :actor_id, NOW(), :derived_request_id)
            """), {"link_id": evidence_link_id, "workspace_id": workspace_id,
                    "investigation_id": investigation_id, "canonical_id": identity.canonical_evidence_id,
                    "version": identity.evidence_version, "evidence_type": identity.evidence_type,
                    "evidence_hash": identity.evidence_hash, "lifecycle": identity.lifecycle,
                    "snapshot": self._json(snapshot), "actor_id": str(actor_id), "derived_request_id": request_id})
            self.db.execute(text("""
                UPDATE ttl_iis_derived_artifact_requests_v2
                SET request_status='REGISTERED', canonical_evidence_id=:canonical_id,
                    evidence_version=:version, evidence_hash=:evidence_hash,
                    registry_linked_at=NOW(), reconciled_by_user_id=:actor_id, updated_at=NOW()
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND derived_request_id=:request_id
            """), {"canonical_id": identity.canonical_evidence_id, "version": identity.evidence_version,
                    "evidence_hash": identity.evidence_hash, "actor_id": str(actor_id),
                    "workspace_id": workspace_id, "investigation_id": investigation_id, "request_id": request_id})
            append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                         investigation_id=investigation_id, event_type="DERIVED_ARTIFACT_REGISTRY_LINKED",
                         payload={"derived_request_id": request_id, "evidence_link_id": evidence_link_id,
                                  "canonical_evidence_id": identity.canonical_evidence_id,
                                  "evidence_version": identity.evidence_version, "evidence_hash": identity.evidence_hash},
                         actor_id=str(actor_id), correlation_id=str(case.get("correlation_id") or ""))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        return self.repo.get_derived(workspace_id=workspace_id, investigation_id=investigation_id,
                                     request_id=request_id)


__all__ = ["EvidenceCoordinationService", "EvidenceCoordinationConflict"]
