"""Static contract checks for Wave 17E selection-driven IEC onboarding."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROFILE_PAGE = (
    ROOT
    / "frontend"
    / "src"
    / "app"
    / "workspace"
    / "[workspaceId]"
    / "institutional-evidence-connectivity"
    / "[profileId]"
    / "page.tsx"
)
LAB_API = ROOT / "backend" / "tests" / "iec_institutional_systems_lab_api.py"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def test_sample_catalog_is_fixed_loopback_metadata_and_does_not_read_secrets():
    page = _text(PROFILE_PAGE)
    assert 'const LOCAL_IEC_LAB_BASE_URL = "http://127.0.0.1:8877"' in page
    assert 'const LOCAL_IEC_LAB_FIXTURE_MARKER = "TTL_IEC_INSTITUTIONAL_SYSTEMS_LAB_WAVE17B"' in page
    assert 'const LOCAL_IEC_LAB_FIXTURE_INFO_URL = `${LOCAL_IEC_LAB_BASE_URL}/fixture-info`' in page
    assert 'credentials: "omit"' in page
    assert 'cache: "no-store"' in page
    assert 'document.persistence !== "NONE"' in page
    assert 'document.mapping_status !== "NO_PRODUCTION_MAPPINGS_APPROVED_BY_THIS_FIXTURE"' in page
    assert 'approvedKeys.some((key) => !systems.some((system) => system.system_key === key))' in page


def test_sample_catalog_exposes_all_12_fixed_synthetic_system_templates():
    page = _text(PROFILE_PAGE)
    lab = _text(LAB_API)
    roles_start = page.index("const LOCAL_IEC_LAB_SOURCE_ROLES")
    roles_end = page.index("const LOCAL_IEC_LAB_SCOPE_DIMENSIONS", roles_start)
    role_map = page[roles_start:roles_end]
    assert role_map.count('"ttl-iec-') == 12
    assert '"ttl-iec-wave16-sample-risk-api": "RISK"' in role_map
    assert '"ttl-iec-lab-portfolio-api": "PORTFOLIO"' in role_map
    assert '"TRUST_INTELLIGENCE"' not in role_map
    assert '"evidence_families": list(profile.family_groups.keys())' in lab


def test_registration_defaults_to_template_selection_with_manual_as_explicit_alternative():
    page = _text(PROFILE_PAGE)
    assert 'useState<"SAMPLE_LAB" | "MANUAL">("SAMPLE_LAB")' in page
    assert '<option value="SAMPLE_LAB">Synthetic Institutional Systems Lab · recommended for E2E</option>' in page
    assert '<option value="MANUAL">Manual configuration · real institutional API</option>' in page
    assert 'labFixtureInfo.systems.map((system) => <option' in page
    assert 'onChange={(event) => applyLocalLabTemplate(event.target.value)}' in page
    assert 'System identity, source role, environment, endpoint paths, schema version, and declared families are filled from the allowlisted local catalogue.' in page
    # The sample-template path is constrained to the fixed local endpoint and TEST/NONE.
    create_start = page.index("async function handleCreateInstitutionalSystem")
    create_end = page.index("async function handleInstitutionalSystemAction", create_start)
    create_handler = page[create_start:create_end]
    assert "!isKnownLabSystemKey(selectedLabSystemKey)" in create_handler
    assert "form.base_url.replace(/\\/+$/, \"\") !== LOCAL_IEC_LAB_BASE_URL" in create_handler
    assert 'form.environment.toUpperCase() !== "TEST"' in create_handler
    assert 'form.auth_mode !== "NONE"' in create_handler


def test_grant_allowlists_are_selected_from_persisted_family_capabilities():
    page = _text(PROFILE_PAGE)
    assert "const grantFamilyOptions = selectedGrantCapabilities.family_capabilities ?? []" in page
    assert 'aria-label="Select evidence families from discovered capability declarations"' in page
    assert 'family.record_types.length} record types' in page
    assert 'family.fields.length} fields' in page
    assert 'family.source_metrics.length} metric definitions' in page
    assert "grantSelectableRecordTypes.map((token)" in page
    assert "grantSelectableFields.map((token)" in page
    assert "grantSelectableMetricKeys.map((token)" in page
    assert "toggleGrantFamily(family, event.target.checked)" in page
    assert "Selections create a draft of the grant allowlist only." in page


def test_local_test_scope_is_a_select_control_with_dynamic_fixture_values():
    page = _text(PROFILE_PAGE)
    assert 'aria-label="Select synthetic authorized scope"' in page
    assert "LOCAL_IEC_LAB_SCOPE_DIMENSIONS.map((dimension)" in page
    assert "currentScopeChoice && <option value={currentScopeChoice}>{currentScopeChoice}</option>" in page
    assert "catalog.default_scope[nextDimension.fixtureKey]" in page
    assert "The values are fetched from the current local fixture run." in page
    assert '<summary className="cursor-pointer text-xs font-semibold text-slate-600">Advanced: edit custom scope JSON</summary>' in page


def test_recommended_preset_populates_only_read_only_test_grant_and_never_approves_mapping():
    page = _text(PROFILE_PAGE)
    start = page.index("function applyRecommendedLocalGrantPreset()")
    end = page.index("async function handleAttachSource", start)
    preset = page[start:end]
    assert 'setGrantOperations(["READ_EVIDENCE"])' in preset
    assert 'setGrantScopeRef(`TTL-IEC-WAVE17E-LOCAL-TEST:${selectedGrantInstitutionalSystem.system_key}`)' in preset
    assert "test-only grant preset" in preset
    assert "does not approve a mapping or start acquisition" in preset
    assert "setGrantAuthorizedScopeJson(scopeValue ? JSON.stringify" in preset


def test_grant_operation_selector_contains_only_read_discovery_and_test_operations():
    page = _text(PROFILE_PAGE)
    start = page.index('<fieldset className="text-xs font-semibold text-slate-700"><legend>Allowed operations</legend>')
    end = page.index("</fieldset>", start)
    operations = page[start:end]
    assert '"READ_EVIDENCE"' in operations
    assert '"DISCOVER_CAPABILITIES"' in operations
    assert '"TEST_CONNECTION"' in operations
    assert "ACQUIRE" not in operations
    assert "Acquisition is not initiated by a grant." in operations



def test_grant_time_window_is_selection_first_with_bounded_custom_override():
    page = _text(PROFILE_PAGE)
    assert 'const [grantTimeWindowPreset, setGrantTimeWindowPreset] = useState<' in page
    assert 'function applyGrantTimeWindowPreset(' in page
    assert 'option value="SOURCE_HISTORY">Full declared source history</option>' in page
    assert 'option value="LAST_24_HOURS">Last 24 hours</option>' in page
    assert 'option value="LAST_7_DAYS">Last 7 days</option>' in page
    assert 'option value="LAST_30_DAYS">Last 30 days</option>' in page
    assert 'Math.max(historyStart, historyEnd - duration)' in page
    assert 'Select an evidence family with discovered source history, or supply custom bounds below.' in page

def test_sources_without_family_scoped_snapshot_keep_manual_tokens_collapsed_as_advanced():
    page = _text(PROFILE_PAGE)
    assert 'Advanced manual grant tokens · no family-scoped capability snapshot' in page
    assert "Prefer testing and discovering capabilities first" in page
    assert "do not invent a family/type/field cross-product." in page
    assert 'Manual configuration · real institutional API' in page
