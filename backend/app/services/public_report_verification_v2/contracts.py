from __future__ import annotations

import re
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


_REPORT_ID_RE = re.compile(r"^RPT2-([0-9a-f]{32})$")
_PUBLIC_SUMMARY_RESTRICTION_PATTERNS = (
    r"\\binternal[\\s-]+preview\\b",
    r"\\bdocument\\s+access\\s+is\\s+not\\s+authorized\\b",
    r"\\bconfidential\\s+source\\s+documents?\\b",
    r"\\binternal\\s+assessments?\\b",
    r"\\baccess\\s+to\\s+those\\s+materials\\s+remains\\s+separately\\s+governed\\b",
    r"\\bpublication\\s+of\\s+this\\s+summary\\s+does\\s+not\\s+authorize\\s+access\\b",
    r"\\boriginal\\s+report\\s+document\\s+is\\s+not\\s+made\\s+available\\b",
    r"\\boriginal\\s+report\\s+pdf\\s+(?:is|are)\\s+excluded\\b",
    r"\\bnot\\s+permission\\s+to\\s+download\\b",
    r"\\bsource\\s+pdf\\s+remains\\s+private\\b",
    r"\\bseparate\\s+recipient[- ]file[- ]access\\s+grant\\b",
)


class PublicReportSummaryDisclosureError(ValueError):
    """The proposed public summary contains internal workflow/access-control language."""


def validate_public_report_summary(value: str) -> str:
    """Reject internal preview and document-access boilerplate in public summaries.

    This does not redact or rewrite content. It fails publication review so the
    submitter can prepare a clean summary that is then independently approved.
    """
    summary = str(value or "").strip()
    normalized = " ".join(summary.casefold().split())
    if any(re.search(pattern, normalized) for pattern in _PUBLIC_SUMMARY_RESTRICTION_PATTERNS):
        raise PublicReportSummaryDisclosureError(
            "The proposed public summary contains internal workflow or document-access restriction language. "
            "Remove those operational statements before submitting the summary for disclosure review."
        )
    return summary


class PublicReportVerificationContractError(ValueError):
    """Raised when a V2 public report identity is malformed."""


def validate_public_report_id(value: str) -> str:
    normalized = str(value or "").strip()
    match = _REPORT_ID_RE.fullmatch(normalized)
    if match is None:
        raise PublicReportVerificationContractError("report_id must use the canonical RPT2 UUIDv4 format")
    try:
        parsed = UUID(hex=match.group(1))
    except (TypeError, ValueError, AttributeError) as exc:
        raise PublicReportVerificationContractError("report_id must contain a valid UUIDv4 token") from exc
    if parsed.version != 4 or parsed.hex != match.group(1):
        raise PublicReportVerificationContractError("report_id must contain a canonical UUIDv4 token")
    return normalized


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PublicReportSummary(_StrictModel):
    report_id: str
    report_series_id: str
    report_type: str = Field(min_length=2, max_length=64)
    report_title: str = Field(min_length=1, max_length=240)
    report_version: int = Field(ge=1)
    public_summary: str = Field(min_length=1, max_length=4000)
    disclosure_mode: str
    generated_at: datetime
    published_at: datetime

    @field_validator("report_id")
    @classmethod
    def _validate_report_id(cls, value: str) -> str:
        return validate_public_report_id(value)

    @field_validator("report_type")
    @classmethod
    def _normalize_report_type(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}", normalized):
            raise ValueError("report_type must be a bounded uppercase domain identifier")
        return normalized

    @field_validator("report_series_id")
    @classmethod
    def _validate_series_id(cls, value: str) -> str:
        parsed = UUID(str(value))
        if parsed.version != 4:
            raise ValueError("report_series_id must be a UUIDv4")
        return str(parsed)

    @field_validator("generated_at", "published_at")
    @classmethod
    def _require_aware_datetimes(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("public report timestamps must be timezone-aware")
        return value

    @field_validator("disclosure_mode")
    @classmethod
    def _validate_disclosure_mode(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in {"SUMMARY_ONLY", "REDACTED_SUMMARY"}:
            raise ValueError("disclosure_mode is not a supported public disclosure level")
        return normalized


class PublicReportPublication(_StrictModel):
    status: str = "PUBLISHED"
    disclosure_mode: str

    @field_validator("status")
    @classmethod
    def _published_only(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized != "PUBLISHED":
            raise ValueError("only published report projections can be returned")
        return normalized


class PublicReportArtifactProof(_StrictModel):
    verification_status: str
    signature_valid: bool | None
    signing_key_trusted_at_issuance: bool | None
    signature_algorithm: str | None
    manifest_sha256: str | None
    content_sha256: str | None
    byte_length: int | None
    media_type: str | None
    artifact_role: str | None
    artifact_status: str

    @field_validator("verification_status")
    @classmethod
    def _validate_verification_status(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in {"VERIFIED", "NOT_VERIFIED"}:
            raise ValueError("verification_status is invalid")
        return normalized

    @field_validator("signature_algorithm")
    @classmethod
    def _validate_signature_algorithm(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        if normalized != "ED25519":
            raise ValueError("unsupported signature algorithm")
        return normalized

    @field_validator("manifest_sha256", "content_sha256")
    @classmethod
    def _validate_hash(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", normalized):
            raise ValueError("fingerprints must be SHA-256 hex digests")
        return normalized

    @field_validator("artifact_status")
    @classmethod
    def _validate_artifact_status(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in {"NOT_REVOKED", "REVOKED", "UNRESOLVED"}:
            raise ValueError("artifact_status is invalid")
        return normalized


class PublicReportVerificationResponse(_StrictModel):
    report: PublicReportSummary
    publication: PublicReportPublication
    artifact_integrity: PublicReportArtifactProof
