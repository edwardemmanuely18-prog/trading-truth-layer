"""DG-04B fixed-query acquisition of parent/composite-scoped support records.

This module is deliberately separate from the metadata-only adapter registry.
Each statement is platform-authored, read-only, field-allowlisted and bound to
an already-authorized workspace. Relation names supplied by callers are used
only for exact dictionary lookup and are never interpolated into SQL.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .adapter_registry import get_adapter_contract_definition
from .record_path import resolve_workspace_record_path
from .source_acquisition import (
    DataGovernanceSourceContextError,
    _require_verified_workspace_rls_scope,
    _validate_request,
)

_RELATION_NAME = re.compile(r"^[a-z][a-z0-9_]{1,127}$")


@dataclass(frozen=True, slots=True)
class SourceSupportReader:
    record_type_code: str
    source_relation: str
    parent_scope_mode: str
    statement: Any


# Never assemble SQL from the source_relation supplied to the API. Keep every
# query literal, every projection explicit, and every join workspace-bound.
_SOURCE_SUPPORT_READERS: dict[tuple[str, str], SourceSupportReader] = {
    # Administration / membership. Profile lineage is resolved only through
    # custom profiles owned by this workspace; system profiles are excluded.
    ("WORKSPACE_MEMBERSHIP", "workspace_member_access_assignments"): SourceSupportReader(
        "WORKSPACE_MEMBERSHIP", "workspace_member_access_assignments", "WORKSPACE_AND_OPTIONAL_MEMBER_OR_INVITE_PARENT",
        text("""
            SELECT 'WORKSPACE_MEMBERSHIP' AS record_type_code,
                   'workspace_member_access_assignments' AS source_relation,
                   source_row.id::text AS source_record_key,
                   COALESCE(source_row.membership_id::text, source_row.invitation_id::text) AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT a.id, a.workspace_id, a.membership_id, a.invitation_id,
                       a.profile_version_id, a.assignment_version, a.assignment_source,
                       a.status, a.starts_at, a.expires_at, a.created_at,
                       a.updated_at, a.baseline_code
                FROM public.workspace_member_access_assignments AS a
                LEFT JOIN public.workspace_memberships AS m
                  ON m.workspace_id = a.workspace_id AND m.id = a.membership_id
                LEFT JOIN public.workspace_invites AS i
                  ON i.workspace_id = a.workspace_id AND i.id = a.invitation_id
                LEFT JOIN public.workspace_access_profile_versions AS pv
                  ON pv.id = a.profile_version_id
                LEFT JOIN public.workspace_access_profiles AS p
                  ON p.id = pv.profile_id AND p.profile_type = 'custom'
                 AND p.workspace_id = a.workspace_id
                WHERE a.workspace_id = :workspace_id
                  AND (a.membership_id IS NULL OR m.id IS NOT NULL)
                  AND (a.invitation_id IS NULL OR i.id IS NOT NULL)
                  AND (a.profile_version_id IS NULL OR (pv.id IS NOT NULL AND p.id IS NOT NULL))
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("WORKSPACE_MEMBERSHIP", "workspace_access_scope_assignments"): SourceSupportReader(
        "WORKSPACE_MEMBERSHIP", "workspace_access_scope_assignments", "WORKSPACE_AND_ASSIGNMENT_PARENT",
        text("""
            SELECT 'WORKSPACE_MEMBERSHIP' AS record_type_code,
                   'workspace_access_scope_assignments' AS source_relation,
                   source_row.id::text AS source_record_key,
                   source_row.assignment_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT s.id, s.workspace_id, s.assignment_id, s.scope_kind,
                       s.resource_kind, s.domain_key, s.effective_at, s.expires_at, s.created_at
                FROM public.workspace_access_scope_assignments AS s
                INNER JOIN (
                    SELECT a.id, a.workspace_id, a.membership_id
                    FROM public.workspace_member_access_assignments AS a
                    LEFT JOIN public.workspace_memberships AS m
                      ON m.workspace_id = a.workspace_id AND m.id = a.membership_id
                    LEFT JOIN public.workspace_invites AS i
                      ON i.workspace_id = a.workspace_id AND i.id = a.invitation_id
                    LEFT JOIN public.workspace_access_profile_versions AS pv
                      ON pv.id = a.profile_version_id
                    LEFT JOIN public.workspace_access_profiles AS p
                      ON p.id = pv.profile_id AND p.profile_type = 'custom'
                     AND p.workspace_id = a.workspace_id
                    WHERE a.workspace_id = :workspace_id
                      AND (a.membership_id IS NULL OR m.id IS NOT NULL)
                      AND (a.invitation_id IS NULL OR i.id IS NOT NULL)
                      AND (a.profile_version_id IS NULL OR (pv.id IS NOT NULL AND p.id IS NOT NULL))
                ) AS a
                  ON a.workspace_id = s.workspace_id
                 AND a.id = s.assignment_id
                WHERE s.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("WORKSPACE_MEMBERSHIP", "workspace_domain_access_grants"): SourceSupportReader(
        "WORKSPACE_MEMBERSHIP", "workspace_domain_access_grants", "WORKSPACE_ASSIGNMENT_AND_SCOPE_PARENT",
        text("""
            SELECT 'WORKSPACE_MEMBERSHIP' AS record_type_code,
                   'workspace_domain_access_grants' AS source_relation,
                   source_row.id::text AS source_record_key,
                   source_row.assignment_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT g.id, g.workspace_id, g.assignment_id, g.domain_key,
                       g.access_level, g.status, g.issued_at, g.expires_at, g.revoked_at
                FROM public.workspace_domain_access_grants AS g
                INNER JOIN (
                    SELECT a.id, a.workspace_id, a.membership_id
                    FROM public.workspace_member_access_assignments AS a
                    LEFT JOIN public.workspace_memberships AS m
                      ON m.workspace_id = a.workspace_id AND m.id = a.membership_id
                    LEFT JOIN public.workspace_invites AS i
                      ON i.workspace_id = a.workspace_id AND i.id = a.invitation_id
                    LEFT JOIN public.workspace_access_profile_versions AS pv
                      ON pv.id = a.profile_version_id
                    LEFT JOIN public.workspace_access_profiles AS p
                      ON p.id = pv.profile_id AND p.profile_type = 'custom'
                     AND p.workspace_id = a.workspace_id
                    WHERE a.workspace_id = :workspace_id
                      AND (a.membership_id IS NULL OR m.id IS NOT NULL)
                      AND (a.invitation_id IS NULL OR i.id IS NOT NULL)
                      AND (a.profile_version_id IS NULL OR (pv.id IS NOT NULL AND p.id IS NOT NULL))
                ) AS a
                  ON a.workspace_id = g.workspace_id
                 AND a.id = g.assignment_id
                INNER JOIN public.workspace_access_scope_assignments AS s
                  ON s.workspace_id = g.workspace_id AND s.id = g.scope_assignment_id
                 AND s.assignment_id = a.id
                WHERE g.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("WORKSPACE_MEMBERSHIP", "workspace_elevated_permission_grants"): SourceSupportReader(
        "WORKSPACE_MEMBERSHIP", "workspace_elevated_permission_grants", "WORKSPACE_ASSIGNMENT_AND_SCOPE_PARENT",
        text("""
            SELECT 'WORKSPACE_MEMBERSHIP' AS record_type_code,
                   'workspace_elevated_permission_grants' AS source_relation,
                   source_row.id::text AS source_record_key,
                   source_row.assignment_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT g.id, g.workspace_id, g.assignment_id, g.domain_key,
                       g.action_key, g.status, g.created_at, g.effective_at,
                       g.expires_at, g.revoked_at, g.decided_at
                FROM public.workspace_elevated_permission_grants AS g
                INNER JOIN (
                    SELECT a.id, a.workspace_id, a.membership_id
                    FROM public.workspace_member_access_assignments AS a
                    LEFT JOIN public.workspace_memberships AS m
                      ON m.workspace_id = a.workspace_id AND m.id = a.membership_id
                    LEFT JOIN public.workspace_invites AS i
                      ON i.workspace_id = a.workspace_id AND i.id = a.invitation_id
                    LEFT JOIN public.workspace_access_profile_versions AS pv
                      ON pv.id = a.profile_version_id
                    LEFT JOIN public.workspace_access_profiles AS p
                      ON p.id = pv.profile_id AND p.profile_type = 'custom'
                     AND p.workspace_id = a.workspace_id
                    WHERE a.workspace_id = :workspace_id
                      AND (a.membership_id IS NULL OR m.id IS NOT NULL)
                      AND (a.invitation_id IS NULL OR i.id IS NOT NULL)
                      AND (a.profile_version_id IS NULL OR (pv.id IS NOT NULL AND p.id IS NOT NULL))
                ) AS a
                  ON a.workspace_id = g.workspace_id
                 AND a.id = g.assignment_id
                INNER JOIN public.workspace_access_scope_assignments AS s
                  ON s.workspace_id = g.workspace_id AND s.id = g.scope_assignment_id
                 AND s.assignment_id = a.id
                WHERE g.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("WORKSPACE_MEMBERSHIP", "workspace_access_reviews"): SourceSupportReader(
        "WORKSPACE_MEMBERSHIP", "workspace_access_reviews", "WORKSPACE_AND_OPTIONAL_MEMBER_OR_ASSIGNMENT_PARENT",
        text("""
            SELECT 'WORKSPACE_MEMBERSHIP' AS record_type_code,
                   'workspace_access_reviews' AS source_relation,
                   source_row.id::text AS source_record_key,
                   COALESCE(source_row.membership_id::text, source_row.assignment_id::text) AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT r.id, r.workspace_id, r.membership_id, r.assignment_id,
                       r.review_status, r.outcome, r.due_at, r.reviewed_at, r.created_at
                FROM public.workspace_access_reviews AS r
                LEFT JOIN public.workspace_memberships AS m
                  ON m.workspace_id = r.workspace_id AND m.id = r.membership_id
                LEFT JOIN (
                    SELECT a.id, a.workspace_id, a.membership_id
                    FROM public.workspace_member_access_assignments AS a
                    LEFT JOIN public.workspace_memberships AS m
                      ON m.workspace_id = a.workspace_id AND m.id = a.membership_id
                    LEFT JOIN public.workspace_invites AS i
                      ON i.workspace_id = a.workspace_id AND i.id = a.invitation_id
                    LEFT JOIN public.workspace_access_profile_versions AS pv
                      ON pv.id = a.profile_version_id
                    LEFT JOIN public.workspace_access_profiles AS p
                      ON p.id = pv.profile_id AND p.profile_type = 'custom'
                     AND p.workspace_id = a.workspace_id
                    WHERE a.workspace_id = :workspace_id
                      AND (a.membership_id IS NULL OR m.id IS NOT NULL)
                      AND (a.invitation_id IS NULL OR i.id IS NOT NULL)
                      AND (a.profile_version_id IS NULL OR (pv.id IS NOT NULL AND p.id IS NOT NULL))
                ) AS a
                  ON a.workspace_id = r.workspace_id
                 AND a.id = r.assignment_id
                WHERE r.workspace_id = :workspace_id
                  AND (r.membership_id IS NULL OR m.id IS NOT NULL)
                  AND (r.assignment_id IS NULL OR a.id IS NOT NULL)
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("WORKSPACE_MEMBERSHIP", "workspace_invites"): SourceSupportReader(
        "WORKSPACE_MEMBERSHIP", "workspace_invites", "DIRECT_WORKSPACE",
        text("""
            SELECT 'WORKSPACE_MEMBERSHIP' AS record_type_code,
                   'workspace_invites' AS source_relation,
                   source_row.id::text AS source_record_key,
                   NULL::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, workspace_id, role, status, created_at, expires_at,
                       accepted_at, revoked_at, updated_at
                FROM public.workspace_invites
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("WORKSPACE_MEMBERSHIP", "workspace_founder_bootstraps_v2"): SourceSupportReader(
        "WORKSPACE_MEMBERSHIP", "workspace_founder_bootstraps_v2", "WORKSPACE_MEMBERSHIP_AND_ASSIGNMENT_COMPOSITE_PARENT",
        text("""
            SELECT 'WORKSPACE_MEMBERSHIP' AS record_type_code,
                   'workspace_founder_bootstraps_v2' AS source_relation,
                   source_row.id::text AS source_record_key,
                   source_row.assignment_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT b.id, b.workspace_id, b.membership_id, b.assignment_id,
                       b.assignment_version, b.created_at
                FROM public.workspace_founder_bootstraps_v2 AS b
                INNER JOIN public.workspace_memberships AS m
                  ON m.workspace_id = b.workspace_id AND m.id = b.membership_id
                INNER JOIN (
                    SELECT a.id, a.workspace_id, a.membership_id
                    FROM public.workspace_member_access_assignments AS a
                    LEFT JOIN public.workspace_memberships AS m
                      ON m.workspace_id = a.workspace_id AND m.id = a.membership_id
                    LEFT JOIN public.workspace_invites AS i
                      ON i.workspace_id = a.workspace_id AND i.id = a.invitation_id
                    LEFT JOIN public.workspace_access_profile_versions AS pv
                      ON pv.id = a.profile_version_id
                    LEFT JOIN public.workspace_access_profiles AS p
                      ON p.id = pv.profile_id AND p.profile_type = 'custom'
                     AND p.workspace_id = a.workspace_id
                    WHERE a.workspace_id = :workspace_id
                      AND (a.membership_id IS NULL OR m.id IS NOT NULL)
                      AND (a.invitation_id IS NULL OR i.id IS NOT NULL)
                      AND (a.profile_version_id IS NULL OR (pv.id IS NOT NULL AND p.id IS NOT NULL))
                ) AS a
                  ON a.workspace_id = b.workspace_id
                 AND a.id = b.assignment_id
                 AND a.membership_id = m.id
                WHERE b.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("WORKSPACE_MEMBERSHIP", "workspace_access_profiles"): SourceSupportReader(
        "WORKSPACE_MEMBERSHIP", "workspace_access_profiles", "CUSTOM_PROFILE_WORKSPACE_SCOPE",
        text("""
            SELECT 'WORKSPACE_MEMBERSHIP' AS record_type_code,
                   'workspace_access_profiles' AS source_relation,
                   source_row.id::text AS source_record_key,
                   NULL::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, workspace_id, profile_type, profile_code,
                       status, created_at, updated_at, archived_at
                FROM public.workspace_access_profiles
                WHERE profile_type = 'custom' AND workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("WORKSPACE_MEMBERSHIP", "workspace_access_profile_versions"): SourceSupportReader(
        "WORKSPACE_MEMBERSHIP", "workspace_access_profile_versions", "CUSTOM_PROFILE_PARENT_SCOPE",
        text("""
            SELECT 'WORKSPACE_MEMBERSHIP' AS record_type_code,
                   'workspace_access_profile_versions' AS source_relation,
                   source_row.id::text AS source_record_key,
                   source_row.profile_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT v.id, v.profile_id, v.version_number, v.status,
                       v.content_hash, v.created_at, v.published_at, v.retired_at
                FROM public.workspace_access_profile_versions AS v
                INNER JOIN public.workspace_access_profiles AS p
                  ON p.id = v.profile_id
                 AND p.profile_type = 'custom'
                 AND p.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("WORKSPACE_MEMBERSHIP", "workspace_access_profile_domain_grants"): SourceSupportReader(
        "WORKSPACE_MEMBERSHIP", "workspace_access_profile_domain_grants", "CUSTOM_PROFILE_VERSION_PARENT_SCOPE",
        text("""
            SELECT 'WORKSPACE_MEMBERSHIP' AS record_type_code,
                   'workspace_access_profile_domain_grants' AS source_relation,
                   source_row.id::text AS source_record_key,
                   source_row.profile_version_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT g.id, g.profile_version_id, g.domain_key,
                       g.access_level, g.created_at
                FROM public.workspace_access_profile_domain_grants AS g
                INNER JOIN public.workspace_access_profile_versions AS v
                  ON v.id = g.profile_version_id
                INNER JOIN public.workspace_access_profiles AS p
                  ON p.id = v.profile_id
                 AND p.profile_type = 'custom'
                 AND p.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),

    # Trading ingestion provenance, scoped directly to the workspace.
    ("TRADING_RECORD", "import_batches"): SourceSupportReader(
        "TRADING_RECORD", "import_batches", "DIRECT_WORKSPACE",
        text("""
            SELECT 'TRADING_RECORD' AS record_type_code,
                   'import_batches' AS source_relation,
                   source_row.id::text AS source_record_key,
                   source_row.ingestion_session_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT b.id, b.workspace_id, b.source_type, b.rows_received,
                       b.rows_imported, b.rows_rejected, b.rows_skipped_duplicates,
                       b.created_at, b.ingestion_session_id, b.batch_hash
                FROM public.import_batches AS b
                LEFT JOIN public.ingestion_sessions AS s
                  ON s.workspace_id = b.workspace_id AND s.id = b.ingestion_session_id
                WHERE b.workspace_id = :workspace_id
                  AND (b.ingestion_session_id IS NULL OR s.id IS NOT NULL)
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("TRADING_RECORD", "import_jobs"): SourceSupportReader(
        "TRADING_RECORD", "import_jobs", "DIRECT_WORKSPACE",
        text("""
            SELECT 'TRADING_RECORD' AS record_type_code,
                   'import_jobs' AS source_relation,
                   source_row.id::text AS source_record_key,
                   NULL::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, workspace_id, file_type, status,
                       records_detected, imported_records, created_at
                FROM public.import_jobs
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("TRADING_RECORD", "ingestion_sessions"): SourceSupportReader(
        "TRADING_RECORD", "ingestion_sessions", "DIRECT_WORKSPACE",
        text("""
            SELECT 'TRADING_RECORD' AS record_type_code,
                   'ingestion_sessions' AS source_relation,
                   source_row.id::text AS source_record_key,
                   NULL::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, workspace_id, source_type, ingestion_mode, session_status,
                       rows_received, rows_imported, rows_rejected, rows_skipped_duplicates,
                       ingestion_fingerprint, created_at
                FROM public.ingestion_sessions
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),

    # Claim audit/governance lineage. If a claim is referenced, the relation
    # is retained only when the referenced claim belongs to this workspace.
    ("CLAIM_RECORD", "ucs_audit_events"): SourceSupportReader(
        "CLAIM_RECORD", "ucs_audit_events", "WORKSPACE_AND_OPTIONAL_CLAIM_PARENT",
        text("""
            SELECT 'CLAIM_RECORD' AS record_type_code,
                   'ucs_audit_events' AS source_relation,
                   source_row.id::text AS source_record_key,
                   source_row.claim_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT e.id, e.workspace_id, e.claim_id, e.version_number,
                       e.event_category, e.event_type, e.occurred_at, e.created_at, e.claim_hash
                FROM public.ucs_audit_events AS e
                LEFT JOIN public.ucs_claims AS c
                  ON c.workspace_id = e.workspace_id AND c.id = e.claim_id
                WHERE e.workspace_id = :workspace_id
                  AND (e.claim_id IS NULL OR c.id IS NOT NULL)
            ) AS source_row
            ORDER BY source_row.created_at DESC, source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("CLAIM_RECORD", "ucs_claim_governance_records"): SourceSupportReader(
        "CLAIM_RECORD", "ucs_claim_governance_records", "CLAIM_COMPOSITE_PARENT_SCOPE",
        text("""
            SELECT 'CLAIM_RECORD' AS record_type_code,
                   'ucs_claim_governance_records' AS source_relation,
                   source_row.id::text AS source_record_key,
                   source_row.claim_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT g.id, g.workspace_id, g.claim_id, g.version_number,
                       g.record_type, g.status, g.record_hash, g.created_at,
                       g.updated_at, g.resolved_at
                FROM public.ucs_claim_governance_records AS g
                INNER JOIN public.ucs_claims AS c
                  ON c.workspace_id = g.workspace_id AND c.id = g.claim_id
                WHERE g.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.created_at DESC, source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),

    # IIS: event rows with an investigation identifier and all finding /
    # remediation rows are bound to a case by workspace_id + investigation_id.
    ("INVESTIGATION_CASE", "ttl_investigation_events_v2"): SourceSupportReader(
        "INVESTIGATION_CASE", "ttl_investigation_events_v2", "WORKSPACE_AND_OPTIONAL_CASE_COMPOSITE_SCOPE",
        text("""
            SELECT 'INVESTIGATION_CASE' AS record_type_code,
                   'ttl_investigation_events_v2' AS source_relation,
                   source_row.event_id::text AS source_record_key,
                   CASE WHEN source_row.investigation_id IS NULL THEN NULL::text
                        ELSE source_row.workspace_id::text || ':' || source_row.investigation_id::text END AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT e.event_id, e.workspace_id, e.investigation_id, e.event_type,
                       e.occurred_at, e.aggregate_type, e.aggregate_id, e.event_sequence,
                       e.correlation_id, e.causation_id, e.event_hash,
                       e.previous_event_id, e.previous_event_hash, e.recorded_at
                FROM public.ttl_investigation_events_v2 AS e
                INNER JOIN public.ttl_investigation_cases_v2 AS c
                  ON c.workspace_id = e.workspace_id AND c.investigation_id = e.investigation_id
                WHERE e.workspace_id = :workspace_id
                  AND e.investigation_id IS NOT NULL
            ) AS source_row
            ORDER BY source_row.occurred_at DESC, source_row.event_sequence DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("INVESTIGATION_CASE", "ttl_investigation_findings_v2"): SourceSupportReader(
        "INVESTIGATION_CASE", "ttl_investigation_findings_v2", "CASE_PARENT_SCOPE",
        text("""
            SELECT 'INVESTIGATION_CASE' AS record_type_code,
                   'ttl_investigation_findings_v2' AS source_relation,
                   source_row.finding_id::text AS source_record_key,
                   source_row.parent_workspace_id::text || ':' || source_row.investigation_id::text AS parent_record_key,
                   to_jsonb(source_row) - 'parent_workspace_id' AS record_metadata
            FROM (
                SELECT f.finding_id, f.investigation_id, f.finding_type,
                       f.status, f.materiality, f.detected_at, f.resolved_at,
                       c.workspace_id AS parent_workspace_id
                FROM public.ttl_investigation_findings_v2 AS f
                INNER JOIN public.ttl_investigation_cases_v2 AS c
                  ON c.investigation_id = f.investigation_id
                WHERE c.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.detected_at DESC, source_row.finding_id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("INVESTIGATION_CASE", "ttl_investigation_remediations_v2"): SourceSupportReader(
        "INVESTIGATION_CASE", "ttl_investigation_remediations_v2", "CASE_PARENT_SCOPE",
        text("""
            SELECT 'INVESTIGATION_CASE' AS record_type_code,
                   'ttl_investigation_remediations_v2' AS source_relation,
                   source_row.remediation_id::text AS source_record_key,
                   source_row.parent_workspace_id::text || ':' || source_row.investigation_id::text AS parent_record_key,
                   to_jsonb(source_row) - 'parent_workspace_id' AS record_metadata
            FROM (
                SELECT r.remediation_id, r.investigation_id, r.action_type,
                       r.status, r.due_at, r.completed_at,
                       c.workspace_id AS parent_workspace_id
                FROM public.ttl_investigation_remediations_v2 AS r
                INNER JOIN public.ttl_investigation_cases_v2 AS c
                  ON c.investigation_id = r.investigation_id
                WHERE c.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.due_at NULLS LAST, source_row.remediation_id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("INVESTIGATION_PRESERVATION", "ttl_iis_evidence_links_v2"): SourceSupportReader(
        "INVESTIGATION_PRESERVATION", "ttl_iis_evidence_links_v2", "CASE_COMPOSITE_WORKSPACE_SCOPE",
        text("""
            SELECT 'INVESTIGATION_PRESERVATION' AS record_type_code,
                   'ttl_iis_evidence_links_v2' AS source_relation,
                   source_row.evidence_link_id::text AS source_record_key,
                   source_row.investigation_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT e.evidence_link_id, e.workspace_id, e.investigation_id,
                       e.canonical_evidence_id, e.evidence_version, e.evidence_type,
                       e.evidence_hash, e.registry_lifecycle, e.relationship_type,
                       e.target_type, e.target_id, e.independence_status,
                       e.dependency_group, e.linked_at
                FROM public.ttl_iis_evidence_links_v2 AS e
                INNER JOIN public.ttl_investigation_cases_v2 AS c
                  ON c.workspace_id = e.workspace_id AND c.investigation_id = e.investigation_id
                WHERE e.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.linked_at DESC, source_row.evidence_link_id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),

    # Market Environment support rows. Batch results inherit the workspace
    # through their batch; claim context verifies the claim/workspace pair;
    # audit rows are restricted to WORKSPACE provenance.
    ("MARKET_ENVIRONMENT_RECORD", "market_environment_analytics_results"): SourceSupportReader(
        "MARKET_ENVIRONMENT_RECORD", "market_environment_analytics_results", "ANALYTICS_BATCH_PARENT_SCOPE",
        text("""
            SELECT 'MARKET_ENVIRONMENT_RECORD' AS record_type_code,
                   'market_environment_analytics_results' AS source_relation,
                   source_row.id::text AS source_record_key,
                   source_row.batch_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT r.id, r.batch_id, r.batch_sequence, r.series_id, r.indicator_id,
                       r.observation_period_start, r.comparison_period_start, r.unit,
                       r.result_status, r.direction, r.change_sign, r.persisted_new, r.calculated_at
                FROM public.market_environment_analytics_results AS r
                INNER JOIN public.market_environment_analytics_batches AS b
                  ON b.id = r.batch_id
                WHERE b.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.batch_id, source_row.batch_sequence, source_row.id
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("MARKET_ENVIRONMENT_RECORD", "market_environment_claim_context_snapshots"): SourceSupportReader(
        "MARKET_ENVIRONMENT_RECORD", "market_environment_claim_context_snapshots", "CLAIM_WORKSPACE_COMPOSITE_SCOPE",
        text("""
            SELECT 'MARKET_ENVIRONMENT_RECORD' AS record_type_code,
                   'market_environment_claim_context_snapshots' AS source_relation,
                   source_row.id::text AS source_record_key,
                   source_row.claim_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT s.id, s.workspace_id, s.claim_id, s.version_number,
                       s.snapshot_version, s.scope_period_start, s.scope_period_end,
                       s.market_scope_code, s.context_status, s.snapshot_hash, s.created_at
                FROM public.market_environment_claim_context_snapshots AS s
                INNER JOIN public.ucs_claims AS c
                  ON c.workspace_id = s.workspace_id AND c.id = s.claim_id
                WHERE s.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.created_at DESC, source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("MARKET_ENVIRONMENT_RECORD", "market_environment_audit_events"): SourceSupportReader(
        "MARKET_ENVIRONMENT_RECORD", "market_environment_audit_events", "WORKSPACE_PROVENANCE_SCOPE",
        text("""
            SELECT 'MARKET_ENVIRONMENT_RECORD' AS record_type_code,
                   'market_environment_audit_events' AS source_relation,
                   source_row.id::text AS source_record_key,
                   NULL::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, workspace_id, provenance_scope, actor_user_id,
                       event_type, entity_type, entity_id, created_at
                FROM public.market_environment_audit_events
                WHERE provenance_scope = 'WORKSPACE' AND workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.created_at DESC, source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),

    # Public Trust Layer. Every cross-table join retains the complete workspace
    # key and all publication / version / snapshot / hash lineage dimensions.
    ("PUBLIC_TRUST_RECORD", "ttl_ptl_artifacts_v2"): SourceSupportReader(
        "PUBLIC_TRUST_RECORD", "ttl_ptl_artifacts_v2", "COMPOSITE_WORKSPACE_ARTIFACT_KEY",
        text("""
            SELECT 'PUBLIC_TRUST_RECORD' AS record_type_code,
                   'ttl_ptl_artifacts_v2' AS source_relation,
                   source_row.workspace_id::text || ':' || source_row.artifact_id::text || ':' || source_row.artifact_version::text AS source_record_key,
                   NULL::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT workspace_id, artifact_id, artifact_version, artifact_type,
                       classification, purpose_code, artifact_status, render_input_sha256,
                       content_sha256, byte_length, publication_authorized,
                       external_access_enabled, created_at
                FROM public.ttl_ptl_artifacts_v2
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.artifact_id, source_row.artifact_version
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("PUBLIC_TRUST_RECORD", "ttl_ptl_profile_configurations_v2"): SourceSupportReader(
        "PUBLIC_TRUST_RECORD", "ttl_ptl_profile_configurations_v2", "SUBJECT_COMPOSITE_PARENT_SCOPE",
        text("""
            SELECT 'PUBLIC_TRUST_RECORD' AS record_type_code,
                   'ttl_ptl_profile_configurations_v2' AS source_relation,
                   source_row.configuration_id::text AS source_record_key,
                   source_row.subject_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT c.configuration_id, c.workspace_id, c.subject_id,
                       c.version, c.created_at, c.updated_at
                FROM public.ttl_ptl_profile_configurations_v2 AS c
                INNER JOIN public.ttl_ptl_subjects_v2 AS s
                  ON s.workspace_id = c.workspace_id AND s.subject_id = c.subject_id
                WHERE c.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.configuration_id
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("PUBLIC_TRUST_RECORD", "ttl_ptl_publication_snapshots_v2"): SourceSupportReader(
        "PUBLIC_TRUST_RECORD", "ttl_ptl_publication_snapshots_v2", "PUBLICATION_COMPOSITE_PARENT_SCOPE",
        text("""
            SELECT 'PUBLIC_TRUST_RECORD' AS record_type_code,
                   'ttl_ptl_publication_snapshots_v2' AS source_relation,
                   source_row.snapshot_id::text AS source_record_key,
                   source_row.publication_id::text || ':' || source_row.publication_version::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT s.snapshot_id, s.workspace_id, s.publication_id, s.publication_version,
                       s.snapshot_kind, s.schema_version, s.snapshot_sha256, s.created_at
                FROM public.ttl_ptl_publication_snapshots_v2 AS s
                INNER JOIN public.ttl_ptl_publications_v2 AS p
                  ON p.workspace_id = s.workspace_id AND p.publication_id = s.publication_id
                 AND p.publication_version = s.publication_version
                WHERE s.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.publication_id, source_row.publication_version, source_row.snapshot_id
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("PUBLIC_TRUST_RECORD", "ttl_ptl_subject_relationships_v2"): SourceSupportReader(
        "PUBLIC_TRUST_RECORD", "ttl_ptl_subject_relationships_v2", "BOTH_SUBJECTS_COMPOSITE_PARENT_SCOPE",
        text("""
            SELECT 'PUBLIC_TRUST_RECORD' AS record_type_code,
                   'ttl_ptl_subject_relationships_v2' AS source_relation,
                   source_row.relationship_id::text AS source_record_key,
                   source_row.source_subject_id::text || ':' || source_row.target_subject_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT r.relationship_id, r.workspace_id, r.source_subject_id,
                       r.target_subject_id, r.relationship_type, r.effective_from,
                       r.effective_to, r.created_at, r.ended_at
                FROM public.ttl_ptl_subject_relationships_v2 AS r
                INNER JOIN public.ttl_ptl_subjects_v2 AS source_subject
                  ON source_subject.workspace_id = r.workspace_id
                 AND source_subject.subject_id = r.source_subject_id
                INNER JOIN public.ttl_ptl_subjects_v2 AS target_subject
                  ON target_subject.workspace_id = r.workspace_id
                 AND target_subject.subject_id = r.target_subject_id
                WHERE r.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.relationship_id
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("PUBLIC_TRUST_RECORD", "ttl_ptl_publication_disclosure_snapshots_v2"): SourceSupportReader(
        "PUBLIC_TRUST_RECORD", "ttl_ptl_publication_disclosure_snapshots_v2", "PUBLICATION_AND_SOURCE_SNAPSHOT_COMPOSITE_LINEAGE",
        text("""
            SELECT 'PUBLIC_TRUST_RECORD' AS record_type_code,
                   'ttl_ptl_publication_disclosure_snapshots_v2' AS source_relation,
                   source_row.snapshot_id::text AS source_record_key,
                   source_row.publication_id::text || ':' || source_row.publication_version::text || ':' || source_row.source_snapshot_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT d.snapshot_id, d.workspace_id, d.publication_id, d.publication_version,
                       d.source_snapshot_id, d.source_snapshot_sha256, d.audience_class,
                       d.purpose_code, d.policy_version, d.disclosure_sha256,
                       d.created_by_user_id, d.created_at
                FROM public.ttl_ptl_publication_disclosure_snapshots_v2 AS d
                INNER JOIN public.ttl_ptl_publications_v2 AS p
                  ON p.workspace_id = d.workspace_id AND p.publication_id = d.publication_id
                 AND p.publication_version = d.publication_version
                INNER JOIN public.ttl_ptl_publication_snapshots_v2 AS s
                  ON s.workspace_id = d.workspace_id AND s.publication_id = d.publication_id
                 AND s.publication_version = d.publication_version
                 AND s.snapshot_id = d.source_snapshot_id
                 AND s.snapshot_sha256 = d.source_snapshot_sha256
                WHERE d.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.publication_id, source_row.publication_version, source_row.snapshot_id
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("PUBLIC_TRUST_RECORD", "ttl_ptl_publication_approvals_v2"): SourceSupportReader(
        "PUBLIC_TRUST_RECORD", "ttl_ptl_publication_approvals_v2", "PUBLICATION_AND_DISCLOSURE_COMPOSITE_LINEAGE",
        text("""
            SELECT 'PUBLIC_TRUST_RECORD' AS record_type_code,
                   'ttl_ptl_publication_approvals_v2' AS source_relation,
                   source_row.approval_id::text AS source_record_key,
                   source_row.publication_id::text || ':' || source_row.publication_version::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT a.approval_id, a.workspace_id, a.publication_id,
                       a.publication_version, a.disclosure_snapshot_id,
                       a.disclosure_sha256, a.approval_stage, a.decision,
                       a.actor_user_id, a.created_at
                FROM public.ttl_ptl_publication_approvals_v2 AS a
                INNER JOIN public.ttl_ptl_publications_v2 AS p
                  ON p.workspace_id = a.workspace_id AND p.publication_id = a.publication_id
                 AND p.publication_version = a.publication_version
                INNER JOIN public.ttl_ptl_publication_disclosure_snapshots_v2 AS d
                  ON d.workspace_id = a.workspace_id AND d.snapshot_id = a.disclosure_snapshot_id
                 AND d.publication_id = a.publication_id AND d.publication_version = a.publication_version
                 AND d.disclosure_sha256 = a.disclosure_sha256
                WHERE a.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.created_at DESC, source_row.approval_id
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("PUBLIC_TRUST_RECORD", "ttl_ptl_publication_revision_links_v2"): SourceSupportReader(
        "PUBLIC_TRUST_RECORD", "ttl_ptl_publication_revision_links_v2", "BOTH_PUBLICATIONS_COMPOSITE_PARENT_SCOPE",
        text("""
            SELECT 'PUBLIC_TRUST_RECORD' AS record_type_code,
                   'ttl_ptl_publication_revision_links_v2' AS source_relation,
                   source_row.revision_id::text AS source_record_key,
                   source_row.new_publication_id::text || ':' || source_row.previous_publication_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT r.revision_id, r.workspace_id, r.new_publication_id,
                       r.previous_publication_id, r.created_by_user_id, r.created_at
                FROM public.ttl_ptl_publication_revision_links_v2 AS r
                INNER JOIN public.ttl_ptl_publications_v2 AS new_publication
                  ON new_publication.workspace_id = r.workspace_id
                 AND new_publication.publication_id = r.new_publication_id
                INNER JOIN public.ttl_ptl_publications_v2 AS previous_publication
                  ON previous_publication.workspace_id = r.workspace_id
                 AND previous_publication.publication_id = r.previous_publication_id
                WHERE r.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.created_at DESC, source_row.revision_id
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("PUBLIC_TRUST_RECORD", "ttl_ptl_recipient_grants_v2"): SourceSupportReader(
        "PUBLIC_TRUST_RECORD", "ttl_ptl_recipient_grants_v2", "PUBLICATION_AND_DISCLOSURE_COMPOSITE_PARENT_SCOPE",
        text("""
            SELECT 'PUBLIC_TRUST_RECORD' AS record_type_code,
                   'ttl_ptl_recipient_grants_v2' AS source_relation,
                   source_row.grant_id::text AS source_record_key,
                   source_row.publication_id::text || ':' || source_row.publication_version::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT g.grant_id, g.workspace_id, g.publication_id, g.publication_version,
                       g.disclosure_snapshot_id, g.disclosure_sha256, g.audience_class,
                       g.purpose_code, g.issued_by_user_id, g.expires_at, g.created_at
                FROM public.ttl_ptl_recipient_grants_v2 AS g
                INNER JOIN public.ttl_ptl_publications_v2 AS p
                  ON p.workspace_id = g.workspace_id AND p.publication_id = g.publication_id
                 AND p.publication_version = g.publication_version
                INNER JOIN public.ttl_ptl_publication_disclosure_snapshots_v2 AS d
                  ON d.workspace_id = g.workspace_id AND d.snapshot_id = g.disclosure_snapshot_id
                 AND d.publication_id = g.publication_id AND d.publication_version = g.publication_version
                 AND d.disclosure_sha256 = g.disclosure_sha256
                WHERE g.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.created_at DESC, source_row.grant_id
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("PUBLIC_TRUST_RECORD", "ttl_ptl_recipient_grant_events_v2"): SourceSupportReader(
        "PUBLIC_TRUST_RECORD", "ttl_ptl_recipient_grant_events_v2", "RECIPIENT_GRANT_COMPOSITE_PARENT_SCOPE",
        text("""
            SELECT 'PUBLIC_TRUST_RECORD' AS record_type_code,
                   'ttl_ptl_recipient_grant_events_v2' AS source_relation,
                   source_row.event_id::text AS source_record_key,
                   source_row.grant_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT e.event_id, e.workspace_id, e.grant_id,
                       e.event_type, e.actor_user_id, e.created_at
                FROM public.ttl_ptl_recipient_grant_events_v2 AS e
                INNER JOIN public.ttl_ptl_recipient_grants_v2 AS g
                  ON g.workspace_id = e.workspace_id AND g.grant_id = e.grant_id
                WHERE e.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.created_at, source_row.event_id
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("PUBLIC_TRUST_RECORD", "ttl_ptl_publication_governance_events_v2"): SourceSupportReader(
        "PUBLIC_TRUST_RECORD", "ttl_ptl_publication_governance_events_v2", "PUBLICATION_AND_OPTIONAL_DISCLOSURE_GRANT_COMPOSITE_LINEAGE",
        text("""
            SELECT 'PUBLIC_TRUST_RECORD' AS record_type_code,
                   'ttl_ptl_publication_governance_events_v2' AS source_relation,
                   source_row.event_id::text AS source_record_key,
                   source_row.publication_id::text || ':' || source_row.event_sequence::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT e.event_id, e.workspace_id, e.publication_id, e.event_sequence,
                       e.event_type, e.actor_user_id, e.disclosure_snapshot_id,
                       e.recipient_grant_id, e.previous_event_sha256, e.event_sha256, e.created_at
                FROM public.ttl_ptl_publication_governance_events_v2 AS e
                INNER JOIN public.ttl_ptl_publications_v2 AS p
                  ON p.workspace_id = e.workspace_id AND p.publication_id = e.publication_id
                LEFT JOIN public.ttl_ptl_publication_disclosure_snapshots_v2 AS d
                  ON d.workspace_id = e.workspace_id
                 AND d.snapshot_id = e.disclosure_snapshot_id
                 AND d.publication_id = e.publication_id
                LEFT JOIN public.ttl_ptl_recipient_grants_v2 AS g
                  ON g.workspace_id = e.workspace_id
                 AND g.grant_id = e.recipient_grant_id
                 AND g.publication_id = e.publication_id
                 AND (
                     e.disclosure_snapshot_id IS NULL
                     OR (
                         g.disclosure_snapshot_id = e.disclosure_snapshot_id
                         AND d.snapshot_id IS NOT NULL
                         AND g.disclosure_sha256 = d.disclosure_sha256
                     )
                 )
                WHERE e.workspace_id = :workspace_id
                  AND (e.disclosure_snapshot_id IS NULL OR d.snapshot_id IS NOT NULL)
                  AND (e.recipient_grant_id IS NULL OR g.grant_id IS NOT NULL)
            ) AS source_row
            ORDER BY source_row.publication_id, source_row.event_sequence
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("PROVIDER_REPORT", "ttl_artifact_integrity_components_v2"): SourceSupportReader(
        "PROVIDER_REPORT", "ttl_artifact_integrity_components_v2", "AIV2_ARTIFACT_VERSION_COMPOSITE_PARENT",
        text("""
            SELECT 'PROVIDER_REPORT' AS record_type_code,
                   'ttl_artifact_integrity_components_v2' AS source_relation,
                   source_row.component_id::text AS source_record_key,
                   source_row.artifact_id::text || ':' || source_row.artifact_version::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT c.workspace_id, c.artifact_id, c.artifact_version,
                       c.component_id, c.component_type, c.ordinal,
                       c.byte_length, c.media_type, c.content_sha256,
                       c.canonical_sha256, c.created_at
                FROM public.ttl_artifact_integrity_components_v2 AS c
                INNER JOIN public.ttl_artifact_integrity_records_v2 AS r
                  ON r.workspace_id = c.workspace_id
                 AND r.artifact_id = c.artifact_id
                 AND r.artifact_version = c.artifact_version
                WHERE c.workspace_id = :workspace_id
                  AND r.producer_domain = 'PROVIDER_REPORTING'
                  AND r.producer_kind = 'RAW_PROVIDER_REPORT'
                  AND r.artifact_role = 'SOURCE_REPORT'
            ) AS source_row
            ORDER BY source_row.artifact_id, source_row.artifact_version,
                     source_row.ordinal, source_row.component_id
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("PROVIDER_REPORT", "ttl_artifact_integrity_events_v2"): SourceSupportReader(
        "PROVIDER_REPORT", "ttl_artifact_integrity_events_v2", "AIV2_ARTIFACT_VERSION_COMPOSITE_PARENT",
        text("""
            SELECT 'PROVIDER_REPORT' AS record_type_code,
                   'ttl_artifact_integrity_events_v2' AS source_relation,
                   source_row.event_id::text AS source_record_key,
                   source_row.artifact_id::text || ':' || source_row.artifact_version::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT e.event_id, e.workspace_id, e.artifact_id,
                       e.artifact_version, e.event_type, e.event_sha256,
                       e.actor_user_id, e.created_at
                FROM public.ttl_artifact_integrity_events_v2 AS e
                INNER JOIN public.ttl_artifact_integrity_records_v2 AS r
                  ON r.workspace_id = e.workspace_id
                 AND r.artifact_id = e.artifact_id
                 AND r.artifact_version = e.artifact_version
                WHERE e.workspace_id = :workspace_id
                  AND r.producer_domain = 'PROVIDER_REPORTING'
                  AND r.producer_kind = 'RAW_PROVIDER_REPORT'
                  AND r.artifact_role = 'SOURCE_REPORT'
            ) AS source_row
            ORDER BY source_row.artifact_id, source_row.artifact_version,
                     source_row.created_at, source_row.event_id
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    ("PUBLIC_TRUST_RECORD", "ttl_ptl_recipient_access_events_v2"): SourceSupportReader(
        "PUBLIC_TRUST_RECORD", "ttl_ptl_recipient_access_events_v2", "GRANT_PUBLICATION_DISCLOSURE_COMPOSITE_LINEAGE",
        text("""
            SELECT 'PUBLIC_TRUST_RECORD' AS record_type_code,
                   'ttl_ptl_recipient_access_events_v2' AS source_relation,
                   source_row.event_id::text AS source_record_key,
                   source_row.grant_id::text AS parent_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT e.event_id, e.workspace_id, e.publication_id, e.grant_id,
                       e.disclosure_snapshot_id, e.publication_version,
                       e.audience_class, e.purpose_code, e.accessed_at
                FROM public.ttl_ptl_recipient_access_events_v2 AS e
                INNER JOIN public.ttl_ptl_recipient_grants_v2 AS g
                  ON g.workspace_id = e.workspace_id AND g.grant_id = e.grant_id
                 AND g.publication_id = e.publication_id
                 AND g.publication_version = e.publication_version
                 AND g.disclosure_snapshot_id = e.disclosure_snapshot_id
                INNER JOIN public.ttl_ptl_publications_v2 AS p
                  ON p.workspace_id = e.workspace_id AND p.publication_id = e.publication_id
                 AND p.publication_version = e.publication_version
                INNER JOIN public.ttl_ptl_publication_disclosure_snapshots_v2 AS d
                  ON d.workspace_id = e.workspace_id AND d.snapshot_id = e.disclosure_snapshot_id
                 AND d.publication_id = e.publication_id
                 AND d.publication_version = e.publication_version
                 AND d.disclosure_sha256 = g.disclosure_sha256
                WHERE e.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.accessed_at DESC, source_row.event_id
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
}


def has_source_support_reader(record_type_code: str, source_relation: str) -> bool:
    """Return whether the exact registered family/relation has a fixed reader."""
    return (record_type_code, source_relation) in _SOURCE_SUPPORT_READERS


def _contract_support_relations(record_type_code: str) -> dict[str, Any]:
    contract = get_adapter_contract_definition(record_type_code)
    if contract is None:
        raise LookupError("DG_SOURCE_RECORD_TYPE_NOT_REGISTERED")
    return {
        relation.relation_name: relation
        for relation in contract.relations
        if relation.role == "SUPPORT"
    }


def get_workspace_source_support_record_page(
    db: Session,
    *,
    workspace_id: int,
    record_type_code: str,
    source_relation: str,
    page_size: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Acquire one bounded page from an explicitly registered SUPPORT relation."""
    exact_workspace_id, code, limit, start = _validate_request(
        workspace_id, record_type_code, page_size, offset
    )
    if not isinstance(source_relation, str):
        raise ValueError("source_relation must be text")
    relation_name = source_relation.strip().lower()
    if not _RELATION_NAME.fullmatch(relation_name):
        raise ValueError("source_relation is invalid")

    _require_verified_workspace_rls_scope(db, exact_workspace_id)
    contract = get_adapter_contract_definition(code)
    if contract is None:
        raise LookupError("DG_SOURCE_RECORD_TYPE_NOT_REGISTERED")
    support_relations = _contract_support_relations(code)
    relation_contract = support_relations.get(relation_name)
    if relation_contract is None:
        raise LookupError("DG_SOURCE_SUPPORT_RELATION_NOT_REGISTERED")

    record_path = resolve_workspace_record_path(
        db,
        workspace_id=exact_workspace_id,
        record_type_code=code,
    )
    base = {
        "schema_version": "1.0",
        "workspace_id": exact_workspace_id,
        "record_type_code": code,
        "source_relation": relation_name,
        "record_path": record_path,
        "reader_mode": "READ_ONLY_METADATA_ONLY",
        "activation_enabled": False,
        "automatic_disposition_enabled": False,
        "archival_execution_enabled": False,
        "records": [],
        "page": {"offset": start, "page_size": limit, "has_more": False, "next_offset": None},
    }

    if record_path.get("catalogue_status") != "ACTIVE_AND_EFFECTIVE":
        return {**base, "source_acquisition_status": "NOT_ELIGIBLE"}
    if record_path.get("source_mapping_binding_status") != "MATCH":
        return {**base, "source_acquisition_status": "MAPPING_UNRESOLVED"}
    if record_path.get("source_mapping_status") == "DEFERRED":
        return {
            **base,
            "source_acquisition_status": "DEFERRED",
            "deferred_reason": "The platform contract intentionally defers this record family.",
        }
    if (
        record_path.get("source_mapping_status") not in {"MAPPED_METADATA_ONLY", "PARTIAL_METADATA_ONLY"}
        or record_path.get("activation_enabled") is not False
    ):
        return {**base, "source_acquisition_status": "MAPPING_UNRESOLVED"}

    reader = _SOURCE_SUPPORT_READERS.get((code, relation_name))
    if reader is None:
        return {
            **base,
            "source_acquisition_status": "SUPPORT_READER_UNAVAILABLE",
            "deferred_reason": "No approved fixed-query support reader exists for this relation.",
        }
    if reader.record_type_code != code or reader.source_relation != relation_name:
        raise DataGovernanceSourceContextError("DG_SOURCE_SUPPORT_READER_CONTRACT_MISMATCH")

    rows = db.execute(
        reader.statement,
        {"workspace_id": exact_workspace_id, "fetch_limit": limit + 1, "offset": start},
    ).mappings().all()
    has_more = len(rows) > limit
    visible_rows = rows[:limit]
    # Only the relation whose page was actually queried is acquired. A fixed
    # reader being available for another relation must never be represented as
    # evidence that its rows were fetched.
    acquired_relations = [relation_name]
    remaining = [
        {
            "source_relation": relation.relation_name,
            "status": (
                "READER_AVAILABLE_NOT_QUERIED"
                if has_source_support_reader(code, relation.relation_name)
                else "NOT_ACQUIRED_PARENT_SCOPE_READER_PENDING"
            ),
            "scope_rule": relation.scope_rule,
        }
        for relation in contract.relations
        if relation.role == "SUPPORT" and relation.relation_name != relation_name
    ]

    return {
        **base,
        "source_acquisition_status": "SUPPORT_METADATA_ACQUIRED",
        "source_relation_scope_mode": reader.parent_scope_mode,
        "source_relations_acquired": acquired_relations,
        "supporting_relations": remaining,
        "records": [dict(row) for row in visible_rows],
        "page": {
            "offset": start,
            "page_size": limit,
            "has_more": has_more,
            "next_offset": start + limit if has_more else None,
        },
    }


__all__ = ["get_workspace_source_support_record_page", "has_source_support_reader"]
