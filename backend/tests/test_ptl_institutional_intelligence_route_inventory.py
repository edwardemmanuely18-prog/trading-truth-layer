from __future__ import annotations

import json
from pathlib import Path


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[1]


def test_five_institutional_intelligence_routes_are_registered_under_existing_ptl_read_policy():
    inventory_path = _backend_root() / "app" / "services" / "authorization_v2" / "route_policy_inventory.json"
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))

    expected = {
        "GET|/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/evidence|app.api.routes.institutional_profile_intelligence_v2.get_institutional_subject_evidence",
        "GET|/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/claims|app.api.routes.institutional_profile_intelligence_v2.get_institutional_subject_claims",
        "GET|/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/investigations|app.api.routes.institutional_profile_intelligence_v2.get_institutional_subject_investigations",
        "GET|/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/claims/{claim_id}/versions/{version_number}/trust-intelligence-analytics|app.api.routes.institutional_profile_intelligence_v2.get_institutional_subject_claim_version_ti",
        "GET|/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/claims/{claim_id}/versions/{version_number}/events-timeline|app.api.routes.institutional_profile_intelligence_v2.get_institutional_subject_claim_version_events",
        "GET|/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence/claims/{claim_id}/versions/{version_number}/evidence-assurance-detail|app.api.routes.institutional_profile_intelligence_v2.get_institutional_subject_claim_version_evidence_assurance",
    }
    rows = [row for row in inventory["routes"] if row.get("route_id") in expected]

    assert {row["route_id"] for row in rows} == expected
    assert all(row["policy_id"] == "ptl.subjects.read" for row in rows)
    assert all(row["required_domain"] == "public_trust_layer" for row in rows)
    assert all(row["minimum_level"] == "read_only" for row in rows)
    assert all(row["coverage_status"] == "v2_route_policy_registry" for row in rows)
    ti = next(row for row in rows if row["endpoint"] == "get_institutional_subject_claim_version_ti")
    timeline = next(row for row in rows if row["endpoint"] == "get_institutional_subject_claim_version_events")
    assert "require_v2_intelligence_access" in ti["dependencies"]
    assert "require_v2_optional_mapped_entitlement_feature_trust_intelligence_core" in ti["dependencies"]
    assert "require_v2_capability_claims_read_and_optional_entitlement_feature_claim_operations_access" in ti["dependencies"]
    assert "require_v2_capability_claims_read_and_optional_entitlement_feature_claim_operations_access" in timeline["dependencies"]
    evidence_assurance = next(row for row in rows if row["endpoint"] == "get_institutional_subject_claim_version_evidence_assurance")
    assert "require_v2_capability_claims_read_and_optional_entitlement_feature_claim_operations_access" in evidence_assurance["dependencies"]
    assert "require_v2_optional_mapped_entitlement_feature_public_trust_page_public_claims_verification_records_access" in evidence_assurance["dependencies"]
    assert evidence_assurance["policy_id"] == "ptl.subjects.read"
    assert evidence_assurance["minimum_level"] == "read_only"
    assert ti["policy_id"] == timeline["policy_id"] == "ptl.subjects.read"
    assert ti["required_domain"] == timeline["required_domain"] == "public_trust_layer"
    assert ti["minimum_level"] == timeline["minimum_level"] == "read_only"
    assert inventory["router_registration_count"] == 65
    # The inventory is generated from the live route registry. Avoid pinning
    # historical totals (667/663) that become stale as unrelated domains add
    # routes; verify that the recorded totals agree with the actual rows.
    assert inventory["route_registration_count"] == len(inventory["routes"])
    unique_method_paths = {
        (row.get("method"), row.get("path"))
        for row in inventory["routes"]
    }
    assert inventory["unique_method_path_count"] == len(unique_method_paths)

    investigations = next(row for row in rows if row["endpoint"] == "get_institutional_subject_investigations")
    assert "X-IIS-Access-Purpose" in investigations["required_headers"]
    assert investigations["case_access_policy_required"] is True
    assert investigations["iis_subject_reference"] == "INSTITUTION"


def test_institutional_profile_routes_have_separate_domain_level_guards():
    backend_root = _backend_root()
    route_source = (
        backend_root
        / "app"
        / "api"
        / "routes"
        / "institutional_profile_intelligence_v2.py"
    ).read_text(encoding="utf-8")
    main_source = (backend_root / "app" / "main.py").read_text(encoding="utf-8")

    assert "from app.api.routes.institutional_profile_intelligence_v2 import router as institutional_profile_intelligence_v2_router" in main_source
    assert "app.include_router(institutional_profile_intelligence_v2_router, prefix=\"/api\")" in main_source
    assert "require_route_policy(\"ptl.subjects.read\")" in route_source
    assert "require_v2_domain_access(\"evidence_registry\", \"read_only\")" in route_source
    assert "require_registry_core_access" in route_source
    assert "require_v2_capability_and_optional_entitlement" in route_source
    assert "_IIS_READ" in route_source
    assert "require_case_access" in route_source
    assert "subject_reference={\"type\": \"INSTITUTION\", \"id\": profile_id}" in route_source
