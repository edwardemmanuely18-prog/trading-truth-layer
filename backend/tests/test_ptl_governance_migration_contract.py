from __future__ import annotations

from pathlib import Path
import re

SQL_ROOT = Path(__file__).resolve().parents[1] / "app/services/public_trust_layer_v2/sql/ptl_task1_governance_acceptance_1_0_0"
EXPECTED_BRANCH = "br-round-dust-al1pfdjf"
EXPECTED_PROJECT = "delicate-cake-62865462"


def read(name: str) -> str:
    return (SQL_ROOT / name).read_text(encoding="utf-8")


def test_every_database_phase_is_bound_to_the_exact_isolated_branch():
    files = sorted(SQL_ROOT.glob("*.sql"))
    assert len(files) == 12
    for path in files:
        sql = path.read_text(encoding="utf-8")
        assert EXPECTED_BRANCH in sql, path.name
        assert EXPECTED_PROJECT in sql, path.name
        assert "current_setting('neon.branch_id', true)" in sql, path.name
        assert "current_database() <> 'neondb'" in sql, path.name
        assert "current_user <> 'neondb_owner'" in sql, path.name
        assert "ttl-244-isolated-acceptance" not in sql, path.name
        assert "production Neon branch" not in sql, path.name


def test_snapshot_index_migration_is_additive_and_has_a_full_duplicate_guard():
    pre = read("001_ptl_source_snapshot_composite_ref_preflight_read_only.sql")
    apply = read("002_ptl_source_snapshot_composite_ref_apply.sql")
    post = read("003_ptl_source_snapshot_composite_ref_postcheck_read_only.sql")
    assert "GROUP BY workspace_id, publication_id, publication_version, snapshot_id, snapshot_sha256" in pre
    assert "HAVING count(*) > 1" in pre
    assert "NULL_SOURCE_KEY_VALUES_FOUND" in pre
    assert "CREATE UNIQUE INDEX uq_ttl_ptl08_source_snapshot_ref_v2" in apply
    assert "DELETE FROM" not in apply.upper()
    assert "UPDATE PUBLIC." not in apply.upper()
    assert "DROP TABLE" not in apply.upper()
    assert "indisvalid IS TRUE" in post and "indisready IS TRUE" in post


def test_governance_schema_migration_creates_seven_tables_without_destructive_cleanup():
    apply = read("005_ptl_governance_schema_apply.sql")
    expected = {
        "ttl_ptl_publication_disclosure_snapshots_v2",
        "ttl_ptl_publication_approvals_v2",
        "ttl_ptl_publication_revision_links_v2",
        "ttl_ptl_recipient_grants_v2",
        "ttl_ptl_recipient_grant_events_v2",
        "ttl_ptl_publication_governance_events_v2",
        "ttl_ptl_recipient_access_events_v2",
    }
    created = set(re.findall(r"CREATE TABLE public\.(ttl_ptl_[a-z0-9_]+)", apply, re.I))
    assert expected == created
    for forbidden in ("DROP TABLE", "DROP POLICY", "DROP CONSTRAINT", "TRUNCATE TABLE", "DELETE FROM", "UPDATE PUBLIC."):
        assert forbidden not in apply.upper()
    assert "FORCE ROW LEVEL SECURITY" in apply
    assert "CREATE POLICY" in apply
    assert "AS RESTRICTIVE FOR INSERT" in apply
    assert "ttl_ptl08_reject_mutation_v2" in apply


def test_d08_resolver_denies_unsupported_audiences_and_requires_recipient_match():
    apply = read("008_ptl_d08_acceptance_apply.sql")
    assert "CREATE FUNCTION public.ttl_ptl_resolve_recipient_access_v2" in apply
    assert "SECURITY DEFINER" in apply
    assert "search_path = pg_catalog, public" in apply
    assert "g.expires_at > statement_timestamp()" in apply
    assert "p.lifecycle_state='PUBLISHED'" in apply
    assert "p.source_profile_version=s.version" in apply
    assert "s.profile_status='ACTIVE'" in apply
    assert "g.recipient_reference_sha256=p_recipient_reference_sha256" in apply
    assert "event_type='REVOKED'" in apply
    assert "INSERT INTO public.ttl_ptl_recipient_access_events_v2" in apply
    resolver = apply.split('$ptl09_recipient$', 1)[1].split('$ptl09_recipient$', 1)[0]
    assert "'PUBLIC'" not in resolver and "'AUTHORIZED_EXTERNAL'" not in resolver
    assert "DROP CONSTRAINT" not in apply.upper()
    assert "CREATE OR REPLACE FUNCTION" not in apply.upper()


def test_transition_function_is_owner_controlled_and_checks_independent_publication_gates():
    apply = read("011_ptl_publication_transition_apply.sql")
    assert "CREATE FUNCTION public.ttl_ptl_apply_publication_transition_v2" in apply
    assert "SECURITY DEFINER" in apply
    assert "session_user <> 'ttl_app_runtime'" in apply
    assert "current_user <> 'neondb_owner'" in apply
    assert "ttl.workspace_id" in apply and "ttl.user_id" in apply
    assert "membership_status='active'" in apply and "email_verified IS TRUE" in apply
    assert "INSTITUTIONAL_ATTESTATION" in apply
    assert "TTL_PUBLICATION_APPROVAL" in apply
    assert "count(DISTINCT a.actor_user_id)" in apply
    assert "included_sections" in apply and "canonical_sources" in apply
    assert "profile_version" in apply and "PTL-DISCLOSURE-2026.1" in apply
    assert "REVALIDATION_PASS" in apply and "REVALIDATION_FAIL" in apply
    assert "valid_to" in apply and "SUPERSEDED" in apply
    assert "REVOKE ALL ON FUNCTION" in apply
    assert "GRANT EXECUTE ON FUNCTION" in apply
    assert "CREATE OR REPLACE FUNCTION" not in apply.upper()
    assert "DROP TABLE" not in apply.upper()
    assert "DELETE FROM" not in apply.upper()


def test_transition_postcheck_preserves_no_direct_runtime_lifecycle_update():
    post = read("012_ptl_publication_transition_postcheck_read_only.sql")
    assert "has_function_privilege('ttl_app_runtime',v_fn,'EXECUTE')" in post
    assert "aclexplode(COALESCE(p.proacl" in post and "a.grantee=0" in post
    assert "has_column_privilege('ttl_app_runtime','public.ttl_ptl_publications_v2','lifecycle_state','UPDATE')" in post
    assert "PTL_TRANSITION_POSTCHECK_RUNTIME_DIRECT_LIFECYCLE_UPDATE_MUST_REMAIN_DENIED" in post
