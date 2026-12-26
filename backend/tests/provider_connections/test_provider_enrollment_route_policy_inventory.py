from __future__ import annotations

import json
from pathlib import Path


def test_provider_enrollment_routes_are_present_in_authorization_inventory():
    inventory_path = (
        Path(__file__).resolve().parents[2]
        / "app"
        / "services"
        / "authorization_v2"
        / "route_policy_inventory.json"
    )
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    routes = inventory["routes"]

    provider_routes = [
        item for item in routes
        if (
            "/provider-connections/enrollments" in str(item.get("path") or "")
            or "/provider-connectors/" in str(item.get("path") or "")
            or "/provider-enrollments" in str(item.get("path") or "")
        )
    ]

    assert len(provider_routes) == 20
    assert inventory["router_registration_count"] == 66
    assert inventory["route_registration_count"] == len(routes)
    assert inventory["unique_method_path_count"] == len({
        f'{item["method"]}|{item["path"]}' for item in routes
    })

    connector_routes = [item for item in provider_routes if "/provider-connectors/" in str(item.get("path") or "")]
    assert len(connector_routes) == 4
    assert all(item.get("security_class") in {"connector_token_bearer", "connector_pairing_challenge"}
               for item in connector_routes)
