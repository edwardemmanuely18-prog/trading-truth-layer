"""Lazy bindings to canonical TTL services.

Keep importing an IEC integration module side-effect free.  In particular, importing
an institutional HTTPS contract must not import the desktop trading engine, whose
module initialization may construct the live engine/UEA runtime.  Exported helpers
remain available through lazy attribute resolution for backward compatibility.
"""
from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "ExistingProviderConnectionsReader": (".existing_components", "ExistingProviderConnectionsReader"),
    "ExistingPSCBinding": (".existing_components", "ExistingPSCBinding"),
    "PSCProjection": (".existing_components", "PSCProjection"),
    "INSTITUTIONAL_SOURCE_ADAPTER_REF": (".institutional_source_acquisition", "INSTITUTIONAL_SOURCE_ADAPTER_REF"),
    "InstitutionalSourceAcquisitionHandler": (".institutional_source_acquisition", "InstitutionalSourceAcquisitionHandler"),
    "MT5_DEAL_FIELDS": (".scoped_mt5_deals", "MT5_DEAL_FIELDS"),
    "MT5_DEAL_LINEAGE_FIELDS": (".scoped_mt5_deals", "MT5_DEAL_LINEAGE_FIELDS"),
    "ScopedMT5DealAcquisitionHandler": (".scoped_mt5_deals", "ScopedMT5DealAcquisitionHandler"),
    "UEARegistryRegistrationPort": (".uea_registration", "UEARegistryRegistrationPort"),
    "build_scoped_mt5_iec_service": (".factory", "build_scoped_mt5_iec_service"),
}

__all__ = [*_EXPORTS, "bind_scoped_mt5_deals"]


def __getattr__(name: str) -> Any:
    """Load an exported integration only when a caller explicitly uses it."""
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attribute_name = target
    module = import_module(module_name, __name__)
    value = getattr(module, attribute_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


def bind_scoped_mt5_deals(
    engine_dispatch,
    provider_connections_service,
    *,
    adapter_ref: str | None = None,
    raw_evidence_adapter=None,
    clock=None,
):
    """Lazily bind MT5 DEAL acquisition to the existing desktop engine.

    The import is deferred until this explicit MT5 binding is requested; importing
    unrelated institutional-source adapters no longer initializes the desktop engine.
    """
    handler_type = __getattr__("ScopedMT5DealAcquisitionHandler")
    resolved_adapter_ref = adapter_ref or handler_type.DEFAULT_ADAPTER_REF
    handler = handler_type.from_provider_connections_service(
        provider_connections_service,
        adapter_ref=resolved_adapter_ref,
        raw_evidence_adapter=raw_evidence_adapter,
        clock=clock,
    )
    engine_dispatch.register_existing_adapter(
        handler_type.ENGINE_NAME,
        resolved_adapter_ref,
        handler,
    )
    return handler
