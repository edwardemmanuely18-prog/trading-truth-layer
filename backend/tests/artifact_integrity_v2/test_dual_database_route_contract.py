from __future__ import annotations

import ast
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _source(relative_path: str) -> str:
    return (BACKEND_ROOT / relative_path).read_text(encoding="utf-8-sig")


def _function_source(relative_path: str, function_name: str) -> str:
    source = _source(relative_path)
    tree = ast.parse(source)
    lines = source.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            return "\\n".join(lines[node.lineno - 1:node.end_lineno])
    raise AssertionError(f"Function not found: {relative_path}:{function_name}")


def test_assurance_persistence_routes_depend_on_the_isolated_aiv2_session():
    source = _source("app/api/routes/artifact_integrity_assurance_v2.py")
    tree = ast.parse(source)
    names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and (node.name.endswith("_endpoint") or node.name in {"list_assurance_cases", "get_assurance_case", "list_assurance_report_snapshots", "get_assurance_report_snapshot"})
    }
    assert names
    for name in names:
        fn = _function_source("app/api/routes/artifact_integrity_assurance_v2.py", name)
        assert "Depends(get_artifact_integrity_db)" in fn, name


def test_ptl_public_grant_routes_separate_production_source_from_aiv2_persistence():
    issue = _function_source("app/api/routes/ptl_governance_v2.py", "post_ptl_artifact_public_verification")
    revoke = _function_source("app/api/routes/ptl_governance_v2.py", "delete_ptl_artifact_public_verification")
    assert "integrity_db: Session = Depends(get_artifact_integrity_db)" in issue
    assert "integrity_session=integrity_db" in issue
    assert "integrity_session=integrity_db" in revoke


def test_public_proof_lookup_uses_public_capability_transfer_and_secondary_database():
    source = _function_source("app/api/routes/public_verification_v2.py", "get_public_ucs_verification")
    assert "attach_verified_public_verification_rls_context" in source
    assert "get_artifact_integrity_session" in source
    assert "resolve_public_artifact_integrity_projections(" in source
    assert 'payload["artifact_integrity_proofs"]' in source
    assert 'payload["artifact_integrity"]' in source  # legacy singular response remains available


def test_runtime_dependency_has_secondary_session_and_production_session_binding():
    source = _function_source("app/services/artifact_integrity_v2/request_bootstrap.py", "_runtime_dependency")
    assert "get_artifact_integrity_session()" in source
    assert "integrity_session=integrity_session" in source
    assert "attach_verified_workspace_rls_context" in source


def test_database_module_never_reads_or_rebinds_main_database_url():
    source = _source("app/services/artifact_integrity_v2/database.py")
    assert "TTL_ARTIFACT_INTEGRITY_DATABASE_URL" in source
    assert "settings.DATABASE_URL" in source  # only to reject aliasing the primary DB
    assert 'os.environ["DATABASE_URL"]' not in source
    assert "os.environ[DATABASE_URL_ENV] =" not in source


def test_dependency_uses_exact_authorized_workspace_not_a_literal_tenant_id():
    source = _function_source("app/api/artifact_integrity_dependencies.py", "get_artifact_integrity_db")
    assert "authorization.workspace_id" in source
    assert "attach_verified_workspace_rls_context" in source
    assert "workspace_id=1" not in source
    assert "workspace_id=2" not in source


def test_secondary_router_preserves_primary_database_environment():
    router = BACKEND_ROOT.parent / "local-tools" / "Invoke-TTLDatabaseTarget-Dual.ps1"
    source = router.read_text(encoding="utf-8-sig")
    secondary = source.split("if ($ArtifactIntegritySecondaryTarget) {", 1)[1].split(
        "# Existing single-target mode below", 1
    )[0]
    assert "TTL_ARTIFACT_INTEGRITY_DATABASE_URL" in secondary
    assert "$env:DATABASE_URL =" not in secondary
    assert "$env:TTL_DATABASE_SERVICE =" not in secondary
    assert "$env:TTL_SETTINGS_ENV_FILE =" not in secondary
    assert "ARTIFACT_INTEGRITY_DATABASE_MUST_NOT_ALIAS_PRODUCTION" in secondary


def test_secondary_router_rejects_privileged_runtime_role_before_startup():
    router = BACKEND_ROOT.parent / "local-tools" / "Invoke-TTLDatabaseTarget-Dual.ps1"
    source = router.read_text(encoding="utf-8-sig")
    secondary = source.split("if ($ArtifactIntegritySecondaryTarget) {", 1)[1].split(
        "# Existing single-target mode below", 1
    )[0]
    assert "role.rolsuper" in secondary
    assert "role.rolbypassrls" in secondary
    assert "pg_has_role(current_user, 'neondb_owner', 'MEMBER')" in secondary
    assert "ARTIFACT_INTEGRITY_RUNTIME_ROLE_ELEVATED" in secondary
    assert "ARTIFACT_INTEGRITY_RUNTIME_ROLE_HAS_OWNER_MEMBERSHIP" in secondary


def test_startup_provider_and_shutdown_use_secondary_database_lifecycle():
    source = _source("app/main.py")
    assert "initialize_artifact_integrity_provider(app, get_artifact_integrity_session)" in source
    assert "dispose_artifact_integrity_database()" in source


def test_artifact_integrity_db_dependency_runs_after_operation_level_authorization():
    assurance = _source("app/api/routes/artifact_integrity_assurance_v2.py")
    assurance_tree = ast.parse(assurance)
    for node in ast.walk(assurance_tree):
        if isinstance(node, ast.FunctionDef) and node.name.endswith("_endpoint"):
            arguments = [arg.arg for arg in node.args.args]
            if "access" in arguments and "db" in arguments and "Depends(get_artifact_integrity_db)" in "\n".join(assurance.splitlines()[node.lineno - 1:node.end_lineno]):
                assert arguments.index("access") < arguments.index("db"), node.name

    ptl_issue = _function_source("app/api/routes/ptl_governance_v2.py", "post_ptl_artifact_public_verification")
    ptl_revoke = _function_source("app/api/routes/ptl_governance_v2.py", "delete_ptl_artifact_public_verification")
    for fn in (ptl_issue, ptl_revoke):
        assert fn.index("access: V2WorkspaceAuthorization") < fn.index("integrity_db: Session")


def test_enforce_bootstrap_rejects_production_session_reuse():
    source = _function_source(
        "app/services/artifact_integrity_v2/request_bootstrap.py",
        "bootstrap_artifact_integrity_runtime",
    )
    assert "integrity_session is session" in source
    assert "independent Artifact Integrity V2 persistence Session" in source
