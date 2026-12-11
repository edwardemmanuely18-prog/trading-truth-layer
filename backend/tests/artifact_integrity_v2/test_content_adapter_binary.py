from __future__ import annotations

from hashlib import sha256

import pytest

from app.services.artifact_integrity_v2.content_adapters import ContentAdapterError, OpaqueBinaryAdapter


def test_opaque_binary_adapter_is_explicitly_exact_byte_only():
    payload = b"TTL operational bridge artifact\x00\x01"
    result = OpaqueBinaryAdapter().inspect(payload, "application/octet-stream", "bridge.ex5")
    assert result.format_family == "OPAQUE_BINARY"
    assert result.semantic_comparison == "EXACT_BYTE_ONLY"
    assert result.components[0].content_sha256 == sha256(payload).hexdigest()
    assert result.components[0].metadata["inspection_mode"] == "EXACT_BYTE_ONLY"


def test_opaque_binary_rejects_recognized_structured_magic():
    with pytest.raises(ContentAdapterError, match="format-specific"):
        OpaqueBinaryAdapter().inspect(b"%PDF-1.7", "application/octet-stream", "payload.bin")
