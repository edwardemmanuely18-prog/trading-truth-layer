class CoherenceEngine:
    """Only describes coverage of comparable, explicitly directional inputs."""
    def assess(self, dimension_payloads):
        assessed=[x for x in dimension_payloads if x.get("directional_state") not in {None,"NOT_ASSESSED"}]
        if len(assessed)<2: return {"status":"NOT_ASSESSED","dimensions_assessed":len(assessed),"reason":"Fewer than two dimensions have an approved directional methodology."}
        directions={x["directional_state"] for x in assessed}
        return {"status":"COHERENT" if len(directions)==1 else "MIXED","dimensions_assessed":len(assessed),"directional_states":sorted(directions)}
