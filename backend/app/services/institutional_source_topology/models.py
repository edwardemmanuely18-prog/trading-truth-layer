"""
Trading Truth Layer (TTL)
Institutional Source Topology
Canonical Workspace Account Models

Accounts are institutional topology objects, not evidence records and not
provider connections. Provider connections and Provider Source Contexts can
produce observations/bindings for an account.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalize_account_id(value: Any) -> str | None:
    if value is None:
        return None
    rendered = str(value).strip()
    return rendered or None


def build_account_key(
    *,
    workspace_id: int,
    provider_id: str,
    environment: str,
    provider_account_id: str,
) -> str:
    """
    Stable semantic key for a workspace/provider/environment/native-account
    identity. The native provider account ID remains the value used by
    ClaimScope.account_ids so existing evidence eligibility semantics remain
    compatible.
    """
    return "|".join(
        (
            str(int(workspace_id)),
            str(provider_id).strip().lower(),
            str(environment).strip().lower(),
            normalize_account_id(provider_account_id) or "",
        )
    )


def build_workspace_account_id(account_key: str) -> str:
    digest = __import__("hashlib").sha256(account_key.encode("utf-8")).hexdigest()
    return f"acct:{digest[:32]}"


class AccountIdentityState(str, Enum):
    DISCOVERED = "DISCOVERED"
    VERIFIED = "VERIFIED"
    STALE = "STALE"
    REVOKED = "REVOKED"
    UNKNOWN = "UNKNOWN"


class AccountSourceType(str, Enum):
    PROVIDER_CONNECTION = "PROVIDER_CONNECTION"
    PROVIDER_SOURCE_CONTEXT = "PROVIDER_SOURCE_CONTEXT"
    EVIDENCE_REGISTRY_BACKFILL = "EVIDENCE_REGISTRY_BACKFILL"


class AccountBindingState(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    REVOKED = "REVOKED"
    EXPIRED = "EXPIRED"


@dataclass(frozen=True, slots=True)
class WorkspaceAccount:
    workspace_account_id: str
    workspace_id: int
    account_key: str
    provider_id: str
    provider_name: str
    platform: str | None
    environment: str
    provider_account_id: str
    account_name: str | None = None
    account_type: str | None = None
    currency: str | None = None
    identity_state: AccountIdentityState = AccountIdentityState.UNKNOWN
    first_seen_at: datetime = field(default_factory=utcnow)
    last_seen_at: datetime = field(default_factory=utcnow)
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)

    def to_dict(self) -> dict[str, Any]:
        return {
            "workspace_account_id": self.workspace_account_id,
            "workspace_id": self.workspace_id,
            "account_key": self.account_key,
            "provider_id": self.provider_id,
            "provider_name": self.provider_name,
            "platform": self.platform,
            "environment": self.environment,
            "provider_account_id": self.provider_account_id,
            "account_name": self.account_name,
            "account_type": self.account_type,
            "currency": self.currency,
            "identity_state": self.identity_state.value,
            "first_seen_at": self.first_seen_at.isoformat(),
            "last_seen_at": self.last_seen_at.isoformat(),
            "metadata": dict(self.metadata),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class AccountSourceBinding:
    binding_id: str
    workspace_id: int
    workspace_account_id: str
    source_type: AccountSourceType
    source_id: str
    provider_connection_id: str | None = None
    psc_id: str | None = None
    state: AccountBindingState = AccountBindingState.ACTIVE
    first_observed_at: datetime = field(default_factory=utcnow)
    last_observed_at: datetime = field(default_factory=utcnow)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "binding_id": self.binding_id,
            "workspace_id": self.workspace_id,
            "workspace_account_id": self.workspace_account_id,
            "source_type": self.source_type.value,
            "source_id": self.source_id,
            "provider_connection_id": self.provider_connection_id,
            "psc_id": self.psc_id,
            "state": self.state.value,
            "first_observed_at": self.first_observed_at.isoformat(),
            "last_observed_at": self.last_observed_at.isoformat(),
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True, slots=True)
class AccountObservation:
    workspace_id: int
    provider_id: str
    provider_name: str
    environment: str
    provider_account_id: str
    platform: str | None = None
    account_name: str | None = None
    account_type: str | None = None
    currency: str | None = None
    identity_state: AccountIdentityState = AccountIdentityState.DISCOVERED
    provider_connection_id: str | None = None
    psc_id: str | None = None
    source_type: AccountSourceType = AccountSourceType.PROVIDER_CONNECTION
    source_id: str | None = None
    observed_at: datetime = field(default_factory=utcnow)
    metadata: dict[str, Any] = field(default_factory=dict)


__all__ = [
    "AccountBindingState",
    "AccountIdentityState",
    "AccountObservation",
    "AccountSourceBinding",
    "AccountSourceType",
    "WorkspaceAccount",
    "build_account_key",
    "build_workspace_account_id",
    "normalize_account_id",
    "utcnow",
]
