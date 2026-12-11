from __future__ import annotations

import json
import sys

from app.core.config import settings
from app.services.billing_v2.paddle.client import PaddleV2Client, PaddleV2APIError

EXPECTED = {
    "pro_01m7ts863ysq765gv873ph33ak": ("Professional", {"pri_01m7tsw3kn68h8h2k2mgj764v6": (4900, "month"), "pri_01m7tsyp5hgrz1crddat5kcv24": (49000, "year")}),
    "pro_01m7ts95g93v5nfymqsq88t6yq": ("Firm", {"pri_01m7tt2ksxwfzvbat75ky3wzb9": (24900, "month"), "pri_01m7tt48ke1ph9t6a55etyc2xk": (249000, "year")}),
    "pro_01m7tsa1nehb1p66sgpy9z9ds7": ("Institutional", {"pri_01m7tt73ebk55w3az4vr4vc8kz": (99900, "month"), "pri_01m7tt8a82e2kp1xkb80n4p9zw": (999000, "year")}),
}


def data_of(response):
    data = response.get("data") if isinstance(response, dict) else None
    if not isinstance(data, dict):
        raise RuntimeError("Paddle LIVE returned an invalid resource response.")
    return data


def main() -> int:
    if str(getattr(settings, "TTL_PADDLE_V2_ENVIRONMENT", "")).lower() != "production":
        raise SystemExit("PADDLE_LIVE_PREFLIGHT=FAIL: TTL_PADDLE_V2_ENVIRONMENT is not production.")
    if str(getattr(settings, "PADDLE_V2_API_BASE_URL", "")).rstrip("/") != "https://api.paddle.com":
        raise SystemExit("PADDLE_LIVE_PREFLIGHT=FAIL: API base URL is not https://api.paddle.com.")
    if not getattr(settings, "PADDLE_V2_API_KEY", None):
        raise SystemExit("PADDLE_LIVE_PREFLIGHT=FAIL: PADDLE_V2_API_KEY is missing.")
    if not bool(getattr(settings, "TTL_BILLING_PROCESSOR_ENABLED", False)):
        raise SystemExit("PADDLE_LIVE_PREFLIGHT=FAIL: isolated processor flag is disabled.")

    client = PaddleV2Client.from_settings(settings)
    try:
        event_data = client._request("GET", "/event-types").get("data", [])
        event_names = {str(item.get("name")) for item in event_data if isinstance(item, dict)}
        required_events = {"transaction.payment_failed", "transaction.completed", "subscription.created", "subscription.updated", "subscription.past_due", "subscription.canceled"}
        missing_events = sorted(required_events - event_names)
        if missing_events:
            raise RuntimeError("Paddle LIVE event type response is missing required event names: " + ", ".join(missing_events))

        total_prices = 0
        for product_id, (plan_name, prices) in EXPECTED.items():
            product = data_of(client._request("GET", f"/products/{product_id}"))
            if str(product.get("status", "")).lower() != "active":
                raise RuntimeError(f"{plan_name} LIVE product is not active.")
            product_name = str(product.get("name") or "")
            print(f"LIVE_PRODUCT_PASS={plan_name}|{product_id}|{product_name}")
            for price_id, (expected_minor, expected_interval) in prices.items():
                price = data_of(client._request("GET", f"/prices/{price_id}"))
                unit = price.get("unit_price") if isinstance(price.get("unit_price"), dict) else {}
                amount = int(str(unit.get("amount") or "-1"))
                currency = str(unit.get("currency_code") or "").upper()
                cycle = price.get("billing_cycle") if isinstance(price.get("billing_cycle"), dict) else {}
                interval = str(cycle.get("interval") or "")
                if (amount, currency, interval, str(price.get("product_id") or ""), str(price.get("status") or "").lower()) != (expected_minor, "USD", expected_interval, product_id, "active"):
                    raise RuntimeError(f"LIVE price mismatch for {plan_name} {expected_interval}: {price_id}.")
                total_prices += 1
                print(f"LIVE_PRICE_PASS={plan_name}|{expected_interval}|USD {amount/100:.2f}|{price_id}")
        print(f"PADDLE_LIVE_EVENT_TYPES={len(event_names)}")
        print(f"PADDLE_LIVE_PRODUCTS=3")
        print(f"PADDLE_LIVE_PRICES={total_prices}")
        print("PADDLE_LIVE_PREFLIGHT=PASS")
        print("NO_PROVIDER_WRITES=YES")
        return 0
    except PaddleV2APIError as exc:
        print(f"PADDLE_LIVE_PREFLIGHT=FAIL|provider_code={exc.code}|http_status={exc.status_code}")
        return 2
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
