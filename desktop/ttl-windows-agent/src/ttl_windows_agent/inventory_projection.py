"""Privacy-minimized Desktop inventory projection for authenticated sync."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timezone
from typing import Any

from .catalogue import DESKTOP_PROVIDER_SPECS
from .models import AgentDiscoveryReport, DiscoveryStatus
from .state import AgentStateStore


def _account_installation_ref(account: Any, installation_identities: list[tuple[str, str]]) -> str:
    source_path = str(getattr(account, "installation_identity", None) or "").casefold().replace("/", "\\").rstrip("\\")
    if not source_path:
        return ""
    matches = [
        (len(path), installation_id)
        for path, installation_id in installation_identities
        if source_path == path or source_path.startswith(path + "\\")
    ]
    return max(matches, default=(0, ""))[1]


def build_inventory_projection(
    report: AgentDiscoveryReport,
    state_store: AgentStateStore,
) -> dict[str, Any]:
    """Project ten Desktop providers with masked account metadata; omit paths and PIDs."""
    current = state_store.read() or {}
    salt_hex = current.get("inventory_id_salt")
    if not isinstance(salt_hex, str) or len(salt_hex) != 64:
        salt_hex = secrets.token_hex(32)
        state_store.update(inventory_id_salt=salt_hex)
    salt = bytes.fromhex(salt_hex)

    by_key = {provider.provider_key: provider for provider in report.providers}
    providers: list[dict[str, Any]] = []
    for spec in DESKTOP_PROVIDER_SPECS:
        provider = by_key.get(spec.key)
        if provider is None:
            raise ValueError(f"Discovery result is missing Desktop provider {spec.key}.")
        installations: list[dict[str, Any]] = []
        installation_identities: list[tuple[str, str]] = []
        seen_installations: set[str] = set()
        for application in provider.installed_applications:
            normalized_path = (application.install_location or "").strip().casefold().replace("/", "\\").rstrip("\\")
            identity_material = "\0".join(
                (
                    spec.key,
                    application.display_name.strip().casefold(),
                    (application.publisher or "").strip().casefold(),
                    normalized_path,
                )
            ).encode("utf-8")
            installation_id = hmac.new(salt, identity_material, hashlib.sha256).hexdigest()
            if normalized_path and installation_id not in seen_installations:
                installation_identities.append((normalized_path, installation_id))
            if installation_id in seen_installations:
                continue
            seen_installations.add(installation_id)
            if len(installations) < 5:
                installations.append(
                    {
                        "installation_id": installation_id,
                        "display_name": application.display_name[:64],
                        "publisher": application.publisher[:32] if application.publisher else None,
                        "display_version": application.display_version[:16] if application.display_version else None,
                    }
                )
        visible_installation_ids = {item["installation_id"] for item in installations}
        account_projection: list[dict[str, Any]] = []
        for account in provider.provider_accounts[:20]:
            installation_ref = _account_installation_ref(account, installation_identities)
            if not installation_ref and len(installation_identities) == 1:
                installation_ref = installation_identities[0][1]
            # Do not expose an account preview unless it can be associated with
            # one installation that is present in this bounded inventory.
            if installation_ref not in visible_installation_ids:
                continue
            account_projection.append(
                {
                    "account_ref": hmac.new(
                        salt,
                        (spec.key + "\0" + installation_ref + "\0" + str(account.account_id)).encode("utf-8"),
                        hashlib.sha256,
                    ).hexdigest(),
                    "installation_ref": installation_ref,
                    **account.to_safe_dict(),
                }
            )
        running_count = min(100, len(provider.running_instances))
        installation_count = min(25, len(provider.installed_applications))
        if provider.status is DiscoveryStatus.NOT_DETECTED:
            status = "not_detected"
        elif running_count > 0:
            status = "running"
        else:
            status = "installed"
        providers.append(
            {
                "provider_key": spec.key,
                "display_name": spec.display_name,
                "family": "desktop",
                "integration_kind": spec.integration_kind.value,
                "status": status,
                "installation_count": installation_count,
                "running_instance_count": running_count,
                "installations": installations,
                "readiness": dict(provider.readiness) if provider.readiness else None,
                "accounts": account_projection,
            }
        )

    return {
        "schema_version": 1,
        "platform": "windows",
        "architecture": report.architecture if report.architecture in {"x86", "x64", "arm64"} else "unknown",
        "discovered_at": report.discovered_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "providers": providers,
    }
