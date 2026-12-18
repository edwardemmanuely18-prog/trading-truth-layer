from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
PRESENTATION = REPO_ROOT / "frontend" / "src" / "components" / "public-trust-layer" / "InstitutionalProfilePresentation.tsx"
COVERAGE = REPO_ROOT / "frontend" / "src" / "components" / "public-trust-layer" / "InstitutionalProfileSectionCoverage.tsx"


def test_identity_iec_uses_human_readable_type_and_selectable_views():
    source = PRESENTATION.read_text(encoding="utf-8")
    assert "formatPtlDisplayLabel(iecTopology?.profile.institution_type)" in source
    assert 'role="tablist" aria-label="IEC connectivity views"' in source
    assert 'role="tab" aria-selected={iecCollectionView === view}' in source
    assert 'aria-label="Search IEC records"' in source
    assert '"connections" | "topology" | "relationships"' in source


def test_iec_collections_remain_searchable_and_progressively_expandable():
    source = PRESENTATION.read_text(encoding="utf-8")
    assert "filteredSourceConnections" in source
    assert "filteredSourceNodes" in source
    assert "filteredSourceRelationships" in source
    assert "slice(0, 4)" in source
    assert "slice(0, 6)" in source
    assert "Show all ${filteredSourceConnections.length} matching systems" in source
    assert "Show all ${filteredSourceNodes.length} matching nodes" in source
    assert "Show all ${filteredSourceRelationships.length} matching relationships" in source
    assert "technical connection metadata only" in source


def test_profile_structure_has_one_matrix_and_embeds_ownership_projection_in_its_row():
    presentation = PRESENTATION.read_text(encoding="utf-8")
    coverage = COVERAGE.read_text(encoding="utf-8")
    assert 'title="Institutional profile structure and source coverage"' in presentation
    assert "includedSections.map((section, index) => <article" not in presentation
    assert "<PTLOwnershipStructureReadOnly" in presentation
    assert "ownershipContent={includedSections.some" in presentation
    assert "props.ownershipContent" in coverage
    assert 'data-testid="ownership-declaration-in-coverage-row"' in coverage
    assert "No canonical subject-level legal-entity or ownership source" in coverage
    assert "not evidence of absence" in coverage


def test_canonical_domain_boundaries_are_preserved():
    source = PRESENTATION.read_text(encoding="utf-8")
    coverage = COVERAGE.read_text(encoding="utf-8")
    assert "do not establish provider authority, licence validity, effective authorization, successful acquisition or operating effectiveness" in source
    assert "do not change canonical claim pillar assignments, create ownership evidence, establish assessment outcomes or grant disclosure permission" in coverage
