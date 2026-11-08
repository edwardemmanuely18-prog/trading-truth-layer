import hashlib, json
from uuid import uuid4
from sqlalchemy import select, func
from app.models.ucs_claim import UCSClaim
from app.services.market_environment.models import MarketEnvironmentClaimContextSnapshot
from app.services.market_environment.context.claim_scope_adapter import ClaimScopeAdapter
from app.services.market_environment.context.relevance_resolver import RelevanceResolver
from app.services.market_environment.context.context_resolver import ClaimMarketContextResolver

class ClaimContextSnapshotService:
    def __init__(self,db):
        self.db=db; self.scope_adapter=ClaimScopeAdapter(); self.relevance=RelevanceResolver(); self.resolver=ClaimMarketContextResolver(db)
    def materialize(self, claim):
        ctx=self.scope_adapter.from_claim(claim)
        # Serialize version allocation for this canonical claim version using its existing row as the lock target.
        self.db.execute(select(UCSClaim.id).where(UCSClaim.id==ctx.claim_id,UCSClaim.workspace_id==ctx.workspace_id,UCSClaim.version_number==ctx.version_number).with_for_update()).scalar_one()
        scope_code, scope_descriptor = ctx.market_scope_identity
        relevance=self.relevance.resolve(ctx); resolved=self.resolver.resolve(ctx,relevance)
        latest=self.db.execute(select(func.max(MarketEnvironmentClaimContextSnapshot.snapshot_version)).where(
            MarketEnvironmentClaimContextSnapshot.workspace_id==ctx.workspace_id,
            MarketEnvironmentClaimContextSnapshot.claim_id==ctx.claim_id,
            MarketEnvironmentClaimContextSnapshot.version_number==ctx.version_number)).scalar_one() or 0
        payload={"claim":{"workspace_id":ctx.workspace_id,"claim_id":ctx.claim_id,"version_number":ctx.version_number,
            "claim_type":ctx.claim_type,"claim_name":ctx.claim_name,"question":ctx.question,
            "period_start":ctx.period_start.isoformat() if ctx.period_start else None,
            "period_end":ctx.period_end.isoformat() if ctx.period_end else None,
            "asset_classes":list(ctx.asset_classes),"symbols":list(ctx.symbols),"currencies":list(ctx.currencies),
            "jurisdictions":list(ctx.jurisdictions),"strategies":list(ctx.strategies),
            "market_scope_code":scope_code,"market_scope":scope_descriptor},
            "relevance":relevance,"market_context":resolved,"universal_market_score":None,"causal_attribution":None}
        digest=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":"),default=str).encode()).hexdigest()
        row=MarketEnvironmentClaimContextSnapshot(id=str(uuid4()),workspace_id=ctx.workspace_id,claim_id=ctx.claim_id,
            version_number=ctx.version_number,snapshot_version=latest+1,scope_period_start=ctx.period_start,scope_period_end=ctx.period_end,
            market_scope_code=scope_code,context_status=resolved["status"],relevance_basis=relevance,
            dimension_codes=relevance["dimension_codes"],observation_references=resolved["observations"],
            environment_state_references=resolved["states"],context_payload=payload,snapshot_hash=digest)
        self.db.add(row); self.db.commit(); self.db.refresh(row); return row
