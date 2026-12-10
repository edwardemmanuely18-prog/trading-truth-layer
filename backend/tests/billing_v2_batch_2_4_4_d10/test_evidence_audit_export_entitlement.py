from __future__ import annotations

import ast
from pathlib import Path

from app.services.entitlements_v2.resource_mappings import (
    EVIDENCE_REGISTRY_ENTITLEMENT_RESOURCE_MAPPINGS,
    KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _function_source(name: str) -> str:
    path = BACKEND_ROOT / "app/api/routes/claim_schemas.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(source, node) or ""


def test_evidence_audit_export_mapping_targets_the_zip_download_operation():
    expected = ("operation", "claim_schemas.evidence_bundle.download")
    assert EVIDENCE_REGISTRY_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.evidence.registry.export.audit"
    ] == expected
    assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.evidence.registry.export.audit"
    ] == expected


def test_zip_download_requires_audit_export_entitlement_and_existing_controls():
    source = _function_source("download_evidence_bundle")
    assert "_EVIDENCE_AUDIT_EXPORT_ACCESS" in source
    assert "require_workspace_context" in source
    assert "CLAIM_READ" in source
    assert 'feature="zip_export"' in source
    assert "build_evidence_bundle_zip_bytes" in source


def test_non_audit_exports_and_bundle_reads_are_not_overgated():
    json_download = _function_source("download_evidence_pack")
    bundle_read = _function_source("get_evidence_bundle")
    pdf_download = _function_source("download_internal_claim_report")
    assert "_EVIDENCE_AUDIT_EXPORT_ACCESS" not in json_download
    assert "_EVIDENCE_AUDIT_EXPORT_ACCESS" not in bundle_read
    assert "_EVIDENCE_AUDIT_EXPORT_ACCESS" not in pdf_download
