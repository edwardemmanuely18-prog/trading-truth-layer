"""Read-time Data Governance context for authorized IIS case responses.

This module resolves only the metadata contract for INVESTIGATION_CASE. It does
not read or serialize IIS business records, change RLS context, perform access,
export, retention, archival, legal-hold or disclosure decisions, or use
catalogue defaults.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .record_path import resolve_workspace_record_path

INVESTIGATION_CASE_RECORD_TYPE = "INVESTIGATION_CASE"

_POSTGRESQL_RLS_SCOPE_SQL = text(
    """
    SELECT
        NULLIF(current_setting('ttl.user_id', true), '') AS user_id,
        NULLIF(current_setting('ttl.workspace_id', true), '') AS workspace_id
    """
)

_CASE_CONTEXT_FIELDS = frozenset(
    {
        "schema_version",
        "workspace_id",
        "record_type_code",
        "catalogue_status",
        "classification_status",
        "classification_level",
        "sensitivity_level",
        "assignment_version",
        "source_mapping_status",
        "source_mapping_binding_status",
        "record_path_status",
        "activation_enabled",
        "catalogue_default_used",
        "context_semantics",
    }
)

_CATALOGUE_STATES = frozenset(
    {
        "ACTIVE_AND_EFFECTIVE",
        "INACTIVE",
        "OUTSIDE_EFFECTIVE_WINDOW",
        "NOT_FOUND",
        "NOT_WORKSPACE_SCOPED",
    }
)
_CLASSIFICATION_STATES = frozenset(
    {"CLASSIFIED", "UNCLASSIFIED", "NOT_APPLICABLE"}
)


def _positive_workspace_id(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("workspace_id must be a positive integer")
    return value


def _bounded_string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 96:
        raise RuntimeError(f"DG_INVESTIGATION_CASE_{field.upper()}_INVALID")
    return value.strip()


def _validate_resolved_context(
    resolved: Mapping[str, Any], *, workspace_id: int
) -> dict[str, Any]:
    resolved_workspace_id = resolved.get("workspace_id")
    if (
        isinstance(resolved_workspace_id, bool)
        or not isinstance(resolved_workspace_id, int)
        or resolved_workspace_id != workspace_id
    ):
        raise RuntimeError("DG_INVESTIGATION_CASE_WORKSPACE_MISMATCH")
    if (
        str(resolved.get("record_type_code") or "").strip().upper()
        != INVESTIGATION_CASE_RECORD_TYPE
    ):
        raise RuntimeError("DG_INVESTIGATION_CASE_RECORD_TYPE_MISMATCH")
    if resolved.get("schema_version") != "1.0":
        raise RuntimeError("DG_INVESTIGATION_CASE_SCHEMA_VERSION_UNSUPPORTED")

    catalogue_status = resolved.get("catalogue_status")
    if catalogue_status not in _CATALOGUE_STATES:
        raise RuntimeError("DG_INVESTIGATION_CASE_CATALOGUE_STATE_INVALID")
    classification_status = resolved.get("classification_status")
    if classification_status not in _CLASSIFICATION_STATES:
        raise RuntimeError("DG_INVESTIGATION_CASE_CLASSIFICATION_STATE_INVALID")

    if resolved.get("catalogue_default_used") is not False:
        raise RuntimeError("DG_CATALOGUE_DEFAULT_FALLBACK_FORBIDDEN")
    if resolved.get("activation_enabled") is not False:
        raise RuntimeError("DG_ADAPTER_ACTIVATION_FORBIDDEN")

    classification_level = resolved.get("classification_level")
    sensitivity_level = resolved.get("sensitivity_level")
    assignment_version = resolved.get("assignment_version")

    if catalogue_status == "ACTIVE_AND_EFFECTIVE":
        if classification_status not in {"CLASSIFIED", "UNCLASSIFIED"}:
            raise RuntimeError("DG_INVESTIGATION_CASE_ACTIVE_STATE_CONFLICT")
    elif classification_status != "NOT_APPLICABLE":
        raise RuntimeError("DG_INVESTIGATION_CASE_NOT_APPLICABLE_STATE_CONFLICT")

    if classification_status == "CLASSIFIED":
        _bounded_string(classification_level, "classification_level")
        _bounded_string(sensitivity_level, "sensitivity_level")
        if (
            isinstance(assignment_version, bool)
            or not isinstance(assignment_version, int)
            or assignment_version <= 0
        ):
            raise RuntimeError("DG_INVESTIGATION_CASE_ASSIGNMENT_VERSION_INVALID")
    elif any(
        value is not None
        for value in (classification_level, sensitivity_level, assignment_version)
    ):
        raise RuntimeError("DG_INVESTIGATION_CASE_UNCLASSIFIED_MUST_NOT_USE_DEFAULTS")

    # Construct an explicit allowlist. Never forward arbitrary resolver fields,
    # source relation metadata, business identifiers or payloads.
    result = {
        "schema_version": "1.0",
        "workspace_id": workspace_id,
        "record_type_code": INVESTIGATION_CASE_RECORD_TYPE,
        "catalogue_status": catalogue_status,
        "classification_status": classification_status,
        "classification_level": classification_level,
        "sensitivity_level": sensitivity_level,
        "assignment_version": assignment_version,
        "source_mapping_status": _bounded_string(
            resolved.get("source_mapping_status"), "source_mapping_status"
        ),
        "source_mapping_binding_status": _bounded_string(
            resolved.get("source_mapping_binding_status"),
            "source_mapping_binding_status",
        ),
        "record_path_status": _bounded_string(
            resolved.get("record_path_status"), "record_path_status"
        ),
        "activation_enabled": False,
        "catalogue_default_used": False,
        "context_semantics": "CASE_READ_TIME_METADATA_ONLY",
    }
    if set(result) != _CASE_CONTEXT_FIELDS:  # defensive schema guard
        raise RuntimeError("DG_INVESTIGATION_CASE_CONTEXT_FIELD_SET_INVALID")
    return result


def resolve_investigation_case_context(
    db: Session,
    *,
    workspace_id: int,
    resolver: Callable[..., Mapping[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Resolve one exact workspace's INVESTIGATION_CASE metadata on ``db``.

    The caller must have completed the existing IIS case-access check first.
    PostgreSQL requires the verified user/workspace RLS GUCs to be present on
    this same active Session transaction. This helper only reads that context;
    it never establishes, repairs, merges or changes authorization context.

    Non-PostgreSQL test databases may omit the DG schema and return ``None``.
    """
    exact_workspace_id = _positive_workspace_id(workspace_id)
    dialect_name = db.get_bind().dialect.name
    selected_resolver = resolver
    if selected_resolver is None:
        if dialect_name != "postgresql":
            return None
        selected_resolver = resolve_workspace_record_path

    if dialect_name == "postgresql":
        scope = db.execute(_POSTGRESQL_RLS_SCOPE_SQL).mappings().first()
        if scope is None:
            raise RuntimeError("DG_VERIFIED_WORKSPACE_RLS_CONTEXT_REQUIRED")
        user_id = str(scope.get("user_id") or "").strip()
        context_workspace_id = str(scope.get("workspace_id") or "").strip()
        if not user_id.isdigit() or int(user_id) <= 0:
            raise RuntimeError("DG_VERIFIED_WORKSPACE_RLS_USER_CONTEXT_REQUIRED")
        if context_workspace_id != str(exact_workspace_id):
            raise RuntimeError("DG_VERIFIED_WORKSPACE_RLS_CONTEXT_MISMATCH")

    resolved = selected_resolver(
        db,
        workspace_id=exact_workspace_id,
        record_type_code=INVESTIGATION_CASE_RECORD_TYPE,
    )
    if not isinstance(resolved, Mapping):
        raise TypeError("DG record-path resolver must return a mapping")
    return _validate_resolved_context(resolved, workspace_id=exact_workspace_id)


__all__ = [
    "INVESTIGATION_CASE_RECORD_TYPE",
    "resolve_investigation_case_context",
]
