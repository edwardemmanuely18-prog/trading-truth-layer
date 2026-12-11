from __future__ import annotations

import ast
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def _source(relative_path: str) -> str:
    return (REPOSITORY_ROOT / relative_path).read_text(encoding="utf-8-sig")


def _function(source: str, name: str) -> ast.FunctionDef:
    tree = ast.parse(source)
    matches = [
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    ]
    if matches:
        return matches[-1]
    raise AssertionError(f"Function {name!r} was not found.")


def _function_text(source: str, node: ast.FunctionDef) -> str:
    lines = source.splitlines()
    return "\n".join(lines[node.lineno - 1 : node.end_lineno])


def test_legacy_repair_utility_has_no_database_access():
    source = _source("backend/app/scripts/repair_tvs_component_projection.py")
    assert "SessionLocal" not in source
    assert "create_engine" not in source
    assert "STATUS=RETIRED_NO_DATABASE_ACCESS" in source
    assert "USE_ROUTER_MANAGED_GOVERNED_MATERIALIZATION" in source


def test_lifecycle_transition_record_contains_both_hashes_and_bounded_reason():
    source = _source("backend/app/services/claim_operations_v2/snapshot_revision_repository.py")
    function = _function(source, "record_lifecycle_transition")
    body = _function_text(source, function)
    assert "pre_transition_source_claim_hash" in body
    assert "post_transition_source_claim_hash" in body
    assert '"reason": str(reason or "")[:500]' in body
    assert "LIFECYCLE_TRANSITION_APPLIED" in body


def test_snapshot_writer_appends_revision_and_meters_inside_caller_transaction():
    source = _source("backend/app/services/claim_operations_v2/claim_service.py")
    writer = _function(source, "save_snapshot_bundle")
    body = _function_text(source, writer)
    assert "append_snapshot_revision(" in body
    assert "record_successful_claim_materialization(" in body
    assert "on_conflict_do_update" not in body.lower()
    assert "self.db.commit(" not in body
    assert "self.db.rollback(" not in body

    saver = _function(source, "save_snapshot")
    saver_body = _function_text(source, saver)
    assert saver_body.index("self.persistence.save_snapshot_bundle(") < saver_body.index("commit()")
    assert saver_body.index("commit()") < saver_body.index("self.snapshot_cache.put(")


def test_lifecycle_worker_uses_one_pre_post_hash_transaction():
    source = _source("backend/app/api/routes/claim_operations_v2.py")
    worker = _function(source, "_run_lifecycle_operation")
    body = _function_text(source, worker)
    assert "commit_transaction=False" in body
    assert "record_lifecycle_transition(" in body
    assert "source_claim_hash=post_transition_hash" in body
    assert "publish_claim_cache_after_commit(" in body
    assert "require_temporal_trust=False" in body
    assert "lock_and_assert_claim_source_hash(" in body
    assert "POST_COMMIT_CACHE_WARNING" in body


def test_compatibility_lifecycle_routes_delegate_to_durable_worker():
    source = _source("backend/app/api/routes/claim_operations_v2.py")
    compat = _function(source, "_apply_ucs_lifecycle_transition")
    compat_body = _function_text(source, compat)
    assert "_reserve_durable_snapshot_request(" in compat_body
    assert "_run_lifecycle_operation(" in compat_body
    assert "UCSClaimSnapshotRevision" in compat_body
    assert "ucs.persist_claim(" not in compat_body

    for name in ("verify_ucs_claim", "publish_ucs_claim", "lock_ucs_claim"):
        endpoint = _function(source, name)
        body = _function_text(source, endpoint)
        assert 'alias="Idempotency-Key"' in body
        assert "idempotency_key=idempotency_key" in body


def test_read_model_only_exposes_hash_current_revision_or_eligible_legacy():
    source = _source("backend/app/models/ucs_claim_snapshot_revision.py")
    assert "UCSClaimSnapshotCurrent" in source
    assert "UCSClaimSnapshotAvailable" in source
    available = source[source.index("_available_revision ="):source.index("__all__ =")]
    assert "source_claim_hash" in available
    assert "CURRENT_HASH_MATCH" in available
    assert "LEGACY_HASH_UNVERIFIED" in available
    assert ".exists()" in available
    # The latest revision is selected before hash matching; there is no fallback
    # to a legacy row when any revision history exists for the exact version.
    assert "_latest_revision_by_claim" in available


def test_claim_and_ptl_consumers_use_available_or_strict_current_model():
    source_files = [
        "backend/app/services/claim_operations_v2/claim_service.py",
        "backend/app/services/public_trust_layer_v2/services/evidence_transparency_service.py",
        "backend/app/services/public_trust_layer_v2/services/historical_profile_intelligence_service.py",
        "backend/app/services/public_trust_layer_v2/services/public_claims_service.py",
    ]
    for relative in source_files:
        source = _source(relative)
        assert "UCSClaimSnapshotAvailable" in source
        assert "UCSClaimSnapshot." not in source


def test_route_test_persistence_fixture_accepts_revision_transaction_context():
    source = _source("backend/tests/test_claim_operations_v2_route.py")
    fixture = _function(source, "save_snapshot_bundle")
    fixture_body = _function_text(source, fixture)
    assert "revision_request_id" in fixture_body
    assert "source_claim_hash" in fixture_body
    assert "def commit(" in source


def test_frontend_materialization_and_lifecycle_calls_send_idempotency_keys():
    api = _source("frontend/src/lib/api.ts")
    assert 'headers: { "Idempotency-Key": durableIdempotencyKey }' in api

    governance = _source("frontend/src/app/workspace/[workspaceId]/claim-operations/governance/page.tsx")
    assert 'headers: { "Idempotency-Key": idempotencyKey }' in governance
    assert 'headers: { "Idempotency-Key": governanceMaterializationKey }' in governance

    claim_page = _source("frontend/src/app/workspace/[workspaceId]/ucs/[id]/page.tsx")
    assert "materializationIdempotencyKeyRef.current" in claim_page
    assert "lifecycleIdempotencyKeyRef.current" in claim_page


def test_lifecycle_hash_guard_locks_the_exact_claim_before_transition():
    source = _source("backend/app/services/claim_operations_v2/snapshot_revision_repository.py")
    function = _function(source, "lock_and_assert_claim_source_hash")
    body = _function_text(source, function)
    assert "lock_for_write=True" in body
    assert "SnapshotRevisionSourceChanged" in body
    assert "db.commit" not in body


def test_legacy_lifecycle_refresh_cannot_bypass_revision_writer_or_publish_cache():
    source = _source("backend/app/services/claim_operations_v2/claim_service.py")
    function = _function(source, "refresh_lifecycle_snapshot")
    body = _function_text(source, function)
    assert "Direct lifecycle snapshot persistence is disabled" in body
    assert "self.snapshot_cache.put(" not in body


def test_dashboard_distinguishes_no_revision_hash_unavailable_and_true_mismatch():
    source = _source("backend/app/services/dashboard_v2/claims_verification.py")
    helper = _function(source, "_snapshot_revision_status_metrics")
    body = _function_text(source, helper)
    for status in (
        "NO_IMMUTABLE_REVISION",
        "CANONICAL_CLAIM_HASH_UNAVAILABLE",
        "CURRENT_HASH_MATCH",
        "LATEST_REVISION_HASH_MISMATCH",
    ):
        assert status in body
    assert "UCSClaimSnapshotRevision" in body
    assert "UCSClaimSnapshot" in body
    assert "legacy_reference_exists" in body
    assert "source_claim_hash" in body
    assert "has_claim_hash" in body
    assert "current_claim_hash_missing_count" in body
    assert ".group_by(status_expression, has_claim_hash)" in body


def test_dashboard_displays_provenance_status_breakdown_and_legacy_overlap_caveat():
    schema = _source("backend/app/schemas/dashboard_v2/contracts.py")
    frontend_types = _source("frontend/src/lib/dashboard-v2-api.ts")
    page = _source("frontend/src/app/workspace/[workspaceId]/dashboard/claims-verification-oversight/page.tsx")
    for field in (
        "snapshot_revision_status_counts",
        "no_immutable_revision_count",
        "latest_revision_hash_mismatch_count",
        "canonical_claim_hash_unavailable_count",
        "current_claim_hash_missing_count",
        "legacy_snapshot_reference_count",
    ):
        assert field in schema
        assert field in frontend_types
    assert 'label="No Immutable Revision"' in page
    assert 'label="Latest Revision Hash Mismatch"' in page
    assert 'label="Canonical Claim Hash Unavailable"' in page
    assert 'label="Current Claim Hash Missing"' in page
    assert 'label="Retained Legacy Snapshot References"' in page
    assert "this count can overlap with revision history" in page
    overview = _source("frontend/src/components/dashboard-v2/InstitutionalOverviewClient.tsx")
    assert "Source limitation details" in overview
    assert "{source.limitation_message}" in overview


def test_data_governance_exposes_revision_history_and_unverified_legacy_as_metadata_only():
    registry = _source("backend/app/services/data_governance_v2/adapter_registry.py")
    acquisition = _source("backend/app/services/data_governance_v2/source_acquisition.py")
    registry_claim = registry[registry.index('"CLAIM_SNAPSHOT": AdapterContract('):]
    registry_claim = registry_claim[:registry_claim.index('"INVESTIGATION_CASE": AdapterContract(')]
    acquisition_claim = acquisition[acquisition.index('"CLAIM_SNAPSHOT": SourceRootReader('):]
    acquisition_claim = acquisition_claim[:acquisition_claim.index('"INVESTIGATION_CASE": SourceRootReader(')]
    assert '"ucs_claim_snapshot_revisions"' in registry_claim
    assert '"ucs_claim_snapshots"' in registry_claim
    assert 'LEGACY_HASH_UNVERIFIED' in acquisition_claim
    assert 'CANONICAL_CLAIM_HASH_UNAVAILABLE' in acquisition_claim
    assert 'LATEST_REVISION_HASH_MISMATCH' in acquisition_claim
    assert 'HISTORICAL_REVISION' in acquisition_claim
    assert 'bundle_json' not in acquisition_claim
    assert 'trust_projection_json' not in acquisition_claim
    assert 'WHERE revision.workspace_id = :workspace_id' in acquisition_claim
    assert 'WHERE snapshot.workspace_id = :workspace_id' in acquisition_claim


def test_investigation_readers_preserve_exact_snapshot_identity():
    integration = _source("backend/app/services/investigation_center_v2/integrations/ucs_analysis.py")
    resolution = _source("backend/app/services/investigation_center_v2/services/canonical_subject_resolution.py")
    test_source = _source("backend/tests/test_iis_snapshot_revision_exact_reader.py")
    for source in (integration, resolution):
        assert "composite_snapshot_id" in source
        assert "ucs_claim_snapshot_revisions" in source
        assert "ucs_claim_snapshots" in source
    assert "exact" in test_source.lower()
    assert "legacy" in test_source.lower()


def test_worker_attempts_have_unique_owners_and_active_leases_are_exclusive():
    route = _source("backend/app/api/routes/claim_operations_v2.py")
    repository = _source("backend/app/services/claim_operations_v2/snapshot_revision_repository.py")
    claim = _function(route, "_try_claim_durable_snapshot_request")
    claim_body = _function_text(route, claim)
    start = _function(route, "_start_durable_snapshot_request")
    start_body = _function_text(route, start)
    transition = _function(repository, "transition_snapshot_request")
    transition_body = _function_text(repository, transition)
    assert "str(uuid4())" in claim_body
    assert "lease_owner=lease_owner" in claim_body
    assert "SNAPSHOT_REQUEST_LEASE_DURATION" in start_body
    assert "with_for_update" in transition_body
    assert "already owned by another active worker lease" in transition_body
    assert "existing_expiry > now" in transition_body


def test_worker_lease_heartbeat_fences_writes_failures_and_superseded_progress():
    route = _source("backend/app/api/routes/claim_operations_v2.py")
    repository = _source("backend/app/services/claim_operations_v2/snapshot_revision_repository.py")
    heartbeat = _function(route, "_start_snapshot_request_lease_heartbeat")
    heartbeat_body = _function_text(route, heartbeat)
    renew = _function(repository, "renew_snapshot_request_lease")
    renew_body = _function_text(repository, renew)
    append = _function(repository, "append_snapshot_revision")
    append_body = _function_text(repository, append)
    failure = _function(route, "_fail_durable_snapshot_request")
    failure_body = _function_text(route, failure)
    material_worker = _function(route, "_run_materialization_operation")
    lifecycle_worker = _function(route, "_run_lifecycle_operation")
    assert "renew_snapshot_request_lease(" in heartbeat_body
    assert "REQUEST_LEASE_RENEWED" in renew_body
    assert "_assert_snapshot_request_lease_owner(request, lease_owner=lease_owner)" in append_body
    assert "_latest_snapshot_request_lease_owner" in append_body
    assert "stale replay is fenced" in append_body
    assert 'str(row.lease_owner or "") != str(lease_owner)' in failure_body
    assert "_latest_snapshot_request_lease_owner" in _function_text(route, material_worker)
    assert "_latest_snapshot_request_lease_owner" in _function_text(route, lifecycle_worker)
