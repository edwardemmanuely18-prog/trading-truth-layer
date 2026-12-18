"""Provision a TTL Ed25519 signing key in AWS Secrets Manager and the TTL key registry.

The utility never writes private key material to disk or prints it. It requires a
separate, short-lived privileged Neon connection for key-registry lifecycle
writes. The normal ttl_app_runtime role is explicitly rejected.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import os
import re
import secrets
import sys
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

# Allow direct invocation: python tools/artifact_integrity/provision_aws_signing_key.py
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from app.services.artifact_integrity_v2.aws_secrets_manager_key_provider import AwsSecretsManagerEd25519KeyProvider
from app.services.artifact_integrity_v2.key_models import SigningKeyStatus, reduce_key_lifecycle
from app.services.artifact_integrity_v2.key_provisioning import generate_ed25519_key_material, new_key_id
from app.services.artifact_integrity_v2.key_registry import (
    _LOCK_KEY_LIFECYCLE,
    SqlAlchemySigningKeyAdminRepository,
    SqlAlchemySigningKeyDirectory,
)


def _validate_prefix(prefix: str) -> str:
    normalized = str(prefix or "").strip().strip("/")
    if not normalized or len(normalized) > 250:
        raise ValueError("secret prefix must contain 1-250 characters")
    if any(part in {"", ".", ".."} for part in normalized.split("/")):
        raise ValueError("secret prefix contains an unsafe path segment")
    if re.fullmatch(r"[A-Za-z0-9_+/-]{1,250}", normalized) is None:
        raise ValueError("secret prefix contains unsupported characters")
    return normalized


def _secret_name(prefix: str, key_id: str, kind: str) -> str:
    from app.services.artifact_integrity_v2.key_models import validate_key_id
    normalized = validate_key_id(key_id)
    encoded_id = base64.urlsafe_b64encode(normalized.encode("utf-8")).decode("ascii").rstrip("=")
    return f"{prefix}/{encoded_id}/{kind}"


def _create_secret(client: Any, name: str, value: str, description: str) -> None:
    try:
        client.create_secret(
            Name=name,
            Description=description,
            SecretString=value,
        )
    except Exception:
        raise RuntimeError("AWS Secrets Manager could not create a signing-key secret; existing secrets were not overwritten") from None


def _schedule_secret_cleanup(client: Any, names: list[str]) -> None:
    """Schedule only secrets created by this invocation for recoverable deletion."""
    for name in names:
        try:
            client.delete_secret(SecretId=name, RecoveryWindowInDays=7)
        except Exception:
            # Leave a precise, non-secret operational reconciliation warning.
            print("WARNING: a newly-created Secrets Manager entry needs manual review.", file=sys.stderr)


def _connect_admin_session():
    database_url = os.environ.get("TTL_ARTIFACT_INTEGRITY_KEY_ADMIN_DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError(
            "A short-lived privileged Neon connection is required in TTL_ARTIFACT_INTEGRITY_KEY_ADMIN_DATABASE_URL; do not use ttl_app_runtime."
        )
    engine = create_engine(database_url, pool_pre_ping=True, hide_parameters=True)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    try:
        current_user = str(session.execute(text("SELECT current_user")).scalar_one())
        if current_user.lower() == "ttl_app_runtime":
            raise RuntimeError("The signing-key utility refuses to use ttl_app_runtime.")
    except Exception:
        session.close()
        engine.dispose()
        raise
    return engine, session


def _active_key_records(session):
    directory = SqlAlchemySigningKeyDirectory(session)
    active = []
    for record in directory.list_keys():
        lifecycle = reduce_key_lifecycle(record, directory.get_events(record.key_id))
        if lifecycle.status is SigningKeyStatus.ACTIVE:
            active.append(record)
    if len(active) > 1:
        raise RuntimeError("The TTL signing-key registry has multiple ACTIVE keys; manual lifecycle reconciliation is required.")
    return active


def _assert_no_active_key(session) -> None:
    active = _active_key_records(session)
    if active:
        raise RuntimeError(
            "An ACTIVE signing key already exists. Automatic rotation is prohibited. Provision its existing private key with --existing-key-id and --encrypted-pem-file, or perform a separately approved key rotation."
        )


def _register_and_activate_new_key(session, record, actor_user_id: int) -> tuple[str, str]:
    """Append lifecycle events inside the caller-owned transaction; do not commit here."""
    repository = SqlAlchemySigningKeyAdminRepository(session)
    registered_event = repository.register_key(record, actor_user_id=actor_user_id)
    activated_event = repository.activate_key(record.key_id, actor_user_id=actor_user_id)
    return str(registered_event), str(activated_event)


def _resolve_existing_key(session, key_id: str, encrypted_pem_path: str):
    from app.services.artifact_integrity_v2.key_models import validate_key_id

    normalized = validate_key_id(key_id)
    directory = SqlAlchemySigningKeyDirectory(session)
    record = directory.get_key(normalized)
    if record is None:
        raise RuntimeError("The requested signing key is not registered in TTL.")
    encrypted_path = Path(encrypted_pem_path).expanduser().resolve()
    if not encrypted_path.is_file():
        raise RuntimeError("The encrypted PKCS#8 PEM file was not found.")
    encrypted_pem = encrypted_path.read_bytes()
    if not encrypted_pem:
        raise RuntimeError("The encrypted PKCS#8 PEM file is empty.")
    passphrase = getpass.getpass("Existing Ed25519 private-key passphrase: ").encode("utf-8")
    if len(passphrase) < 16:
        raise RuntimeError("The supplied private-key passphrase is too short.")
    try:
        private_key = serialization.load_pem_private_key(encrypted_pem, password=passphrase)
    except Exception:
        raise RuntimeError("The supplied encrypted PEM or passphrase could not be validated.") from None
    if not isinstance(private_key, Ed25519PrivateKey):
        raise RuntimeError("The existing private key is not Ed25519.")
    public_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    if public_bytes != record.public_key_bytes:
        raise RuntimeError("The supplied private key does not match the registered TTL public key.")
    active = []
    for existing in directory.list_keys():
        lifecycle = reduce_key_lifecycle(existing, directory.get_events(existing.key_id))
        if lifecycle.status is SigningKeyStatus.ACTIVE:
            active.append(existing.key_id)
    if active != [normalized]:
        raise RuntimeError("The supplied key must be the single ACTIVE signing key before provisioning its AWS secrets.")
    return normalized, encrypted_pem, passphrase, record


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision TTL Ed25519 signing material in AWS Secrets Manager.")
    parser.add_argument("--region", default=os.environ.get("TTL_ARTIFACT_INTEGRITY_AWS_REGION") or os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION"))
    parser.add_argument("--secret-prefix", default=os.environ.get("TTL_ARTIFACT_INTEGRITY_SIGNING_SECRET_PREFIX", ""))
    parser.add_argument(
        "--create-and-activate-new-key", action="store_true",
        help="Explicitly authorize registration and activation of a new TTL signing key when no key is ACTIVE.",
    )
    parser.add_argument(
        "--list-active-key", action="store_true",
        help="Read-only: print the single ACTIVE public key ID and fingerprint without accessing AWS secrets.",
    )
    parser.add_argument("--actor-user-id", type=int, help="Required with --create-and-activate-new-key.")
    parser.add_argument("--existing-key-id", help="Provision secrets for an already ACTIVE TTL key.")
    parser.add_argument("--encrypted-pem-file", help="Existing encrypted PKCS#8 PEM file; required with --existing-key-id.")
    args = parser.parse_args()

    if not args.list_active_key and (not args.region or not args.secret_prefix):
        parser.error("--region and --secret-prefix are required for AWS secret provisioning")
    if bool(args.existing_key_id) != bool(args.encrypted_pem_file):
        parser.error("--existing-key-id and --encrypted-pem-file must be supplied together")
    if args.list_active_key and (args.existing_key_id or args.create_and_activate_new_key or args.actor_user_id is not None):
        parser.error("--list-active-key cannot be combined with key provisioning options")
    if args.existing_key_id and args.create_and_activate_new_key:
        parser.error("choose either --existing-key-id or --create-and-activate-new-key, not both")
    if not args.list_active_key and not args.existing_key_id and not args.create_and_activate_new_key:
        parser.error("explicitly choose --list-active-key, --existing-key-id, or --create-and-activate-new-key")
    if args.create_and_activate_new_key and (args.actor_user_id is None or args.actor_user_id <= 0):
        parser.error("--actor-user-id must be a positive integer with --create-and-activate-new-key")
    if args.existing_key_id and args.actor_user_id is not None:
        parser.error("--actor-user-id is only used with --create-and-activate-new-key")

    secret_prefix = ""
    if not args.list_active_key:
        try:
            secret_prefix = _validate_prefix(args.secret_prefix)
        except ValueError as exc:
            parser.error(str(exc))

        try:
            import boto3
        except ImportError:
            print("boto3 is missing. Install the batch requirements first.", file=sys.stderr)
            return 2

    engine = None
    session = None
    secrets_client = None
    created_secrets: list[str] = []
    key_id = None
    new_key = bool(args.create_and_activate_new_key)
    registered_event = None
    activated_event = None

    try:
        engine, session = _connect_admin_session()

        if args.list_active_key:
            active = _active_key_records(session)
            session.rollback()
            if not active:
                print("active_key_count: 0")
            else:
                record = active[0]
                print("active_key_count: 1")
                print(f"key_id: {record.key_id}")
                print(f"algorithm: {record.algorithm}")
                print(f"public_key_sha256: {record.public_key_sha256}")
            return 0

        secrets_client = boto3.session.Session(region_name=args.region).client("secretsmanager")

        if args.existing_key_id:
            key_id, encrypted_pem, passphrase, record = _resolve_existing_key(
                session, args.existing_key_id, args.encrypted_pem_file,
            )
        else:
            # The repository's advisory transaction lock and active-key guard
            # are held before any external secret is created. Nothing commits
            # until both secrets and a signature check have succeeded.
            # Hold the same transaction-scoped advisory lock used by lifecycle
            # mutations across both the guard and registration. This closes the
            # race where concurrent provisioners could each observe no ACTIVE key.
            session.execute(_LOCK_KEY_LIFECYCLE)
            _assert_no_active_key(session)
            key_id = new_key_id()
            passphrase = secrets.token_urlsafe(48).encode("utf-8")
            material = generate_ed25519_key_material(
                key_id, passphrase, registered_by_user_id=args.actor_user_id,
            )
            encrypted_pem = material.encrypted_private_key_pem
            record = material.key_record
            registered_event, activated_event = _register_and_activate_new_key(
                session, record, args.actor_user_id,
            )

        key_secret_name = _secret_name(secret_prefix, key_id, "encrypted-private-key-pem")
        passphrase_secret_name = _secret_name(secret_prefix, key_id, "passphrase")
        _create_secret(
            secrets_client, key_secret_name,
            encrypted_pem.decode("utf-8", errors="strict"),
            "Encrypted PKCS#8 Ed25519 private key for TTL Artifact Integrity. Never export or log this value.",
        )
        created_secrets.append(key_secret_name)
        _create_secret(
            secrets_client, passphrase_secret_name,
            passphrase.decode("utf-8", errors="strict"),
            "Passphrase for the encrypted TTL Artifact Integrity Ed25519 private key.",
        )
        created_secrets.append(passphrase_secret_name)

        provider = AwsSecretsManagerEd25519KeyProvider(
            secrets_client, secret_prefix=secret_prefix, cache_ttl_seconds=1,
        )
        challenge = ("TTL-ARTIFACT-INTEGRITY-KEY-PROVISIONING-CHECK\x00" + key_id).encode("utf-8")
        signature = provider.sign(key_id, challenge)
        try:
            Ed25519PublicKey.from_public_bytes(record.public_key_bytes).verify(signature, challenge)
        except (InvalidSignature, ValueError):
            raise RuntimeError("Secrets Manager signing key did not match the registered TTL public key.") from None

        if new_key:
            session.commit()
        else:
            session.rollback()

        print("AWS signing-key provisioning succeeded.")
        print(f"key_id: {key_id}")
        print(f"public_key_sha256: {record.public_key_sha256}")
        print(f"private_key_secret: {key_secret_name}")
        print(f"passphrase_secret: {passphrase_secret_name}")
        if registered_event:
            print(f"registered_event_id: {registered_event}")
            print(f"activated_event_id: {activated_event}")
        print("Private key and passphrase values were not printed or written to disk.")
        return 0
    except Exception as exc:
        if session is not None:
            try:
                session.rollback()
            except Exception:
                pass
        if secrets_client is not None and created_secrets:
            _schedule_secret_cleanup(secrets_client, created_secrets)
        print(f"SIGNING_KEY_PROVISIONING_FAILED: {type(exc).__name__}", file=sys.stderr)
        print("No feature flags were enabled. Review the key registry and any recoverably scheduled secret cleanup before retrying.", file=sys.stderr)
        return 1
    finally:
        if secrets_client is not None:
            close = getattr(secrets_client, "close", None)
            if callable(close):
                close()
        if session is not None:
            session.close()
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
