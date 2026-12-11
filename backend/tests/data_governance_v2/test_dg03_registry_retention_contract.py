from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.data_governance_v2 import (
    DataGovernanceClassificationUpdate,
    RetentionPolicyCreate,
    RetentionPolicyVersionCreate,
)
from app.services.authorization_v2.capabilities import (
    DATA_GOVERNANCE_READ,
    DATA_GOVERNANCE_CLASSIFICATION_MANAGE,
    DATA_GOVERNANCE_RETENTION_MANAGE,
    ALL_CAPABILITIES,
)
from app.services.authorization_v2.member_access_resolver import capabilities_for_domain_access

BACKEND = Path(__file__).resolve().parents[2]
SQL_APPLY = BACKEND / "app/services/data_governance_v2/sql/002_dg03_apply.sql"


def test_governance_capabilities_are_registered_and_domain_scoped():
    assert {DATA_GOVERNANCE_READ, DATA_GOVERNANCE_CLASSIFICATION_MANAGE, DATA_GOVERNANCE_RETENTION_MANAGE} <= ALL_CAPABILITIES
    read = capabilities_for_domain_access({"administration": "read_only"})
    operating = capabilities_for_domain_access({"administration": "operating"})
    assert DATA_GOVERNANCE_READ in read
    assert DATA_GOVERNANCE_CLASSIFICATION_MANAGE not in read
    assert DATA_GOVERNANCE_RETENTION_MANAGE not in read
    assert DATA_GOVERNANCE_CLASSIFICATION_MANAGE in operating
    assert DATA_GOVERNANCE_RETENTION_MANAGE in operating


def test_classification_requires_reason_and_version():
    with pytest.raises(ValidationError):
        DataGovernanceClassificationUpdate(classification_level="RESTRICTED", rationale="Because", change_reason="Reason")
    payload = DataGovernanceClassificationUpdate(
        expected_version=0,
        classification_level="CONFIDENTIAL",
        sensitivity_level="CONFIDENTIAL",
        rationale="Contains non-public institutional records",
        change_reason="Initial workspace classification",
    )
    assert payload.expected_version == 0
    assert payload.sensitivity_level == "CONFIDENTIAL"


def test_fixed_period_policy_requires_explicit_days_and_basis():
    with pytest.raises(ValidationError):
        RetentionPolicyCreate(
            policy_key="trading-records",
            record_type_code="TRADING_RECORD",
            policy_name="Trading records",
            retention_mode="FIXED_PERIOD",
            retention_start_event="RECORD_CREATED",
            basis_type="INSTITUTIONAL_POLICY",
            basis_reference="Policy 7",
            change_reason="Initial draft policy",
        )
    payload = RetentionPolicyCreate(
        policy_key="trading-records",
        record_type_code="TRADING_RECORD",
        policy_name="Trading records",
        retention_mode="FIXED_PERIOD",
        retention_period_days=3650,
        retention_start_event="RECORD_FINALIZED",
        basis_type="INSTITUTIONAL_POLICY",
        basis_reference="Approved records policy section 7",
        change_reason="Initial draft policy",
    )
    assert payload.retention_period_days == 3650


def test_indefinite_policy_rejects_fixed_duration():
    with pytest.raises(ValidationError):
        RetentionPolicyCreate(
            policy_key="investigation-records",
            record_type_code="INVESTIGATION_CASE",
            policy_name="Investigation records",
            retention_mode="INDEFINITE",
            retention_period_days=365,
            retention_start_event="CASE_CLOSED",
            basis_type="LAW",
            basis_reference="Reference not yet finalized",
            change_reason="Draft for review",
        )


def test_retention_effective_from_requires_explicit_timezone():
    base = {
        "policy_name": "Timezone-aware policy",
        "retention_mode": "INDEFINITE",
        "retention_start_event": "RECORD_FINALIZED",
        "basis_type": "CONTRACT",
        "basis_reference": "Contract clause 11",
        "change_reason": "Timezone validation test",
    }
    with pytest.raises(ValidationError):
        RetentionPolicyCreate(
            policy_key="timezone-policy",
            record_type_code="TRADING_RECORD",
            effective_from="2026-11-30T12:00:00",
            **base,
        )
    payload = RetentionPolicyCreate(
        policy_key="timezone-policy",
        record_type_code="TRADING_RECORD",
        effective_from="2026-11-30T12:00:00+03:00",
        **base,
    )
    assert payload.effective_from is not None and payload.effective_from.utcoffset() is not None


def test_policy_version_requires_explicit_latest_version():
    with pytest.raises(ValidationError):
        RetentionPolicyVersionCreate(
            policy_name="Trading records successor",
            retention_mode="INDEFINITE",
            retention_start_event="RECORD_FINALIZED",
            basis_type="CONTRACT",
            basis_reference="Contract clause 11",
            change_reason="Successor draft",
        )


def test_apply_sql_has_restrictive_workspace_fks_and_no_runtime_delete_grants():
    sql = SQL_APPLY.read_text(encoding="utf-8").upper()
    assert sql.count("ON DELETE RESTRICT") >= 4
    assert "FOR DELETE TO TTL_APP_RUNTIME" not in sql
    assert "GRANT DELETE" not in sql
    assert "GRANT TRUNCATE" not in sql
    assert "GRANT INSERT (" in sql
    assert "GRANT UPDATE (" in sql
    assert "ON TABLE PUBLIC.TTL_DG_CLASSIFICATION_ASSIGNMENTS_V2 TO TTL_APP_RUNTIME" in sql
    assert "ON TABLE PUBLIC.TTL_DG_RETENTION_POLICY_VERSIONS_V2 TO TTL_APP_RUNTIME" in sql
    assert "STATUS = 'DRAFT'" in sql
    assert "CONSTRAINT UQ_TTL_DG_POLICY_VERSION UNIQUE (WORKSPACE_ID, POLICY_ID, VERSION_NUMBER)" in sql
    service = (BACKEND / "app/services/data_governance_v2/service.py").read_text(encoding="utf-8")
    successor_service = service.split("def create_retention_policy_version(", 1)[1]
    assert "FOR UPDATE" not in successor_service
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "TTL.WORKSPACE_ID" in sql


def test_no_governance_physical_deletion_or_retention_worker_routes_are_exposed():
    import re

    route_source = (BACKEND / "app/api/routes/workspace_settings_v2.py").read_text(encoding="utf-8")
    declared = {
        (method.upper(), path)
        for method, path in re.findall(r"@router\.(get|put|post|delete)\(\s*['\"]([^'\"]+)['\"]", route_source)
    }
    assert ("GET", "/workspaces/{workspace_id}/settings/v2/data-governance/overview") in declared
    assert ("PUT", "/workspaces/{workspace_id}/settings/v2/data-governance/classifications/{record_type_code}") in declared
    assert ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies") in declared
    assert ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies/{policy_id}/versions") in declared
    assert not any(method == "DELETE" and "data-governance" in path for method, path in declared)


def test_account_and_platform_record_families_are_not_workspace_assignable():
    sql = SQL_APPLY.read_text(encoding="utf-8")
    assert "scope_kind varchar(24) NOT NULL DEFAULT 'WORKSPACE'" in sql
    assert "ck_ttl_dg_classification_scope CHECK (scope_kind = 'WORKSPACE')" in sql
    assert "ck_ttl_dg_policy_scope CHECK (scope_kind = 'WORKSPACE')" in sql
    assert "'ACCOUNT_SECURITY_EVENT'" in sql and "'ACCOUNT_SECURITY'" in sql
    assert "'PLATFORM_AUDIT_EVENT'" in sql and "'PLATFORM'" in sql
    service_path = BACKEND / "app/services/data_governance_v2/service.py"
    service = service_path.read_text(encoding="utf-8")
    assert "cannot be assigned from workspace settings" in service
    assert "cannot receive a workspace retention policy" in service


def test_runtime_role_never_receives_governance_delete_or_ddl_rights():
    sql = SQL_APPLY.read_text(encoding="utf-8").upper()
    assert "GRANT DELETE" not in sql
    assert "GRANT TRUNCATE" not in sql
    assert "GRANT ALL PRIVILEGES" not in sql
    assert "GRANT CREATE ON SCHEMA" not in sql
    assert "GEN_RANDOM_UUID()" in sql
    assert "SENSITIVITY_LEVEL" in sql
    assert "CREATED_BY_USER_ID = NULLIF(CURRENT_SETTING('TTL.USER_ID'" in sql


@pytest.mark.parametrize("operation", ["classification", "retention"])
def test_catalogue_scope_lookups_use_mapping_results_for_sqlalchemy_rows(monkeypatch, operation):
    """PostgreSQL/SQLAlchemy Row objects require .mappings() for string-key lookup."""
    from sqlalchemy import create_engine, text
    from app.services.data_governance_v2 import service as dg_service

    engine = create_engine("sqlite://")
    connection = engine.connect()
    policy_id = "7d5e77a3-9f31-4d9a-9e0b-2d3b8d82bc21"

    class FakeSession:
        def __init__(self):
            self.committed = False
            self.rolled_back = False

        def execute(self, statement, params=None):
            sql = str(statement)
            params = params or {}
            if "FOR UPDATE" in sql:
                return connection.execute(text(
                    "SELECT 1 AS assignment_version WHERE 1 = 0"
                ))
            if "FROM public.ttl_dg_record_catalogue_v2" in sql:
                if operation == "classification":
                    return connection.execute(text(
                        "SELECT :record_type_code AS record_type_code, "
                        "'WORKSPACE' AS scope_kind, TRUE AS is_currently_effective"
                    ), {"record_type_code": params["record_type_code"]})
                return connection.execute(text(
                    "SELECT 'WORKSPACE' AS scope_kind, TRUE AS is_currently_effective"
                ))
            if "INSERT INTO public.ttl_dg_classification_assignments_v2" in sql:
                return connection.execute(text("""
                    SELECT :record_type_code AS record_type_code,
                           :classification_level AS classification_level,
                           :sensitivity_level AS sensitivity_level,
                           :rationale AS rationale,
                           :legal_basis_reference AS legal_basis_reference,
                           1 AS assignment_version,
                           :actor_user_id AS created_by_user_id,
                           :actor_user_id AS updated_by_user_id,
                           '2026-11-30T00:00:00Z' AS created_at,
                           '2026-11-30T00:00:00Z' AS updated_at
                """), params)
            if "INSERT INTO public.ttl_dg_retention_policies_v2" in sql:
                return connection.execute(text("""
                    SELECT :policy_id AS policy_id,
                           :policy_key AS policy_key,
                           :record_type_code AS record_type_code,
                           '2026-11-30T00:00:00Z' AS created_at
                """), {**params, "policy_id": policy_id})
            if "INSERT INTO public.ttl_dg_retention_policy_versions_v2" in sql:
                return connection.execute(text("""
                    SELECT '7d5e77a3-9f31-4d9a-9e0b-2d3b8d82bc22' AS policy_version_id,
                           :policy_id AS policy_id,
                           :version_number AS version_number,
                           :policy_name AS policy_name,
                           :policy_description AS policy_description,
                           :retention_mode AS retention_mode,
                           :retention_period_days AS retention_period_days,
                           :retention_start_event AS retention_start_event,
                           :basis_type AS basis_type,
                           :basis_reference AS basis_reference,
                           :basis_description AS basis_description,
                           'DRAFT' AS status,
                           :effective_from AS effective_from,
                           :change_reason AS change_reason,
                           :actor_user_id AS created_by_user_id,
                           '2026-11-30T00:00:00Z' AS created_at
                """), {**params, "policy_id": str(params["policy_id"])})
            raise AssertionError(f"Unexpected DG-03 SQL in test double: {sql}")

        def commit(self):
            self.committed = True

        def rollback(self):
            self.rolled_back = True

    db = FakeSession()
    monkeypatch.setattr(dg_service, "log_audit_event", lambda *args, **kwargs: None)

    try:
        if operation == "classification":
            result = dg_service.update_record_classification(
                db,
                workspace_id=1,
                actor_user_id=7,
                record_type_code="INSTITUTIONAL_PROFILE",
                expected_version=0,
                classification_level="CONFIDENTIAL",
                sensitivity_level="CONFIDENTIAL",
                rationale="Synthetic acceptance test rationale.",
                legal_basis_reference=None,
                change_reason="DG-03 SQLAlchemy Row mapping regression test.",
            )
            assert result["record_type_code"] == "INSTITUTIONAL_PROFILE"
            assert result["assignment_version"] == 1
        else:
            result = dg_service.create_retention_policy(
                db,
                workspace_id=1,
                actor_user_id=7,
                payload={
                    "policy_key": "dg03-row-mapping-regression",
                    "record_type_code": "INSTITUTIONAL_PROFILE",
                    "policy_name": "DG-03 row mapping regression",
                    "policy_description": "Synthetic test only.",
                    "retention_mode": "FIXED_PERIOD",
                    "retention_period_days": 365,
                    "retention_start_event": "RECORD_CREATED",
                    "basis_type": "INSTITUTIONAL_POLICY",
                    "basis_reference": None,
                    "basis_description": "Synthetic test basis.",
                    "effective_from": None,
                    "change_reason": "DG-03 SQLAlchemy Row mapping regression test.",
                },
            )
            assert result["policy_id"] == policy_id
            assert result["status"] == "DRAFT"
        assert db.committed is True
        assert db.rolled_back is False
    finally:
        connection.close()
        engine.dispose()




def test_overview_returns_workspace_scoped_append_only_retention_version_history():
    from app.services.data_governance_v2.service import get_data_governance_overview

    class Result:
        def __init__(self, rows):
            self.rows = rows

        def mappings(self):
            return self

        def all(self):
            return self.rows

    class FakeSession:
        def __init__(self):
            self.history_sql = ""
            self.history_params = None

        def execute(self, statement, params=None):
            sql = str(statement)
            if "FROM public.ttl_dg_record_catalogue_v2" in sql:
                return Result([])
            if "FROM public.ttl_dg_classification_assignments_v2" in sql:
                return Result([])
            if "WITH version_lifecycle AS (" in sql:
                self.history_sql = sql
                self.history_params = params
                return Result([{
                    "policy_id": "10000000-0000-4000-8000-000000000001",
                    "policy_key": "institutional-records",
                    "record_type_code": "INSTITUTIONAL_PROFILE",
                    "version_number": 2,
                    "policy_name": "Institutional records",
                    "policy_description": "Draft only.",
                    "retention_mode": "FIXED_PERIOD",
                    "retention_period_days": 366,
                    "retention_start_event": "RECORD_CREATED",
                    "basis_type": "INSTITUTIONAL_POLICY",
                    "basis_reference": "Test policy reference",
                    "basis_description": None,
                    "status": "DRAFT",
                    "lifecycle_status": "DRAFT",
                    "policy_version_id": "20000000-0000-4000-8000-000000000002",
                    "submission_id": None,
                    "decision_id": None,
                    "active_policy_version_id": None,
                    "active_version_number": None,
                    "active_since": None,
                    "effective_from": None,
                    "created_by_user_id": 7,
                    "created_at": "2026-12-02T10:00:00+00:00",
                    "versions": [
                        {
                            "policy_version_id": "20000000-0000-4000-8000-000000000002",
                            "version_number": 2,
                            "policy_name": "Institutional records",
                            "retention_mode": "FIXED_PERIOD",
                            "retention_period_days": 366,
                            "status": "DRAFT",
                            "change_reason": "Updated duration for review.",
                            "created_at": "2026-12-02T10:00:00+00:00",
                        },
                        {
                            "policy_version_id": "20000000-0000-4000-8000-000000000001",
                            "version_number": 1,
                            "policy_name": "Institutional records",
                            "retention_mode": "FIXED_PERIOD",
                            "retention_period_days": 365,
                            "status": "DRAFT",
                            "change_reason": "Initial draft for review.",
                            "created_at": "2026-12-01T10:00:00+00:00",
                        },
                    ],
                }])
            raise AssertionError(f"Unexpected Data Governance overview query: {sql}")

    db = FakeSession()
    result = get_data_governance_overview(
        db,
        workspace_id=812,
        can_manage_classifications=False,
        can_manage_retention=False,
    )

    policy = result["retention_policies"][0]
    assert result["workspace_id"] == 812
    assert policy["version_number"] == 2
    assert [item["version_number"] for item in policy["versions"]] == [2, 1]
    assert [item["retention_period_days"] for item in policy["versions"]] == [366, 365]
    assert all(item["status"] == "DRAFT" for item in policy["versions"])
    assert policy["lifecycle_status"] == "DRAFT"
    assert policy["active_policy_version_id"] is None
    assert db.history_params == {"workspace_id": 812}
    assert "WHERE p.workspace_id = :workspace_id" in db.history_sql
    assert "ORDER BY version_number DESC" in db.history_sql
    assert "ttl_dg_retention_policy_submissions_v2" in db.history_sql
    assert "ttl_dg_retention_policy_decisions_v2" in db.history_sql
    assert "ttl_dg_retention_policy_activation_events_v2" in db.history_sql
