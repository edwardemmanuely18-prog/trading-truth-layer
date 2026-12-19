import pytest
import json
from pathlib import Path
from types import SimpleNamespace

from app.api.routes.event_intelligence_v2 import (
    IdentityAdjudicationCreate,
    _authenticated_adjudicator_reference,
    router,
)


def test_event_intelligence_routes_are_workspace_scoped():
    paths = {route.path for route in router.routes}
    assert "/workspaces/{workspace_id}/event-intelligence/events" in paths
    assert "/workspaces/{workspace_id}/event-intelligence/events/{event_id}" in paths
    assert "/workspaces/{workspace_id}/event-intelligence/events/{event_id}/relationships" in paths
    assert "/workspaces/{workspace_id}/event-intelligence/identity-adjudications" in paths
    assert "/workspaces/{workspace_id}/event-intelligence/identity-candidates" in paths
    assert all("{workspace_id}" in route.path for route in router.routes)


def test_mutation_routes_are_explicit_post_operations():
    writes = {
        (route.path, tuple(sorted(route.methods or [])))
        for route in router.routes if "POST" in (route.methods or set())
    }
    assert any(path.endswith("/events") for path, _ in writes)
    assert any(path.endswith("/relationships") for path, _ in writes)
    assert any(path.endswith("/identity-adjudications") for path, _ in writes)



def test_identity_adjudication_register_has_workspace_scoped_read_route():
    paths = {
        (route.path, tuple(sorted(route.methods or [])))
        for route in router.routes
    }
    assert (
        "/workspaces/{workspace_id}/event-intelligence/identity-adjudications",
        ("GET",),
    ) in paths
    assert (
        "/workspaces/{workspace_id}/event-intelligence/identity-candidates",
        ("GET",),
    ) in paths


def test_adjudication_request_cannot_choose_authenticated_actor():
    assert "adjudicator_owner_domain" not in IdentityAdjudicationCreate.model_fields
    assert "adjudicator_object_type" not in IdentityAdjudicationCreate.model_fields
    assert "adjudicator_canonical_id" not in IdentityAdjudicationCreate.model_fields
    assert "decided_at" not in IdentityAdjudicationCreate.model_fields
    assert IdentityAdjudicationCreate.model_config.get("extra") == "forbid"


def test_final_adjudicator_reference_is_derived_from_authenticated_principal():
    access = SimpleNamespace(
        context=SimpleNamespace(
            principal=SimpleNamespace(
                kind=SimpleNamespace(value="internal_user"),
                principal_id="usr-verified-17",
            )
        )
    )
    assert _authenticated_adjudicator_reference(access) == {
        "adjudicator_owner_domain": "AUTHORIZATION_V2",
        "adjudicator_object_type": "INTERNAL_USER",
        "adjudicator_canonical_id": "usr-verified-17",
    }


def test_event_intelligence_authorization_inventories_are_complete():
    backend_root = Path(__file__).resolve().parents[1]
    page_inventory = json.loads(
        (backend_root / "app/services/authorization_v2/page_access_inventory.json").read_text(encoding="utf-8")
    )
    route_inventory = json.loads(
        (backend_root / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8")
    )
    page_rows = {row["page_id"]: row for row in page_inventory["pages"]}
    assert not any("/trust-intelligence/event-intelligence" in row["page_id"] for row in page_rows.values())
    assert page_inventory["page_count"] == len(page_inventory["pages"])

    expected_routes = {
        ("GET", "/api/workspaces/{workspace_id}/event-intelligence/events"),
        ("POST", "/api/workspaces/{workspace_id}/event-intelligence/events"),
        ("GET", "/api/workspaces/{workspace_id}/event-intelligence/events/{event_id}"),
        ("POST", "/api/workspaces/{workspace_id}/event-intelligence/events/{event_id}/relationships"),
        ("GET", "/api/workspaces/{workspace_id}/event-intelligence/identity-adjudications"),
        ("POST", "/api/workspaces/{workspace_id}/event-intelligence/identity-adjudications"),
        ("GET", "/api/workspaces/{workspace_id}/event-intelligence/identity-candidates"),
    }
    rows = [row for row in route_inventory["routes"] if row["module"] == "app.api.routes.event_intelligence_v2"]
    assert expected_routes == {(row["method"], row["path"]) for row in rows}
    assert route_inventory["route_registration_count"] == len(route_inventory["routes"])
    assert route_inventory["unique_method_path_count"] == len({
        (row["method"], row["path"]) for row in route_inventory["routes"]
    })
    assert all(row["required_entitlement_key"] == "feature.trust_intelligence.page.material_change.access" for row in rows)
    assert all("_MATERIAL_CHANGE_PAGE_ACCESS" in row["dependencies"] for row in rows)



def test_final_adjudication_rejects_non_human_principal():
    from fastapi import HTTPException

    access = SimpleNamespace(
        context=SimpleNamespace(
            principal=SimpleNamespace(
                kind=SimpleNamespace(value="API_CLIENT"),
                principal_id="client-verified-3",
            )
        )
    )
    with pytest.raises(HTTPException) as raised:
        _authenticated_adjudicator_reference(access)
    assert raised.value.status_code == 403
    assert raised.value.detail["code"] == "human_adjudicator_required"
