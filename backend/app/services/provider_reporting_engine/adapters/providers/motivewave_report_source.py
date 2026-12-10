from __future__ import annotations

"""
Trading Truth Layer (TTL) — MotiveWave Provider Reporting Source.

This module owns MotiveWave reporting acquisition. It deliberately does not
call the Desktop Trading Engine adapter's acquire() method and does not perform
canonicalization, verification, or Evidence Registry persistence.

The source reuses the existing MotiveWave bridge transport/session mechanism.
The bridge is treated as a provider transport boundary; the reporting source
chooses which provider-native reporting surfaces to acquire and packages them
as an immutable ReportArtifact for the common reporting pipeline.
"""

from dataclasses import dataclass
from typing import Any, Mapping

from ...direct_account_sources import report_artifact_from_payload
from ...exceptions import ReportingAcquisitionError
from ...models import (
    AcquisitionMethod,
    ReportDefinition,
    ReportRequest,
)


@dataclass(frozen=True, slots=True)
class MotiveWaveReportSourceConfig:
    endpoint: str | None = None
    pairing_token: str | None = None
    account_id: str | None = None
    account_name: str | None = None
    environment: str = "development"
    timeout: float = 20.0


class MotiveWaveReportSource:
    """
    Provider Reporting acquisition source for MotiveWave.

    Supported runtime report surfaces:
      - motivewave_account_data
      - motivewave_trade_report

    The source never calls the Desktop adapter's normalized acquisition
    function. It communicates directly with the existing MotiveWave bridge
    transport and converts the provider-native responses into a reporting
    artifact.
    """

    PROVIDER_ID = "motivewave"
    PROVIDER_NAME = "MotiveWave"
    SOURCE_KIND = "AUTHENTICATED_MOTIVEWAVE_REPORTING_SOURCE"
    ACCOUNT_SOURCE_AUTHORITY = "PROVIDER_PLATFORM_ACCOUNT_DATA"
    TRADE_SOURCE_AUTHORITY = "PROVIDER_PLATFORM_TRADE_PERFORMANCE"
    SCHEMA_VERSION = "ttl.motivewave.authenticated_reporting.v1"

    def __init__(
        self,
        bridge: Any,
        *,
        config: MotiveWaveReportSourceConfig,
    ) -> None:
        if bridge is None:
            raise ValueError("A MotiveWave bridge instance is required.")

        self.bridge = bridge
        self.config = config

    @classmethod
    def from_connection(
        cls,
        connection: Any,
    ) -> "MotiveWaveReportSource":
        configuration = getattr(connection, "configuration", {}) or {}
        if not isinstance(configuration, Mapping):
            configuration = {}

        credentials = configuration.get("credentials", {})
        if not isinstance(credentials, Mapping):
            credentials = {}

        endpoint = _first_non_empty(
            credentials.get("endpoint"),
            credentials.get("bridge_url"),
            credentials.get("base_url"),
            configuration.get("endpoint"),
            configuration.get("bridge_url"),
            configuration.get("base_url"),
        )

        pairing_token = _first_non_empty(
            credentials.get("pairing_token"),
            credentials.get("token"),
            configuration.get("pairing_token"),
            configuration.get("token"),
        )

        account_id = _first_non_empty(
            credentials.get("account_id"),
            credentials.get("account_number"),
            credentials.get("account"),
            configuration.get("account_id"),
            configuration.get("account_number"),
        )

        account_name = _first_non_empty(
            credentials.get("account_name"),
            configuration.get("account_name"),
        )

        environment = _canonical_environment(
            getattr(
                connection,
                "environment",
                None,
            )
            or credentials.get("environment")
            or configuration.get("environment")
            or "development"
        )

        try:
            timeout = float(
                _first_non_empty(
                    credentials.get("timeout"),
                    configuration.get("timeout"),
                )
                or 20.0
            )
        except (TypeError, ValueError):
            timeout = 20.0

        if timeout <= 0:
            timeout = 20.0

        bridge = cls._build_bridge(
            endpoint=endpoint,
            pairing_token=pairing_token,
            account_id=account_id,
            account_name=account_name,
            environment=environment,
            timeout=timeout,
        )

        return cls(
            bridge,
            config=MotiveWaveReportSourceConfig(
                endpoint=endpoint,
                pairing_token=pairing_token,
                account_id=account_id,
                account_name=account_name,
                environment=environment,
                timeout=timeout,
            ),
        )

    @staticmethod
    def _build_bridge(
        *,
        endpoint: str | None,
        pairing_token: str | None,
        account_id: str | None,
        account_name: str | None,
        environment: str,
        timeout: float,
    ) -> Any:
        """
        Construct the existing MotiveWave bridge transport.

        The bridge is transport/session infrastructure already used by
        MotiveWave. No Desktop adapter acquisition path is invoked here.
        """
        try:
            from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.motivewave_bridge import (
                MotiveWaveBridge,
            )
        except Exception as exc:
            raise ReportingAcquisitionError(
                "MotiveWave reporting could not load the existing bridge "
                "transport."
            ) from exc

        try:
            return MotiveWaveBridge(
                endpoint=endpoint,
                environment=environment,
                pairing_token=pairing_token,
                timeout=timeout,
                account_id=account_id,
                account_name=account_name,
                account_environment=environment,
            )
        except TypeError:
            # Backward-compatible constructor fallback for an older installed
            # bridge that does not expose the account_name/account_environment
            # keyword arguments.
            try:
                return MotiveWaveBridge(
                    endpoint=endpoint,
                    environment=environment,
                    pairing_token=pairing_token,
                    timeout=timeout,
                    account_id=account_id,
                )
            except Exception as exc:
                raise ReportingAcquisitionError(
                    "Unable to initialize the MotiveWave bridge transport."
                ) from exc
        except Exception as exc:
            raise ReportingAcquisitionError(
                "Unable to initialize the MotiveWave bridge transport."
            ) from exc

    def acquire(
        self,
        *,
        request: ReportRequest,
        report: ReportDefinition,
    ):
        if request.acquisition_method is not AcquisitionMethod.AUTHENTICATED_ACCOUNT_RUNTIME:
            raise ReportingAcquisitionError(
                "MotiveWave runtime report source requires "
                "AUTHENTICATED_ACCOUNT_RUNTIME."
            )

        if request.report_id not in {
            "motivewave_account_data",
            "motivewave_trade_report",
        }:
            raise ReportingAcquisitionError(
                f"Unsupported MotiveWave runtime report: {request.report_id}"
            )

        connected_here = False

        try:
            if not self._is_connected():
                self.bridge.connect()
                connected_here = True

            if request.report_id == "motivewave_account_data":
                payload = self._collect_account_data(
                    request=request,
                )
                source_authority = self.ACCOUNT_SOURCE_AUTHORITY
                evidence_class = "PROVIDER_SOURCE"
                representation = (
                    "MOTIVEWAVE_NATIVE_ACCOUNT_ORDER_POSITION_EXECUTION_TRADE"
                )
            else:
                payload = self._collect_trade_report(
                    request=request,
                )
                source_authority = self.TRADE_SOURCE_AUTHORITY
                evidence_class = "PROVIDER_DERIVED"
                representation = (
                    "MOTIVEWAVE_NATIVE_TRADE_EXECUTION_SOURCE"
                )

            payload["reporting_source"] = {
                "provider": self.PROVIDER_NAME,
                "source_kind": self.SOURCE_KIND,
                "schema_version": self.SCHEMA_VERSION,
                "report_id": request.report_id,
                "report_definition": report.display_name,
                "representation": representation,
                "evidence_class": evidence_class,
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
                "parameters": dict(request.parameters or {}),
            }

            provider_account_id = (
                request.account_id
                or self.config.account_id
                or self._payload_account_id(payload.get("account"))
            )

            endpoint = getattr(
                self.bridge,
                "endpoint",
                None,
            )

            return report_artifact_from_payload(
                request=request,
                payload=payload,
                provider_account_id=provider_account_id,
                source_kind=self.SOURCE_KIND,
                source_authority=source_authority,
                endpoint=endpoint,
                metadata={
                    "adapter_provider": self.PROVIDER_ID,
                    "provider_name": self.PROVIDER_NAME,
                    "provider_platform": self.PROVIDER_ID,
                    "report_source": "MOTIVEWAVE_NATIVE_BRIDGE",
                    "report_representation": representation,
                    "provider_generated_artifact": False,
                    "direct_from_authenticated_account": True,
                    "provenance_level": "PROVIDER_NATIVE_AUTHENTICATED",
                    "source_authority": source_authority,
                    "evidence_class": evidence_class,
                    "account_id_source": (
                        "provider_native"
                        if self._payload_account_id(payload.get("account"))
                        else (
                            "request_or_connection_context"
                            if provider_account_id
                            else "unavailable"
                        )
                    ),
                },
            )

        except ReportingAcquisitionError:
            raise
        except Exception as exc:
            raise ReportingAcquisitionError(
                f"MotiveWave reporting acquisition failed: {exc}"
            ) from exc
        finally:
            if connected_here:
                try:
                    self.bridge.disconnect()
                except Exception:
                    # Do not turn a successfully acquired provider artifact
                    # into a failed report because cleanup failed.
                    pass

    def _collect_account_data(
        self,
        *,
        request: ReportRequest,
    ) -> dict[str, Any]:
        account = self._required_call("account")
        financial = self._required_call("financial")
        orders = self._required_call("orders")
        positions = self._required_call("positions")
        executions = self._required_call("executions")
        trades = self._required_call("trades")

        payload: dict[str, Any] = {
            "connector_name": self.PROVIDER_NAME,
            "connector_version": self._bridge_version(),
            "schema_version": self.SCHEMA_VERSION,
            "account": account,
            "financial": financial,
            "orders": _as_list_or_value(orders),
            "positions": _as_list_or_value(positions),
            "executions": _as_list_or_value(executions),
            "trades": _as_list_or_value(trades),
        }

        if _truthy_parameter(
            request.parameters,
            "include_history",
        ):
            payload["history"] = self._optional_call(
                "history",
                default=None,
            )

        if _truthy_parameter(
            request.parameters,
            "include_activity",
        ):
            payload["activity"] = self._optional_call(
                "activity",
                default=None,
            )

        payload["surface_coverage"] = [
            "account",
            "financial",
            "orders",
            "positions",
            "executions",
            "trades",
        ]

        return payload

    def _collect_trade_report(
        self,
        *,
        request: ReportRequest,
    ) -> dict[str, Any]:
        account = self._required_call("account")
        trades = self._required_call("trades")
        executions = self._required_call("executions")

        payload: dict[str, Any] = {
            "connector_name": self.PROVIDER_NAME,
            "connector_version": self._bridge_version(),
            "schema_version": self.SCHEMA_VERSION,
            "account": account,
            "trades": _as_list_or_value(trades),
            "executions": _as_list_or_value(executions),
            "trade_report_scope": {
                "account_id": (
                    self._payload_account_id(account)
                    or request.account_id
                    or self.config.account_id
                ),
                "instrument": (
                    request.parameters or {}
                ).get("instrument"),
                "start_time": (
                    request.period_start.isoformat()
                    if request.period_start
                    else None
                ),
                "end_time": (
                    request.period_end.isoformat()
                    if request.period_end
                    else None
                ),
                "provider_filter_applied": False,
                "filter_note": (
                    "Runtime bridge exposes native trade/execution collections; "
                    "TTL does not claim that the MotiveWave Trade Report UI "
                    "applied requested instrument/date filters unless the "
                    "provider bridge explicitly supports them."
                ),
            },
        }

        # The current public MotiveWave bridge does not expose the graphical
        # Trade Report metrics directly. Preserve that fact instead of deriving
        # undocumented metrics in the reporting adapter.
        payload["trade_report_sections"] = {
            "metrics": None,
            "reports": None,
            "periods": None,
            "trades": _as_list_or_value(trades),
            "executions": _as_list_or_value(executions),
        }

        return payload

    def _required_call(
        self,
        operation: str,
    ) -> Any:
        method = getattr(self.bridge, operation, None)
        if not callable(method):
            raise ReportingAcquisitionError(
                f"MotiveWave bridge does not expose required reporting "
                f"operation '{operation}'."
            )
        try:
            return method()
        except Exception as exc:
            raise ReportingAcquisitionError(
                f"MotiveWave bridge operation '{operation}' failed: {exc}"
            ) from exc

    def _optional_call(
        self,
        operation: str,
        *,
        default: Any,
    ) -> Any:
        method = getattr(self.bridge, operation, None)
        if not callable(method):
            return default
        try:
            return method()
        except Exception:
            return default

    def _is_connected(self) -> bool:
        method = getattr(self.bridge, "is_connected", None)
        if not callable(method):
            return False
        try:
            return bool(method())
        except Exception:
            return False

    def _bridge_version(self) -> str | None:
        value = getattr(self.bridge, "version", None)
        if callable(value):
            try:
                value = value()
            except Exception:
                value = None
        return str(value) if value not in (None, "") else None

    @staticmethod
    def _payload_account_id(
        account: Any,
    ) -> str | None:
        if not isinstance(account, Mapping):
            return None

        for key in (
            "account_id",
            "broker_account_id",
            "id",
            "account",
        ):
            value = account.get(key)
            if value not in (None, ""):
                return str(value)

        return None


def _first_non_empty(*values: Any) -> Any:
    for value in values:
        if value not in (None, ""):
            return value
    return None


def _canonical_environment(value: Any) -> str:
    raw = getattr(value, "value", value)
    text = str(raw or "development").strip().lower()

    if text in {
        "live",
        "production",
        "prod",
    }:
        return "production"

    return "development"


def _as_list_or_value(value: Any) -> Any:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return value


def _truthy_parameter(
    parameters: Mapping[str, Any] | None,
    key: str,
) -> bool:
    if not parameters:
        return False

    value = parameters.get(key)
    if isinstance(value, bool):
        return value

    if value is None:
        return False

    return str(value).strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
