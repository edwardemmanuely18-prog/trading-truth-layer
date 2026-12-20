import hashlib
import re

import pytest

from ttl_windows_agent import __version__
from ttl_windows_agent.activation import (
    ActivationError,
    _new_user_code,
    _parse_authorization_expiry,
    build_device_authorization_payload,
)


def test_activation_code_uses_unambiguous_ten_character_alphabet():
    codes = {_new_user_code() for _ in range(100)}
    assert len(codes) > 90
    assert all(re.fullmatch(r"[A-HJ-NP-Z2-9]{10}", code) for code in codes)


def test_activation_payload_contains_only_hashes_of_one_time_codes_and_token():
    device_code = "private-device-code-value"
    user_code = "ABCD2345EF"
    access_token = "ttlwa_private_access_token_value"
    payload = build_device_authorization_payload(
        device_code=device_code,
        user_code=user_code,
        access_token=access_token,
        public_key_hex="a" * 64,
        agent_label="TTL Windows Agent — Workstation",
        consent_confirmed=True,
    )

    assert payload["device_code_hash"] == hashlib.sha256(device_code.encode()).hexdigest()
    assert payload["user_code_hash"] == hashlib.sha256(user_code.encode()).hexdigest()
    assert payload["agent_token_hash"] == hashlib.sha256(access_token.encode()).hexdigest()
    assert payload["agent_token_prefix"] == access_token[:16]
    assert payload["device_public_key_hex"] == "a" * 64
    assert payload["agent_label"] == "TTL Windows Agent — Workstation"
    assert payload["agent_version"] == __version__
    assert payload["platform"] == "windows"
    serialized = repr(payload)
    assert device_code not in serialized
    assert user_code not in serialized
    assert access_token not in serialized


@pytest.mark.parametrize(
    "overrides",
    [
        {"agent_label": ""},
        {"agent_label": "x" * 81},
        {"public_key_hex": "not-a-public-key"},
        {"device_code": ""},
        {"user_code": ""},
        {"access_token": ""},
        {"consent_confirmed": False},
        {"consent_confirmed": "yes"},
    ],
)
def test_activation_payload_rejects_invalid_activation_material(overrides):
    arguments = {
        "device_code": "device-code",
        "user_code": "ABCD2345EF",
        "access_token": "ttlwa_private_access_token_value",
        "public_key_hex": "b" * 64,
        "agent_label": "TTL Windows Agent — Workstation",
        "consent_confirmed": True,
    }
    arguments.update(overrides)
    with pytest.raises(ActivationError):
        build_device_authorization_payload(**arguments)


def test_activation_expiry_requires_timezone_and_future_time():
    from datetime import datetime, timedelta, timezone

    future = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    parsed = _parse_authorization_expiry(future)
    assert parsed.tzinfo is not None

    with pytest.raises(ActivationError, match="without a timezone"):
        _parse_authorization_expiry("2026-12-20T10:00:00")

    expired = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    with pytest.raises(ActivationError, match="already expired"):
        _parse_authorization_expiry(expired)
