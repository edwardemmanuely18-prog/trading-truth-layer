from __future__ import annotations

import json
from pathlib import Path

import pytest

from ttl_windows_agent.paths import AgentPaths
from ttl_windows_agent.provider_bridge_credentials import (
    NinjaTraderBridgeCredentialError,
    NinjaTraderBridgeCredentialStore,
)


class FakeProtector:
    """Test-only reversible wrapper; production uses Windows DPAPI CurrentUser."""

    PREFIX = b"TEST-SEALED:"

    def protect(self, plaintext: bytes) -> bytes:
        return self.PREFIX + plaintext[::-1]

    def unprotect(self, ciphertext: bytes) -> bytes:
        if not ciphertext.startswith(self.PREFIX):
            raise ValueError("bad ciphertext")
        return ciphertext[len(self.PREFIX):][::-1]


def store_at(tmp_path: Path) -> NinjaTraderBridgeCredentialStore:
    return NinjaTraderBridgeCredentialStore(
        AgentPaths(tmp_path / "agent"),
        protector=FakeProtector(),
    )


def test_bridge_key_is_stable_and_never_written_in_plaintext(tmp_path):
    store = store_at(tmp_path)
    first = store.get_or_create()
    second = store.get_or_create()

    assert first == second
    assert len(first) == 43
    assert all(c.isalnum() or c in "_-" for c in first)
    envelope = json.loads(store._path.read_text("utf-8"))
    assert envelope == {
        "version": 1,
        "provider": "ninjatrader",
        "protected_api_key": envelope["protected_api_key"],
    }
    assert first not in store._path.read_text("utf-8")
    assert envelope["protected_api_key"]


def test_corrupt_existing_key_fails_closed_without_silent_rotation(tmp_path):
    store = store_at(tmp_path)
    original = store.get_or_create()
    store._path.write_text("{not-json", encoding="utf-8")

    with pytest.raises(NinjaTraderBridgeCredentialError, match="file_invalid"):
        store.get_or_create()

    assert store._path.read_text("utf-8") == "{not-json"
    assert original not in store._path.read_text("utf-8")


def test_unknown_envelope_fields_fail_closed(tmp_path):
    store = store_at(tmp_path)
    store.get_or_create()
    envelope = json.loads(store._path.read_text("utf-8"))
    envelope["api_key"] = "do-not-accept-extra-fields"
    store._path.write_text(json.dumps(envelope), encoding="utf-8")

    with pytest.raises(NinjaTraderBridgeCredentialError, match="file_invalid"):
        store.get_or_create()


def test_dpapi_protector_is_required_on_non_windows_without_injected_test_protector(tmp_path, monkeypatch):
    import ttl_windows_agent.provider_bridge_credentials as module

    monkeypatch.setattr(module.os, "name", "posix")
    store = NinjaTraderBridgeCredentialStore(AgentPaths(tmp_path / "agent"))
    with pytest.raises(NinjaTraderBridgeCredentialError, match="dpapi_unavailable"):
        store.get_or_create()
