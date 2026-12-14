from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from types import ModuleType, SimpleNamespace
import sys

import pytest

from app.services.artifact_integrity_v2 import b2_cloudflare_provider_factory as module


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
