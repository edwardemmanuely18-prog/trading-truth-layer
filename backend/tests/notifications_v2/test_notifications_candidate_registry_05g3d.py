from pathlib import Path

from app.services.notifications_v2.candidate_registry_05g3d.audit import (
    V01_REL, V02_REL, SCHEMA_REL, _load, validate,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def test_v02_candidate_and_source_contracts_validate_offline():
    assert validate(BACKEND_ROOT) == []


def test_v01_candidate_is_preserved_and_v02_is_a_separate_version():
    old = _load(BACKEND_ROOT / V01_REL)
    new = _load(BACKEND_ROOT / V02_REL)
    assert old["registry_version"] == "0.1.0-candidate"
    assert new["registry_version"] == "0.2.0-candidate"
    assert old["candidate_id"] != new["candidate_id"]
    assert new["source_basis"]["derived_from_candidate_v0_1_sha256"]
    assert new["is_frozen"] is False and old["is_frozen"] is False


def test_only_two_source_domain_alias_metadata_values_are_corrected():
    old = _load(BACKEND_ROOT / V01_REL)
    new = _load(BACKEND_ROOT / V02_REL)
    old_rows = {x["catalogue_id"]: x for x in old["catalogue_disposition_overlay"]}
    new_rows = {x["catalogue_id"]: x for x in new["catalogue_disposition_overlay"]}
    for cid in ("AD-001", "AD-002"):
        assert old_rows[cid]["compatibility_overlay"]["source_domain_alias_state"] == "PRESERVE_LOGICAL_DOMAIN_ALIAS_PENDING_ONE_TO_ONE_VALIDATION"
        assert new_rows[cid]["compatibility_overlay"]["source_domain_alias_state"] == "NOT_REQUIRED_EXACT_MATCH"
    for cid in set(old_rows) - {"AD-001", "AD-002"}:
        assert old_rows[cid]["compatibility_overlay"] == new_rows[cid]["compatibility_overlay"]


def test_administration_iean_domain_is_exact_while_workspace_membership_domain_remains_aliased():
    registry = _load(BACKEND_ROOT / V02_REL)
    rows = {x["catalogue_id"]: x for x in registry["catalogue_disposition_overlay"]}
    for cid in ("AD-001", "AD-002"):
        assert rows[cid]["current_implementation_evidence"]["source_domain_alignment"] == "MATCH"
        assert rows[cid]["compatibility_overlay"]["logical_source_domain_02a"] == "administration"
        assert rows[cid]["compatibility_overlay"]["source_domain_alias_state"] == "NOT_REQUIRED_EXACT_MATCH"
    for cid in ("WM-001", "WM-002", "WM-003", "WM-004"):
        assert rows[cid]["current_implementation_evidence"]["source_domain_alignment"] == "MISMATCH"
        assert rows[cid]["compatibility_overlay"]["source_domain_alias_state"] == "PRESERVE_LOGICAL_DOMAIN_ALIAS_PENDING_ONE_TO_ONE_VALIDATION"


def test_json_schema_pins_v02_candidate_version_and_non_runtime_state():
    schema = _load(BACKEND_ROOT / SCHEMA_REL)
    assert schema["properties"]["registry_version"]["const"] == "0.2.0-candidate"
    registry = _load(BACKEND_ROOT / V02_REL)
    assert registry["is_frozen"] is False
    assert registry["effective_for_runtime"] is False
    assert registry["runtime_enforcement_mode"] == "report_only"
    assert registry["projector_enabled"] is False
    assert registry["database_change_authorized"] is False
    assert registry["email_delivery_activation_authorized"] is False
    assert registry["realtime_02c_02d_activation_authorized"] is False
    assert registry["legacy_v1_modification_authorized"] is False


def test_eight_outbox_contracts_are_unchanged_and_exact():
    from app.services.notifications_v2.candidate_registry_05g3c.validator import extract_projector_event_contracts
    actual = extract_projector_event_contracts(BACKEND_ROOT / "app/services/notifications_v2/source_projector/eligibility.py")
    assert len(actual) == 8
    registry = _load(BACKEND_ROOT / V02_REL)
    candidate = {(x["source_domain"], x["source_event_type"]) for x in registry["delivery_path_inventory"]["source_outbox_projector"]["events"]}
    assert actual == candidate


def test_direct_publisher_inventory_remains_18_codes_and_unchanged():
    registry = _load(BACKEND_ROOT / V02_REL)
    rows = registry["delivery_path_inventory"]["direct_receipt_enqueue"]["events"]
    assert len(rows) == 18
    assert len({x["source_event_type"] for x in rows}) == 18
    assert {x["source_event_type"] for x in rows}.isdisjoint({x["source_event_type"] for x in registry["delivery_path_inventory"]["source_outbox_projector"]["events"]})


def test_claim_temporal_conditional_aliases_remain_inactive():
    registry = _load(BACKEND_ROOT / V02_REL)
    rows = {x["catalogue_id"]: x for x in registry["catalogue_disposition_overlay"]}
    for cid in ("CL-004", "CL-005", "CL-006", "TT-001"):
        assert rows[cid]["compatibility_overlay"]["event_alias_state"] == "CONDITIONAL_ALIAS_PENDING_COMPATIBILITY_TESTS"
        assert rows[cid]["compatibility_overlay"]["runtime_alias_active"] is False
        assert rows[cid]["runtime_eligible"] is False


def test_psc_semantic_mismatches_and_critical_mapping_remain_held():
    registry = _load(BACKEND_ROOT / V02_REL)
    rows = {x["catalogue_id"]: x for x in registry["catalogue_disposition_overlay"]}
    for cid in ("PSC-001", "PSC-002", "PSC-003"):
        assert rows[cid]["compatibility_overlay"]["event_alias_state"] == "NOT_APPROVED_SEMANTIC_MISMATCH"
        assert rows[cid]["runtime_eligible"] is False
    assert registry["policy_controls"]["severity"]["psc_critical_mapping_approved"] is False


def test_provider_retry_limits_remain_explicitly_non_guaranteed():
    registry = _load(BACKEND_ROOT / V02_REL)
    idem = registry["policy_controls"]["idempotency"]
    assert idem["provider_connections_cross_request_retry_guarantee"] is False
    assert idem["provider_reporting_cross_request_retry_guarantee"] is False


def test_iean_reviewer_paths_remain_fail_closed_and_request_owner_only():
    source = (BACKEND_ROOT / "app/services/notifications_v2/source_projector/eligibility.py").read_text(encoding="utf-8-sig")
    assert '_UNRESOLVED_SOURCE_ASSIGNMENT_KEYS = frozenset({"assigned_reviewer", "designated_internal_owner"})' in source
    assert "if key in _UNRESOLVED_SOURCE_ASSIGNMENT_KEYS" in source
    assert "return False" in source


def test_membership_recipient_path_keeps_current_authorization_v2_revalidation():
    source = (BACKEND_ROOT / "app/services/notifications_v2/source_projector/eligibility.py").read_text(encoding="utf-8-sig")
    for marker in ('membership_status == "active"', "snapshot.membership_version", "resolve_member_access", "_canonical_admin_access"):
        assert marker in source


def test_temporal_trust_separation_and_noncanonical_events_are_preserved():
    source = (BACKEND_ROOT / "app/services/temporal_trust_v2/notifications.py").read_text(encoding="utf-8-sig")
    assert "TEMPORAL_REVALIDATION_REQUIRED" in source
    assert "TI_PILLAR_" in source and "TI_STATE_" in source
    assert "IEC" in source and "IIS" in source
    assert "CLAIM_REVALIDATION_COMPLETED" not in source
    registry = _load(BACKEND_ROOT / V02_REL)
    extras = {x["event_type"] for x in registry["observed_noncanonical"]}
    assert extras == {"CLAIM_APPROVAL_RECORDED", "PROVIDER_SOURCE_CONTEXT_CREATED", "PROVIDER_SOURCE_CONTEXT_DISCOVERY_UPDATED"}
