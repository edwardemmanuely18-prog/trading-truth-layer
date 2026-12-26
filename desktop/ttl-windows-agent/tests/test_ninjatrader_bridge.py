from __future__ import annotations

import base64
import json

from ttl_windows_agent.ninjatrader_bridge import (
    BRIDGE_BASE_PORT,
    BRIDGE_PORT_SPAN,
    bridge_port_for_installation,
    bridge_token_file_path,
    load_bridge_token,
    normalize_installation_path,
)


class FakeProtector:
    def unprotect(self, ciphertext: bytes) -> bytes:
        if not ciphertext.startswith(b"enc:"):
            raise ValueError("invalid test ciphertext")
        return ciphertext[4:]


def test_installation_normalization_and_port_are_deterministic():
    first = r"C:\Program Files\NinjaTrader 8"
    equivalent = "c:/program files/ninjatrader 8///"
    assert normalize_installation_path(first) == normalize_installation_path(equivalent)
    port = bridge_port_for_installation(first)
    assert BRIDGE_BASE_PORT <= port < BRIDGE_BASE_PORT + BRIDGE_PORT_SPAN
    assert port == bridge_port_for_installation(equivalent)


def test_different_installation_roots_receive_different_ports():
    first = r"C:\Program Files\NinjaTrader 8"
    second = r"D:\NinjaTrader 8"
    assert bridge_port_for_installation(first) != bridge_port_for_installation(second)


def test_dpapi_envelope_token_is_readable_with_current_user_protector(tmp_path):
    token = "A" * 43
    path = tmp_path / "bridge-token.dpapi.json"
    path.write_text(json.dumps({
        "schema_version": 1,
        "protection": "windows-dpapi-current-user",
        "ciphertext": base64.b64encode(b"enc:" + token.encode("ascii")).decode("ascii"),
    }), encoding="utf-8")
    assert load_bridge_token(path=path, environ={}, protector=FakeProtector()) == token


def test_legacy_local_environment_token_remains_supported(monkeypatch):
    token = "legacy-local-test-token"
    monkeypatch.setenv("NINJATRADER_BRIDGE_API_KEY", token)
    assert load_bridge_token() == token


def test_invalid_token_envelope_is_rejected(tmp_path):
    path = tmp_path / "bridge-token.dpapi.json"
    path.write_text(json.dumps({"schema_version": 2}), encoding="utf-8")
    try:
        load_bridge_token(path=path, environ={}, protector=FakeProtector())
    except Exception:
        pass
    else:
        raise AssertionError("Invalid bridge token envelope was accepted.")


def test_token_path_uses_local_app_data():
    path = bridge_token_file_path({"LOCALAPPDATA": r"C:\Users\Customer\AppData\Local"})
    assert path is not None
    assert path.parts[-2:] == ("NinjaTrader", "bridge-token.dpapi.json")
