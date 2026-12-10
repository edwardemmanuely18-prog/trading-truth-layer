from __future__ import annotations

from pathlib import Path

from app.services.notifications_v2.candidate_registry_05g3c.validator import (
    load_registry,
    validate_registry,
    validate_repository_inventory,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def test_candidate_registry_schema_and_governance_invariants():
    registry = load_registry()
    assert validate_registry(registry) == []


def test_shipped_json_schema_is_present_and_constrains_non_runtime_state():
    from app.services.notifications_v2.candidate_registry_05g3c.validator import validate_schema_document
    assert validate_schema_document() == []


def test_candidate_registry_and_local_source_inventories_match_report_only():
    registry = load_registry()
    assert validate_repository_inventory(BACKEND_ROOT, registry) == []


def test_registry_remains_candidate_only_and_non_activating():
    registry = load_registry()
    assert registry["is_frozen"] is False
    assert registry["effective_for_runtime"] is False
    assert registry["runtime_enforcement_mode"] == "report_only"
    assert registry["implementation_change_authorized"] is False
    assert registry["database_change_authorized"] is False
    assert registry["projector_enabled"] is False
    assert registry["email_delivery_activation_authorized"] is False
    assert registry["realtime_02c_02d_activation_authorized"] is False
    assert registry["legacy_v1_modification_authorized"] is False


def test_three_observed_noncanonical_events_are_not_active_and_are_preserved():
    registry = load_registry()
    rows = registry["observed_noncanonical"]
    assert {row["event_type"] for row in rows} == {
        "CLAIM_APPROVAL_RECORDED",
        "PROVIDER_SOURCE_CONTEXT_CREATED",
        "PROVIDER_SOURCE_CONTEXT_DISCOVERY_UPDATED",
    }
    assert all(row["canonical_active_allowlist_member"] is False for row in rows)
    assert all(row["existing_emitter_must_remain_unchanged_in_05g3c"] is True for row in rows)


def test_direct_and_outbox_delivery_paths_are_disjoint_and_exactly_scoped():
    registry = load_registry()
    inventory = registry["delivery_path_inventory"]
    outbox = {row["source_event_type"] for row in inventory["source_outbox_projector"]["events"]}
    direct = {row["source_event_type"] for row in inventory["direct_receipt_enqueue"]["events"]}
    assert len(outbox) == 8
    assert len(direct) == 18
    assert not outbox.intersection(direct)
    assert inventory["source_outbox_projector"]["runtime_enabled"] is False


def test_iean_and_membership_recipient_safety_defaults_are_fail_closed():
    registry = load_registry()
    controls = registry["policy_controls"]["recipients"]
    assert "request owner only" in controls["iean"].lower()
    assert "fail-closed" in controls["iean"].lower()
    assert controls["browser_supplied_recipient_ids_or_emails_allowed"] is False
    assert controls["external_iean_participant_recipients_allowed"] is False
    wm = [x for x in registry["catalogue_disposition_overlay"] if x["catalogue_id"].startswith("WM-")]
    assert len(wm) == 4
    assert all(x["recipient_resolution_assessment"]["event_time_sealed_snapshot_required"] for x in wm)
    assert all(x["recipient_resolution_assessment"]["authorization_v2_revalidation_required"] for x in wm)


def test_request_scoped_fallbacks_do_not_claim_cross_request_retry_guarantees():
    registry = load_registry()
    controls = registry["policy_controls"]["idempotency"]
    assert controls["provider_connections_cross_request_retry_guarantee"] is False
    assert controls["provider_reporting_cross_request_retry_guarantee"] is False
    assert controls["global_exactly_once_claim_authorized"] is False
    for row in registry["catalogue_disposition_overlay"]:
        if row["catalogue_id"].startswith("PC-"):
            assert row["idempotency_assessment"]["request_uuid_fallback_cross_request_retry_guarantee"] is False
        if row["catalogue_id"].startswith("PR-"):
            assert row["idempotency_assessment"]["session_or_request_uuid_fallback_cross_request_retry_guarantee"] is False


def test_psc_semantic_mismatch_is_not_mapped_to_catalogue_alias_or_critical():
    registry = load_registry()
    psc = [x for x in registry["catalogue_disposition_overlay"] if x["catalogue_id"].startswith("PSC-")]
    assert len(psc) == 3
    assert all(x["compatibility_overlay"]["event_alias_state"] == "NOT_APPROVED_SEMANTIC_MISMATCH" for x in psc)
    severity = registry["policy_controls"]["severity"]
    assert severity["critical_requires_source_owned_immediate_response_rationale"] is True
    assert severity["infer_critical_from_generic_state_change"] is False
    assert severity["psc_critical_mapping_approved"] is False


def test_temporal_trust_required_event_is_retained_but_completion_is_deferred():
    registry = load_registry()
    rows = {x["catalogue_id"]: x for x in registry["catalogue_disposition_overlay"]}
    assert rows["TT-001"]["candidate_status"] == "CANDIDATE_ALIAS_VALIDATION_REQUIRED"
    assert rows["TT-001"]["compatibility_overlay"]["runtime_alias_active"] is False
    assert rows["TT-002"]["candidate_status"] == "DEFERRED_NO_PERSISTED_COMPLETION_EVENT"


def test_conditional_market_environment_state_events_are_not_promoted():
    registry = load_registry()
    rows = {x["catalogue_id"]: x for x in registry["catalogue_disposition_overlay"]}
    for catalogue_id in ("ME-003", "ME-004"):
        assert rows[catalogue_id]["candidate_status"] == "CONDITIONAL_NOT_ACTIVE_UNTIL_SOURCE_STATE_EXISTS"
        assert rows[catalogue_id]["runtime_eligible"] is False


def test_missing_implementation_is_not_mislabelled_as_a_logical_alias():
    registry = load_registry()
    rows = {x["catalogue_id"]: x for x in registry["catalogue_disposition_overlay"]}
    for catalogue_id in ("EA-001", "ER-001", "IEC-001", "IIS-001"):
        assert rows[catalogue_id]["compatibility_overlay"]["source_domain_alias_state"] == "NO_CURRENT_TECHNICAL_SOURCE_IMPLEMENTATION"
        assert rows[catalogue_id]["compatibility_overlay"]["entity_alias_state"] == "NO_CURRENT_TECHNICAL_ENTITY_IMPLEMENTATION"


def test_freeze_gate_13_remains_blocked():
    registry = load_registry()
    gate = next(x for x in registry["freeze_gate_statuses"] if x["gate_id"] == "GATE-13")
    assert gate["status_after_05G_3C"] == "BLOCKED_FORMAL_FREEZE_PENDING_TECHNICAL_CLOSEOUT"
