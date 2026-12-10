from app.api.routes.dashboard_v2 import _DASHBOARD_READ, router
from app.schemas.dashboard_v2 import DashboardOverviewProjection
from app.services.authorization_v2.route_policy_registry import get_route_policy


def test_overview_route_is_get_only_and_uses_canonical_dashboard_read_policy():
    route = next(
        item
        for item in router.routes
        if getattr(item, "path", None) == "/workspaces/{workspace_id}/dashboard/v2/overview"
    )

    assert route.methods == {"GET"}
    assert route.response_model is DashboardOverviewProjection
    assert _DASHBOARD_READ.__name__ == "require_route_policy_workspace_dashboard_read"

    policy = get_route_policy("workspace.dashboard.read")
    assert policy.domain.value == "dashboard"
    assert policy.minimum_level.value == "read_only"
    assert policy.scope_kind == "workspace"


def test_overview_route_uses_verified_workspace_rls_context_and_member_scope():
    from app.api.routes.dashboard_v2 import _require_workspace_member_scope, router
    from app.core.db import get_db

    route = next(
        item for item in router.routes
        if getattr(item, "path", None) == "/workspaces/{workspace_id}/dashboard/v2/overview"
    )
    assert route.endpoint.__name__ == "get_institutional_overview_v2"
    assert getattr(route.endpoint, "__wrapped__", None) is not None
    assert any(dep.call is _require_workspace_member_scope for dep in route.dependant.dependencies)
    assert any(dep.call is get_db for dep in route.dependant.dependencies)
