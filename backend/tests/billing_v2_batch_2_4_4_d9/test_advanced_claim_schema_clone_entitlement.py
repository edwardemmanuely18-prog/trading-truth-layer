from __future__ import annotations

import ast
from pathlib import Path

from app.services.entitlements_v2.resource_mappings import (
    CLAIM_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _function_source(name: str) -> str:
    path = BACKEND_ROOT / "app/api/routes/claim_schemas.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    node = next(
        n for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
    )
    return ast.get_source_segment(source, node) or ""


def test_advanced_schema_entitlement_has_exact_clone_operation_mapping():
    expected = ("operation", "claim_schemas.version.clone")
    assert CLAIM_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.claims.schema.advanced"
    ] == expected
    assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.claims.schema.advanced"
    ] == expected


def test_clone_route_requires_advanced_schema_entitlement_and_existing_operator_access():
    source = _function_source("clone_claim_schema")
    assert "require_workspace_operator_or_owner" in source
    assert "_ADVANCED_CLAIM_SCHEMA_CLONE_ACCESS" in source
    assert '"feature.claims.schema.advanced"' not in source  # resolved through shared dependency
    assert "enforce_claim_creation_allowed" in source
    assert "root_claim_id" in source and "version_number" in source


def test_basic_schema_create_and_read_routes_are_not_misclassified_as_advanced_clone():
    create = _function_source("create_claim_schema")
    read = _function_source("get_claim_schema")
    versions = _function_source("get_claim_versions")
    assert "_ADVANCED_CLAIM_SCHEMA_CLONE_ACCESS" not in create
    assert "_ADVANCED_CLAIM_SCHEMA_CLONE_ACCESS" not in read
    assert "_ADVANCED_CLAIM_SCHEMA_CLONE_ACCESS" not in versions
