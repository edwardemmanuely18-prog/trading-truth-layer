"""Provision a new Ed25519 key to Cloudflare Worker secrets and TTL's key registry.

The operation is explicit and transactional: no automatic key rotation is
performed. Private DER bytes exist only in process memory and are sent over
HTTPS to Cloudflare's Worker Secret API. They are never written to disk/logs.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from hashlib import sha256
from pathlib import Path
from datetime import datetime, timezone

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

_BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from app.services.artifact_integrity_v2.cloudflare_worker_key_provider import CloudflareWorkerEd25519KeyProvider, CloudflareWorkerSigningError
from app.services.artifact_integrity_v2.key_models import SigningKeyRecord, SigningKeyStatus, reduce_key_lifecycle
from app.services.artifact_integrity_v2.key_provisioning import new_key_id
from app.services.artifact_integrity_v2.key_registry import (
    _LOCK_KEY_LIFECYCLE,
    SqlAlchemySigningKeyAdminRepository,
    SqlAlchemySigningKeyDirectory,
)

CF_BASE = "https://api.cloudflare.com/client/v4"
SECRET_NAMES = (
    "TTL_ED25519_PRIVATE_KEY",
    "TTL_ED25519_KEY_ID",
    "TTL_SIGNING_SERVICE_TOKEN",
)


def _required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"required environment setting is missing: {name}")
    return value


def _connect_admin_session():
    database_url = _required_env("TTL_ARTIFACT_INTEGRITY_KEY_ADMIN_DATABASE_URL")
    engine = create_engine(database_url, pool_pre_ping=True, hide_parameters=True)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    try:
        role = str(session.execute(text("SELECT current_user")).scalar_one())
        if role.lower() == "ttl_app_runtime":
            raise RuntimeError("signing-key provisioning refuses the ttl_app_runtime role")
    except Exception:
        session.close()
        engine.dispose()
        raise
    return engine, session


def _active_keys(session):
    directory = SqlAlchemySigningKeyDirectory(session)
    active = []
    for record in directory.list_keys():
        lifecycle = reduce_key_lifecycle(record, directory.get_events(record.key_id))
        if lifecycle.status is SigningKeyStatus.ACTIVE:
            active.append(record)
    if len(active) > 1:
        raise RuntimeError("TTL key registry contains multiple ACTIVE keys; reconcile lifecycle before provisioning")
    return active


def _cf_request(method: str, path: str, token: str, payload: dict | None = None) -> dict:
    url = CF_BASE + path
    data = None if payload is None else json.dumps(payload, separators=(",", ":")).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read(1024 * 1024)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
        raise RuntimeError("Cloudflare API request failed; verify token permissions, account ID and deployed Worker name") from None
    try:
        decoded = json.loads(raw.decode("utf-8"))
    except Exception:
        raise RuntimeError("Cloudflare API returned an invalid response") from None
    if not isinstance(decoded, dict) or decoded.get("success") is not True:
        raise RuntimeError("Cloudflare API did not confirm the requested operation")
    return decoded


def _script_path(account_id: str, script_name: str) -> str:
    return "/accounts/" + urllib.parse.quote(account_id, safe="") + "/workers/scripts/" + urllib.parse.quote(script_name, safe="") + "/secrets"

def _worker_script_base_path(script_path: str) -> str:
    suffix = "/secrets"
    if not isinstance(script_path, str) or not script_path.endswith(suffix):
        raise RuntimeError("Cloudflare Worker script path is invalid")
    return script_path[:-len(suffix)]


def _latest_worker_version(script_path: str, token: str, *, after_number: int | None = None) -> dict:
    """Return the newest version by its monotonic Worker version number."""
    base_path = _worker_script_base_path(script_path)
    payload = _cf_request("GET", base_path + "/versions", token)
    result = payload.get("result")
    rows = result.get("items") if isinstance(result, dict) else result
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("Cloudflare did not return Worker versions")

    candidates = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        version_id = row.get("id")
        number = row.get("number")
        if not isinstance(version_id, str) or not version_id or len(version_id) > 80:
            continue
        if isinstance(number, bool) or not isinstance(number, (int, float)) or int(number) != number:
            continue
        candidates.append({"id": version_id, "number": int(number)})

    if not candidates:
        raise RuntimeError("Cloudflare Worker version inventory contained no usable version IDs")
    latest = max(candidates, key=lambda item: item["number"])
    if after_number is not None and latest["number"] <= after_number:
        raise RuntimeError("Cloudflare did not create a new Worker version after adding signer bindings")
    return latest


def _worker_version_info(script_path: str, token: str, version_id: str) -> dict:
    base_path = _worker_script_base_path(script_path)
    path = base_path + "/versions/" + urllib.parse.quote(version_id, safe="")
    payload = _cf_request("GET", path, token)
    result = payload.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("Cloudflare Worker version detail response is malformed")
    resources = result.get("resources")
    if not isinstance(resources, dict):
        raise RuntimeError("Cloudflare Worker version has no resource metadata")
    bindings = resources.get("bindings")
    if not isinstance(bindings, list):
        raise RuntimeError("Cloudflare Worker version has no binding inventory")
    script = resources.get("script")
    script_etag = script.get("etag") if isinstance(script, dict) else None
    binding_types = {}
    binding_metadata = {}
    for binding in bindings:
        if isinstance(binding, dict) and isinstance(binding.get("name"), str):
            name = binding["name"]
            binding_types[name] = binding.get("type")
            binding_metadata[name] = {
                key: binding.get(key)
                for key in ("algorithm", "format", "usages")
                if key in binding
            }
    return {
        "script_etag": script_etag,
        "binding_types": binding_types,
        "binding_metadata": binding_metadata,
    }


def _assert_worker_signer_bindings(info: dict) -> None:
    expected = {
        "TTL_ED25519_PRIVATE_KEY": "secret_key",
        "TTL_ED25519_KEY_ID": "secret_text",
        "TTL_SIGNING_SERVICE_TOKEN": "secret_text",
    }
    actual = info.get("binding_types")
    if not isinstance(actual, dict) or any(actual.get(name) != kind for name, kind in expected.items()):
        raise RuntimeError("New Cloudflare Worker version is missing one or more expected TTL signer bindings")
    metadata = info.get("binding_metadata")
    private_key = metadata.get("TTL_ED25519_PRIVATE_KEY") if isinstance(metadata, dict) else None
    algorithm = private_key.get("algorithm") if isinstance(private_key, dict) else None
    usages = private_key.get("usages") if isinstance(private_key, dict) else None
    if (
        not isinstance(algorithm, dict)
        or algorithm.get("name") != "Ed25519"
        or private_key.get("format") != "pkcs8"
        or not isinstance(usages, list)
        or "sign" not in usages
    ):
        raise RuntimeError("Cloudflare Worker private-key binding is not configured for Ed25519 sign-only use")


def _assert_no_worker_signer_bindings(info: dict) -> None:
    actual = info.get("binding_types")
    if not isinstance(actual, dict) or any(name in actual for name in SECRET_NAMES):
        raise RuntimeError("Cloudflare cleanup version still contains a TTL signer binding")


def _verify_worker_version_auto_deployed(script_path: str, token: str, version_id: str) -> str:
    """Verify the secret-change version is already serving 100% of traffic.

    Cloudflare secret changes create and deploy a new version immediately for
    this non-gradual deployment. Do not issue a redundant deployment POST.
    """
    base_path = _worker_script_base_path(script_path)
    for attempt in range(15):
        payload = _cf_request("GET", base_path + "/deployments", token)
        result = payload.get("result")
        rows = result.get("deployments") if isinstance(result, dict) else None
        if not isinstance(rows, list):
            raise RuntimeError("Cloudflare Worker deployment inventory response is malformed")
        usable = [row for row in rows if isinstance(row, dict) and isinstance(row.get("created_on"), str)]
        if usable:
            latest = max(usable, key=lambda row: row["created_on"])
            versions = latest.get("versions")
            deployment_id = latest.get("id")
            if (
                isinstance(deployment_id, str)
                and deployment_id
                and isinstance(versions, list)
                and len(versions) == 1
                and isinstance(versions[0], dict)
                and versions[0].get("version_id") == version_id
                and float(versions[0].get("percentage", 0)) == 100.0
            ):
                return deployment_id
        if attempt < 14:
            time.sleep(1)
    raise RuntimeError("Cloudflare did not confirm the latest secret-change version deployed at 100 percent")


def _sign_after_worker_deployment(signer, key_id: str, challenge: bytes) -> bytes:
    """Allow bounded edge propagation, retrying only the known not-yet-provisioned 503."""
    for attempt in range(30):
        try:
            return signer.sign(key_id, challenge)
        except CloudflareWorkerSigningError as exc:
            message = str(exc)
            is_propagation_503 = (
                "HTTP 503" in message
                and "signing_service_not_provisioned" in message
            )
            if not is_propagation_503 or attempt == 29:
                raise
            time.sleep(2)
    raise RuntimeError("Cloudflare Worker signing challenge did not complete")


def _delete_secret(path: str, token: str, name: str) -> bool:
    try:
        _cf_request("DELETE", path + "/" + urllib.parse.quote(name, safe=""), token)
        return True
    except Exception:
        print("WARNING: one newly-created Worker secret needs manual cleanup review.", file=sys.stderr)
        return False


def _list_active_key(session) -> int:
    active = _active_keys(session)
    if not active:
        print("active_key_count: 0")
    else:
        record = active[0]
        print("active_key_count: 1")
        print(f"key_id: {record.key_id}")
        print(f"algorithm: {record.algorithm}")
        print(f"public_key_sha256: {record.public_key_sha256}")
    return 0


def _list_artifact_storage_providers(session) -> int:
    rows = session.execute(text("""
        SELECT reference_type, provider, COUNT(*) AS record_count
        FROM (
            SELECT 'record_column'::text AS reference_type,
                   COALESCE(NULLIF(btrim(storage_provider), ''), '<MISSING>') AS provider
            FROM public.ttl_artifact_integrity_records_v2
            UNION ALL
            SELECT 'original_manifest'::text AS reference_type,
                   COALESCE(NULLIF(btrim(manifest_json #>> '{storage_reference,provider}'), ''), '<MISSING>') AS provider
            FROM public.ttl_artifact_integrity_records_v2
            UNION ALL
            SELECT 'canonical_snapshot'::text AS reference_type,
                   COALESCE(NULLIF(btrim(manifest_json #>> '{canonical_snapshot,storage_reference,provider}'), ''), '<MISSING>') AS provider
            FROM public.ttl_artifact_integrity_records_v2
            WHERE manifest_json ? 'canonical_snapshot'
        ) AS refs
        GROUP BY reference_type, provider
        ORDER BY reference_type, provider
    """)).mappings().all()
    if not rows:
        print("artifact_integrity_records: 0")
        print("non_b2_provider_reference_count: 0")
        print("migration_required: false")
        return 0
    legacy_count = 0
    for row in rows:
        reference_type = str(row["reference_type"])
        provider = str(row["provider"])
        count = int(row["record_count"])
        print(f"{reference_type}_provider[{provider}]: {count}")
        if provider != "BACKBLAZE_B2_OBJECT_LOCK_V1":
            legacy_count += count
    print(f"non_b2_provider_reference_count: {legacy_count}")
    print(f"migration_required: {str(legacy_count > 0).lower()}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision the TTL Ed25519 signing key in Cloudflare Worker secrets.")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--list-active-key", action="store_true", help="Read-only key-registry inspection.")
    modes.add_argument("--list-artifact-storage-providers", action="store_true", help="Read-only inspection of historical original/snapshot storage providers.")
    modes.add_argument("--create-and-activate-new-key", action="store_true", help="Explicitly create and activate a new key only when no key is ACTIVE.")
    parser.add_argument("--actor-user-id", type=int, help="Required with --create-and-activate-new-key.")
    args = parser.parse_args()
    if args.create_and_activate_new_key and (args.actor_user_id is None or args.actor_user_id <= 0):
        parser.error("--actor-user-id must be a positive TTL user ID")
    if (args.list_active_key or args.list_artifact_storage_providers) and args.actor_user_id is not None:
        parser.error("--actor-user-id cannot be combined with read-only inspection modes")

    engine = session = None
    token = ""
    path = ""
    created: list[str] = []
    try:
        engine, session = _connect_admin_session()
        if args.list_active_key:
            result = _list_active_key(session)
            session.rollback()
            return result
        if args.list_artifact_storage_providers:
            result = _list_artifact_storage_providers(session)
            session.rollback()
            return result

        token = _required_env("TTL_CLOUDFLARE_API_TOKEN")
        account_id = _required_env("TTL_CLOUDFLARE_ACCOUNT_ID")
        script_name = _required_env("TTL_CLOUDFLARE_WORKER_SCRIPT_NAME")
        service_token = _required_env("TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_SERVICE_TOKEN")
        worker_url = _required_env("TTL_ARTIFACT_INTEGRITY_CLOUDFLARE_WORKER_URL")
        if not service_token or len(service_token) < 32:
            raise RuntimeError("Cloudflare service token is not a valid generated token")
        if len(account_id) != 32 or any(c not in "0123456789abcdefABCDEF" for c in account_id):
            raise RuntimeError("Cloudflare account ID must be 32 hexadecimal characters")
        if not script_name or len(script_name) > 63 or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in script_name):
            raise RuntimeError("Cloudflare Worker script name is invalid")

        script_path = _script_path(account_id, script_name)
        path = script_path
        listed = _cf_request("GET", script_path, token)
        result_items = listed.get("result") or []
        if not isinstance(result_items, list):
            raise RuntimeError("Cloudflare secret inventory response is malformed")
        existing = {str(item.get("name")) for item in result_items if isinstance(item, dict)}
        conflicts = sorted(existing.intersection(SECRET_NAMES))
        if conflicts:
            raise RuntimeError(
                "Worker already contains one or more TTL signer secret bindings; refusing to overwrite or rotate them automatically"
            )
        # The Secrets API creates versions; it does not make one serve traffic.
        # Capture the current code version before creating signer bindings.
        baseline_version = _latest_worker_version(script_path, token)
        baseline_version_info = _worker_version_info(script_path, token, baseline_version["id"])
        _assert_no_worker_signer_bindings(baseline_version_info)
        baseline_script_etag = baseline_version_info["script_etag"]

        # Hold the same transaction advisory lock as TTL key lifecycle changes.
        session.execute(_LOCK_KEY_LIFECYCLE)
        if _active_keys(session):
            raise RuntimeError(
                "A TTL Ed25519 key is already ACTIVE. Automatic rotation is prohibited; use a separately reviewed key migration."
            )

        key_id = new_key_id()
        private_key = Ed25519PrivateKey.generate()
        public_bytes = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        public_digest = sha256(public_bytes).hexdigest()
        private_der = private_key.private_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        private_b64 = base64.b64encode(private_der).decode("ascii")
        record = SigningKeyRecord(
            key_id=key_id,
            algorithm="ED25519",
            public_key_bytes=public_bytes,
            public_key_sha256=public_digest,
            not_before=datetime.now(timezone.utc),
            registered_by_user_id=args.actor_user_id,
        )
        repository = SqlAlchemySigningKeyAdminRepository(session)
        repository.register_key(record, actor_user_id=args.actor_user_id)
        repository.activate_key(key_id, actor_user_id=args.actor_user_id)

        # Use Cloudflare's non-extractable SecretKey binding for the Ed25519
        # private key. The Worker receives a CryptoKey handle with sign-only
        # usage; application code never receives PKCS#8 text.
        _cf_request("PUT", script_path, token, {
            "name": "TTL_ED25519_PRIVATE_KEY",
            "algorithm": {"name": "Ed25519"},
            "format": "pkcs8",
            "key_base64": private_b64,
            "type": "secret_key",
            "usages": ["sign"],
        })
        created.append("TTL_ED25519_PRIVATE_KEY")
        for name, value in (
            ("TTL_ED25519_KEY_ID", key_id),
            ("TTL_SIGNING_SERVICE_TOKEN", service_token),
        ):
            _cf_request("PUT", script_path, token, {
                "name": name,
                "text": value,
                "type": "secret_text",
            })
            created.append(name)

        # Cloudflare's Script Secrets API creates a new version but leaves traffic
        # on the currently deployed version. Verify and explicitly deploy the new
        # version before sending the signing challenge to workers.dev.
        signer_version = _latest_worker_version(
            script_path, token, after_number=baseline_version["number"]
        )
        signer_version_info = _worker_version_info(script_path, token, signer_version["id"])
        _assert_worker_signer_bindings(signer_version_info)
        if baseline_script_etag and signer_version_info["script_etag"] != baseline_script_etag:
            raise RuntimeError("Cloudflare Worker code changed during signer provisioning; refusing to deploy an unexpected version")
        deployment_id = _verify_worker_version_auto_deployed(script_path, token, signer_version["id"])
        print("CLOUDFLARE_WORKER_VERSION_AUTO_DEPLOYMENT_VERIFIED: 100_PERCENT")

        # Prove the Worker holds the exact key that the public TTL registry trusts.
        signer = CloudflareWorkerEd25519KeyProvider(worker_url, service_token)
        challenge = ("TTL-ARTIFACT-INTEGRITY-CLOUDFLARE-KEY-PROVISIONING-V1\x00" + key_id).encode("utf-8")
        signature = _sign_after_worker_deployment(signer, key_id, challenge)
        try:
            Ed25519PublicKey.from_public_bytes(public_bytes).verify(signature, challenge)
        except (InvalidSignature, ValueError):
            raise RuntimeError("Cloudflare Worker signature does not match the new TTL public key") from None

        session.commit()
        # Drop obvious references before returning; Python does not guarantee memory zeroization.
        private_der = b""
        private_b64 = ""
        private_key = None
        print("Cloudflare signing-key provisioning succeeded.")
        print(f"key_id: {key_id}")
        print(f"public_key_sha256: {public_digest}")
        print("worker_secret_bindings: 3")
        print("worker_signature_check: VERIFIED")
        print("private_key_material: NOT WRITTEN TO DISK OR PRINTED")
        return 0
    except Exception as exc:
        if session is not None:
            try:
                session.rollback()
            except Exception:
                pass
        if path and token and created:
            cleanup_complete = True
            for name in reversed(created):
                if not _delete_secret(path, token, name):
                    cleanup_complete = False
            if cleanup_complete:
                try:
                    inventory = _cf_request("GET", path, token).get("result") or []
                    if not isinstance(inventory, list):
                        raise RuntimeError("Cloudflare signer-secret cleanup inventory is malformed")
                    remaining = {
                        str(item.get("name"))
                        for item in inventory
                        if isinstance(item, dict)
                    }.intersection(SECRET_NAMES)
                    if remaining:
                        raise RuntimeError("Cloudflare still reports one or more TTL signer secret bindings after cleanup")
                    clean_version = _latest_worker_version(path, token)
                    clean_version_info = _worker_version_info(path, token, clean_version["id"])
                    _assert_no_worker_signer_bindings(clean_version_info)
                    if baseline_script_etag and clean_version_info["script_etag"] != baseline_script_etag:
                        raise RuntimeError("Cloudflare cleanup version code differs from the pre-provisioning Worker code")
                    _verify_worker_version_auto_deployed(path, token, clean_version["id"])
                    print("CLOUDFLARE_WORKER_SIGNER_CLEANUP_DEPLOYED: true", file=sys.stderr)
                except Exception:
                    print(
                        "WARNING: signer secrets were deleted from the Worker configuration, but a clean version could not be confirmed and deployed. Inspect Worker versions and deployments before retrying.",
                        file=sys.stderr,
                    )
            else:
                print(
                    "WARNING: one or more newly-created Worker secrets could not be deleted. Inspect Worker versions, deployments and secret inventory before retrying.",
                    file=sys.stderr,
                )
        if isinstance(exc, CloudflareWorkerSigningError):
            print(f"CLOUDFLARE_WORKER_SIGNING_DETAIL: {exc}", file=sys.stderr)
        print(f"CLOUDFLARE_SIGNING_KEY_PROVISIONING_FAILED: {type(exc).__name__}", file=sys.stderr)
        print("No TTL feature flags were enabled. Check the key registry and Worker secret bindings before retrying.", file=sys.stderr)
        return 1
    finally:
        if session is not None:
            session.close()
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
