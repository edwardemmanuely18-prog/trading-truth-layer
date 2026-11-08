class RegimeEngine:
    """Optional interpretation boundary. No universal regime model ships enabled."""
    def evaluate(self, state_snapshot, *, methodology=None):
        if methodology is None or not methodology.get("approved",False):
            return {"status":"NOT_CONFIGURED","regime":None,"methodology":None,
                    "reason":"No approved and versioned regime methodology is registered."}
        evaluator = methodology.get("evaluator")
        version = methodology.get("version")
        if not callable(evaluator) or not version:
            return {"status":"APPROVED_METHOD_IMPLEMENTATION_UNAVAILABLE","regime":None,
                    "methodology":version,"reason":"The approved regime definition has no registered executable implementation."}
        result = evaluator(state_snapshot)
        if not isinstance(result, dict) or "regime" not in result:
            raise ValueError("Regime methodology must return a mapping containing a regime field.")
        return {"status":"COMPUTED","methodology":version,"regime":result.get("regime"),
                "explanation":result.get("explanation"),"lineage":result.get("lineage",{})}
