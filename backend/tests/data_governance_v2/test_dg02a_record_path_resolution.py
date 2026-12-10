from __future__ import annotations

from typing import Any

import pytest

from app.services.data_governance_v2.record_path import (
    resolve_workspace_record_path,
)


class _Mappings:
    def __init__(self, row: dict[str, Any] | None):
        self._row = row

    def first(self):
        return self._row


class _Result:
    def __init__(self, row: dict[str, Any] | None):
        self._row = row

    def mappings(self):
        return _Mappings(self._row)


class _ReadOnlySession:
    def __init__(self, row: dict[str, Any] | None):
        self.row = row
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.committed = False
        self.flushed = False
        self.writes = 0

    def execute(self, statement, params):
        self.calls.append((str(statement), params))
        return _Result(self.row)

    def commit(self):  # pragma: no cover - a resolver must never call this
        self.committed = True

    def flush(self):  # pragma: no cover - a resolver must never call this
        self.flushed = True


_BASE_ROW = {
    "record_type_code": "REGISTERED_EVIDENCE",
    "source_adapter_key": "evidence_registry_v2",
    "source_entity_kind": "registered_evidence",
    "scope_kind": "WORKSPACE",
    "adapter_contract_version": "1.0",
    "is_active": True,
    "is_currently_effective": True,
    "classification_level": "CONFIDENTIAL",
    "sensitivity_level": "CONFIDENTIAL",
    "assignment_version": 7,
}


def test_resolves_explicit_workspace_assignment_without_writes_or_default_fallback():
    db = _ReadOnlySession(dict(_BASE_ROW))

    result = resolve_workspace_record_path(
        db,
        workspace_id=42,
        record_type_code=" registered_evidence ",
    )

    assert result["workspace_id"] == 42
    assert result["record_type_code"] == "REGISTERED_EVIDENCE"
    assert result["catalogue_status"] == "ACTIVE_AND_EFFECTIVE"
    assert result["classification_status"] == "CLASSIFIED"
    assert result["classification_level"] == "CONFIDENTIAL"
    assert result["sensitivity_level"] == "CONFIDENTIAL"
    assert result["assignment_version"] == 7
    assert result["source_mapping_status"] == "MAPPED_METADATA_ONLY"
    assert result["source_mapping_binding_status"] == "MATCH"
    assert result["record_path_status"] == "READY_METADATA_ONLY"
    assert result["activation_enabled"] is False
    assert result["catalogue_default_used"] is False

    assert len(db.calls) == 1
    sql, params = db.calls[0]
    assert "public.ttl_dg_record_catalogue_v2" in sql
    assert "public.ttl_dg_classification_assignments_v2" in sql
    assert "a.workspace_id = :workspace_id" in sql
    assert "a.record_type_code = c.record_type_code" in sql
    assert "a.scope_kind = 'WORKSPACE'" in sql
    assert "STATEMENT_TIMESTAMP()" in sql
    assert "ORDER BY" in sql
    assert "LIMIT 1" in sql
    assert params == {
        "workspace_id": 42,
        "record_type_code": "REGISTERED_EVIDENCE",
    }
    assert "relation_name" not in sql
    assert "source_relations" not in result
    assert "rationale" not in result
    assert "legal_basis_reference" not in result
    assert db.committed is False
    assert db.flushed is False
    assert db.writes == 0


def test_absent_assignment_remains_unclassified_and_never_uses_catalogue_defaults():
    row = dict(_BASE_ROW)
    row.update(
        classification_level=None,
        sensitivity_level=None,
        assignment_version=None,
    )
    result = resolve_workspace_record_path(
        _ReadOnlySession(row),
        workspace_id=5,
        record_type_code="REGISTERED_EVIDENCE",
    )

    assert result["classification_status"] == "UNCLASSIFIED"
    assert result["classification_level"] is None
    assert result["sensitivity_level"] is None
    assert result["assignment_version"] is None
    assert result["catalogue_default_used"] is False
    assert result["record_path_status"] == "CLASSIFICATION_REQUIRED"


def test_inactive_catalogue_record_is_not_presented_as_currently_governed():
    row = dict(_BASE_ROW)
    row.update(is_active=False)
    result = resolve_workspace_record_path(
        _ReadOnlySession(row),
        workspace_id=5,
        record_type_code="REGISTERED_EVIDENCE",
    )
    assert result["catalogue_status"] == "INACTIVE"
    assert result["classification_status"] == "NOT_APPLICABLE"
    assert result["classification_level"] is None
    assert result["record_path_status"] == "CATALOGUE_INACTIVE"


def test_outside_effective_window_is_not_presented_as_currently_governed():
    row = dict(_BASE_ROW)
    row.update(is_currently_effective=False)
    result = resolve_workspace_record_path(
        _ReadOnlySession(row),
        workspace_id=5,
        record_type_code="REGISTERED_EVIDENCE",
    )
    assert result["catalogue_status"] == "OUTSIDE_EFFECTIVE_WINDOW"
    assert result["classification_status"] == "NOT_APPLICABLE"
    assert result["classification_level"] is None
    assert result["record_path_status"] == "CATALOGUE_OUTSIDE_EFFECTIVE_WINDOW"


def test_non_workspace_catalogue_family_is_not_workspace_classified():
    row = dict(_BASE_ROW)
    row.update(scope_kind="PLATFORM")
    result = resolve_workspace_record_path(
        _ReadOnlySession(row),
        workspace_id=5,
        record_type_code="REGISTERED_EVIDENCE",
    )
    assert result["catalogue_status"] == "NOT_WORKSPACE_SCOPED"
    assert result["classification_status"] == "NOT_APPLICABLE"
    assert result["record_path_status"] == "NOT_WORKSPACE_SCOPED"
    assert result["source_mapping_binding_status"] == "NOT_APPLICABLE"


def test_binding_mismatch_fails_closed_without_inference():
    row = dict(_BASE_ROW)
    row["source_adapter_key"] = "caller_supplied_table_name"
    result = resolve_workspace_record_path(
        _ReadOnlySession(row),
        workspace_id=5,
        record_type_code="REGISTERED_EVIDENCE",
    )
    assert result["source_mapping_status"] == "DEFERRED"
    assert result["source_mapping_binding_status"] == "MISMATCH"
    assert result["record_path_status"] == "SOURCE_MAPPING_UNRESOLVED"
    assert result["activation_enabled"] is False


def test_provider_reporting_remains_deferred_even_with_a_classification_assignment():
    row = dict(
        _BASE_ROW,
        record_type_code="PROVIDER_REPORT",
        source_adapter_key="provider_reporting_engine",
        source_entity_kind="provider_report",
    )
    result = resolve_workspace_record_path(
        _ReadOnlySession(row),
        workspace_id=5,
        record_type_code="PROVIDER_REPORT",
    )
    assert result["classification_status"] == "CLASSIFIED"
    assert result["source_mapping_status"] == "DEFERRED"
    assert result["source_mapping_binding_status"] == "MATCH"
    assert result["record_path_status"] == "SOURCE_MAPPING_DEFERRED"


def test_public_trust_mapping_is_ready_metadata_only_but_not_activated():
    row = dict(
        _BASE_ROW,
        record_type_code="PUBLIC_TRUST_RECORD",
        source_adapter_key="public_trust_layer_v2",
        source_entity_kind="public_trust_record",
    )
    result = resolve_workspace_record_path(
        _ReadOnlySession(row),
        workspace_id=5,
        record_type_code="PUBLIC_TRUST_RECORD",
    )
    assert result["source_mapping_status"] == "MAPPED_METADATA_ONLY"
    assert result["source_mapping_binding_status"] == "MATCH"
    assert result["record_path_status"] == "READY_METADATA_ONLY"
    assert result["activation_enabled"] is False
    assert result["catalogue_default_used"] is False


def test_unknown_catalogue_code_returns_structured_not_found_without_fallback():
    result = resolve_workspace_record_path(
        _ReadOnlySession(None),
        workspace_id=5,
        record_type_code="UNKNOWN_FAMILY",
    )
    assert result["catalogue_status"] == "NOT_FOUND"
    assert result["classification_status"] == "NOT_APPLICABLE"
    assert result["source_mapping_status"] == "DEFERRED"
    assert result["source_mapping_binding_status"] == "UNREGISTERED"
    assert result["record_path_status"] == "NOT_FOUND"
    assert result["catalogue_default_used"] is False


@pytest.mark.parametrize("bad_workspace", [0, -1, True, "5", None])
def test_workspace_identifier_is_validated_before_sql(bad_workspace):
    db = _ReadOnlySession(dict(_BASE_ROW))
    with pytest.raises((TypeError, ValueError)):
        resolve_workspace_record_path(
            db,
            workspace_id=bad_workspace,
            record_type_code="REGISTERED_EVIDENCE",
        )
    assert db.calls == []


@pytest.mark.parametrize(
    "bad_code",
    ["", "foo bar", "public.ttl_table", "CLAIM_RECORD; DROP TABLE x", None],
)
def test_record_type_code_is_allowlist_shape_validated_before_sql(bad_code):
    db = _ReadOnlySession(dict(_BASE_ROW))
    with pytest.raises((TypeError, ValueError)):
        resolve_workspace_record_path(
            db,
            workspace_id=5,
            record_type_code=bad_code,
        )
    assert db.calls == []


def test_market_environment_mapping_resolves_ready_metadata_only_without_activation():
    row = dict(
        _BASE_ROW,
        record_type_code="MARKET_ENVIRONMENT_RECORD",
        source_adapter_key="market_environment_v2",
        source_entity_kind="market_environment_record",
    )
    result = resolve_workspace_record_path(
        _ReadOnlySession(row),
        workspace_id=5,
        record_type_code="MARKET_ENVIRONMENT_RECORD",
    )
    assert result["source_mapping_status"] == "MAPPED_METADATA_ONLY"
    assert result["source_mapping_binding_status"] == "MATCH"
    assert result["record_path_status"] == "READY_METADATA_ONLY"
    assert result["activation_enabled"] is False
    assert result["catalogue_default_used"] is False