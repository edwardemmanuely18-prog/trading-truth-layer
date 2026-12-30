"""DG-04A bounded, read-only acquisition of workspace root-record metadata.

The adapter contract registry remains metadata-only. This module contains the
separate, explicit SQL readers. Every reader is platform-authored, selects an
explicit field allowlist, and binds the already-authorized workspace ID. No
request value is used as a relation name, column name, SQL fragment or join.

This first runtime slice reads ROOT records only. SUPPORT relations are
reported as not yet acquired until their parent/composite-key readers are
implemented and accepted. That status is deliberate: downstream retention or
disposition code must not treat a root-only page as a complete record graph.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from .adapter_registry import get_adapter_contract_definition
from .record_path import resolve_workspace_record_path


_RECORD_TYPE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
_RLS_SCOPE_SQL = text(
    """
    SELECT
        NULLIF(current_setting('ttl.user_id', true), '') AS user_id,
        NULLIF(current_setting('ttl.workspace_id', true), '') AS workspace_id
    """
)


class DataGovernanceSourceContextError(RuntimeError):
    """The source reader did not receive the canonical workspace RLS context."""


@dataclass(frozen=True, slots=True)
class SourceRootReader:
    record_type_code: str
    source_relations: tuple[str, ...]
    statement: Any


# IMPORTANT: Keep these SQL statements literal and explicit. Do not replace
# them with queries assembled from AdapterContract.relation_name or
# projection_fields. The registry and the executable reader layer are separate
# trust boundaries by design.
_SOURCE_ROOT_READERS: dict[str, SourceRootReader] = {
    "BROKER_CONNECTION": SourceRootReader(
        "BROKER_CONNECTION",
        ("broker_connections",),
        text("""
            SELECT 'BROKER_CONNECTION' AS record_type_code,
                   'broker_connections' AS source_relation,
                   source_row.id::text AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, workspace_id, provider, connection_status,
                       verification_status, last_sync_at, created_at, updated_at,
                       adapter_type, sync_mode, sync_status, trust_tier, verified_at
                FROM public.broker_connections
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "CLAIM_RECORD": SourceRootReader(
        "CLAIM_RECORD",
        ("ucs_claims",),
        text("""
            SELECT 'CLAIM_RECORD' AS record_type_code,
                   'ucs_claims' AS source_relation,
                   source_row.id::text AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, workspace_id, claim_type, layer, pillar_number,
                       version_number, root_claim_id, parent_claim_id,
                       version_relationship, lifecycle, visibility, mutable,
                       terminal, claim_hash, created_at, updated_at, verified_at,
                       published_at, locked_at, claim_number
                FROM public.ucs_claims
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "CLAIM_SNAPSHOT": SourceRootReader(
        "CLAIM_SNAPSHOT",
        ("ucs_claim_snapshot_revisions", "ucs_claim_snapshots"),
        text("""
            WITH latest_revision AS (
                SELECT workspace_id, claim_id, version_number,
                       MAX(revision_number) AS latest_revision_number
                FROM public.ucs_claim_snapshot_revisions
                WHERE workspace_id = :workspace_id
                GROUP BY workspace_id, claim_id, version_number
            ),
            revision_metadata AS (
                SELECT revision.snapshot_revision_id::text AS source_record_key,
                       revision.snapshot_revision_id, revision.workspace_id,
                       revision.claim_id, revision.version_number,
                       revision.revision_number, revision.composite_snapshot_id,
                       revision.source_claim_hash, revision.generated_at, revision.recorded_at,
                       CASE
                           WHEN revision.revision_number <> latest.latest_revision_number
                               THEN 'HISTORICAL_REVISION'
                           WHEN claim.claim_hash IS NULL OR btrim(claim.claim_hash) = ''
                               THEN 'CANONICAL_CLAIM_HASH_UNAVAILABLE'
                           WHEN lower(revision.source_claim_hash) = lower(claim.claim_hash)
                               THEN 'CURRENT_HASH_MATCH'
                           ELSE 'LATEST_REVISION_HASH_MISMATCH'
                       END AS provenance_status,
                       (revision.revision_number = latest.latest_revision_number
                        AND claim.claim_hash IS NOT NULL
                        AND btrim(claim.claim_hash) <> ''
                        AND lower(revision.source_claim_hash) = lower(claim.claim_hash)) AS is_current
                FROM public.ucs_claim_snapshot_revisions AS revision
                INNER JOIN latest_revision AS latest
                  ON latest.workspace_id = revision.workspace_id
                 AND latest.claim_id = revision.claim_id
                 AND latest.version_number = revision.version_number
                INNER JOIN public.ucs_claims AS claim
                  ON claim.workspace_id = revision.workspace_id
                 AND claim.id = revision.claim_id
                 AND claim.version_number = revision.version_number
                WHERE revision.workspace_id = :workspace_id
            ),
            legacy_metadata AS (
                SELECT snapshot.id::text AS source_record_key,
                       snapshot.id, snapshot.workspace_id, snapshot.claim_id,
                       snapshot.version_number, snapshot.composite_snapshot_id,
                       snapshot.generated_at,
                       'LEGACY_HASH_UNVERIFIED'::text AS provenance_status,
                       FALSE AS is_current
                FROM public.ucs_claim_snapshots AS snapshot
                INNER JOIN public.ucs_claims AS claim
                  ON claim.workspace_id = snapshot.workspace_id
                 AND claim.id = snapshot.claim_id
                 AND claim.version_number = snapshot.version_number
                WHERE snapshot.workspace_id = :workspace_id
            ),
            revision_records AS (
                SELECT 'CLAIM_SNAPSHOT'::text AS record_type_code,
                       'ucs_claim_snapshot_revisions'::text AS source_relation,
                       source_record_key,
                       to_jsonb(revision_metadata) - 'source_record_key' AS record_metadata,
                       generated_at, recorded_at
                FROM revision_metadata
            ),
            legacy_records AS (
                SELECT 'CLAIM_SNAPSHOT'::text AS record_type_code,
                       'ucs_claim_snapshots'::text AS source_relation,
                       source_record_key,
                       to_jsonb(legacy_metadata) - 'source_record_key' AS record_metadata,
                       generated_at, NULL::timestamptz AS recorded_at
                FROM legacy_metadata
            )
            SELECT record_type_code, source_relation, source_record_key, record_metadata
            FROM (
                SELECT * FROM revision_records
                UNION ALL
                SELECT * FROM legacy_records
            ) AS snapshot_records
            ORDER BY generated_at DESC NULLS LAST, recorded_at DESC NULLS LAST,
                     source_relation ASC, source_record_key ASC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "INSTITUTIONAL_PROFILE": SourceRootReader(
        "INSTITUTIONAL_PROFILE",
        ("workspace_institutional_profiles_v2",),
        text("""
            SELECT 'INSTITUTIONAL_PROFILE' AS record_type_code,
                   'workspace_institutional_profiles_v2' AS source_relation,
                   source_row.id::text AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, workspace_id, institution_type, industry_sector,
                       version, created_at, updated_at
                FROM public.workspace_institutional_profiles_v2
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "INVESTIGATION_CASE": SourceRootReader(
        "INVESTIGATION_CASE",
        ("ttl_investigation_cases_v2",),
        text("""
            SELECT 'INVESTIGATION_CASE' AS record_type_code,
                   'ttl_investigation_cases_v2' AS source_relation,
                   (source_row.workspace_id::text || ':' || source_row.investigation_id::text)
                       AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT investigation_id, workspace_id, claim_id, version_number,
                       case_type, status, materiality, trigger_source, detected_at,
                       updated_at, case_classification, authority_status,
                       current_mandate_version, current_scope_version,
                       current_workplan_version
                FROM public.ttl_investigation_cases_v2
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.investigation_id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "INVESTIGATION_PRESERVATION": SourceRootReader(
        "INVESTIGATION_PRESERVATION",
        ("ttl_iis_preservation_records_v2",),
        text("""
            SELECT 'INVESTIGATION_PRESERVATION' AS record_type_code,
                   'ttl_iis_preservation_records_v2' AS source_relation,
                   source_row.preservation_record_id::text AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT preservation.preservation_record_id,
                       preservation.workspace_id, preservation.investigation_id,
                       preservation.evidence_link_id, preservation.canonical_evidence_id,
                       preservation.evidence_version, preservation.canonical_evidence_hash,
                       preservation.action_type, preservation.integrity_status,
                       preservation.integrity_hash, preservation.record_status,
                       preservation.created_at, preservation.verified_at,
                       preservation.released_at, preservation.updated_at
                FROM public.ttl_iis_preservation_records_v2 AS preservation
                INNER JOIN public.ttl_investigation_cases_v2 AS investigation_case
                  ON investigation_case.workspace_id = preservation.workspace_id
                 AND investigation_case.investigation_id = preservation.investigation_id
                INNER JOIN public.ttl_iis_evidence_links_v2 AS evidence_link
                  ON evidence_link.workspace_id = preservation.workspace_id
                 AND evidence_link.investigation_id = preservation.investigation_id
                 AND evidence_link.evidence_link_id = preservation.evidence_link_id
                WHERE preservation.workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.created_at DESC NULLS LAST,
                     source_row.preservation_record_id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "MARKET_ENVIRONMENT_RECORD": SourceRootReader(
        "MARKET_ENVIRONMENT_RECORD",
        ("market_environment_analytics_batches", "market_environment_acquisition_runs"),
        text("""
            SELECT source_records.record_type_code,
                   source_records.source_relation,
                   source_records.source_record_key,
                   source_records.record_metadata
            FROM (
                SELECT 'MARKET_ENVIRONMENT_RECORD' AS record_type_code,
                       'market_environment_analytics_batches' AS source_relation,
                       source_row.id::text AS source_record_key,
                       to_jsonb(source_row) AS record_metadata
                FROM (
                    SELECT id, workspace_id, scope_code, indicator_code,
                           methodology_version, execution_engine_version,
                           start_date, end_date, target_period, status,
                           selected_series_count, periods_evaluated, outputs_computed,
                           outputs_persisted, outputs_reused, outputs_skipped,
                           input_observation_count, started_at, completed_at, created_at
                    FROM public.market_environment_analytics_batches
                    WHERE workspace_id = :workspace_id
                ) AS source_row
                UNION ALL
                SELECT 'MARKET_ENVIRONMENT_RECORD' AS record_type_code,
                       'market_environment_acquisition_runs' AS source_relation,
                       source_row.id::text AS source_record_key,
                       to_jsonb(source_row) AS record_metadata
                FROM (
                    SELECT id, requested_workspace_id, requested_by_user_id, status,
                           requested_start_date, requested_end_date, attempt_count,
                           max_attempts, records_received, records_inserted,
                           records_revised, records_unchanged, started_at,
                           completed_at, created_at
                    FROM public.market_environment_acquisition_runs
                    WHERE requested_workspace_id IS NOT NULL
                      AND requested_workspace_id = :workspace_id
                ) AS source_row
            ) AS source_records
            ORDER BY source_records.source_relation,
                     source_records.source_record_key
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "NOTIFICATION_EVENT": SourceRootReader(
        "NOTIFICATION_EVENT",
        ("ttl_notification_event_receipts_v2",),
        text("""
            SELECT 'NOTIFICATION_EVENT' AS record_type_code,
                   'ttl_notification_event_receipts_v2' AS source_relation,
                   source_row.receipt_id::text AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT receipt_id, workspace_id, source_domain, source_event_id,
                       schema_version, source_event_type, source_entity_type,
                       source_entity_id, occurred_at, actor_kind, severity,
                       visibility_class, correlation_id, causation_id,
                       payload_sha256, received_at
                FROM public.ttl_notification_event_receipts_v2
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.received_at DESC, source_row.receipt_id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "PROVIDER_CONNECTION": SourceRootReader(
        "PROVIDER_CONNECTION",
        ("provider_connections",),
        text("""
            SELECT 'PROVIDER_CONNECTION' AS record_type_code,
                   'provider_connections' AS source_relation,
                   source_row.id::text AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, workspace_id, provider, engine, environment, status,
                       health, verified, connected, created_at, updated_at
                FROM public.provider_connections
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "PUBLIC_TRUST_RECORD": SourceRootReader(
        "PUBLIC_TRUST_RECORD",
        ("ttl_ptl_subjects_v2", "ttl_ptl_publications_v2"),
        text("""
            SELECT source_records.record_type_code,
                   source_records.source_relation,
                   source_records.source_record_key,
                   source_records.record_metadata
            FROM (
                SELECT 'PUBLIC_TRUST_RECORD' AS record_type_code,
                       'ttl_ptl_subjects_v2' AS source_relation,
                       source_row.workspace_id::text || ':' || source_row.subject_id::text AS source_record_key,
                       to_jsonb(source_row) AS record_metadata
                FROM (
                    SELECT workspace_id, subject_id, subject_type, subject_code,
                           profile_status, version, created_at, updated_at
                    FROM public.ttl_ptl_subjects_v2
                    WHERE workspace_id = :workspace_id
                ) AS source_row
                UNION ALL
                SELECT 'PUBLIC_TRUST_RECORD' AS record_type_code,
                       'ttl_ptl_publications_v2' AS source_relation,
                       source_row.workspace_id::text || ':' || source_row.publication_id::text AS source_record_key,
                       to_jsonb(source_row) AS record_metadata
                FROM (
                    SELECT publication.workspace_id, publication.publication_id,
                           publication.subject_id, publication.publication_type,
                           publication.lifecycle_state, publication.publication_version,
                           publication.source_profile_version, publication.audience_class,
                           publication.purpose_code, publication.valid_from,
                           publication.valid_to, publication.published_at,
                           publication.created_at, publication.updated_at
                    FROM public.ttl_ptl_publications_v2 AS publication
                    INNER JOIN public.ttl_ptl_subjects_v2 AS subject
                      ON subject.workspace_id = publication.workspace_id
                     AND subject.subject_id = publication.subject_id
                    WHERE publication.workspace_id = :workspace_id
                ) AS source_row
            ) AS source_records
            ORDER BY source_records.source_relation,
                     source_records.source_record_key
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "REGISTERED_EVIDENCE": SourceRootReader(
        "REGISTERED_EVIDENCE",
        ("v2_evidence_registry",),
        text("""
            SELECT 'REGISTERED_EVIDENCE' AS record_type_code,
                   'v2_evidence_registry' AS source_relation,
                   source_row.canonical_evidence_id::text AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT canonical_evidence_id, workspace_id, evidence_type,
                       evidence_hash, evidence_version, lifecycle, registered_at,
                       payload_hash, evidence_payload_size
                FROM public.v2_evidence_registry
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.registered_at DESC,
                     source_row.canonical_evidence_id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "TRADING_RECORD": SourceRootReader(
        "TRADING_RECORD",
        ("trades",),
        text("""
            SELECT 'TRADING_RECORD' AS record_type_code,
                   'trades' AS source_relation,
                   source_row.id::text AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, workspace_id, symbol, side, opened_at, closed_at,
                       verification_state, evidence_trust_tier, ingestion_timestamp
                FROM public.trades
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "WORKSPACE_AUDIT_EVENT": SourceRootReader(
        "WORKSPACE_AUDIT_EVENT",
        ("audit_events",),
        text("""
            SELECT 'WORKSPACE_AUDIT_EVENT' AS record_type_code,
                   'audit_events' AS source_relation,
                   source_row.id::text AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, event_type, entity_type, entity_id,
                       workspace_id, created_at, provenance_scope
                FROM public.audit_events
                WHERE provenance_scope = 'WORKSPACE'
                  AND workspace_id = CAST(:workspace_id AS text)
            ) AS source_row
            ORDER BY source_row.created_at DESC, source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "WORKSPACE_IDENTITY": SourceRootReader(
        "WORKSPACE_IDENTITY",
        ("workspaces",),
        text("""
            SELECT 'WORKSPACE_IDENTITY' AS record_type_code,
                   'workspaces' AS source_relation,
                   source_row.id::text AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, name, created_at, updated_at
                FROM public.workspaces
                WHERE id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "WORKSPACE_MEMBERSHIP": SourceRootReader(
        "WORKSPACE_MEMBERSHIP",
        ("workspace_memberships",),
        text("""
            SELECT 'WORKSPACE_MEMBERSHIP' AS record_type_code,
                   'workspace_memberships' AS source_relation,
                   source_row.id::text AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, workspace_id, user_id, membership_status,
                       membership_version, activated_at, suspended_at,
                       revoked_at, created_at, updated_at
                FROM public.workspace_memberships
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "WORKSPACE_PREFERENCES": SourceRootReader(
        "WORKSPACE_PREFERENCES",
        ("workspace_preferences",),
        text("""
            SELECT 'WORKSPACE_PREFERENCES' AS record_type_code,
                   'workspace_preferences' AS source_relation,
                   source_row.id::text AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT id, workspace_id, timezone, language, currency,
                       date_format, auto_refresh, auto_save, created_at, updated_at
                FROM public.workspace_preferences
                WHERE workspace_id = :workspace_id
            ) AS source_row
            ORDER BY source_row.id DESC
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
    "PROVIDER_REPORT": SourceRootReader(
        "PROVIDER_REPORT",
        ("ttl_artifact_integrity_records_v2",),
        text("""
            SELECT 'PROVIDER_REPORT' AS record_type_code,
                   'ttl_artifact_integrity_records_v2' AS source_relation,
                   source_row.artifact_id::text || ':' || source_row.artifact_version::text AS source_record_key,
                   to_jsonb(source_row) AS record_metadata
            FROM (
                SELECT r.workspace_id, r.artifact_id, r.artifact_version,
                       r.registration_key, r.producer_domain, r.producer_kind,
                       r.producer_artifact_ref, r.producer_version, r.artifact_role,
                       r.classification, r.byte_length, r.content_sha256,
                       r.canonical_content_sha256, r.manifest_schema_id,
                       r.manifest_schema_version, r.manifest_sha256,
                       r.storage_provider, r.storage_immutable, r.created_at,
                       NULLIF(r.producer_metadata_json ->> 'provider_id', '') AS provider_id,
                       NULLIF(r.producer_metadata_json ->> 'report_id', '') AS report_id
                FROM public.ttl_artifact_integrity_records_v2 AS r
                WHERE r.workspace_id = :workspace_id
                  AND r.producer_domain = 'PROVIDER_REPORTING'
                  AND r.producer_kind = 'RAW_PROVIDER_REPORT'
                  AND r.artifact_role = 'SOURCE_REPORT'
            ) AS source_row
            ORDER BY source_row.created_at DESC, source_row.artifact_id, source_row.artifact_version
            LIMIT :fetch_limit OFFSET :offset
        """),
    ),
}


def _validate_request(workspace_id: int, record_type_code: str, page_size: int, offset: int) -> tuple[int, str, int, int]:
    if isinstance(workspace_id, bool) or not isinstance(workspace_id, int) or workspace_id <= 0:
        raise ValueError("workspace_id must be a positive integer")
    if not isinstance(record_type_code, str):
        raise ValueError("record_type_code must be text")
    code = record_type_code.strip().upper()
    if not _RECORD_TYPE_CODE.fullmatch(code):
        raise ValueError("record_type_code is invalid")
    if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 100:
        raise ValueError("page_size must be between 1 and 100")
    if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset <= 100_000:
        raise ValueError("offset must be between 0 and 100000")
    return workspace_id, code, page_size, offset


def _require_verified_workspace_rls_scope(db: Session, workspace_id: int) -> None:
    if db.get_bind().dialect.name != "postgresql":
        raise DataGovernanceSourceContextError("DG_SOURCE_ACQUISITION_POSTGRESQL_REQUIRED")
    scope = db.execute(_RLS_SCOPE_SQL).mappings().first()
    if scope is None:
        raise DataGovernanceSourceContextError("DG_VERIFIED_WORKSPACE_RLS_CONTEXT_REQUIRED")
    user_id = str(scope.get("user_id") or "").strip()
    context_workspace_id = str(scope.get("workspace_id") or "").strip()
    if not user_id.isdigit() or int(user_id) <= 0:
        raise DataGovernanceSourceContextError("DG_VERIFIED_WORKSPACE_RLS_USER_CONTEXT_REQUIRED")
    if context_workspace_id != str(workspace_id):
        raise DataGovernanceSourceContextError("DG_VERIFIED_WORKSPACE_RLS_CONTEXT_MISMATCH")


def _contract_root_relations(record_type_code: str) -> tuple[str, ...]:
    contract = get_adapter_contract_definition(record_type_code)
    if contract is None:
        raise LookupError("DG_SOURCE_RECORD_TYPE_NOT_REGISTERED")
    return tuple(relation.relation_name for relation in contract.relations if relation.role == "ROOT")


def get_workspace_source_record_page(
    db: Session,
    *,
    workspace_id: int,
    record_type_code: str,
    page_size: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Acquire one bounded page of metadata-only ROOT records for a workspace.

    The route must establish canonical V2 membership, the DATA_GOVERNANCE_READ
    capability and the matching transaction-local RLS settings before calling.
    This function independently verifies the GUC pair and the catalogue's
    platform-controlled adapter binding before it executes a source SELECT.
    """
    exact_workspace_id, code, limit, start = _validate_request(
        workspace_id, record_type_code, page_size, offset
    )
    _require_verified_workspace_rls_scope(db, exact_workspace_id)

    contract_root_relations = _contract_root_relations(code)
    reader = _SOURCE_ROOT_READERS.get(code)
    record_path = resolve_workspace_record_path(
        db,
        workspace_id=exact_workspace_id,
        record_type_code=code,
    )

    base = {
        "schema_version": "1.0",
        "workspace_id": exact_workspace_id,
        "record_type_code": code,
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
            "supporting_relations": [],
        }
    if (
        record_path.get("source_mapping_status") not in {"MAPPED_METADATA_ONLY", "PARTIAL_METADATA_ONLY"}
        or record_path.get("activation_enabled") is not False
    ):
        return {**base, "source_acquisition_status": "MAPPING_UNRESOLVED"}
    if reader is None:
        return {
            **base,
            "source_acquisition_status": "DEFERRED",
            "deferred_reason": "No runtime reader is approved for this record family.",
            "supporting_relations": [],
        }
    if reader.record_type_code != code or set(reader.source_relations) != set(contract_root_relations):
        raise DataGovernanceSourceContextError("DG_SOURCE_READER_CONTRACT_MISMATCH")

    rows = (
        db.execute(
            reader.statement,
            {
                "workspace_id": exact_workspace_id,
                "fetch_limit": limit + 1,
                "offset": start,
            },
        )
        .mappings()
        .all()
    )
    has_more = len(rows) > limit
    visible_rows = rows[:limit]
    records = [dict(row) for row in visible_rows]

    contract = get_adapter_contract_definition(code)
    # A reader being implemented is not the same as its rows being acquired.
    # The root page therefore reports each support relation as available but
    # not queried; callers must request every relation page explicitly.
    from .support_acquisition import has_source_support_reader

    support_relations = [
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
        if relation.role == "SUPPORT"
    ] if contract is not None else []

    return {
        **base,
        "source_acquisition_status": "ROOT_METADATA_ACQUIRED",
        "source_relations_acquired": list(reader.source_relations),
        "supporting_relations": support_relations,
        "records": records,
        "page": {
            "offset": start,
            "page_size": limit,
            "has_more": has_more,
            "next_offset": start + limit if has_more else None,
        },
    }


__all__ = [
    "DataGovernanceSourceContextError",
    "get_workspace_source_record_page",
]
