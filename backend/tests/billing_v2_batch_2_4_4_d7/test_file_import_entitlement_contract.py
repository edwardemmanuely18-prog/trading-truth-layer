from __future__ import annotations

import ast
from pathlib import Path

from app.services.entitlements_v2.resource_mappings import (
    ACQUISITION_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _route_function(name: str):
    path = BACKEND_ROOT / "app/api/routes/imports.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    node = next(
        n for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
    )
    return ast.get_source_segment(source, node) or ""


def test_file_import_mapping_targets_the_mounted_import_upload_policy():
    expected = ("operation", "imports.upload")
    assert ACQUISITION_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.evidence.acquisition.file_import"
    ] == expected
    assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.evidence.acquisition.file_import"
    ] == expected


def test_file_import_upload_is_commercially_gated_in_addition_to_route_policy():
    source = _route_function("upload_import_file")
    assert "require_route_policy('imports.upload')" in source
    assert "_FILE_IMPORT_ENTITLEMENT" in source


def test_file_import_preview_and_confirmation_share_the_same_gate():
    for name, policy in (
        ("preview_import_file", "imports.preview"),
        ("confirm_import_preview", "imports.preview.confirm"),
        ("upload_csv_import", "imports.csv_upload"),
    ):
        source = _route_function(name)
        assert f"require_route_policy('{policy}')" in source
        assert "_FILE_IMPORT_ENTITLEMENT" in source


def test_manual_batch_creation_is_not_misclassified_as_file_upload():
    source = _route_function("create_import_batch")
    assert "_FILE_IMPORT_ENTITLEMENT" not in source
    assert 'source_type = payload.get(\"source_type\", \"manual\")' in source
