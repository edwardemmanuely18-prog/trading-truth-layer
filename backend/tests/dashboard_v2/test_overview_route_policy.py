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


def test_overview_route_uses_canonical_v2_membership_and_rls_scope():
    from app.api.routes.dashboard_v2 import _DASHBOARD_READ, _require_workspace_member_scope, router
    from app.core.db import get_db

    route = next(
        item for item in router.routes
        if getattr(item, "path", None) == "/workspaces/{workspace_id}/dashboard/v2/overview"
    )
    assert route.endpoint.__name__ == "get_institutional_overview_v2"
    assert getattr(route.endpoint, "__wrapped__", None) is not None
    # Dashboard V2 policy resolution already verifies active workspace membership,
    # workspace operational state, effective member access and RLS context.
    # Do not repeat the legacy membership/lifecycle query on this route.
    assert not any(dep.call is _require_workspace_member_scope for dep in route.dependant.dependencies)
    assert any(dep.call is _DASHBOARD_READ for dep in route.dependant.dependencies)
    assert any(dep.call is get_db for dep in route.dependant.dependencies)

def test_trust_intelligence_assessment_route_is_read_only_and_reuses_dashboard_policy():
    from app.api.routes.dashboard_v2 import _DASHBOARD_READ, _require_workspace_member_scope
    from app.core.db import get_db
    from app.schemas.dashboard_v2 import DashboardTrustIntelligenceAssessmentResponse

    route = next(
        item for item in router.routes
        if getattr(item, "path", None) == "/workspaces/{workspace_id}/dashboard/v2/trust-intelligence-assessment"
    )

    assert route.methods == {"GET"}
    assert route.response_model is DashboardTrustIntelligenceAssessmentResponse
    assert route.endpoint.__name__ == "get_trust_intelligence_assessment_v2"
    assert getattr(route.endpoint, "__wrapped__", None) is not None
    assert _DASHBOARD_READ.__name__ == "require_route_policy_workspace_dashboard_read"
    # The V2 Dashboard policy already verifies workspace membership, operational
    # state, member assignment, capability and RLS context. The assessment route
    # must not repeat the legacy membership/operational gate.
    assert not any(dep.call is _require_workspace_member_scope for dep in route.dependant.dependencies)
    assert any(dep.call is _DASHBOARD_READ for dep in route.dependant.dependencies)
    assert any(dep.call is get_db for dep in route.dependant.dependencies)

    policy = get_route_policy("workspace.dashboard.read")
    assert policy.domain.value == "dashboard"
    assert policy.minimum_level.value == "read_only"
    assert policy.scope_kind == "workspace"
