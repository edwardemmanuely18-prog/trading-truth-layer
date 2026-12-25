"""Dedicated private, deletable S3 storage for quarantined feedback attachments.

This adapter is intentionally separate from the immutable TTL evidence/artifact
store. It never creates public URLs and it refuses to start unless the bucket
is private, encrypted, versioned and does not enforce Object Lock retention.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from app.services.feedback_centre_v1.attachments import FeedbackAttachmentStorageError


_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")


class S3FeedbackAttachmentStorage:
    provider_code = "AWS_S3_FEEDBACK_PRIVATE_V1"

    def __init__(
        self,
        client: Any,
        *,
        bucket_name: str,
        region_name: str,
        expected_bucket_owner: str,
        verify_configuration: bool = True,
    ) -> None:
        bucket = str(bucket_name or "").strip()
        if not _BUCKET_RE.fullmatch(bucket) or ".." in bucket:
            raise ValueError("Feedback attachment bucket name is invalid")
        if not re.fullmatch(r"[a-z]{2}(?:-gov)?-[a-z]+(?:-[a-z]+)?-\d", str(region_name or "")):
            raise ValueError("Feedback attachment region is invalid")
        if not re.fullmatch(r"\d{12}", str(expected_bucket_owner or "")):
            raise ValueError("Feedback attachment expected bucket owner is invalid")
        self._client = client
        self.bucket_name = bucket
        self.region_name = region_name
        self.expected_bucket_owner = expected_bucket_owner
        if verify_configuration:
            self.verify_configuration()

    def _bucket_args(self) -> dict[str, str]:
        return {"Bucket": self.bucket_name, "ExpectedBucketOwner": self.expected_bucket_owner}

    def verify_configuration(self) -> None:
        try:
            block = self._client.get_public_access_block(**self._bucket_args())["PublicAccessBlockConfiguration"]
            if not all(bool(block.get(key)) for key in (
                "BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets"
            )):
                raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_PUBLIC_ACCESS_NOT_BLOCKED")

            policy_status = self._client.get_bucket_policy_status(**self._bucket_args())
            if bool(policy_status.get("PolicyStatus", {}).get("IsPublic")):
                raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_POLICY_IS_PUBLIC")

            acl = self._client.get_bucket_acl(**self._bucket_args())
            for grant in acl.get("Grants", []):
                grantee = grant.get("Grantee", {})
                if grantee.get("URI", "").endswith(("/AllUsers", "/AuthenticatedUsers")):
                    raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_ACL_IS_PUBLIC")

            versioning = self._client.get_bucket_versioning(**self._bucket_args())
            if versioning.get("Status") != "Enabled":
                raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_VERSIONING_REQUIRED")

            encryption = self._client.get_bucket_encryption(**self._bucket_args())
            rules = encryption.get("ServerSideEncryptionConfiguration", {}).get("Rules", [])
            algorithms = {
                rule.get("ApplyServerSideEncryptionByDefault", {}).get("SSEAlgorithm")
                for rule in rules
            }
            if not algorithms or not algorithms.issubset({"AES256", "aws:kms"}):
                raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_ENCRYPTION_REQUIRED")

            try:
                lock = self._client.get_object_lock_configuration(**self._bucket_args())
                lock_enabled = lock.get("ObjectLockConfiguration", {}).get("ObjectLockEnabled") == "Enabled"
                if lock_enabled:
                    raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_OBJECT_LOCK_UNSUPPORTED")
            except Exception as exc:
                code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
                if code not in {"ObjectLockConfigurationNotFoundError", "NoSuchObjectLockConfiguration"}:
                    if isinstance(exc, FeedbackAttachmentStorageError):
                        raise
                    raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_LOCK_CHECK_FAILED") from None
        except FeedbackAttachmentStorageError:
            raise
        except Exception:
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_PREFLIGHT_FAILED") from None

    @staticmethod
    def _validate_key(key: str) -> None:
        if (
            not isinstance(key, str)
            or not (key.startswith("feedback/quarantine/") or key.startswith("feedback/clean/"))
            or len(key) > 512 or "\\" in key or "\x00" in key
            or any(part in {"", ".", ".."} for part in key.split("/"))
        ):
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_KEY_INVALID")

    def put_quarantine(self, key: str, content: bytes, media_type: str, sha256_hex: str) -> str | None:
        self._validate_key(key)
        if not key.startswith("feedback/quarantine/"):
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_QUARANTINE_KEY_REQUIRED")
        if hashlib.sha256(content).hexdigest() != sha256_hex:
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_DIGEST_MISMATCH")
        try:
            response = self._client.put_object(
                **self._bucket_args(),
                Key=key,
                Body=content,
                ContentLength=len(content),
                ContentType="application/octet-stream",
                ContentDisposition="attachment",
                CacheControl="private, no-store",
                IfNoneMatch="*",
                Metadata={"sha256": sha256_hex, "declared-media-type": media_type},
            )
            version_id = response.get("VersionId")
            if not version_id:
                raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_VERSION_REQUIRED")
            return version_id
        except FeedbackAttachmentStorageError:
            raise
        except Exception:
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_WRITE_FAILED") from None

    def promote_clean(self, quarantine_key: str, version_id: str | None, clean_key: str) -> str | None:
        self._validate_key(quarantine_key)
        self._validate_key(clean_key)
        if not quarantine_key.startswith("feedback/quarantine/") or not clean_key.startswith("feedback/clean/"):
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_CLEAN_PROMOTION_KEY_INVALID")
        try:
            copy_source: dict[str, str] = {"Bucket": self.bucket_name, "Key": quarantine_key}
            if version_id:
                copy_source["VersionId"] = version_id
            response = self._client.copy_object(
                **self._bucket_args(),
                Key=clean_key,
                CopySource=copy_source,
                MetadataDirective="COPY",
            )
            clean_version = response.get("VersionId")
            if not clean_version:
                raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_VERSION_REQUIRED")
            self.delete_all_versions(quarantine_key)
            return clean_version
        except FeedbackAttachmentStorageError:
            try:
                self.delete_all_versions(clean_key)
            except FeedbackAttachmentStorageError:
                # The database remains QUARANTINED and the clean key is never
                # advertised; the expiry cleanup worker retries storage deletion.
                pass
            raise
        except Exception:
            # Never advertise a clean key if promotion or quarantine removal failed.
            try:
                self.delete_all_versions(clean_key)
            except FeedbackAttachmentStorageError:
                pass
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_CLEAN_PROMOTION_FAILED") from None

    def get(self, key: str, version_id: str | None = None) -> bytes:
        self._validate_key(key)
        if not key.startswith("feedback/clean/"):
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_NOT_CLEAN")
        try:
            args = {**self._bucket_args(), "Key": key}
            if version_id:
                args["VersionId"] = version_id
            response = self._client.get_object(**args)
            body = response["Body"]
            try:
                return body.read()
            finally:
                close = getattr(body, "close", None)
                if callable(close):
                    close()
        except Exception:
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_READ_FAILED") from None

    def delete_all_versions(self, key: str) -> None:
        self._validate_key(key)
        try:
            args: dict[str, Any] = {**self._bucket_args(), "Prefix": key}
            while True:
                response = self._client.list_object_versions(**args)
                objects = [
                    {"Key": item["Key"], "VersionId": item["VersionId"]}
                    for item in response.get("Versions", []) + response.get("DeleteMarkers", [])
                    if item.get("Key") == key and item.get("VersionId")
                ]
                if objects:
                    for offset in range(0, len(objects), 1000):
                        result = self._client.delete_objects(
                            **self._bucket_args(),
                            Delete={"Objects": objects[offset:offset + 1000], "Quiet": True},
                        )
                        if result.get("Errors"):
                            raise FeedbackAttachmentStorageError(
                                "FEEDBACK_ATTACHMENT_STORAGE_DELETE_FAILED"
                            )
                if not response.get("IsTruncated"):
                    break
                args["KeyMarker"] = response.get("NextKeyMarker")
                args["VersionIdMarker"] = response.get("NextVersionIdMarker")
        except Exception:
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_DELETE_FAILED") from None


def build_feedback_attachment_storage(settings):
    """Build private attachment storage independently of the new-upload switch."""
    from app.services.feedback_centre_v1.attachments import FeedbackAttachmentUnavailable

    required = {
        "bucket": settings.TTL_FEEDBACK_ATTACHMENT_STORAGE_BUCKET,
        "region": settings.TTL_FEEDBACK_ATTACHMENT_STORAGE_REGION,
        "expected_bucket_owner": settings.TTL_FEEDBACK_ATTACHMENT_EXPECTED_BUCKET_OWNER,
    }
    if any(value in (None, "") for value in required.values()):
        raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_STORAGE_CONFIGURATION_INCOMPLETE")
    try:
        import boto3
        client = boto3.client("s3", region_name=required["region"])
    except Exception:
        raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_STORAGE_PROVIDER_UNAVAILABLE") from None
    return S3FeedbackAttachmentStorage(
        client,
        bucket_name=required["bucket"],
        region_name=required["region"],
        expected_bucket_owner=required["expected_bucket_owner"],
        verify_configuration=True,
    )


def build_feedback_attachment_runtime(settings):
    """Build and preflight isolated private storage plus ClamAV; fail closed."""
    from app.services.feedback_centre_v1.attachments import ClamAVNetworkScanner, FeedbackAttachmentUnavailable

    if not settings.TTL_FEEDBACK_ATTACHMENT_UPLOAD_ENABLED:
        raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_UPLOAD_DISABLED")
    required = {
        "bucket": settings.TTL_FEEDBACK_ATTACHMENT_STORAGE_BUCKET,
        "region": settings.TTL_FEEDBACK_ATTACHMENT_STORAGE_REGION,
        "expected_bucket_owner": settings.TTL_FEEDBACK_ATTACHMENT_EXPECTED_BUCKET_OWNER,
        "retention_policy_code": settings.TTL_FEEDBACK_ATTACHMENT_RETENTION_POLICY_CODE,
        "retention_days": settings.TTL_FEEDBACK_ATTACHMENT_RETENTION_DAYS,
        "clamav_host": settings.TTL_FEEDBACK_ATTACHMENT_CLAMAV_HOST,
    }
    if any(value in (None, "") for value in required.values()):
        raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_CONFIGURATION_INCOMPLETE")
    if (
        isinstance(required["retention_days"], bool)
        or not isinstance(required["retention_days"], int)
        or not 1 <= required["retention_days"] <= 36500
    ):
        raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_RETENTION_POLICY_INVALID")
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{1,63}", str(required["retention_policy_code"])):
        raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_RETENTION_POLICY_INVALID")

    try:
        import boto3
        client = boto3.client("s3", region_name=required["region"])
    except Exception:
        raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_STORAGE_PROVIDER_UNAVAILABLE") from None

    storage = S3FeedbackAttachmentStorage(
        client,
        bucket_name=required["bucket"],
        region_name=required["region"],
        expected_bucket_owner=required["expected_bucket_owner"],
        verify_configuration=True,
    )
    scanner = ClamAVNetworkScanner(
        settings.TTL_FEEDBACK_ATTACHMENT_CLAMAV_HOST,
        settings.TTL_FEEDBACK_ATTACHMENT_CLAMAV_PORT,
        settings.TTL_FEEDBACK_ATTACHMENT_CLAMAV_TIMEOUT_SECONDS,
    )
    return storage, scanner, str(required["retention_policy_code"]), int(required["retention_days"])
