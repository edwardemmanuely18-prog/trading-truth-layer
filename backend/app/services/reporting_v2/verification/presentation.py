"""Purpose-specific copy and labels for report and claim verification QR codes."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

VerificationKind = Literal["REPORT_ARTIFACT", "TVS_CLAIM", "PUBLIC_REPORT_V2"]


@dataclass(frozen=True, slots=True)
class VerificationPresentation:
    title: str
    description: str
    image_alt: str
    reference_label: str
    link_label: str
    page_id: str
    page_note: str


_REPORT_ARTIFACT = VerificationPresentation(
    title="VERIFY REPORT AUTHENTICITY",
    description=(
        "Scan to open the authoritative verification record for this report artifact. "
        "Compare the registered SHA-256 digest with the downloaded PDF to check file integrity. "
        "The QR route does not independently verify the downloaded PDF bytes."
    ),
    image_alt="QR code opening the authoritative report-artifact verification record",
    reference_label="Artifact reference",
    link_label="Open report verification record",
    page_id="report-artifact-verification",
    page_note=(
        "This QR opens the authoritative verification record for this report artifact. "
        "It does not independently verify the downloaded PDF bytes. Compare the registered "
        "artifact SHA-256 digest with the downloaded file to check file integrity."
    ),
)

_PUBLIC_REPORT_V2 = VerificationPresentation(
    title="PUBLIC REPORT VERIFICATION V2",
    description=(
        "Scan to open the TTL Public Report Registry V2 summary for this exact report version. "
        "The locator resolves only after independent report publication approval and never grants document access."
    ),
    image_alt="QR code opening the TTL Public Report Registry V2 page for this exact report version",
    reference_label="RPT2 report reference",
    link_label="Open V2 public report verification",
    page_id="public-report-verification-v2",
    page_note=(
        "This QR opens the V2 public report summary for this exact report version. "
        "The report remains unavailable until its independent PTL disclosure and publication approvals are complete. "
        "The QR is a locator, not a cryptographic proof or document-access grant."
    ),
)

_TVS_CLAIM = VerificationPresentation(
    title="Canonical TVS verification",
    description=(
        "Scan to open the canonical TVS verification record for this exact claim version. "
        "This QR does not independently verify the PDF file bytes."
    ),
    image_alt="QR code opening the canonical TVS verification record for this exact claim version",
    reference_label="TVS certificate reference",
    link_label="Open canonical TVS verification record",
    page_id="canonical-tvs-verification",
    page_note=(
        "This QR opens the canonical TVS verification record for the exact claim version. "
        "It does not independently verify the downloaded PDF bytes. The PTL artifact register "
        "stores a separate SHA-256 digest for this exact immutable PDF version; compare that "
        "digest with the downloaded file to check file integrity."
    ),
)


def get_verification_presentation(kind: VerificationKind | str) -> VerificationPresentation:
    """Return the approved presentation for the explicitly declared verification scope."""
    if kind == "REPORT_ARTIFACT":
        return _REPORT_ARTIFACT
    if kind == "TVS_CLAIM":
        return _TVS_CLAIM
    if kind == "PUBLIC_REPORT_V2":
        return _PUBLIC_REPORT_V2
    raise ValueError("verification_kind must be REPORT_ARTIFACT, TVS_CLAIM or PUBLIC_REPORT_V2")
