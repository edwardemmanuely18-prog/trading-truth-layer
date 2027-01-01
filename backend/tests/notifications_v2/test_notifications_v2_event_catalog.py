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
    assert len(EVENT_CATALOG) == 13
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
