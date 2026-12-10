from pathlib import Path
import ast

POLICY = Path(__file__).resolve().parents[1] / "policies" / "access_policy.py"


def test_case_access_persists_decision_then_revalidates_under_case_and_assignment_locks():
    source = POLICY.read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = {
        node.name: node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    function = functions["require_case_access"]
    rendered = ast.unparse(function)

    commit_at = rendered.index("db.commit()")
    lock_at = rendered.index("lock_clause =")
    recheck_at = rendered.index("_evaluate_case_access(", lock_at)
    assert commit_at < lock_at < recheck_at
    lock_expression = next(
        node.value for node in ast.walk(function)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "lock_clause" for target in node.targets)
    )
    assert isinstance(lock_expression, ast.IfExp)
    assert ast.literal_eval(lock_expression.body) == "FOR SHARE"
    assert ast.literal_eval(lock_expression.orelse) == "FOR UPDATE"
    assert "_record_access_decision" in rendered
    assert "ASSIGNMENT_CHANGED_DURING_ACCESS_REVALIDATION" in rendered
    assert any(
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Name)
        and node.value.id == "current_assignment"
        and isinstance(node.slice, ast.Constant)
        and node.slice.value == "assignment_id"
        for node in ast.walk(function)
    )

    evaluator = ast.unparse(functions["_evaluate_case_access"])
    assert "FOR SHARE" in evaluator
    assert "lock_assignments" in evaluator
    assert "ttl_iis_case_conflicts_v2" in evaluator


def test_denied_revalidation_is_audited_and_committed_before_raising():
    source = POLICY.read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "require_case_access"
    )
    rendered = ast.unparse(function)
    denial_marker = rendered.index("ASSIGNMENT_CHANGED_DURING_ACCESS_REVALIDATION")
    denial_audit = rendered.index("_record_access_decision(", denial_marker)
    denial_commit = rendered.index("db.commit()", denial_audit)
    denial_raise = rendered.index("raise CaseAccessDenied", denial_commit)
    assert denial_marker < denial_audit < denial_commit < denial_raise


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return list(self._rows)


class _FakeSession:
    def __init__(self, *, assignment_revoked_before_recheck: bool):
        self.assignment_revoked_before_recheck = assignment_revoked_before_recheck
        self.decisions = []
        self.commits = 0
        self.sql = []
        self.case = {
            "investigation_id": "case-1",
            "workspace_id": 7,
            "claim_id": None,
            "version_number": None,
            "case_classification": "CONFIDENTIAL",
            "initiated_by_user_id": "99",
            "subject_reference_json": {"type": "CLAIM", "id": "claim-55"},
        }
        self.assignment = {
            "assignment_id": "assignment-1",
            "role": "CASE_MANAGER",
            "actions_json": '["READ", "UPDATE"]',
            "clearance_level": "CONFIDENTIAL",
            "access_boundary_json": (
                '{"subject_reference":{"type":"CLAIM","id":"claim-55"},'
                '"claim_id":null,"claim_version":null}'
            ),
        }

    def execute(self, statement, params=None):
        sql = str(statement)
        self.sql.append(sql)
        params = params or {}
        if "INSERT INTO ttl_iis_access_decisions_v2" in sql:
            self.decisions.append(dict(params))
            return _Rows([])
        if "FROM ttl_investigation_cases_v2" in sql:
            return _Rows([self.case])
        if "FROM ttl_iis_case_access_v2" in sql:
            if "FOR SHARE" in sql and self.assignment_revoked_before_recheck:
                return _Rows([])
            return _Rows([self.assignment])
        if "FROM ttl_iis_case_conflicts_v2" in sql:
            return _Rows([])
        raise AssertionError(f"Unexpected SQL in authorization contract test: {sql}")

    def commit(self):
        self.commits += 1


def test_concurrent_assignment_revocation_is_denied_at_locked_revalidation():
    from app.services.investigation_center_v2.policies.access_policy import (
        CaseAccessDenied,
        require_case_access,
    )
    import pytest

    db = _FakeSession(assignment_revoked_before_recheck=True)
    with pytest.raises(CaseAccessDenied):
        require_case_access(
            db,
            workspace_id=7,
            investigation_id="case-1",
            principal_id="42",
            action="UPDATE",
            purpose="Investigate requested case update",
        )

    assert db.commits == 2
    assert [row["permitted"] for row in db.decisions] == [True, False]
    assert db.decisions[-1]["reason"] == "NO_ACTIVE_CASE_ASSIGNMENT"
    assert any("FOR UPDATE" in sql for sql in db.sql if "ttl_investigation_cases_v2" in sql)
    assert any("FOR SHARE" in sql for sql in db.sql if "ttl_iis_case_access_v2" in sql)


def test_successful_mutation_access_returns_with_case_and_assignment_locks_uncommitted():
    from app.services.investigation_center_v2.policies.access_policy import require_case_access

    db = _FakeSession(assignment_revoked_before_recheck=False)
    access = require_case_access(
        db,
        workspace_id=7,
        investigation_id="case-1",
        principal_id="42",
        action="UPDATE",
        purpose="Investigate requested case update",
    )

    assert access["assignment_id"] == "assignment-1"
    assert access["role"] == "CASE_MANAGER"
    assert db.commits == 1  # the allow decision is durable; caller owns the locked transaction
    assert any("FOR UPDATE" in sql for sql in db.sql if "ttl_investigation_cases_v2" in sql)
    assert any("FOR SHARE" in sql for sql in db.sql if "ttl_iis_case_access_v2" in sql)


def test_read_access_uses_shared_case_lock_and_retains_assignment_boundary():
    from app.services.investigation_center_v2.policies.access_policy import require_case_access

    db = _FakeSession(assignment_revoked_before_recheck=False)
    access = require_case_access(
        db,
        workspace_id=7,
        investigation_id="case-1",
        principal_id="42",
        action="READ",
        purpose="Review case record",
    )

    assert access["assignment_id"] == "assignment-1"
    assert db.commits == 1
    assert any("FOR SHARE" in sql for sql in db.sql if "ttl_investigation_cases_v2" in sql)
    assert any("FOR SHARE" in sql for sql in db.sql if "ttl_iis_case_access_v2" in sql)


# IIS-UX-01: access denials preserve policy reason and actionable remediation.
def _load_iis_denial_contract_for_test():
    source = POLICY.read_text(encoding="utf-8")
    tree = ast.parse(source)
    selected = [
        node for node in tree.body
        if (isinstance(node, ast.ClassDef) and node.name == "CaseAccessDenied")
        or (isinstance(node, ast.FunctionDef) and node.name == "_case_access_denial_guidance")
    ]
    namespace = {"Any": object}
    module = ast.Module(body=selected, type_ignores=[])
    exec(compile(module, str(POLICY), "exec"), namespace)
    return namespace["CaseAccessDenied"]


def test_preservation_verification_denial_identifies_independent_reviewer_and_sod():
    CaseAccessDenied = _load_iis_denial_contract_for_test()
    detail = CaseAccessDenied(
        "IIS case access denied",
        reason_code="SEPARATION_OF_DUTIES_VIOLATION",
        action="VERIFY_PRESERVATION",
        audit_recorded=True,
    ).to_api_detail()

    assert detail["code"] == "iis_case_access_denied"
    assert detail["reason_code"] == "SEPARATION_OF_DUTIES_VIOLATION"
    assert detail["action"] == "VERIFY_PRESERVATION"
    assert "independent Reviewer (REVIEWER)" in detail["required_actor"]
    assert "separation of duties" in detail["next_step"]
    assert detail["changes_applied"] is False
    assert detail["audit_recorded"] is True


def test_case_assignment_denial_does_not_claim_workspace_membership_is_sufficient():
    CaseAccessDenied = _load_iis_denial_contract_for_test()
    detail = CaseAccessDenied(
        "IIS case access denied",
        reason_code="ROLE_CLEARANCE_OR_SCOPE_NOT_PERMITTED",
        action="VERIFY_PRESERVATION",
        audit_recorded=True,
    ).to_api_detail()

    assert "workspace ownership or membership alone" in detail["next_step"].lower()
    assert detail["required_actor"].startswith("An independent Reviewer")


def test_access_purpose_denial_directs_actor_to_correct_the_purpose_without_claiming_audit():
    CaseAccessDenied = _load_iis_denial_contract_for_test()
    detail = CaseAccessDenied(
        "A specific access purpose of at least 8 characters is required",
        reason_code="ACCESS_PURPOSE_TOO_SHORT",
        action="READ",
    ).to_api_detail()

    assert detail["required_actor"] == "You, the current authenticated user"
    assert "at least 8 characters" in detail["next_step"]
    assert detail["audit_recorded"] is False


def test_preservation_verification_workspace_capability_denial_explains_both_authority_layers():
    authorization_source = (
        Path(__file__).resolve().parents[4]
        / "app"
        / "api"
        / "authorization_v2_deps.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(authorization_source)
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "require_v2_capability"
    )
    rendered = ast.get_source_segment(authorization_source, function)

    assert "missing_workspace_capability" in rendered
    assert "is_preservation_verification" in rendered
    assert "workspace Authorization administrator" in rendered
    assert "independent Reviewer (REVIEWER)" in rendered
    assert "active case assignment" in rendered
    assert "changes_applied" in rendered

