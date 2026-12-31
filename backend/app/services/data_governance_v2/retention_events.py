"""Authoritative, source-specific retention-start event capabilities.

DG-07 deliberately does not infer retention starts from generic update timestamps.
Every event maps to an exact root relation and an explicit source field or event
ledger. Unsupported event/family combinations are rejected at policy authoring
and rechecked by the evaluator.
"""
from __future__ import annotations

from typing import Any


# Mapping keys are catalogue record_type_code values. Source relation names and
# columns below must remain aligned with the static DG-04A root-reader allowlists.
RETENTION_START_EVENT_CAPABILITIES: dict[str, dict[str, dict[str, Any]]] = {
    "BROKER_CONNECTION": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The broker connection's original creation timestamp.",
            "timestamp_fields": {"broker_connections": "created_at"},
        },
    },
    "CLAIM_RECORD": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The canonical claim record creation timestamp.",
            "timestamp_fields": {"ucs_claims": "created_at"},
        },
        "RECORD_FINALIZED": {
            "label": "Record finalized",
            "description": "The immutable claim lock timestamp, accepted only when the claim is terminal.",
            "timestamp_fields": {"ucs_claims": "locked_at"},
            "guard": "CLAIM_TERMINAL",
        },
    },
    "CLAIM_SNAPSHOT": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "Revision snapshots use recorded_at; legacy snapshot rows use generated_at because that relation has no recorded_at field.",
            "timestamp_fields": {
                "ucs_claim_snapshot_revisions": "recorded_at",
                "ucs_claim_snapshots": "generated_at",
            },
        },
    },
    "INSTITUTIONAL_PROFILE": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The institutional profile row creation timestamp.",
            "timestamp_fields": {"workspace_institutional_profiles_v2": "created_at"},
        },
    },
    "INVESTIGATION_CASE": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The case's authoritative detection timestamp.",
            "timestamp_fields": {"ttl_investigation_cases_v2": "detected_at"},
        },
        "CASE_CLOSED": {
            "label": "Case closed",
            "description": "A verified, hash-chained IIS CASE_CLOSED lifecycle event that remains the latest closure state; a later CASE_REOPENED cancels this trigger.",
            "source_relation": "ttl_iis_case_lifecycle_events_v2",
            "event_type": "CASE_CLOSED",
            "reopen_event_type": "CASE_REOPENED",
            "guard": "LATEST_CASE_CLOSURE_EVENT",
        },
    },
    "INVESTIGATION_PRESERVATION": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The IIS preservation-record creation timestamp. This is not an Evidence Registry legal hold.",
            "timestamp_fields": {"ttl_iis_preservation_records_v2": "created_at"},
        },
        "RELATIONSHIP_CLOSED": {
            "label": "Relationship closed",
            "description": "The IIS preservation instruction release timestamp, accepted only when the record state is RELEASED.",
            "timestamp_fields": {"ttl_iis_preservation_records_v2": "released_at"},
            "guard": "PRESERVATION_RELEASED",
        },
    },
    "MARKET_ENVIRONMENT_RECORD": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The analytics-batch or acquisition-run creation timestamp.",
            "timestamp_fields": {
                "market_environment_analytics_batches": "created_at",
                "market_environment_acquisition_runs": "created_at",
            },
        },
    },
    "NOTIFICATION_EVENT": {
        "RECEIVED": {
            "label": "Received",
            "description": "The platform receipt timestamp; source occurred_at is not substituted for receipt.",
            "timestamp_fields": {"ttl_notification_event_receipts_v2": "received_at"},
        },
    },
    "PROVIDER_CONNECTION": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The provider connection's original creation timestamp.",
            "timestamp_fields": {"provider_connections": "created_at"},
        },
    },
    "PROVIDER_REPORT": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The AIV2-backed provider-report registration timestamp. Legacy/in-memory reports are not acquired records.",
            "timestamp_fields": {"ttl_artifact_integrity_records_v2": "created_at"},
        },
    },
    "PUBLIC_TRUST_RECORD": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The PTL subject or publication row creation timestamp.",
            "timestamp_fields": {
                "ttl_ptl_subjects_v2": "created_at",
                "ttl_ptl_publications_v2": "created_at",
            },
        },
    },
    "REGISTERED_EVIDENCE": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The canonical Evidence Registry registration timestamp.",
            "timestamp_fields": {"v2_evidence_registry": "registered_at"},
        },
    },
    "TRADING_RECORD": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The source trade-open instant. This is the business creation event, not a synchronization or registration timestamp.",
            "timestamp_fields": {"trades": "opened_at"},
        },
        "RECORD_FINALIZED": {
            "label": "Record finalized",
            "description": "The source trade close timestamp; open trades have no finalization event.",
            "timestamp_fields": {"trades": "closed_at"},
            "guard": "TRADE_CLOSED",
        },
    },
    "WORKSPACE_AUDIT_EVENT": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The workspace-provenance audit event creation timestamp.",
            "timestamp_fields": {"audit_events": "created_at"},
        },
    },
    "WORKSPACE_IDENTITY": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The workspace identity creation timestamp.",
            "timestamp_fields": {"workspaces": "created_at"},
        },
    },
    "WORKSPACE_MEMBERSHIP": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The workspace membership row creation timestamp.",
            "timestamp_fields": {"workspace_memberships": "created_at"},
        },
        "RELATIONSHIP_CLOSED": {
            "label": "Relationship closed",
            "description": "The membership revocation timestamp, used only while current status is REVOKED; restored active memberships do not restart from historical revoked_at.",
            "timestamp_fields": {"workspace_memberships": "revoked_at"},
            "guard": "MEMBERSHIP_REVOKED",
        },
    },
    "WORKSPACE_PREFERENCES": {
        "RECORD_CREATED": {
            "label": "Record created",
            "description": "The workspace preferences row creation timestamp.",
            "timestamp_fields": {"workspace_preferences": "created_at"},
        },
    },
}


def get_retention_start_event_options(record_type_code: str) -> list[dict[str, str]]:
    code = str(record_type_code or "").strip().upper()
    options = RETENTION_START_EVENT_CAPABILITIES.get(code, {})
    return [
        {
            "value": event,
            "label": str(spec["label"]),
            "description": str(spec["description"]),
        }
        for event, spec in options.items()
    ]


def get_retention_start_event_spec(record_type_code: str, event_code: str) -> dict[str, Any] | None:
    code = str(record_type_code or "").strip().upper()
    event = str(event_code or "").strip().upper()
    spec = RETENTION_START_EVENT_CAPABILITIES.get(code, {}).get(event)
    return dict(spec) if spec is not None else None


def validate_retention_start_event(record_type_code: str, event_code: str) -> None:
    if get_retention_start_event_spec(record_type_code, event_code) is None:
        options = [
            item["value"] for item in get_retention_start_event_options(record_type_code)
        ]
        raise ValueError(
            f"Retention start event {str(event_code).strip().upper()} is not supported "
            f"for {str(record_type_code).strip().upper()}; supported events: "
            f"{', '.join(options) if options else 'none'}."
        )


__all__ = [
    "RETENTION_START_EVENT_CAPABILITIES",
    "get_retention_start_event_options",
    "get_retention_start_event_spec",
    "validate_retention_start_event",
]
