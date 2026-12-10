from __future__ import annotations

from pathlib import Path


def test_approved_iec_external_operation_has_exact_post_contract():
    from app.services.api_clients_v2.operation_registry import (
        IEC_GENERAL_ACQUISITION_CREATE,
        get_external_api_operation,
    )

    operation = get_external_api_operation("iec.general_acquisition.create")
    assert operation is IEC_GENERAL_ACQUISITION_CREATE
    assert operation.http_method == "POST"
    assert operation.capability == "evidence.acquisition.manage"
    assert operation.billable_api_request is True
    assert operation.route_path.startswith("/api/external/v2/workspaces/{workspace_id}/")


def test_human_and_external_routes_delegate_to_one_shared_use_case():
    backend = Path(__file__).resolve().parents[1]
    human = (backend / "app/api/routes/iec_general_acquisition.py").read_text(encoding="utf-8")
    external = (backend / "app/api/routes/external_iec_general_acquisition.py").read_text(encoding="utf-8")
    use_case = (backend / "app/services/institutional_evidence_connectivity/general_acquisition_use_case.py").read_text(encoding="utf-8")

    assert "execute_general_institutional_source_evidence(" in human
    assert "execute_general_institutional_source_evidence(" in external
    assert "def execute_general_institutional_source_evidence(" in use_case
    assert "require_route_policy(\"iec.general_acquisition\")" in human
    assert "require_v2_capability_and_optional_entitlement" in human
    assert "require_api_client_operation(IEC_GENERAL_ACQUISITION_CREATE.operation_key)" in external
    assert "with_api_client_workspace_rls_context" in external


def test_external_router_remains_unmounted_until_acceptance_gates_pass():
    backend = Path(__file__).resolve().parents[1]
    main = (backend / "app/main.py").read_text(encoding="utf-8")
    external = (backend / "app/api/routes/external_iec_general_acquisition.py").read_text(encoding="utf-8")

    assert "external_iec_general_acquisition" not in main
    assert "NOT included by app.main" in external
    assert "inbound request metering" in external
    # Normalize formatting so wrapped docstrings remain equivalent to the gate text.
    external_normalized = " ".join(external.split())
    assert "provider-attempt outbox integration" in external_normalized


def test_api_client_uses_distinct_idempotency_namespace_without_changing_human_ids():
    from app.services.institutional_evidence_connectivity.general_acquisition_use_case import _stable_ids

    human = _stable_ids(41, "profile-a", "connection-a", "same-key")
    human_repeat = _stable_ids(41, "profile-a", "connection-a", "same-key")
    client_a = _stable_ids(41, "profile-a", "connection-a", "same-key", api_client_id="client-a")
    client_a_repeat = _stable_ids(41, "profile-a", "connection-a", "same-key", api_client_id="client-a")
    client_b = _stable_ids(41, "profile-a", "connection-a", "same-key", api_client_id="client-b")

    assert human == human_repeat
    assert client_a == client_a_repeat
    assert human != client_a
    assert client_a != client_b


def test_use_case_preserves_fail_closed_source_grant_and_transport_guards():
    backend = Path(__file__).resolve().parents[1]
    source = (backend / "app/services/institutional_evidence_connectivity/general_acquisition_use_case.py").read_text(encoding="utf-8")
    required = (
        "ensure_acquisition_adapter_access(",
        "ensure_connection_test_proof_fresh(",
        "_require_runtime_scope(",
        "_select_source_grant(",
        "general_source_acquisition_binding_for(",
        "normalize_base_url(",
        "SQLAlchemyIECCheckpointRepository(",
        "runtime.plan_acquisition(",
        "runtime.acquire(",
        "TemporalTrustService(db).record_event(",
    )
    for anchor in required:
        assert anchor in source, anchor


def test_api_client_context_disables_loopback_ui_shortcuts():
    backend = Path(__file__).resolve().parents[1]
    source = (backend / "app/services/institutional_evidence_connectivity/general_acquisition_use_case.py").read_text(encoding="utf-8")
    assert "local_ui_request = (api_client_id is None) and _is_local_loopback_operator_request" in source
    assert "api_client_id=api_client_id" in source



def test_legacy_route_module_reexports_temporal_receipt_helper():
    # Existing callers import this helper from the route module. Keep that
    # compatibility surface while its implementation lives in the shared use case.
    from app.api.routes.iec_general_acquisition import _is_new_source_metric_registry_receipt as legacy_helper
    from app.services.institutional_evidence_connectivity.general_acquisition_use_case import (
        _is_new_source_metric_registry_receipt as shared_helper,
    )

    assert legacy_helper is shared_helper
