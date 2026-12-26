from pathlib import Path

from app.api.routes.roles_v2 import router


def test_roles_v2_router_exposes_architecture_profile_and_assignment_contracts():
    route_map = {
        (tuple(sorted(route.methods or [])), route.path)
        for route in router.routes
    }
    expected = {
        (("GET",), "/workspaces/{workspace_id}/roles/permission-architecture"),
        (("GET",), "/workspaces/{workspace_id}/roles/profiles"),
        (("GET",), "/workspaces/{workspace_id}/roles/profiles/{profile_id}"),
        (("POST",), "/workspaces/{workspace_id}/roles/profiles"),
        (("POST",), "/workspaces/{workspace_id}/roles/profiles/{profile_id}/versions"),
        (("POST",), "/workspaces/{workspace_id}/roles/profiles/{profile_id}/versions/{version_id}/publish"),
        (("POST",), "/workspaces/{workspace_id}/roles/profiles/{profile_id}/versions/{version_id}/retire"),
        (("POST",), "/workspaces/{workspace_id}/roles/profiles/{profile_id}/archive"),
        (("GET",), "/workspaces/{workspace_id}/roles/member-assignments"),

        (("POST",), "/workspaces/{workspace_id}/roles/elevated-permissions/{grant_id}/approve"),
        (("POST",), "/workspaces/{workspace_id}/roles/elevated-permissions/{grant_id}/reject"),
        (("POST",), "/workspaces/{workspace_id}/roles/members/{user_id}/profile-assignments"),
    }
    assert expected.issubset(route_map)


def test_roles_v2_does_not_register_iean_participant_or_submission_routes():
    paths = [route.path for route in router.routes]
    assert not any("iean" in path.lower() for path in paths)
    assert not any("submission" in path.lower() for path in paths)


def test_roles_page_replaces_static_v1_authority_hierarchy():
    page = Path(__file__).parents[2] / "frontend" / "src" / "app" / "workspace" / "[workspaceId]" / "roles" / "page.tsx"
    source = page.read_text(encoding="utf-8")
    assert "Permission Architecture" in source
    assert "Role &amp; Access Profiles" in source
    assert "Member Access Assignments" in source
    assert "Workspace Roles & Authority Matrix" not in source
    assert "createWorkspaceAccessProfileV2" in source
    assert "assignWorkspaceAccessProfileV2" in source
    assert "assignment_history" in source


def test_main_registers_roles_v2_before_legacy_workspace_router():
    main = Path(__file__).parents[1] / "app" / "main.py"
    source = main.read_text(encoding="utf-8")
    roles_position = source.index("app.include_router(roles_v2_router, prefix=\"/api\")")
    workspaces_position = source.index("app.include_router(workspaces_router, prefix=\"/api\")")
    assert roles_position < workspaces_position


def test_profile_seed_sql_does_not_modify_rls_or_runtime_privileges():
    sql_dir = Path(__file__).parents[1] / "app" / "services" / "administration_v2" / "sql"
    script = (sql_dir / "002_roles_v2_seed_system_profiles.sql").read_text(encoding="utf-8").lower()
    assert "workspace_access_profiles" in script
    assert "workspace_access_profile_versions" in script
    assert "workspace_access_profile_domain_grants" in script
    assert "alter table" not in script
    assert "enable row level security" not in script
    assert "grant " not in script
    assert "audit_events" not in script


def test_roles_v2_reports_eight_active_system_templates_and_one_archived_legacy_profile():
    route_file = Path(__file__).parents[1] / "app" / "api" / "routes" / "roles_v2.py"
    source = route_file.read_text(encoding="utf-8")
    assert 'item["status"] == "active") == 8' in source
    assert 'item["status"] == "archived") == 1' in source
    assert 'item["profile_type"] == "system") == 7' not in source
