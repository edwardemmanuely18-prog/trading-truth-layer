from app.services.market_environment.state.regime_engine import RegimeEngine

def test_regime_is_not_inferred_without_approved_methodology():
    result=RegimeEngine().evaluate({"dimensions":[]})
    assert result["status"]=="NOT_CONFIGURED"
    assert result["regime"] is None
