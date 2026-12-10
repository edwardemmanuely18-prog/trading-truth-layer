from types import SimpleNamespace
from datetime import date
from app.services.market_environment.context.relevance_resolver import RelevanceResolver
from app.services.market_environment.context.claim_scope_adapter import ClaimScopeAdapter

def test_trading_relevance_matrix_is_explicit():
    claim=SimpleNamespace(claim_type="TRADING",question="Trading performance",decision_context=None,asset_classes=("FX",),symbols=("EURUSD",))
    result=RelevanceResolver().resolve(claim)
    assert result["status"]=="RESOLVED"
    assert "VOLATILITY_RISK_APPETITE" in result["dimension_codes"]

def test_claim_scope_adapter_preserves_claim_window():
    scope=SimpleNamespace(period_start="2026-10-01",period_end="2026-10-31",asset_classes=("FX",),symbols=("EURUSD",),currencies=("USD",),jurisdictions=("US",),strategies=())
    ident=SimpleNamespace(workspace_id=1,claim_id=7,version_number=2)
    spec=SimpleNamespace(identity=ident,scope=scope,claim_type="TRADING",name="Trading",institutional_question="Q",decision_context=None)
    result=ClaimScopeAdapter().from_claim(SimpleNamespace(specification=spec))
    assert result.period_start==date(2026,10,1)
    assert result.period_end==date(2026,10,31)
    assert result.version_number==2


def test_trust_intelligence_receives_cross_pillar_context_dimensions():
    claim=SimpleNamespace(claim_type="TRUST_INTELLIGENCE",question="Institutional trust profile",decision_context="Cross-pillar allocation readiness",asset_classes=(),symbols=())
    result=RelevanceResolver().resolve(claim)
    assert result["status"]=="RESOLVED"
    assert len(result["dimension_codes"])==12


def test_fx_asset_scope_adds_market_dimensions_even_for_unmapped_claim_type():
    claim=SimpleNamespace(claim_type="IDENTITY",question="Identity review",decision_context=None,asset_classes=("FX",),symbols=("EURUSD",),currencies=("USD",),strategies=())
    result=RelevanceResolver().resolve(claim)
    assert result["status"]=="RESOLVED"
    assert "FX_CONDITIONS" in result["dimension_codes"]
    assert "MONETARY_POLICY" in result["dimension_codes"]
