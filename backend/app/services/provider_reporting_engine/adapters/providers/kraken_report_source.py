from __future__ import annotations

"""
Trading Truth Layer (TTL) — Kraken Provider Reporting Source.

This source owns authenticated Kraken Spot Account Data API acquisition for the
Provider Reporting Engine. It returns structured provider-native payloads which
are wrapped into ReportArtifacts by the shared direct-account boundary.

Provider-native surfaces implemented here:
- account statement context (API-key info + balance + trade balance)
- balances
- trades / fills
- open + closed orders
- ledgers / funding activity

The source does not synchronize directly into UEA/Evidence Registry.
"""

import base64
import hashlib
import hmac
import threading
import time
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping
from urllib.parse import urlencode

import requests

from ...direct_account_sources import extract_account_id, report_artifact_from_payload
from ...exceptions import ReportingAcquisitionError
from ...models import ReportArtifact, ReportDefinition, ReportRequest


class KrakenReportSource:
    PROVIDER_ID = "kraken"
    PROVIDER_NAME = "Kraken"
    DEFAULT_BASE_URL = "https://api.kraken.com"

    SOURCE_KIND = "AUTHENTICATED_PROVIDER_REPORTING_API"
    SOURCE_AUTHORITY = "KRAKEN_AUTHENTICATED_ACCOUNT_DATA_API"
    SCHEMA_VERSION = "ttl.kraken.authenticated_reporting.v1"

    DEFAULT_PAGE_SIZE = 50
    MAX_PAGES = 100

    _nonce_lock = threading.Lock()
    _last_nonce = 0

    def __init__(
        self,
        *,
        api_key: str,
        api_secret: str,
        base_url: str = DEFAULT_BASE_URL,
        environment: str = "live",
        timeout_seconds: int = 60,
        page_size: int = DEFAULT_PAGE_SIZE,
        max_pages: int = MAX_PAGES,
    ) -> None:
        if not api_key or not api_secret:
            raise ValueError("Kraken API key and secret are required.")

        self.api_key = str(api_key).strip()
        self.api_secret = str(api_secret).strip()
        self.base_url = str(base_url).strip().rstrip("/")
        self.environment = self._canonical_environment(environment)
        self.timeout_seconds = max(5, min(int(timeout_seconds), 180))
        self.page_size = max(1, min(int(page_size), 1000))
        self.max_pages = max(1, min(int(max_pages), 500))

        self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": "TTL-ProviderReporting/Kraken",
            }
        )

    @classmethod
    def from_connection(
        cls,
        connection: Any,
    ) -> "KrakenReportSource":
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
            credentials.get("kraken_api_key"),
        )
        api_secret = cls._first_non_empty(
            credentials.get("api_secret"),
            credentials.get("kraken_api_secret"),
        )
        if not api_key or not api_secret:
            raise ReportingAcquisitionError(
                "Kraken reporting requires api_key and api_secret in the "
                "existing ProviderConnection credentials."
            )

        base_url = cls._first_non_empty(
            credentials.get("base_url"),
            credentials.get("kraken_base_url"),
            configuration.get("base_url"),
            configuration.get("kraken_base_url"),
            cls.DEFAULT_BASE_URL,
        )

        try:
            timeout_seconds = int(
                cls._first_non_empty(
                    credentials.get("timeout_seconds"),
                    configuration.get("timeout_seconds"),
                    60,
                )
                or 60
            )
        except (TypeError, ValueError):
            timeout_seconds = 60

        try:
            page_size = int(
                cls._first_non_empty(
                    credentials.get("page_size"),
                    configuration.get("page_size"),
                    cls.DEFAULT_PAGE_SIZE,
                )
                or cls.DEFAULT_PAGE_SIZE
            )
        except (TypeError, ValueError):
            page_size = cls.DEFAULT_PAGE_SIZE

        try:
            max_pages = int(
                cls._first_non_empty(
                    credentials.get("max_pages"),
                    configuration.get("max_pages"),
                    cls.MAX_PAGES,
                )
                or cls.MAX_PAGES
            )
        except (TypeError, ValueError):
            max_pages = cls.MAX_PAGES

        return cls(
            api_key=str(api_key),
            api_secret=str(api_secret),
            base_url=str(base_url),
            environment=environment,
            timeout_seconds=timeout_seconds,
            page_size=page_size,
            max_pages=max_pages,
        )

    def acquire(
        self,
        *,
        request: ReportRequest,
        report: ReportDefinition,
    ) -> ReportArtifact:
        report_id = str(request.report_id or report.report_id).strip().lower()

        try:
            if report_id == "kraken_account_statement":
                payload = self._account_statement_payload(request=request)
            elif report_id == "kraken_balances":
                payload = self._balances_payload(request=request)
            elif report_id == "kraken_trades":
                payload = self._trades_payload(request=request)
            elif report_id == "kraken_orders":
                payload = self._orders_payload(request=request)
            elif report_id == "kraken_ledgers":
                payload = self._ledgers_payload(request=request)
            else:
                raise ReportingAcquisitionError(
                    f"No Kraken reporting source exists for {report_id!r}."
                )

            provider_account_id = (
                extract_account_id(getattr(request, "connection", None), request)
                if getattr(request, "connection", None) is not None
                else getattr(request, "account_id", None)
            )
            if not provider_account_id:
                provider_account_id = getattr(request, "account_id", None)

            return report_artifact_from_payload(
                request=request,
                payload=payload,
                provider_account_id=(str(provider_account_id) if provider_account_id else None),
                source_kind=self.SOURCE_KIND,
                source_authority=self.SOURCE_AUTHORITY,
                endpoint=self.base_url,
                metadata={
                    "provider_name": self.PROVIDER_NAME,
                    "provider_platform": self.PROVIDER_ID,
                    "schema_version": self.SCHEMA_VERSION,
                    "report_is_provider_generated_document": False,
                    "provider_api_authenticated": True,
                    "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
                    "environment": self.environment,
                    "source_authority": self.SOURCE_AUTHORITY,
                    "report_definition": report.display_name,
                    "adapter_provider": self.PROVIDER_ID,
                    "machine_readable": True,
                    "account_id_verified": bool(provider_account_id),
                },
            )
        except ReportingAcquisitionError:
            raise
        except requests.RequestException as exc:
            raise ReportingAcquisitionError(
                f"Kraken reporting API request failed: {exc}"
            ) from exc
        except Exception as exc:
            raise ReportingAcquisitionError(
                f"Kraken reporting acquisition failed: {exc}"
            ) from exc
        finally:
            self.session.close()

    def _account_statement_payload(
        self,
        *,
        request: ReportRequest,
    ) -> dict[str, Any]:
        balances = self._balance_rows(request=request)
        try:
            key_info = self._private_post("/0/private/GetApiKeyInfo", {})
        except ReportingAcquisitionError:
            # API-key metadata is useful context but must not make the core
            # account/balance reporting path unavailable.
            key_info = {}

        account_id = getattr(request, "account_id", None)
        account_row: dict[str, Any] = {
            "record_type": "ACCOUNT",
            "evidence_type": "ACCOUNT",
            "provider": self.PROVIDER_NAME,
            "platform": self.PROVIDER_ID,
            "account_id": account_id,
            "provider_account_id": account_id,
            "provider_account_key": account_id,
            "account_type": "SPOT",
            "environment": self.environment,
            "account_state": self.environment,
            "read_only": True,
            "permissions": key_info.get("permissions"),
            "api_key_name": key_info.get("apiKeyName"),
            "api_key_created_at": self._unix_to_iso(key_info.get("createdTime")),
            "api_key_modified_at": self._unix_to_iso(key_info.get("modifiedTime")),
            "api_key_last_used_at": self._unix_to_iso(key_info.get("lastUsed")),
            "api_key_valid_until": self._unix_to_iso(key_info.get("validUntil")),
            "api_key_query_from": self._unix_to_iso(key_info.get("queryFrom")),
            "api_key_query_to": self._unix_to_iso(key_info.get("queryTo")),
            "api_key_ip_allowlist": key_info.get("ipAllowlist"),
            "provider_reference": account_id,
            "provider_report_surface": "KRAKEN_ACCOUNT_STATEMENT",
            "source": "KRAKEN_AUTHENTICATED_ACCOUNT_DATA_API",
            "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
        }

        payload: dict[str, Any] = {
            "accounts": [account_row],
            "balances": balances,
            "provider_report_surface": "KRAKEN_ACCOUNT_STATEMENT",
            "statement_scope": {
                "period_start": request.period_start.isoformat() if request.period_start else None,
                "period_end": request.period_end.isoformat() if request.period_end else None,
            },
        }

        try:
            trade_balance = self._private_post("/0/private/TradeBalance", {})
        except ReportingAcquisitionError:
            # TradeBalance requires trading-query permission and is optional
            # for the account/balance report. Preserve the core report when
            # the credential is restricted to funds-only access.
            trade_balance = {}

        if trade_balance:
            payload["equity"] = [
                self._trade_balance_row(
                    trade_balance,
                    account_id=account_id,
                )
            ]
            payload["margin"] = [
                self._trade_balance_margin_row(
                    trade_balance,
                    account_id=account_id,
                )
            ]

        return payload

    def _balances_payload(
        self,
        *,
        request: ReportRequest,
    ) -> dict[str, Any]:
        return {
            "balances": self._balance_rows(request=request),
            "provider_report_surface": "KRAKEN_BALANCES",
            "source": "KRAKEN_AUTHENTICATED_BALANCE_API",
            "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
            "environment": self.environment,
        }

    def _trades_payload(
        self,
        *,
        request: ReportRequest,
    ) -> dict[str, Any]:
        trades = self._trades_rows(request=request)
        executions = [self._trade_to_execution(row) for row in trades]
        return {
            "trades": trades,
            "executions": executions,
            "provider_report_surface": "KRAKEN_TRADES_HISTORY",
            "source": "KRAKEN_AUTHENTICATED_TRADES_HISTORY_API",
            "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
            "environment": self.environment,
        }

    def _orders_payload(
        self,
        *,
        request: ReportRequest,
    ) -> dict[str, Any]:
        open_result = self._private_post(
            "/0/private/OpenOrders",
            {"trades": True},
        )
        closed_result = self._private_post(
            "/0/private/ClosedOrders",
            self._bounded_order_params(request=request),
        )

        rows: list[dict[str, Any]] = []
        for native_id, row in (open_result.get("open") or {}).items():
            rows.append(
                self._normalize_order_row(
                    native_id=str(native_id),
                    row=row,
                    closed=False,
                    account_id=getattr(request, "account_id", None),
                )
            )
        for native_id, row in (closed_result.get("closed") or {}).items():
            rows.append(
                self._normalize_order_row(
                    native_id=str(native_id),
                    row=row,
                    closed=True,
                    account_id=getattr(request, "account_id", None),
                )
            )

        return {
            "orders": rows,
            "provider_report_surface": "KRAKEN_OPEN_AND_CLOSED_ORDERS",
            "source": "KRAKEN_AUTHENTICATED_ORDER_HISTORY_API",
            "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
            "environment": self.environment,
        }

    def _ledgers_payload(
        self,
        *,
        request: ReportRequest,
    ) -> dict[str, Any]:
        rows = self._ledger_rows(request=request)
        return {
            "activity": rows,
            "provider_report_surface": "KRAKEN_LEDGERS",
            "source": "KRAKEN_AUTHENTICATED_LEDGERS_API",
            "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
            "environment": self.environment,
        }

    def _balance_rows(self, *, request: ReportRequest) -> list[dict[str, Any]]:
        result = self._private_post(
            "/0/private/Balance",
            {},
        )
        account_id = getattr(request, "account_id", None)
        rows: list[dict[str, Any]] = []
        for asset, amount in result.items():
            rows.append(
                {
                    "record_type": "BALANCE",
                    "evidence_type": "BALANCE",
                    "account_id": account_id,
                    "provider_account_id": account_id,
                    "balance_asset": str(asset),
                    "asset": str(asset),
                    "currency": str(asset),
                    "balance": amount,
                    "provider_reference": str(asset),
                    "provider_report_surface": "KRAKEN_BALANCES",
                    "source": "KRAKEN_AUTHENTICATED_BALANCE_API",
                    "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
                }
            )
        return rows

    def _trades_rows(self, *, request: ReportRequest) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "type": "all",
            "trades": False,
            "consolidate_taker": True,
        }
        if request.period_start:
            params["start"] = int(request.period_start.timestamp())
        if request.period_end:
            params["end"] = int(request.period_end.timestamp())

        return self._paginate_mapping_endpoint(
            endpoint="/0/private/TradesHistory",
            collection_key="trades",
            base_params=params,
            row_builder=lambda native_id, row: self._normalize_trade_row(
                native_id=str(native_id),
                row=row,
                account_id=getattr(request, "account_id", None),
            ),
        )

    def _ledger_rows(self, *, request: ReportRequest) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            # Kraken defaults these values, but passing them explicitly keeps
            # the request deterministic and matches the current Get Ledgers
            # contract.
            "asset": "all",
            "aclass": "currency",
            "type": "all",
            # The legacy form-encoded Spot REST surface accepts boolean
            # parameters as textual true/false values. Sending Python's
            # ``True`` would serialize to ``True`` and can produce
            # EGeneral:Invalid arguments.
            "without_count": "true",
        }
        if request.period_start:
            params["start"] = int(request.period_start.timestamp())
        if request.period_end:
            params["end"] = int(request.period_end.timestamp())

        rows = self._paginate_mapping_endpoint(
            endpoint="/0/private/Ledgers",
            collection_key="ledger",
            base_params=params,
            row_builder=lambda native_id, row: self._normalize_ledger_row(
                native_id=str(native_id),
                row=row,
                account_id=getattr(request, "account_id", None),
            ),
        )
        return rows

    def _paginate_mapping_endpoint(
        self,
        *,
        endpoint: str,
        collection_key: str,
        base_params: Mapping[str, Any],
        row_builder,
    ) -> list[dict[str, Any]]:
        output: list[dict[str, Any]] = []
        offset = 0
        seen: set[str] = set()

        for _ in range(self.max_pages):
            params = dict(base_params)
            params["ofs"] = offset
            result = self._private_post(endpoint, params)
            collection = result.get(collection_key) or {}
            if not isinstance(collection, Mapping) or not collection:
                break

            for native_id, row in collection.items():
                key = str(native_id)
                if key in seen:
                    continue
                seen.add(key)
                output.append(row_builder(key, row if isinstance(row, Mapping) else {}))

            count = self._safe_int(result.get("count"))
            batch_size = len(collection)
            offset += batch_size

            if batch_size <= 0:
                break
            if count is not None and offset >= count:
                break
            if batch_size < self.page_size:
                break

        return output

    def _normalize_trade_row(
        self,
        *,
        native_id: str,
        row: Mapping[str, Any],
        account_id: str | None,
    ) -> dict[str, Any]:
        provider_trade_id = row.get("trade_id") or native_id
        execution_time = self._unix_to_iso(row.get("time"))
        side = self._normalize_side(row.get("type"))
        role = "MAKER" if bool(row.get("maker")) else "TAKER" if row.get("maker") is not None else None

        return {
            "record_type": "TRADE",
            "evidence_type": "TRADE",
            "trade_id": str(provider_trade_id),
            "broker_trade_id": native_id,
            "provider_trade_id": native_id,
            "trade_reference": native_id,
            "order_id": row.get("ordertxid"),
            "post_only_id": row.get("postxid"),
            "symbol": row.get("pair"),
            "side": side,
            "order_type": row.get("ordertype"),
            "execution_price": row.get("price"),
            "volume": row.get("vol"),
            "quantity": row.get("vol"),
            "quote_quantity": row.get("cost"),
            "commission": row.get("fee"),
            "fees": row.get("fee"),
            "margin": row.get("margin"),
            "role": role,
            "executed_at": execution_time,
            "execution_time": execution_time,
            "account_id": account_id,
            "provider_report_surface": "KRAKEN_TRADES_HISTORY",
            "source": "KRAKEN_AUTHENTICATED_TRADES_HISTORY_API",
            "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
            "provider_native_record": dict(row),
            "provider_misc": row.get("misc"),
        }

    def _trade_to_execution(self, trade: Mapping[str, Any]) -> dict[str, Any]:
        execution_id = trade.get("broker_trade_id") or trade.get("trade_id")
        return {
            "record_type": "EXECUTION",
            "evidence_type": "EXECUTION",
            "execution_id": execution_id,
            "provider_execution_id": execution_id,
            "order_id": trade.get("order_id"),
            "symbol": trade.get("symbol"),
            "side": trade.get("side"),
            "quantity": trade.get("quantity"),
            "volume": trade.get("volume"),
            "execution_price": trade.get("execution_price"),
            "execution_time": trade.get("execution_time"),
            "executed_at": trade.get("executed_at"),
            "commission": trade.get("commission"),
            "fees": trade.get("fees"),
            "role": trade.get("role"),
            "account_id": trade.get("account_id"),
            "provider_report_surface": "KRAKEN_TRADES_HISTORY",
            "source": "KRAKEN_AUTHENTICATED_TRADES_HISTORY_API",
            "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
            "provider_native_record": trade.get("provider_native_record"),
        }

    def _normalize_order_row(
        self,
        *,
        native_id: str,
        row: Mapping[str, Any],
        closed: bool,
        account_id: str | None,
    ) -> dict[str, Any]:
        descr = row.get("descr") if isinstance(row.get("descr"), Mapping) else {}
        quantity = row.get("vol")
        filled = row.get("vol_exec")
        average_fill = self._safe_divide(row.get("cost"), filled) if self._positive_number(filled) else None
        opened_at = self._unix_to_iso(row.get("opentm"))
        closed_at = self._unix_to_iso(row.get("closetm")) if closed else None

        return {
            "record_type": "ORDER",
            "evidence_type": "ORDER",
            "order_id": native_id,
            "client_order_id": row.get("userref"),
            "parent_order_id": row.get("refid") if row.get("refid") not in (None, "None") else None,
            "status": row.get("status"),
            "reason": row.get("reason"),
            "symbol": descr.get("pair"),
            "side": self._normalize_side(descr.get("type")),
            "order_type": descr.get("ordertype"),
            "quantity": quantity,
            "filled_quantity": filled,
            "remaining_quantity": self._subtract_decimal(quantity, filled),
            "average_fill_price": average_fill,
            "limit_price": row.get("limitprice") or descr.get("price"),
            "stop_price": row.get("stopprice"),
            "price": row.get("price"),
            "price2": row.get("price2") or descr.get("price2"),
            "time_in_force": None,
            "created_at": opened_at,
            "updated_at": closed_at or opened_at,
            "closed_at": closed_at,
            "expire_at": self._unix_to_iso(row.get("expiretm")),
            "start_at": self._unix_to_iso(row.get("starttm")),
            "leverage": descr.get("leverage"),
            "commission": row.get("fee"),
            "fees": row.get("fee"),
            "account_id": account_id,
            "provider_report_surface": "KRAKEN_OPEN_AND_CLOSED_ORDERS",
            "source": "KRAKEN_AUTHENTICATED_ORDER_HISTORY_API",
            "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
            "provider_native_record": dict(row),
        }

    def _normalize_ledger_row(
        self,
        *,
        native_id: str,
        row: Mapping[str, Any],
        account_id: str | None,
    ) -> dict[str, Any]:
        ledger_type = str(row.get("type") or "").strip().lower()
        if ledger_type == "deposit":
            evidence_type = "DEPOSIT"
        elif ledger_type == "withdrawal":
            evidence_type = "WITHDRAWAL"
        elif ledger_type in {"trade", "transfer", "margin", "adjustment", "rollover", "credit", "settled", "staking", "dividend", "sale", "nft_rebate"}:
            evidence_type = "CUSTOM"
        else:
            evidence_type = "CUSTOM"

        timestamp = self._unix_to_iso(row.get("time"))
        return {
            "record_type": evidence_type,
            "evidence_type": evidence_type,
            "ledger_id": native_id,
            "transaction_id": native_id,
            "provider_reference": row.get("refid") or native_id,
            "activity_kind": ledger_type,
            "asset": row.get("asset"),
            "balance_asset": row.get("asset"),
            "currency": row.get("asset"),
            "amount": row.get("amount"),
            "balance_delta": row.get("amount"),
            "fee_amount": row.get("fee"),
            "fees": row.get("fee"),
            "balance": row.get("balance"),
            "timestamp": timestamp,
            "executed_at": timestamp,
            "account_id": account_id,
            "subtype": row.get("subtype"),
            "asset_class": row.get("aclass"),
            "provider_report_surface": "KRAKEN_LEDGERS",
            "source": "KRAKEN_AUTHENTICATED_LEDGERS_API",
            "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
            "provider_native_record": dict(row),
        }

    def _trade_balance_row(
        self,
        row: Mapping[str, Any],
        *,
        account_id: str | None,
    ) -> dict[str, Any]:
        return {
            "record_type": "EQUITY",
            "evidence_type": "EQUITY",
            "account_id": account_id,
            "equity": row.get("e"),
            "balance": row.get("eb"),
            "unrealized_pnl": row.get("n"),
            "balance_equivalent": row.get("tb"),
            "cost_basis": row.get("c"),
            "current_valuation": row.get("v"),
            "snapshot_time": None,
            "provider_report_surface": "KRAKEN_TRADE_BALANCE",
            "source": "KRAKEN_AUTHENTICATED_TRADE_BALANCE_API",
            "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
            "provider_native_record": dict(row),
        }

    def _trade_balance_margin_row(
        self,
        row: Mapping[str, Any],
        *,
        account_id: str | None,
    ) -> dict[str, Any]:
        return {
            "record_type": "MARGIN",
            "evidence_type": "MARGIN",
            "account_id": account_id,
            "margin_used": row.get("m"),
            "used_margin": row.get("m"),
            "unrealized_pnl": row.get("n"),
            "equity": row.get("e"),
            "free_margin": row.get("mf"),
            "margin_level": row.get("ml"),
            "provider_report_surface": "KRAKEN_TRADE_BALANCE",
            "source": "KRAKEN_AUTHENTICATED_TRADE_BALANCE_API",
            "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
            "provider_native_record": dict(row),
        }

    def _bounded_order_params(self, *, request: ReportRequest) -> dict[str, Any]:
        params: dict[str, Any] = {"trades": True}
        if request.period_start:
            params["start"] = int(request.period_start.timestamp())
        if request.period_end:
            params["end"] = int(request.period_end.timestamp())
        return params

    def _private_post(
        self,
        endpoint: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        nonce = self._next_nonce()
        body = dict(payload)
        body["nonce"] = nonce

        # Kraken's authenticated Spot REST endpoint still uses the
        # URL-encoded payload for API-Sign construction and form submission.
        # Normalize booleans to lowercase strings so values such as True/False
        # are encoded exactly as Kraken expects.
        encoded_body = {
            key: (
                "true"
                if isinstance(value, bool) and value
                else "false"
                if isinstance(value, bool)
                else value
            )
            for key, value in body.items()
        }
        encoded = urlencode(encoded_body, doseq=True)
        secret = base64.b64decode(self.api_secret)
        message = endpoint.encode("utf-8") + hashlib.sha256(
            str(nonce).encode("utf-8") + encoded.encode("utf-8")
        ).digest()
        signature = base64.b64encode(
            hmac.new(secret, message, hashlib.sha512).digest()
        ).decode("ascii")

        account_id = body.pop("_account_id", None)
        request_body = {
            key: (
                "true"
                if isinstance(value, bool) and value
                else "false"
                if isinstance(value, bool)
                else value
            )
            for key, value in body.items()
        }
        url = f"{self.base_url}{endpoint}"
        params = {"account_id": account_id} if account_id else None

        # The current Kraken Account Data documentation shows JSON request
        # bodies. Kraken's signature construction still uses the URL-encoded
        # payload representation; preserve that exact signing representation.
        response = self.session.post(
            url,
            headers={
                "API-Key": self.api_key,
                "API-Sign": signature,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data=request_body,
            params=params,
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        result = response.json()
        errors = result.get("error") or []
        if errors:
            raise ReportingAcquisitionError(
                f"Kraken {endpoint} failed: {errors}"
            )
        payload_result = result.get("result")
        if not isinstance(payload_result, dict):
            raise ReportingAcquisitionError(
                f"Kraken {endpoint} returned an unexpected response shape."
            )
        return payload_result

    @classmethod
    def _next_nonce(cls) -> int:
        with cls._nonce_lock:
            candidate = time.time_ns() // 1_000_000
            if candidate <= cls._last_nonce:
                candidate = cls._last_nonce + 1
            cls._last_nonce = candidate
            return candidate

    @staticmethod
    def _canonical_environment(value: Any) -> str:
        text = str(value or "live").strip().lower()
        if text in {"demo", "paper", "simulation", "test", "testnet"}:
            return "demo"
        return "live"

    @staticmethod
    def _first_non_empty(*values: Any) -> Any:
        for value in values:
            if value not in (None, ""):
                return value
        return None

    @staticmethod
    def _unix_to_iso(value: Any) -> str | None:
        if value in (None, ""):
            return None
        try:
            return datetime.fromtimestamp(float(value), tz=UTC).isoformat()
        except (TypeError, ValueError, OverflowError, OSError):
            return None

    @staticmethod
    def _normalize_side(value: Any) -> str | None:
        text = str(value or "").strip().lower()
        if text == "buy":
            return "BUY"
        if text == "sell":
            return "SELL"
        return str(value) if value not in (None, "") else None

    @staticmethod
    def _safe_int(value: Any) -> int | None:
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _safe_decimal(value: Any) -> Decimal | None:
        if value in (None, ""):
            return None
        try:
            return Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            return None

    @classmethod
    def _positive_number(cls, value: Any) -> bool:
        parsed = cls._safe_decimal(value)
        return parsed is not None and parsed > 0

    @classmethod
    def _subtract_decimal(cls, left: Any, right: Any) -> Any:
        a = cls._safe_decimal(left)
        b = cls._safe_decimal(right)
        if a is None or b is None:
            return None
        value = a - b
        return format(value, "f")

    @classmethod
    def _safe_divide(cls, numerator: Any, denominator: Any) -> str | None:
        a = cls._safe_decimal(numerator)
        b = cls._safe_decimal(denominator)
        if a is None or b is None or b == 0:
            return None
        try:
            return format(a / b, "f")
        except (InvalidOperation, ZeroDivisionError):
            return None
