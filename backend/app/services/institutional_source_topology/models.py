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
import re


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


_INVALID_IDENTITY_TOKENS = frozenset({
    "",
    "-",
    "--",
    "na",
    "n_a",
    "n/a",
    "none",
    "null",
    "not_available",
    "undefined",
    "unknown",
})

_PROVIDER_ID_ALIASES = {
    # Interactive Brokers is exposed under several connection/provider labels.
    "ibkr": "interactive_brokers",
    "ibkr_gateway": "interactive_brokers",
    "interactive_brokers_gateway": "interactive_brokers",
    "interactive_brokers_desktop": "interactive_brokers",
    # Desktop platform aliases.
    "mt4": "metatrader_4",
    "mt_4": "metatrader_4",
    "mt5": "metatrader_5",
    "mt_5": "metatrader_5",
    "sierrachart": "sierra_chart",
    "c_trader": "ctrader",
    "motive_wave": "motivewave",
    "ninja_trader": "ninjatrader",
}


def _identity_token(value: Any) -> str | None:
    if value is None:
        return None
    rendered = str(value).strip().casefold()
    if not rendered:
        return None
    token = re.sub(r"[^a-z0-9]+", "_", rendered).strip("_")
    return token or None


def normalize_provider_id(value: Any) -> str | None:
    """Return the stable provider-family identifier used in account keys.

    The display/source label is retained separately on ``WorkspaceAccount``.
    Only explicit provider aliases are collapsed; unknown labels are converted
    to stable slugs rather than guessed to be another provider.
    """
    token = _identity_token(value)
    if token is None or token in _INVALID_IDENTITY_TOKENS:
        return None
    return _PROVIDER_ID_ALIASES.get(token, token)


def normalize_environment(value: Any) -> str:
    """Normalize only recognized TTL environments; preserve paper separately.

    The provider connection is the authoritative source for environment. Known
    simulation labels map to DEMO; unknown labels are not promoted into a new
    billable identity class. PAPER remains distinct from DEMO by contract.
    """
    token = _identity_token(value)
    if token is None or token in _INVALID_IDENTITY_TOKENS:
        return "unknown"
    aliases = {
        "sandbox": "demo",
        "development": "demo",
        "simulator": "demo",
        "simulation": "demo",
    }
    token = aliases.get(token, token)
    return token if token in {"live", "demo", "paper"} else "unknown"


def normalize_account_id(value: Any) -> str | None:
    """Normalize a provider-native account ID without inventing placeholders.

    Native IDs remain case-preserving because providers may define them as
    case-sensitive. Explicit empty/unknown sentinel values are not identities.
    """
    if value is None:
        return None
    rendered = str(value).strip()
    if not rendered:
        return None
    token = _identity_token(rendered)
    if token in _INVALID_IDENTITY_TOKENS:
        return None
    return rendered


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
    normalized_workspace_id = int(workspace_id)
    if normalized_workspace_id <= 0:
        raise ValueError("workspace_id must be a positive integer")
    normalized_provider_id = normalize_provider_id(provider_id)
    if normalized_provider_id is None:
        raise ValueError("provider_id is required for a canonical workspace account")
    normalized_account_id = normalize_account_id(provider_account_id)
    if normalized_account_id is None:
        raise ValueError("provider_account_id is required for a canonical workspace account")

    return "|".join(
        (
            str(normalized_workspace_id),
            normalized_provider_id,
            normalize_environment(environment),
            normalized_account_id,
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
    "normalize_environment",
    "normalize_provider_id",
    "utcnow",
]
