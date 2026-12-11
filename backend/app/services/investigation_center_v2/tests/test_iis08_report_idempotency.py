from app.services.investigation_center_v2.services.report_contracts import ReportContractService

def test_generated_snapshot_metadata_does_not_break_a_retry_of_same_contract():
    contract = {"report_type": "DETAILED_INVESTIGATION_REPORT", "title": "Scoped report", "purpose": "Purpose of the scoped report."}
    stored = {**contract, "source_snapshot": {"snapshot_id": "random-one", "captured_at": "2026-11-12T00:00:00Z"}}
    assert ReportContractService._stored_contract_matches({"contract_json": stored}, contract)

def test_contract_change_conflicts_even_when_generated_snapshot_is_ignored():
    contract = {"report_type": "DETAILED_INVESTIGATION_REPORT", "title": "Scoped report", "purpose": "Purpose of the scoped report."}
    stored = {**contract, "source_snapshot": {"snapshot_id": "random-one"}}
    assert not ReportContractService._stored_contract_matches({"contract_json": stored}, {**contract, "purpose": "A different reporting purpose."})

def test_snapshot_hash_is_stored_as_part_of_immutable_contract_but_not_retry_input():
    contract = {"report_type": "EXECUTIVE_INVESTIGATION_SUMMARY", "title": "Executive summary", "purpose": "Purpose of the executive report."}
    stored = {**contract, "source_snapshot": {"snapshot_sha256": "a" * 64}}
    assert ReportContractService._stored_contract_matches({"contract_json": stored}, contract)
