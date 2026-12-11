from hashlib import sha256

import pytest

from app.services.reporting_v2.storage import LocalArtifactStorage


def test_local_storage_round_trip_and_hash(tmp_path):
    storage = LocalArtifactStorage(tmp_path)
    content = b"%PDF-1.4 synthetic artifact"
    receipt = storage.put("reports/RPT-001/1.0.0/report.pdf", content, "application/pdf")
    assert storage.get(receipt.key) == content
    assert receipt.sha256 == sha256(content).hexdigest()
    assert receipt.byte_length == len(content)
    assert storage.verify(receipt.key, receipt.sha256)


def test_local_storage_does_not_overwrite_existing_key(tmp_path):
    storage = LocalArtifactStorage(tmp_path)
    storage.put("reports/RPT-001/report.pdf", b"first", "application/pdf")
    with pytest.raises(FileExistsError):
        storage.put("reports/RPT-001/report.pdf", b"second", "application/pdf")
    assert storage.get("reports/RPT-001/report.pdf") == b"first"


@pytest.mark.parametrize("key", ["../escape.pdf", "/absolute.pdf", "C:/escape.pdf", "a\\..\\escape.pdf", "a/../../b.pdf", "reports/a:b.pdf", "reports/CON/report.pdf"])
def test_local_storage_rejects_unsafe_keys(tmp_path, key):
    storage = LocalArtifactStorage(tmp_path)
    with pytest.raises(ValueError):
        storage.put(key, b"payload", "application/pdf")


def test_local_storage_delete_is_explicit(tmp_path):
    storage = LocalArtifactStorage(tmp_path)
    storage.put("reports/RPT-001/report.pdf", b"data", "application/pdf")
    storage.delete("reports/RPT-001/report.pdf")
    with pytest.raises(FileNotFoundError):
        storage.get("reports/RPT-001/report.pdf")


def test_local_storage_rejects_symlink_target(tmp_path):
    storage = LocalArtifactStorage(tmp_path / "store")
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    link = tmp_path / "store" / "linked.txt"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is unavailable on this platform")
    with pytest.raises(ValueError, match="symbolic link"):
        storage.get("linked.txt")
