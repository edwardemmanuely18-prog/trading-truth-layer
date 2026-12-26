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

    assert len(provider_routes) == 11
    assert inventory["router_registration_count"] == 64
    assert inventory["route_registration_count"] == len(routes)
    assert inventory["unique_method_path_count"] == len({
        f'{item["method"]}|{item["path"]}' for item in routes
    })

    connector_routes = [item for item in provider_routes if "/provider-connectors/" in str(item.get("path") or "")]
    assert len(connector_routes) == 0
    assert all("/ctrader/" in str(item.get("path") or "") for item in provider_routes if "ctrader" in str(item.get("path") or ""))
