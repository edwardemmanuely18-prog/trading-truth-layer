from datetime import datetime, timezone, timedelta
import importlib.util
from pathlib import Path
import sys
import types
import pytest

from app.services.investigation_center_v2.contracts.assignment import (
    AssignmentValidationError, ROLE_ACTIONS, normalize_assignment,
    normalize_conflict, validate_role_separation,
)
from app.services.investigation_center_v2.policies.assignment_policy import (
    validate_assignment_set, validate_reviewer_independence,
    validate_approver_independence,
)

CASE = {"case_classification": "CONFIDENTIAL"}


def payload(**overrides):
    base = {
        "user_id": 42,
        "role": "INVESTIGATOR",
        "assignment_reason": "Assigned to examine the approved case workstream.",
        "clearance_level": "CONFIDENTIAL",
    }
    base.update(overrides)
    return base


def test_role_action_matrix_has_no_approver_assignment():
    assert set(ROLE_ACTIONS) == {
        "CASE_LEAD", "CASE_MANAGER", "INVESTIGATOR", "REVIEWER",
        "WORKPLAN_REVIEWER", "OBSERVER",
    }
    assert "APPROVER" not in ROLE_ACTIONS
    assert "APPROVE" not in {action for actions in ROLE_ACTIONS.values() for action in actions}


def test_assignment_defaults_to_case_clearance_and_utc_time():
    result = normalize_assignment(payload(clearance_level=None), CASE)
    assert result["clearance_level"] == "CONFIDENTIAL"
    assert result["effective_at"].tzinfo == timezone.utc
    assert "CONTRIBUTE" in result["actions"]


def test_assignment_rejects_clearance_below_case_classification():
    with pytest.raises(AssignmentValidationError, match="below case classification"):
        normalize_assignment(payload(clearance_level="INTERNAL"), CASE)


def test_assignment_rejects_naive_effective_or_expiry_time():
    with pytest.raises(AssignmentValidationError, match="timezone-aware"):
        normalize_assignment(payload(effective_at="2026-11-09T10:00:00"), CASE)


def test_assignment_rejects_expiry_before_effective_time():
    effective = datetime.now(timezone.utc)
    with pytest.raises(AssignmentValidationError, match="later than effective_at"):
        normalize_assignment(payload(effective_at=effective, expires_at=effective - timedelta(seconds=1)), CASE)


def test_approver_must_use_authority_flow():
    with pytest.raises(AssignmentValidationError, match="IIS-02 authority approver endpoint"):
        normalize_assignment(payload(role="APPROVER"), CASE)


def test_reviewer_cannot_combine_with_operational_role():
    with pytest.raises(AssignmentValidationError, match="cannot hold operational"):
        validate_role_separation({"INVESTIGATOR"}, "REVIEWER")


def test_operational_role_cannot_combine_with_reviewer_or_approver():
    with pytest.raises(AssignmentValidationError):
        validate_role_separation({"REVIEWER"}, "CASE_MANAGER")
    with pytest.raises(AssignmentValidationError):
        validate_role_separation({"APPROVER"}, "INVESTIGATOR")


def test_duplicate_case_lead_is_rejected():
    with pytest.raises(AssignmentValidationError, match="only one active CASE_LEAD"):
        validate_assignment_set([{"role": "CASE_LEAD"}], "CASE_LEAD")


def test_conflict_declaration_requires_substance():
    result = normalize_conflict({"conflict_type": "FINANCIAL_INTEREST", "declaration": "I hold a disclosed financial relationship with the subject."})
    assert result["conflict_type"] == "FINANCIAL_INTEREST"
    with pytest.raises(AssignmentValidationError):
        normalize_conflict({"conflict_type": "OTHER", "declaration": "too short"})


def test_reviewer_cannot_review_own_workplan():
    with pytest.raises(AssignmentValidationError, match="cannot act as its independent reviewer"):
        validate_reviewer_independence(actor_id="7", creator_id="7", submitter_id="8")


def test_approver_must_be_separate_from_author_submitter_and_reviewer():
    with pytest.raises(AssignmentValidationError, match="cannot approve"):
        validate_approver_independence(actor_id="9", creator_id="7", submitter_id="8", reviewer_id="9")
    validate_approver_independence(actor_id="10", creator_id="7", submitter_id="8", reviewer_id="9")


def test_conflict_declaration_is_a_registered_authorization_capability():
    # Load these pure vocabulary modules without importing the package __init__,
    # which also imports SQLAlchemy models and the omitted app.core.db module.
    package_name = "_iis_batch1_authz_contract_test"
    package_path = Path(__file__).parents[3] / "services" / "authorization_v2"
    package = types.ModuleType(package_name)
    package.__path__ = [str(package_path)]
    sys.modules[package_name] = package

    for module_name in ("capabilities", "policies"):
        spec = importlib.util.spec_from_file_location(
            f"{package_name}.{module_name}", package_path / f"{module_name}.py",
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)

    capabilities = sys.modules[f"{package_name}.capabilities"]
    policies = sys.modules[f"{package_name}.policies"]
    assert capabilities.INVESTIGATION_CONFLICT_DECLARE in capabilities.ALL_CAPABILITIES
    assert "investigation.conflict.declare" in policies.POLICY_REGISTRY
