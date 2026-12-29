from types import SimpleNamespace

import pytest

from app.api.routes.billing_v2 import _workspace_billing_plan_projection


@pytest.mark.parametrize(
    "legacy_plan_code",
    ["starter", "legacy_starter", "starter_v1", None, ""],
)
def test_legacy_customer_without_paid_subscription_uses_effective_sandbox_projection(legacy_plan_code):
    workspace = SimpleNamespace(
        plan_code=legacy_plan_code,
        is_internal_workspace=0,
    )

    assert _workspace_billing_plan_projection(workspace, None) == ("sandbox", "Sandbox")


def test_internal_workspace_keeps_its_existing_baseline_without_paid_subscription():
    workspace = SimpleNamespace(
        plan_code="starter",
        is_internal_workspace=1,
    )

    assert _workspace_billing_plan_projection(workspace, None) == ("starter", "Starter")


@pytest.mark.parametrize(
    "subscription",
    [
        {"plan_key": "professional", "plan_label": "Professional Annual"},
        {"plan_key": "firm", "plan_label": None},
        {"plan_key": "institutional", "plan_label": "Institutional"},
    ],
)
def test_paid_subscription_remains_authoritative_over_legacy_workspace_plan(subscription):
    workspace = SimpleNamespace(
        plan_code="starter",
        is_internal_workspace=0,
    )

    plan_key, plan_label = _workspace_billing_plan_projection(workspace, subscription)

    assert plan_key == subscription["plan_key"]
    if subscription.get("plan_label"):
        assert plan_label == subscription["plan_label"]
    else:
        assert plan_label == "Firm"


def test_missing_workspace_without_subscription_does_not_invent_a_plan():
    assert _workspace_billing_plan_projection(None, None) == (None, None)


def test_subscription_plan_key_without_label_uses_canonical_display_name():
    workspace = SimpleNamespace(plan_code="starter", is_internal_workspace=0)

    assert _workspace_billing_plan_projection(
        workspace,
        {"plan_key": "professional", "plan_label": ""},
    ) == ("professional", "Professional")
