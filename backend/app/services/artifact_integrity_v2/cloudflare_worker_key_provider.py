"""Ed25519 signing adapter for the authenticated Cloudflare Worker endpoint.

The backend sends only the exact bytes to sign and receives a detached
signature. Private key material remains in the Cloudflare Worker secret binding.
"""
from __future__ import annotations

import base64
import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request, urlopen

from .key_models import validate_key_id


class CloudflareWorkerSigningError(RuntimeError):
    """Remote Worker signing failed closed or returned malformed material."""


class CloudflareWorkerEd25519KeyProvider:
    def __init__(
        self,
        worker_url: str,
        service_token: str,
        *,
        timeout_seconds: float = 10.0,
        opener: Any = None,
    ) -> None:
        raw_url = str(worker_url or "").strip().rstrip("/")
        parsed = urlsplit(raw_url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Cloudflare Worker URL must be an absolute HTTPS URL without embedded credentials")
        if parsed.query or parsed.fragment:
            raise ValueError("Cloudflare Worker URL must not contain query parameters or fragments")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or not 1 <= timeout_seconds <= 30:
            raise ValueError("timeout_seconds must be between 1 and 30")
        token = str(service_token or "")
        if len(token) < 32 or len(token) > 512:
            raise ValueError("Cloudflare Worker service token must contain 32-512 characters")
        path = parsed.path.rstrip("/") + "/v1/sign"
        self._url = urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))
        self._token = token
        self._timeout = float(timeout_seconds)
        self._opener = opener or urlopen

    def sign(self, key_id: str, message: bytes) -> bytes:
        normalized = validate_key_id(key_id)
        if not isinstance(message, bytes) or not message or len(message) > 262144:
            raise ValueError("Ed25519 signing input must contain 1-262144 bytes")
        body = json.dumps({
            "key_id": normalized,
            "message_base64": base64.b64encode(message).decode("ascii"),
        }, separators=(",", ":")).encode("utf-8")
        request = Request(
            self._url,
            data=body,
            headers={
                "Authorization": "Bearer " + self._token,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "TTL-Artifact-Integrity/1.0",
                "Cache-Control": "no-store",
            },
            method="POST",
        )
        try:
            with self._opener(request, timeout=self._timeout) as response:
                status = int(getattr(response, "status", 200))
                if status != 200:
                    raise CloudflareWorkerSigningError(
                        f"Cloudflare Worker returned non-success HTTP status {status}; response_error=unavailable"
                    )
                raw = response.read(4096)
        except CloudflareWorkerSigningError:
            raise
        except HTTPError as exc:
            status = int(exc.code)
            raw_error = b""
            try:
                raw_error = exc.read(2048)
            except Exception:
                pass
            worker_error = ""
            try:
                error_payload = json.loads(raw_error.decode("utf-8"))
                candidate = error_payload.get("error") if isinstance(error_payload, dict) else None
                if (
                    isinstance(candidate, str)
                    and 1 <= len(candidate) <= 80
                    and candidate.isascii()
                    and all(ch.islower() or ch.isdigit() or ch == "_" for ch in candidate)
                ):
                    worker_error = candidate
            except Exception:
                pass
            ray = ""
            try:
                candidate_ray = exc.headers.get("cf-ray", "") if exc.headers else ""
                if (
                    isinstance(candidate_ray, str)
                    and 1 <= len(candidate_ray) <= 100
                    and candidate_ray.isascii()
                    and all(ch.isalnum() or ch == "-" for ch in candidate_ray)
                ):
                    ray = candidate_ray
            except Exception:
                pass
            detail = f"Cloudflare Worker returned HTTP {status}; worker_error={worker_error or 'unavailable'}"
            if ray:
                detail += f"; cf_ray={ray}"
            raise CloudflareWorkerSigningError(detail) from None
        except (URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", None)
            transport_error = type(reason).__name__ if reason is not None else type(exc).__name__
            if not transport_error.isascii() or not transport_error.isalnum():
                transport_error = "Unknown"
            raise CloudflareWorkerSigningError(
                f"Cloudflare Worker signing transport failed; transport_error={transport_error}"
            ) from None
        try:
            payload = json.loads(raw.decode("utf-8"))
            if payload.get("key_id") != normalized:
                raise ValueError("key_id mismatch")
            signature_text = payload.get("signature_base64")
            signature = base64.b64decode(signature_text, validate=True)
            if base64.b64encode(signature).decode("ascii") != signature_text or len(signature) != 64:
                raise ValueError("signature encoding or length invalid")
            return signature
        except Exception as exc:
            detail_type = type(exc).__name__
            if not detail_type.isascii() or not detail_type.isalnum():
                detail_type = "Unknown"
            raise CloudflareWorkerSigningError(
                f"Cloudflare Worker returned malformed signing material; parse_error={detail_type}"
            ) from None


__all__ = ["CloudflareWorkerEd25519KeyProvider", "CloudflareWorkerSigningError"]
