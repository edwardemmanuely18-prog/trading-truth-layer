"""Source-contract tests for product-wide artifact-centric AIV2 verification."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _source(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _function(source: str, name: str) -> str:
    import ast

    tree = ast.parse(source)
    node = next(
        item for item in ast.walk(tree)
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name
    )
    return ast.get_source_segment(source, node) or ""


def test_shared_verifier_is_artifact_centric_and_checks_signature_trust():
    source = _source("app/services/artifact_integrity_v2/verification.py")
    function = _function(source, "verify_registered_artifact")
    assert "WHERE workspace_id = :workspace_id" in source
    assert "AND artifact_id = :artifact_id" in source
    assert "AND artifact_version = :artifact_version" in source
    assert "verify_signed_manifest(signed, SqlAlchemySigningKeyDirectory(session))" in function
    assert "verification.signature_valid is True" in function
    assert "verification.trusted is True" in function
    assert "storage_immutable" in function
    assert "expected_manifest_sha256" in function


def test_iis_verification_uses_request_bound_independent_aiv2_session():
    source = _source("app/services/investigation_center_v2/services/report_assembly.py")
    function = _function(source, "_assert_integrity_record_link")
    assert "resolve_iis_runtime_for_registration(self.db, workspace_id)" in function
    assert "runtime.integrity_session" in function
    assert '"artifact_version": int(artifact.get("version_number") or 0)' in function
    assert "verify_registered_artifact(" in function
    assert "self.repo.get_integrity_record_link" not in function
    verify = _function(source, "verify_artifact")
    assert '"signature_valid"' in verify
    assert '"signing_key_trusted_at_issuance"' in verify
    assert '"independently_signed_proof_verified"' in verify


def test_ptl_authenticated_artifact_detail_verifies_artifacts_without_tvs_dependency():
    source = _source("app/api/routes/public_trust_layer_v2.py")
    function = _function(source, "get_ptl_artifact")
    assert "Depends(get_artifact_integrity_db)" in function
    assert "verify_registered_artifact(" in function
    assert '"producer_domain": "PUBLIC_TRUST_LAYER"' in function
    assert '"producer_artifact_ref": str(artifact.get("artifact_id") or "")' in function
    assert '"artifact_version": int(artifact.get("artifact_version") or 0)' in function


def test_public_proof_grants_are_unique_per_exact_artifact_not_per_certificate():
    source = _source("app/services/artifact_integrity_v2/public_verification.py")
    active_query = source.split("_FIND_ACTIVE_GRANT = text(\"\"\"", 1)[1].split("\"\"\")", 1)[0]
    assert "g.ptl_artifact_id = :ptl_artifact_id" in active_query
    assert "g.ptl_artifact_version = :ptl_artifact_version" in active_query
    assert "g.certificate_id = :certificate_id" not in active_query
    issuance = _function(source, "issue_public_artifact_verification")
    assert "_LOCK_ARTIFACT" in issuance
    assert "INSTITUTIONAL_CLAIM_REPORT" in issuance


def test_public_certificate_resolver_returns_bounded_plural_verified_proofs():
    source = _source("app/services/artifact_integrity_v2/public_verification.py")
    resolver = _function(source, "resolve_public_artifact_integrity_projections")
    assert "list[dict[str, Any]]" in resolver
    assert "len(grants) > 100" in resolver
    assert "_verify_integrity_record(" in resolver
    assert '"ptl_artifact_id"' in resolver
    assert '"ptl_artifact_version"' in resolver
    route = _source("app/api/routes/public_verification_v2.py")
    assert "artifact_integrity_proofs" in route
    assert "resolve_public_artifact_integrity_projections" in route
    assert "payload[\"artifact_integrity\"]" in route


def test_public_proof_projection_remains_separate_from_publication_and_file_access():
    source = _source("app/services/artifact_integrity_v2/public_verification.py")
    verify = _function(source, "_verify_integrity_record")
    assert 'producer_metadata.get("ptl_publication_authorized") is not False' in verify
    assert 'producer_metadata.get("ptl_external_access_enabled") is not False' in verify
    assert 'does not evaluate the underlying claim, publish the document, or authorize its distribution.' in source
    sql = _source("sql/artifact_integrity_v2/public_verification/01_install_public_artifact_verification_v2.sql")
    assert "ON DELETE RESTRICT" in sql
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "FORCE ROW LEVEL SECURITY" in sql
    assert "GRANT SELECT, INSERT" in sql
    assert "GRANT ALL" not in sql


def test_public_ui_accepts_multiple_independent_artifact_proofs():
    component = _source("../frontend/src/components/public-verification/PublicArtifactIntegrityCheck.tsx")
    assert "proofs?: PublicArtifactIntegrityProof[]" in component
    assert "resolvedProofs.map" in component
    assert "PTL_INSTITUTIONAL_CLAIM_REPORT" in component
    page = _source("../frontend/src/app/verify/claim/[certificateId]/page.tsx")
    assert "artifact_integrity_proofs?" in page
    assert "proofs={verification.artifact_integrity_proofs ?? []}" in page
