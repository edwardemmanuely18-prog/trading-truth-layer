from __future__ import annotations

import ast
import unittest
from pathlib import Path


class ProviderConnectionsRouteSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # backend/app/services/institutional_evidence_connectivity/tests -> backend/app/api/routes
        app_dir = Path(__file__).resolve().parents[3]
        cls.route_path = app_dir / "api" / "routes" / "provider_connections.py"
        cls.source = cls.route_path.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_router_applies_authenticated_membership_dependency(self):
        router_assignment = next(
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "router" for target in node.targets)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "APIRouter"
        )
        dependencies = next(
            kw.value for kw in router_assignment.value.keywords if kw.arg == "dependencies"
        )
        serialized = ast.dump(dependencies)
        self.assertIn("_require_workspace_member", serialized)
        self.assertIn("Depends", serialized)

    def test_every_post_endpoint_applies_operator_guard(self):
        post_calls = [
            decorator
            for node in ast.walk(self.tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            for decorator in node.decorator_list
            if isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and isinstance(decorator.func.value, ast.Name)
            and decorator.func.value.id == "router"
            and decorator.func.attr == "post"
        ]
        self.assertGreaterEqual(
            len(post_calls), 8,
            "expected at least the established POST endpoint inventory",
        )
        for call in post_calls:
            dependencies = next(
                (kw.value for kw in call.keywords if kw.arg == "dependencies"),
                None,
            )
            self.assertIsNotNone(
                dependencies,
                "every POST endpoint must declare an operator dependency",
            )
            self.assertIn("_require_workspace_operator", ast.dump(dependencies))

    def test_workspace_aware_service_methods_receive_workspace_id(self):
        engines_fn = next(
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.FunctionDef) and node.name == "engines"
        )
        activity_fn = next(
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.FunctionDef) and node.name == "activity"
        )
        for function, method in ((engines_fn, "engines"), (activity_fn, "activity")):
            calls = [node for node in ast.walk(function) if isinstance(node, ast.Call)
                     and isinstance(node.func, ast.Attribute) and node.func.attr == method]
            self.assertTrue(calls, f"expected service.{method}(workspace_id) call")
            self.assertTrue(any(call.args and isinstance(call.args[0], ast.Name)
                                and call.args[0].id == "workspace_id" for call in calls))


if __name__ == "__main__":
    unittest.main()
