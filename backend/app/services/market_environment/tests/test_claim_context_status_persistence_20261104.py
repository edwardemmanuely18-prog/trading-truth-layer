from app.services.market_environment.models.claim_context import MarketEnvironmentClaimContextSnapshot
from app.services.market_environment.context.context_resolver import ClaimMarketContextResolver


def test_context_status_column_allows_long_point_in_time_status():
    column = MarketEnvironmentClaimContextSnapshot.__table__.c.context_status
    assert column.type.length == 64
    status = "NO_POINT_IN_TIME_ELIGIBLE_OBSERVATIONS"
    assert len(status) <= column.type.length


def test_context_resolution_statuses_fit_persistence_column():
    statuses = (
        "SCOPE_PERIOD_NOT_ESTABLISHED",
        "RELEVANCE_NOT_RESOLVED",
        "NO_POINT_IN_TIME_ELIGIBLE_OBSERVATIONS",
        "AVAILABLE",
    )
    limit = MarketEnvironmentClaimContextSnapshot.__table__.c.context_status.type.length
    assert all(len(status) <= limit for status in statuses)


def test_snapshot_service_flushes_without_committing_request_transaction(monkeypatch):
    from datetime import date
    from types import SimpleNamespace

    from app.services.market_environment.context.market_scope import scope_identity
    import app.services.market_environment.context.context_snapshot_service as snapshot_module

    claim_context = SimpleNamespace(
        workspace_id=1,
        claim_id=58,
        version_number=1,
        claim_type="TRADING",
        claim_name="Test claim",
        question="How did the strategy perform?",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 31),
        asset_classes=("FX",),
        symbols=("EURUSD",),
        currencies=("USD",),
        jurisdictions=("US",),
        strategies=("Trend",),
    )
    claim_context.market_scope_identity = scope_identity(claim_context)

    class FakeScopeAdapter:
        def from_claim(self, _claim):
            return claim_context

    class FakeRelevance:
        def resolve(self, _context):
            return {"status": "RESOLVED", "dimension_codes": ["MONETARY_POLICY"]}

    class FakeResolver:
        def __init__(self, _db):
            pass

        def resolve(self, _context, _relevance):
            return {
                "status": "NO_POINT_IN_TIME_ELIGIBLE_OBSERVATIONS",
                "observations": [],
                "states": [],
            }

    class FakeResult:
        def __init__(self, value):
            self.value = value

        def scalar_one(self):
            return self.value

    class FakeDB:
        def __init__(self):
            self.execute_calls = 0
            self.added = []
            self.flush_calls = 0
            self.commit_calls = 0

        def execute(self, _statement):
            self.execute_calls += 1
            return FakeResult(58 if self.execute_calls == 1 else 0)

        def add(self, row):
            self.added.append(row)

        def flush(self):
            self.flush_calls += 1

        def commit(self):
            self.commit_calls += 1
            raise AssertionError("Snapshot service must leave commit ownership to the API transaction.")

    monkeypatch.setattr(snapshot_module, "ClaimScopeAdapter", FakeScopeAdapter)
    monkeypatch.setattr(snapshot_module, "RelevanceResolver", FakeRelevance)
    monkeypatch.setattr(snapshot_module, "ClaimMarketContextResolver", FakeResolver)

    db = FakeDB()
    row = snapshot_module.ClaimContextSnapshotService(db).materialize(object())

    assert row.context_status == "NO_POINT_IN_TIME_ELIGIBLE_OBSERVATIONS"
    assert row.snapshot_version == 1
    expected_scope_code, expected_scope_descriptor = scope_identity(claim_context)
    assert row.market_scope_code == expected_scope_code
    assert row.context_payload["claim"]["market_scope"] == expected_scope_descriptor
    assert db.added == [row]
    assert db.flush_calls == 1
    assert db.commit_calls == 0
