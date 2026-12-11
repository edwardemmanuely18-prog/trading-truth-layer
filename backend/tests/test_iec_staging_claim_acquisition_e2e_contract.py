"""Static regression tests for the controlled staging E2E contract."""
from pathlib import Path


def _runner_source() -> str:
    return Path(__file__).with_name("iec_staging_claim_acquisition_e2e.py").read_text(encoding="utf-8")


def test_canonical_claim_uses_execution_not_raw_deal_alias():
    source = _runner_source()
    assert '"evidence_classes": "EXECUTION"' in source
    assert '"evidence_classes": "Synthetic Trading DEAL record"' not in source


def test_cleanup_does_not_alias_institutional_connection_id_to_broker_connection_id():
    source = _runner_source()
    assert '"system_connection_id": connection_id' in source
    assert '"connection_id": connection_id' not in source


def test_both_cleanup_identity_maps_avoid_broker_connection_alias():
    source = _runner_source()
    assert source.count('"system_connection_id": connection_id') == 2
    assert source.count('"connection_id": connection_id') == 0
