from pathlib import Path


def test_local_ui_server_is_explicitly_test_only_and_keeps_production_binding_empty():
    source = Path(__file__).with_name("iec_general_acquisition_local_ui_test_server.py").read_text(encoding="utf-8")
    assert '"ENVIRONMENT"' in source and '!= "test"' in source
    for name in (
        "TTL_IEC_CLAIM_ACQUISITION_ENABLED",
        "TTL_IEC_GENERAL_ACQUISITION_ENABLED",
        "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_ENV",
        "TTL_IEC_GENERAL_ACQUISITION_ALLOW_TEST_MAPPING",
        "TTL_IEC_ALLOW_TEST_LOOPBACK_FIXTURE",
    ):
        assert name in source
    assert "GENERAL_SOURCE_MAPPING_BINDINGS != ()" in source
    assert 'host="127.0.0.1", port=8001' in source
    assert "TEST_ONLY" in source and "not_for_production" in source


def test_local_ui_server_is_pinned_to_dedicated_staging_database_and_cleanup_gate():
    source = Path(__file__).with_name("iec_general_acquisition_local_ui_test_server.py").read_text(encoding="utf-8")
    assert "ep-twilight-feather-alihwte3.c-3.eu-central-1.aws.neon.tech" in source
    assert 'EXPECTED_DATABASE = "neondb"' in source
    assert "WAVE18_REGISTRY_BASELINE_NOT_EMPTY" in source
    assert "WAVE18_CHECKPOINT_BASELINE_NOT_EMPTY" in source
    assert "_cleanup_new_rows" in source
    assert '"provider_source_capabilities"' in source
    assert '"provider_source_contexts"' in source
    assert "_restore_preexisting_rows" in source
    assert '"iec_institutional_system_connections"' in source


def test_local_ui_server_exercises_application_mapping_resolver_without_monkeypatch():
    source = Path(__file__).with_name("iec_general_acquisition_local_ui_test_server.py").read_text(encoding="utf-8")
    assert "resolve_general_mapping_binding_for_runtime" in source
    assert "WAVE18_APPLICATION_TEST_MAPPING_RESOLVER: PASS" in source
    assert "approved_general_mapping_binding_for = local_test_lookup" not in source
    assert "mapping_restore" not in source
    assert "SAMPLE_SYSTEM_KEY" in source and "SAMPLE_SCHEMA_VERSION" in source
    assert "SAMPLE_MAPPING_ID" in source and 'getattr(binding, "test_only", False) is not True' in source


def test_browser_idempotency_html_pattern_escapes_hyphen_for_unicode_sets_regex():
    page = Path(__file__).parents[2] / "frontend/src/app/workspace/[workspaceId]/institutional-evidence-connectivity/[profileId]/general-acquisitions/page.tsx"
    source = page.read_text(encoding="utf-8")
    fixed = 'pattern="[A-Za-z0-9][A-Za-z0-9._:\\-]{7,127}"'
    bad = 'pattern="[A-Za-z0-9][A-Za-z0-9._:-]{7,127}"'
    assert source.count(fixed) == 2
    assert bad not in source


def test_local_ui_server_cleanup_covers_new_onboarding_rows_in_dependency_order():
    import ast

    source = Path(__file__).with_name("iec_general_acquisition_local_ui_test_server.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    assignment = next(
        node for node in module.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "CLEANUP_ORDER" for target in node.targets)
    )
    tables = ast.literal_eval(assignment.value)

    required = (
        "iec_authorization_grants",
        "iec_event_delivery_outbox",
        "iec_institutional_acquisition_checkpoints",
        "iec_institutional_system_connections",
        "provider_source_capabilities",
        "provider_source_context_events",
        "provider_source_context_versions",
        "ucs_claims",
        "v2_evidence_registry",
        "workspace_memberships",
        "iec_connection_events",
        "iec_source_nodes",
        "provider_source_contexts",
        "users",
        "workspaces",
        "iec_institutional_profiles",
    )
    assert all(table in tables for table in required)

    # Retain the sequence proven by the project's guarded IEC staging cleanup flow.
    for child, parent in (
        ("iec_authorization_grants", "iec_institutional_system_connections"),
        ("iec_institutional_system_connections", "provider_source_contexts"),
        ("v2_evidence_registry", "workspaces"),
        ("workspace_memberships", "users"),
    ):
        assert tables.index(child) < tables.index(parent)
