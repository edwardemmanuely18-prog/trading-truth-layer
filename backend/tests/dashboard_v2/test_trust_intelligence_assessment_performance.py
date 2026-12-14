from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from app.api.routes import trust_intelligence_v2 as ti_route
from app.services.dashboard_v2.diagnostics import diagnostic_operation
from app.services.temporal_trust_v2.service import TemporalTrustService


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return list(self._rows)


class _AggregateDB:
    def __init__(self, rows):
        self.rows = rows
        self.sql = None
        self.params = None

    def execute(self, statement, params):
        self.sql = str(statement)
        self.params = params
        return _Result(self.rows)


def test_dashboard_temporal_state_summary_groups_in_database_without_loading_records():
    newest = datetime(2026, 12, 12, 2, 0, tzinfo=timezone.utc)
    older = datetime(2026, 12, 10, 2, 0, tzinfo=timezone.utc)
    db = _AggregateDB(
        [
            ("NOT_REQUIRED", 3, 0, 0, 3, older),
            ("NOT_SUPPLIED", 1, 0, 0, 0, None),
            ("REVALIDATION_REQUIRED", 2, 2, 2, 0, newest),
        ]
    )

    result = TemporalTrustService(db).get_workspace_dashboard_state_summary(
        workspace_id=17
    )

    assert db.params == {"workspace_id": 17}
    assert "GROUP BY" in db.sql
    assert "LIMIT 10000" not in db.sql
    assert "claim_id, version_number" not in db.sql

    determination = result["determination"]
    assert determination["state"] == "REQUIRED"
    assert determination["required"] is True
    assert determination["determination_established"] is True
    assert determination["temporal_state_count"] == 6
    assert determination["required_state_count"] == 2
    assert determination["flagged_state_count"] == 2
    assert determination["explicit_not_required_count"] == 3

    distribution = result["temporal_state_distribution"]
    assert distribution["population_count"] == 6
    assert distribution["state_distribution"] == {
        "NOT_REQUIRED": 3,
        "NOT_SUPPLIED": 1,
        "REVALIDATION_REQUIRED": 2,
    }
    assert distribution["latest_state_updated_at"] == newest.isoformat()
    assert "state_records" not in distribution


def test_dashboard_temporal_state_summary_does_not_infer_empty_state():
    db = _AggregateDB([])

    result = TemporalTrustService(db).get_workspace_dashboard_state_summary(
        workspace_id=17
    )

    assert result["determination"]["state"] == "NOT_ESTABLISHED"
    assert result["determination"]["required"] is None
    assert result["determination"]["determination_established"] is False
    assert result["temporal_state_distribution"]["status"] == "NOT_ESTABLISHED"
    assert result["temporal_state_distribution"]["population_count"] == 0


def test_dashboard_temporal_summary_uses_only_workspace_aggregates(monkeypatch):
    calls = []

    class _FakeTemporalTrust:
        def __init__(self, db):
            calls.append(("init", db))

        def get_workspace_event_diagnostics(self, *, workspace_id):
            calls.append(("events", workspace_id))
            return {
                "total_event_count": 4,
                "state_observation_count": 1,
                "analytical_observation_count": 2,
                "formal_event_count": 1,
                "material_event_count": 1,
            }

        def get_workspace_revalidation_request_diagnostics(self, *, workspace_id):
            calls.append(("requests", workspace_id))
            return {
                "total_count": 3,
                "status_counts": {"OPEN": 1, "COMPLETED": 2},
            }

        def get_workspace_dashboard_state_summary(self, *, workspace_id):
            calls.append(("state_summary", workspace_id))
            return {
                "determination": {
                    "state": "NOT_ESTABLISHED",
                    "required": None,
                    "determination_established": False,
                    "temporal_state_count": 0,
                    "basis": "NO_EXPLICIT_REVALIDATION_DETERMINATION",
                },
                "temporal_state_distribution": {
                    "source": "TTL_CLAIM_TEMPORAL_STATE_CANONICAL_LEDGER",
                    "owner": "TEMPORAL_TRUST",
                    "population_count": 0,
                    "state_distribution": {},
                    "latest_state_updated_at": None,
                    "status": "NOT_ESTABLISHED",
                    "basis": "AGGREGATE_PERSISTED_CURRENT_STATE_GROUP_COUNTS",
                },
            }

    monkeypatch.setattr(ti_route, "TemporalTrustService", _FakeTemporalTrust)

    result = ti_route._build_revalidation_workspace_dashboard_summary(
        workspace_id=17,
        db=object(),
    )

    assert [call[0] for call in calls] == [
        "init",
        "events",
        "requests",
        "state_summary",
    ]
    assert result["determination_state"] == "REQUIRED"
    assert result["required"] is True
    assert result["trigger_event_count"] == 1
    assert result["material_event_count"] == 1
    assert result["request_count"] == 3
    assert result["open_request_count"] == 1
    assert result["status"] == "AVAILABLE"
    assert result["read_mode"] == "DASHBOARD_WORKSPACE_AGGREGATE_SUMMARY"

    # The compact Dashboard result deliberately excludes specialist registers.
    for key in (
        "trigger_events",
        "requests",
        "affected_claims",
        "case_register",
        "temporal_lineage",
        "graph",
        "evidence_obligations",
    ):
        assert key not in result

    assert any("not reported" in item.lower() for item in result["limitations"])


def test_dashboard_resolver_selects_summary_mode_without_full_register_builder(monkeypatch):
    monkeypatch.setattr(
        ti_route,
        "resolve_trust_intelligence_domain",
        lambda **kwargs: {"workspace_id": kwargs["workspace_id"]},
    )
    monkeypatch.setattr(
        ti_route,
        "_build_revalidation_workspace_dashboard_summary",
        lambda **kwargs: {
            "workspace_id": kwargs["workspace_id"],
            "read_mode": "DASHBOARD_WORKSPACE_AGGREGATE_SUMMARY",
        },
    )

    def _full_register_must_not_run(**kwargs):
        raise AssertionError("Dashboard must not construct the full Temporal Trust register.")

    monkeypatch.setattr(
        ti_route,
        "_build_revalidation_workspace_operations",
        _full_register_must_not_run,
    )

    result = ti_route._resolve_domain(
        workspace_id=17,
        claim_id=None,
        version_number=None,
        access=SimpleNamespace(workspace_id=17),
        db=object(),
        ucs=object(),
        include_workspace_claim_monitoring=False,
        include_workspace_temporal_monitoring=True,
        workspace_temporal_summary_only=True,
    )

    assert result["workspace_temporal_monitoring"]["read_mode"] == (
        "DASHBOARD_WORKSPACE_AGGREGATE_SUMMARY"
    )


def test_dashboard_ti_overview_requests_aggregate_temporal_summary(monkeypatch):
    captured = {}

    def _fake_resolve(**kwargs):
        captured.update(kwargs)
        return {"workspace_id": kwargs["workspace_id"]}

    monkeypatch.setattr(ti_route, "_resolve_domain", _fake_resolve)
    monkeypatch.setattr(
        ti_route,
        "_has_advanced_ti_entitlement",
        lambda **kwargs: True,
    )

    result = ti_route.get_trust_intelligence_dashboard_overview(
        workspace_id=17,
        access=SimpleNamespace(workspace_id=17),
        db=object(),
        ucs=object(),
    )

    assert result["workspace_id"] == 17
    assert captured["include_workspace_claim_monitoring"] is False
    assert captured["workspace_temporal_summary_only"] is True
    assert result["dashboard_projection"]["mode"] == "ADVANCED"


def test_assessment_endpoint_is_enabled_for_request_scoped_diagnostics():
    operation = diagnostic_operation(
        "GET",
        "/api/workspaces/17/dashboard/v2/trust-intelligence-assessment",
    )

    assert operation == "dashboard.trust_intelligence_assessment"
    assert diagnostic_operation(
        "POST",
        "/api/workspaces/17/dashboard/v2/trust-intelligence-assessment",
    ) is None
    assert diagnostic_operation(
        "GET",
        "/api/workspaces/17/dashboard/v2/unapproved-route",
    ) is None
