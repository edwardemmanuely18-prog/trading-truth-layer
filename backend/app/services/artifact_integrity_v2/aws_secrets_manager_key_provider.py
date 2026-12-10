"""AWS Secrets Manager adapter for encrypted TTL Ed25519 signing keys."""
from __future__ import annotations

import base64
import re
import threading
import time
from typing import Any

from .key_models import validate_key_id
from .key_provider import EncryptedPemEd25519KeyProvider


class AwsSecretsManagerEd25519KeyProvider:
    """Resolve encrypted PKCS#8 PEM and passphrase from separate AWS secrets.

    Secret names are deterministic and key-scoped:
      <prefix>/<key_id>/encrypted-private-key-pem
      <prefix>/<key_id>/passphrase

    Secrets are read from AWSCURRENT and cached only in process memory for a
    short bounded interval. No secret values are logged or persisted locally.
    AWS credentials are obtained through boto3's normal credential chain.
    """

    def __init__(
        self,
        secretsmanager_client: Any,
        *,
        secret_prefix: str,
        cache_ttl_seconds: int = 60,
    ) -> None:
        if secretsmanager_client is None:
            raise ValueError("an initialized Secrets Manager client is required")
        prefix = str(secret_prefix or "").strip().strip("/")
        if not prefix or len(prefix) > 250 or any(part in {"", ".", ".."} for part in prefix.split("/")):
            raise ValueError("secret_prefix must be a safe non-empty Secrets Manager path prefix")
        if re.fullmatch(r"[A-Za-z0-9_+/-]{1,250}", prefix) is None:
            raise ValueError("secret_prefix contains unsupported Secrets Manager name characters")
        if isinstance(cache_ttl_seconds, bool) or not isinstance(cache_ttl_seconds, int) or not 1 <= cache_ttl_seconds <= 600:
            raise ValueError("cache_ttl_seconds must be an integer from 1 through 600")

        self._client = secretsmanager_client
        self._prefix = prefix
        self._cache_ttl = cache_ttl_seconds
        self._lock = threading.RLock()
        self._cache: dict[str, tuple[float, bytes]] = {}
        self._delegate = EncryptedPemEd25519KeyProvider(
            encrypted_pem_resolver=lambda key_id: self._resolve(key_id, "encrypted-private-key-pem"),
            passphrase_resolver=lambda key_id: self._resolve(key_id, "passphrase"),
        )

    def _secret_name(self, key_id: str, kind: str) -> str:
        normalized = validate_key_id(key_id)
        # TTL key IDs allow ':' while AWS secret names do not. Encode the ID
        # into an unambiguous Secrets Manager-safe path segment.
        encoded_id = base64.urlsafe_b64encode(normalized.encode("utf-8")).decode("ascii").rstrip("=")
        return f"{self._prefix}/{encoded_id}/{kind}"

    def _resolve(self, key_id: str, kind: str) -> bytes:
        secret_id = self._secret_name(key_id, kind)
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(secret_id)
            if cached is not None and cached[0] > now:
                return cached[1]

        try:
            response = self._client.get_secret_value(SecretId=secret_id, VersionStage="AWSCURRENT")
            if isinstance(response.get("SecretString"), str):
                value = response["SecretString"].encode("utf-8")
            elif isinstance(response.get("SecretBinary"), bytes):
                value = response["SecretBinary"]
            else:
                raise ValueError("secret value is empty or unsupported")
            if not value:
                raise ValueError("secret value is empty")
        except Exception:
            # Do not propagate SDK exception text; it may contain resource names
            # or account details that should not reach application responses.
            raise RuntimeError("AWS Secrets Manager could not resolve a required signing secret") from None

        with self._lock:
            self._cache[secret_id] = (time.monotonic() + self._cache_ttl, value)
        return value

    def sign(self, key_id: str, message: bytes) -> bytes:
        return self._delegate.sign(validate_key_id(key_id), message)

    def clear_cache(self) -> None:
        """Drop cached encrypted key material and passphrases after rotation."""
        with self._lock:
            self._cache.clear()


__all__ = ["AwsSecretsManagerEd25519KeyProvider"]
