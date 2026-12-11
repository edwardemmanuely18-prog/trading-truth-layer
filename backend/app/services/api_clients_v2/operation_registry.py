"""Explicit external API product operation allowlist.

Only approved operations appear here. An operation entry does not expose a route:
its router must be separately mounted after request metering, grant provisioning,
and provider dispatch acceptance are complete.
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
import re
from typing import Final, Mapping

_OPERATION_KEY_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,127}$")
_ALLOWED_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"})
_EXTERNAL_API_PREFIX = "/api/external/v2/"


@dataclass(frozen=True, slots=True)
class ExternalAPIOperation:
    operation_key: str
    http_method: str
    route_path: str
    capability: str
    billable_api_request: bool | None

    def __post_init__(self) -> None:
        if not _OPERATION_KEY_RE.fullmatch(str(self.operation_key or "")):
            raise ValueError("operation_key must be a canonical bounded identifier")
        if self.http_method not in _ALLOWED_METHODS:
            raise ValueError("http_method must be an approved external API method")
        if (
            not self.route_path.startswith(_EXTERNAL_API_PREFIX)
            or "{workspace_id}" not in self.route_path
            or "//" in self.route_path
        ):
            raise ValueError("external API routes must use the dedicated V2 namespace and workspace-scoped path template")
        if not str(self.capability or "").strip():
            raise ValueError("capability is required")
        if type(self.billable_api_request) is not bool:
            raise ValueError("API operation billability must be explicitly approved as a boolean")


IEC_GENERAL_ACQUISITION_CREATE = ExternalAPIOperation(
    operation_key="iec.general_acquisition.create",
    http_method="POST",
    route_path=(
        "/api/external/v2/workspaces/{workspace_id}/iec/profiles/{profile_id}/"
        "institutional-sources/{system_connection_id}/general-acquisitions"
    ),
    capability="evidence.acquisition.manage",
    billable_api_request=True,
)

EXTERNAL_API_OPERATION_REGISTRY: Final[Mapping[str, ExternalAPIOperation]] = MappingProxyType({
    IEC_GENERAL_ACQUISITION_CREATE.operation_key: IEC_GENERAL_ACQUISITION_CREATE,
})


def get_external_api_operation(operation_key: str) -> ExternalAPIOperation:
    key = str(operation_key or "").strip()
    try:
        return EXTERNAL_API_OPERATION_REGISTRY[key]
    except KeyError as exc:
        raise KeyError(f"External API operation is not approved: {key!r}") from exc


__all__ = [
    "ExternalAPIOperation",
    "IEC_GENERAL_ACQUISITION_CREATE",
    "EXTERNAL_API_OPERATION_REGISTRY",
    "get_external_api_operation",
]
