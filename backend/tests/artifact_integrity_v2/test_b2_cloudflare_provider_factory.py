from __future__ import annotations

from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from types import ModuleType, SimpleNamespace
import sys

import pytest

from app.services.artifact_integrity_v2 import b2_cloudflare_provider_factory as module
from app.services.artifact_integrity_v2.cloudflare_worker_key_provider import CloudflareWorkerSigningError


@dataclass(frozen=True)
class ArtifactIntegrityProviderBundle:
    immutable_store: object
    private_key_provider: object


@contextmanager
def temporary_request_bootstrap_contract():
    # The uploaded source collection omitted unrelated authorization modules.
    # Isolate this contract double to one call and restore sys.modules so it can
    # never mask the real request_bootstrap module in the full application suite.
    name = "app.services.artifact_integrity_v2.request_bootstrap"
    previous = sys.modules.get(name)
    stub = ModuleType(name)
    stub.ArtifactIntegrityProviderBundle = ArtifactIntegrityProviderBundle
    sys.modules[name] = stub
    try:
        yield
    finally:
        if previous is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = previous


class DummyStore:
    provider_id = "BACKBLAZE_B2_OBJECT_LOCK_V1"
    retention_days = 30

    def __init__(self):
        self.closed = False

    def verify_bucket_configuration(self):
        return {"bucket": "ttl-artifact-integrity-prod"}

    def verify_write_read_capability(self):
        return {"storage_probe": "WRITE_READ_VERIFIED"}

    def close(self):
        self.closed = True


class DummySigner:
    def sign(self, key_id, message):
        return b"x" * 64


class DummySession:
    def execute(self, *_args, **_kwargs):
        return None

    def rollback(self):
        pass

    def close(self):
        pass


def valid_env():
    return {
        "TTL_ARTIFACT_INTEGRITY_B2_REGION": "us-west-004",
        "TTL_ARTIFACT_INTEGRITY_B2_BUCKET": "ttl-artifact-integrity-prod",
        "TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY_ID": "key-id",
        "TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY": "secret",
        "TTL_ARTIFACT_INTEGRITY_B2_RETENTION_DAYS": "30",
        "TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_WORKER_URL": "https://ttl-signer.example.workers.dev",
        "TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_SERVICE_TOKEN": "s" * 48,
    }


def test_disabled_mode_does_not_register_factory_or_mutate_flags(monkeypatch):
    app = SimpleNamespace(state=SimpleNamespace())
    env = {"TTL_ARTIFACT_INTEGRITY_V2_MODE": "DISABLED", "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE": "DISABLED"}
    result = module.initialize_artifact_integrity_provider(app, lambda: None, env)
    assert result == {"provider_status": "DISABLED"}
    assert not hasattr(app.state, module.PROVIDER_FACTORY_APP_STATE_ATTR)
    assert env["TTL_ARTIFACT_INTEGRITY_V2_MODE"] == "DISABLED"


def test_public_verification_cannot_be_enabled_without_integrity_enforce():
    app = SimpleNamespace(state=SimpleNamespace())
    env = {"TTL_ARTIFACT_INTEGRITY_V2_MODE": "DISABLED", "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE": "ENABLED"}
    with pytest.raises(module.B2CloudflareArtifactIntegrityConfigurationError, match="requires"):
        module.initialize_artifact_integrity_provider(app, lambda: None, env)


def test_provider_config_rejects_missing_values_and_wrong_endpoint():
    with pytest.raises(module.B2CloudflareArtifactIntegrityConfigurationError, match="missing"):
        module.B2CloudflareArtifactIntegrityProviderFactory.from_environment({})
    env = valid_env()
    env["TTL_ARTIFACT_INTEGRITY_B2_ENDPOINT_URL"] = "https://s3.invalid.example"
    with pytest.raises(module.B2CloudflareArtifactIntegrityConfigurationError, match="endpoint"):
        module.B2CloudflareArtifactIntegrityProviderFactory.from_environment(env)


def test_factory_binds_only_valid_authorized_request_context():
    store = DummyStore()
    factory = module.B2CloudflareArtifactIntegrityProviderFactory(immutable_store=store, private_key_provider=DummySigner())
    with temporary_request_bootstrap_contract():
        bundle = factory(session=DummySession(), workspace_id=9, actor_user_id=4, producer="PTL")
        provider_reporting_bundle = factory(
            session=DummySession(), workspace_id=9, actor_user_id=4, producer="PROVIDER_REPORTING"
        )
    assert isinstance(bundle, ArtifactIntegrityProviderBundle)
    assert bundle.immutable_store is store
    assert bundle.private_key_provider is not None
    assert isinstance(provider_reporting_bundle, ArtifactIntegrityProviderBundle)
    with pytest.raises(module.B2CloudflareArtifactIntegrityConfigurationError):
        factory(session=DummySession(), workspace_id=0, actor_user_id=4, producer="PTL")
    with pytest.raises(module.B2CloudflareArtifactIntegrityConfigurationError):
        factory(session=DummySession(), workspace_id=9, actor_user_id=4, producer="IMPORT")


def test_startup_registers_factory_only_after_preflight(monkeypatch):
    store = DummyStore()
    signer = DummySigner()
    factory = module.B2CloudflareArtifactIntegrityProviderFactory(immutable_store=store, private_key_provider=signer)
    monkeypatch.setattr(module.B2CloudflareArtifactIntegrityProviderFactory, "from_environment", classmethod(lambda cls, environ=None: factory))
    monkeypatch.setattr(factory, "preflight", lambda session_factory: {"provider_id": store.provider_id, "active_key_id": "k1"})
    app = SimpleNamespace(state=SimpleNamespace())
    result = module.initialize_artifact_integrity_provider(app, lambda: DummySession(), {
        "TTL_ARTIFACT_INTEGRITY_V2_MODE": "ENFORCE",
        "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE": "ENABLED",
    })
    assert result["provider_status"] == "READY"
    assert getattr(app.state, module.PROVIDER_FACTORY_APP_STATE_ATTR) is factory


def test_startup_does_not_register_factory_after_failed_preflight(monkeypatch):
    store = DummyStore()
    factory = module.B2CloudflareArtifactIntegrityProviderFactory(immutable_store=store, private_key_provider=DummySigner())
    monkeypatch.setattr(module.B2CloudflareArtifactIntegrityProviderFactory, "from_environment", classmethod(lambda cls, environ=None: factory))
    def fail(_session_factory):
        raise RuntimeError("preflight failure")
    monkeypatch.setattr(factory, "preflight", fail)
    app = SimpleNamespace(state=SimpleNamespace())
    with pytest.raises(RuntimeError, match="preflight"):
        module.initialize_artifact_integrity_provider(app, lambda: DummySession(), {
            "TTL_ARTIFACT_INTEGRITY_V2_MODE": "ENFORCE",
            "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE": "DISABLED",
        })
    assert not hasattr(app.state, module.PROVIDER_FACTORY_APP_STATE_ATTR)
    assert store.closed is True



def test_preflight_preserves_safe_cloudflare_http_failure_diagnostics(monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private_key = Ed25519PrivateKey.generate()
    public_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    record = SimpleNamespace(
        key_id="ttl-ed25519-test",
        public_key_bytes=public_bytes,
        public_key_sha256="a" * 64,
    )
    directory = SimpleNamespace(get_active_key=lambda: (record, None))
    monkeypatch.setattr(module, "SqlAlchemySigningKeyDirectory", lambda _session: directory)

    class DeniedSigner:
        def sign(self, _key_id, _message):
            raise CloudflareWorkerSigningError(
                "Cloudflare Worker returned HTTP 403; "
                "worker_error=service_token_invalid; cf_ray=abc123-DAR"
            )

    factory = module.B2CloudflareArtifactIntegrityProviderFactory(
        immutable_store=DummyStore(),
        private_key_provider=DeniedSigner(),
    )
    with pytest.raises(module.B2CloudflareArtifactIntegrityConfigurationError) as caught:
        factory.preflight(lambda: DummySession())

    message = str(caught.value)
    assert "stage=cloudflare_worker_sign" in message
    assert "HTTP 403" in message
    assert "worker_error=service_token_invalid" in message
    assert "cf_ray=abc123-DAR" in message
    assert "Authorization" not in message
    assert "secret" not in message


def test_preflight_reports_active_key_database_failure_stage_without_raw_error(monkeypatch):
    def fail_directory(_session):
        raise RuntimeError("postgres://user:private-password@host/db")

    monkeypatch.setattr(module, "SqlAlchemySigningKeyDirectory", fail_directory)
    factory = module.B2CloudflareArtifactIntegrityProviderFactory(
        immutable_store=DummyStore(),
        private_key_provider=DummySigner(),
    )
    with pytest.raises(module.B2CloudflareArtifactIntegrityConfigurationError) as caught:
        factory.preflight(lambda: DummySession())

    message = str(caught.value)
    assert "stage=active_signing_key_lookup" in message
    assert "error_type=RuntimeError" in message
    assert "private-password" not in message


def test_preflight_preserves_only_allowlisted_b2_permission_diagnostics():
    class DeniedB2Store(DummyStore):
        def verify_bucket_configuration(self):
            raise module.PreservationStorageError(
                "Backblaze B2 bucket preflight failed "
                "(operation=GetBucketAcl, provider_code=AccessDenied, http_status=403); "
                "sensitive-detail-must-not-appear"
            )

    factory = module.B2CloudflareArtifactIntegrityProviderFactory(
        immutable_store=DeniedB2Store(),
        private_key_provider=DummySigner(),
    )
    with pytest.raises(module.B2CloudflareArtifactIntegrityConfigurationError) as caught:
        factory.preflight(lambda: DummySession())

    message = str(caught.value)
    assert "stage=bucket_configuration" in message
    assert "operation=GetBucketAcl" in message
    assert "provider_code=AccessDenied" in message
    assert "http_status=403" in message
    assert "sensitive-detail" not in message


def test_preflight_reports_storage_probe_failure_stage_without_provider_payload():
    class BrokenProbeStore(DummyStore):
        def verify_write_read_capability(self):
            raise RuntimeError("sensitive-provider-response-must-not-appear")

    factory = module.B2CloudflareArtifactIntegrityProviderFactory(
        immutable_store=BrokenProbeStore(),
        private_key_provider=DummySigner(),
    )
    with pytest.raises(module.B2CloudflareArtifactIntegrityConfigurationError) as caught:
        factory.preflight(lambda: DummySession())

    message = str(caught.value)
    assert "stage=storage_write_read_probe" in message
    assert "error_type=RuntimeError" in message
    assert "sensitive-provider-response" not in message


def test_factory_accepts_dg_archival_producer():
    store = DummyStore()
    factory = module.B2CloudflareArtifactIntegrityProviderFactory(
        immutable_store=store, private_key_provider=DummySigner()
    )
    with temporary_request_bootstrap_contract():
        bundle = factory(
            session=DummySession(), workspace_id=9, actor_user_id=4, producer="DG_ARCHIVAL"
        )
    assert isinstance(bundle, ArtifactIntegrityProviderBundle)
    assert bundle.immutable_store is store



def test_startup_preflight_releases_b2_client_and_first_authorized_use_recreates_it(monkeypatch):
    startup_store = DummyStore()
    runtime_store = DummyStore()
    factory = module.B2CloudflareArtifactIntegrityProviderFactory(
        immutable_store=startup_store,
        private_key_provider=DummySigner(),
    )
    # Production-created factories retain this configuration for safe lazy
    # recreation. Injecting it here avoids any real B2 network access.
    factory._b2_configuration = {"test_configuration": True}
    monkeypatch.setattr(factory, "_create_store", lambda: runtime_store)
    monkeypatch.setattr(
        module.B2CloudflareArtifactIntegrityProviderFactory,
        "from_environment",
        classmethod(lambda cls, environ=None: factory),
    )
    monkeypatch.setattr(
        factory,
        "preflight",
        lambda _session_factory: {
            "provider_id": startup_store.provider_id,
            "active_key_id": "k1",
        },
    )

    app = SimpleNamespace(state=SimpleNamespace())
    result = module.initialize_artifact_integrity_provider(
        app,
        lambda: DummySession(),
        {
            "TTL_ARTIFACT_INTEGRITY_V2_MODE": "ENFORCE",
            "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE": "ENABLED",
        },
    )

    assert result["provider_status"] == "READY"
    assert startup_store.closed is True
    assert factory.immutable_store is None
    assert getattr(app.state, module.PROVIDER_FACTORY_APP_STATE_ATTR) is factory

    with temporary_request_bootstrap_contract():
        bundle = factory(
            session=DummySession(),
            workspace_id=9,
            actor_user_id=4,
            producer="PTL",
        )

    assert bundle.immutable_store is runtime_store
    assert factory.immutable_store is runtime_store


def test_lazy_b2_client_creation_is_singleton_under_concurrent_requests(monkeypatch):
    factory = module.B2CloudflareArtifactIntegrityProviderFactory(
        immutable_store=None,
        private_key_provider=DummySigner(),
        b2_configuration={"test_configuration": True},
    )
    runtime_store = DummyStore()
    created = []
    creation_lock = __import__("threading").Lock()

    def create_store():
        with creation_lock:
            created.append(runtime_store)
        return runtime_store

    monkeypatch.setattr(factory, "_create_store", create_store)

    with temporary_request_bootstrap_contract():
        def invoke(_index):
            return factory(
                session=DummySession(),
                workspace_id=9,
                actor_user_id=4,
                producer="PTL",
            )

        with ThreadPoolExecutor(max_workers=8) as executor:
            bundles = list(executor.map(invoke, range(24)))

    assert len(created) == 1
    assert all(bundle.immutable_store is runtime_store for bundle in bundles)


def test_closed_b2_factory_refuses_to_recreate_client(monkeypatch):
    factory = module.B2CloudflareArtifactIntegrityProviderFactory(
        immutable_store=None,
        private_key_provider=DummySigner(),
        b2_configuration={"test_configuration": True},
    )
    created = []
    monkeypatch.setattr(factory, "_create_store", lambda: created.append(DummyStore()) or created[-1])
    factory.close()

    with temporary_request_bootstrap_contract():
        with pytest.raises(module.B2CloudflareArtifactIntegrityConfigurationError, match="closed"):
            factory(
                session=DummySession(),
                workspace_id=9,
                actor_user_id=4,
                producer="PTL",
            )

    assert created == []
