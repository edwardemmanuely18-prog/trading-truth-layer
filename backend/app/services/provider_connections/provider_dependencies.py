"""Optional provider SDK loading and stable dependency errors.

Vendor SDKs must not be imported while the TTL API application is being
registered. Load them only when an operation for that provider is requested.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any


class ProviderDependencyUnavailable(RuntimeError):
    """A provider operation cannot run because its optional SDK is absent."""

    status_code = 503
    code = "PROVIDER_ADAPTER_UNAVAILABLE"

    def __init__(self, *, provider: str, dependency: str) -> None:
        self.provider = provider
        self.dependency = dependency
        super().__init__(
            f"The {provider} adapter is unavailable because the optional "
            f"'{dependency}' dependency is not installed in this backend environment. "
            "Install the official provider SDK to enable this integration."
        )

    def as_detail(self) -> dict[str, str]:
        return {
            "code": self.code,
            "provider": self.provider,
            "dependency": self.dependency,
            "message": str(self),
        }



class ProviderRuntimeUnavailable(ProviderDependencyUnavailable):
    """A provider adapter exists but its required runtime/client is not configured."""

    code = "PROVIDER_RUNTIME_UNAVAILABLE"

    def __init__(self, *, provider: str, runtime: str, reason: str) -> None:
        self.provider = provider
        self.dependency = runtime
        self.reason = reason
        RuntimeError.__init__(self, reason)

    def as_detail(self) -> dict[str, str]:
        return {
            "code": self.code,
            "provider": self.provider,
            "runtime": self.dependency,
            "message": str(self),
        }


def load_optional_provider_adapter(
    *,
    module_name: str,
    attribute_name: str,
    provider: str,
    dependency: str,
) -> Any:
    """Load one provider adapter only when the provider is actually used.

    Only absence of the declared optional dependency is translated. Missing
    application modules or other import defects are intentionally propagated
    unchanged so real code errors are not hidden as provider availability.
    """
    try:
        module = import_module(module_name)
    except ModuleNotFoundError as exc:
        missing_name = (exc.name or "").strip()
        if missing_name == dependency or missing_name.startswith(dependency + "."):
            raise ProviderDependencyUnavailable(
                provider=provider,
                dependency=dependency,
            ) from exc
        raise

    try:
        return getattr(module, attribute_name)
    except AttributeError as exc:
        raise ImportError(
            f"Provider adapter module '{module_name}' does not expose "
            f"'{attribute_name}'."
        ) from exc
