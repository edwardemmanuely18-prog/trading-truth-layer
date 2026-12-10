from __future__ import annotations

"""
Trading Truth Layer (TTL) — Binance Provider Reporting Source.

This source owns authenticated Binance API acquisition for Provider Reporting.
It does not synchronize directly into UEA or Evidence Registry, and it does
not use Desktop/Gateway acquisition.

Supported provider-native surfaces:
- Spot account information
- official account snapshots where the selected endpoint supports them
- Spot order history
- Spot trade history
- capital deposit/withdrawal history
"""

import hashlib
import hmac
import time
from datetime import UTC, datetime, timedelta
from typing import Any, Mapping
from urllib.parse import urlencode

import requests

from ...direct_account_sources import (
    extract_account_id,
    report_artifact_from_payload,
)
from ...exceptions import ReportingAcquisitionError
from ...models import ReportDefinition, ReportRequest


class BinanceReportSource:
    PROVIDER_ID = "binance"
    PROVIDER_NAME = "Binance"

    LIVE_BASE_URL = "https://api.binance.com"
    DEMO_BASE_URL = "https://demo-api.binance.com"
    TESTNET_BASE_URL = "https://testnet.binance.vision"

    SOURCE_KIND = "AUTHENTICATED_PROVIDER_REPORTING_API"
    SOURCE_AUTHORITY = "BINANCE_AUTHENTICATED_ACCOUNT_API"
    SCHEMA_VERSION = "ttl.binance.authenticated_reporting.v1"

    # Binance documents a maximum 24-hour interval for the Spot allOrders and
    # myTrades time-bounded queries. We use a slightly smaller window to avoid
    # boundary ambiguity and then de-duplicate overlapping records.
    HISTORY_WINDOW_HOURS = 23

    def __init__(
        self,
        *,
        api_key: str,
        api_secret: str,
        base_url: str,
        environment: str,
        recv_window: int = 10000,
        timeout_seconds: int = 30,
        history_symbols: tuple[str, ...] = (),
    ) -> None:
        if not api_key or not api_secret:
            raise ValueError("Binance API key and secret are required.")

        self.api_key = str(api_key).strip()
        self.api_secret = str(api_secret).strip()
        self.base_url = str(base_url).rstrip("/")
        self.environment = self._canonical_environment(environment)
        self.recv_window = max(1000, min(int(recv_window), 60000))
        self.timeout_seconds = max(5, min(int(timeout_seconds), 120))
        self.history_symbols = tuple(
            str(value).strip().upper()
            for value in history_symbols
            if str(value).strip()
        )

        self.session = requests.Session()
        self.session.headers.update(
            {
                "X-MBX-APIKEY": self.api_key,
                "Accept": "application/json",
            }
        )

    @classmethod
    def from_connection(
        cls,
        connection: Any,
    ) -> "BinanceReportSource":
        configuration = getattr(connection, "configuration", {}) or {}
        if not isinstance(configuration, Mapping):
            configuration = {}

        credentials = configuration.get("credentials", {})
        if not isinstance(credentials, Mapping):
            credentials = {}

        environment = cls._canonical_environment(
            getattr(connection, "environment", None)
            or credentials.get("environment")
            or configuration.get("environment")
            or "live"
        )

        api_key = cls._first_non_empty(
            credentials.get("api_key"),
            credentials.get("binance_api_key"),
        )
        api_secret = cls._first_non_empty(
            credentials.get("api_secret"),
            credentials.get("binance_api_secret"),
        )

        if not api_key or not api_secret:
            raise ReportingAcquisitionError(
                "Binance reporting requires API key and API secret in the "
                "existing ProviderConnection credentials."
            )

        explicit_base_url = cls._first_non_empty(
            credentials.get("base_url"),
            credentials.get("binance_base_url"),
            configuration.get("base_url"),
            configuration.get("binance_base_url"),
        )

        base_url = (
            str(explicit_base_url).strip().rstrip("/")
            if explicit_base_url
            else cls._default_base_url(environment)
        )

        try:
            recv_window = int(
                cls._first_non_empty(
                    credentials.get("recv_window"),
                    configuration.get("recv_window"),
                )
                or 10000
            )
        except (TypeError, ValueError):
            recv_window = 10000

        try:
            timeout_seconds = int(
                cls._first_non_empty(
                    credentials.get("timeout_seconds"),
                    configuration.get("timeout_seconds"),
                )
                or 30
            )
        except (TypeError, ValueError):
            timeout_seconds = 30

        history_symbols = cls._csv_tuple(
            cls._first_non_empty(
                credentials.get("history_symbols"),
                configuration.get("history_symbols"),
            )
        )

        return cls(
            api_key=str(api_key),
            api_secret=str(api_secret),
            base_url=base_url,
            environment=environment,
            recv_window=recv_window,
            timeout_seconds=timeout_seconds,
            history_symbols=history_symbols,
        )

    def acquire(
        self,
        *,
        request: ReportRequest,
        report: ReportDefinition,
    ):
        try:
            self._validate_api_read_permission()

            if request.report_id == "binance_account_statement":
                payload = self._account_statement_payload(
                    request=request,
                )
                source_authority = "BINANCE_ACCOUNT_STATE_PROVIDER_API"

            elif request.report_id == "binance_spot_order_trade_history":
                payload = self._spot_order_trade_payload(
                    request=request,
                )
                source_authority = "BINANCE_SPOT_ORDER_TRADE_PROVIDER_API"

            elif request.report_id == "binance_transaction_history":
                payload = self._transaction_history_payload(
                    request=request,
                )
                source_authority = "BINANCE_CAPITAL_HISTORY_PROVIDER_API"

            elif request.report_id == "binance_product_specific":
                payload = self._product_specific_payload(
                    request=request,
                )
                source_authority = "BINANCE_PRODUCT_SNAPSHOT_PROVIDER_API"

            else:
                raise ReportingAcquisitionError(
                    f"No Binance report source exists for {request.report_id!r}."
                )

            return report_artifact_from_payload(
                request=request,
                payload=payload,
                provider_account_id=(
                    self._account_id_from_payload(payload.get("account"))
                    or getattr(request, "account_id", None)
                ),
                source_kind=self.SOURCE_KIND,
                source_authority=source_authority,
                endpoint=self.base_url,
                metadata={
                    "provider_name": self.PROVIDER_NAME,
                    "provider_platform": self.PROVIDER_ID,
                    "schema_version": self.SCHEMA_VERSION,
                    "report_is_provider_generated_document": False,
                    "provider_api_authenticated": True,
                    "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
                    "environment": self.environment,
                    "api_base_url_class": self._base_url_class(),
                    "source_authority": source_authority,
                    "report_definition": report.display_name,
                    "adapter_provider": self.PROVIDER_ID,
                    "provider_report_surface": payload.get(
                        "provider_report_surface",
                    ),
                },
            )

        except ReportingAcquisitionError:
            raise
        except requests.RequestException as exc:
            raise ReportingAcquisitionError(
                f"Binance reporting API request failed: {exc}"
            ) from exc
        except Exception as exc:
            raise ReportingAcquisitionError(
                f"Binance reporting acquisition failed: {exc}"
            ) from exc
        finally:
            self.session.close()

    def _account_statement_payload(
        self,
        *,
        request: ReportRequest,
    ) -> dict[str, Any]:
        account = self._signed_get("/api/v3/account")

        payload: dict[str, Any] = {
            "account": account,
            "financial": [],
            "provider_report_surface": "BINANCE_ACCOUNT_INFORMATION",
            "statement_scope": {
                "product": str(
                    (request.parameters or {}).get(
                        "product",
                        "SPOT",
                    )
                ).upper(),
                "period_start": (
                    request.period_start.isoformat()
                    if request.period_start
                    else None
                ),
                "period_end": (
                    request.period_end.isoformat()
                    if request.period_end
                    else None
                ),
            },
        }

        product = payload["statement_scope"]["product"]

        # Binance documents /sapi/v1/accountSnapshot for SPOT, MARGIN and
        # FUTURES on the live API. Keep the request provider-native and do not
        # silently substitute snapshot-derived metrics on Demo/Testnet where
        # the SAPI surface may not exist.
        if self.environment == "live" and product in {
            "SPOT",
            "MARGIN",
            "FUTURES",
        }:
            snapshot_params: dict[str, Any] = {
                "type": product,
                "limit": self._snapshot_limit(
                    request.period_start,
                    request.period_end,
                ),
            }

            if request.period_start:
                snapshot_params["startTime"] = self._ms(
                    request.period_start
                )
            if request.period_end:
                snapshot_params["endTime"] = self._ms(
                    request.period_end
                )

            snapshot = self._signed_get(
                "/sapi/v1/accountSnapshot",
                snapshot_params,
            )
            snapshot_rows = snapshot.get("snapshotVos")
            if isinstance(snapshot_rows, list):
                payload["financial"] = snapshot_rows

        payload["coverage"] = {
            "account": True,
            "spot_account_information": True,
            "daily_account_snapshot": bool(payload["financial"]),
            "note": (
                "The provider API snapshot is preserved only where the "
                "selected Binance environment exposes that official endpoint. "
                "For the complete provider-generated statement categories, "
                "use Binance's portal export."
            ),
        }

        return payload

    def _spot_order_trade_payload(
        self,
        *,
        request: ReportRequest,
    ) -> dict[str, Any]:
        parameters = dict(request.parameters or {})
        symbols = self._normalize_symbols(
            parameters.get("symbols"),
            parameters.get("symbol"),
            self.history_symbols,
        )

        if not symbols:
            return {
                "record_type": "SPOT_TRADING_HISTORY_CAPABILITY",
                "evidence_type": "CUSTOM",
                "coverage_status": "SYMBOL_REQUIRED",
                "supported": False,
                "provider_report_surface": (
                    "BINANCE_SPOT_ORDER_TRADE_HISTORY"
                ),
                "symbol_selection_required": True,
                "environment": self.environment,
                "reason": (
                    "Binance Spot allOrders and myTrades require a symbol. "
                    "Enter one or more Spot symbols such as BTCUSDT."
                ),
            }

        start, end = self._resolve_history_range(request=request)
        orders: list[dict[str, Any]] = []
        trades: list[dict[str, Any]] = []

        for symbol in symbols:
            orders.extend(
                self._query_bounded_history(
                    endpoint="/api/v3/allOrders",
                    symbol=symbol,
                    start=start,
                    end=end,
                    kind="orders",
                    limit=int(parameters.get("limit", 1000)),
                )
            )
            trades.extend(
                self._query_bounded_history(
                    endpoint="/api/v3/myTrades",
                    symbol=symbol,
                    start=start,
                    end=end,
                    kind="trades",
                    limit=int(parameters.get("limit", 1000)),
                )
            )

        # Binance order/trade responses identify the symbol but do not include
        # its settlement asset. Resolve quoteAsset from Binance exchangeInfo so
        # transaction evidence can carry an authoritative currency instead of
        # inheriting an unrelated account/balance asset. This is best-effort; a
        # metadata lookup failure must not make otherwise valid trade history
        # unavailable.
        symbol_metadata = self._spot_symbol_metadata(symbols)
        for collection in (orders, trades):
            for row in collection:
                symbol = str(row.get("symbol") or row.get("pair") or "").strip().upper()
                metadata = symbol_metadata.get(symbol)
                if not metadata:
                    continue
                if metadata.get("base_asset") not in (None, ""):
                    row.setdefault("base_asset", metadata["base_asset"])
                if metadata.get("quote_asset") not in (None, ""):
                    row.setdefault("quote_asset", metadata["quote_asset"])
                    row.setdefault("currency", metadata["quote_asset"])

        return {
            "orders": orders,
            "trades": trades,
            "symbols": symbols,
            "symbol_metadata": symbol_metadata,
            "history_scope": {
                "start": start.isoformat(),
                "end": end.isoformat(),
                "window_hours": self.HISTORY_WINDOW_HOURS,
                "requested_period_is_explicit": bool(
                    request.period_start and request.period_end
                ),
            },
            "provider_report_surface": (
                "BINANCE_SPOT_ORDER_TRADE_HISTORY"
            ),
            "provider_time_semantics": {
                "order_time": "Binance order placement time",
                "order_update_time": (
                    "Binance last order update time; time-bounded allOrders "
                    "queries are filtered using the documented update-time behavior"
                ),
                "trade_time": "Binance execution/fill time",
            },
        }

    @staticmethod
    def _normalize_symbols(
        *values: Any,
    ) -> tuple[str, ...]:
        result: list[str] = []

        for value in values:
            if value in (None, ""):
                continue

            if isinstance(
                value,
                (list, tuple, set),
            ):
                items = value
            else:
                items = str(value).split(",")

            for item in items:
                symbol = str(item).strip().upper()
                if symbol and symbol not in result:
                    result.append(symbol)

        return tuple(result)

    def _transaction_history_payload(
        self,
        *,
        request: ReportRequest,
    ) -> dict[str, Any]:
        """
        Preserve Binance's distinction between the complete provider-generated
        transaction statement and the narrower authenticated API history.

        Demo/Testnet do not get a fabricated transaction history. The reporting
        synchronization succeeds with an explicit CUSTOM capability record that
        tells the user that Binance's provider-generated statement/export is
        required.

        Live API acquisition captures provider-native deposit and withdrawal
        events. Other statement categories remain available through Binance's
        provider-generated transaction statement.
        """
        if self.environment != "live":
            return {
                "record_type": "TRANSACTION_HISTORY_CAPABILITY",
                "evidence_type": "CUSTOM",
                "product": "SPOT",
                "supported": False,
                "coverage_status": "PROVIDER_EXPORT_REQUIRED",
                "provider_report_surface": (
                    "BINANCE_TRANSACTION_HISTORY_STATEMENT"
                ),
                "source": "BINANCE_PROVIDER_EXPORT_REQUIRED",
                "provenance_level": "PROVIDER_REPORTING_CAPABILITY",
                "environment": self.environment,
                "statement_categories": [
                    "DEPOSIT",
                    "WITHDRAWAL",
                    "CONVERT",
                    "BUY",
                    "SELL",
                    "EARN",
                    "DISTRIBUTION",
                    "TRANSFER",
                ],
                "reason": (
                    "Binance's full transaction statement includes deposit, "
                    "withdrawal, Convert, buy, sell, Earn, distribution and "
                    "transfer history. The current Binance Demo/Testnet API "
                    "path does not expose that complete provider-generated "
                    "statement. TTL therefore records the reporting capability "
                    "instead of fabricating transaction evidence."
                ),
            }

        params: dict[str, Any] = {}
        if request.period_start:
            params["startTime"] = self._ms(request.period_start)
        if request.period_end:
            params["endTime"] = self._ms(request.period_end)

        deposits = self._tag_activity(
            "DEPOSIT",
            self._signed_get(
                "/sapi/v1/capital/deposit/hisrec",
                params,
            ),
        )
        withdrawals = self._tag_activity(
            "WITHDRAWAL",
            self._signed_get(
                "/sapi/v1/capital/withdraw/history",
                params,
            ),
        )
        activity = [
            *deposits,
            *withdrawals,
        ]

        if not activity:
            return {
                "record_type": "TRANSACTION_HISTORY_CAPABILITY",
                "evidence_type": "CUSTOM",
                "product": "SPOT",
                "supported": True,
                "coverage_status": "NO_CAPITAL_EVENTS_IN_PERIOD",
                "provider_report_surface": (
                    "BINANCE_CAPITAL_HISTORY_PROVIDER_API"
                ),
                "source": "BINANCE_AUTHENTICATED_CAPITAL_HISTORY_API",
                "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
                "environment": self.environment,
                "period_start": (
                    request.period_start.isoformat()
                    if request.period_start
                    else None
                ),
                "period_end": (
                    request.period_end.isoformat()
                    if request.period_end
                    else None
                ),
                "reason": (
                    "No provider-native deposit or withdrawal records were "
                    "returned for the requested period. The broader Binance "
                    "transaction statement remains the authoritative export "
                    "for additional categories."
                ),
            }

        return {
            "activity": activity,
            "transaction_scope": {
                "api_coverage": (
                    "provider-native capital deposits and withdrawals"
                ),
                "complete_statement_categories": [
                    "DEPOSIT",
                    "WITHDRAWAL",
                    "CONVERT",
                    "BUY",
                    "SELL",
                    "EARN",
                    "DISTRIBUTION",
                    "TRANSFER",
                ],
                "complete_statement_coverage": (
                    "Use the Binance provider-generated transaction-history "
                    "statement for categories not exposed by these authenticated "
                    "capital-history API endpoints."
                ),
            },
            "provider_report_surface": (
                "BINANCE_CAPITAL_HISTORY_PROVIDER_API"
            ),
        }

    def _product_specific_payload(
        self,
        *,
        request: ReportRequest,
    ) -> dict[str, Any]:
        product = str(
            (request.parameters or {}).get(
                "product",
                "SPOT",
            )
        ).strip().upper()

        if product not in {
            "SPOT",
            "MARGIN",
            "FUTURES",
        }:
            raise ReportingAcquisitionError(
                f"Unsupported Binance product snapshot type: {product!r}."
            )

        if self.environment != "live":
            return {
                "record_type": "PRODUCT_CAPABILITY",
                "evidence_type": "CUSTOM",
                "product": product,
                "supported": False,
                "coverage_status": "PROVIDER_EXPORT_REQUIRED",
                "provider_report_surface": (
                    "BINANCE_ACCOUNT_STATEMENT"
                ),
                "source": "BINANCE_PROVIDER_EXPORT_REQUIRED",
                "provenance_level": "PROVIDER_REPORTING_CAPABILITY",
                "environment": self.environment,
                "reason": (
                    "Binance's product-specific historical account statement "
                    "contains product-specific wallet/position information, "
                    "but the current Demo/Testnet implementation does not "
                    "assume the production SAPI daily-account-snapshot endpoint "
                    "is available. No ACCOUNT evidence is fabricated from "
                    "the capability record."
                ),
            }

        snapshot_params = {
            "type": product,
            "limit": self._snapshot_limit(
                request.period_start,
                request.period_end,
            ),
        }

        if request.period_start:
            snapshot_params["startTime"] = self._ms(
                request.period_start
            )
        if request.period_end:
            snapshot_params["endTime"] = self._ms(
                request.period_end
            )

        snapshot = self._signed_get(
            "/sapi/v1/accountSnapshot",
            snapshot_params,
        )
        rows = snapshot.get("snapshotVos") or []

        if not rows:
            return {
                "record_type": "PRODUCT_CAPABILITY",
                "evidence_type": "CUSTOM",
                "product": product,
                "supported": True,
                "coverage_status": "NO_SNAPSHOT_RECORDS",
                "provider_report_surface": (
                    "BINANCE_DAILY_ACCOUNT_SNAPSHOT"
                ),
                "source": "BINANCE_AUTHENTICATED_DAILY_ACCOUNT_SNAPSHOT",
                "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
                "environment": self.environment,
                "reason": (
                    "Binance returned no daily account snapshot records for "
                    "the requested product and period."
                ),
            }

        return {
            "financial": rows,
            "product": product,
            "provider_report_surface": (
                "BINANCE_DAILY_ACCOUNT_SNAPSHOT"
            ),
            "source": "BINANCE_AUTHENTICATED_DAILY_ACCOUNT_SNAPSHOT",
            "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
            "environment": self.environment,
        }

    def _query_bounded_history(
        self,
        *,
        endpoint: str,
        symbol: str,
        start: datetime,
        end: datetime,
        kind: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        results: list[dict[str, Any]] = []
        cursor = start
        window = timedelta(hours=self.HISTORY_WINDOW_HOURS)

        while cursor < end:
            window_end = min(cursor + window, end)

            params = {
                "symbol": symbol,
                "startTime": self._ms(cursor),
                "endTime": self._ms(window_end),
                "limit": limit,
            }

            batch = self._signed_get(
                endpoint,
                params,
            )

            if isinstance(batch, list):
                results.extend(
                    dict(item)
                    for item in batch
                    if isinstance(item, Mapping)
                )

            if window_end >= end:
                break

            cursor = window_end

        return self._dedupe_provider_rows(
            results,
            kind=kind,
        )

    def _spot_symbol_metadata(
        self,
        symbols: tuple[str, ...],
    ) -> dict[str, dict[str, str]]:
        result: dict[str, dict[str, str]] = {}
        for symbol in symbols:
            try:
                payload = self._public_get(
                    "/api/v3/exchangeInfo",
                    {"symbol": symbol},
                )
            except ReportingAcquisitionError:
                continue

            rows = payload.get("symbols") if isinstance(payload, Mapping) else None
            if not isinstance(rows, list):
                continue

            for item in rows:
                if not isinstance(item, Mapping):
                    continue
                resolved = str(item.get("symbol") or "").strip().upper()
                if resolved != symbol:
                    continue
                result[symbol] = {
                    "base_asset": str(item.get("baseAsset") or "").strip().upper(),
                    "quote_asset": str(item.get("quoteAsset") or "").strip().upper(),
                }
                break
        return result

    def _public_get(
        self,
        endpoint: str,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        response = self.session.get(
            f"{self.base_url}{endpoint}",
            params={
                key: value
                for key, value in dict(params or {}).items()
                if value is not None
            },
            timeout=self.timeout_seconds,
        )

        try:
            body = response.json()
        except ValueError:
            response.raise_for_status()
            raise ReportingAcquisitionError(
                f"Binance {endpoint} returned a non-JSON response."
            )

        if response.status_code >= 400:
            raise ReportingAcquisitionError(
                f"Binance {endpoint} HTTP {response.status_code}: {body}"
            )
        if isinstance(body, Mapping) and body.get("code", 0) < 0:
            raise ReportingAcquisitionError(
                f"Binance {endpoint} rejected the request: {body.get('code')} {body.get('msg')}"
            )
        return body

    def _signed_get(
        self,
        endpoint: str,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        data = {
            key: value
            for key, value in dict(params or {}).items()
            if value is not None
        }
        data.setdefault(
            "timestamp",
            int(time.time() * 1000),
        )
        data.setdefault(
            "recvWindow",
            self.recv_window,
        )

        query = urlencode(
            data,
            doseq=True,
            safe=":/,",
        )
        signature = hmac.new(
            self.api_secret.encode("utf-8"),
            query.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        data["signature"] = signature

        response = self.session.get(
            f"{self.base_url}{endpoint}",
            params=data,
            timeout=self.timeout_seconds,
        )

        try:
            body = response.json()
        except ValueError:
            response.raise_for_status()
            raise ReportingAcquisitionError(
                f"Binance {endpoint} returned a non-JSON response."
            )

        if response.status_code >= 400:
            raise ReportingAcquisitionError(
                f"Binance {endpoint} HTTP {response.status_code}: {body}"
            )

        if isinstance(body, Mapping) and body.get("code", 0) < 0:
            raise ReportingAcquisitionError(
                f"Binance {endpoint} rejected the request: "
                f"{body.get('code')} {body.get('msg')}"
            )

        if isinstance(body, Mapping) and body.get("msg") and (
            "error" in body
            or body.get("code", 0) < 0
        ):
            raise ReportingAcquisitionError(
                f"Binance {endpoint} rejected the request: {body}"
            )

        return body

    def _validate_api_read_permission(self) -> None:
        """
        Validate authenticated read access using an endpoint supported by the
        configured Binance environment.

        Binance documents /sapi/v1/account/apiRestrictions on the production
        API host. The Spot Demo/Testnet environments do not expose that SAPI
        permission endpoint, so using it as a universal preflight causes a
        false 404 before the actual provider account request can run.

        For non-live environments, /api/v3/account is the appropriate signed
        account-read probe and its success is sufficient to establish that the
        configured key can reach the account-data surface.
        """
        if self.environment == "live":
            result = self._signed_get(
                "/sapi/v1/account/apiRestrictions"
            )

            if not isinstance(result, Mapping):
                raise ReportingAcquisitionError(
                    "Binance API permission response was not an object."
                )

            if result.get("enableReading") is False:
                raise ReportingAcquisitionError(
                    "The configured Binance API key does not have "
                    "account-reading permission required for Provider Reporting."
                )

            return

        result = self._signed_get(
            "/api/v3/account"
        )

        if not isinstance(result, Mapping):
            raise ReportingAcquisitionError(
                "Binance account-read validation response was not an object."
            )

        # Demo/Testnet account responses can differ from the production
        # apiRestrictions object. Do not require a production-only permission
        # field here; successful authenticated account retrieval is the read
        # access validation.

    @staticmethod
    def _tag_activity(
        activity_type: str,
        value: Any,
    ) -> list[dict[str, Any]]:
        values = value if isinstance(value, list) else [value]
        result: list[dict[str, Any]] = []

        for item in values:
            if not isinstance(item, Mapping):
                continue
            row = dict(item)
            row["event_type"] = activity_type
            row["activity_type"] = activity_type
            row["record_type"] = "ACTIVITY"
            result.append(row)

        return result

    @staticmethod
    def _resolve_history_range(
        *,
        request: ReportRequest,
    ) -> tuple[datetime, datetime]:
        now = datetime.now(UTC)

        if request.period_start and request.period_end:
            start = request.period_start
            end = request.period_end
        elif request.period_start:
            start = request.period_start
            end = min(
                request.period_start
                + timedelta(hours=BinanceReportSource.HISTORY_WINDOW_HOURS),
                now,
            )
        elif request.period_end:
            end = request.period_end
            start = max(
                request.period_end
                - timedelta(hours=BinanceReportSource.HISTORY_WINDOW_HOURS),
                datetime(1970, 1, 1, tzinfo=UTC),
            )
        else:
            end = now
            start = end - timedelta(
                hours=BinanceReportSource.HISTORY_WINDOW_HOURS,
            )

        if start.tzinfo is None:
            start = start.replace(tzinfo=UTC)
        if end.tzinfo is None:
            end = end.replace(tzinfo=UTC)

        if end <= start:
            raise ReportingAcquisitionError(
                "Binance Spot history period_end must be after period_start."
            )

        return start, end

    @staticmethod
    def _snapshot_limit(
        start: datetime | None,
        end: datetime | None,
    ) -> int:
        if start and end:
            days = max(
                1,
                (end - start).days + 1,
            )
            return max(7, min(days, 30))
        return 7

    @staticmethod
    def _dedupe_provider_rows(
        rows: list[dict[str, Any]],
        *,
        kind: str,
    ) -> list[dict[str, Any]]:
        seen: set[str] = set()
        result: list[dict[str, Any]] = []

        id_keys = {
            "orders": ("orderId", "order_id", "clientOrderId"),
            "trades": ("id", "tradeId", "trade_id"),
        }.get(kind, ())

        for row in rows:
            identity = None
            for key in id_keys:
                value = row.get(key)
                if value not in (None, ""):
                    identity = str(value)
                    break

            if identity is None:
                identity = repr(sorted(row.items()))

            if identity in seen:
                continue

            seen.add(identity)
            result.append(row)

        return result

    @staticmethod
    def _account_id_from_payload(
        account: Any,
    ) -> str | None:
        if not isinstance(account, Mapping):
            return None

        for key in (
            "account_id",
            "broker_account_id",
            "accountId",
            "uid",
        ):
            value = account.get(key)
            if value not in (None, ""):
                return str(value)

        return None

    def _base_url_class(self) -> str:
        lowered = self.base_url.lower()

        if "demo-api.binance.com" in lowered:
            return "BINANCE_DEMO"
        if "testnet.binance.vision" in lowered:
            return "BINANCE_SPOT_TESTNET"
        if "api.binance.com" in lowered:
            return "BINANCE_LIVE"

        return "CUSTOM"

    @staticmethod
    def _default_base_url(
        environment: str,
    ) -> str:
        if environment in {
            "demo",
            "paper",
            "sandbox",
        }:
            return BinanceReportSource.DEMO_BASE_URL

        if environment in {
            "testnet",
            "testing",
        }:
            return BinanceReportSource.TESTNET_BASE_URL

        return BinanceReportSource.LIVE_BASE_URL

    @staticmethod
    def _canonical_environment(
        value: Any,
    ) -> str:
        raw = getattr(value, "value", value)
        text = str(raw or "live").strip().lower()

        if text in {
            "demo",
            "paper",
            "sandbox",
        }:
            return "demo"

        if text in {
            "testnet",
            "testing",
        }:
            return "testnet"

        return "live"

    @staticmethod
    def _csv_tuple(value: Any) -> tuple[str, ...]:
        if value is None:
            return ()

        if isinstance(value, (list, tuple, set)):
            values = value
        else:
            values = str(value).split(",")

        return tuple(
            str(item).strip().upper()
            for item in values
            if str(item).strip()
        )

    @staticmethod
    def _first_non_empty(*values: Any) -> Any:
        for value in values:
            if value not in (None, ""):
                return value
        return None

    @staticmethod
    def _ms(value: datetime) -> int:
        return int(value.timestamp() * 1000)


__all__ = ["BinanceReportSource"]
