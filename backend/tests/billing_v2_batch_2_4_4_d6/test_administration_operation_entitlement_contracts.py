from __future__ import annotations

import ast
from pathlib import Path

from app.services.entitlements_v2.resource_mappings import (
    ADMINISTRATION_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _function_source(path: Path, function_name: str) -> str:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    node = next(
        item for item in tree.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
        and item.name == function_name
    )
    return ast.get_source_segment(source, node) or ""


def test_administration_operation_mappings_are_exact_and_registered():
    expected = {
        "feature.administration.members.manage": (
            "operation", "feature.administration.members.manage"
        ),
        "feature.administration.roles.configure": (
            "operation", "feature.administration.roles.configure"
        ),
        "feature.administration.workspace.manage": (
            "operation", "workspace.billing_account.additional_workspace.create"
        ),
    }
    assert ADMINISTRATION_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS == expected
    for key, resource in expected.items():
        assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[key] == resource


def test_member_mutations_keep_page_gate_and_add_manage_operation_gate():
    path = BACKEND_ROOT / "app/api/routes/members_v2.py"
    expected_functions = (
        "update_workspace_member_identity_v2",
        "update_workspace_member_lifecycle_v2",
        "revoke_workspace_member_v2",
        "replace_workspace_member_access_v2",
    )
    for name in expected_functions:
        source = _function_source(path, name)
        assert '"feature.administration.page.members.access"' in source
        assert "_MEMBERS_MANAGE_ENTITLEMENT" in source


def test_role_mutations_keep_page_gate_and_add_configure_operation_gate():
    path = BACKEND_ROOT / "app/api/routes/roles_v2.py"
    expected_functions = (
        "create_workspace_access_profile",
        "create_workspace_access_profile_version",
        "publish_workspace_access_profile_version",
        "retire_workspace_access_profile_version",
        "archive_workspace_access_profile",
        "apply_access_profile_to_member",
        "approve_workspace_elevated_permission",
        "reject_workspace_elevated_permission",
        "revoke_workspace_elevated_permission",
    )
    for name in expected_functions:
        source = _function_source(path, name)
        assert '"feature.administration.page.roles_permissions.access"' in source
        assert "_ROLES_CONFIGURE_ENTITLEMENT" in source


def test_member_and_role_read_projections_do_not_require_manage_operation_entitlements():
    members = BACKEND_ROOT / "app/api/routes/members_v2.py"
    roles = BACKEND_ROOT / "app/api/routes/roles_v2.py"
    assert "_MEMBERS_MANAGE_ENTITLEMENT" not in _function_source(members, "list_workspace_members_v2")
    assert "_ROLES_CONFIGURE_ENTITLEMENT" not in _function_source(roles, "get_workspace_access_profiles")
    assert "_ROLES_CONFIGURE_ENTITLEMENT" not in _function_source(roles, "get_roles_permission_architecture")


def test_workspace_manage_gate_is_applied_to_additional_workspace_creation():
    path = BACKEND_ROOT / "app/api/routes/workspaces.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    function = next(
        item for item in tree.body
        if isinstance(item, ast.FunctionDef)
        and item.name == "create_additional_workspace_under_billing_account"
    )
    function_source = ast.get_source_segment(source, function) or ""
    assert "_WORKSPACE_MANAGE_ENTITLEMENT" in function_source
    assert '"workspace.billing_account.additional_workspace.create"' in function_source
    assert "quota" in (ast.get_docstring(function) or "").lower() or "provision_additional_workspace_with_owner" in function_source


def test_claim_review_workflow_has_separate_plan_gate():
    path = BACKEND_ROOT / "app/api/routes/claim_operations_v2.py"
    source = path.read_text(encoding="utf-8")
    assert '"feature.claims.review.workflow"' in source
    assert '"feature.claims.review.team"' in source
    assert "_require_plan_feature_entitlement(" in source
