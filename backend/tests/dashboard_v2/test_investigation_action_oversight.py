from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from app.services.dashboard_v2.investigation_oversight import (
    read_investigation_action_oversight_summary,
)
class FakeCaseAccessDenied(PermissionError):
    pass


class _MappingsResult:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows


class _AggregateDb:
    def __init__(self):
        self.calls = []

    def execute(self, statement, parameters):
        sql = str(statement)
        ids = parameters.get("investigation_ids", [])
        self.calls.append((sql, list(ids)))
        if "ttl_iis_finding_versions_v2" in sql and "ttl_iis_conclusion_versions_v2" in sql:
            rows = [
                {"dimension": "finding_workflow", "status": "APPROVED", "record_count": 2},
                {"dimension": "conclusion_workflow", "status": "DRAFT", "record_count": 1},
            ]
        elif "ttl_iis_recommendations_v2" in sql and "ttl_iis_actions_v2" in sql:
            rows = [
                {"dimension": "recommendation_status", "status": "SUBMITTED", "record_count": 1},
                {"dimension": "action_status", "status": "OVERDUE", "record_count": 1},
                {"dimension": "completion_validation", "status": "NOT_REPORTED", "record_count": 1},
                {"dimension": "issue_resolution", "status": "PENDING", "record_count": 1},
                {"dimension": "management_response_total", "status": "TOTAL", "record_count": 2},
            ]
        else:
            rows = []
        return _MappingsResult(rows)


class _AccessibleCaseRepository:
    def list_accessible(self, **kwargs):
        assert kwargs["workspace_id"] == 12
        assert kwargs["principal_id"] == "44"
        assert kwargs["limit"] == 50
        return [
            {
                "investigation_id": "case-allowed",
                "status": "ACTIVE_INVESTIGATION",
                "case_type": "TRADING_REVIEW",
                "materiality": "MATERIAL",
                "authority_status": "AUTHORIZED",
                "updated_at": datetime(2026, 12, 12, tzinfo=timezone.utc),
            },
            {
                "investigation_id": "case-denied-after-selection",
                "status": "ANALYSIS",
                "case_type": "IDENTITY_REVIEW",
                "materiality": "UNKNOWN",
                "authority_status": "AUTHORIZED",
            },
        ]


def test_dashboard_counts_only_cases_that_pass_purpose_bound_case_read():
    db = _AggregateDb()
    checked = []

    def check_access(_db, *, workspace_id, investigation_id, principal_id, action, purpose):
        checked.append((workspace_id, investigation_id, principal_id, action, purpose))
        assert action in {"READ", "READ_TEMPORAL", "READ_ANALYSIS", "READ_REPORTS"}
        assert purpose == "Review the assigned investigation portfolio"
        if investigation_id == "case-denied-after-selection":
            raise FakeCaseAccessDenied("denied")
        return {"allowed": True}

    result = read_investigation_action_oversight_summary(
        workspace_id=12,
        principal_id="44",
        access_purpose="Review the assigned investigation portfolio",
        db=db,
        case_repository=_AccessibleCaseRepository(),
        case_access_checker=check_access,
        case_access_denied_exception=FakeCaseAccessDenied,
    )

    assert {row[1] for row in checked} == {"case-allowed", "case-denied-after-selection"}
    assert {row[3] for row in checked} == {"READ", "READ_TEMPORAL", "READ_ANALYSIS", "READ_REPORTS"}
    assert len(checked) == 8
    assert result["data"]["investigations"]["total_authorized"] == 1
    assert result["data"]["investigations"]["active"] == 1
    assert result["data"]["investigations"]["status_counts"] == {"ACTIVE_INVESTIGATION": 1}
    assert result["data"]["findings"]["current_total"] == 2
    assert result["data"]["conclusions"]["current_total"] == 1
    assert result["data"]["recommendations"]["current_total"] == 1
    assert result["data"]["actions"]["overdue"] == 1
    findings_conclusions_calls = [
        sql for sql, _ids in db.calls
        if "ttl_iis_finding_versions_v2" in sql and "ttl_iis_conclusion_versions_v2" in sql
    ]
    recommendation_action_calls = [
        sql for sql, _ids in db.calls
        if "ttl_iis_recommendations_v2" in sql and "ttl_iis_actions_v2" in sql
    ]
    assert len(findings_conclusions_calls) == 1
    assert len(recommendation_action_calls) == 1
    case_scoped_calls = [ids for sql, ids in db.calls if "investigation_ids" in sql]
    assert all(ids == ["case-allowed"] for ids in case_scoped_calls)
    assert any("ttl_iis_referrals_v2" in sql for sql, _ids in db.calls)
    assert "case-allowed" not in repr(result)
    assert "case-denied-after-selection" not in repr(result)


def test_closed_or_unauthorized_cases_are_excluded_from_action_register_scope():
    db = _AggregateDb()

    class Repository:
        def list_accessible(self, **_kwargs):
            return [
                {"investigation_id": "open-authorized", "status": "ACTIVE_INVESTIGATION", "authority_status": "AUTHORIZED"},
                {"investigation_id": "closed-authorized", "status": "CLOSED", "authority_status": "AUTHORIZED"},
                {"investigation_id": "open-pending", "status": "ACTIVE_INVESTIGATION", "authority_status": "PENDING"},
            ]

    result = read_investigation_action_oversight_summary(
        workspace_id=12,
        principal_id="44",
        access_purpose="Review active assigned investigations",
        db=db,
        case_repository=Repository(),
        case_access_checker=lambda *_args, **_kwargs: {"allowed": True},
        case_access_denied_exception=FakeCaseAccessDenied,
    )

    action_calls = [ids for sql, ids in db.calls if "ttl_iis_actions_v2" in sql]
    assert action_calls == [["open-authorized"]]
    assert result["data"]["actions"]["authorized_action_case_count"] == 1


def test_empty_authorized_case_set_returns_explicit_empty_scope_without_register_queries():
    db = _AggregateDb()

    class EmptyRepository:
        def list_accessible(self, **_kwargs):
            return []

    result = read_investigation_action_oversight_summary(
        workspace_id=12,
        principal_id="44",
        access_purpose="Review assigned investigation portfolio",
        db=db,
        case_repository=EmptyRepository(),
        case_access_checker=lambda *_args, **_kwargs: None,
        case_access_denied_exception=FakeCaseAccessDenied,
    )

    assert result["data"]["investigations"]["total_authorized"] == 0
    assert result["data"]["findings"]["current_total"] == 0
    assert result["data"]["actions"]["current_total"] == 0
    assert len(db.calls) == 1
    assert "ttl_iis_referrals_v2" in db.calls[0][0]
    assert result["data"]["intake"]["access_status"] == "available"
    assert any("does not establish" in message for message in result["data"]["limitations"])


def test_source_marks_the_candidate_cap_as_partial():
    db = _AggregateDb()

    class CappedRepository:
        def list_accessible(self, **_kwargs):
            return [
                {
                    "investigation_id": f"case-{index}",
                    "status": "ACTIVE_INVESTIGATION",
                    "authority_status": "PENDING",
                }
                for index in range(50)
            ]

    result = read_investigation_action_oversight_summary(
        workspace_id=12,
        principal_id="44",
        access_purpose="Review assigned investigation portfolio",
        db=db,
        case_repository=CappedRepository(),
        case_access_checker=lambda *_args, **_kwargs: None,
        case_access_denied_exception=FakeCaseAccessDenied,
    )

    assert result["source"]["status"] == "partial"
    assert result["data"]["case_scope"]["capped"] is True
    assert result["source"]["limitation_code"] == "AUTHORIZED_CASE_SCOPE_CAPPED"


def test_case_disappearing_between_candidate_selection_and_read_check_is_not_aggregated():
    db = _AggregateDb()

    class Repository:
        def list_accessible(self, **_kwargs):
            return [
                {"investigation_id": "still-readable", "status": "ACTIVE_INVESTIGATION", "authority_status": "AUTHORIZED"},
                {"investigation_id": "no-longer-present", "status": "ACTIVE_INVESTIGATION", "authority_status": "AUTHORIZED"},
            ]

    def check_access(_db, *, investigation_id, **_kwargs):
        if investigation_id == "no-longer-present":
            raise KeyError("Investigation not found")
        return {"allowed": True}

    result = read_investigation_action_oversight_summary(
        workspace_id=12,
        principal_id="44",
        access_purpose="Review assigned investigation portfolio",
        db=db,
        case_repository=Repository(),
        case_access_checker=check_access,
        case_access_denied_exception=FakeCaseAccessDenied,
    )

    assert result["data"]["investigations"]["total_authorized"] == 1
    case_scoped_calls = [ids for sql, ids in db.calls if "investigation_ids" in sql]
    assert case_scoped_calls
    assert all(ids == ["still-readable"] for ids in case_scoped_calls)


def test_dashboard_route_reuses_existing_dashboard_and_iis_read_boundaries():
    route_path = Path(__file__).parents[2] / "app" / "api" / "routes" / "dashboard_v2.py"
    source = route_path.read_text(encoding="utf-8")
    route_start = source.index('    "/investigation-action-oversight",')
    route_block = source[route_start:]

    assert "@with_workspace_rls_context" in route_block
    assert 'alias="X-IIS-Access-Purpose"' in route_block
    assert "Depends(_IIS_READ)" in route_block
    assert "Depends(_DASHBOARD_READ)" in route_block
    assert "_investigation_oversight_module_access(db, _iis_read)" in route_block
    assert "module_access=module_access" in route_block
    assert "Depends(_IIS_ANALYSIS_READ)" not in route_block
    assert "Depends(_IIS_ACTION_READ)" not in route_block
    assert "read_investigation_action_oversight_summary" in route_block



def test_module_access_restrictions_skip_specialist_register_queries():
    db = _AggregateDb()

    class Repository:
        def list_accessible(self, **_kwargs):
            return [{
                "investigation_id": "case-1",
                "status": "ACTIVE_INVESTIGATION",
                "case_type": "INSTITUTIONAL_REVIEW",
                "authority_status": "AUTHORIZED",
            }]

    result = read_investigation_action_oversight_summary(
        workspace_id=12,
        principal_id="44",
        access_purpose="Review assigned investigation portfolio",
        db=db,
        case_repository=Repository(),
        case_access_checker=lambda *_args, **_kwargs: {"allowed": True},
        case_access_denied_exception=FakeCaseAccessDenied,
        module_access={
            "intake": True,
            "authority_scope": False,
            "governance": False,
            "evidence": True,
            "temporal": False,
            "analysis": False,
            "actions": False,
            "reporting_closure": False,
        },
    )

    assert result["data"]["intake"]["access_status"] == "available"
    assert result["data"]["authority_scope"]["access_status"] == "restricted"
    assert result["data"]["governance"]["access_status"] == "restricted"
    assert result["data"]["temporal_reconstruction"]["access_status"] == "restricted"
    assert result["data"]["reporting_closure"]["access_status"] == "restricted"
    queried_sql = "\n".join(sql for sql, _ids in db.calls)
    assert "ttl_iis_mandates_v2" not in queried_sql
    assert "ttl_iis_questions_v2" not in queried_sql
    assert "ttl_iis_temporal_records_v2" not in queried_sql
    assert "ttl_iis_reports_v2" not in queried_sql
    assert "ttl_iis_actions_v2" not in queried_sql


def test_specialist_module_envelopes_are_returned_for_all_iis_dashboard_tabs():
    db = _AggregateDb()

    class Repository:
        def list_accessible(self, **_kwargs):
            return [{
                "investigation_id": "case-1",
                "status": "ACTIVE_INVESTIGATION",
                "authority_status": "AUTHORIZED",
            }]

    result = read_investigation_action_oversight_summary(
        workspace_id=12,
        principal_id="44",
        access_purpose="Review assigned investigation portfolio",
        db=db,
        case_repository=Repository(),
        case_access_checker=lambda *_args, **_kwargs: {"allowed": True},
        case_access_denied_exception=FakeCaseAccessDenied,
    )
    data = result["data"]
    assert set(data["module_access"]) == {
        "intake", "authority_scope", "governance", "evidence",
        "temporal", "analysis", "actions", "reporting_closure",
    }
    for key in ("intake", "authority_scope", "governance", "evidence_preservation", "temporal_reconstruction", "investigative_analysis", "reporting_closure"):
        assert data[key]["access_status"] == "available"
        assert isinstance(data[key]["dimensions"], dict)


def test_case_access_route_uses_batch_policy_and_keeps_per_case_audit():
    from app.services.investigation_center_v2.policies import access_policy

    case = {
        "investigation_id": "case-1",
        "workspace_id": 12,
        "claim_id": 77,
        "version_number": 3,
        "case_classification": "CONFIDENTIAL",
        "initiated_by_user_id": "99",
        "subject_reference_json": {"type": "LEGAL_ENTITY", "id": "entity-1"},
    }
    assignment = {
        "investigation_id": "case-1",
        "assignment_id": "assignment-1",
        "role": "CASE_MANAGER",
        "actions_json": ["READ"],
        "clearance_level": "RESTRICTED",
        "access_boundary_json": {
            "subject_reference": {"type": "LEGAL_ENTITY", "id": "entity-1"},
            "claim_id": 77,
            "claim_version": 3,
        },
    }

    class BatchDb:
        def __init__(self, *, locked_assignment=None, conflicts=None):
            self.locked_assignment = locked_assignment or assignment
            self.conflicts = conflicts or []
            self.calls = []
            self.commits = 0
            self.audit_payloads = []

        def execute(self, statement, parameters=None):
            sql = str(statement)
            self.calls.append((sql, parameters))
            if "INSERT INTO ttl_iis_access_decisions_v2" in sql:
                self.audit_payloads.extend(parameters if isinstance(parameters, list) else [parameters])
                return _MappingsResult([])
            if "FROM ttl_investigation_cases_v2" in sql:
                return _MappingsResult([case])
            if "FROM ttl_iis_case_access_v2" in sql:
                selected = self.locked_assignment if "FOR SHARE" in sql else assignment
                return _MappingsResult([selected] if selected else [])
            if "FROM ttl_iis_case_conflicts_v2" in sql:
                return _MappingsResult(self.conflicts)
            return _MappingsResult([])

        def commit(self):
            self.commits += 1

    db = BatchDb()
    with patch.object(access_policy, "require_iis_case_action_entitlements") as entitlement_check:
        result = access_policy.require_case_read_access_batch(
            db,
            workspace_id=12,
            investigation_ids=["case-1"],
            principal_id="44",
            purpose="Review assigned investigation portfolio",
        )

    assert list(result) == ["case-1"]
    assert result["case-1"]["assignment_id"] == "assignment-1"
    entitlement_check.assert_called_once_with(db, workspace_id=12, action="READ")
    assert db.commits == 1
    assert len(db.audit_payloads) == 1
    assert db.audit_payloads[0]["permitted"] is True
    assert db.audit_payloads[0]["action"] == "READ"
    assert sum(1 for sql, _params in db.calls if "FOR SHARE" in sql) == 3


def test_case_access_batch_fails_closed_when_assignment_changes_before_revalidation():
    from app.services.investigation_center_v2.policies import access_policy

    replacement_assignment = {
        "investigation_id": "case-1",
        "assignment_id": "assignment-2",
        "role": "CASE_MANAGER",
        "actions_json": ["READ"],
        "clearance_level": "RESTRICTED",
        "access_boundary_json": {
            "subject_reference": {"type": "LEGAL_ENTITY", "id": "entity-1"},
            "claim_id": 77,
            "claim_version": 3,
        },
    }
    # Keep the setup concise by using the same contract rows as the success test.
    case = {
        "investigation_id": "case-1", "workspace_id": 12, "claim_id": 77,
        "version_number": 3, "case_classification": "CONFIDENTIAL",
        "initiated_by_user_id": "99",
        "subject_reference_json": {"type": "LEGAL_ENTITY", "id": "entity-1"},
    }
    initial_assignment = {
        "investigation_id": "case-1", "assignment_id": "assignment-1",
        "role": "CASE_MANAGER", "actions_json": ["READ"],
        "clearance_level": "RESTRICTED",
        "access_boundary_json": {
            "subject_reference": {"type": "LEGAL_ENTITY", "id": "entity-1"},
            "claim_id": 77, "claim_version": 3,
        },
    }

    class BatchDb:
        def __init__(self):
            self.audit_payloads = []
            self.commits = 0

        def execute(self, statement, parameters=None):
            sql = str(statement)
            if "INSERT INTO ttl_iis_access_decisions_v2" in sql:
                self.audit_payloads.extend(parameters if isinstance(parameters, list) else [parameters])
                return _MappingsResult([])
            if "FROM ttl_investigation_cases_v2" in sql:
                return _MappingsResult([case])
            if "FROM ttl_iis_case_access_v2" in sql:
                row = replacement_assignment if "FOR SHARE" in sql else initial_assignment
                return _MappingsResult([row])
            if "FROM ttl_iis_case_conflicts_v2" in sql:
                return _MappingsResult([])
            return _MappingsResult([])

        def commit(self):
            self.commits += 1

    db = BatchDb()
    with patch.object(access_policy, "require_iis_case_action_entitlements"):
        result = access_policy.require_case_read_access_batch(
            db,
            workspace_id=12,
            investigation_ids=["case-1"],
            principal_id="44",
            purpose="Review assigned investigation portfolio",
        )

    assert result == {}
    assert db.commits == 2
    assert len(db.audit_payloads) == 2
    assert [entry["permitted"] for entry in db.audit_payloads] == [True, False]
    assert db.audit_payloads[-1]["reason"] == "ASSIGNMENT_CHANGED_DURING_ACCESS_REVALIDATION"


def test_specialist_register_aggregates_use_their_own_case_scoped_read_actions():
    db = _AggregateDb()

    class Repository:
        def list_accessible(self, **_kwargs):
            return [
                {"investigation_id": "case-one", "status": "ACTIVE_INVESTIGATION", "authority_status": "AUTHORIZED"},
                {"investigation_id": "case-two", "status": "ACTIVE_INVESTIGATION", "authority_status": "AUTHORIZED"},
            ]

    checked = []

    def checker(_db, *, investigation_id, action, **_kwargs):
        checked.append((investigation_id, action))
        if investigation_id == "case-two" and action == "READ_ANALYSIS":
            raise FakeCaseAccessDenied("analysis case action not granted")
        return {"action": action}

    result = read_investigation_action_oversight_summary(
        workspace_id=12,
        principal_id="44",
        access_purpose="Review assigned investigation portfolio",
        db=db,
        case_repository=Repository(),
        case_access_checker=checker,
        case_access_denied_exception=FakeCaseAccessDenied,
    )

    analysis_queries = [
        ids for sql, ids in db.calls if "ttl_iis_analysis_workpapers_v2" in sql
    ]
    temporal_queries = [
        ids for sql, ids in db.calls if "ttl_iis_temporal_records_v2" in sql
    ]
    reporting_queries = [
        ids for sql, ids in db.calls if "ttl_iis_reports_v2" in sql
    ]
    findings_queries = [
        ids for sql, ids in db.calls if "ttl_iis_finding_versions_v2" in sql
    ]

    assert analysis_queries == [["case-one"]]
    assert temporal_queries == [["case-one", "case-two"]]
    assert reporting_queries == [["case-one", "case-two"]]
    # Findings and conclusions are part of Investigative Analysis and must
    # follow the exact READ_ANALYSIS case scope, not general case READ.
    assert findings_queries == [["case-one"]]
    assert result["data"]["investigative_analysis"]["authorized_case_count"] == 1
    assert result["data"]["findings"]["authorized_analysis_case_count"] == 1
    assert result["data"]["conclusions"]["authorized_analysis_case_count"] == 1
    assert result["data"]["reporting_closure"]["authorized_case_count"] == 2
    assert result["source"]["status"] == "partial"
    assert result["source"]["limitation_code"] == "IIS_CASE_ACTION_SCOPE_LIMITED"
    assert ("case-two", "READ_ANALYSIS") in checked


def test_batch_read_policy_evaluates_multiple_case_actions_in_one_query_set():
    from app.services.investigation_center_v2.policies import access_policy

    case = {
        "investigation_id": "case-1",
        "workspace_id": 12,
        "claim_id": 77,
        "version_number": 3,
        "case_classification": "CONFIDENTIAL",
        "initiated_by_user_id": "99",
        "subject_reference_json": {"type": "LEGAL_ENTITY", "id": "entity-1"},
    }
    assignment = {
        "investigation_id": "case-1",
        "assignment_id": "assignment-1",
        "role": "OBSERVER",
        "actions_json": ["READ"],
        "clearance_level": "RESTRICTED",
        "access_boundary_json": {
            "subject_reference": {"type": "LEGAL_ENTITY", "id": "entity-1"},
            "claim_id": 77,
            "claim_version": 3,
        },
    }

    class BatchDb:
        def __init__(self):
            self.calls = []
            self.audit_payloads = []
            self.commits = 0

        def execute(self, statement, parameters=None):
            sql = str(statement)
            self.calls.append(sql)
            if "INSERT INTO ttl_iis_access_decisions_v2" in sql:
                self.audit_payloads.extend(parameters if isinstance(parameters, list) else [parameters])
                return _MappingsResult([])
            if "FROM ttl_investigation_cases_v2" in sql:
                return _MappingsResult([case])
            if "FROM ttl_iis_case_access_v2" in sql:
                return _MappingsResult([assignment])
            if "FROM ttl_iis_case_conflicts_v2" in sql:
                return _MappingsResult([])
            return _MappingsResult([])

        def commit(self):
            self.commits += 1

    db = BatchDb()
    with patch.object(access_policy, "require_iis_case_action_entitlements") as entitlement_check:
        result = access_policy.require_case_read_access_batch_for_actions(
            db,
            workspace_id=12,
            investigation_ids=["case-1"],
            principal_id="44",
            purpose="Review assigned investigation portfolio",
            actions=("READ", "READ_TEMPORAL", "READ_ANALYSIS", "READ_REPORTS"),
            prevalidated_entitlement_actions={"READ", "READ_TEMPORAL", "READ_ANALYSIS", "READ_REPORTS"},
        )

    assert list(result["READ"]) == ["case-1"]
    assert list(result["READ_TEMPORAL"]) == ["case-1"]
    assert result["READ_ANALYSIS"] == {}
    assert list(result["READ_REPORTS"]) == ["case-1"]
    entitlement_check.assert_not_called()
    assert len(db.audit_payloads) == 4
    assert {(row["action"], row["permitted"]) for row in db.audit_payloads} == {
        ("READ", True),
        ("READ_TEMPORAL", True),
        ("READ_ANALYSIS", False),
        ("READ_REPORTS", True),
    }
    assert sum(1 for sql in db.calls if "FOR SHARE" in sql) == 3
    assert sum(1 for sql in db.calls if "FROM ttl_investigation_cases_v2" in sql) == 2
    assert sum(1 for sql in db.calls if "FROM ttl_iis_case_access_v2" in sql) == 2
    assert sum(1 for sql in db.calls if "FROM ttl_iis_case_conflicts_v2" in sql) == 2



def test_batch_access_policy_marks_exhausted_lock_revalidation_as_unstable():
    policy_path = Path(__file__).parents[2] / "app" / "services" / "investigation_center_v2" / "policies" / "access_policy.py"
    source = policy_path.read_text(encoding="utf-8")
    assert '(case_id, action, False, "ACCESS_REVALIDATION_UNSTABLE")' in source
    assert '"ACCESS_REVALIDATION_UNSTABLE",' in source


def test_batch_case_read_denies_active_conflict_and_audits_each_requested_action():
    from app.services.investigation_center_v2.policies import access_policy

    case = {
        "investigation_id": "case-conflicted",
        "workspace_id": 12,
        "claim_id": 77,
        "version_number": 3,
        "case_classification": "CONFIDENTIAL",
        "initiated_by_user_id": "99",
        "subject_reference_json": {"type": "LEGAL_ENTITY", "id": "entity-1"},
    }
    assignment = {
        "investigation_id": "case-conflicted",
        "assignment_id": "assignment-1",
        "role": "OBSERVER",
        "actions_json": ["READ"],
        "clearance_level": "RESTRICTED",
        "access_boundary_json": {
            "subject_reference": {"type": "LEGAL_ENTITY", "id": "entity-1"},
            "claim_id": 77,
            "claim_version": 3,
        },
    }
    conflict = {
        "investigation_id": "case-conflicted",
        "conflict_id": "conflict-1",
        "conflict_status": "DECLARED",
    }

    class BatchDb:
        def __init__(self):
            self.audit_payloads = []
            self.commits = 0
            self.calls = []

        def execute(self, statement, parameters=None):
            sql = str(statement)
            self.calls.append(sql)
            if "INSERT INTO ttl_iis_access_decisions_v2" in sql:
                self.audit_payloads.extend(parameters if isinstance(parameters, list) else [parameters])
                return _MappingsResult([])
            if "FROM ttl_investigation_cases_v2" in sql:
                return _MappingsResult([case])
            if "FROM ttl_iis_case_access_v2" in sql:
                return _MappingsResult([assignment])
            if "FROM ttl_iis_case_conflicts_v2" in sql:
                return _MappingsResult([conflict])
            return _MappingsResult([])

        def commit(self):
            self.commits += 1

    db = BatchDb()
    with patch.object(access_policy, "require_iis_case_action_entitlements") as entitlement_check:
        result = access_policy.require_case_read_access_batch_for_actions(
            db,
            workspace_id=12,
            investigation_ids=["case-conflicted"],
            principal_id="44",
            purpose="Review assigned investigation portfolio",
            actions=("READ", "READ_TEMPORAL"),
            prevalidated_entitlement_actions={"READ", "READ_TEMPORAL"},
        )

    assert result == {"READ": {}, "READ_TEMPORAL": {}}
    assert len(db.audit_payloads) == 2
    assert {(row["action"], row["permitted"], row["reason"]) for row in db.audit_payloads} == {
        ("READ", False, "ACTIVE_CONFLICT_REQUIRES_RECUSAL"),
        ("READ_TEMPORAL", False, "ACTIVE_CONFLICT_REQUIRES_RECUSAL"),
    }
    assert db.commits == 1
    assert not any("FOR SHARE" in sql for sql in db.calls)
    entitlement_check.assert_not_called()


def test_batch_case_read_requires_detailed_purpose_for_restricted_classification():
    from app.services.investigation_center_v2.policies import access_policy

    case = {
        "investigation_id": "case-restricted",
        "workspace_id": 12,
        "claim_id": 77,
        "version_number": 3,
        "case_classification": "RESTRICTED",
        "initiated_by_user_id": "99",
        "subject_reference_json": {"type": "LEGAL_ENTITY", "id": "entity-1"},
    }
    assignment = {
        "investigation_id": "case-restricted",
        "assignment_id": "assignment-1",
        "role": "OBSERVER",
        "actions_json": ["READ"],
        "clearance_level": "RESTRICTED",
        "access_boundary_json": {
            "subject_reference": {"type": "LEGAL_ENTITY", "id": "entity-1"},
            "claim_id": 77,
            "claim_version": 3,
        },
    }

    class BatchDb:
        def __init__(self):
            self.audit_payloads = []
            self.commits = 0

        def execute(self, statement, parameters=None):
            sql = str(statement)
            if "INSERT INTO ttl_iis_access_decisions_v2" in sql:
                self.audit_payloads.extend(parameters if isinstance(parameters, list) else [parameters])
                return _MappingsResult([])
            if "FROM ttl_investigation_cases_v2" in sql:
                return _MappingsResult([case])
            if "FROM ttl_iis_case_access_v2" in sql:
                return _MappingsResult([assignment])
            if "FROM ttl_iis_case_conflicts_v2" in sql:
                return _MappingsResult([])
            return _MappingsResult([])

        def commit(self):
            self.commits += 1

    db = BatchDb()
    result = access_policy.require_case_read_access_batch_for_actions(
        db,
        workspace_id=12,
        investigation_ids=["case-restricted"],
        principal_id="44",
        purpose="Need to review",
        actions=("READ",),
        prevalidated_entitlement_actions={"READ"},
    )

    assert result == {"READ": {}}
    assert len(db.audit_payloads) == 1
    assert db.audit_payloads[0]["permitted"] is False
    assert db.audit_payloads[0]["reason"] == "RESTRICTED_CASE_REQUIRES_DETAILED_PURPOSE"
    assert db.commits == 1
