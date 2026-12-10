from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ROUTE = ROOT / "backend" / "app" / "api" / "routes" / "institutional_evidence_connectivity.py"
PAGE = ROOT / "frontend" / "src" / "app" / "workspace" / "[workspaceId]" / "institutional-evidence-connectivity" / "[profileId]" / "page.tsx"
CONNECTOR = ROOT / "backend" / "app" / "services" / "institutional_evidence_connectivity" / "integrations" / "institutional_api.py"


def test_parent_child_catalog_route_uses_live_parent_and_profile_owner_filter():
    route = ROUTE.read_text(encoding="utf-8-sig")
    assert "def discover_institutional_child_systems(" in route
    assert "discover_institutional_system_catalog(" in route
    assert "expected_institution_name=profile.legal_name" in route
    assert "parent_identity_values=tuple(parent_identity_values)" in route
    assert "_discover_parent_child_catalog(" in route
    assert "declared_owner == profile_name" in route
    assert "No sample-lab fallback was used" in route
    assert "parent_source_node_id=parent_source_node_id" in route
    assert "INSTITUTIONAL_CHILD_SYSTEM_DECLARED" in route


def test_child_registration_revalidates_live_parent_catalog_and_does_not_trust_client_paths():
    route = ROUTE.read_text(encoding="utf-8-sig")
    start = route.index("if request.parent_system_connection_id:")
    end = route.index("local_lab_registration = bool(", start)
    branch = route[start:end]
    assert "_discover_parent_child_catalog(" in branch
    assert "parent_catalog_entry[\"capabilities_path\"]" in branch
    assert "parent_catalog_entry[\"acquisition_path\"]" in branch
    assert "parent_row.base_url" in branch
    assert "parent_row.environment" in branch
    assert "parent_row.auth_mode" in branch
    assert '"evidence_families": []' in branch
    assert '"expected_schema_version": None' in branch


def test_ui_has_separate_parent_catalog_mode_and_legacy_lab_does_not_drive_it():
    page = PAGE.read_text(encoding="utf-8-sig")
    assert 'value="PARENT_API">Discover APIs from a connected institutional parent' in page
    assert 'discoverParentChildSystems()' in page
    assert 'Discover child APIs from parent' in page
    assert 'parentChildCatalog.systems.map((child)' in page
    assert 'disabled={child.already_registered}' in page
    assert 'institutionalSystemFormMode === "PARENT_API"' in page


def test_catalog_connector_is_bounded_and_requires_the_explicit_contract():
    connector = CONNECTOR.read_text(encoding="utf-8-sig")
    assert "MAX_INSTITUTIONAL_SYSTEM_CATALOG_BYTES = 512 * 1024" in connector
    assert "TTL_INSTITUTIONAL_SOURCE_CATALOG" in connector
    assert 'validate_relative_path(raw.get("capabilities_path")' in connector
    assert "discover_institutional_system_catalog(" in connector


def test_mature_fund_parent_catalog_only_exposes_mcc_owned_children():
    import sys

    backend_root = ROOT / "backend"
    services_path = backend_root / "app" / "services"
    tests_path = backend_root / "tests"
    for candidate in (str(services_path), str(backend_root), str(tests_path)):
        if candidate not in sys.path:
            sys.path.insert(0, candidate)

    from iec_mature_fund_reference_api import (
        DEFAULT_SCOPE_RUN_ID,
        INSTITUTION_NAME,
        build_mature_fund_state,
    )
    from institutional_evidence_connectivity.integrations.institutional_api import (
        validate_institutional_system_catalog_document,
    )

    _base, state = build_mature_fund_state(str(ROOT), run_id=DEFAULT_SCOPE_RUN_ID)
    raw_catalog = {
        "contract": "TTL_INSTITUTIONAL_SOURCE_CATALOG",
        "version": "1.0",
        "fixture_marker": getattr(state, "catalog_fixture_marker", "TTL_MATURE_FUND_REFERENCE_MCC_V1"),
        "systems": [state.profile_summary(profile) for profile in state.profiles.values()],
    }
    filtered = validate_institutional_system_catalog_document(
        raw_catalog,
        expected_institution_name=INSTITUTION_NAME,
        parent_identity_values=("meridian-crown-trading-api",),
    )
    keys = {item["system_key"] for item in filtered["systems"]}
    assert len(raw_catalog["systems"]) == 24
    assert len(filtered["systems"]) == 12
    assert keys == {item["system_key"] for item in __import__("iec_mature_fund_reference_api").PROFILE_IDENTITY.values()}
    assert all(item.get("institution_name") == INSTITUTION_NAME for item in filtered["systems"])
    assert not any(key.startswith("ttl-iec-lab-") for key in keys)
