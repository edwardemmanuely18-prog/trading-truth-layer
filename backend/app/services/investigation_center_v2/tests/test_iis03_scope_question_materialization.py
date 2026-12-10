from pathlib import Path

import pytest

from app.services.investigation_center_v2.services import planning_materialization
from app.services.investigation_center_v2.services.planning_materialization import materialize_scope_questions


class _Mappings:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class _Result:
    def __init__(self, rows=None):
        self._rows = rows or []

    def mappings(self):
        return _Mappings(self._rows)


class _FakeDB:
    def __init__(self):
        self.questions = []
        self.inserts = []

    def execute(self, statement, params=None):
        sql = str(statement)
        params = params or {}
        if "SELECT question_id, question_code, question_text, record_status" in sql:
            rows = [row for row in self.questions
                    if row["workspace_id"] == params["workspace_id"]
                    and row["investigation_id"] == params["investigation_id"]
                    and row["scope_version_id"] == params["scope_version_id"]]
            return _Result(rows)
        if "INSERT INTO ttl_iis_questions_v2" in sql:
            row = dict(params)
            row["record_status"] = "ACTIVE"
            self.questions.append(row)
            self.inserts.append(row)
            return _Result()
        raise AssertionError(f"Unexpected SQL in fake DB: {sql[:100]}")


def test_materialization_copies_exact_scope_questions_and_is_idempotent(monkeypatch):
    events = []
    monkeypatch.setattr(planning_materialization, "append_event", lambda *args, **kwargs: events.append(kwargs) or {"event_id": "evt-1"})
    db = _FakeDB()
    scope = {
        "scope_version_id": "iis-scope:version-1",
        "version_number": 1,
        "mandate_id": "iis-mandate:one",
        "mandate_version": 1,
        "scope_hash": "abc123",
        "scope_payload_json": {
            "objective": "Validate the approved scope and its control boundaries.",
            "questions": [
                "Does IIS preserve the authority reference,\nissuing authority and effective date exactly?",
                "Does IIS enforce the approved jurisdiction and permitted activities?",
            ],
        },
    }
    first = materialize_scope_questions(db, workspace_id=1, investigation_id="iis:case-1", scope=scope,
                                        actor_id="17", correlation_id="corr-1")
    second = materialize_scope_questions(db, workspace_id=1, investigation_id="iis:case-1", scope=scope,
                                         actor_id="17", correlation_id="corr-1")

    assert first["created_count"] == 2
    assert first["question_count"] == 2
    assert [item["question_code"] for item in first["questions"]] == ["Q-001", "Q-002"]
    assert [row["question_text"] for row in db.questions] == scope["scope_payload_json"]["questions"]
    assert all(row["objective"] == scope["scope_payload_json"]["objective"] for row in db.questions)
    assert second["created_count"] == 0
    assert second["existing_count"] == 2
    assert len(db.inserts) == 2
    assert len(events) == 1
    assert events[0]["event_type"] == "INVESTIGATION_SCOPE_QUESTIONS_MATERIALIZED"


def test_materialization_rejects_missing_scope_question_source(monkeypatch):
    db = _FakeDB()
    with pytest.raises(ValueError, match="at least one investigative question"):
        materialize_scope_questions(db, workspace_id=1, investigation_id="iis:case-1",
                                    scope={"scope_version_id": "v1", "mandate_id": "m1", "mandate_version": 1,
                                           "scope_payload_json": {"objective": "A sufficiently long objective."}},
                                    actor_id="1")


def test_approval_services_hook_scope_question_materialization():
    root = Path(__file__).parents[1]
    authority_source = (root / "services" / "authority_scope_planning.py").read_text(encoding="utf-8")
    assert authority_source.count("materialize_scope_questions(") >= 2
    governance_source = (root / "services" / "case_governance_planning.py").read_text(encoding="utf-8")
    assert "materialize_current_scope_questions" in governance_source
    assert "action=\"UPDATE\"" in governance_source


def test_question_creation_compatibility_path_is_bound_to_approved_scope():
    root = Path(__file__).parents[1]
    source = (root / "services" / "case_governance_planning.py").read_text(encoding="utf-8")
    method = source.split("def create_question(", 1)[1].split("def create_hypothesis(", 1)[0]
    assert "question_text not in approved_questions" in method
    assert "Questions must be copied from the approved scope" in method
    assert "materialize_scope_questions(" in method


def test_materialization_rejects_ambiguous_duplicate_existing_question(monkeypatch):
    db = _FakeDB()
    db.questions = [
        {"question_id": "q1", "question_code": "Q-001", "question_text": "Does the approved scope remain bounded to the recorded activities?", "record_status": "ACTIVE", "workspace_id": 1, "investigation_id": "iis:case-1", "scope_version_id": "v1"},
        {"question_id": "q2", "question_code": "Q-002", "question_text": "Does the approved scope remain bounded to the recorded activities?", "record_status": "ACTIVE", "workspace_id": 1, "investigation_id": "iis:case-1", "scope_version_id": "v1"},
    ]
    scope = {
        "scope_version_id": "v1", "version_number": 1, "mandate_id": "m1", "mandate_version": 1,
        "scope_payload_json": {
            "objective": "Validate the approved scope and its control boundaries.",
            "questions": ["Does the approved scope remain bounded to the recorded activities?"],
        },
    }
    with pytest.raises(ValueError, match="Multiple question records"):
        materialize_scope_questions(db, workspace_id=1, investigation_id="iis:case-1", scope=scope, actor_id="1")
