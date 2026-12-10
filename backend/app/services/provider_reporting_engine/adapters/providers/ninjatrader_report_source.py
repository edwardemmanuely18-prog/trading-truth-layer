"""NinjaTrader authenticated reporting source for Trading Truth Layer.

This module is deliberately scoped to the Provider Reporting Engine boundary.
It reuses the existing authenticated NinjaTrader desktop bridge instead of
creating a second credential path or bypassing the canonical ProviderConnection.

The authenticated NinjaTrader desktop bridge exposes provider-native account,
financial, order, execution, position, history, activity and native Trade objects.
This source captures those synchronized surfaces as an immutable JSON reporting
artifact. Provider Reporting does not expose a manual-upload acquisition path.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

from ...direct_account_sources import (
    extract_account_id,
    report_artifact_from_payload,
)
from ...exceptions import ReportingAcquisitionError
from ...models import AcquisitionMethod, ReportArtifact, ReportDefinition, ReportRequest


@dataclass(frozen=True, slots=True)
class NinjaTraderReportSourceConfig:
    """Runtime controls for the authenticated NinjaTrader report source."""

    include_activity: bool = True
    include_positions: bool = True
    include_history: bool = True


class NinjaTraderReportSource:
    """Acquire provider-native NinjaTrader account/reporting data from the bridge."""

    RUNTIME_REPORTS = {
        "ninjatrader_account_summary",
        "ninjatrader_executions",
        "ninjatrader_orders",
        "ninjatrader_trades",
        "ninjatrader_analysis",
        "ninjatrader_graph",
    }

    def __init__(
        self,
        bridge: Any,
        *,
        config: NinjaTraderReportSourceConfig | None = None,
    ) -> None:
        if bridge is None:
            raise ValueError("A NinjaTrader bridge instance is required.")
        self.bridge = bridge
        self.config = config or NinjaTraderReportSourceConfig()

    def acquire(
        self,
        *,
        request: ReportRequest,
        connection: Any,
        report: ReportDefinition,
    ) -> ReportArtifact:
        if request.acquisition_method is not AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME:
            raise ReportingAcquisitionError(
                "NinjaTrader native report acquisition requires "
                "AUTHENTICATED_ACCOUNT_RUNTIME."
            )

        if request.report_id not in self.RUNTIME_REPORTS:
            raise ReportingAcquisitionError(
                f"NinjaTrader report '{request.report_id}' is not available "
                "through the currently exposed authenticated bridge surface. "
                "The synchronized reporting catalog exposes only bridge-backed report surfaces."
            )

        try:
            account = self.bridge.account()
            accounts = self.bridge.accounts()
        except Exception as exc:
            raise ReportingAcquisitionError(
                f"Unable to resolve the authenticated NinjaTrader account surface: {exc}"
            ) from exc

        requested_account_id = extract_account_id(connection, request)
        actual_account_id = None
        if isinstance(account, dict):
            actual_account_id = self._first_non_empty(
                account.get("account_id"),
                account.get("account_number"),
                account.get("login"),
                account.get("id"),
            )

        if requested_account_id and actual_account_id:
            if str(requested_account_id) != str(actual_account_id):
                raise ReportingAcquisitionError(
                    "NinjaTrader authenticated reporting resolved account "
                    f"'{actual_account_id}' but the canonical ProviderConnection "
                    f"requested account '{requested_account_id}'."
                )

        provider_account_id = requested_account_id or actual_account_id

        if not provider_account_id:
            raise ReportingAcquisitionError(
                "NinjaTrader authenticated reporting could not resolve the intended account."
            )

        payload = self._build_payload(
            request=request,
            report=report,
            account=account,
            accounts=accounts,
            connection=connection,
        )

        return report_artifact_from_payload(
            request=request,
            payload=payload,
            source_kind="AUTHENTICATED_NINJATRADER_DESKTOP_BRIDGE",
            source_authority="PROVIDER_PLATFORM_ACCOUNT_DATA",
            provider_account_id=(str(provider_account_id) if provider_account_id else None),
            endpoint=getattr(self.bridge, "base_url", None),
            metadata={
                "adapter_provider": "ninjatrader",
                "provider_name": "NinjaTrader",
                "provider_platform": "ninjatrader",
                "report_source": "NINJATRADER_NATIVE_DESKTOP_BRIDGE",
                "source": "NINJATRADER_NATIVE_DESKTOP_BRIDGE",
                "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
                "source_authority": (
                    "PROVIDER_PLATFORM_TRADE_PERFORMANCE"
                    if request.report_id in {"ninjatrader_trades", "ninjatrader_analysis", "ninjatrader_graph"}
                    else "PROVIDER_PLATFORM_ACCOUNT_DATA"
                ),
                "evidence_class": (
                    "PROVIDER_SOURCE"
                    if request.report_id in {
                        "ninjatrader_account_summary",
                        "ninjatrader_executions",
                        "ninjatrader_orders",
                        "ninjatrader_trades",
                    }
                    else "PROVIDER_DERIVED"
                ),
                "report_is_provider_generated_document": False,
                "provider_generated_artifact": False,
                "direct_from_authenticated_account": True,
                "user_mediated": False,
                "native_trade_performance_export": request.report_id in {"ninjatrader_trades", "ninjatrader_analysis", "ninjatrader_graph"},
                "trade_performance_surface": request.report_id in {
                    "ninjatrader_trades",
                    "ninjatrader_analysis",
                    "ninjatrader_graph",
                },
                "performance_calculation_authority": (
                    "NINJATRADER_CBI_TRADE_COLLECTION"
                    if request.report_id in {"ninjatrader_trades", "ninjatrader_analysis", "ninjatrader_graph"}
                    else None
                ),
                "environment": self._connection_environment(connection),
                "account_environment": self._connection_environment(connection),
                "account_state": self._connection_environment(connection),
                "account_currency": (
                    account.get("currency") if isinstance(account, dict) else None
                ),
                "currency": (
                    account.get("currency") if isinstance(account, dict) else None
                ),
                "native_margin_fields": (
                    [
                        "InitialMargin",
                        "IntradayMargin",
                        "MaintenanceMargin",
                        "PositionMargin",
                        "ExcessInitialMargin",
                        "ExcessMaintenanceMargin",
                        "BuyingPower",
                    ]
                    if request.report_id == "ninjatrader_account_summary"
                    else []
                ),
                "broker": (
                    account.get("provider") if isinstance(account, dict) else None
                ),
                "user_id": (
                    account.get("primary_user") if isinstance(account, dict) else None
                ),
                # Preserve the provider's observation time at the artifact boundary
                # so BALANCE/EQUITY records do not fall back to registration time.
                "observation_timestamp": payload.get("observation_timestamp"),
                "requested_report_id": request.report_id,
                "requested_period_start": (
                    request.period_start.isoformat() if request.period_start else None
                ),
                "requested_period_end": (
                    request.period_end.isoformat() if request.period_end else None
                ),
            },
        )

    def _build_payload(
        self,
        *,
        request: ReportRequest,
        report: ReportDefinition,
        account: Any,
        accounts: Any,
        connection: Any,
    ) -> dict[str, Any]:
        """Collect only the native surfaces needed by the requested report."""
        payload: dict[str, Any] = {
            "connector_name": "NinjaTrader",
            "connector_version": self._provider_version(),
            "schema_version": "ttl.ninjatrader.authenticated_report.v1",
            "report_id": request.report_id,
            "report_name": report.display_name,
            "requested_at": request.requested_at.isoformat(),
            "period_start": (
                request.period_start.isoformat() if request.period_start else None
            ),
            "period_end": (
                request.period_end.isoformat() if request.period_end else None
            ),
            "account": account,
            "account_inventory": accounts or [],
            "connection_context": {
                "source": "canonical_provider_connection",
                "acquisition_surface": "NinjaTrader native desktop bridge",
                "environment": self._connection_environment(connection),
                "account_id": self._first_non_empty(
                    request.account_id,
                    account.get("account_id") if isinstance(account, dict) else None,
                ),
            },
        }

        if request.report_id == "ninjatrader_account_summary":
            payload["terminal"] = self._safe_call("terminal", default={})
            payload["user"] = self._safe_call("user", default=None)
            payload["broker"] = self._safe_call("broker", default=None)
            payload["server"] = self._safe_call("server", default=None)
            payload["financial"] = self._safe_call("financial", default=None)

            # The native /snapshot endpoint contains the provider observation
            # timestamp. Preserve it as observation metadata rather than using
            # TTL synchronization time.
            snapshot = self._safe_call("snapshot", default=[])
            payload["snapshot"] = snapshot
            payload["observation_timestamp"] = self._snapshot_timestamp(
                snapshot,
                provider_account_id=(
                    account.get("account_id") if isinstance(account, dict) else None
                ),
            )
            return payload

        include_history = bool((request.parameters or {}).get("include_history", False))

        if request.report_id == "ninjatrader_orders":
            payload["orders"] = self._safe_call("orders", default=[])
            if include_history and hasattr(self.bridge, "history"):
                payload["history"] = self._safe_call("history", default={})
            return payload

        if request.report_id == "ninjatrader_executions":
            payload["executions"] = self._safe_call("executions", default=[])
            if include_history and hasattr(self.bridge, "history"):
                payload["history"] = self._safe_call("history", default={})
            return payload

        if request.report_id == "ninjatrader_trades":
            trade_performance = self._safe_call("trade_performance", default={})
            if not isinstance(trade_performance, dict) or not trade_performance.get("supported"):
                raise ReportingAcquisitionError(
                    "NinjaTrader Trade Performance is not currently available for the authenticated account. "
                    "The native Trade Performance surface must be available; Provider Reporting will not "
                    "fabricate trades from incomplete Account.Executions data."
                )
            payload["trade_performance"] = trade_performance
            payload["trades"] = trade_performance.get("records", [])
            payload["trade_capture"] = self._safe_call("trade_capture_status", default={})
            payload["performance"] = self._safe_call("performance", default={})
            return payload

        if request.report_id == "ninjatrader_analysis":
            trade_performance = self._safe_call("trade_performance", default={})
            if not isinstance(trade_performance, dict) or not trade_performance.get("supported"):
                raise ReportingAcquisitionError(
                    "NinjaTrader native Trade Performance is not available; analysis cannot be synchronized safely."
                )
            payload["trade_performance"] = trade_performance
            payload["analysis"] = self._safe_call("analysis", default={})
            payload["trades"] = trade_performance.get("records", [])
            payload["trade_capture"] = self._safe_call("trade_capture_status", default={})
            payload["performance"] = self._safe_call("performance", default={})
            return payload

        if request.report_id == "ninjatrader_graph":
            trade_performance = self._safe_call("trade_performance", default={})
            if not isinstance(trade_performance, dict) or not trade_performance.get("supported"):
                raise ReportingAcquisitionError(
                    "NinjaTrader native Trade Performance is not available; graph cannot be synchronized safely."
                )
            payload["trade_performance"] = trade_performance
            payload["graph"] = self._safe_call("graph", default={})
            payload["trades"] = trade_performance.get("records", [])
            payload["trade_capture"] = self._safe_call("trade_capture_status", default={})
            payload["performance"] = self._safe_call("performance", default={})
            return payload

        # Guarded by RUNTIME_REPORTS, but keep the boundary defensive.
        raise ReportingAcquisitionError(
            f"Unsupported NinjaTrader runtime report: {request.report_id}"
        )

    @staticmethod
    def _snapshot_timestamp(snapshot: Any, *, provider_account_id: Any) -> str | None:
        if not isinstance(snapshot, list):
            return None
        target = str(provider_account_id) if provider_account_id not in (None, "") else None
        for item in snapshot:
            if not isinstance(item, dict):
                continue
            account = item.get("account") if isinstance(item.get("account"), dict) else {}
            account_id = account.get("account_id")
            if target is not None and str(account_id) != target:
                continue
            value = item.get("timestamp_utc") or item.get("timestamp")
            if value not in (None, ""):
                return str(value)
        return None

    def _provider_version(self) -> str | None:
        try:
            health = self.bridge.health()
        except Exception:
            health = {}
        if isinstance(health, Mapping):
            value = health.get("provider_version")
            return str(value) if value not in (None, "") else None
        return None

    def _safe_call(self, method_name: str, *, default: Any) -> Any:
        method = getattr(self.bridge, method_name, None)
        if not callable(method):
            return default
        try:
            return method()
        except Exception as exc:
            raise ReportingAcquisitionError(
                f"NinjaTrader bridge method '{method_name}' failed: {exc}"
            ) from exc

    @staticmethod
    def _connection_environment(connection: Any) -> str | None:
        """Resolve the canonical ProviderConnection environment.

        The connection environment is authoritative for TTL LIVE/DEMO state.
        It is never inferred from an account name and never replaced with
        NinjaTrader account-status values such as Connected.
        """
        value = getattr(connection, "environment", None)
        if value is None:
            return None
        raw = getattr(value, "value", value)
        text = str(raw).strip().lower()
        if not text:
            return None
        aliases = {
            "paper": "demo",
            "sandbox": "demo",
            "development": "demo",
            "simulator": "demo",
            "simulation": "demo",
            "live": "live",
            "demo": "demo",
        }
        return aliases.get(text, text)

    @staticmethod
    def _first_non_empty(*values: Any) -> str | None:
        for value in values:
            if value is None:
                continue
            text = str(value).strip()
            if text:
                return text
        return None


def acquire_ninjatrader_provider_report(
    *,
    request: ReportRequest,
    connection: Any,
    report: ReportDefinition,
) -> ReportArtifact:
    """Acquire a NinjaTrader authenticated runtime report using the existing bridge.

    The provider-reporting layer constructs the already-established NinjaTrader
    desktop adapter from the canonical ProviderConnection, keeps that bridge
    connected for the duration of the acquisition, and disconnects it in a
    finally block. This avoids creating a parallel credential store while also
    avoiding the lifecycle bug of using a bridge after the shared helper has
    already disconnected it.
    """
    from ...direct_account_sources import instantiate_desktop_adapter

    desktop_adapter = instantiate_desktop_adapter(
        provider="NinjaTrader",
        connection=connection,
    )

    connected = False
    try:
        try:
            desktop_adapter.connect()
            connected = True
        except Exception as exc:
            raise ReportingAcquisitionError(
                "NinjaTrader authenticated reporting failed during bridge "
                f"initialization/authentication: {exc}"
            ) from exc

        bridge = getattr(desktop_adapter, "bridge", None)
        if bridge is None:
            raise ReportingAcquisitionError(
                "The existing NinjaTrader desktop adapter did not expose its native bridge."
            )

        source = NinjaTraderReportSource(bridge)
        return source.acquire(
            request=request,
            connection=connection,
            report=report,
        )
    finally:
        if connected:
            try:
                desktop_adapter.disconnect()
            except Exception:
                pass


__all__ = [
    "NinjaTraderReportSource",
    "NinjaTraderReportSourceConfig",
    "acquire_ninjatrader_provider_report",
]
