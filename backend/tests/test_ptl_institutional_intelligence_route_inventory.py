from __future__ import annotations

import json
from pathlib import Path


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[1]


def test_eleven_institutional_intelligence_routes_are_registered_under_existing_ptl_read_policy():
    inventory_path = _backend_root() / "app" / "services" / "authorization_v2" / "route_policy_inventory.json"
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    root = "/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/institutional-intelligence"
    module = "app.api.routes.institutional_profile_intelligence_v2"
    expected = {
        f"GET|{root}/evidence|{module}.get_institutional_subject_evidence",
        f"GET|{root}/claims|{module}.get_institutional_subject_claims",
        f"GET|{root}/investigations|{module}.get_institutional_subject_investigations",
        f"GET|{root}/claims/{{claim_id}}/versions/{{version_number}}/trust-intelligence-analytics|{module}.get_institutional_subject_claim_version_ti",
        f"GET|{root}/claims/{{claim_id}}/versions/{{version_number}}/events-timeline|{module}.get_institutional_subject_claim_version_events",
        f"GET|{root}/claims/{{claim_id}}/versions/{{version_number}}/evidence-assurance-detail|{module}.get_institutional_subject_claim_version_evidence_assurance",
        f"GET|{root}/claims/{{claim_id}}/versions/{{version_number}}/analytics|{module}.get_institutional_subject_claim_version_analytics",
        f"GET|{root}/claims/{{claim_id}}/versions/{{version_number}}/evidence-market-dependencies|{module}.get_institutional_subject_claim_version_evidence_market_dependencies",
        f"GET|{root}/claims/{{claim_id}}/versions/{{version_number}}/market-context|{module}.get_institutional_subject_claim_version_market_context",
        f"GET|{root}/claims/{{claim_id}}/versions/{{version_number}}/investigations|{module}.get_institutional_subject_claim_version_investigations",
        f"GET|{root}/claims/{{claim_id}}/versions/{{version_number}}/investigation-timeline|{module}.get_institutional_subject_claim_version_investigation_timeline",
    }
    rows = [row for row in inventory["routes"] if row.get("route_id") in expected]

    assert {row["route_id"] for row in rows} == expected
    assert all(row["policy_id"] == "ptl.subjects.read" for row in rows)
    assert all(row["required_domain"] == "public_trust_layer" for row in rows)
    assert all(row["minimum_level"] == "read_only" for row in rows)
    assert all(row["coverage_status"] == "v2_route_policy_registry" for row in rows)
    assert inventory["router_registration_count"] == 64
    assert inventory["route_registration_count"] == len(inventory["routes"])
    unique_method_paths = {(row.get("method"), row.get("path")) for row in inventory["routes"]}
    assert inventory["unique_method_path_count"] == len(unique_method_paths)

    ti = next(row for row in rows if row["endpoint"] == "get_institutional_subject_claim_version_ti")
    timeline = next(row for row in rows if row["endpoint"] == "get_institutional_subject_claim_version_events")
    analytics = next(row for row in rows if row["endpoint"] == "get_institutional_subject_claim_version_analytics")
    evidence_dependencies = next(row for row in rows if row["endpoint"] == "get_institutional_subject_claim_version_evidence_market_dependencies")
    market_context = next(row for row in rows if row["endpoint"] == "get_institutional_subject_claim_version_market_context")
    investigations = next(row for row in rows if row["endpoint"] == "get_institutional_subject_claim_version_investigations")
    investigation_timeline = next(row for row in rows if row["endpoint"] == "get_institutional_subject_claim_version_investigation_timeline")
    evidence_assurance = next(row for row in rows if row["endpoint"] == "get_institutional_subject_claim_version_evidence_assurance")

    claims_read = "require_v2_capability_claims_read_and_optional_entitlement_feature_claim_operations_access"
    assert "require_v2_intelligence_access" in ti["dependencies"]
    assert "require_v2_optional_mapped_entitlement_feature_trust_intelligence_core" in ti["dependencies"]
    assert claims_read in timeline["dependencies"]
    assert claims_read in analytics["dependencies"]
    assert claims_read in evidence_dependencies["dependencies"]
    assert claims_read in market_context["dependencies"]
    assert claims_read in investigations["dependencies"]
    assert claims_read in evidence_assurance["dependencies"]

    assert "require_v2_domain_evidence_registry_read_only" in evidence_dependencies["dependencies"]
    assert "require_registry_core_access" in evidence_dependencies["dependencies"]
    assert "require_market_environment_claim_context_read_only" in market_context["dependencies"]
    assert "require_v2_capability_investigation_read_and_feature_iis_access" in investigations["dependencies"]
    assert "X-IIS-Access-Purpose" in investigations["required_headers"]
    assert investigations["case_access_policy_required"] is True
    assert investigations["iis_subject_reference"] == "INSTITUTION"
    assert "_IIS_TEMPORAL_READ" in investigation_timeline["dependencies"]
    assert "X-IIS-Access-Purpose" in investigation_timeline["required_headers"]
    assert investigation_timeline["case_access_policy_required"] is True
    assert investigation_timeline["iis_subject_reference"] == "INSTITUTION"

    # The separately authorized Market Environment reader is intentionally
    # not a dependency of the Evidence Registry / Claim Operations endpoint.
    assert "require_market_environment_claim_context_read_only" not in evidence_dependencies["dependencies"]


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
    assert "require_market_environment_page_access" in route_source
    assert "_IIS_READ" in route_source
    assert "require_case_access" in route_source
    assert "subject_reference={\"type\": \"INSTITUTION\", \"id\": profile_id}" in route_source
    assert "CURRENT_HASH_MATCH" in route_source
    assert "get_institutional_subject_claim_version_analytics" in route_source
    assert "get_institutional_subject_claim_version_evidence_market_dependencies" in route_source
    assert "get_institutional_subject_claim_version_market_context" in route_source
    assert "get_institutional_subject_claim_version_investigations" in route_source
    assert "get_institutional_subject_claim_version_investigation_timeline" in route_source
    assert "_IIS_TEMPORAL_READ" in route_source
    assert "TemporalReconstructionService" in route_source
