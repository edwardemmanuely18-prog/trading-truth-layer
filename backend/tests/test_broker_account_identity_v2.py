from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from app.services.broker_account_identity_v2 import (
    BrokerAccountIdentityError,
    canonical_broker_account_identity,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
WORKSPACES_SOURCE = BACKEND_ROOT / "app/api/routes/workspaces.py"
IDENTITY_DDL_SOURCE = BACKEND_ROOT / "sql/billing_v2/batch1_billing_identity_v2/01_broker_account_identity_foundation.sql"


def _identity(**overrides):
    values = {
        "workspace_id": 44,
        "provider": "  Interactive_Brokers ",
        "server": " Gateway A ",
        "account_id": " DU12345 ",
        "environment": " LIVE ",
    }
    values.update(overrides)
    return canonical_broker_account_identity(**values)


def test_identity_normalizes_provider_server_and_environment_across_connections():
    left = _identity()
    right = _identity(
        provider="interactive_brokers",
        server="gateway a",
        account_id="DU12345",
        environment="live",
    )
    assert left == right
    assert left.workspace_id == 44


def test_identity_is_workspace_scoped():
    assert _identity(workspace_id=44) != _identity(workspace_id=45)


def test_external_account_identifier_remains_case_preserving():
    assert _identity(account_id="AccountA") != _identity(account_id="accounta")


def test_provider_server_and_environment_lowercase_matches_database_normalization():
    assert _identity(provider="MT5", server="Broker-A", environment="LIVE") == _identity(
        provider="mt5", server="broker-a", environment="live"
    )


def test_live_demo_paper_and_simulation_have_distinct_canonical_identities():
    live = _identity(environment="live")
    demo = _identity(environment="demo")
    paper = _identity(environment="paper")
    simulation = _identity(environment="simulation")

    assert len({live.environment, demo.environment, paper.environment, simulation.environment}) == 4
    assert {live.environment_class, demo.environment_class, paper.environment_class, simulation.environment_class} == {
        "LIVE", "DEMO", "PAPER", "SIMULATION"
    }
    assert all(item.meterable_environment for item in (live, demo, paper, simulation))


def test_practice_and_sandbox_are_simulation_aliases_only():
    simulation = _identity(environment="simulation")
    assert _identity(environment="practice") == simulation
    assert _identity(environment="sandbox") == simulation
    assert simulation.environment == "simulation"
    assert simulation.environment_class == "SIMULATION"


def test_live_is_separate_from_non_live_and_meterable():
    live = _identity(environment="LIVE")
    non_live = _identity(environment="demo")
    assert live.environment == "live"
    assert live.environment_class == "LIVE"
    assert live.meterable_environment is True
    assert non_live.meterable_environment is True
    assert live != non_live


def test_unknown_and_unclassified_environment_are_not_meterable():
    unknown = _identity(environment="unknown")
    unclassified = _identity(environment="provider-specific-mode")
    assert unknown.environment == "unknown"
    assert unknown.environment_class == "UNKNOWN"
    assert unknown.meterable_environment is False
    assert unclassified.environment_class == "UNCLASSIFIED"
    assert unclassified.meterable_environment is False




def test_python_trimming_matches_postgresql_btrim_space_semantics():
    # PostgreSQL btrim(text) removes U+0020 by default; it does not silently
    # trim tabs. Python must use the same rule as the SQL identity expression.
    spaced = _identity(provider="  mt5  ")
    assert spaced == _identity(provider="mt5")
    tabbed = _identity(provider="\tmt5\t")
    assert tabbed != _identity(provider="mt5")

def test_identity_rejects_missing_provider_or_external_account_id():
    with pytest.raises(BrokerAccountIdentityError, match="provider_identity_missing"):
        _identity(provider="  ")
    with pytest.raises(BrokerAccountIdentityError, match="external_identity_missing"):
        _identity(account_id="  ")


def test_broker_account_metering_gates_must_be_all_off_or_all_on(monkeypatch):
    from app.services import broker_account_identity_v2 as identity_service

    class _Settings:
        TTL_BILLING_V2_ENABLED = False
        TTL_ENTITLEMENTS_V2_ENABLED = False
        TTL_USAGE_METERING_V2_ENABLED = False

    settings = _Settings()
    monkeypatch.setattr(identity_service, "settings", settings)
    assert identity_service.settings is settings
    assert identity_service.broker_account_quota_metering_state.__globals__ is identity_service.__dict__
    assert identity_service.broker_account_quota_metering_state.__globals__["settings"] is settings
    assert identity_service.broker_account_quota_metering_state() == "disabled"

    settings.TTL_BILLING_V2_ENABLED = True
    assert bool(identity_service.settings.TTL_BILLING_V2_ENABLED) is True
    assert identity_service.broker_account_quota_metering_state() == "misconfigured"

    settings.TTL_ENTITLEMENTS_V2_ENABLED = True
    settings.TTL_USAGE_METERING_V2_ENABLED = True
    assert identity_service.broker_account_quota_metering_state() == "enabled"


def test_identity_idempotency_key_is_stable_and_lifecycle_revision_scoped():
    identity = _identity()
    assert identity.idempotency_key(1) == identity.idempotency_key(1)
    assert identity.idempotency_key(1) != identity.idempotency_key(2)
    assert len(identity.idempotency_key(1)) <= 200


def test_discovery_writer_is_non_destructive_and_uses_identity_lock_and_linkage():
    source = WORKSPACES_SOURCE.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(WORKSPACES_SOURCE))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "discover_broker_accounts"
    )
    function_source = ast.get_source_segment(source, function) or ""
    assert ".delete(" not in function_source
    assert "pg_advisory_xact_lock" in function_source
    assert "BrokerAccountConnectionLinkV2" in function_source
    assert "quota.accounts" in function_source
    assert "commit_quota_reservation" in function_source
    assert "broker_account_lifecycle_state_not_discoverable" in function_source
    assert "broker_account_quota_gate_configuration_incomplete" in function_source
    assert "identity.meterable_environment" in function_source
    assert "broker_account_environment_not_meterable" in function_source
    assert 'not str(canonical_account.environment or "").strip()' in function_source


def test_d5_ddl_is_additive_workspace_scoped_and_preserves_history():
    sql = IDENTITY_DDL_SOURCE.read_text(encoding="utf-8")
    assert "current_database() <> 'ttl244_acceptance'" in sql
    assert "current_user <> 'neondb_owner'" in sql
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "FORCE ROW LEVEL SECURITY" in sql
    assert "broker_account_connection_links_v2" in sql
    assert "broker_account_connection_link_deletion_prohibited" in sql
    assert "broker_connection_provider_workspace_server_or_environment_change_requires_identity_reconciliation" in sql
    assert "broker_account_connection_link_provider_mismatch" in sql
    assert "broker_account_connection_link_server_mismatch" in sql
    assert "broker_account_connection_link_environment_mismatch" in sql
    assert "broker_account_configured_connection_server_mismatch" in sql
    assert "broker_account_environment_must_match_provider_discovery" in sql
    assert "NEW.environment" in sql
    assert "v_connection_environment <> 'unknown'" in sql
    assert "v_connection_server <> ''" in sql
    assert "NEW.identity_account_id IS DISTINCT FROM btrim(normalize(NEW.broker_account_id, NFC))" in sql
    assert "broker_connection_identity_metadata_cannot_be_cleared_after_account_linking" in sql
    assert "ttl_broker_account_normalize_environment_v2" in sql
    assert "WHEN 'demo' THEN 'demo'" in sql
    assert "WHEN 'paper' THEN 'paper'" in sql
    assert "WHEN 'practice' THEN 'simulation'" in sql
    assert "WHEN 'sandbox' THEN 'simulation'" in sql
    assert "canonical_broker_account_record_deletion_prohibited" in sql
    assert "GRANT SELECT, INSERT, UPDATE ON TABLE public.broker_accounts TO ttl_app_runtime" in sql
    assert "GRANT SELECT, INSERT, UPDATE ON TABLE public.broker_connections TO ttl_app_runtime" in sql
    assert "GRANT SELECT ON TABLE public.broker_adapters TO ttl_app_runtime" in sql
    assert "GRANT BYPASSRLS" not in sql
    assert not re.search(r"(?im)^\s*(DROP\s+(?:TABLE|COLUMN|INDEX)|TRUNCATE|DELETE\s+FROM)\b", sql)


def test_d5_ddl_keeps_billing_context_private():
    sql = IDENTITY_DDL_SOURCE.read_text(encoding="utf-8")
    assert "ttl_workspace_billing_context_v2" not in sql
    assert "GRANT ALL" not in sql


def test_all_d5_plpgsql_function_bodies_have_complete_end_terminators():
    sql = IDENTITY_DDL_SOURCE.read_text(encoding="utf-8")
    assert sql.count("END;\n$function$;") == 3
    assert "\nEND\n$function$;" not in sql


def test_plpgsql_case_expression_in_if_condition_is_parenthesized():
    sql = IDENTITY_DDL_SOURCE.read_text(encoding="utf-8")
    assert "identity_environment IS DISTINCT FROM public.ttl_broker_account_normalize_environment_v2(NEW.identity_environment) THEN" in sql
    assert "RETURNS text" in sql
    assert "IMMUTABLE" in sql
