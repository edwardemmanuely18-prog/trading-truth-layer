import json

import httpx
import pytest

from app.services.billing_v2.paddle.client import (
    PaddleV2APIError,
    PaddleV2Client,
    PaddleV2ConfigurationError,
)


def _client(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return PaddleV2Client(
        api_key="unit_test_paddle_key_not_real",
        enabled=True,
        http_client=http,
    ), http


def test_client_fails_closed_without_enabled_flag_or_key():
    with pytest.raises(PaddleV2ConfigurationError):
        PaddleV2Client(api_key="pdl_test", enabled=False)
    with pytest.raises(PaddleV2ConfigurationError):
        PaddleV2Client(api_key=None, enabled=True)


def test_client_rejects_non_https_base_url():
    with pytest.raises(PaddleV2ConfigurationError):
        PaddleV2Client(
            api_key="pdl_test",
            base_url="http://api.paddle.com",
            enabled=True,
        )


def test_client_rejects_non_paddle_https_host():
    with pytest.raises(PaddleV2ConfigurationError):
        PaddleV2Client(
            api_key="pdl_test",
            base_url="https://attacker.example",
            enabled=True,
        )


def test_client_accepts_official_sandbox_host():
    client = PaddleV2Client(
        api_key="pdl_test",
        base_url="https://sandbox-api.paddle.com",
        enabled=True,
    )
    client.close()



def test_get_price_reads_the_exact_canonical_price():
    captured = {}

    def handler(request):
        captured["method"] = request.method
        captured["url"] = str(request.url)
        return httpx.Response(200, json={"data": {"id": "pri_" + "f" * 26}})

    client, http = _client(handler)
    try:
        response = client.get_price("pri_" + "f" * 26)
        assert response["data"]["id"] == "pri_" + "f" * 26
        assert captured["method"] == "GET"
        assert captured["url"].endswith("/prices/" + "pri_" + "f" * 26)
    finally:
        client.close()
        http.close()


def test_update_price_trial_sets_free_30_day_payment_method_required_trial():
    captured = {}

    def handler(request):
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "data": {
                    "id": "pri_" + "g" * 26,
                    "trial_period": {
                        "interval": "day",
                        "frequency": 30,
                        "requires_payment_method": True,
                        "unit_price": None,
                    },
                }
            },
        )

    client, http = _client(handler)
    try:
        response = client.update_price_trial(paddle_price_id="pri_" + "g" * 26)
        assert response["data"]["id"] == "pri_" + "g" * 26
        assert captured["method"] == "PATCH"
        assert captured["url"].endswith("/prices/" + "pri_" + "g" * 26)
        assert captured["payload"] == {
            "trial_period": {
                "interval": "day",
                "frequency": 30,
                "requires_payment_method": True,
                "unit_price": None,
            }
        }
        # Explicit null means a free trial; recurring price fields remain untouched.
        assert captured["payload"]["trial_period"]["unit_price"] is None
        assert "billing_cycle" not in captured["payload"]
    finally:
        client.close()
        http.close()


@pytest.mark.parametrize(
    "price_id,interval,frequency",
    [
        ("not-a-price-id", "day", 30),
        ("pri_" + "h" * 26, "minute", 30),
        ("pri_" + "h" * 26, "day", 0),
        ("pri_" + "h" * 26, "day", 366),
    ],
)
def test_update_price_trial_rejects_invalid_ids_or_trial_periods(price_id, interval, frequency):
    client, http = _client(lambda _request: pytest.fail("Invalid trial input must not call Paddle."))
    try:
        with pytest.raises(ValueError):
            client.update_price_trial(
                paddle_price_id=price_id,
                interval=interval,
                frequency=frequency,
            )
    finally:
        client.close()
        http.close()


def test_checkout_transaction_sets_checkout_enablement_and_ttl_correlation():
    captured = {}

    def handler(request):
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["headers"] = request.headers
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(201, json={"data": {"id": "txn_" + "a" * 26}})

    client, http = _client(handler)
    try:
        response = client.create_checkout_transaction(
            paddle_price_id="pri_" + "b" * 26,
            checkout_attempt_id="checkout-attempt-123",
            billing_account_ref="billing-account-123",
            plan_version_ref="plan-version-123",
            price_version_ref="price-version-123",
        )
        assert response["data"]["id"] == "txn_" + "a" * 26
        assert captured["method"] == "POST"
        assert captured["url"].endswith("/transactions")
        assert captured["headers"]["Authorization"] == "Bearer unit_test_paddle_key_not_real"
        assert captured["payload"]["enable_checkout"] is True
        assert captured["payload"]["items"] == [{"price_id": "pri_" + "b" * 26, "quantity": 1}]
        assert captured["payload"]["custom_data"]["ttl_checkout_attempt_id"] == "checkout-attempt-123"
    finally:
        client.close()
        http.close()


def test_cancellation_is_scheduled_at_next_billing_period():
    captured = {}

    def handler(request):
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"data": {"id": "sub_" + "c" * 26}})

    client, http = _client(handler)
    try:
        client.cancel_subscription(paddle_subscription_id="sub_" + "c" * 26)
        assert captured["method"] == "POST"
        assert captured["url"].endswith("/subscriptions/" + "sub_" + "c" * 26 + "/cancel")
        assert captured["payload"] == {"effective_from": "next_billing_period"}
    finally:
        client.close()
        http.close()


def test_provider_error_is_sanitized_and_does_not_expose_raw_body():
    secret = "do-not-leak-provider-payload"

    def handler(request):
        return httpx.Response(
            422,
            json={"error": {"code": "price_not_found", "detail": secret}, "meta": {"request_id": "req_123"}},
        )

    client, http = _client(handler)
    try:
        with pytest.raises(PaddleV2APIError) as raised:
            client.get_subscription("sub_" + "d" * 26)
        assert raised.value.status_code == 422
        assert raised.value.code == "price_not_found"
        assert raised.value.request_id == "req_123"
        assert secret not in str(raised.value)
    finally:
        client.close()
        http.close()


def test_transport_error_is_sanitized():
    def handler(request):
        raise httpx.ConnectError("network failure containing no credentials", request=request)

    client, http = _client(handler)
    try:
        with pytest.raises(PaddleV2APIError) as raised:
            client.get_subscription("sub_" + "e" * 26)
        assert raised.value.status_code == 0
        assert raised.value.code == "provider_transport_error"
        assert "network failure" not in str(raised.value)
    finally:
        client.close()
        http.close()


def test_fixed_path_guard_prevents_arbitrary_url_construction():
    client, http = _client(lambda request: httpx.Response(200, json={"data": {}}))
    try:
        with pytest.raises(ValueError):
            client._request("GET", "https://attacker.example/path")
        with pytest.raises(ValueError):
            client._request("GET", "/customers/../subscriptions")
    finally:
        client.close()
        http.close()


def test_client_rejects_environment_and_api_host_mismatch():
    with pytest.raises(PaddleV2ConfigurationError):
        PaddleV2Client(
            api_key="pdl_test",
            base_url="https://api.paddle.com",
            environment="sandbox",
            enabled=True,
        )
    with pytest.raises(PaddleV2ConfigurationError):
        PaddleV2Client(
            api_key="pdl_test",
            base_url="https://sandbox-api.paddle.com",
            environment="production",
            enabled=True,
        )


def test_client_rejects_unknown_environment():
    with pytest.raises(PaddleV2ConfigurationError):
        PaddleV2Client(
            api_key="pdl_test",
            base_url="https://sandbox-api.paddle.com",
            environment="staging",
            enabled=True,
        )


def test_client_defaults_to_sandbox_host_and_environment():
    client = PaddleV2Client(api_key="unit_test_key", enabled=True)
    try:
        assert client._environment == "sandbox"
        assert client._base_url == "https://sandbox-api.paddle.com"
    finally:
        client.close()



def test_checkout_activation_requires_all_release_gates():
    from app.services.billing_v2.readiness import checkout_activation_ready

    rows = [
        {"plan_key": plan, "billing_interval": interval, "currency": "USD", "amount_minor": 100}
        for plan in ("professional", "firm", "institutional")
        for interval in ("month", "year")
    ]
    options = {
        "billing_v2_enabled": True,
        "entitlements_v2_enabled": True,
        "usage_metering_v2_enabled": True,
        "billing_processor_enabled": True,
        "public_pricing_operational_attested": False,
        "paddle_api_key": "sandbox_key_not_real",
        "paddle_webhook_secret": "sandbox_secret_not_real",
        "legacy_paddle_api_key": "legacy_v1_key_not_real",
        "legacy_paddle_webhook_secret": "legacy_v1_secret_not_real",
        "paddle_environment": "sandbox",
        "paddle_api_base_url": "https://sandbox-api.paddle.com",
    }
    assert checkout_activation_ready(rows, **options) is False

    options["public_pricing_operational_attested"] = True
    assert checkout_activation_ready(rows, **options) is True

    mismatched = dict(options, paddle_api_base_url="https://api.paddle.com")
    assert checkout_activation_ready(rows, **mismatched) is False
    assert checkout_activation_ready(rows[:-1], **options) is False

    disabled = dict(options, usage_metering_v2_enabled=False)
    assert checkout_activation_ready(rows, **disabled) is False


def test_checkout_activation_rejects_unknown_paddle_environment():
    from app.services.billing_v2.readiness import checkout_activation_ready

    rows = [
        {"plan_key": plan, "billing_interval": interval, "currency": "USD", "amount_minor": 100}
        for plan in ("professional", "firm", "institutional")
        for interval in ("month", "year")
    ]
    assert checkout_activation_ready(
        rows,
        billing_v2_enabled=True,
        entitlements_v2_enabled=True,
        usage_metering_v2_enabled=True,
        billing_processor_enabled=True,
        public_pricing_operational_attested=True,
        paddle_api_key="sandbox_key_not_real",
        paddle_webhook_secret="sandbox_secret_not_real",
        paddle_environment="staging",
        paddle_api_base_url="https://sandbox-api.paddle.com",
    ) is False


def test_client_rejects_nonstandard_port_on_official_host():
    with pytest.raises(PaddleV2ConfigurationError):
        PaddleV2Client(
            api_key="pdl_test",
            base_url="https://sandbox-api.paddle.com:8443",
            environment="sandbox",
            enabled=True,
        )


def test_client_accepts_matching_production_environment_host():
    client = PaddleV2Client(
        api_key="unit_test_production_key_not_real",
        base_url="https://api.paddle.com",
        environment="production",
        enabled=True,
    )
    try:
        assert client._environment == "production"
        assert client._base_url == "https://api.paddle.com"
    finally:
        client.close()


def test_readiness_helper_rejects_malformed_port():
    from app.services.billing_v2.readiness import paddle_v2_host_matches_environment

    assert paddle_v2_host_matches_environment(
        "sandbox", "https://sandbox-api.paddle.com:not-a-port"
    ) is False


def test_checkout_activation_rejects_reused_v1_credentials():
    from app.services.billing_v2.readiness import checkout_activation_ready

    rows = [
        {"plan_key": plan, "billing_interval": interval, "currency": "USD", "amount_minor": 100}
        for plan in ("professional", "firm", "institutional")
        for interval in ("month", "year")
    ]
    options = {
        "billing_v2_enabled": True,
        "entitlements_v2_enabled": True,
        "usage_metering_v2_enabled": True,
        "billing_processor_enabled": True,
        "public_pricing_operational_attested": True,
        "paddle_api_key": "shared_key_not_real",
        "paddle_webhook_secret": "dedicated_v2_secret_not_real",
        "legacy_paddle_api_key": "shared_key_not_real",
        "legacy_paddle_webhook_secret": "legacy_v1_secret_not_real",
        "paddle_environment": "sandbox",
        "paddle_api_base_url": "https://sandbox-api.paddle.com",
    }
    assert checkout_activation_ready(rows, **options) is False
    options["paddle_api_key"] = "dedicated_v2_key_not_real"
    options["paddle_webhook_secret"] = "shared_secret_not_real"
    options["legacy_paddle_webhook_secret"] = "shared_secret_not_real"
    assert checkout_activation_ready(rows, **options) is False


def test_checkout_activation_rejects_duplicate_or_non_usd_catalogue_rows():
    from app.services.billing_v2.readiness import checkout_activation_ready

    rows = [
        {"plan_key": plan, "billing_interval": interval, "currency": "USD", "amount_minor": 100}
        for plan in ("professional", "firm", "institutional")
        for interval in ("month", "year")
    ]
    options = {
        "billing_v2_enabled": True,
        "entitlements_v2_enabled": True,
        "usage_metering_v2_enabled": True,
        "billing_processor_enabled": True,
        "public_pricing_operational_attested": True,
        "paddle_api_key": "dedicated_v2_key_not_real",
        "paddle_webhook_secret": "dedicated_v2_secret_not_real",
        "paddle_environment": "sandbox",
        "paddle_api_base_url": "https://sandbox-api.paddle.com",
    }
    assert checkout_activation_ready(rows + [dict(rows[0])], **options) is False
    bad_currency = [dict(row) for row in rows]
    bad_currency[0]["currency"] = "EUR"
    assert checkout_activation_ready(bad_currency, **options) is False


def test_from_settings_requires_dedicated_processor_flag_not_billing_api_flag():
    from types import SimpleNamespace

    settings = SimpleNamespace(
        PADDLE_V2_API_KEY="dedicated_v2_key_not_real",
        PADDLE_V2_API_BASE_URL="https://sandbox-api.paddle.com",
        TTL_BILLING_V2_ENABLED=True,
        TTL_BILLING_PROCESSOR_ENABLED=False,
        TTL_PADDLE_V2_ENVIRONMENT="sandbox",
        PADDLE_V2_API_TIMEOUT_SECONDS=15,
    )
    with pytest.raises(PaddleV2ConfigurationError):
        PaddleV2Client.from_settings(settings)

    settings.TTL_BILLING_PROCESSOR_ENABLED = True
    client = PaddleV2Client.from_settings(settings)
    try:
        assert client._environment == "sandbox"
    finally:
        client.close()
