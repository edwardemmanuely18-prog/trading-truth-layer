from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.api.deps import require_platform_owner
from app.models.claim_schema import ClaimSchema
from app.services.claim_governance_service import can_access_verify_route
from app.api.routes.claim_schemas import (
    resolve_schema_trade_scope,
    resolve_claim_integrity_status,
)

from app.services.claim_integrity_engine import (
    coerce_trade_opened_at,
)

from app.services.claim_service import (
    compute_claim_hash,
)

from app.services.claim_integrity_engine import (
    compute_trade_set_hash,
)

from app.services.verification.verification_service import (
    get_claim_verification_certificate,
)

from app.models.trade import Trade
import json

router = APIRouter(prefix="/verify", tags=["verify"])

VERIFY_PAYLOAD_VERSION = "phase7.v1"
VERIFY_ISSUER = "Trading Truth Layer"
VERIFY_NETWORK = "trading-truth-layer"
VERIFY_ENDPOINT_KIND = "canonical_verification_route"


def _require_public_verification_access(claim: ClaimSchema) -> ClaimSchema:
    """Expose only finalized public or unlisted claims through public verification.

    Return the same 404 for absent and non-public claims to avoid exposing
    whether a draft/private claim exists through the public verification API.
    """
    if not can_access_verify_route(claim):
        raise HTTPException(status_code=404, detail="Claim not found")
    return claim


def resolve_verification_exposure(claim: ClaimSchema) -> str:
    visibility = str(getattr(claim, "visibility", "") or "").strip().lower()
    status = str(getattr(claim, "status", "") or "").strip().lower()

    if visibility == "public":
        return "public"
    if visibility == "unlisted":
        return "unlisted"
    if status in {"locked", "published", "verified"}:
        return "external_distribution"
    return "internal_only"


def resolve_locked_verification_trades(claim: ClaimSchema, db: Session):
    locked_trade_ids = json.loads(getattr(claim, "locked_trade_ids_json", "[]") or "[]")

    if locked_trade_ids:
        trades = (
            db.query(Trade)
            .filter(
                Trade.id.in_(locked_trade_ids),
                Trade.workspace_id == claim.workspace_id,
            )
            .all()
        )
        trades = sorted(
            trades,
            key=lambda t: (
                coerce_trade_opened_at(getattr(t, "opened_at", None)) or datetime.min,
                t.id,
            ),
        )
        return trades

    scope = resolve_schema_trade_scope(claim, db)
    return sorted(
        scope["included"],
        key=lambda t: (
            coerce_trade_opened_at(getattr(t, "opened_at", None)) or datetime.min,
            t.id,
        ),
    )


def build_verify_payload(claim: ClaimSchema, db: Session):
    computed_hash = compute_claim_hash(claim)
    live_scope = resolve_schema_trade_scope(claim, db)
    verification_trades = resolve_locked_verification_trades(claim, db)

    stored_trade_set_hash = claim.locked_trade_set_hash
    recomputed_trade_set_hash = compute_trade_set_hash(verification_trades) if verification_trades else None
    exposure_level = resolve_verification_exposure(claim)

    if str(claim.status or "").lower() != "locked":
        integrity = "unlocked"
    elif not stored_trade_set_hash:
        integrity = "compromised"
    elif stored_trade_set_hash == recomputed_trade_set_hash:
        integrity = "valid"
    else:
        integrity = "compromised"

    verify_path = f"/verify/{computed_hash}"
    public_view_path = f"/claim/{claim.id}/public"

    integrity_valid = bool(
        integrity == "valid"
        or (
            stored_trade_set_hash
            and recomputed_trade_set_hash
            and stored_trade_set_hash == recomputed_trade_set_hash
        )
    )

    certificate = get_claim_verification_certificate(
        db=db,
        claim=claim,
    )

    summary = certificate.summary

    identity = certificate.identity

    issuer_certificate = certificate.issuer

    components = certificate.component_scores

    provenance = certificate.provenance

    return {
        "claim_id": claim.id,
        "workspace_id": claim.workspace_id,
        "name": claim.name,
        "status": claim.status,
        "visibility": claim.visibility,
        "claim_hash": computed_hash,
        "stored_trade_set_hash": stored_trade_set_hash,
        "recomputed_trade_set_hash": recomputed_trade_set_hash,
        "integrity": integrity,
        "version_number": claim.version_number,
        "root_claim_id": claim.root_claim_id,
        "parent_claim_id": claim.parent_claim_id,
        "published_at": claim.published_at,
        "verified_at": claim.verified_at,
        "locked_at": claim.locked_at,
        "period_start": claim.period_start,
        "period_end": claim.period_end,
        "public_view_path": public_view_path,
        "verify_path": verify_path,

        "payload_version": VERIFY_PAYLOAD_VERSION,
        "issuer": {

            "name": VERIFY_ISSUER,

            "network": VERIFY_NETWORK,

            "endpoint_kind": VERIFY_ENDPOINT_KIND,

            "workspace_name":
                issuer_certificate.workspace_name,

            "issuer_status":
                issuer_certificate.issuer_status,

            "verified_claims":
                issuer_certificate.verified_claims,

            "verified_trades":
                issuer_certificate.verified_trades,

        },
        "verification": {

            "score":
                summary.verification_score,

            "band":
                summary.verification_band,

            "tier":
                summary.verification_tier,

            "status":
                summary.verification_status,

            "certificate_id":
                identity.certificate_id,

            "certificate_hash":
                identity.certificate_hash,

            "certificate_version":
                identity.certificate_version,

            "tvs_version":
                identity.tvs_version,

        },
        "network_identity": {
            "claim_hash": computed_hash,
            "claim_id": claim.id,
            "workspace_id": claim.workspace_id,
            "verify_path": verify_path,
            "public_view_path": public_view_path,
            "exposure_level": exposure_level,
        },
        "verification_record": {
            "name": claim.name,
            "status": claim.status,
            "visibility": claim.visibility,
            "version_number": claim.version_number,
            "root_claim_id": claim.root_claim_id,
            "parent_claim_id": claim.parent_claim_id,
        },
        "scope": {
            "period_start": claim.period_start,
            "period_end": claim.period_end,
            "included_trade_count": len(live_scope["included"]),
            "excluded_trade_count": len(live_scope["excluded"]),
            "included_member_ids": sorted(
                list(
                    {
                        trade.member_id
                        for trade in live_scope["included"]
                        if getattr(trade, "member_id", None) is not None
                    }
                )
            ),
            "included_symbols": sorted(
                list(
                    {
                        str(trade.symbol)
                        for trade in live_scope["included"]
                        if getattr(trade, "symbol", None)
                    }
                )
            ),
        },
        "integrity_record": {
            "status": integrity,
            "is_valid": integrity_valid,
            "stored_trade_set_hash": stored_trade_set_hash,
            "recomputed_trade_set_hash": recomputed_trade_set_hash,
        },
        "component_scores": {

            "evidence":
                components.evidence.score,

            "integrity":
                components.integrity.score,

            "governance":
                components.governance.score,

            "transparency":
                components.transparency.score,

            "stability":
                components.stability.score,

            "network":
                components.network.score,

            "reviews":
                components.reviews.score,

            "disputes":
                components.disputes.score,

        },
        "tier_composition": {

            "primary_tier":
                provenance.primary_tier,

            "primary_source":
                provenance.primary_source,

            "composition":
                provenance.tier_composition,

        },
        "lifecycle": {
            "verified_at": claim.verified_at,
            "published_at": claim.published_at,
            "locked_at": claim.locked_at,
        },
        "proof_summary": {
            "claim_hash": computed_hash,
            "trade_set_hash": stored_trade_set_hash,
            "integrity_status": integrity,
            "integrity_valid": integrity_valid,
            "canonical": True,
            "portable": True,
            "api_addressable": True,
        },
        "verification_links": {

            "verify":
                f"https://tradingtruthlayer.com/verify/{computed_hash}",

            "public":
                f"https://tradingtruthlayer.com/claim/{claim.id}/public",

            "certificate":
                f"https://tradingtruthlayer.com/verify/{computed_hash}",

        },
        "qr": {

            "type":
                "verification",

            "url":
                f"https://tradingtruthlayer.com/verify/{computed_hash}",

        },
        "portable_capabilities": {
            "canonical": True,
            "portable": True,
            "api_addressable": True,
        },
    }


@router.get("/debug/all")
def debug_all_claim_hashes(
    owner=Depends(require_platform_owner),
    db: Session = Depends(get_db),
):
    claims = db.query(ClaimSchema).order_by(ClaimSchema.id.desc()).all()

    items = []
    for claim in claims:
        payload = build_verify_payload(claim, db)
        items.append(
            {
                "id": payload["claim_id"],
                "name": payload["name"],
                "status": payload["status"],
                "workspace_id": payload["workspace_id"],
                "computed_hash": payload["claim_hash"],
                "verify_path": payload["verify_path"],
                "public_view_path": payload["public_view_path"],
                "payload_version": payload["payload_version"],
                "exposure_level": payload["network_identity"]["exposure_level"],
            }
        )

    return {
        "count": len(items),
        "payload_version": VERIFY_PAYLOAD_VERSION,
        "claims": items,
    }


@router.get("/by-id/{claim_id}")
def verify_claim_by_id(claim_id: int, db: Session = Depends(get_db)):
    claim = db.query(ClaimSchema).filter(ClaimSchema.id == claim_id).first()

    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")

    _require_public_verification_access(claim)
    return build_verify_payload(claim, db)


@router.get("/{claim_hash}")
def verify_claim(claim_hash: str, db: Session = Depends(get_db)):
    claim_hash = str(claim_hash or "").strip()
    if not claim_hash:
        raise HTTPException(status_code=404, detail="Claim not found")

    claim = (
        db.query(ClaimSchema)
        .filter(ClaimSchema.claim_hash == claim_hash)
        .first()
    )

    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")

    _require_public_verification_access(claim)
    return build_verify_payload(claim, db)
