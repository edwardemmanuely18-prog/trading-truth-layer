from app.api.routes.event_intelligence_v2 import router


def test_event_intelligence_routes_are_workspace_scoped():
    paths = {route.path for route in router.routes}
    assert "/workspaces/{workspace_id}/event-intelligence/events" in paths
    assert "/workspaces/{workspace_id}/event-intelligence/events/{event_id}" in paths
    assert "/workspaces/{workspace_id}/event-intelligence/events/{event_id}/relationships" in paths
    assert "/workspaces/{workspace_id}/event-intelligence/identity-adjudications" in paths
    assert all("{workspace_id}" in route.path for route in router.routes)


def test_mutation_routes_are_explicit_post_operations():
    writes = {
        (route.path, tuple(sorted(route.methods or [])))
        for route in router.routes if "POST" in (route.methods or set())
    }
    assert any(path.endswith("/events") for path, _ in writes)
    assert any(path.endswith("/relationships") for path, _ in writes)
    assert any(path.endswith("/identity-adjudications") for path, _ in writes)
