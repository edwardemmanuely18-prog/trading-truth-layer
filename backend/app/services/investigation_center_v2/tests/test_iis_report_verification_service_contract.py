"""Source-contract checks for protected report-artifact integrity verification."""
import ast
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1] / "services" / "report_assembly.py"
GENERATION = Path(__file__).resolve().parents[1] / "services" / "report_generation.py"
GENERATION_CONTRACT = Path(__file__).resolve().parents[1] / "contracts" / "report_generation.py"


def _function(source: str, name: str) -> str:
    tree = ast.parse(source)
    node = next(
        item for item in ast.walk(tree)
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name
    )
    return ast.get_source_segment(source, node) or ""


def test_verification_reloads_protected_artifact_and_recomputes_exact_pdf_digest():
    source = SERVICE.read_text(encoding="utf-8")
    function = _function(source, "verify_artifact")
    assert "self.read_artifact(" in function
    assert "hashlib.sha256(content).hexdigest()" in function
    assert "actual_digest != stored_digest" in function
    assert '"content_sha256": actual_digest' in function
    assert '"source_snapshot_sha256"' in function
    assert '"contract_hash"' in function
    assert '"integrity_verified": True' in function
    assert "return content" not in function and '"pdf_bytes"' not in function


def test_qr_uri_is_same_origin_workspace_reporting_closure_link_with_artifact_identity():
    source = SERVICE.read_text(encoding="utf-8")
    function = _function(source, "_verification_uri")
    for expected in (
        'parsed.scheme not in {"http", "https"}',
        "parsed.username is not None",
        "parsed.password is not None",
        'parsed.path not in {"", "/"}',
        "parsed.query",
        "parsed.fragment",
        'hostname not in {"localhost", "127.0.0.1", "::1"}',
        "verifyReport=",
        "verifyVersion=",
        "verifyArtifact=",
        "/reporting-closure?",
    ):
        assert expected in function


def test_generation_contract_accepts_verification_origin_and_orchestrator_forwards_it():
    contract = GENERATION_CONTRACT.read_text(encoding="utf-8")
    service = GENERATION.read_text(encoding="utf-8")
    assert "verification_base_url: str = Field(min_length=8, max_length=500)" in contract
    assert "recovery_reason: str = Field(min_length=16, max_length=1988)" in contract
    assert "verification_base_url=request.verification_base_url" in service
    recovery = service.split("def recover_existing_document(", 1)[1].split("def list_generation_runs(", 1)[0]
    assert "verification_base_url=request.verification_base_url" in recovery


def test_iis_shared_integrity_link_uses_independent_signature_verification():
    source = SERVICE.read_text(encoding="utf-8")
    function = _function(source, "_assert_integrity_record_link")
    assert "runtime.integrity_session" in function
    assert "verify_registered_artifact(" in function
    assert 'proof.get("verification_status") != "VERIFIED"' in function
    assert "self.repo.get_integrity_record_link" not in function
