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


def _target_names(statement: ast.stmt) -> set[str]:
    targets = []
    if isinstance(statement, ast.Assign):
        targets.extend(statement.targets)
    elif isinstance(statement, ast.AnnAssign):
        targets.append(statement.target)
    names: set[str] = set()
    for target in targets:
        for node in ast.walk(target):
            if isinstance(node, ast.Name):
                names.add(node.id)
    return names


def _assigns_none(statement: ast.stmt, name: str) -> bool:
    if isinstance(statement, ast.Assign):
        value = statement.value
    elif isinstance(statement, ast.AnnAssign):
        value = statement.value
    else:
        return False
    return name in _target_names(statement) and isinstance(value, ast.Constant) and value.value is None


def _is_downstream_materialize_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "materialize"
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == "downstream_service"
    )


class ClaimMaterializationMemoryReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not MATERIALIZER_PATH.is_file():
            raise AssertionError(f"Materializer source not found: {MATERIALIZER_PATH}")
        source = MATERIALIZER_PATH.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(MATERIALIZER_PATH))
        service_class = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "ClaimMaterializationService"
        )
        cls.materialize = next(
            node for node in service_class.body
            if isinstance(node, ast.FunctionDef) and node.name == "materialize"
        )

    def _downstream_line(self) -> int:
        calls = [
            node for node in ast.walk(self.materialize)
            if _is_downstream_materialize_call(node)
        ]
        self.assertTrue(calls, "Expected the downstream CIL materialization call.")
        return min(node.lineno for node in calls)

    def test_full_registry_projections_and_local_aliases_are_released_before_cil(self) -> None:
        downstream_line = self._downstream_line()
        required_releases = {
            "raw_evidence",
            "evidence",
            "raw_registry_evidence",
            "source_evidence",
            "integrity_evidence",
            "das_evidence",
            "registry_for_engines",
            "registry_for_das",
            "registry_for_verification",
            "tvs_registry_context",
            "canonical_evidence_context",
            "normalized_registry_context",
            "normalized_projection",
            "normalized_calculation_context",
        }
        release_lines: dict[str, int] = {}
        for node in ast.walk(self.materialize):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                for name in required_releases:
                    if _assigns_none(node, name) and node.lineno < downstream_line:
                        release_lines[name] = min(release_lines.get(name, node.lineno), node.lineno)

        missing = sorted(required_releases - set(release_lines))
        self.assertFalse(
            missing,
            "Large Registry projections and local aliases must be released before "
            f"Claim Intelligence starts; missing releases: {missing}",
        )

        gc_calls = [
            node for node in ast.walk(self.materialize)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "collect"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "gc"
        ]
        self.assertTrue(
            any(node.lineno < downstream_line for node in gc_calls),
            "Run garbage collection after releasing the Registry projections and before CIL.",
        )

    def test_original_registry_context_is_retained_only_for_trust_intelligence(self) -> None:
        downstream_line = self._downstream_line()
        guarded_release = False
        for node in ast.walk(self.materialize):
            if not isinstance(node, ast.If) or node.lineno >= downstream_line:
                continue
            test = ast.dump(node.test)
            if "resolved_claim_type" not in test or "TRUST_INTELLIGENCE" not in test:
                continue
            if any(_assigns_none(child, "registry_context") for child in ast.walk(node)):
                guarded_release = True
                break
        self.assertTrue(
            guarded_release,
            "The full source Registry context must be released for ordinary claims "
            "but retained for the Trust Intelligence cross-pillar projection.",
        )

    def test_optional_evidence_detail_release_is_guarded_for_background_runs(self) -> None:
        source = MATERIALIZER_PATH.read_text(encoding="utf-8")
        self.assertIn("retain_evidence_details: bool = True", source)
        self.assertIn("if not retain_evidence_details:", source)
        self.assertIn("eligibility = eligibility.without_detail_payloads()", source)
        self.assertIn("released_eligibility_detail_payloads", source)

    def test_integrity_monitor_summary_is_captured_before_cns_context_release(self) -> None:
        assignments = [
            node for node in ast.walk(self.materialize)
            if isinstance(node, (ast.Assign, ast.AnnAssign))
        ]
        summary_lines = [
            node.lineno for node in assignments
            if "integrity_scan_summary" in _target_names(node)
        ]
        release_lines = [
            node.lineno for node in assignments
            if _assigns_none(node, "normalized_registry_context")
        ]
        self.assertTrue(summary_lines, "Integrity scan summary must remain materialized.")
        self.assertTrue(release_lines, "CNS Registry projection must be released.")
        self.assertLess(
            min(summary_lines),
            min(release_lines),
            "Integrity scan data must be summarized before the normalized Registry projection is released.",
        )

    def test_background_enrichment_is_in_place_and_caches_shared_registry_rows(self) -> None:
        source = MATERIALIZER_PATH.read_text(encoding="utf-8")
        self.assertIn("in_place: bool = False", source)
        self.assertIn("in_place=not retain_evidence_details", source)
        self.assertIn("enriched_items: dict[int, Any] = {}", source)
        self.assertIn("item_identity in enriched_items", source)

    def test_non_due_diligence_eligibility_uses_lazy_record_iteration(self) -> None:
        path = (
            BACKEND_ROOT
            / "app"
            / "services"
            / "claim_operations_v2"
            / "evidence_eligibility.py"
        )
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        resolver = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "ClaimEvidenceEligibilityResolver"
        )
        resolve_method = next(
            node for node in resolver.body
            if isinstance(node, ast.FunctionDef) and node.name == "resolve"
        )
        method_source = ast.get_source_segment(source, resolve_method) or ""
        self.assertIn("if claim_type is ClaimType.DUE_DILIGENCE:", method_source)
        self.assertIn("for obj in objects", method_source)
        self.assertIn("evidence_items.sort(key=lambda item: item[2])", method_source)
        self.assertIn("[UCS DEBUG][ELIGIBILITY][MEMORY_CHECKPOINT]", method_source)

    def test_registry_flat_and_grouped_views_share_serialized_rows(self) -> None:
        path = (
            BACKEND_ROOT
            / "app"
            / "services"
            / "evidence_registry_v2_service.py"
        )
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        projection = next(
            node for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "_project_claim_registry_records"
        )
        projection_source = ast.get_source_segment(source, projection) or ""
        self.assertIn("projected_record = serialized_record", projection_source)
        self.assertNotIn("projected_record = dict(serialized_record)", projection_source)

    def test_normalized_registry_does_not_create_collection_tuple_copies(self) -> None:
        path = (
            BACKEND_ROOT
            / "app"
            / "services"
            / "claim_operations_v2"
            / "evidence_eligibility.py"
        )
        source = path.read_text(encoding="utf-8")
        self.assertNotIn("bucket.extend(tuple(values or ()))", source)
        self.assertNotIn("key: tuple(values) for key, values in normalized_evidence.items()", source)

    def test_background_eligibility_releases_unmapped_payload_references_only_when_enabled(self) -> None:
        materializer = MATERIALIZER_PATH.read_text(encoding="utf-8")
        eligibility_path = (
            BACKEND_ROOT
            / "app"
            / "services"
            / "claim_operations_v2"
            / "evidence_eligibility.py"
        )
        resolver = eligibility_path.read_text(encoding="utf-8")
        self.assertIn("release_unmapped_evidence: bool = False", materializer)
        self.assertIn("release_unmapped_evidence=release_unmapped_evidence", materializer)
        self.assertIn("objects[index] = None", resolver)
        self.assertIn("registry_context[\"evidence\"] = evidence_map", resolver)
        self.assertIn("claim_evidence.setdefault(semantic_key, []).append(obj)", resolver)
        self.assertIn("eligible.setdefault(semantic_key, []).append(obj)", resolver)
        self.assertIn("excluded.setdefault(semantic_key, []).append(obj)", resolver)
        self.assertIn("ClaimType.COMPLIANCE", materializer)
        self.assertIn("ClaimType.INTEGRITY", materializer)


if __name__ == "__main__":
    unittest.main()
