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


class ClaimMaterializationMemoryBoundsRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.materializer_source = MATERIALIZER_PATH.read_text(encoding="utf-8")
        cls.materializer_tree = ast.parse(
            cls.materializer_source,
            filename=str(MATERIALIZER_PATH),
        )
        service_class = next(
            node for node in cls.materializer_tree.body
            if isinstance(node, ast.ClassDef)
            and node.name == "ClaimMaterializationService"
        )
        cls.materialize = next(
            node for node in service_class.body
            if isinstance(node, ast.FunctionDef)
            and node.name == "materialize"
        )
        cls.route_path = (
            BACKEND_ROOT
            / "app"
            / "api"
            / "routes"
            / "claim_operations_v2.py"
        )
        cls.route_source = cls.route_path.read_text(encoding="utf-8")
        cls.route_tree = ast.parse(cls.route_source, filename=str(cls.route_path))

    def test_async_materialization_executor_is_serialized_for_memory_bound_service(self) -> None:
        executor_assignment = next(
            node for node in ast.walk(self.route_tree)
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name)
                and target.id == "_MATERIALIZATION_EXECUTOR"
                for target in node.targets
            )
        )
        self.assertIsInstance(executor_assignment.value, ast.Call)
        self.assertTrue(
            isinstance(executor_assignment.value.func, ast.Name)
            and executor_assignment.value.func.id == "ThreadPoolExecutor"
        )
        max_workers = next(
            keyword.value for keyword in executor_assignment.value.keywords
            if keyword.arg == "max_workers"
        )
        self.assertEqual(
            ast.literal_eval(max_workers),
            1,
            "Claim materialization must be serialized on the 512 MiB Render instance.",
        )

    def test_shared_downstream_registry_projection_is_built_after_tvs(self) -> None:
        tvs_index = next(
            index for index, statement in enumerate(self.materialize.body)
            if isinstance(statement, ast.Assign)
            and isinstance(statement.value, ast.Call)
            and isinstance(statement.value.func, ast.Attribute)
            and statement.value.func.attr == "_run_tvs"
        )
        projection_index = next(
            index for index, statement in enumerate(self.materialize.body)
            if _assigned_name(statement, "registry_for_verification")
        )
        self.assertGreater(
            projection_index,
            tvs_index,
            "The duplicate downstream evidence projection must not be retained "
            "during CNS/TPS/DAS/Reasoning/TVS execution.",
        )

    def test_tvs_working_projections_are_released_before_downstream_projection(self) -> None:
        projection_index = next(
            index for index, statement in enumerate(self.materialize.body)
            if _assigned_name(statement, "registry_for_verification")
        )
        deleted_names = {
            target.id
            for statement in self.materialize.body[:projection_index]
            if isinstance(statement, ast.Delete)
            for target in statement.targets
            if isinstance(target, ast.Name)
        }
        self.assertIn("tvs_registry_context", deleted_names)
        self.assertIn("normalized_registry_context", deleted_names)
        self.assertTrue(
            "gc.collect()" in self.materializer_source,
            "Materialization must reclaim completed phase working sets before "
            "building downstream claim and PTL projections.",
        )

    def test_trust_intelligence_retains_canonical_pillar_metadata_after_registry_release(self) -> None:
        required_keys = (
            "cross_pillar_dependency_states",
            "cross_pillar_dependency_summary",
            "cross_pillar_claim_inputs",
            "verification_results",
            "cross_pillar_analytics",
        )
        for key in required_keys:
            self.assertIn(f'"{key}"', self.materializer_source)
        self.assertIn(
            "trust_intelligence_registry_context.get(\"metadata\")",
            self.materializer_source,
        )
        self.assertIn(
            "registry_context=trust_intelligence_registry_context",
            self.materializer_source,
        )

    def test_integrity_monitor_summary_is_captured_before_registry_release(self) -> None:
        capture_index = self.materializer_source.index(
            'integrity_scan_summary = {',
            self.materializer_source.index('message="Verification complete"'),
        )
        release_index = self.materializer_source.index(
            "del normalized_registry_context",
            capture_index,
        )
        self.assertLess(capture_index, release_index)
        self.assertIn('"investigation_boundary"', self.materializer_source[capture_index:release_index])

    def test_async_queue_does_not_capture_claim_or_scope_objects(self) -> None:
        worker = next(
            node for node in ast.walk(self.route_tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == "_run_materialization_operation"
        )
        executor_submit = next(
            node for node in ast.walk(self.route_tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "submit"
            and any(
                isinstance(arg, ast.Name)
                and arg.id == "_run_materialization_operation"
                for arg in node.args
            )
        )
        submitted_keywords = {keyword.arg for keyword in executor_submit.keywords}
        self.assertNotIn("claim", submitted_keywords)
        self.assertNotIn("scope", submitted_keywords)
        self.assertIn("claim_id", submitted_keywords)
        self.assertIn("version_number", submitted_keywords)
        worker_arguments = {
            arg.arg for arg in worker.args.args
        }
        self.assertNotIn("claim", worker_arguments)
        self.assertNotIn("scope", worker_arguments)

    def test_worker_reloads_claim_after_workspace_rls_and_validates_hash(self) -> None:
        worker = next(
            node for node in ast.walk(self.route_tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == "_run_materialization_operation"
        )
        calls = []
        for node in ast.walk(worker):
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name):
                calls.append((node.func.id, node.lineno))
            elif isinstance(node.func, ast.Attribute):
                calls.append((node.func.attr, node.lineno))
        rls_line = next(
            line for name, line in calls if name == "verified_workspace_rls_scope"
        )
        load_line = next(
            line for name, line in calls if name == "load_claim_state"
        )
        hash_line = next(
            line for name, line in calls if name == "_claim_source_hash"
        )
        materialize_line = next(
            line for name, line in calls if name == "materialize"
        )
        self.assertLess(rls_line, load_line)
        self.assertLess(load_line, hash_line)
        self.assertLess(hash_line, materialize_line)


if __name__ == "__main__":
    unittest.main()
