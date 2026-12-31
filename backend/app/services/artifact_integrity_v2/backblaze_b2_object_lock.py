"""Backblaze B2 S3-compatible Object Lock adapter for TTL Artifact Integrity.

Each pointer pins an opaque B2 S3 VersionId. B2's versioned object model keeps
prior versions distinct; COMPLIANCE Object Lock protects each uploaded version.
This adapter intentionally has no delete operation and fails closed when bucket
retention, versioning, ACL, lifecycle or per-object retention cannot be verified.
"""
from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Any

from .preservation_store import (
    ImmutableBlobStore,
    PreservationObjectExists,
    PreservationStorageError,
    StorageCapabilities,
    StoredObjectVersion,
)


_VERSION_PREFIX = "b2v1-"
_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9-]{4,61}[a-z0-9]$")
_REGION_RE = re.compile(r"^[a-z]{2,3}-[a-z0-9-]+-\d{3}$")


def _error_fields(exc: Exception) -> tuple[str, int | None]:
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return "", None
    err = response.get("Error")
    meta = response.get("ResponseMetadata")
    code = str(err.get("Code", "")) if isinstance(err, dict) else ""
    status = meta.get("HTTPStatusCode") if isinstance(meta, dict) else None
    try:
        status = int(status) if status is not None else None
    except (TypeError, ValueError):
        status = None
    return code, status


def _is_missing_object(exc: Exception) -> bool:
    code, status = _error_fields(exc)
    # Do not interpret an arbitrary 404 (including hidden authorization errors)
    # as absence; only the S3 missing-object response is safe to treat as absent.
    return code in {"NoSuchKey", "NotFound", "404"} and status in {None, 404}


def _encode_version_id(version_id: str) -> str:
    if not isinstance(version_id, str) or not version_id.strip() or version_id == "null":
        raise PreservationStorageError("Backblaze B2 did not return a concrete object VersionId")
    token = _VERSION_PREFIX + base64.urlsafe_b64encode(version_id.encode("utf-8")).decode("ascii").rstrip("=")
    if len(token) > 256:
        raise PreservationStorageError("Backblaze B2 VersionId exceeds TTL's reference length limit")
    return token


def _decode_version_id(token: str) -> str:
    if not isinstance(token, str) or not token.startswith(_VERSION_PREFIX):
        raise PreservationStorageError("Backblaze B2 immutable version pointer is malformed")
    encoded = token[len(_VERSION_PREFIX):]
    if not encoded or re.fullmatch(r"[A-Za-z0-9_-]+", encoded) is None:
        raise PreservationStorageError("Backblaze B2 immutable version pointer is malformed")
    try:
        padded = encoded + "=" * (-len(encoded) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", errors="strict")
    except Exception:
        raise PreservationStorageError("Backblaze B2 immutable version pointer is malformed") from None
    if not decoded or decoded == "null":
        raise PreservationStorageError("Backblaze B2 VersionId is not versioned")
    return decoded


class BackblazeB2ObjectLockBlobStore(ImmutableBlobStore):
    """B2 Object Lock store; logical workspace boundaries remain in TTL object keys."""

    provider_id = "BACKBLAZE_B2_OBJECT_LOCK_V1"

    def __init__(
        self,
        s3_client: Any,
        *,
        bucket_name: str,
        region_name: str,
        retention_days: int,
        verify_bucket_configuration: bool = True,
    ) -> None:
        bucket = str(bucket_name or "").strip()
        if not _BUCKET_RE.fullmatch(bucket) or bucket.startswith("b2-") or ".." in bucket:
            raise ValueError("bucket_name must be a lowercase Backblaze B2 bucket name (6-63 characters, letters, digits and hyphens)")
        region = str(region_name or "").strip()
        if not _REGION_RE.fullmatch(region):
            raise ValueError("region_name must be an explicit Backblaze B2 region such as us-west-004")
        if isinstance(retention_days, bool) or not isinstance(retention_days, int) or not 1 <= retention_days <= 3000:
            raise ValueError("retention_days must be an integer from 1 through 3000")
        if s3_client is None:
            raise ValueError("an authenticated Backblaze B2 S3 client is required")

        self._client = s3_client
        self.bucket_name = bucket
        self.region_name = region
        self.retention_days = retention_days
        self._verified = False
        self._capabilities = StorageCapabilities(False, False, False, False)
        if verify_bucket_configuration:
            self.verify_bucket_configuration()

    @property
    def capabilities(self) -> StorageCapabilities:
        return self._capabilities

    @staticmethod
    def _digest_from_key(key: str) -> str:
        if not isinstance(key, str) or not key or "\\" in key or "\x00" in key:
            raise ValueError("storage key must be a non-empty POSIX relative path")
        path = PurePosixPath(key)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in key.split("/")):
            raise ValueError("storage key contains an unsafe path segment")
        digest = path.name
        if len(digest) != 64 or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise ValueError("content-addressed key must end with a lowercase SHA-256 digest")
        return digest

    def _verify_private_acl(self) -> None:
        response = self._client.get_bucket_acl(Bucket=self.bucket_name)
        owner = response.get("Owner") or {}
        owner_id = str(owner.get("ID") or "")
        grants = response.get("Grants")
        if not owner_id or not isinstance(grants, list) or not grants:
            raise PreservationStorageError("B2 bucket ACL could not be verified as private")
        for grant in grants:
            grantee = grant.get("Grantee") or {}
            permission = str(grant.get("Permission") or "").upper()
            grantee_type = str(grantee.get("Type") or "")
            if grantee_type == "Group":
                raise PreservationStorageError("B2 bucket ACL grants access to a public or group principal")
            if str(grantee.get("ID") or "") != owner_id or permission != "FULL_CONTROL":
                raise PreservationStorageError("B2 bucket ACL contains an unexpected non-owner grant")

    def verify_bucket_configuration(self) -> dict[str, str]:
        """Verify B2 versioning, COMPLIANCE default retention, private ACL, and no lifecycle expiry."""
        operation = "GetBucketVersioning"
        try:
            versioning = self._client.get_bucket_versioning(Bucket=self.bucket_name)
            if str(versioning.get("Status", "")).upper() != "ENABLED":
                raise PreservationStorageError("B2 bucket versioning must be enabled")

            operation = "GetObjectLockConfiguration"
            lock_response = self._client.get_object_lock_configuration(Bucket=self.bucket_name)
            lock = lock_response.get("ObjectLockConfiguration") or {}
            if str(lock.get("ObjectLockEnabled", "")).upper() != "ENABLED":
                raise PreservationStorageError("B2 Object Lock must be enabled on the bucket")
            rule = lock.get("Rule") or {}
            default = rule.get("DefaultRetention") or {}
            mode = str(default.get("Mode", "")).upper()
            days = default.get("Days")
            if mode != "COMPLIANCE" or isinstance(days, bool) or not isinstance(days, int) or days != self.retention_days:
                raise PreservationStorageError(
                    "B2 bucket default retention must exactly match the configured COMPLIANCE retention days"
                )

            operation = "GetBucketAcl"
            self._verify_private_acl()

            # Fail closed if lifecycle rules cannot be read. Any rule is blocked:
            # even a non-expiration rule needs deliberate review for this bucket.
            operation = "GetBucketLifecycleConfiguration"
            try:
                lifecycle = self._client.get_bucket_lifecycle_configuration(Bucket=self.bucket_name)
            except Exception as exc:
                code, status = _error_fields(exc)
                if code == "NoSuchLifecycleConfiguration" and status in {None, 404}:
                    lifecycle = {"Rules": []}
                else:
                    safe_code = code if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", code or "") else "UNKNOWN"
                    status_label = str(status) if status is not None else "UNKNOWN"
                    raise PreservationStorageError(
                        "B2 lifecycle configuration could not be inspected; grant readBucketLifecycleRules "
                        f"and retry (operation={operation}, provider_code={safe_code}, http_status={status_label})"
                    ) from None
            rules = lifecycle.get("Rules") if isinstance(lifecycle, dict) else None
            if rules:
                raise PreservationStorageError(
                    "B2 lifecycle rules are not permitted on the Artifact Integrity bucket; remove all lifecycle rules and rerun preflight"
                )

            self._verified = True
            self._capabilities = StorageCapabilities(
                write_once=True,
                versioned_reads=True,
                read_after_write=True,
                retention_locked=True,
            )
            return {
                "bucket": self.bucket_name,
                "region": self.region_name,
                "versioning": "ENABLED",
                "object_lock": "ENABLED",
                "retention_mode": "COMPLIANCE",
                "retention_days": str(self.retention_days),
                "bucket_acl": "PRIVATE",
                "lifecycle_rules": "NONE",
            }
        except PreservationStorageError:
            self._verified = False
            self._capabilities = StorageCapabilities(False, False, False, False)
            raise
        except Exception as exc:
            self._verified = False
            self._capabilities = StorageCapabilities(False, False, False, False)
            code, status = _error_fields(exc)
            safe_code = code if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", code or "") else "UNKNOWN"
            status_label = str(status) if status is not None else "UNKNOWN"
            raise PreservationStorageError(
                "Backblaze B2 bucket preflight failed "
                f"(operation={operation}, provider_code={safe_code}, http_status={status_label}); "
                "verify endpoint, app-key capabilities, bucket scope and bucket configuration"
            ) from None

    def _head(self, key: str, version_id: str | None = None) -> dict[str, Any]:
        args: dict[str, Any] = {"Bucket": self.bucket_name, "Key": key}
        if version_id is not None:
            args["VersionId"] = version_id
        return self._client.head_object(**args)

    def _retention(self, key: str, version_id: str) -> tuple[str, datetime]:
        response = self._client.get_object_retention(
            Bucket=self.bucket_name, Key=key, VersionId=version_id,
        )
        retention = response.get("Retention") or {}
        mode = str(retention.get("Mode") or "").upper()
        retain_until = retention.get("RetainUntilDate")
        if not isinstance(retain_until, datetime):
            raise PreservationStorageError("B2 object retention date is missing or malformed")
        if retain_until.tzinfo is None:
            retain_until = retain_until.replace(tzinfo=timezone.utc)
        return mode, retain_until.astimezone(timezone.utc)

    def _read_exact(self, key: str, version_id: str, digest: str, expected_length: int | None = None) -> bytes:
        head = self._head(key, version_id)
        if str(head.get("VersionId") or "") != version_id:
            raise PreservationStorageError("B2 HeadObject did not return the requested exact VersionId")
        metadata = head.get("Metadata") or {}
        if str(metadata.get("ttl-sha256") or "").lower() != digest:
            raise PreservationStorageError("B2 object metadata does not match the content-addressed SHA-256")
        if str(head.get("ServerSideEncryption") or "").upper() != "AES256":
            raise PreservationStorageError("B2 object does not confirm AES256 server-side encryption")
        if expected_length is not None and int(head.get("ContentLength", -1)) != expected_length:
            raise PreservationStorageError("B2 object byte length differs from the requested content")
        mode, retain_until = self._retention(key, version_id)
        if mode != "COMPLIANCE":
            raise PreservationStorageError("B2 object version is not protected by COMPLIANCE Object Lock")
        if retain_until <= datetime.now(timezone.utc):
            raise PreservationStorageError("B2 object version's COMPLIANCE retention period has expired")
        response = self._client.get_object(Bucket=self.bucket_name, Key=key, VersionId=version_id)
        body = response.get("Body")
        if body is None or not callable(getattr(body, "read", None)):
            raise PreservationStorageError("B2 GetObject returned no readable body")
        try:
            content = body.read()
        finally:
            close = getattr(body, "close", None)
            if callable(close):
                close()
        if not isinstance(content, (bytes, bytearray)):
            raise PreservationStorageError("B2 GetObject returned an invalid body type")
        raw = bytes(content)
        if sha256(raw).hexdigest() != digest:
            raise PreservationStorageError("B2 object bytes do not match their content-addressed key")
        if expected_length is not None and len(raw) != expected_length:
            raise PreservationStorageError("B2 read-after-write byte length verification failed")
        return raw

    def put_if_absent(self, key: str, content: bytes, media_type: str) -> StoredObjectVersion:
        if not self._verified or not self._capabilities.retention_locked:
            raise PreservationStorageError("B2 bucket must pass provider preflight before artifact writes")
        if not isinstance(content, bytes) or not content:
            raise ValueError("preserved content must be non-empty bytes")
        if not isinstance(media_type, str) or not media_type.strip() or "/" not in media_type:
            raise ValueError("media_type must be a valid type/subtype")
        digest = self._digest_from_key(key)
        if sha256(content).hexdigest() != digest:
            raise ValueError("content does not match the digest in its storage key")

        try:
            current = self._head(key)
        except Exception as exc:
            if not _is_missing_object(exc):
                raise PreservationStorageError("B2 could not inspect the current content-addressed object") from None
            current = None

        if current is not None:
            current_version = str(current.get("VersionId") or "")
            if not current_version or current_version == "null":
                raise PreservationStorageError("B2 returned an unversioned current object")
            metadata = current.get("Metadata") or {}
            if str(metadata.get("ttl-sha256") or "").lower() != digest:
                raise PreservationObjectExists("existing B2 key does not carry the requested SHA-256 metadata")
            current_mode, current_retention = self._retention(key, current_version)
            if current_mode != "COMPLIANCE":
                raise PreservationStorageError("existing B2 object version is not protected by COMPLIANCE Object Lock")
            last_modified = current.get("LastModified")
            if not isinstance(last_modified, datetime):
                raise PreservationStorageError("B2 current object does not expose a valid LastModified timestamp")
            if last_modified.tzinfo is None:
                last_modified = last_modified.replace(tzinfo=timezone.utc)
            required_until = last_modified.astimezone(timezone.utc) + timedelta(days=self.retention_days) - timedelta(minutes=2)
            if current_retention > datetime.now(timezone.utc) and current_retention >= required_until:
                current_bytes = self._read_exact(key, current_version, digest, len(content))
                if current_bytes != content:
                    raise PreservationObjectExists("existing B2 content-addressed version differs from requested bytes")
                return StoredObjectVersion(key=key, version_id=_encode_version_id(current_version))
            # The prior version has expired or did not receive the configured
            # default retention period. Upload the supplied digest-verified bytes
            # as a fresh protected version. Reuse is based on the original object
            # creation time, not now + retention_days, so normal restarts do not
            # create duplicate locked versions.

        retain_until = datetime.now(timezone.utc) + timedelta(days=self.retention_days)
        try:
            response = self._client.put_object(
                Bucket=self.bucket_name,
                Key=key,
                Body=content,
                ContentType=media_type.split(";", 1)[0].strip().lower(),
                Metadata={"ttl-sha256": digest},
                # Rely on B2's default SSE-B2 encryption. B2 returns AES256
                # in the S3-compatible response; omitting SSE request headers
                # follows B2's documented default-encryption behavior.
                # Also rely on the bucket's preflight-verified COMPLIANCE
                # default, so the app key needs writeFiles, not writeFileRetentions.
            )
        except Exception:
            raise PreservationStorageError("B2 immutable object upload failed") from None

        raw_version = str(response.get("VersionId") or "")
        if not raw_version or raw_version == "null":
            raise PreservationStorageError("B2 PutObject did not return an immutable VersionId")
        if str(response.get("ServerSideEncryption") or "").upper() != "AES256":
            raise PreservationStorageError("B2 did not confirm AES256 server-side encryption for the uploaded object")
        token = _encode_version_id(raw_version)
        self._read_exact(key, raw_version, digest, len(content))
        _mode, observed_retention = self._retention(key, raw_version)
        if observed_retention < retain_until - timedelta(minutes=2):
            raise PreservationStorageError("B2 uploaded version retention is shorter than the requested COMPLIANCE period")
        return StoredObjectVersion(key=key, version_id=token)

    def get(self, key: str, version_id: str) -> bytes:
        if not self._verified or not self._capabilities.retention_locked:
            raise PreservationStorageError("B2 bucket must pass provider preflight before artifact reads")
        digest = self._digest_from_key(key)
        raw_version = _decode_version_id(version_id)
        return self._read_exact(key, raw_version, digest)


    @property
    def inventory_includes_all_versions(self) -> bool:
        return True

    @property
    def inventory_includes_delete_markers(self) -> bool:
        return True

    @staticmethod
    def _inventory_token_encode(key_marker: str, version_marker: str | None) -> str:
        value = json.dumps(
            {"key_marker": key_marker, "version_id_marker": version_marker},
            sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")

    @staticmethod
    def _inventory_token_decode(token: str | None) -> tuple[str | None, str | None]:
        if token is None:
            return None, None
        if not isinstance(token, str) or not token or len(token) > 2048:
            raise PreservationStorageError("B2 inventory continuation token is invalid")
        try:
            raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
            value = json.loads(raw.decode("utf-8"))
        except Exception:
            raise PreservationStorageError("B2 inventory continuation token is malformed") from None
        if not isinstance(value, dict) or set(value) != {"key_marker", "version_id_marker"}:
            raise PreservationStorageError("B2 inventory continuation token has an invalid shape")
        key = value["key_marker"]
        version = value["version_id_marker"]
        if not isinstance(key, str) or not key or (version is not None and not isinstance(version, str)):
            raise PreservationStorageError("B2 inventory continuation token values are invalid")
        return key, version

    def list_versions(self, *, prefix: str, continuation_token: str | None, page_size: int):
        """Return every concrete B2 version and delete marker for one workspace.

        S3 ListObjectVersions does not expose a stable snapshot token. This
        adapter intentionally returns snapshot_id=None so B4.1 records
        BEST_EFFORT consistency and B4.2 will not infer definitive orphans.
        """
        from .inventory import InventoryObjectVersion, InventoryPage

        if not self._verified or not self._capabilities.retention_locked:
            raise PreservationStorageError("B2 bucket must pass provider preflight before inventory")
        if not isinstance(prefix, str) or re.fullmatch(r"workspaces/[1-9][0-9]*/", prefix) is None:
            raise ValueError("inventory prefix must be an exact workspace object prefix")
        if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 5000:
            raise ValueError("page_size must be between 1 and 5000")
        key_marker, version_marker = self._inventory_token_decode(continuation_token)
        args: dict[str, Any] = {"Bucket": self.bucket_name, "Prefix": prefix, "MaxKeys": page_size}
        if key_marker is not None:
            args["KeyMarker"] = key_marker
        if version_marker is not None:
            args["VersionIdMarker"] = version_marker
        try:
            response = self._client.list_object_versions(**args)
        except Exception:
            raise PreservationStorageError("B2 version inventory listing failed") from None

        items: list[InventoryObjectVersion] = []
        versions = response.get("Versions") or []
        markers = response.get("DeleteMarkers") or []
        entries = [(False, item) for item in versions] + [(True, item) for item in markers]
        for is_delete_marker, entry in sorted(
            entries,
            key=lambda item: (
                str(item[1].get("Key") or ""),
                str(item[1].get("LastModified") or ""),
                str(item[1].get("VersionId") or ""),
            ),
        ):
            key = str(entry.get("Key") or "")
            raw_version = str(entry.get("VersionId") or "")
            if not key.startswith(prefix) or not raw_version or raw_version == "null":
                raise PreservationStorageError("B2 inventory returned an unsafe key or unversioned object")
            version = _encode_version_id(raw_version)
            modified = entry.get("LastModified")
            if modified is not None and not isinstance(modified, datetime):
                raise PreservationStorageError("B2 inventory returned an invalid LastModified value")
            if isinstance(modified, datetime) and modified.tzinfo is None:
                modified = modified.replace(tzinfo=timezone.utc)

            if is_delete_marker:
                items.append(InventoryObjectVersion(
                    provider_id=self.provider_id,
                    object_key=key,
                    version_id=version,
                    byte_length=0,
                    last_modified_at=modified,
                    retention_mode="UNKNOWN",
                    legal_hold=None,
                    is_latest=bool(entry.get("IsLatest", False)),
                    is_delete_marker=True,
                ))
                continue

            try:
                head = self._head(key, raw_version)
            except Exception:
                raise PreservationStorageError("B2 exact-version inventory metadata could not be read") from None
            if str(head.get("VersionId") or "") != raw_version:
                raise PreservationStorageError("B2 inventory HeadObject did not return the exact version")
            size = head.get("ContentLength")
            if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                raise PreservationStorageError("B2 inventory returned an invalid object length")
            last_modified = head.get("LastModified") or modified
            if last_modified is not None and not isinstance(last_modified, datetime):
                raise PreservationStorageError("B2 inventory returned an invalid object modification date")
            if isinstance(last_modified, datetime) and last_modified.tzinfo is None:
                last_modified = last_modified.replace(tzinfo=timezone.utc)

            retention_mode = "UNKNOWN"
            retention_until = None
            try:
                retention_mode, retention_until = self._retention(key, raw_version)
            except Exception:
                retention_mode = "UNKNOWN"
                retention_until = None

            legal_hold = None
            try:
                hold_response = self._client.get_object_legal_hold(
                    Bucket=self.bucket_name, Key=key, VersionId=raw_version,
                )
                hold_status = str((hold_response.get("LegalHold") or {}).get("Status") or "").upper()
                if hold_status in {"ON", "OFF"}:
                    legal_hold = hold_status == "ON"
            except Exception:
                legal_hold = None

            metadata = head.get("Metadata") or {}
            digest = str(metadata.get("ttl-sha256") or "").strip().lower()
            if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
                digest = None
            media_type = str(head.get("ContentType") or "").split(";", 1)[0].strip().lower() or None
            items.append(InventoryObjectVersion(
                provider_id=self.provider_id,
                object_key=key,
                version_id=version,
                byte_length=size,
                media_type=media_type,
                provider_checksum_sha256=digest,
                provider_etag=str(head.get("ETag") or "").strip('"') or None,
                last_modified_at=last_modified,
                retention_mode=retention_mode,
                retention_until=retention_until,
                legal_hold=legal_hold,
                is_latest=bool(entry.get("IsLatest", False)),
                is_delete_marker=False,
            ))

        truncated = bool(response.get("IsTruncated", False))
        next_token = None
        if truncated:
            next_key = response.get("NextKeyMarker")
            next_version = response.get("NextVersionIdMarker")
            if not isinstance(next_key, str) or not next_key:
                raise PreservationStorageError("B2 inventory pagination omitted NextKeyMarker")
            if next_version is not None and not isinstance(next_version, str):
                raise PreservationStorageError("B2 inventory pagination returned an invalid NextVersionIdMarker")
            next_token = self._inventory_token_encode(next_key, next_version)
        return InventoryPage(objects=tuple(items), next_token=next_token, snapshot_id=None)

    def get_bounded(self, key: str, version_id: str, *, max_bytes: int) -> bytes:
        """Read one exact B2 version after enforcing the caller's byte budget."""
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < 1:
            raise ValueError("max_bytes must be a positive integer")
        if not self._verified or not self._capabilities.retention_locked:
            raise PreservationStorageError("B2 bucket must pass provider preflight before exact-version reads")
        raw_version = _decode_version_id(version_id)
        try:
            head = self._head(key, raw_version)
        except Exception:
            raise PreservationStorageError("B2 exact-version metadata could not be read") from None
        length = head.get("ContentLength")
        if isinstance(length, bool) or not isinstance(length, int) or length < 0 or length > max_bytes:
            raise PreservationStorageError("B2 exact-version object exceeds the configured read budget")
        digest = str((head.get("Metadata") or {}).get("ttl-sha256") or "").strip().lower()
        if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise PreservationStorageError("B2 exact-version metadata has no valid SHA-256")
        return self._read_exact(key, raw_version, digest, length)

    def verify_write_read_capability(self) -> dict[str, str]:
        """Create or reuse a deterministic month-scoped immutable probe object."""
        payload = (
            "TTL-B2-OBJECT-LOCK-PREFLIGHT-V1\n"
            + self.bucket_name + "\n"
            + str(self.retention_days) + "\n"
        ).encode("utf-8")
        digest = sha256(payload).hexdigest()
        month = datetime.now(timezone.utc).strftime("%Y-%m")
        key = f"ttl-system/provider-preflight/{month}/{digest}"
        stored = self.put_if_absent(key, payload, "application/octet-stream")
        observed = self.get(key, stored.version_id)
        if observed != payload:
            raise PreservationStorageError("B2 provider read-after-write probe did not return the exact bytes")
        return {
            "storage_probe": "WRITE_READ_VERIFIED",
            "storage_probe_sha256": digest,
            "storage_probe_version": "PINNED",
        }

    def close(self) -> None:
        close = getattr(self._client, "close", None)
        if callable(close):
            close()


__all__ = ["BackblazeB2ObjectLockBlobStore"]
