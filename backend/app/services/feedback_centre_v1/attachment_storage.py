"""Dedicated private, deletable storage for Feedback Centre attachments.

The preferred backend is a dedicated Backblaze B2 private bucket using the
S3-compatible API. It must have a bucket-restricted application key and must
not reuse the immutable artifact-integrity bucket or its credentials.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
from typing import Any
from uuid import uuid4

from app.services.feedback_centre_v1.attachments import (
    ClamAVNetworkScanner,
    FeedbackAttachmentScanError,
    FeedbackAttachmentStorageError,
    FeedbackAttachmentUnavailable,
)


_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
_B2_REGION_RE = re.compile(r"^[a-z]{2}-[a-z]+-\d{3}$")
_RETENTION_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{1,63}$")


class S3FeedbackAttachmentStorage:
    provider_code = "S3_FEEDBACK_PRIVATE_V1"

    def __init__(
        self,
        client: Any,
        *,
        bucket_name: str,
        region_name: str,
        expected_bucket_owner: str | None = None,
        backblaze_b2: bool = False,
        verify_configuration: bool = True,
    ) -> None:
        bucket = str(bucket_name or "").strip()
        if not _BUCKET_RE.fullmatch(bucket) or ".." in bucket:
            raise ValueError("Feedback attachment bucket name is invalid")
        if not re.fullmatch(r"[a-z]{2}(?:-gov)?-[a-z]+(?:-[a-z]+)?-\d{1,3}", str(region_name or "")):
            raise ValueError("Feedback attachment region is invalid")
        if backblaze_b2 and not _B2_REGION_RE.fullmatch(str(region_name or "")):
            raise ValueError("Backblaze B2 region must use the account region code")
        if not backblaze_b2 and not re.fullmatch(r"\d{12}", str(expected_bucket_owner or "")):
            raise ValueError("AWS feedback attachment expected bucket owner is invalid")
        self._client = client
        self.bucket_name = bucket
        self.region_name = region_name
        self.expected_bucket_owner = expected_bucket_owner
        self.backblaze_b2 = bool(backblaze_b2)
        self.provider_code = "BACKBLAZE_B2_FEEDBACK_PRIVATE_V1" if self.backblaze_b2 else "AWS_S3_FEEDBACK_PRIVATE_V1"
        if verify_configuration:
            self.verify_configuration()

    def _bucket_args(self) -> dict[str, str]:
        args = {"Bucket": self.bucket_name}
        if not self.backblaze_b2 and self.expected_bucket_owner:
            args["ExpectedBucketOwner"] = self.expected_bucket_owner
        return args

    @staticmethod
    def _reject_public_acl(grants: list[dict[str, Any]]) -> None:
        for grant in grants:
            grantee = grant.get("Grantee", {})
            uri = str(grantee.get("URI", ""))
            if uri.endswith(("/AllUsers", "/AuthenticatedUsers")):
                raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_ACL_IS_PUBLIC")

    def _verify_object_lock_disabled(self) -> None:
        try:
            lock = self._client.get_object_lock_configuration(**self._bucket_args())
            enabled = lock.get("ObjectLockConfiguration", {}).get("ObjectLockEnabled") == "Enabled"
            if enabled:
                raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_OBJECT_LOCK_UNSUPPORTED")
        except Exception as exc:
            code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
            if code not in {"ObjectLockConfigurationNotFoundError", "NoSuchObjectLockConfiguration"}:
                if isinstance(exc, FeedbackAttachmentStorageError):
                    raise
                raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_LOCK_CHECK_FAILED") from None

    def verify_configuration(self) -> None:
        try:
            if self.backblaze_b2:
                # B2 S3 compatibility uses bucket-level private/public ACLs;
                # its buckets are versioned by default and use SSE-B2 AES256.
                # Avoid HeadBucket: B2 bucket-restricted keys need not expose
                # the account-wide listAllBucketNames capability.
                acl = self._client.get_bucket_acl(**self._bucket_args())
                grants = acl.get("Grants", [])
                self._reject_public_acl(grants)
                if len(grants) != 1:
                    raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_ACL_NOT_PRIVATE_OWNER_ONLY")
                owner_grant = grants[0]
                owner = acl.get("Owner", {}).get("ID")
                grantee = owner_grant.get("Grantee", {})
                if (
                    grantee.get("Type") not in {"CanonicalUser", None}
                    or owner_grant.get("Permission") != "FULL_CONTROL"
                    or (owner and grantee.get("ID") != owner)
                ):
                    raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_ACL_NOT_PRIVATE_OWNER_ONLY")
                versioning = self._client.get_bucket_versioning(**self._bucket_args())
                if versioning.get("Status") != "Enabled":
                    raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_VERSIONING_REQUIRED")
                encryption = self._client.get_bucket_encryption(**self._bucket_args())
                rules = encryption.get("ServerSideEncryptionConfiguration", {}).get("Rules", [])
                algorithms = {
                    rule.get("ApplyServerSideEncryptionByDefault", {}).get("SSEAlgorithm")
                    for rule in rules
                }
                if not algorithms or algorithms != {"AES256"}:
                    raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_ENCRYPTION_REQUIRED")
                self._verify_object_lock_disabled()
                return

            block = self._client.get_public_access_block(**self._bucket_args())["PublicAccessBlockConfiguration"]
            if not all(bool(block.get(key)) for key in (
                "BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets"
            )):
                raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_PUBLIC_ACCESS_NOT_BLOCKED")
            policy_status = self._client.get_bucket_policy_status(**self._bucket_args())
            if bool(policy_status.get("PolicyStatus", {}).get("IsPublic")):
                raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_POLICY_IS_PUBLIC")
            acl = self._client.get_bucket_acl(**self._bucket_args())
            self._reject_public_acl(acl.get("Grants", []))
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
            self._verify_object_lock_disabled()
        except FeedbackAttachmentStorageError:
            raise
        except Exception:
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_BUCKET_PREFLIGHT_FAILED") from None

    @staticmethod
    def _validate_key(key: str) -> None:
        if (
            not isinstance(key, str)
            or not (
                key.startswith("feedback/quarantine/")
                or key.startswith("feedback/clean/")
            )
            or len(key) > 512
            or "\\" in key
            or "\x00" in key
            or any(part in {"", ".", ".."} for part in key.split("/"))
        ):
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_KEY_INVALID")

    def put_quarantine(self, key: str, content: bytes, media_type: str, sha256_hex: str) -> str:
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

    def promote_clean(self, quarantine_key: str, version_id: str | None, clean_key: str) -> str:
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
                # Keep the database quarantined; the governed expiry worker retries.
                pass
            raise
        except Exception:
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
                            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_DELETE_FAILED")
                if not response.get("IsTruncated"):
                    break
                args["KeyMarker"] = response.get("NextKeyMarker")
                args["VersionIdMarker"] = response.get("NextVersionIdMarker")
        except Exception:
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_DELETE_FAILED") from None

    def verify_write_read_delete(self) -> dict[str, str]:
        """Exercise the exact private write/read/version/delete path with a disposable object."""
        nonce = uuid4().hex
        quarantine_key = f"feedback/quarantine/runtime-preflight/{nonce}"
        clean_key = f"feedback/clean/runtime-preflight/{nonce}"
        content = b"TTL-FEEDBACK-ATTACHMENT-PREFLIGHT-V1:" + secrets.token_bytes(32)
        digest = hashlib.sha256(content).hexdigest()
        clean_created = False
        try:
            version = self.put_quarantine(quarantine_key, content, "application/octet-stream", digest)
            clean_version = self.promote_clean(quarantine_key, version, clean_key)
            clean_created = True
            observed = self.get(clean_key, clean_version)
            if observed != content:
                raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_ROUND_TRIP_MISMATCH")
            self.delete_all_versions(clean_key)
            clean_created = False
            return {
                "provider": self.provider_code,
                "private_bucket": "PASS",
                "versioned_write": "PASS",
                "read_after_write": "PASS",
                "versioned_delete": "PASS",
            }
        except FeedbackAttachmentStorageError:
            raise
        except Exception:
            raise FeedbackAttachmentStorageError("FEEDBACK_ATTACHMENT_STORAGE_ROUND_TRIP_FAILED") from None
        finally:
            # Best-effort cleanup never converts a failed acceptance probe into success.
            try:
                self.delete_all_versions(quarantine_key)
            except FeedbackAttachmentStorageError:
                pass
            if clean_created:
                try:
                    self.delete_all_versions(clean_key)
                except FeedbackAttachmentStorageError:
                    pass


def _setting_secret(value: Any) -> str:
    getter = getattr(value, "get_secret_value", None)
    if callable(getter):
        return str(getter())
    return str(value or "")


def _build_feedback_attachment_storage(settings):
    provider = str(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_STORAGE_PROVIDER", "BACKBLAZE_B2") or "").strip().upper()
    try:
        import boto3
        from botocore.config import Config
    except Exception:
        raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_STORAGE_PROVIDER_UNAVAILABLE") from None

    if provider == "BACKBLAZE_B2":
        bucket = str(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_B2_BUCKET", "") or "").strip()
        region = str(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_B2_REGION", "") or "").strip()
        endpoint = str(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_B2_ENDPOINT_URL", "") or "").strip().rstrip("/")
        key_id = str(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_B2_APPLICATION_KEY_ID", "") or "").strip()
        key_secret = _setting_secret(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_B2_APPLICATION_KEY", None)).strip()
        key_bucket = str(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_B2_KEY_BUCKET", "") or "").strip()
        key_prefix = str(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_B2_KEY_NAME_PREFIX", "") or "").strip()
        required = (bucket, region, endpoint, key_id, key_secret, key_bucket, key_prefix)
        if any(not value for value in required):
            raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_B2_CONFIGURATION_INCOMPLETE")
        if not _B2_REGION_RE.fullmatch(region):
            raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_B2_REGION_INVALID")
        expected_endpoint = f"https://s3.{region}.backblazeb2.com"
        if endpoint != expected_endpoint:
            raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_B2_ENDPOINT_MISMATCH")
        if key_bucket != bucket:
            raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_B2_KEY_BUCKET_SCOPE_MISMATCH")
        if key_prefix != "feedback/":
            raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_B2_KEY_PREFIX_SCOPE_MISMATCH")

        artifact_bucket = os.environ.get("TTL_ARTIFACT_INTEGRITY_B2_BUCKET", "").strip()
        artifact_key_id = os.environ.get("TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY_ID", "").strip()
        artifact_key = os.environ.get("TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY", "")
        if artifact_bucket and bucket == artifact_bucket:
            raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_B2_BUCKET_MUST_BE_SEPARATE_FROM_IMMUTABLE_ARTIFACT_BUCKET")
        if artifact_key_id and key_id == artifact_key_id:
            raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_B2_KEY_MUST_BE_SEPARATE_FROM_IMMUTABLE_ARTIFACT_KEY")
        if artifact_key and secrets.compare_digest(key_secret, artifact_key):
            raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_B2_KEY_MUST_BE_SEPARATE_FROM_IMMUTABLE_ARTIFACT_KEY")

        try:
            session = boto3.session.Session()
            client = session.client(
                "s3",
                endpoint_url=endpoint,
                region_name=region,
                aws_access_key_id=key_id,
                aws_secret_access_key=key_secret,
                config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
            )
        except Exception:
            raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_STORAGE_PROVIDER_UNAVAILABLE") from None
        return S3FeedbackAttachmentStorage(
            client,
            bucket_name=bucket,
            region_name=region,
            backblaze_b2=True,
            verify_configuration=True,
        )

    if provider == "AWS_S3":
        bucket = str(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_STORAGE_BUCKET", "") or "").strip()
        region = str(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_STORAGE_REGION", "") or "").strip()
        expected_owner = str(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_EXPECTED_BUCKET_OWNER", "") or "").strip()
        if not bucket or not region or not expected_owner:
            raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_AWS_S3_CONFIGURATION_INCOMPLETE")
        try:
            client = boto3.client("s3", region_name=region)
        except Exception:
            raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_STORAGE_PROVIDER_UNAVAILABLE") from None
        return S3FeedbackAttachmentStorage(
            client,
            bucket_name=bucket,
            region_name=region,
            expected_bucket_owner=expected_owner,
            verify_configuration=True,
        )

    raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_STORAGE_PROVIDER_UNSUPPORTED")


def _retention_configuration(settings) -> tuple[str, int]:
    policy_code = str(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_RETENTION_POLICY_CODE", "") or "").strip()
    retention_days = getattr(settings, "TTL_FEEDBACK_ATTACHMENT_RETENTION_DAYS", None)
    if not policy_code or isinstance(retention_days, bool) or not isinstance(retention_days, int):
        raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_RETENTION_POLICY_INCOMPLETE")
    if not _RETENTION_CODE_RE.fullmatch(policy_code) or not 1 <= retention_days <= 36500:
        raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_RETENTION_POLICY_INVALID")
    return policy_code, retention_days


def build_feedback_attachment_storage(settings):
    """Build private attachment storage independently of the new-upload switch."""
    return _build_feedback_attachment_storage(settings)


def preflight_feedback_attachment_runtime(settings) -> dict[str, str]:
    """Readiness probe; performs a disposable private-storage round trip and ClamAV PING.

    Does not enable uploads and never prints endpoint credentials or file content.
    """
    result: dict[str, str] = {
        "upload_feature_flag": "ENABLED" if bool(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_UPLOAD_ENABLED", False)) else "DISABLED",
        "storage": "NOT_CONFIGURED",
        "scanner": "NOT_CONFIGURED",
        "retention_policy": "NOT_CONFIGURED",
    }
    storage = None
    try:
        storage = _build_feedback_attachment_storage(settings)
        result.update({f"storage_{key}": value for key, value in storage.verify_write_read_delete().items()})
        result["storage"] = "PASS"
    except FeedbackAttachmentUnavailable:
        result["storage"] = "NOT_CONFIGURED"
    except FeedbackAttachmentStorageError:
        result["storage"] = "FAIL"

    host = str(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_CLAMAV_HOST", "") or "").strip()
    if host:
        try:
            scanner = ClamAVNetworkScanner(
                host,
                getattr(settings, "TTL_FEEDBACK_ATTACHMENT_CLAMAV_PORT", 3310),
                getattr(settings, "TTL_FEEDBACK_ATTACHMENT_CLAMAV_TIMEOUT_SECONDS", 15.0),
            )
            scanner.health_check()
            scanner.scan(b"TTL Feedback Centre scanner acceptance probe v1\\n")
            result["scanner"] = "PASS"
        except (FeedbackAttachmentScanError, ValueError):
            result["scanner"] = "FAIL"

    try:
        _retention_configuration(settings)
        result["retention_policy"] = "PASS"
    except FeedbackAttachmentUnavailable:
        result["retention_policy"] = "NOT_CONFIGURED"

    result["runtime_ready"] = (
        "PASS"
        if result["storage"] == "PASS"
        and result["scanner"] == "PASS"
        and result["retention_policy"] == "PASS"
        else "BLOCKED"
    )
    return result


def build_feedback_attachment_runtime(settings):
    """Build and preflight isolated private storage plus ClamAV; fail closed."""
    if not bool(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_UPLOAD_ENABLED", False)):
        raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_UPLOAD_DISABLED")
    policy_code, retention_days = _retention_configuration(settings)
    scanner_host = str(getattr(settings, "TTL_FEEDBACK_ATTACHMENT_CLAMAV_HOST", "") or "").strip()
    if not scanner_host:
        raise FeedbackAttachmentUnavailable("FEEDBACK_ATTACHMENT_SCANNER_CONFIGURATION_INCOMPLETE")
    scanner = ClamAVNetworkScanner(
        scanner_host,
        getattr(settings, "TTL_FEEDBACK_ATTACHMENT_CLAMAV_PORT", 3310),
        getattr(settings, "TTL_FEEDBACK_ATTACHMENT_CLAMAV_TIMEOUT_SECONDS", 15.0),
    )
    storage = _build_feedback_attachment_storage(settings)
    return storage, scanner, policy_code, retention_days
