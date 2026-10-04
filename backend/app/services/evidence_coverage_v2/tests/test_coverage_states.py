from app.services.evidence_coverage_v2.service import EvidenceCoverageService


def test_availability_state_distinguishes_capability_and_observation():
    assert EvidenceCoverageService._availability("NOT_SUPPORTED", 0) == "NOT_SUPPORTED"
    assert EvidenceCoverageService._availability("AVAILABLE", 0) == "NOT_OBSERVED"
    assert EvidenceCoverageService._availability("AVAILABLE", 2) == "AVAILABLE"
