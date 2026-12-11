from __future__ import annotations

from datetime import datetime, timezone

from app.services.data_governance_v2.service import get_data_governance_overview


class FakeResult:
    def __init__(self, rows=None):
        self._rows = list(rows or [])

    def mappings(self):
        return self

    def all(self):
        return self._rows


class CoverageSession:
    def __init__(self, catalogue, assignments):
        self.catalogue = catalogue
        self.assignments = assignments
        self.statements = []
        self.parameters = []

    def execute(self, statement, params=None):
        sql = str(statement)
        params = params or {}
        self.statements.append(sql)
        self.parameters.append(params)
        if "FROM public.ttl_dg_record_catalogue_v2" in sql:
            return FakeResult(self.catalogue)
        if "FROM public.ttl_dg_classification_assignments_v2" in sql:
            assert params.get("workspace_id") == 812
            return FakeResult(self.assignments)
        if "FROM public.ttl_dg_retention_policy_versions_v2" in sql:
            return FakeResult([])
        if "FROM public.ttl_dg_retention_policies_v2" in sql:
            return FakeResult([])
        raise AssertionError(f"Unexpected query in DG01-C overview: {sql}")


def cat(code, *, domain="administration", scope="WORKSPACE", eligible=True, active=True):
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    return {
        "record_type_code": code,
        "record_type_label": code.replace("_", " ").title(),
        "description": "Test catalogue descriptor.",
        "product_domain": domain,
        "source_adapter_key": "test_adapter",
        "source_entity_kind": "test_entity",
        "scope_kind": scope,
        "workspace_assignable": scope == "WORKSPACE",
        "default_classification": "CONFIDENTIAL",
        "default_sensitivity": "CONFIDENTIAL",
        "integrity_requirement": "STANDARD",
        "supported_actions": "[]",
        "adapter_contract_version": "1.0",
        "is_active": active,
        "effective_from": now,
        "effective_until": None if eligible else datetime(2026, 11, 1, tzinfo=timezone.utc),
        "is_currently_effective": eligible,
        "workspace_governance_eligible_now": scope == "WORKSPACE" and active and eligible,
    }


def assignment(code, level="CONFIDENTIAL"):
    return {
        "record_type_code": code,
        "classification_level": level,
        "sensitivity_level": "CONFIDENTIAL",
        "rationale": "A recorded, workspace-specific governance rationale.",
        "legal_basis_reference": None,
        "assignment_version": 1,
        "created_by_user_id": 21,
        "updated_by_user_id": 21,
        "created_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
    }


def overview(db):
    return get_data_governance_overview(
        db,
        workspace_id=812,
        can_manage_classifications=True,
        can_manage_retention=False,
    )


def test_coverage_counts_only_eligible_workspace_families_and_existing_assignments():
    db = CoverageSession(
        [
            cat("ASSIGNED_ONE", domain="claims"),
            cat("MISSING_ONE", domain="claims"),
            cat("EXPIRED_ASSIGNED", domain="trading", eligible=False),
            cat("PLATFORM_ONLY", scope="PLATFORM"),
        ],
        [assignment("ASSIGNED_ONE"), assignment("EXPIRED_ASSIGNED")],
    )

    result = overview(db)
    coverage = result["classification_coverage"]

    assert result["workspace_id"] == 812
    assert coverage["eligible_families"] == 2
    assert coverage["classified_families"] == 1
    assert coverage["unclassified_families"] == 1
    assert coverage["coverage_percentage"] == 50.0
    assert coverage["is_complete"] is False
    assert coverage["stored_assignments"] == 2
    assert coverage["assignments_outside_effective_window"] == 1
    assert coverage["unclassified_record_type_codes"] == ["MISSING_ONE"]
    assert {x["product_domain"]: x["coverage_percentage"] for x in coverage["by_product_domain"]} == {
        "claims": 50.0
    }

    states = {x["record_type_code"]: x["classification_status"] for x in result["catalogue"]}
    assert states == {
        "ASSIGNED_ONE": "CLASSIFIED",
        "MISSING_ONE": "UNCLASSIFIED",
        "EXPIRED_ASSIGNED": "ASSIGNED_OUTSIDE_EFFECTIVE_WINDOW",
        "PLATFORM_ONLY": "NOT_WORKSPACE_SCOPED",
    }


def test_catalogue_defaults_never_count_as_assignments_or_coverage():
    db = CoverageSession([cat("NO_ASSIGNMENT")], [])
    result = overview(db)

    item = result["catalogue"][0]
    assert item["default_classification"] == "CONFIDENTIAL"
    assert item["classification_status"] == "UNCLASSIFIED"
    assert result["classifications"] == []
    assert result["classification_coverage"]["classified_families"] == 0
    assert result["classification_coverage"]["unclassified_record_type_codes"] == ["NO_ASSIGNMENT"]
    assert not any("INSERT INTO" in sql.upper() for sql in db.statements)


def test_zero_eligible_families_has_zero_coverage_without_claiming_complete():
    db = CoverageSession([cat("PLATFORM_ONLY", scope="PLATFORM")], [])
    result = overview(db)

    coverage = result["classification_coverage"]
    assert coverage["eligible_families"] == 0
    assert coverage["classified_families"] == 0
    assert coverage["unclassified_families"] == 0
    assert coverage["coverage_percentage"] == 0.0
    assert coverage["is_complete"] is False
    assert coverage["by_product_domain"] == []


def test_assignments_without_active_catalogue_rows_are_reported_but_not_counted():
    db = CoverageSession([cat("ACTIVE_UNCLASSIFIED")], [assignment("RETIRED_CODE")])
    result = overview(db)

    coverage = result["classification_coverage"]
    assert coverage["stored_assignments"] == 1
    assert coverage["assignments_without_active_catalogue_entry"] == 1
    assert coverage["classified_families"] == 0
    assert coverage["unclassified_families"] == 1


def test_coverage_query_remains_workspace_parameterized_and_does_not_read_source_records():
    db = CoverageSession([cat("ONLY_ONE")], [])
    overview(db)

    assignment_queries = [
        (sql, params)
        for sql, params in zip(db.statements, db.parameters)
        if "ttl_dg_classification_assignments_v2" in sql
    ]
    assert len(assignment_queries) == 1
    assert "WHERE workspace_id = :workspace_id" in assignment_queries[0][0]
    assert assignment_queries[0][1]["workspace_id"] == 812
    assert all("adapter_registry" not in sql.lower() for sql in db.statements)
    forbidden = ("broker_connections", "ucs_claims", "v2_evidence_registry", "audit_events")
    assert not any(any(name in sql for name in forbidden) for sql in db.statements)


def test_coverage_is_derived_per_product_domain_without_cross_domain_inflation():
    db = CoverageSession(
        [cat("A1", domain="administration"), cat("A2", domain="administration"), cat("T1", domain="trading")],
        [assignment("A1"), assignment("T1")],
    )
    coverage = overview(db)["classification_coverage"]
    domains = {x["product_domain"]: x for x in coverage["by_product_domain"]}

    assert domains["administration"]["eligible_families"] == 2
    assert domains["administration"]["classified_families"] == 1
    assert domains["administration"]["unclassified_families"] == 1
    assert domains["trading"]["eligible_families"] == 1
    assert domains["trading"]["classified_families"] == 1
    assert domains["trading"]["coverage_percentage"] == 100.0
    assert coverage["coverage_percentage"] == round(200.0 / 3, 1)
