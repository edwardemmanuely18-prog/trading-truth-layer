"""Workspace-scoped Data Governance record-path resolution (DG-02A).

This module resolves classification assignment state and the static metadata
adapter binding for one known catalogue code. It does not read business/source
records, construct relation names, infer policy from catalogue defaults, or
make access/export/disclosure decisions.

The caller must already have established V2 authorization, membership and
workspace RLS context. All SQL identifiers are static and all workspace/code
values are bound parameters.
"""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.data_governance_v2.adapter_registry import (
    get_adapter_contract_metadata,
)


_RECORD_TYPE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")

# Static SQL only. Assignment lookup is constrained by both the exact
# authorized workspace and the record code. The catalogue's scope is checked
# independently; the assignment table's CHECK/FK remains authoritative.
_RESOLVE_RECORD_PATH_SQL = text(
    """
    SELECT
        c.record_type_code,
        c.source_adapter_key,
        c.source_entity_kind,
        c.scope_kind,
        c.adapter_contract_version,
        c.is_active,
        (
            c.effective_from <= STATEMENT_TIMESTAMP()
            AND (
                c.effective_until IS NULL
                OR STATEMENT_TIMESTAMP() < c.effective_until
            )
        ) AS is_currently_effective,
        a.classification_level,
        a.sensitivity_level,
        a.assignment_version
    FROM public.ttl_dg_record_catalogue_v2 AS c
    LEFT JOIN public.ttl_dg_classification_assignments_v2 AS a
      ON a.workspace_id = :workspace_id
     AND a.record_type_code = c.record_type_code
     AND a.scope_kind = 'WORKSPACE'
    WHERE c.record_type_code = :record_type_code
    ORDER BY
        CASE WHEN c.scope_kind = 'WORKSPACE' THEN 0 ELSE 1 END,
        c.scope_kind
    LIMIT 1
    """
)


def _validate_workspace_id(workspace_id: int) -> int:
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int):
        raise TypeError("workspace_id must be an integer")
    if workspace_id <= 0:
        raise ValueError("workspace_id must be a positive integer")
    return workspace_id


def _validate_record_type_code(record_type_code: str) -> str:
    if not isinstance(record_type_code, str):
        raise TypeError("record_type_code must be a string")
    code = record_type_code.strip().upper()
    if not _RECORD_TYPE_CODE.fullmatch(code):
        raise ValueError("record_type_code is not a valid platform catalogue code")
    return code


def resolve_workspace_record_path(
    db: Session,
    *,
    workspace_id: int,
    record_type_code: str,
) -> dict[str, Any]:
    """Return metadata-only classification and adapter-binding state.

    No commit, flush, write, fallback assignment or default classification is
    performed. SQL/database errors propagate to the caller; an unknown
    catalogue code returns a structured NOT_FOUND state.
    """
    exact_workspace_id = _validate_workspace_id(workspace_id)
    code = _validate_record_type_code(record_type_code)

    row = (
        db.execute(
            _RESOLVE_RECORD_PATH_SQL,
            {
                "workspace_id": exact_workspace_id,
                "record_type_code": code,
            },
        )
        .mappings()
        .first()
    )

    if row is None:
        return {
            "schema_version": "1.0",
            "workspace_id": exact_workspace_id,
            "record_type_code": code,
            "catalogue_status": "NOT_FOUND",
            "classification_status": "NOT_APPLICABLE",
            "classification_level": None,
            "sensitivity_level": None,
            "assignment_version": None,
            "source_mapping_status": "DEFERRED",
            "source_mapping_binding_status": "UNREGISTERED",
            "record_path_status": "NOT_FOUND",
            "activation_enabled": False,
            "catalogue_default_used": False,
        }

    scope_kind = str(row["scope_kind"] or "").strip().upper()
    mapping = get_adapter_contract_metadata(
        record_type_code=code,
        source_adapter_key=str(row["source_adapter_key"] or ""),
        source_entity_kind=str(row["source_entity_kind"] or ""),
        scope_kind=scope_kind,
        adapter_contract_version=str(row["adapter_contract_version"] or ""),
    )

    # The resolver never treats a non-workspace catalogue entry as assignable,
    # even if a malformed/future DB row were somehow returned by the query.
    if scope_kind != "WORKSPACE":
        catalogue_status = "NOT_WORKSPACE_SCOPED"
        classification_status = "NOT_APPLICABLE"
        path_status = "NOT_WORKSPACE_SCOPED"
        classification_level = None
        sensitivity_level = None
        assignment_version = None
    elif not bool(row["is_active"]):
        catalogue_status = "INACTIVE"
        classification_status = "NOT_APPLICABLE"
        path_status = "CATALOGUE_INACTIVE"
        classification_level = None
        sensitivity_level = None
        assignment_version = None
    elif not bool(row["is_currently_effective"]):
        catalogue_status = "OUTSIDE_EFFECTIVE_WINDOW"
        classification_status = "NOT_APPLICABLE"
        path_status = "CATALOGUE_OUTSIDE_EFFECTIVE_WINDOW"
        classification_level = None
        sensitivity_level = None
        assignment_version = None
    else:
        catalogue_status = "ACTIVE_AND_EFFECTIVE"
        assignment_version = row["assignment_version"]
        classification_level = row["classification_level"]
        sensitivity_level = row["sensitivity_level"]

        if assignment_version is None:
            classification_status = "UNCLASSIFIED"
            path_status = "CLASSIFICATION_REQUIRED"
        else:
            classification_status = "CLASSIFIED"
            mapping_status = str(mapping.get("mapping_status") or "DEFERRED")
            binding_status = str(mapping.get("binding_status") or "UNREGISTERED")
            if binding_status != "MATCH":
                path_status = "SOURCE_MAPPING_UNRESOLVED"
            elif mapping_status == "DEFERRED":
                path_status = "SOURCE_MAPPING_DEFERRED"
            elif mapping_status == "PARTIAL_METADATA_ONLY":
                path_status = "PARTIAL_MAPPING_METADATA_ONLY"
            else:
                path_status = "READY_METADATA_ONLY"

    # Do not expose source relation names, raw projections, exclusions, actor
    # identifiers, rationale, legal basis, catalogue defaults or business data.
    return {
        "schema_version": "1.0",
        "workspace_id": exact_workspace_id,
        "record_type_code": code,
        "catalogue_status": catalogue_status,
        "classification_status": classification_status,
        "classification_level": classification_level,
        "sensitivity_level": sensitivity_level,
        "assignment_version": assignment_version,
        "source_mapping_status": str(mapping.get("mapping_status") or "DEFERRED"),
        "source_mapping_binding_status": str(
            mapping.get("binding_status") or "UNREGISTERED"
        ),
        "record_path_status": path_status,
        "activation_enabled": False,
        "catalogue_default_used": False,
    }
