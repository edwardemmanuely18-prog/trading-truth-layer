from __future__ import annotations

import ast
from pathlib import Path
import unittest


BACKEND_ROOT = Path(__file__).resolve().parents[1]
MATERIALIZER_PATH = (
    BACKEND_ROOT
    / "app"
    / "services"
    / "claim_operations_v2"
    / "claim_materialization.py"
)


def _assigned_name(statement: ast.stmt, name: str) -> bool:
    if isinstance(statement, ast.Assign):
        return any(
            isinstance(target, ast.Name) and target.id == name
            for target in statement.targets
        )
    if isinstance(statement, ast.AnnAssign):
        return isinstance(statement.target, ast.Name) and statement.target.id == name
    return False


def _contains_name(node: ast.AST, name: str) -> bool:
    return any(isinstance(child, ast.Name) and child.id == name for child in ast.walk(node))


def _has_assignment_to(statement_list: list[ast.stmt], name: str) -> bool:
    return any(
        _assigned_name(node, name)
        for statement in statement_list
        for node in ast.walk(statement)
        if isinstance(node, (ast.Assign, ast.AnnAssign))
    )


def _find_das_reuse_branch(method: ast.FunctionDef) -> tuple[int, ast.If]:
    for index, statement in enumerate(method.body):
        if not isinstance(statement, ast.If):
            continue
        if not (_contains_name(statement.test, "reuse_calculation_run") and
                _contains_name(statement.test, "existing_das_result")):
            continue
        if not _has_assignment_to(statement.body, "das_result"):
            continue
        if not any(
            isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "das_result" for target in node.targets)
            and isinstance(node.value, ast.Name)
            and node.value.id == "existing_das_result"
            for item in statement.body
            for node in ast.walk(item)
        ):
            continue
        return index, statement
    raise AssertionError(
        "Could not find the DAS lifecycle-reuse branch that assigns the persisted existing_das_result."
    )


class DasReusePhaseTimingRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not MATERIALIZER_PATH.is_file():
            raise AssertionError(f"Materializer source not found: {MATERIALIZER_PATH}")
        cls.source = MATERIALIZER_PATH.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source, filename=str(MATERIALIZER_PATH))
        service_class = next(
            node for node in cls.tree.body
            if isinstance(node, ast.ClassDef) and node.name == "ClaimMaterializationService"
        )
        cls.materialize = next(
            node for node in service_class.body
            if isinstance(node, ast.FunctionDef) and node.name == "materialize"
        )

    def test_das_elapsed_is_initialized_before_reuse_branch(self) -> None:
        branch_index, reuse_branch = _find_das_reuse_branch(self.materialize)
        prior_statements = self.materialize.body[:branch_index]
        initializers = [
            statement for statement in prior_statements
            if _assigned_name(statement, "das_elapsed")
        ]
        self.assertTrue(
            initializers,
            "das_elapsed must be initialized before the optional DAS-reuse branch; "
            "the reuse path does not execute the DAS compute branch.",
        )
        initializer = initializers[-1]
        self.assertIsInstance(initializer, ast.Assign)
        self.assertEqual(ast.literal_eval(initializer.value), 0.0)
        self.assertFalse(
            _has_assignment_to(reuse_branch.body, "das_elapsed"),
            "The reuse path should retain zero DAS recomputation time.",
        )

    def test_fresh_das_computation_overwrites_default_with_measured_time(self) -> None:
        _, reuse_branch = _find_das_reuse_branch(self.materialize)
        measured_assignments = [
            node
            for item in reuse_branch.orelse
            for node in ast.walk(item)
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "das_elapsed" for target in node.targets)
        ]
        self.assertTrue(
            measured_assignments,
            "The non-reuse branch must still record the actual DAS compute duration.",
        )
        self.assertTrue(
            any(
                isinstance(node.value, ast.BinOp)
                and isinstance(node.value.op, ast.Sub)
                and isinstance(node.value.left, ast.Call)
                and isinstance(node.value.left.func, ast.Name)
                and node.value.left.func.id == "perf_counter"
                for node in measured_assignments
            ),
            "Fresh DAS timing must remain measured with perf_counter().",
        )


if __name__ == "__main__":
    unittest.main()
