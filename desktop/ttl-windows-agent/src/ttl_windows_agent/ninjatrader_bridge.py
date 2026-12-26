"""Installation-scoped local NinjaTrader bridge identity and endpoint helpers."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from .data_protection import WindowsDPAPIProtector

BRIDGE_BASE_PORT = 17843
BRIDGE_PORT_SPAN = 10000
BRIDGE_DPAPI_ENTROPY = b"TradingTruthLayer.NinjaTraderBridge.ApiKey.v1"
_BRIDGE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")


class NinjaTraderBridgeIdentityError(RuntimeError):
    """Raised when the customer-local bridge identity is missing or invalid."""


def normalize_installation_path(value: str) -> str:
    """Normalize an install root identically in Python and the C# AddOn."""
    normalized = str(value or "").strip().replace("/", "\\").lower().rstrip("\\")
    if (
        not normalized
        or len(normalized) > 1024
        or any(ord(character) < 32 for character in normalized)
        or "://" in normalized
    ):
        raise ValueError("NinjaTrader installation path is invalid.")
    return normalized


def bridge_port_for_installation(installation_path: str) -> int:
    normalized = normalize_installation_path(installation_path)
    digest = hashlib.sha256(normalized.encode("utf-8")).digest()
    return BRIDGE_BASE_PORT + int.from_bytes(digest[:2], "big") % BRIDGE_PORT_SPAN


def bridge_token_file_path(environ: dict[str, str] | None = None) -> Path | None:
    env = environ if environ is not None else os.environ
    local_app_data = str(env.get("LOCALAPPDATA") or "").strip()
    if not local_app_data:
        return None
    return Path(local_app_data) / "Trading Truth Layer" / "NinjaTrader" / "bridge-token.dpapi.json"


def load_bridge_token(
    *,
    path: Path | None = None,
    environ: dict[str, str] | None = None,
    protector: Any | None = None,
) -> str | None:
    """Read the AddOn's DPAPI-current-user token; never persist or log plaintext."""
    env = environ if environ is not None else os.environ
    legacy = str(env.get("NINJATRADER_BRIDGE_API_KEY") or "").strip()
    if legacy:
        if not 16 <= len(legacy) <= 256:
            raise NinjaTraderBridgeIdentityError("The configured NinjaTrader bridge token is invalid.")
        return legacy
    token_path = path or bridge_token_file_path(env)
    if token_path is None:
        return None
    try:
        envelope = json.loads(token_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as exc:
        raise NinjaTraderBridgeIdentityError("The NinjaTrader bridge token file is unreadable.") from exc
    if (
        not isinstance(envelope, dict)
        or envelope.get("schema_version") != 1
        or envelope.get("protection") != "windows-dpapi-current-user"
        or not isinstance(envelope.get("ciphertext"), str)
    ):
        raise NinjaTraderBridgeIdentityError("The NinjaTrader bridge token envelope is invalid.")
    try:
        ciphertext = base64.b64decode(envelope["ciphertext"], validate=True)
        if protector is None:
            if os.name != "nt":
                return None
            protector = WindowsDPAPIProtector(entropy=BRIDGE_DPAPI_ENTROPY)
        token = protector.unprotect(ciphertext).decode("ascii")
    except Exception as exc:
        raise NinjaTraderBridgeIdentityError("The NinjaTrader bridge token could not be decrypted.") from exc
    if not _BRIDGE_TOKEN_RE.fullmatch(token):
        raise NinjaTraderBridgeIdentityError("The NinjaTrader bridge token has an invalid format.")
    return token
