from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.temporal_trust_v2.service import TemporalTrustError, TemporalTrustService
from app.services.trust_intelligence_v2.graph_projection import TIEliteGraphProjector


def _graph(temporal_context: dict[str, object]):
    state = SimpleNamespace(
        current_state="CURRENT",
        revalidation_trigger_state="NOT_ESTABLISHED",
    )
    snapshot = SimpleNamespace(temporal_context=temporal_context)
    return TIEliteGraphProjector._revalidation_graph(
        state=state,
        snapshot=snapshot,
        events=(),
        revalidation_plan={},
    )


def test_missing_requirement_does_not_become_not_required() -> None:
    graph = _graph({"revalidation_required": None})

    assert graph["required"] is None
    assert graph["determination_state"] == "NOT_ESTABLISHED"
    assert graph["determination_established"] is False
    status = next(node for node in graph["nodes"] if node["kind"] == "STATUS")
    assert status["state"] == "NOT_ESTABLISHED"


def test_unqualified_false_does_not_become_not_required() -> None:
    graph = _graph({"revalidation_required": False})

    assert graph["required"] is None
    assert graph["determination_state"] == "NOT_ESTABLISHED"


def test_explicit_negative_determination_remains_not_required() -> None:
    graph = _graph(
        {
            "revalidation_required": False,
            "revalidation_required_supplied": True,
            "revalidation_determination_state": "NOT_REQUIRED",
        }
    )

    assert graph["required"] is False
    assert graph["determination_state"] == "NOT_REQUIRED"
    assert graph["determination_established"] is True


def test_explicit_positive_determination_remains_required() -> None:
    graph = _graph({"revalidation_required": True})

    assert graph["required"] is True
    assert graph["determination_state"] == "REQUIRED"


def test_legacy_completion_fails_closed_without_assessment_and_snapshot() -> None:
    service = TemporalTrustService(db=object())

    with pytest.raises(TemporalTrustError, match="completion is blocked"):
        service.complete_revalidation(
            workspace_id=1,
            claim_id=10,
            version_number=1,
            actor_id="caller-supplied-actor",
        )


def test_scope_identity_migration_is_additive_and_idempotent() -> None:
    migration = (
        Path(__file__).parents[1] / "sql" / "002_revalidation_scope_identity.sql"
    ).read_text(encoding="utf-8")

    normalized = migration.upper()
    assert "ADD COLUMN IF NOT EXISTS SCOPE_KEY" in normalized
    assert "CREATE UNIQUE INDEX" in normalized
    assert "ON TTL_REVALIDATION_REQUEST (EVENT_ID, CLAIM_ID, VERSION_NUMBER, SCOPE_KEY)" in normalized


class _CaptureResult:
    def __init__(self, rows=(), first_row=None):
        self._rows = list(rows)
        self._first_row = first_row

    def fetchall(self):
        return self._rows

    def first(self):
        return self._first_row


class _CaptureDB:
    def __init__(self, *, rows=(), first_row=None):
        self.statement = ""
        self.params = None
        self.result = _CaptureResult(rows=rows, first_row=first_row)

    def execute(self, statement, params=None):
        self.statement = str(statement)
        self.params = params
        return self.result


def test_source_metric_observation_registration_is_excluded_from_formal_event_query() -> None:
    db = _CaptureDB(rows=())
    TemporalTrustService(db=db).list_trust_intelligence_events(
        workspace_id=1,
        scope="workspace",
        formal_only=True,
    )
    normalized = " ".join(db.statement.upper().split())
    assert "UPPER(COALESCE(EVENT_TYPE, '')) <> 'SOURCE_METRIC_OBSERVATIONS_REGISTERED'" in normalized


def test_source_metric_observation_registration_is_counted_as_excluded_observation() -> None:
    db = _CaptureDB(first_row=(3, 1, 1, 1, 0))
    diagnostics = TemporalTrustService(db=db).get_workspace_event_diagnostics(workspace_id=1)
    normalized = " ".join(db.statement.upper().split())
    assert "UPPER(COALESCE(EVENT_TYPE, '')) = 'SOURCE_METRIC_OBSERVATIONS_REGISTERED'" in normalized
    assert diagnostics["total_event_count"] == 3
    assert diagnostics["state_observation_count"] == 1
    assert diagnostics["analytical_observation_count"] == 1
    assert diagnostics["formal_event_count"] == 1
    assert diagnostics["material_event_count"] == 0
