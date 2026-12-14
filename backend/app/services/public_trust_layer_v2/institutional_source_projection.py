from __future__ import annotations

from typing import Any


def _enum_text(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip().upper()


def _iso_text(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def safe_system_connection_projection(
    connection: Any,
    *,
    source_node_state: Any = None,
) -> dict[str, Any]:
    """Return allowlisted, non-secret IEC system-connection status metadata.

    This projection is technical topology context only. It deliberately omits
    URLs, credential/secret references, authorization scopes, declared fields,
    discovered capability payloads, and raw error details.
    """
    http_status = getattr(connection, "last_http_status", None)
    return {
        "system_name": str(getattr(connection, "system_name", "") or ""),
        "vendor_name": str(getattr(connection, "vendor_name", "") or ""),
        "source_role": _enum_text(getattr(connection, "source_role", None)) or "UNKNOWN",
        "state": _enum_text(getattr(connection, "state", None)) or "UNKNOWN",
        "environment": _enum_text(getattr(connection, "environment", None)) or "UNKNOWN",
        "transport_type": _enum_text(getattr(connection, "transport_type", None)) or "UNKNOWN",
        "auth_mode": _enum_text(getattr(connection, "auth_mode", None)) or "UNKNOWN",
        "source_node_state": _enum_text(source_node_state) or "UNKNOWN",
        "last_http_status": int(http_status) if http_status is not None else None,
        "last_test_at": _iso_text(getattr(connection, "last_test_at", None)),
        "last_discovery_at": _iso_text(getattr(connection, "last_discovery_at", None)),
    }
