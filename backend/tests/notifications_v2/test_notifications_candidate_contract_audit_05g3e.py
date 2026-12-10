from pathlib import Path

from app.services.notifications_v2.candidate_contract_audit_05g3e.audit import validate_source_contracts

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def test_source_contract_audit_passes_against_local_candidate_and_sources():
    assert validate_source_contracts(BACKEND_ROOT) == []


def test_audit_is_report_only_and_does_not_change_runtime_flags():
    from app.services.notifications_v2.candidate_contract_audit_05g3e.audit import _read_json, REGISTRY_REL
    registry = _read_json(BACKEND_ROOT / REGISTRY_REL)
    assert registry["is_frozen"] is False
    assert registry["effective_for_runtime"] is False
    assert registry["runtime_enforcement_mode"] == "report_only"
    assert registry["projector_enabled"] is False
    assert registry["database_change_authorized"] is False
    assert registry["email_delivery_activation_authorized"] is False
    assert registry["realtime_02c_02d_activation_authorized"] is False
    assert registry["legacy_v1_modification_authorized"] is False


def test_eight_outbox_contracts_match_domain_event_entity_and_recipient_policy():
    from app.services.notifications_v2.candidate_contract_audit_05g3e.audit import _extract_outbox_contracts
    actual = _extract_outbox_contracts(BACKEND_ROOT / "app/services/notifications_v2/source_projector/eligibility.py")
    assert len(actual) == 8
    assert actual[("administration", "EVIDENCE_REQUEST_SUBMISSION_RECEIVED")] == (
        "iean_submission", ("request_owner_or_assigned_reviewer",)
    )
    assert actual[("administration", "EVIDENCE_SUBMISSION_REVIEWED")] == (
        "iean_submission", ("request_owner_or_designated_internal_owner",)
    )


def test_all_direct_publisher_families_have_expected_domain_entity_declarations():
    from app.services.notifications_v2.candidate_contract_audit_05g3e.audit import _direct_source_inventory
    found = _direct_source_inventory(BACKEND_ROOT)
    assert found["Provider Connections"]["source_domain"] == "provider_connections"
    assert found["Provider Reporting"]["source_domain"] == "provider_reporting"
    assert found["Provider Source Context"]["source_domain"] == "provider_source_context"
    assert found["Claim Operations"]["entity_types"] == ["ucs_claim", "ucs_claim_governance"]
    assert found["Temporal Trust"]["source_domain"] == "temporal_trust"


def test_conditional_claim_and_temporal_aliases_never_activate():
    from app.services.notifications_v2.candidate_contract_audit_05g3e.audit import _read_json, REGISTRY_REL
    rows = {x["catalogue_id"]: x for x in _read_json(BACKEND_ROOT / REGISTRY_REL)["catalogue_disposition_overlay"]}
    for cid in ("CL-004", "CL-005", "CL-006", "TT-001"):
        c = rows[cid]["compatibility_overlay"]
        assert c["event_alias_state"] == "CONDITIONAL_ALIAS_PENDING_COMPATIBILITY_TESTS"
        assert c["runtime_alias_active"] is False
        assert rows[cid]["runtime_eligible"] is False


def test_psc_semantic_mismatches_stay_held_despite_existing_generic_emitter():
    from app.services.notifications_v2.candidate_contract_audit_05g3e.audit import _read_json, REGISTRY_REL
    registry = _read_json(BACKEND_ROOT / REGISTRY_REL)
    rows = {x["catalogue_id"]: x for x in registry["catalogue_disposition_overlay"]}
    for cid in ("PSC-001", "PSC-002", "PSC-003"):
        assert rows[cid]["compatibility_overlay"]["event_alias_state"] == "NOT_APPROVED_SEMANTIC_MISMATCH"
        assert rows[cid]["runtime_eligible"] is False
    assert registry["policy_controls"]["severity"]["psc_critical_mapping_approved"] is False


def test_provider_retry_fallbacks_do_not_claim_cross_request_guarantees():
    from app.services.notifications_v2.candidate_contract_audit_05g3e.audit import _read_json, REGISTRY_REL
    registry = _read_json(BACKEND_ROOT / REGISTRY_REL)
    idem = registry["policy_controls"]["idempotency"]
    assert idem["provider_connections_cross_request_retry_guarantee"] is False
    assert idem["provider_reporting_cross_request_retry_guarantee"] is False
    assert "uuid4()" in (BACKEND_ROOT / "app/services/provider_connections/notifications.py").read_text(encoding="utf-8-sig")
    assert "uuid4()" in (BACKEND_ROOT / "app/services/provider_reporting_engine/notifications.py").read_text(encoding="utf-8-sig")


def test_iean_reviewer_and_designated_owner_are_fail_closed():
    source = (BACKEND_ROOT / "app/services/notifications_v2/source_projector/eligibility.py").read_text(encoding="utf-8-sig")
    assert '_UNRESOLVED_SOURCE_ASSIGNMENT_KEYS = frozenset({"assigned_reviewer", "designated_internal_owner"})' in source
    assert "if key in _UNRESOLVED_SOURCE_ASSIGNMENT_KEYS" in source
    assert "return False" in source


def test_membership_authorization_revalidates_membership_version_and_authorization_v2():
    source = (BACKEND_ROOT / "app/services/notifications_v2/source_projector/eligibility.py").read_text(encoding="utf-8-sig")
    assert 'membership_status == "active"' in source
    assert "snapshot.membership_version" in source
    assert "resolve_member_access" in source
    assert "_canonical_admin_access" in source


def test_temporal_trust_owns_materiality_and_excludes_ti_iec_iis_publishers():
    source = (BACKEND_ROOT / "app/services/temporal_trust_v2/notifications.py").read_text(encoding="utf-8-sig")
    assert '"TEMPORAL_REVALIDATION_REQUIRED"' in source
    assert "TI_PILLAR_" in source and "TI_STATE_" in source
    assert '"IEC"' in source and '"IIS"' in source
    assert "CLAIM_REVALIDATION_COMPLETED" not in source


def test_audit_targets_v02_and_preserves_founder_approved_decision_counts():
    from app.services.notifications_v2.candidate_contract_audit_05g3e.audit import _read_json, REGISTRY_REL
    registry = _read_json(BACKEND_ROOT / REGISTRY_REL)
    assert registry["registry_version"] == "0.2.0-candidate"
    assert len(registry["approved_event_decisions"]) == 43
    assert len(registry["approved_domain_platform_decisions"]) == 14
    assert registry["is_frozen"] is False
    assert registry["effective_for_runtime"] is False


def test_iean_source_domain_correction_is_exact_metadata_only_for_ad001_ad002():
    from app.services.notifications_v2.candidate_contract_audit_05g3e.audit import _read_json, REGISTRY_REL, _overlay_map, _normalized_domain
    registry = _read_json(BACKEND_ROOT / REGISTRY_REL)
    overlays = _overlay_map(registry)
    corrections = {x["catalogue_id"]: x for x in registry["normalization_corrections"]}
    assert set(corrections) == {"AD-001", "AD-002"}
    for cid in ("AD-001", "AD-002"):
        compatibility = overlays[cid]["compatibility_overlay"]
        assert compatibility["logical_source_domain_02a"] == "administration"
        assert _normalized_domain(compatibility["technical_source_domain_current"]) == "administration"
        assert compatibility["source_domain_alias_state"] == "NOT_REQUIRED_EXACT_MATCH"
        assert corrections[cid]["runtime_effect"] == "NONE"
