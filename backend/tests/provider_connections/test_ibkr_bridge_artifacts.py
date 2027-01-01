from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import httpx
from pydantic import SecretStr

import pytest

from app.services.provider_connections import ibkr_bridge_artifacts as artifacts


RELEASE_TAG = "ttl-ibkr-bridge-v1.0.1"
ASSET_NAME = "TTL_IBKR_Bridge.exe"
EXECUTABLE = b"MZ" + (b"portable-ibkr-bridge" * 4096)
EXECUTABLE_DIGEST = sha256(EXECUTABLE).hexdigest()


class _Response:
    def __init__(self, *, payload=None, content=b"", url="https://github.com/"):
        self._payload = payload
        self._content = content
        self.content = content
        self.url = url

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload

    def iter_bytes(self, chunk_size=1024 * 1024):
        for offset in range(0, len(self._content), chunk_size):
            yield self._content[offset:offset + chunk_size]


class _Client:
    def __init__(self, release, binary=EXECUTABLE, *, final_url=None, signing_report=None):
        self.release = release
        self.binary = binary
        self.signing_report = signing_report if signing_report is not None else _signing_report_bytes()
        self.final_url = final_url or (
            "https://release-assets.githubusercontent.com/asset"
        )
        self.stream_url = None
        self.metadata_headers = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def get(self, url, headers=None):
        assert headers["Accept"] == "application/vnd.github+json"
        self.metadata_headers = dict(headers or {})
        if url.endswith("/" + RELEASE_TAG):
            return _Response(payload=self.release)
        if url.endswith("/signing-status.json"):
            return _Response(content=self.signing_report, url="https://release-assets.githubusercontent.com/signing-status.json")
        raise AssertionError(f"Unexpected GET: {url}")

    @contextmanager
    def stream(self, method, url):
        assert method == "GET"
        self.stream_url = url
        yield _Response(content=self.binary, url=self.final_url)


def _signing_report_bytes(*, digest=EXECUTABLE_DIGEST, release_tag=RELEASE_TAG):
    report = {
        "schema_version": 1,
        "status": "authenticode_verified",
        "executable": ASSET_NAME,
        "executable_sha256": digest,
        "publisher_subject": "CN=Trading Truth Layer",
        "publisher_thumbprint": "A" * 40,
        "timestamp_authority": "http://timestamp.digicert.com",
        "timestamped": True,
        "source_commit": "b" * 40,
        "release_tag": release_tag,
    }
    return json.dumps(report, separators=(",", ":")).encode("utf-8")


def _release(*, digest=f"sha256:{EXECUTABLE_DIGEST}", size=len(EXECUTABLE), state="uploaded", signing_report=None):
    report_bytes = signing_report if signing_report is not None else _signing_report_bytes()
    return {
        "tag_name": RELEASE_TAG,
        "draft": False,
        "prerelease": False,
        "assets": [
            {
                "name": ASSET_NAME,
                "state": state,
                "size": size,
                "digest": digest,
                "browser_download_url": (
                    "https://github.com/edwardemmanuely18-prog/trading-truth-layer/"
                    f"releases/download/{RELEASE_TAG}/{ASSET_NAME}"
                ),
            },
            {
                "name": "signing-status.json",
                "state": "uploaded",
                "size": len(report_bytes),
                "digest": "sha256:" + sha256(report_bytes).hexdigest(),
                "browser_download_url": (
                    "https://github.com/edwardemmanuely18-prog/trading-truth-layer/"
                    f"releases/download/{RELEASE_TAG}/signing-status.json"
                ),
            },
        ],
    }


def _repository(tmp_path: Path) -> Path:
    bridge_dir = tmp_path / "desktop" / "ibkr-bridge"
    bridge_dir.mkdir(parents=True)
    (bridge_dir / "release.json").write_text(
        json.dumps({
            "schema_version": 1,
            "release_tag": RELEASE_TAG,
            "asset_name": ASSET_NAME,
            "max_size_bytes": 100_000_000,
        }),
        encoding="utf-8",
    )
    return tmp_path


def _config():
    return {
        "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/ibkr-bridge",
        "workspace_id": 42,
        "connection_id": "42:interactive_brokers:IBKR Paper",
        "environment": "demo",
        "local_port": 4002,
        "client_id": 1,
        "connection_name": "IBKR Paper",
        "pairing_token": "pairing-token-that-is-long-enough-for-the-bridge",
    }


def test_package_contains_only_portable_executable_and_connection_config(tmp_path, monkeypatch):
    repository_root = _repository(tmp_path)
    client = _Client(_release())
    monkeypatch.setattr(artifacts.httpx, "Client", lambda **_kwargs: client)
    artifacts._download_release_asset_cached.cache_clear()

    package = artifacts.build_ibkr_bridge_package(
        repository_root=repository_root,
        bridge_config=_config(),
        readme="Double-click TTL_IBKR_Bridge.exe.",
    )

    with ZipFile(BytesIO(package)) as archive:
        names = set(archive.namelist())
        assert names == {
            "TTL IBKR Bridge/TTL_IBKR_Bridge.exe",
            "TTL IBKR Bridge/config.json",
            "TTL IBKR Bridge/README.txt",
        }
        assert archive.read("TTL IBKR Bridge/TTL_IBKR_Bridge.exe") == EXECUTABLE
        config = json.loads(archive.read("TTL IBKR Bridge/config.json"))
        assert config["connection_id"] == _config()["connection_id"]
        assert config["pairing_token"] == _config()["pairing_token"]
        assert b"Double-click" in archive.read("TTL IBKR Bridge/README.txt")

    assert client.stream_url.startswith("https://")
    artifacts._download_release_asset_cached.cache_clear()


def test_release_download_rejects_signed_report_for_different_binary(tmp_path, monkeypatch):
    repository_root = _repository(tmp_path)
    bad_report = _signing_report_bytes(digest="0" * 64)
    client = _Client(_release(signing_report=bad_report), signing_report=bad_report)
    monkeypatch.setattr(artifacts.httpx, "Client", lambda **_kwargs: client)
    artifacts._download_release_asset_cached.cache_clear()

    with pytest.raises(artifacts.IBKRBridgeArtifactError, match="does not verify the executable"):
        artifacts.load_ibkr_bridge_executable(repository_root=repository_root)

    artifacts._download_release_asset_cached.cache_clear()


def test_release_download_rejects_unsigned_status_report(tmp_path, monkeypatch):
    repository_root = _repository(tmp_path)
    report = json.loads(_signing_report_bytes())
    report["status"] = "unsigned"
    bad_report = json.dumps(report).encode("utf-8")
    client = _Client(_release(signing_report=bad_report), signing_report=bad_report)
    monkeypatch.setattr(artifacts.httpx, "Client", lambda **_kwargs: client)
    artifacts._download_release_asset_cached.cache_clear()

    with pytest.raises(artifacts.IBKRBridgeArtifactError, match="does not verify the executable"):
        artifacts.load_ibkr_bridge_executable(repository_root=repository_root)

    artifacts._download_release_asset_cached.cache_clear()


def test_release_download_is_cached_for_repeated_connection_packages(tmp_path, monkeypatch):
    repository_root = _repository(tmp_path)
    calls = {"clients": 0}
    client = _Client(_release())

    def build_client(**_kwargs):
        calls["clients"] += 1
        return client

    monkeypatch.setattr(artifacts.httpx, "Client", build_client)
    artifacts._download_release_asset_cached.cache_clear()

    first = artifacts.load_ibkr_bridge_executable(repository_root=repository_root)
    second = artifacts.load_ibkr_bridge_executable(repository_root=repository_root)

    assert first == EXECUTABLE
    assert second == EXECUTABLE
    assert calls["clients"] == 1
    artifacts._download_release_asset_cached.cache_clear()


@pytest.mark.parametrize(
    ("release", "final_url", "expected_message"),
    [
        (_release(digest="sha256:invalid"), None, "SHA-256 release digest"),
        (_release(digest=f"sha256:{'0' * 64}"), None, "signed-build report does not verify"),
        (_release(state="starter"), None, "incomplete"),
        (_release(), "http://release-assets.githubusercontent.com/asset", "untrusted host"),
        (_release(size=100_000_001), None, "incomplete"),
    ],
)
def test_release_download_fails_closed_on_untrusted_or_invalid_asset(
    tmp_path, monkeypatch, release, final_url, expected_message
):
    repository_root = _repository(tmp_path)
    client = _Client(release, final_url=final_url)
    monkeypatch.setattr(artifacts.httpx, "Client", lambda **_kwargs: client)
    artifacts._download_release_asset_cached.cache_clear()

    with pytest.raises(artifacts.IBKRBridgeArtifactError, match=expected_message):
        artifacts.load_ibkr_bridge_executable(repository_root=repository_root)

    artifacts._download_release_asset_cached.cache_clear()


def test_package_rejects_invalid_connection_configuration(tmp_path, monkeypatch):
    repository_root = _repository(tmp_path)
    bad_config = {**_config(), "bridge_endpoint": "http://localhost"}
    with pytest.raises(artifacts.IBKRBridgeArtifactError, match="configuration failed validation"):
        artifacts.build_ibkr_bridge_package(
            repository_root=repository_root,
            bridge_config=bad_config,
            readme="instructions",
        )


def test_release_manifest_rejects_unpinned_asset_or_tag(tmp_path):
    repository_root = _repository(tmp_path)
    manifest_path = repository_root / "desktop" / "ibkr-bridge" / "release.json"
    manifest_path.write_text(
        json.dumps({
            "schema_version": 1,
            "release_tag": "../unexpected",
            "asset_name": "anything.exe",
            "max_size_bytes": 100_000_000,
        }),
        encoding="utf-8",
    )
    with pytest.raises(artifacts.IBKRBridgeArtifactError, match="invalid artifact metadata"):
        artifacts._load_manifest(repository_root)



def test_release_metadata_uses_existing_github_read_token(tmp_path, monkeypatch):
    repository_root = _repository(tmp_path)
    client = _Client(_release())
    monkeypatch.setattr(
        artifacts.settings,
        "TTL_GITHUB_ACTIONS_READ_TOKEN",
        SecretStr("test-read-only-github-token"),
    )
    monkeypatch.setattr(artifacts.httpx, "Client", lambda **_kwargs: client)
    artifacts._download_release_asset_cached.cache_clear()

    assert artifacts.load_ibkr_bridge_executable(repository_root=repository_root) == EXECUTABLE
    assert client.metadata_headers["Authorization"] == "Bearer test-read-only-github-token"
    assert "test-read-only-github-token" not in repr(artifacts.settings)

    artifacts._download_release_asset_cached.cache_clear()


def test_release_metadata_rate_limit_becomes_actionable_artifact_error(tmp_path, monkeypatch):
    repository_root = _repository(tmp_path)
    request = httpx.Request(
        "GET",
        f"{artifacts.RELEASE_API_BASE}/{RELEASE_TAG}",
    )
    response = httpx.Response(
        403,
        headers={"X-RateLimit-Remaining": "0"},
        request=request,
    )

    class _RateLimitedClient(_Client):
        def get(self, url, headers=None):
            raise httpx.HTTPStatusError(
                "403 rate limit exceeded",
                request=request,
                response=response,
            )

    monkeypatch.setattr(
        artifacts.settings,
        "TTL_GITHUB_ACTIONS_READ_TOKEN",
        SecretStr("test-read-only-github-token"),
    )
    monkeypatch.setattr(
        artifacts.httpx,
        "Client",
        lambda **_kwargs: _RateLimitedClient(_release()),
    )
    artifacts._download_release_asset_cached.cache_clear()

    with pytest.raises(
        artifacts.IBKRBridgeArtifactError,
        match="rate-limited or forbidden",
    ):
        artifacts.load_ibkr_bridge_executable(repository_root=repository_root)

    artifacts._download_release_asset_cached.cache_clear()


def _source_repository(tmp_path: Path) -> Path:
    bridge_dir = tmp_path / "desktop" / "ibkr-bridge"
    adapter_dir = bridge_dir / "app" / "services" / "evidence_acquisition" / "gateway_engine" / "adapters"
    adapter_dir.mkdir(parents=True)
    (bridge_dir / "Start-TTL-IBKR-Bridge.ps1").write_text("param([switch]$CheckOnly)\n", encoding="utf-8")
    (bridge_dir / "ttl_ibkr_bridge.py").write_text("print('TTL IBKR Bridge 1.1.0')\n", encoding="utf-8")
    (bridge_dir / "requirements.txt").write_text("httpx==0.28.1\n", encoding="utf-8")
    for package in (
        bridge_dir / "app" / "__init__.py",
        bridge_dir / "app" / "services" / "__init__.py",
        bridge_dir / "app" / "services" / "evidence_acquisition" / "__init__.py",
        bridge_dir / "app" / "services" / "evidence_acquisition" / "gateway_engine" / "__init__.py",
        adapter_dir / "__init__.py",
    ):
        package.parent.mkdir(parents=True, exist_ok=True)
        package.write_text("", encoding="utf-8")
    (adapter_dir / "ibkr_gateway_adapter.py").write_text("class IBKRGatewayAdapter:\n    pass\n", encoding="utf-8")
    (bridge_dir / ".env").write_text("DO_NOT_PACKAGE=1\n", encoding="utf-8")
    (bridge_dir / "unrelated.exe").write_bytes(b"MZ-not-for-source-package")
    return tmp_path


def test_source_package_contains_reviewable_runtime_and_no_executable(tmp_path):
    repository_root = _source_repository(tmp_path)
    package = artifacts.build_ibkr_bridge_source_package(
        repository_root=repository_root, bridge_config=_config(),
        readme="Run Start-TTL-IBKR-Bridge.ps1.",
    )
    with ZipFile(BytesIO(package)) as archive:
        names = set(archive.namelist())
        expected = {
            "TTL IBKR Bridge/Start-TTL-IBKR-Bridge.ps1",
            "TTL IBKR Bridge/ttl_ibkr_bridge.py",
            "TTL IBKR Bridge/requirements.txt",
            "TTL IBKR Bridge/app/__init__.py",
            "TTL IBKR Bridge/app/services/evidence_acquisition/gateway_engine/adapters/ibkr_gateway_adapter.py",
            "TTL IBKR Bridge/config.json",
            "TTL IBKR Bridge/README.txt",
            "TTL IBKR Bridge/SOURCE-MANIFEST.sha256",
        }
        assert expected.issubset(names)
        assert not any(name.lower().endswith((".exe", ".msi", ".dll", ".pyd")) for name in names)
        assert not any(".env" in name.lower() or ".venv" in name.lower() for name in names)
        assert "TTL IBKR Bridge/unrelated.exe" not in names
        config = json.loads(archive.read("TTL IBKR Bridge/config.json"))
        assert config["connection_id"] == _config()["connection_id"]
        assert config["pairing_token"] == _config()["pairing_token"]
        manifest = archive.read("TTL IBKR Bridge/SOURCE-MANIFEST.sha256").decode("utf-8")
        for line in manifest.splitlines():
            digest, relative_path = line.split("  ", 1)
            assert sha256(archive.read(f"TTL IBKR Bridge/{relative_path}")).hexdigest() == digest


def test_source_package_rejects_invalid_connection_configuration(tmp_path):
    with pytest.raises(artifacts.IBKRBridgeArtifactError, match="configuration failed validation"):
        artifacts.build_ibkr_bridge_source_package(
            repository_root=_source_repository(tmp_path),
            bridge_config={**_config(), "bridge_endpoint": "http://localhost"},
            readme="instructions",
        )


def test_source_package_fails_closed_when_bundled_adapter_is_missing(tmp_path):
    root = _source_repository(tmp_path)
    adapter_path = root / "desktop" / "ibkr-bridge" / "app" / "services" / "evidence_acquisition" / "gateway_engine" / "adapters" / "ibkr_gateway_adapter.py"
    adapter_path.unlink()
    with pytest.raises(artifacts.IBKRBridgeArtifactError, match="canonical IBKR Gateway adapter source is missing"):
        artifacts.build_ibkr_bridge_source_package(repository_root=root, bridge_config=_config(), readme="instructions")


def test_powershell_launcher_does_not_change_or_bypass_windows_security_policy():
    from pathlib import Path
    launcher = (
        Path(__file__).resolve().parents[3] / "desktop" / "ibkr-bridge" / "Start-TTL-IBKR-Bridge.ps1"
    ).read_text(encoding="utf-8")
    upper = launcher.upper()
    assert "SET-EXECUTIONPOLICY" not in upper
    assert "UNBLOCK-FILE" not in upper
    assert "EXECUTIONPOLICY BYPASS" not in upper
    assert "$CHECKONLY" in upper


def test_source_package_readme_requires_official_ibkr_api_source(tmp_path):
    package = artifacts.build_ibkr_bridge_source_package(
        repository_root=_source_repository(tmp_path),
        bridge_config=_config(),
        readme="Install the official IBKR TWS API Python source before launching.",
    )
    with ZipFile(BytesIO(package)) as archive:
        readme = archive.read("TTL IBKR Bridge/README.txt").decode("utf-8")
    assert "official IBKR" in readme
    assert "TWS API" in readme


def test_source_package_does_not_pin_unofficial_pypi_ibapi(tmp_path):
    requirements = (
        _source_repository(tmp_path) / "desktop" / "ibkr-bridge" / "requirements.txt"
    ).read_text(encoding="utf-8")
    assert "ibapi==" not in requirements.lower()
