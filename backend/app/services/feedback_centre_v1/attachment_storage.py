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
        if not re.fullmatch(r"[a-z]{2}(?:-gov)?-[a-z]+-\d", str(region_name or "")):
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
            if not rules:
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
            not isinstance(key, str) or not key.startswith("feedback/quarantine/")
            or len(key) > 512 or "\\" in key or "\x00" in key
            or any(part in {"", ".", ".."} for part in key.split("/"))
        ):
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_KEY_INVALID")

    def put_quarantine(self, key: str, content: bytes, media_type: str, sha256_hex: str) -> None:
        self._validate_key(key)
        if hashlib.sha256(content).hexdigest() != sha256_hex:
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_DIGEST_MISMATCH")
        try:
            self._client.put_object(
                **self._bucket_args(),
                Key=key,
                Body=content,
                ContentLength=len(content),
                ContentType="application/octet-stream",
                ContentDisposition="attachment",
                CacheControl="private, no-store",
                ServerSideEncryption="AES256",
                Metadata={"sha256": sha256_hex, "declared-media-type": media_type},
            )
        except Exception:
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_WRITE_FAILED") from None

    def get(self, key: str) -> bytes:
        self._validate_key(key)
        try:
            response = self._client.get_object(**self._bucket_args(), Key=key)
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
                        self._client.delete_objects(
                            **self._bucket_args(),
                            Delete={"Objects": objects[offset:offset + 1000], "Quiet": True},
                        )
                if not response.get("IsTruncated"):
                    break
                args["KeyMarker"] = response.get("NextKeyMarker")
                args["VersionIdMarker"] = response.get("NextVersionIdMarker")
        except Exception:
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_DELETE_FAILED") from None
