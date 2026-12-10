from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
from hashlib import sha256

import pytest

from app.services.artifact_integrity_v2.aws_s3_object_lock import S3ObjectLockBlobStore
from app.services.artifact_integrity_v2.preservation_store import (
    PreservationObjectExists,
    PreservationStorageError,
)


class FakeAwsError(Exception):
    def __init__(self, code: str, status: int):
        super().__init__(code)
        self.response = {
            "Error": {"Code": code},
            "ResponseMetadata": {"HTTPStatusCode": status},
        }


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.next_version = 0
        self.lock_mode = "COMPLIANCE"
        self.versioning = "Enabled"
        self.default_retention_days = 400
        self.public_access = {
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        }

    def get_bucket_versioning(self, **kwargs):
        return {"Status": self.versioning}

    def get_object_lock_configuration(self, **kwargs):
        return {"ObjectLockConfiguration": {
            "ObjectLockEnabled": "Enabled",
            "Rule": {"DefaultRetention": {"Mode": self.lock_mode, "Days": self.default_retention_days}},
        }}

    def get_bucket_encryption(self, **kwargs):
        return {"ServerSideEncryptionConfiguration": {"Rules": [{
            "ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}
        }]}}

    def get_public_access_block(self, **kwargs):
        return {"PublicAccessBlockConfiguration": self.public_access}

    def get_bucket_ownership_controls(self, **kwargs):
        return {"OwnershipControls": {"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]}}

    def get_bucket_location(self, **kwargs):
        return {"LocationConstraint": "eu-west-1"}

    def get_bucket_lifecycle_configuration(self, **kwargs):
        return {"Rules": []}

    def get_bucket_policy(self, **kwargs):
        bucket_arn = "arn:aws:s3:::ttl-artifact-integrity-test-bucket"
        object_arn = bucket_arn + "/*"
        statements = [
            {"Sid": "DenyInsecureTransport", "Effect": "Deny", "Principal": "*", "Action": "s3:*", "Resource": [bucket_arn, object_arn], "Condition": {"Bool": {"aws:SecureTransport": "false"}}},
            {"Sid": "RequireConditionalCreateOnlyObjectWrites", "Effect": "Deny", "Principal": "*", "Action": "s3:PutObject", "Resource": object_arn, "Condition": {"Null": {"s3:if-none-match": "true"}}},
            {"Sid": "RequireComplianceRetentionOnNewObjectVersions", "Effect": "Deny", "Principal": "*", "Action": "s3:PutObject", "Resource": object_arn, "Condition": {"Null": {"s3:object-lock-mode": "true"}}},
            {"Sid": "RequireExplicitObjectLockRetainUntilDate", "Effect": "Deny", "Principal": "*", "Action": "s3:PutObject", "Resource": object_arn, "Condition": {"Null": {"s3:object-lock-retain-until-date": "true"}}},
            {"Sid": "DenyNonComplianceRetentionOnNewObjectVersions", "Effect": "Deny", "Principal": "*", "Action": "s3:PutObject", "Resource": object_arn, "Condition": {"StringNotEquals": {"s3:object-lock-mode": "COMPLIANCE"}}},
            {"Sid": "DenyNewObjectVersionsBelowMinimumRetention", "Effect": "Deny", "Principal": "*", "Action": "s3:PutObject", "Resource": object_arn, "Condition": {"NumericLessThan": {"s3:object-lock-remaining-retention-days": "365"}}},
            {"Sid": "DenyRetentionChangesBelowMinimum", "Effect": "Deny", "Principal": "*", "Action": "s3:PutObjectRetention", "Resource": object_arn, "Condition": {"NumericLessThan": {"s3:object-lock-remaining-retention-days": "365"}}},
            {"Sid": "DenyMissingObjectLockRetainUntilDateOnRetentionChanges", "Effect": "Deny", "Principal": "*", "Action": "s3:PutObjectRetention", "Resource": object_arn, "Condition": {"Null": {"s3:object-lock-retain-until-date": "true"}}},
            {"Sid": "DenyNonComplianceRetentionChanges", "Effect": "Deny", "Principal": "*", "Action": "s3:PutObjectRetention", "Resource": object_arn, "Condition": {"StringNotEquals": {"s3:object-lock-mode": "COMPLIANCE"}}},
            {"Sid": "DenyDeleteMarkerCreation", "Effect": "Deny", "Principal": "*", "Action": "s3:DeleteObject", "Resource": object_arn},
            {"Sid": "DenyLifecycleConfigurationChanges", "Effect": "Deny", "Principal": "*", "Action": "s3:PutLifecycleConfiguration", "Resource": bucket_arn},
        ]
        import json
        return {"Policy": json.dumps({"Version": "2012-10-17", "Statement": statements})}

    def put_object(self, **kwargs):
        assert kwargs["IfNoneMatch"] == "*"
        assert kwargs["ObjectLockMode"] == "COMPLIANCE"
        assert kwargs["ObjectLockRetainUntilDate"] > datetime.now(timezone.utc)
        assert kwargs["ChecksumSHA256"]
        key = kwargs["Key"]
        if key in self.objects:
            raise FakeAwsError("PreconditionFailed", 412)
        self.next_version += 1
        version_id = f"opaque+version/{self.next_version}=="
        self.objects[key] = {
            "version_id": version_id,
            "body": kwargs["Body"],
            "content_type": kwargs["ContentType"],
            "metadata": kwargs["Metadata"],
            "retention": kwargs["ObjectLockRetainUntilDate"],
            "last_modified": datetime.now(timezone.utc),
            "mode": kwargs["ObjectLockMode"],
        }
        return {"VersionId": version_id}

    def head_object(self, **kwargs):
        record = self.objects[kwargs["Key"]]
        supplied = kwargs.get("VersionId")
        if supplied and supplied != record["version_id"]:
            raise FakeAwsError("NoSuchVersion", 404)
        return {
            "VersionId": record["version_id"],
            "ContentLength": len(record["body"]),
            "ContentType": record["content_type"],
            "Metadata": record["metadata"],
            "ObjectLockMode": record["mode"],
            "ObjectLockRetainUntilDate": record["retention"],
            "LastModified": record["last_modified"],
        }

    def get_object(self, **kwargs):
        record = self.objects[kwargs["Key"]]
        assert kwargs["VersionId"] == record["version_id"]
        return {"VersionId": record["version_id"], "Body": BytesIO(record["body"])}


def _store(fake=None, retention_days=365):
    return S3ObjectLockBlobStore(
        fake or FakeS3(),
        bucket_name="ttl-artifact-integrity-test-bucket",
        region_name="eu-west-1",
        expected_bucket_owner="123456789012",
        retention_days=retention_days,
    )


def _key(content: bytes) -> str:
    digest = sha256(content).hexdigest()
    return f"workspaces/5/original/sha256/{digest[:2]}/{digest}"


def test_s3_object_lock_store_validates_bucket_and_advertises_only_verified_capabilities():
    store = _store()
    assert store.capabilities.write_once is True
    assert store.capabilities.versioned_reads is True
    assert store.capabilities.read_after_write is True
    assert store.capabilities.retention_locked is True


def test_s3_put_is_conditional_compliance_locked_and_read_back_by_exact_version():
    client = FakeS3()
    store = _store(client)
    content = b"%PDF-1.7\nimmutable test artifact"
    stored = store.put_if_absent(_key(content), content, "application/pdf")

    assert stored.key == _key(content)
    assert stored.version_id.startswith("s3v1-")
    assert "opaque" not in stored.version_id
    assert store.get(stored.key, stored.version_id) == content
    record = client.objects[stored.key]
    assert record["mode"] == "COMPLIANCE"
    assert record["retention"] > datetime.now(timezone.utc)
    assert record["metadata"]["ttl-content-sha256"] == sha256(content).hexdigest()


def test_s3_put_is_idempotent_for_identical_bytes_and_returns_existing_version():
    client = FakeS3()
    store = _store(client)
    content = b"same bytes"
    first = store.put_if_absent(_key(content), content, "application/octet-stream")
    second = store.put_if_absent(_key(content), content, "application/octet-stream")
    assert first == second
    assert client.next_version == 1


def test_s3_preflight_rejects_missing_bucket_versioning():
    client = FakeS3()
    client.versioning = "Suspended"
    with pytest.raises(PreservationStorageError, match="versioning"):
        _store(client)


def test_s3_preflight_rejects_governance_or_non_object_lock_retention():
    client = FakeS3()
    client.lock_mode = "GOVERNANCE"
    with pytest.raises(PreservationStorageError, match="COMPLIANCE"):
        _store(client)


def test_s3_preflight_rejects_default_retention_shorter_than_object_retention():
    client = FakeS3()
    client.default_retention_days = 30
    with pytest.raises(PreservationStorageError, match="shorter"):
        _store(client, retention_days=365)


def test_s3_provider_rejects_unlocked_object_versions_on_read():
    client = FakeS3()
    store = _store(client)
    content = b"locked"
    stored = store.put_if_absent(_key(content), content, "application/octet-stream")
    client.objects[stored.key]["mode"] = "GOVERNANCE"
    with pytest.raises(PreservationStorageError, match="COMPLIANCE"):
        store.get(stored.key, stored.version_id)


def test_s3_provider_rejects_version_token_replay_or_malformed_token():
    store = _store()
    with pytest.raises(PreservationStorageError, match="malformed"):
        store.get("workspaces/5/original/sha256/aa/" + "a" * 64, "not-a-version")


def test_s3_content_address_requires_exact_digest():
    store = _store()
    with pytest.raises(ValueError, match="digest"):
        store.put_if_absent("workspaces/5/original/sha256/aa/" + "a" * 64, b"wrong", "application/pdf")


def test_s3_preflight_rejects_missing_public_access_controls():
    client = FakeS3()
    client.public_access["RestrictPublicBuckets"] = False
    with pytest.raises(PreservationStorageError, match="Block Public Access"):
        _store(client)


def test_s3_preflight_rejects_non_bucket_owner_enforced_ownership():
    client = FakeS3()
    client.get_bucket_ownership_controls = lambda **kwargs: {
        "OwnershipControls": {"Rules": [{"ObjectOwnership": "BucketOwnerPreferred"}]}
    }
    with pytest.raises(PreservationStorageError, match="BucketOwnerEnforced"):
        _store(client)


def test_s3_preflight_rejects_a_different_region():
    client = FakeS3()
    client.get_bucket_location = lambda **kwargs: {"LocationConstraint": "us-east-1"}
    with pytest.raises(PreservationStorageError, match="region"):
        _store(client)


def test_s3_preflight_rejects_expired_object_retention_on_read():
    client = FakeS3()
    store = _store(client)
    content = b"retention expires"
    stored = store.put_if_absent(_key(content), content, "application/octet-stream")
    client.objects[stored.key]["retention"] = datetime.now(timezone.utc) - timedelta(days=1)
    with pytest.raises(PreservationStorageError, match="retention has expired"):
        store.get(stored.key, stored.version_id)


def test_provider_preflight_performs_real_conditional_write_and_exact_version_read():
    client = FakeS3()
    store = _store(client)
    first = store.verify_write_read_capability()
    second = store.verify_write_read_capability()
    assert first["storage_probe_version_verified"] == "true"
    assert first["storage_probe_period_utc"] == second["storage_probe_period_utc"]
    assert first["storage_probe_sha256"] == second["storage_probe_sha256"]
    assert len(client.objects) == 1
    key = next(iter(client.objects))
    assert key.startswith("provider-preflight/")
    assert client.objects[key]["mode"] == "COMPLIANCE"


def test_provider_rejects_object_with_retention_shorter_than_configured_period():
    client = FakeS3()
    store = _store(client)
    content = b"too-short-retention"
    stored = store.put_if_absent(_key(content), content, "application/octet-stream")
    client.objects[stored.key]["retention"] = client.objects[stored.key]["last_modified"] + timedelta(days=30)
    with pytest.raises(PreservationStorageError, match="shorter than the configured"):
        store.get(stored.key, stored.version_id)


def test_s3_preflight_rejects_missing_required_bucket_policy_control():
    client = FakeS3()
    original = client.get_bucket_policy

    def broken_policy(**kwargs):
        import json
        policy = json.loads(original(**kwargs)["Policy"])
        policy["Statement"] = [
            item for item in policy["Statement"]
            if item["Sid"] != "RequireConditionalCreateOnlyObjectWrites"
        ]
        return {"Policy": json.dumps(policy)}

    client.get_bucket_policy = broken_policy
    with pytest.raises(PreservationStorageError, match="RequireConditionalCreateOnlyObjectWrites"):
        _store(client)


def test_s3_policy_preflight_rejects_deny_scoped_to_only_a_specific_principal():
    client = FakeS3()
    original = client.get_bucket_policy

    def restricted_policy(**kwargs):
        import json
        policy = json.loads(original(**kwargs)["Policy"])
        policy["Statement"][1]["Principal"] = {"AWS": "arn:aws:iam::123456789012:role/limited"}
        return {"Policy": json.dumps(policy)}

    client.get_bucket_policy = restricted_policy
    with pytest.raises(PreservationStorageError, match="all principals"):
        _store(client)


def test_s3_policy_preflight_rejects_extra_condition_that_weakens_deny():
    client = FakeS3()
    original = client.get_bucket_policy

    def weakened_policy(**kwargs):
        import json
        policy = json.loads(original(**kwargs)["Policy"])
        policy["Statement"][1]["Condition"]["StringEquals"] = {"aws:PrincipalTag/ArtifactWriter": "true"}
        return {"Policy": json.dumps(policy)}

    client.get_bucket_policy = weakened_policy
    with pytest.raises(PreservationStorageError, match="weakened or malformed"):
        _store(client)


def test_s3_policy_preflight_rejects_resource_for_another_bucket():
    client = FakeS3()
    original = client.get_bucket_policy

    def wrong_resource_policy(**kwargs):
        import json
        policy = json.loads(original(**kwargs)["Policy"])
        policy["Statement"][1]["Resource"] = "arn:aws:s3:::different-bucket/*"
        return {"Policy": json.dumps(policy)}

    client.get_bucket_policy = wrong_resource_policy
    with pytest.raises(PreservationStorageError, match="exactly this bucket"):
        _store(client)


def test_s3_preflight_rejects_missing_delete_marker_protection():
    client = FakeS3()
    import json
    policy = json.loads(client.get_bucket_policy()["Policy"])
    policy["Statement"] = [
        statement for statement in policy["Statement"]
        if statement["Sid"] != "DenyDeleteMarkerCreation"
    ]
    client.get_bucket_policy = lambda **kwargs: {"Policy": json.dumps(policy)}
    with pytest.raises(PreservationStorageError, match="DenyDeleteMarkerCreation"):
        _store(client)


def test_s3_preflight_rejects_conditional_delete_marker_protection():
    client = FakeS3()
    import json
    policy = json.loads(client.get_bucket_policy()["Policy"])
    for statement in policy["Statement"]:
        if statement["Sid"] == "DenyDeleteMarkerCreation":
            statement["Condition"] = {"Bool": {"aws:SecureTransport": "false"}}
    client.get_bucket_policy = lambda **kwargs: {"Policy": json.dumps(policy)}
    with pytest.raises(PreservationStorageError, match="must be unconditional"):
        _store(client)


def test_s3_preflight_rejects_lifecycle_expiration_that_can_add_delete_markers():
    client = FakeS3()
    client.get_bucket_lifecycle_configuration = lambda **kwargs: {
        "Rules": [{"Status": "Enabled", "Expiration": {"Days": 365}}]
    }
    with pytest.raises(PreservationStorageError, match="lifecycle expiration"):
        _store(client)


def test_s3_preflight_rejects_missing_lifecycle_configuration_guard():
    client = FakeS3()
    import json
    policy = json.loads(client.get_bucket_policy()["Policy"])
    policy["Statement"] = [
        statement for statement in policy["Statement"]
        if statement["Sid"] != "DenyLifecycleConfigurationChanges"
    ]
    client.get_bucket_policy = lambda **kwargs: {"Policy": json.dumps(policy)}
    with pytest.raises(PreservationStorageError, match="DenyLifecycleConfigurationChanges"):
        _store(client)
