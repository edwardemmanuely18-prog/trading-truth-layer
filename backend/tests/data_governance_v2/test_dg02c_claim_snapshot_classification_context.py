from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.data_governance_v2.claim_snapshot_context import (
    CLAIM_SNAPSHOT_RECORD_TYPE,
    resolve_claim_snapshot_context,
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
        self.statements.append(statement)
        return _Result(self.rls)


def _resolved(**overrides):
    value = {
        "schema_version": "1.0",
        "workspace_id": 17,
        "record_type_code": CLAIM_SNAPSHOT_RECORD_TYPE,
        "catalogue_status": "ACTIVE_AND_EFFECTIVE",
        "classification_status": "CLASSIFIED",
        "classification_level": "CONFIDENTIAL",
        "sensitivity_level": "CONFIDENTIAL",
        "assignment_version": 3,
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


def test_claim_snapshot_context_resolves_exact_workspace_and_catalogue_code():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    seen = []

    result = resolve_claim_snapshot_context(
        db,
        workspace_id=17,
        resolver=_resolver_factory(_resolved(), seen),
    )

    assert seen == [(17, "CLAIM_SNAPSHOT")]
    assert result == {
        **_resolved(),
        "context_semantics": "SNAPSHOT_WRITE_TIME_METADATA_ONLY",
    }
    assert len(db.statements) == 1
    # The helper reads the established context; it never writes/set_config.
    assert "current_setting('ttl.user_id'" in str(db.statements[0])
    assert "set_config" not in str(db.statements[0]).lower()


def test_unclassified_workspace_is_explicit_and_never_uses_catalogue_defaults():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    unresolved = _resolved(
        classification_status="UNCLASSIFIED",
        classification_level=None,
        sensitivity_level=None,
        assignment_version=None,
        record_path_status="CLASSIFICATION_REQUIRED",
    )

    result = resolve_claim_snapshot_context(
        db,
        workspace_id=17,
        resolver=_resolver_factory(unresolved),
    )

    assert result["classification_status"] == "UNCLASSIFIED"
    assert result["classification_level"] is None
    assert result["sensitivity_level"] is None
    assert result["assignment_version"] is None
    assert result["catalogue_default_used"] is False


def test_inactive_catalogue_retains_not_applicable_state_without_default():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    inactive = _resolved(
        catalogue_status="INACTIVE",
        classification_status="NOT_APPLICABLE",
        classification_level=None,
        sensitivity_level=None,
        assignment_version=None,
        record_path_status="CATALOGUE_INACTIVE",
    )

    result = resolve_claim_snapshot_context(
        db,
        workspace_id=17,
        resolver=_resolver_factory(inactive),
    )

    assert result["catalogue_status"] == "INACTIVE"
    assert result["classification_status"] == "NOT_APPLICABLE"
    assert result["catalogue_default_used"] is False


def test_missing_rls_context_fails_closed_before_record_path_resolver():
    db = _Session(rls=None)
    calls = []

    with pytest.raises(RuntimeError, match="DG_VERIFIED_WORKSPACE_RLS_CONTEXT_REQUIRED"):
        resolve_claim_snapshot_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(), calls),
        )

    assert calls == []


def test_missing_user_rls_context_fails_closed():
    db = _Session(rls={"user_id": "", "workspace_id": "17"})

    with pytest.raises(RuntimeError, match="DG_VERIFIED_WORKSPACE_RLS_USER_CONTEXT_REQUIRED"):
        resolve_claim_snapshot_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved()),
        )


def test_mismatched_workspace_rls_context_fails_before_resolver():
    db = _Session(rls={"user_id": "41", "workspace_id": "18"})
    calls = []

    with pytest.raises(RuntimeError, match="DG_VERIFIED_WORKSPACE_RLS_CONTEXT_MISMATCH"):
        resolve_claim_snapshot_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(), calls),
        )

    assert calls == []


def test_resolver_workspace_mismatch_is_rejected():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})

    with pytest.raises(RuntimeError, match="DG_CLAIM_SNAPSHOT_WORKSPACE_MISMATCH"):
        resolve_claim_snapshot_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(workspace_id=18)),
        )


def test_wrong_catalogue_code_is_rejected():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})

    with pytest.raises(RuntimeError, match="DG_CLAIM_SNAPSHOT_RECORD_TYPE_MISMATCH"):
        resolve_claim_snapshot_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(record_type_code="REGISTERED_EVIDENCE")),
        )


def test_catalogue_default_fallback_is_rejected():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})

    with pytest.raises(RuntimeError, match="DG_CATALOGUE_DEFAULT_FALLBACK_FORBIDDEN"):
        resolve_claim_snapshot_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(catalogue_default_used=True)),
        )


def test_adapter_activation_is_rejected():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})

    with pytest.raises(RuntimeError, match="DG_ADAPTER_ACTIVATION_FORBIDDEN"):
        resolve_claim_snapshot_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(activation_enabled=True)),
        )


def test_classified_record_requires_assignment_version():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})

    with pytest.raises(RuntimeError, match="DG_CLAIM_SNAPSHOT_ASSIGNMENT_VERSION_INVALID"):
        resolve_claim_snapshot_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(assignment_version=None)),
        )


def test_non_postgresql_test_dialect_does_not_require_dg_schema():
    db = _Session(dialect="sqlite")

    result = resolve_claim_snapshot_context(db, workspace_id=17)

    assert result is None
    assert db.statements == []


def test_invalid_workspace_identifiers_are_rejected():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    for invalid in (0, -1, True, "17", None):
        with pytest.raises(ValueError):
            resolve_claim_snapshot_context(db, workspace_id=invalid)


def test_invalid_catalogue_state_is_rejected():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})

    with pytest.raises(RuntimeError, match="DG_CLAIM_SNAPSHOT_CATALOGUE_STATE_INVALID"):
        resolve_claim_snapshot_context(
            db,
            workspace_id=17,
            resolver=_resolver_factory(_resolved(catalogue_status="NOT_FOUND")),
        )


def test_unapproved_resolver_fields_are_not_copied_into_sidecar():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})
    extended = _resolved(
        internal_reason="must not persist",
        actor_id=999,
        source_relation="public.private_table",
        raw_payload={"secret": "not copied"},
    )

    result = resolve_claim_snapshot_context(
        db,
        workspace_id=17,
        resolver=_resolver_factory(extended),
    )

    assert set(result) == {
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
    assert "internal_reason" not in result
    assert "actor_id" not in result
    assert "source_relation" not in result
    assert "raw_payload" not in result


def test_resolver_database_failure_propagates_without_fallback():
    db = _Session(rls={"user_id": "41", "workspace_id": "17"})

    def _failing_resolver(db, *, workspace_id, record_type_code):
        raise RuntimeError("DG_CATALOGUE_DATABASE_UNAVAILABLE")

    with pytest.raises(RuntimeError, match="DG_CATALOGUE_DATABASE_UNAVAILABLE"):
        resolve_claim_snapshot_context(
            db,
            workspace_id=17,
            resolver=_failing_resolver,
        )
