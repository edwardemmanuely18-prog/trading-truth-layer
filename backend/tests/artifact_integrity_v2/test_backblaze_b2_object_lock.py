from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO

import pytest
from botocore.exceptions import ClientError

from app.services.artifact_integrity_v2.backblaze_b2_object_lock import (
    BackblazeB2ObjectLockBlobStore,
    _decode_version_id,
)
from app.services.artifact_integrity_v2.preservation_store import (
    PreservationObjectExists,
    PreservationStorageError,
)
from app.services.artifact_integrity_v2.storage_adapter import ContentAddressedArtifactStorage
from app.services.artifact_integrity_v2.inventory import InventoryPage, ObjectInventoryError


class FakeB2:
    def __init__(self, *, days: int = 30, lifecycle=None, acl=None):
        self.days = days
        self.lifecycle = lifecycle
        self.acl = acl or {
            "Owner": {"ID": "owner-1"},
            "Grants": [{"Grantee": {"Type": "CanonicalUser", "ID": "owner-1"}, "Permission": "FULL_CONTROL"}],
        }
        self.objects = {}
        self.put_calls = []
        self.version_counter = 0
        self.delete_markers = []

    def get_bucket_versioning(self, **kwargs):
        return {"Status": "Enabled"}

    def get_object_lock_configuration(self, **kwargs):
        return {"ObjectLockConfiguration": {
            "ObjectLockEnabled": "Enabled",
            "Rule": {"DefaultRetention": {"Mode": "COMPLIANCE", "Days": self.days}},
        }}

    def get_bucket_acl(self, **kwargs):
        return self.acl

    def get_bucket_lifecycle_configuration(self, **kwargs):
        if self.lifecycle is None:
            raise ClientError({"Error": {"Code": "NoSuchLifecycleConfiguration", "Message": "none"},
                               "ResponseMetadata": {"HTTPStatusCode": 404}}, "GetBucketLifecycleConfiguration")
        return {"Rules": self.lifecycle}

    def head_object(self, *, Bucket, Key, VersionId=None):
        candidates = self.objects.get(Key, [])
        selected = next((x for x in candidates if x["VersionId"] == VersionId), None) if VersionId else (candidates[-1] if candidates else None)
        if selected is None:
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "missing"},
                               "ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadObject")
        return {
            "VersionId": selected["VersionId"],
            "Metadata": selected["Metadata"],
            "ContentLength": len(selected["Body"]),
            "ServerSideEncryption": selected["ServerSideEncryption"],
            "LastModified": selected.get("LastModified"),
        }

    def get_object_retention(self, *, Bucket, Key, VersionId):
        selected = next(x for x in self.objects[Key] if x["VersionId"] == VersionId)
        return {"Retention": {"Mode": "COMPLIANCE", "RetainUntilDate": selected["RetainUntilDate"]}}

    def get_object(self, *, Bucket, Key, VersionId):
        selected = next(x for x in self.objects[Key] if x["VersionId"] == VersionId)
        return {"Body": BytesIO(selected["Body"])}


    def list_object_versions(self, *, Bucket, Prefix, MaxKeys, KeyMarker=None, VersionIdMarker=None):
        rows = []
        for key, versions in self.objects.items():
            if not key.startswith(Prefix):
                continue
            for item in versions:
                rows.append(("version", key, item))
        for marker in self.delete_markers:
            if marker["Key"].startswith(Prefix):
                rows.append(("marker", marker["Key"], marker))
        rows.sort(key=lambda x: (x[1], -x[2]["LastModified"].timestamp(), x[2]["VersionId"]))
        if KeyMarker is not None:
            rows = [
                x for x in rows
                if x[1] > KeyMarker or (
                    x[1] == KeyMarker and (
                        VersionIdMarker is None or x[2]["VersionId"] < VersionIdMarker
                    )
                )
            ]
        page = rows[:MaxKeys]
        truncated = len(rows) > MaxKeys
        versions = []
        markers = []
        for kind,key,item in page:
            value = {
                "Key": key, "VersionId": item["VersionId"],
                "LastModified": item["LastModified"], "IsLatest": bool(item.get("IsLatest", True)),
            }
            if kind == "version":
                versions.append(value)
            else:
                markers.append(value)
        result = {"Versions": versions, "DeleteMarkers": markers, "IsTruncated": truncated}
        if truncated and page:
            result["NextKeyMarker"] = page[-1][1]
            result["NextVersionIdMarker"] = page[-1][2]["VersionId"]
        return result

    def get_object_legal_hold(self, *, Bucket, Key, VersionId):
        return {"LegalHold": {"Status": "OFF"}}

    def put_object(self, **kwargs):
        self.put_calls.append(kwargs)
        self.version_counter += 1
        version_id = f"b2-version-{self.version_counter}/opaque"
        record = {
            "VersionId": version_id,
            "Body": bytes(kwargs["Body"]),
            "Metadata": kwargs["Metadata"],
            "ServerSideEncryption": "AES256",
            "LastModified": datetime.now(timezone.utc),
            "RetainUntilDate": datetime.now(timezone.utc) + timedelta(days=self.days),
            "ContentType": kwargs.get("ContentType"),
            "ETag": '"' + sha256(bytes(kwargs["Body"])).hexdigest() + '"',
        }
        self.objects.setdefault(kwargs["Key"], []).append(record)
        return {"VersionId": version_id, "ServerSideEncryption": "AES256"}


def make_store(client=None, *, days=30, lifecycle=None, acl=None):
    client = client or FakeB2(days=days, lifecycle=lifecycle, acl=acl)
    return BackblazeB2ObjectLockBlobStore(
        client, bucket_name="ttl-artifact-integrity-prod", region_name="us-west-004",
        retention_days=days, verify_bucket_configuration=True,
    )


def test_preflight_advertises_all_required_capabilities():
    store = make_store()
    assert store.capabilities.write_once is True
    assert store.capabilities.versioned_reads is True
    assert store.capabilities.read_after_write is True
    assert store.capabilities.retention_locked is True


def test_lifecycle_rules_are_rejected():
    with pytest.raises(PreservationStorageError, match="lifecycle rules"):
        make_store(lifecycle=[{"ID": "expire", "Status": "Enabled", "Expiration": {"Days": 90}}])


def test_lifecycle_read_permission_failure_fails_closed():
    client = FakeB2()
    def denied(**kwargs):
        raise ClientError({"Error": {"Code": "AccessDenied", "Message": "denied"},
                           "ResponseMetadata": {"HTTPStatusCode": 403}}, "GetBucketLifecycleConfiguration")
    client.get_bucket_lifecycle_configuration = denied
    with pytest.raises(
        PreservationStorageError,
        match=r"could not be inspected.*operation=GetBucketLifecycleConfiguration.*provider_code=AccessDenied.*http_status=403",
    ):
        BackblazeB2ObjectLockBlobStore(client, bucket_name="ttl-artifact-integrity-prod",
                                       region_name="us-west-004", retention_days=30)


def test_arbitrary_404_does_not_become_no_lifecycle_configuration():
    client = FakeB2()
    def unknown_404(**kwargs):
        raise ClientError({"Error": {"Code": "AccessDenied", "Message": "hidden"},
                           "ResponseMetadata": {"HTTPStatusCode": 404}}, "GetBucketLifecycleConfiguration")
    client.get_bucket_lifecycle_configuration = unknown_404
    with pytest.raises(PreservationStorageError, match="could not be inspected"):
        BackblazeB2ObjectLockBlobStore(client, bucket_name="ttl-artifact-integrity-prod",
                                       region_name="us-west-004", retention_days=30)


def test_default_retention_days_must_match_exactly():
    client = FakeB2(days=90)
    with pytest.raises(PreservationStorageError, match="exactly match"):
        BackblazeB2ObjectLockBlobStore(
            client, bucket_name="ttl-artifact-integrity-prod",
            region_name="us-west-004", retention_days=30,
        )


def test_public_acl_is_rejected():
    acl = {
        "Owner": {"ID": "owner-1"},
        "Grants": [
            {"Grantee": {"Type": "CanonicalUser", "ID": "owner-1"}, "Permission": "FULL_CONTROL"},
            {"Grantee": {"Type": "Group", "URI": "http://acs.amazonaws.com/groups/global/AllUsers"}, "Permission": "READ"},
        ],
    }
    with pytest.raises(PreservationStorageError, match="public or group"):
        make_store(acl=acl)


def test_versioning_must_be_enabled():
    client = FakeB2()
    client.get_bucket_versioning = lambda **kwargs: {"Status": "Suspended"}
    with pytest.raises(PreservationStorageError, match="versioning"):
        BackblazeB2ObjectLockBlobStore(client, bucket_name="ttl-artifact-integrity-prod",
                                       region_name="us-west-004", retention_days=30)


def test_write_uses_bucket_compliance_default_and_exact_opaque_version_pointer():
    client = FakeB2()
    store = make_store(client)
    content = b"ttl artifact payload"
    digest = sha256(content).hexdigest()
    key = f"workspace/5/artifacts/{digest}"
    stored = store.put_if_absent(key, content, "application/pdf")
    assert stored.key == key
    assert stored.version_id.startswith("b2v1-")
    assert _decode_version_id(stored.version_id) == "b2-version-1/opaque"
    assert store.get(key, stored.version_id) == content
    call = client.put_calls[0]
    assert "ServerSideEncryption" not in call
    assert "ObjectLockMode" not in call
    assert "ObjectLockRetainUntilDate" not in call
    assert call["Metadata"]["ttl-sha256"] == digest


def test_existing_locked_object_is_reused_without_new_version():
    client = FakeB2()
    store = make_store(client)
    content = b"ttl artifact payload"
    digest = sha256(content).hexdigest()
    key = f"workspace/5/artifacts/{digest}"
    first = store.put_if_absent(key, content, "application/pdf")
    second = store.put_if_absent(key, content, "application/pdf")
    assert second.version_id == first.version_id
    assert len(client.put_calls) == 1



def test_existing_locked_object_is_reused_based_on_original_creation_time():
    client = FakeB2()
    store = make_store(client)
    content = b"ttl artifact payload"
    digest = sha256(content).hexdigest()
    key = f"workspace/5/artifacts/{digest}"
    first = store.put_if_absent(key, content, "application/pdf")
    client.objects[key][0]["LastModified"] = datetime.now(timezone.utc) - timedelta(days=10)
    client.objects[key][0]["RetainUntilDate"] = client.objects[key][0]["LastModified"] + timedelta(days=30)
    second = store.put_if_absent(key, content, "application/pdf")
    assert second.version_id == first.version_id
    assert len(client.put_calls) == 1


def test_short_default_lock_period_is_replaced_by_a_fresh_locked_version():
    client = FakeB2()
    store = make_store(client)
    content = b"ttl artifact payload"
    digest = sha256(content).hexdigest()
    key = f"workspace/5/artifacts/{digest}"
    first = store.put_if_absent(key, content, "application/pdf")
    client.objects[key][0]["RetainUntilDate"] = client.objects[key][0]["LastModified"] + timedelta(days=5)
    second = store.put_if_absent(key, content, "application/pdf")
    assert second.version_id != first.version_id
    assert len(client.put_calls) == 2


def test_missing_last_modified_fails_closed_for_existing_object():
    client = FakeB2()
    store = make_store(client)
    content = b"ttl artifact payload"
    digest = sha256(content).hexdigest()
    key = f"workspace/5/artifacts/{digest}"
    store.put_if_absent(key, content, "application/pdf")
    client.objects[key][0].pop("LastModified")
    with pytest.raises(PreservationStorageError, match="LastModified"):
        store.put_if_absent(key, content, "application/pdf")

def test_read_rejects_expired_compliance_retention():
    client = FakeB2()
    store = make_store(client)
    content = b"ttl artifact payload"
    digest = sha256(content).hexdigest()
    key = f"workspace/5/artifacts/{digest}"
    stored = store.put_if_absent(key, content, "application/pdf")
    client.objects[key][0]["RetainUntilDate"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    with pytest.raises(PreservationStorageError, match="retention period has expired"):
        store.get(key, stored.version_id)


def test_put_creates_fresh_version_after_old_retention_expires():
    client = FakeB2()
    store = make_store(client)
    content = b"ttl artifact payload"
    digest = sha256(content).hexdigest()
    key = f"workspace/5/artifacts/{digest}"
    first = store.put_if_absent(key, content, "application/pdf")
    client.objects[key][0]["RetainUntilDate"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    second = store.put_if_absent(key, content, "application/pdf")
    assert second.version_id != first.version_id
    assert store.get(key, second.version_id) == content
    assert len(client.put_calls) == 2


def test_wrong_bytes_for_content_addressed_key_are_rejected():
    store = make_store()
    content = b"correct bytes"
    wrong_digest = sha256(b"different bytes").hexdigest()
    with pytest.raises(ValueError, match="does not match"):
        store.put_if_absent(f"artifacts/{wrong_digest}", content, "application/pdf")


def test_missing_version_id_fails_closed():
    client = FakeB2()
    store = make_store(client)
    client.put_object = lambda **kwargs: {"ServerSideEncryption": "AES256"}
    content = b"ttl artifact payload"
    digest = sha256(content).hexdigest()
    with pytest.raises(PreservationStorageError, match="VersionId"):
        store.put_if_absent(f"artifacts/{digest}", content, "application/pdf")


def test_read_rejects_malformed_version_token():
    store = make_store()
    with pytest.raises(PreservationStorageError, match="pointer is malformed"):
        store.get("artifacts/" + sha256(b"x").hexdigest(), "not-a-version")


def test_preflight_probe_creates_and_reads_versioned_object():
    client = FakeB2()
    store = make_store(client)
    result = store.verify_write_read_capability()
    assert result["storage_probe"] == "WRITE_READ_VERIFIED"
    assert result["storage_probe_version"] == "PINNED"
    assert len(client.put_calls) == 1


def test_ttl_storage_adapter_pointer_round_trips_exact_b2_version():
    client = FakeB2()
    store = make_store(client)
    adapter = ContentAddressedArtifactStorage(workspace_id=17, store=store)
    content = b"PTL certificate bytes for version-pinned storage test"
    artifact = adapter.put("ptl/certificate/123", content, "application/pdf")
    assert artifact.key.startswith("ttlcas1-")
    assert adapter.get(artifact.key) == content
    assert "ServerSideEncryption" not in client.put_calls[0]



@pytest.mark.parametrize(
    "method,operation",
    [
        ("get_bucket_versioning", "GetBucketVersioning"),
        ("get_object_lock_configuration", "GetObjectLockConfiguration"),
        ("get_bucket_acl", "GetBucketAcl"),
    ],
)
def test_bucket_preflight_reports_safe_stage_and_provider_status(method, operation):
    client = FakeB2()

    def denied(**kwargs):
        raise ClientError(
            {
                "Error": {"Code": "AccessDenied", "Message": "private-test-secret-must-not-appear"},
                "ResponseMetadata": {"HTTPStatusCode": 403},
            },
            operation,
        )

    setattr(client, method, denied)
    with pytest.raises(PreservationStorageError) as exc_info:
        BackblazeB2ObjectLockBlobStore(
            client,
            bucket_name="ttl-artifact-integrity-prod",
            region_name="us-west-004",
            retention_days=30,
        )

    message = str(exc_info.value)
    assert f"operation={operation}" in message
    assert "provider_code=AccessDenied" in message
    assert "http_status=403" in message
    assert "private-test-secret" not in message


def test_b2_version_inventory_returns_exact_versions_and_delete_markers_as_best_effort():
    client = FakeB2()
    store = make_store(client)
    content = b"immutable inventory content"
    digest = sha256(content).hexdigest()
    key = f"workspaces/5/original/sha256/{digest[:2]}/{digest}"
    stored = store.put_if_absent(key, content, "application/pdf")
    marker = {
        "Key": f"workspaces/5/original/sha256/{'b'*2}/{'b'*64}",
        "VersionId": "delete-marker/opaque",
        "LastModified": datetime.now(timezone.utc),
        "IsLatest": True,
    }
    client.delete_markers.append(marker)

    page = store.list_versions(prefix="workspaces/5/", continuation_token=None, page_size=20)

    assert isinstance(page, InventoryPage)
    assert page.snapshot_id is None
    assert len(page.objects) == 2
    object_row = next(x for x in page.objects if not x.is_delete_marker)
    marker_row = next(x for x in page.objects if x.is_delete_marker)
    assert object_row.version_id == stored.version_id
    assert object_row.retention_mode == "COMPLIANCE"
    assert object_row.legal_hold is False
    assert object_row.provider_checksum_sha256 == digest
    assert marker_row.byte_length == 0
    assert marker_row.retention_mode == "UNKNOWN"
    assert marker_row.legal_hold is None
    assert store.inventory_includes_all_versions is True
    assert store.inventory_includes_delete_markers is True


def test_b2_inventory_rejects_non_workspace_prefix():
    store = make_store()
    with pytest.raises(ValueError, match="exact workspace object prefix"):
        store.list_versions(prefix="workspaces/5/original/", continuation_token=None, page_size=10)


def test_b2_inventory_rejects_malformed_continuation_token():
    store = make_store()
    with pytest.raises(PreservationStorageError, match="continuation token"):
        store.list_versions(prefix="workspaces/5/", continuation_token="not-a-token", page_size=10)


def test_b2_bounded_read_checks_byte_budget_and_exact_version():
    client = FakeB2()
    store = make_store(client)
    content = b"bounded exact object"
    digest = sha256(content).hexdigest()
    key = f"workspaces/5/original/sha256/{digest[:2]}/{digest}"
    stored = store.put_if_absent(key, content, "application/pdf")
    assert store.get_bounded(key, stored.version_id, max_bytes=len(content)) == content
    with pytest.raises(PreservationStorageError, match="read budget"):
        store.get_bounded(key, stored.version_id, max_bytes=len(content)-1)
    with pytest.raises(PreservationStorageError, match="pointer is malformed"):
        store.get_bounded(key, "not-a-version", max_bytes=len(content))
