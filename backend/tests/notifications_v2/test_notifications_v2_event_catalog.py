from __future__ import annotations

from pathlib import Path

from app.services.notifications_v2.event_catalog import (
    EMAIL_POLICY,
    EVENT_CATALOG,
    EVENT_CATALOG_BY_KEY,
    get_notification_event_definition,
)
from app.services.notifications_v2.source_projector import eligibility


def test_event_catalog_has_unique_stable_keys_and_consent_gated_email_policy():
    assert len(EVENT_CATALOG_BY_KEY) == len(EVENT_CATALOG)
    assert len(EVENT_CATALOG) == 24
    assert all(item.source_domain and item.source_event_type for item in EVENT_CATALOG)
    assert all(item.source_entity_type for item in EVENT_CATALOG)
    assert all(item.recipient_policy_key for item in EVENT_CATALOG)
    assert all(item.email_policy == EMAIL_POLICY for item in EVENT_CATALOG)
    assert all("CONSENT_GATED" in item.email_policy for item in EVENT_CATALOG)
    assert all("BATCH_3" in item.email_policy for item in EVENT_CATALOG)


def test_source_projector_allowlist_is_exactly_represented_in_the_catalog():
    assert len(eligibility._EVENT_CONTRACTS) == 8
    for (domain, event_type), (entity_type, recipient_policies) in eligibility._EVENT_CONTRACTS.items():
        item = get_notification_event_definition(domain, event_type)
        assert item is not None
        assert item.uses_source_projector is True
        assert item.audience_scope == "WORKSPACE"
        assert item.source_entity_type == entity_type
        assert item.recipient_policy_key in recipient_policies


def test_platform_feedback_contract_is_explicit_and_separate_from_workspace_events():
    item = get_notification_event_definition("feedback_centre", "FEEDBACK_SUBMITTED")
    assert item is not None
    assert item.uses_source_projector is True
    assert item.audience_scope == "PLATFORM"
    assert item.recipient_policy_key == "active_feedback_triage_grants"
    assert item.icon_category == "feedback"


def test_direct_provider_and_customer_feedback_publishers_are_catalogued():
    provider_events = {
        item.source_event_type
        for item in EVENT_CATALOG
        if item.source_domain == "provider_connections"
    }
    assert provider_events == {
        "PROVIDER_CONNECTION_SYNC_COMPLETED",
        "PROVIDER_CONNECTION_SYNC_COMPLETED_WITH_WARNINGS",
        "PROVIDER_CONNECTION_SYNC_FAILED",
    }
    reply = get_notification_event_definition("feedback_centre", "FEEDBACK_CUSTOMER_RESPONSE_SENT")
    assert reply is not None
    assert reply.publisher_path == "DIRECT_INBOX_TRIGGER"
    assert reply.audience_scope == "WORKSPACE"


def test_source_projector_worker_startup_runs_preflight_before_enabling_processing():
    backend = Path(__file__).resolve().parents[2]
    script = (backend / "scripts" / "start_notifications_source_projector.sh").read_text(encoding="utf-8")
    blueprint = (backend.parent / ".render" / "notifications-source-projector.yaml").read_text(encoding="utf-8")

    assert script.index("preflight_notifications_source_projector") < script.index('export TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED="true"')
    assert script.index('export TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED="true"') < script.index("run_notifications_source_projector")
    assert 'export TTL_DATABASE_SERVICE="notifications_source_projector"' in script
    assert "TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED: bool = False" in (
        backend / "app" / "core" / "config.py"
    ).read_text(encoding="utf-8")
    assert "type: worker" in blueprint
    assert "name: ttl-notifications-source-projector" in blueprint
    assert "key: DATABASE_URL\n        sync: false" in blueprint
    assert "RESEND_API_KEY" not in blueprint
    assert "ttl_notifications_claim_next_email_delivery_v2" not in script


def test_batch_2_direct_publisher_contracts_preserve_exact_source_identities():
    expected = {
        ("provider_reporting", "PROVIDER_REPORT_SYNC_COMPLETED"): "provider_reporting_connection",
        ("provider_reporting", "PROVIDER_REPORT_SYNC_COMPLETED_WITH_WARNINGS"): "provider_reporting_connection",
        ("provider_reporting", "PROVIDER_REPORT_SYNC_FAILED"): "provider_reporting_connection",
        ("claim_operations", "CLAIM_VERIFIED"): "ucs_claim",
        ("claim_operations", "CLAIM_PUBLISHED"): "ucs_claim",
        ("claim_operations", "CLAIM_LOCKED"): "ucs_claim",
        ("claim_operations", "CLAIM_REVIEW_RECORDED"): "ucs_claim_governance",
        ("claim_operations", "CLAIM_DISPUTE_RECORDED"): "ucs_claim_governance",
        ("claim_operations", "CLAIM_CHALLENGE_RECORDED"): "ucs_claim_governance",
        ("claim_operations", "CLAIM_GOVERNANCE_STATUS_CHANGED"): "ucs_claim_governance",
        ("temporal_trust", "TEMPORAL_REVALIDATION_REQUIRED"): "temporal_change_event",
    }
    for (domain, event_type), entity_type in expected.items():
        item = get_notification_event_definition(domain, event_type)
        assert item is not None, (domain, event_type)
        assert item.publisher_path == "DIRECT_RECIPIENT_ENQUEUE"
        assert item.audience_scope == "WORKSPACE"
        assert item.recipient_policy_key == "authenticated_actor"
        assert item.source_entity_type == entity_type
        assert item.uses_source_projector is False

    assert get_notification_event_definition("claim_operations", "CLAIM_GOVERNANCE_REVIEW_CREATED") is None
    assert get_notification_event_definition("temporal_trust", "CLAIM_REVALIDATION_COMPLETED") is None


def test_batch_2_direct_catalogue_is_congruent_with_founder_candidate_inventory():
    backend = Path(__file__).resolve().parents[2]
    import json

    registry = json.loads(
        (
            backend
            / "app/services/notifications_v2/candidate_registry_05g3d/registry_candidate_v0_2.json"
        ).read_text(encoding="utf-8")
    )
    batch_2_keys = {
        (item.source_domain, item.source_event_type)
        for item in EVENT_CATALOG
        if item.source_domain in {"provider_reporting", "claim_operations", "temporal_trust"}
    }
    family_domains = {
        "Provider Reporting": "provider_reporting",
        "Claim Operations": "claim_operations",
        "Temporal Trust": "temporal_trust",
    }
    direct_inventory = {
        (family_domains[row["producer_family"]], row["source_event_type"])
        for row in registry["delivery_path_inventory"]["direct_receipt_enqueue"]["events"]
        if row.get("producer_family") in family_domains
    }
    assert batch_2_keys == direct_inventory - {
        ("claim_operations", "CLAIM_APPROVAL_RECORDED"),
    }
    assert registry["is_frozen"] is False
    assert registry["effective_for_runtime"] is False
    assert registry["implementation_change_authorized"] is False
    assert len(eligibility._EVENT_CONTRACTS) == 8


def test_unapproved_psc_and_claim_approval_codes_remain_excluded():
    assert get_notification_event_definition("claim_operations", "CLAIM_APPROVAL_RECORDED") is None
    assert get_notification_event_definition("provider_source_context", "PROVIDER_SOURCE_CONTEXT_CREATED") is None
    assert get_notification_event_definition("provider_source_context", "PROVIDER_SOURCE_CONTEXT_DISCOVERY_UPDATED") is None
    assert get_notification_event_definition("provider_source_context", "PROVIDER_SOURCE_CONTEXT_STATE_CHANGED") is None
