from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.artifact_integrity_v2.aws_provider_factory import (
    AwsArtifactIntegrityConfigurationError,
    initialize_artifact_integrity_provider,
)
PROVIDER_FACTORY_APP_STATE_ATTR = "ttl_artifact_integrity_provider_factory_v2"


class FakeApp:
    def __init__(self):
        self.state = SimpleNamespace()


def test_public_verification_cannot_be_enabled_without_integrity_enforcement():
    app = FakeApp()
    with pytest.raises(AwsArtifactIntegrityConfigurationError, match="requires"):
        initialize_artifact_integrity_provider(
            app,
            lambda: None,
            {"TTL_ARTIFACT_INTEGRITY_V2_MODE": "DISABLED", "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE": "ENABLED"},
        )
    assert not hasattr(app.state, PROVIDER_FACTORY_APP_STATE_ATTR)


def test_provider_bootstrap_is_noop_when_both_modes_are_disabled():
    app = FakeApp()
    result = initialize_artifact_integrity_provider(
        app,
        lambda: None,
        {"TTL_ARTIFACT_INTEGRITY_V2_MODE": "DISABLED", "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE": "DISABLED"},
    )
    assert result["provider_status"] == "DISABLED"
    assert not hasattr(app.state, PROVIDER_FACTORY_APP_STATE_ATTR)


def test_invalid_integrity_mode_is_rejected():
    app = FakeApp()
    with pytest.raises(AwsArtifactIntegrityConfigurationError, match="must be DISABLED or ENFORCE"):
        initialize_artifact_integrity_provider(
            app,
            lambda: None,
            {"TTL_ARTIFACT_INTEGRITY_V2_MODE": "TRUE", "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE": "DISABLED"},
        )


def test_provider_bootstrap_preflights_before_registering_factory(monkeypatch):
    from app.services.artifact_integrity_v2.aws_provider_factory import AwsArtifactIntegrityProviderFactory

    app = FakeApp()

    class FakeFactory:
        def __init__(self):
            self.preflight_session_factory = None
            self.closed = False

        def preflight(self, session_factory):
            self.preflight_session_factory = session_factory
            return {"active_key_id": "test-key", "storage_probe_version_verified": "true"}

        def close(self):
            self.closed = True

    factory = FakeFactory()
    monkeypatch.setattr(
        AwsArtifactIntegrityProviderFactory,
        "from_environment",
        classmethod(lambda cls, environ=None: factory),
    )
    session_factory = lambda: object()
    result = initialize_artifact_integrity_provider(
        app,
        session_factory,
        {"TTL_ARTIFACT_INTEGRITY_V2_MODE": "ENFORCE", "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE": "ENABLED"},
    )

    assert result["provider_status"] == "READY"
    assert result["active_key_id"] == "test-key"
    assert factory.preflight_session_factory is session_factory
    assert getattr(app.state, PROVIDER_FACTORY_APP_STATE_ATTR) is factory
    assert factory.closed is False


def test_provider_bootstrap_closes_factory_and_fails_closed_on_preflight_error(monkeypatch):
    from app.services.artifact_integrity_v2.aws_provider_factory import AwsArtifactIntegrityProviderFactory

    app = FakeApp()

    class FakeFactory:
        closed = False

        def preflight(self, _session_factory):
            raise RuntimeError("sensitive provider exception must not escape")

        def close(self):
            self.closed = True

    factory = FakeFactory()
    monkeypatch.setattr(
        AwsArtifactIntegrityProviderFactory,
        "from_environment",
        classmethod(lambda cls, environ=None: factory),
    )

    with pytest.raises(RuntimeError, match="sensitive provider exception"):
        initialize_artifact_integrity_provider(
            app,
            lambda: None,
            {"TTL_ARTIFACT_INTEGRITY_V2_MODE": "ENFORCE", "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE": "DISABLED"},
        )

    assert factory.closed is True
    assert not hasattr(app.state, PROVIDER_FACTORY_APP_STATE_ATTR)


def test_aws_factory_pins_s3_sigv4_and_uses_configured_owner(monkeypatch):
    import boto3
    from app.services.artifact_integrity_v2 import aws_provider_factory as module

    created_clients = []

    class FakeSession:
        def __init__(self, region_name=None):
            assert region_name == "eu-west-1"

        def client(self, service, **kwargs):
            created_clients.append((service, kwargs))
            return object()

    class FakeStore:
        def __init__(self, client, **kwargs):
            self.client = client
            self.kwargs = kwargs

    class FakeKeyProvider:
        def __init__(self, client, **kwargs):
            self.client = client
            self.kwargs = kwargs

    monkeypatch.setattr(boto3.session, "Session", FakeSession)
    monkeypatch.setattr(module, "S3ObjectLockBlobStore", FakeStore)
    monkeypatch.setattr(module, "AwsSecretsManagerEd25519KeyProvider", FakeKeyProvider)

    factory = module.AwsArtifactIntegrityProviderFactory.from_environment({
        "TTL_ARTIFACT_INTEGRITY_AWS_REGION": "eu-west-1",
        "TTL_ARTIFACT_INTEGRITY_S3_BUCKET": "ttl-artifact-integrity-test-bucket",
        "TTL_ARTIFACT_INTEGRITY_S3_EXPECTED_BUCKET_OWNER": "123456789012",
        "TTL_ARTIFACT_INTEGRITY_S3_RETENTION_DAYS": "365",
        "TTL_ARTIFACT_INTEGRITY_SIGNING_SECRET_PREFIX": "ttl/test/keys",
    })

    assert [entry[0] for entry in created_clients] == ["s3", "secretsmanager"]
    s3_config = created_clients[0][1]["config"]
    assert s3_config.signature_version == "s3v4"
    assert factory.immutable_store.kwargs["expected_bucket_owner"] == "123456789012"
    assert factory.immutable_store.kwargs["verify_bucket_configuration"] is True


def test_aws_factory_rejects_missing_provider_configuration():
    from app.services.artifact_integrity_v2.aws_provider_factory import (
        AwsArtifactIntegrityConfigurationError,
        AwsArtifactIntegrityProviderFactory,
    )

    with pytest.raises(AwsArtifactIntegrityConfigurationError, match="configuration is missing"):
        AwsArtifactIntegrityProviderFactory.from_environment({})
