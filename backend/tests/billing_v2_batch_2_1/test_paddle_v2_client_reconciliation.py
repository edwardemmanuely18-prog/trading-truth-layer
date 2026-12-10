import json
from datetime import datetime, timezone

import httpx

from app.services.billing_v2.paddle.client import PaddleV2Client


def _client(handler):
    transport = httpx.Client(transport=httpx.MockTransport(handler))
    client = PaddleV2Client(api_key="unit-test-key", enabled=True, http_client=transport)
    return client, transport


def test_customer_lookup_uses_exact_email_filter_and_supported_page_size():
    observed = {}

    def handler(request):
        observed["url"] = request.url
        return httpx.Response(200, json={"data": [], "meta": {"pagination": {"has_more": False}}})

    client, transport = _client(handler)
    try:
        client.list_customers_by_email("Person@Example.com")
        assert observed["url"].path.endswith("/customers")
        assert observed["url"].params["email"] == "person@example.com"
        assert observed["url"].params["per_page"] == "200"
    finally:
        client.close()
        transport.close()


def test_transaction_reconciliation_uses_documented_maximum_page_size():
    observed = {}

    def handler(request):
        observed["url"] = request.url
        return httpx.Response(200, json={"data": [], "meta": {"pagination": {"has_more": False}}})

    client, transport = _client(handler)
    try:
        client.list_transactions_for_customer(
            customer_id="ctm_" + "a" * 26,
            created_after=datetime(2026, 11, 18, tzinfo=timezone.utc),
        )
        assert observed["url"].params["per_page"] == "30"
        assert "created_at[GT]" in observed["url"].params
    finally:
        client.close()
        transport.close()
