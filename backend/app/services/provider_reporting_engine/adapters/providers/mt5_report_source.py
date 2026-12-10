from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path
from typing import Any

from ...exceptions import ReportingAcquisitionError, UnsupportedAcquisitionMethodError
from ...models import AcquisitionMethod, ReportRequest, ReportDefinition


REQUEST_PREFIX = "ttl_provider_report_request_"
RESPONSE_PREFIX = "ttl_provider_report_response_"
DEFAULT_TIMEOUT_SECONDS = 60.0
POLL_INTERVAL_SECONDS = 0.25


def _common_files_root() -> Path:
    configured = os.getenv("TTL_MT5_COMMON_FILES_DIR", "").strip()
    if configured:
        root = Path(configured).expanduser().resolve()
    else:
        appdata = os.getenv("APPDATA", "").strip()
        if not appdata:
            raise ReportingAcquisitionError(
                "APPDATA is unavailable; set TTL_MT5_COMMON_FILES_DIR to the "
                "MetaTrader 5 Common\\Files directory."
            )
        root = Path(appdata) / "MetaQuotes" / "Terminal" / "Common" / "Files"
    root.mkdir(parents=True, exist_ok=True)
    return root


def acquire_mt5_provider_report(
    *,
    request: ReportRequest,
    connection: Any,
    report: ReportDefinition,
) -> dict[str, Any]:
    """Acquire an MT5 report through the authenticated terminal reporting service.

    The service runs inside the already-authenticated MT5 terminal and writes the
    provider-controlled report artifact into MT5 Common\\Files. Provider Reporting
    communicates only through a request/response file boundary; it never invokes
    the Desktop Trading Engine's account acquisition API.

    The generated artifact is a provider-controlled MT5 terminal report dataset.
    It must not be described as the built-in GUI export unless the service itself
    is configured to capture that native export.
    """
    if request.acquisition_method is not AcquisitionMethod.AUTHENTICATED_PROVIDER_REPORT:
        raise UnsupportedAcquisitionMethodError(
            "MT5 report source requires AUTHENTICATED_PROVIDER_REPORT."
        )

    if not request.account_id:
        raise ReportingAcquisitionError(
            "Authenticated MT5 provider-report acquisition requires provider_account_id/account_id "
            "so the request can be bound to the intended authenticated terminal account."
        )

    root = _common_files_root()
    token = hashlib.sha256(
        f"{request.connection_id}|{request.report_id}|{time.time_ns()}".encode()
    ).hexdigest()[:24]
    request_name = f"{REQUEST_PREFIX}{token}.req"
    response_name = f"{RESPONSE_PREFIX}{token}.html"
    request_path = root / request_name
    response_path = root / response_name

    parameters = request.parameters or {}
    request_payload = "\n".join(
        [
            "VERSION=1",
            f"REPORT_ID={request.report_id}",
            f"ACCOUNT_ID={request.account_id}",
            f"REQUEST_TOKEN={token}",
            f"OUTPUT_FILE={response_name}",
            f"PERIOD_START={request.period_start.isoformat() if request.period_start else ''}",
            f"PERIOD_END={request.period_end.isoformat() if request.period_end else ''}",
        ]
    ) + "\n"

    # Request boundary: the MT5 service reads only the authenticated terminal
    # state/history and controls the resulting artifact. No broker credentials are
    # copied into this request file.
    try:
        response_path.unlink(missing_ok=True)
    except OSError as exc:
        raise ReportingAcquisitionError(
            f"Unable to clear the MT5 reporting response boundary: {exc}"
        ) from exc

    try:
        request_path.write_text(request_payload, encoding="utf-8")
    except OSError as exc:
        raise ReportingAcquisitionError(
            f"Unable to submit MT5 reporting request: {exc}"
        ) from exc

    timeout = float(parameters.get("report_timeout_seconds", DEFAULT_TIMEOUT_SECONDS))
    deadline = time.monotonic() + max(1.0, timeout)

    try:
        while time.monotonic() < deadline:
            if response_path.is_file():
                content = response_path.read_bytes()
                if not content:
                    raise ReportingAcquisitionError(
                        "MT5 reporting service returned an empty report artifact."
                    )
                return {
                    "content": content,
                    "filename": response_name,
                    "mime_type": "text/html",
                    "metadata": {
                        "source_kind": "AUTHENTICATED_MT5_PROVIDER_REPORT_SERVICE",
                        "source_authority": "PROVIDER_REPORT",
                        "provider_generated_artifact": True,
                        "direct_from_authenticated_account": True,
                        "user_mediated": False,
                        "report_service": "TTL_MT5_PROVIDER_REPORT_SERVICE",
                        "request_token": token,
                        "report_id": request.report_id,
                    },
                    "provider_account_id": request.account_id,
                }
            time.sleep(POLL_INTERVAL_SECONDS)
    finally:
        try:
            request_path.unlink(missing_ok=True)
        except OSError:
            pass

    raise ReportingAcquisitionError(
        "Timed out waiting for the authenticated MT5 provider-report service. "
        "Ensure the TTL MT5 reporting service is installed, running, and connected "
        "to the same authenticated provider account."
    )
