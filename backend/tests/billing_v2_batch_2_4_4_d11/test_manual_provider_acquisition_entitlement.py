from __future__ import annotations

import ast
from pathlib import Path

from app.services.entitlements_v2.resource_mappings import (
    ACQUISITION_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def test_manual_acquisition_targets_explicit_manual_reporting_sync_operation():
    expected = ("operation", "provider_reporting.synchronize.manual_upload")
    assert ACQUISITION_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.evidence.acquisition.manual"
    ] == expected
    assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.evidence.acquisition.manual"
    ] == expected


def test_provider_reporting_manual_upload_requires_extra_feature_entitlement():
    path = BACKEND_ROOT / "app/api/routes/provider_reporting.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "synchronize")
    fn_source = ast.get_source_segment(source, function) or ""
    assert "AcquisitionMethod.MANUAL_UPLOAD.value" in fn_source
    assert "_MANUAL_ACQUISITION_ACCESS" in fn_source
    assert "_ensure_reporting_adapter" in fn_source
    assert "PROVIDER_REPORTING_MANAGE" not in fn_source  # outer router dependency remains independent
    assert "current_user" in fn_source and "http_request" in fn_source


def test_non_manual_provider_reporting_sync_is_not_gated_as_manual_upload():
    path = BACKEND_ROOT / "app/api/routes/provider_reporting.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "synchronize")
    condition = next(
        n for n in ast.walk(function)
        if isinstance(n, ast.If)
        and "AcquisitionMethod.MANUAL_UPLOAD.value" in (ast.get_source_segment(source, n.test) or "")
    )
    assert any(
        isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == "_MANUAL_ACQUISITION_ACCESS"
        for n in ast.walk(condition)
    )
