class DivergenceEngine:
    """Flags descriptive directional differences only where producer-approved directions exist."""
    def detect(self, dimension_payloads):
        rows=[x for x in dimension_payloads if x.get("directional_state") not in {None,"NOT_ASSESSED","UNCHANGED"}]
        if len(rows)<2: return {"status":"NOT_ASSESSED","pairs":[],"reason":"No eligible cross-dimension directional comparison."}
        directions={x["directional_state"] for x in rows}
        if len(directions)==1: return {"status":"NO_DIVERGENCE_OBSERVED","pairs":[]}
        return {"status":"DIRECTIONAL_DIVERGENCE_OBSERVED","pairs":[{"dimension_code":x["dimension_code"],"direction":x["directional_state"]} for x in rows],"causal_inference":False}
