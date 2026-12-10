from __future__ import annotations

from app.services.data_governance_v2.adapter_registry import (
    get_adapter_contract_for_test,
    get_adapter_contract_metadata,
)


def test_investigation_case_contract_matches_composite_workspace_case_identity():
    contract = get_adapter_contract_for_test("INVESTIGATION_CASE")
    assert contract is not None

    mapping = get_adapter_contract_metadata(
        record_type_code="INVESTIGATION_CASE",
        source_adapter_key=contract.source_adapter_key,
        source_entity_kind=contract.source_entity_kind,
        scope_kind="WORKSPACE",
        adapter_contract_version=contract.contract_version,
    )

    assert mapping["mapping_status"] == "MAPPED_METADATA_ONLY"
    assert mapping["binding_status"] == "MATCH"
    assert mapping["activation_enabled"] is False

    case = next(
        relation for relation in mapping["source_relations"]
        if relation["relation_name"] == "ttl_investigation_cases_v2"
    )
    assert case["role"] == "ROOT"
    assert case["record_key"] == ["workspace_id", "investigation_id"]
    assert "workspace_id = authorized_workspace_id" in case["scope_rule"]
    assert "Unique: (workspace_id, investigation_id)" in case["evidence"]

    events = next(
        relation for relation in mapping["source_relations"]
        if relation["relation_name"] == "ttl_investigation_events_v2"
    )
    assert events["role"] == "SUPPORT"
    assert "workspace_id = authorized_workspace_id" in events["scope_rule"]
    assert "validated composite FK" in events["scope_rule"]
    assert any(
        "(workspace_id, investigation_id) -> ttl_investigation_cases_v2" in item
        and "ON DELETE CASCADE" in item
        for item in events["evidence"]
    )

    # Registry remains descriptive metadata only: no SQL execution or activation.
    assert all("payload" not in field.lower() for relation in mapping["source_relations"]
               for field in relation["projection_fields"])
