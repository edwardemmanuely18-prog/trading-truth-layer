from __future__ import annotations

import ast
from pathlib import Path


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _method_source(path: Path, method_name: str) -> str:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    methods = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == method_name
    ]
    method = methods[-1]
    return ast.get_source_segment(source, method) or ""


def test_materialized_state_sidecar_reader_uses_exact_current_source_identity_only():
    path = _backend_root() / "app/services/claim_operations_v2/claim_service.py"
    source = _method_source(path, "_read_ti_materialized_state_sidecar")
    assert "UCSClaimSnapshotAvailable" in source
    assert "composite_snapshot_id" in source
    assert "snapshot_revision_id" in source
    assert "source_claim_hash" in source
    assert "source_kind" in source
    assert "TTL_TI_MATERIALIZED_STATE_PROJECTION_DISABLED" in source
    assert "payload_zlib" in source
    assert "payload_sha256" in source
    assert "bundle_json" not in source
    assert "trust_projection_json" not in source
    assert "decode_ti_materialized_state_payload" in source
    assert "INVALID_PAYLOAD_FALLBACK_TO_CANONICAL" in source


def test_overview_and_all_subdomain_readers_try_sidecar_before_legacy_fallback():
    path = _backend_root() / "app/services/claim_operations_v2/claim_service.py"
    overview = _method_source(path, "get_trust_intelligence_overview_projection")
    subdomain = _method_source(path, "get_trust_intelligence_subdomain_projection")
    for method in (overview, subdomain):
        assert "_read_ti_materialized_state_sidecar" in method
        if "UCSClaimSnapshotAvailable.trust_projection_json" in method:
            assert method.index("_read_ti_materialized_state_sidecar") < method.index("UCSClaimSnapshotAvailable.trust_projection_json")
        assert "sidecar_payload is not None" in method
        assert "return None" in method


def test_trust_intelligence_revision_writer_creates_state_sidecar_without_manual_flag():
    path = _backend_root() / "app/services/claim_operations_v2/snapshot_revision_repository.py"
    source = _method_source(path, "append_snapshot_revision")
    assert '"TRUST_INTELLIGENCE"' in source
    assert "build_ti_materialized_state_projection_values" in source
    assert "UCSClaimTIMaterializedStateProjection" in source
    assert "TTL_TI_MATERIALIZED_STATE_PROJECTION_WRITE_ENABLED" not in source
    assert "db.add(UCSClaimTIMaterializedStateProjection(**ti_state_values))" in source
    assert "db.commit()" not in source


def test_runtime_audit_explicitly_clears_disable_flag_for_sidecar_phase():
    path = _backend_root() / "scripts/validate_ti_materialized_state_projection_runtime.py"
    source = path.read_text(encoding="utf-8")
    assert 'os.environ[DISABLE_FLAG] = "1"' in source
    assert "os.environ.pop(DISABLE_FLAG, None)" in source
    assert "sidecar_started = perf_counter()" in source
    assert "current_sidecar_identities == total_identities" in source
    assert "TI_MATERIALIZED_STATE_CURRENT_SIDECAR_IDENTITIES" in source
    assert 'os.environ[DISABLE_FLAG] = previous_flag' in source


def test_new_sidecar_sql_is_append_only_and_workspace_rls_protected():
    path = _backend_root() / "sql/ttl_ti_materialized_state_projection_v1.sql"
    source = path.read_text(encoding="utf-8")
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "FORCE ROW LEVEL SECURITY" in source
    assert "current_setting('ttl.workspace_id', TRUE)" in source
    assert "GRANT SELECT, INSERT" in source
    assert "BEFORE UPDATE OR DELETE" in source
    assert "BEFORE TRUNCATE" in source
    assert "ON DELETE RESTRICT" in source
    assert "bundle_json" not in source



def test_sidecar_reader_resolves_rls_metadata_before_cache_and_fetches_payload_by_checksum():
    path = _backend_root() / "app/services/claim_operations_v2/claim_service.py"
    source = _method_source(path, "_read_ti_materialized_state_sidecar")
    assert "GET_TI_MATERIALIZED_STATE_SIDECAR_METADATA" in source
    metadata_query = source.split("metadata_lookup_seconds =", 1)[0]
    assert "sidecar.payload_zlib" not in metadata_query
    assert "TI_MATERIALIZED_STATE_PAYLOAD_CACHE.get(cache_key)" in source
    assert "TI_MATERIALIZED_STATE_PAYLOAD_CACHE.lock_for(cache_key)" in source
    assert source.index("metadata_lookup_seconds =") < source.index("TI_MATERIALIZED_STATE_PAYLOAD_CACHE.get(cache_key)")
    assert "GET_TI_MATERIALIZED_STATE_SIDECAR_PAYLOAD" in source
    assert "sidecar.payload_sha256 == payload_sha256" in source
    assert "sidecar.payload_uncompressed_bytes == uncompressed_bytes" in source
    assert "database_scope" in source
    assert "workspace_id" in source
    assert "decode_ti_materialized_state_payload_bytes" in source
    assert "parse_ti_materialized_state_payload_json" in source
    assert "INVALID_PAYLOAD_FALLBACK_TO_CANONICAL" in source


def test_runtime_audit_accepts_multiple_workspace_scopes_and_reports_cache_metrics():
    path = _backend_root() / "scripts/validate_ti_materialized_state_projection_runtime.py"
    source = path.read_text(encoding="utf-8")
    assert 'action="append"' in source
    assert "for workspace_id in workspace_ids" in source
    assert "for foreign_workspace_id in foreign_workspace_ids" in source
    assert "TI_MATERIALIZED_STATE_CACHE_HITS" in source
    assert "TI_MATERIALIZED_STATE_CACHE_MISSES" in source



def test_sidecar_cache_database_scope_does_not_retain_database_urls_or_credentials():
    path = _backend_root() / "app/services/claim_operations_v2/claim_service.py"
    source = _method_source(path, "_read_ti_materialized_state_sidecar")
    assert "database_url" not in source
    assert "database_engine," in source
    assert "id(database_engine)" not in source
    assert "database_dialect" in source
    assert 'source_relation not in {"REVISION", "LEGACY"}' in source
