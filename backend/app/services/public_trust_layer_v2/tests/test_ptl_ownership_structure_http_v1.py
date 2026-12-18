from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient


def _access(level: str):
    return SimpleNamespace(
        user_id=1701,
        effective_access=SimpleNamespace(
            domain_access={"public_trust_layer": level},
            elevated_actions=frozenset(),
        ),
    )


def test_ownership_routes_are_registered_under_existing_ptl_policies():
    from app.services.authorization_v2.route_policy_registry import ROUTE_INVENTORY, ROUTE_POLICY_REGISTRY

    expected = {
        ("GET", "/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/ownership-structure", "get_ptl_ownership_structure", "ptl.subjects.read", "read_only"),
        ("PUT", "/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/ownership-structure", "put_ptl_ownership_structure", "ptl.subjects.update", "operating"),
        ("POST", "/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/ownership-structure/submit", "post_ptl_ownership_structure_submit", "ptl.subjects.update", "operating"),
        ("POST", "/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/ownership-structure/review", "post_ptl_ownership_structure_review", "ptl.subjects.update", "operating"),
        ("POST", "/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/ownership-structure/withdraw", "post_ptl_ownership_structure_withdraw", "ptl.subjects.update", "operating"),
    }
    actual = {
        (row["method"], row["path"], row["endpoint"], row["policy_id"], row["minimum_level"])
        for row in ROUTE_INVENTORY
        if row.get("module") == "app.api.routes.public_trust_layer_v2"
        and "ownership-structure" in row.get("path", "")
    }
    assert actual == expected
    for method, path, endpoint, policy_id, minimum_level in expected:
        route_id = f"{method}|{path}|app.api.routes.public_trust_layer_v2.{endpoint}"
        assert route_id in ROUTE_POLICY_REGISTRY[policy_id].route_ids
        assert ROUTE_POLICY_REGISTRY[policy_id].minimum_level.value == minimum_level
        assert ROUTE_POLICY_REGISTRY[policy_id].scope_kind == "workspace"


def test_ownership_http_routes_enforce_read_vs_operating_and_forward_actor_scope(monkeypatch):
    from app.api.authorization_v2_deps import get_v2_workspace_authorization
    from app.api.routes import public_trust_layer_v2 as routes
    from app.core.db import get_db

    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: object()
    state = {"access": _access("read_only")}
    app.dependency_overrides[get_v2_workspace_authorization] = lambda: state["access"]
    app.dependency_overrides[routes._PTL_PROFILE_PAGE] = lambda: object()

    calls: list[tuple[str, dict]] = []

    def record(name: str):
        def handler(db, **kwargs):
            calls.append((name, kwargs))
            return {"operation": name, "workspace_id": kwargs["workspace_id"], "subject_id": str(kwargs["subject_id"])}
        return handler

    monkeypatch.setattr(routes, "get_ownership_structure", record("read"))
    monkeypatch.setattr(routes, "save_ownership_structure_draft", record("save"))
    monkeypatch.setattr(routes, "submit_ownership_structure", record("submit"))
    monkeypatch.setattr(routes, "review_ownership_structure", record("review"))
    monkeypatch.setattr(routes, "withdraw_ownership_structure", record("withdraw"))

    workspace_id = 11
    subject_id = "3b8e2f68-7bf6-4b91-a4a1-11ea5e4c2e90"
    base = f"/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/ownership-structure"
    entity_ref = str(uuid4())
    draft_body = {
        "expected_version": 0,
        "as_of_date": "2026-12-14",
        "entities": [{"entity_ref": entity_ref, "entity_type": "LEGAL_ENTITY", "display_name": "Declared Holding Entity"}],
        "relationships": [{
            "relationship_ref": str(uuid4()),
            "source_kind": "ENTITY",
            "source_entity_ref": entity_ref,
            "target_kind": "SUBJECT",
            "relationship_type": "SHAREHOLDER_OF",
            "ownership_nature": "DIRECT",
            "percentage_basis": "SHARE_CAPITAL",
            "percentage": "60.0000",
        }],
        "evidence_references": [],
    }
    write_requests = [
        ("PUT", base, draft_body),
        ("POST", base + "/submit", {
            "expected_version": 1, "attestation_confirmed": True,
            "declarant_capacity": "Authorized company officer",
            "declaration_statement": "I confirm this declaration is accurate to the best of my knowledge.",
        }),
        ("POST", base + "/review", {
            "expected_version": 2, "decision": "ACCEPTED",
            "review_reason": "Workspace review completed; source limitations remain.",
        }),
        ("POST", base + "/withdraw", {"expected_version": 3, "reason": "Test workflow closure."}),
    ]

    with TestClient(app) as client:
        read = client.get(base)
        assert read.status_code == 200
        assert read.json()["operation"] == "read"
        assert calls[-1][1]["workspace_id"] == workspace_id
        assert str(calls[-1][1]["subject_id"]) == subject_id

        # A page reader can read the section but cannot create or change a declaration.
        for method, path, body in write_requests:
            response = client.request(method, path, json=body)
            assert response.status_code == 403, (method, path, response.text)
        assert [name for name, _ in calls] == ["read"]

        # Operating PTL access permits the four declared mutation operations.
        state["access"] = _access("operating")
        for (method, path, body), expected_name in zip(write_requests, ("save", "submit", "review", "withdraw")):
            response = client.request(method, path, json=body)
            assert response.status_code == 200, (method, path, response.text)
            assert response.json()["operation"] == expected_name
            name, kwargs = calls[-1]
            assert name == expected_name
            assert kwargs["workspace_id"] == workspace_id
            assert str(kwargs["subject_id"]) == subject_id
            assert kwargs["actor_user_id"] == 1701
            assert "payload" in kwargs

    assert [name for name, _ in calls] == ["read", "save", "submit", "review", "withdraw"]
