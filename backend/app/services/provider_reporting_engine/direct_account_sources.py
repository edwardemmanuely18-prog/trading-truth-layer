from __future__ import annotations

from datetime import date, datetime
from enum import Enum
import json
from pathlib import PurePath
from typing import Any

from .exceptions import ReportingAcquisitionError
from .models import AcquisitionMethod, ReportArtifact, ReportRequest


def json_safe(value: Any) -> Any:
    """Convert native provider objects into deterministic JSON-safe data."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, PurePath):
        return str(value)
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(v) for v in value]
    if hasattr(value, "_asdict"):
        return json_safe(value._asdict())
    if hasattr(value, "__dict__"):
        return json_safe(vars(value))
    return str(value)


def report_artifact_from_payload(
    *,
    request: ReportRequest,
    payload: Any,
    source_kind: str,
    source_authority: str,
    provider_account_id: str | None = None,
    endpoint: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> ReportArtifact:
    serialized_payload = json_safe(payload)
    body = {
        "schema": "ttl.provider_reporting.direct_account_report.v1",
        "provider_id": request.provider_id,
        "report_id": request.report_id,
        "connection_id": request.connection_id,
        "source_kind": source_kind,
        "source_authority": source_authority,
        "requested_at": request.requested_at.isoformat(),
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
        "endpoint": endpoint,
    }

    # A provider adapter may intentionally return a pre-typed row list.  Keep
    # those rows under the parser's standard top-level ``rows`` contract so the
    # shared JSON parser can preserve explicit evidence_type values without
    # routing the payload through the generic structured-runtime expander.
    if isinstance(serialized_payload, list):
        body["rows"] = serialized_payload
    else:
        body["payload"] = serialized_payload

    content = (
        json.dumps(
            body,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    )

    return ReportArtifact.new(
        request=request,
        mime_type="application/json",
        filename=(
            f"{request.provider_id}_{request.report_id}_"
            f"{request.requested_at.strftime('%Y%m%dT%H%M%SZ')}.json"
        ),
        content=content,
        user_mediated=False,
        metadata={
            "source_kind": source_kind,
            "source_authority": source_authority,
            "direct_from_authenticated_account": True,
            "provider_account_id": provider_account_id,
            "endpoint": endpoint,
            **(metadata or {}),
        },
    )



def report_artifact_from_bytes(
    *,
    request: ReportRequest,
    content: bytes,
    filename: str,
    mime_type: str,
    source_kind: str,
    source_authority: str,
    provider_account_id: str | None = None,
    endpoint: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> ReportArtifact:
    return ReportArtifact.new(
        provider_id=request.provider_id,
        report_id=request.report_id,
        connection_id=request.connection_id,
        acquisition_method=request.acquisition_method,
        mime_type=mime_type,
        filename=filename,
        content=content,
        user_mediated=False,
        metadata={
            "source_kind": source_kind,
            "source_authority": source_authority,
            "direct_from_authenticated_account": True,
            "provider_account_id": provider_account_id,
            "endpoint": endpoint,
            **(metadata or {}),
        },
    )

def extract_account_id(connection: Any, request: ReportRequest) -> str | None:
    if request.account_id:
        return str(request.account_id)

    configuration = getattr(connection, "configuration", {}) or {}
    credentials = (
        configuration.get("credentials", {})
        if isinstance(configuration, dict)
        else {}
    )

    for key in (
        "account_id",
        "account",
        "login",
        "account_number",
        "user",
    ):
        value = credentials.get(key)
        if value not in (None, ""):
            return str(value)

    return None


def _require_desktop_fields(provider: str, connection: Any) -> None:
    """Validate the minimum existing ProviderConnection fields for runtime acquisition.

    Reporting does not create or collect credentials. It only consumes the
    credential/configuration material already owned by the canonical ProviderConnection.
    """
    configuration = getattr(connection, "configuration", {}) or {}
    credentials = (
        configuration.get("credentials", {})
        if isinstance(configuration, dict)
        else {}
    )
    provider_key = provider.strip().lower()

    rules = {
        "mt5": (
            ("account/login", ("account", "login", "account_number")),
            ("password", ("password",)),
            ("server", ("server",)),
            ("terminal_path/path", ("terminal_path", "path")),
        ),
        "metatrader 5": (
            ("account/login", ("account", "login", "account_number")),
            ("password", ("password",)),
            ("server", ("server",)),
            ("terminal_path/path", ("terminal_path", "path")),
        ),
        "mt4": (
            ("account/login", ("account", "login", "account_number")),
            ("password", ("password",)),
            ("server", ("server",)),
            ("terminal_path/path", ("terminal_path", "path")),
        ),
        "metatrader 4": (
            ("account/login", ("account", "login", "account_number")),
            ("password", ("password",)),
            ("server", ("server",)),
            ("terminal_path/path", ("terminal_path", "path")),
        ),
        "motivewave": (
            ("endpoint", ("endpoint",)),
            ("pairing_token", ("pairing_token",)),
            ("account_id/account_number", ("account_id", "account_number", "account")),
        ),
        # NinjaTrader is different from MT4/MT5/Sierra here: the canonical
        # ProviderConnection can intentionally omit both the local bridge URL
        # and account ID.  The native bridge has a governed localhost default
        # and resolves the connected provider account after authentication.
        # Requiring those two values here incorrectly blocks reporting before
        # the existing NinjaTrader bridge is ever contacted.
        "ninjatrader": (),
        "ninja trader": (),
        "sierra chart": (
            ("dtc_host/host", ("dtc_host", "host")),
            ("account_id", ("account_id",)),
            ("dtc_port/port", ("dtc_port", "port")),
        ),
        "sierrachart": (
            ("dtc_host/host", ("dtc_host", "host")),
            ("account_id", ("account_id",)),
            ("dtc_port/port", ("dtc_port", "port")),
        ),
    }

    required = rules.get(provider_key)
    if not required:
        return

    missing = [
        label
        for label, candidates in required
        if not any(credentials.get(key) not in (None, "") for key in candidates)
    ]

    if missing:
        raise ReportingAcquisitionError(
            f"{provider} authenticated account acquisition cannot start: "
            f"existing Provider Connection is missing {', '.join(missing)}."
        )


def instantiate_desktop_adapter(
    provider: str,
    connection: Any,
):
    """
    Instantiate an already-existing TTL desktop adapter using the canonical
    ProviderConnection configuration. The reporting engine does not create a
    parallel credential/configuration model.
    """
    configuration = getattr(connection, "configuration", {}) or {}
    credentials = (
        configuration.get("credentials", {})
        if isinstance(configuration, dict)
        else {}
    )
    provider_key = provider.strip().lower()

    _require_desktop_fields(provider, connection)

    try:
        if provider_key in {"mt5", "metatrader 5"}:
            from app.services.evidence_acquisition.desktop_trading_engine.adapters.mt5_adapter import (
                MT5Adapter,
            )
            account = (
                credentials.get("account")
                or credentials.get("login")
                or credentials.get("account_number")
            )
            return MT5Adapter(
                login=int(account) if account not in (None, "") else None,
                password=credentials.get("password"),
                server=credentials.get("server"),
                path=(
                    credentials.get("terminal_path")
                    or credentials.get("path")
                ),
            )

        if provider_key in {"mt4", "metatrader 4"}:
            from app.services.evidence_acquisition.desktop_trading_engine.adapters.mt4_adapter import (
                MT4Adapter,
            )
            account = (
                credentials.get("account")
                or credentials.get("login")
                or credentials.get("account_number")
            )
            return MT4Adapter(
                login=account,
                password=credentials.get("password"),
                server=credentials.get("server"),
                path=(
                    credentials.get("terminal_path")
                    or credentials.get("path")
                ),
            )

        if provider_key in {"motivewave"}:
            from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.motivewave_bridge import (
                MotiveWaveBridge,
            )
            from app.services.evidence_acquisition.desktop_trading_engine.adapters.motivewave_adapter import (
                MotiveWaveAdapter,
            )
            bridge = MotiveWaveBridge(
                endpoint=credentials.get("endpoint"),
                environment=credentials.get("environment", "development"),
                pairing_token=credentials.get("pairing_token"),
                timeout=float(credentials.get("timeout", 15)),
                account_id=extract_account_id(connection, ReportRequest(
                    connection_id=connection.id,
                    provider_id=provider,
                    report_id="",
                )),
                account_name=credentials.get("account_name"),
                account_environment=credentials.get(
                    "account_environment", "development"
                ),
            )
            return MotiveWaveAdapter(bridge)

        if provider_key in {"ninjatrader", "ninja trader"}:
            from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.ninjatrader_bridge import (
                NinjaTraderBridge,
            )
            from app.services.evidence_acquisition.desktop_trading_engine.adapters.ninjatrader_adapter import (
                NinjaTraderAdapter,
            )
            bridge = NinjaTraderBridge(
                base_url=credentials.get(
                    "bridge_url",
                    credentials.get(
                        "base_url",
                        "http://127.0.0.1:17843",
                    ),
                ),
                timeout=float(credentials.get("timeout", 10)),
                api_key=credentials.get("api_key"),
                account_id=credentials.get("account_id"),
                account_name=credentials.get("account_name"),
            )
            return NinjaTraderAdapter(
                bridge=bridge,
                connection_environment=credentials.get(
                    "environment"
                ),
            )

        if provider_key in {"sierra chart", "sierrachart"}:
            from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.sierrachart_bridge import (
                SierraChartBridge,
            )
            from app.services.evidence_acquisition.desktop_trading_engine.adapters.sierrachart_adapter import (
                SierraChartAdapter,
            )
            bridge = SierraChartBridge(
                host=credentials.get("dtc_host", credentials.get("host", "127.0.0.1")),
                port=int(credentials.get("dtc_port", credentials.get("port", 11099))),
                username=credentials.get("username", ""),
                password=credentials.get("password", ""),
                account_id=credentials.get("account_id"),
                account_name=credentials.get("account_name"),
                timeout=float(credentials.get("timeout", 10)),
                heartbeat_interval=int(credentials.get("heartbeat_interval", 20)),
            )
            return SierraChartAdapter(
                bridge=bridge,
                connection_environment=credentials.get(
                    "environment"
                ),
            )

        if provider_key in {"ctrader", "c trader"}:
            from app.services.evidence_acquisition.desktop_trading_engine.adapters.ctrader_adapter import (
                _CTraderOpenApiClient,
                CTraderAdapter,
            )
            client = _CTraderOpenApiClient(
                client_id=str(
                    credentials.get("client_id")
                    or credentials.get("app_client_id")
                    or ""
                ),
                client_secret=str(
                    credentials.get("client_secret")
                    or credentials.get("app_client_secret")
                    or ""
                ),
                access_token=str(
                    credentials.get("access_token")
                    or credentials.get("token")
                    or ""
                ),
                account_id=(
                    str(
                        credentials.get("account_id")
                        or credentials.get("ctid_trader_account_id")
                    )
                    if (
                        credentials.get("account_id")
                        or credentials.get("ctid_trader_account_id")
                    )
                    else None
                ),
                environment=credentials.get("environment", "live"),
                timeout=float(credentials.get("timeout", 20)),
            )
            return CTraderAdapter(
                client=client,
                client_id=credentials.get("client_id"),
                client_secret=credentials.get("client_secret"),
                access_token=credentials.get("access_token"),
                account_id=credentials.get("account_id"),
                environment=credentials.get("environment", "live"),
            )

    except Exception as exc:
        raise ReportingAcquisitionError(
            f"Unable to construct existing {provider} adapter: {exc}"
        ) from exc

    raise ReportingAcquisitionError(
        f"No direct desktop adapter source is registered for '{provider}'."
    )


def acquire_existing_desktop_adapter(
    *,
    provider: str,
    connection: Any,
):
    """
    Acquire native evidence through an existing desktop adapter.

    The function deliberately reports the acquisition stage so the API does
    not collapse terminal initialization, authentication, and native data
    acquisition into an opaque HTTP 502.
    """
    adapter = instantiate_desktop_adapter(provider, connection)
    account_id = extract_account_id(
        connection,
        ReportRequest(
            connection_id=getattr(connection, "id", ""),
            provider_id=provider,
            report_id="runtime",
        ),
    )

    connected = False
    try:
        try:
            adapter.connect()
            connected = True
        except Exception as exc:
            raise ReportingAcquisitionError(
                f"{provider} authenticated account acquisition failed during "
                f"terminal initialization/authentication for account "
                f"{account_id or 'unknown'}: {exc}"
            ) from exc

        try:
            payload = adapter.acquire()
        except Exception as exc:
            raise ReportingAcquisitionError(
                f"{provider} authenticated account acquisition failed during "
                f"native data acquisition for account "
                f"{account_id or 'unknown'}: {exc}"
            ) from exc

        if payload is None:
            raise ReportingAcquisitionError(
                f"{provider} authenticated account acquisition returned no "
                f"payload for account {account_id or 'unknown'}."
            )

        return adapter, payload
    finally:
        if connected:
            try:
                adapter.disconnect()
            except Exception:
                pass
