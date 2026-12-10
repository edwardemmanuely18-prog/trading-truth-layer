from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi import HTTPException
from sqlalchemy import column
from sqlalchemy.exc import ProgrammingError

from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotCurrent
from app.services.dashboard_v2 import claims_verification as adapter
import app.services.dashboard_v2.diagnostics as dashboard_diagnostics


class FakeQuery:
    def __init__(self, kind, *, entities=(), rows=(), lifecycle_rows=(), snapshot_rows=(), total=0, snapshot_error=None):
        self.kind = kind
        self.entities = entities
        self.rows = list(rows)
        self.lifecycle_rows = list(lifecycle_rows)
        self.snapshot_rows = list(snapshot_rows)
        self.total = total
        self.snapshot_error = snapshot_error
        self.filters = []
        self.joins = []
        self.group_bys = []
        self.order_bys = []
        self.limit_value = None
        self.loader_options = []

    def filter(self, *conditions):
        self.filters.extend(conditions)
        return self

    def options(self, *options):
        self.loader_options.extend(options)
        return self

    def join(self, *args):
        self.joins.append(args)
        return self

    def group_by(self, *expressions):
        self.group_bys.append(expressions)
        return self

    def subquery(self):
        return SimpleNamespace(c=SimpleNamespace(
            claim_number=column("claim_number"),
            current_version_number=column("current_version_number"),
        ))

    def with_entities(self, *_entities):
        return self

    def order_by(self, *expressions):
        self.order_bys.extend(expressions)
        return self

    def limit(self, value):
        self.limit_value = value
        return self

    def scalar(self):
        if self.kind == "current":
            return self.total
        raise AssertionError(f"Unexpected scalar() on {self.kind}")

    def all(self):
        if self.kind == "current":
            return self.rows
        if self.kind == "lifecycle":
            # Existing fixtures default omitted hash-missing values to zero;
            # focused tests can supply the third aggregate column explicitly.
            return [
                (row[0], row[1], 0) if len(row) == 2 else row
                for row in self.lifecycle_rows
            ]
        if self.kind == "snapshots":
            if self.snapshot_error is not None:
                raise self.snapshot_error
            return self.snapshot_rows
        raise AssertionError(f"Unexpected all() on {self.kind}")


def _row(*, claim_id, claim_number, version_number, lifecycle, workspace_id=42):
    return SimpleNamespace(
        id=claim_id,
        workspace_id=workspace_id,
        claim_number=claim_number,
        claim_type="RISK",
        name=f"Claim {claim_number}",
        version_number=version_number,
        root_claim_id=claim_id,
        parent_claim_id=claim_id,
        version_relationship="REVISION" if version_number > 1 else "ROOT",
        lifecycle=lifecycle,
        visibility="PRIVATE",
    )


def _harness(rows, *, total=None, lifecycle_rows=None, snapshots=None, snapshot_error=None):
    query_objects = []
    total_value = len(rows) if total is None else total

    db = MagicMock()
    db.bind = SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

    def query_factory(*entities):
        if len(entities) == 1 and entities[0] is UCSClaim:
            query = FakeQuery("current", entities=entities, rows=rows, total=total_value)
        elif len(entities) == 3 and entities[0] is UCSClaim.lifecycle:
            query = FakeQuery("lifecycle", entities=entities, lifecycle_rows=lifecycle_rows or [])
        elif len(entities) == 2:
            query = FakeQuery("latest", entities=entities)
        elif len(entities) == 5 and entities[0] is UCSClaimSnapshotCurrent.claim_id:
            snapshot_rows = []
            for (claim_id, version_number), snapshot in (snapshots or {}).items():
                if db.bind.dialect.name == "postgresql":
                    projected_value = snapshot.get("verification")
                else:
                    projected_value = {"verification": snapshot.get("verification")}
                snapshot_rows.append((
                    claim_id,
                    version_number,
                    snapshot.get("composite_snapshot_id"),
                    snapshot.get("generated_at"),
                    projected_value,
                ))
            query = FakeQuery(
                "snapshots",
                entities=entities,
                snapshot_rows=snapshot_rows,
                snapshot_error=snapshot_error,
            )
        else:
            raise AssertionError(f"Unexpected query entities: {entities!r}")
        query_objects.append(query)
        return query

    db.query.side_effect = query_factory
    ucs = MagicMock()
    return db, ucs, query_objects


def _authorize(monkeypatch):
    monkeypatch.setattr(adapter, "_CLAIMS_READ_ACCESS", lambda access, db: access)


def test_selects_max_version_per_workspace_claim_number_and_keeps_latest_draft(monkeypatch):
    _authorize(monkeypatch)
    rows = [
        _row(claim_id=202, claim_number=8, version_number=1, lifecycle="VERIFIED"),
        _row(claim_id=101, claim_number=7, version_number=2, lifecycle="DRAFT"),
    ]
    snapshots = {
        (101, 2): {
            "composite_snapshot_id": "snapshot-101-v2",
            "generated_at": "2026-12-04T10:00:00+00:00",
            "verification": {
                "available": True,
                "verification_score": 58.8,
                "verification_band": "Developing",
                "verification_state": "V2_SCORE_READY",
                "certificate_id": "TVS-101-V2",
                "component_states": {"evidence": "ASSESSED", "disputes": "UNKNOWN"},
            },
        },
        (202, 1): {
            "composite_snapshot_id": "snapshot-202-v1",
            "generated_at": "2026-12-04T10:01:00+00:00",
            "verification": {"available": False, "verification_state": "NOT_ASSESSED"},
        },
    }
    db, ucs, queries = _harness(
        rows,
        total=2,
        lifecycle_rows=[("DRAFT", 1), ("VERIFIED", 1)],
        snapshots=snapshots,
    )

    result = adapter.read_claims_verification_summary(
        42, db=db, workspace_access=SimpleNamespace(workspace_id=42), ucs=ucs
    )

    assert result.source.status == "available"
    assert result.data.total_logical_claims == 2
    assert result.data.lifecycle_counts == {"DRAFT": 1, "VERIFIED": 1}
    by_number = {item.claim_number: item for item in result.data.claims}
    assert by_number[7].version_number == 2
    assert by_number[7].lifecycle == "DRAFT"
    assert by_number[7].verification.verification_score == 58.8
    assert by_number[7].verification.verification_band == "Developing"
    assert by_number[7].verification.verification_state == "V2_SCORE_READY"
    assert by_number[7].verification.component_states["disputes"] == "UNKNOWN"
    assert by_number[7].verification.certificate_id == "TVS-101-V2"
    assert by_number[8].verification.available is False
    snapshot_queries = [query for query in queries if query.kind == "snapshots"]
    assert len(snapshot_queries) == 1
    assert any("workspace_id" in str(item) for item in snapshot_queries[0].filters)
    assert any("claim_id" in str(item) for item in snapshot_queries[0].filters)
    assert "trust_projection_json" in str(snapshot_queries[0].entities[4])
    assert "bundle_json" not in str(snapshot_queries[0].entities[4])

    latest_queries = [query for query in queries if query.kind == "latest"]
    current_queries = [query for query in queries if query.kind == "current"]
    lifecycle_queries = [query for query in queries if query.kind == "lifecycle"]
    assert len(latest_queries) == 1
    assert latest_queries[0].group_bys == [(UCSClaim.claim_number,)]
    assert "max" in str(latest_queries[0].entities[1]).lower()
    assert any("workspace_id" in str(item) for item in latest_queries[0].filters)
    assert current_queries[0].limit_value == adapter._PAGE_LIMIT + 1
    assert any("workspace_id" in str(item) for item in current_queries[0].filters)
    assert any("workspace_id" in str(item) for item in lifecycle_queries[0].filters)
    assert "claim_number" in str(current_queries[0].joins[0][1])
    assert "version_number" in str(current_queries[0].joins[0][1])


def test_summary_reports_workspace_hash_missing_count_separately_from_sample_snapshot_gaps(monkeypatch):
    _authorize(monkeypatch)
    rows = [
        _row(claim_id=101, claim_number=7, version_number=1, lifecycle="DRAFT"),
        _row(claim_id=202, claim_number=8, version_number=1, lifecycle="VERIFIED"),
        _row(claim_id=303, claim_number=9, version_number=1, lifecycle="LOCKED"),
    ]
    db, ucs, queries = _harness(
        rows,
        total=3,
        lifecycle_rows=[("DRAFT", 1, 1), ("VERIFIED", 1, 0), ("LOCKED", 1, 1)],
        snapshots={},
    )

    result = adapter.read_claims_verification_summary(
        42, db=db, workspace_access=SimpleNamespace(workspace_id=42), ucs=ucs
    )

    assert result.source.status == "partial"
    assert "2 current logical claim version(s) have no usable canonical claim hash" in result.source.limitation_message
    assert "3 displayed current claim version(s) have no current hash-matched snapshot projection" in result.source.limitation_message
    lifecycle_query = next(query for query in queries if query.kind == "lifecycle")
    assert len(lifecycle_query.entities) == 3
    assert "claim_hash" in str(lifecycle_query.entities[2]).lower()
    assert any("workspace_id" in str(item) for item in lifecycle_query.filters)


def test_current_version_page_loads_only_dashboard_claim_fields(monkeypatch):
    _authorize(monkeypatch)
    db, ucs, queries = _harness(
        [_row(claim_id=101, claim_number=7, version_number=1, lifecycle="DRAFT")],
        total=1,
        lifecycle_rows=[("DRAFT", 1)],
        snapshots={
            (101, 1): {
                "composite_snapshot_id": "snapshot-101-v1",
                "generated_at": "2026-12-06T08:00:00+00:00",
                "verification": {"available": True, "verification_state": "V2_SCORE_READY"},
            },
        },
    )

    captured_columns = []
    option_marker = object()

    def capture_load_only(*columns):
        captured_columns.extend(columns)
        return option_marker

    monkeypatch.setattr(adapter, "load_only", capture_load_only)

    result = adapter.read_claims_verification_summary(
        42, db=db, workspace_access=SimpleNamespace(workspace_id=42), ucs=ucs
    )

    assert result.source.status == "available"
    current_query = next(query for query in queries if query.kind == "current")
    assert current_query.loader_options == [option_marker]

    expected_columns = (
        UCSClaim.id,
        UCSClaim.claim_number,
        UCSClaim.claim_type,
        UCSClaim.name,
        UCSClaim.version_number,
        UCSClaim.root_claim_id,
        UCSClaim.parent_claim_id,
        UCSClaim.version_relationship,
        UCSClaim.lifecycle,
        UCSClaim.visibility,
    )
    assert len(captured_columns) == len(expected_columns)
    assert all(
        actual is expected
        for actual, expected in zip(captured_columns, expected_columns)
    )

def test_postgresql_uses_only_compact_tvs_jsonb_subdocument(monkeypatch):
    _authorize(monkeypatch)
    db, ucs, queries = _harness(
        [_row(claim_id=101, claim_number=7, version_number=1, lifecycle="DRAFT")],
        total=1,
        lifecycle_rows=[("DRAFT", 1)],
        snapshots={
            (101, 1): {
                "composite_snapshot_id": "snapshot-101-v1",
                "generated_at": "2026-12-04T10:00:00+00:00",
                "verification": {"available": True, "verification_state": "V2_SCORE_READY"},
            },
        },
    )
    db.bind.dialect.name = "postgresql"

    result = adapter.read_claims_verification_summary(
        42, db=db, workspace_access=SimpleNamespace(workspace_id=42), ucs=ucs
    )

    assert result.source.status == "available"
    snapshot_query = next(query for query in queries if query.kind == "snapshots")
    selected_expression = str(snapshot_query.entities[4]).lower()
    assert "trust_projection_json" in selected_expression
    expression_element = getattr(snapshot_query.entities[4], "element", snapshot_query.entities[4])
    json_path_parameter = getattr(expression_element, "right", None)
    assert getattr(json_path_parameter, "value", None) == "verification"
    assert "bundle_json" not in selected_expression
    assert result.data.claims[0].verification.verification_state == "V2_SCORE_READY"


def test_missing_snapshot_is_not_fabricated_as_tvs_state(monkeypatch):
    _authorize(monkeypatch)
    db, ucs, _ = _harness(
        [_row(claim_id=101, claim_number=7, version_number=1, lifecycle="DRAFT")],
        total=1,
        lifecycle_rows=[("DRAFT", 1)],
        snapshots={},
    )

    result = adapter.read_claims_verification_summary(
        42, db=db, workspace_access=SimpleNamespace(workspace_id=42), ucs=ucs
    )

    claim = result.data.claims[0]
    assert result.source.status == "partial"
    assert claim.snapshot_status == "no_current_hash_match"
    assert claim.snapshot_reference is None
    assert claim.verification is None
    assert "no current hash-matched snapshot projection" in result.source.limitation_message


def test_claim_read_denial_does_not_query_database_or_snapshots(monkeypatch):
    def deny(_access, _db):
        raise HTTPException(status_code=403, detail="denied")

    monkeypatch.setattr(adapter, "_CLAIMS_READ_ACCESS", deny)
    db = MagicMock()
    ucs = MagicMock()

    result = adapter.read_claims_verification_summary(
        42, db=db, workspace_access=SimpleNamespace(workspace_id=42), ucs=ucs
    )

    assert result.source.status == "not_authorized"
    assert result.data is None
    db.query.assert_not_called()
    ucs.assert_not_called()


def test_snapshot_projection_outside_exact_claim_version_set_fails_closed(monkeypatch):
    _authorize(monkeypatch)
    db, ucs, _ = _harness(
        [_row(claim_id=101, claim_number=7, version_number=1, lifecycle="DRAFT")],
        total=1,
        lifecycle_rows=[("DRAFT", 1)],
        snapshots={
            (101, 1): {
                "composite_snapshot_id": "snapshot-101-v1",
                "generated_at": None,
                "verification": {"available": False},
            },
            (999, 9): {
                "composite_snapshot_id": "outside-scope",
                "generated_at": None,
                "verification": {"available": True},
            },
        },
    )

    result = adapter.read_claims_verification_summary(
        42, db=db, workspace_access=SimpleNamespace(workspace_id=42), ucs=ucs
    )

    assert result.source.status == "unavailable"
    assert result.data is None
    assert result.source.limitation_code == "CLAIMS_TVS_READ_FAILED"


def test_query_plan_capture_is_disabled_without_operator_flag(monkeypatch):
    monkeypatch.delenv("TTL_DSH02I_CAPTURE_CLAIMS_PAGE_PLAN", raising=False)
    db = MagicMock()
    page_query = MagicMock()

    adapter._capture_current_version_page_plan_once(db, page_query)

    db.get_bind.assert_not_called()
    assert page_query.mock_calls == []


def test_workspace_context_mismatch_prevents_any_source_query(monkeypatch):
    _authorize(monkeypatch)
    db = MagicMock()
    ucs = MagicMock()

    result = adapter.read_claims_verification_summary(
        42, db=db, workspace_access=SimpleNamespace(workspace_id=43), ucs=ucs
    )

    assert result.source.status == "not_authorized"
    assert result.data is None
    db.query.assert_not_called()
    ucs.assert_not_called()


def test_dashboard_reader_uses_current_revision_projection_not_legacy_table(monkeypatch):
    _authorize(monkeypatch)
    db, ucs, queries = _harness(
        [_row(claim_id=101, claim_number=7, version_number=1, lifecycle="DRAFT")],
        total=1,
        lifecycle_rows=[("DRAFT", 1)],
        snapshots={
            (101, 1): {
                "composite_snapshot_id": "ucs-v2r:101:1:revision-1",
                "generated_at": "2026-12-06T08:00:00+00:00",
                "verification": {"available": True, "verification_state": "V2_SCORE_READY"},
            },
        },
    )

    result = adapter.read_claims_verification_summary(
        42, db=db, workspace_access=SimpleNamespace(workspace_id=42), ucs=ucs
    )

    assert result.source.status == "available"
    snapshot_query = next(query for query in queries if query.kind == "snapshots")
    assert snapshot_query.entities[0] is UCSClaimSnapshotCurrent.claim_id
    assert snapshot_query.entities[0].property.columns[0].table.name == "ucs_claim_snapshot_current"
    assert "ucs_claim_snapshots." not in " ".join(str(item) for item in snapshot_query.entities).lower()


def test_legacy_only_snapshot_is_not_promoted_to_current_dashboard_tvs(monkeypatch):
    _authorize(monkeypatch)
    db, ucs, queries = _harness(
        [_row(claim_id=101, claim_number=7, version_number=1, lifecycle="DRAFT")],
        total=1,
        lifecycle_rows=[("DRAFT", 1)],
        snapshots={},
    )

    result = adapter.read_claims_verification_summary(
        42, db=db, workspace_access=SimpleNamespace(workspace_id=42), ucs=ucs
    )

    claim = result.data.claims[0]
    assert result.source.status == "partial"
    assert claim.snapshot_status == "no_current_hash_match"
    assert claim.snapshot_reference is None
    assert claim.verification is None
    snapshot_queries = [query for query in queries if query.kind == "snapshots"]
    assert len(snapshot_queries) == 1
    assert snapshot_queries[0].entities[0] is UCSClaimSnapshotCurrent.claim_id


def test_compact_snapshot_programming_error_rolls_back_savepoint_and_emits_sqlstate(monkeypatch):
    _authorize(monkeypatch)

    class OriginalDatabaseError(Exception):
        sqlstate = "42703"
        diag = SimpleNamespace(message_primary='column "trust_projection_json" does not exist')

    failure = ProgrammingError(
        "SELECT compact snapshot projection",
        {},
        OriginalDatabaseError("column does not exist"),
    )

    db, ucs, _ = _harness(
        [_row(claim_id=101, claim_number=7, version_number=1, lifecycle="DRAFT")],
        total=1,
        lifecycle_rows=[("DRAFT", 1)],
        snapshot_error=failure,
    )
    db.bind.dialect.name = "postgresql"

    savepoint = MagicMock()
    savepoint.is_active = True
    db.connection.return_value.begin_nested.return_value = savepoint

    captured_events = []
    monkeypatch.setattr(
        dashboard_diagnostics,
        "emit_event",
        lambda stage, event, **fields: captured_events.append((stage, event, fields)),
    )

    result = adapter.read_claims_verification_summary(
        42, db=db, workspace_access=SimpleNamespace(workspace_id=42), ucs=ucs
    )

    assert result.source.status == "partial"
    assert result.source.limitation_code == "CLAIMS_TVS_SNAPSHOT_PROJECTION_UNAVAILABLE"
    assert result.data.total_logical_claims == 1
    assert result.data.lifecycle_counts == {"DRAFT": 1}
    assert len(result.data.claims) == 1
    assert result.data.snapshot_projection_status == "unavailable"
    assert result.data.claims[0].snapshot_status == "unavailable"
    assert result.data.claims[0].snapshot_reference is None
    assert result.data.claims[0].verification is None
    savepoint.rollback.assert_called_once()
    savepoint.commit.assert_not_called()

    failure_events = [
        fields
        for stage, event, fields in captured_events
        if stage == "claims.dashboard_compact_snapshot_query" and event == "query_failed"
    ]
    assert len(failure_events) == 1
    assert failure_events[0]["sqlstate"] == "42703"
    assert "trust_projection_json" in failure_events[0]["database_message"]


def test_dashboard_diagnostics_preserve_sanitized_postgres_error_details():
    safe = dashboard_diagnostics._safe_payload(
        {
            "sqlstate": "42703",
            "database_message": 'column "trust_projection_json" does not exist',
            "sql": "SELECT secret FROM private_table",
            "parameters": {"secret": "must-not-be-logged"},
        }
    )

    assert safe["sqlstate"] == "42703"
    assert safe["database_message"] == 'column "trust_projection_json" does not exist'
    assert "sql" not in safe
    assert "parameters" not in safe

