"""AWS provider composition and fail-closed application bootstrap for TTL V2."""
from __future__ import annotations

import os
import re
from typing import Any, Callable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .aws_s3_object_lock import S3ObjectLockBlobStore
from .aws_secrets_manager_key_provider import AwsSecretsManagerEd25519KeyProvider
from .key_registry import SqlAlchemySigningKeyDirectory
from .preservation_store import PreservationStorageError
PROVIDER_FACTORY_APP_STATE_ATTR = "ttl_artifact_integrity_provider_factory_v2"


class AwsArtifactIntegrityConfigurationError(RuntimeError):
    """AWS artifact-integrity provider configuration is incomplete or unsafe."""


class AwsArtifactIntegrityProviderFactory:
    """Synchronous, request-scoped bundle factory using shared AWS clients."""

    def __init__(
        self,
        *,
        immutable_store: S3ObjectLockBlobStore,
        private_key_provider: AwsSecretsManagerEd25519KeyProvider,
    ) -> None:
        self.immutable_store = immutable_store
        self.private_key_provider = private_key_provider

    @classmethod
    def from_environment(cls, environ: dict[str, str] | None = None) -> "AwsArtifactIntegrityProviderFactory":
        source = os.environ if environ is None else environ
        region = str(source.get("TTL_ARTIFACT_INTEGRITY_AWS_REGION", "")).strip()
        bucket = str(source.get("TTL_ARTIFACT_INTEGRITY_S3_BUCKET", "")).strip()
        owner = str(source.get("TTL_ARTIFACT_INTEGRITY_S3_EXPECTED_BUCKET_OWNER", "")).strip()
        retention_raw = str(source.get("TTL_ARTIFACT_INTEGRITY_S3_RETENTION_DAYS", "")).strip()
        secret_prefix = str(source.get("TTL_ARTIFACT_INTEGRITY_SIGNING_SECRET_PREFIX", "")).strip()
        missing = [
            name for name, value in (
                ("TTL_ARTIFACT_INTEGRITY_AWS_REGION", region),
                ("TTL_ARTIFACT_INTEGRITY_S3_BUCKET", bucket),
                ("TTL_ARTIFACT_INTEGRITY_S3_EXPECTED_BUCKET_OWNER", owner),
                ("TTL_ARTIFACT_INTEGRITY_S3_RETENTION_DAYS", retention_raw),
                ("TTL_ARTIFACT_INTEGRITY_SIGNING_SECRET_PREFIX", secret_prefix),
            ) if not value
        ]
        if missing:
            raise AwsArtifactIntegrityConfigurationError(
                "AWS artifact-integrity configuration is missing: " + ", ".join(missing)
            )
        try:
            retention_days = int(retention_raw)
        except ValueError:
            raise AwsArtifactIntegrityConfigurationError(
                "TTL_ARTIFACT_INTEGRITY_S3_RETENTION_DAYS must be an integer"
            ) from None

        try:
            import boto3
            from botocore.config import Config
        except ImportError:
            raise AwsArtifactIntegrityConfigurationError(
                "boto3 and botocore are required for the AWS artifact-integrity provider"
            ) from None

        s3_client = None
        secrets_client = None
        try:
            aws_session = boto3.session.Session(region_name=region)
            # S3 conditional If-None-Match writes require SigV4. Pin it rather
            # than depending on a botocore regional default.
            s3_client = aws_session.client("s3", config=Config(signature_version="s3v4"))
            secrets_client = aws_session.client("secretsmanager")
            immutable_store = S3ObjectLockBlobStore(
                s3_client,
                bucket_name=bucket,
                region_name=region,
                expected_bucket_owner=owner,
                retention_days=retention_days,
                verify_bucket_configuration=True,
            )
            signing_provider = AwsSecretsManagerEd25519KeyProvider(
                secrets_client,
                secret_prefix=secret_prefix,
                cache_ttl_seconds=int(source.get("TTL_ARTIFACT_INTEGRITY_SIGNING_SECRET_CACHE_SECONDS", "60")),
            )
        except (ValueError, PreservationStorageError, AwsArtifactIntegrityConfigurationError):
            for client in (s3_client, secrets_client):
                close = getattr(client, "close", None)
                if callable(close):
                    close()
            raise
        except Exception:
            for client in (s3_client, secrets_client):
                close = getattr(client, "close", None)
                if callable(close):
                    close()
            raise AwsArtifactIntegrityConfigurationError(
                "AWS provider clients could not be initialized; verify the AWS region and credential chain"
            ) from None
        return cls(immutable_store=immutable_store, private_key_provider=signing_provider)

    def __call__(
        self,
        *,
        session: Any,
        workspace_id: int,
        actor_user_id: int,
        producer: str,
    ) -> Any:
        if session is None or not callable(getattr(session, "execute", None)):
            raise AwsArtifactIntegrityConfigurationError("the authorized request database session is required")
        if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
            raise AwsArtifactIntegrityConfigurationError("authorized workspace identifier is invalid")
        if isinstance(actor_user_id, bool) or not isinstance(actor_user_id, int) or actor_user_id <= 0:
            raise AwsArtifactIntegrityConfigurationError("authorized actor identifier is invalid")
        if str(producer or "").upper() not in {"PTL", "IIS", "PROVIDER_REPORTING"}:
            raise AwsArtifactIntegrityConfigurationError("unsupported artifact producer")
        # Lazy import avoids pulling FastAPI route dependencies into application
        # configuration inspection and non-enforced test environments.
        from .request_bootstrap import ArtifactIntegrityProviderBundle

        return ArtifactIntegrityProviderBundle(
            immutable_store=self.immutable_store,
            private_key_provider=self.private_key_provider,
        )

    def preflight(self, session_factory: Callable[[], Any]) -> dict[str, str]:
        """Validate bucket controls and the one active DB key against AWS secrets."""
        self.immutable_store.verify_bucket_configuration()
        session = session_factory()
        try:
            directory = SqlAlchemySigningKeyDirectory(session)
            record, _lifecycle = directory.get_active_key()
            challenge = (
                "TTL-ARTIFACT-INTEGRITY-AWS-PROVIDER-PREFLIGHT-V1\x00" + record.key_id
            ).encode("utf-8")
            signature = self.private_key_provider.sign(record.key_id, challenge)
            try:
                Ed25519PublicKey.from_public_bytes(record.public_key_bytes).verify(signature, challenge)
            except (InvalidSignature, ValueError):
                raise AwsArtifactIntegrityConfigurationError(
                    "Secrets Manager signing key does not match the single active public key in the TTL registry"
                ) from None
            storage_probe = self.immutable_store.verify_write_read_capability()
            return {
                "provider_id": self.immutable_store.provider_id,
                "active_key_id": record.key_id,
                "public_key_sha256": record.public_key_sha256,
                "retention_days": str(self.immutable_store.retention_days),
                **storage_probe,
            }
        except AwsArtifactIntegrityConfigurationError:
            raise
        except Exception:
            raise AwsArtifactIntegrityConfigurationError(
                "AWS signing preflight failed; verify the active TTL key lifecycle, admin provisioning and Secrets Manager entries"
            ) from None
        finally:
            try:
                session.rollback()
            except Exception:
                pass
            close = getattr(session, "close", None)
            if callable(close):
                close()

    def close(self) -> None:
        clear_cache = getattr(self.private_key_provider, "clear_cache", None)
        if callable(clear_cache):
            clear_cache()
        for client in (
            getattr(self.immutable_store, "_client", None),
            getattr(self.private_key_provider, "_client", None),
        ):
            close = getattr(client, "close", None)
            if callable(close):
                close()


def initialize_artifact_integrity_provider(
    app: Any,
    session_factory: Callable[[], Any],
    environ: dict[str, str] | None = None,
) -> dict[str, str]:
    """Configure provider and verify all prerequisites before accepting traffic.

    Public verification cannot be enabled unless shared artifact enforcement is
    enabled. Neither flag is changed here: deployment/process configuration is
    authoritative and must explicitly set both values.
    """
    source = os.environ if environ is None else environ
    integrity_mode = str(source.get("TTL_ARTIFACT_INTEGRITY_V2_MODE", "DISABLED")).strip().upper()
    public_mode = str(source.get("TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE", "DISABLED")).strip().upper()
    if integrity_mode not in {"DISABLED", "ENFORCE"}:
        raise AwsArtifactIntegrityConfigurationError(
            "TTL_ARTIFACT_INTEGRITY_V2_MODE must be DISABLED or ENFORCE"
        )
    if public_mode not in {"DISABLED", "ENABLED"}:
        raise AwsArtifactIntegrityConfigurationError(
            "TTL_ARTIFACT_PUBLIC_VERIFICATION_V2_MODE must be DISABLED or ENABLED"
        )
    if public_mode == "ENABLED" and integrity_mode != "ENFORCE":
        raise AwsArtifactIntegrityConfigurationError(
            "Public artifact verification requires TTL_ARTIFACT_INTEGRITY_V2_MODE=ENFORCE"
        )

    existing = getattr(app.state, PROVIDER_FACTORY_APP_STATE_ATTR, None)
    if integrity_mode == "DISABLED":
        if existing is not None:
            raise AwsArtifactIntegrityConfigurationError(
                "A provider factory is already registered while artifact-integrity enforcement is DISABLED"
            )
        return {"integrity_mode": integrity_mode, "public_verification_mode": public_mode, "provider_status": "DISABLED"}

    factory = AwsArtifactIntegrityProviderFactory.from_environment(dict(source))
    try:
        result = factory.preflight(session_factory)
    except Exception:
        factory.close()
        raise
    setattr(app.state, PROVIDER_FACTORY_APP_STATE_ATTR, factory)
    return {
        "integrity_mode": integrity_mode,
        "public_verification_mode": public_mode,
        "provider_status": "READY",
        **result,
    }


__all__ = [
    "AwsArtifactIntegrityConfigurationError",
    "AwsArtifactIntegrityProviderFactory",
    "initialize_artifact_integrity_provider",
]
