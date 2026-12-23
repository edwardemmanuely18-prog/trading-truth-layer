from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.services.public_trust_layer_v2 import commercial_entitlements


ROOT = Path(__file__).resolve().parents[2]
ARTIFACT_SERVICE = (
    ROOT
    / "backend/app/services/public_trust_layer_v2/services/artifact_service.py"
)


def test_create_artifact_uses_the_validated_reports_publish_entitlement():
    tree = ast.parse(ARTIFACT_SERVICE.read_text(encoding="utf-8"))
    function = next(
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "create_artifact"
    )

    decorator = next(
        item
        for item in function.decorator_list
        if isinstance(item, ast.Call)
        and isinstance(item.func, ast.Name)
        and item.func.id == "ptl_features_required"
    )
    assert len(decorator.args) == 1
    assert isinstance(decorator.args[0], ast.Name)
    assert decorator.args[0].id == "PTL_REPORTS_PUBLISH_KEY"

    assert not any(
        isinstance(item, ast.Call)
        and isinstance(item.func, ast.Name)
        and item.func.id == "ptl_operation_entitlement_pending"
        for item in function.decorator_list
    )



def test_reports_publish_entitlement_maps_to_the_exact_operation_resource():
    resource_mappings = (
        ROOT / "backend/app/services/entitlements_v2/resource_mappings.py"
    )
    tree = ast.parse(resource_mappings.read_text(encoding="utf-8"))
    assignment = next(
        node
        for node in tree.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "PTL_ENTITLEMENT_RESOURCE_MAPPINGS"
    )
    mappings = ast.literal_eval(assignment.value)
    assert mappings[commercial_entitlements.PTL_REPORTS_PUBLISH_KEY] == (
        "operation",
        "public_trust_layer:institutional_reports.publish",
    )


def test_reports_publish_entitlement_is_checked_for_the_requested_workspace(monkeypatch):
    checks: list[tuple[object, int, str]] = []
    monkeypatch.setattr(
        commercial_entitlements, "entitlements_v2_enabled", lambda: True
    )

    def allow_exact_entitlement(db, *, workspace_id: int, entitlement_key: str):
        checks.append((db, workspace_id, entitlement_key))

    monkeypatch.setattr(
        commercial_entitlements,
        "require_ptl_feature_entitlement",
        allow_exact_entitlement,
    )

    @commercial_entitlements.ptl_features_required(
        commercial_entitlements.PTL_REPORTS_PUBLISH_KEY
    )
    def generate(db, *, workspace_id: int):
        return {"workspace_id": workspace_id, "generated": True}

    db = object()
    assert generate(db, workspace_id=1) == {
        "workspace_id": 1,
        "generated": True,
    }
    assert checks == [
        (db, 1, commercial_entitlements.PTL_REPORTS_PUBLISH_KEY)
    ]


def test_reports_publish_entitlement_denial_blocks_generation(monkeypatch):
    monkeypatch.setattr(
        commercial_entitlements, "entitlements_v2_enabled", lambda: True
    )
    calls: list[int] = []

    def deny_exact_entitlement(db, *, workspace_id: int, entitlement_key: str):
        calls.append(workspace_id)
        raise HTTPException(
            status_code=403,
            detail={
                "code": "workspace_entitlement_denied",
                "entitlement_key": entitlement_key,
            },
        )

    monkeypatch.setattr(
        commercial_entitlements,
        "require_ptl_feature_entitlement",
        deny_exact_entitlement,
    )

    @commercial_entitlements.ptl_features_required(
        commercial_entitlements.PTL_REPORTS_PUBLISH_KEY
    )
    def generate(db, *, workspace_id: int):
        raise AssertionError("Generation must not run after entitlement denial.")

    with pytest.raises(HTTPException) as captured:
        generate(object(), workspace_id=2)

    assert captured.value.status_code == 403
    assert calls == [2]


def test_reports_publish_entitlement_guard_preserves_compatibility_when_rollout_disabled(
    monkeypatch,
):
    checks: list[int] = []
    monkeypatch.setattr(
        commercial_entitlements, "entitlements_v2_enabled", lambda: False
    )
    monkeypatch.setattr(
        commercial_entitlements,
        "require_ptl_feature_entitlement",
        lambda db, *, workspace_id, entitlement_key: checks.append(workspace_id),
    )

    @commercial_entitlements.ptl_features_required(
        commercial_entitlements.PTL_REPORTS_PUBLISH_KEY
    )
    def generate(db, *, workspace_id: int):
        return workspace_id

    assert generate(object(), workspace_id=1) == 1
    assert checks == []
