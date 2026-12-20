"""Windows-only identity and state continuity probe for MSIX lifecycle CI.

The fixture uses synthetic credentials and the current user's DPAPI. It must
never be pointed at a customer's Local AppData directory.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from ttl_windows_agent.device_identity import DeviceIdentity, DeviceIdentityStore
from ttl_windows_agent.paths import AgentPaths
from ttl_windows_agent.state import AgentStateStore

_TEST_AGENT_ID = "msix-lifecycle-acceptance-agent"
_TEST_ACCESS_TOKEN = "msix-lifecycle-fixture-token-not-valid-for-ttl"
_TEST_PRIVATE_KEY = bytes(range(32))
_TEST_API_BASE_URL = "https://msix-lifecycle.example.invalid"
_TEST_MARKER = "ttl-msix-lifecycle-acceptance-v1"
_TEST_CONSENT_EPOCH = 23


def _paths() -> AgentPaths:
    if sys.platform != "win32":
        raise RuntimeError("The MSIX DPAPI lifecycle probe must run on Windows.")
    return AgentPaths.from_environment()


def seed() -> None:
    paths = _paths()
    paths.ensure_directories()

    identity_store = DeviceIdentityStore(paths.identity_file)
    if identity_store.exists():
        raise RuntimeError("Lifecycle test data already exists; refusing to overwrite it.")

    identity_store.save(
        DeviceIdentity(
            agent_id=_TEST_AGENT_ID,
            access_token=_TEST_ACCESS_TOKEN,
            private_key=_TEST_PRIVATE_KEY,
            api_base_url=_TEST_API_BASE_URL,
        )
    )

    AgentStateStore(paths.state_file).update(
        mt5_read_only_session_discovery_enabled=True,
        mt5_consent_epoch=_TEST_CONSENT_EPOCH,
        lifecycle_acceptance_marker=_TEST_MARKER,
    )

    envelope = paths.identity_file.read_text(encoding="utf-8")
    if _TEST_ACCESS_TOKEN in envelope:
        raise RuntimeError("The identity access token was written to disk in plaintext.")

    print("MSIX lifecycle fixture seeded using current-user DPAPI.")


def verify() -> None:
    paths = _paths()
    identity = DeviceIdentityStore(paths.identity_file).load()
    if identity is None:
        raise RuntimeError("The DPAPI-protected identity is missing after package lifecycle operation.")

    expected = {
        "agent_id": _TEST_AGENT_ID,
        "access_token": _TEST_ACCESS_TOKEN,
        "private_key": _TEST_PRIVATE_KEY,
        "api_base_url": _TEST_API_BASE_URL,
    }
    for field, value in expected.items():
        if getattr(identity, field) != value:
            raise RuntimeError(f"DPAPI identity continuity failed for field: {field}")

    state = AgentStateStore(paths.state_file).read() or {}
    if state.get("lifecycle_acceptance_marker") != _TEST_MARKER:
        raise RuntimeError("The Agent state marker was not preserved.")
    if state.get("mt5_read_only_session_discovery_enabled") is not True:
        raise RuntimeError("The user's MT5 consent setting was not preserved.")
    if state.get("mt5_consent_epoch") != _TEST_CONSENT_EPOCH:
        raise RuntimeError("The MT5 consent epoch was not preserved.")

    envelope = paths.identity_file.read_text(encoding="utf-8")
    if _TEST_ACCESS_TOKEN in envelope:
        raise RuntimeError("The identity access token is present in plaintext on disk.")

    signature = identity.sign(b"ttl-msix-lifecycle-identity-continuity-v1")
    if len(signature) != 64:
        raise RuntimeError("The persisted Ed25519 identity could not sign a continuity challenge.")

    print("DPAPI identity, local state and consent settings survived the package operation.")


def cleanup() -> None:
    paths = _paths()
    if paths.root.exists():
        shutil.rmtree(paths.root)
    print("MSIX lifecycle test data removed from the ephemeral runner.")


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in {"seed", "verify", "cleanup"}:
        print("Usage: msix_lifecycle_identity_probe.py seed|verify|cleanup", file=sys.stderr)
        return 2

    try:
        {"seed": seed, "verify": verify, "cleanup": cleanup}[argv[0]]()
    except Exception as exc:
        print(f"MSIX lifecycle identity probe failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
