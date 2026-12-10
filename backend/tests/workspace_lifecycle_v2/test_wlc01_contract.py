from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services.workspace_lifecycle_v2.read_service import (
    read_workspace_lifecycle_events,
    read_workspace_lifecycle_status,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
SQL_ROOT = BACKEND_ROOT / "sql" / "workspace_lifecycle_v2" / "batch_1"


class _MappedResult:
    def __init__(self, rows):
        self._rows = rows

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return list(self._rows)


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return _MappedResult(self._rows)


class _FakeDB:
    def __init__(self, results):
        self._results = list(results)
        self.calls = []

    def execute(self, statement, params):
        self.calls.append((str(statement), dict(params)))
        return _Result(self._results.pop(0))


def test_lifecycle_status_uses_workspace_scoped_mapping_query():
    row = {
        "workspace_id": 9,
        "operational_state": "ACTIVE",
        "state_version": 1,
        "last_reason_code": "BASELINE_INITIALIZATION",
        "last_reason_text": "Baseline",
        "last_actor_user_id": None,
        "created_at": None,
        "updated_at": None,
    }
    db = _FakeDB([[row]])
    result = read_workspace_lifecycle_status(db, 9)
    assert result["workspace_id"] == 9
    assert result["operational_state"] == "ACTIVE"
    assert "WHERE workspace_id = :workspace_id" in db.calls[0][0]
    assert db.calls[0][1] == {"workspace_id": 9}


def test_lifecycle_status_fails_closed_when_workspace_state_is_missing():
    db = _FakeDB([[]])
    with pytest.raises(HTTPException) as exc:
        read_workspace_lifecycle_status(db, 9)
    assert exc.value.status_code == 503
    assert exc.value.detail["code"] == "workspace_lifecycle_state_uninitialized"


def test_lifecycle_events_require_initialized_workspace_and_bound_limit():
    state = {"workspace_id": 9, "operational_state": "ACTIVE", "state_version": 1}
    event = {"workspace_id": 9, "state_version": 1, "event_type": "WORKSPACE_BASELINED"}
    db = _FakeDB([[state], [event]])
    result = read_workspace_lifecycle_events(db, 9, limit=20)
    assert result["returned_count"] == 1
    assert result["events"][0]["event_type"] == "WORKSPACE_BASELINED"
    assert db.calls[1][1] == {"workspace_id": 9, "limit": 20}


def test_lifecycle_event_limit_rejects_out_of_bounds_values():
    db = _FakeDB([])
    with pytest.raises(HTTPException) as exc:
        read_workspace_lifecycle_events(db, 9, limit=101)
    assert exc.value.status_code == 422
    assert not db.calls


def test_wlc01_sql_enforces_rls_restrictive_fks_and_append_only_events():
    apply_sql = (SQL_ROOT / "01_WLC01_APPLY.sql").read_text(encoding="utf-8")
    assert "REFERENCES public.workspaces(id) ON DELETE RESTRICT" in apply_sql
    assert apply_sql.count("ENABLE ROW LEVEL SECURITY") >= 2
    assert "CREATE POLICY ttl_workspace_lifecycle_state_workspace_select_v2" in apply_sql
    assert "CREATE POLICY ttl_workspace_lifecycle_events_workspace_select_v2" in apply_sql
    assert "BEFORE UPDATE OR DELETE" in apply_sql
    assert "BEFORE TRUNCATE" in apply_sql
    assert "GRANT SELECT ON TABLE public.ttl_workspace_lifecycle_states_v2" in apply_sql
    assert "GRANT SELECT ON TABLE public.ttl_workspace_lifecycle_events_v2" in apply_sql
    assert "GRANT DELETE" not in apply_sql
    assert "GRANT UPDATE" not in apply_sql
    assert "GRANT TRUNCATE" not in apply_sql


def test_wlc01_apply_uses_insert_trigger_to_initialize_future_workspaces():
    apply_sql = (SQL_ROOT / "01_WLC01_APPLY.sql").read_text(encoding="utf-8")
    assert "CREATE TRIGGER trg_ttl_workspace_lifecycle_initialize_v2" in apply_sql
    assert "AFTER INSERT ON public.workspaces" in apply_sql
    assert "WORKSPACE_CREATED" in apply_sql
    assert "ON DELETE RESTRICT" in apply_sql
