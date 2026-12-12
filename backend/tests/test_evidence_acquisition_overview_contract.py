from __future__ import annotations

from types import SimpleNamespace

from app.api.routes import evidence_acquisition


def test_overview_keeps_process_runtime_connections_separate_from_persisted_connections(
    monkeypatch,
):
    projection = {
        "workspace_connections": [
            {
                "engine": "desktop",
                "provider": "ibkr",
                "provider_type": "Broker API",
                "registry_registered": True,
                "certified": True,
                "registry_state": "registered",
                "configured_connections": 3,
                "connected_connections": 2,
                "healthy_connections": 1,
                "synchronizing_connections": 0,
                "failed_connections": 0,
                "verified_connections": 1,
                "synchronization_count": 5,
                "successful_synchronizations": 4,
                "failed_synchronizations": 1,
                "evidence_packages": 9,
                "latest_synchronization": None,
                "latest_connection_record_updated_at": None,
            }
        ],
        "provider_definitions": [
            {
                "name": "ibkr",
                "engine": "desktop",
                "provider_type": "Broker API",
                "registry_registered": True,
                "certified": True,
                "registry_state": "registered",
            }
        ],
        "entitled_engines": {
            "desktop": True,
            "gateway": False,
            "financial": False,
        },
        "evidence_registry": {"registered_records": 9},
    }

    monkeypatch.setattr(
        evidence_acquisition,
        "_workspace_projection",
        lambda workspace_id, *, service, db: projection,
    )

    service = SimpleNamespace(
        overview=lambda: {
            "runtime": {
                "state": "running",
                "registered_engines": 2,
                "running_engines": 2,
                "active_connections": 7,
                "synchronization_jobs": 4,
            },
            "engines": {},
            "bridge": {"healthy": True},
        }
    )

    endpoint = getattr(
        evidence_acquisition.overview,
        "__wrapped__",
        evidence_acquisition.overview,
    )
    result = endpoint(workspace_id=41, service=service, db=object())

    assert result["runtime"]["active_connections"] == 7
    assert result["summary"]["connected_connections"] == 2
    assert result["providers"]["connected_connections"] == 2
    assert result["engines"]["desktop"]["connected_connections"] == 2

def test_overview_route_is_registered_once_and_targets_workspace_overview_handler():
    matching_routes = [
        route
        for route in evidence_acquisition.router.routes
        if getattr(route, "path", "").endswith("/evidence-acquisition/overview")
        and "GET" in (getattr(route, "methods", None) or set())
    ]

    assert len(matching_routes) == 1
    assert matching_routes[0].endpoint.__name__ == "overview"
