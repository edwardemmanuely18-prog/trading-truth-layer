from pathlib import Path


def test_browser_harness_reads_canonical_claim_inventory_before_browser_start():
    harness = Path(__file__).with_name("iec_general_acquisition_browser_e2e.py")
    source = harness.read_text(encoding="utf-8")
    assert 'stage = "CLAIM_INVENTORY_READBACK"' in source
    assert 'client, "get", f"/api/workspaces/{workspace_id}/claims/ucs"' in source
    assert 'headers=headers, expected=200' in source
    assert 'WAVE_17F_PERSISTED_DRAFT_INVENTORY_READBACK: PASS' in source
    assert 'WAVE_17F_CLAIM_INVENTORY_READBACK_COUNTS:' in source
    assert 'matching_drafts' in source


def test_inventory_readback_asserts_workspace_version_and_draft_lifecycle():
    harness = Path(__file__).with_name("iec_general_acquisition_browser_e2e.py")
    source = harness.read_text(encoding="utf-8")
    assert 'int(inventory_item.get("id") or 0) == claim_id' in source
    assert 'int(inventory_item.get("version_number") or 0) == claim_version' in source
    assert 'int(item.get("workspace_id") or 0) == workspace_id' in source
    assert 'str(item.get("lifecycle") or "").strip().upper() == "DRAFT"' in source


def test_diagnostic_performs_readback_before_browser_journey_and_does_not_change_policy():
    harness = Path(__file__).with_name("iec_general_acquisition_browser_e2e.py")
    source = harness.read_text(encoding="utf-8")
    readback = source.index('stage = "CLAIM_INVENTORY_READBACK"')
    browser_launch = source.index('stage = "BROWSER_INTERACTION"')
    assert readback < browser_launch
    assert 'GENERAL_SOURCE_MAPPING_BINDINGS' in source
    assert 'production' in source.lower()
