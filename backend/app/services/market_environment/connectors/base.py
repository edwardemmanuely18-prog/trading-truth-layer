from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
import os
import re
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

class ConnectorError(RuntimeError):
    code = "CONNECTOR_ERROR"
class ConnectorConfigurationError(ConnectorError):
    code = "CONNECTOR_CONFIGURATION"
class ConnectorEntitlementError(ConnectorError):
    code = "CONNECTOR_NOT_ENTITLED"
class ConnectorResponseError(ConnectorError):
    code = "CONNECTOR_RESPONSE_INVALID"

@dataclass(frozen=True)
class SourceObservation:
    period_start: date
    value: Decimal | None
    source_value_text: str | None = None
    period_end: date | None = None
    observed_at: datetime | None = None
    released_at: datetime | None = None
    vintage_date: date | None = None
    temporal_availability_basis: str = "UNKNOWN"
    unit: str | None = None
    raw_payload: dict[str, Any] = field(default_factory=dict)
    source_release_key: str | None = None

class MarketDataConnector(ABC):
    source_code: str = ""
    timeout_seconds: tuple[int, int] = (8, 45)

    def __init__(self, *, session: requests.Session | None = None):
        self.session = session or requests.Session()
        retry = Retry(total=4, connect=3, read=3, status=4, backoff_factor=0.6,
                      status_forcelist=(408, 429, 500, 502, 503, 504),
                      allowed_methods=frozenset({"GET", "POST"}),
                      respect_retry_after_header=True, raise_on_status=False)
        adapter = HTTPAdapter(max_retries=retry, pool_connections=8, pool_maxsize=16)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        self.session.headers.update({"User-Agent": "TradingTruthLayer-MarketEnvironment/0.1 (+institutional data acquisition)"})

    @abstractmethod
    def fetch_series(self, series: Any, *, start_date: date | None, end_date: date | None) -> list[SourceObservation]:
        raise NotImplementedError

    @staticmethod
    def safe_error_message(value: Any, *, limit: int = 4000) -> str:
        """Redact common credential-bearing query parameters and configured secret values."""
        message = str(value)
        message = re.sub(
            r"(?i)(api[_-]?key|userid|registrationkey|access[_-]?token|client[_-]?secret|password)=([^&\s]+)",
            r"\1=<redacted>",
            message,
        )
        message = re.sub(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;]+", r"\1<redacted>", message)
        for env_name in ("FRED_API_KEY", "BLS_API_KEY", "BEA_API_KEY", "EIA_API_KEY", "CBOE_MARKET_DATA_API_TOKEN"):
            secret = os.getenv(env_name, "").strip()
            if secret:
                message = message.replace(secret, "<redacted>")
        return message[:limit]

    @staticmethod
    def require_env(name: str) -> str:
        value = os.getenv(name, "").strip()
        if not value:
            raise ConnectorConfigurationError(f"Required environment variable {name} is not configured.")
        return value

    def get_json(self, url: str, *, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> Any:
        response = self.session.get(url, params=params, headers=headers, timeout=self.timeout_seconds)
        if response.status_code >= 400:
            # Do not persist provider bodies: they may echo request parameters or credentials.
            raise ConnectorResponseError(f"{self.source_code} returned HTTP {response.status_code}.")
        try: return response.json()
        except ValueError as exc: raise ConnectorResponseError(f"{self.source_code} returned invalid JSON.") from exc

    def post_json(self, url: str, *, payload: dict[str, Any], headers: dict[str, str] | None = None) -> Any:
        response = self.session.post(url, json=payload, headers=headers, timeout=self.timeout_seconds)
        if response.status_code >= 400:
            # Do not persist provider bodies: they may echo request parameters or credentials.
            raise ConnectorResponseError(f"{self.source_code} returned HTTP {response.status_code}.")
        try: return response.json()
        except ValueError as exc: raise ConnectorResponseError(f"{self.source_code} returned invalid JSON.") from exc

    @staticmethod
    def decimal_value(value: Any) -> Decimal | None:
        if value is None or str(value).strip() in {"", ".", "N/A", "NA", "-"}: return None
        try: return Decimal(str(value).replace(",", "").strip())
        except (InvalidOperation, ValueError): return None

    @staticmethod
    def parse_datetime(value: Any) -> datetime | None:
        if not value: return None
        token=str(value).strip().replace("Z", "+00:00")
        try:
            parsed=datetime.fromisoformat(token)
            return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
        except ValueError:
            return None
