from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.services.data_governance_v2.case_read_context import (
    INVESTIGATION_CASE_RECORD_TYPE,
    resolve_investigation_case_context,
)


class _Mappings:
    def __init__(self, row):
        self._row = row

    def first(self):
        return self._row


class _Result:
    def __init__(self, row):
        self._row = row

    def mappings(self):
        return _Mappings(self._row)


class _Session:
    def __init__(self, *, dialect="postgresql", rls=None):
        self.bind = SimpleNamespace(dialect=SimpleNamespace(name=dialect))
        self.rls = rls
        self.statements = []

    def get_bind(self):
        return self.bind

    def execute(self, statement):
        self.statements.append(str(statement))
        return _Result(self.rls)



def _resolved(**overrides):
    value = {
        "schema_version": "1.0",
        "workspace_id": 17,
        "record_type_code": INVESTIGATION_CASE_RECORD_TYPE,
        "catalogue_status": "ACTIVE_AND_EFFECTIVE",
        "classification_status": "CLASSIFIED",
        "classification_level": "CONFIDENTIAL",
        "sensitivity_level": "CONFIDENTIAL",
        "assignment_version": 4,
        "source_mapping_status": "MAPPED_METADATA_ONLY",
        "source_mapping_binding_status": "MATCH",
        "record_path_status": "READY_METADATA_ONLY",
        "activation_enabled": False,
        "catalogue_default_used": False,
    }
    value.update(overrides)
    return value


def _resolver_factory(value, seen=None):
    def _resolver(db, *, workspace_id, record_type_code):
        if seen is not None:
            seen.append((workspace_id, record_type_code))
        return dict(value)

    return _resolver


def test_case_context_resolves_exact_workspace_and_returns_only_allowlisted_metadata():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    seen = []
    resolved = _resolved(
        private_reason="must not be exposed",
        raw_source_payload={"private": True},
        source_relation="public.internal_table",
    )

    result = resolve_investigation_case_context(
        db,
        workspace_id=17,
        resolver=_resolver_factory(resolved, seen),
    )

    assert seen == [(17, INVESTIGATION_CASE_RECORD_TYPE)]
    assert result == {
        **_resolved(),
        "context_semantics": "CASE_READ_TIME_METADATA_ONLY",
    }
    assert len(db.statements) == 1
    assert "current_setting('ttl.user_id'" in db.statements[0]
    assert "current_setting('ttl.workspace_id'" in db.statements[0]
    assert "set_config" not in db.statements[0].lower()
    assert "private_reason" not in result
    assert "raw_source_payload" not in result
    assert "source_relation" not in result


def test_unclassified_workspace_is_explicit_and_never_uses_catalogue_defaults():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    unclassified = _resolved(
        classification_status="UNCLASSIFIED",
        classification_level=None,
        sensitivity_level=None,
        assignment_version=None,
        record_path_status="CLASSIFICATION_REQUIRED",
    )

    result = resolve_investigation_case_context(
        db,
        workspace_id=17,
        resolver=_resolver_factory(unclassified),
    )

    assert result["classification_status"] == "UNCLASSIFIED"
    assert result["classification_level"] is None
    assert result["sensitivity_level"] is None
    assert result["assignment_version"] is None
    assert result["catalogue_default_used"] is False


def test_inactive_catalogue_is_not_presented_as_classified():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    inactive = _resolved(
        catalogue_status="INACTIVE",
        classification_status="NOT_APPLICABLE",
        classification_level=None,
        sensitivity_level=None,
        assignment_version=None,
        record_path_status="CATALOGUE_INACTIVE",
    )

    result = resolve_investigation_case_context(
        db,
        workspace_id=17,
        resolver=_resolver_factory(inactive),
    )

    assert result["catalogue_status"] == "INACTIVE"
    assert result["classification_status"] == "NOT_APPLICABLE"


def test_missing_catalogue_family_is_reported_without_inventing_classification():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    missing = _resolved(
        catalogue_status="NOT_FOUND",
        classification_status="NOT_APPLICABLE",
        classification_level=None,
        sensitivity_level=None,
        assignment_version=None,
        source_mapping_status="DEFERRED",
        source_mapping_binding_status="UNREGISTERED",
        record_path_status="NOT_FOUND",
    )

    result = resolve_investigation_case_context(
        db,
        workspace_id=17,
        resolver=_resolver_factory(missing),
    )

    assert result["catalogue_status"] == "NOT_FOUND"
    assert result["classification_status"] == "NOT_APPLICABLE"
    assert result["catalogue_default_used"] is False


def test_missing_rls_context_fails_before_resolver():
    db = _Session(rls=None)
    calls = []

    with pytest.raises(RuntimeError, match="DG_VERIFIED_WORKSPACE_RLS_CONTEXT_REQUIRED"):
        resolve_investigation_case_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(), calls),
        )

    assert calls == []


def test_missing_or_invalid_user_context_fails_closed():
    for user_id in (None, "", "0", "not-an-id"):
        db = _Session(rls={"user_id": user_id, "workspace_id": "17"})
        with pytest.raises(
            RuntimeError,
            match="DG_VERIFIED_WORKSPACE_RLS_USER_CONTEXT_REQUIRED",
        ):
            resolve_investigation_case_context(
                db,
                workspace_id=17,
                resolver=_resolver_factory(_resolved()),
            )


def test_mismatched_workspace_rls_context_fails_before_resolver():
    db = _Session(rls={"user_id": "41", "workspace_id": "18"})
    calls = []

    with pytest.raises(RuntimeError, match="DG_VERIFIED_WORKSPACE_RLS_CONTEXT_MISMATCH"):
        resolve_investigation_case_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(), calls),
        )

    assert calls == []


def test_resolver_workspace_mismatch_is_rejected():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    with pytest.raises(RuntimeError, match="DG_INVESTIGATION_CASE_WORKSPACE_MISMATCH"):
        resolve_investigation_case_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(workspace_id=18)),
        )


def test_wrong_catalogue_code_is_rejected():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    with pytest.raises(RuntimeError, match="DG_INVESTIGATION_CASE_RECORD_TYPE_MISMATCH"):
        resolve_investigation_case_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(record_type_code="REGISTERED_EVIDENCE")),
        )


def test_catalogue_default_and_activation_flags_are_forbidden():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    with pytest.raises(RuntimeError, match="DG_CATALOGUE_DEFAULT_FALLBACK_FORBIDDEN"):
        resolve_investigation_case_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(catalogue_default_used=True)),
        )

    with pytest.raises(RuntimeError, match="DG_ADAPTER_ACTIVATION_FORBIDDEN"):
        resolve_investigation_case_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(activation_enabled=True)),
        )


def test_classified_context_requires_a_valid_assignment_version():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    with pytest.raises(RuntimeError, match="DG_INVESTIGATION_CASE_ASSIGNMENT_VERSION_INVALID"):
        resolve_investigation_case_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(assignment_version=None)),
        )


def test_not_applicable_context_cannot_carry_classification_values():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    invalid = _resolved(
        catalogue_status="INACTIVE",
        classification_status="NOT_APPLICABLE",
        assignment_version=None,
    )
    with pytest.raises(
        RuntimeError,
        match="DG_INVESTIGATION_CASE_UNCLASSIFIED_MUST_NOT_USE_DEFAULTS",
    ):
        resolve_investigation_case_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(invalid),
        )


def test_non_postgresql_runtime_without_an_injected_resolver_is_a_noop():
    db = _Session(dialect="sqlite")
    result = resolve_investigation_case_context(db, workspace_id=17)
    assert result is None
    assert db.statements == []


def test_invalid_workspace_identifiers_are_rejected_before_sql():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    for invalid in (0, -1, True, "17", None):
        with pytest.raises(ValueError):
            resolve_investigation_case_context(
                db,
                workspace_id=invalid,
                resolver=_resolver_factory(_resolved()),
            )
    assert db.statements == []


def test_wrong_active_catalogue_classification_state_is_rejected():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    invalid = _resolved(classification_status="NOT_APPLICABLE")
    with pytest.raises(RuntimeError, match="DG_INVESTIGATION_CASE_ACTIVE_STATE_CONFLICT"):
        resolve_investigation_case_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(invalid),
        )
