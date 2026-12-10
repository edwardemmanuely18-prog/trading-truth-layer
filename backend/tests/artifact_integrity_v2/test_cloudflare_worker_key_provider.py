from __future__ import annotations

import base64
import json
from io import BytesIO
from urllib.error import HTTPError
from contextlib import contextmanager

import pytest

from app.services.artifact_integrity_v2.cloudflare_worker_key_provider import (
    CloudflareWorkerEd25519KeyProvider,
    CloudflareWorkerSigningError,
)


class FakeResponse:
    status = 200

    def __init__(self, payload: dict):
        self.raw = json.dumps(payload).encode("utf-8")

    def read(self, _limit):
        return self.raw

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_sign_posts_exact_message_and_accepts_64_byte_signature():
    captured = {}
    signature = bytes(range(64))

    def opener(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.header_items())
        captured["body"] = json.loads(request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return FakeResponse({"key_id": "key:01", "signature_base64": base64.b64encode(signature).decode("ascii")})

    provider = CloudflareWorkerEd25519KeyProvider("https://ttl-signer.example.workers.dev", "s" * 48, opener=opener)
    result = provider.sign("key:01", b"manifest bytes")
    assert result == signature
    assert captured["url"] == "https://ttl-signer.example.workers.dev/v1/sign"
    assert captured["body"] == {
        "key_id": "key:01",
        "message_base64": base64.b64encode(b"manifest bytes").decode("ascii"),
    }
    assert captured["timeout"] == 10.0
    assert captured["headers"].get("User-agent") == "TTL-Artifact-Integrity/1.0"


def test_worker_http_error_exposes_only_safe_status_and_worker_code():
    def opener(_request, timeout):
        raise HTTPError(
            "https://ttl-signer.example.workers.dev/v1/sign",
            403,
            "Forbidden",
            {"cf-ray": "a1b2c3d4-DAR"},
            BytesIO(b'{"error":"key_id_not_authorized","detail":"do-not-print-this"}'),
        )

    provider = CloudflareWorkerEd25519KeyProvider(
        "https://ttl-signer.example.workers.dev", "s" * 48, opener=opener
    )
    with pytest.raises(CloudflareWorkerSigningError) as caught:
        provider.sign("key:01", b"message")

    message = str(caught.value)
    assert "HTTP 403" in message
    assert "worker_error=key_id_not_authorized" in message
    assert "cf_ray=a1b2c3d4-DAR" in message
    assert "do-not-print-this" not in message


def test_wrong_returned_key_id_fails_closed():
    def opener(_request, timeout):
        return FakeResponse({"key_id": "other", "signature_base64": base64.b64encode(b"x" * 64).decode("ascii")})

    provider = CloudflareWorkerEd25519KeyProvider("https://ttl-signer.example.workers.dev", "s" * 48, opener=opener)
    with pytest.raises(CloudflareWorkerSigningError, match="malformed"):
        provider.sign("key:01", b"message")


def test_wrong_signature_length_fails_closed():
    def opener(_request, timeout):
        return FakeResponse({"key_id": "key:01", "signature_base64": base64.b64encode(b"short").decode("ascii")})

    provider = CloudflareWorkerEd25519KeyProvider("https://ttl-signer.example.workers.dev", "s" * 48, opener=opener)
    with pytest.raises(CloudflareWorkerSigningError, match="malformed"):
        provider.sign("key:01", b"message")


def test_invalid_worker_url_and_short_token_are_rejected():
    with pytest.raises(ValueError, match="HTTPS"):
        CloudflareWorkerEd25519KeyProvider("http://example.workers.dev", "s" * 48)
    with pytest.raises(ValueError, match="32-512"):
        CloudflareWorkerEd25519KeyProvider("https://example.workers.dev", "short")


def test_empty_or_oversized_messages_are_rejected_before_network():
    provider = CloudflareWorkerEd25519KeyProvider("https://example.workers.dev", "s" * 48, opener=lambda *_a, **_k: None)
    with pytest.raises(ValueError, match="1-262144"):
        provider.sign("key:01", b"")
    with pytest.raises(ValueError, match="1-262144"):
        provider.sign("key:01", b"x" * 262145)
