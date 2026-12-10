from __future__ import annotations

import pytest

from app.services.artifact_integrity_v2.content_adapter_registry import ContentAdapterRegistry
from app.services.artifact_integrity_v2.content_adapters import ContentAdapterError, UnsupportedContentType


def test_registry_dispatches_supported_format_families():
    registry = ContentAdapterRegistry()
    cases = [
        (b'{"a":1}', "application/json", "data.json", "JSON"),
        (b"a,b\n1,2\n", "text/csv", "data.csv", "CSV"),
        (b"<a><b>text</b></a>", "application/xml", "data.xml", "XML"),
        (b"operational", "application/octet-stream", "terminal.ex5", "OPAQUE_BINARY"),
    ]
    for payload, media_type, filename, expected in cases:
        assert registry.inspect(payload, media_type, filename).format_family == expected


def test_registry_rejects_extension_mime_conflict():
    registry = ContentAdapterRegistry()
    with pytest.raises(ContentAdapterError, match="conflicts"):
        registry.inspect(b"%PDF-1.7", "application/zip", "report.pdf")


def test_registry_does_not_fallback_unknown_mime_to_opaque():
    registry = ContentAdapterRegistry()
    with pytest.raises(UnsupportedContentType):
        registry.inspect(b"some bytes", "application/x-unknown", "payload.unknown")


def test_registry_rejects_unsafe_filename():
    registry = ContentAdapterRegistry()
    with pytest.raises(ContentAdapterError, match="leaf filename"):
        registry.inspect(b"{}", "application/json", "../payload.json")


def test_registry_dispatches_vendor_json_and_xml_media_types():
    registry = ContentAdapterRegistry()
    assert registry.inspect(b'{"claim id":"CLM-01"}', "application/vnd.ttl.claim+json", "claim.json").format_family == "JSON"
    assert registry.inspect(b"<claim/>", "application/vnd.ttl.claim+xml", "claim.xml").format_family == "XML"
