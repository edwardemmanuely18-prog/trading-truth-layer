from pathlib import Path

from app.services.authorization_v2.policies import (
    ROLE_CAPABILITIES,
    V2_ROLE_CLAIM_OPERATIONS_OFFICER,
    V2_ROLE_INDEPENDENT_REVIEWER,
    V2_ROLE_INSTITUTIONAL_GOVERNOR,
)
from app.services.authorization_v2.capabilities import (
    INVESTIGATION_AUTHORITY_DECIDE,
    INVESTIGATION_AUTHORITY_MANAGE,
    INVESTIGATION_SCOPE_MANAGE,
)


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[4]


def test_iis02_endpoints_are_added_to_the_single_existing_router():
    backend_root = _backend_root()
    router = backend_root / "app" / "api" / "routes" / "investigation_center_v2.py"
    assert router.is_file()
    source = router.read_text(encoding="utf-8")
    required = (
        "/cases/{investigation_id}/authority",
        "/cases/{investigation_id}/authority/packages",
        "/cases/{investigation_id}/authority/submit",
        "/cases/{investigation_id}/authority/decision",
        "/cases/{investigation_id}/authority/approvers",
        "/cases/{investigation_id}/scope-versions",
        "/scope-versions/{version_number}/submit",
        "/scope-versions/{version_number}/decision",
    )
    for route in required:
        assert route in source
    assert "require_case_access" in source
    assert 'action="APPROVE"' in source
    assert 'action="MANAGE_CASE"' in source
    assert 'alias="X-IIS-Access-Purpose"' in source


def test_authority_and_scope_capabilities_are_assigned_to_separated_workspace_roles():
    governor = ROLE_CAPABILITIES[V2_ROLE_INSTITUTIONAL_GOVERNOR]
    case_operator = ROLE_CAPABILITIES[V2_ROLE_CLAIM_OPERATIONS_OFFICER]
    independent_reviewer = ROLE_CAPABILITIES[V2_ROLE_INDEPENDENT_REVIEWER]
    assert INVESTIGATION_AUTHORITY_MANAGE in governor
    assert INVESTIGATION_SCOPE_MANAGE in governor
    assert INVESTIGATION_AUTHORITY_MANAGE in case_operator
    assert INVESTIGATION_SCOPE_MANAGE in case_operator
    assert INVESTIGATION_AUTHORITY_DECIDE in independent_reviewer
    assert INVESTIGATION_AUTHORITY_MANAGE not in independent_reviewer


def test_no_second_iis_router_package_is_introduced():
    backend_root = _backend_root()
    routes = backend_root / "app" / "api" / "routes"
    assert (routes / "investigation_center_v2.py").is_file()
    assert not (routes / "institutional_investigation_v2").exists()
