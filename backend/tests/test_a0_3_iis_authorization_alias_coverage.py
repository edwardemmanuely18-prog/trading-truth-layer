from __future__ import annotations

import ast
import json
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
ROUTER = BACKEND_ROOT / "app/api/routes/investigation_center_v2.py"
INVENTORY = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
CAPABILITIES = BACKEND_ROOT / "app/services/authorization_v2/capabilities.py"
AUTHORITY_SERVICE = BACKEND_ROOT / "app/services/investigation_center_v2/services/authority_scope_planning.py"


def _capability_values() -> dict[str, str]:
    tree = ast.parse(CAPABILITIES.read_text(encoding="utf-8"))
    values: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            try:
                value = ast.literal_eval(node.value)
            except Exception:
                continue
            if isinstance(value, str):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        values[target.id] = value
    return values


def _iis_alias_factories() -> dict[str, dict[str, str | list[str] | None]]:
    constants = _capability_values()
    source = ROUTER.read_text(encoding="utf-8")
    tree = ast.parse(source)
    result: dict[str, dict[str, str | list[str] | None]] = {}
    inventory_aliases = set(json.loads(INVENTORY.read_text(encoding="utf-8"))["dependency_aliases"])
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not node.targets:
            continue
        target = node.targets[0]
        outer = node.value
        if not isinstance(target, ast.Name) or not target.id.startswith("_IIS_"):
            continue
        if target.id not in inventory_aliases:
            continue

        # IIS aliases intentionally wrap the actor dependency with the parent
        # IIS feature entitlement and any operation-specific entitlements.
        # Inspect the inner actor factory for the canonical Authorization V2
        # metadata; do not remove the wrapper to satisfy a structural test.
        assert isinstance(outer, ast.Call), target.id
        assert isinstance(outer.func, ast.Name) and outer.func.id == "_iis_route_access", target.id
        assert outer.args and isinstance(outer.args[0], ast.Call), target.id
        value = outer.args[0]
        factory = value.func.id if isinstance(value.func, ast.Name) else ast.unparse(value.func)
        def _semantic_arg(arg):
            rendered = ast.unparse(arg)
            try:
                return ast.literal_eval(arg)
            except Exception:
                return rendered

        args = [_semantic_arg(arg) for arg in value.args]
        row: dict[str, str | list[str] | None] = {
            "factory": factory,
            "factory_arguments": args,
            "capability_symbol": None,
            "runtime_dependency_name": None,
            "scope": None,
        }
        if factory in {"require_v2_capability", "require_v2_investigation_capability"}:
            assert value.args
            symbol = ast.unparse(value.args[0])
            capability = constants.get(symbol, symbol)
            row["capability_symbol"] = symbol
            row["capability"] = capability
            prefix = "require_v2_investigation_capability" if factory == "require_v2_investigation_capability" else "require_v2_capability"
            row["runtime_dependency_name"] = f"{prefix}_{str(capability).lower().replace('.', '_')}"
            row["scope"] = "investigation" if factory == "require_v2_investigation_capability" else "workspace"
        elif factory in {"require_v2_domain_access", "require_v2_resource_domain_access"}:
            assert len(value.args) >= 2
            domain = ast.literal_eval(value.args[0])
            minimum = ast.literal_eval(value.args[1])
            row["capability"] = f"domain:{domain}:{minimum}"
            row["domain"] = str(domain)
            row["minimum_level"] = str(minimum)
            if factory == "require_v2_resource_domain_access":
                kwargs = {kw.arg: ast.literal_eval(kw.value) for kw in value.keywords if kw.arg}
                row["factory_kwargs"] = kwargs
                row["resource_kind"] = kwargs.get("resource_kind")
                row["resource_id_parameter"] = kwargs.get("resource_id_parameter")
                row["runtime_dependency_name"] = f"require_v2_resource_{domain}_{minimum}"
                row["scope"] = kwargs.get("scope_kind")
            else:
                row["runtime_dependency_name"] = f"require_v2_domain_{domain}_{minimum}"
                row["scope"] = "workspace"
        elif factory == "require_v2_elevated_permission":
            assert len(value.args) >= 2
            domain = ast.literal_eval(value.args[0])
            action = ast.literal_eval(value.args[1])
            kwargs = {kw.arg: ast.literal_eval(kw.value) for kw in value.keywords if kw.arg}
            row["factory_kwargs"] = kwargs
            row["elevated_domain"] = str(domain)
            row["elevated_action"] = str(action)
            row["runtime_dependency_name"] = f"require_v2_elevated_{domain}_{action}"
            row["scope"] = kwargs.get("scope_kind") or "workspace"
        else:
            raise AssertionError(f"Unexpected IIS actor dependency factory: {factory}")

        result[target.id] = row
    return result


def _functions() -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    tree = ast.parse(ROUTER.read_text(encoding="utf-8"))
    return {
        node.name: node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def test_iis_route_access_wrapper_always_applies_parent_feature_gate():
    functions = _functions()
    wrapper = functions.get("_iis_route_access")
    assert wrapper is not None

    source = ast.unparse(wrapper)
    assert "_with_iis_entitlement(actor_dependency, FEATURE_IIS_ACCESS)" in source
    assert "normalize_iis_entitlement_keys(operation_entitlements)" in source
    assert "if entitlement_key == FEATURE_IIS_ACCESS" in source


def test_iis_inventory_matches_all_current_dependency_aliases_without_claiming_scope_acceptance():
    inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
    route_rows = [
        row for row in inventory["routes"]
        if row.get("module") == "app.api.routes.investigation_center_v2"
    ]
    assert len(route_rows) == 147
    aliases = inventory["dependency_aliases"]
    source_aliases = _iis_alias_factories()
    assert len(source_aliases) == 39
    assert set(aliases) == set(source_aliases)
    assert not {"_IIS_AUTHORITY_MANAGE", "_IIS_PLAN_MANAGE", "_IIS_SCOPE_MANAGE"}.intersection(aliases)
    assignment_manage = aliases["_IIS_ASSIGNMENT_MANAGE"]
    assert assignment_manage["factory"] == "require_v2_investigation_capability"
    assert assignment_manage["factory_arguments"] == ["INVESTIGATION_ASSIGNMENT_MANAGE"]
    assert assignment_manage["scope"] == "investigation"

    alias_rows = [
        row for row in route_rows
        if row.get("coverage_status") == "v2_dependency_alias_resolved_review_required"
    ]
    assert len(alias_rows) == 147
    assert all(row.get("security_class") == "v2_dependency_alias_review_required" for row in alias_rows)
    assert all(row.get("resolved_dependency_names") for row in alias_rows)
    assert all(row.get("case_access_policy_required") is True for row in alias_rows)

    correlate = next(row for row in alias_rows if row["endpoint"] == "correlate_iec_evidence_response")
    assert correlate["dependency_aliases"] == ["_IIS_BASE_ACCESS", "_IIS_EVIDENCE_COORDINATE"]
    assert correlate["resolved_dependency_names"] == [
        "require_v2_domain_iis_read_only",
        "require_v2_capability_investigation_evidence_coordinate",
    ]
    assert correlate["case_access_policy_required"] is True

    for alias, expected in source_aliases.items():
        declared = aliases[alias]
        assert declared["factory"] == expected["factory"]
        assert declared["factory_arguments"] == expected["factory_arguments"]
        assert declared["runtime_dependency_name"] == expected["runtime_dependency_name"]
        assert declared["scope"] == expected["scope"]
        assert declared["capability_symbol"] == expected["capability_symbol"]
        for field in ("factory_kwargs", "resource_kind", "resource_id_parameter", "elevated_domain", "elevated_action"):
            if field in expected:
                assert declared.get(field) == expected[field], (alias, field)

    preflight = [row for row in route_rows if row["endpoint"] == "preflight_case_member_assignment"]
    assert len(preflight) == 1
    assert preflight[0]["coverage_status"] == "v2_dependency_alias_resolved_review_required"
    assert preflight[0].get("case_access_enforcement") == "service_owned_case_gate"
    assert preflight[0].get("case_access_policy_required") is True
    assert preflight[0].get("case_access_review_status") == "service_body_static_controls_reviewed_live_postgres_concurrency_not_tested"

    assignment_write_endpoints = {"preflight_case_member_assignment", "assign_case_member", "revoke_case_assignment"}
    assignment_write_rows = {row["endpoint"]: row for row in alias_rows if row.get("endpoint") in assignment_write_endpoints}
    assert set(assignment_write_rows) == assignment_write_endpoints
    assert all("_IIS_ASSIGNMENT_MANAGE" in row["dependency_aliases"] for row in assignment_write_rows.values())
    assert all(row.get("case_access_enforcement") == "service_owned_case_gate" for row in assignment_write_rows.values())


def test_iis_case_list_and_detail_handlers_apply_case_assignment_boundary():
    functions = _functions()
    expected = ("list_cases", "get_case", "list_investigations", "get_investigation")
    for name in expected:
        source = ast.unparse(functions[name])
        assert "require_case_access" in source, name
        assert "X-IIS-Access-Purpose" in source, name
        assert "_IIS_READ" in source, name

    for name in ("list_cases", "list_investigations"):
        source = ast.unparse(functions[name])
        assert "CaseAccessDenied" in source, name
        assert "continue" in source, name
        assert "append" in source, name

    for name in ("get_case", "get_investigation"):
        source = ast.unparse(functions[name])
        assert source.index("require_case_access") < source.index("get_case_detail"), name


def test_authority_approver_reconciliation_preserves_service_owned_case_gate():
    functions = _functions()
    function = functions["reconcile_authority_approver_authorization"]
    source = ast.unparse(function)
    assert "Depends(_IIS_BASE_ACCESS)" in source
    assert "X-IIS-Access-Purpose" in source
    assert "AuthorityScopeService(db).reconcile_approver_case_capabilities" in source
    assert "_case_access_or_raise" not in source

    inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
    rows = [
        row for row in inventory["routes"]
        if row.get("module") == "app.api.routes.investigation_center_v2"
        and row.get("endpoint") == "reconcile_authority_approver_authorization"
    ]
    assert len(rows) == 1
    assert rows[0]["case_access_enforcement"] == "service_owned_authority_reconciliation"
    assert rows[0]["case_access_service_method"] == "AuthorityScopeService.reconcile_approver_case_capabilities"
    assert rows[0]["case_access_review_status"] == "service_body_static_controls_reviewed_live_postgres_concurrency_not_tested"
    assert rows[0]["case_access_policy_required"] is True

    service_tree = ast.parse(AUTHORITY_SERVICE.read_text(encoding="utf-8"))
    service_class = next(
        node for node in service_tree.body
        if isinstance(node, ast.ClassDef) and node.name == "AuthorityScopeService"
    )
    service_method = next(
        node for node in service_class.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "reconcile_approver_case_capabilities"
    )
    assert isinstance(service_method, (ast.FunctionDef, ast.AsyncFunctionDef))

    method_source = ast.unparse(service_method)
    for fragment in (
        "for_update=True",
        "authority_status",
        "AUTHORIZED",
        "require_case_access",
        "action=",
        "MANAGE_CASE",
        "FOR UPDATE",
        "role=",
        "APPROVER",
        "revoked_at",
        "effective_at",
        "expires_at",
        "assignment_allows",
        "APPROVE",
        "_assert_authority_approver_eligible",
        "_issue_approver_decision_grants",
        "AUTHORITY_APPROVER_CAPABILITIES_RECONCILED",
        "self.db.commit()",
    ):
        assert fragment in method_source, fragment

    def method(name: str) -> str:
        node = next(
            item for item in service_class.body
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name
        )
        return ast.unparse(node)

    grant_issue = method("_issue_approver_decision_grants")
    for fragment in (
        "scope_kind=",
        "scope_resource_kind=",
        "investigation",
        'scope_resource_id=investigation_id',
        "assignment_id",
        "INVESTIGATION_AUTHORITY_DECIDE",
        "INVESTIGATION_PLAN_DECIDE",
        "will not be reactivated",
    ):
        assert fragment in grant_issue, fragment

    eligibility = method("_assert_authority_approver_eligible")
    for fragment in (
        "membership_status",
        "email_verified",
        "INVESTIGATION_AUTHORITY_READ",
        "RECUSAL_ACCEPTED",
        "CASE_MANAGER",
        "REVIEWER",
    ):
        assert fragment in eligibility, fragment

    revocation = method("revoke_authority_approver")
    assert "_revoke_approver_decision_grants" in revocation


def test_inventory_no_longer_labels_iis_capability_aliases_as_unauthenticated():
    inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
    rows = [
        row for row in inventory["routes"]
        if row.get("module") == "app.api.routes.investigation_center_v2"
    ]
    assert not any(row.get("security_class") == "no_declared_auth" for row in rows)
    assert not any(row.get("coverage_status") == "no_explicit_route_auth_review_required" for row in rows)
