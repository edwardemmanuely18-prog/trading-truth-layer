from __future__ import annotations

import ast
from pathlib import Path


SOURCE_PATH = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "services"
    / "claim_operations_v2"
    / "claim_service.py"
)

EXPECTED = {
    "cross": ("cross-pillar-state", "TI-01"),
    "institutional": ("institutional-state", "TI-02"),
    "composition": ("composition-drivers", "TI-03"),
    "coverage_readiness": ("coverage-confidence-readiness", "TI-04"),
    "stability_trend": ("stability-trend", "TI-05"),
    "material_change": ("material-change", "TI-06"),
    "revalidation": ("revalidation", "TI-07"),
    "decision_context": ("decision-context", "TI-08"),
}


def _reader() -> ast.FunctionDef:
    tree = ast.parse(SOURCE_PATH.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "SQLAlchemyUCSApplicationPersistence":
            for member in node.body:
                if isinstance(member, ast.FunctionDef) and member.name == "get_trust_intelligence_profile_projection":
                    return member
    raise AssertionError("Canonical UCS TI profile projection reader is missing")


def _assignment_map(reader: ast.FunctionDef) -> dict[str, ast.AST]:
    result: dict[str, ast.AST] = {}
    for node in ast.walk(reader):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in EXPECTED:
                result[name] = node.value
    return result


def test_all_eight_ti_subdomains_fall_back_to_canonical_persisted_keys():
    assignments = _assignment_map(_reader())
    assert set(assignments) == set(EXPECTED)

    for variable, (normalized_key, canonical_key) in EXPECTED.items():
        call = assignments[variable]
        assert isinstance(call, ast.Call), variable
        assert isinstance(call.func, ast.Attribute), variable
        assert isinstance(call.func.value, ast.Name) and call.func.value.id == "func", variable
        assert call.func.attr == "coalesce", variable
        assert len(call.args) == 2, variable

        keys = []
        for arg in call.args:
            assert isinstance(arg, ast.Subscript), variable
            assert isinstance(arg.value, ast.Name) and arg.value.id == "selected_subdomains", variable
            assert isinstance(arg.slice, ast.Constant) and isinstance(arg.slice.value, str), variable
            keys.append(arg.slice.value)
        assert keys == [normalized_key, canonical_key], variable


def test_existing_normalized_key_contract_remains_first_precedence():
    assignments = _assignment_map(_reader())
    for variable, (normalized_key, _canonical_key) in EXPECTED.items():
        first_arg = assignments[variable].args[0]
        assert isinstance(first_arg, ast.Subscript), variable
        assert first_arg.slice.value == normalized_key, variable


def test_pillar_projection_remains_source_owned_by_ti01_pillars_array():
    reader = _reader()
    assert any(
        isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "raw_pillars"
        and isinstance(node.value, ast.Subscript)
        and isinstance(node.value.value, ast.Name)
        and node.value.value.id == "cross"
        and isinstance(node.value.slice, ast.Constant)
        and node.value.slice.value == "pillars"
        for node in ast.walk(reader)
    )


def test_projection_remains_exact_claim_version_and_read_only():
    reader = _reader()
    source = ast.get_source_segment(SOURCE_PATH.read_text(encoding="utf-8"), reader) or ""

    parameters = {
        argument.arg
        for argument in (*reader.args.posonlyargs, *reader.args.args, *reader.args.kwonlyargs)
    }
    assert {"workspace_id", "claim_id", "version_number"}.issubset(parameters)
    assert "self.db.query(*selected_columns).select_from(source)" in source

    mutation_calls = {
        node.func.attr
        for node in ast.walk(reader)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert not (mutation_calls & {"commit", "update", "delete", "insert", "add", "flush"})


def test_canonical_snapshot_timestamp_remains_in_the_profile_projection():
    reader = _reader()
    selected_columns = next(
        node.value
        for node in ast.walk(reader)
        if isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "selected_columns"
    )
    assert isinstance(selected_columns, ast.List)
    assert any(
        isinstance(item, ast.Attribute)
        and isinstance(item.value, ast.Attribute)
        and isinstance(item.value.value, ast.Name)
        and item.value.value.id == "source"
        and item.value.attr == "c"
        and item.attr == "generated_at"
        for item in selected_columns.elts
    )

    assert any(
        isinstance(node, ast.Dict)
        and any(
            isinstance(key, ast.Constant)
            and key.value == "generated_at"
            and isinstance(value, ast.Subscript)
            and isinstance(value.value, ast.Name)
            and value.value.id == "row"
            and isinstance(value.slice, ast.Constant)
            and value.slice.value == 1
            for key, value in zip(node.keys, node.values)
        )
        for node in ast.walk(reader)
    )
