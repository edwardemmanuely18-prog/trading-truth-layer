from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.rate_limit import limiter
from app.services.public_trust_layer_v2.services.publication_governance_service import resolve_recipient_content

router = APIRouter(tags=["Public Trust Layer Recipient Access"])


@router.get("/public-trust-layer/recipient-content")
@limiter.limit("60/minute")
def get_ptl_recipient_content(
    request: Request,
    recipient_token: str | None = Header(default=None, alias="X-PTL-Recipient-Token"),
    recipient_reference: str | None = Header(default=None, alias="X-PTL-Recipient-Reference"),
    db: Session = Depends(get_db),
):
    """Return only the approved disclosure projection for a matching bearer grant and, for non-public audiences, opaque recipient registry reference."""
    if not recipient_token:
        raise HTTPException(status_code=404, detail={"code": "ptl_recipient_content_unavailable", "message": "The requested disclosure is unavailable."})
    try:
        content = resolve_recipient_content(db, recipient_token, recipient_reference)
    except Exception as exc:
        # Never include bearer material or database details in the response.
        raise HTTPException(status_code=503, detail={"code": "ptl_recipient_access_unavailable", "message": "Recipient access is temporarily unavailable."}) from exc
    if content is None:
        raise HTTPException(status_code=404, detail={"code": "ptl_recipient_content_unavailable", "message": "The requested disclosure is unavailable."})
    return JSONResponse(
        content=content,
        headers={
            "Cache-Control": "private, no-store, max-age=0",
            "Pragma": "no-cache",
            "X-Robots-Tag": "noindex, nofollow",
            "Referrer-Policy": "no-referrer",
            "Vary": "X-PTL-Recipient-Token, X-PTL-Recipient-Reference",
        },
    )
