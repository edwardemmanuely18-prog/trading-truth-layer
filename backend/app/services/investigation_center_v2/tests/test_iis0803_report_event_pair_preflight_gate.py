from pathlib import Path
import re

SQL_PATH = (
    Path(__file__).resolve().parents[1]
    / "sql"
    / "018_iis0803_report_event_pair_guard_preflight.sql"
)


def _source() -> str:
    return SQL_PATH.read_text(encoding="utf-8")


def test_preflight_is_read_only_and_transaction_wrapped():
    source = _source()
    assert source.lstrip().startswith("-- IIS-08-03 report event-pair guard correction: READ-ONLY PREFLIGHT.")
    assert "BEGIN;" in source
    assert "SET TRANSACTION READ ONLY;" in source
    assert source.rstrip().endswith("COMMIT;")


def test_migration_gate_select_reads_from_state_cte():
    source = _source()
    match = re.search(
        r"SELECT\s+CASE\s+WHEN\s+required_objects_present.*?END\s+AS\s+migration_gate\s+FROM\s+state\s*;",
        source,
        flags=re.IGNORECASE | re.DOTALL,
    )
    assert match, "Final migration-gate SELECT must read the state CTE via FROM state"


def test_state_cte_projects_every_final_gate_field():
    source = _source()
    state_match = re.search(r"\bstate\s+AS\s*\((.*?)\)\s*SELECT\s+CASE", source, re.I | re.S)
    assert state_match, "State CTE must precede migration-gate SELECT"
    state_body = state_match.group(1)
    for field in (
        "required_objects_present",
        "missing_column_count",
        "valid_trigger_count",
        "total_trigger_count",
        "function_source",
    ):
        assert re.search(rf"\bAS\s+{field}\b", state_body, re.I), field


def test_gate_keeps_all_three_explicit_states():
    source = _source()
    for status in (
        "ALREADY_CORRECTED",
        "READY_FOR_018_REPORT_EVENT_PAIR_GUARD_FIX",
        "STOP_UNRECOGNIZED_OR_INCOMPLETE_DATABASE_STATE",
    ):
        assert status in source


def test_preflight_keeps_exact_deferred_trigger_requirements():
    source = _source()
    assert "trg_iis0803_document_event_pair" in source
    assert "trg_iis0803_artifact_event_pair" in source
    assert "tgdeferrable" in source
    assert "tginitdeferred" in source
    assert "t.tgtype=5" in source
