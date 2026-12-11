from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import column
from sqlalchemy.dialects import postgresql, sqlite

from app.models.ucs_claim import UCSClaim
from app.models.ucs_claim_snapshot_revision import UCSClaimSnapshotCurrent
from app.schemas.dashboard_v2 import DashboardClaimsVerificationOversightData
from app.services.dashboard_v2 import claims_verification as adapter


class FakeQuery:
    def __init__(self, kind: str, *, scalar_value: int = 0, rows=()):
        self.kind = kind
        self.scalar_value = scalar_value
        self.rows = list(rows)
        self.filters = []
        self.joins = []
        self.group_bys = []
        self.selected_entities = []

    def filter(self, *conditions):
        self.filters.extend(conditions)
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

    def with_entities(self, *entities):
        self.selected_entities.extend(entities)
        return self

    def scalar(self):
        if self.kind != "current":
            raise AssertionError(f"Unexpected scalar query: {self.kind}")
        return self.scalar_value

    def all(self):
        if self.kind not in {"lifecycle", "claim_type"}:
            raise AssertionError(f"Unexpected aggregate query: {self.kind}")
        return self.rows


def _summary_harness(monkeypatch, *, workspace_id=42, total=3, lifecycle_rows=None, claim_type_rows=None):
    queries = []
    db = MagicMock()
    db.bind = SimpleNamespace(dialect=sqlite.dialect())

    def selected_entity_name(entity):
        """Return the SQLAlchemy selected-column name for raw or labeled entities."""
        return getattr(entity, "name", None) or getattr(entity, "key", None)

    def query_factory(*entities):
        # _latest_version_subquery intentionally labels both selected columns.
        # Compare their SQLAlchemy expression names rather than object identity:
        # Label objects are not the same Python object as mapped attributes.
        if (
            len(entities) == 2
            and selected_entity_name(entities[0]) == "claim_number"
            and selected_entity_name(entities[1]) == "current_version_number"
        ):
            query = FakeQuery("latest")
        elif len(entities) == 1 and entities[0] is UCSClaim:
            query = FakeQuery("current", scalar_value=total)
        elif len(entities) == 2 and entities[0] is UCSClaim.lifecycle:
            query = FakeQuery("lifecycle", rows=lifecycle_rows if lifecycle_rows is not None else [("DRAFT", 2), ("LOCKED", 1)])
        elif len(entities) == 2 and entities[0] is UCSClaim.claim_type:
            query = FakeQuery("claim_type", rows=claim_type_rows if claim_type_rows is not None else [("TRADING", 2), ("RISK", 1)])
        else:
            raise AssertionError(f"Unexpected query entities: {entities!r}")
        query.entities = entities
        queries.append(query)
        return query

    db.query.side_effect = query_factory
    db.connection.return_value.begin_nested.return_value = MagicMock(is_active=True)
    monkeypatch.setattr(adapter, "_CLAIMS_READ_ACCESS", lambda access, session: None)
    monkeypatch.setattr(
        adapter,
        "_current_snapshot_projection_metrics",
        lambda session, *, workspace_id, latest_versions: (
            1, 1, {"V2_SCORE_READY": 1}, {"DEVELOPING": 1}
        ),
    )
    monkeypatch.setattr(
        adapter,
        "_snapshot_revision_status_metrics",
        lambda session, *, workspace_id, latest_versions: (
            {
                "NO_IMMUTABLE_REVISION": max(total - 2, 0),
                "CANONICAL_CLAIM_HASH_UNAVAILABLE": 0,
                "CURRENT_HASH_MATCH": 1,
                "LATEST_REVISION_HASH_MISMATCH": 1 if total >= 2 else 0,
            },
            min(total, 2),
            1 if total >= 1 else 0,
        ),
    )
    result = adapter.read_claims_verification_oversight_summary(
        workspace_id,
        db=db,
        workspace_access=SimpleNamespace(workspace_id=workspace_id),
    )
    return result, db, queries


def test_oversight_summary_returns_workspace_wide_aggregates_without_claim_records(monkeypatch):
    result, db, queries = _summary_harness(monkeypatch)

    assert result.source.status == "partial"
    assert result.source.domain == "claim_operations_tvs"
    assert result.source.source_reference.endswith("+CURRENT_LOGICAL_CLAIM_OVERSIGHT_SUMMARY")
    assert result.data.total_logical_claims == 3
    assert result.data.lifecycle_counts == {"DRAFT": 2, "LOCKED": 1}
    assert result.data.claim_type_counts == {"TRADING": 2, "RISK": 1}
    assert result.data.current_hash_matched_snapshot_count == 1
    assert result.data.no_current_hash_matched_snapshot_count == 2
    assert result.data.snapshot_revision_status_counts == {
        "NO_IMMUTABLE_REVISION": 1,
        "CANONICAL_CLAIM_HASH_UNAVAILABLE": 0,
        "CURRENT_HASH_MATCH": 1,
        "LATEST_REVISION_HASH_MISMATCH": 1,
    }
    assert result.data.no_immutable_revision_count == 1
    assert result.data.latest_revision_hash_mismatch_count == 1
    assert result.data.canonical_claim_hash_unavailable_count == 0
    assert result.data.current_claim_hash_missing_count == 1
    assert result.data.legacy_snapshot_reference_count == 2
    assert result.data.tvs_available_count == 1
    assert result.data.verification_state_counts == {"V2_SCORE_READY": 1}
    assert result.data.verification_band_counts == {"DEVELOPING": 1}
    assert result.data.snapshot_projection_status == "available"

    # The latest-version subquery is embedded in the current count and grouped
    # reads. No detail page query, filtered count, pagination or per-record
    # hydration is part of this institutional summary contract.
    assert [query.kind for query in queries] == ["latest", "current", "lifecycle", "claim_type"]
    assert all(any("workspace_id" in str(item) for item in query.filters) for query in queries)
    assert not hasattr(result.data, "records")
    assert not hasattr(result.data, "pagination")
    assert not hasattr(result.data, "applied_filters")


def test_oversight_summary_fails_closed_when_lifecycle_distribution_does_not_reconcile(monkeypatch):
    result, _db, _queries = _summary_harness(monkeypatch, total=4)

    assert result.source.status == "unavailable"
    assert result.source.limitation_code == "CLAIMS_TVS_OVERSIGHT_READ_FAILED"
    assert result.data is None


def test_oversight_summary_fails_closed_when_claim_type_distribution_does_not_reconcile(monkeypatch):
    result, _db, _queries = _summary_harness(
        monkeypatch, total=4, lifecycle_rows=[("DRAFT", 2), ("LOCKED", 2)]
    )

    assert result.source.status == "unavailable"
    assert result.data is None


def test_oversight_summary_denies_workspace_mismatch_before_database_reads(monkeypatch):
    monkeypatch.setattr(adapter, "_CLAIMS_READ_ACCESS", lambda access, db: None)
    db = MagicMock()

    result = adapter.read_claims_verification_oversight_summary(
        42,
        db=db,
        workspace_access=SimpleNamespace(workspace_id=43),
    )

    assert result.source.status == "not_authorized"
    assert result.data is None
    db.query.assert_not_called()


def test_oversight_summary_claim_access_denial_prevents_database_reads(monkeypatch):
    def deny(_access, _db):
        raise HTTPException(status_code=403, detail="denied")

    monkeypatch.setattr(adapter, "_CLAIMS_READ_ACCESS", deny)
    db = MagicMock()

    result = adapter.read_claims_verification_oversight_summary(
        42,
        db=db,
        workspace_access=SimpleNamespace(workspace_id=42),
    )

    assert result.source.status == "not_authorized"
    assert result.data is None
    db.query.assert_not_called()


@pytest.mark.parametrize("workspace_id", [0, -1, True, "42", None])
def test_oversight_summary_rejects_invalid_workspace_ids_before_database_reads(monkeypatch, workspace_id):
    monkeypatch.setattr(adapter, "_CLAIMS_READ_ACCESS", lambda access, db: None)
    db = MagicMock()
    with pytest.raises(ValueError):
        adapter.read_claims_verification_oversight_summary(
            workspace_id,
            db=db,
            workspace_access=SimpleNamespace(workspace_id=workspace_id),
        )
    db.query.assert_not_called()


def test_tvs_json_scalar_reads_use_dialect_specific_scalar_expressions():
    pg_db = SimpleNamespace(bind=SimpleNamespace(dialect=postgresql.dialect()))
    sqlite_db = SimpleNamespace(bind=SimpleNamespace(dialect=sqlite.dialect()))

    pg_expression = adapter._tvs_json_text_expression(pg_db, "verification_state")
    sqlite_expression = adapter._tvs_json_text_expression(sqlite_db, "verification_state")

    assert "jsonb_extract_path_text" in str(pg_expression.compile(dialect=postgresql.dialect()))
    sqlite_sql = str(sqlite_expression.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
    assert "json_extract" in sqlite_sql
    assert "$.verification.verification_state" in sqlite_sql
    assert "trust_projection_json" in str(pg_expression)


def test_dashboard_summary_dto_forbids_record_level_and_pagination_fields():
    data = DashboardClaimsVerificationOversightData(
        total_logical_claims=2,
        lifecycle_counts={"DRAFT": 1, "LOCKED": 1},
        claim_type_counts={"TRADING": 2},
        current_hash_matched_snapshot_count=0,
        no_current_hash_matched_snapshot_count=2,
        snapshot_revision_status_counts={
            "NO_IMMUTABLE_REVISION": 2,
            "CANONICAL_CLAIM_HASH_UNAVAILABLE": 0,
            "CURRENT_HASH_MATCH": 0,
            "LATEST_REVISION_HASH_MISMATCH": 0,
        },
        no_immutable_revision_count=2,
        latest_revision_hash_mismatch_count=0,
        canonical_claim_hash_unavailable_count=0,
        current_claim_hash_missing_count=1,
        legacy_snapshot_reference_count=1,
        tvs_available_count=0,
        verification_state_counts={},
        verification_band_counts={},
        snapshot_projection_status="available",
    )

    assert data.total_logical_claims == 2
    assert "records" not in data.model_fields
    assert "pagination" not in data.model_fields
    with pytest.raises(ValidationError):
        DashboardClaimsVerificationOversightData(
            **data.model_dump(),
            records=[],
        )


def test_oversight_route_inventory_remains_read_only_and_workspace_scoped():
    root = Path(__file__).resolve().parents[2]
    inventory_path = root / "app" / "services" / "authorization_v2" / "route_policy_inventory.json"
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    route = next(
        row for row in inventory["routes"]
        if row.get("endpoint") == "get_claims_verification_oversight_v2"
    )
    assert route["method"] == "GET"
    assert route["policy_id"] == "workspace.dashboard.read"
    assert route["minimum_level"] == "read_only"
    assert route["security_class"] == "workspace_user"
    assert route["dependencies"] == ["require_route_policy(workspace.dashboard.read)"]
    assert route["lifecycle_class"] == "canonical_v2"


def test_claims_oversight_dashboard_uses_institutional_shell_and_domain_drilldowns():
    root = Path(__file__).resolve().parents[3]
    page = (
        root / "frontend" / "src" / "app" / "workspace" / "[workspaceId]"
        / "dashboard" / "claims-verification-oversight" / "page.tsx"
    ).read_text(encoding="utf-8")
    api = (root / "frontend" / "src" / "lib" / "dashboard-v2-api.ts").read_text(encoding="utf-8")

    assert 'bg-slate-950' in page
    assert 'Workspace / {workspaceId' in page
    assert 'Read only' in page
    assert 'Refresh oversight' in page
    assert 'Claims oversight navigation' in page
    assert 'Current claims ≠ TVS availability' in page
    assert 'Claim lifecycle' in page
    assert 'Claim-type composition' in page
    assert 'Current snapshot provenance' in page
    assert 'Persisted TVS verification posture' in page
    assert 'source_reference' in page
    assert 'claim-operations/library' in page
    assert 'claim-operations`' in page

    # Record search, filters, record cards and pagination belong in Claim Operations.
    for forbidden in ('Search Claims', 'Current logical-claim filters', 'data.records', 'Previous', 'pagination.', 'submittedQuery', 'page_size'):
        assert forbidden not in page
    assert 'DashboardClaimsOversightPagination' not in api
    assert 'DashboardClaimsVerificationOversightFilters' not in api


def test_institutional_overview_keeps_snapshot_attention_aggregate_only_and_adds_domain_drilldowns():
    root = Path(__file__).resolve().parents[3]
    overview = (root / "frontend" / "src" / "components" / "dashboard-v2" / "InstitutionalOverviewClient.tsx").read_text(encoding="utf-8")

    assert 'function SnapshotIntegritySummary' in overview
    assert 'claims.claims.filter' in overview
    assert 'claim.name' not in overview[overview.index('function SnapshotIntegritySummary'):overview.index('function LoadingPanel')]
    assert 'Open domain' in overview
    assert '/evidence-acquisition' in overview
    assert '/evidence-explorer' in overview
    assert '/claim-operations' in overview
    assert '/trust-intelligence' in overview
    assert '/market-environment' in overview
    assert 'overview-domain-signals' not in overview
    assert 'overview-portfolio-integrity' not in overview
    assert 'Leading providers' not in overview
