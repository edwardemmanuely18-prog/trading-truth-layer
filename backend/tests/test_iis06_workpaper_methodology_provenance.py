from app.services.investigation_center_v2.contracts.analysis import (
    AnalysisValidationError,
    validate_workpaper_methodology,
)


def _inputs(name="Balance and Position Reconciliation", version="WORKPLAN-3/PRO-001"):
    normalized = {"methodology_name": name, "methodology_version": version}
    workplan = {"workplan_id": "iis-workplan:current", "version_number": 3}
    payload = {"procedures": [
        {"procedure_code": "PRO-001", "title": "Balance and Position Reconciliation", "method": "Compare compatible balance and position records."},
        {"procedure_code": "PRO-002", "title": "Source Timestamp Review", "method": "Compare source timestamp lineage."},
    ]}
    return normalized, workplan, payload


def test_workpaper_methodology_accepts_exact_current_approved_procedure():
    normalized, workplan, payload = _inputs()
    validate_workpaper_methodology(normalized, workplan, payload)


def test_workpaper_methodology_rejects_forged_name_or_version():
    for name, version in [
        ("Invented Method", "WORKPLAN-3/PRO-001"),
        ("Balance and Position Reconciliation", "WORKPLAN-2/PRO-001"),
        ("Balance and Position Reconciliation", "1.0"),
        ("Balance and Position Reconciliation", "WORKPLAN-3/PRO-999"),
    ]:
        normalized, workplan, payload = _inputs(name, version)
        try:
            validate_workpaper_methodology(normalized, workplan, payload)
        except AnalysisValidationError as exc:
            assert "current approved workplan" in str(exc)
        else:
            raise AssertionError(f"Unexpectedly accepted methodology {name!r} / {version!r}")


def test_workpaper_methodology_fails_closed_without_procedures():
    normalized, workplan, _ = _inputs()
    try:
        validate_workpaper_methodology(normalized, workplan, {"procedures": []})
    except AnalysisValidationError as exc:
        assert "no selectable methodology procedures" in str(exc)
    else:
        raise AssertionError("A workplan without procedures must not supply methodology metadata")
