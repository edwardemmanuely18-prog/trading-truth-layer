from __future__ import annotations

import hashlib
import sys
import types

import pytest

from app.services.feedback_centre_v1.attachments import (
    MAX_ATTACHMENT_BYTES,
    MAX_ATTACHMENT_BYTES_PER_ITEM,
    MAX_ATTACHMENTS_PER_ITEM,
    ClamAVNetworkScanner,
    FeedbackAttachmentInfected,
    FeedbackAttachmentScanError,
    FeedbackAttachmentStorageError,
    FeedbackAttachmentValidationError,
    UPLOAD_INTENT_TTL_SECONDS,
    validate_attachment_intent,
    validate_uploaded_attachment,
)
from app.services.feedback_centre_v1.attachment_storage import (
    S3FeedbackAttachmentStorage,
    build_feedback_attachment_runtime,
    preflight_feedback_attachment_runtime,
)


class _FakeSocket:
    def __init__(self, response: bytes):
        self.response = response
        self.sent: list[bytes] = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def settimeout(self, _seconds):
        return None

    def sendall(self, data: bytes):
        self.sent.append(data)

    def recv(self, _size: int) -> bytes:
        return self.response


def _clean_text_intent(content: bytes = b"hello"):
    return validate_attachment_intent(
        filename="notes.txt",
        media_type="text/plain",
        byte_length=len(content),
        sha256_hex=hashlib.sha256(content).hexdigest(),
    )


def test_attachment_policy_limits_match_approved_limits():
    assert MAX_ATTACHMENT_BYTES == 10 * 1024 * 1024
    assert MAX_ATTACHMENTS_PER_ITEM == 5
    assert MAX_ATTACHMENT_BYTES_PER_ITEM == 25 * 1024 * 1024
    assert UPLOAD_INTENT_TTL_SECONDS == 15 * 60


@pytest.mark.parametrize(
    "filename",
    ["../secret.txt", r"..\secret.txt", "/etc/passwd", "folder/file.txt", "bad\x00name.txt", ""],
)
def test_attachment_filename_rejects_paths_and_controlled_names(filename):
    with pytest.raises(FeedbackAttachmentValidationError, match="FILENAME_INVALID"):
        validate_attachment_intent(
            filename=filename,
            media_type="text/plain",
            byte_length=1,
            sha256_hex=hashlib.sha256(b"x").hexdigest(),
        )


def test_attachment_intent_accepts_approved_utf8_text():
    intent = _clean_text_intent()
    assert intent.filename == "notes.txt"
    assert intent.media_type == "text/plain"
    assert intent.byte_length == 5


@pytest.mark.parametrize(
    "kwargs,error_code",
    [
        (
            {"filename": "script.exe", "media_type": "application/octet-stream", "byte_length": 1},
            "TYPE_NOT_ALLOWED",
        ),
        (
            {"filename": "notes.txt", "media_type": "application/pdf", "byte_length": 1},
            "TYPE_NOT_ALLOWED",
        ),
        (
            {"filename": "notes.txt", "media_type": "text/plain", "byte_length": 10 * 1024 * 1024 + 1},
            "SIZE_LIMIT_EXCEEDED",
        ),
        (
            {"filename": "notes.txt", "media_type": "text/plain", "byte_length": 0},
            "SIZE_LIMIT_EXCEEDED",
        ),
    ],
)
def test_attachment_intent_rejects_unsupported_type_or_size(kwargs, error_code):
    with pytest.raises(FeedbackAttachmentValidationError, match=error_code):
        validate_attachment_intent(
            **kwargs,
            sha256_hex=hashlib.sha256(b"x").hexdigest(),
        )


def test_attachment_intent_rejects_invalid_digest():
    with pytest.raises(FeedbackAttachmentValidationError, match="DIGEST_INVALID"):
        validate_attachment_intent(
            filename="notes.txt",
            media_type="text/plain",
            byte_length=1,
            sha256_hex="not-a-digest",
        )


@pytest.mark.parametrize(
    "filename,media_type,content",
    [
        ("image.png", "image/png", b"\x89PNG\r\n\x1a\nbytes"),
        ("image.jpg", "image/jpeg", b"\xff\xd8\xffbytes"),
        ("image.webp", "image/webp", b"RIFF\x04\x00\x00\x00WEBPbytes"),
        ("file.pdf", "application/pdf", b"%PDF-1.7\nbody"),
        ("notes.txt", "text/plain", "hello".encode()),
        ("data.csv", "text/csv", "a,b\n1,2\n".encode()),
    ],
)
def test_attachment_content_sniffing_accepts_matching_type(filename, media_type, content):
    intent = validate_attachment_intent(
        filename=filename,
        media_type=media_type,
        byte_length=len(content),
        sha256_hex=hashlib.sha256(content).hexdigest(),
    )
    validate_uploaded_attachment(intent, content)


def test_attachment_content_rejects_digest_mismatch():
    intent = _clean_text_intent(b"hello")
    with pytest.raises(FeedbackAttachmentValidationError, match="DIGEST_MISMATCH"):
        validate_uploaded_attachment(intent, b"jello")


def test_attachment_content_rejects_mime_magic_mismatch():
    content = b"not a png"
    intent = validate_attachment_intent(
        filename="image.png",
        media_type="image/png",
        byte_length=len(content),
        sha256_hex=hashlib.sha256(content).hexdigest(),
    )
    with pytest.raises(FeedbackAttachmentValidationError, match="CONTENT_TYPE_MISMATCH"):
        validate_uploaded_attachment(intent, content)


def test_attachment_content_rejects_non_utf8_text():
    content = b"\xff\xfe\x00\x00"
    intent = validate_attachment_intent(
        filename="notes.txt",
        media_type="text/plain",
        byte_length=len(content),
        sha256_hex=hashlib.sha256(content).hexdigest(),
    )
    with pytest.raises(FeedbackAttachmentValidationError, match="CONTENT_TYPE_MISMATCH"):
        validate_uploaded_attachment(intent, content)


def test_clamav_health_check_uses_ping_protocol(monkeypatch):
    fake = _FakeSocket(b"PONG\x00")
    monkeypatch.setattr(
        "app.services.feedback_centre_v1.attachments.socket.create_connection",
        lambda *_args, **_kwargs: fake,
    )
    scanner = ClamAVNetworkScanner("clamav.internal")
    scanner.health_check()
    assert fake.sent == [b"zPING\x00"]


def test_clamav_scan_accepts_clean_instream_result(monkeypatch):
    fake = _FakeSocket(b"stream: OK\x00")
    monkeypatch.setattr(
        "app.services.feedback_centre_v1.attachments.socket.create_connection",
        lambda *_args, **_kwargs: fake,
    )
    ClamAVNetworkScanner("clamav.internal").scan(b"clean")
    assert fake.sent[0] == b"zINSTREAM\x00"
    assert fake.sent[-1] == b"\x00\x00\x00\x00"


def test_clamav_scan_rejects_infected_content(monkeypatch):
    fake = _FakeSocket(b"stream: Eicar-Test-Signature FOUND\x00")
    monkeypatch.setattr(
        "app.services.feedback_centre_v1.attachments.socket.create_connection",
        lambda *_args, **_kwargs: fake,
    )
    with pytest.raises(FeedbackAttachmentInfected, match="MALWARE_DETECTED"):
        ClamAVNetworkScanner("clamav.internal").scan(b"infected")


def test_clamav_scan_fails_closed_when_scanner_is_unavailable(monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise OSError("connection refused")

    monkeypatch.setattr(
        "app.services.feedback_centre_v1.attachments.socket.create_connection",
        unavailable,
    )
    with pytest.raises(FeedbackAttachmentScanError, match="SCANNER_UNAVAILABLE"):
        ClamAVNetworkScanner("clamav.internal").health_check()


class _FakeS3:
    def __init__(self, *, public=False, delete_error=False):
        self.public = public
        self.delete_error = delete_error
        self.calls = []
        self.deleted = []
        self.objects = {}

    def get_public_access_block(self, **_kwargs):
        return {
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "IgnorePublicAcls": True,
                "BlockPublicPolicy": not self.public,
                "RestrictPublicBuckets": True,
            }
        }

    def get_bucket_policy_status(self, **_kwargs):
        return {"PolicyStatus": {"IsPublic": self.public}}

    def get_bucket_acl(self, **_kwargs):
        return {"Grants": []}

    def get_bucket_versioning(self, **_kwargs):
        return {"Status": "Enabled"}

    def get_bucket_encryption(self, **_kwargs):
        return {
            "ServerSideEncryptionConfiguration": {
                "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]
            }
        }

    def get_object_lock_configuration(self, **_kwargs):
        return {"ObjectLockConfiguration": {"ObjectLockEnabled": "Disabled"}}

    def put_object(self, **kwargs):
        self.calls.append(("put", kwargs))
        self.objects[kwargs["Key"]] = kwargs["Body"]
        return {"VersionId": "quarantine-v1"}

    def copy_object(self, **kwargs):
        self.calls.append(("copy", kwargs))
        source_key = kwargs["CopySource"]["Key"]
        self.objects[kwargs["Key"]] = self.objects[source_key]
        return {"VersionId": "clean-v1"}

    def list_object_versions(self, **kwargs):
        self.calls.append(("list", kwargs))
        return {"Versions": [{"Key": kwargs["Prefix"], "VersionId": "v1"}], "DeleteMarkers": [], "IsTruncated": False}

    def delete_objects(self, **kwargs):
        self.deleted.extend(kwargs["Delete"]["Objects"])
        if self.delete_error:
            return {"Errors": [{"Key": kwargs["Delete"]["Objects"][0]["Key"], "Code": "AccessDenied"}]}
        for item in kwargs["Delete"]["Objects"]:
            self.objects.pop(item["Key"], None)
        return {}

    def get_object(self, **kwargs):
        payload = self.objects.get(kwargs["Key"], b"clean")

        class Body:
            def read(self):
                return payload
            def close(self):
                return None

        self.calls.append(("get", kwargs))
        return {"Body": Body()}


def _private_storage(client):
    return S3FeedbackAttachmentStorage(
        client,
        bucket_name="ttl-feedback-private",
        region_name="us-east-1",
        expected_bucket_owner="123456789012",
    )


def test_private_s3_adapter_checks_bucket_security_and_can_write_clean_and_delete():
    client = _FakeS3()
    storage = _private_storage(client)
    key = "feedback/quarantine/7/00000000-0000-4000-8000-000000000001/00000000-0000-4000-8000-000000000004"
    digest = hashlib.sha256(b"clean").hexdigest()
    assert storage.put_quarantine(key, b"clean", "text/plain", digest) == "quarantine-v1"
    clean_key = key.replace("feedback/quarantine/", "feedback/clean/", 1)
    assert storage.promote_clean(key, "quarantine-v1", clean_key) == "clean-v1"
    assert storage.get(clean_key, "clean-v1") == b"clean"
    assert client.deleted


def test_private_s3_adapter_rejects_public_bucket():
    with pytest.raises(FeedbackAttachmentStorageError, match="PUBLIC_ACCESS_NOT_BLOCKED"):
        _private_storage(_FakeS3(public=True))


def test_private_s3_adapter_rejects_quarantine_download():
    storage = _private_storage(_FakeS3())
    with pytest.raises(FeedbackAttachmentStorageError, match="NOT_CLEAN"):
        storage.get("feedback/quarantine/7/1/2")


def test_private_s3_adapter_rejects_storage_key_path_traversal():
    storage = _private_storage(_FakeS3())
    with pytest.raises(FeedbackAttachmentStorageError, match="STORAGE_KEY_INVALID"):
        storage.get("feedback/clean/7/../secret")


class _FakeB2(_FakeS3):
    def __init__(self, *, public=False, object_lock=False, encryption=True):
        super().__init__(public=public)
        self.object_lock = object_lock
        self.encryption = encryption

    def head_bucket(self, **_kwargs):
        return {}

    def get_bucket_acl(self, **_kwargs):
        if self.public:
            grants = [
                {
                    "Grantee": {"Type": "Group", "URI": "http://acs.amazonaws.com/groups/global/AllUsers"},
                    "Permission": "READ",
                }
            ]
        else:
            grants = [
                {
                    "Grantee": {"Type": "CanonicalUser", "ID": "b2-owner"},
                    "Permission": "FULL_CONTROL",
                }
            ]
        return {"Owner": {"ID": "b2-owner"}, "Grants": grants}

    def get_bucket_encryption(self, **_kwargs):
        if not self.encryption:
            return {"ServerSideEncryptionConfiguration": {"Rules": []}}
        return {
            "ServerSideEncryptionConfiguration": {
                "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]
            }
        }

    def get_object_lock_configuration(self, **_kwargs):
        return {
            "ObjectLockConfiguration": {
                "ObjectLockEnabled": "Enabled" if self.object_lock else "Disabled"
            }
        }


def _private_b2_storage(client):
    return S3FeedbackAttachmentStorage(
        client,
        bucket_name="ttl-feedback-b2-private",
        region_name="us-west-004",
        backblaze_b2=True,
    )


def test_backblaze_b2_adapter_never_uses_account_wide_head_bucket():
    class NoHeadBucket(_FakeB2):
        def head_bucket(self, **_kwargs):
            raise AssertionError("bucket-restricted key must not need HeadBucket/listAllBucketNames")

    storage = _private_b2_storage(NoHeadBucket())
    assert storage.backblaze_b2 is True


def test_backblaze_b2_adapter_accepts_private_owner_only_encrypted_versioned_bucket():
    client = _FakeB2()
    storage = _private_b2_storage(client)
    assert storage.provider_code == "BACKBLAZE_B2_FEEDBACK_PRIVATE_V1"
    result = storage.verify_write_read_delete()
    assert result == {
        "provider": "BACKBLAZE_B2_FEEDBACK_PRIVATE_V1",
        "private_bucket": "PASS",
        "versioned_write": "PASS",
        "read_after_write": "PASS",
        "versioned_delete": "PASS",
    }
    assert client.deleted


def test_backblaze_b2_adapter_rejects_public_bucket_acl():
    with pytest.raises(FeedbackAttachmentStorageError, match="BUCKET_ACL_IS_PUBLIC"):
        _private_b2_storage(_FakeB2(public=True))


def test_backblaze_b2_adapter_rejects_object_lock_and_default_retention():
    with pytest.raises(FeedbackAttachmentStorageError, match="OBJECT_LOCK_UNSUPPORTED"):
        _private_b2_storage(_FakeB2(object_lock=True))


def test_backblaze_b2_adapter_rejects_missing_default_encryption():
    with pytest.raises(FeedbackAttachmentStorageError, match="ENCRYPTION_REQUIRED"):
        _private_b2_storage(_FakeB2(encryption=False))


def test_attachment_runtime_refuses_activation_without_approved_retention_configuration():
    settings = types.SimpleNamespace(
        TTL_FEEDBACK_ATTACHMENT_UPLOAD_ENABLED=True,
        TTL_FEEDBACK_ATTACHMENT_STORAGE_BUCKET="ttl-feedback-private",
        TTL_FEEDBACK_ATTACHMENT_STORAGE_REGION="us-east-1",
        TTL_FEEDBACK_ATTACHMENT_EXPECTED_BUCKET_OWNER="123456789012",
        TTL_FEEDBACK_ATTACHMENT_RETENTION_POLICY_CODE=None,
        TTL_FEEDBACK_ATTACHMENT_RETENTION_DAYS=None,
        TTL_FEEDBACK_ATTACHMENT_CLAMAV_HOST="clamav.internal",
        TTL_FEEDBACK_ATTACHMENT_CLAMAV_PORT=3310,
        TTL_FEEDBACK_ATTACHMENT_CLAMAV_TIMEOUT_SECONDS=15.0,
    )
    with pytest.raises(Exception, match="FEEDBACK_ATTACHMENT_RETENTION_POLICY_INCOMPLETE"):
        build_feedback_attachment_runtime(settings)


def test_private_s3_adapter_fails_closed_when_delete_objects_returns_partial_errors():
    storage = _private_storage(_FakeS3(delete_error=True))
    with pytest.raises(FeedbackAttachmentStorageError, match="STORAGE_DELETE_FAILED"):
        storage.delete_all_versions(
            "feedback/clean/7/00000000-0000-4000-8000-000000000001/00000000-0000-4000-8000-000000000004"
        )


def test_attachment_runtime_preflight_reports_missing_infrastructure_without_enabling_uploads():
    settings = types.SimpleNamespace(
        TTL_FEEDBACK_ATTACHMENT_UPLOAD_ENABLED=False,
        TTL_FEEDBACK_ATTACHMENT_STORAGE_PROVIDER="BACKBLAZE_B2",
        TTL_FEEDBACK_ATTACHMENT_RETENTION_POLICY_CODE=None,
        TTL_FEEDBACK_ATTACHMENT_RETENTION_DAYS=None,
        TTL_FEEDBACK_ATTACHMENT_CLAMAV_HOST=None,
    )
    result = preflight_feedback_attachment_runtime(settings)
    assert result["upload_feature_flag"] == "DISABLED"
    assert result["storage"] == "NOT_CONFIGURED"
    assert result["scanner"] == "NOT_CONFIGURED"
    assert result["retention_policy"] == "NOT_CONFIGURED"
    assert result["runtime_ready"] == "BLOCKED"
