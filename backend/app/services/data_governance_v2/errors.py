"""Lightweight shared errors for the Data Governance V2 boundary.

This module intentionally has no database, model, registry or reader imports.
It can be imported by HTTP routes without loading Data Governance runtime code.
"""


class DataGovernanceNotFound(LookupError):
    """A requested catalogue, policy or workspace-scoped record was not found."""


class DataGovernanceConflict(RuntimeError):
    """The caller's expected version is stale or a unique key is already used."""


class DataGovernanceSourceContextError(RuntimeError):
    """A source reader did not receive the canonical workspace RLS context."""
