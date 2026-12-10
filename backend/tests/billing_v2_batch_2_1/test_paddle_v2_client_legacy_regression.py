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
