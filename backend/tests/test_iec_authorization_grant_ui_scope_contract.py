from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
PAGE = REPO_ROOT / "frontend/src/app/workspace/[workspaceId]/institutional-evidence-connectivity/[profileId]/page.tsx"
SOURCE = PAGE.read_text(encoding="utf-8")


def test_new_grants_start_least_privilege_and_blank_source_scope():
    assert 'useState<string[]>(["READ_EVIDENCE"])' in SOURCE
    assert 'useState("TRADING, EXECUTION")' not in SOURCE
    assert 'useState("DEAL, POSITION")' not in SOURCE


def test_grant_submission_includes_explicit_source_metric_keys():
    assert "const [grantSourceMetricKeys, setGrantSourceMetricKeys]" in SOURCE
    assert "source_metric_keys: sourceMetricKeys" in SOURCE
    assert "Source metric keys (" in SOURCE


def test_grant_requires_nonempty_bounded_scope_object():
    assert "JSON.parse(grantAuthorizedScopeJson)" in SOURCE
    assert "hasBoundDimension" in SOURCE
    assert "authorized_scope: authorizedScope" in SOURCE


def test_grant_requires_explicit_time_bounds_and_converts_to_utc():
    assert "grantAuthorizedTimeStart" in SOURCE
    assert "grantAuthorizedTimeEnd" in SOURCE
    assert "authorizedTimeStart.toISOString()" in SOURCE
    assert "authorizedTimeEnd.toISOString()" in SOURCE
    assert "authorized_time_scope:" in SOURCE


def test_created_grant_summary_displays_metric_and_scope_authority():
    assert "grant.source_metric_keys ?? []" in SOURCE
    assert "grant.authorized_scope ?? {}" in SOURCE
    assert "grant.authorized_time_scope ?? {}" in SOURCE


def test_risk_family_and_native_identifier_guidance_present():
    assert "RISK_POSITION" in SOURCE
    assert "var_99_1d" in SOURCE
    assert "No wildcard" in SOURCE


def test_source_native_grant_prefills_only_single_declared_scope_identifier():
    assert "scope_catalog?: Record<string, string[]>" in (REPO_ROOT / "frontend/src/lib/api.ts").read_text(encoding="utf-8")
    assert "const sourceScopeDimensionOptions = SOURCE_API_SCOPE_DIMENSIONS.filter" in SOURCE
    assert "const value = candidates.length === 1 ? candidates[0] : """ in SOURCE
    assert "Select an exact identifier declared by the source" in SOURCE
    assert "A source declaration is not an authorization grant" in SOURCE


def test_source_native_scope_catalog_is_optional_and_does_not_remove_manual_fallback():
    assert "scope_catalog: dict[str, tuple[str, ...]] = field(default_factory=dict)" in (REPO_ROOT / "backend/app/services/institutional_evidence_connectivity/integrations/institutional_api.py").read_text(encoding="utf-8")
    assert "Enter an identifier from authorized source context" in SOURCE
    assert "No wildcard or guessed identifier." in SOURCE


def test_grant_scope_catalog_is_loaded_from_persisted_capability_inspection():
    assert "refreshPersistedGrantScopeCatalog" in SOURCE
    assert "institutionalSystemConnectivityApi.inspectCapabilities(" in SOURCE
    assert "inspection.snapshot?.scope_catalog" in SOURCE
    assert "grantScopeCatalogBySystemId" in SOURCE
    assert "Loading exact identifiers from the latest persisted capability snapshot" in SOURCE
    assert "The persisted capability snapshot contains no scope identifiers for this source" in SOURCE


def test_grant_form_defaults_to_discovered_source_with_scope_catalog_and_labels_exact_identity():
    assert "function grantSourceScopeCatalogHasCandidates" in SOURCE
    assert "function grantSourceSystemPriority" in SOURCE
    assert "function preferredGrantSourceSystem" in SOURCE
    assert 'const preferredSystem = preferredGrantSourceSystem(institutionalSystems)' in SOURCE
    assert 'const sourceIdentity = institutionalSystem ? `${institutionalSystem.system_key} · ${institutionalSystem.state.toUpperCase()}` : node.psc_id' in SOURCE
    assert "Defaults to the most recently discovered source with exact scope candidates when available" in SOURCE


def test_grant_source_lookup_prefers_exact_source_node_before_shared_psc_fallback():
    assert "function resolveInstitutionalSystemForSourceNode(" in SOURCE
    assert "const exactMatch = systems.find((system) => system.source_node_id === sourceNodeId);" in SOURCE
    assert "const pscMatches = systems.filter((system) => system.psc_id === selectedNode.psc_id);" in SOURCE
    assert "return pscMatches.length === 1 ? pscMatches[0] : null;" in SOURCE
    assert "const selectedGrantInstitutionalSystem = resolveInstitutionalSystemForSourceNode(" in SOURCE
    assert "const system = resolveInstitutionalSystemForSourceNode(institutionalSystems, sourceNodeId, selectedNode);" in SOURCE
    assert "|| (selectedGrantNode ? system.psc_id === selectedGrantNode.psc_id : false)" not in SOURCE
