from __future__ import annotations

import ast
from pathlib import Path


def test_v2_reader_selects_only_compressed_payload_and_v2_rows():
    backend_root = Path(__file__).resolve().parents[1]
    source_path = (
        backend_root
        / "app"
        / "services"
        / "claim_operations_v2"
        / "claim_service.py"
    )
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    method = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and node.name == "_get_workspace_ti_history_projection_read_model"
    )
    method_source = ast.get_source_segment(source, method) or ""

    assert '"payload_zlib"' in method_source
    assert "projection.c.projection_schema_version == 2" in method_source
    assert "zlib.decompressobj()" in method_source
    assert "projection.c.analytics_json" not in method_source
    assert "projection.c.performance_json" not in method_source
    assert "projection.c.verification_json" not in method_source
    assert "projection.c.claim_intelligence_json" not in method_source
    assert '"expanded_sidecar_jsonb_selected": False' in method_source


def test_v2_reader_requires_exact_source_hash_and_legacy_provenance():
    backend_root = Path(__file__).resolve().parents[1]
    source_path = (
        backend_root
        / "app"
        / "services"
        / "claim_operations_v2"
        / "claim_service.py"
    )
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    method = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and node.name == "_get_workspace_ti_history_projection_read_model"
    )
    method_source = ast.get_source_segment(source, method) or ""

    assert "projection.c.source_claim_hash == latest_revision.c.source_claim_hash" in method_source
    assert "projection.c.source_hash_verified.is_(True)" in method_source
    assert "projection.c.source_claim_hash.is_(None)" in method_source
    assert "projection.c.source_hash_verified.is_(False)" in method_source
    assert "projection.c.source_kind == \"IMMUTABLE_REVISION\"" in method_source
    assert "projection.c.source_kind == \"LEGACY_SNAPSHOT\"" in method_source
