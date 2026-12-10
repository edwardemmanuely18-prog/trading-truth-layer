from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.services.administration_v2.access_catalog import (
    CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE,
    SYSTEM_ACCESS_BASELINE_CODES,
    WORKSPACE_OWNER_BASELINE_CODES,
)


def test_assignment_model_check_constraint_matches_canonical_system_baselines():
    constraint = next(
        item
        for item in WorkspaceMemberAccessAssignment.__table__.constraints
        if item.name == "ck_access_assignment_baseline_code"
    )
    expression = str(constraint.sqltext)

    assert CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE in SYSTEM_ACCESS_BASELINE_CODES
    assert CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE not in WORKSPACE_OWNER_BASELINE_CODES
    assert "workspace_owner_v1" in expression
    assert "workspace_owner_v2" in expression
    assert CUSTOMER_PRE_SUBSCRIPTION_BASELINE_CODE in expression
