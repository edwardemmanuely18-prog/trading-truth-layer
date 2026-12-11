from __future__ import annotations

import ast
import unittest
from pathlib import Path


ROUTE_PATH = Path(__file__).resolve().parents[3] / "api" / "routes" / "institutional_evidence_connectivity.py"


class IECLifecycleRouteContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = ROUTE_PATH.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)
        cls.functions = {
            node.name: node
            for node in ast.walk(cls.tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

    def test_profile_retirement_route_is_operator_guarded_and_database_backed(self):
        node = self.functions["retire_institutional_profile"]
        calls = [n for n in ast.walk(node) if isinstance(n, ast.Call)]
        called = {n.func.attr for n in calls if isinstance(n.func, ast.Attribute)}
        self.assertIn("retire_profile", called)
        self.assertNotIn("_record_event", called)
        decorator_text = " ".join(ast.dump(x) for x in node.decorator_list)
        self.assertIn("_require_workspace_operator", decorator_text)
        self.assertIn("_IEC_MANAGE", decorator_text)

    def test_system_decommission_route_is_operator_guarded_and_database_backed(self):
        node = self.functions["decommission_institutional_system"]
        calls = [n for n in ast.walk(node) if isinstance(n, ast.Call)]
        called = {n.func.attr for n in calls if isinstance(n.func, ast.Attribute)}
        self.assertIn("decommission", called)
        self.assertNotIn("_record_event", called)
        decorator_text = " ".join(ast.dump(x) for x in node.decorator_list)
        self.assertIn("_require_workspace_operator", decorator_text)
        self.assertIn("_IEC_MANAGE", decorator_text)

    def test_lifecycle_routes_keep_workspace_rls_wrapper(self):
        for name in ("retire_institutional_profile", "decommission_institutional_system"):
            node = self.functions[name]
            decorators = [d.id for d in node.decorator_list if isinstance(d, ast.Name)]
            self.assertIn("with_workspace_rls_context", decorators)

    def test_general_acquisition_fails_closed_for_non_active_profile_or_system(self):
        path = ROUTE_PATH.parents[2] / "services" / "institutional_evidence_connectivity" / "general_acquisition_use_case.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_require_runtime_scope")
        source = ast.get_source_segment(path.read_text(encoding="utf-8"), node)
        self.assertIn("getattr(profile, \"lifecycle_status\", \"ACTIVE\")", source)
        self.assertIn("getattr(row, \"lifecycle_status\", \"ACTIVE\")", source)
        self.assertIn("source acquisition is disabled", source)

    def test_staging_claim_acquisition_fails_closed_for_non_active_profile_or_system(self):
        path = ROUTE_PATH.parents[2] / "api" / "routes" / "iec_claim_acquisition.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "acquire_staging_claim_evidence")
        source = ast.get_source_segment(path.read_text(encoding="utf-8"), node)
        self.assertIn("getattr(row, \"lifecycle_status\", \"ACTIVE\")", source)
        self.assertIn("getattr(profile, \"lifecycle_status\", \"ACTIVE\")", source)
        self.assertIn("claim acquisition is disabled", source)


if __name__ == "__main__":
    unittest.main()
