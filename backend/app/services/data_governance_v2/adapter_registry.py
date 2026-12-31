"""Platform-controlled, fail-closed Data Governance V2 source adapter contracts.

This module describes source mappings. It does not execute SQL, access source
records, interpolate identifiers, or accept relation names from request data.
Any future reader must implement explicit static queries using these contracts
and the caller's already-authorized workspace context.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

REGISTRY_VERSION = "1.0"
CONTRACT_VERSION = "1.0"

MappingStatus = Literal[
    "MAPPED_METADATA_ONLY",
    "PARTIAL_METADATA_ONLY",
    "DEFERRED",
]
RelationRole = Literal["ROOT", "SUPPORT"]


@dataclass(frozen=True)
class RelationContract:
    relation_name: str
    role: RelationRole
    record_key: tuple[str, ...]
    scope_rule: str
    projection_fields: tuple[str, ...]
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExcludedRelation:
    relation_name: str
    reason: str


@dataclass(frozen=True)
class AdapterContract:
    record_type_code: str
    source_adapter_key: str
    source_entity_kind: str
    contract_version: str
    mapping_status: MappingStatus
    scope_mode: str
    scope_summary: str
    relations: tuple[RelationContract, ...]
    excluded_relations: tuple[ExcludedRelation, ...] = ()
    safety_notes: tuple[str, ...] = ()


# The projection fields are deliberately metadata-only. Business payloads,
# credentials, secrets, raw evidence, free-text narratives, and commercial
# configuration are excluded. These names are descriptive allowlists; this
# module does not turn them into dynamic SQL.
_ADAPTER_CONTRACTS: dict[str, AdapterContract] = {
    "WORKSPACE_IDENTITY": AdapterContract(
        "WORKSPACE_IDENTITY", "workspace_settings_v2", "workspace_identity",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "WORKSPACE_ROOT_ID",
        "Resolve the workspace by workspaces.id = the already-authorized workspace ID. "
        "Do not assume a workspace_id column exists on the workspace root; retain the "
        "V2 active-membership authorization gate.",
        (
            RelationContract(
                "workspaces", "ROOT", ("id",),
                "id = authorized_workspace_id; RLS additionally requires a membership row "
                "for ttl.user_id. This adapter must always filter the exact authorized ID.",
                ("id", "name", "created_at", "updated_at"),
                ("RLS: ttl_app_runtime_workspace_root_select", "PK: id"),
            ),
        ),
        safety_notes=(
            "Exclude billing_email, plan_code, billing_status, billing_provider, all Stripe/Paddle/Lemon identifiers, "
            "subscription dates, quota limits, usage counters, and commercial metadata.",
            "V2 authorization remains authoritative; the source adapter does not implement membership or access decisions.",
        ),
    ),
    "WORKSPACE_MEMBERSHIP": AdapterContract(
        "WORKSPACE_MEMBERSHIP", "administration_v2", "workspace_membership",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "DIRECT_AND_PROFILE_PARENT_SCOPE",
        "Apply workspace_id = authorized_workspace_id to every direct workspace relation. "
        "workspace_memberships RLS also exposes a user's own membership rows across workspaces, "
        "so its RLS predicate alone is not a sufficient adapter filter. Profile versions and "
        "domain grants must be reached through a custom profile owned by this workspace; "
        "system/global profiles are excluded.",
        (
            RelationContract(
                "workspace_memberships", "ROOT", ("id",),
                "workspace_id = authorized_workspace_id; never rely on the OR user_id = ttl.user_id RLS branch alone.",
                ("id", "workspace_id", "user_id", "membership_status", "membership_version",
                 "activated_at", "suspended_at", "revoked_at", "created_at", "updated_at"),
                ("RLS: ttl_app_runtime_workspace_memberships_select", "Unique: workspace_id + user_id"),
            ),
            RelationContract(
                "workspace_member_access_assignments", "SUPPORT", ("id",),
                "workspace_id = authorized_workspace_id; join to membership by workspace_id + membership_id "
                "where a membership relationship is required.",
                ("id", "workspace_id", "membership_id", "invitation_id", "profile_version_id",
                 "assignment_version", "assignment_source", "status", "starts_at", "expires_at",
                 "created_at", "updated_at", "baseline_code"),
                ("RLS: ttl_c28_workspace_member_access_assignments_s",),
            ),
            RelationContract(
                "workspace_access_scope_assignments", "SUPPORT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "assignment_id", "scope_kind", "resource_kind", "domain_key",
                 "effective_at", "expires_at", "created_at"),
                ("RLS: ttl_c28_workspace_access_scope_assignments_s",),
            ),
            RelationContract(
                "workspace_domain_access_grants", "SUPPORT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "assignment_id", "domain_key", "access_level", "status",
                 "issued_at", "expires_at", "revoked_at"),
                ("RLS: ttl_c28_workspace_domain_access_grants_s",),
            ),
            RelationContract(
                "workspace_elevated_permission_grants", "SUPPORT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "assignment_id", "domain_key", "action_key", "status",
                 "created_at", "effective_at", "expires_at", "revoked_at", "decided_at"),
                ("RLS: ttl_c28_workspace_elevated_permission_grants_s",),
            ),
            RelationContract(
                "workspace_access_reviews", "SUPPORT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "membership_id", "assignment_id", "review_status",
                 "outcome", "due_at", "reviewed_at", "created_at"),
                ("RLS: ttl_c28_workspace_access_reviews_s",),
            ),
            RelationContract(
                "workspace_invites", "SUPPORT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "role", "status", "created_at", "expires_at",
                 "accepted_at", "revoked_at", "updated_at"),
                ("RLS: ttl_app_runtime_workspace_select",),
            ),
            RelationContract(
                "workspace_founder_bootstraps_v2", "SUPPORT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "membership_id", "assignment_id", "assignment_version", "created_at"),
                ("RLS: ttl_phase1ab_founder_bootstrap_select_v2", "RLS enabled and forced"),
            ),
            RelationContract(
                "workspace_access_profiles", "SUPPORT", ("id",),
                "profile_type = 'custom' AND workspace_id = authorized_workspace_id. "
                "Do not include system profiles with NULL workspace_id.",
                ("id", "workspace_id", "profile_type", "profile_code", "status", "created_at",
                 "updated_at", "archived_at"),
                ("RLS permits system and workspace-custom profiles; adapter narrows to custom workspace profiles.",),
            ),
            RelationContract(
                "workspace_access_profile_versions", "SUPPORT", ("id",),
                "Join profile_id to workspace_access_profiles and require profile_type = 'custom' "
                "AND profile.workspace_id = authorized_workspace_id.",
                ("id", "profile_id", "version_number", "status", "content_hash", "created_at",
                 "published_at", "retired_at"),
                ("RLS: ttl_c28_profile_versions_select", "No direct workspace_id column"),
            ),
            RelationContract(
                "workspace_access_profile_domain_grants", "SUPPORT", ("id",),
                "Join profile_version_id -> workspace_access_profile_versions.id -> "
                "workspace_access_profiles.id; require custom profile and "
                "profile.workspace_id = authorized_workspace_id.",
                ("id", "profile_version_id", "domain_key", "access_level", "created_at"),
                ("RLS: ttl_c28_profile_domain_select", "No direct workspace_id column"),
            ),
        ),
        safety_notes=(
            "Reuse Administration V2 membership lifecycle and authorization. Do not infer permission from legacy workspace_memberships.role.",
            "Exclude invite email/token/token_hash, membership free text and reasons, review notes, grant reasons, founder permission manifests, "
            "profile names/descriptions, and all system/global profile records.",
        ),
    ),
    "INSTITUTIONAL_PROFILE": AdapterContract(
        "INSTITUTIONAL_PROFILE", "workspace_settings_v2", "institutional_profile",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "DIRECT_WORKSPACE",
        "workspace_id = authorized_workspace_id; preserve the profile's version and workspace identity.",
        (
            RelationContract(
                "workspace_institutional_profiles_v2", "ROOT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "institution_type", "industry_sector", "version", "created_at", "updated_at"),
                ("RLS: ttl_app_runtime_workspace_institutional_profiles_v2_select",),
            ),
        ),
        safety_notes=(
            "The projection excludes legal entity names, registration numbers, jurisdiction, authority, activity descriptions, brand content, and website data.",
        ),
    ),
    "WORKSPACE_PREFERENCES": AdapterContract(
        "WORKSPACE_PREFERENCES", "workspace_settings_v2", "workspace_preferences",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "DIRECT_WORKSPACE",
        "workspace_id = authorized_workspace_id.",
        (
            RelationContract(
                "workspace_preferences", "ROOT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "timezone", "language", "currency", "date_format",
                 "auto_refresh", "auto_save", "created_at", "updated_at"),
                ("RLS: ttl_app_runtime_workspace_select",),
            ),
        ),
    ),
    "PROVIDER_CONNECTION": AdapterContract(
        "PROVIDER_CONNECTION", "provider_connections_v2", "provider_connection",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "DIRECT_WORKSPACE",
        "workspace_id = authorized_workspace_id. Return connection status metadata only; never expose "
        "provider configuration, credential references, tokens, or statistics payloads.",
        (
            RelationContract(
                "provider_connections", "ROOT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "provider", "engine", "environment", "status", "health",
                 "verified", "connected", "created_at", "updated_at"),
                ("RLS: ttl_app_runtime_workspace_select",),
            ),
        ),
        safety_notes=("Exclude configuration and statistics JSON, credential/environment variable names, tokens, secrets, and provider payloads.",),
    ),
    "BROKER_CONNECTION": AdapterContract(
        "BROKER_CONNECTION", "provider_connections_v2", "broker_connection",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "DIRECT_WORKSPACE",
        "workspace_id = authorized_workspace_id. Return connection lifecycle metadata only; "
        "do not project broker-account identifiers or financial balances.",
        (
            RelationContract(
                "broker_connections", "ROOT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "provider", "connection_status", "verification_status",
                 "last_sync_at", "created_at", "updated_at", "adapter_type", "sync_mode",
                 "sync_status", "trust_tier", "verified_at"),
                ("RLS: ttl_app_runtime_workspace_select",),
            ),
        ),
        safety_notes=(
            "Exclude account_id, broker_account_id, account_name, broker account/server identifiers, currency, leverage, equity, balance, "
            "last_sync_error, and broker account aliases.",
        ),
    ),
    "TRADING_RECORD": AdapterContract(
        "TRADING_RECORD", "desktop_trading_engine", "trading_record",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "MULTI_RELATION_DIRECT_WORKSPACE",
        "Each included relation is independently filtered by workspace_id = authorized_workspace_id. "
        "Treat trades as the canonical activity root; import and ingestion relations are provenance records, "
        "not substitutes for trade rows. No inferred join is required for family-level classification.",
        (
            RelationContract(
                "trades", "ROOT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "symbol", "side", "opened_at", "closed_at",
                 "verification_state", "evidence_trust_tier", "ingestion_timestamp"),
                ("RLS: ttl_app_runtime_workspace_select",),
            ),
            RelationContract(
                "import_batches", "SUPPORT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "source_type", "rows_received", "rows_imported",
                 "rows_rejected", "rows_skipped_duplicates", "created_at",
                 "ingestion_session_id", "batch_hash"),
                ("RLS: ttl_app_runtime_workspace_select",),
            ),
            RelationContract(
                "import_jobs", "SUPPORT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "file_type", "status",
                 "records_detected", "imported_records", "created_at"),
                ("RLS: ttl_app_runtime_workspace_select",),
            ),
            RelationContract(
                "ingestion_sessions", "SUPPORT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "source_type", "ingestion_mode", "session_status",
                 "rows_received", "rows_imported", "rows_rejected", "rows_skipped_duplicates",
                 "ingestion_fingerprint", "created_at"),
                ("RLS: ttl_app_runtime_workspace_select",),
            ),
        ),
        safety_notes=(
            "Exclude prices, quantities, PnL, cash amounts, commissions, account and broker identifiers, raw trade hashes where not required, "
            "filenames, source names, actor IDs, diagnostic text, and temporal provenance payloads.",
        ),
    ),
    "REGISTERED_EVIDENCE": AdapterContract(
        "REGISTERED_EVIDENCE", "evidence_registry_v2", "registered_evidence",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "DIRECT_WORKSPACE",
        "Use the V2 Evidence Registry canonical_evidence_id as the root key and "
        "workspace_id = authorized_workspace_id. Preserve evidence identity and hash references; "
        "do not copy payloads into Data Governance.",
        (
            RelationContract(
                "v2_evidence_registry", "ROOT", ("canonical_evidence_id",),
                "workspace_id = authorized_workspace_id.",
                ("canonical_evidence_id", "workspace_id", "evidence_type", "evidence_hash",
                 "evidence_version", "lifecycle", "registered_at", "payload_hash", "evidence_payload_size"),
                ("RLS: ttl_app_runtime_workspace_select",),
            ),
        ),
        safety_notes=(
            "V2 Registry only. Exclude canonical_payload, provenance_payload, metadata JSON, account/position/order identifiers, "
            "provider connection secrets and provider-specific raw context.",
        ),
    ),
    "CLAIM_RECORD": AdapterContract(
        "CLAIM_RECORD", "claim_operations_v2", "claim_record",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "MULTI_RELATION_DIRECT_WORKSPACE",
        "Filter each relation by workspace_id = authorized_workspace_id. ucs_claims is the canonical root; "
        "claim audit events and governance records are domain support records, not the shared audit_events table.",
        (
            RelationContract(
                "ucs_claims", "ROOT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "claim_type", "layer", "pillar_number", "version_number",
                 "root_claim_id", "parent_claim_id", "version_relationship", "lifecycle", "visibility",
                 "mutable", "terminal", "claim_hash", "created_at", "updated_at", "verified_at",
                 "published_at", "locked_at", "claim_number"),
                ("RLS: ttl_app_runtime_workspace_select",),
            ),
            RelationContract(
                "ucs_audit_events", "SUPPORT", ("id",),
                "workspace_id = authorized_workspace_id; when linked to a claim, also match claim_id.",
                ("id", "workspace_id", "claim_id", "version_number", "event_category", "event_type",
                 "occurred_at", "created_at", "claim_hash"),
                ("RLS: ttl_app_runtime_workspace_select", "Separate claim-domain audit relation"),
            ),
            RelationContract(
                "ucs_claim_governance_records", "SUPPORT", ("id",),
                "workspace_id = authorized_workspace_id; when linked to a claim, also match claim_id.",
                ("id", "workspace_id", "claim_id", "version_number", "record_type", "status",
                 "record_hash", "created_at", "updated_at", "resolved_at"),
                ("RLS: ttl_app_runtime_workspace_select",),
            ),
        ),
        safety_notes=(
            "Exclude canonical_json, authoring_contract_json, institutional question, purpose text, governance payload/title/summary/reason, "
            "audit old/new state, actor details and metadata JSON.",
            "Do not conflate ucs_audit_events with public.audit_events; the latter has a separate workspace-audit contract.",
        ),
    ),
    "CLAIM_SNAPSHOT": AdapterContract(
        "CLAIM_SNAPSHOT", "claim_operations_v2", "claim_snapshot",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "DIRECT_WORKSPACE",
        "workspace_id = authorized_workspace_id; preserve claim_id and version identity. "
        "Do not project the snapshot bundle or derived projections.",
        (
            RelationContract(
                "ucs_claim_snapshot_revisions", "ROOT", ("snapshot_revision_id",),
                "workspace_id = authorized_workspace_id; join to the canonical claim using workspace_id + claim_id + version_number.",
                ("snapshot_revision_id", "workspace_id", "claim_id", "version_number",
                 "revision_number", "composite_snapshot_id", "source_claim_hash",
                 "generated_at", "recorded_at", "provenance_status", "is_current"),
                ("RLS: ttl_app_runtime_workspace_select",
                 "Immutable revision identity: snapshot_revision_id",
                 "Currentness is determined only by latest revision source_claim_hash matching the canonical claim hash"),
            ),
            RelationContract(
                "ucs_claim_snapshots", "ROOT", ("id",),
                "workspace_id = authorized_workspace_id; join to the canonical claim using workspace_id + claim_id + version_number; preserve legacy rows as exact historical references.",
                ("id", "workspace_id", "claim_id", "version_number", "composite_snapshot_id",
                 "generated_at", "provenance_status", "is_current"),
                ("RLS: ttl_app_runtime_workspace_select",
                 "Legacy provenance is LEGACY_HASH_UNVERIFIED; no historic source hash is inferred"),
            ),
        ),
        safety_notes=(
            "Expose revision and legacy identities as metadata only; legacy rows remain exact historical references.",
            "Never project bundle_json, trust_projection_json, public_claim_directory_projection_json or any snapshot payload.",
            "Never infer a historical source_claim_hash for legacy rows.",
        ),
    ),
    "INVESTIGATION_CASE": AdapterContract(
        "INVESTIGATION_CASE", "investigation_center_v2", "investigation_case",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "CASE_PARENT_SCOPED",
        "Scope the case root by workspace_id = authorized_workspace_id; canonical case identity is "
        "(workspace_id, investigation_id). Case events carry workspace_id and are structurally bound to "
        "the parent case by the validated composite foreign key on (workspace_id, investigation_id). "
        "Findings and remediations have no direct workspace_id; join them to ttl_investigation_cases_v2 "
        "and require the parent workspace_id to match.",
        (
            RelationContract(
                "ttl_investigation_cases_v2", "ROOT", ("workspace_id", "investigation_id"),
                "workspace_id = authorized_workspace_id; canonical case identity is (workspace_id, investigation_id).",
                ("investigation_id", "workspace_id", "claim_id", "version_number", "case_type", "status",
                 "materiality", "trigger_source", "detected_at", "updated_at", "case_classification",
                 "authority_status", "current_mandate_version",
                 "current_scope_version", "current_workplan_version"),
                ("RLS: ttl_app_runtime_workspace_select", "Unique: (workspace_id, investigation_id)"),
            ),
            RelationContract(
                "ttl_investigation_events_v2", "SUPPORT", ("event_id",),
                "workspace_id = authorized_workspace_id; validated composite FK binds (workspace_id, investigation_id) to the workspace-scoped case.",
                ("event_id", "workspace_id", "investigation_id", "event_type", "occurred_at",
                 "aggregate_type", "aggregate_id", "event_sequence", "correlation_id", "causation_id",
                 "event_hash", "previous_event_id", "previous_event_hash", "recorded_at"),
                ("RLS: ttl_app_runtime_workspace_select", "Validated FK: (workspace_id, investigation_id) -> ttl_investigation_cases_v2(workspace_id, investigation_id), ON DELETE CASCADE."),
            ),
            RelationContract(
                "ttl_investigation_findings_v2", "SUPPORT", ("finding_id",),
                "Parent-scope via ttl_investigation_cases_v2 on investigation_id AND "
                "parent.workspace_id = authorized_workspace_id; no direct workspace_id column.",
                ("finding_id", "investigation_id", "finding_type", "status", "materiality",
                 "detected_at", "resolved_at"),
                ("RLS: ttl_app_runtime_parent_select", "FK: investigation_id -> case"),
            ),
            RelationContract(
                "ttl_investigation_remediations_v2", "SUPPORT", ("remediation_id",),
                "Parent-scope via ttl_investigation_cases_v2 on investigation_id AND "
                "parent.workspace_id = authorized_workspace_id; no direct workspace_id column.",
                ("remediation_id", "investigation_id", "action_type", "status", "due_at", "completed_at"),
                ("RLS: ttl_app_runtime_parent_select", "FK: investigation_id -> case"),
            ),
        ),
        safety_notes=(
            "Exclude case titles/summaries, subject references, event payloads, finding statements/evidence refs/root cause, "
            "remediation action/owner, and all metadata JSON.",
        ),
    ),
    "INVESTIGATION_PRESERVATION": AdapterContract(
        "INVESTIGATION_PRESERVATION", "investigation_center_v2", "preservation_record",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "CASE_SCOPED_WORKSPACE",
        "Scope preservation instructions and evidence links by workspace_id = authorized_workspace_id "
        "and the workspace-owned investigation case. Preserve exact case/evidence-link identities. "
        "Evidence links are references to Registry evidence, not Registry writes or retention holds.",
        (
            RelationContract(
                "ttl_iis_preservation_records_v2", "ROOT", ("preservation_record_id",),
                "workspace_id = authorized_workspace_id; join to the case using workspace_id + investigation_id "
                "and to the evidence link using workspace_id + investigation_id + evidence_link_id.",
                ("preservation_record_id", "workspace_id", "investigation_id", "evidence_link_id",
                 "canonical_evidence_id", "evidence_version", "canonical_evidence_hash", "action_type",
                 "integrity_status", "integrity_hash", "record_status", "created_at", "verified_at",
                 "released_at", "updated_at"),
                ("RLS: ttl_app_runtime_workspace_select", "Composite FK to case and evidence link"),
            ),
            RelationContract(
                "ttl_iis_evidence_links_v2", "SUPPORT", ("evidence_link_id",),
                "workspace_id = authorized_workspace_id; join to the case using workspace_id + investigation_id.",
                ("evidence_link_id", "workspace_id", "investigation_id", "canonical_evidence_id",
                 "evidence_version", "evidence_type", "evidence_hash", "registry_lifecycle",
                 "relationship_type", "target_type", "target_id", "independence_status",
                 "dependency_group", "linked_at"),
                ("RLS: ttl_app_runtime_workspace_select", "Composite FK: workspace_id + investigation_id"),
            ),
        ),
        excluded_relations=(
            ExcludedRelation("ttl_iis_derived_artifact_requests_v2", "Derived artifact requests are coordination/production requests, not preservation instructions."),
            ExcludedRelation("ttl_iis_evidence_requirements_v2", "Evidence requirements are investigation coordination records, not preservation records."),
        ),
        safety_notes=(
            "Exclude handling instructions, restricted-access requirements, transfer parties, reasons, free-text action details, "
            "and evidence-link relevance rationale or other free-text payloads.",
            "This family does not mutate Evidence Registry lifecycle or create a Registry retention hold.",
        ),
    ),
    "WORKSPACE_AUDIT_EVENT": AdapterContract(
        "WORKSPACE_AUDIT_EVENT", "audit_service", "workspace_audit_event",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "WORKSPACE_PROVENANCE_ONLY",
        "Read audit_events only where provenance_scope = 'WORKSPACE' AND "
        "workspace_id = authorized_workspace_id. Account-security and platform events are outside this family.",
        (
            RelationContract(
                "audit_events", "ROOT", ("id",),
                "provenance_scope = 'WORKSPACE' AND workspace_id = authorized_workspace_id.",
                ("id", "event_type", "entity_type", "entity_id", "workspace_id",
                 "created_at", "provenance_scope"),
                ("RLS: ttl_app_runtime_audit_events_workspace_select",
                 "RLS separates ACCOUNT_SECURITY and WORKSPACE scopes"),
            ),
        ),
        safety_notes=(
            "Exclude old_state, new_state and metadata_json from adapter projection.",
            "Exclude actor_id as a user identifier. Runtime UPDATE/DELETE/TRUNCATE are withheld; "
            "this is runtime append-only, not privileged-owner immutability. "
            "Do not change the shared audit table, its triggers, RLS or grants as part of DG01-B.",
        ),
    ),
    "NOTIFICATION_EVENT": AdapterContract(
        "NOTIFICATION_EVENT", "notifications_v2", "notification_event",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "DIRECT_WORKSPACE_RECEIPT",
        "Use ttl_notification_event_receipts_v2 as the event receipt root and filter by "
        "workspace_id = authorized_workspace_id. A receipt is not the original source event, inbox copy or delivery attempt.",
        (
            RelationContract(
                "ttl_notification_event_receipts_v2", "ROOT", ("receipt_id",),
                "workspace_id = authorized_workspace_id.",
                ("receipt_id", "workspace_id", "source_domain", "source_event_id", "schema_version",
                 "source_event_type", "source_entity_type", "source_entity_id", "occurred_at",
                 "actor_kind", "severity", "visibility_class", "correlation_id", "causation_id",
                 "payload_sha256", "received_at"),
                ("RLS: ttl_notification_event_receipts_workspace_select_v2", "RLS enabled and forced"),
            ),
        ),
        excluded_relations=(
            ExcludedRelation("ttl_notification_delivery_attempts_v2", "No runtime SELECT privilege and no runtime RLS policy in the inspected inventory."),
            ExcludedRelation("ttl_notification_delivery_outbox_v2", "No runtime SELECT privilege and no runtime RLS policy in the inspected inventory."),
            ExcludedRelation("ttl_notifications_inbox_v2", "Recipient-specific inbox materialization; not the source event receipt."),
            ExcludedRelation("ttl_user_notification_preferences_v2", "User preference record, not an event receipt."),
            ExcludedRelation("ttl_workspace_notification_policies_v2", "Workspace policy record, not an event receipt."),
        ),
        safety_notes=("Exclude safe_context_json; do not project receipt payload context into the catalogue.",),
    ),
    "MARKET_ENVIRONMENT_RECORD": AdapterContract(
        "MARKET_ENVIRONMENT_RECORD", "market_environment_v2", "market_environment_record",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "WORKSPACE_OWNED_RELATIONS_ONLY",
        "Map only workspace-owned Market Environment records with verified tenant provenance: analytics batches, "
        "parent-scoped analytics results, claim-context snapshots with claim/workspace consistency verification, "
        "workspace-requested acquisition runs, and workspace-provenance audit events. Shared market catalogues, "
        "observations and global state projections are explicitly excluded.",
        (
            RelationContract(
                "market_environment_analytics_batches", "ROOT", ("id",),
                "workspace_id = authorized_workspace_id.",
                ("id", "workspace_id", "scope_code", "indicator_code", "methodology_version",
                 "execution_engine_version", "start_date", "end_date", "target_period", "status",
                 "selected_series_count", "periods_evaluated", "outputs_computed", "outputs_persisted",
                 "outputs_reused", "outputs_skipped", "input_observation_count",
                 "started_at", "completed_at", "created_at"),
                ("RLS: ttl_app_runtime_workspace_select", "FK: workspace_id -> workspaces.id"),
            ),
            RelationContract(
                "market_environment_analytics_results", "SUPPORT", ("id",),
                "Parent-scope through market_environment_analytics_batches on batch_id AND "
                "parent.workspace_id = authorized_workspace_id; no direct workspace_id column.",
                ("id", "batch_id", "batch_sequence", "series_id", "indicator_id",
                 "observation_period_start", "comparison_period_start", "unit", "result_status",
                 "direction", "change_sign", "persisted_new", "calculated_at"),
                ("RLS: ttl_app_runtime_parent_select", "FK: batch_id -> analytics batch"),
            ),
            RelationContract(
                "market_environment_claim_context_snapshots", "SUPPORT", ("id",),
                "workspace_id = authorized_workspace_id AND verify the referenced ucs_claims row "
                "has the same workspace_id; current FKs do not enforce a composite workspace/claim key.",
                ("id", "workspace_id", "claim_id", "version_number", "snapshot_version",
                 "scope_period_start", "scope_period_end", "market_scope_code", "context_status",
                 "snapshot_hash", "created_at"),
                ("RLS: ttl_app_runtime_workspace_select",
                 "Separate FKs to workspace and claim; enforce claim/workspace equality in the reader"),
            ),
            RelationContract(
                "market_environment_acquisition_runs", "ROOT", ("id",),
                "requested_workspace_id IS NOT NULL AND requested_workspace_id = authorized_workspace_id; "
                "exclude null/unassigned runs.",
                ("id", "requested_workspace_id", "requested_by_user_id", "status",
                 "requested_start_date", "requested_end_date", "attempt_count", "max_attempts",
                 "records_received", "records_inserted", "records_revised", "records_unchanged",
                 "started_at", "completed_at", "created_at"),
                ("RLS: API and worker policies require requested_workspace_id = ttl.workspace_id",
                 "FK: requested_workspace_id -> workspaces.id ON DELETE SET NULL"),
            ),
            RelationContract(
                "market_environment_audit_events", "SUPPORT", ("id",),
                "provenance_scope = 'WORKSPACE' AND workspace_id = authorized_workspace_id; "
                "exclude PLATFORM and LEGACY_UNCLASSIFIED records.",
                ("id", "workspace_id", "provenance_scope", "actor_user_id", "event_type",
                 "entity_type", "entity_id", "created_at"),
                ("RLS: workspace SELECT requires WORKSPACE provenance and matching workspace_id",
                 "Platform audit access is separately gated and is not part of this workspace family"),
            ),
        ),
        excluded_relations=(
            ExcludedRelation("market_environment_connectors", "Shared connector catalogue; SELECT policy is not workspace-scoped."),
            ExcludedRelation("market_environment_datasets", "Shared dataset catalogue; SELECT policy is not workspace-scoped."),
            ExcludedRelation("market_environment_observations", "Shared market observations; API SELECT policy is not workspace-scoped."),
            ExcludedRelation("market_environment_releases", "Shared market releases; API SELECT policy is not workspace-scoped."),
            ExcludedRelation("market_environment_series", "Shared series catalogue; SELECT policy is not workspace-scoped."),
            ExcludedRelation("market_environment_sources", "Shared source catalogue; SELECT policy is not workspace-scoped."),
            ExcludedRelation("market_environment_states", "Shared state projection; SELECT policy is not workspace-scoped."),
            ExcludedRelation("market_environment_dimensions", "Shared dimension catalogue; not a workspace-owned record relation."),
            ExcludedRelation("market_environment_indicators", "Shared indicator catalogue; not a workspace-owned record relation."),
            ExcludedRelation("market_environment_state_scope_profiles", "Shared scope profile catalogue; not a workspace-owned record relation."),
        ),
        safety_notes=(
            "Metadata-only projection. Exclude request_payload, summary, input_snapshot, input_observation_ids, "
            "methodology_metadata, observation_references, environment_state_references, context_payload, "
            "requested_series_codes, request_fingerprint, idempotency_key, pagination_state, run_metadata, "
            "worker_id, lease_expires_at, next_attempt_at, error_message, error_code and event_payload.",
            "Acquisition runs with null requested_workspace_id are excluded. Audit events are limited to "
            "WORKSPACE provenance; PLATFORM and LEGACY_UNCLASSIFIED records are excluded.",
            "No shared/global Market Environment catalogue or observation relation is represented as tenant-owned.",
        ),
    ),
    "PROVIDER_REPORT": AdapterContract(
        "PROVIDER_REPORT", "provider_reporting_engine", "provider_report",
        CONTRACT_VERSION, "PARTIAL_METADATA_ONLY", "COMPOSITE_WORKSPACE_ARTIFACT_VERSION",
        "The enforced Provider Reporting path registers immutable provider-report bytes through the "
        "request-bound Artifact Integrity V2 bridge. This adapter inventories only those AIV2-backed "
        "SOURCE_REPORT records. Legacy/disabled InMemoryArtifactStore requests are not represented, and "
        "the generic Report Registry is not treated as Provider Reporting persistence.",
        (
            RelationContract(
                "ttl_artifact_integrity_records_v2", "ROOT",
                ("workspace_id", "artifact_id", "artifact_version"),
                "workspace_id = authorized_workspace_id; producer_domain = PROVIDER_REPORTING, "
                "producer_kind = RAW_PROVIDER_REPORT and artifact_role = SOURCE_REPORT. Only "
                "request-bound AIV2 registrations in this workspace are included; legacy/disabled "
                "in-memory report artifacts are outside this inventory.",
                (
                    "workspace_id", "artifact_id", "artifact_version", "registration_key",
                    "producer_domain", "producer_kind", "producer_artifact_ref", "producer_version",
                    "artifact_role", "classification", "byte_length", "content_sha256",
                    "canonical_content_sha256", "manifest_schema_id", "manifest_schema_version",
                    "manifest_sha256", "storage_provider", "storage_immutable", "created_at",
                    "provider_id", "report_id",
                ),
                (
                    "RLS enabled and forced",
                    "Composite primary key: workspace_id + artifact_id + artifact_version",
                    "Unique: workspace_id + registration_key",
                    "AIV2 registration bridge: register_provider_report_artifact",
                ),
            ),
            RelationContract(
                "ttl_artifact_integrity_components_v2", "SUPPORT",
                ("workspace_id", "artifact_id", "artifact_version", "component_id"),
                "workspace_id = authorized_workspace_id; preserve the composite parent key "
                "workspace_id + artifact_id + artifact_version and include only components whose "
                "parent AIV2 record is a PROVIDER_REPORTING / RAW_PROVIDER_REPORT / SOURCE_REPORT.",
                (
                    "workspace_id", "artifact_id", "artifact_version", "component_id",
                    "component_type", "ordinal", "byte_length", "media_type",
                    "content_sha256", "canonical_sha256", "created_at",
                ),
                (
                    "RLS enabled and forced",
                    "Composite foreign key to ttl_artifact_integrity_records_v2",
                ),
            ),
            RelationContract(
                "ttl_artifact_integrity_events_v2", "SUPPORT",
                ("event_id",),
                "workspace_id = authorized_workspace_id; preserve the composite parent key "
                "workspace_id + artifact_id + artifact_version and include only events whose "
                "parent AIV2 record is a PROVIDER_REPORTING / RAW_PROVIDER_REPORT / SOURCE_REPORT.",
                (
                    "event_id", "workspace_id", "artifact_id", "artifact_version",
                    "event_type", "event_sha256", "actor_user_id", "created_at",
                ),
                (
                    "RLS enabled and forced",
                    "Composite foreign key to ttl_artifact_integrity_records_v2",
                    "Event payload JSON is excluded",
                ),
            ),
        ),
        excluded_relations=(
            ExcludedRelation("report_registry", "Generic Report Registry is not the Provider Reporting Engine source-artifact persistence boundary."),
            ExcludedRelation("ttl_artifact_integrity_records_v2.storage_key", "Provider object keys are not exposed through Data Governance source inventory."),
            ExcludedRelation("ttl_artifact_integrity_records_v2.manifest_json", "Signed manifest payload is excluded; only schema identity and digest are projected."),
            ExcludedRelation("ttl_artifact_integrity_records_v2.source_lineage_json", "Raw source lineage JSON is excluded from metadata-only acquisition."),
            ExcludedRelation("ttl_artifact_integrity_records_v2.producer_metadata_json", "Only allowlisted provider_id and report_id values are extracted."),
            ExcludedRelation("ttl_artifact_integrity_components_v2.component_path", "Storage/component paths are excluded."),
            ExcludedRelation("ttl_artifact_integrity_components_v2.metadata_json", "Component metadata JSON is excluded."),
            ExcludedRelation("ttl_artifact_integrity_events_v2.event_payload_json", "Event payload JSON is excluded."),
        ),
        safety_notes=(
            "Only enforced requests carrying a request-bound Artifact Integrity V2 runtime produce inventory rows. "
            "Legacy/disabled InMemoryArtifactStore artifacts are not claimed as durably retained.",
            "Never expose storage_key, storage_version_id, manifest_json, manifest_signature_base64, "
            "signing_key_id, producer_metadata_json, source_lineage_json, component_path, component metadata "
            "or event payloads through this adapter.",
            "This adapter is read-only metadata inventory. It does not download artifacts, mutate provider "
            "Object Lock, change retention, execute archival, or perform disposition.",
        ),
    ),
    "PUBLIC_TRUST_RECORD": AdapterContract(
        "PUBLIC_TRUST_RECORD", "public_trust_layer_v2", "public_trust_record",
        CONTRACT_VERSION, "MAPPED_METADATA_ONLY", "COMPOSITE_WORKSPACE_KEYS_APPEND_ONLY",
        "Map the complete inspected Public Trust workspace record graph. Every relation is constrained by "
        "workspace_id = authorized_workspace_id and joins preserve composite workspace + subject, publication, "
        "snapshot or grant keys. Payloads, recipient secrets, disclosure bodies and free-text rationale are excluded. "
        "The append-only governance/event relations are metadata-only and remain non-activated.",
        (
            RelationContract(
                "ttl_ptl_subjects_v2", "ROOT", ("subject_id",),
                "workspace_id = authorized_workspace_id.",
                ("workspace_id", "subject_id", "subject_type", "subject_code", "profile_status",
                 "version", "created_at", "updated_at"),
                ("RLS: ttl_ptl_subjects_workspace_scope_v2", "Unique: workspace_id + subject_id"),
            ),
            RelationContract(
                "ttl_ptl_publications_v2", "ROOT", ("publication_id",),
                "workspace_id = authorized_workspace_id; join subject using workspace_id + subject_id.",
                ("workspace_id", "publication_id", "subject_id", "publication_type", "lifecycle_state",
                 "publication_version", "source_profile_version", "audience_class", "purpose_code",
                 "valid_from", "valid_to", "published_at", "created_at", "updated_at"),
                ("RLS: ttl_ptl_publications_workspace_scope_v2", "Unique: workspace_id + publication_id"),
            ),
            RelationContract(
                "ttl_ptl_artifacts_v2", "SUPPORT", ("workspace_id", "artifact_id", "artifact_version"),
                "workspace_id = authorized_workspace_id; preserve the composite primary key.",
                ("workspace_id", "artifact_id", "artifact_version", "artifact_type", "classification",
                 "purpose_code", "artifact_status", "render_input_sha256", "content_sha256",
                 "byte_length", "publication_authorized", "external_access_enabled", "created_at"),
                ("RLS: ttl_ptl_artifacts_workspace_select_v2", "Composite PK includes workspace_id"),
            ),
            RelationContract(
                "ttl_ptl_profile_configurations_v2", "SUPPORT", ("configuration_id",),
                "workspace_id = authorized_workspace_id; join subject using workspace_id + subject_id.",
                ("configuration_id", "workspace_id", "subject_id", "version", "created_at", "updated_at"),
                ("RLS: ttl_ptl_profile_configurations_workspace_scope_v2",
                 "FK: workspace_id + subject_id -> subjects"),
            ),
            RelationContract(
                "ttl_ptl_publication_snapshots_v2", "SUPPORT", ("snapshot_id",),
                "workspace_id = authorized_workspace_id; join publication using workspace_id + publication_id.",
                ("snapshot_id", "workspace_id", "publication_id", "publication_version",
                 "snapshot_kind", "schema_version", "snapshot_sha256", "created_at"),
                ("RLS: ttl_ptl_snapshots_workspace_select_v2",
                 "FK: workspace_id + publication_id -> publications"),
            ),
            RelationContract(
                "ttl_ptl_subject_relationships_v2", "SUPPORT", ("relationship_id",),
                "workspace_id = authorized_workspace_id; join both source and target subjects using "
                "workspace_id + subject_id.",
                ("relationship_id", "workspace_id", "source_subject_id", "target_subject_id",
                 "relationship_type", "effective_from", "effective_to", "created_at", "ended_at"),
                ("RLS: ttl_ptl_relationships_workspace_scope_v2",
                 "Composite FKs: workspace_id + source/target subject"),
            ),
            RelationContract(
                "ttl_ptl_publication_disclosure_snapshots_v2", "SUPPORT", ("snapshot_id",),
                "workspace_id = authorized_workspace_id; join publication and source publication snapshot "
                "using the validated composite workspace/publication/version/snapshot/hash lineage keys.",
                ("snapshot_id", "workspace_id", "publication_id", "publication_version",
                 "source_snapshot_id", "source_snapshot_sha256", "audience_class", "purpose_code",
                 "policy_version", "disclosure_sha256", "created_by_user_id", "created_at"),
                ("RLS enabled and forced", "Validated composite publication and source-snapshot lineage FKs"),
            ),
            RelationContract(
                "ttl_ptl_publication_approvals_v2", "SUPPORT", ("approval_id",),
                "workspace_id = authorized_workspace_id; preserve composite publication and disclosure-snapshot/hash references.",
                ("approval_id", "workspace_id", "publication_id", "publication_version",
                 "disclosure_snapshot_id", "disclosure_sha256", "approval_stage", "decision",
                 "actor_user_id", "created_at"),
                ("RLS enabled and forced", "Validated composite publication and disclosure snapshot FKs"),
            ),
            RelationContract(
                "ttl_ptl_publication_revision_links_v2", "SUPPORT", ("revision_id",),
                "workspace_id = authorized_workspace_id; preserve composite workspace keys for new and previous publications.",
                ("revision_id", "workspace_id", "new_publication_id", "previous_publication_id",
                 "created_by_user_id", "created_at"),
                ("RLS enabled and forced", "Validated composite FKs to new and previous publications"),
            ),
            RelationContract(
                "ttl_ptl_recipient_grants_v2", "SUPPORT", ("grant_id",),
                "workspace_id = authorized_workspace_id; join publication and disclosure snapshot using composite workspace keys.",
                ("grant_id", "workspace_id", "publication_id", "publication_version",
                 "disclosure_snapshot_id", "disclosure_sha256", "audience_class", "purpose_code",
                 "issued_by_user_id", "expires_at", "created_at"),
                ("RLS enabled and forced", "Validated composite publication and disclosure snapshot FKs"),
            ),
            RelationContract(
                "ttl_ptl_recipient_grant_events_v2", "SUPPORT", ("event_id",),
                "workspace_id = authorized_workspace_id; join grant using workspace_id + grant_id.",
                ("event_id", "workspace_id", "grant_id", "event_type", "actor_user_id", "created_at"),
                ("RLS enabled and forced", "Validated composite FK to recipient grant",
                 "Append-only UPDATE/DELETE and TRUNCATE guards"),
            ),
            RelationContract(
                "ttl_ptl_publication_governance_events_v2", "SUPPORT", ("event_id",),
                "workspace_id = authorized_workspace_id; preserve composite publication, snapshot and grant references.",
                ("event_id", "workspace_id", "publication_id", "event_sequence", "event_type",
                 "actor_user_id", "disclosure_snapshot_id", "recipient_grant_id",
                 "previous_event_sha256", "event_sha256", "created_at"),
                ("RLS enabled and forced", "Validated composite lineage FKs",
                 "Append-only UPDATE/DELETE and TRUNCATE guards"),
            ),
            RelationContract(
                "ttl_ptl_recipient_access_events_v2", "SUPPORT", ("event_id",),
                "workspace_id = authorized_workspace_id; preserve composite grant, publication and disclosure snapshot references.",
                ("event_id", "workspace_id", "publication_id", "grant_id", "disclosure_snapshot_id",
                 "publication_version", "audience_class", "purpose_code", "accessed_at"),
                ("RLS enabled and forced", "Validated composite grant/publication/snapshot FKs",
                 "Append-only UPDATE/DELETE and TRUNCATE guards"),
            ),
        ),
        safety_notes=(
            "Metadata-only projection. Exclude subject display/legal names, jurisdiction, URLs, descriptions, "
            "profile section JSON, snapshot_payload, artifact storage_key/file_name/source_lineage_json/scope_json/metadata, "
            "disclosure_payload, permitted_fields, redacted_fields, decision_reason, revision_reason, "
            "recipient_reference_sha256, token_sha256, grant-event reason, governance event_payload, "
            "access-event recipient hashes and all other free-text or recipient-secret fields.",
            "The seven lifecycle/event relations are present, workspace-scoped, and append-only in the inspected schema. "
            "Their event history is represented only by non-sensitive identifiers, event types, hashes and timestamps.",
            "All joins must retain composite workspace keys; never join by publication, subject, snapshot or grant ID alone.",
        ),
    ),
}

def get_adapter_contract_metadata(
    *,
    record_type_code: str,
    source_adapter_key: str,
    source_entity_kind: str,
    scope_kind: str,
    adapter_contract_version: str,
) -> dict[str, Any]:
    """Return a JSON-safe static contract summary; unknown/mismatched rows fail closed."""
    code = str(record_type_code or "").strip().upper()
    if str(scope_kind or "").strip().upper() != "WORKSPACE":
        return {
            "registry_version": REGISTRY_VERSION,
            "mapping_status": "NOT_WORKSPACE_SCOPED",
            "binding_status": "NOT_APPLICABLE",
            "activation_enabled": False,
            "scope_mode": "OUTSIDE_WORKSPACE_SCOPE",
            "scope_summary": "This record family is not assignable from workspace Data Governance.",
            "source_relations": [],
            "excluded_relations": [],
            "safety_notes": [],
        }

    contract = _ADAPTER_CONTRACTS.get(code)
    if contract is None:
        return {
            "registry_version": REGISTRY_VERSION,
            "mapping_status": "DEFERRED",
            "binding_status": "UNREGISTERED",
            "activation_enabled": False,
            "scope_mode": "UNRESOLVED",
            "scope_summary": "No platform-controlled adapter contract is registered for this workspace record family.",
            "source_relations": [],
            "excluded_relations": [],
            "safety_notes": ("Fail closed: no relation or field is inferred from catalogue values.",),
        }

    binding_matches = (
        source_adapter_key == contract.source_adapter_key
        and source_entity_kind == contract.source_entity_kind
        and adapter_contract_version == contract.contract_version
    )
    if not binding_matches:
        return {
            "registry_version": REGISTRY_VERSION,
            "mapping_status": "DEFERRED",
            "binding_status": "MISMATCH",
            "activation_enabled": False,
            "scope_mode": "UNRESOLVED",
            "scope_summary": "Catalogue adapter key, entity kind or contract version does not match the platform registry; source mapping is disabled.",
            "source_relations": [],
            "excluded_relations": [],
            "safety_notes": ("Fail closed: catalogue values are never used as SQL identifiers or query fragments.",),
        }

    return {
        "registry_version": REGISTRY_VERSION,
        "mapping_status": contract.mapping_status,
        "binding_status": "MATCH",
        "activation_enabled": False,
        "scope_mode": contract.scope_mode,
        "scope_summary": contract.scope_summary,
        "source_relations": [
            {
                "relation_name": relation.relation_name,
                "role": relation.role,
                "record_key": list(relation.record_key),
                "scope_rule": relation.scope_rule,
                "projection_fields": list(relation.projection_fields),
                "evidence": list(relation.evidence),
            }
            for relation in contract.relations
        ],
        "excluded_relations": [
            {"relation_name": item.relation_name, "reason": item.reason}
            for item in contract.excluded_relations
        ],
        "safety_notes": list(contract.safety_notes),
    }


def registered_workspace_record_types() -> tuple[str, ...]:
    """Stable sorted list of record codes covered by the registry."""
    return tuple(sorted(_ADAPTER_CONTRACTS))


def get_adapter_contract_definition(record_type_code: str) -> AdapterContract | None:
    """Return a frozen platform-owned contract definition for internal readers.

    Callers may inspect this immutable definition to verify that a separately
    implemented reader covers the exact registered ROOT relations. The
    definition is never populated from request data and must not be used to
    construct SQL identifiers or projection clauses.
    """
    return _ADAPTER_CONTRACTS.get(str(record_type_code or "").strip().upper())


def get_adapter_contract_for_test(record_type_code: str) -> AdapterContract | None:
    """Backward-compatible test helper; runtime code uses the named definition API."""
    return get_adapter_contract_definition(record_type_code)
