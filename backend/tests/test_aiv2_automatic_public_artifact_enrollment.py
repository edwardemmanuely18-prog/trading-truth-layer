from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SOURCE_ROOT = BACKEND / "app"
FRONTEND_ROOT = BACKEND.parent / "frontend"


def test_ptl_generation_stages_auto_proof_before_commit_and_commits_after_source_row():
    source = (SOURCE_ROOT / "services/public_trust_layer_v2/services/artifact_service.py").read_text(encoding="utf-8")
    assert "ensure_public_artifact_verification(" in source
    assert "commit=False" in source
    assert "attach_verified_workspace_rls_context(" in source
    assert "integrity_runtime.commit_integrity()" in source
    assert "on_commit_failure=_rollback_prepared_proof" in source
    assert '"AUTOMATIC_ON_SUCCESSFUL_AIV2_REGISTRATION"' in source
    assert '"NOT_ENROLLED_AIV2_RUNTIME_NOT_AVAILABLE"' in source


def test_only_safe_ptl_report_types_are_auto_enrolled_and_iis_is_not_public_granted():
    source = (SOURCE_ROOT / "services/artifact_integrity_v2/public_verification.py").read_text(encoding="utf-8")
    issue = source.split("def issue_public_artifact_verification(", 1)[1].split("def ensure_public_artifact_verification(", 1)[0]
    eligible_type_guard = issue.split(
        'if (str(ptl["artifact_type"] or "").strip().upper() not in {',
        1,
    )[1].split("}", 1)[0]
    assert '"VERIFICATION_CERTIFICATE"' in eligible_type_guard
    assert '"INSTITUTIONAL_CLAIM_REPORT"' in eligible_type_guard
    assert '"ALLOCATOR_DUE_DILIGENCE_REPORT"' in eligible_type_guard
    assert 'ptl["artifact_status"] != "GENERATED_INTERNAL_PREVIEW"' in eligible_type_guard or 'ptl["artifact_status"] != "GENERATED_INTERNAL_PREVIEW"' in issue
    assert 'ptl["publication_authorized"] is not False' in issue
    assert 'ptl["external_access_enabled"] is not False' in issue
    assert 'manifest.artifact_role != "PTL_INTERNAL_ARTIFACT"' in source


def test_certificate_bound_and_opaque_artifact_reference_resolvers_are_separate():
    source = (SOURCE_ROOT / "services/artifact_integrity_v2/public_verification.py").read_text(encoding="utf-8")
    assert "def resolve_public_artifact_integrity_projections(" in source
    direct = source.split("def resolve_public_artifact_integrity_projection_by_reference(", 1)[1].split("def resolve_public_artifact_integrity_projection(", 1)[0]
    assert "ttl.public_verification_verification_id" in direct
    assert "_SELECT_PUBLIC_GRANT_BY_REFERENCE" in direct
    assert "_verify_integrity_record(" in direct


def test_public_direct_artifact_route_is_metadata_only_and_never_returns_pdf_bytes():
    source = (SOURCE_ROOT / "api/routes/public_verification_v2.py").read_text(encoding="utf-8")
    route = source.split('def get_public_artifact_verification_by_reference(', 1)[1].split('@router.get(', 1)[0]
    assert '"/public/verify/artifact/{verification_id}"' in source
    assert "resolve_public_artifact_integrity_projection_by_reference" in route
    assert '"X-TTL-Document-Access": "NOT_AUTHORIZED"' in route
    assert "pdf_bytes" not in route and "storage_key" not in route


def test_sql_upgrade_uses_single_reference_rls_and_preserves_existing_rows():
    sql_dir = BACKEND / "sql/artifact_integrity_v2/public_verification"
    upgrade = (sql_dir / "04_install_automatic_public_artifact_enrollment.sql").read_text(encoding="utf-8")
    preflight = (sql_dir / "03_preflight_automatic_public_artifact_enrollment.sql").read_text(encoding="utf-8")
    verify = (sql_dir / "05_verify_automatic_public_artifact_enrollment.sql").read_text(encoding="utf-8")
    assert "DROP CONSTRAINT fk_ttl_artifact_public_verification_ptl_artifact_v2" in upgrade
    assert "ALTER COLUMN certificate_id DROP NOT NULL" in upgrade
    assert "FOREIGN KEY (workspace_id, verification_id)" in upgrade
    assert "ttl.public_verification_verification_id" in upgrade
    assert "v_required <> 5" in upgrade
    assert "ttl_artifact_integrity_signing_keys_v2" in upgrade
    assert "ttl_artifact_integrity_signing_key_events_v2" in upgrade
    assert "public.ttl_artifact_integrity_signing_key_events_v2', 'SELECT'" in upgrade
    assert "ENABLE ROW LEVEL SECURITY" not in upgrade and "DISABLE ROW LEVEL SECURITY" not in upgrade
    import re
    executable = "\n".join(
        line for line in upgrade.splitlines()
        if not line.lstrip().startswith("--")
    )
    assert re.search(r"(?im)^\s*DELETE\s+FROM\b", executable) is None
    assert re.search(r"(?im)^\s*TRUNCATE\b", executable) is None
    assert "BEGIN READ ONLY" in preflight and "BEGIN READ ONLY" in verify


def test_certificate_free_pdf_qr_uses_report_artifact_presentation():
    source = (SOURCE_ROOT / "services/public_trust_layer_v2/services/artifact_service.py").read_text(encoding="utf-8")
    assert "def _canonical_artifact_verification_url(" in source
    assert 'verification_kind = "REPORT_ARTIFACT"' in source
    assert 'verification_uri = _canonical_artifact_verification_url(proof_verification_id)' in source


def test_authorized_pdf_download_is_not_blocked_by_public_proof_retry_failure():
    source = (SOURCE_ROOT / "services/public_trust_layer_v2/services/artifact_service.py").read_text(encoding="utf-8")
    download = source.split("def load_artifact_bytes(", 1)[1].split("def _build_claim_report(", 1)[0]
    assert "PTL_AUTOMATIC_ARTIFACT_PROOF_RETRY_PENDING" in download
    assert "except Exception as exc:" in download
    retry = download.split('reference = metadata.get("public_artifact_proof_reference_id")', 1)[1].split("if actor_user_id is not None:", 1)[0]
    assert "_logger.warning(" in retry
    assert "PTL_AUTOMATIC_ARTIFACT_PROOF_RETRY_PENDING" in retry
    import ast
    tree = ast.parse(source)
    function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "load_artifact_bytes")
    retry_handlers = [
        node for node in ast.walk(function)
        if isinstance(node, ast.ExceptHandler)
        and isinstance(node.type, ast.Name) and node.type.id == "Exception"
        and any(isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute) and child.func.attr == "warning" for child in ast.walk(node))
    ]
    assert retry_handlers
    assert all(not any(isinstance(child, ast.Raise) for child in ast.walk(handler)) for handler in retry_handlers)
    assert "The private PTL artifact file is unavailable" in download


def test_artifact_reference_resolver_rejects_a_mismatched_ptl_and_integrity_identity():
    source = (SOURCE_ROOT / "services/artifact_integrity_v2/public_verification.py").read_text(encoding="utf-8")
    direct = source.split("def resolve_public_artifact_integrity_projection_by_reference(", 1)[1].split("def resolve_public_artifact_integrity_projection(", 1)[0]
    assert 'str(grant["ptl_artifact_id"]) != str(grant["integrity_artifact_id"])' in direct
    assert 'int(grant["ptl_artifact_version"]) != int(grant["integrity_artifact_version"])' in direct
    assert '"verification_status": "NOT_VERIFIED"' in direct



def test_existing_artifact_qr_reference_flows_through_existing_frontend_and_api_without_reissuance():
    artifact_service = (SOURCE_ROOT / "services/public_trust_layer_v2/services/artifact_service.py").read_text(encoding="utf-8")
    url_helper = artifact_service.split("def _canonical_artifact_verification_url(", 1)[1].split("\ndef ", 1)[0]
    generation = artifact_service.split("proof_verification_id: UUID | None", 1)[1].split('elif artifact_type == "ALLOCATOR_DUE_DILIGENCE_REPORT":', 1)[0]

    assert "/verify/artifact/" in url_helper
    assert '"public_artifact_proof_reference_id": str(proof_verification_id)' in generation
    assert "verification_ref = str(proof_verification_id)" in generation
    assert "verification_uri = _canonical_artifact_verification_url(proof_verification_id)" in generation
    assert 'verification_kind = "REPORT_ARTIFACT"' in generation
    assert "if verification_ref is None and proof_verification_id is not None:" in generation
    assert "verification_uri = _canonical_claim_verification_url(verification_ref)" in generation
    assert "verification_uri=verification_uri" in artifact_service
    assert "verification_ref=verification_ref" in artifact_service
    assert "verification_kind=verification_kind" in artifact_service

    frontend_page = (FRONTEND_ROOT / "src/app/verify/artifact/[verificationId]/page.tsx").read_text(encoding="utf-8")
    assert '`${API_BASE_URL}/public/verify/artifact/${encodeURIComponent(verificationId)}`' in frontend_page
    assert '{ cache: "no-store" }' in frontend_page

    route_source = (SOURCE_ROOT / "api/routes/public_verification_v2.py").read_text(encoding="utf-8")
    route = route_source.split("def get_public_artifact_verification_by_reference(", 1)[1].split("@router.get(", 1)[0]
    assert '@router.get("/public/verify/artifact/{verification_id}")' in route_source
    assert "resolve_public_artifact_integrity_projection_by_reference" in route
    assert "verification_id=verification_id" in route
    assert '"X-TTL-Document-Access": "NOT_AUTHORIZED"' in route
    assert "ensure_public_artifact_verification" not in route


def test_automatic_public_artifact_verification_uses_workspace_preference_gate(monkeypatch):
    from uuid import uuid4

    from app.services.artifact_integrity_v2 import public_verification
    from app.services.workspace_settings_v2 import public_trust_preferences

    observed = {}

    def preference_disabled(session, *, workspace_id, preference):
        observed["session"] = session
        observed["workspace_id"] = workspace_id
        observed["preference"] = preference
        return False

    monkeypatch.setattr(
        public_trust_preferences,
        "workspace_public_trust_preference_enabled",
        preference_disabled,
    )
    production_session = object()
    result = public_verification.ensure_public_artifact_verification(
        production_session,
        integrity_session=object(),
        workspace_id=1,
        ptl_artifact_id=uuid4(),
        ptl_artifact_version=1,
        actor_user_id=7,
    )

    assert observed == {
        "session": production_session,
        "workspace_id": 1,
        "preference": "public_artifact_verification",
    }
    assert result == {"status": "DISABLED", "idempotent": True}
