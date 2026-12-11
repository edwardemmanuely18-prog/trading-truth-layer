"""V2-only non-claim PTL report identity and QR binding helpers.

A pending report identity is allocated before final PDF rendering, so the exact
RPT2 locator can be embedded before AIV2 hashes/signs the final bytes. The route
remains unresolved (404) until the independent PTL review publishes that same
identity. Claim and V1 report identities are deliberately out of scope.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .service import new_public_report_id
from .verification_urls import (
    build_public_report_verification_url,
    public_report_verification_path,
)


@dataclass(frozen=True, slots=True)
class PendingPublicReportVerificationIdentity:
    report_id: str
    verification_path: str
    verification_url: str
    verification_kind: str = "PUBLIC_REPORT_V2"
    status: str = "PENDING_PUBLICATION"

    def metadata(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "verification_path": self.verification_path,
            "status": self.status,
            "qr_role": "PUBLIC_REPORT_VERIFICATION_LOCATOR_V2",
        }


def create_pending_public_report_verification_identity(
    public_origin: str,
) -> PendingPublicReportVerificationIdentity:
    """Allocate one immutable RPT2 locator and its canonical public route."""
    report_id = new_public_report_id()
    path = public_report_verification_path(report_id)
    url = build_public_report_verification_url(public_origin, report_id)
    return PendingPublicReportVerificationIdentity(
        report_id=report_id,
        verification_path=path,
        verification_url=url,
    )


__all__ = [
    "PendingPublicReportVerificationIdentity",
    "create_pending_public_report_verification_identity",
]
