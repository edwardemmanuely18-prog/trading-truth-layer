"""Route inventory and authorization coverage validator for TTL FastAPI."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import ast
import inspect
from typing import Any

from fastapi.params import Header, Query

from .route_policy_registry import (
    LEGACY_DUPLICATE_ROUTE_EXEMPTIONS,
    ROUTE_INVENTORY,
)


def make_route_id(method: str, path: str, module: str, endpoint_name: str) -> str:
    return f"{str(method).upper()}|{path}|{module}.{endpoint_name}"


@dataclass(frozen=True, slots=True)
class RouteCoverageReport:
    inventory_route_count: int
    discovered_route_count: int
    missing_from_inventory: tuple[str, ...]
    stale_inventory_entries: tuple[str, ...]
    duplicate_method_paths: tuple[tuple[str, str, tuple[str, ...]], ...]
    legacy_duplicate_exemptions: tuple[tuple[str, str, tuple[str, ...]], ...]
    unresolved_duplicate_method_paths: tuple[tuple[str, str, tuple[str, ...]], ...]
    policy_enforced_route_count: int
    existing_v2_guard_route_count: int
    v2_dependency_alias_route_count: int
    dependency_alias_bindings_missing: tuple[str, ...]
    account_session_guard_route_count: int
    authenticated_user_bootstrap_route_count: int
    authenticated_user_bootstrap_bindings_missing: tuple[str, ...]
    commercial_gate_pending_route_count: int
    resource_scope_review_required_count: int
    legacy_compatibility_route_count: int
    security_review_required_count: int
    policy_bindings_missing: tuple[str, ...]
    public_bearer_contract_verified_route_count: int
    public_bearer_contract_bindings_missing: tuple[str, ...]
    platform_owner_guard_route_count: int
    platform_owner_guard_bindings_missing: tuple[str, ...]
    public_verification_access_gate_route_count: int
    public_verification_access_gate_bindings_missing: tuple[str, ...]

    @property
    def coverage_complete(self) -> bool:
        return not self.missing_from_inventory and not self.stale_inventory_entries

    @property
    def authorization_ready(self) -> bool:
        return (
            self.coverage_complete
            and not self.unresolved_duplicate_method_paths
            and not self.policy_bindings_missing
            and not self.dependency_alias_bindings_missing
            and not self.authenticated_user_bootstrap_bindings_missing
            and not self.public_bearer_contract_bindings_missing
            and not self.platform_owner_guard_bindings_missing
            and not self.public_verification_access_gate_bindings_missing
            and self.security_review_required_count == 0
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "inventory_route_count": self.inventory_route_count,
            "discovered_route_count": self.discovered_route_count,
            "missing_from_inventory": list(self.missing_from_inventory),
            "stale_inventory_entries": list(self.stale_inventory_entries),
            # Total physical collisions remain visible. Only exact, explicitly
            # registered legacy groups are excluded from the unresolved blocker.
            "duplicate_method_path_count": len(self.duplicate_method_paths),
            "duplicate_method_paths": [
                {"method": method, "path": path, "route_ids": list(ids)}
                for method, path, ids in self.duplicate_method_paths
            ],
            "legacy_duplicate_exemption_count": len(self.legacy_duplicate_exemptions),
            "legacy_duplicate_exemptions": [
                {"method": method, "path": path, "route_ids": list(ids)}
                for method, path, ids in self.legacy_duplicate_exemptions
            ],
            "unresolved_duplicate_method_path_count": len(self.unresolved_duplicate_method_paths),
            "unresolved_duplicate_method_paths": [
                {"method": method, "path": path, "route_ids": list(ids)}
                for method, path, ids in self.unresolved_duplicate_method_paths
            ],
            "policy_enforced_route_count": self.policy_enforced_route_count,
            "existing_v2_guard_route_count": self.existing_v2_guard_route_count,
            "v2_dependency_alias_route_count": self.v2_dependency_alias_route_count,
            "dependency_alias_bindings_missing": list(self.dependency_alias_bindings_missing),
            "account_session_guard_route_count": self.account_session_guard_route_count,
            "authenticated_user_bootstrap_route_count": self.authenticated_user_bootstrap_route_count,
            "authenticated_user_bootstrap_bindings_missing": list(self.authenticated_user_bootstrap_bindings_missing),
            "commercial_gate_pending_route_count": self.commercial_gate_pending_route_count,
            "resource_scope_review_required_count": self.resource_scope_review_required_count,
            "legacy_compatibility_route_count": self.legacy_compatibility_route_count,
            "security_review_required_count": self.security_review_required_count,
            "policy_bindings_missing": list(self.policy_bindings_missing),
            "public_bearer_contract_verified_route_count": self.public_bearer_contract_verified_route_count,
            "public_bearer_contract_bindings_missing": list(self.public_bearer_contract_bindings_missing),
            "platform_owner_guard_route_count": self.platform_owner_guard_route_count,
            "platform_owner_guard_bindings_missing": list(self.platform_owner_guard_bindings_missing),
            "public_verification_access_gate_route_count": self.public_verification_access_gate_route_count,
            "public_verification_access_gate_bindings_missing": list(self.public_verification_access_gate_bindings_missing),
            "coverage_complete": self.coverage_complete,
            "authorization_ready": self.authorization_ready,
        }


def _dependency_call_names(dependant: Any) -> tuple[str, ...]:
    """Return callable names from FastAPI's nested dependency graph."""
    names: set[str] = set()
    visited: set[int] = set()

    def walk(node: Any) -> None:
        marker = id(node)
        if marker in visited:
            return
        visited.add(marker)
        call = getattr(node, "call", None)
        name = getattr(call, "__name__", None)
        if name:
            names.add(str(name))
        for child in getattr(node, "dependencies", ()) or ():
            walk(child)

    walk(dependant)
    return tuple(sorted(names))


def _source_call_names(endpoint: Any) -> tuple[str, ...]:
    """Return function names called directly by an endpoint body.

    FastAPI's dependency graph does not include explicit in-handler disclosure
    gates, so those contracts are inspected separately from dependencies.
    """
    try:
        source = inspect.getsource(endpoint)
        tree = ast.parse(source)
    except (OSError, TypeError, ValueError, SyntaxError):
        return ()
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name):
            names.add(node.func.id)
        elif isinstance(node.func, ast.Attribute):
            names.add(node.func.attr)
    return tuple(sorted(names))


def _parameter_aliases(endpoint: Any, parameter_kind: type) -> tuple[str, ...]:
    """Return explicit FastAPI Header/Query aliases from an endpoint signature."""
    try:
        parameters = inspect.signature(endpoint).parameters.values()
    except (TypeError, ValueError):
        return ()
    aliases: list[str] = []
    for parameter in parameters:
        default = parameter.default
        if isinstance(default, parameter_kind):
            alias = getattr(default, "alias", None) or parameter.name
            aliases.append(str(alias))
    return tuple(sorted(set(aliases)))


def collect_fastapi_route_records(app: Any) -> tuple[dict[str, Any], ...]:
    """Collect API routes without importing or starting the application here.

    A FastAPI APIRoute exposes ``dependant``, ``endpoint``, ``methods`` and
    ``path``. Starlette docs/static routes do not expose the same contract and
    are intentionally excluded from the API policy inventory.
    """
    records: list[dict[str, Any]] = []
    for route in getattr(app, "routes", ()):
        if not hasattr(route, "dependant"):
            continue
        endpoint = getattr(route, "endpoint", None)
        if endpoint is None:
            continue
        module = getattr(endpoint, "__module__", None)
        endpoint_name = getattr(endpoint, "__name__", None) or getattr(route, "name", None)
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None) or ()
        if not module or not endpoint_name or not path:
            continue
        for method in sorted(methods):
            if method in {"OPTIONS"}:
                # FastAPI/Starlette may synthesize OPTIONS behavior outside the
                # explicit operation contract. It is not registered as a TTL API.
                continue
            records.append({
                "route_id": make_route_id(method, path, module, endpoint_name),
                "method": method.upper(),
                "path": path,
                "module": module,
                "endpoint": endpoint_name,
                "dependency_names": _dependency_call_names(getattr(route, "dependant", None)),
                "header_aliases": _parameter_aliases(endpoint, Header),
                "query_aliases": _parameter_aliases(endpoint, Query),
                "source_call_names": _source_call_names(endpoint),
            })
    return tuple(records)


def classify_duplicate_method_paths(
    actual_records: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> tuple[
    tuple[tuple[str, str, tuple[str, ...]], ...],
    tuple[tuple[str, str, tuple[str, ...]], ...],
    tuple[tuple[str, str, tuple[str, ...]], ...],
]:
    """Return all duplicates, exact legacy exemptions, and unresolved duplicates.

    Unknown groups, groups with unexpected route IDs, and mixed V1/V2 groups
    whose canonical V2 operation is not registered first remain unresolved.
    """
    path_groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    route_positions: dict[str, int] = {}
    for position, row in enumerate(actual_records):
        route_id = str(row["route_id"])
        route_positions.setdefault(route_id, position)
        path_groups[(str(row["method"]).upper(), str(row["path"]))].append(route_id)

    duplicates = tuple(
        (method, path, tuple(ids))
        for (method, path), ids in sorted(path_groups.items())
        if len(ids) > 1
    )
    exemptions_by_key = {
        (item.method, item.path): item
        for item in LEGACY_DUPLICATE_ROUTE_EXEMPTIONS
    }
    exempted: list[tuple[str, str, tuple[str, ...]]] = []
    unresolved: list[tuple[str, str, tuple[str, ...]]] = []

    for method, path, route_ids in duplicates:
        declaration = exemptions_by_key.get((method, path))
        if declaration is None or set(route_ids) != set(declaration.route_ids) or len(route_ids) != len(declaration.route_ids):
            unresolved.append((method, path, route_ids))
            continue

        if declaration.canonical_route_id:
            canonical_position = route_positions.get(declaration.canonical_route_id)
            legacy_positions = [route_positions.get(route_id) for route_id in declaration.legacy_route_ids]
            if canonical_position is None or any(position is None for position in legacy_positions):
                unresolved.append((method, path, route_ids))
                continue
            if not all(canonical_position < int(position) for position in legacy_positions):
                # A V1 handler mounted before its V2 replacement can still win
                # Starlette first-match routing. Do not silently exempt it.
                unresolved.append((method, path, route_ids))
                continue
        elif set(route_ids) != set(declaration.legacy_route_ids):
            unresolved.append((method, path, route_ids))
            continue

        exempted.append((method, path, route_ids))

    return duplicates, tuple(exempted), tuple(unresolved)


def validate_route_coverage(
    app: Any,
    *,
    require_authorization_ready: bool = False,
) -> RouteCoverageReport:
    """Compare mounted FastAPI routes to the source-controlled route inventory.

    ``coverage_complete`` means every mounted API route is represented and no
    inventory entry is stale. Known V1 compatibility routes remain inventoried
    but are reported separately from V2 authorization review debt.
    ``require_authorization_ready=True`` raises when unresolved duplicate groups,
    missing policy bindings, or outstanding V2 security reviews remain.
    """
    actual_records = collect_fastapi_route_records(app)
    expected_records = tuple(ROUTE_INVENTORY)
    actual_ids = [row["route_id"] for row in actual_records]
    expected_ids = [row["route_id"] for row in expected_records]
    actual_set = set(actual_ids)
    expected_set = set(expected_ids)

    missing = tuple(sorted(actual_set - expected_set))
    stale = tuple(sorted(expected_set - actual_set))

    duplicates, legacy_duplicate_exemptions, unresolved_duplicates = classify_duplicate_method_paths(actual_records)

    inventory_policy_count = sum(1 for row in expected_records if row.get("coverage_status") == "v2_route_policy_registry")
    existing_v2_legacy_review = sum(
        1 for row in expected_records
        if row.get("coverage_status") == "existing_v2_dependency_review"
    )
    resource_scope_review = sum(
        1 for row in expected_records
        if row.get("coverage_status") == "v2_guard_resource_scope_review_required"
    )
    dependency_alias_guarded = sum(
        1 for row in expected_records
        if row.get("coverage_status") == "v2_dependency_alias_resolved_review_required"
    )
    deferred_administration_integration = sum(
        1 for row in expected_records
        if row.get("coverage_status") == "administration_settings_integration_deferred_review_required"
    )
    account_session_guarded = sum(
        1 for row in expected_records
        if row.get("coverage_status") == "account_session_guard_verified"
    )
    authenticated_user_bootstrap = sum(
        1 for row in expected_records
        if row.get("coverage_status") == "authenticated_user_bootstrap_identity_verified"
    )
    commercial_gate_pending = sum(
        1 for row in expected_records
        if row.get("commercial_gate_status") == "workspace_quota_and_billing_account_lifecycle_pending_acceptance"
    )
    legacy_compatibility = sum(
        1 for row in expected_records
        if row.get("lifecycle_class") == "legacy_compatibility"
    )
    # A resource-scoped route with a workspace-level V2 guard is counted as
    # having a V2 guard, but remains security debt until its object/case boundary
    # is independently verified. Account-session routes are a separate auth
    # surface and are review-complete only when the dedicated handler tests pass.
    # In-progress Settings V2 routes have observable V2 capability dependencies,
    # but their Administration integration review is deliberately deferred.
    # Count their guards without removing them from security-review debt.
    existing_v2 = (
        existing_v2_legacy_review
        + resource_scope_review
        + dependency_alias_guarded
        + deferred_administration_integration
    )
    actual_by_id = {row["route_id"]: row for row in actual_records}
    policy_bindings_missing: list[str] = []
    dependency_alias_bindings_missing: list[str] = []
    authenticated_user_bootstrap_bindings_missing: list[str] = []
    public_bearer_contract_bindings_missing: list[str] = []
    public_bearer_contract_verified = 0
    platform_owner_guard_bindings_missing: list[str] = []
    public_verification_access_gate_bindings_missing: list[str] = []
    policy_enforced = 0
    for row in expected_records:
        if row.get("coverage_status") != "authenticated_user_bootstrap_identity_verified":
            continue
        route = actual_by_id.get(row["route_id"])
        observed_names = set(route.get("dependency_names", ())) if route else set()
        valid_inventory_contract = (
            row.get("method") == "POST"
            and row.get("path") == "/api/workspaces"
            and row.get("endpoint") == "create_workspace"
            and row.get("module") == "app.api.routes.workspaces"
            and row.get("security_class") == "authenticated_user_bootstrap"
            and row.get("authorization_scope") == "authenticated_user"
            and row.get("policy_id") is None
            and row.get("required_domain") is None
            and row.get("minimum_level") is None
            and "{workspace_id}" not in str(row.get("path", ""))
        )
        if route is None or not valid_inventory_contract or not {"get_current_user", "get_db"}.issubset(observed_names):
            authenticated_user_bootstrap_bindings_missing.append(row["route_id"])
    for row in expected_records:
        if row.get("coverage_status") != "public_bearer_contract_verified":
            continue
        route = actual_by_id.get(row["route_id"])
        observed_names = set(route.get("dependency_names", ())) if route else set()
        observed_headers = set(route.get("header_aliases", ())) if route else set()
        observed_queries = set(route.get("query_aliases", ())) if route else set()
        required_headers = set(row.get("required_headers") or ())
        optional_headers = set(row.get("optional_headers") or ())
        valid_inventory_contract = (
            row.get("method") == "GET"
            and row.get("path") == "/api/public-trust-layer/recipient-content"
            and row.get("endpoint") == "get_ptl_recipient_content"
            and row.get("module") == "app.api.routes.ptl_recipient_access_v2"
            and row.get("security_class") == "public_token_bearer"
            and row.get("authorization_scope") == "public_bearer_token"
            and row.get("contract_id") == "ptl.recipient.content.read"
            and row.get("policy_id") is None
            and row.get("required_domain") is None
            and row.get("minimum_level") is None
            and "{workspace_id}" not in str(row.get("path", ""))
            and required_headers == {"X-PTL-Recipient-Token"}
            and optional_headers == {"X-PTL-Recipient-Reference"}
        )
        valid_runtime_contract = (
            route is not None
            and {"get_db"}.issubset(observed_names)
            and "get_current_user" not in observed_names
            and "get_v2_workspace_authorization" not in observed_names
            and required_headers.union(optional_headers).issubset(observed_headers)
            and not observed_queries
        )
        if valid_inventory_contract and valid_runtime_contract:
            public_bearer_contract_verified += 1
        else:
            public_bearer_contract_bindings_missing.append(row["route_id"])

    for row in expected_records:
        if row.get("coverage_status") == "platform_owner_guard_verified":
            route = actual_by_id.get(row["route_id"])
            dependency_names = set(route.get("dependency_names", ())) if route else set()
            is_legacy_platform_owner_route = (
                row.get("path") == "/verify/debug/all"
                and row.get("endpoint") == "debug_all_claim_hashes"
                and row.get("authorization_scope") == "platform_owner"
                and "require_platform_owner" in dependency_names
            )
            is_workspace_one_founder_owner_route = (
                str(row.get("path", "")).startswith("/api/platform/owner/v1/")
                and row.get("module") == "app.api.routes.platform_owner_control_v1"
                and row.get("authorization_scope") == "platform_owner_workspace_1_founder_mfa"
                and row.get("authorization_basis") == (
                    "verified_browser_session_with_mfa_and_active_workspace_1_founder_bootstrap_owner_v2_assignment"
                )
                and "require_ttl_platform_owner" in dependency_names
            )
            valid_contract = (
                row.get("method") == "GET"
                and row.get("security_class") == "platform_admin"
                and row.get("policy_id") is None
                and row.get("required_domain") is None
                and row.get("minimum_level") is None
                and "get_db" in dependency_names
                and (is_legacy_platform_owner_route or is_workspace_one_founder_owner_route)
            )
            if not valid_contract:
                platform_owner_guard_bindings_missing.append(row["route_id"])
        elif row.get("coverage_status") == "public_verification_access_gate_verified":
            route = actual_by_id.get(row["route_id"])
            dependency_names = set(route.get("dependency_names", ())) if route else set()
            source_calls = set(route.get("source_call_names", ())) if route else set()
            valid_contract = (
                row.get("method") == "GET"
                and row.get("module") == "app.api.routes.verify"
                and row.get("endpoint") in {"verify_claim", "verify_claim_by_id"}
                and row.get("security_class") == "public_candidate"
                and row.get("authorization_scope") == "public_claim_gate"
                and row.get("policy_id") is None
                and row.get("required_domain") is None
                and row.get("minimum_level") is None
                and "get_db" in dependency_names
                and "_require_public_verification_access" in source_calls
            )
            if not valid_contract:
                public_verification_access_gate_bindings_missing.append(row["route_id"])

    for row in expected_records:
        if row.get("coverage_status") == "v2_dependency_alias_resolved_review_required":
            route = actual_by_id.get(row["route_id"])
            expected_names = set(row.get("resolved_dependency_names") or ())
            observed_names = set(route.get("dependency_names", ())) if route else set()
            if not expected_names or not expected_names.issubset(observed_names):
                dependency_alias_bindings_missing.append(row["route_id"])
        policy_id = row.get("policy_id")
        if not policy_id:
            continue
        route = actual_by_id.get(row["route_id"])
        expected_dependency_name = "require_route_policy_" + str(policy_id).replace(".", "_")
        if route is None or expected_dependency_name not in route.get("dependency_names", ()):
            policy_bindings_missing.append(row["route_id"])
        else:
            policy_enforced += 1

    # The authenticated-user bootstrap is a distinct identity-bound surface:
    # there is no existing workspace scope against which a workspace route
    # policy could be evaluated. Its dependency graph is checked below. Any
    # commercial quota/account lifecycle gates remain separately reported.
    platform_owner_guarded = (
        sum(1 for row in expected_records if row.get("coverage_status") == "platform_owner_guard_verified")
        - len(platform_owner_guard_bindings_missing)
    )
    public_verification_access_gated = (
        sum(1 for row in expected_records if row.get("coverage_status") == "public_verification_access_gate_verified")
        - len(public_verification_access_gate_bindings_missing)
    )
    reviewed_or_not = (
        len(expected_records)
        - inventory_policy_count
        - existing_v2_legacy_review
        - account_session_guarded
        - authenticated_user_bootstrap
        - legacy_compatibility
        - platform_owner_guarded
        - public_verification_access_gated
        - sum(1 for row in expected_records if row.get("coverage_status") == "public_bearer_contract_verified")
    )

    report = RouteCoverageReport(
        inventory_route_count=len(expected_records),
        discovered_route_count=len(actual_records),
        missing_from_inventory=missing,
        stale_inventory_entries=stale,
        duplicate_method_paths=duplicates,
        legacy_duplicate_exemptions=legacy_duplicate_exemptions,
        unresolved_duplicate_method_paths=unresolved_duplicates,
        policy_enforced_route_count=policy_enforced,
        existing_v2_guard_route_count=existing_v2,
        v2_dependency_alias_route_count=dependency_alias_guarded,
        dependency_alias_bindings_missing=tuple(sorted(dependency_alias_bindings_missing)),
        account_session_guard_route_count=account_session_guarded,
        authenticated_user_bootstrap_route_count=authenticated_user_bootstrap,
        authenticated_user_bootstrap_bindings_missing=tuple(sorted(authenticated_user_bootstrap_bindings_missing)),
        commercial_gate_pending_route_count=commercial_gate_pending,
        resource_scope_review_required_count=resource_scope_review,
        legacy_compatibility_route_count=legacy_compatibility,
        security_review_required_count=reviewed_or_not,
        policy_bindings_missing=tuple(sorted(policy_bindings_missing)),
        public_bearer_contract_verified_route_count=public_bearer_contract_verified,
        public_bearer_contract_bindings_missing=tuple(sorted(public_bearer_contract_bindings_missing)),
        platform_owner_guard_route_count=platform_owner_guarded,
        platform_owner_guard_bindings_missing=tuple(sorted(platform_owner_guard_bindings_missing)),
        public_verification_access_gate_route_count=public_verification_access_gated,
        public_verification_access_gate_bindings_missing=tuple(sorted(public_verification_access_gate_bindings_missing)),
    )
    if require_authorization_ready and not report.authorization_ready:
        raise RuntimeError(
            "TTL route authorization is not release-ready: "
            f"missing={len(missing)}, stale={len(stale)}, "
            f"unresolved_duplicate_method_paths={len(unresolved_duplicates)}, "
            f"policy_bindings_missing={len(policy_bindings_missing)}, "
            f"dependency_alias_bindings_missing={len(dependency_alias_bindings_missing)}, "
            f"authenticated_user_bootstrap_bindings_missing={len(authenticated_user_bootstrap_bindings_missing)}, "
            f"public_bearer_contract_bindings_missing={len(public_bearer_contract_bindings_missing)}, "
            f"platform_owner_guard_bindings_missing={len(platform_owner_guard_bindings_missing)}, "
            f"public_verification_access_gate_bindings_missing={len(public_verification_access_gate_bindings_missing)}, "
            f"security_review_required={reviewed_or_not}."
        )
    return report


__all__ = [
    "RouteCoverageReport",
    "make_route_id",
    "collect_fastapi_route_records",
    "classify_duplicate_method_paths",
    "validate_route_coverage",
]
