"""Amazon S3 Object Lock implementation of TTL's immutable blob-store contract.

The adapter only advertises retention_locked after it has verified that the
configured general-purpose bucket has versioning, Object Lock with COMPLIANCE
default retention, private access controls, bucket-owner-enforced ownership and
server-side encryption. Each new object is conditionally created with an
explicit COMPLIANCE retention date and is read back through its exact S3
VersionId before the call succeeds.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Any

from .preservation_store import (
    ImmutableBlobStore,
    PreservationObjectExists,
    PreservationStorageError,
    StorageCapabilities,
    StoredObjectVersion,
)


_S3_VERSION_TOKEN_PREFIX = "s3v1-"
_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")


def _error_fields(exc: Exception) -> tuple[str, int | None]:
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return "", None
    error = response.get("Error")
    metadata = response.get("ResponseMetadata")
    code = str(error.get("Code", "")) if isinstance(error, dict) else ""
    status = metadata.get("HTTPStatusCode") if isinstance(metadata, dict) else None
    try:
        status = int(status) if status is not None else None
    except (TypeError, ValueError):
        status = None
    return code, status


def _encode_version_id(version_id: str) -> str:
    if not isinstance(version_id, str) or not version_id or version_id == "null":
        raise PreservationStorageError("S3 did not return a concrete version identifier")
    encoded = base64.urlsafe_b64encode(version_id.encode("utf-8")).decode("ascii").rstrip("=")
    token = _S3_VERSION_TOKEN_PREFIX + encoded
    if len(token) > 256:
        raise PreservationStorageError("S3 version identifier exceeds the supported storage-reference limit")
    return token


def _decode_version_id(token: str) -> str:
    if not isinstance(token, str) or not token.startswith(_S3_VERSION_TOKEN_PREFIX):
        raise PreservationStorageError("S3 immutable version reference is malformed")
    encoded = token[len(_S3_VERSION_TOKEN_PREFIX):]
    if not encoded or not re.fullmatch(r"[A-Za-z0-9_-]+", encoded):
        raise PreservationStorageError("S3 immutable version reference is malformed")
    try:
        padded = encoded + "=" * (-len(encoded) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", errors="strict")
    except Exception as exc:
        raise PreservationStorageError("S3 immutable version reference is malformed") from exc
    if not raw or raw == "null":
        raise PreservationStorageError("S3 immutable version reference is not versioned")
    return raw


class S3ObjectLockBlobStore(ImmutableBlobStore):
    """Workspace-agnostic S3 Object Lock store with exact version-pinned reads.

    Workspace separation is carried in the storage keys created by TTL's
    ContentAddressedArtifactStorage and ArtifactPreservationService. This
    adapter has no delete operation and never constructs public object URLs.
    """

    provider_id = "AWS_S3_OBJECT_LOCK_V1"

    def __init__(
        self,
        s3_client: Any,
        *,
        bucket_name: str,
        region_name: str,
        expected_bucket_owner: str,
        retention_days: int,
        verify_bucket_configuration: bool = True,
    ) -> None:
        if s3_client is None:
            raise ValueError("an initialized S3 client is required")
        bucket = str(bucket_name or "").strip()
        reserved_prefixes = ("xn--", "sthree-", "amzn-s3-demo-")
        reserved_suffixes = ("-s3alias", "--ol-s3", "--x-s3", "--table-s3", "--bucket-s3")
        labels = bucket.split(".")
        if (
            not 3 <= len(bucket) <= 63
            or not _BUCKET_RE.fullmatch(bucket)
            or re.fullmatch(r"\d+\.\d+\.\d+\.\d+", bucket) is not None
            or ".." in bucket
            or any(label.startswith("-") or label.endswith("-") for label in labels)
            or bucket.startswith(reserved_prefixes)
            or bucket.endswith(reserved_suffixes)
        ):
            raise ValueError("bucket_name must be a valid S3 general-purpose bucket name")
        region = str(region_name or "").strip()
        if not re.fullmatch(r"[a-z]{2}(?:-gov)?-[a-z]+-\d", region):
            raise ValueError("region_name must be an explicit AWS region")
        owner = str(expected_bucket_owner or "").strip()
        if not re.fullmatch(r"\d{12}", owner):
            raise ValueError("expected_bucket_owner must be a 12-digit AWS account ID")
        if isinstance(retention_days, bool) or not isinstance(retention_days, int) or not 1 <= retention_days <= 36500:
            raise ValueError("retention_days must be an integer from 1 through 36500")

        self._client = s3_client
        self.bucket_name = bucket
        self.region_name = region
        self.expected_bucket_owner = owner
        self.retention_days = retention_days
        self._verified = False
        self._capabilities = StorageCapabilities(
            write_once=False,
            versioned_reads=False,
            read_after_write=False,
            retention_locked=False,
        )
        if verify_bucket_configuration:
            self.verify_bucket_configuration()

    @property
    def capabilities(self) -> StorageCapabilities:
        return self._capabilities

    def _bucket_args(self) -> dict[str, str]:
        return {
            "Bucket": self.bucket_name,
            "ExpectedBucketOwner": self.expected_bucket_owner,
        }

    def _verify_bucket_policy(self) -> None:
        """Require complete package-managed deny controls on the exact bucket.

        A matching Sid alone is not evidence of an effective deny. Each control
        must apply to every principal, the exact action and resource set, and
        the exact condition (additional AND conditions can weaken a deny).
        """
        response = self._client.get_bucket_policy(**self._bucket_args())
        raw_policy = response.get("Policy")
        if not isinstance(raw_policy, str) or not raw_policy.strip():
            raise PreservationStorageError("S3 bucket policy is missing or unreadable")
        try:
            policy = json.loads(raw_policy)
        except (TypeError, ValueError):
            raise PreservationStorageError("S3 bucket policy is not valid JSON") from None
        if not isinstance(policy, dict) or policy.get("Version") != "2012-10-17":
            raise PreservationStorageError("S3 bucket policy version is missing or unsupported")
        statements = policy.get("Statement")
        if isinstance(statements, dict):
            statements = [statements]
        if not isinstance(statements, list):
            raise PreservationStorageError("S3 bucket policy has no readable statements")

        by_sid: dict[str, list[dict[str, Any]]] = {}
        for item in statements:
            if isinstance(item, dict) and item.get("Sid"):
                by_sid.setdefault(str(item["Sid"]), []).append(item)

        required = {
            "DenyInsecureTransport": (
                "s3:*", "Bool", "aws:SecureTransport", "false", "bucket_and_objects",
            ),
            "RequireConditionalCreateOnlyObjectWrites": (
                "s3:PutObject", "Null", "s3:if-none-match", "true", "objects",
            ),
            "RequireComplianceRetentionOnNewObjectVersions": (
                "s3:PutObject", "Null", "s3:object-lock-mode", "true", "objects",
            ),
            "RequireExplicitObjectLockRetainUntilDate": (
                "s3:PutObject", "Null", "s3:object-lock-retain-until-date", "true", "objects",
            ),
            "DenyNonComplianceRetentionOnNewObjectVersions": (
                "s3:PutObject", "StringNotEquals", "s3:object-lock-mode", "COMPLIANCE", "objects",
            ),
            "DenyNewObjectVersionsBelowMinimumRetention": (
                "s3:PutObject", "NumericLessThan", "s3:object-lock-remaining-retention-days", str(self.retention_days), "objects",
            ),
            "DenyRetentionChangesBelowMinimum": (
                "s3:PutObjectRetention", "NumericLessThan", "s3:object-lock-remaining-retention-days", str(self.retention_days), "objects",
            ),
            "DenyMissingObjectLockRetainUntilDateOnRetentionChanges": (
                "s3:PutObjectRetention", "Null", "s3:object-lock-retain-until-date", "true", "objects",
            ),
            "DenyNonComplianceRetentionChanges": (
                "s3:PutObjectRetention", "StringNotEquals", "s3:object-lock-mode", "COMPLIANCE", "objects",
            ),
            # Object Lock protects retained versions, but a simple DeleteObject
            # can still add an unprotected delete marker. Deny marker creation.
            # Do not permanently deny DeleteObjectVersion: after COMPLIANCE
            # retention expires, a separate governed disposition identity may
            # delete an exact version. The application runtime has no delete IAM.
            "DenyDeleteMarkerCreation": (
                "s3:DeleteObject", None, None, None, "objects",
            ),
            "DenyLifecycleConfigurationChanges": (
                "s3:PutLifecycleConfiguration", None, None, None, "bucket",
            ),
        }
        object_arn_suffix = f"s3:::{self.bucket_name}/*"
        bucket_arn_suffix = f"s3:::{self.bucket_name}"

        for sid, (action, operator, condition_key, expected_value, resource_kind) in required.items():
            matches = by_sid.get(sid, [])
            if len(matches) != 1:
                raise PreservationStorageError(
                    f"S3 bucket policy must contain exactly one required deny control: {sid}"
                )
            statement = matches[0]
            if str(statement.get("Effect", "")).upper() != "DENY":
                raise PreservationStorageError(f"S3 bucket policy control is not a DENY: {sid}")
            if statement.get("Principal") != "*" or any(
                key in statement for key in ("NotPrincipal", "NotAction", "NotResource")
            ):
                raise PreservationStorageError(
                    f"S3 bucket policy deny control must apply to all principals without Not* selectors: {sid}"
                )
            actions = statement.get("Action", [])
            if isinstance(actions, str):
                actions = [actions]
            if actions != [action]:
                raise PreservationStorageError(
                    f"S3 bucket policy deny control has an unexpected action: {sid}"
                )
            resources = statement.get("Resource", [])
            if isinstance(resources, str):
                resources = [resources]
            if not isinstance(resources, list):
                raise PreservationStorageError(f"S3 bucket policy resource is invalid: {sid}")

            # S3 bucket ARNs are global; the partition can be aws, aws-us-gov,
            # aws-cn or another AWS partition. Match the complete ARN suffix.
            object_arns = [
                str(resource) for resource in resources
                if re.fullmatch(r"arn:[a-z0-9-]+:" + re.escape(object_arn_suffix), str(resource))
            ]
            bucket_arns = [
                str(resource) for resource in resources
                if re.fullmatch(r"arn:[a-z0-9-]+:" + re.escape(bucket_arn_suffix), str(resource))
            ]
            if resource_kind == "bucket_and_objects":
                if len(resources) != 2 or len(object_arns) != 1 or len(bucket_arns) != 1:
                    raise PreservationStorageError(
                        f"S3 bucket policy deny control does not cover exactly this bucket and its objects: {sid}"
                    )
                if object_arns[0].split(":")[1] != bucket_arns[0].split(":")[1]:
                    raise PreservationStorageError(f"S3 bucket policy partition mismatch: {sid}")
            elif resource_kind == "objects":
                if len(resources) != 1 or len(object_arns) != 1:
                    raise PreservationStorageError(
                        f"S3 bucket policy deny control does not cover exactly this bucket's objects: {sid}"
                    )
            elif resource_kind == "bucket":
                if len(resources) != 1 or len(bucket_arns) != 1:
                    raise PreservationStorageError(
                        f"S3 bucket policy deny control does not cover exactly this bucket: {sid}"
                    )
            else:  # pragma: no cover - package-owned policy contract
                raise PreservationStorageError(f"unknown S3 bucket policy resource contract: {sid}")

            if operator is None:
                if "Condition" in statement:
                    raise PreservationStorageError(f"S3 bucket policy deletion deny must be unconditional: {sid}")
            else:
                expected_condition = {operator: {condition_key: expected_value}}
                observed_condition = statement.get("Condition")
                if not isinstance(observed_condition, dict) or len(observed_condition) != 1:
                    raise PreservationStorageError(f"S3 bucket policy condition is weakened or malformed: {sid}")
                observed_values = observed_condition.get(operator)
                if not isinstance(observed_values, dict) or len(observed_values) != 1:
                    raise PreservationStorageError(f"S3 bucket policy condition is weakened or malformed: {sid}")
                observed_value = observed_values.get(condition_key)
                if str(observed_value).lower() != expected_value.lower():
                    raise PreservationStorageError(f"S3 bucket policy deny condition is incomplete: {sid}")

    def verify_bucket_configuration(self) -> None:
        """Verify remote controls before the application enters ENFORCE mode."""
        try:
            versioning = self._client.get_bucket_versioning(**self._bucket_args())
            if str(versioning.get("Status", "")).upper() != "ENABLED":
                raise PreservationStorageError("S3 bucket versioning must be enabled")

            lock_response = self._client.get_object_lock_configuration(**self._bucket_args())
            lock_config = lock_response.get("ObjectLockConfiguration") or {}
            if str(lock_config.get("ObjectLockEnabled", "")).upper() != "ENABLED":
                raise PreservationStorageError("S3 Object Lock must be enabled on the bucket")
            rule = lock_config.get("Rule") or {}
            retention = rule.get("DefaultRetention") or {}
            if str(retention.get("Mode", "")).upper() != "COMPLIANCE":
                raise PreservationStorageError("S3 bucket default retention must use COMPLIANCE mode")
            default_days = retention.get("Days")
            default_years = retention.get("Years")
            if default_days is not None:
                configured_days = int(default_days)
            elif default_years is not None:
                configured_days = int(default_years) * 365
            else:
                configured_days = 0
            if configured_days < self.retention_days:
                raise PreservationStorageError(
                    "S3 bucket default COMPLIANCE retention is shorter than the configured artifact retention"
                )

            encryption = self._client.get_bucket_encryption(**self._bucket_args())
            rules = (encryption.get("ServerSideEncryptionConfiguration") or {}).get("Rules") or []
            algorithms = {
                str(((rule or {}).get("ApplyServerSideEncryptionByDefault") or {}).get("SSEAlgorithm", "")).lower()
                for rule in rules
            }
            selected_algorithm = "aes256" if "aes256" in algorithms else None
            if selected_algorithm is None:
                raise PreservationStorageError(
                    "S3 bucket must use the package-supported AES256 server-side encryption configuration"
                )
            kms_key_id = None

            public_access = self._client.get_public_access_block(**self._bucket_args())
            configuration = public_access.get("PublicAccessBlockConfiguration") or {}
            required_public_controls = (
                "BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets",
            )
            if any(configuration.get(name) is not True for name in required_public_controls):
                raise PreservationStorageError("all four S3 Block Public Access controls must be enabled")

            ownership = self._client.get_bucket_ownership_controls(**self._bucket_args())
            ownership_rules = (ownership.get("OwnershipControls") or {}).get("Rules") or []
            if not any(str(item.get("ObjectOwnership", "")).replace("_", "").upper() == "BUCKETOWNERENFORCED" for item in ownership_rules):
                raise PreservationStorageError("S3 Object Ownership must be BucketOwnerEnforced")

            # Lifecycle expiration can create delete markers or remove eligible
            # noncurrent versions. A dedicated evidence bucket must not contain
            # automatic expiration rules; transition-only rules are allowed.
            try:
                lifecycle = self._client.get_bucket_lifecycle_configuration(**self._bucket_args())
            except Exception as lifecycle_exc:
                lifecycle_code, _lifecycle_status = _error_fields(lifecycle_exc)
                if lifecycle_code == "NoSuchLifecycleConfiguration":
                    lifecycle = {"Rules": []}
                else:
                    raise
            for lifecycle_rule in (lifecycle.get("Rules") or []):
                if lifecycle_rule.get("Expiration") or lifecycle_rule.get("NoncurrentVersionExpiration"):
                    raise PreservationStorageError(
                        "S3 evidence bucket must not have lifecycle expiration or noncurrent-version deletion rules"
                    )

            location = self._client.get_bucket_location(**self._bucket_args())
            actual_region = location.get("LocationConstraint") or "us-east-1"
            if actual_region == "EU":
                actual_region = "eu-west-1"
            if str(actual_region) != self.region_name:
                raise PreservationStorageError("S3 bucket region does not match TTL_ARTIFACT_INTEGRITY_AWS_REGION")

            self._verify_bucket_policy()

        except PreservationStorageError:
            raise
        except Exception as exc:
            code, status = _error_fields(exc)
            suffix = f" (AWS {code or status or 'provider error'})" if (code or status) else ""
            raise PreservationStorageError("S3 Object Lock bucket preflight failed" + suffix) from None

        self._server_side_encryption = selected_algorithm
        self._sse_kms_key_id = kms_key_id
        self._verified = True
        self._capabilities = StorageCapabilities(
            write_once=True,
            versioned_reads=True,
            read_after_write=True,
            retention_locked=True,
        )

    @staticmethod
    def _validate_key(key: str) -> str:
        if not isinstance(key, str) or not key or "\\" in key or "\x00" in key:
            raise ValueError("storage key must be a non-empty POSIX relative path")
        if key.startswith("/") or any(part in {"", ".", ".."} for part in key.split("/")):
            raise ValueError("storage key contains an unsafe path segment")
        if len(key) > 1024:
            raise ValueError("storage key exceeds the S3 object-key limit")
        return key

    @staticmethod
    def _digest_from_key(key: str) -> str:
        digest = key.rsplit("/", 1)[-1]
        if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
            raise ValueError("content-addressed key must end with a lowercase SHA-256 digest")
        return digest

    def _head_version(self, key: str, version_id: str | None = None) -> dict[str, Any]:
        arguments: dict[str, Any] = {**self._bucket_args(), "Key": key}
        if version_id is not None:
            arguments["VersionId"] = version_id
        try:
            response = self._client.head_object(**arguments)
        except Exception as exc:
            code, status = _error_fields(exc)
            suffix = f" (AWS {code or status or 'provider error'})" if (code or status) else ""
            raise PreservationStorageError("S3 immutable object version could not be inspected" + suffix) from None
        observed_version = response.get("VersionId")
        if not observed_version or observed_version == "null":
            raise PreservationStorageError("S3 returned an unversioned object")
        if version_id is not None and observed_version != version_id:
            raise PreservationStorageError("S3 returned a different object version than requested")
        if str(response.get("ObjectLockMode", "")).upper() != "COMPLIANCE":
            raise PreservationStorageError("S3 object version is not protected by COMPLIANCE retention")
        retain_until = response.get("ObjectLockRetainUntilDate")
        if not isinstance(retain_until, datetime) or retain_until.tzinfo is None or retain_until.utcoffset() is None:
            raise PreservationStorageError("S3 object version has no verifiable retention deadline")
        if retain_until.astimezone(timezone.utc) <= datetime.now(timezone.utc):
            raise PreservationStorageError("S3 object version COMPLIANCE retention has expired")
        last_modified = response.get("LastModified")
        if not isinstance(last_modified, datetime) or last_modified.tzinfo is None or last_modified.utcoffset() is None:
            raise PreservationStorageError("S3 object version has no verifiable creation timestamp")
        minimum_retain_until = last_modified.astimezone(timezone.utc) + timedelta(days=self.retention_days) - timedelta(minutes=5)
        if retain_until.astimezone(timezone.utc) < minimum_retain_until:
            raise PreservationStorageError(
                "S3 object version retention is shorter than the configured artifact-retention period"
            )
        return response

    def _read_raw_version(self, key: str, version_id: str) -> bytes:
        try:
            response = self._client.get_object(
                **self._bucket_args(), Key=key, VersionId=version_id,
            )
            returned_version = response.get("VersionId")
            if returned_version and returned_version != version_id:
                raise PreservationStorageError("S3 returned a different object version than requested")
            body = response.get("Body")
            if body is None or not callable(getattr(body, "read", None)):
                raise PreservationStorageError("S3 returned no readable object body")
            try:
                content = body.read()
            finally:
                close = getattr(body, "close", None)
                if callable(close):
                    close()
            if not isinstance(content, bytes):
                raise PreservationStorageError("S3 object body was not returned as bytes")
            return content
        except PreservationStorageError:
            raise
        except Exception as exc:
            code, status = _error_fields(exc)
            suffix = f" (AWS {code or status or 'provider error'})" if (code or status) else ""
            raise PreservationStorageError("S3 immutable object version could not be read" + suffix) from None

    def put_if_absent(self, key: str, content: bytes, media_type: str) -> StoredObjectVersion:
        if not self._verified or self._capabilities.retention_locked is not True:
            raise PreservationStorageError("S3 Object Lock provider has not passed bucket preflight")
        key = self._validate_key(key)
        digest = self._digest_from_key(key)
        if not isinstance(content, bytes) or not content:
            raise ValueError("preserved content must be non-empty bytes")
        if sha256(content).hexdigest() != digest:
            raise ValueError("content does not match the digest in its storage key")
        normalized_media = str(media_type or "").split(";", 1)[0].strip().lower()
        if not normalized_media or "/" not in normalized_media:
            raise ValueError("media_type must be a valid type/subtype")

        # Add one full day of margin so S3's integer-day policy condition cannot
        # reject an otherwise valid threshold due to request/processing latency.
        retain_until = datetime.now(timezone.utc) + timedelta(days=self.retention_days + 1)
        arguments: dict[str, Any] = {
            **self._bucket_args(),
            "Key": key,
            "Body": content,
            "ContentType": normalized_media,
            "IfNoneMatch": "*",
            "ObjectLockMode": "COMPLIANCE",
            "ObjectLockRetainUntilDate": retain_until,
            "Metadata": {"ttl-content-sha256": digest},
            "ChecksumSHA256": base64.b64encode(hashlib.sha256(content).digest()).decode("ascii"),
            "ServerSideEncryption": self._server_side_encryption,
        }
        if self._sse_kms_key_id:
            arguments["SSEKMSKeyId"] = self._sse_kms_key_id

        response: dict[str, Any] | None = None
        for attempt in range(3):
            try:
                response = self._client.put_object(**arguments)
                break
            except Exception as exc:
                code, status = _error_fields(exc)
                if code in {"PreconditionFailed", "ConditionalRequestConflict"} or status in {409, 412}:
                    if code == "ConditionalRequestConflict" or status == 409:
                        if attempt < 2:
                            continue
                        raise PreservationStorageError("S3 conditional object creation remained conflicted after retries") from None
                    existing = self._head_version(key)
                    existing_version = str(existing["VersionId"])
                    existing_bytes = self.get(key, _encode_version_id(existing_version))
                    if existing_bytes != content:
                        raise PreservationObjectExists(
                            "an existing S3 object at the content-addressed key contains different bytes"
                        ) from None
                    return StoredObjectVersion(key=key, version_id=_encode_version_id(existing_version))
                suffix = f" (AWS {code or status or 'provider error'})" if (code or status) else ""
                raise PreservationStorageError("S3 Object Lock conditional write failed" + suffix) from None

        if response is None:
            raise PreservationStorageError("S3 Object Lock write did not return a response")
        raw_version = response.get("VersionId")
        version_token = _encode_version_id(str(raw_version or ""))
        head = self._head_version(key, str(raw_version))
        if int(head.get("ContentLength", -1)) != len(content):
            raise PreservationStorageError("S3 read-after-write length verification failed")
        metadata = head.get("Metadata") or {}
        if str(metadata.get("ttl-content-sha256", "")).lower() != digest:
            raise PreservationStorageError("S3 object metadata does not match its content-addressed SHA-256")
        stored = self.get(key, version_token)
        if stored != content:
            raise PreservationStorageError("S3 read-after-write byte verification failed")
        return StoredObjectVersion(key=key, version_id=version_token)

    def verify_write_read_capability(self) -> dict[str, str]:
        """Create or verify one small monthly compliance-locked provider probe.

        The probe contains no customer data. It is deliberately retained under
        Object Lock for the configured period, proving that the runtime identity
        can conditionally write, set retention, HEAD and read an exact version.
        At most one deterministic probe object is created per UTC calendar month.
        """
        if not self._verified or self._capabilities.retention_locked is not True:
            raise PreservationStorageError("S3 Object Lock provider has not passed bucket preflight")
        period = datetime.now(timezone.utc).strftime("%Y%m")
        content = (
            "TTL_ARTIFACT_INTEGRITY_AWS_PROVIDER_PREFLIGHT_V1\n"
            + self.region_name + "\n" + period + "\n"
            + str(self.retention_days) + "\n"
        ).encode("ascii")
        digest = sha256(content).hexdigest()
        key = f"provider-preflight/{period}/sha256/{digest}"
        stored = self.put_if_absent(key, content, "text/plain")
        verified = self.get(stored.key, stored.version_id)
        if verified != content:
            raise PreservationStorageError("S3 provider write/read preflight returned different bytes")
        return {
            "storage_probe_period_utc": period,
            "storage_probe_sha256": digest,
            "storage_probe_version_verified": "true",
        }

    def get(self, key: str, version_id: str) -> bytes:
        if not self._verified or self._capabilities.retention_locked is not True:
            raise PreservationStorageError("S3 Object Lock provider has not passed bucket preflight")
        key = self._validate_key(key)
        digest = self._digest_from_key(key)
        raw_version = _decode_version_id(version_id)
        head = self._head_version(key, raw_version)
        if int(head.get("ContentLength", -1)) < 0:
            raise PreservationStorageError("S3 object version has an invalid byte length")
        metadata = head.get("Metadata") or {}
        recorded_digest = str(metadata.get("ttl-content-sha256", "")).lower()
        if recorded_digest != digest:
            raise PreservationStorageError("S3 immutable object metadata does not match its content address")
        content = self._read_raw_version(key, raw_version)
        if sha256(content).hexdigest() != digest:
            raise PreservationStorageError("S3 immutable object bytes do not match their SHA-256 address")
        if len(content) != int(head.get("ContentLength", -1)):
            raise PreservationStorageError("S3 immutable object byte length does not match its HEAD metadata")
        return content


__all__ = ["S3ObjectLockBlobStore"]
