from __future__ import annotations

import base64
import hashlib
import json
import stat
import zipfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ttl_local_provider_connector.runtime.package_trust import (
    PackageTrustError,
    PackageTrustStore,
    SignedPackageInstaller,
    TrustedSigningKey,
    canonical_manifest_payload,
    verify_signed_package,
    verify_installed_package_for_launch,
)


def _manifest(archive: Path, private_key: Ed25519PrivateKey, *, version="1.0.0"):
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    data = {
        "schema_version": 1,
        "manifest_id": "ttl.provider-pack-plugin",
        "pack_id": "gateway",
        "provider_id": "ibkr",
        "engine_id": "gateway",
        "plugin_id": "ibkr_local_worker",
        "plugin_version": version,
        "connector_protocol_version": "1.0.0",
        "supported_platforms": ["windows-x64"],
        "integration_modes": ["local_socket"],
        "operations": ["health_check", "verify", "acquire"],
        "evidence_categories": ["accounts", "balances"],
        "required_permissions": ["credential_store.read"],
        "user_consent_required": True,
        "access_mode": "read_only",
        "worker_isolation": "required",
        "artifact": {
            "sha256": digest,
            "signature": {
                "key_id": "lpc-test-2027",
                "algorithm": "ed25519",
                "value": "A" * 86,
            },
        },
    }
    signature = private_key.sign(canonical_manifest_payload(data))
    data["artifact"]["signature"]["value"] = (
        base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
    )
    return data


def _archive(path: Path, members: dict[str, bytes], *, symlink_member: str | None = None):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in members.items():
            zf.writestr(name, content)
        if symlink_member:
            info = zipfile.ZipInfo(symlink_member)
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "outside-target")


def _trust(private_key: Ed25519PrivateKey, status="active"):
    public_key = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return PackageTrustStore({
        "lpc-test-2027": TrustedSigningKey(
            key_id="lpc-test-2027",
            public_key=public_key,
            status=status,
        )
    })


def _signed_fixture(tmp_path: Path, *, version="1.0.0", members=None, symlink_member=None):
    key = Ed25519PrivateKey.generate()
    archive = tmp_path / f"ibkr-{version}.zip"
    _archive(
        archive,
        members or {"worker.py": b"print('safe')\n", "lib/runtime.py": b"VALUE = 1\n"},
        symlink_member=symlink_member,
    )
    manifest = _manifest(archive, key, version=version)
    return archive, manifest, _trust(key)


def test_signed_package_verifies_with_active_trust_anchor(tmp_path):
    archive, manifest, trust = _signed_fixture(tmp_path)
    parsed, digest = verify_signed_package(archive, manifest, trust)

    assert parsed.provider_id == "ibkr"
    assert parsed.pack_id == "gateway"
    assert digest == manifest["artifact"]["sha256"]


def test_signed_package_rejects_archive_tampering(tmp_path):
    archive, manifest, trust = _signed_fixture(tmp_path)
    with archive.open("ab") as stream:
        stream.write(b"tampered")

    with pytest.raises(PackageTrustError, match="package_digest_mismatch"):
        verify_signed_package(archive, manifest, trust)


def test_signed_package_rejects_manifest_signature_tampering(tmp_path):
    archive, manifest, trust = _signed_fixture(tmp_path)
    manifest["provider_id"] = "other_provider"

    with pytest.raises(PackageTrustError, match="package_signature_invalid"):
        verify_signed_package(archive, manifest, trust)


def test_revoked_signing_key_cannot_verify_or_install(tmp_path):
    archive, manifest, trust = _signed_fixture(tmp_path)
    key_record = trust._keys["lpc-test-2027"]
    revoked = PackageTrustStore({
        key_record.key_id: TrustedSigningKey(
            key_id=key_record.key_id,
            public_key=key_record.public_key,
            status="revoked",
        )
    })

    with pytest.raises(PackageTrustError, match="revoked_or_unknown"):
        verify_signed_package(archive, manifest, revoked, for_install=False)

    with pytest.raises(PackageTrustError, match="revoked_or_unknown"):
        verify_signed_package(archive, manifest, revoked)


def test_verify_only_key_can_validate_old_artifact_but_cannot_install(tmp_path):
    archive, manifest, active = _signed_fixture(tmp_path)
    record = active._keys["lpc-test-2027"]
    verify_only = PackageTrustStore({
        record.key_id: TrustedSigningKey(
            key_id=record.key_id,
            public_key=record.public_key,
            status="verify_only",
        )
    })

    parsed, _ = verify_signed_package(
        archive, manifest, verify_only, for_install=False
    )
    assert parsed.provider_id == "ibkr"

    with pytest.raises(PackageTrustError, match="not_active"):
        verify_signed_package(archive, manifest, verify_only, for_install=True)


def test_signed_package_installs_to_versioned_private_directory(tmp_path):
    archive, manifest, trust = _signed_fixture(tmp_path)
    installer = SignedPackageInstaller(tmp_path / "installed", trust)

    installed = installer.install(archive, manifest)

    assert installed.is_dir()
    assert (installed / "worker.py").read_bytes() == b"print('safe')\n"
    metadata = json.loads((installed / "install.json").read_text())
    assert metadata["package_sha256"] == manifest["artifact"]["sha256"]
    assert metadata["signing_key_id"] == "lpc-test-2027"


@pytest.mark.parametrize(
    ("member", "error_code"),
    [
        ("../outside.py", "package_archive_path_invalid"),
        ("/absolute.py", "package_archive_path_invalid"),
        (r"nested\..\outside.py", "package_archive_path_invalid"),
        ("CON.txt", "package_archive_path_invalid"),
        ("payload:stream", "package_archive_path_invalid"),
        ("install.json", "package_archive_reserved_path"),
    ],
)
def test_installer_rejects_unsafe_archive_paths(tmp_path, member, error_code):
    archive, manifest, trust = _signed_fixture(
        tmp_path,
        members={member: b"unsafe"},
    )
    installer = SignedPackageInstaller(tmp_path / "installed", trust)

    with pytest.raises(PackageTrustError, match=error_code):
        installer.install(archive, manifest)

    assert not (tmp_path / "outside.py").exists()


def test_installer_rejects_symlink_entries(tmp_path):
    archive, manifest, trust = _signed_fixture(
        tmp_path,
        members={"worker.py": b"safe"},
        symlink_member="link.py",
    )
    installer = SignedPackageInstaller(tmp_path / "installed", trust)

    with pytest.raises(PackageTrustError, match="symlink_entry_rejected"):
        installer.install(archive, manifest)


def test_installer_enforces_uncompressed_size_quota(tmp_path):
    archive, manifest, trust = _signed_fixture(
        tmp_path,
        members={"payload.bin": b"x" * 2048},
    )
    installer = SignedPackageInstaller(
        tmp_path / "installed",
        trust,
        max_total_uncompressed_bytes=1024,
    )

    with pytest.raises(PackageTrustError, match="size_limit_exceeded"):
        installer.install(archive, manifest)


def test_installer_activation_and_rollback_are_versioned(tmp_path):
    key = Ed25519PrivateKey.generate()
    trust = _trust(key)
    installer = SignedPackageInstaller(tmp_path / "installed", trust)

    archive_v1 = tmp_path / "v1.zip"
    _archive(archive_v1, {"worker.py": b"VERSION = 1\n"})
    manifest_v1 = _manifest(archive_v1, key, version="1.0.0")
    installed_v1 = installer.install(archive_v1, manifest_v1)
    from ttl_local_provider_connector.contracts.provider_manifest import ProviderManifest

    parsed_v1 = ProviderManifest.from_mapping(manifest_v1)
    installer.activate(parsed_v1, installed_v1, manifest_v1)

    archive_v2 = tmp_path / "v2.zip"
    _archive(archive_v2, {"worker.py": b"VERSION = 2\n"})
    manifest_v2 = _manifest(archive_v2, key, version="2.0.0")
    installed_v2 = installer.install(archive_v2, manifest_v2)
    parsed_v2 = ProviderManifest.from_mapping(manifest_v2)
    installer.activate(parsed_v2, installed_v2, manifest_v2)

    pointer_root = tmp_path / "installed" / "gateway" / "ibkr"
    active = json.loads((pointer_root / "active.json").read_text())
    assert active["version_dir"] == installed_v2.name

    installer.rollback("gateway", "ibkr")
    active = json.loads((pointer_root / "active.json").read_text())
    assert active["version_dir"] == installed_v1.name


def test_installer_rejects_symlinked_install_root(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "install-link"
    try:
        link.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Symlink creation unavailable: {exc}")
    archive, manifest, trust = _signed_fixture(tmp_path)
    installer = SignedPackageInstaller(link, trust)

    with pytest.raises(PackageTrustError, match="directory_symlink_rejected"):
        installer.install(archive, manifest)


def test_installed_package_is_reverified_at_launch_and_revocation_blocks_it(tmp_path):
    archive, manifest, trust = _signed_fixture(tmp_path)
    installer = SignedPackageInstaller(tmp_path / "installed", trust)
    installed = installer.install(archive, manifest)

    parsed, digest = verify_installed_package_for_launch(installed, "ibkr", trust)
    assert parsed.provider_id == "ibkr"
    assert digest == manifest["artifact"]["sha256"]

    record = trust._keys["lpc-test-2027"]
    revoked = PackageTrustStore({
        record.key_id: TrustedSigningKey(
            key_id=record.key_id, public_key=record.public_key, status="revoked"
        )
    })
    with pytest.raises(PackageTrustError, match="revoked_or_unknown"):
        verify_installed_package_for_launch(installed, "ibkr", revoked)


def test_installed_package_modification_is_rejected_before_activation(tmp_path):
    archive, manifest, trust = _signed_fixture(tmp_path)
    installer = SignedPackageInstaller(tmp_path / "installed", trust)
    installed = installer.install(archive, manifest)
    (installed / "worker.py").write_text("print('modified')\\n")
    from ttl_local_provider_connector.contracts.provider_manifest import ProviderManifest
    parsed = ProviderManifest.from_mapping(manifest)

    with pytest.raises(PackageTrustError, match="file_integrity_mismatch"):
        installer.activate(parsed, installed, manifest)



def test_package_trust_readiness_reports_aggregate_key_states_without_key_material():
    key = Ed25519PrivateKey.generate()
    public_key = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    trust = PackageTrustStore({
        "active-key": TrustedSigningKey(
            key_id="active-key", public_key=public_key,
            status="active", allowed_packs=frozenset({"gateway"}),
        ),
        "verify-key": TrustedSigningKey(
            key_id="verify-key", public_key=public_key,
            status="verify_only", allowed_packs=frozenset({"desktop"}),
        ),
        "revoked-key": TrustedSigningKey(
            key_id="revoked-key", public_key=public_key,
            status="revoked",
        ),
    })

    readiness = trust.readiness()

    assert readiness.total_keys == 3
    assert readiness.active_keys == 1
    assert readiness.verify_only_keys == 1
    assert readiness.revoked_keys == 1
    assert readiness.active_packs == ("gateway",)
    assert readiness.install_ready is True
    assert trust.can_install("gateway") is True
    assert trust.can_install("desktop") is False
    assert trust.can_install("unknown") is False
    assert "active-key" not in repr(readiness)
    assert public_key.hex() not in repr(readiness)


def test_empty_package_trust_store_is_not_install_ready():
    readiness = PackageTrustStore({}).readiness()
    assert readiness.total_keys == 0
    assert readiness.active_keys == 0
    assert readiness.install_ready is False
    assert readiness.active_packs == ()



def test_package_trust_readiness_reports_aggregate_key_states_without_key_material():
    key = Ed25519PrivateKey.generate()
    public_key = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    trust = PackageTrustStore({
        "active-key": TrustedSigningKey(
            key_id="active-key", public_key=public_key,
            status="active", allowed_packs=frozenset({"gateway"}),
        ),
        "verify-key": TrustedSigningKey(
            key_id="verify-key", public_key=public_key,
            status="verify_only", allowed_packs=frozenset({"desktop"}),
        ),
        "revoked-key": TrustedSigningKey(
            key_id="revoked-key", public_key=public_key,
            status="revoked",
        ),
    })
    readiness = trust.readiness()
    assert readiness.total_keys == 3
    assert readiness.active_keys == 1
    assert readiness.verify_only_keys == 1
    assert readiness.revoked_keys == 1
    assert readiness.active_packs == ("gateway",)
    assert readiness.install_ready is True
    assert trust.can_install("gateway") is True
    assert trust.can_install("desktop") is False
    assert trust.can_install("unknown") is False
    assert "active-key" not in repr(readiness)
    assert public_key.hex() not in repr(readiness)


def test_empty_package_trust_store_is_not_install_ready():
    readiness = PackageTrustStore({}).readiness()
    assert readiness.total_keys == 0
    assert readiness.active_keys == 0
    assert readiness.install_ready is False
    assert readiness.active_packs == ()
