from __future__ import annotations
from typing import Any, Mapping

VIEW_DEFINITIONS = {
    "MARKET_ENVIRONMENT": {"label": "Market Environment", "providers": ["MARKET_ENVIRONMENT"], "description": "Rates, yields, inflation, credit, liquidity and market-state references."},
    "STRATEGY_PORTFOLIO_EXPOSURES": {"label": "Strategy & Portfolio Exposures", "providers": ["EVIDENCE_REGISTRY", "TPS", "DAS"], "description": "Governed exposure, leverage, concentration, hedge and position references."},
    "FINANCING_LIQUIDITY": {"label": "Financing & Liquidity", "providers": ["EVIDENCE_REGISTRY", "DAS"], "description": "Financing facilities, margin, collateral, funding and cash-liquidity references."},
    "OBSERVED_EVENTS": {"label": "Observed Events", "providers": ["IIS_TEMPORAL", "EVIDENCE_REGISTRY"], "description": "Source-linked market, trading, account, capital, financing, risk and governance events."},
    "OUTCOMES": {"label": "Outcomes", "providers": ["TPS", "DAS", "EVIDENCE_REGISTRY"], "description": "Performance, drawdown, financial-result, valuation and execution output references."},
    "EVIDENCE_CLAIM_CONTEXT": {"label": "Evidence & Claim Context", "providers": ["CLAIM_OPERATIONS", "EVIDENCE_REGISTRY", "UCS", "TVS"], "description": "Exact claim identity, Claim Operations intelligence, verification lineage, source provenance, coverage and conflicts."},
}


def build_view(view_code: str, *, case: Mapping[str, Any], evidence: list[Mapping[str, Any]], temporal: list[Mapping[str, Any]], outputs: list[Mapping[str, Any]], workpapers: list[Mapping[str, Any]]) -> dict[str, Any]:
    definition = VIEW_DEFINITIONS[view_code]
    # These are projection references only; no TPS/DAS/TVS/ME measurements are calculated here.
    if view_code == "MARKET_ENVIRONMENT":
        selected_temporal = [r for r in temporal if str(r.get("source_domain") or "").upper() == "MARKET_ENVIRONMENT"]
        selected_outputs = [r for r in outputs if r.get("output_owner") == "MARKET_ENVIRONMENT"]
    elif view_code == "STRATEGY_PORTFOLIO_EXPOSURES":
        selected_temporal = [r for r in temporal if str(r.get("record_type") or "").upper() in {"OBSERVATION", "TRADING_ACTIVITY", "CALCULATED_METRIC"}]
        selected_outputs = [r for r in outputs if r.get("output_owner") in {"TPS", "DAS"}]
    elif view_code == "FINANCING_LIQUIDITY":
        selected_temporal = [r for r in temporal if any(t in str(r.get("record_type") or "").upper() for t in ("FINANC", "LIQUID", "COLLATERAL", "MARGIN"))]
        selected_outputs = [r for r in outputs if r.get("output_owner") == "DAS"]
    elif view_code == "OBSERVED_EVENTS":
        selected_temporal = temporal
        selected_outputs = []
    elif view_code == "OUTCOMES":
        selected_temporal = [r for r in temporal if str(r.get("record_type") or "").upper() in {"CALCULATED_METRIC", "FINDING_REFERENCE"}]
        selected_outputs = [r for r in outputs if r.get("output_owner") in {"TPS", "DAS"}]
    else:
        selected_temporal = temporal
        selected_outputs = [r for r in outputs if r.get("output_owner") in {"UCS", "TVS", "EVIDENCE_REGISTRY"}]
    return {
        "view_code": view_code,
        "label": definition["label"],
        "description": definition["description"],
        "canonical_providers": definition["providers"],
        "case_identity": {
            "workspace_id": int(case["workspace_id"]),
            "investigation_id": str(case["investigation_id"]),
            "claim_id": int(case["claim_id"]) if case.get("claim_id") is not None else None,
            "claim_version": int(case["version_number"]) if case.get("version_number") is not None else None,
            "composite_snapshot_id": case.get("composite_snapshot_id"),
        },
        "evidence_references": [dict(r) for r in evidence],
        "temporal_references": [dict(r) for r in selected_temporal],
        "canonical_output_references": [dict(r) for r in selected_outputs],
        "workpaper_references": [dict(r) for r in workpapers],
        "calculation_authority": "CANONICAL_PROVIDER_DOMAINS",
        "iis_role": "INVESTIGATIVE_COMPOSITION_AND_INTERPRETATION_ONLY",
        "limitations": ["No canonical performance, risk, exposure, financing, verification or market metrics are recalculated by IIS."],
    }


__all__ = ["VIEW_DEFINITIONS", "build_view"]
