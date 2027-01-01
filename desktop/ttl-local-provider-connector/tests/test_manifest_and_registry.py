import pytest

from ttl_local_provider_connector.contracts.provider_manifest import (
    ProviderManifest,
    ProviderManifestError,
)
from ttl_local_provider_connector.runtime.manifest_registry import (
    ManifestRegistryError,
    ProviderManifestRegistry,
)


def sample_manifest(**changes):
    data = {
        "schema_version": 1,
        "manifest_id": "ttl.provider-pack-plugin",
        "pack_id": "gateway",
        "provider_id": "ibkr",
        "engine_id": "gateway",
        "plugin_id": "ibkr_local_worker",
        "plugin_version": "0.1.0",
        "connector_protocol_version": "1.0.0",
        "supported_platforms": ["windows-x64", "macos-arm64"],
        "integration_modes": ["local_socket"],
        "operations": ["health_check", "verify", "acquire", "disconnect"],
        "evidence_categories": ["accounts", "balances", "positions"],
        "required_permissions": ["local_socket.read", "credential_store.read"],
        "user_consent_required": True,
        "access_mode": "read_only",
        "worker_isolation": "required",
        "artifact": {
            "sha256": "a" * 64,
            "signature": {
                "key_id": "lpc-release-2027",
                "algorithm": "ed25519",
                "value": "A" * 86,
            },
        },
    }
    data.update(changes)
    return data


def test_valid_manifest_parses_as_metadata_only():
    manifest = ProviderManifest.from_mapping(sample_manifest())
    assert manifest.provider_id == "ibkr"
    assert manifest.engine_id == "gateway"
    assert manifest.pack_id == "gateway"
    assert manifest.access_mode == "read_only"
    assert manifest.worker_isolation == "required"
    assert manifest.package_sha256 == "a" * 64


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("access_mode", "read_write"),
        ("pack_id", "desktop"),
        ("engine_id", "financial"),
        ("operations", ["verify", "place_order"]),
        ("supported_platforms", ["freebsd-x64"]),
        ("plugin_version", "latest"),
        ("connector_protocol_version", "1"),
    ],
)
def test_invalid_or_unsafe_manifest_fields_are_rejected(field, value):
    with pytest.raises(ProviderManifestError):
        ProviderManifest.from_mapping(sample_manifest(**{field: value}))


def test_manifest_rejects_missing_signature_and_invalid_digest():
    data = sample_manifest()
    data["artifact"] = {"sha256": "a" * 64}
    with pytest.raises(ProviderManifestError, match="detached signature"):
        ProviderManifest.from_mapping(data)

    data = sample_manifest()
    data["artifact"] = {
        "sha256": "not-a-digest",
        "signature": {
            "key_id": "lpc-release-2027",
            "algorithm": "ed25519",
            "value": "A" * 86,
        },
    }
    with pytest.raises(ProviderManifestError):
        ProviderManifest.from_mapping(data)


def test_manifest_registry_requires_canonical_owner_and_never_enables_execution():
    manifest = ProviderManifest.from_mapping(sample_manifest())
    registry = ProviderManifestRegistry(
        lambda provider_id: "gateway" if provider_id == "ibkr" else None
    )

    registered = registry.register(manifest)
    assert registered.manifest.provider_id == "ibkr"
    assert registered.execution_enabled is False
    assert registry.get("ibkr") == registered

    with pytest.raises(ManifestRegistryError, match="canonical TTL catalogue"):
        ProviderManifestRegistry(lambda _provider_id: None).register(manifest)

    with pytest.raises(ManifestRegistryError, match="does not match canonical"):
        ProviderManifestRegistry(lambda _provider_id: "desktop_trading").register(manifest)


def test_manifest_registry_rejects_duplicate_provider_registration():
    manifest = ProviderManifest.from_mapping(sample_manifest())
    registry = ProviderManifestRegistry(lambda _provider_id: "gateway")
    registry.register(manifest)

    with pytest.raises(ManifestRegistryError, match="already registered"):
        registry.register(manifest)
