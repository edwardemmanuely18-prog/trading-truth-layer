from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4
import hashlib

import pytest

from app.services.artifact_integrity_v2 import ptl_integration


ARTIFACT_TYPES = (
    "VERIFICATION_CERTIFICATE",
    "ALLOCATOR_DUE_DILIGENCE_REPORT",
    "INSTITUTIONAL_CLAIM_REPORT",
    "EVIDENCE_BUNDLE",
    "INVESTIGATION_REPORT_PROJECTION",
)


class _Mappings:
    def __init__(self, row):
        self._row = row

    def one_or_none(self):
        return self._row


class _Result:
    def __init__(self, row):
        self._row = row

    def mappings(self):
        return _Mappings(self._row)


class _IntegritySession:
    def __init__(self, row, events=None):
        self.row = row
        self.events = events if events is not None else []
        self.parameters = None

    def execute(self, statement, parameters):
        self.events.append("aiv2_reference_read")
        self.parameters = parameters
        return _Result(self.row)


def _request(artifact_type="INSTITUTIONAL_CLAIM_REPORT"):
    artifact_id = uuid4()
    content = b"%PDF-1.7\nptl test artifact\n"
    return SimpleNamespace(
        workspace_id=27,
        producer_domain="PUBLIC_TRUST_LAYER",
        producer_kind=artifact_type,
        producer_artifact_ref=str(artifact_id),
        producer_version="PTL_ARTIFACT_SERVICE/1.0.0",
        artifact_version=3,
        artifact_role="PTL_INTERNAL_ARTIFACT",
        classification="CONFIDENTIAL",
        file_name="report.pdf",
        media_type="application/pdf",
        content=content,
        actor_user_id=91,
        artifact_id=artifact_id,
    )


def _registration_row(request):
    digest = hashlib.sha256(request.content).hexdigest()
    return {
        "workspace_id": request.workspace_id,
        "artifact_id": str(request.artifact_id),
        "artifact_version": request.artifact_version,
        "producer_domain": "PUBLIC_TRUST_LAYER",
        "producer_kind": request.producer_kind,
        "producer_artifact_ref": str(request.artifact_id),
        "producer_version": request.producer_version,
        "artifact_role": request.artifact_role,
        "classification": request.classification,
        "file_name": request.file_name,
        "media_type": request.media_type,
        "content_sha256": digest,
        "byte_length": len(request.content),
        "manifest_sha256": "a" * 64,
        "signing_key_id": "ttl-test-ed25519-key",
        "storage_provider": "BACKBLAZE_B2_OBJECT_LOCK_V1",
        "storage_key": (
            f"workspaces/{request.workspace_id}/original/sha256/"
            f"{digest[:2]}/{digest}"
        ),
        "storage_version_id": "provider-version-1",
        "storage_immutable": True,
        "actor_user_id": request.actor_user_id,
    }


def _stored():
    return SimpleNamespace(
        key="ttlcas1-" + ("b" * 64),
        sha256=None,
        byte_length=0,
    )


def _valid_result(request):
    return SimpleNamespace(
        workspace_id=request.workspace_id,
        artifact_id=request.artifact_id,
        artifact_version=request.artifact_version,
        manifest_sha256="a" * 64,
        signing_key_id="ttl-test-ed25519-key",
    )




def _bound_reconciliation_runtime(ptl_session, integrity_session, workspace_id, shared_storage):
    runtime = object.__new__(ptl_integration.ArtifactIntegrityProducerRuntime)
    object.__setattr__(runtime, "session", ptl_session)
    object.__setattr__(runtime, "integrity_session", integrity_session)
    object.__setattr__(runtime, "workspace_id", workspace_id)
    object.__setattr__(runtime, "storage", SimpleNamespace(shared=shared_storage))
    ptl_session.info[ptl_integration.RUNTIME_SESSION_INFO_KEY] = runtime
    return runtime


def _shared_storage_for(request):
    digest = hashlib.sha256(request.content).hexdigest()
    expected_key = (
        f"workspaces/{request.workspace_id}/original/sha256/"
        f"{digest[:2]}/{digest}"
    )

    class SharedStorage:
        def _decode_pointer(self, pointer):
            assert pointer.startswith("ttlcas1-")
            return SimpleNamespace(
                provider="BACKBLAZE_B2_OBJECT_LOCK_V1",
                key=expected_key,
                version_id="provider-version-1",
                immutable=True,
            )

    return SimpleNamespace(shared=SharedStorage())


@pytest.mark.parametrize("artifact_type", ARTIFACT_TYPES)
def test_ptl_aiv2_reference_verification_covers_all_ptl_artifact_types(artifact_type):
    request = _request(artifact_type)
    row = _registration_row(request)
    digest = hashlib.sha256(request.content).hexdigest()
    stored = SimpleNamespace(
        key="ttlcas1-" + ("b" * 64),
        sha256=digest,
        byte_length=len(request.content),
    )
    events = []
    integrity_session = _IntegritySession(row, events)
    runtime = SimpleNamespace(
        session=object(),
        integrity_session=integrity_session,
        storage=_shared_storage_for(request),
        workspace_id=request.workspace_id,
    )

    ptl_integration._validate_ptl_aiv2_registration(
        runtime, request, stored, _valid_result(request)
    )

    assert events == ["aiv2_reference_read"]
    assert integrity_session.parameters == {
        "workspace_id": request.workspace_id,
        "artifact_id": str(request.artifact_id),
        "artifact_version": request.artifact_version,
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("workspace_id", 28),
        ("producer_kind", "OTHER_REPORT"),
        ("producer_artifact_ref", str(uuid4())),
        ("producer_version", "OTHER_PRODUCER_VERSION"),
        ("artifact_role", "REPORT_OUTPUT"),
        ("classification", "INTERNAL"),
        ("file_name", "other.pdf"),
        ("media_type", "application/octet-stream"),
        ("content_sha256", "f" * 64),
        ("manifest_sha256", "f" * 64),
        ("signing_key_id", "different-signing-key"),
        ("storage_provider", "OTHER_PROVIDER"),
        ("storage_version_id", "other-version"),
        ("storage_immutable", False),
        ("actor_user_id", 92),
    ],
)
def test_ptl_aiv2_reference_verification_rejects_record_mismatch(field, value):
    request = _request()
    row = _registration_row(request)
    row[field] = value
    digest = hashlib.sha256(request.content).hexdigest()
    stored = SimpleNamespace(
        key="ttlcas1-" + ("b" * 64),
        sha256=digest,
        byte_length=len(request.content),
    )
    runtime = SimpleNamespace(
        session=object(),
        integrity_session=_IntegritySession(row),
        storage=_shared_storage_for(request),
        workspace_id=request.workspace_id,
    )

    with pytest.raises(ptl_integration.PTLArtifactIntegrityError):
        ptl_integration._validate_ptl_aiv2_registration(
            runtime, request, stored, _valid_result(request)
        )


def test_ptl_aiv2_reference_requires_independent_sessions():
    request = _request()
    digest = hashlib.sha256(request.content).hexdigest()
    stored = SimpleNamespace(
        key="ttlcas1-" + ("b" * 64),
        sha256=digest,
        byte_length=len(request.content),
    )
    same_session = _IntegritySession(_registration_row(request))
    runtime = SimpleNamespace(
        session=same_session,
        integrity_session=same_session,
        storage=_shared_storage_for(request),
        workspace_id=request.workspace_id,
    )

    with pytest.raises(ptl_integration.PTLArtifactIntegrityError, match="distinct AIV2"):
        ptl_integration._validate_ptl_aiv2_registration(
            runtime, request, stored, _valid_result(request)
        )


def test_ptl_aiv2_reference_rejects_missing_secondary_record():
    request = _request()
    digest = hashlib.sha256(request.content).hexdigest()
    stored = SimpleNamespace(
        key="ttlcas1-" + ("b" * 64),
        sha256=digest,
        byte_length=len(request.content),
    )
    runtime = SimpleNamespace(
        session=object(),
        integrity_session=_IntegritySession(None),
        storage=_shared_storage_for(request),
        workspace_id=request.workspace_id,
    )

    with pytest.raises(ptl_integration.PTLArtifactIntegrityError, match="not visible"):
        ptl_integration._validate_ptl_aiv2_registration(
            runtime, request, stored, _valid_result(request)
        )


@pytest.mark.parametrize(
    ("sqlstate", "constraint", "expected"),
    [
        ("23505", "pk_ttl_ptl_artifacts_v2", True),
        ("23505", "uq_ttl_ptl_artifact_integrity_record_v2", True),
        ("23503", "fk_ttl_ptl_artifact_integrity_record_v2", False),
        ("23514", "ck_ttl_ptl_artifact_integrity_link_v2", False),
        ("23505", "some_other_unique_constraint", False),
        ("23502", None, False),
    ],
)
def test_ptl_integrity_error_is_only_mapped_for_known_unique_conflicts(
    sqlstate, constraint, expected
):
    from app.services.public_trust_layer_v2.services import artifact_service

    original = SimpleNamespace(
        sqlstate=sqlstate,
        diag=SimpleNamespace(constraint_name=constraint),
    )
    error = artifact_service.IntegrityError("statement", {}, original)
    result = artifact_service._classify_ptl_artifact_integrity_error(error)
    assert (result is not None) is expected


def test_cross_database_reconciliation_reports_aiv2_orphan_without_mutation(monkeypatch):
    from app.models.public_trust_layer_v2 import PTLArtifactV2

    request = _request()
    record = _registration_row(request)
    record["artifact_id"] = str(request.artifact_id)

    ptl_row = SimpleNamespace(
        workspace_id=request.workspace_id,
        artifact_id=request.artifact_id,
        artifact_version=request.artifact_version,
        integrity_artifact_id=request.artifact_id,
        integrity_artifact_version=request.artifact_version,
        integrity_manifest_sha256="a" * 64,
        integrity_signing_key_id="ttl-test-ed25519-key",
        artifact_type=request.producer_kind,
        classification=request.classification,
        file_name=request.file_name,
        media_type=request.media_type,
        content_sha256=hashlib.sha256(request.content).hexdigest(),
        byte_length=len(request.content),
        created_by_user_id=request.actor_user_id,
        storage_key="ttlcas1-" + ("b" * 64),
    )

    orphan = dict(record)
    orphan_id = uuid4()
    orphan.update({
        "artifact_id": str(orphan_id),
        "producer_artifact_ref": str(orphan_id),
        "artifact_version": 1,
    })

    class ScopeMappings:
        def one(self):
            return {
                "workspace_id": request.workspace_id,
                "transaction_isolation": "repeatable read",
                "transaction_read_only": "on",
            }

    class ScopeResult:
        def mappings(self):
            return ScopeMappings()

    class Query:
        def filter(self, *args, **kwargs):
            return self

        def all(self):
            return [ptl_row]

    class PTLSession:
        def __init__(self):
            self.info = {}
        def execute(self, statement):
            return ScopeResult()

        def query(self, model):
            assert model is PTLArtifactV2
            return Query()

    class ReconcileMappings:
        def all(self):
            return [record, orphan]

    class ReconcileResult:
        def mappings(self):
            return ReconcileMappings()

    class AIV2Session:
        def __init__(self):
            self.scope_calls = 0

        def execute(self, statement, parameters=None):
            if parameters is None:
                return ScopeResult()
            assert parameters == {"workspace_id": request.workspace_id}
            return ReconcileResult()

    ptl_session = PTLSession()
    aiv2_session = AIV2Session()

    class SharedStorage:
        def _decode_pointer(self, pointer):
            assert pointer.startswith("ttlcas1-")
            return SimpleNamespace(
                provider="BACKBLAZE_B2_OBJECT_LOCK_V1",
                key=record["storage_key"],
                version_id="provider-version-1",
                immutable=True,
            )

    runtime = _bound_reconciliation_runtime(
        ptl_session, aiv2_session, request.workspace_id, SharedStorage()
    )

    report = ptl_integration.reconcile_ptl_aiv2_cross_database_references(
        ptl_session, aiv2_session, workspace_id=request.workspace_id, runtime=runtime
    )

    assert report.workspace_id == request.workspace_id
    assert report.ptl_linked_count == 1
    assert report.aiv2_ptl_registration_count == 2
    assert report.matched_count == 1
    assert report.legacy_unlinked_count == 0
    assert len(report.findings) == 1
    assert report.findings[0].finding_code == "AIV2_PTL_REGISTRATION_WITHOUT_PTL_REFERENCE"


def test_ptl_registration_is_verified_before_secondary_commit(monkeypatch):
    events = []

    class FakeRuntime:
        def __init__(self):
            self.workspace_id = 27

        def register_and_store(self, request, logical_storage_key):
            events.append("register_and_store")
            return SimpleNamespace(key="ttlcas1-" + ("c" * 64)), object()

        def commit_integrity(self):
            events.append("commit_integrity")

        def rollback_integrity(self):
            events.append("rollback_integrity")

    monkeypatch.setattr(
        ptl_integration, "ArtifactIntegrityProducerRuntime", FakeRuntime
    )
    monkeypatch.setattr(
        ptl_integration,
        "_validate_ptl_aiv2_registration",
        lambda runtime, request, stored, registration: events.append("verify_aiv2_record"),
    )

    request = SimpleNamespace(workspace_id=27)
    runtime = FakeRuntime()

    ptl_integration.register_and_store_ptl_artifact(
        runtime, request, "reports/opaque/key"
    )

    assert events == ["register_and_store", "verify_aiv2_record", "commit_integrity"]


def test_ptl_registration_rolls_back_if_cross_database_verification_fails(monkeypatch):
    events = []

    class FakeRuntime:
        def __init__(self):
            self.workspace_id = 27

        def register_and_store(self, request, logical_storage_key):
            events.append("register_and_store")
            return SimpleNamespace(key="ttlcas1-" + ("c" * 64)), object()

        def commit_integrity(self):
            events.append("commit_integrity")

        def rollback_integrity(self):
            events.append("rollback_integrity")

    monkeypatch.setattr(
        ptl_integration, "ArtifactIntegrityProducerRuntime", FakeRuntime
    )

    def reject(*args):
        events.append("verify_aiv2_record")
        raise ptl_integration.PTLArtifactIntegrityError("verification failed")

    monkeypatch.setattr(ptl_integration, "_validate_ptl_aiv2_registration", reject)

    request = SimpleNamespace(workspace_id=27)
    with pytest.raises(ptl_integration.PTLArtifactIntegrityError):
        ptl_integration.register_and_store_ptl_artifact(
            FakeRuntime(), request, "reports/opaque/key"
        )

    assert events == [
        "register_and_store",
        "verify_aiv2_record",
        "rollback_integrity",
    ]


def test_ptl_aiv2_registration_response_identity_must_match_request():
    request = _request()
    row = _registration_row(request)
    digest = hashlib.sha256(request.content).hexdigest()
    stored = SimpleNamespace(
        key="ttlcas1-" + ("b" * 64),
        sha256=digest,
        byte_length=len(request.content),
    )
    runtime = SimpleNamespace(
        session=object(),
        integrity_session=_IntegritySession(row),
        storage=_shared_storage_for(request),
        workspace_id=request.workspace_id,
    )
    invalid_registration = _valid_result(request)
    invalid_registration.artifact_id = uuid4()

    with pytest.raises(ptl_integration.PTLArtifactIntegrityError, match="registration identity"):
        ptl_integration._validate_ptl_aiv2_registration(
            runtime, request, stored, invalid_registration
        )


def test_ptl_aiv2_storage_pointer_must_resolve_to_exact_content_address():
    request = _request()
    row = _registration_row(request)
    digest = hashlib.sha256(request.content).hexdigest()
    stored = SimpleNamespace(
        key="ttlcas1-" + ("b" * 64),
        sha256=digest,
        byte_length=len(request.content),
    )

    class WrongSharedStorage:
        def _decode_pointer(self, pointer):
            return SimpleNamespace(
                key="workspaces/999/original/sha256/aa/" + ("a" * 64),
                version_id="provider-version-1",
                immutable=True,
            )

    runtime = SimpleNamespace(
        session=object(),
        integrity_session=_IntegritySession(row),
        storage=SimpleNamespace(shared=WrongSharedStorage()),
        workspace_id=request.workspace_id,
    )

    with pytest.raises(ptl_integration.PTLArtifactIntegrityError, match="exact workspace"):
        ptl_integration._validate_ptl_aiv2_registration(
            runtime, request, stored, _valid_result(request)
        )


def test_reconciliation_allows_distinct_aiv2_identity_when_producer_reference_matches_ptl():
    from app.models.public_trust_layer_v2 import PTLArtifactV2

    request = _request()
    record = _registration_row(request)
    aiv2_id = uuid4()
    record["artifact_id"] = str(aiv2_id)
    record["producer_artifact_ref"] = str(request.artifact_id)

    ptl_row = SimpleNamespace(
        workspace_id=request.workspace_id,
        artifact_id=request.artifact_id,
        artifact_version=request.artifact_version,
        integrity_artifact_id=aiv2_id,
        integrity_artifact_version=request.artifact_version,
        integrity_manifest_sha256=record["manifest_sha256"],
        integrity_signing_key_id=record["signing_key_id"],
        artifact_type=request.producer_kind,
        classification=request.classification,
        file_name=request.file_name,
        media_type=request.media_type,
        content_sha256=record["content_sha256"],
        byte_length=record["byte_length"],
        created_by_user_id=request.actor_user_id,
        storage_key="ttlcas1-" + ("b" * 64),
    )

    class ScopeMappings:
        def one(self):
            return {
                "workspace_id": request.workspace_id,
                "transaction_isolation": "repeatable read",
                "transaction_read_only": "on",
            }

    class ScopeResult:
        def mappings(self):
            return ScopeMappings()

    class Query:
        def filter(self, *args, **kwargs):
            return self
        def all(self):
            return [ptl_row]

    class PTLSession:
        def __init__(self):
            self.info = {}
        def execute(self, statement):
            return ScopeResult()
        def query(self, model):
            assert model is PTLArtifactV2
            return Query()

    class AIV2Mappings:
        def all(self):
            return [record]

    class AIV2Result:
        def mappings(self):
            return AIV2Mappings()

    class AIV2Session:
        def __init__(self):
            self.calls = 0
        def execute(self, statement, parameters=None):
            self.calls += 1
            return ScopeResult() if parameters is None else AIV2Result()

    ptl_session = PTLSession()
    aiv2_session = AIV2Session()

    class SharedStorage:
        def _decode_pointer(self, pointer):
            assert pointer.startswith("ttlcas1-")
            return SimpleNamespace(
                provider="BACKBLAZE_B2_OBJECT_LOCK_V1",
                key=record["storage_key"],
                version_id="provider-version-1",
                immutable=True,
            )

    runtime = _bound_reconciliation_runtime(
        ptl_session, aiv2_session, request.workspace_id, SharedStorage()
    )

    report = ptl_integration.reconcile_ptl_aiv2_cross_database_references(
        ptl_session, aiv2_session, workspace_id=request.workspace_id, runtime=runtime
    )
    assert report.clean is True
    assert report.matched_count == 1


def test_cross_database_reconciliation_rejects_workspace_scope_mismatch(monkeypatch):
    class ScopeMappings:
        def one(self):
            return {
                "workspace_id": 28,
                "transaction_isolation": "repeatable read",
                "transaction_read_only": "on",
            }

    class ScopeResult:
        def mappings(self):
            return ScopeMappings()

    class Session:
        def execute(self, statement, parameters=None):
            return ScopeResult()

    ptl_session = Session()
    aiv2_session = Session()
    ptl_session.info = {}
    runtime = _bound_reconciliation_runtime(
        ptl_session, aiv2_session, 27,
        SimpleNamespace(_decode_pointer=lambda value: None),
    )

    with pytest.raises(ptl_integration.PTLArtifactIntegrityError, match="workspace"):
        ptl_integration.reconcile_ptl_aiv2_cross_database_references(
            ptl_session, aiv2_session, workspace_id=27, runtime=runtime
        )
