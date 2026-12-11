from pathlib import Path

from sqlalchemy import case, column, func, literal, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB


def test_ptl_production_sources_do_not_call_unsupported_jsonb_object_length():
    repo_root = Path(__file__).resolve().parents[5]
    evidence_source = (
        repo_root
        / "backend"
        / "app"
        / "services"
        / "public_trust_layer_v2"
        / "services"
        / "evidence_transparency_service.py"
    ).read_text(encoding="utf-8")
    claim_source = (
        repo_root
        / "backend"
        / "app"
        / "services"
        / "claim_operations_v2"
        / "claim_service.py"
    ).read_text(encoding="utf-8")

    unsupported_function = "jsonb_object_" + "length"
    assert unsupported_function not in evidence_source
    assert unsupported_function not in claim_source
    assert "scope_json != literal({}, type_=scope_json.type)" in evidence_source
    assert "candidate != literal({}, type_=candidate.type)" in claim_source


def test_nonempty_jsonb_object_predicate_compiles_for_postgresql():
    scope_json = column("scope_json", JSONB())
    predicate = case(
        (
            func.jsonb_typeof(scope_json) == "object",
            scope_json != literal({}, type_=scope_json.type),
        ),
        else_=False,
    )
    statement = select(predicate)
    compiled = str(statement.compile(dialect=postgresql.dialect()))

    assert "jsonb_typeof" in compiled
    assert "scope_json" in compiled
    assert "!=" in compiled
    assert ("jsonb_object_" + "length") not in compiled