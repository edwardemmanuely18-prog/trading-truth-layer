from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import Any

from ...exceptions import ReportingAcquisitionError, UnsupportedAcquisitionMethodError
from ...models import AcquisitionMethod, ReportDefinition, ReportRequest


REQUEST_PREFIX = "ttl_provider_report_request_"
RESPONSE_PREFIX = "ttl_provider_report_response_"
ERROR_PREFIX = "ttl_provider_report_error_"
DEFAULT_TIMEOUT_SECONDS = 60.0
POLL_INTERVAL_SECONDS = 0.25


def _common_files_root() -> Path:
    configured = os.getenv("TTL_MT4_COMMON_FILES_DIR", "").strip()
    if configured:
        root = Path(configured).expanduser().resolve()
    else:
        appdata = os.getenv("APPDATA", "").strip()
        if not appdata:
            raise ReportingAcquisitionError(
                "APPDATA is unavailable; set TTL_MT4_COMMON_FILES_DIR to the "
                "MetaTrader 4 Common\\Files directory."
            )
        root = Path(appdata) / "MetaQuotes" / "Terminal" / "Common" / "Files"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _canonical_reporting_environment(value: Any) -> str | None:
    """Normalize the canonical ProviderConnection environment.

    The canonical ProviderConnection is authoritative for live/demo state.
    The MT4 HTML report itself is not treated as a trustworthy per-record
    environment source.
    """
    if value is None:
        return None

    raw = getattr(value, "value", value)
    normalized = str(raw).strip().lower()
    if not normalized:
        return None

    aliases = {
        "live": "live",
        "production": "live",
        "prod": "live",
        "demo": "demo",
        "paper": "demo",
        "sandbox": "demo",
        "test": "demo",
        "testing": "demo",
        "simulation": "demo",
    }
    return aliases.get(normalized, normalized)


def acquire_mt4_provider_report(
    *,
    request: ReportRequest,
    connection: Any,
    report: ReportDefinition,
) -> dict[str, Any]:
    """Acquire a provider-controlled MT4 account-history report via an EA bridge.

    MT4 does not provide the MT5-style background Service runtime. The bridge is
    therefore an Expert Advisor using a timer and FILE_COMMON request/response
    files. The EA stays inside the authenticated terminal and reads only native
    account/history data. No broker credentials cross this boundary.
    """
    if request.acquisition_method is not AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT:
        raise UnsupportedAcquisitionMethodError(
            "MT4 report source requires AUTHENTICATED_PROVIDER_REPORT."
        )
    if not request.account_id:
        raise ReportingAcquisitionError(
            "Authenticated MT4 provider-report acquisition requires account_id."
        )

    root = _common_files_root()
    token = hashlib.sha256(
        f"{request.connection_id}|{request.report_id}|{time.time_ns()}".encode()
    ).hexdigest()[:24]

    request_name = f"{REQUEST_PREFIX}{token}.req"
    response_name = f"{RESPONSE_PREFIX}{token}.html"
    error_name = f"{ERROR_PREFIX}{token}.err"
    request_path = root / request_name
    response_path = root / response_name
    error_path = root / error_name

    parameters = request.parameters or {}

    configuration = getattr(connection, "configuration", {}) or {}
    bridge_configuration = (
        configuration.get("bridge", {})
        if isinstance(configuration, dict)
        else {}
    )
    pairing_token = (
        bridge_configuration.get("pairing_token")
        if isinstance(bridge_configuration, dict)
        else None
    )
    if not pairing_token:
        raise ReportingAcquisitionError(
            "The canonical MT4 Provider Connection has no active bridge pairing credential. "
            "Recreate or re-pair the MT4 connection before requesting Provider Reporting."
        )

    payload_lines = [
        "VERSION=1",
        f"REPORT_ID={request.report_id}",
        f"ACCOUNT_ID={request.account_id}",
        f"BRIDGE_TOKEN={pairing_token}",
        f"REQUEST_TOKEN={token}",
        f"OUTPUT_FILE={response_name}",
        f"PERIOD_START={request.period_start.isoformat() if request.period_start else ''}",
        f"PERIOD_END={request.period_end.isoformat() if request.period_end else ''}",
    ]
    request_payload = "\n".join(payload_lines) + "\n"

    environment = _canonical_reporting_environment(
        getattr(connection, "environment", None)
    )

    try:
        response_path.unlink(missing_ok=True)
        error_path.unlink(missing_ok=True)
        request_path.write_text(request_payload, encoding="ascii")
    except OSError as exc:
        raise ReportingAcquisitionError(
            f"Unable to submit MT4 reporting request: {exc}"
        ) from exc

    timeout = float(parameters.get("report_timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    deadline = time.monotonic() + max(1.0, timeout)

    try:
        while time.monotonic() < deadline:
            if error_path.is_file():
                error = error_path.read_text(
                    encoding="utf-8",
                    errors="replace",
                ).strip()
                raise ReportingAcquisitionError(
                    error or "MT4 reporting bridge returned an error."
                )

            if response_path.is_file():
                content = response_path.read_bytes()
                if not content:
                    raise ReportingAcquisitionError(
                        "MT4 reporting bridge returned an empty report artifact."
                    )

                metadata = {
                    "source_kind": "AUTHENTICATED_MT4_PROVIDER_REPORT_BRIDGE",
                    "source_authority": "PROVIDER_REPORT",
                    "provider_generated_artifact": True,
                    "direct_from_authenticated_account": True,
                    "user_mediated": False,
                    "report_bridge": "TTL_MT4_PROVIDER_REPORTING_BRIDGE_EA",
                    "request_token": token,
                    "report_id": request.report_id,
                }

                if environment is not None:
                    metadata.update(
                        {
                            "environment": environment,
                            "account_environment": environment,
                            "account_state": environment,
                        }
                    )

                return {
                    "content": content,
                    "filename": response_name,
                    "mime_type": "text/html",
                    "provider_account_id": request.account_id,
                    "metadata": metadata,
                }

            time.sleep(POLL_INTERVAL_SECONDS)
    finally:
        try:
            request_path.unlink(missing_ok=True)
        except OSError:
            pass

    raise ReportingAcquisitionError(
        "Timed out waiting for the authenticated MT4 provider-report bridge. "
        "Ensure TTLProviderReportingBridge is attached to the authenticated MT4 "
        "terminal and has access to the common files directory."
    )
