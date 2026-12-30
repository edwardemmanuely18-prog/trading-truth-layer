from __future__ import annotations

import importlib
import re
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.services.administration_v2.access_catalog import (
    ACCESS_LEVELS,
    DOMAIN_KEYS,
    ELEVATED_PERMISSION_ACTIONS,
    DomainAccessLevel,
    ElevatedPermissionAction,
    TTLDomain,
    require_access_level,
    require_domain,
    require_elevated_action,
)


def _load_authorization_contract_modules():
    """Load the focused pure contracts without initializing the full app ORM registry."""
    backend_root = Path(__file__).resolve().parents[1]
    package_path = backend_root / "app" / "services" / "authorization_v2"
    package_name = "ttl_admin_v2_authorization_contract_probe"

    if package_name not in sys.modules:
        package = types.ModuleType(package_name)
        package.__path__ = [str(package_path)]
        sys.modules[package_name] = package

    contracts = importlib.import_module(f"{package_name}.contracts")
    scope = importlib.import_module(f"{package_name}.scope")
    capabilities_path = package_path / "capabilities.py"
    spec = importlib.util.spec_from_file_location(
        f"{package_name}.capabilities", capabilities_path
    )
    assert spec is not None and spec.loader is not None
    capabilities = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = capabilities
    spec.loader.exec_module(capabilities)
    return contracts, scope, capabilities


contracts, scope_module, capabilities = _load_authorization_contract_modules()
ResourceScope = contracts.ResourceScope
ScopeKind = contracts.ScopeKind
scope_contains = scope_module.scope_contains


def test_nine_canonical_ttl_domains_are_registered_in_order():
    assert DOMAIN_KEYS == (
        "dashboard",
        "evidence_acquisition",
        "evidence_registry",
        "claim_operations",
        "market_environment",
        "trust_intelligence",
        "iis",
        "public_trust_layer",
        "administration",
    )
    assert require_domain("iis") is TTLDomain.IIS


def test_domain_access_levels_default_vocabulary_is_exact():
    assert ACCESS_LEVELS == ("no_access", "read_only", "operating")
    assert require_access_level("no_access") is DomainAccessLevel.NO_ACCESS
    assert require_access_level("READ_ONLY") is DomainAccessLevel.READ_ONLY
    with pytest.raises(ValueError):
        require_access_level("admin")


def test_elevated_privileges_are_separate_and_allowlisted():
    assert ELEVATED_PERMISSION_ACTIONS == (
        "approve", "verify", "publish", "lock", "export", "administer"
    )
    assert require_elevated_action("approve") is ElevatedPermissionAction.APPROVE
    with pytest.raises(ValueError):
        require_elevated_action("operate")


def test_new_administration_capabilities_are_registered_but_not_implicitly_granted():
    expected = {
        capabilities.ACCESS_PROFILE_MANAGE,
        capabilities.ACCESS_ASSIGNMENT_MANAGE,
        capabilities.DOMAIN_ACCESS_MANAGE,
        capabilities.ELEVATED_PERMISSION_MANAGE,
        capabilities.ACCESS_REVIEW_MANAGE,
    }
    assert expected <= capabilities.ALL_CAPABILITIES
    assert all(capabilities.normalize_capability(value) == value for value in expected)


def test_existing_workspace_scope_contract_remains_compatible():
    grant = ResourceScope(workspace_id=7, scope_kind=ScopeKind.WORKSPACE)
    claim_request = ResourceScope(workspace_id=7, scope_kind=ScopeKind.CLAIM, claim_id=10)
    assert scope_contains(grant, claim_request) == (True, "workspace_scope")


def test_extended_subject_scope_requires_reference_identity():
    with pytest.raises(ValueError):
        ResourceScope(workspace_id=7, scope_kind=ScopeKind.FUND)

    with pytest.raises(ValueError):
        ResourceScope(
            workspace_id=7,
            scope_kind=ScopeKind.FUND,
            scope_resource_kind="fund",
        )


def test_extended_subject_scope_only_matches_exact_resource_and_workspace():
    grant = ResourceScope(
        workspace_id=7,
        scope_kind=ScopeKind.FUND,
        scope_resource_kind="fund",
        scope_resource_id="FUND-A",
    )
    same = ResourceScope(
        workspace_id=7,
        scope_kind=ScopeKind.FUND,
        scope_resource_kind="fund",
        scope_resource_id="FUND-A",
    )
    other = ResourceScope(
        workspace_id=7,
        scope_kind=ScopeKind.FUND,
        scope_resource_kind="fund",
        scope_resource_id="FUND-B",
    )
    wrong_workspace = ResourceScope(
        workspace_id=8,
        scope_kind=ScopeKind.FUND,
        scope_resource_kind="fund",
        scope_resource_id="FUND-A",
    )
    assert scope_contains(grant, same) == (True, "fund_scope")
    assert scope_contains(grant, other) == (False, "scope_resource_mismatch")
    assert scope_contains(grant, wrong_workspace) == (False, "workspace_mismatch")


def test_investigation_scope_is_not_interchangeable_with_account_scope():
    investigation = ResourceScope(
        workspace_id=7,
        scope_kind=ScopeKind.INVESTIGATION,
        scope_resource_kind="investigation_case",
        scope_resource_id="IIS-100",
    )
    account = ResourceScope(
        workspace_id=7,
        scope_kind=ScopeKind.ACCOUNT,
        scope_resource_kind="trading_account",
        scope_resource_id="ACC-100",
    )
    assert scope_contains(investigation, account) == (False, "scope_kind_mismatch")


def test_scope_expiry_field_remains_compatible_with_existing_contract():
    now = datetime.now(timezone.utc)
    scope = ResourceScope(
        workspace_id=7,
        scope_kind=ScopeKind.FUND,
        scope_resource_kind="fund",
        scope_resource_id="FUND-A",
        expires_at=now,
    )
    assert scope.expires_at == now


def test_batch1_sql_is_additive_and_keeps_rls_gate_deferred():
    backend_root = Path(__file__).resolve().parents[1]
    migration = (
        backend_root
        / "app/services/administration_v2/sql/001_administration_v2_foundation.sql"
    ).read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS public.workspace_access_profiles" in migration
    assert "CREATE TABLE IF NOT EXISTS public.workspace_member_access_assignments" in migration
    assert "CREATE TABLE IF NOT EXISTS public.workspace_access_scope_assignments" in migration
    assert "CREATE TABLE IF NOT EXISTS public.workspace_domain_access_grants" in migration
    assert "CREATE TABLE IF NOT EXISTS public.workspace_elevated_permission_grants" in migration
    assert "CREATE TABLE IF NOT EXISTS public.workspace_access_reviews" in migration
    assert not re.search(r"^\s*ALTER\s+TABLE\b.*\bENABLE\s+ROW\s+LEVEL\s+SECURITY\b", migration, re.I | re.M)
    assert not re.search(r"^\s*ALTER\s+TABLE\b.*\bFORCE\s+ROW\s+LEVEL\s+SECURITY\b", migration, re.I | re.M)
    assert not re.search(r"^\s*(?:GRANT|REVOKE)\b", migration, re.I | re.M)
    assert not re.search(r"^\s*DROP\s+TABLE\b", migration, re.I | re.M)
    assert "public.audit_events" in migration  # read-only provenance backfill only
    assert "workspace_membership_created_from_invite" in migration
    assert "UPDATE public.workspace_memberships wm\nSET created_at = invite_history.accepted_at" not in migration
    assert not re.search(r"(?:CREATE|ALTER|DROP)\s+TABLE\s+public\.iean_", migration, re.I)
