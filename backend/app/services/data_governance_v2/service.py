"""Workspace-scoped Data Governance registry and retention governance services.

Retention versions are immutable drafts governed by submission, independent
decision and explicit manual activation. Activation changes only the policy
projection; record-level expiry, preservation holds, archival and disposition
remain outside this service.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.services.audit_service import log_audit_event
from app.services.data_governance_v2.adapter_registry import (
    REGISTRY_VERSION as ADAPTER_REGISTRY_VERSION,
    get_adapter_contract_metadata,
)
from app.services.data_governance_v2.retention_events import (
    get_retention_start_event_options,
    validate_retention_start_event,
)


class DataGovernanceNotFound(LookupError):
    """A requested catalogue, policy or workspace-scoped record was not found."""


class DataGovernanceConflict(RuntimeError):
    """The caller's expected version is stale or a unique key is already used."""


def _mapping(row) -> dict[str, Any] | None:
    return dict(row._mapping) if row is not None else None


def _as_json_value(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _validate_retention_start_event(record_type_code: str, event_code: str) -> None:
    try:
        validate_retention_start_event(record_type_code, event_code)
    except ValueError as exc:
        raise DataGovernanceConflict(str(exc)) from exc


def _audit(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    event_type: str,
    entity_type: str,
    entity_id: str,
    old_state: dict[str, Any] | None,
    new_state: dict[str, Any],
    change_reason: str,
) -> None:
    log_audit_event(
        db,
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_id=str(actor_user_id),
        workspace_id=str(workspace_id),
        provenance_scope="WORKSPACE",
        old_state=old_state,
        new_state=new_state,
        metadata={"configuration_group": "data_governance", "change_reason": change_reason},
        commit=False,
    )


def get_data_governance_overview(
    db: Session,
    *,
    workspace_id: int,
    can_manage_classifications: bool,
    can_manage_retention: bool,
    can_request_disposition: bool = False,
    can_decide_disposition: bool = False,
    can_execute_disposition: bool = False,
) -> dict[str, Any]:
    """Read the global allowlisted catalogue and exact-workspace DG records.

    The caller must establish canonical V2 membership, capability and RLS
    context before calling this service.
    """
    catalogue_rows = db.execute(text("""
        SELECT record_type_code, record_type_label, description, product_domain,
               source_adapter_key, source_entity_kind, scope_kind,
               (scope_kind = 'WORKSPACE') AS workspace_assignable,
               default_classification, default_sensitivity, integrity_requirement,
               supported_actions, adapter_contract_version, is_active,
               effective_from, effective_until,
               (effective_from <= STATEMENT_TIMESTAMP()
                AND (effective_until IS NULL OR STATEMENT_TIMESTAMP() < effective_until))
                   AS is_currently_effective,
               (is_active IS TRUE AND scope_kind = 'WORKSPACE'
                AND effective_from <= STATEMENT_TIMESTAMP()
                AND (effective_until IS NULL OR STATEMENT_TIMESTAMP() < effective_until))
                   AS workspace_governance_eligible_now
        FROM public.ttl_dg_record_catalogue_v2
        WHERE is_active IS TRUE
        ORDER BY product_domain, record_type_label, record_type_code
    """)).mappings().all()
    classification_rows = db.execute(text("""
        SELECT record_type_code, classification_level, sensitivity_level, rationale,
               legal_basis_reference, assignment_version, created_by_user_id,
               updated_by_user_id, created_at, updated_at
        FROM public.ttl_dg_classification_assignments_v2
        WHERE workspace_id = :workspace_id
        ORDER BY record_type_code
    """), {"workspace_id": int(workspace_id)}).mappings().all()
    policy_rows = db.execute(text("""
        WITH version_lifecycle AS (
            SELECT v.workspace_id, v.policy_id, v.policy_version_id, v.version_number,
                   v.policy_name, v.policy_description, v.retention_mode,
                   v.retention_period_days, v.retention_start_event, v.basis_type,
                   v.basis_reference, v.basis_description, v.status, v.effective_from,
                   v.change_reason, v.created_by_user_id, v.created_at,
                   s.submission_id, s.submitted_by_user_id, s.submission_sha256,
                   s.submitted_at, d.decision_id, d.decision_code, d.decision_reason,
                   d.decided_by_user_id, d.decided_at,
                   a.activation_event_id, a.activated_at,
                   (c.policy_version_id = v.policy_version_id) AS is_currently_active,
                   CASE
                     WHEN c.policy_version_id = v.policy_version_id THEN 'ACTIVE'
                     WHEN a.activation_event_id IS NOT NULL THEN 'SUPERSEDED'
                     WHEN d.decision_code = 'APPROVED' THEN 'APPROVED_NOT_ACTIVE'
                     WHEN d.decision_code = 'REJECTED' THEN 'REJECTED'
                     WHEN d.decision_code = 'CHANGES_REQUESTED' THEN 'CHANGES_REQUESTED'
                     WHEN s.submission_id IS NOT NULL THEN 'SUBMITTED_PENDING_DECISION'
                     ELSE 'DRAFT'
                   END AS lifecycle_status
            FROM public.ttl_dg_retention_policy_versions_v2 v
            LEFT JOIN public.ttl_dg_retention_policy_submissions_v2 s
              ON s.workspace_id = v.workspace_id
             AND s.policy_id = v.policy_id
             AND s.policy_version_id = v.policy_version_id
            LEFT JOIN public.ttl_dg_retention_policy_decisions_v2 d
              ON d.workspace_id = s.workspace_id AND d.submission_id = s.submission_id
            LEFT JOIN public.ttl_dg_retention_policy_activation_events_v2 a
              ON a.workspace_id = v.workspace_id
             AND a.policy_id = v.policy_id
             AND a.policy_version_id = v.policy_version_id
            LEFT JOIN public.ttl_dg_retention_policy_current_v2 c
              ON c.workspace_id = v.workspace_id
             AND c.policy_id = v.policy_id
             AND c.policy_version_id = v.policy_version_id
            WHERE v.workspace_id = :workspace_id
        ),
        version_history AS (
            SELECT workspace_id, policy_id,
                   jsonb_agg(jsonb_build_object(
                       'policy_version_id', policy_version_id::text,
                       'version_number', version_number,
                       'policy_name', policy_name,
                       'policy_description', policy_description,
                       'retention_mode', retention_mode,
                       'retention_period_days', retention_period_days,
                       'retention_start_event', retention_start_event,
                       'basis_type', basis_type,
                       'basis_reference', basis_reference,
                       'basis_description', basis_description,
                       'status', status,
                       'lifecycle_status', lifecycle_status,
                       'effective_from', effective_from,
                       'change_reason', change_reason,
                       'created_by_user_id', created_by_user_id,
                       'created_at', created_at,
                       'submission_id', submission_id::text,
                       'submitted_by_user_id', submitted_by_user_id,
                       'submission_sha256', submission_sha256,
                       'submitted_at', submitted_at,
                       'decision_id', decision_id::text,
                       'decision_code', decision_code,
                       'decision_reason', decision_reason,
                       'decided_by_user_id', decided_by_user_id,
                       'decided_at', decided_at,
                       'activation_event_id', activation_event_id::text,
                       'activated_at', activated_at,
                       'is_currently_active', COALESCE(is_currently_active, false)
                   ) ORDER BY version_number DESC) AS versions
            FROM version_lifecycle
            GROUP BY workspace_id, policy_id
        ),
        latest AS (
            SELECT DISTINCT ON (workspace_id, policy_id) *
            FROM version_lifecycle
            ORDER BY workspace_id, policy_id, version_number DESC
        )
        SELECT p.policy_id::text AS policy_id, p.policy_key, p.record_type_code,
               l.version_number, l.policy_version_id::text AS policy_version_id,
               l.policy_name, l.policy_description, l.retention_mode,
               l.retention_period_days, l.retention_start_event,
               l.basis_type, l.basis_reference, l.basis_description, l.status,
               l.lifecycle_status, l.effective_from, l.created_by_user_id, l.created_at,
               l.submission_id::text AS submission_id, l.submitted_by_user_id, l.submitted_at,
               l.decision_id::text AS decision_id, l.decision_code, l.decision_reason,
               l.decided_by_user_id, l.decided_at,
               c.policy_version_id::text AS active_policy_version_id,
               c.version_number AS active_version_number, c.activated_at AS active_since,
               COALESCE(h.versions, '[]'::jsonb) AS versions
        FROM public.ttl_dg_retention_policies_v2 p
        LEFT JOIN latest l
          ON l.workspace_id = p.workspace_id AND l.policy_id = p.policy_id
        LEFT JOIN version_history h
          ON h.workspace_id = p.workspace_id AND h.policy_id = p.policy_id
        LEFT JOIN public.ttl_dg_retention_policy_current_v2 c
          ON c.workspace_id = p.workspace_id AND c.policy_id = p.policy_id
        WHERE p.workspace_id = :workspace_id
        ORDER BY p.created_at DESC, p.policy_key
    """), {"workspace_id": int(workspace_id)}).mappings().all()

    classification_data = [dict(row) for row in classification_rows]
    policy_data = []
    for row in policy_rows:
        policy = dict(row)
        # psycopg returns JSONB as native Python values; retain a compatibility
        # normalization for drivers/configurations that return JSON text.
        policy["versions"] = _as_json_value(policy.get("versions")) or []
        policy_data.append(policy)
    assignments_by_code = {
        str(row.get("record_type_code") or ""): row
        for row in classification_data
    }

    catalogue = []
    for row in catalogue_rows:
        item = dict(row)
        item["supported_actions"] = _as_json_value(item.get("supported_actions")) or []
        item["adapter_mapping"] = get_adapter_contract_metadata(
            record_type_code=str(item.get("record_type_code") or ""),
            source_adapter_key=str(item.get("source_adapter_key") or ""),
            source_entity_kind=str(item.get("source_entity_kind") or ""),
            scope_kind=str(item.get("scope_kind") or ""),
            adapter_contract_version=str(item.get("adapter_contract_version") or ""),
        )
        code = str(item.get("record_type_code") or "")
        item["retention_start_event_options"] = get_retention_start_event_options(code)
        assignment = assignments_by_code.get(code)
        if not bool(item.get("workspace_assignable")):
            item["classification_status"] = "NOT_WORKSPACE_SCOPED"
        elif not bool(item.get("workspace_governance_eligible_now")):
            item["classification_status"] = (
                "ASSIGNED_OUTSIDE_EFFECTIVE_WINDOW" if assignment is not None
                else "NOT_CURRENTLY_ELIGIBLE"
            )
        else:
            item["classification_status"] = "CLASSIFIED" if assignment is not None else "UNCLASSIFIED"
        catalogue.append(item)

    # Coverage is calculated only across active, currently effective WORKSPACE
    # families. Catalogue defaults are descriptive; they never count as assignments.
    eligible = [item for item in catalogue if bool(item.get("workspace_governance_eligible_now"))]
    classified_codes = {
        str(item["record_type_code"])
        for item in eligible
        if str(item.get("record_type_code") or "") in assignments_by_code
    }
    unclassified = [item for item in eligible if str(item.get("record_type_code") or "") not in classified_codes]
    by_domain: dict[str, dict[str, Any]] = {}
    for item in eligible:
        domain = str(item.get("product_domain") or "uncategorized")
        bucket = by_domain.setdefault(domain, {"product_domain": domain, "eligible_families": 0, "classified_families": 0, "unclassified_families": 0})
        bucket["eligible_families"] += 1
        if str(item.get("record_type_code") or "") in classified_codes:
            bucket["classified_families"] += 1
        else:
            bucket["unclassified_families"] += 1
    domain_coverage = []
    for domain in sorted(by_domain):
        bucket = by_domain[domain]
        bucket["coverage_percentage"] = round(
            100.0 * bucket["classified_families"] / bucket["eligible_families"], 1
        ) if bucket["eligible_families"] else 0.0
        domain_coverage.append(bucket)

    eligible_count = len(eligible)
    classified_count = len(classified_codes)
    unclassified_count = eligible_count - classified_count
    catalogue_codes = {str(item.get("record_type_code") or "") for item in catalogue}
    assigned_outside_window_count = sum(
        1 for item in catalogue
        if item.get("classification_status") == "ASSIGNED_OUTSIDE_EFFECTIVE_WINDOW"
    )
    coverage = {
        "eligible_families": eligible_count,
        "classified_families": classified_count,
        "unclassified_families": unclassified_count,
        "coverage_percentage": round(100.0 * classified_count / eligible_count, 1) if eligible_count else 0.0,
        "is_complete": eligible_count > 0 and unclassified_count == 0,
        "stored_assignments": len(classification_data),
        "assignments_outside_effective_window": assigned_outside_window_count,
        "assignments_without_active_catalogue_entry": sum(1 for code in assignments_by_code if code not in catalogue_codes),
        "unclassified_record_type_codes": [str(item["record_type_code"]) for item in unclassified],
        "by_product_domain": domain_coverage,
    }
    return {
        "contract_version": "1.0",
        "adapter_registry_version": ADAPTER_REGISTRY_VERSION,
        "workspace_id": int(workspace_id),
        "catalogue": catalogue,
        "classifications": classification_data,
        "classification_coverage": coverage,
        "retention_policies": policy_data,
        "permissions": {
            "read": True,
            "manage_classifications": bool(can_manage_classifications),
            "manage_retention": bool(can_manage_retention),
            "manage_archival": bool(can_manage_retention),
            "request_disposition": bool(can_request_disposition),
            "decide_disposition": bool(can_decide_disposition),
            "execute_disposition": bool(can_execute_disposition),
        },
        "controls": {
            "record_level_retention_evaluation": "MANUAL_BOUNDED_EVALUATION_AVAILABLE",
            "preservation_hold_management": "GOVERNED_HOLD_SUBMISSION_APPROVAL_ACTIVATION_AND_RELEASE_AVAILABLE",
            "archival_execution": "EXPLICIT_VERIFIED_RECORD_ARCHIVAL_AVAILABLE",
            "controlled_disposition": "REQUEST_AND_INDEPENDENT_DECISION_AVAILABLE_EXECUTION_DISABLED",
            "automatic_disposition": False,
            "source_disposition_executor": "NO_COMPILED_SOURCE_ADAPTER_REGISTERED",
            "policy_creation_effect": "DRAFT_ONLY_NO_RECORDS_ARE_DELETED_OR_ARCHIVED",
            "retention_policy_governance": "SUBMISSION_INDEPENDENT_DECISION_AND_MANUAL_ACTIVATION",
        },
    }


def update_record_classification(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    record_type_code: str,
    expected_version: int,
    classification_level: str,
    sensitivity_level: str,
    rationale: str,
    legal_basis_reference: str | None,
    change_reason: str,
) -> dict[str, Any]:
    code = str(record_type_code or "").strip().upper()
    current = db.execute(text("""
        SELECT assignment_version, classification_level, sensitivity_level, rationale, legal_basis_reference
        FROM public.ttl_dg_classification_assignments_v2
        WHERE workspace_id = :workspace_id AND record_type_code = :record_type_code
        FOR UPDATE
    """), {"workspace_id": int(workspace_id), "record_type_code": code}).first()
    old_state = _mapping(current)
    if old_state is None and int(expected_version) != 0:
        raise DataGovernanceConflict("Classification assignment does not exist at the expected version.")
    if old_state is not None and int(old_state["assignment_version"]) != int(expected_version):
        raise DataGovernanceConflict("Classification assignment changed; reload before saving.")

    active_catalogue_record = db.execute(text("""
        SELECT record_type_code, scope_kind,
               (effective_from <= STATEMENT_TIMESTAMP()
                AND (effective_until IS NULL OR STATEMENT_TIMESTAMP() < effective_until))
                   AS is_currently_effective
        FROM public.ttl_dg_record_catalogue_v2
        WHERE record_type_code = :record_type_code AND is_active IS TRUE
    """), {"record_type_code": code}).mappings().first()
    if active_catalogue_record is None:
        raise DataGovernanceNotFound("The requested record type is not in the active governance catalogue.")
    if str(active_catalogue_record["scope_kind"]) != "WORKSPACE":
        raise DataGovernanceConflict(
            "This record family is governed at account or platform scope and cannot be assigned from workspace settings."
        )
    if not bool(active_catalogue_record["is_currently_effective"]):
        raise DataGovernanceConflict(
            "The record family is outside its effective catalogue window. New or changed workspace classifications are not permitted."
        )

    try:
        row = db.execute(text("""
            INSERT INTO public.ttl_dg_classification_assignments_v2 AS current_assignment (
                workspace_id, record_type_code, scope_kind, classification_level, sensitivity_level, rationale,
                legal_basis_reference, assignment_version, created_by_user_id,
                updated_by_user_id
            ) VALUES (
                :workspace_id, :record_type_code, 'WORKSPACE', :classification_level, :sensitivity_level, :rationale,
                :legal_basis_reference, 1, :actor_user_id, :actor_user_id
            )
            ON CONFLICT (workspace_id, record_type_code) DO UPDATE SET
                classification_level = EXCLUDED.classification_level,
                sensitivity_level = EXCLUDED.sensitivity_level,
                rationale = EXCLUDED.rationale,
                legal_basis_reference = EXCLUDED.legal_basis_reference,
                assignment_version = current_assignment.assignment_version + 1,
                updated_by_user_id = EXCLUDED.updated_by_user_id,
                updated_at = now()
            WHERE current_assignment.assignment_version = :expected_version
            RETURNING record_type_code, classification_level, sensitivity_level, rationale,
                      legal_basis_reference, assignment_version, created_by_user_id,
                      updated_by_user_id, created_at, updated_at
        """), {
            "workspace_id": int(workspace_id),
            "record_type_code": code,
            "classification_level": classification_level,
            "sensitivity_level": sensitivity_level,
            "rationale": rationale.strip(),
            "legal_basis_reference": legal_basis_reference,
            "actor_user_id": int(actor_user_id),
            "expected_version": int(expected_version),
        }).first()
        if row is None:
            raise DataGovernanceConflict("Classification assignment changed concurrently; reload before saving.")
        result = _mapping(row)
        _audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            event_type="workspace.settings.data_governance.classification.updated",
            entity_type="data_governance_classification",
            entity_id=f"{workspace_id}:{code}",
            old_state=old_state,
            new_state=result or {},
            change_reason=change_reason,
        )
        db.commit()
        return {"workspace_id": int(workspace_id), **(result or {})}
    except IntegrityError as exc:
        db.rollback()
        raise DataGovernanceConflict("Classification assignment conflicts with the current workspace registry.") from exc
    except Exception:
        db.rollback()
        raise



def _lock_retention_record_family(db: Session, *, workspace_id: int, record_type_code: str) -> None:
    """Serialize lifecycle transitions for one workspace/record-family pair."""
    lock_key = f"ttl-dg05-retention:{int(workspace_id)}:{str(record_type_code).strip().upper()}"
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {"lock_key": lock_key},
    )


def _require_workspace_retention_catalogue(db: Session, *, record_type_code: str) -> None:
    catalogue_record = db.execute(text("""
        SELECT record_type_code, scope_kind,
               (effective_from <= STATEMENT_TIMESTAMP()
                AND (effective_until IS NULL OR STATEMENT_TIMESTAMP() < effective_until))
                   AS is_currently_effective
        FROM public.ttl_dg_record_catalogue_v2
        WHERE record_type_code = :record_type_code AND is_active IS TRUE
        FOR SHARE
    """), {"record_type_code": str(record_type_code).strip().upper()}).mappings().first()
    if catalogue_record is None:
        raise DataGovernanceNotFound("The record family's catalogue entry is not active.")
    if str(catalogue_record["scope_kind"]) != "WORKSPACE":
        raise DataGovernanceConflict("This record family is not workspace-governed.")
    if not bool(catalogue_record["is_currently_effective"]):
        raise DataGovernanceConflict("The record family is outside its effective catalogue window.")


def _insert_policy_version(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    policy_id: str,
    version_number: int,
    definition: dict[str, Any],
) -> dict[str, Any]:
    row = db.execute(text("""
        INSERT INTO public.ttl_dg_retention_policy_versions_v2 (
            workspace_id, policy_id, version_number, policy_name,
            policy_description, retention_mode, retention_period_days,
            retention_start_event, basis_type, basis_reference, basis_description,
            effective_from, change_reason, created_by_user_id
        ) VALUES (
            :workspace_id, :policy_id, :version_number, :policy_name,
            :policy_description, :retention_mode, :retention_period_days,
            :retention_start_event, :basis_type, :basis_reference, :basis_description,
            :effective_from, :change_reason, :actor_user_id
        )
        RETURNING policy_version_id::text AS policy_version_id, policy_id::text AS policy_id,
                  version_number, policy_name, policy_description, retention_mode,
                  retention_period_days, retention_start_event, basis_type,
                  basis_reference, basis_description, status, effective_from,
                  change_reason, created_by_user_id, created_at
    """), {
        "workspace_id": int(workspace_id),
        "policy_id": UUID(policy_id),
        "version_number": int(version_number),
        "policy_name": definition["policy_name"],
        "policy_description": definition.get("policy_description"),
        "retention_mode": definition["retention_mode"],
        "retention_period_days": definition.get("retention_period_days"),
        "retention_start_event": definition["retention_start_event"],
        "basis_type": definition["basis_type"],
        "basis_reference": definition["basis_reference"],
        "basis_description": definition.get("basis_description"),
        "effective_from": definition.get("effective_from"),
        "change_reason": definition["change_reason"],
        "actor_user_id": int(actor_user_id),
    }).first()
    return _mapping(row) or {}


def create_retention_policy(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    payload: dict[str, Any],
) -> dict[str, Any]:
    code = str(payload["record_type_code"]).strip().upper()
    _validate_retention_start_event(code, str(payload["retention_start_event"]))
    exists = db.execute(text("""
        SELECT record_type_code, scope_kind,
               (effective_from <= STATEMENT_TIMESTAMP()
                AND (effective_until IS NULL OR STATEMENT_TIMESTAMP() < effective_until))
                   AS is_currently_effective
        FROM public.ttl_dg_record_catalogue_v2
        WHERE record_type_code = :record_type_code AND is_active IS TRUE
        FOR SHARE
    """), {"record_type_code": code}).mappings().first()
    if exists is None:
        raise DataGovernanceNotFound("The requested record type is not in the active governance catalogue.")
    if str(exists["scope_kind"]) != "WORKSPACE":
        raise DataGovernanceConflict(
            "This record family is governed at account or platform scope and cannot receive a workspace retention policy."
        )
    if not bool(exists["is_currently_effective"]):
        raise DataGovernanceConflict(
            "The record family is outside its effective catalogue window. A new workspace retention policy draft is not permitted."
        )

    try:
        header = db.execute(text("""
            INSERT INTO public.ttl_dg_retention_policies_v2 (
                workspace_id, policy_key, record_type_code, created_by_user_id
            ) VALUES (:workspace_id, :policy_key, :record_type_code, :actor_user_id)
            RETURNING policy_id::text AS policy_id, policy_key, record_type_code, created_at
        """), {
            "workspace_id": int(workspace_id),
            "policy_key": payload["policy_key"],
            "record_type_code": code,
            "actor_user_id": int(actor_user_id),
        }).first()
        if header is None:
            raise DataGovernanceConflict("Retention policy could not be created.")
        header_data = _mapping(header) or {}
        policy_id = header_data["policy_id"]
        definition = {key: payload.get(key) for key in (
            "policy_name", "policy_description", "retention_mode", "retention_period_days",
            "retention_start_event", "basis_type", "basis_reference", "basis_description",
            "effective_from", "change_reason",
        )}
        version = _insert_policy_version(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            policy_id=policy_id,
            version_number=1,
            definition=definition,
        )
        result = {**header_data, **version}
        _audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            event_type="workspace.settings.data_governance.retention_policy.created",
            entity_type="data_governance_retention_policy",
            entity_id=f"{workspace_id}:{policy_id}",
            old_state=None,
            new_state={"policy_key": payload["policy_key"], "record_type_code": code, **version},
            change_reason=payload["change_reason"],
        )
        db.commit()
        return {"workspace_id": int(workspace_id), **result}
    except IntegrityError as exc:
        db.rollback()
        raise DataGovernanceConflict("A retention policy with this key already exists or violates a registry constraint.") from exc
    except Exception:
        db.rollback()
        raise


def create_retention_policy_version(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    policy_id: str,
    expected_latest_version: int,
    payload: dict[str, Any],
) -> dict[str, Any]:
    try:
        header = db.execute(text("""
            SELECT policy_id::text AS policy_id, policy_key, record_type_code
            FROM public.ttl_dg_retention_policies_v2
            WHERE workspace_id = :workspace_id AND policy_id = :policy_id
        """), {"workspace_id": int(workspace_id), "policy_id": UUID(policy_id)}).first()
        if header is None:
            raise DataGovernanceNotFound("Retention policy was not found in this workspace.")
        header_data = _mapping(header) or {}
        _validate_retention_start_event(str(header_data["record_type_code"]), str(payload["retention_start_event"]))
        _lock_retention_record_family(
            db, workspace_id=workspace_id, record_type_code=str(header_data["record_type_code"])
        )
        catalogue_record = db.execute(text("""
            SELECT record_type_code, scope_kind,
                   (effective_from <= STATEMENT_TIMESTAMP()
                    AND (effective_until IS NULL OR STATEMENT_TIMESTAMP() < effective_until))
                       AS is_currently_effective
            FROM public.ttl_dg_record_catalogue_v2
            WHERE record_type_code = :record_type_code AND is_active IS TRUE
            FOR SHARE
        """), {"record_type_code": header_data["record_type_code"]}).mappings().first()
        if catalogue_record is None:
            raise DataGovernanceNotFound(
                "The record family's catalogue entry is not active. A successor retention draft cannot be created."
            )
        if str(catalogue_record["scope_kind"]) != "WORKSPACE":
            raise DataGovernanceConflict(
                "This record family is governed at account or platform scope and cannot receive a workspace retention policy."
            )
        if not bool(catalogue_record["is_currently_effective"]):
            raise DataGovernanceConflict(
                "The record family is outside its effective catalogue window. A successor workspace retention draft is not permitted."
            )
        latest = db.execute(text("""
            SELECT COALESCE(MAX(version_number), 0) AS latest_version
            FROM public.ttl_dg_retention_policy_versions_v2
            WHERE workspace_id = :workspace_id AND policy_id = :policy_id
        """), {"workspace_id": int(workspace_id), "policy_id": UUID(policy_id)}).first()
        latest_version = int(latest[0]) if latest else 0
        if latest_version != int(expected_latest_version):
            raise DataGovernanceConflict("Retention policy version changed; reload before creating a successor version.")
        if latest_version > 0:
            latest_lifecycle = db.execute(text("""
                SELECT s.submission_id, d.decision_code,
                       EXISTS (
                           SELECT 1 FROM public.ttl_dg_retention_policy_activation_events_v2 a
                           WHERE a.workspace_id=v.workspace_id AND a.policy_id=v.policy_id
                             AND a.policy_version_id=v.policy_version_id
                       ) AS latest_version_was_activated
                FROM public.ttl_dg_retention_policy_versions_v2 v
                LEFT JOIN public.ttl_dg_retention_policy_submissions_v2 s
                  ON s.workspace_id=v.workspace_id AND s.policy_id=v.policy_id
                 AND s.policy_version_id=v.policy_version_id
                LEFT JOIN public.ttl_dg_retention_policy_decisions_v2 d
                  ON d.workspace_id=s.workspace_id AND d.submission_id=s.submission_id
                WHERE v.workspace_id=:workspace_id AND v.policy_id=:policy_id
                  AND v.version_number=:latest_version
                FOR SHARE OF v
            """), {
                "workspace_id": int(workspace_id),
                "policy_id": UUID(policy_id),
                "latest_version": latest_version,
            }).mappings().first()
            if latest_lifecycle is not None and latest_lifecycle["submission_id"] is not None:
                decision_code = latest_lifecycle["decision_code"]
                latest_version_was_activated = bool(latest_lifecycle["latest_version_was_activated"])
                if decision_code is None:
                    raise DataGovernanceConflict(
                        "Resolve the pending independent review before creating a successor policy version."
                    )
                if str(decision_code) == "APPROVED" and not latest_version_was_activated:
                    raise DataGovernanceConflict(
                        "Activate the approved policy version before creating its successor."
                    )
        definition = {key: payload.get(key) for key in (
            "policy_name", "policy_description", "retention_mode", "retention_period_days",
            "retention_start_event", "basis_type", "basis_reference", "basis_description",
            "effective_from", "change_reason",
        )}
        version = _insert_policy_version(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            policy_id=str(UUID(policy_id)),
            version_number=latest_version + 1,
            definition=definition,
        )
        _audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            event_type="workspace.settings.data_governance.retention_policy.version_created",
            entity_type="data_governance_retention_policy",
            entity_id=f"{workspace_id}:{policy_id}",
            old_state={"latest_version": latest_version},
            new_state={"policy_key": header_data["policy_key"], **version},
            change_reason=payload["change_reason"],
        )
        db.commit()
        return {"workspace_id": int(workspace_id), **header_data, **version}
    except IntegrityError as exc:
        db.rollback()
        raise DataGovernanceConflict("Retention policy version conflicts with the current policy state.") from exc
    except Exception:
        db.rollback()
        raise

# DG-05 — immutable submission, independent decision and manual activation.
def submit_retention_policy_version(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    policy_id: str,
    policy_version_id: str,
    expected_latest_version: int,
    submission_reason: str,
) -> dict[str, Any]:
    """Submit one immutable latest draft. A version can be submitted only once."""
    try:
        policy_uuid = UUID(policy_id)
        version_uuid = UUID(policy_version_id)
        header = db.execute(text("""
            SELECT policy_id::text AS policy_id, policy_key, record_type_code
            FROM public.ttl_dg_retention_policies_v2
            WHERE workspace_id=:workspace_id AND policy_id=:policy_id
        """), {"workspace_id": int(workspace_id), "policy_id": policy_uuid}).mappings().first()
        if header is None:
            raise DataGovernanceNotFound("Retention policy was not found in this workspace.")
        _lock_retention_record_family(db, workspace_id=workspace_id, record_type_code=header["record_type_code"])
        _require_workspace_retention_catalogue(db, record_type_code=header["record_type_code"])

        version = db.execute(text("""
            SELECT policy_version_id::text AS policy_version_id, policy_id::text AS policy_id,
                   workspace_id, version_number, policy_name, policy_description,
                   retention_mode, retention_period_days, retention_start_event,
                   basis_type, basis_reference, basis_description, status,
                   effective_from, change_reason, created_by_user_id, created_at
            FROM public.ttl_dg_retention_policy_versions_v2
            WHERE workspace_id=:workspace_id AND policy_id=:policy_id
              AND policy_version_id=:policy_version_id
            FOR SHARE
        """), {
            "workspace_id": int(workspace_id), "policy_id": policy_uuid,
            "policy_version_id": version_uuid,
        }).mappings().first()
        if version is None:
            raise DataGovernanceNotFound("Retention policy version was not found in this workspace.")
        if int(actor_user_id) == int(version["created_by_user_id"]):
            raise DataGovernanceConflict(
                "The policy author cannot submit their own policy version; an independent submitter is required."
            )
        latest = db.execute(text("""
            SELECT COALESCE(MAX(version_number),0) AS latest_version
            FROM public.ttl_dg_retention_policy_versions_v2
            WHERE workspace_id=:workspace_id AND policy_id=:policy_id
        """), {"workspace_id": int(workspace_id), "policy_id": policy_uuid}).first()
        latest_version = int(latest[0]) if latest else 0
        if latest_version != int(expected_latest_version) or int(version["version_number"]) != latest_version:
            raise DataGovernanceConflict("Only the latest draft version may be submitted. Reload the policy and create a new successor if it changed.")
        if str(version["status"]) != "DRAFT":
            raise DataGovernanceConflict("Only an immutable DRAFT version can be submitted.")
        existing = db.execute(text("""
            SELECT submission_id::text AS submission_id
            FROM public.ttl_dg_retention_policy_submissions_v2
            WHERE workspace_id=:workspace_id AND policy_id=:policy_id AND policy_version_id=:policy_version_id
        """), {"workspace_id": int(workspace_id), "policy_id": policy_uuid, "policy_version_id": version_uuid}).first()
        if existing is not None:
            raise DataGovernanceConflict("This immutable policy version has already been submitted.")

        snapshot = {
            "workspace_id": int(workspace_id),
            "policy_id": str(policy_uuid),
            "policy_key": str(header["policy_key"]),
            "record_type_code": str(header["record_type_code"]),
            **{key: version[key] for key in (
                "policy_version_id", "version_number", "policy_name", "policy_description",
                "retention_mode", "retention_period_days", "retention_start_event",
                "basis_type", "basis_reference", "basis_description", "effective_from",
                "change_reason", "created_by_user_id", "created_at",
            )},
        }
        canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), default=str)
        snapshot_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        row = db.execute(text("""
            INSERT INTO public.ttl_dg_retention_policy_submissions_v2 (
                workspace_id, policy_id, policy_version_id, version_number,
                policy_author_user_id, submitted_by_user_id, submission_reason, submission_sha256
            ) VALUES (
                :workspace_id, :policy_id, :policy_version_id, :version_number,
                :policy_author_user_id, :submitted_by_user_id, :submission_reason, :submission_sha256
            )
            RETURNING submission_id::text AS submission_id, workspace_id, policy_id::text AS policy_id,
                      policy_version_id::text AS policy_version_id, version_number,
                      policy_author_user_id, submitted_by_user_id, submission_reason,
                      submission_sha256, submitted_at
        """), {
            "workspace_id": int(workspace_id), "policy_id": policy_uuid,
            "policy_version_id": version_uuid, "version_number": int(version["version_number"]),
            "policy_author_user_id": int(version["created_by_user_id"]),
            "submitted_by_user_id": int(actor_user_id),
            "submission_reason": str(submission_reason).strip(),
            "submission_sha256": snapshot_hash,
        }).mappings().first()
        result = _mapping(row) or {}
        _audit(
            db, workspace_id=workspace_id, actor_user_id=actor_user_id,
            event_type="workspace.settings.data_governance.retention_policy.submitted",
            entity_type="data_governance_retention_submission",
            entity_id=f"{workspace_id}:{result.get('submission_id')}",
            old_state=None,
            new_state={"policy_id": str(policy_uuid), "policy_version_id": str(version_uuid),
                       "version_number": int(version["version_number"]), "submission_sha256": snapshot_hash},
            change_reason=str(submission_reason).strip(),
        )
        db.commit()
        return {**result, "policy_key": header["policy_key"], "record_type_code": header["record_type_code"]}
    except IntegrityError as exc:
        db.rollback()
        raise DataGovernanceConflict("The policy version was submitted concurrently or violates a governance constraint.") from exc
    except Exception:
        db.rollback()
        raise


def decide_retention_policy_submission(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    submission_id: str,
    decision_code: str,
    decision_reason: str,
) -> dict[str, Any]:
    """Record one independent, immutable decision for a submitted version."""
    try:
        submission_uuid = UUID(submission_id)
        submission_ref = db.execute(text("""
            SELECT s.policy_id::text AS policy_id, p.record_type_code
            FROM public.ttl_dg_retention_policy_submissions_v2 s
            JOIN public.ttl_dg_retention_policies_v2 p
              ON p.workspace_id=s.workspace_id AND p.policy_id=s.policy_id
            WHERE s.workspace_id=:workspace_id AND s.submission_id=:submission_id
        """), {"workspace_id": int(workspace_id), "submission_id": submission_uuid}).mappings().first()
        if submission_ref is None:
            raise DataGovernanceNotFound("Retention policy submission was not found in this workspace.")
        _lock_retention_record_family(db, workspace_id=workspace_id, record_type_code=submission_ref["record_type_code"])
        row = db.execute(text("""
            SELECT s.submission_id::text AS submission_id, s.policy_id::text AS policy_id,
                   s.policy_version_id::text AS policy_version_id, s.version_number,
                   s.policy_author_user_id, s.submitted_by_user_id,
                   p.policy_key, p.record_type_code, v.status AS version_status
            FROM public.ttl_dg_retention_policy_submissions_v2 s
            JOIN public.ttl_dg_retention_policies_v2 p
              ON p.workspace_id=s.workspace_id AND p.policy_id=s.policy_id
            JOIN public.ttl_dg_retention_policy_versions_v2 v
              ON v.workspace_id=s.workspace_id AND v.policy_id=s.policy_id
             AND v.policy_version_id=s.policy_version_id AND v.version_number=s.version_number
            WHERE s.workspace_id=:workspace_id AND s.submission_id=:submission_id
            FOR SHARE OF s, v
        """), {"workspace_id": int(workspace_id), "submission_id": submission_uuid}).mappings().first()
        if row is None:
            raise DataGovernanceNotFound("Retention policy submission could not be resolved.")
        _require_workspace_retention_catalogue(db, record_type_code=row["record_type_code"])
        if int(actor_user_id) in {int(row["policy_author_user_id"]), int(row["submitted_by_user_id"])}:
            raise DataGovernanceConflict("Independent review is required: the policy author and submitter cannot decide their own submission.")
        latest = db.execute(text("""
            SELECT COALESCE(MAX(version_number),0) FROM public.ttl_dg_retention_policy_versions_v2
            WHERE workspace_id=:workspace_id AND policy_id=:policy_id
        """), {"workspace_id": int(workspace_id), "policy_id": UUID(row["policy_id"])}).scalar()
        if int(latest or 0) != int(row["version_number"]):
            raise DataGovernanceConflict("This submission is stale because a successor draft exists. Review the latest version instead.")
        existing = db.execute(text("""
            SELECT decision_id FROM public.ttl_dg_retention_policy_decisions_v2
            WHERE workspace_id=:workspace_id AND submission_id=:submission_id
        """), {"workspace_id": int(workspace_id), "submission_id": submission_uuid}).first()
        if existing is not None:
            raise DataGovernanceConflict("A final decision has already been recorded for this submission.")
        code = str(decision_code).strip().upper()
        if code not in {"APPROVED", "REJECTED", "CHANGES_REQUESTED"}:
            raise ValueError("Unsupported retention policy decision.")
        decision = db.execute(text("""
            INSERT INTO public.ttl_dg_retention_policy_decisions_v2 (
                workspace_id, policy_id, submission_id, policy_author_user_id,
                submitted_by_user_id, decided_by_user_id, decision_code, decision_reason
            ) VALUES (
                :workspace_id, :policy_id, :submission_id, :policy_author_user_id,
                :submitted_by_user_id, :decided_by_user_id, :decision_code, :decision_reason
            )
            RETURNING decision_id::text AS decision_id, workspace_id, policy_id::text AS policy_id,
                      submission_id::text AS submission_id, policy_author_user_id,
                      submitted_by_user_id, decided_by_user_id, decision_code, decision_reason, decided_at
        """), {
            "workspace_id": int(workspace_id), "policy_id": UUID(row["policy_id"]),
            "submission_id": submission_uuid, "policy_author_user_id": int(row["policy_author_user_id"]),
            "submitted_by_user_id": int(row["submitted_by_user_id"]),
            "decided_by_user_id": int(actor_user_id), "decision_code": code,
            "decision_reason": str(decision_reason).strip(),
        }).mappings().first()
        result = _mapping(decision) or {}
        _audit(
            db, workspace_id=workspace_id, actor_user_id=actor_user_id,
            event_type=f"workspace.settings.data_governance.retention_policy.{code.lower()}",
            entity_type="data_governance_retention_decision",
            entity_id=f"{workspace_id}:{result.get('decision_id')}",
            old_state={"submission_id": str(submission_uuid)},
            new_state=result,
            change_reason=str(decision_reason).strip(),
        )
        db.commit()
        return {**result, "policy_key": row["policy_key"], "record_type_code": row["record_type_code"],
                "version_number": int(row["version_number"])}
    except IntegrityError as exc:
        db.rollback()
        raise DataGovernanceConflict("A decision already exists or violates the independent-review constraints.") from exc
    except Exception:
        db.rollback()
        raise


def activate_retention_policy_version(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    policy_id: str,
    policy_version_id: str,
    activation_reason: str,
) -> dict[str, Any]:
    """Manually activate an approved latest version; never evaluates or disposes records."""
    try:
        policy_uuid = UUID(policy_id)
        version_uuid = UUID(policy_version_id)
        header = db.execute(text("""
            SELECT policy_key, record_type_code FROM public.ttl_dg_retention_policies_v2
            WHERE workspace_id=:workspace_id AND policy_id=:policy_id
        """), {"workspace_id": int(workspace_id), "policy_id": policy_uuid}).mappings().first()
        if header is None:
            raise DataGovernanceNotFound("Retention policy was not found in this workspace.")
        _lock_retention_record_family(db, workspace_id=workspace_id, record_type_code=header["record_type_code"])
        _require_workspace_retention_catalogue(db, record_type_code=header["record_type_code"])
        row = db.execute(text("""
            SELECT s.submission_id::text AS submission_id, s.policy_version_id::text AS policy_version_id,
                   s.version_number, s.policy_author_user_id, s.submitted_by_user_id,
                   d.decision_id::text AS decision_id, d.decision_code, d.decided_by_user_id,
                   v.effective_from, p.record_type_code
            FROM public.ttl_dg_retention_policy_submissions_v2 s
            JOIN public.ttl_dg_retention_policy_decisions_v2 d
              ON d.workspace_id=s.workspace_id AND d.policy_id=s.policy_id AND d.submission_id=s.submission_id
            JOIN public.ttl_dg_retention_policy_versions_v2 v
              ON v.workspace_id=s.workspace_id AND v.policy_id=s.policy_id
             AND v.policy_version_id=s.policy_version_id AND v.version_number=s.version_number
            JOIN public.ttl_dg_retention_policies_v2 p
              ON p.workspace_id=s.workspace_id AND p.policy_id=s.policy_id
            WHERE s.workspace_id=:workspace_id AND s.policy_id=:policy_id
              AND s.policy_version_id=:policy_version_id
            FOR SHARE OF s, d, v
        """), {"workspace_id": int(workspace_id), "policy_id": policy_uuid,
                "policy_version_id": version_uuid}).mappings().first()
        if row is None:
            raise DataGovernanceConflict("The requested policy version has not been submitted and independently decided.")
        if str(row["decision_code"]) != "APPROVED":
            raise DataGovernanceConflict("Only an independently approved submission can be activated.")
        latest = db.execute(text("""
            SELECT COALESCE(MAX(version_number),0) FROM public.ttl_dg_retention_policy_versions_v2
            WHERE workspace_id=:workspace_id AND policy_id=:policy_id
        """), {"workspace_id": int(workspace_id), "policy_id": policy_uuid}).scalar()
        if int(latest or 0) != int(row["version_number"]):
            raise DataGovernanceConflict("Only the latest approved policy version can be activated.")
        if row["effective_from"] is not None:
            is_effective = db.execute(text("SELECT :effective_from <= statement_timestamp()"),
                                      {"effective_from": row["effective_from"]}).scalar()
            if not bool(is_effective):
                raise DataGovernanceConflict("The policy effective-from instant is in the future; activation is not permitted yet.")
        if int(actor_user_id) in {
            int(row["policy_author_user_id"]),
            int(row["submitted_by_user_id"]),
            int(row["decided_by_user_id"]),
        }:
            raise DataGovernanceConflict(
                "The activator must be distinct from the policy author, submitter and independent reviewer."
            )
        current = db.execute(text("""
            SELECT policy_id::text AS policy_id, activation_event_id::text AS activation_event_id,
                   policy_version_id::text AS policy_version_id, version_number
            FROM public.ttl_dg_retention_policy_current_v2
            WHERE workspace_id=:workspace_id AND record_type_code=:record_type_code
        """), {"workspace_id": int(workspace_id), "record_type_code": row["record_type_code"]}).mappings().first()
        if current is not None and str(current["policy_version_id"]) == str(version_uuid):
            raise DataGovernanceConflict("This exact policy version is already active.")

        event = db.execute(text("""
            INSERT INTO public.ttl_dg_retention_policy_activation_events_v2 (
                workspace_id, policy_id, record_type_code, submission_id, decision_id, decision_code,
                policy_version_id, version_number, policy_author_user_id, submitted_by_user_id,
                decided_by_user_id, activated_by_user_id, supersedes_policy_id,
                supersedes_activation_event_id, activation_reason
            ) VALUES (
                :workspace_id, :policy_id, :record_type_code, :submission_id, :decision_id, 'APPROVED',
                :policy_version_id, :version_number, :policy_author_user_id, :submitted_by_user_id,
                :decided_by_user_id, :activated_by_user_id, :supersedes_policy_id,
                :supersedes_activation_event_id, :activation_reason
            )
            RETURNING activation_event_id::text AS activation_event_id, workspace_id,
                      policy_id::text AS policy_id, record_type_code, submission_id::text AS submission_id,
                      decision_id::text AS decision_id, policy_version_id::text AS policy_version_id,
                      version_number, activated_by_user_id, supersedes_policy_id::text AS supersedes_policy_id,
                      supersedes_activation_event_id::text AS supersedes_activation_event_id,
                      activation_reason, activated_at
        """), {
            "workspace_id": int(workspace_id), "policy_id": policy_uuid,
            "record_type_code": row["record_type_code"], "submission_id": UUID(row["submission_id"]),
            "decision_id": UUID(row["decision_id"]), "policy_version_id": version_uuid,
            "version_number": int(row["version_number"]),
            "policy_author_user_id": int(row["policy_author_user_id"]),
            "submitted_by_user_id": int(row["submitted_by_user_id"]),
            "decided_by_user_id": int(row["decided_by_user_id"]),
            "activated_by_user_id": int(actor_user_id),
            "supersedes_policy_id": UUID(current["policy_id"]) if current else None,
            "supersedes_activation_event_id": UUID(current["activation_event_id"]) if current else None,
            "activation_reason": str(activation_reason).strip(),
        }).mappings().first()
        event_data = _mapping(event) or {}
        current_row = db.execute(text("""
            INSERT INTO public.ttl_dg_retention_policy_current_v2 (
                workspace_id, record_type_code, policy_id, activation_event_id,
                policy_version_id, version_number, activated_by_user_id, activated_at
            ) VALUES (
                :workspace_id, :record_type_code, :policy_id, :activation_event_id,
                :policy_version_id, :version_number, :activated_by_user_id, :activated_at
            )
            ON CONFLICT (workspace_id, record_type_code) DO UPDATE SET
                policy_id=EXCLUDED.policy_id,
                activation_event_id=EXCLUDED.activation_event_id,
                policy_version_id=EXCLUDED.policy_version_id,
                version_number=EXCLUDED.version_number,
                activated_by_user_id=EXCLUDED.activated_by_user_id,
                activated_at=EXCLUDED.activated_at,
                updated_at=now()
            RETURNING workspace_id, record_type_code, policy_id::text AS policy_id,
                      activation_event_id::text AS activation_event_id,
                      policy_version_id::text AS policy_version_id, version_number,
                      activated_by_user_id, activated_at, updated_at
        """), {
            "workspace_id": int(workspace_id), "record_type_code": row["record_type_code"],
            "policy_id": policy_uuid, "activation_event_id": UUID(event_data["activation_event_id"]),
            "policy_version_id": version_uuid, "version_number": int(row["version_number"]),
            "activated_by_user_id": int(actor_user_id), "activated_at": event_data["activated_at"],
        }).mappings().first()
        _audit(
            db, workspace_id=workspace_id, actor_user_id=actor_user_id,
            event_type="workspace.settings.data_governance.retention_policy.activated",
            entity_type="data_governance_retention_policy",
            entity_id=f"{workspace_id}:{policy_uuid}",
            old_state=dict(current) if current else None,
            new_state={**event_data, "current_projection": _mapping(current_row)},
            change_reason=str(activation_reason).strip(),
        )
        db.commit()
        return {**event_data, "policy_key": header["policy_key"], "current": _mapping(current_row)}
    except IntegrityError as exc:
        db.rollback()
        raise DataGovernanceConflict("The policy activation conflicts with the current active record-family policy.") from exc
    except Exception:
        db.rollback()
        raise

