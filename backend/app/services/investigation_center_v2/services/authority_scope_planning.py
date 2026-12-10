from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from sqlalchemy import text

from app.models.authorization_v2_grant import AuthorizationV2Grant
from app.services.authorization_v2.capabilities import (
    INVESTIGATION_AUTHORITY_READ,
    INVESTIGATION_AUTHORITY_DECIDE,
    INVESTIGATION_PLAN_DECIDE,
)
from app.services.authorization_v2.member_capability import (
    MemberCapabilityAuthorizationError, require_member_capability,
)

from app.services.investigation_center_v2.contracts.authority import normalize_authority_package
from app.services.investigation_center_v2.contracts.referral import canonical_json, payload_hash
from app.services.investigation_center_v2.contracts.scope import normalize_scope_amendment
from app.services.investigation_center_v2.domain.authority import AuthorityDecision
from app.services.investigation_center_v2.domain.scope import ScopeVersionStatus
from app.services.investigation_center_v2.events.case_event_handlers import append_event
from app.services.investigation_center_v2.events.idempotency import begin_idempotent_operation, complete_idempotent_operation
from app.services.investigation_center_v2.policies.authority_policy import (
    validate_jurisdiction_approval,
    validate_mandate_effective,
)
from app.services.investigation_center_v2.repositories.authority_repository import AuthorityRepository
from app.services.investigation_center_v2.services.planning_materialization import materialize_scope_questions
from app.services.investigation_center_v2.policies.access_policy import assignment_allows, require_case_access


class AuthorityConflict(RuntimeError):
    """Authority or scope state changed, or a governed transition is unavailable."""


class AuthorityScopeService:
    VERSION = "1.0.0"

    def __init__(self, db) -> None:
        self.db = db
        self.repo = AuthorityRepository(db)

    @staticmethod
    def _approver_decision_grant_id(assignment_id: str, capability: str) -> str:
        # Preserve the full capability path: authority.decide and plan.decide
        # must never collapse to the same deterministic grant identifier.
        slug = str(capability or "").strip().lower().replace(".", "-").replace("_", "-")
        if not slug or any(not part for part in slug.split("-")):
            raise ValueError("A valid Authorization V2 capability is required for an approver grant ID")
        return f"iis-approver-{slug}:{assignment_id}"

    @staticmethod
    def _utc_datetime(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _issue_approver_decision_grants(
        self, *, workspace_id: int, investigation_id: str,
        assignment: Mapping[str, Any], actor_user_id: str, reason: str,
        capabilities: tuple[str, ...] = (INVESTIGATION_AUTHORITY_DECIDE, INVESTIGATION_PLAN_DECIDE),
    ) -> list[str]:
        """Issue assignment-linked decision capabilities for one exact investigation.

        These grants deliberately avoid the workspace-level IIS ``approve``
        elevation, which would also confer derived-evidence and report approval.
        """
        assignment_id = str(assignment["assignment_id"])
        principal_id = str(assignment["principal_id"])
        effective_at = assignment.get("effective_at") or datetime.now(timezone.utc)
        expires_at = assignment.get("expires_at")
        issued_ids: list[str] = []
        for capability in capabilities:
            grant_id = self._approver_decision_grant_id(assignment_id, capability)
            existing = (
                self.db.query(AuthorizationV2Grant)
                .filter(AuthorizationV2Grant.grant_id == grant_id)
                .with_for_update()
                .first()
            )
            if existing is not None:
                if (
                    str(existing.status or "").lower() == "active"
                    and existing.workspace_id == workspace_id
                    and str(existing.principal_kind or "").lower() == "internal_user"
                    and str(existing.principal_id) == principal_id
                    and existing.capability == capability
                    and str(existing.resource_kind or "").lower() == "workspace"
                    and str(existing.resource_id) == str(workspace_id)
                    and existing.scope_kind == "investigation"
                    and existing.scope_resource_kind == "investigation"
                    and existing.scope_resource_id == investigation_id
                    and self._utc_datetime(existing.effective_at) == self._utc_datetime(effective_at)
                    and self._utc_datetime(existing.expires_at) == self._utc_datetime(expires_at)
                ):
                    issued_ids.append(grant_id)
                    continue
                raise AuthorityConflict(
                    f"The linked {capability} grant exists in a non-active or conflicting state; it will not be reactivated."
                )
            metadata = {
                "source": "iis_authority_approver_assignment",
                "assignment_id": assignment_id,
                "investigation_id": investigation_id,
                "role": "APPROVER",
                "capability": capability,
            }
            self.db.add(AuthorizationV2Grant(
                grant_id=grant_id,
                workspace_id=workspace_id,
                principal_kind="internal_user",
                principal_id=principal_id,
                capability=capability,
                resource_kind="workspace",
                resource_id=str(workspace_id),
                scope_kind="investigation",
                scope_resource_kind="investigation",
                scope_resource_id=investigation_id,
                issued_at=datetime.now(timezone.utc),
                effective_at=effective_at,
                expires_at=expires_at,
                status="active",
                issued_by_kind="internal_user",
                issued_by_id=str(actor_user_id),
                reason=reason,
                metadata_json=json.dumps(metadata, sort_keys=True),
            ))
            issued_ids.append(grant_id)
        self.db.flush()
        return issued_ids

    def _has_active_approver_decision_grants(
        self, *, workspace_id: int, investigation_id: str,
        assignment_id: str, principal_id: str,
    ) -> bool:
        """Return true only when both exact, time-effective grants exist."""
        now = datetime.now(timezone.utc)
        for capability in (INVESTIGATION_AUTHORITY_DECIDE, INVESTIGATION_PLAN_DECIDE):
            grant_id = self._approver_decision_grant_id(assignment_id, capability)
            grant = (
                self.db.query(AuthorizationV2Grant)
                .filter(AuthorizationV2Grant.grant_id == grant_id)
                .first()
            )
            if grant is None or str(grant.status or "").lower() != "active":
                return False
            if (
                grant.workspace_id != workspace_id
                or str(grant.principal_kind or "").lower() != "internal_user"
                or str(grant.principal_id) != str(principal_id)
                or grant.capability != capability
                or str(grant.resource_kind or "").lower() != "workspace"
                or str(grant.resource_id) != str(workspace_id)
                or grant.scope_kind != "investigation"
                or grant.scope_resource_kind != "investigation"
                or grant.scope_resource_id != investigation_id
                or grant.effective_at is None
            ):
                return False
            effective_at = self._utc_datetime(grant.effective_at)
            if effective_at is None or effective_at > now:
                return False
            expires_at = self._utc_datetime(grant.expires_at)
            if expires_at is not None and expires_at <= now:
                return False
        return True

    def _revoke_approver_decision_grants(
        self, *, assignment_id: str, actor_user_id: str, reason: str,
    ) -> list[str]:
        revoked: list[str] = []
        for capability in (INVESTIGATION_AUTHORITY_DECIDE, INVESTIGATION_PLAN_DECIDE):
            grant_id = self._approver_decision_grant_id(assignment_id, capability)
            grant = (
                self.db.query(AuthorizationV2Grant)
                .filter(AuthorizationV2Grant.grant_id == grant_id)
                .with_for_update()
                .first()
            )
            if grant is None or grant.status != "active":
                continue
            grant.status = "revoked"
            grant.revoked_at = datetime.now(timezone.utc)
            grant.revoked_by_kind = "internal_user"
            grant.revoked_by_id = str(actor_user_id)
            grant.revocation_reason = reason
            revoked.append(grant_id)
        self.db.flush()
        return revoked

    def get_bundle(
        self, *, workspace_id: int, investigation_id: str, actor_id: str | None = None,
    ) -> dict[str, Any]:
        bundle = self.repo.get_bundle(workspace_id=workspace_id, investigation_id=investigation_id)
        latest_mandate = bundle["mandates"][0] if bundle.get("mandates") else None
        latest_scope = bundle["scope_versions"][0] if bundle.get("scope_versions") else None
        bundle["authority_approvers"] = [
            self._approver_authorization_projection(
                workspace_id=workspace_id,
                investigation_id=investigation_id,
                case=bundle["case"],
                assignment=dict(item),
            )
            for item in (bundle.get("authority_approvers") or [])
        ]
        bundle["eligible_authority_approvers"] = self._eligible_authority_approver_options(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            case=bundle["case"],
            mandate=latest_mandate,
            actor_id=actor_id,
            authority_approvers=bundle.get("authority_approvers") or [],
        )
        bundle["decision_actor"] = self._decision_actor_projection(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            actor_id=actor_id,
            case=bundle["case"],
            mandate=latest_mandate,
            scope_version=int(latest_scope.get("version_number") or 0) if latest_scope else None,
            designated_approver=bundle.get("designated_approver"),
        )
        return bundle

    def _approver_authorization_projection(
        self, *, workspace_id: int, investigation_id: str,
        case: Mapping[str, Any], assignment: dict[str, Any],
    ) -> dict[str, Any]:
        """Expose readiness without weakening the underlying assignment policy."""
        principal_id = str(assignment.get("principal_id") or "")
        assignment_id = str(assignment.get("assignment_id") or "")
        active = str(assignment.get("assignment_status") or "").upper() == "ACTIVE"
        workspace_iis_read_ready = False
        case_eligibility_ready = False
        decision_grants_ready = False
        block_reason = None
        if not active:
            block_reason = "The APPROVER case assignment is not currently active."
        elif not principal_id or not principal_id.isdigit() or not assignment_id:
            block_reason = "The APPROVER assignment does not identify a valid internal principal and assignment ID."
        else:
            try:
                require_member_capability(
                    self.db,
                    workspace_id=workspace_id,
                    user_id=int(principal_id),
                    capability=INVESTIGATION_AUTHORITY_READ,
                )
                workspace_iis_read_ready = True
            except MemberCapabilityAuthorizationError:
                block_reason = "Assign this member an active Administration V2 workspace access assignment with IIS Read Only access. Do not grant elevated permissions."
            if workspace_iis_read_ready:
                try:
                    self._assert_authority_approver_eligible(
                        workspace_id=workspace_id,
                        investigation_id=investigation_id,
                        approver_user_id=int(principal_id),
                        initiated_by_user_id=case.get("initiated_by_user_id"),
                    )
                    if not assignment_allows(assignment, case, "APPROVE"):
                        raise AuthorityConflict("The case assignment does not permit APPROVE for this case's classification and access boundary.")
                    case_eligibility_ready = True
                except (AuthorityConflict, ValueError, TypeError) as exc:
                    block_reason = str(exc)
                if case_eligibility_ready:
                    decision_grants_ready = self._has_active_approver_decision_grants(
                        workspace_id=workspace_id,
                        investigation_id=investigation_id,
                        assignment_id=assignment_id,
                        principal_id=principal_id,
                    )
                    if not decision_grants_ready:
                        block_reason = "The existing APPROVER assignment is eligible but is missing its linked investigation-scoped decision grants. Reconcile the assignment before the approver can decide."
        assignment["workspace_iis_read_ready"] = workspace_iis_read_ready
        assignment["case_eligibility_ready"] = case_eligibility_ready
        assignment["decision_grants_ready"] = decision_grants_ready
        assignment["authorization_ready"] = bool(
            workspace_iis_read_ready and case_eligibility_ready and decision_grants_ready
        )
        assignment["authorization_block_reason"] = block_reason
        assignment["authorization_grant_ids"] = (
            [
                self._approver_decision_grant_id(assignment_id, INVESTIGATION_AUTHORITY_DECIDE),
                self._approver_decision_grant_id(assignment_id, INVESTIGATION_PLAN_DECIDE),
            ] if decision_grants_ready else []
        )
        return assignment

    def _eligible_authority_approver_options(
        self, *, workspace_id: int, investigation_id: str,
        case: Mapping[str, Any], mandate: Mapping[str, Any] | None,
        actor_id: str | None,
        authority_approvers: list[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        """Return only active assignments that pass current capability and case eligibility checks."""
        excluded_user_ids = {
            str(case.get("initiated_by_user_id") or ""),
            str(actor_id or ""),
        }
        if mandate:
            excluded_user_ids.update({
                str(mandate.get("created_by_user_id") or ""),
                str(mandate.get("submitted_by_user_id") or ""),
            })
        excluded_user_ids.discard("")
        eligible: list[dict[str, Any]] = []
        for source in authority_approvers:
            candidate = dict(source)
            if str(candidate.get("assignment_status") or "").upper() != "ACTIVE":
                continue
            principal_id = str(candidate.get("principal_id") or "")
            if not principal_id or principal_id in excluded_user_ids:
                continue
            try:
                if not assignment_allows(candidate, case, "APPROVE"):
                    continue
                self._assert_authority_approver_eligible(
                    workspace_id=workspace_id,
                    investigation_id=investigation_id,
                    approver_user_id=int(principal_id),
                    initiated_by_user_id=case.get("initiated_by_user_id"),
                )
                if not self._has_active_approver_decision_grants(
                    workspace_id=workspace_id,
                    investigation_id=investigation_id,
                    assignment_id=str(candidate.get("assignment_id") or ""),
                    principal_id=principal_id,
                ):
                    continue
            except (AuthorityConflict, ValueError, TypeError):
                continue
            candidate["eligible_for_designation"] = True
            eligible.append(candidate)
        return eligible

    def _decision_actor_projection(
        self, *, workspace_id: int, investigation_id: str,
        actor_id: str | None, case: Mapping[str, Any],
        mandate: Mapping[str, Any] | None, scope_version: int | None,
        designated_approver: Mapping[str, Any] | None,
    ) -> dict[str, Any] | None:
        """Project the authenticated user's eligibility against the package's designated assignment."""
        if actor_id is None:
            return None
        identity = self.db.execute(text("""
            SELECT wm.role AS workspace_role,
                COALESCE(
                    NULLIF(BTRIM(TO_JSONB(u)->>'full_name'), ''),
                    NULLIF(BTRIM(TO_JSONB(u)->>'display_name'), ''),
                    NULLIF(BTRIM(TO_JSONB(u)->>'name'), ''),
                    NULLIF(BTRIM(CONCAT_WS(' ', TO_JSONB(u)->>'first_name', TO_JSONB(u)->>'last_name')), ''),
                    'Name not recorded'
                ) AS display_name,
                TO_JSONB(u)->>'email' AS email
            FROM users u
            LEFT JOIN workspace_memberships wm
              ON wm.user_id=u.id AND wm.workspace_id=:workspace_id
            WHERE u.id::text=:actor_id
            LIMIT 1
        """), {"workspace_id": workspace_id, "actor_id": str(actor_id)}).mappings().first()
        designated = dict(designated_approver or {})
        result: dict[str, Any] = {
            "authenticated_user_id": str(actor_id),
            "display_name": identity.get("display_name") if identity else "Name not available",
            "email": identity.get("email") if identity else None,
            "workspace_role": identity.get("workspace_role") if identity else None,
            "eligible_for_decision": False,
            "matching_assignment": None,
            "designated_approver_assignment_id": designated.get("assignment_id"),
            "designated_approver_user_id": designated.get("approver_user_id") or designated.get("principal_id"),
            "designated_approver_display_name": designated.get("display_name"),
            "designated_approver_email": designated.get("email"),
            "designated_approver_status": designated.get("assignment_status"),
            "designated_scope_version": designated.get("scope_version"),
            "decision_block_reason": "No eligible designated approver is recorded for this authority package.",
        }
        if identity is None or identity.get("workspace_role") is None:
            result["decision_block_reason"] = "The authenticated user is not an active member of this workspace."
            return result
        if not mandate or str(mandate.get("status") or "").upper() != "SUBMITTED":
            result["decision_block_reason"] = "An authority decision is available only for the currently submitted authority package."
            return result
        if not designated.get("assignment_id"):
            result["decision_block_reason"] = "No approver has been designated for this package. The workspace authority manager must select one from the eligible approver register."
            return result
        designated_user_id = str(designated.get("approver_user_id") or designated.get("principal_id") or "")
        if designated_user_id != str(actor_id):
            result["decision_block_reason"] = (
                f"The designated approver is {designated.get('display_name') or 'the selected approver'} "
                f"(User {designated_user_id}). Sign in with that user's account to decide this package."
            )
            return result
        if str(designated.get("scope_version") or "") != str(scope_version or ""):
            result["decision_block_reason"] = "The approver designation does not match the current submitted scope version. A workspace authority manager must designate an approver for the exact package version."
            return result
        if str(designated.get("assignment_status") or "").upper() != "ACTIVE":
            result["decision_block_reason"] = "The designated approver assignment is no longer active. A workspace authority manager must designate another eligible approver."
            return result

        assignment = self.db.execute(text("""
            SELECT assignment_id, principal_id, role, actions_json, clearance_level,
                   access_boundary_json, effective_at, expires_at, assigned_at,
                   assigned_by_user_id, assignment_reason
            FROM ttl_iis_case_access_v2
            WHERE workspace_id=:workspace_id
              AND investigation_id=:investigation_id
              AND assignment_id=:assignment_id
              AND principal_type='INTERNAL_USER'
              AND principal_id=:actor_id
              AND role='APPROVER'
              AND revoked_at IS NULL
              AND effective_at <= NOW()
              AND (expires_at IS NULL OR expires_at > NOW())
            LIMIT 1
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "assignment_id": str(designated.get("assignment_id")),
            "actor_id": str(actor_id),
        }).mappings().first()
        if assignment is None:
            result["decision_block_reason"] = "The selected approver assignment is not currently active. A workspace authority manager must re-designate an eligible approver."
            return result

        assignment_data = self.repo._decode_row(dict(assignment), ("actions_json", "access_boundary_json"))
        result["matching_assignment"] = assignment_data
        try:
            if not assignment_allows(assignment_data, case, "APPROVE"):
                raise AuthorityConflict("The designated assignment does not grant APPROVE for the case's current clearance and scope.")
            self._assert_authority_approver_eligible(
                workspace_id=workspace_id,
                investigation_id=investigation_id,
                approver_user_id=int(str(actor_id)),
                initiated_by_user_id=case.get("initiated_by_user_id"),
            )
            if not self._has_active_approver_decision_grants(
                workspace_id=workspace_id,
                investigation_id=investigation_id,
                assignment_id=str(designated.get("assignment_id") or ""),
                principal_id=str(actor_id),
            ):
                raise AuthorityConflict("The designated APPROVER assignment does not yet have both active investigation-scoped decision grants.")
            if (str(mandate.get("created_by_user_id")) == str(actor_id)
                    or str(mandate.get("submitted_by_user_id")) == str(actor_id)):
                raise AuthorityConflict("The authority package author or submitter cannot decide the same package.")
        except (AuthorityConflict, ValueError, TypeError):
            result["decision_block_reason"] = "The designated assignment is not currently eligible under Authorization V2, IIS conflict, separation-of-duties, clearance or case-scope controls."
            return result

        result["eligible_for_decision"] = True
        result["decision_block_reason"] = None
        return result

    def _latest_authority_approver_designation(
        self, *, workspace_id: int, investigation_id: str, mandate_version: int,
    ) -> dict[str, Any] | None:
        row = self.db.execute(text("""
            SELECT event_id, event_sequence, event_hash, actor_id, occurred_at, payload_json, event_type
            FROM ttl_investigation_events_v2
            WHERE workspace_id=:workspace_id
              AND investigation_id=:investigation_id
              AND aggregate_type='CASE'
              AND event_type IN ('AUTHORITY_APPROVER_DESIGNATED','AUTHORITY_APPROVER_REASSIGNED')
              AND payload_json->>'mandate_version'=:mandate_version
            ORDER BY event_sequence DESC
            LIMIT 1
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "mandate_version": str(mandate_version),
        }).mappings().first()
        if row is None:
            return None
        event = dict(row)
        payload = self.repo._json(event.get("payload_json"))
        if not isinstance(payload, dict):
            return None
        event["payload"] = payload
        return event

    def _resolve_eligible_designated_assignment(
        self, *, workspace_id: int, investigation_id: str,
        case: Mapping[str, Any], mandate: Mapping[str, Any],
        assignment_id: str, acting_user_id: str,
    ) -> dict[str, Any]:
        selected_id = str(assignment_id or "").strip()
        if len(selected_id) < 8 or len(selected_id) > 256:
            raise ValueError("designated_approver_assignment_id must contain between 8 and 256 characters")
        assignment = self.db.execute(text("""
            SELECT assignment_id, principal_id, role, actions_json, clearance_level,
                   access_boundary_json, effective_at, expires_at, assigned_at,
                   assigned_by_user_id, assignment_reason, revoked_at
            FROM ttl_iis_case_access_v2
            WHERE workspace_id=:workspace_id
              AND investigation_id=:investigation_id
              AND assignment_id=:assignment_id
              AND principal_type='INTERNAL_USER'
              AND role='APPROVER'
            FOR UPDATE
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "assignment_id": selected_id,
        }).mappings().first()
        if assignment is None:
            raise AuthorityConflict("The selected approver assignment does not belong to this investigation")
        assignment_data = self.repo._decode_row(dict(assignment), ("actions_json", "access_boundary_json"))
        if assignment_data.get("revoked_at") is not None:
            raise AuthorityConflict("The selected approver assignment has been revoked")
        if assignment_data.get("principal_id") in {None, ""}:
            raise AuthorityConflict("The selected approver assignment has no internal principal")
        active = self.db.execute(text("""
            SELECT 1 FROM ttl_iis_case_access_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND assignment_id=:assignment_id AND revoked_at IS NULL
              AND effective_at <= NOW() AND (expires_at IS NULL OR expires_at > NOW())
            LIMIT 1
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "assignment_id": selected_id,
        }).first()
        if active is None:
            raise AuthorityConflict("The selected approver assignment is not currently effective")
        principal_id = str(assignment_data["principal_id"])
        if principal_id in {
            str(mandate.get("created_by_user_id") or ""),
            str(mandate.get("submitted_by_user_id") or ""),
            str(acting_user_id or ""),
        }:
            raise AuthorityConflict("The package author, submitter or designating owner cannot be selected as its independent approver")
        if not assignment_allows(assignment_data, case, "APPROVE"):
            raise AuthorityConflict("The selected assignment does not grant APPROVE for this case's clearance and scope")
        self._assert_authority_approver_eligible(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            approver_user_id=int(principal_id),
            initiated_by_user_id=case.get("initiated_by_user_id"),
        )
        return assignment_data

    def _require_authenticated_authority_approver(
        self, *, workspace_id: int, investigation_id: str,
        case: Mapping[str, Any], actor_id: str, mandate_version: int, scope_version: int,
    ) -> dict[str, Any]:
        """Lock and revalidate only the exact assignment designated for this submitted package."""
        try:
            actor_user_id = int(str(actor_id))
        except (TypeError, ValueError) as exc:
            raise AuthorityConflict("Authenticated decision actor must be an internal user ID") from exc
        if actor_user_id <= 0:
            raise AuthorityConflict("Authenticated decision actor must be a positive internal user ID")
        designation = self._latest_authority_approver_designation(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            mandate_version=mandate_version,
        )
        if designation is None:
            raise AuthorityConflict("No approver has been designated for this authority package; the workspace owner must designate one before a decision")
        payload = designation["payload"]
        if str(payload.get("mandate_version") or "") != str(mandate_version):
            raise AuthorityConflict("The approver designation does not match the requested mandate version")
        if str(payload.get("scope_version") or "") != str(scope_version):
            raise AuthorityConflict("The designated approver event does not match the submitted scope version for this authority package")
        designated_assignment_id = str(payload.get("assignment_id") or "")
        designated_user_id = str(payload.get("approver_user_id") or "")
        if not designated_assignment_id or designated_user_id != str(actor_user_id):
            raise AuthorityConflict("Only the authenticated user holding the package's designated approver assignment may decide it")
        assignment = self.db.execute(text("""
            SELECT assignment_id, principal_id, role, actions_json, clearance_level,
                   access_boundary_json, effective_at, expires_at
            FROM ttl_iis_case_access_v2
            WHERE workspace_id=:workspace_id
              AND investigation_id=:investigation_id
              AND assignment_id=:assignment_id
              AND principal_type='INTERNAL_USER'
              AND principal_id=:actor_id
              AND role='APPROVER'
              AND revoked_at IS NULL
              AND effective_at <= NOW()
              AND (expires_at IS NULL OR expires_at > NOW())
            LIMIT 1
            FOR UPDATE
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "assignment_id": designated_assignment_id,
            "actor_id": str(actor_user_id),
        }).mappings().first()
        if assignment is None:
            raise AuthorityConflict("The package's designated approver assignment is no longer active; the workspace owner must designate another eligible approver")
        assignment_data = self.repo._decode_row(dict(assignment), ("actions_json", "access_boundary_json"))
        if not assignment_allows(assignment_data, case, "APPROVE"):
            raise AuthorityConflict("The designated approver assignment does not permit APPROVE for this case's current clearance and scope")
        self._assert_authority_approver_eligible(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            approver_user_id=actor_user_id,
            initiated_by_user_id=case.get("initiated_by_user_id"),
        )
        return assignment_data

    def revoke_authority_approver(
        self, *, workspace_id: int, investigation_id: str,
        assignment_id: str, revocation_reason: str, revoked_by_user_id: str,
    ) -> dict[str, Any]:
        case = self.repo.get_case(
            workspace_id=workspace_id, investigation_id=investigation_id, for_update=True,
        )
        reason = str(revocation_reason or "").strip()
        if len(reason) < 16 or len(reason) > 2000:
            raise ValueError("revocation_reason must contain between 16 and 2000 characters")
        assignment = self.db.execute(text("""
            SELECT assignment_id, principal_id, role, actions_json, clearance_level,
                   access_boundary_json, effective_at, expires_at, revoked_at
            FROM ttl_iis_case_access_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND assignment_id=:assignment_id
              AND principal_type='INTERNAL_USER' AND role='APPROVER'
            FOR UPDATE
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "assignment_id": str(assignment_id),
        }).mappings().first()
        if assignment is None:
            raise KeyError("Authority approver assignment not found for this investigation")
        if assignment.get("revoked_at") is not None:
            raise AuthorityConflict("This authority approver assignment has already been revoked")
        active_now = self.db.execute(text("""
            SELECT 1 FROM ttl_iis_case_access_v2
            WHERE assignment_id=:assignment_id
              AND effective_at <= NOW()
              AND (expires_at IS NULL OR expires_at > NOW())
            LIMIT 1
        """), {"assignment_id": str(assignment_id)}).first()
        if active_now is None:
            raise AuthorityConflict("Only a currently effective authority approver assignment can be revoked")

        latest_mandate = self.db.execute(text("""
            SELECT mandate_version, status, created_by_user_id, submitted_by_user_id FROM ttl_iis_mandates_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            ORDER BY mandate_version DESC LIMIT 1 FOR UPDATE
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().first()
        if latest_mandate and str(latest_mandate.get("status", "")).upper() == "SUBMITTED":
            remaining = self.db.execute(text("""
                SELECT assignment_id, principal_id, role, actions_json, clearance_level,
                       access_boundary_json
                FROM ttl_iis_case_access_v2
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
                  AND principal_type='INTERNAL_USER' AND role='APPROVER'
                  AND assignment_id<>:assignment_id
                  AND revoked_at IS NULL AND effective_at <= NOW()
                  AND (expires_at IS NULL OR expires_at > NOW())
                ORDER BY assigned_at DESC
                FOR UPDATE
            """), {
                "workspace_id": workspace_id,
                "investigation_id": investigation_id,
                "assignment_id": str(assignment_id),
            }).mappings().all()
            eligible_remaining = []
            for candidate in remaining:
                candidate_data = self.repo._decode_row(dict(candidate), ("actions_json", "access_boundary_json"))
                candidate_id = str(candidate_data.get("principal_id") or "")
                if candidate_id in {
                    str(latest_mandate.get("created_by_user_id") or ""),
                    str(latest_mandate.get("submitted_by_user_id") or ""),
                }:
                    continue
                try:
                    if not assignment_allows(candidate_data, case, "APPROVE"):
                        continue
                    self._assert_authority_approver_eligible(
                        workspace_id=workspace_id,
                        investigation_id=investigation_id,
                        approver_user_id=int(str(candidate_data["principal_id"])),
                        initiated_by_user_id=case.get("initiated_by_user_id"),
                    )
                except (AuthorityConflict, ValueError, TypeError):
                    continue
                eligible_remaining.append(candidate_data)
            if not eligible_remaining:
                raise AuthorityConflict(
                    "Revocation blocked: the submitted authority package must retain at least one other eligible active independent approver"
                )

        update = self.db.execute(text("""
            UPDATE ttl_iis_case_access_v2
            SET revoked_at=NOW(), revoked_by_user_id=:actor_id
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND assignment_id=:assignment_id AND revoked_at IS NULL
        """), {
            "actor_id": str(revoked_by_user_id),
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "assignment_id": str(assignment_id),
        })
        if update.rowcount != 1:
            raise AuthorityConflict("Approver assignment changed concurrently; reload and retry")
        revoked_grant_ids = self._revoke_approver_decision_grants(
            assignment_id=str(assignment_id), actor_user_id=str(revoked_by_user_id), reason=reason,
        )
        event = append_event(
            self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="AUTHORITY_APPROVER_REVOKED",
            payload={
                "assignment_id": str(assignment_id),
                "approver_user_id": str(assignment["principal_id"]),
                "revocation_reason": reason,
                "revoking_user_id": str(revoked_by_user_id),
                "assignment_preserved": True,
                "revoked_authorization_grant_ids": revoked_grant_ids,
            },
            actor_id=str(revoked_by_user_id), correlation_id=case.get("correlation_id"),
            causation_id=str(assignment_id),
        )
        self.db.commit()
        return {
            "assignment_id": str(assignment_id),
            "principal_id": str(assignment["principal_id"]),
            "role": "APPROVER",
            "assignment_preserved": True,
            "revoked_by_user_id": str(revoked_by_user_id),
            "revocation_reason": reason,
            "revoked_authorization_grant_ids": revoked_grant_ids,
            "event": event,
        }

    def _assert_authority_approver_eligible(
        self,
        *,
        workspace_id: int,
        investigation_id: str,
        approver_user_id: int,
        initiated_by_user_id: Any,
    ) -> None:
        """Recheck active membership, base IIS read access, conflicts and separation of duties."""
        membership = self.db.execute(text("""
            SELECT wm.user_id, wm.membership_status, u.email_verified
            FROM workspace_memberships wm
            JOIN users u ON u.id=wm.user_id
            WHERE wm.workspace_id=:workspace_id AND wm.user_id=:user_id
            LIMIT 1
        """), {"workspace_id": workspace_id, "user_id": approver_user_id}).mappings().first()
        if membership is None:
            raise AuthorityConflict("Authority approver must be an active internal member of this workspace")
        if str(membership.get("membership_status") or "").strip().lower() != "active":
            raise AuthorityConflict("Authority approver workspace membership is not active")
        if membership.get("email_verified") is not True:
            raise AuthorityConflict("Authority approver email must be verified before case-scoped decision access is issued")

        if initiated_by_user_id is not None and str(initiated_by_user_id) == str(approver_user_id):
            raise AuthorityConflict("The case initiator cannot be assigned as its authority approver")

        conflict = self.db.execute(text("""
            SELECT conflict_id, conflict_status
            FROM ttl_iis_case_conflicts_v2
            WHERE workspace_id=:workspace_id
              AND investigation_id=:investigation_id
              AND principal_type='INTERNAL_USER'
              AND principal_id=:principal_id
              AND conflict_status IN ('DECLARED','UNDER_REVIEW','RECUSAL_REQUIRED','RECUSAL_ACCEPTED')
            ORDER BY declared_at DESC
            LIMIT 1
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "principal_id": str(approver_user_id),
        }).mappings().first()
        if conflict is not None:
            raise AuthorityConflict("Authority approver has an active conflict or recusal restriction on this case")

        incompatible = self.db.execute(text("""
            SELECT 1 FROM ttl_iis_case_access_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND principal_type='INTERNAL_USER' AND principal_id=:principal_id
              AND role IN ('CASE_LEAD','CASE_MANAGER','INVESTIGATOR','REVIEWER','WORKPLAN_REVIEWER')
              AND revoked_at IS NULL AND effective_at <= NOW()
              AND (expires_at IS NULL OR expires_at > NOW())
            LIMIT 1
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "principal_id": str(approver_user_id),
        }).first()
        if incompatible is not None:
            raise AuthorityConflict("Authority approver cannot also hold an operational or reviewer assignment on this case")

        # The target needs only a base V2 IIS read assignment. Decision power is
        # issued separately as an investigation-scoped grant linked to this exact
        # APPROVER assignment; no workspace-wide IIS approve elevation is used.
        try:
            require_member_capability(
                self.db,
                workspace_id=workspace_id,
                user_id=approver_user_id,
                capability=INVESTIGATION_AUTHORITY_READ,
            )
        except MemberCapabilityAuthorizationError as exc:
            raise AuthorityConflict(
                "Designated approver needs an active V2 workspace assignment with IIS read access before case-scoped decision authorization can be issued."
            ) from exc

        return None

    def _require_active_authority_approver(
        self, *, workspace_id: int, investigation_id: str, case: Mapping[str, Any]
    ) -> list[str]:
        """Require at least one currently eligible APPROVER before package submission."""
        candidates = self.db.execute(text("""
            SELECT a.assignment_id, a.principal_id
            FROM ttl_iis_case_access_v2 a
            JOIN workspace_memberships wm
              ON wm.workspace_id=a.workspace_id
             AND wm.user_id::text=a.principal_id
            WHERE a.workspace_id=:workspace_id
              AND a.investigation_id=:investigation_id
              AND a.principal_type='INTERNAL_USER'
              AND a.role='APPROVER'
              AND a.revoked_at IS NULL
              AND a.effective_at <= NOW()
              AND (a.expires_at IS NULL OR a.expires_at > NOW())
            ORDER BY a.assigned_at DESC
            FOR UPDATE OF a
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
        }).mappings().all()

        eligible: list[str] = []
        for candidate in candidates:
            principal_id = str(candidate["principal_id"])
            try:
                self._assert_authority_approver_eligible(
                    workspace_id=workspace_id,
                    investigation_id=investigation_id,
                    approver_user_id=int(principal_id),
                    initiated_by_user_id=case.get("initiated_by_user_id"),
                )
                if not self._has_active_approver_decision_grants(
                    workspace_id=workspace_id,
                    investigation_id=investigation_id,
                    assignment_id=str(candidate.get("assignment_id") or ""),
                    principal_id=principal_id,
                ):
                    continue
            except (AuthorityConflict, ValueError):
                continue
            eligible.append(principal_id)

        if not eligible:
            raise AuthorityConflict(
                "Initial authority package cannot be submitted until at least one active independent approver has an effective V2 IIS read assignment, a linked case-scoped decision grant, sufficient case eligibility and no active conflict or recusal restriction"
            )
        return eligible

    def assign_authority_approver(
        self, *, workspace_id: int, investigation_id: str, approver_user_id: int,
        assignment_reason: str, assigned_by_user_id: str,
    ) -> dict[str, Any]:
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        if case.get("authority_status") in {"AUTHORIZED"}:
            raise AuthorityConflict("An authority approver cannot be newly assigned after initial authority approval")
        if approver_user_id <= 0:
            raise ValueError("approver_user_id must be a positive internal user ID")
        if str(approver_user_id) == str(assigned_by_user_id):
            raise AuthorityConflict("The assigning user cannot assign themselves as authority approver")
        reason = str(assignment_reason or "").strip()
        if len(reason) < 16 or len(reason) > 2000:
            raise ValueError("assignment_reason must contain between 16 and 2000 characters")
        self._assert_authority_approver_eligible(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            approver_user_id=approver_user_id,
            initiated_by_user_id=case.get("initiated_by_user_id"),
        )
        existing = self.db.execute(text("""
            SELECT assignment_id, principal_id, effective_at, expires_at, actions_json,
                   clearance_level, access_boundary_json
            FROM ttl_iis_case_access_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND principal_type='INTERNAL_USER' AND principal_id=:principal_id
              AND role='APPROVER' AND revoked_at IS NULL
              AND effective_at <= NOW() AND (expires_at IS NULL OR expires_at > NOW())
            ORDER BY assigned_at DESC LIMIT 1
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id,
                "principal_id": str(approver_user_id)}).mappings().first()
        if existing:
            existing_data = dict(existing)
            existing_data["actions_json"] = self.repo._json(existing_data.get("actions_json"))
            existing_data["access_boundary_json"] = self.repo._json(existing_data.get("access_boundary_json"))
            grants_already_complete = self._has_active_approver_decision_grants(
                workspace_id=workspace_id,
                investigation_id=investigation_id,
                assignment_id=str(existing_data["assignment_id"]),
                principal_id=str(approver_user_id),
            )
            grant_ids = self._issue_approver_decision_grants(
                workspace_id=workspace_id, investigation_id=investigation_id,
                assignment=existing_data, actor_user_id=str(assigned_by_user_id), reason=reason,
            )
            event = None
            if not grants_already_complete:
                event = append_event(
                    self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                    investigation_id=investigation_id,
                    event_type="AUTHORITY_APPROVER_CAPABILITIES_RECONCILED",
                    payload={
                        "assignment_id": str(existing_data["assignment_id"]),
                        "approver_user_id": str(approver_user_id),
                        "authorization_grant_ids": grant_ids,
                        "reason": reason,
                        "source": "existing_approver_assignment_reconciliation",
                    },
                    actor_id=str(assigned_by_user_id), correlation_id=case.get("correlation_id"),
                    causation_id=str(existing_data["assignment_id"]),
                )
            self.db.commit()
            return {
                "assignment_id": existing["assignment_id"],
                "principal_id": str(approver_user_id),
                "role": "APPROVER",
                "already_assigned": True,
                "authorization_grant_ids": grant_ids,
                "already_reconciled": grants_already_complete,
                "event": event,
            }
        boundary = {
            "subject_reference": case.get("subject_reference_json") or {},
            "claim_id": int(case["claim_id"]) if case.get("claim_id") is not None else None,
            "claim_version": int(case["version_number"]) if case.get("version_number") is not None else None,
        }
        assignment_id = f"iis-assignment:{uuid4()}"
        self.db.execute(text("""
            INSERT INTO ttl_iis_case_access_v2
                (assignment_id, workspace_id, investigation_id, principal_type, principal_id,
                 role, actions_json, clearance_level, access_boundary_json, assignment_reason,
                 assigned_by_user_id, effective_at, assigned_at)
            VALUES
                (:assignment_id, :workspace_id, :investigation_id, 'INTERNAL_USER', :principal_id,
                 'APPROVER', '["READ","APPROVE","DECLARE_CONFLICT"]'::jsonb,
                 :clearance_level, CAST(:boundary AS JSONB), :reason, :assigned_by, NOW(), NOW())
        """), {
            "assignment_id": assignment_id, "workspace_id": workspace_id,
            "investigation_id": investigation_id, "principal_id": str(approver_user_id),
            "clearance_level": case.get("case_classification") or "CONFIDENTIAL",
            "boundary": json.dumps(boundary, sort_keys=True), "reason": reason,
            "assigned_by": str(assigned_by_user_id),
        })
        grant_assignment = {
            "assignment_id": assignment_id,
            "principal_id": str(approver_user_id),
            "effective_at": datetime.now(timezone.utc),
            "expires_at": None,
        }
        authorization_grant_ids = self._issue_approver_decision_grants(
            workspace_id=workspace_id, investigation_id=investigation_id,
            assignment=grant_assignment, actor_user_id=str(assigned_by_user_id), reason=reason,
        )
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE",
                             aggregate_id=investigation_id, investigation_id=investigation_id,
                             event_type="AUTHORITY_APPROVER_ASSIGNED",
                             payload={"assignment_id": assignment_id, "approver_user_id": str(approver_user_id),
                                      "assignment_reason": reason,
                                      "authorization_grant_ids": authorization_grant_ids},
                             actor_id=str(assigned_by_user_id), correlation_id=case.get("correlation_id"))
        self.db.commit()
        return {"assignment_id": assignment_id, "principal_id": str(approver_user_id),
                "role": "APPROVER", "already_assigned": False,
                "authorization_grant_ids": authorization_grant_ids, "event": event}

    def reconcile_approver_case_capabilities(
        self, *, workspace_id: int, investigation_id: str, assignment_id: str,
        actor_user_id: str, reason: str, purpose: str,
    ) -> dict[str, Any]:
        """Idempotently link decision capabilities to an existing active APPROVER.

        This is used for pre-V2 case assignments that predate automatic scoped
        grant issuance. It never creates or changes the case assignment and never
        creates workspace-level IIS approve elevation.
        """
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        if str(case.get("authority_status") or "").upper() != "AUTHORIZED":
            raise AuthorityConflict("Approver capability reconciliation requires an already-authorized case")
        reason_text = str(reason or "").strip()
        if len(reason_text) < 16 or len(reason_text) > 2000:
            raise ValueError("reason must contain between 16 and 2000 characters")
        require_case_access(
            self.db, workspace_id=workspace_id, investigation_id=investigation_id,
            principal_id=str(actor_user_id), action="MANAGE_CASE", purpose=purpose,
        )
        assignment_row = self.db.execute(text("""
            SELECT assignment_id, principal_id, role, actions_json, clearance_level,
                   access_boundary_json, effective_at, expires_at, revoked_at
            FROM ttl_iis_case_access_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND assignment_id=:assignment_id
              AND principal_type='INTERNAL_USER' AND role='APPROVER'
            FOR UPDATE
        """), {
            "workspace_id": workspace_id,
            "investigation_id": investigation_id,
            "assignment_id": str(assignment_id),
        }).mappings().first()
        if assignment_row is None:
            raise KeyError("Active APPROVER assignment not found for this investigation")
        if assignment_row.get("revoked_at") is not None:
            raise AuthorityConflict("A revoked APPROVER assignment cannot receive new decision grants")
        if assignment_row.get("effective_at") is None or assignment_row["effective_at"] > datetime.now(timezone.utc):
            raise AuthorityConflict("The APPROVER assignment is not yet effective")
        if assignment_row.get("expires_at") is not None and assignment_row["expires_at"] <= datetime.now(timezone.utc):
            raise AuthorityConflict("The APPROVER assignment has expired")
        assignment = self.repo._decode_row(dict(assignment_row), ("actions_json", "access_boundary_json"))
        principal_id = int(str(assignment["principal_id"]))
        if str(principal_id) == str(case.get("initiated_by_user_id") or ""):
            raise AuthorityConflict("The case initiator cannot receive independent approval authority")
        if not assignment_allows(assignment, case, "APPROVE"):
            raise AuthorityConflict("The existing APPROVER assignment does not permit APPROVE for the current case clearance and scope")
        self._assert_authority_approver_eligible(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            approver_user_id=principal_id,
            initiated_by_user_id=case.get("initiated_by_user_id"),
        )
        grants_already_complete = self._has_active_approver_decision_grants(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            assignment_id=str(assignment_id),
            principal_id=str(principal_id),
        )
        grant_ids = self._issue_approver_decision_grants(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            assignment=assignment,
            actor_user_id=str(actor_user_id),
            reason=reason_text,
        )
        if grants_already_complete:
            self.db.commit()
            return {
                "assignment_id": str(assignment_id),
                "approver_user_id": str(principal_id),
                "authorization_grant_ids": grant_ids,
                "capabilities": [INVESTIGATION_AUTHORITY_DECIDE, INVESTIGATION_PLAN_DECIDE],
                "scope_kind": "investigation",
                "investigation_id": investigation_id,
                "already_reconciled": True,
                "event": None,
            }
        event = append_event(
            self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id,
            event_type="AUTHORITY_APPROVER_CAPABILITIES_RECONCILED",
            payload={
                "assignment_id": str(assignment_id),
                "approver_user_id": str(principal_id),
                "capabilities": [INVESTIGATION_AUTHORITY_DECIDE, INVESTIGATION_PLAN_DECIDE],
                "authorization_grant_ids": grant_ids,
                "reason": reason_text,
            },
            actor_id=str(actor_user_id), correlation_id=case.get("correlation_id"),
            causation_id=str(assignment_id),
        )
        self.db.commit()
        return {
            "assignment_id": str(assignment_id),
            "approver_user_id": str(principal_id),
            "authorization_grant_ids": grant_ids,
            "capabilities": [INVESTIGATION_AUTHORITY_DECIDE, INVESTIGATION_PLAN_DECIDE],
            "scope_kind": "investigation",
            "investigation_id": investigation_id,
            "event": event,
        }

    def create_authority_package(
        self, *, workspace_id: int, investigation_id: str,
        payload: Mapping[str, Any], actor_id: str,
    ) -> dict[str, Any]:
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        if case["status"] != "AUTHORIZATION_PENDING":
            raise AuthorityConflict("Initial authority packages can only be created while the case is AUTHORIZATION_PENDING")
        if case.get("authority_status") not in {None, "PENDING", "REJECTED", "DRAFT"}:
            raise AuthorityConflict("An authority package is already submitted or approved")
        normalized = normalize_authority_package(payload, case)
        request_body = normalized["canonical_payload"]
        operation = "AUTHORITY_PACKAGE_CREATE"
        replay = begin_idempotent_operation(
            self.db, workspace_id=workspace_id, operation=operation,
            key=normalized["idempotency_key"], request_payload=request_body,
        )
        if replay:
            self.db.commit()
            return replay.response

        current = self.db.execute(text("""
            SELECT COALESCE(MAX(mandate_version), 0) AS version
            FROM ttl_iis_mandates_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().first()
        mandate_version = int(current["version"]) + 1
        scope_current = self.db.execute(text("""
            SELECT COALESCE(MAX(version_number), 0) AS version
            FROM ttl_iis_scope_versions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().first()
        scope_version = int(scope_current["version"]) + 1

        mandate = normalized["mandate"]
        jurisdictions = normalized["jurisdiction_assessments"]
        scope = normalized["scope"]
        mandate_id = f"iis-mandate:{uuid4()}"
        scope_version_id = f"iis-scope:{uuid4()}"
        mandate_payload_hash = payload_hash(mandate)
        scope_payload_hash = payload_hash(scope)
        self.db.execute(text("""
            INSERT INTO ttl_iis_mandates_v2
                (mandate_id, workspace_id, investigation_id, mandate_version, status,
                 title, authority_type, authority_basis_json, purpose,
                 permitted_activities_json, limitations_json, mandate_payload_json,
                 mandate_hash, created_by_user_id, created_at)
            VALUES
                (:mandate_id, :workspace_id, :investigation_id, :mandate_version, 'DRAFT',
                 :title, :authority_type, CAST(:authority_basis AS JSONB), :purpose,
                 CAST(:permitted AS JSONB), CAST(:limitations AS JSONB), CAST(:payload AS JSONB),
                 :mandate_hash, :actor_id, NOW())
        """), {
            "mandate_id": mandate_id, "workspace_id": workspace_id,
            "investigation_id": investigation_id, "mandate_version": mandate_version,
            "title": mandate["title"], "authority_type": mandate["authority_type"],
            "authority_basis": json.dumps(mandate["authority_basis"], sort_keys=True),
            "purpose": mandate["purpose"],
            "permitted": json.dumps(mandate["permitted_activities"], sort_keys=True),
            "limitations": json.dumps(mandate["limitations"], sort_keys=True),
            "payload": canonical_json(mandate), "mandate_hash": mandate_payload_hash,
            "actor_id": str(actor_id),
        })
        for item in jurisdictions:
            self.db.execute(text("""
                INSERT INTO ttl_iis_jurisdiction_assessments_v2
                    (assessment_id, workspace_id, investigation_id, mandate_id, mandate_version,
                     jurisdiction_code, jurisdiction_name, determination, rationale,
                     basis_reference_json, assessed_by_user_id, assessed_at)
                VALUES
                    (:assessment_id, :workspace_id, :investigation_id, :mandate_id, :mandate_version,
                     :code, :name, :determination, :rationale, CAST(:basis AS JSONB), :actor_id, NOW())
            """), {
                "assessment_id": f"iis-jurisdiction:{uuid4()}",
                "workspace_id": workspace_id, "investigation_id": investigation_id,
                "mandate_id": mandate_id, "mandate_version": mandate_version,
                "code": item["jurisdiction_code"], "name": item["jurisdiction_name"],
                "determination": item["determination"], "rationale": item["rationale"],
                "basis": json.dumps(item["basis_reference"], sort_keys=True), "actor_id": str(actor_id),
            })
        self.db.execute(text("""
            INSERT INTO ttl_iis_scope_versions_v2
                (scope_version_id, workspace_id, investigation_id, mandate_id, mandate_version,
                 version_number, status, scope_payload_json, scope_hash, change_reason,
                 created_by_user_id, created_at)
            VALUES
                (:scope_version_id, :workspace_id, :investigation_id, :mandate_id, :mandate_version,
                 :version_number, 'DRAFT', CAST(:scope_payload AS JSONB), :scope_hash,
                 'Initial investigation scope', :actor_id, NOW())
        """), {
            "scope_version_id": scope_version_id, "workspace_id": workspace_id,
            "investigation_id": investigation_id, "mandate_id": mandate_id,
            "mandate_version": mandate_version, "version_number": scope_version,
            "scope_payload": canonical_json(scope), "scope_hash": scope_payload_hash,
            "actor_id": str(actor_id),
        })
        self.db.execute(text("""
            UPDATE ttl_investigation_cases_v2
            SET authority_status='DRAFT', updated_at=NOW()
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id})
        event = append_event(
            self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="AUTHORITY_PACKAGE_DRAFTED",
            payload={"mandate_id": mandate_id, "mandate_version": mandate_version,
                     "scope_version_id": scope_version_id, "scope_version": scope_version,
                     "mandate_hash": mandate_payload_hash, "scope_hash": scope_payload_hash},
            actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
            causation_id=case.get("investigation_id"), idempotency_key=payload_hash({"operation": operation, "key": normalized["idempotency_key"]}),
        )
        response = {"investigation_id": investigation_id, "authority_status": "DRAFT",
                    "mandate_id": mandate_id, "mandate_version": mandate_version,
                    "scope_version_id": scope_version_id, "scope_version": scope_version,
                    "event": event}
        complete_idempotent_operation(self.db, workspace_id=workspace_id, operation=operation,
                                      key=normalized["idempotency_key"], request_payload=request_body, response=response)
        self.db.commit()
        return response

    def submit_authority_package(
        self, *, workspace_id: int, investigation_id: str, mandate_version: int,
        scope_version: int, designated_approver_assignment_id: str,
        designation_reason: str, actor_id: str,
    ) -> dict[str, Any]:
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        if case["status"] != "AUTHORIZATION_PENDING":
            raise AuthorityConflict("Initial mandate submission requires case status AUTHORIZATION_PENDING")
        self._require_active_authority_approver(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            case=case,
        )
        mandate = self.repo.get_mandate(workspace_id=workspace_id, investigation_id=investigation_id, mandate_version=mandate_version, for_update=True)
        scope = self.repo.get_scope(workspace_id=workspace_id, investigation_id=investigation_id, version_number=scope_version, for_update=True)
        designation_reason = str(designation_reason or "").strip()
        if len(designation_reason) < 16 or len(designation_reason) > 2000:
            raise ValueError("designation_reason must contain between 16 and 2000 characters")
        selected_approver = self._resolve_eligible_designated_assignment(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            case=case,
            mandate=mandate,
            assignment_id=designated_approver_assignment_id,
            acting_user_id=str(actor_id),
        )
        if mandate["status"] != "DRAFT" or scope["status"] != "DRAFT":
            raise AuthorityConflict("Mandate and scope must both be DRAFT before submission")
        if scope["mandate_id"] != mandate["mandate_id"] or int(scope["mandate_version"]) != mandate_version:
            raise AuthorityConflict("Submitted scope must be linked to the same mandate version")
        assessments = self.repo.jurisdictions_for_mandate(workspace_id=workspace_id, investigation_id=investigation_id, mandate_version=mandate_version)
        validate_jurisdiction_approval(assessments, scope["scope_payload_json"])
        permitted = set(mandate["mandate_payload_json"].get("permitted_activities") or [])
        if not set(scope["scope_payload_json"].get("permitted_activities") or []).issubset(permitted):
            raise AuthorityConflict("Scope activities exceed the mandate")
        now_update = self.db.execute(text("""
            UPDATE ttl_iis_mandates_v2 SET status='SUBMITTED', submitted_by_user_id=:actor_id, submitted_at=NOW()
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND mandate_version=:mandate_version AND status='DRAFT'
        """), {"actor_id": str(actor_id), "workspace_id": workspace_id, "investigation_id": investigation_id, "mandate_version": mandate_version})
        scope_update = self.db.execute(text("""
            UPDATE ttl_iis_scope_versions_v2 SET status='SUBMITTED', submitted_by_user_id=:actor_id, submitted_at=NOW(), updated_at=NOW()
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND version_number=:scope_version AND status='DRAFT'
        """), {"actor_id": str(actor_id), "workspace_id": workspace_id, "investigation_id": investigation_id, "scope_version": scope_version})
        if now_update.rowcount != 1 or scope_update.rowcount != 1:
            raise AuthorityConflict("Authority package changed concurrently; reload and retry")
        self.db.execute(text("""
            UPDATE ttl_investigation_cases_v2 SET authority_status='SUBMITTED', updated_at=NOW()
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id})
        designation_event = append_event(
            self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="AUTHORITY_APPROVER_DESIGNATED",
            payload={
                "mandate_id": mandate["mandate_id"],
                "mandate_version": mandate_version,
                "scope_version": scope_version,
                "assignment_id": str(selected_approver["assignment_id"]),
                "approver_user_id": str(selected_approver["principal_id"]),
                "designation_reason": designation_reason,
                "designation_kind": "INITIAL_SUBMISSION",
            },
            actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
            causation_id=mandate["mandate_id"],
        )
        event = append_event(
            self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type="AUTHORITY_PACKAGE_SUBMITTED",
            payload={"mandate_version": mandate_version, "scope_version": scope_version,
                     "mandate_hash": mandate["mandate_hash"], "scope_hash": scope["scope_hash"],
                     "designated_approver_assignment_id": str(selected_approver["assignment_id"]),
                     "designated_approver_user_id": str(selected_approver["principal_id"])},
            actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
            causation_id=mandate["mandate_id"],
        )
        self.db.commit()
        return {
            "investigation_id": investigation_id,
            "authority_status": "SUBMITTED",
            "mandate_version": mandate_version,
            "scope_version": scope_version,
            "designated_approver_assignment_id": str(selected_approver["assignment_id"]),
            "designated_approver_user_id": str(selected_approver["principal_id"]),
            "designation_event": designation_event,
            "event": event,
        }

    def designate_authority_approver(
        self, *, workspace_id: int, investigation_id: str, mandate_version: int,
        scope_version: int, assignment_id: str, designation_reason: str,
        designated_by_user_id: str,
    ) -> dict[str, Any]:
        """Designate or reassign the sole decision authority for a submitted initial package."""
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        mandate = self.repo.get_mandate(
            workspace_id=workspace_id, investigation_id=investigation_id,
            mandate_version=mandate_version, for_update=True,
        )
        scope = self.repo.get_scope(
            workspace_id=workspace_id, investigation_id=investigation_id,
            version_number=scope_version, for_update=True,
        )
        if case.get("authority_status") != "SUBMITTED" or mandate.get("status") != "SUBMITTED" or scope.get("status") != "SUBMITTED":
            raise AuthorityConflict("Approver designation or reassignment is available only while the exact authority package remains submitted and undecided")
        if scope.get("mandate_id") != mandate.get("mandate_id"):
            raise AuthorityConflict("The selected scope version does not belong to this authority package")
        reason = str(designation_reason or "").strip()
        if len(reason) < 16 or len(reason) > 2000:
            raise ValueError("designation_reason must contain between 16 and 2000 characters")
        selected = self._resolve_eligible_designated_assignment(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            case=case,
            mandate=mandate,
            assignment_id=assignment_id,
            acting_user_id=str(designated_by_user_id),
        )
        current = self._latest_authority_approver_designation(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            mandate_version=mandate_version,
        )
        previous_assignment_id = None
        if current is not None:
            previous_assignment_id = str(current.get("payload", {}).get("assignment_id") or "") or None
        if previous_assignment_id == str(selected["assignment_id"]):
            raise AuthorityConflict("This assignment is already designated for the submitted authority package")
        event_type = "AUTHORITY_APPROVER_REASSIGNED" if previous_assignment_id else "AUTHORITY_APPROVER_DESIGNATED"
        event = append_event(
            self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type=event_type,
            payload={
                "mandate_id": mandate["mandate_id"],
                "mandate_version": mandate_version,
                "scope_version": scope_version,
                "assignment_id": str(selected["assignment_id"]),
                "approver_user_id": str(selected["principal_id"]),
                "previous_assignment_id": previous_assignment_id,
                "designation_reason": reason,
                "designation_kind": "REASSIGNMENT" if previous_assignment_id else "LEGACY_PACKAGE_DESIGNATION",
            },
            actor_id=str(designated_by_user_id), correlation_id=case.get("correlation_id"),
            causation_id=mandate["mandate_id"],
        )
        self.db.commit()
        return {
            "investigation_id": investigation_id,
            "mandate_version": mandate_version,
            "scope_version": scope_version,
            "assignment_id": str(selected["assignment_id"]),
            "approver_user_id": str(selected["principal_id"]),
            "previous_assignment_id": previous_assignment_id,
            "designation_event_type": event_type,
            "event": event,
        }

    def decide_authority_package(
        self, *, workspace_id: int, investigation_id: str, mandate_version: int,
        scope_version: int, decision: str, rationale: str, actor_id: str,
    ) -> dict[str, Any]:
        decision = str(decision).upper().strip()
        if decision not in {item.value for item in AuthorityDecision}:
            raise ValueError("decision must be APPROVE or REJECT")
        rationale = str(rationale or "").strip()
        if len(rationale) < 16 or len(rationale) > 5000:
            raise ValueError("decision rationale must contain between 16 and 5000 characters")
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        self._require_authenticated_authority_approver(
            workspace_id=workspace_id,
            investigation_id=investigation_id,
            case=case,
            actor_id=actor_id,
            mandate_version=mandate_version,
            scope_version=scope_version,
        )
        mandate = self.repo.get_mandate(workspace_id=workspace_id, investigation_id=investigation_id, mandate_version=mandate_version, for_update=True)
        scope = self.repo.get_scope(workspace_id=workspace_id, investigation_id=investigation_id, version_number=scope_version, for_update=True)
        if mandate["status"] != "SUBMITTED" or scope["status"] != "SUBMITTED":
            raise AuthorityConflict("Authority decision requires a submitted mandate and scope")
        if (mandate["created_by_user_id"] == str(actor_id)
                or mandate["submitted_by_user_id"] == str(actor_id)
                or scope["created_by_user_id"] == str(actor_id)
                or scope["submitted_by_user_id"] == str(actor_id)):
            raise AuthorityConflict("The authority package author or submitter cannot decide the same package")
        if mandate["mandate_id"] != scope["mandate_id"]:
            raise AuthorityConflict("Mandate and scope do not belong to the same authority package")
        if decision == "APPROVE":
            validate_mandate_effective(mandate["mandate_payload_json"])
            assessments = self.repo.jurisdictions_for_mandate(workspace_id=workspace_id, investigation_id=investigation_id, mandate_version=mandate_version)
            validate_jurisdiction_approval(assessments, scope["scope_payload_json"])
            mandate_status, scope_status, authority_status, case_status = "APPROVED", "APPROVED", "AUTHORIZED", "AUTHORIZED"
        else:
            mandate_status, scope_status, authority_status, case_status = "REJECTED", "REJECTED", "REJECTED", case["status"]
        self.db.execute(text("""
            UPDATE ttl_iis_mandates_v2
            SET status=:status, decided_by_user_id=:actor_id, decided_at=NOW(), decision_rationale=:rationale
            WHERE mandate_id=:mandate_id AND status='SUBMITTED'
        """), {"status": mandate_status, "actor_id": str(actor_id), "rationale": rationale, "mandate_id": mandate["mandate_id"]})
        self.db.execute(text("""
            UPDATE ttl_iis_scope_versions_v2
            SET status=:status, decided_by_user_id=:actor_id, decided_at=NOW(), decision_rationale=:rationale, updated_at=NOW()
            WHERE scope_version_id=:scope_version_id AND status='SUBMITTED'
        """), {"status": scope_status, "actor_id": str(actor_id), "rationale": rationale, "scope_version_id": scope["scope_version_id"]})
        self.db.execute(text("""
            INSERT INTO ttl_iis_authority_decisions_v2
                (decision_id, workspace_id, investigation_id, mandate_id, mandate_version,
                 scope_version_id, decision_type, decision, rationale, decision_payload_json,
                 payload_hash, decided_by_user_id, decided_at)
            VALUES
                (:decision_id, :workspace_id, :investigation_id, :mandate_id, :mandate_version,
                 :scope_version_id, 'INITIAL_AUTHORITY', :decision, :rationale,
                 CAST(:payload AS JSONB), :payload_hash, :actor_id, NOW())
        """), {
            "decision_id": f"iis-authority-decision:{uuid4()}", "workspace_id": workspace_id,
            "investigation_id": investigation_id, "mandate_id": mandate["mandate_id"],
            "mandate_version": mandate_version, "scope_version_id": scope["scope_version_id"],
            "decision": decision, "rationale": rationale,
            "payload": json.dumps({"mandate_hash": mandate["mandate_hash"], "scope_hash": scope["scope_hash"]}, sort_keys=True),
            "payload_hash": payload_hash({"decision": decision, "rationale": rationale, "mandate_hash": mandate["mandate_hash"], "scope_hash": scope["scope_hash"]}),
            "actor_id": str(actor_id),
        })
        self.db.execute(text("""
            UPDATE ttl_investigation_cases_v2
            SET authority_status=:authority_status,
                current_mandate_version=CASE WHEN :approved THEN :mandate_version ELSE current_mandate_version END,
                current_scope_version=CASE WHEN :approved THEN :scope_version ELSE current_scope_version END,
                status=:case_status, updated_at=NOW()
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
        """), {
            "authority_status": authority_status, "approved": decision == "APPROVE",
            "mandate_version": mandate_version, "scope_version": scope_version,
            "case_status": case_status, "workspace_id": workspace_id, "investigation_id": investigation_id,
        })
        event_type = "AUTHORITY_PACKAGE_APPROVED" if decision == "APPROVE" else "AUTHORITY_PACKAGE_REJECTED"
        event = append_event(
            self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
            investigation_id=investigation_id, event_type=event_type,
            payload={"mandate_version": mandate_version, "scope_version": scope_version,
                     "decision": decision, "rationale": rationale, "decision_hash": payload_hash({"decision": decision, "rationale": rationale})},
            actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
            causation_id=mandate["mandate_id"],
        )
        question_materialization = None
        if decision == "APPROVE":
            question_materialization = materialize_scope_questions(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                scope=scope, actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
            )
        self.db.commit()
        return {"investigation_id": investigation_id, "decision": decision,
                "authority_status": authority_status, "case_status": case_status,
                "mandate_version": mandate_version, "scope_version": scope_version,
                "question_materialization": question_materialization, "event": event}

    def create_scope_amendment(
        self, *, workspace_id: int, investigation_id: str, payload: Mapping[str, Any], actor_id: str,
    ) -> dict[str, Any]:
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        if case.get("authority_status") != "AUTHORIZED" or case.get("current_mandate_version") is None:
            raise AuthorityConflict("Scope amendments require an authorized case and current approved mandate")
        if case["status"] in {"CLOSED", "REOPENED"}:
            raise AuthorityConflict("Closed or reopened cases cannot receive a scope amendment in IIS-02")
        mandate = self.repo.get_mandate(workspace_id=workspace_id, investigation_id=investigation_id, mandate_version=int(case["current_mandate_version"]))
        validate_mandate_effective(mandate["mandate_payload_json"])
        normalized = normalize_scope_amendment(payload, case=case, mandate=mandate)
        operation = "SCOPE_AMENDMENT_CREATE"
        replay = begin_idempotent_operation(self.db, workspace_id=workspace_id, operation=operation,
                                             key=normalized["idempotency_key"], request_payload=normalized["request"])
        if replay:
            self.db.commit()
            return replay.response
        current = self.db.execute(text("""
            SELECT COALESCE(MAX(version_number), 0) AS version
            FROM ttl_iis_scope_versions_v2
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
        """), {"workspace_id": workspace_id, "investigation_id": investigation_id}).mappings().first()
        version_number = int(current["version"]) + 1
        current_scope = self.repo.get_scope(workspace_id=workspace_id, investigation_id=investigation_id,
                                            version_number=int(case["current_scope_version"]))
        if current_scope["status"] != "APPROVED":
            raise AuthorityConflict("Current effective scope is not APPROVED")
        scope_version_id = f"iis-scope:{uuid4()}"
        scope_hash = payload_hash(normalized["scope"])
        self.db.execute(text("""
            INSERT INTO ttl_iis_scope_versions_v2
                (scope_version_id, workspace_id, investigation_id, mandate_id, mandate_version,
                 version_number, base_scope_version_id, status, scope_payload_json, scope_hash,
                 change_reason, created_by_user_id, created_at)
            VALUES
                (:id, :workspace_id, :investigation_id, :mandate_id, :mandate_version,
                 :version_number, :base_id, 'DRAFT', CAST(:payload AS JSONB), :scope_hash,
                 :change_reason, :actor_id, NOW())
        """), {
            "id": scope_version_id, "workspace_id": workspace_id, "investigation_id": investigation_id,
            "mandate_id": mandate["mandate_id"], "mandate_version": int(case["current_mandate_version"]),
            "version_number": version_number, "base_id": current_scope["scope_version_id"],
            "payload": canonical_json(normalized["scope"]), "scope_hash": scope_hash,
            "change_reason": normalized["change_reason"], "actor_id": str(actor_id),
        })
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                             investigation_id=investigation_id, event_type="SCOPE_AMENDMENT_DRAFTED",
                             payload={"scope_version_id": scope_version_id, "version_number": version_number,
                                      "base_scope_version_id": current_scope["scope_version_id"], "scope_hash": scope_hash,
                                      "change_reason": normalized["change_reason"]},
                             actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                             causation_id=current_scope["scope_version_id"])
        response = {"investigation_id": investigation_id, "scope_version_id": scope_version_id,
                    "version_number": version_number, "status": "DRAFT", "event": event}
        complete_idempotent_operation(self.db, workspace_id=workspace_id, operation=operation,
                                      key=normalized["idempotency_key"], request_payload=normalized["request"], response=response)
        self.db.commit()
        return response

    def submit_scope_amendment(self, *, workspace_id: int, investigation_id: str,
                               version_number: int, actor_id: str) -> dict[str, Any]:
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        scope = self.repo.get_scope(workspace_id=workspace_id, investigation_id=investigation_id,
                                    version_number=version_number, for_update=True)
        if scope["status"] != "DRAFT" or scope.get("base_scope_version_id") is None:
            raise AuthorityConflict("Only a DRAFT scope amendment can be submitted")
        if int(scope["mandate_version"]) != int(case.get("current_mandate_version") or 0):
            raise AuthorityConflict("Scope amendment is not linked to the current approved mandate")
        mandate = self.repo.get_mandate(workspace_id=workspace_id, investigation_id=investigation_id,
                                        mandate_version=int(scope["mandate_version"]))
        payload = scope["scope_payload_json"]
        permitted = set(mandate["mandate_payload_json"].get("permitted_activities") or [])
        if not set(payload.get("permitted_activities") or []).issubset(permitted):
            raise AuthorityConflict("Scope amendment activities exceed the current mandate")
        assessments = self.repo.jurisdictions_for_mandate(workspace_id=workspace_id, investigation_id=investigation_id,
                                                          mandate_version=int(scope["mandate_version"]))
        validate_jurisdiction_approval(assessments, payload)
        result = self.db.execute(text("""
            UPDATE ttl_iis_scope_versions_v2 SET status='SUBMITTED', submitted_by_user_id=:actor_id,
                submitted_at=NOW(), updated_at=NOW()
            WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
              AND version_number=:version_number AND status='DRAFT'
        """), {"actor_id": str(actor_id), "workspace_id": workspace_id,
                "investigation_id": investigation_id, "version_number": version_number})
        if result.rowcount != 1:
            raise AuthorityConflict("Scope amendment changed concurrently; reload and retry")
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                             investigation_id=investigation_id, event_type="SCOPE_AMENDMENT_SUBMITTED",
                             payload={"scope_version_id": scope["scope_version_id"], "version_number": version_number,
                                      "scope_hash": scope["scope_hash"]},
                             actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                             causation_id=scope["scope_version_id"])
        self.db.commit()
        return {"investigation_id": investigation_id, "version_number": version_number,
                "status": "SUBMITTED", "event": event}

    def decide_scope_amendment(self, *, workspace_id: int, investigation_id: str,
                               version_number: int, decision: str, rationale: str,
                               actor_id: str) -> dict[str, Any]:
        decision = str(decision).upper().strip()
        if decision not in {item.value for item in AuthorityDecision}:
            raise ValueError("decision must be APPROVE or REJECT")
        rationale = str(rationale or "").strip()
        if len(rationale) < 16 or len(rationale) > 5000:
            raise ValueError("decision rationale must contain between 16 and 5000 characters")
        case = self.repo.get_case(workspace_id=workspace_id, investigation_id=investigation_id, for_update=True)
        scope = self.repo.get_scope(workspace_id=workspace_id, investigation_id=investigation_id,
                                    version_number=version_number, for_update=True)
        if scope["status"] != "SUBMITTED" or scope.get("base_scope_version_id") is None:
            raise AuthorityConflict("Scope decision requires a submitted scope amendment")
        if scope["submitted_by_user_id"] == str(actor_id) or scope["created_by_user_id"] == str(actor_id):
            raise AuthorityConflict("The scope amendment author or submitter cannot decide the same amendment")
        status = "APPROVED" if decision == "APPROVE" else "REJECTED"
        if decision == "APPROVE":
            mandate = self.repo.get_mandate(workspace_id=workspace_id, investigation_id=investigation_id,
                                            mandate_version=int(scope["mandate_version"]))
            validate_mandate_effective(mandate["mandate_payload_json"])
            current_version = case.get("current_scope_version")
            if current_version is None:
                raise AuthorityConflict("No currently approved scope exists to amend")
            current_scope = self.repo.get_scope(workspace_id=workspace_id, investigation_id=investigation_id,
                                                version_number=int(current_version), for_update=True)
            if current_scope["status"] != "APPROVED" or current_scope["scope_version_id"] != scope["base_scope_version_id"]:
                raise AuthorityConflict("The effective scope changed after this amendment was drafted")
            self.db.execute(text("""
                UPDATE ttl_iis_scope_versions_v2 SET status='SUPERSEDED', updated_at=NOW()
                WHERE scope_version_id=:scope_version_id AND status='APPROVED'
            """), {"scope_version_id": current_scope["scope_version_id"]})
        self.db.execute(text("""
            UPDATE ttl_iis_scope_versions_v2 SET status=:status, decided_by_user_id=:actor_id,
                decided_at=NOW(), decision_rationale=:rationale, updated_at=NOW()
            WHERE scope_version_id=:scope_version_id AND status='SUBMITTED'
        """), {"status": status, "actor_id": str(actor_id), "rationale": rationale,
                "scope_version_id": scope["scope_version_id"]})
        self.db.execute(text("""
            INSERT INTO ttl_iis_authority_decisions_v2
                (decision_id, workspace_id, investigation_id, mandate_id, mandate_version,
                 scope_version_id, decision_type, decision, rationale, decision_payload_json,
                 payload_hash, decided_by_user_id, decided_at)
            VALUES (:decision_id, :workspace_id, :investigation_id, :mandate_id, :mandate_version,
                    :scope_version_id, 'SCOPE_AMENDMENT', :decision, :rationale,
                    CAST(:payload AS JSONB), :payload_hash, :actor_id, NOW())
        """), {
            "decision_id": f"iis-authority-decision:{uuid4()}", "workspace_id": workspace_id,
            "investigation_id": investigation_id, "mandate_id": scope["mandate_id"],
            "mandate_version": int(scope["mandate_version"]), "scope_version_id": scope["scope_version_id"],
            "decision": decision, "rationale": rationale,
            "payload": json.dumps({"scope_hash": scope["scope_hash"]}, sort_keys=True),
            "payload_hash": payload_hash({"decision": decision, "rationale": rationale, "scope_hash": scope["scope_hash"]}),
            "actor_id": str(actor_id),
        })
        if decision == "APPROVE":
            self.db.execute(text("""
                UPDATE ttl_investigation_cases_v2 SET current_scope_version=:version_number, updated_at=NOW()
                WHERE workspace_id=:workspace_id AND investigation_id=:investigation_id
            """), {"version_number": version_number, "workspace_id": workspace_id, "investigation_id": investigation_id})
        event = append_event(self.db, workspace_id=workspace_id, aggregate_type="CASE", aggregate_id=investigation_id,
                             investigation_id=investigation_id,
                             event_type="SCOPE_AMENDMENT_APPROVED" if decision == "APPROVE" else "SCOPE_AMENDMENT_REJECTED",
                             payload={"version_number": version_number, "decision": decision,
                                      "rationale": rationale, "scope_hash": scope["scope_hash"]},
                             actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
                             causation_id=scope["scope_version_id"])
        question_materialization = None
        if decision == "APPROVE":
            question_materialization = materialize_scope_questions(
                self.db, workspace_id=workspace_id, investigation_id=investigation_id,
                scope=scope, actor_id=str(actor_id), correlation_id=case.get("correlation_id"),
            )
        self.db.commit()
        return {"investigation_id": investigation_id, "version_number": version_number,
                "decision": decision, "status": status,
                "current_scope_version": version_number if decision == "APPROVE" else case.get("current_scope_version"),
                "question_materialization": question_materialization, "event": event}
