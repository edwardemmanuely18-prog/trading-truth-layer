from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PRESENTATION = (
    ROOT
    / "frontend"
    / "src"
    / "components"
    / "public-trust-layer"
    / "InstitutionalProfilePresentation.tsx"
)
INTERPRETATION = (
    ROOT
    / "frontend"
    / "src"
    / "components"
    / "public-trust-layer"
    / "InstitutionalAssessmentInterpretation.tsx"
)


def test_institutional_profile_mounts_interpretation_from_exact_mapped_p12_claim():
    presentation = PRESENTATION.read_text(encoding="utf-8")
    assert 'import InstitutionalAssessmentInterpretation from "@/components/public-trust-layer/InstitutionalAssessmentInterpretation";' in presentation
    assert "trustIntelligence && tiClaim?.claim_id && tiClaim.version_number > 0" in presentation
    assert "claimId={tiClaim.claim_id}" in presentation
    assert "versionNumber={tiClaim.version_number}" in presentation
    assert "projection={trustIntelligence}" in presentation


def test_interpretation_preserves_canonical_state_and_source_traceability():
    source = INTERPRETATION.read_text(encoding="utf-8")
    for marker in (
        "projection.canonical_state",
        "projection.state",
        '"snapshot_id"',
        '"methodology_version"',
        '"snapshot_contract_version"',
        '"projection_version"',
        '"generated_at"',
        "Canonical state reference",
        "Exact snapshot reference",
        "claimId",
        "versionNumber",
    ):
        assert marker in source, marker


def test_interpretation_explains_dependencies_history_and_revalidation_limits():
    source = INTERPRETATION.read_text(encoding="utf-8")
    for marker in (
        "required TI dependencies current",
        "not a completeness measure",
        "not a complete chronological event history",
        "does not establish that no material events occurred",
        "Temporal Trust owns revalidation",
        "must not be interpreted as a successful or failed revalidation event",
    ):
        assert marker in source, marker


def test_interpretation_keeps_ti_and_publication_authority_separate():
    source = INTERPRETATION.read_text(encoding="utf-8")
    assert "It is not PTL publication approval." in source
    assert "External disclosure remains subject to separate PTL publication approval and audience controls." in source
    assert "Open Trust Intelligence" in source
    assert "Open PTL-02 claim records" in source
    assert "score" not in source.lower()
