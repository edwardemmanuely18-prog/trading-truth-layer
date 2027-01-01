"""Backblaze B2 + Cloudflare Worker provider composition and startup preflight."""
from __future__ import annotations

import os
import re
import sys
import threading
from typing import Any, Callable, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .backblaze_b2_object_lock import BackblazeB2ObjectLockBlobStore
from .cloudflare_worker_key_provider import (
    CloudflareWorkerEd25519KeyProvider,
    CloudflareWorkerSigningError,
)
from .key_registry import SqlAlchemySigningKeyDirectory
from .preservation_store import PreservationStorageError

PROVIDER_FACTORY_APP_STATE_ATTR = "ttl_artifact_integrity_provider_factory_v2"


class B2CloudflareArtifactIntegrityConfigurationError(RuntimeError):
    """B2 or Cloudflare provider configuration is missing, unsafe or unverified."""



def _emit_provider_memory_checkpoint(stage: str) -> None:
    """Emit optional startup RSS/module attribution without importing diagnostics."""
    diagnostics = sys.modules.get("app.process_memory_diagnostics")
    emit = getattr(diagnostics, "emit_process_memory_snapshot", None)
    if callable(emit):
        try:
            emit(f"artifact_integrity_{stage}")
        except Exception:
            # Diagnostics must never affect provider integrity or availability.
            pass


class B2CloudflareArtifactIntegrityProviderFactory:
    def __init__(
        self,
        *,
        immutable_store: BackblazeB2ObjectLockBlobStore | None,
        private_key_provider: CloudflareWorkerEd25519KeyProvider,
        b2_configuration: dict[str, Any] | None = None,
        b2_environment: Mapping[str, str] | None = None,
    ) -> None:
        self.immutable_store = immutable_store
        self.private_key_provider = private_key_provider
        # Credentials/configuration are retained only so the verified startup
        # client can be released and recreated on the first authorized request.
        self._b2_configuration = dict(b2_configuration) if b2_configuration is not None else None
        # Retain the environment mapping, not a second long-lived copy of the
        # B2 secret. The process environment remains the credential source when
        # the startup client is released and later recreated.
        self._b2_environment = b2_environment
        self._store_lock = threading.RLock()
        self._closed = False

    @classmethod
    def from_environment(cls, environ: dict[str, str] | None = None) -> "B2CloudflareArtifactIntegrityProviderFactory":
        source = os.environ if environ is None else environ
        region = str(source.get("TTL_ARTIFACT_INTEGRITY_B2_REGION", "")).strip()
        bucket = str(source.get("TTL_ARTIFACT_INTEGRITY_B2_BUCKET", "")).strip()
        key_id = str(source.get("TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY_ID", "")).strip()
        key_secret = str(source.get("TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY", ""))
        retention_raw = str(source.get("TTL_ARTIFACT_INTEGRITY_B2_RETENTION_DAYS", "")).strip()
        worker_url = str(source.get("TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_WORKER_URL", "")).strip()
        worker_token = str(source.get("TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_SERVICE_TOKEN", ""))
        missing = [name for name, value in (
            ("TTL_ARTIFACT_INTEGRITY_B2_REGION", region),
            ("TTL_ARTIFACT_INTEGRITY_B2_BUCKET", bucket),
            ("TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY_ID", key_id),
            ("TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY", key_secret),
            ("TTL_ARTIFACT_INTEGRITY_B2_RETENTION_DAYS", retention_raw),
            ("TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_WORKER_URL", worker_url),
            ("TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_SERVICE_TOKEN", worker_token),
        ) if not value]
        if missing:
            raise B2CloudflareArtifactIntegrityConfigurationError(
                "B2/Cloudflare provider configuration is missing: " + ", ".join(missing)
            )
        try:
            retention_days = int(retention_raw)
        except ValueError:
            raise B2CloudflareArtifactIntegrityConfigurationError(
                "TTL_ARTIFACT_INTEGRITY_B2_RETENTION_DAYS must be an integer"
            ) from None
        if not 1 <= retention_days <= 3000:
            raise B2CloudflareArtifactIntegrityConfigurationError(
                "TTL_ARTIFACT_INTEGRITY_B2_RETENTION_DAYS must be from 1 through 3000"
            )
        expected_endpoint = f"https://s3.{region}.backblazeb2.com"
        supplied_endpoint = str(source.get("TTL_ARTIFACT_INTEGRITY_B2_ENDPOINT_URL", expected_endpoint)).strip().rstrip("/")
        if supplied_endpoint != expected_endpoint:
            raise B2CloudflareArtifactIntegrityConfigurationError(
                "B2 S3 endpoint must match the configured Backblaze region"
            )

        configuration = {
            "region": region,
            "bucket": bucket,
            "retention_days": retention_days,
            "endpoint_url": expected_endpoint,
        }
        signer = CloudflareWorkerEd25519KeyProvider(worker_url, worker_token)
        factory = cls(
            immutable_store=None,
            private_key_provider=signer,
            b2_configuration=configuration,
            b2_environment=source,
        )
        factory.immutable_store = factory._create_store()
        return factory

    def _create_store(self) -> BackblazeB2ObjectLockBlobStore:
        """Create a B2 client whose bucket settings are verified before use."""
        configuration = self._b2_configuration
        if not isinstance(configuration, dict):
            raise B2CloudflareArtifactIntegrityConfigurationError(
                "B2 provider configuration is unavailable for client initialization"
            )

        _emit_provider_memory_checkpoint("b2_before_sdk_import")
        try:
            import boto3
            from botocore.config import Config
        except ImportError:
            raise B2CloudflareArtifactIntegrityConfigurationError(
                "boto3 and botocore are required for the Backblaze B2 provider"
            ) from None
        _emit_provider_memory_checkpoint("b2_sdk_imported")

        environment = self._b2_environment
        if environment is None:
            raise B2CloudflareArtifactIntegrityConfigurationError(
                "B2 credential environment is unavailable for client initialization"
            )
        key_id = str(environment.get("TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY_ID", "")).strip()
        key_secret = str(environment.get("TTL_ARTIFACT_INTEGRITY_B2_APPLICATION_KEY", ""))
        if not key_id or not key_secret:
            raise B2CloudflareArtifactIntegrityConfigurationError(
                "B2 credentials are unavailable for client initialization"
            )

        client = None
        try:
            session = boto3.session.Session()
            client = session.client(
                "s3",
                endpoint_url=configuration["endpoint_url"],
                region_name=configuration["region"],
                aws_access_key_id=key_id,
                aws_secret_access_key=key_secret,
                config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
            )
            _emit_provider_memory_checkpoint("b2_client_created")
            store = BackblazeB2ObjectLockBlobStore(
                client,
                bucket_name=configuration["bucket"],
                region_name=configuration["region"],
                retention_days=configuration["retention_days"],
                verify_bucket_configuration=True,
            )
            _emit_provider_memory_checkpoint("b2_bucket_configuration_verified")
            return store
        except (ValueError, PreservationStorageError, B2CloudflareArtifactIntegrityConfigurationError):
            close = getattr(client, "close", None)
            if callable(close):
                close()
            raise
        except Exception:
            close = getattr(client, "close", None)
            if callable(close):
                close()
            raise B2CloudflareArtifactIntegrityConfigurationError(
                "B2 client initialization failed; verify the region-specific endpoint and bucket-restricted app key"
            ) from None

    def _ensure_store(self) -> BackblazeB2ObjectLockBlobStore:
        """Return the shared runtime store, initializing it once under concurrency."""
        with self._store_lock:
            if self._closed:
                raise B2CloudflareArtifactIntegrityConfigurationError(
                    "B2 provider factory is closed"
                )
            if self.immutable_store is None:
                candidate = self._create_store()
                try:
                    # Re-run the real immutable write/read probe on the recreated
                    # client before exposing it to an authorized artifact request.
                    candidate.verify_write_read_capability()
                    _emit_provider_memory_checkpoint("b2_lazy_storage_probe_verified")
                except Exception:
                    close = getattr(candidate, "close", None)
                    if callable(close):
                        close()
                    raise B2CloudflareArtifactIntegrityConfigurationError(
                        "B2 storage write/read verification failed during lazy client initialization"
                    ) from None
                self.immutable_store = candidate
            return self.immutable_store

    def release_startup_client(self) -> None:
        """Close the startup-preflight client; retain config for safe lazy recreation."""
        with self._store_lock:
            if self._b2_configuration is None or self.immutable_store is None:
                return
            store = self.immutable_store
            self.immutable_store = None
            close = getattr(store, "close", None)
            if callable(close):
                close()
        _emit_provider_memory_checkpoint("b2_startup_client_released")

    def __call__(self, *, session: Any, workspace_id: int, actor_user_id: int, producer: str) -> Any:
        if session is None or not callable(getattr(session, "execute", None)):
            raise B2CloudflareArtifactIntegrityConfigurationError("authorized request database session is required")
        if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
            raise B2CloudflareArtifactIntegrityConfigurationError("authorized workspace identifier is invalid")
        if isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int) or actor_user_id <= 0:
            raise B2CloudflareArtifactIntegrityConfigurationError("authorized actor identifier is invalid")
        if str(producer or "").strip().upper() not in {"PTL", "IIS", "PROVIDER_REPORTING", "DG_ARCHIVAL"}:
            raise B2CloudflareArtifactIntegrityConfigurationError("unsupported artifact producer")
        store = self._ensure_store()
        from .request_bootstrap import ArtifactIntegrityProviderBundle
        return ArtifactIntegrityProviderBundle(
            immutable_store=store,
            private_key_provider=self.private_key_provider,
        )

    def preflight(self, session_factory: Callable[[], Any]) -> dict[str, str]:
        stage = "bucket_configuration"
        session = None
        store = self._ensure_store()
        try:
            store.verify_bucket_configuration()
            _emit_provider_memory_checkpoint("preflight_bucket_verified")

            stage = "storage_write_read_probe"
            storage_probe = store.verify_write_read_capability()
            _emit_provider_memory_checkpoint("preflight_storage_probe_verified")

            stage = "database_session_creation"
            session = session_factory()

            stage = "active_signing_key_lookup"
            directory = SqlAlchemySigningKeyDirectory(session)
            record, _lifecycle = directory.get_active_key()

            challenge = ("TTL-ARTIFACT-INTEGRITY-B2-CLOUDFLARE-PREFLIGHT-V1\x00" + record.key_id).encode("utf-8")
            stage = "cloudflare_worker_sign"
            try:
                signature = self.private_key_provider.sign(record.key_id, challenge)
            except CloudflareWorkerSigningError as exc:
                # The signing adapter exposes only allowlisted status/code/CF-Ray
                # or transport/parse error details, never headers or response bodies.
                raise B2CloudflareArtifactIntegrityConfigurationError(
                    f"Artifact Integrity startup preflight failed at stage={stage}: {exc}"
                ) from None

            stage = "ed25519_signature_verification"
            try:
                Ed25519PublicKey.from_public_bytes(record.public_key_bytes).verify(signature, challenge)
                _emit_provider_memory_checkpoint("preflight_signature_verified")
            except (InvalidSignature, ValueError):
                raise B2CloudflareArtifactIntegrityConfigurationError(
                    "Cloudflare Worker signing key does not match the single active public key in the TTL registry"
                ) from None

            return {
                "provider_id": store.provider_id,
                "active_key_id": record.key_id,
                "public_key_sha256": record.public_key_sha256,
                "retention_days": str(store.retention_days),
                "signing_provider": "CLOUDFLARE_WORKER_ED25519",
                **storage_probe,
            }
        except B2CloudflareArtifactIntegrityConfigurationError:
            raise
        except PreservationStorageError as exc:
            # Preserve only the deliberately allowlisted B2 operation/status
            # fields. Never expose an arbitrary SDK message or provider payload.
            safe_b2 = re.search(
                r"operation=([A-Za-z0-9._-]{1,64}), provider_code=([A-Za-z0-9._-]{1,64}), http_status=(UNKNOWN|[0-9]{3})",
                str(exc),
            )
            if safe_b2:
                operation, provider_code, http_status = safe_b2.groups()
                detail = (
                    f"operation={operation}; provider_code={provider_code}; "
                    f"http_status={http_status}"
                )
                raise B2CloudflareArtifactIntegrityConfigurationError(
                    f"Artifact Integrity startup preflight failed at stage={stage}; {detail}"
                ) from None
            raise B2CloudflareArtifactIntegrityConfigurationError(
                f"Artifact Integrity startup preflight failed at stage={stage}; error_type=PreservationStorageError"
            ) from None
        except Exception as exc:
            error_type = type(exc).__name__
            if not error_type.isascii() or not error_type.isalnum() or len(error_type) > 64:
                error_type = "Unknown"
            raise B2CloudflareArtifactIntegrityConfigurationError(
                f"Artifact Integrity startup preflight failed at stage={stage}; error_type={error_type}"
            ) from None
        finally:
            if session is not None:
                try:
                    session.rollback()
                except Exception:
                    pass
                close = getattr(session, "close", None)
                if callable(close):
                    close()

    def close(self) -> None:
        with self._store_lock:
            self._closed = True
            store = self.immutable_store
            self.immutable_store = None
        close = getattr(store, "close", None)
        if callable(close):
            close()


def initialize_artifact_integrity_provider(
    app: Any,
    session_factory: Callable[[], Any],
    environ: dict[str, str] | None = None,
) -> dict[str, str]:
    """Initialize only when explicitly ENFORCE; never changes either feature flag."""
    source = os.environ if environ is None else environ
    integrity_mode = str(source.get("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")).strip().upper()
    public_mode = str(source.get("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "DISABLED")).strip().upper()
    if integrity_mode not in {"DISABLED", "ENFORCE"}:
        raise B2CloudflareArtifactIntegrityConfigurationError(
            "TTL_ARTIFACT_INTEGRITY_V2_MODE must be DISABLED or ENFORCE"
        )
    if public_mode not in {"DISABLED", "ENABLED"}:
        raise B2CloudflareArtifactIntegrityConfigurationError(
            "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE must be DISABLED or ENABLED"
        )
    if public_mode == "ENABLED" and integrity_mode != "ENFORCE":
        raise B2CloudflareArtifactIntegrityConfigurationError(
            "Public artifact verification requires TTL_ARTIFACT_INTEGRITY_V2_MODE=ENFORCE"
        )
    existing = getattr(app.state, PROVIDER_FACTORY_APP_STATE_ATTR, None)
    if integrity_mode == "DISABLED":
        if existing is not None:
            raise B2CloudflareArtifactIntegrityConfigurationError(
                "Artifact Integrity provider factory is registered while global mode is DISABLED"
            )
        return {"provider_status": "DISABLED"}
    if existing is not None:
        raise B2CloudflareArtifactIntegrityConfigurationError(
            "another Artifact Integrity provider factory is already registered"
        )
    factory = B2CloudflareArtifactIntegrityProviderFactory.from_environment(source)
    try:
        result = factory.preflight(session_factory)
        # Startup preflight remains mandatory. Release its SDK client afterward;
        # the first authorized producer request recreates a fresh, bucket-verified
        # store under a lock, avoiding an idle B2 client during ordinary API use.
        factory.release_startup_client()
        setattr(app.state, PROVIDER_FACTORY_APP_STATE_ATTR, factory)
    except Exception:
        factory.close()
        raise
    return {"provider_status": "READY", **result}


__all__ = [
    "B2CloudflareArtifactIntegrityConfigurationError",
    "B2CloudflareArtifactIntegrityProviderFactory",
    "initialize_artifact_integrity_provider",
]
