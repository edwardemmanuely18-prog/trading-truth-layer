"""Product-wide regression contracts for founder bootstrap catalog reconciliation."""
from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
APP = BACKEND / "app"
SQL = BACKEND / "sql" / "phase1ab"


def _tree(relative: str) -> ast.Module:
    return ast.parse((APP / relative).read_text(encoding="utf-8"))


def _function(tree: ast.Module, name: str) -> ast.FunctionDef:
    return next(
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    )


def _catalog() -> dict[str, set[str]]:
    tree = _tree("services/administration_v2/access_catalog.py")
    node = next(
        item for item in ast.walk(tree)
        if isinstance(item, ast.AnnAssign)
        and isinstance(item.target, ast.Name)
        and item.target.id == "ELEVATED_PERMISSION_DOMAIN_ACTIONS"
    )
    return {
        ast.literal_eval(key): set(ast.literal_eval(value.args[0]))
        for key, value in zip(node.value.keys, node.value.values)
    }


def _canonical_manifest() -> tuple[str, str]:
    matrix = _catalog()
    manifest = [
        {"domain": domain, "action": action}
        for domain in sorted(matrix)
        for action in sorted(matrix[domain])
    ]
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    return canonical, hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def test_current_catalog_has_22_pairs_and_expected_digest():
    canonical, digest = _canonical_manifest()
    manifest = json.loads(canonical)

    assert len(manifest) == 22
    assert digest == "088203f5b9941f6dfb8f424c5b0a75f9fb00b650d73b28edef1acf47b88c22ab"
    assert {"domain": "public_trust_layer", "action": "administer"} in manifest
    assert {"domain": "public_trust_layer", "action": "approve"} in manifest


def test_seed_migration_pins_the_current_manifest_without_stale_digest():
    canonical, digest = _canonical_manifest()
    seed = (SQL / "01_apply_founder_bootstrap_v2.sql").read_text(encoding="utf-8")

    assert canonical in seed
    assert digest in seed
    assert "177b7eceabb1202d4c04c345e78d4e348cec333f65a769c8dcb2bf17eb78f4c0" not in seed


def test_forward_reconciliation_updates_both_runtime_insert_policies():
    canonical, digest = _canonical_manifest()
    apply = (SQL / "04_founder_bootstrap_catalog_v3_apply.sql").read_text(encoding="utf-8")

    assert canonical in apply
    assert digest in apply
    assert "ttl_phase1ab_founder_bootstrap_insert_v2" in apply
    assert "ttl_c28_workspace_elevated_permission_grants_i" in apply
    assert "DROP POLICY IF EXISTS" in apply
    assert "CREATE POLICY" in apply
    assert "ENABLE ROW LEVEL SECURITY" not in apply
    assert "DISABLE ROW LEVEL SECURITY" not in apply
    assert "UPDATE public.workspace_founder_bootstraps_v2" not in apply
    assert "DELETE FROM public.workspace_founder_bootstraps_v2" not in apply
    assert "UPDATE public.workspace_elevated_permission_grants" not in apply
    assert "DELETE FROM public.workspace_elevated_permission_grants" not in apply


def test_forward_migration_is_guarded_and_has_read_only_preflight_postcheck():
    preflight = (SQL / "03_founder_bootstrap_catalog_v3_preflight_read_only.sql").read_text(encoding="utf-8")
    apply = (SQL / "04_founder_bootstrap_catalog_v3_apply.sql").read_text(encoding="utf-8")
    postcheck = (SQL / "05_founder_bootstrap_catalog_v3_postcheck_read_only.sql").read_text(encoding="utf-8")

    assert "SELECT" in preflight
    preflight_sql = "\\n".join(line.split("--", 1)[0] for line in preflight.splitlines())
    assert not re.search(r"\\b(CREATE|ALTER|DROP|INSERT|UPDATE|DELETE|GRANT|REVOKE)\\b", preflight_sql, re.I)
    assert "FOUNDER_BOOTSTRAP_POLICY_HAS_UNRECOGNIZED_MANIFEST" in apply
    assert "ELEVATED_GRANT_POLICY_HAS_UNRECOGNIZED_MANIFEST" in apply
    assert "current_manifest_digest_present" in postcheck
    assert "legacy_manifest_digest_present" in postcheck
    assert not re.search(r"\b(workspace_id|membership_id|founder_user_id)\s*=\s*[0-9]+\b", apply)


def test_bootstrap_is_workspace_local_once_only_and_owner_v2_only():
    tree = _tree("api/routes/members_v2.py")
    status = ast.unparse(_function(tree, "_founder_bootstrap_status"))
    bootstrap = ast.unparse(_function(tree, "bootstrap_workspace_founder_authority_v2"))
    model = (APP / "models" / "workspace_founder_bootstrap.py").read_text(encoding="utf-8")

    assert "WorkspaceFounderBootstrap.workspace_id == access.workspace_id" in status
    assert "WorkspaceFounderBootstrap.workspace_id == workspace_id" in bootstrap
    assert "WORKSPACE_OWNER_BASELINE_CODE" in bootstrap
    assert "workspace_id" in bootstrap
    assert "existing" in bootstrap and "already been bootstrapped" in bootstrap
    assert "with_for_update" in bootstrap
    assert "permission_manifest_sha256" in bootstrap
    assert "founder_bootstrap_id" in bootstrap
    assert "retire_assignment(" not in bootstrap
    assert "independent_approval_policy_unchanged" in bootstrap
    assert "UniqueConstraint" in model or "unique=True" in model


def test_normal_approval_remains_independent_and_bootstrap_provenance_scoped():
    resolver = ast.unparse(_tree("services/authorization_v2/member_access_resolver.py"))
    assert "int(approved_by) != int(requested_by)" in resolver
    assert "int(granted_by) == int(approved_by)" in resolver
    assert "int(decided_by) == int(approved_by)" in resolver
    assert "_bootstrap_manifest_contains" in resolver
    assert "int(getattr(bootstrap, 'workspace_id', 0) or 0) == int(workspace_id)" in resolver
    assert "int(getattr(bootstrap, 'membership_id', 0) or 0) == int(membership.id)" in resolver
    assert "int(getattr(bootstrap, 'assignment_id', 0) or 0) == int(assignment.id)" in resolver
    assert "int(getattr(bootstrap, 'assignment_version', 0) or 0) == int(getattr(assignment, 'assignment_version', 0) or 0)" in resolver


def test_claim_lifecycle_routes_still_require_base_resource_and_separate_action():
    tree = _tree("api/routes/claim_operations_v2.py")
    for name, elevated in (
        ("verify_ucs_claim", "_CLAIM_APPROVE_ACTION"),
        ("publish_ucs_claim", "_CLAIM_PUBLISH_ACTION"),
        ("lock_ucs_claim", "_CLAIM_LOCK_ACTION"),
    ):
        source = ast.unparse(_function(tree, name))
        assert "_MANAGE_CLAIM_OPERATIONS_ACCESS" in source
        assert "_CLAIM_RESOURCE_OPERATING_ACCESS" in source
        assert elevated in source


# Product-wide acceptance regression suite is intentionally workspace-agnostic.
# Live Neon acceptance validates RLS using ttl_app_runtime in a rollback-only
# transaction; no user/workspace grant is persisted by that simulation.
