from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.api.authorization_v2_deps import V2WorkspaceAuthorization
from app.services.artifact_integrity_v2.integration_mode import ArtifactIntegrityMode
from app.services.artifact_integrity_v2.preservation_store import StorageCapabilities, StoredObjectVersion
from app.services.artifact_integrity_v2.producer_runtime import (
    RUNTIME_SESSION_INFO_KEY,
    resolve_artifact_integrity_runtime,
)
from app.services.artifact_integrity_v2.request_bootstrap import (
    ArtifactIntegrityBootstrapError,
    ArtifactIntegrityProviderBundle,
    BOOTSTRAP_CONTEXT_SESSION_INFO_KEY,
    bootstrap_artifact_integrity_runtime,
)


class FakeSession:
    def __init__(self):
        self.info = {}
        self._transaction = object()
        self.commit_count = 0
        self.rollback_count = 0

    def commit(self):
        self.commit_count += 1
        self._transaction = None

    def rollback(self):
        self.rollback_count += 1
        self._transaction = None

    def get_transaction(self):
        return self._transaction

    def execute(self, *args, **kwargs):
        raise AssertionError("bootstrap must not execute SQL or alter RLS context")


class FakeImmutableStore:
    provider_id = "TEST_RETENTION_LOCKED_STORE"
    capabilities = StorageCapabilities(
        write_once=True,
        versioned_reads=True,
        read_after_write=True,
        retention_locked=True,
    )

    def __init__(self):
        self.objects = {}

    def put_if_absent(self, key, content, media_type):
        self.objects.setdefault((key, key.rsplit("/", 1)[-1]), bytes(content))
        return StoredObjectVersion(key=key, version_id=key.rsplit("/", 1)[-1])

    def get(self, key, version_id):
        return self.objects[(key, version_id)]


class FakePrivateKeyProvider:
    def sign(self, key_id, message):
        raise AssertionError("test exercises bootstrap only; signing must not occur")


class FakeLegacyStorage:
    def get(self, key):
        return b"legacy"

    def delete(self, key):
        return None


def _authorization(workspace_id=17, user_id=29):
    return V2WorkspaceAuthorization(
        workspace_id=workspace_id,
        user_id=user_id,
        user=object(),
        membership=object(),
        context=object(),
        service=object(),
        effective_access=object(),
    )


def _request(factory=None):
    state = SimpleNamespace()
    if factory is not None:
        state.ttl_artifact_integrity_provider_factory_v2 = factory
    return SimpleNamespace(app=SimpleNamespace(state=state))


def _factory(*, immutable_store=None, private_key_provider=None, calls=None):
    def provider_factory(*, session, workspace_id, actor_user_id, producer):
        if calls is not None:
            calls.append((session, workspace_id, actor_user_id, producer))
        return ArtifactIntegrityProviderBundle(
            immutable_store=immutable_store or FakeImmutableStore(),
            private_key_provider=private_key_provider,
        )
    return provider_factory


def test_disabled_mode_without_provider_factory_preserves_legacy_path(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    session = FakeSession()

    runtime = bootstrap_artifact_integrity_runtime(
        _request(), session, _authorization(), producer="PTL",
    )

    assert runtime is None
    assert RUNTIME_SESSION_INFO_KEY not in session.info
    assert BOOTSTRAP_CONTEXT_SESSION_INFO_KEY not in session.info


def test_disabled_mode_can_bind_runtime_for_existing_shared_pointer_reads(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    session = FakeSession()
    calls = []
    request = _request(_factory(private_key_provider=None, calls=calls))
    monkeypatch.setattr(
        "app.services.artifact_integrity_v2.request_bootstrap._legacy_storage",
        lambda producer, db: FakeLegacyStorage(),
    )

    runtime = bootstrap_artifact_integrity_runtime(
        request, session, _authorization(), producer="PTL",
    )

    assert runtime is not None
    assert runtime.session is session
    assert runtime.workspace_id == 17
    assert calls == [(session, 17, 29, "PTL")]
    assert session.info[RUNTIME_SESSION_INFO_KEY] is runtime
    assert resolve_artifact_integrity_runtime(session, 17) is None
    assert session.info[BOOTSTRAP_CONTEXT_SESSION_INFO_KEY] == {
        "producer": "PTL",
        "workspace_id": 17,
        "actor_user_id": 29,
        "provider_id": "TEST_RETENTION_LOCKED_STORE",
        "mode": "DISABLED",
    }
    # The key directory is constructed with the same request Session.
    assert runtime.registrar._signer._directory._session is session


def test_enforce_mode_requires_application_provider_factory(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")

    with pytest.raises(ArtifactIntegrityBootstrapError, match="provider_factory_v2"):
        bootstrap_artifact_integrity_runtime(
            _request(), FakeSession(), _authorization(), producer="IIS",
        )


def test_enforce_mode_rejects_non_retention_locked_storage(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    store = FakeImmutableStore()
    store.capabilities = StorageCapabilities(
        write_once=True,
        versioned_reads=True,
        read_after_write=True,
        retention_locked=False,
    )
    request = _request(_factory(immutable_store=store, private_key_provider=FakePrivateKeyProvider()))

    with pytest.raises(ArtifactIntegrityBootstrapError, match="provider retention lock"):
        bootstrap_artifact_integrity_runtime(
            request, FakeSession(), _authorization(), producer="IIS",
            integrity_session=FakeSession(),
        )


def test_enforce_mode_binds_exact_session_workspace_and_actor(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    session = FakeSession()
    integrity_session = FakeSession()
    calls = []
    request = _request(_factory(private_key_provider=FakePrivateKeyProvider(), calls=calls))
    monkeypatch.setattr(
        "app.services.artifact_integrity_v2.request_bootstrap._legacy_storage",
        lambda producer, db: FakeLegacyStorage(),
    )

    runtime = bootstrap_artifact_integrity_runtime(
        request, session, _authorization(), producer="IIS",
        integrity_session=integrity_session,
    )

    assert runtime is not None
    assert runtime.session is session
    assert runtime.integrity_session is integrity_session
    assert runtime.workspace_id == 17
    assert resolve_artifact_integrity_runtime(session, 17) is runtime
    assert runtime.registrar._session is integrity_session
    assert runtime.registrar._signer._directory._session is integrity_session
    assert calls == [(session, 17, 29, "IIS")]


def test_same_session_bootstrap_is_idempotent_for_same_binding(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    session = FakeSession()
    integrity_session = FakeSession()
    calls = []
    request = _request(_factory(private_key_provider=FakePrivateKeyProvider(), calls=calls))
    monkeypatch.setattr(
        "app.services.artifact_integrity_v2.request_bootstrap._legacy_storage",
        lambda producer, db: FakeLegacyStorage(),
    )

    first = bootstrap_artifact_integrity_runtime(
        request, session, _authorization(), producer="PTL", integrity_session=integrity_session,
    )
    second = bootstrap_artifact_integrity_runtime(
        request, session, _authorization(), producer="PTL", integrity_session=integrity_session,
    )

    assert first is second
    assert len(calls) == 1


def test_same_session_cannot_be_rebound_to_other_workspace_actor_or_producer(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    session = FakeSession()
    integrity_session = FakeSession()
    request = _request(_factory(private_key_provider=FakePrivateKeyProvider()))
    monkeypatch.setattr(
        "app.services.artifact_integrity_v2.request_bootstrap._legacy_storage",
        lambda producer, db: FakeLegacyStorage(),
    )
    bootstrap_artifact_integrity_runtime(
        request, session, _authorization(), producer="PTL", integrity_session=integrity_session,
    )

    with pytest.raises(ArtifactIntegrityBootstrapError, match="different actor, workspace or producer"):
        bootstrap_artifact_integrity_runtime(
            request, session, _authorization(workspace_id=18), producer="PTL", integrity_session=integrity_session,
        )
    with pytest.raises(ArtifactIntegrityBootstrapError, match="different actor, workspace or producer"):
        bootstrap_artifact_integrity_runtime(
            request, session, _authorization(user_id=30), producer="PTL", integrity_session=integrity_session,
        )
    with pytest.raises(ArtifactIntegrityBootstrapError, match="different actor, workspace or producer"):
        bootstrap_artifact_integrity_runtime(
            request, session, _authorization(), producer="IIS", integrity_session=integrity_session,
        )


def test_unknown_mode_is_rejected(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "SOMETHING_ELSE")
    with pytest.raises(ArtifactIntegrityBootstrapError, match="must be DISABLED or ENFORCE"):
        bootstrap_artifact_integrity_runtime(
            _request(), FakeSession(), _authorization(), producer="PTL",
        )


def test_enforce_mode_rejects_missing_private_key_provider(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    request = _request(_factory(private_key_provider=None))
    with pytest.raises(ArtifactIntegrityBootstrapError, match="private-key signing provider"):
        bootstrap_artifact_integrity_runtime(
            request, FakeSession(), _authorization(), producer="PTL",
            integrity_session=FakeSession(),
        )


def test_invalid_producer_is_rejected(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    with pytest.raises(ArtifactIntegrityBootstrapError, match="producer must be PTL, IIS, PROVIDER_REPORTING or DG_ARCHIVAL"):
        bootstrap_artifact_integrity_runtime(
            _request(), FakeSession(), _authorization(), producer="REPORTING",
        )


def test_provider_factory_must_not_commit_or_replace_request_transaction(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    session = FakeSession()
    original_transaction = session.get_transaction()

    def committing_factory(*, session, workspace_id, actor_user_id, producer):
        session._transaction = object()  # Simulate commit followed by an implicit new transaction.
        return ArtifactIntegrityProviderBundle(
            immutable_store=FakeImmutableStore(),
            private_key_provider=FakePrivateKeyProvider(),
        )

    request = _request(committing_factory)
    with pytest.raises(ArtifactIntegrityBootstrapError, match="preserve the authorization-owned request transaction"):
        bootstrap_artifact_integrity_runtime(
            request, session, _authorization(), producer="PTL",
            integrity_session=FakeSession(),
        )

    assert session.get_transaction() is not original_transaction
    assert RUNTIME_SESSION_INFO_KEY not in session.info
    assert BOOTSTRAP_CONTEXT_SESSION_INFO_KEY not in session.info


def test_provider_factory_requires_authorization_owned_transaction(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    session = FakeSession()
    session._transaction = None
    calls = []
    request = _request(_factory(private_key_provider=FakePrivateKeyProvider(), calls=calls))

    with pytest.raises(ArtifactIntegrityBootstrapError, match="V2 authorization must establish the request transaction"):
        bootstrap_artifact_integrity_runtime(
            request, session, _authorization(), producer="PTL",
            integrity_session=FakeSession(),
        )

    assert calls == []
    assert RUNTIME_SESSION_INFO_KEY not in session.info


def test_enforce_mode_requires_independent_integrity_session(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    request = _request(_factory(private_key_provider=FakePrivateKeyProvider()))
    monkeypatch.setattr(
        "app.services.artifact_integrity_v2.request_bootstrap._legacy_storage",
        lambda producer, db: FakeLegacyStorage(),
    )
    with pytest.raises(ArtifactIntegrityBootstrapError, match="independent Artifact Integrity V2 persistence Session"):
        bootstrap_artifact_integrity_runtime(
            request, FakeSession(), _authorization(), producer="PTL",
        )


def test_runtime_commits_only_the_independent_integrity_session(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    production_session = FakeSession()
    integrity_session = FakeSession()
    request = _request(_factory(private_key_provider=FakePrivateKeyProvider()))
    monkeypatch.setattr(
        "app.services.artifact_integrity_v2.request_bootstrap._legacy_storage",
        lambda producer, db: FakeLegacyStorage(),
    )

    runtime = bootstrap_artifact_integrity_runtime(
        request,
        production_session,
        _authorization(),
        producer="PTL",
        integrity_session=integrity_session,
    )

    runtime.commit_integrity()
    assert integrity_session.commit_count == 1
    assert production_session.commit_count == 0

    runtime.rollback_integrity()
    assert integrity_session.rollback_count == 1
    assert production_session.rollback_count == 0


def test_enforce_mode_rejects_reusing_the_production_session_as_integrity_session(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "ENFORCE")
    production_session = FakeSession()
    request = _request(_factory(private_key_provider=FakePrivateKeyProvider()))
    monkeypatch.setattr(
        "app.services.artifact_integrity_v2.request_bootstrap._legacy_storage",
        lambda producer, db: FakeLegacyStorage(),
    )
    with pytest.raises(ArtifactIntegrityBootstrapError, match="independent Artifact Integrity V2 persistence Session"):
        bootstrap_artifact_integrity_runtime(
            request,
            production_session,
            _authorization(),
            producer="PTL",
            integrity_session=production_session,
        )
    assert RUNTIME_SESSION_INFO_KEY not in production_session.info


def test_provider_reporting_producer_is_accepted_by_request_bootstrap(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    runtime = bootstrap_artifact_integrity_runtime(
        _request(), FakeSession(), _authorization(), producer="PROVIDER_REPORTING",
    )
    assert runtime is None


def test_dg_archival_producer_is_accepted_by_request_bootstrap(monkeypatch):
    monkeypatch.setenv("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")
    runtime = bootstrap_artifact_integrity_runtime(
        _request(), FakeSession(), _authorization(), producer="DG_ARCHIVAL",
    )
    assert runtime is None
