from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.services.entitlements_v2.contracts import EntitlementIntegrityError, EntitlementNotGranted
from app.services.investigation_center_v2 import commercial_access as commercial


def _allow_validated_mapping(monkeypatch, calls=None):
    def allow(db, *, entitlement_key, resource_type, resource_key):
        if calls is not None:
            calls.append((db, entitlement_key, resource_type, resource_key))

    monkeypatch.setattr(commercial, "require_validated_resource_mapping", allow)


def test_entitlement_checks_are_noop_while_staged_rollout_flag_is_disabled(monkeypatch):
    monkeypatch.setattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False, raising=False)

    def should_not_evaluate(*args, **kwargs):
        raise AssertionError("Entitlements evaluator must not run while rollout is disabled")

    monkeypatch.setattr(commercial, "evaluate_feature_entitlement", should_not_evaluate)
    monkeypatch.setattr(commercial, "require_validated_resource_mapping", should_not_evaluate)
    commercial.require_iis_entitlements(
        object(),
        workspace_id=42,
        entitlement_keys=(commercial.FEATURE_IIS_ACCESS,),
    )


def test_entitlement_checks_delegate_to_canonical_evaluator(monkeypatch):
    monkeypatch.setattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    calls = []

    def evaluate(db, *, workspace_id, entitlement_key):
        calls.append((db, workspace_id, entitlement_key))
        return SimpleNamespace(allowed=True)

    db = object()
    mapping_calls = []
    _allow_validated_mapping(monkeypatch, mapping_calls)
    monkeypatch.setattr(commercial, "evaluate_feature_entitlement", evaluate)
    commercial.require_iis_entitlements(
        db,
        workspace_id=42,
        entitlement_keys=(commercial.FEATURE_IIS_ACCESS, commercial.FEATURE_IIS_CASE_REVIEW),
    )

    assert calls == [
        (db, 42, commercial.FEATURE_IIS_ACCESS),
        (db, 42, commercial.FEATURE_IIS_CASE_REVIEW),
    ]
    assert [
        (key, resource_type, resource_key)
        for _, key, resource_type, resource_key in mapping_calls
    ] == [
        (commercial.FEATURE_IIS_ACCESS, "subdomain", "investigation_centre:case_portfolio"),
        (commercial.FEATURE_IIS_CASE_REVIEW, "operation", commercial.FEATURE_IIS_CASE_REVIEW),
    ]


def test_duplicate_entitlement_keys_are_evaluated_once(monkeypatch):
    monkeypatch.setattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    calls = []

    def evaluate(db, *, workspace_id, entitlement_key):
        calls.append(entitlement_key)
        return SimpleNamespace(allowed=True)

    mapping_calls = []
    _allow_validated_mapping(monkeypatch, mapping_calls)
    monkeypatch.setattr(commercial, "evaluate_feature_entitlement", evaluate)
    commercial.require_iis_entitlements(
        object(),
        workspace_id=42,
        entitlement_keys=(
            commercial.FEATURE_IIS_ACCESS,
            commercial.FEATURE_IIS_ACCESS,
            commercial.FEATURE_IIS_CASE_REVIEW,
            commercial.FEATURE_IIS_ACCESS,
            commercial.FEATURE_IIS_CASE_REVIEW,
        ),
    )

    assert calls == [commercial.FEATURE_IIS_ACCESS, commercial.FEATURE_IIS_CASE_REVIEW]
    assert [item[1] for item in mapping_calls] == [
        commercial.FEATURE_IIS_ACCESS,
        commercial.FEATURE_IIS_CASE_REVIEW,
    ]


def test_unexpected_evaluator_failure_is_classified_as_integrity_unavailable(monkeypatch):
    monkeypatch.setattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)

    def fail(*args, **kwargs):
        raise OSError("database connection interrupted")

    _allow_validated_mapping(monkeypatch)
    monkeypatch.setattr(commercial, "evaluate_feature_entitlement", fail)
    with pytest.raises(EntitlementIntegrityError, match="iis_entitlement_evaluation_unavailable"):
        commercial.require_iis_entitlements(
            object(), workspace_id=42, entitlement_keys=(commercial.FEATURE_IIS_ACCESS,)
        )


def test_unvalidated_resource_mapping_fails_closed_before_entitlement_evaluation(monkeypatch):
    monkeypatch.setattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)

    def reject_mapping(*args, **kwargs):
        raise RuntimeError("mapping unavailable")

    def should_not_evaluate(*args, **kwargs):
        raise AssertionError("Entitlement evaluation must not run without a validated mapping")

    monkeypatch.setattr(commercial, "require_validated_resource_mapping", reject_mapping)
    monkeypatch.setattr(commercial, "evaluate_feature_entitlement", should_not_evaluate)

    with pytest.raises(EntitlementIntegrityError, match="iis_entitlement_evaluation_unavailable"):
        commercial.require_iis_entitlements(
            object(),
            workspace_id=42,
            entitlement_keys=(commercial.FEATURE_IIS_ACCESS,),
        )


def test_false_or_missing_iis_feature_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", True, raising=False)
    _allow_validated_mapping(monkeypatch)
    monkeypatch.setattr(
        commercial,
        "evaluate_feature_entitlement",
        lambda *args, **kwargs: SimpleNamespace(allowed=False),
    )

    with pytest.raises(EntitlementNotGranted, match="feature_not_in_plan:feature.iis.access"):
        commercial.require_iis_entitlements(
            object(),
            workspace_id=42,
            entitlement_keys=(commercial.FEATURE_IIS_ACCESS,),
        )


def test_case_action_crosswalk_preserves_separate_operation_classes():
    assert commercial.required_iis_entitlements_for_case_action("READ") == (
        commercial.FEATURE_IIS_ACCESS,
    )
    assert commercial.required_iis_entitlements_for_case_action("READ_ANALYSIS") == (
        commercial.FEATURE_IIS_ACCESS,
        commercial.FEATURE_IIS_ADVANCED_ANALYSIS,
    )
    assert commercial.required_iis_entitlements_for_case_action("REVIEW_TEMPORAL") == (
        commercial.FEATURE_IIS_ACCESS,
        commercial.FEATURE_IIS_CASE_REVIEW,
        commercial.FEATURE_IIS_ADVANCED_ANALYSIS,
    )
    assert commercial.required_iis_entitlements_for_case_action("REVIEW_CONFLICT") == (
        commercial.FEATURE_IIS_ACCESS,
        commercial.FEATURE_IIS_CASE_REVIEW,
        commercial.FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
    )
    assert commercial.required_iis_entitlements_for_case_action("MANAGE_CASE") == (
        commercial.FEATURE_IIS_ACCESS,
        commercial.FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
    )
    assert commercial.required_iis_entitlements_for_case_action("READ_REPORTS") == (
        commercial.FEATURE_IIS_ACCESS,
        commercial.FEATURE_IIS_INSTITUTIONAL_GOVERNANCE,
    )
    conflict_review = commercial.required_iis_entitlements_for_case_action("REVIEW_CONFLICT")
    assert len(conflict_review) == len(set(conflict_review))


def test_case_create_is_required_only_for_acceptance_into_authority():
    assert commercial.required_iis_entitlements_for_intake_triage("DECLINED") == (
        commercial.FEATURE_IIS_ACCESS,
    )
    assert commercial.required_iis_entitlements_for_intake_triage("DEFERRED") == (
        commercial.FEATURE_IIS_ACCESS,
    )
    assert commercial.required_iis_entitlements_for_intake_triage("ACCEPTED_FOR_AUTHORITY") == (
        commercial.FEATURE_IIS_ACCESS,
        commercial.FEATURE_IIS_CASE_CREATE,
    )


def test_existing_iis_page_keys_are_allowlisted_as_page_access():
    backend_root = Path(__file__).resolve().parents[4]
    source = (backend_root / "app/api/routes/entitlements_v2.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    assignment = next(
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "SUPPORTED_PAGE_ACCESS_DOMAINS" for target in node.targets)
    )
    mapping = {
        ast.literal_eval(key): ast.literal_eval(value)
        for key, value in zip(assignment.value.keys, assignment.value.values)
    }
    keys = {
        "feature.iis.access",
        "feature.iis.page.case_portfolio.access",
        "feature.iis.page.overview.access",
        "feature.iis.page.activity_scope.access",
        "feature.iis.page.evidence_coordination.access",
        "feature.iis.page.investigative_analysis.access",
        "feature.iis.page.governance_access.access",
        "feature.iis.page.temporal_reconstruction.access",
        "feature.iis.page.findings_conclusion.access",
        "feature.iis.page.recommendation.access",
    }
    assert keys <= set(mapping)
    assert {mapping[key] for key in keys} == {"iis"}
    # SUPPORTED_PAGE_ACCESS_ENFORCEMENT_CLASSES defaults every allowlisted key
    # to page_access; only the pre-existing acquisition engine/TI operation keys
    # are overridden. No IIS key appears in those overrides.
    enforcement = next(
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "SUPPORTED_PAGE_ACCESS_ENFORCEMENT_CLASSES" for target in node.targets)
    )
    default_mapping = enforcement.value.values[0]
    assert isinstance(default_mapping, ast.DictComp)
    assert ast.literal_eval(default_mapping.value) == "page_access"
    overrides = {
        ast.literal_eval(key): ast.literal_eval(value)
        for key, value in zip(enforcement.value.keys[1:], enforcement.value.values[1:])
        if key is not None
    }
    assert not (keys & set(overrides))


def test_every_registered_iis_route_retains_authorization_and_parent_commercial_gate():
    backend_root = Path(__file__).resolve().parents[4]
    source = (backend_root / "app/api/routes/investigation_center_v2.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    registered = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        if not any(
            isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and isinstance(decorator.func.value, ast.Name)
            and decorator.func.value.id == "router"
            for decorator in node.decorator_list
        ):
            continue
        args = node.args.args + node.args.kwonlyargs
        defaults = [None] * (len(node.args.args) - len(node.args.defaults)) + list(node.args.defaults) + list(node.args.kw_defaults)
        dependency_names = {
            ast.unparse(default.args[0])
            for default in defaults
            if isinstance(default, ast.Call)
            and isinstance(default.func, ast.Name)
            and default.func.id == "Depends"
            and default.args
        }
        registered.append((node.name, dependency_names))
    assert len(registered) == 155
    assert all(any(name.startswith("_IIS_") for name in deps) for _, deps in registered)
    assert "_IIS_ENTITLEMENT_DEPENDENCIES" in source
    assert "normalize_iis_entitlement_keys(operation_entitlements)" in source
    assert "require_iis_entitlements(" in source
    assert "require_v2_optional_entitlement" not in source
    assert "FEATURE_IIS_ACCESS" in source


def test_route_dependency_composition_accepts_only_unique_known_entitlement_keys():
    backend_root = Path(__file__).resolve().parents[4]
    source = (backend_root / "app/api/routes/investigation_center_v2.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    allowed_keys = {
        "FEATURE_IIS_ACCESS",
        "FEATURE_IIS_CASE_REVIEW",
        "FEATURE_IIS_ADVANCED_ANALYSIS",
        "FEATURE_IIS_INSTITUTIONAL_GOVERNANCE",
    }
    route_compositions = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_iis_route_access"
    ]
    assert route_compositions
    for call in route_compositions:
        # The first positional argument is the original Authorization V2 actor
        # dependency. Every remaining positional argument must be a known IIS
        # entitlement-key constant; helper functions or arbitrary objects are
        # invalid and would break router construction at import time.
        operation_keys = call.args[1:]
        names = [
            argument.id for argument in operation_keys
            if isinstance(argument, ast.Name)
        ]
        assert len(names) == len(operation_keys), ast.unparse(call)
        assert set(names) <= allowed_keys, ast.unparse(call)
        assert len(names) == len(set(names)), ast.unparse(call)


def test_frontend_page_crosswalk_uses_only_the_existing_nine_page_keys():
    backend_root = Path(__file__).resolve().parents[4]
    repo_root = backend_root.parent
    source = (repo_root / "frontend/src/components/institutional-investigation-v2/security/IISCommercialPageGate.tsx").read_text(encoding="utf-8")
    expected = {
        "feature.iis.page.case_portfolio.access",
        "feature.iis.page.overview.access",
        "feature.iis.page.activity_scope.access",
        "feature.iis.page.evidence_coordination.access",
        "feature.iis.page.investigative_analysis.access",
        "feature.iis.page.governance_access.access",
        "feature.iis.page.temporal_reconstruction.access",
        "feature.iis.page.findings_conclusion.access",
        "feature.iis.page.recommendation.access",
    }
    actual = set(__import__("re").findall(r'"(feature\.iis\.page\.[a-z_]+\.access)"', source))
    assert actual == expected
    assert '"/intake"' in source
    assert "Reporting & Closure has no separate page key" in source


def test_case_access_policy_checks_actor_case_rights_before_commercial_entitlements():
    backend_root = Path(__file__).resolve().parents[4]
    source = (backend_root / "app/services/investigation_center_v2/policies/access_policy.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "require_case_access"
    )
    calls = [
        (node.lineno, node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else "")
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
    ]
    first_evaluation = min(line for line, name in calls if name == "_evaluate_case_access")
    commercial_check = min(line for line, name in calls if name == "require_iis_case_action_entitlements")
    assert first_evaluation < commercial_check
    assert "COMMERCIAL_ENTITLEMENT_DENIED:" in source
    assert "if not initially_permitted:" in source


def test_intake_service_protects_internal_referrals_and_only_gates_case_creation_on_acceptance():
    backend_root = Path(__file__).resolve().parents[4]
    source = (backend_root / "app/services/investigation_center_v2/services/intake_triage.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    methods = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }
    for method_name in ("create_referral", "create_intake"):
        method = methods[method_name]
        assert any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "require_iis_entitlements"
            for node in ast.walk(method)
        )
    triage = methods["triage_intake"]
    gate_line = min(
        node.lineno for node in ast.walk(triage)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "require_iis_intake_triage_entitlements"
    )
    case_create_line = min(
        node.lineno for node in ast.walk(triage)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "create_from_intake"
    )
    assert gate_line < case_create_line


def test_active_investigation_quota_is_not_reserved_or_enforced_in_batch_2436():
    source = commercial.__file__
    text = open(source, encoding="utf-8").read()
    assert "quota.investigations.active" not in text
    assert "Batch 2.4.4" in text
