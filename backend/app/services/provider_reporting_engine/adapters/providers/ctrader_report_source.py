from __future__ import annotations

"""cTrader authenticated provider-reporting source.

This module owns cTrader reporting acquisition semantics only.  It does not
write to UEA or the Evidence Registry, and it does not use the desktop
adapter's ``acquire()`` path.  The existing cTrader Open API transport facade
is reused strictly as the authenticated provider transport boundary.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import time
from typing import Any
import logging

from ...exceptions import ReportingAcquisitionError


@dataclass(frozen=True, slots=True)
class CTraderReportSourceConfig:
    client_id: str
    client_secret: str
    access_token: str
    account_id: str | None
    environment: str = "live"
    timeout: float = 20.0


class CTraderReportSource:
    """Acquire official cTrader account source data over Open API."""

    # The current Provider Reporting UI does not yet supply an explicit
    # reporting period.  A bounded default is therefore required: using the
    # Unix epoch causes historical API scans and cash-flow week-by-week walks
    # to become effectively unbounded.  Callers can override this by passing
    # period_start/period_end to ``acquire()``.
    DEFAULT_LOOKBACK_DAYS = 90
    HISTORY_WINDOW_DAYS = 30
    CASH_FLOW_WINDOW_DAYS = 7
    PROVIDER_ID = "ctrader"
    SOURCE_KIND = "AUTHENTICATED_PROVIDER_REPORTING_API"
    SOURCE_AUTHORITY = "PROVIDER_API_SOURCE"

    logger = logging.getLogger(__name__)

    def __init__(self, client: Any) -> None:
        self.client = client

    @classmethod
    def from_connection(cls, connection: Any) -> "CTraderReportSource":
        """Build reporting transport from the canonical encrypted token vault."""
        try:
            from app.services.provider_connections.service import provider_connections_service
            connection, token_bundle, _rotated = provider_connections_service._ensure_ctrader_oauth_fresh(
                connection, require_selected_account=True
            )
        except Exception as exc:
            # Keep provider secrets and response bodies out of reporting errors.
            raise ReportingAcquisitionError(
                "cTrader reporting authorization is unavailable. Reauthorize the cTrader account or retry later."
            ) from None

        configuration = getattr(connection, "configuration", {}) or {}
        try:
            from app.services.provider_connections.credential_references import resolve_connection_credentials
            credentials = resolve_connection_credentials(configuration if isinstance(configuration, dict) else {})
        except Exception:
            raise ReportingAcquisitionError(
                "cTrader reporting connection metadata is unavailable. Reconcile the provider credential reference."
            ) from None
        if not isinstance(credentials, dict):
            credentials = {}

        client_id, client_secret = provider_connections_service._ctrader_application_credentials()
        access_token = token_bundle.get("access_token")
        refresh_token = token_bundle.get("refresh_token")
        token_expires_at = token_bundle.get("token_expires_at")
        selected_account = configuration.get("ctrader_account", {}) if isinstance(configuration, dict) else {}
        account_id = (
            (selected_account.get("ctid_trader_account_id") if isinstance(selected_account, Mapping) else None)
            or credentials.get("account_id")
            or credentials.get("ctid_trader_account_id")
            or credentials.get("ctidTraderAccountId")
            or (configuration.get("ctid_trader_account_id") if isinstance(configuration, dict) else None)
            or (configuration.get("account_id") if isinstance(configuration, dict) else None)
        )

        canonical_environment = getattr(connection, "environment", None)
        if canonical_environment is not None:
            canonical_environment = getattr(canonical_environment, "value", canonical_environment)
        environment = str(canonical_environment or "live").strip().lower()
        if environment in {"development", "sandbox", "paper"}:
            environment = "demo"
        elif environment not in {"live", "demo"}:
            environment = "live"

        missing = [
            name
            for name, value in (("client_id", client_id), ("client_secret", client_secret), ("access_token", access_token), ("refresh_token", refresh_token))
            if not value
        ]
        if missing:
            raise ReportingAcquisitionError(
                "cTrader authenticated reporting requires backend application credentials and an authorized token pair."
            )

        try:
            from app.services.evidence_acquisition.desktop_trading_engine.adapters.ctrader_adapter import (
                _CTraderOpenApiClient,
            )
            client = _CTraderOpenApiClient(
                client_id=str(client_id),
                client_secret=str(client_secret),
                access_token=str(access_token),
                account_id=str(account_id) if account_id not in (None, "") else None,
                environment=environment,
                refresh_token=str(refresh_token),
                token_expires_at=str(token_expires_at) if token_expires_at else None,
                timeout=float(credentials.get("timeout", 20.0)),
            )
            configured_currency = (
                credentials.get("currency")
                or credentials.get("account_currency")
                or (configuration.get("currency") if isinstance(configuration, dict) else None)
                or (configuration.get("account_currency") if isinstance(configuration, dict) else None)
            )
            if configured_currency not in (None, ""):
                setattr(client, "_ttl_configured_currency", str(configured_currency).strip())
        except Exception:
            raise ReportingAcquisitionError(
                "Unable to initialize the cTrader Open API transport for reporting."
            ) from None

        return cls(client)

    def acquire(self, *, report_id: str, period_start: datetime | None = None, period_end: datetime | None = None) -> dict[str, Any]:
        self._connect()
        try:
            selected_account = getattr(self.client, "_selected_account", None)
            if not selected_account:
                raise ReportingAcquisitionError("cTrader Open API did not resolve an authenticated trading account.")

            actual_account_id = str(selected_account.get("account_id"))
            resolved_start, resolved_end, defaulted_period = self._resolve_period(
                period_start=period_start,
                period_end=period_end,
            )

            self.logger.info(
                "cTrader reporting acquisition started | account=%s | environment=%s | "
                "report=%s | period_start=%s | period_end=%s | defaulted_period=%s",
                actual_account_id,
                self._environment(),
                report_id,
                resolved_start.isoformat(),
                resolved_end.isoformat(),
                defaulted_period,
            )

            self.logger.info("cTrader reporting stage=account")
            account = self._enrich_account(self._safe_call("account"))

            self.logger.info("cTrader reporting stage=positions")
            positions = self._enrich_positions(
                self._safe_call("positions", default=[]),
                account=account,
            )

            self.logger.info("cTrader reporting stage=financial")
            try:
                financial = self.client.financial(positions=positions)
            except TypeError:
                financial = self._safe_call("financial", default={})
            financial = self._enrich_financial(
                financial,
                account=account,
                positions=positions,
            )

            self.logger.info("cTrader reporting stage=deals")
            deals = self._historical_deals(
                period_start=resolved_start,
                period_end=resolved_end,
            )

            self.logger.info("cTrader reporting stage=orders")
            orders = self._historical_orders(
                period_start=resolved_start,
                period_end=resolved_end,
            )

            self.logger.info("cTrader reporting stage=cash_flows")
            cash_flows = self._cash_flows(
                period_start=resolved_start,
                period_end=resolved_end,
            )

            observed_at = datetime.now(timezone.utc).isoformat()
            try:
                user = self.client.user_profile()
            except Exception:
                user = {}
            account_context = {
                **dict(account or {}),
                "user_id": user.get("user_id") if isinstance(user, dict) else None,
                "provider": "cTrader",
                "platform": "ctrader",
                "environment": self._environment(),
                "account_state": account.get("account_state") or self._environment(),
                "source": self.SOURCE_KIND,
                "provenance_level": "PROVIDER_SOURCE",
                "native_identifiers": {
                    "ctid_trader_account_id": actual_account_id,
                    "trader_login": (account or {}).get("trader_login"),
                    "user_id": user.get("user_id") if isinstance(user, dict) else None,
                },
            }
            rows: list[dict[str, Any]] = []
            rows.extend(
                self._account_rows(
                    actual_account_id,
                    account_context,
                    financial,
                    observed_at,
                    cash_flows=cash_flows,
                )
            )
            rows.extend(self._deal_rows(deals, account_context=account_context))
            rows.extend(self._order_rows(orders, account_context=account_context))
            rows.extend(
                self._position_rows(
                    positions,
                    orders=orders,
                    account_context=account_context,
                )
            )
            rows.extend(
                self._cash_flow_rows(
                    cash_flows,
                    account_context=account_context,
                )
            )
            typed_rows = [dict(row) for row in rows if row.get("evidence_type")]

            # Return a JSON-list payload so the shared ReportParser preserves the
            # typed provider rows verbatim. A dict payload would be routed through
            # its generic structured-collection expander and would drop explicit
            # BALANCE/EQUITY/MARGIN/DEPOSIT/WITHDRAWAL rows.
            return typed_rows
        finally:
            self._disconnect()

    def _connect(self) -> None:
        try:
            self.client.connect()
        except Exception as exc:
            raise ReportingAcquisitionError(f"cTrader authenticated Open API connection failed: {exc}") from exc

    def _disconnect(self) -> None:
        try:
            self.client.disconnect()
        except Exception:
            pass

    def _safe_call(self, method_name: str, *, default: Any = None) -> Any:
        method = getattr(self.client, method_name, None)
        if not callable(method):
            if default is not None:
                return default
            raise ReportingAcquisitionError(f"cTrader reporting transport does not expose '{method_name}()'.")
        try:
            return method()
        except Exception as exc:
            raise ReportingAcquisitionError(f"cTrader reporting acquisition failed in {method_name}(): {exc}") from exc

    def _environment(self) -> str:
        return str(getattr(self.client, "environment", "live") or "live").lower()

    @staticmethod
    def _clean_datetime(value: Any) -> Any:
        """Treat cTrader's zero/epoch sentinel timestamps as missing."""
        if value is None:
            return None
        try:
            if isinstance(value, datetime) and value.tzinfo is not None and value.timestamp() <= 0:
                return None
        except (TypeError, ValueError, OSError):
            pass
        return value

    @staticmethod
    def _enum_name(value: Any, mapping: dict[int, str]) -> str | None:
        if value is None:
            return None
        try:
            code = int(getattr(value, "value", value))
        except (TypeError, ValueError):
            text = str(getattr(value, "name", value) or "").strip().upper()
            return text or None
        return mapping.get(code, str(code))

    @classmethod
    def _trade_side_name(cls, value: Any) -> str | None:
        return cls._enum_name(value, {1: "BUY", 2: "SELL"})

    @classmethod
    def _deal_status_name(cls, value: Any) -> str | None:
        return cls._enum_name(value, {
            2: "FILLED",
            3: "PARTIALLY_FILLED",
            4: "REJECTED",
            5: "INTERNALLY_REJECTED",
            6: "ERROR",
            7: "MISSED",
        })

    @classmethod
    def _execution_type_name(cls, value: Any) -> str | None:
        return cls._enum_name(value, {
            2: "ORDER_ACCEPTED",
            3: "ORDER_FILLED",
            4: "ORDER_REPLACED",
            5: "ORDER_CANCELLED",
            6: "ORDER_EXPIRED",
            7: "ORDER_REJECTED",
            8: "ORDER_CANCEL_REJECTED",
            9: "SWAP",
            10: "DEPOSIT_WITHDRAW",
            11: "ORDER_PARTIAL_FILL",
            12: "BONUS_DEPOSIT_WITHDRAW",
        })

    @classmethod
    def _order_status_name(cls, value: Any) -> str | None:
        return cls._enum_name(value, {
            1: "ACCEPTED",
            2: "FILLED",
            3: "REJECTED",
            4: "EXPIRED",
            5: "CANCELLED",
        })

    @classmethod
    def _order_type_name(cls, value: Any) -> str | None:
        return cls._enum_name(value, {
            1: "MARKET",
            2: "LIMIT",
            3: "STOP",
            4: "STOP_LOSS_TAKE_PROFIT",
            5: "MARKET_RANGE",
            6: "STOP_LIMIT",
        })

    @classmethod
    def _time_in_force_name(cls, value: Any) -> str | None:
        return cls._enum_name(value, {
            1: "GOOD_TILL_DATE",
            2: "GOOD_TILL_CANCEL",
            3: "IMMEDIATE_OR_CANCEL",
            4: "FILL_OR_KILL",
            5: "MARKET_ON_OPEN",
        })

    def _resolve_deposit_currency(self, deposit_asset_id: Any) -> tuple[str | None, str | None]:
        """Resolve the authenticated cTrader deposit asset to currency metadata."""
        if deposit_asset_id in (None, ""):
            return None, None

        cache = getattr(self.client, "_asset_cache", None)
        try:
            target = int(deposit_asset_id)
        except (TypeError, ValueError):
            target = None

        if isinstance(cache, dict) and target is not None:
            cached = cache.get(target)
            if isinstance(cached, dict):
                name = cached.get("name") or cached.get("asset_name")
                display = cached.get("display_name")
                if name or display:
                    return (
                        str(name or display),
                        str(display) if display not in (None, "") else None,
                    )

        try:
            from ctrader_open_api.messages.OpenApiMessages_pb2 import ProtoOAAssetListReq
        except ImportError:
            return None, None

        send = getattr(self.client, "_send", None)
        if not callable(send):
            return None, None

        selected = getattr(self.client, "_selected_account", None) or {}
        selected_account_id = selected.get("account_id")
        if selected_account_id in (None, ""):
            return None, None

        try:
            request = ProtoOAAssetListReq()
            # cTrader requires the authenticated trading-account context for
            # asset-list resolution. Without this field the provider-native
            # depositAssetId -> currency lookup can silently fail, causing
            # currency to disappear before the evidence mapping boundary.
            request.ctidTraderAccountId = int(selected_account_id)
            response = send(request)
            for asset in getattr(response, "asset", []):
                asset_id = getattr(asset, "assetId", None)
                try:
                    if target is None or asset_id is None or int(asset_id) != target:
                        continue
                except (TypeError, ValueError):
                    continue

                name = getattr(asset, "name", None)
                display = getattr(asset, "displayName", None)
                if isinstance(cache, dict) and target is not None:
                    cache[target] = {
                        "asset_id": target,
                        "name": name,
                        "display_name": display,
                        "digits": getattr(asset, "digits", None),
                    }

                canonical = name or display
                if canonical:
                    return str(canonical), (
                        str(display) if display not in (None, "") else None
                    )
        except Exception as exc:
            self.logger.debug("cTrader deposit currency resolution unavailable: %s", exc)

        return None, None

    def _enrich_account(self, account: dict[str, Any]) -> dict[str, Any]:
        """Add authenticated cTrader trader/account fields exposed by Open API."""
        result = dict(account or {})
        selected = getattr(self.client, "_selected_account", None) or {}
        request_type = getattr(self.client, "ProtoOATraderReq", None)
        send = getattr(self.client, "_send", None)
        if callable(request_type) and callable(send) and selected.get("account_id") is not None:
            try:
                request = request_type()
                request.ctidTraderAccountId = int(selected["account_id"])
                response = send(request)
                trader = getattr(response, "trader", response)
                money_digits = getattr(trader, "moneyDigits", 0)
                deposit_asset_id = getattr(trader, "depositAssetId", None)
                currency, currency_display = self._resolve_deposit_currency(deposit_asset_id)
                if currency in (None, ""):
                    configured_currency = getattr(self.client, "_ttl_configured_currency", None)
                    if configured_currency not in (None, ""):
                        currency = str(configured_currency).strip().upper()
                        currency_display = currency_display or currency

                leverage_raw = getattr(trader, "leverageInCents", None)
                max_leverage_raw = getattr(trader, "maxLeverage", None)
                leverage = (float(leverage_raw) / 100.0) if leverage_raw is not None else None
                max_leverage = (float(max_leverage_raw) / 100.0) if max_leverage_raw is not None else None

                account_type_code = getattr(trader, "accountType", None)
                access_rights_code = getattr(trader, "accessRights", None)
                margin_mode_code = getattr(trader, "totalMarginCalculationType", None)
                account_type = self._enum_name(account_type_code, {
                    0: "HEDGED",
                    1: "NETTED",
                    2: "SPREAD_BETTING",
                })
                access_rights = self._enum_name(access_rights_code, {
                    0: "FULL_ACCESS",
                    1: "CLOSE_ONLY",
                    2: "NO_TRADING",
                    3: "NO_LOGIN",
                })
                margin_mode = self._enum_name(margin_mode_code, {
                    0: "MAX",
                    1: "SUM",
                    2: "NET",
                })

                result.update({
                    "account_id": getattr(trader, "ctidTraderAccountId", selected.get("account_id")),
                    "trader_login": getattr(trader, "traderLogin", None) or selected.get("trader_login"),
                    "account_number": getattr(trader, "traderLogin", None) or selected.get("trader_login"),
                    "balance": (
                        self.client._scale_money(getattr(trader, "balance", None), money_digits)
                        if hasattr(self.client, "_scale_money") else getattr(trader, "balance", None)
                    ),
                    "deposit_asset_id": deposit_asset_id,
                    "currency": currency,
                    "account_currency": currency,
                    "currency_display_name": currency_display,
                    "leverage": leverage,
                    "max_leverage": max_leverage,
                    "account_type": account_type,
                    "account_type_code": account_type_code,
                    "access_rights": access_rights,
                    "access_rights_code": access_rights_code,
                    "margin_mode": margin_mode,
                    "margin_calculation_type": margin_mode,
                    "margin_calculation_type_code": margin_mode_code,
                    "broker": getattr(trader, "brokerName", None),
                    "broker_name": getattr(trader, "brokerName", None),
                    "server_name": result.get("server_name") or selected.get("broker_title_short"),
                    "is_limited_risk": getattr(trader, "isLimitedRisk", None),
                    "is_swap_free": getattr(trader, "isSwapFree", None),
                    "french_risk": getattr(trader, "frenchRisk", None),
                    "manager_bonus": (
                        self.client._scale_money(getattr(trader, "managerBonus", None), money_digits)
                        if hasattr(self.client, "_scale_money") else getattr(trader, "managerBonus", None)
                    ),
                    "ib_bonus": (
                        self.client._scale_money(getattr(trader, "ibBonus", None), money_digits)
                        if hasattr(self.client, "_scale_money") else getattr(trader, "ibBonus", None)
                    ),
                    "non_withdrawable_bonus": (
                        self.client._scale_money(getattr(trader, "nonWithdrawableBonus", None), money_digits)
                        if hasattr(self.client, "_scale_money") else getattr(trader, "nonWithdrawableBonus", None)
                    ),
                    "is_live": selected.get("is_live"),
                })
            except Exception as exc:
                self.logger.debug("cTrader account enrichment unavailable: %s", exc)

        env = self._environment()
        result.setdefault("environment", env)
        result.setdefault("account_state", env)
        result.setdefault("provider_account_key", result.get("account_id", selected.get("account_id")))
        result.setdefault("source", self.SOURCE_KIND)
        result.setdefault("provenance_level", "PROVIDER_SOURCE")
        if result.get("broker_name") and not result.get("broker"):
            result["broker"] = result["broker_name"]
        return result

    def _position_unrealized_pnl_map(self) -> dict[str, dict[str, float | None]]:
        """Fetch cTrader's authoritative per-position unrealized P&L."""
        request_type = None
        try:
            from ctrader_open_api.messages.OpenApiMessages_pb2 import ProtoOAGetPositionUnrealizedPnLReq
            request_type = ProtoOAGetPositionUnrealizedPnLReq
        except ImportError:
            return {}
        send = getattr(self.client, "_send", None)
        selected = getattr(self.client, "_selected_account", None) or {}
        if not callable(send) or not selected.get("account_id"):
            return {}
        try:
            request = request_type()
            request.ctidTraderAccountId = int(selected["account_id"])
            response = send(request)
            digits = getattr(response, "moneyDigits", 0)
            scale = 10 ** int(digits or 0)
            result: dict[str, dict[str, float | None]] = {}
            for item in getattr(response, "positionUnrealizedPnL", []):
                position_id = getattr(item, "positionId", None)
                if position_id is None:
                    continue
                gross = getattr(item, "grossUnrealizedPnL", None)
                net = getattr(item, "netUnrealizedPnL", None)
                result[str(position_id)] = {
                    "gross_unrealized_pnl": (gross / scale) if isinstance(gross, (int, float)) and scale else gross,
                    "net_unrealized_pnl": (net / scale) if isinstance(net, (int, float)) and scale else net,
                }
            return result
        except Exception as exc:
            self.logger.debug("cTrader per-position unrealized P&L unavailable: %s", exc)
            return {}

    def _current_price_map(self) -> dict[str, dict[str, float | None]]:
        """Resolve current quotes and retain any stable-client spot cache."""
        result: dict[str, dict[str, float | None]] = {}

        for attempt in range(2):
            try:
                values = self.client.prices()
            except Exception as exc:
                self.logger.debug(
                    "cTrader current-price acquisition unavailable (attempt %s): %s",
                    attempt + 1,
                    exc,
                )
                values = []

            for item in values or []:
                name = str(item.get("name") or "").strip()
                if not name:
                    continue
                result[name] = {
                    "bid": item.get("bid"),
                    "ask": item.get("ask"),
                    "time": self._clean_datetime(item.get("time")),
                }

            spot_cache = getattr(self.client, "_spot_cache", None)
            symbol_cache = getattr(self.client, "_spot_symbols_by_id", None)
            if isinstance(spot_cache, dict) and isinstance(symbol_cache, dict):
                for symbol_id, spot in spot_cache.items():
                    name = symbol_cache.get(symbol_id)
                    if not name:
                        continue
                    result.setdefault(
                        str(name).strip(),
                        {
                            "bid": spot.get("bid"),
                            "ask": spot.get("ask"),
                            "time": self._clean_datetime(spot.get("time")),
                        },
                    )

            if result:
                break

        return result

    def _enrich_positions(
        self,
        positions: list[dict[str, Any]],
        *,
        account: dict[str, Any],
    ) -> list[dict[str, Any]]:
        pnl_map = self._position_unrealized_pnl_map()
        price_map = self._current_price_map()
        raw_positions: dict[str, Any] = {}
        reconcile = getattr(self.client, "_reconcile", None)
        if callable(reconcile):
            try:
                raw, _ = reconcile()
                raw_positions = {
                    str(getattr(item, "positionId", "")): item
                    for item in (raw or [])
                    if getattr(item, "positionId", None) is not None
                }
            except Exception:
                raw_positions = {}

        # Build an initial map from positions to their raw provider objects.
        enriched: list[dict[str, Any]] = []
        for position in positions or []:
            row = dict(position or {})
            position_id = row.get("position_id")
            raw_position = raw_positions.get(str(position_id)) if position_id is not None else None
            trade_data = getattr(raw_position, "tradeData", None) if raw_position is not None else None
            if raw_position is not None:
                row["position_status"] = self._enum_name(getattr(raw_position, "positionStatus", None), {
                    1: "OPEN",
                    2: "CLOSED",
                    3: "CREATED",
                    4: "ERROR",
                }) or row.get("position_status")
                row["open_price"] = getattr(raw_position, "price", None) or row.get("open_price")
                row["average_price"] = getattr(raw_position, "price", None) or row.get("average_price")
                row["stop_loss"] = getattr(raw_position, "stopLoss", None) if getattr(raw_position, "stopLoss", None) is not None else row.get("stop_loss")
                row["take_profit"] = getattr(raw_position, "takeProfit", None) if getattr(raw_position, "takeProfit", None) is not None else row.get("take_profit")
                money_digits = getattr(raw_position, "moneyDigits", 0)
                used_margin = getattr(raw_position, "usedMargin", None)
                if used_margin is not None:
                    row["margin_used"] = (
                        self.client._scale_money(used_margin, money_digits)
                        if hasattr(self.client, "_scale_money") else used_margin
                    )
                    row["used_margin"] = row["margin_used"]
                row["swap"] = (
                    self.client._scale_money(getattr(raw_position, "swap", None), money_digits)
                    if getattr(raw_position, "swap", None) is not None and hasattr(self.client, "_scale_money")
                    else getattr(raw_position, "swap", row.get("swap"))
                )
                row["updated_at"] = self._clean_datetime(
                    self.client._ms_datetime(getattr(raw_position, "utcLastUpdateTimestamp", None))
                    if hasattr(self.client, "_ms_datetime") else getattr(raw_position, "utcLastUpdateTimestamp", None)
                ) or row.get("updated_at")
                if trade_data is not None:
                    row["opened_at"] = self._clean_datetime(
                        self.client._ms_datetime(getattr(trade_data, "openTimestamp", None))
                        if hasattr(self.client, "_ms_datetime") else getattr(trade_data, "openTimestamp", None)
                    ) or row.get("opened_at")
                    row["open_time"] = row.get("opened_at") or row.get("open_time")
                    close_ts = self._clean_datetime(
                        self.client._ms_datetime(getattr(trade_data, "closeTimestamp", None))
                        if hasattr(self.client, "_ms_datetime") else getattr(trade_data, "closeTimestamp", None)
                    )
                    if close_ts is not None:
                        row["closed_at"] = close_ts
                        row["close_time"] = close_ts
            pmeta = pnl_map.get(str(position_id), {}) if position_id is not None else {}
            row["gross_unrealized_pnl"] = pmeta.get("gross_unrealized_pnl")
            row["net_unrealized_pnl"] = pmeta.get("net_unrealized_pnl")
            row["unrealized_pnl"] = (
                pmeta.get("net_unrealized_pnl")
                if pmeta.get("net_unrealized_pnl") is not None
                else row.get("unrealized_pnl")
            )

            symbol = row.get("symbol")
            quote = None
            if symbol:
                symbol_key = str(symbol).strip()
                quote = price_map.get(symbol_key)
                if quote is None:
                    upper_symbol = symbol_key.upper()
                    for cached_name, cached_quote in price_map.items():
                        if str(cached_name).strip().upper() == upper_symbol:
                            quote = cached_quote
                            break

            side_code = row.get("side")
            try:
                side_code = int(getattr(side_code, "value", side_code))
            except (TypeError, ValueError):
                side_code = None

            if quote:
                current_price = (
                    quote.get("bid")
                    if side_code == 1
                    else quote.get("ask")
                    if side_code == 2
                    else quote.get("bid") or quote.get("ask")
                )
                row["current_price"] = current_price
                row["current_price_time"] = quote.get("time")
                row["current_price_source"] = "PROVIDER_REALTIME_QUOTE"

                quantity = row.get("quantity", row.get("volume"))
                try:
                    quantity_value = float(quantity) if quantity is not None else None
                    price_value = float(current_price) if current_price is not None else None
                except (TypeError, ValueError):
                    quantity_value = None
                    price_value = None

                if quantity_value is not None and price_value is not None:
                    notional = abs(quantity_value * price_value)
                    row["market_value"] = notional
                    row["exposure"] = notional
                    row["signed_exposure"] = (
                        notional if side_code == 1
                        else -notional if side_code == 2
                        else None
                    )
                    row["market_value_source"] = "DERIVED_PROVIDER_QUANTITY_X_CURRENT_PRICE"
                    row["exposure_source"] = "DERIVED_PROVIDER_QUANTITY_X_CURRENT_PRICE"
            else:
                row["current_price_source"] = None
                row["market_value_source"] = None
                row["exposure_source"] = None

            row["leverage"] = account.get("leverage")
            row["max_leverage"] = account.get("max_leverage")

            if row.get("realized_pnl") is None and raw_position is not None:
                provider_realized = (
                    getattr(raw_position, "realizedPnL", None)
                    or getattr(raw_position, "realizedPnl", None)
                )
                if provider_realized is not None:
                    digits = getattr(raw_position, "moneyDigits", 0)
                    row["realized_pnl"] = (
                        self.client._scale_money(provider_realized, digits)
                        if hasattr(self.client, "_scale_money")
                        else provider_realized
                    )

            row["environment"] = account.get("environment")
            row["account_state"] = account.get("account_state")
            row["currency"] = account.get("currency")
            row["account_currency"] = account.get("account_currency") or account.get("currency")
            row["source"] = self.SOURCE_KIND
            row["provenance_level"] = "PROVIDER_SOURCE"
            enriched.append(row)
        return enriched

    def _enrich_financial(
        self,
        financial: dict[str, Any],
        *,
        account: dict[str, Any],
        positions: list[dict[str, Any]],
    ) -> dict[str, Any]:
        result = dict(financial or {})
        margin_mode = account.get("margin_mode") or account.get("margin_calculation_type")
        # cTrader's margin mode is defined per account and its used margin is exposed per position.
        by_symbol: dict[str, dict[int, float]] = {}
        for row in positions:
            used = row.get("used_margin")
            if used is None:
                continue
            symbol = str(row.get("symbol") or row.get("symbol_id") or "__unknown__")
            side = row.get("side")
            try:
                side_code = int(getattr(side, "value", side))
            except (TypeError, ValueError):
                side_code = 0
            by_symbol.setdefault(symbol, {})[side_code] = by_symbol.setdefault(symbol, {}).get(side_code, 0.0) + float(used)

        total_used = None
        if any(group for group in by_symbol.values()):
            total_used = 0.0
            mode = str(margin_mode or "").upper()
            for group in by_symbol.values():
                if mode == "MAX":
                    total_used += max(group.values()) if group else 0.0
                elif mode == "NET":
                    long_margin = group.get(1, 0.0)
                    short_margin = group.get(2, 0.0)
                    total_used += abs(long_margin - short_margin)
                else:
                    # SUM is the provider default when the account exposes SUM; for unknown modes
                    # do not discard provider-reported position margins.
                    total_used += sum(group.values())

        if total_used is not None:
            result["used_margin"] = total_used
            result["margin"] = total_used
            equity = result.get("equity")
            if equity is not None:
                try:
                    result["free_margin"] = float(equity) - total_used
                    result["available_margin"] = result["free_margin"]
                    result["margin_level"] = (
                        (float(equity) / total_used) * 100.0
                        if total_used > 0 else None
                    )
                except (TypeError, ValueError):
                    pass
            result["margin_source"] = "PROVIDER_POSITION_USED_MARGIN"
            result["margin_calculation_type"] = margin_mode

        result.setdefault("balance", account.get("balance"))
        result.setdefault("cash", result.get("balance"))
        result["source"] = self.SOURCE_KIND
        result["provenance_level"] = "PROVIDER_SOURCE"
        result["currency"] = account.get("currency")
        result["account_currency"] = account.get("account_currency") or account.get("currency")
        result["environment"] = account.get("environment")
        result["account_state"] = account.get("account_state")
        result["leverage"] = account.get("leverage")
        result["max_leverage"] = account.get("max_leverage")
        return result

    def _account_rows(
        self,
        account_id: str,
        account: dict[str, Any],
        financial: dict[str, Any],
        observed_at: str,
        *,
        cash_flows: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        deposits = 0.0
        withdrawals = 0.0
        deposit_count = 0
        withdrawal_count = 0
        for flow in cash_flows or []:
            operation = flow.get("operation_type")
            try:
                code = int(getattr(operation, "value", operation))
            except (TypeError, ValueError):
                code = None
            amount = flow.get("delta")
            amount = abs(float(amount)) if isinstance(amount, (int, float)) else None
            if amount is None:
                continue
            if code == 0:
                deposits += amount
                deposit_count += 1
            elif code == 1:
                withdrawals += amount
                withdrawal_count += 1

        common = {
            "account_id": account_id,
            "provider": "cTrader",
            "platform": "ctrader",
            "environment": account.get("environment", self._environment()),
            "account_state": account.get("account_state", account.get("environment", self._environment())),
            "account_number": account.get("account_number") or account.get("trader_login"),
            "trader_login": account.get("trader_login"),
            "account_name": account.get("account_name"),
            "provider_account_key": account.get("provider_account_key", account_id),
            "currency": account.get("currency"),
            "account_currency": account.get("account_currency") or account.get("currency"),
            "currency_display_name": account.get("currency_display_name"),
            "trading_enabled": account.get("trading_enabled"),
            "read_only": account.get("read_only"),
            "investor_mode": account.get("investor_mode"),
            "leverage": account.get("leverage"),
            "max_leverage": account.get("max_leverage"),
            "margin_mode": account.get("margin_mode"),
            "margin_calculation_type": account.get("margin_calculation_type"),
            "margin_calculation_type_code": account.get("margin_calculation_type_code"),
            "hedging_enabled": account.get("hedging_enabled"),
            "netting_enabled": account.get("netting_enabled"),
            "account_type": account.get("account_type"),
            "account_type_code": account.get("account_type_code"),
            "access_rights": account.get("access_rights"),
            "access_rights_code": account.get("access_rights_code"),
            "deposit_asset_id": account.get("deposit_asset_id"),
            "is_live": account.get("is_live"),
            "broker": account.get("broker") or account.get("broker_name"),
            "broker_name": account.get("broker_name") or account.get("broker"),
            "broker_id": account.get("broker_id"),
            "server_name": account.get("server_name") or account.get("broker_server"),
            "user_id": account.get("user_id"),
            "source": self.SOURCE_KIND,
            "provenance_level": "PROVIDER_SOURCE",
            "native_identifiers": account.get("native_identifiers"),
            "timestamp": observed_at,
            "observed_at": observed_at,
            "_evidence_class": "PROVIDER_SOURCE",
        }
        return [
            {
                **common,
                "evidence_type": "ACCOUNT",
                "record_type": "ACCOUNT",
                "section": "ACCOUNT_SNAPSHOT",
                **account,
                "status": account.get("access_rights") or "AVAILABLE",
            },
            {
                **common,
                "evidence_type": "BALANCE",
                "record_type": "BALANCE",
                "section": "ACCOUNT_SNAPSHOT",
                "balance": financial.get("balance", account.get("balance")),
                "cash": financial.get("cash", financial.get("balance", account.get("balance"))),
                "deposits": deposits if deposit_count else None,
                "withdrawals": withdrawals if withdrawal_count else None,
                "deposit_count": deposit_count,
                "withdrawal_count": withdrawal_count,
                "source": self.SOURCE_KIND,
                "provenance_level": "PROVIDER_SOURCE",
            },
            {
                **common,
                "evidence_type": "EQUITY",
                "record_type": "EQUITY",
                "section": "ACCOUNT_SNAPSHOT",
                "equity": financial.get("equity"),
                "balance": financial.get("balance", account.get("balance")),
                "unrealized_pnl": financial.get("unrealized_pnl"),
                "realized_pnl": financial.get("realized_pnl"),
                "source": self.SOURCE_KIND,
                "provenance_level": "PROVIDER_SOURCE",
            },
            {
                **common,
                "evidence_type": "MARGIN",
                "record_type": "MARGIN",
                "section": "ACCOUNT_SNAPSHOT",
                "margin": financial.get("margin"),
                "used_margin": financial.get("used_margin", financial.get("margin")),
                "margin_used": financial.get("used_margin", financial.get("margin")),
                "free_margin": financial.get("free_margin"),
                "available_margin": financial.get("available_margin"),
                "margin_level": financial.get("margin_level"),
                "margin_source": financial.get("margin_source"),
                "reported_aggregate": financial.get("margin_calculation_type") or account.get("margin_mode"),
                "source": self.SOURCE_KIND,
                "provenance_level": "PROVIDER_SOURCE",
            },
        ]

    @staticmethod
    def _deal_rows(
        deals: list[dict[str, Any]],
        *,
        account_context: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        account_context = account_context or {}
        for deal in deals:
            row = dict(deal or {})
            row.setdefault("currency", account_context.get("currency"))
            row.setdefault(
                "account_currency",
                account_context.get("account_currency") or account_context.get("currency"),
            )
            row.setdefault("environment", account_context.get("environment"))
            row.setdefault("account_state", account_context.get("account_state"))
            timestamp = CTraderReportSource._clean_datetime(
                row.get("deal_time") or row.get("execution_time") or row.get("timestamp")
            )
            row.update({
                "evidence_type": "DEAL",
                "record_type": "DEAL",
                "section": "DEALS",
                "_evidence_class": "PROVIDER_SOURCE",
                "timestamp": timestamp,
                "deal_timestamp": timestamp,
                "execution_time": row.get("execution_time") or timestamp,
                "executed_at": row.get("execution_time") or timestamp,
                "deal_id": row.get("deal_id"),
                "execution_id": row.get("execution_id") or row.get("deal_id"),
                "order_id": row.get("order_id"),
                "position_id": row.get("position_id"),
                "quantity": row.get("quantity") or row.get("filled_quantity") or row.get("volume"),
                "price": row.get("price") or row.get("execution_price"),
                "execution_price": row.get("execution_price") or row.get("price"),
                "fees": row.get("fees"),
                "swap": row.get("swap"),
                "realized_pnl": row.get("realized_pnl"),
                "gross_pnl": row.get("gross_pnl"),
                "net_pnl": row.get("net_pnl"),
                "source": CTraderReportSource.SOURCE_KIND,
                "provenance_level": "PROVIDER_SOURCE",
            })
            rows.append(row)
        return rows

    @staticmethod
    def _order_rows(
        orders: list[dict[str, Any]],
        *,
        account_context: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        account_context = account_context or {}
        for order in orders:
            row = dict(order or {})
            row.setdefault("currency", account_context.get("currency"))
            row.setdefault(
                "account_currency",
                account_context.get("account_currency") or account_context.get("currency"),
            )
            row.setdefault("environment", account_context.get("environment"))
            row.setdefault("account_state", account_context.get("account_state"))
            timestamp = CTraderReportSource._clean_datetime(
                row.get("created_at") or row.get("time") or row.get("timestamp")
            )
            row.update({
                "evidence_type": "ORDER",
                "record_type": "ORDER",
                "section": "ORDER_HISTORY",
                "_evidence_class": "PROVIDER_SOURCE",
                "timestamp": timestamp,
                "order_time": row.get("created_at") or timestamp,
                "created_at": row.get("created_at") or timestamp,
                "updated_at": CTraderReportSource._clean_datetime(row.get("updated_at") or row.get("time_done")),
                "order_id": row.get("order_id"),
                "client_order_id": row.get("client_order_id"),
                "position_id": row.get("position_id"),
                "quantity": row.get("quantity", row.get("volume_initial")),
                "filled_quantity": row.get("filled_quantity", row.get("volume_current")),
                "remaining_quantity": row.get("remaining_quantity"),
                "average_fill_price": row.get("average_fill_price", row.get("execution_price")),
                "limit_price": row.get("limit_price", row.get("price_open")),
                "stop_price": row.get("stop_price", row.get("price_stoplimit")),
                "time_in_force": row.get("time_in_force"),
                "status": row.get("order_status"),
                "source": CTraderReportSource.SOURCE_KIND,
                "provenance_level": "PROVIDER_SOURCE",
            })
            rows.append(row)
        return rows

    @staticmethod
    def _position_rows(
        positions: list[dict[str, Any]],
        *,
        orders: list[dict[str, Any]] | None = None,
        account_context: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        orders_by_position: dict[str, list[str]] = {}
        for order in orders or []:
            position_id = order.get("position_id")
            order_id = order.get("order_id")
            if position_id in (None, "") or order_id in (None, ""):
                continue
            orders_by_position.setdefault(str(position_id), []).append(str(order_id))

        rows: list[dict[str, Any]] = []
        account_context = account_context or {}
        for position in positions:
            row = dict(position or {})
            row.setdefault("currency", account_context.get("currency"))
            row.setdefault(
                "account_currency",
                account_context.get("account_currency") or account_context.get("currency"),
            )
            row.setdefault("environment", account_context.get("environment"))
            row.setdefault("account_state", account_context.get("account_state"))
            timestamp = CTraderReportSource._clean_datetime(
                row.get("time_update") or row.get("updated_at") or row.get("time") or row.get("timestamp")
            )
            is_closed = str(row.get("position_status") or "").upper() == "CLOSED"
            position_id = row.get("position_id")
            linked_orders = orders_by_position.get(str(position_id), []) if position_id is not None else []
            row.update({
                "evidence_type": "POSITION",
                "record_type": "POSITION",
                "section": "OPEN_POSITIONS",
                "_evidence_class": "PROVIDER_SOURCE",
                "timestamp": timestamp,
                "open_time": CTraderReportSource._clean_datetime(row.get("open_time") or row.get("time")),
                "opened_at": CTraderReportSource._clean_datetime(row.get("open_time") or row.get("time")),
                "modified_at": CTraderReportSource._clean_datetime(row.get("updated_at") or row.get("time_update")),
                "updated_at": CTraderReportSource._clean_datetime(row.get("updated_at") or row.get("time_update")),
                "closed_at": CTraderReportSource._clean_datetime(row.get("closed_at")) if is_closed else None,
                "close_time": CTraderReportSource._clean_datetime(row.get("close_time")) if is_closed else None,
                "position_id": position_id,
                "quantity": row.get("quantity", row.get("volume")),
                "entry_price": row.get("entry_price", row.get("open_price")),
                "current_price": row.get("current_price"),
                "position_status": row.get("position_status"),
                "status": row.get("position_status"),
                "margin_used": row.get("margin_used", row.get("used_margin")),
                "used_margin": row.get("used_margin", row.get("margin_used")),
                "gross_pnl": row.get("gross_pnl", row.get("gross_unrealized_pnl")),
                "net_pnl": row.get("net_pnl", row.get("net_unrealized_pnl")),
                "realized_pnl": row.get("realized_pnl"),
                "unrealized_pnl": row.get("unrealized_pnl") if row.get("unrealized_pnl") is not None else row.get("net_unrealized_pnl"),
                "market_value": row.get("market_value"),
                "exposure": row.get("exposure"),
                "signed_exposure": row.get("signed_exposure"),
                "swap": row.get("swap", row.get("overnight_swap")),
                "order_id": linked_orders[0] if linked_orders else row.get("order_id"),
                "order_ids": linked_orders,
                "source": CTraderReportSource.SOURCE_KIND,
                "provenance_level": "PROVIDER_SOURCE",
            })
            rows.append(row)
        return rows

    @staticmethod
    def _cash_flow_rows(
        cash_flows: list[dict[str, Any]],
        *,
        account_context: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        account_context = account_context or {}
        for flow in cash_flows:
            row = dict(flow or {})
            raw_operation = row.get("operation_type") if row.get("operation_type") is not None else row.get("type")
            try:
                operation_code = int(getattr(raw_operation, "value", raw_operation))
            except (TypeError, ValueError):
                operation_code = None
            operation = str(getattr(raw_operation, "name", raw_operation) or "").upper()
            if operation_code == 1 or "WITHDRAW" in operation:
                evidence_type = "WITHDRAWAL"
                activity_kind = "WITHDRAWAL"
            elif operation_code == 0 or "DEPOSIT" in operation:
                evidence_type = "DEPOSIT"
                activity_kind = "DEPOSIT"
            else:
                continue
            timestamp = CTraderReportSource._clean_datetime(row.get("change_balance_timestamp") or row.get("timestamp"))
            row.update({
                "evidence_type": evidence_type,
                "record_type": evidence_type,
                "source_record_type": "ProtoOACashFlowHistory",
                "section": "CASH_FLOW",
                "_evidence_class": "PROVIDER_SOURCE",
                "timestamp": timestamp,
                "transaction_time": timestamp,
                "occurred_at": timestamp,
                "transaction_id": row.get("balance_history_id"),
                "reference_id": row.get("balance_history_id"),
                "provider_reference": row.get("balance_history_id"),
                "native_identifier": row.get("balance_history_id"),
                "amount": abs(row.get("delta")) if isinstance(row.get("delta"), (int, float)) else row.get("delta"),
                "cash_effect": row.get("delta"),
                "activity_kind": activity_kind,
                "balance": row.get("balance_after"),
                "equity": row.get("equity_after"),
                "currency": account_context.get("currency"),
                "account_currency": account_context.get("account_currency") or account_context.get("currency"),
                "environment": account_context.get("environment"),
                "account_state": account_context.get("account_state"),
                "source": CTraderReportSource.SOURCE_KIND,
                "provenance_level": "PROVIDER_SOURCE",
            })
            rows.append(row)
        return rows

    def _resolve_period(
        self,
        *,
        period_start: datetime | None,
        period_end: datetime | None,
    ) -> tuple[datetime, datetime, bool]:
        now = datetime.now(timezone.utc)
        end = period_end or now
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        else:
            end = end.astimezone(timezone.utc)

        defaulted = period_start is None
        start = period_start
        if start is None:
            start = end - timedelta(days=self.DEFAULT_LOOKBACK_DAYS)
        elif start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        else:
            start = start.astimezone(timezone.utc)

        if end < start:
            raise ReportingAcquisitionError(
                "cTrader report period_end cannot be earlier than period_start."
            )
        return start, end, defaulted

    def _build_deal_rows_from_response(self, response: Any) -> list[dict[str, Any]]:
        money_digits = getattr(response, "moneyDigits", 0)
        result: list[dict[str, Any]] = []
        for deal in getattr(response, "deal", []):
            close_detail = getattr(deal, "closePositionDetail", None)
            gross_raw = getattr(deal, "grossProfit", None)
            net_raw = getattr(deal, "netProfit", None)
            swap_raw = getattr(deal, "swap", None)
            commission_raw = getattr(deal, "commission", None)
            pnl_fee_raw = getattr(deal, "pnlConversionFee", None)
            if close_detail is not None:
                gross_raw = gross_raw if gross_raw is not None else getattr(close_detail, "grossProfit", None)
                swap_raw = swap_raw if swap_raw is not None else getattr(close_detail, "swap", None)
                commission_raw = commission_raw if commission_raw is not None else getattr(close_detail, "commission", None)
                pnl_fee_raw = pnl_fee_raw if pnl_fee_raw is not None else getattr(close_detail, "pnlConversionFee", None)

            gross = self.client._scale_money(gross_raw, money_digits) if hasattr(self.client, "_scale_money") else gross_raw
            swap = self.client._scale_money(swap_raw, money_digits) if hasattr(self.client, "_scale_money") else swap_raw
            commission = self.client._scale_money(commission_raw, money_digits) if hasattr(self.client, "_scale_money") else commission_raw
            pnl_fee = self.client._scale_money(pnl_fee_raw, money_digits) if hasattr(self.client, "_scale_money") else pnl_fee_raw
            net = self.client._scale_money(net_raw, money_digits) if hasattr(self.client, "_scale_money") else net_raw

            result.append({
                "deal_id": getattr(deal, "dealId", None),
                "execution_id": getattr(deal, "dealId", None),
                "order_id": getattr(deal, "orderId", None),
                "position_id": getattr(deal, "positionId", None),
                "deal_type": self._execution_type_name(getattr(deal, "executionType", None)),
                "deal_type_code": getattr(deal, "executionType", None),
                "deal_status": self._deal_status_name(getattr(deal, "dealStatus", None)),
                "deal_status_code": getattr(deal, "dealStatus", None),
                "side": self._trade_side_name(getattr(deal, "tradeSide", None)),
                "side_code": getattr(deal, "tradeSide", None),
                "symbol": self.client._symbol_name(getattr(deal, "symbolId", None)) if hasattr(self.client, "_symbol_name") else None,
                "symbol_id": getattr(deal, "symbolId", None),
                "volume": self.client._scale_volume(getattr(deal, "filledVolume", None) or getattr(deal, "volume", None)) if hasattr(self.client, "_scale_volume") else getattr(deal, "filledVolume", None),
                "filled_quantity": self.client._scale_volume(getattr(deal, "filledVolume", None)) if hasattr(self.client, "_scale_volume") else getattr(deal, "filledVolume", None),
                "price": getattr(deal, "executionPrice", None),
                "execution_price": getattr(deal, "executionPrice", None),
                "gross_pnl": gross,
                "realized_pnl": net,
                "net_pnl": net,
                "profit": gross,
                "commission": commission,
                "swap": swap,
                "pnl_conversion_fee": pnl_fee,
                "fees": pnl_fee,
                "margin_rate": getattr(deal, "marginRate", None),
                "base_to_usd_conversion_rate": getattr(deal, "baseToUsdConversionRate", None),
                "deal_time": self.client._ms_datetime(getattr(deal, "executionTimestamp", None) or getattr(deal, "createTimestamp", None)) if hasattr(self.client, "_ms_datetime") else getattr(deal, "executionTimestamp", None),
                "execution_time": self.client._ms_datetime(getattr(deal, "executionTimestamp", None)) if hasattr(self.client, "_ms_datetime") else getattr(deal, "executionTimestamp", None),
                "create_time": self.client._ms_datetime(getattr(deal, "createTimestamp", None)) if hasattr(self.client, "_ms_datetime") else getattr(deal, "createTimestamp", None),
                "updated_at": self.client._ms_datetime(getattr(deal, "utcLastUpdateTimestamp", None)) if hasattr(self.client, "_ms_datetime") else getattr(deal, "utcLastUpdateTimestamp", None),
                "label": getattr(deal, "label", None),
                "comment": getattr(deal, "comment", None),
                "close_position_detail": {
                    "entry_price": getattr(close_detail, "entryPrice", None),
                    "gross_profit": gross,
                    "swap": swap,
                    "commission": commission,
                    "pnl_conversion_fee": pnl_fee,
                    "closed_volume": self.client._scale_volume(getattr(close_detail, "closedVolume", None)) if close_detail is not None and hasattr(self.client, "_scale_volume") else (getattr(close_detail, "closedVolume", None) if close_detail is not None else None),
                    "balance": self.client._scale_money(getattr(close_detail, "balance", None), money_digits) if close_detail is not None and hasattr(self.client, "_scale_money") else (getattr(close_detail, "balance", None) if close_detail is not None else None),
                } if close_detail is not None else None,
                "external_reference": getattr(deal, "label", None),
            })
        return result

    def _historical_deals(
        self,
        *,
        period_start: datetime,
        period_end: datetime,
    ) -> list[dict[str, Any]]:
        request_type = getattr(self.client, "ProtoOADealListReq", None)
        send = getattr(self.client, "_send", None)
        selected = getattr(self.client, "_selected_account", None) or {}
        if request_type is None or not callable(send) or not selected:
            # Legacy fallback is safe only when the transport itself supports a
            # bounded historical method; the current official facade exposes
            # ProtoOADealListReq, so this should normally never execute.
            raise ReportingAcquisitionError(
                "cTrader reporting transport does not expose bounded deal history."
            )

        results: list[dict[str, Any]] = []
        cursor = period_start
        while cursor < period_end:
            window_end = min(
                period_end,
                cursor + timedelta(days=self.HISTORY_WINDOW_DAYS),
            )
            request = request_type()
            request.ctidTraderAccountId = int(selected["account_id"])
            request.fromTimestamp = int(cursor.timestamp() * 1000)
            request.toTimestamp = int(window_end.timestamp() * 1000)
            request.maxRows = 1000

            self.logger.info(
                "cTrader reporting deal window | start=%s | end=%s",
                cursor.isoformat(),
                window_end.isoformat(),
            )
            try:
                response = send(request)
            except Exception as exc:
                raise ReportingAcquisitionError(
                    f"cTrader deal history acquisition failed: {exc}"
                ) from exc

            rows = self._build_deal_rows_from_response(response)
            results.extend(rows)
            if bool(getattr(response, "hasMore", False)):
                raise ReportingAcquisitionError(
                    "cTrader deal history window exceeded the provider response limit. "
                    "Reduce the report period and synchronize again."
                )
            cursor = window_end
        return results

    def _historical_orders(
        self,
        *,
        period_start: datetime,
        period_end: datetime,
    ) -> list[dict[str, Any]]:
        request_type = getattr(self.client, "ProtoOAOrderListReq", None)
        send = getattr(self.client, "_send", None)
        selected = getattr(self.client, "_selected_account", None) or {}
        if request_type is None or not callable(send) or not selected:
            raise ReportingAcquisitionError(
                "cTrader reporting transport does not expose bounded order history."
            )

        results: list[dict[str, Any]] = []
        cursor = period_start
        while cursor < period_end:
            window_end = min(period_end, cursor + timedelta(days=self.HISTORY_WINDOW_DAYS))
            request = request_type()
            request.ctidTraderAccountId = int(selected["account_id"])
            request.fromTimestamp = int(cursor.timestamp() * 1000)
            request.toTimestamp = int(window_end.timestamp() * 1000)
            self.logger.info(
                "cTrader reporting order window | start=%s | end=%s",
                cursor.isoformat(),
                window_end.isoformat(),
            )
            try:
                response = send(request)
            except Exception as exc:
                raise ReportingAcquisitionError(f"cTrader order history acquisition failed: {exc}") from exc

            for order in getattr(response, "order", []):
                trade_data = getattr(order, "tradeData", None)
                initial_volume = self.client._scale_volume(getattr(trade_data, "volume", None)) if hasattr(self.client, "_scale_volume") else getattr(trade_data, "volume", None)
                executed_volume = self.client._scale_volume(getattr(order, "executedVolume", None)) if hasattr(self.client, "_scale_volume") else getattr(order, "executedVolume", None)
                results.append({
                    "order_id": getattr(order, "orderId", None),
                    "client_order_id": getattr(order, "clientOrderId", None),
                    "position_id": getattr(order, "positionId", None),
                    "order_type": self._order_type_name(getattr(order, "orderType", None)),
                    "order_type_code": getattr(order, "orderType", None),
                    "order_status": self._order_status_name(getattr(order, "orderStatus", None)),
                    "order_status_code": getattr(order, "orderStatus", None),
                    "side": self._trade_side_name(getattr(trade_data, "tradeSide", None)),
                    "side_code": getattr(trade_data, "tradeSide", None),
                    "time_in_force": self._time_in_force_name(getattr(order, "timeInForce", None)),
                    "time_in_force_code": getattr(order, "timeInForce", None),
                    "symbol": self.client._symbol_name(getattr(trade_data, "symbolId", None)) if hasattr(self.client, "_symbol_name") else None,
                    "symbol_id": getattr(trade_data, "symbolId", None),
                    "quantity": initial_volume,
                    "filled_quantity": executed_volume,
                    "remaining_quantity": (initial_volume - executed_volume) if initial_volume is not None and executed_volume is not None else None,
                    "volume_initial": initial_volume,
                    "volume_executed": executed_volume,
                    "average_fill_price": getattr(order, "executionPrice", None),
                    "execution_price": getattr(order, "executionPrice", None),
                    "limit_price": getattr(order, "limitPrice", None),
                    "stop_price": getattr(order, "stopPrice", None),
                    "stop_loss": getattr(order, "stopLoss", None),
                    "take_profit": getattr(order, "takeProfit", None),
                    "relative_stop_loss": getattr(order, "relativeStopLoss", None),
                    "relative_take_profit": getattr(order, "relativeTakeProfit", None),
                    "base_slippage_price": getattr(order, "baseSlippagePrice", None),
                    "slippage_in_points": getattr(order, "slippageInPoints", None),
                    "closing_order": getattr(order, "closingOrder", None),
                    "is_stop_out": getattr(order, "isStopOut", None),
                    "trailing_stop_loss": getattr(order, "trailingStopLoss", None),
                    "stop_trigger_method": getattr(order, "stopTriggerMethod", None),
                    "expiration_timestamp": self.client._ms_datetime(getattr(order, "expirationTimestamp", None)) if hasattr(self.client, "_ms_datetime") else getattr(order, "expirationTimestamp", None),
                    "created_at": self.client._ms_datetime(getattr(trade_data, "openTimestamp", None)) if hasattr(self.client, "_ms_datetime") else getattr(trade_data, "openTimestamp", None),
                    "updated_at": self.client._ms_datetime(getattr(order, "utcLastUpdateTimestamp", None)) if hasattr(self.client, "_ms_datetime") else getattr(order, "utcLastUpdateTimestamp", None),
                    "time": self.client._ms_datetime(getattr(trade_data, "openTimestamp", None)) if hasattr(self.client, "_ms_datetime") else getattr(trade_data, "openTimestamp", None),
                    "time_done": self.client._ms_datetime(getattr(order, "utcLastUpdateTimestamp", None)) if hasattr(self.client, "_ms_datetime") else getattr(order, "utcLastUpdateTimestamp", None),
                    "label": getattr(trade_data, "label", None),
                    "comment": getattr(trade_data, "comment", None),
                    "measurement_units": getattr(trade_data, "measurementUnits", None),
                })

            if bool(getattr(response, "hasMore", False)):
                raise ReportingAcquisitionError(
                    "cTrader order history window exceeded the provider response limit. Reduce the report period and synchronize again."
                )
            cursor = window_end
        return results

    def _cash_flows(self, *, period_start: datetime | None, period_end: datetime | None) -> list[dict[str, Any]]:
        try:
            from ctrader_open_api.messages.OpenApiMessages_pb2 import ProtoOACashFlowHistoryListReq
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise ReportingAcquisitionError(
                "The installed cTrader Open API package does not expose cash-flow history messages."
            ) from exc

        send = getattr(self.client, "_send", None)
        selected = getattr(self.client, "_selected_account", None) or {}
        if not callable(send) or not selected:
            return []

        if period_start is None or period_end is None:
            raise ReportingAcquisitionError(
                "cTrader cash-flow acquisition requires a bounded reporting period."
            )
        start = period_start
        end = period_end
        if end < start:
            raise ReportingAcquisitionError("cTrader report period_end cannot be earlier than period_start.")

        # cTrader constrains a cash-flow query to one week, so walk the range
        # in <= 7-day windows and preserve provider-native event timestamps.
        results: list[dict[str, Any]] = []
        cursor = start
        while cursor <= end:
            window_end = min(end, cursor + timedelta(days=7))
            request = ProtoOACashFlowHistoryListReq()
            request.ctidTraderAccountId = int(selected["account_id"])
            request.fromTimestamp = int(cursor.timestamp() * 1000)
            request.toTimestamp = int(window_end.timestamp() * 1000)
            self.logger.info(
                "cTrader reporting cash-flow window | start=%s | end=%s",
                cursor.isoformat(),
                window_end.isoformat(),
            )
            try:
                response = send(request)
            except Exception as exc:
                raise ReportingAcquisitionError(f"cTrader cash-flow history acquisition failed: {exc}") from exc

            for item in getattr(response, "depositWithdraw", []):
                money_digits = getattr(item, "moneyDigits", 0)
                delta = getattr(item, "delta", None)
                balance = getattr(item, "balance", None)
                scale = 10 ** int(money_digits or 0)
                results.append({
                    "operation_type": getattr(item, "operationType", None),
                    "balance_history_id": getattr(item, "balanceHistoryId", None),
                    "delta": (delta / scale) if isinstance(delta, (int, float)) and scale else delta,
                    "balance_after": (balance / scale) if isinstance(balance, (int, float)) and scale else balance,
                    "change_balance_timestamp": self.client._ms_datetime(
                        getattr(item, "changeBalanceTimestamp", None)
                    ) if hasattr(self.client, "_ms_datetime") else getattr(item, "changeBalanceTimestamp", None),
                    "external_note": getattr(item, "externalNote", None),
                    "equity_after": (
                        getattr(item, "equity", None) / scale
                        if isinstance(getattr(item, "equity", None), (int, float)) and scale
                        else getattr(item, "equity", None)
                    ),
                    "money_digits": money_digits,
                })

            if window_end >= end:
                break
            cursor = window_end
        return results
