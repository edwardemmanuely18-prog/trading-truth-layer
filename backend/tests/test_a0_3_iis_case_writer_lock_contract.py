from __future__ import annotations

import ast
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
CASE_GOVERNANCE = BACKEND_ROOT / "app/services/investigation_center_v2/services/case_governance_planning.py"
AUTHORITY_SCOPE = BACKEND_ROOT / "app/services/investigation_center_v2/services/authority_scope_planning.py"


def _class_methods(path: Path, class_name: str) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    return {
        node.name: node for node in cls.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _assert_parent_case_lock_before_mutation(function: ast.AST, *, mutation_marker: str) -> None:
    rendered = ast.unparse(function)
    lock_markers = (
        "for_update=True",
        "FOR UPDATE",
    )
    lock_positions = [rendered.find(marker) for marker in lock_markers if rendered.find(marker) >= 0]
    mutation_position = rendered.find(mutation_marker)
    assert lock_positions, f"No parent-case/assignment FOR UPDATE lock in {getattr(function, 'name', '<unknown>')}"
    assert mutation_position >= 0, f"Mutation marker missing from {getattr(function, 'name', '<unknown>')}"
    assert min(lock_positions) < mutation_position, f"Lock must precede {mutation_marker} in {getattr(function, 'name', '<unknown>')}"


def test_case_governance_assignment_and_conflict_writers_lock_parent_case_first():
    methods = _class_methods(CASE_GOVERNANCE, "CaseGovernancePlanningService")
    expected = {
        "assign_member": "INSERT INTO ttl_iis_case_access_v2",
        "revoke_assignment": "UPDATE ttl_iis_case_access_v2",
        "create_conflict": "INSERT INTO ttl_iis_case_conflicts_v2",
        "review_conflict": "UPDATE ttl_iis_case_conflicts_v2",
    }
    for name, marker in expected.items():
        _assert_parent_case_lock_before_mutation(methods[name], mutation_marker=marker)


def test_authority_approver_assignment_and_revocation_lock_parent_case_first():
    methods = _class_methods(AUTHORITY_SCOPE, "AuthorityScopeService")
    expected = {
        "assign_authority_approver": "INSERT INTO ttl_iis_case_access_v2",
        "revoke_authority_approver": "UPDATE ttl_iis_case_access_v2",
    }
    for name, marker in expected.items():
        _assert_parent_case_lock_before_mutation(methods[name], mutation_marker=marker)


def test_authority_approver_decision_locks_case_and_exact_assignment_before_decision():
    methods = _class_methods(AUTHORITY_SCOPE, "AuthorityScopeService")
    rendered = ast.unparse(methods["decide_authority_package"])
    assert "for_update=True" in rendered
    assert "_require_authenticated_authority_approver" in rendered
    assert "FOR UPDATE" in ast.unparse(methods["_require_authenticated_authority_approver"])
