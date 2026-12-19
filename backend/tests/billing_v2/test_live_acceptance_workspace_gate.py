from pathlib import Path

import pytest

from app.services.billing_v2.live_acceptance import live_acceptance_workspace_allowed


@pytest.mark.parametrize(
    "workspace_id, configured_workspace_id",
    [(7, "7"), ("7", 7), ("007", "7")],
)
def test_live_acceptance_allows_only_the_configured_workspace(workspace_id, configured_workspace_id):
    assert live_acceptance_workspace_allowed(
        workspace_id,
        enabled=True,
        paddle_environment="production",
        configured_workspace_id=configured_workspace_id,
    ) is True


@pytest.mark.parametrize(
    "workspace_id, configured_workspace_id",
    [
        (8, "7"),
        (None, "7"),
        (True, "1"),
        (1, ""),
        (1, "not-an-id"),
        (0, "1"),
        (-1, "1"),
        (2_147_483_648, "1"),
    ],
)
def test_live_acceptance_fails_closed_for_nonmatching_or_invalid_workspace_ids(workspace_id, configured_workspace_id):
    assert live_acceptance_workspace_allowed(
        workspace_id,
        enabled=True,
        paddle_environment="production",
        configured_workspace_id=configured_workspace_id,
    ) is False


@pytest.mark.parametrize("environment", ["sandbox", "staging", "", "Production-typo"])
def test_live_acceptance_is_production_only(environment):
    assert live_acceptance_workspace_allowed(
        7,
        enabled=True,
        paddle_environment=environment,
        configured_workspace_id="7",
    ) is False


def test_live_acceptance_is_disabled_by_default():
    assert live_acceptance_workspace_allowed(
        7,
        enabled=False,
        paddle_environment="production",
        configured_workspace_id="7",
    ) is False


def test_public_pricing_remains_behind_the_original_global_readiness_gate():
    route = Path(__file__).resolve().parents[2] / "app/api/routes/billing_v2.py"
    source = route.read_text(encoding="utf-8")
    public_handler = source.split('@router.get("/catalogue/public")', 1)[1].split(
        '@router.get("/workspaces/{workspace_id}/catalogue")', 1
    )[0]
    assert "public_readiness = _checkout_activation_diagnostics(paid_rows)" in public_handler
    assert "_workspace_checkout_readiness" not in public_handler
    assert '"restricted_live_acceptance"' not in public_handler


def test_workspace_checkout_guard_requires_exact_workspace_allowlist():
    route = Path(__file__).resolve().parents[2] / "app/api/routes/billing_v2.py"
    source = route.read_text(encoding="utf-8")
    assert "live_acceptance_workspace_allowed(" in source
    assert 'TTL_BILLING_LIVE_ACCEPTANCE_MODE_ENABLED' in source
    assert 'TTL_BILLING_LIVE_ACCEPTANCE_WORKSPACE_ID' in source
    assert "_ensure_workspace_checkout_activation_ready(list_purchasable_prices(db), workspace_id)" in source

def _readiness_rows():
    return [
        {"plan_key": plan, "billing_interval": interval, "currency": "USD", "amount_minor": 100}
        for plan in ("professional", "firm", "institutional")
        for interval in ("month", "year")
    ]


def _live_readiness_options():
    return {
        "billing_v2_enabled": True,
        "entitlements_v2_enabled": True,
        "usage_metering_v2_enabled": True,
        "billing_processor_enabled": True,
        "public_pricing_operational_attested": False,
        "paddle_api_key": "dedicated_live_v2_key_not_real",
        "paddle_webhook_secret": "dedicated_live_v2_secret_not_real",
        "legacy_paddle_api_key": None,
        "legacy_paddle_webhook_secret": None,
        "paddle_environment": "production",
        "paddle_api_base_url": "https://api.paddle.com",
    }


def test_restricted_mode_only_overrides_global_operational_attestation():
    from app.services.billing_v2.readiness import checkout_activation_ready

    rows = _readiness_rows()
    options = _live_readiness_options()
    assert checkout_activation_ready(rows, **options) is False

    options["public_pricing_operational_attested"] = True
    assert checkout_activation_ready(rows, **options) is True

    for disabled_gate in (
        "billing_v2_enabled",
        "entitlements_v2_enabled",
        "usage_metering_v2_enabled",
        "billing_processor_enabled",
    ):
        blocked = dict(options)
        blocked[disabled_gate] = False
        assert checkout_activation_ready(rows, **blocked) is False

    bad_host = dict(options, paddle_api_base_url="https://sandbox-api.paddle.com")
    assert checkout_activation_ready(rows, **bad_host) is False

    missing_price = dict(options)
    assert checkout_activation_ready(rows[:-1], **missing_price) is False


def test_checkout_readiness_diagnostics_identify_only_safe_blocker_codes():
    from app.services.billing_v2.readiness import checkout_activation_diagnostics

    options = _live_readiness_options()
    result = checkout_activation_diagnostics(_readiness_rows(), **options)
    assert result == {
        "ready": False,
        "blocking_reasons": ["public_pricing_operational_attestation_missing"],
    }

    options["public_pricing_operational_attested"] = True
    result = checkout_activation_diagnostics(_readiness_rows(), **options)
    assert result == {"ready": True, "blocking_reasons": []}


@pytest.mark.parametrize(
    "field,expected_reason",
    [
        ("billing_v2_enabled", "billing_v2_disabled"),
        ("entitlements_v2_enabled", "entitlements_v2_disabled"),
        ("usage_metering_v2_enabled", "usage_metering_v2_disabled"),
        ("billing_processor_enabled", "billing_processor_disabled"),
    ],
)
def test_checkout_readiness_diagnostics_identify_disabled_runtime_controls(field, expected_reason):
    from app.services.billing_v2.readiness import checkout_activation_diagnostics

    options = _live_readiness_options()
    options["public_pricing_operational_attested"] = True
    options[field] = False
    result = checkout_activation_diagnostics(_readiness_rows(), **options)
    assert result["ready"] is False
    assert expected_reason in result["blocking_reasons"]


def test_checkout_readiness_diagnostics_never_expose_credentials():
    from app.services.billing_v2.readiness import checkout_activation_diagnostics

    options = _live_readiness_options()
    options["public_pricing_operational_attested"] = True
    options["legacy_paddle_api_key"] = options["paddle_api_key"]
    options["legacy_paddle_webhook_secret"] = options["paddle_webhook_secret"]
    result = checkout_activation_diagnostics(_readiness_rows(), **options)
    rendered = repr(result)
    assert "dedicated_live_v2_key_not_real" not in rendered
    assert "dedicated_live_v2_secret_not_real" not in rendered
    assert "legacy_api_key_collision" in result["blocking_reasons"]
    assert "legacy_webhook_secret_collision" in result["blocking_reasons"]


def test_checkout_readiness_diagnostics_reject_invalid_catalogue_amount_and_host():
    from app.services.billing_v2.readiness import checkout_activation_diagnostics

    options = _live_readiness_options()
    options["public_pricing_operational_attested"] = True
    rows = _readiness_rows()
    rows[0]["amount_minor"] = "not-an-integer"
    options["paddle_api_base_url"] = "https://sandbox-api.paddle.com"
    result = checkout_activation_diagnostics(rows, **options)
    assert result["ready"] is False
    assert "paid_catalogue_amount_invalid" in result["blocking_reasons"]
    assert "paddle_v2_host_environment_mismatch" in result["blocking_reasons"]



def test_checkout_activation_diagnostics_report_public_attestation_separately_from_restricted_live():
    from app.services.billing_v2.readiness import checkout_activation_diagnostics

    options = _live_readiness_options()
    restricted = checkout_activation_diagnostics(
        _readiness_rows(), **{**options, "public_pricing_operational_attested": True}
    )
    public = checkout_activation_diagnostics(_readiness_rows(), **options)
    assert restricted == {"ready": True, "blocking_reasons": []}
    assert public == {
        "ready": False,
        "blocking_reasons": ["public_pricing_operational_attestation_missing"],
    }


def test_readiness_diagnostic_rejects_duplicate_legacy_credentials_without_disclosing_them():
    from app.services.billing_v2.readiness import checkout_activation_diagnostics

    options = _live_readiness_options()
    options["public_pricing_operational_attested"] = True
    options["legacy_paddle_api_key"] = options["paddle_api_key"]
    options["legacy_paddle_webhook_secret"] = options["paddle_webhook_secret"]
    diagnostic = checkout_activation_diagnostics(_readiness_rows(), **options)
    assert diagnostic["ready"] is False
    assert diagnostic["blocking_reasons"] == [
        "legacy_api_key_collision",
        "legacy_webhook_secret_collision",
    ]
    assert all(secret not in repr(diagnostic) for secret in (
        options["paddle_api_key"], options["paddle_webhook_secret"]
    ))


def test_readiness_diagnostic_reports_host_and_catalogue_blockers_independently():
    from app.services.billing_v2.readiness import checkout_activation_diagnostics

    options = _live_readiness_options()
    options["public_pricing_operational_attested"] = True
    options["paddle_api_base_url"] = "https://sandbox-api.paddle.com"
    rows = _readiness_rows()
    rows[0]["amount_minor"] = "not-a-number"
    diagnostic = checkout_activation_diagnostics(rows, **options)
    assert diagnostic["ready"] is False
    assert "paid_catalogue_amount_invalid" in diagnostic["blocking_reasons"]
    assert "paddle_v2_host_environment_mismatch" in diagnostic["blocking_reasons"]
