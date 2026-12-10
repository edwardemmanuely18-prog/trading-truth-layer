"""Registration-time Data Governance context for canonical UEA Registry writes.

This module uses the existing read-only DG record-path resolver. It does not
perform authorization, source-record reads, policy decisions, default
assignments, data redaction, or feature activation.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .record_path import resolve_workspace_record_path

REGISTERED_EVIDENCE_RECORD_TYPE = "REGISTERED_EVIDENCE"
REGISTRATION_CONTEXT_METADATA_KEY = "__ttl_data_governance_v2"

# Explicit projection: never persist arbitrary resolver output.
_POSTGRESQL_RLS_SCOPE_SQL = text(
    """
    SELECT
        NULLIF(current_setting('ttl.user_id', true), '') AS user_id,
        NULLIF(current_setting('ttl.workspace_id', true), '') AS workspace_id
    """
)

_SNAPSHOT_FIELDS = (
    "schema_version",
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
)
_REGISTRATION_CONTEXT_FIELDS = frozenset(
    (*_SNAPSHOT_FIELDS, "workspace_id", "context_semantics")
)


def _positive_workspace_id(value: Any) -> int:
    if isinstance(value, bool):
        raise TypeError("workspace_id must be a positive integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise TypeError("workspace_id must be a positive integer") from exc
    if parsed <= 0 or str(parsed) != str(value).strip():
        raise ValueError("workspace_id must be a canonical positive integer")
    return parsed


def resolve_registered_evidence_context(
    db: Session,
    *,
    workspace_id: int,
    resolver: Callable[..., Mapping[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Resolve one workspace's REGISTERED_EVIDENCE assignment on ``db``.

    PostgreSQL is the production target and owns the DG catalogue/assignment
    schema. Non-PostgreSQL test databases may omit those platform tables; in
    that case the default resolver is not invoked. Tests can inject a resolver
    to exercise the complete persistence integration without schema mutation.

    The assignment lookup is deliberately non-blocking for UNCLASSIFIED
    workspaces: no catalogue default is substituted and no acquisition is
    rejected merely because a classification has not yet been assigned.
    Database/query failures on PostgreSQL propagate and roll back the owning
    registry write, preventing silent bypass of the governed writer boundary.
    """
    exact_workspace_id = _positive_workspace_id(workspace_id)
    selected_resolver = resolver
    dialect_name = db.get_bind().dialect.name

    if selected_resolver is None:
        # Do not convert a session/bind failure into an apparent non-PostgreSQL
        # test environment. An unbound or broken production Session must fail
        # the Registry write rather than silently omit its DG context.
        if dialect_name != "postgresql":
            return None
        selected_resolver = resolve_workspace_record_path

    if dialect_name == "postgresql":
        # Verify the effective transaction-local RLS scope, not merely a
        # successful catalogue query. Without this check an absent workspace
        # context could make an existing assignment invisible and look like
        # UNCLASSIFIED. This only reads GUCs set by the existing RLS bridge; it
        # never establishes or alters authorization context.
        rls_scope = db.execute(_POSTGRESQL_RLS_SCOPE_SQL).mappings().first()
        if rls_scope is None:
            raise RuntimeError("DG_VERIFIED_WORKSPACE_RLS_CONTEXT_REQUIRED")
        rls_user_id = str(rls_scope.get("user_id") or "").strip()
        rls_workspace_id = str(rls_scope.get("workspace_id") or "").strip()
        if not rls_user_id.isdigit() or int(rls_user_id) <= 0:
            raise RuntimeError("DG_VERIFIED_WORKSPACE_RLS_USER_CONTEXT_REQUIRED")
        if rls_workspace_id != str(exact_workspace_id):
            raise RuntimeError("DG_VERIFIED_WORKSPACE_RLS_CONTEXT_MISMATCH")

    resolved = selected_resolver(
        db,
        workspace_id=exact_workspace_id,
        record_type_code=REGISTERED_EVIDENCE_RECORD_TYPE,
    )
    if not isinstance(resolved, Mapping):
        raise TypeError("DG record-path resolver must return a mapping")

    if resolved.get("workspace_id") != exact_workspace_id:
        raise RuntimeError("DG_REGISTERED_EVIDENCE_WORKSPACE_MISMATCH")
    if str(resolved.get("record_type_code") or "").strip().upper() != REGISTERED_EVIDENCE_RECORD_TYPE:
        raise RuntimeError("DG_REGISTERED_EVIDENCE_RECORD_TYPE_MISMATCH")
    if resolved.get("catalogue_status") not in {
        "ACTIVE_AND_EFFECTIVE",
        "INACTIVE",
        "OUTSIDE_EFFECTIVE_WINDOW",
    }:
        raise RuntimeError("DG_REGISTERED_EVIDENCE_CATALOGUE_STATE_INVALID")
    if resolved.get("catalogue_default_used") is not False:
        raise RuntimeError("DG_CATALOGUE_DEFAULT_FALLBACK_FORBIDDEN")
    if resolved.get("activation_enabled") is not False:
        raise RuntimeError("DG_ADAPTER_ACTIVATION_FORBIDDEN")

    classification_status = str(resolved.get("classification_status") or "")
    if classification_status not in {"CLASSIFIED", "UNCLASSIFIED", "NOT_APPLICABLE"}:
        raise RuntimeError("DG_REGISTERED_EVIDENCE_CLASSIFICATION_STATE_INVALID")

    classification_level = resolved.get("classification_level")
    sensitivity_level = resolved.get("sensitivity_level")
    assignment_version = resolved.get("assignment_version")

    if classification_status == "CLASSIFIED":
        if not isinstance(classification_level, str) or not classification_level.strip():
            raise RuntimeError("DG_REGISTERED_EVIDENCE_CLASSIFICATION_LEVEL_MISSING")
        if not isinstance(sensitivity_level, str) or not sensitivity_level.strip():
            raise RuntimeError("DG_REGISTERED_EVIDENCE_SENSITIVITY_LEVEL_MISSING")
        if isinstance(assignment_version, bool) or not isinstance(assignment_version, int) or assignment_version <= 0:
            raise RuntimeError("DG_REGISTERED_EVIDENCE_ASSIGNMENT_VERSION_INVALID")
    elif any(value is not None for value in (classification_level, sensitivity_level, assignment_version)):
        raise RuntimeError("DG_UNCLASSIFIED_EVIDENCE_MUST_NOT_USE_DEFAULTS")

    snapshot = {field: resolved.get(field) for field in _SNAPSHOT_FIELDS}
    snapshot.update(
        {
            "workspace_id": exact_workspace_id,
            "context_semantics": "REGISTRATION_TIME_METADATA_ONLY",
        }
    )
    return snapshot


def attach_registered_evidence_context(
    metadata_payload: Any,
    context: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Return a copied metadata envelope with one reserved DG context key."""
    if not isinstance(metadata_payload, Mapping):
        if metadata_payload not in (None, {}):
            raise TypeError("Evidence Registry metadata payload must be an object")
        metadata: dict[str, Any] = {}
    else:
        metadata = dict(metadata_payload)

    if context is None:
        return metadata

    if not isinstance(context, Mapping):
        raise TypeError("DG registration context must be a mapping")
    supplied_fields = set(context)
    if supplied_fields != _REGISTRATION_CONTEXT_FIELDS:
        raise RuntimeError("DG_REGISTERED_EVIDENCE_CONTEXT_FIELD_SET_INVALID")
    snapshot = {field: context[field] for field in (*_SNAPSHOT_FIELDS, "workspace_id", "context_semantics")}

    existing = metadata.get(REGISTRATION_CONTEXT_METADATA_KEY)
    if REGISTRATION_CONTEXT_METADATA_KEY in metadata and existing != snapshot:
        raise RuntimeError("DG_REGISTERED_EVIDENCE_METADATA_NAMESPACE_COLLISION")

    metadata[REGISTRATION_CONTEXT_METADATA_KEY] = snapshot
    return metadata


__all__ = [
    "REGISTERED_EVIDENCE_RECORD_TYPE",
    "REGISTRATION_CONTEXT_METADATA_KEY",
    "resolve_registered_evidence_context",
    "attach_registered_evidence_context",
]
