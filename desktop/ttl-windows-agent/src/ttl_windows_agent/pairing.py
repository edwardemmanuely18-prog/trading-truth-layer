"""One-time TTL pairing exchange for the Windows Agent."""

from __future__ import annotations

import re
from typing import Any

import httpx

from . import __version__
from .device_identity import (
    DeviceIdentity,
    DeviceIdentityStore,
    generate_device_keypair,
    normalize_api_base_url,
)


class PairingError(RuntimeError):
    pass


_PAIRING_CODE = re.compile(r"^ttlwa_[A-Za-z0-9_-]{40,64}$")


def pair_agent(
    *,
    api_base_url: str,
    pairing_code: str,
    agent_label: str,
    identity_store: DeviceIdentityStore,
    http_client: Any | None = None,
) -> DeviceIdentity:
    """Redeem a single-use code and persist the issued device token with DPAPI."""
    if identity_store.exists():
        raise PairingError("This Windows user already has a paired TTL Agent identity.")
    code = str(pairing_code or "").strip()
    if not _PAIRING_CODE.fullmatch(code):
        raise PairingError("Pairing code format is invalid.")
    label = str(agent_label or "TTL Windows Agent").strip()
    if not label or len(label) > 80:
        raise PairingError("Agent label must contain 1 to 80 characters.")

    base_url = normalize_api_base_url(api_base_url)
    private_key, public_key_hex = generate_device_keypair()
    request_body = {
        "pairing_code": code,
        "device_public_key_hex": public_key_hex,
        "agent_label": label,
        "agent_version": __version__,
        "platform": "windows",
    }
    endpoint = f"{base_url}/api/ttl-windows-agent/v1/pair"

    owns_client = http_client is None
    client = http_client or httpx.Client(
        verify=True,
        timeout=httpx.Timeout(15.0, connect=8.0),
        follow_redirects=False,
    )
    try:
        response = client.post(endpoint, json=request_body)
        if response.status_code != 200:
            if response.status_code in {400, 401, 403, 409, 410}:
                raise PairingError("Pairing code was rejected or has expired.")
            raise PairingError(f"TTL pairing service returned HTTP {response.status_code}.")
        payload = response.json()
    except PairingError:
        raise
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise PairingError(f"Could not complete TTL pairing ({type(exc).__name__}).") from exc
    finally:
        if owns_client:
            client.close()

    try:
        identity = DeviceIdentity(
            agent_id=str(payload["agent_id"]),
            access_token=str(payload["agent_token"]),
            private_key=private_key,
            api_base_url=base_url,
        )
        identity_store.save(identity)
    except Exception as exc:
        raise PairingError("Pairing succeeded but the local DPAPI identity could not be stored.") from exc
    return identity
