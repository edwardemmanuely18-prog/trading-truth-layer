"""Build connection-specific IBKR bridge ZIPs.

The module retains the verified executable packaging helpers for compatibility
and provides a source-based PowerShell/Python pilot package for the paired
Gateway bridge. Source packages include a connection-scoped configuration and
a SHA-256 integrity manifest; that manifest is not a publisher signature.
"""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from typing import Any, Mapping
from urllib.parse import quote, urlsplit
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import httpx

from app.core.config import settings


REPOSITORY_OWNER = "edwardemmanuely18-prog"
REPOSITORY_NAME = "trading-truth-layer"
RELEASE_API_BASE = (
    f"https://api.github.com/repos/{REPOSITORY_OWNER}/{REPOSITORY_NAME}/releases/tags"
)
_ALLOWED_DOWNLOAD_HOSTS = frozenset(
    {
        "github.com",
        "release-assets.githubusercontent.com",
        "objects.githubusercontent.com",
        "github-production-release-asset-2e65be.s3.amazonaws.com",
    }
)
_SHA256_RE = re.compile(r"^sha256:([0-9a-f]{64})$", re.IGNORECASE)
_DEFAULT_MAX_SIZE_BYTES = 100_000_000


class IBKRBridgeArtifactError(RuntimeError):
    """The versioned portable IBKR bridge cannot be safely packaged."""


def _load_manifest(repository_root: Path) -> tuple[str, str, int]:
    path = Path(repository_root) / "desktop" / "ibkr-bridge" / "release.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IBKRBridgeArtifactError(
            "The portable IBKR bridge release manifest is missing or invalid."
        ) from exc

    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        raise IBKRBridgeArtifactError(
            "The portable IBKR bridge release manifest has an unsupported schema."
        )

    release_tag = str(manifest.get("release_tag") or "").strip()
    asset_name = str(manifest.get("asset_name") or "").strip()
    try:
        max_size = int(manifest.get("max_size_bytes") or _DEFAULT_MAX_SIZE_BYTES)
    except (TypeError, ValueError) as exc:
        raise IBKRBridgeArtifactError(
            "The portable IBKR bridge asset size limit is invalid."
        ) from exc

    if (
        not release_tag
        or len(release_tag) > 100
        or not re.fullmatch(r"[A-Za-z0-9._-]+", release_tag)
        or asset_name != "TTL_IBKR_Bridge.exe"
        or not 1_000_000 <= max_size <= 250_000_000
    ):
        raise IBKRBridgeArtifactError(
            "The portable IBKR bridge release manifest contains invalid artifact metadata."
        )
    return release_tag, asset_name, max_size


def _validated_release_asset(
    *,
    release_tag: str,
    asset_name: str,
    max_size_bytes: int,
    client: httpx.Client,
) -> tuple[str, int, str]:
    api_url = f"{RELEASE_API_BASE}/{quote(release_tag, safe='')}"
    try:
        request_headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Trading-Truth-Layer-IBKR-Bridge",
        }
        configured_token = settings.TTL_GITHUB_ACTIONS_READ_TOKEN
        token_value = (
            configured_token.get_secret_value()
            if configured_token is not None
            else ""
        ).strip()
        if token_value:
            request_headers["Authorization"] = f"Bearer {token_value}"
        elif settings.environment_name == "production":
            raise IBKRBridgeArtifactError(
                "The TTL_GITHUB_ACTIONS_READ_TOKEN is not configured. "
                "A read-only GitHub token is required to retrieve the pinned IBKR Bridge release."
            )

        metadata_response = client.get(api_url, headers=request_headers)
        metadata_response.raise_for_status()
        release = metadata_response.json()
    except httpx.HTTPStatusError as exc:
        status_code = int(exc.response.status_code)
        if status_code in {403, 429}:
            raise IBKRBridgeArtifactError(
                "GitHub release metadata access was rate-limited or forbidden "
                f"(HTTP {status_code}). Verify TTL_GITHUB_ACTIONS_READ_TOKEN has "
                "read access to this repository and retry after the GitHub rate limit resets."
            ) from exc
        if status_code == 404:
            raise IBKRBridgeArtifactError(
                "The pinned TTL IBKR Bridge release or executable is not published."
            ) from exc
        raise IBKRBridgeArtifactError(
            f"GitHub release metadata retrieval failed (HTTP {status_code})."
        ) from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise IBKRBridgeArtifactError(
            "The published TTL IBKR Bridge release metadata could not be retrieved. "
            "Check GitHub connectivity and the configured read-only token."
        ) from exc

    if (
        not isinstance(release, dict)
        or str(release.get("tag_name") or "") != release_tag
        or bool(release.get("draft"))
        or bool(release.get("prerelease"))
    ):
        raise IBKRBridgeArtifactError(
            "The published TTL IBKR Bridge release is missing, unpublished or does not match the pinned version."
        )

    assets = release.get("assets")
    assets = assets if isinstance(assets, list) else []
    matching = [
        item for item in assets
        if isinstance(item, dict) and str(item.get("name") or "") == asset_name
    ]
    if len(matching) != 1:
        raise IBKRBridgeArtifactError(
            "The published TTL IBKR Bridge release does not contain exactly one expected Windows executable."
        )

    asset = matching[0]
    try:
        asset_size = int(asset.get("size") or 0)
    except (TypeError, ValueError) as exc:
        raise IBKRBridgeArtifactError(
            "The published TTL IBKR Bridge executable has invalid size metadata."
        ) from exc

    digest_match = _SHA256_RE.fullmatch(str(asset.get("digest") or "").strip())
    if (
        str(asset.get("state") or "").lower() != "uploaded"
        or asset_size <= 0
        or asset_size > max_size_bytes
        or digest_match is None
    ):
        raise IBKRBridgeArtifactError(
            "The published TTL IBKR Bridge executable is incomplete or has no valid SHA-256 release digest."
        )

    download_url = str(asset.get("browser_download_url") or "").strip()
    parsed = urlsplit(download_url)
    expected_path = (
        f"/{REPOSITORY_OWNER}/{REPOSITORY_NAME}/releases/download/"
        f"{quote(release_tag, safe='')}/{quote(asset_name, safe='')}"
    )
    if parsed.scheme != "https" or parsed.hostname != "github.com" or parsed.path != expected_path:
        raise IBKRBridgeArtifactError(
            "The published TTL IBKR Bridge executable has an unexpected download location."
        )

    executable_digest = digest_match.group(1).lower()

    # Customer downloads are permitted only when the release carries the
    # machine-generated Authenticode verification report from the signed
    # Windows release workflow. The report is separately hashed and checked.
    signing_reports = [
        item for item in assets
        if isinstance(item, dict) and str(item.get("name") or "") == "signing-status.json"
    ]
    if len(signing_reports) != 1:
        raise IBKRBridgeArtifactError(
            "The published TTL IBKR Bridge release has no unique signed-build verification report."
        )
    signing_asset = signing_reports[0]
    try:
        signing_size = int(signing_asset.get("size") or 0)
    except (TypeError, ValueError) as exc:
        raise IBKRBridgeArtifactError(
            "The IBKR Bridge signed-build report has invalid size metadata."
        ) from exc
    signing_digest_match = _SHA256_RE.fullmatch(
        str(signing_asset.get("digest") or "").strip()
    )
    if (
        str(signing_asset.get("state") or "").lower() != "uploaded"
        or not 1 <= signing_size <= 16_384
        or signing_digest_match is None
    ):
        raise IBKRBridgeArtifactError(
            "The IBKR Bridge signed-build report is incomplete or has no valid SHA-256 digest."
        )
    signing_url = str(signing_asset.get("browser_download_url") or "").strip()
    signing_parsed = urlsplit(signing_url)
    expected_signing_path = (
        f"/{REPOSITORY_OWNER}/{REPOSITORY_NAME}/releases/download/"
        f"{quote(release_tag, safe='')}/signing-status.json"
    )
    if (
        signing_parsed.scheme != "https"
        or signing_parsed.hostname != "github.com"
        or signing_parsed.path != expected_signing_path
    ):
        raise IBKRBridgeArtifactError(
            "The IBKR Bridge signed-build report has an unexpected download location."
        )
    try:
        signing_response = client.get(signing_url, headers=request_headers)
        signing_response.raise_for_status()
        signing_final_url = urlsplit(str(signing_response.url))
        signing_binary = bytes(signing_response.content)
    except httpx.HTTPStatusError as exc:
        raise IBKRBridgeArtifactError(
            "The IBKR Bridge signed-build report could not be retrieved."
        ) from exc
    except (httpx.HTTPError, AttributeError, TypeError) as exc:
        raise IBKRBridgeArtifactError(
            "The IBKR Bridge signed-build report could not be retrieved."
        ) from exc
    if (
        signing_final_url.scheme != "https"
        or signing_final_url.hostname not in _ALLOWED_DOWNLOAD_HOSTS
        or len(signing_binary) != signing_size
        or sha256(signing_binary).hexdigest() != signing_digest_match.group(1).lower()
    ):
        raise IBKRBridgeArtifactError(
            "The IBKR Bridge signed-build report failed its trusted-host, size or SHA-256 check."
        )
    try:
        signing_report = json.loads(signing_binary.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IBKRBridgeArtifactError(
            "The IBKR Bridge signed-build report is not valid JSON."
        ) from exc
    thumbprint = str(signing_report.get("publisher_thumbprint") or "").replace(" ", "").upper() if isinstance(signing_report, dict) else ""
    publisher_subject = str(signing_report.get("publisher_subject") or "").strip() if isinstance(signing_report, dict) else ""
    if (
        not isinstance(signing_report, dict)
        or signing_report.get("schema_version") != 1
        or signing_report.get("status") != "authenticode_verified"
        or signing_report.get("executable") != asset_name
        or signing_report.get("executable_sha256") != executable_digest
        or signing_report.get("release_tag") != release_tag
        or signing_report.get("timestamped") is not True
        or not str(signing_report.get("timestamp_authority") or "").strip()
        or not publisher_subject
        or not re.fullmatch(r"[0-9A-F]{40}", thumbprint)
        or not re.fullmatch(r"[0-9a-f]{40}", str(signing_report.get("source_commit") or ""))
    ):
        raise IBKRBridgeArtifactError(
            "The IBKR Bridge signed-build report does not verify the executable, publisher, timestamp and release identity."
        )

    return download_url, asset_size, executable_digest


@lru_cache(maxsize=2)
def _download_release_asset_cached(
    release_tag: str,
    asset_name: str,
    max_size_bytes: int,
) -> bytes:
    try:
        with httpx.Client(
            timeout=httpx.Timeout(60.0, connect=10.0),
            follow_redirects=True,
        ) as client:
            download_url, expected_size, expected_digest = _validated_release_asset(
                release_tag=release_tag,
                asset_name=asset_name,
                max_size_bytes=max_size_bytes,
                client=client,
            )
            binary = bytearray()
            with client.stream("GET", download_url) as response:
                response.raise_for_status()
                final_url = urlsplit(str(response.url))
                if final_url.scheme != "https" or final_url.hostname not in _ALLOWED_DOWNLOAD_HOSTS:
                    raise IBKRBridgeArtifactError(
                        "The TTL IBKR Bridge download redirected to an untrusted host."
                    )
                for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    binary.extend(chunk)
                    if len(binary) > max_size_bytes:
                        raise IBKRBridgeArtifactError(
                            "The downloaded TTL IBKR Bridge executable exceeds the permitted size."
                        )
    except IBKRBridgeArtifactError:
        raise
    except httpx.HTTPError as exc:
        raise IBKRBridgeArtifactError(
            "The published TTL IBKR Bridge executable could not be downloaded."
        ) from exc

    if len(binary) != expected_size:
        raise IBKRBridgeArtifactError(
            "The downloaded TTL IBKR Bridge executable does not match its published size."
        )
    actual_digest = sha256(binary).hexdigest()
    if actual_digest != expected_digest:
        raise IBKRBridgeArtifactError(
            "The downloaded TTL IBKR Bridge executable failed its SHA-256 integrity check."
        )
    return bytes(binary)


def load_ibkr_bridge_executable(*, repository_root: Path) -> bytes:
    """Load the pinned public release asset and verify its GitHub SHA-256 digest."""
    release_tag, asset_name, max_size = _load_manifest(repository_root)
    return _download_release_asset_cached(release_tag, asset_name, max_size)


def build_ibkr_bridge_package(
    *,
    repository_root: Path,
    bridge_config: Mapping[str, Any],
    readme: str,
) -> bytes:
    """Create the customer-specific ZIP containing only the executable and config."""
    config = dict(bridge_config)
    token = str(config.get("pairing_token") or "").strip()
    endpoint = str(config.get("bridge_endpoint") or "").strip()
    connection_id = str(config.get("connection_id") or "").strip()
    try:
        workspace_id = int(config.get("workspace_id"))
        local_port = int(config.get("local_port"))
        client_id = int(config.get("client_id"))
    except (TypeError, ValueError, OverflowError) as exc:
        raise IBKRBridgeArtifactError(
            "The connection-specific IBKR bridge configuration is invalid."
        ) from exc

    environment = str(config.get("environment") or "").strip().lower()
    if (
        len(token) < 32
        or not endpoint.startswith("https://")
        or not connection_id
        or workspace_id <= 0
        or not 1 <= local_port <= 65535
        or client_id < 0
        or environment not in {"demo", "paper", "live"}
    ):
        raise IBKRBridgeArtifactError(
            "The connection-specific IBKR bridge configuration failed validation."
        )

    executable = load_ibkr_bridge_executable(repository_root=repository_root)
    archive_buffer = BytesIO()
    try:
        with ZipFile(
            archive_buffer,
            mode="w",
            compression=ZIP_DEFLATED,
            compresslevel=6,
        ) as archive:
            archive.writestr(
                "TTL IBKR Bridge/TTL_IBKR_Bridge.exe",
                executable,
                compress_type=ZIP_STORED,
            )
            archive.writestr(
                "TTL IBKR Bridge/config.json",
                json.dumps(config, ensure_ascii=False, indent=2).encode("utf-8"),
            )
            archive.writestr(
                "TTL IBKR Bridge/README.txt",
                str(readme).encode("utf-8"),
            )
    except (OSError, ValueError, TypeError) as exc:
        raise IBKRBridgeArtifactError(
            "The customer-specific TTL IBKR Bridge ZIP could not be assembled."
        ) from exc
    return archive_buffer.getvalue()


__all__ = [
    "IBKRBridgeArtifactError",
    "build_ibkr_bridge_package",
    "load_ibkr_bridge_executable",
    "build_ibkr_bridge_source_package",
]


_SOURCE_PACKAGE_ENTRYPOINTS = (
    "Start-TTL-IBKR-Bridge.ps1", "ttl_ibkr_bridge.py", "requirements.txt",
)
_SOURCE_PACKAGE_MAX_TOTAL_BYTES = 15_000_000
_SOURCE_PACKAGE_MAX_FILE_BYTES = 2_000_000


def _load_source_package_files(repository_root: Path) -> dict[str, bytes]:
    """Load the reviewed launcher, bridge runtime and bundled canonical adapter source."""
    bridge_root = Path(repository_root) / "desktop" / "ibkr-bridge"
    if bridge_root.is_symlink() or not bridge_root.is_dir():
        raise IBKRBridgeArtifactError("The TTL IBKR Bridge source directory is missing or invalid.")
    source_files: dict[str, bytes] = {}
    for relative in _SOURCE_PACKAGE_ENTRYPOINTS:
        path = bridge_root / relative
        if path.is_symlink() or not path.is_file():
            raise IBKRBridgeArtifactError(f"The source package is missing required file: {relative}")
        content = path.read_bytes()
        if not content or len(content) > _SOURCE_PACKAGE_MAX_FILE_BYTES:
            raise IBKRBridgeArtifactError(f"The source package entrypoint is empty or too large: {relative}")
        source_files[relative] = content

    app_root = bridge_root / "app"
    if app_root.is_symlink() or not app_root.is_dir():
        raise IBKRBridgeArtifactError("The bundled canonical IBKR Gateway adapter source is missing.")
    canonical_adapter = app_root / "services" / "evidence_acquisition" / "gateway_engine" / "adapters" / "ibkr_gateway_adapter.py"
    if canonical_adapter.is_symlink() or not canonical_adapter.is_file():
        raise IBKRBridgeArtifactError("The bundled canonical IBKR Gateway adapter source is missing.")
    app_files = sorted(path for path in app_root.rglob("*.py") if "__pycache__" not in path.parts)
    if not app_files:
        raise IBKRBridgeArtifactError("The bundled canonical IBKR Gateway adapter source is empty.")
    for path in app_files:
        if path.is_symlink() or not path.is_file():
            raise IBKRBridgeArtifactError("The source package contains an unsupported file entry.")
        try:
            relative = path.relative_to(bridge_root).as_posix()
        except ValueError as exc:
            raise IBKRBridgeArtifactError("The source package contains a path outside its root.") from exc
        if relative.startswith("/") or ".." in Path(relative).parts:
            raise IBKRBridgeArtifactError("The source package contains an unsafe source path.")
        content = path.read_bytes()
        if len(content) > _SOURCE_PACKAGE_MAX_FILE_BYTES:
            raise IBKRBridgeArtifactError(f"The source package source file exceeds the permitted size: {relative}")
        source_files[relative] = content
    if sum(len(content) for content in source_files.values()) > _SOURCE_PACKAGE_MAX_TOTAL_BYTES:
        raise IBKRBridgeArtifactError("The source package exceeds its permitted total size.")
    return source_files


def build_ibkr_bridge_source_package(
    *, repository_root: Path, bridge_config: Mapping[str, Any], readme: str,
) -> bytes:
    """Build a connection-scoped PowerShell/Python source package without an executable."""
    config = dict(bridge_config)
    token = str(config.get("pairing_token") or "").strip()
    endpoint = str(config.get("bridge_endpoint") or "").strip()
    connection_id = str(config.get("connection_id") or "").strip()
    try:
        workspace_id = int(config.get("workspace_id"))
        local_port = int(config.get("local_port"))
        client_id = int(config.get("client_id"))
    except (TypeError, ValueError, OverflowError) as exc:
        raise IBKRBridgeArtifactError("The connection-specific IBKR bridge configuration is invalid.") from exc
    environment = str(config.get("environment") or "").strip().lower()
    if (
        len(token) < 32 or not endpoint.startswith("https://") or not connection_id
        or workspace_id <= 0 or not 1 <= local_port <= 65535 or client_id < 0
        or environment not in {"demo", "paper", "live"}
    ):
        raise IBKRBridgeArtifactError("The connection-specific IBKR bridge configuration failed validation.")

    source_files = _load_source_package_files(Path(repository_root))
    readme_bytes = str(readme).encode("utf-8")
    if not readme_bytes or len(readme_bytes) > 30_000:
        raise IBKRBridgeArtifactError("The IBKR source package instructions are missing or too large.")
    payload_files = {
        **source_files,
        "config.json": json.dumps(config, ensure_ascii=False, indent=2).encode("utf-8"),
        "README.txt": readme_bytes,
    }
    manifest = ("\n".join(
        f"{sha256(content).hexdigest()}  {name}" for name, content in sorted(payload_files.items())
    ) + "\n").encode("utf-8")
    archive_buffer = BytesIO()
    try:
        with ZipFile(archive_buffer, mode="w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            for name, content in sorted(payload_files.items()):
                archive.writestr(f"TTL IBKR Bridge/{name}", content)
            archive.writestr("TTL IBKR Bridge/SOURCE-MANIFEST.sha256", manifest)
    except (OSError, ValueError, TypeError) as exc:
        raise IBKRBridgeArtifactError("The connection-specific IBKR source package could not be assembled.") from exc
    return archive_buffer.getvalue()
