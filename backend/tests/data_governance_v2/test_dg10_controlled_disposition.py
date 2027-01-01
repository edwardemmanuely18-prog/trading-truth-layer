"""DG-10 controlled disposition acceptance contracts."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.data_governance_v2 import (
    DispositionCancelCreate,
    DispositionDecisionCreate,
    DispositionRequestCreate,
)
from app.services.authorization_v2.capabilities import (
    ALL_CAPABILITIES,
    DATA_GOVERNANCE_DISPOSITION_DECIDE,
    DATA_GOVERNANCE_DISPOSITION_EXECUTE,
    DATA_GOVERNANCE_DISPOSITION_REQUEST,
)
from app.services.data_governance_v2 import (
    DispositionConflict,
    DispositionNotEligible,
    assess_disposition_eligibility,
    cancel_disposition_request,
    create_disposition_request,
    decide_disposition_request,
    execute_disposition,
    get_disposition,
    list_dispositions,
)

BACKEND = Path(__file__).resolve().parents[2]
MIGRATION = BACKEND / "app/services/data_governance_v2/sql/014_dg10_controlled_disposition_apply.sql"
SERVICE = BACKEND / "app/services/data_governance_v2/disposition.py"
ROUTES = BACKEND / "app/api/routes/workspace_settings_v2.py"
CAPABILITIES = BACKEND / "app/services/authorization_v2/capabilities.py"
ROUTE_INVENTORY = BACKEND / "app/services/authorization_v2/route_policy_inventory.json"


def test_dg10_request_contract_is_strict_and_idempotent():
    request = DispositionRequestCreate(
        archive_id="b7a0a9ce-8f89-41eb-86ea-8bd20c18d79e",
        idempotency_key="disposition-request-2027-001",
        request_reason="The source record has completed its approved retention period.",
        legal_basis_type="INSTITUTIONAL_POLICY",
        legal_basis_reference="RETENTION-POLICY-2027-01",
    )
    assert request.legal_basis_type == "INSTITUTIONAL_POLICY"
    with pytest.raises(ValidationError):
        DispositionRequestCreate(
            archive_id="b7a0a9ce-8f89-41eb-86ea-8bd20c18d79e",
            idempotency_key="short",
            request_reason="Too short",
            legal_basis_type="LAW",
            legal_basis_reference="x",
        )
    with pytest.raises(ValidationError):
        DispositionRequestCreate(
            archive_id="b7a0a9ce-8f89-41eb-86ea-8bd20c18d79e",
            idempotency_key="disposition-request-2027-001",
            request_reason="This rationale is long enough for validation.",
            legal_basis_type="LAW",
            legal_basis_reference="LAW-2027",
            unexpected=True,
        )


def test_dg10_decision_and_cancellation_contracts_are_bounded():
    assert DispositionDecisionCreate(decision="REJECT", reason="The basis is insufficient.").decision == "REJECT"
    assert DispositionCancelCreate(reason="The request has been withdrawn.").reason.startswith("The request")
    with pytest.raises(ValidationError):
        DispositionDecisionCreate(decision="APPROVE", reason="no")
    with pytest.raises(ValidationError):
        DispositionDecisionCreate(decision="DELETE", reason="An invalid decision.")


def test_dg10_capabilities_are_separate_and_registered_without_default_grants():
    assert {
        DATA_GOVERNANCE_DISPOSITION_REQUEST,
        DATA_GOVERNANCE_DISPOSITION_DECIDE,
        DATA_GOVERNANCE_DISPOSITION_EXECUTE,
    } <= ALL_CAPABILITIES
    source = CAPABILITIES.read_text(encoding="utf-8")
    assert 'DATA_GOVERNANCE_DISPOSITION_REQUEST: Final[str] = "data_governance.disposition.request"' in source
    assert 'DATA_GOVERNANCE_DISPOSITION_DECIDE: Final[str] = "data_governance.disposition.decide"' in source
    assert 'DATA_GOVERNANCE_DISPOSITION_EXECUTE: Final[str] = "data_governance.disposition.execute"' in source
    # Capability registration is intentionally not an automatic profile grant.
    assert "DATA_GOVERNANCE_DISPOSITION_" not in source.split("ALL_CAPABILITIES", 1)[0].split("# Canonical V2 capability vocabulary.", 1)[-1].replace(
        "DATA_GOVERNANCE_DISPOSITION_REQUEST: Final[str] = \"data_governance.disposition.request\"",
        ""
    ).replace(
        "DATA_GOVERNANCE_DISPOSITION_DECIDE: Final[str] = \"data_governance.disposition.decide\"",
        ""
    ).replace(
        "DATA_GOVERNANCE_DISPOSITION_EXECUTE: Final[str] = \"data_governance.disposition.execute\"",
        ""
    )


def test_dg10_service_has_no_generic_delete_or_enabled_executor():
    service = SERVICE.read_text(encoding="utf-8")
    assert "DISPOSITION_ADAPTER_BINDINGS: dict[str, Any] = {}" in service
    assert "source_mutation_performed" in service
    assert "NO_COMPILED_SOURCE_DISPOSITION_ADAPTER" in service
    assert "REVALIDATION_REQUIRED" in service
    assert "FOR UPDATE" in service
    assert "FOR SHARE" not in service or "legal" in service.lower()
    assert "DELETE FROM " not in service.upper()
    assert ".delete(" not in service
    execute = service.split("def execute_disposition(", 1)[1].split("\n\n__all__", 1)[0]
    assert "source_mutation_performed\": False" in execute
    assert "SQL DELETE" in execute or "SQL DELETE" in service


def test_dg10_migration_enforces_rls_actor_separation_and_immutable_receipts():
    sql = MIGRATION.read_text(encoding="utf-8")
    for relation in (
        "ttl_dg_disposition_adapters_v2",
        "ttl_dg_dispositions_v2",
        "ttl_dg_disposition_events_v2",
    ):
        assert f"CREATE TABLE public.{relation}" in sql
        assert f"ALTER TABLE public.{relation} ENABLE ROW LEVEL SECURITY" in sql
        assert f"ALTER TABLE public.{relation} FORCE ROW LEVEL SECURITY" in sql
    assert "BEFORE UPDATE OR DELETE ON public.ttl_dg_disposition_events_v2" in sql
    assert "BEFORE TRUNCATE ON public.ttl_dg_disposition_events_v2" in sql
    assert "requested_by_user_id" in sql and "decided_by_user_id" in sql and "executed_by_user_id" in sql
    assert "requested_by_user_id<>COALESCE(decided_by_user_id,-1)" in sql
    assert "v_actor IN (OLD.requested_by_user_id,OLD.decided_by_user_id)" in sql
    assert "LOCK TABLE public.ttl_dg_legal_holds_v2 IN SHARE MODE" in sql
    assert "status IN ('ACTIVE','RELEASE_PENDING')" in sql
    assert "archive_status<>'VERIFIED'" in sql
    assert "inventory_consistency<>'STABLE'" in sql
    assert "e.retention_mode='FIXED_PERIOD'" in sql
    assert "e.record_status='EXPIRY_REACHED'" in sql
    assert "c.record_status='EXPIRY_REACHED'" in sql
    assert "approval_expires_at<=clock_timestamp()" in sql
    assert "affected_rows=1" in sql
    assert "GRANT DELETE" not in sql.upper()
    assert "INSERT INTO public.ttl_dg_disposition_adapters_v2" not in sql
    assert "DELETE FROM " not in sql.upper()


def test_dg10_routes_have_distinct_capabilities_and_inventory_is_reconciled():
    source = ROUTES.read_text(encoding="utf-8")
    assert "DATA_GOVERNANCE_DISPOSITION_REQUEST" in source
    assert "DATA_GOVERNANCE_DISPOSITION_DECIDE" in source
    assert "DATA_GOVERNANCE_DISPOSITION_EXECUTE" in source
    for operation in (
        "read_workspace_disposition_eligibility",
        "read_workspace_dispositions",
        "read_workspace_disposition",
        "post_workspace_disposition_request",
        "post_workspace_disposition_decision",
        "post_workspace_disposition_cancel",
        "post_workspace_disposition_execute",
    ):
        assert f"def {operation}(" in source

    inventory = json.loads(ROUTE_INVENTORY.read_text(encoding="utf-8"))
    expected = {
        ("GET", "/api/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/eligibility/{archive_id}"),
        ("GET", "/api/workspaces/{workspace_id}/settings/v2/data-governance/dispositions"),
        ("GET", "/api/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/{disposition_id}"),
        ("POST", "/api/workspaces/{workspace_id}/settings/v2/data-governance/dispositions"),
        ("POST", "/api/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/{disposition_id}/decision"),
        ("POST", "/api/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/{disposition_id}/cancel"),
        ("POST", "/api/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/{disposition_id}/execute"),
    }
    observed = {(row["method"], row["path"]) for row in inventory["routes"]}
    assert expected <= observed
    assert inventory["router_registration_count"] == 66
    assert inventory["route_registration_count"] == len(inventory["routes"])
    assert inventory["unique_method_path_count"] == len(observed)
    assert inventory["route_registration_count"] == 812
    assert inventory["unique_method_path_count"] == 808


def test_dg10_public_service_contract_is_exported():
    assert callable(assess_disposition_eligibility)
    assert callable(create_disposition_request)
    assert callable(list_dispositions)
    assert callable(get_disposition)
    assert callable(decide_disposition_request)
    assert callable(cancel_disposition_request)
    assert callable(execute_disposition)
    assert issubclass(DispositionConflict, RuntimeError)
    assert issubclass(DispositionNotEligible, DispositionConflict)
