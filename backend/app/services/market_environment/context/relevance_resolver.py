"""Versioned, conservative selection of market dimensions for claim context.

This resolver selects contextual observations for review. It does not assert
that market conditions caused, validated, or invalidated a claim.
"""
from __future__ import annotations
from typing import Any

ALL_DIMENSIONS = (
    "MONETARY_POLICY", "SOVEREIGN_RATES", "REAL_RATES_INFLATION_EXPECTATIONS",
    "INFLATION_PRICE_PRESSURE", "GROWTH_ACTIVITY", "LABOR_MARKET",
    "CREDIT_FINANCIAL_CONDITIONS", "FUNDING_MARKET_LIQUIDITY",
    "VOLATILITY_RISK_APPETITE", "FX_CONDITIONS", "COMMODITIES_SUPPLY",
    "SYSTEMIC_CROSS_MARKET_STRESS",
)

# Claim-type defaults are a starting retrieval policy, not a materiality rule.
CLAIM_DIMENSIONS = {
    "IDENTITY": ("MONETARY_POLICY", "SOVEREIGN_RATES", "FX_CONDITIONS"),
    "INFRASTRUCTURE": ("GROWTH_ACTIVITY", "FUNDING_MARKET_LIQUIDITY", "COMMODITIES_SUPPLY", "SYSTEMIC_CROSS_MARKET_STRESS"),
    "FINANCIAL": ("MONETARY_POLICY", "SOVEREIGN_RATES", "REAL_RATES_INFLATION_EXPECTATIONS", "INFLATION_PRICE_PRESSURE", "GROWTH_ACTIVITY", "CREDIT_FINANCIAL_CONDITIONS", "FUNDING_MARKET_LIQUIDITY", "FX_CONDITIONS", "SYSTEMIC_CROSS_MARKET_STRESS"),
    "TRADING": ALL_DIMENSIONS,
    "RISK": ("MONETARY_POLICY", "SOVEREIGN_RATES", "CREDIT_FINANCIAL_CONDITIONS", "FUNDING_MARKET_LIQUIDITY", "VOLATILITY_RISK_APPETITE", "SYSTEMIC_CROSS_MARKET_STRESS"),
    "GOVERNANCE": ("MONETARY_POLICY", "SOVEREIGN_RATES", "CREDIT_FINANCIAL_CONDITIONS", "FUNDING_MARKET_LIQUIDITY", "SYSTEMIC_CROSS_MARKET_STRESS"),
    "DUE_DILIGENCE": ALL_DIMENSIONS,
    "TRANSPARENCY": ("MONETARY_POLICY", "SOVEREIGN_RATES", "INFLATION_PRICE_PRESSURE", "GROWTH_ACTIVITY", "CREDIT_FINANCIAL_CONDITIONS", "FUNDING_MARKET_LIQUIDITY", "FX_CONDITIONS", "COMMODITIES_SUPPLY", "SYSTEMIC_CROSS_MARKET_STRESS"),
    "INTEGRITY": ("VOLATILITY_RISK_APPETITE", "FUNDING_MARKET_LIQUIDITY", "SYSTEMIC_CROSS_MARKET_STRESS"),
    "COMPLIANCE": ("MONETARY_POLICY", "INFLATION_PRICE_PRESSURE", "LABOR_MARKET", "CREDIT_FINANCIAL_CONDITIONS", "SYSTEMIC_CROSS_MARKET_STRESS"),
    "REPUTATION": ("GROWTH_ACTIVITY", "LABOR_MARKET", "INFLATION_PRICE_PRESSURE", "FX_CONDITIONS", "COMMODITIES_SUPPLY", "SYSTEMIC_CROSS_MARKET_STRESS"),
    "TRUST_INTELLIGENCE": ALL_DIMENSIONS,
}

ASSET_CLASS_DIMENSIONS = {
    "FX": ("FX_CONDITIONS", "MONETARY_POLICY", "SOVEREIGN_RATES"),
    "FOREX": ("FX_CONDITIONS", "MONETARY_POLICY", "SOVEREIGN_RATES"),
    "CURRENCY": ("FX_CONDITIONS", "MONETARY_POLICY", "SOVEREIGN_RATES"),
    "METALS": ("COMMODITIES_SUPPLY", "REAL_RATES_INFLATION_EXPECTATIONS", "FX_CONDITIONS"),
    "GOLD": ("COMMODITIES_SUPPLY", "REAL_RATES_INFLATION_EXPECTATIONS", "FX_CONDITIONS"),
    "ENERGY": ("COMMODITIES_SUPPLY", "GROWTH_ACTIVITY", "INFLATION_PRICE_PRESSURE"),
    "OIL": ("COMMODITIES_SUPPLY", "GROWTH_ACTIVITY", "INFLATION_PRICE_PRESSURE"),
    "EQUITIES": ("GROWTH_ACTIVITY", "SOVEREIGN_RATES", "CREDIT_FINANCIAL_CONDITIONS", "VOLATILITY_RISK_APPETITE"),
    "INDICES": ("GROWTH_ACTIVITY", "SOVEREIGN_RATES", "CREDIT_FINANCIAL_CONDITIONS", "VOLATILITY_RISK_APPETITE"),
    "BONDS": ("SOVEREIGN_RATES", "REAL_RATES_INFLATION_EXPECTATIONS", "MONETARY_POLICY", "CREDIT_FINANCIAL_CONDITIONS"),
    "RATES": ("MONETARY_POLICY", "SOVEREIGN_RATES", "REAL_RATES_INFLATION_EXPECTATIONS"),
    "CRYPTO": ("VOLATILITY_RISK_APPETITE", "FUNDING_MARKET_LIQUIDITY", "FX_CONDITIONS", "SYSTEMIC_CROSS_MARKET_STRESS"),
}

KEYWORD_DIMENSIONS = {
    "volatility": ("VOLATILITY_RISK_APPETITE",),
    "rates": ("SOVEREIGN_RATES", "REAL_RATES_INFLATION_EXPECTATIONS"),
    "yield": ("SOVEREIGN_RATES", "REAL_RATES_INFLATION_EXPECTATIONS"),
    "inflation": ("INFLATION_PRICE_PRESSURE", "REAL_RATES_INFLATION_EXPECTATIONS"),
    "energy": ("COMMODITIES_SUPPLY", "INFLATION_PRICE_PRESSURE"),
    "oil": ("COMMODITIES_SUPPLY", "INFLATION_PRICE_PRESSURE"),
    "fx": ("FX_CONDITIONS",),
    "currency": ("FX_CONDITIONS",),
    "liquidity": ("FUNDING_MARKET_LIQUIDITY", "CREDIT_FINANCIAL_CONDITIONS"),
    "credit": ("CREDIT_FINANCIAL_CONDITIONS",),
    "employment": ("LABOR_MARKET",),
    "unemployment": ("LABOR_MARKET",),
    "growth": ("GROWTH_ACTIVITY",),
    "recession": ("GROWTH_ACTIVITY", "SYSTEMIC_CROSS_MARKET_STRESS"),
}

class RelevanceResolver:
    VERSION = "ME-CLAIM-RELEVANCE-1.0"

    def resolve(self, claim: Any) -> dict[str, Any]:
        claim_type = str(getattr(claim, "claim_type", "") or "").upper()
        selected = list(CLAIM_DIMENSIONS.get(claim_type, ()))
        reasons = []
        if selected:
            reasons.append(f"Claim type {claim_type} mapped through {self.VERSION}.")

        asset_classes = tuple(getattr(claim, "asset_classes", ()) or ())
        symbols = tuple(getattr(claim, "symbols", ()) or ())
        currencies = tuple(getattr(claim, "currencies", ()) or ())
        strategies = tuple(getattr(claim, "strategies", ()) or ())
        for asset in asset_classes:
            token = str(asset).strip().upper()
            mapped = ASSET_CLASS_DIMENSIONS.get(token, ())
            for code in mapped:
                if code not in selected:
                    selected.append(code)
            if mapped:
                reasons.append(f"Asset class {token} added {', '.join(mapped)} as contextual dimensions.")

        text = " ".join((
            str(getattr(claim, "question", "") or ""),
            str(getattr(claim, "decision_context", "") or ""),
            " ".join(map(str, asset_classes)),
            " ".join(map(str, symbols)),
            " ".join(map(str, currencies)),
            " ".join(map(str, strategies)),
        )).lower()
        for word, codes in KEYWORD_DIMENSIONS.items():
            if word in text:
                for code in codes:
                    if code not in selected:
                        selected.append(code)
                reasons.append(f"Scope/question keyword {word!r} added {', '.join(codes)}.")

        return {
            "status": "RESOLVED" if selected else "NOT_RESOLVED",
            "relevance_methodology": self.VERSION,
            "dimension_codes": selected,
            "reasons": reasons,
            "scope_inputs": {
                "asset_classes": list(asset_classes), "symbols": list(symbols),
                "currencies": list(currencies), "strategies": list(strategies),
            },
            "limitations": [
                "Relevance is a versioned retrieval-selection aid, not a materiality, suitability, claim-support or causal finding.",
                "Claim-type mappings and keyword additions must be reviewed and versioned before operational reliance.",
                "Market context may be incomplete where a source does not expose a demonstrable publication timestamp or vintage.",
            ],
        }
