"""Data Governance V2 registry and retention policy draft services.

Exports are resolved lazily so importing the workspace Settings router does not
load the Data Governance service or source-acquisition readers during API startup.
The public package-level import surface remains backward compatible.
"""
from __future__ import annotations

from importlib import import_module
from typing import Any

_ERROR_EXPORTS = frozenset(
    {
        "DataGovernanceConflict",
        "DataGovernanceNotFound",
        "DataGovernanceSourceContextError",
    }
)
_SERVICE_EXPORTS = frozenset(
    {
        "get_data_governance_overview",
        "update_record_classification",
        "create_retention_policy",
        "create_retention_policy_version",
        "submit_retention_policy_version",
        "decide_retention_policy_submission",
        "activate_retention_policy_version",
    }
)
_SOURCE_EXPORTS = frozenset(
    {
        "get_workspace_source_record_page",
    }
)

__all__ = sorted(_ERROR_EXPORTS | _SERVICE_EXPORTS | _SOURCE_EXPORTS)


def __getattr__(name: str) -> Any:
    if name in _ERROR_EXPORTS:
        module_name = ".errors"
    elif name in _SERVICE_EXPORTS:
        module_name = ".service"
    elif name in _SOURCE_EXPORTS:
        module_name = ".source_acquisition"
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    module = import_module(module_name, __name__)
    value = getattr(module, name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
