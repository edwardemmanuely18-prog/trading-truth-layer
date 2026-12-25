"""Feedback Centre attachment policy, byte validation and malware scan contracts.

Attachment bytes are untrusted. They remain in a private quarantine object until
content sniffing, digest verification and the configured malware scanner succeed.
"""
from __future__ import annotations

import hashlib
import re
import socket
import struct
import unicodedata
from dataclasses import dataclass
from typing import Protocol


MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENTS_PER_ITEM = 5
MAX_ATTACHMENT_BYTES_PER_ITEM = 25 * 1024 * 1024
UPLOAD_INTENT_TTL_SECONDS = 15 * 60
UPLOAD_CHUNK_BYTES = 64 * 1024

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ALLOWED_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".log": "text/plain",
    ".csv": "text/csv",
}


class FeedbackAttachmentError(RuntimeError):
    """Base class for safe, customer-facing attachment errors."""


class FeedbackAttachmentUnavailable(FeedbackAttachmentError):
    """Storage, scanner or retention policy is not configured and accepted."""


class FeedbackAttachmentValidationError(ValueError):
    """An attachment violates the approved upload policy."""


class FeedbackAttachmentScanError(FeedbackAttachmentError):
    """The malware scanner is unavailable or returned an invalid response."""


class FeedbackAttachmentInfected(FeedbackAttachmentError):
    """The scanner identified malicious content."""


class FeedbackAttachmentStorageError(FeedbackAttachmentError):
    """Private object storage failed a required operation."""


@dataclass(frozen=True, slots=True)
class ValidatedAttachment:
    filename: str
    media_type: str
    byte_length: int
    sha256_hex: str


class AttachmentScanner(Protocol):
    def scan(self, content: bytes) -> None:
        """Return only when content is clean; raise for malware or scanner failure."""
        ...


def normalize_attachment_filename(value: str) -> str:
    if not isinstance(value, str):
        raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_FILENAME_INVALID")
    name = unicodedata.normalize("NFC", value).strip()
    try:
        encoded_length = len(name.encode("utf-8", errors="strict"))
    except UnicodeEncodeError:
        raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_FILENAME_INVALID") from None
    if (
        not name
        or name in {".", ".."}
        or encoded_length > 255
        or "/" in name
        or "\\" in name
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in name)
        or "\x00" in name
    ):
        raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_FILENAME_INVALID")
    return name


def validate_attachment_intent(
    *,
    filename: str,
    media_type: str,
    byte_length: int,
    sha256_hex: str,
) -> ValidatedAttachment:
    safe_name = normalize_attachment_filename(filename)
    if isinstance(byte_length, bool) or not isinstance(byte_length, int):
        raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_SIZE_INVALID")
    if not 1 <= byte_length <= MAX_ATTACHMENT_BYTES:
        raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_SIZE_LIMIT_EXCEEDED")
    normalized_type = str(media_type or "").split(";", 1)[0].strip().lower()
    extension = "." + safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
    expected_type = _ALLOWED_TYPES.get(extension)
    if expected_type is None or normalized_type != expected_type:
        raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_TYPE_NOT_ALLOWED")
    digest = str(sha256_hex or "").strip().lower()
    if not _SHA256_RE.fullmatch(digest):
        raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_DIGEST_INVALID")
    return ValidatedAttachment(
        filename=safe_name,
        media_type=normalized_type,
        byte_length=byte_length,
        sha256_hex=digest,
    )


def validate_uploaded_attachment(intent: ValidatedAttachment, content: bytes) -> None:
    if not isinstance(content, bytes) or len(content) != intent.byte_length:
        raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_SIZE_MISMATCH")
    digest = hashlib.sha256(content).hexdigest()
    if digest != intent.sha256_hex:
        raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_DIGEST_MISMATCH")

    name = intent.filename.lower()
    if intent.media_type == "application/pdf":
        if not content.startswith(b"%PDF-"):
            raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_CONTENT_TYPE_MISMATCH")
        return
    if intent.media_type == "image/png":
        if not content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_CONTENT_TYPE_MISMATCH")
        return
    if intent.media_type == "image/jpeg":
        if not content.startswith(b"\xff\xd8\xff"):
            raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_CONTENT_TYPE_MISMATCH")
        return
    if intent.media_type == "image/webp":
        if len(content) < 12 or content[:4] != b"RIFF" or content[8:12] != b"WEBP":
            raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_CONTENT_TYPE_MISMATCH")
        return

    if intent.media_type in {"text/plain", "text/csv"}:
        try:
            text = content.decode("utf-8-sig", errors="strict")
        except UnicodeDecodeError:
            raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_CONTENT_TYPE_MISMATCH") from None
        if "\x00" in text or any(
            ord(ch) < 32 and ch not in "\t\n\r\f" for ch in text
        ):
            raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_CONTENT_TYPE_MISMATCH")
        if name.endswith(".csv") and intent.media_type != "text/csv":
            raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_CONTENT_TYPE_MISMATCH")
        if name.endswith((".txt", ".log")) and intent.media_type != "text/plain":
            raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_CONTENT_TYPE_MISMATCH")
        return

    raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_TYPE_NOT_ALLOWED")


class ClamAVNetworkScanner:
    """Small ClamAV INSTREAM client; no content or scanner response is logged."""

    def __init__(self, host: str, port: int = 3310, timeout_seconds: float = 15.0) -> None:
        self.host = str(host or "").strip()
        self.port = int(port)
        self.timeout_seconds = float(timeout_seconds)
        if not self.host or not 1 <= self.port <= 65535 or not 1 <= self.timeout_seconds <= 60:
            raise ValueError("ClamAV scanner configuration is invalid")

    def health_check(self) -> None:
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout_seconds) as stream:
                stream.settimeout(self.timeout_seconds)
                stream.sendall(b"zPING\x00")
                response = stream.recv(64).strip(b"\x00\r\n ")
        except (OSError, TimeoutError, socket.timeout):
            raise FeedbackAttachmentScanError("FEEDBACK_ATTACHMENT_SCANNER_UNAVAILABLE") from None
        if response != b"PONG":
            raise FeedbackAttachmentScanError("FEEDBACK_ATTACHMENT_SCANNER_FAILED")

    def scan(self, content: bytes) -> None:
        if not isinstance(content, bytes) or not content:
            raise FeedbackAttachmentValidationError("FEEDBACK_ATTACHMENT_EMPTY")
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout_seconds) as stream:
                stream.settimeout(self.timeout_seconds)
                stream.sendall(b"zINSTREAM\x00")
                for offset in range(0, len(content), UPLOAD_CHUNK_BYTES):
                    chunk = content[offset:offset + UPLOAD_CHUNK_BYTES]
                    stream.sendall(struct.pack("!I", len(chunk)))
                    stream.sendall(chunk)
                stream.sendall(struct.pack("!I", 0))
                response = bytearray()
                while len(response) <= 4096:
                    part = stream.recv(512)
                    if not part:
                        break
                    response.extend(part)
                    if b"\x00" in part or b"\n" in part:
                        break
        except (OSError, TimeoutError, socket.timeout):
            raise FeedbackAttachmentScanError("FEEDBACK_ATTACHMENT_SCANNER_UNAVAILABLE") from None

        verdict = bytes(response).split(b"\x00", 1)[0].strip()
        if not verdict:
            verdict = bytes(response).strip()
        if verdict.endswith(b" OK"):
            return
        if b" FOUND" in verdict:
            raise FeedbackAttachmentInfected("FEEDBACK_ATTACHMENT_MALWARE_DETECTED")
        raise FeedbackAttachmentScanError("FEEDBACK_ATTACHMENT_SCANNER_FAILED")
