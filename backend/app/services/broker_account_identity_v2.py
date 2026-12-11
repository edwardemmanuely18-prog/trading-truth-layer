"""Canonical, workspace-scoped broker-account identity helpers.

Identity is deliberately case-preserving for provider account IDs. Provider,
server and environment tokens are NFC-normalized, trimmed and lower-cased.
No provider aliases or environment equivalence classes are inferred here.
"""
from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import dataclass
from typing import Any

from app.core.config import settings


class BrokerAccountIdentityError(ValueError):
    """Raised when a provider account cannot be assigned a stable identity."""


@dataclass(frozen=True)
class CanonicalBrokerAccountIdentity:
    workspace_id: int
    provider: str
    server: str
    account_id: str
    environment: str
    environment_class: str

    @property
    def meterable_environment(self) -> bool:
        return self.environment_class in {"LIVE", "DEMO", "PAPER", "SIMULATION"}

    @property
    def lock_key(self) -> str:
        return "ttl-broker-account-v2:" + self.identity_digest

    @property
    def identity_digest(self) -> str:
        return hashlib.sha256(self._canonical_json().encode("utf-8")).hexdigest()

    def idempotency_key(self, lifecycle_revision: int) -> str:
        revision = int(lifecycle_revision)
        if revision < 1:
            raise BrokerAccountIdentityError("broker_account_lifecycle_revision_invalid")
        return (
            f"broker-account.link:{self.workspace_id}:"
            f"{self.identity_digest}:{revision}"
        )

    def _canonical_json(self) -> str:
        return json.dumps(
            [self.workspace_id, self.provider, self.server, self.account_id, self.environment],
            ensure_ascii=False,
            separators=(",", ":"),
        )


def _normalise_token(value: Any, *, field: str, max_length: int, lowercase: bool) -> str:
    if value is None:
        return ""
    normalized = unicodedata.normalize("NFC", str(value)).strip(" ")
    if lowercase:
        normalized = normalized.lower()
    if len(normalized) > max_length:
        raise BrokerAccountIdentityError(f"broker_account_{field}_too_long")
    return normalized


def canonical_broker_account_identity(
    *,
    workspace_id: int,
    provider: Any,
    server: Any,
    account_id: Any,
    environment: Any,
) -> CanonicalBrokerAccountIdentity:
    try:
        normalized_workspace_id = int(workspace_id)
    except (TypeError, ValueError, OverflowError) as exc:
        raise BrokerAccountIdentityError("broker_account_workspace_id_invalid") from exc
    if normalized_workspace_id <= 0:
        raise BrokerAccountIdentityError("broker_account_workspace_id_invalid")

    provider_key = _normalise_token(provider, field="provider_identity", max_length=64, lowercase=True)
    server_key = _normalise_token(server, field="server_identity", max_length=128, lowercase=True)
    # Provider-native account identifiers are opaque and may be case-sensitive.
    account_key = _normalise_token(account_id, field="account_identity", max_length=128, lowercase=False)
    raw_environment_key = _normalise_token(
        environment, field="environment_identity", max_length=32, lowercase=True
    )
    # These are four distinct product identity classes. Practice and Sandbox
    # are aliases for Simulation; they must never collapse Demo and Paper into
    # the same canonical account identity.
    environment_aliases = {
        "live": ("live", "LIVE"),
        "demo": ("demo", "DEMO"),
        "paper": ("paper", "PAPER"),
        "simulation": ("simulation", "SIMULATION"),
        "practice": ("simulation", "SIMULATION"),
        "sandbox": ("simulation", "SIMULATION"),
    }
    if raw_environment_key in environment_aliases:
        environment_key, environment_class = environment_aliases[raw_environment_key]
    elif raw_environment_key in {"", "unknown"}:
        environment_key = "unknown"
        environment_class = "UNKNOWN"
    else:
        # Preserve an unrecognized provider token as a distinct identity, but
        # do not allow it to pass a metered activation boundary.
        environment_key = raw_environment_key
        environment_class = "UNCLASSIFIED"

    if not provider_key:
        raise BrokerAccountIdentityError("broker_account_provider_identity_missing")
    if not account_key:
        raise BrokerAccountIdentityError("broker_account_external_identity_missing")

    return CanonicalBrokerAccountIdentity(
        workspace_id=normalized_workspace_id,
        provider=provider_key,
        server=server_key,
        account_id=account_key,
        environment=environment_key,
        environment_class=environment_class,
    )


def broker_account_quota_metering_state() -> str:
    """Return disabled, enabled, or misconfigured for the three V2 gates."""
    flags = (
        bool(getattr(settings, "TTL_BILLING_V2_ENABLED", False)),
        bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)),
        bool(getattr(settings, "TTL_USAGE_METERING_V2_ENABLED", False)),
    )
    if all(flags):
        return "enabled"
    if any(flags):
        return "misconfigured"
    return "disabled"


def broker_account_quota_metering_enabled() -> bool:
    """Only invoke the quota adapter when all approved V2 gates are enabled."""
    return broker_account_quota_metering_state() == "enabled"
