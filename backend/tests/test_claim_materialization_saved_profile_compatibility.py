from __future__ import annotations

import ast
import inspect
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.services.claim_operations_v2.models import ClaimScope, ClaimType


def _load_profile_forwarder():
    """Load the real helper AST without importing unrelated materialization services.

    The full orchestrator imports analytics/verification services that are outside
    the partial source-review bundle. Extracting only this method lets the test
    exercise the exact production helper and its resolver keyword behavior.
    """
    backend_root = Path(__file__).resolve().parents[1]
    source_path = (
        backend_root
        / "app"
        / "services"
        / "claim_operations_v2"
        / "claim_materialization.py"
    )
    module = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    owner = next(
        node for node in module.body
        if isinstance(node, ast.ClassDef) and node.name == "ClaimMaterializationService"
    )
    method = next(
        node for node in owner.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_resolve_evidence_eligibility_for_claim"
    )
    method_module = ast.Module(body=[method], type_ignores=[])
    namespace: dict[str, Any] = {
        "Any": Any,
        "ClaimType": ClaimType,
        "ClaimScope": ClaimScope,
        "inspect": inspect,
    }
    exec(compile(method_module, str(source_path), "exec"), namespace)
    return namespace[method.name]


def test_materialization_forwards_saved_requirement_profile_to_shared_resolver():
    helper = _load_profile_forwarder()
    profile = object()
    marker = object()

    class Resolver:
        def resolve(
            self,
            *,
            claim_type,
            scope,
            registry_context,
            requirement_profile=None,
        ):
            assert claim_type is ClaimType.INFRASTRUCTURE
            assert scope.period_start == "2026-10-01"
            assert registry_context == {"evidence": {}}
            assert requirement_profile is profile
            return marker

    service = SimpleNamespace(eligibility_resolver=Resolver())
    claim = SimpleNamespace(
        specification=SimpleNamespace(evidence_requirements=profile)
    )
    result = helper(
        service,
        claim=claim,
        claim_type=ClaimType.INFRASTRUCTURE,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={"evidence": {}},
    )

    assert result is marker


def test_materialization_keeps_compatibility_with_legacy_resolver_hooks():
    helper = _load_profile_forwarder()
    marker = object()

    class LegacyResolver:
        def resolve(self, *, claim_type, scope, registry_context):
            return marker

    service = SimpleNamespace(eligibility_resolver=LegacyResolver())
    claim = SimpleNamespace(
        specification=SimpleNamespace(evidence_requirements=object())
    )
    result = helper(
        service,
        claim=claim,
        claim_type=ClaimType.FINANCIAL,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={"evidence": {}},
    )

    assert result is marker
