from __future__ import annotations

import io
import zipfile
import warnings

import pytest

from app.services.artifact_integrity_v2.content_adapters import (
    AdapterLimits,
    ContentSecurityError,
    ZipAdapter,
)


def _zip(entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries:
            archive.writestr(name, content)
    return buffer.getvalue()


def test_zip_adapter_fingerprints_each_member_and_directory():
    result = ZipAdapter().inspect(
        _zip([("docs/", b""), ("docs/report.txt", b"Approved text"), ("data.json", b'{"x":1}')]),
        "application/zip", "bundle.zip",
    )
    assert result.archive_member_count == 3
    assert len(result.components) == 3
    assert any(c.component_type == "ZIP_DIRECTORY" for c in result.components)
    assert any(c.component_type == "ZIP_MEMBER" and c.component_path == "docs/report.txt" for c in result.components)


def test_zip_adapter_rejects_traversal_and_duplicate_members():
    with pytest.raises(ContentSecurityError, match="traversal"):
        ZipAdapter().inspect(_zip([("../escape.txt", b"no")]), "application/zip", "bad.zip")
    buffer = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("same.txt", b"a")
            archive.writestr("same.txt", b"b")
    with pytest.raises(ContentSecurityError, match="duplicate"):
        ZipAdapter().inspect(buffer.getvalue(), "application/zip", "duplicate.zip")


def test_zip_adapter_enforces_decompression_limits():
    payload = _zip([("large.txt", b"A" * 10_000)])
    limits = AdapterLimits(max_archive_member_bytes=100, max_archive_total_uncompressed_bytes=200)
    with pytest.raises(ContentSecurityError, match="member exceeds"):
        ZipAdapter(limits).inspect(payload, "application/zip", "large.zip")


def test_zip_adapter_rejects_signature_mismatch():
    with pytest.raises(ValueError, match="signature"):
        ZipAdapter().inspect(b"not a zip", "application/zip", "fake.zip")
