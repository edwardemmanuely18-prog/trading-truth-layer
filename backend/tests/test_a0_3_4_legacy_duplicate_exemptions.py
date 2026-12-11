from __future__ import annotations

from app.services.authorization_v2.route_policy_registry import (
    LEGACY_DUPLICATE_ROUTE_EXEMPTIONS,
    ROUTE_INVENTORY,
)
from app.services.authorization_v2.route_coverage_validator import (
    classify_duplicate_method_paths,
)


def test_four_user_designated_legacy_collision_groups_are_explicitly_registered():
    assert len(LEGACY_DUPLICATE_ROUTE_EXEMPTIONS) == 4
    rows = {row["route_id"]: row for row in ROUTE_INVENTORY}

    expected_paths = {
        ("GET", "/api/public/claims"),
        ("GET", "/api/workspaces/{workspace_id}/dashboard"),
        ("GET", "/api/workspaces/{workspace_id}/governance"),
        ("GET", "/health"),
    }
    assert {(item.method, item.path) for item in LEGACY_DUPLICATE_ROUTE_EXEMPTIONS} == expected_paths

    for item in LEGACY_DUPLICATE_ROUTE_EXEMPTIONS:
        assert len(item.route_ids) == 2
        assert item.rationale
        assert set(item.route_ids).issubset(rows)
        for route_id in item.legacy_route_ids:
            assert rows[route_id]["lifecycle_class"] == "legacy_compatibility"
            assert rows[route_id]["coverage_status"] == "legacy_compatibility_exempt"
        if item.canonical_route_id:
            canonical = rows[item.canonical_route_id]
            assert canonical["lifecycle_class"] == "canonical_v2"
            assert canonical["coverage_status"] == "v2_route_policy_registry"
            assert canonical["policy_id"]


def test_workspace_dashboard_and_governance_keep_the_v2_handler_as_canonical():
    rows = {row["route_id"]: row for row in ROUTE_INVENTORY}
    expected = {
        "/api/workspaces/{workspace_id}/dashboard": (
            "GET|/api/workspaces/{workspace_id}/dashboard|app.api.routes.dashboard.workspace_dashboard",
            "GET|/api/workspaces/{workspace_id}/dashboard|app.api.routes.workspaces.get_workspace_dashboard",
        ),
        "/api/workspaces/{workspace_id}/governance": (
            "GET|/api/workspaces/{workspace_id}/governance|app.api.routes.governance.workspace_governance_snapshot",
            "GET|/api/workspaces/{workspace_id}/governance|app.api.routes.workspaces.get_workspace_governance",
        ),
    }
    for path, (legacy_id, canonical_id) in expected.items():
        assert rows[legacy_id]["lifecycle_class"] == "legacy_compatibility"
        assert rows[canonical_id]["lifecycle_class"] == "canonical_v2"
        assert rows[canonical_id]["policy_id"]


def test_unknown_or_changed_duplicate_routes_are_not_implicitly_exempted():
    from app.main import app
    from app.services.authorization_v2.route_coverage_validator import collect_fastapi_route_records

    records = list(collect_fastapi_route_records(app))
    duplicates, exempted, unresolved = classify_duplicate_method_paths(records)
    assert len(duplicates) == 4
    assert len(exempted) == 4
    assert unresolved == ()

    target = next(row for row in records if row["path"] == "/health" and row["method"] == "GET")
    unexpected = dict(target)
    unexpected["route_id"] = "GET|/health|app.api.routes.unexpected.extra_health"
    unexpected["endpoint"] = "extra_health"
    changed_records = records + [unexpected]

    _, _, changed_unresolved = classify_duplicate_method_paths(changed_records)
    assert len(changed_unresolved) == 1
    assert changed_unresolved[0][0:2] == ("GET", "/health")


def test_mixed_v1_v2_legacy_collisions_require_v2_to_be_registered_first():
    from app.main import app
    from app.services.authorization_v2.route_coverage_validator import collect_fastapi_route_records

    records = list(collect_fastapi_route_records(app))
    positions = {row["route_id"]: index for index, row in enumerate(records)}
    mixed = [item for item in LEGACY_DUPLICATE_ROUTE_EXEMPTIONS if item.canonical_route_id]
    assert len(mixed) == 2
    for item in mixed:
        assert positions[item.canonical_route_id] < min(positions[route_id] for route_id in item.legacy_route_ids)
