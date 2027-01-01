"""Bounded JSON-lines request/response contract for isolated provider workers."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping


class WorkerProtocolError(ValueError):
    """A worker message is malformed, unsafe or outside the protocol bounds."""


SCHEMA_VERSION = 1
MAX_FRAME_BYTES = 256 * 1024
MAX_EVIDENCE_CATEGORIES = 32
MAX_CREDENTIAL_REFS = 16
MAX_PARAMETERS_BYTES = 64 * 1024
ALLOWED_OPERATIONS = frozenset({
    "discover", "health_check", "connect", "verify", "acquire", "disconnect",
})
ALLOWED_ENVIRONMENTS = frozenset({"demo", "live"})
_PROVIDER_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_SECRET_KEYS = frozenset({
    "password", "secret", "access_token", "refresh_token", "bearer_token",
    "authorization", "cookie", "private_key", "api_key", "apikey", "mfa_code", "otp_code", "totp_code",
})


def _reject_secret_fields(value: Any, *, location: str = "parameters") -> None:
    if isinstance(value, Mapping):
        for raw_key, child in value.items():
            # Compacting separators and case handles accessToken, APIKey,
            # MfaCode and similarly named nested secret fields consistently.
            key = re.sub(r"[^a-z0-9]", "", str(raw_key).casefold())
            secret_fragments = (
                "password", "passwd", "secret", "token", "apikey",
                "authorization", "cookie", "privatekey", "mfacode",
                "otpcode", "totpcode",
            )
            if key in {"mfa", "otp", "totp"} or any(part in key for part in secret_fragments):
                raise WorkerProtocolError(
                    f"Raw credential field is not permitted in worker {location}."
                )
            _reject_secret_fields(child, location=location)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _reject_secret_fields(child, location=location)


def _bounded_json_bytes(value: Mapping[str, Any], *, limit: int, label: str) -> bytes:
    try:
        encoded = json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise WorkerProtocolError(f"Worker {label} is not valid JSON.") from exc
    if len(encoded) > limit:
        raise WorkerProtocolError(f"Worker {label} exceeds its size limit.")
    return encoded


@dataclass(frozen=True, slots=True)
class WorkerRequest:
    request_id: str
    provider_id: str
    operation: str
    connection_ref: str
    environment: str
    credential_refs: tuple[str, ...] = ()
    account_ref: str | None = None
    evidence_categories: tuple[str, ...] = ()
    parameters: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        try:
            object.__setattr__(self, "request_id", str(uuid.UUID(self.request_id)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise WorkerProtocolError("Worker request_id must be a UUID.") from exc
        if not isinstance(self.provider_id, str) or not _PROVIDER_ID.fullmatch(self.provider_id):
            raise WorkerProtocolError("Worker provider_id is invalid.")
        if not isinstance(self.operation, str):
            raise WorkerProtocolError("Worker operation is invalid.")
        if not isinstance(self.environment, str):
            raise WorkerProtocolError("Worker environment is invalid.")
        if not isinstance(self.credential_refs, (tuple, list)):
            raise WorkerProtocolError("Worker credential_refs must be a sequence.")
        if not isinstance(self.evidence_categories, (tuple, list)):
            raise WorkerProtocolError("Worker evidence_categories must be a sequence.")
        if self.parameters is not None and not isinstance(self.parameters, Mapping):
            raise WorkerProtocolError("Worker parameters must be a JSON object.")
        if self.operation not in ALLOWED_OPERATIONS:
            raise WorkerProtocolError("Worker operation is not in the read-only allowlist.")
        if self.environment not in ALLOWED_ENVIRONMENTS:
            raise WorkerProtocolError("Worker environment must be demo or live.")
        if not isinstance(self.connection_ref, str) or not _REFERENCE.fullmatch(self.connection_ref):
            raise WorkerProtocolError("Worker connection_ref is invalid.")
        if self.account_ref is not None and (not isinstance(self.account_ref, str) or not _REFERENCE.fullmatch(self.account_ref)):
            raise WorkerProtocolError("Worker account_ref is invalid.")
        if len(self.credential_refs) > MAX_CREDENTIAL_REFS:
            raise WorkerProtocolError("Worker credential reference count exceeds its limit.")
        for reference in self.credential_refs:
            if not isinstance(reference, str) or not _REFERENCE.fullmatch(reference):
                raise WorkerProtocolError("Worker credential reference is invalid.")
        if len(self.evidence_categories) > MAX_EVIDENCE_CATEGORIES:
            raise WorkerProtocolError("Worker evidence category count exceeds its limit.")
        for category in self.evidence_categories:
            if not isinstance(category, str) or not _REFERENCE.fullmatch(category):
                raise WorkerProtocolError("Worker evidence category is invalid.")
        parameters = dict(self.parameters or {})
        _reject_secret_fields(parameters)
        _bounded_json_bytes(parameters, limit=MAX_PARAMETERS_BYTES, label="parameters")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "message_type": "worker.request",
            "request_id": self.request_id,
            "provider_id": self.provider_id,
            "operation": self.operation,
            "connection_ref": self.connection_ref,
            "environment": self.environment,
            "credential_refs": list(self.credential_refs),
            "account_ref": self.account_ref,
            "evidence_categories": list(self.evidence_categories),
            "parameters": dict(self.parameters or {}),
        }


@dataclass(frozen=True, slots=True)
class WorkerResponse:
    request_id: str
    provider_id: str
    operation: str
    outcome: str
    completed_at: str
    verified: bool = False
    evidence_refs: tuple[str, ...] = ()
    error_code: str | None = None
    result: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        try:
            object.__setattr__(self, "request_id", str(uuid.UUID(self.request_id)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise WorkerProtocolError("Worker response request_id must be a UUID.") from exc
        if not isinstance(self.provider_id, str) or not _PROVIDER_ID.fullmatch(self.provider_id):
            raise WorkerProtocolError("Worker response provider_id is invalid.")
        if not isinstance(self.operation, str):
            raise WorkerProtocolError("Worker response operation is invalid.")
        if not isinstance(self.outcome, str):
            raise WorkerProtocolError("Worker response outcome is invalid.")
        if not isinstance(self.evidence_refs, (tuple, list)):
            raise WorkerProtocolError("Worker response evidence_refs must be a sequence.")
        if self.result is not None and not isinstance(self.result, Mapping):
            raise WorkerProtocolError("Worker response result must be a JSON object.")
        if self.operation not in ALLOWED_OPERATIONS:
            raise WorkerProtocolError("Worker response operation is invalid.")
        if self.outcome not in {"succeeded", "failed", "unsupported", "authorization_required"}:
            raise WorkerProtocolError("Worker response outcome is invalid.")
        if not isinstance(self.completed_at, str) or not self.completed_at.strip() or len(self.completed_at) > 64:
            raise WorkerProtocolError("Worker response completed_at is invalid.")
        try:
            timestamp = datetime.fromisoformat(self.completed_at.replace("Z", "+00:00"))
            if timestamp.utcoffset() is None:
                raise ValueError("timezone offset required")
        except ValueError as exc:
            raise WorkerProtocolError("Worker response completed_at must be ISO 8601.") from exc
        if not isinstance(self.verified, bool):
            raise WorkerProtocolError("Worker response verified flag must be boolean.")
        if self.outcome != "succeeded" and self.verified:
            raise WorkerProtocolError("A failed or unsupported worker response cannot be verified.")
        if len(self.evidence_refs) > MAX_EVIDENCE_CATEGORIES:
            raise WorkerProtocolError("Worker response evidence reference count exceeds its limit.")
        for reference in self.evidence_refs:
            if not isinstance(reference, str) or not _REFERENCE.fullmatch(reference):
                raise WorkerProtocolError("Worker response evidence reference is invalid.")
        if self.error_code is not None and (not isinstance(self.error_code, str) or not _REFERENCE.fullmatch(self.error_code)):
            raise WorkerProtocolError("Worker response error_code is invalid.")
        result = dict(self.result or {})
        _reject_secret_fields(result, location="result")
        _bounded_json_bytes(result, limit=MAX_PARAMETERS_BYTES, label="result")

    @classmethod
    def successful(
        cls,
        request: WorkerRequest,
        *,
        verified: bool = False,
        evidence_refs: tuple[str, ...] = (),
        result: Mapping[str, Any] | None = None,
    ) -> "WorkerResponse":
        return cls(
            request_id=request.request_id,
            provider_id=request.provider_id,
            operation=request.operation,
            outcome="succeeded",
            completed_at=datetime.now(timezone.utc).isoformat(),
            verified=verified,
            evidence_refs=evidence_refs,
            result=result,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "message_type": "worker.response",
            "request_id": self.request_id,
            "provider_id": self.provider_id,
            "operation": self.operation,
            "outcome": self.outcome,
            "completed_at": self.completed_at,
            "verified": self.verified,
            "evidence_refs": list(self.evidence_refs),
            "error_code": self.error_code,
            "result": dict(self.result or {}),
        }


def encode_frame(message: Mapping[str, Any] | WorkerRequest | WorkerResponse) -> bytes:
    """Encode one bounded JSON-lines frame for a private worker pipe."""
    if isinstance(message, (WorkerRequest, WorkerResponse)):
        payload = message.to_dict()
    elif isinstance(message, Mapping):
        payload = dict(message)
    else:
        raise WorkerProtocolError("Worker frame must be a request or response object.")
    encoded = _bounded_json_bytes(payload, limit=MAX_FRAME_BYTES - 1, label="frame")
    return encoded + b"\n"


def decode_frame(frame: bytes) -> dict[str, Any]:
    """Decode exactly one JSON-lines frame; reject partial or multi-frame input."""
    if not isinstance(frame, bytes) or not frame or len(frame) > MAX_FRAME_BYTES:
        raise WorkerProtocolError("Worker frame is empty or exceeds its size limit.")
    if not frame.endswith(b"\n") or frame.count(b"\n") != 1:
        raise WorkerProtocolError("Worker frame must contain exactly one newline-terminated message.")
    try:
        value = json.loads(frame[:-1].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkerProtocolError("Worker frame is not valid UTF-8 JSON.") from exc
    if (not isinstance(value, dict) or isinstance(value.get("schema_version"), bool)\n            or value.get("schema_version") != SCHEMA_VERSION):
        raise WorkerProtocolError("Worker frame schema version or root type is invalid.")
    if value.get("message_type") not in {"worker.request", "worker.response"}:
        raise WorkerProtocolError("Worker frame message_type is unsupported.")
    _reject_secret_fields(value, location="frame")
    request_fields = {
        "schema_version", "message_type", "request_id", "provider_id", "operation",
        "connection_ref", "environment", "credential_refs", "account_ref",
        "evidence_categories", "parameters",
    }
    response_fields = {
        "schema_version", "message_type", "request_id", "provider_id", "operation",
        "outcome", "completed_at", "verified", "evidence_refs", "error_code", "result",
    }
    allowed_fields = request_fields if value["message_type"] == "worker.request" else response_fields
    unknown_fields = set(value) - allowed_fields
    if unknown_fields:
        raise WorkerProtocolError(
            f"Worker frame contains unsupported fields: {sorted(unknown_fields)}"
        )
    if value["message_type"] == "worker.request":
        credentials = value.get("credential_refs", [])
        categories = value.get("evidence_categories", [])
        parameters = value.get("parameters", {})
        if not isinstance(credentials, list) or not isinstance(categories, list) or not isinstance(parameters, dict):
            raise WorkerProtocolError("Worker request list/object fields have invalid types.")
        return WorkerRequest(
            request_id=value.get("request_id"),
            provider_id=value.get("provider_id"),
            operation=value.get("operation"),
            connection_ref=value.get("connection_ref"),
            environment=value.get("environment"),
            credential_refs=tuple(credentials),
            account_ref=value.get("account_ref"),
            evidence_categories=tuple(categories),
            parameters=parameters,
        ).to_dict()
    evidence_refs = value.get("evidence_refs", [])
    result = value.get("result", {})
    if not isinstance(evidence_refs, list) or not isinstance(result, dict):
        raise WorkerProtocolError("Worker response list/object fields have invalid types.")
    return WorkerResponse(
        request_id=value.get("request_id"),
        provider_id=value.get("provider_id"),
        operation=value.get("operation"),
        outcome=value.get("outcome"),
        completed_at=value.get("completed_at"),
        verified=value.get("verified", False),
        evidence_refs=tuple(evidence_refs),
        error_code=value.get("error_code"),
        result=result,
    ).to_dict()
