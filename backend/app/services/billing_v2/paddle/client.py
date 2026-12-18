from __future__ import annotations

import re
from typing import Any
from datetime import timezone
from urllib.parse import urlsplit

import httpx


class PaddleV2ConfigurationError(RuntimeError):
    pass


class PaddleV2APIError(RuntimeError):
    def __init__(self, status_code: int, code: str, request_id: str | None = None) -> None:
        self.status_code = int(status_code)
        self.code = str(code or "paddle_api_error")[:80]
        self.request_id = str(request_id or "")[:100] or None
        super().__init__(f"Paddle API request failed ({self.code}).")


class PaddleV2Client:
    """Minimal Paddle API client; not imported from or coupled to V1 paddle_service.

    Provider writes are intended for the dedicated billing processor worker,
    never for the general `ttl_app_runtime` API database identity.
    """

    def __init__(
        self,
        *,
        api_key: str | None,
        base_url: str = "https://sandbox-api.paddle.com",
        enabled: bool = False,
        environment: str = "sandbox",
        timeout_seconds: float = 15.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not enabled:
            raise PaddleV2ConfigurationError("TTL Billing V2 Paddle integration is disabled.")
        if not api_key or not str(api_key).strip():
            raise PaddleV2ConfigurationError("Paddle V2 API key is not configured.")
        self._api_key = str(api_key).strip()
        self._environment = str(environment or "").strip().lower()
        expected_host_by_environment = {
            "sandbox": "sandbox-api.paddle.com",
            "production": "api.paddle.com",
        }
        expected_host = expected_host_by_environment.get(self._environment)
        if expected_host is None:
            raise PaddleV2ConfigurationError(
                "Paddle V2 environment must be explicitly set to sandbox or production."
            )

        self._base_url = str(base_url).rstrip("/")
        parsed_base = urlsplit(self._base_url)
        try:
            base_port = parsed_base.port
        except ValueError as exc:
            raise PaddleV2ConfigurationError(
                "Paddle V2 API host must exactly match the configured sandbox or production environment."
            ) from exc
        if (
            parsed_base.scheme != "https"
            or parsed_base.hostname != expected_host
            or base_port not in (None, 443)
            or parsed_base.username is not None
            or parsed_base.password is not None
            or parsed_base.path not in {"", "/"}
            or parsed_base.query
            or parsed_base.fragment
        ):
            raise PaddleV2ConfigurationError(
                "Paddle V2 API host must exactly match the configured sandbox or production environment."
            )
        self._timeout = max(1.0, min(float(timeout_seconds), 30.0))
        self._client = http_client or httpx.Client(timeout=self._timeout)
        self._owns_client = http_client is None

    @classmethod
    def from_settings(cls, settings: Any) -> "PaddleV2Client":
        return cls(
            api_key=getattr(settings, "PADDLE_V2_API_KEY", None),
            base_url=getattr(settings, "PADDLE_V2_API_BASE_URL", "https://sandbox-api.paddle.com"),
            enabled=bool(getattr(settings, "TTL_BILLING_PROCESSOR_ENABLED", False)),
            environment=getattr(settings, "TTL_PADDLE_V2_ENVIRONMENT", "sandbox"),
            timeout_seconds=float(getattr(settings, "PADDLE_V2_API_TIMEOUT_SECONDS", 15.0)),
        )

    def _request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        *,
        params: dict[str, str] | None = None,
    ) -> dict:
        if not path.startswith("/") or ".." in path or "?" in path or "#" in path:
            raise ValueError("Paddle V2 client only accepts fixed API paths.")
        try:
            response = self._client.request(
                method.upper(),
                f"{self._base_url}{path}",
                json=payload,
                params=params,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
            )
        except httpx.TimeoutException as exc:
            raise PaddleV2APIError(0, "provider_timeout") from exc
        except httpx.TransportError as exc:
            raise PaddleV2APIError(0, "provider_transport_error") from exc
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.is_error:
            err = body.get("error", {}) if isinstance(body, dict) else {}
            meta = body.get("meta", {}) if isinstance(body, dict) else {}
            raise PaddleV2APIError(
                response.status_code,
                str(err.get("code") or err.get("type") or "paddle_api_error"),
                meta.get("request_id"),
            )
        if not isinstance(body, dict):
            raise PaddleV2APIError(response.status_code, "invalid_provider_response")
        return body

    @staticmethod
    def _validate_price_id(paddle_price_id: str) -> str:
        value = str(paddle_price_id or "").strip()
        if not re.fullmatch(r"pri_[a-z0-9]{26}", value):
            raise ValueError("A canonical Paddle price ID is required.")
        return value

    def get_price(self, paddle_price_id: str) -> dict:
        """Retrieve one exact Paddle price for controlled catalogue verification."""
        price_id = self._validate_price_id(paddle_price_id)
        return self._request("GET", f"/prices/{price_id}")

    def update_price_trial(
        self,
        *,
        paddle_price_id: str,
        interval: str = "day",
        frequency: int = 30,
    ) -> dict:
        """Set a free, payment-method-required trial on one existing Paddle price.

        This mutates the provider price but never changes its recurring amount,
        currency, billing cycle, product, or Paddle ID. The caller must separately
        verify the returned provider price before declaring trial readiness.
        """
        price_id = self._validate_price_id(paddle_price_id)
        normalized_interval = str(interval or "").strip().lower()
        if normalized_interval not in {"day", "week", "month", "year"}:
            raise ValueError("Paddle trial interval must be day, week, month or year.")
        safe_frequency = int(frequency)
        if safe_frequency < 1 or safe_frequency > 365:
            raise ValueError("Paddle trial frequency must be between 1 and 365.")
        return self._request(
            "PATCH",
            f"/prices/{price_id}",
            {
                "trial_period": {
                    "interval": normalized_interval,
                    "frequency": safe_frequency,
                    "requires_payment_method": True,
                    "unit_price": None,
                }
            },
        )

    def create_customer(self, *, email: str, name: str | None, billing_account_ref: str) -> dict:
        email = str(email or "").strip()
        if not email or len(email) > 320:
            raise ValueError("A valid billing contact email is required.")
        custom_data = {"ttl_billing_account_ref": str(billing_account_ref)}
        payload: dict[str, Any] = {"email": email, "custom_data": custom_data}
        if name:
            payload["name"] = str(name)[:1024]
        return self._request("POST", "/customers", payload)

    def create_checkout_transaction(
        self,
        *,
        paddle_price_id: str,
        checkout_attempt_id: str,
        billing_account_ref: str,
        plan_version_ref: str,
        price_version_ref: str,
        paddle_customer_id: str | None = None,
    ) -> dict:
        if not re.fullmatch(r"pri_[a-z0-9]{26}", str(paddle_price_id or "")):
            raise ValueError("A canonical published Paddle price ID is required.")
        custom_data = {
            "ttl_checkout_attempt_id": str(checkout_attempt_id),
            "ttl_billing_account_ref": str(billing_account_ref),
            "ttl_plan_version_ref": str(plan_version_ref),
            "ttl_price_version_ref": str(price_version_ref),
        }
        payload: dict[str, Any] = {
            "items": [{"price_id": paddle_price_id, "quantity": 1}],
            "custom_data": custom_data,
            # Explicitly allow Paddle Checkout for the automatically collected transaction.
            "enable_checkout": True,
        }
        if paddle_customer_id:
            if not re.fullmatch(r"ctm_[a-z0-9]{26}", str(paddle_customer_id)):
                raise ValueError("Paddle customer ID is invalid.")
            payload["customer_id"] = paddle_customer_id
        return self._request("POST", "/transactions", payload)

    def list_customers_by_email(self, email: str) -> dict:
        normalized = str(email or "").strip().lower()
        if not normalized or len(normalized) > 320 or "@" not in normalized:
            raise ValueError("A valid exact-match customer email is required.")
        return self._request(
            "GET", "/customers", params={"email": normalized, "per_page": "200"}
        )

    def list_transactions_for_customer(self, *, customer_id: str, created_after) -> dict:
        if not re.fullmatch(r"ctm_[a-z0-9]{26}", str(customer_id or "")):
            raise ValueError("Paddle customer ID is invalid.")
        if not hasattr(created_after, "isoformat") or created_after.tzinfo is None:
            raise ValueError("A timezone-aware transaction lookup start is required.")
        return self._request(
            "GET",
            "/transactions",
            params={
                "customer_id": str(customer_id),
                "created_at[GT]": created_after.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "per_page": "30",
            },
        )

    def cancel_subscription(self, *, paddle_subscription_id: str) -> dict:
        if not re.fullmatch(r"sub_[a-z0-9]{26}", str(paddle_subscription_id or "")):
            raise ValueError("A canonical Paddle subscription ID is required.")
        # Batch 2.0 deliberately implements the default end-of-period behavior.
        # Immediate cancellation is excluded until the policy gate is approved.
        return self._request(
            "POST",
            f"/subscriptions/{paddle_subscription_id}/cancel",
            {"effective_from": "next_billing_period"},
        )

    def get_subscription(self, paddle_subscription_id: str) -> dict:
        if not re.fullmatch(r"sub_[a-z0-9]{26}", str(paddle_subscription_id or "")):
            raise ValueError("A canonical Paddle subscription ID is required.")
        return self._request("GET", f"/subscriptions/{paddle_subscription_id}")

    def close(self) -> None:
        if self._owns_client:
            self._client.close()
