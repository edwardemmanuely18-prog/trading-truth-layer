from __future__ import annotations

import ast
from pathlib import Path
import unittest

from app.services.claim_operations_v2.evidence_eligibility import (
    EvidenceEligibilityRecord,
    ClaimEvidenceEligibilityResolver,
)
from app.services.claim_operations_v2.claim_materialization import (
    ClaimMaterializationService,
)
from app.services import evidence_registry_v2_service as evidence_registry_service
from unittest.mock import patch
from app.services.claim_operations_v2.models import (
    ClaimScope,
    ClaimType,
    EvidenceOrigin,
    EvidenceRequirement,
    EvidenceRequirementLevel,
    EvidenceRole,
)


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

    def test_background_flat_registry_view_is_released_immediately_after_enrichment(self) -> None:
        source = MATERIALIZER_PATH.read_text(encoding="utf-8")
        enrichment_line = source.index(
            "registry_context = self._enrich_registry_context_with_canonical_account_identity("
        )
        release_line = source.index('registry_context["records"] = ()', enrichment_line)
        cross_pillar_line = source.index(
            "if resolved_claim_type is ClaimType.DUE_DILIGENCE:",
            enrichment_line,
        )
        eligibility_line = source.index(
            "self._resolve_evidence_eligibility_for_claim(",
            cross_pillar_line,
        )

        self.assertLess(enrichment_line, release_line)
        self.assertLess(release_line, cross_pillar_line)
        self.assertLess(release_line, eligibility_line)
        self.assertIn("release_unmapped_evidence = (", source)
        self.assertIn("not retain_evidence_details", source)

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

    def test_background_eligibility_drops_unmapped_record_wrappers_but_preserves_all_aggregates(self) -> None:
        requirement = EvidenceRequirement(
            evidence_type="ACCOUNT",
            level=EvidenceRequirementLevel.SUPPORTING,
            role=EvidenceRole.SUPPORTING,
            origin=EvidenceOrigin.REGISTRY_DERIVED,
        )

        class RetentionTestResolver(ClaimEvidenceEligibilityResolver):
            def _requirements_for_claim_scope(self, **kwargs):
                return (requirement,), (), "test-profile"

            def _match_requirements(self, obj, requirements, **kwargs):
                return tuple(requirements) if obj.get("mapped") else ()

            def _evaluate_object(self, *, obj, collection_key, matches, **kwargs):
                matched = tuple(self._requirement_key(item) for item in matches)
                return EvidenceEligibilityRecord(
                    evidence_id=str(obj["evidence_id"]),
                    eligible=bool(matches),
                    matched_requirements=matched,
                    excluded_reasons=() if matches else ("CLAIM_TYPE_EVIDENCE_MAPPING_MISMATCH",),
                    evidence_type=str(obj["evidence_type"]),
                    origin="REGISTRY_DERIVED",
                    source_engine="TEST_REGISTRY",
                    requirement_levels=("SUPPORTING",) if matches else (),
                    roles=("SUPPORTING",) if matches else (),
                    metadata={
                        "semantic_types": ("ACCOUNT",),
                        "detail_summary": {},
                        "limitations": () if matches else ("CLAIM_TYPE_EVIDENCE_MAPPING_MISMATCH",),
                        "conflict_state": "NONE",
                        "source_metric_scope_eligible": (
                            obj.get("source_metric_scope_eligible") is True
                        ),
                    },
                )

            @classmethod
            def _semantic_collection_key(cls, *, collection_key, evidence_type, obj=None):
                return str(evidence_type or collection_key).lower()

            @classmethod
            def _semantic_types(cls, obj):
                return ("ACCOUNT",)

        mapped = [
            {"evidence_id": f"mapped-{index}", "evidence_type": "ACCOUNT", "mapped": True}
            for index in range(4)
        ]
        unmapped = [
            {"evidence_id": f"unmapped-{index}", "evidence_type": "UNMAPPED", "mapped": False}
            for index in range(1200)
        ]
        optional_metric = {
            "evidence_id": "source-metric-support",
            "evidence_type": "SOURCE_METRIC",
            "mapped": False,
            "source_metric_scope_eligible": True,
        }
        context = {
            "evidence": {
                "account": mapped,
                "unmapped": unmapped,
                "source_metric": [optional_metric],
            },
            "metadata": {"registry_snapshot_id": "registry:test"},
        }
        resolver = RetentionTestResolver()

        full = resolver.resolve(
            claim_type=ClaimType.INFRASTRUCTURE,
            scope=ClaimScope(),
            registry_context=context,
            retain_detail_payloads=False,
            retain_record_details=True,
        )
        compact = resolver.resolve(
            claim_type=ClaimType.INFRASTRUCTURE,
            scope=ClaimScope(),
            registry_context=context,
            retain_detail_payloads=False,
            retain_record_details=False,
        )

        self.assertEqual(full.counts, compact.counts)
        self.assertEqual(
            full.metadata["requirement_status"],
            compact.metadata["requirement_status"],
        )
        self.assertEqual(
            full.metadata["record_match_counts"],
            compact.metadata["record_match_counts"],
        )
        self.assertEqual(
            full.metadata["source_native_mapping_decisions"],
            compact.metadata["source_native_mapping_decisions"],
        )
        self.assertEqual(
            full.metadata["temporal_scope_diagnostics"],
            compact.metadata["temporal_scope_diagnostics"],
        )
        self.assertEqual(full.eligible_evidence, compact.eligible_evidence)
        self.assertEqual(full.excluded_evidence, compact.excluded_evidence)
        self.assertEqual(full.claim_evidence, compact.claim_evidence)
        self.assertEqual(len(full.records), 1205)
        self.assertEqual(len(compact.records), 5)
        self.assertEqual(
            [record.evidence_id for record in compact.records if record.evidence_type == "SOURCE_METRIC"],
            ["source-metric-support"],
        )
        self.assertEqual(
            compact.metadata["record_detail_retention"],
            "MAPPED_AND_OPTIONAL_SUPPORT",
        )
        self.assertEqual(
            compact.metadata["retained_record_count"],
            5,
        )

    def test_registry_query_does_not_treat_claim_period_as_registered_at(self) -> None:
        captured = {}

        def fake_stream(workspace_id, **kwargs):
            captured["workspace_id"] = workspace_id
            captured.update(kwargs)
            return iter(())

        claim_scope = {
            "period_start": "2026-10-01",
            "period_end": "2026-10-31",
            "source_ids": ("source-1",),
        }
        with patch.object(
            evidence_registry_service,
            "_iter_claim_workspace_records",
            side_effect=fake_stream,
        ):
            context = evidence_registry_service.get_v2_claim_registry_context(
                1,
                claim_id=51,
                claim_type=ClaimType.INFRASTRUCTURE,
                scope=claim_scope,
                required_evidence_types=("TERMINAL", "SOURCE_METRIC"),
            )

        self.assertEqual(captured["workspace_id"], 1)
        self.assertEqual(
            captured["required_evidence_types"],
            ["SOURCE_METRIC", "TERMINAL"],
        )
        self.assertIsNone(captured["registered_at_start"])
        self.assertIsNone(captured["registered_at_end"])
        self.assertEqual(
            context["metadata"]["query_mode"],
            "CLAIM_SCOPED_EVIDENCE_TYPES",
        )
        self.assertEqual(
            context["metadata"]["temporal_scope_enforcement"],
            "DOWNSTREAM_EVIDENCE_EVENT_TIME",
        )
        self.assertIs(
            context["metadata"]["registered_at_used_as_event_time"],
            False,
        )

    def test_registry_query_uses_saved_claim_requirement_profile_without_record_cap(self) -> None:
        def requirement(evidence_type: str, origin: EvidenceOrigin = EvidenceOrigin.ACQUISITION):
            return EvidenceRequirement(
                evidence_type=evidence_type,
                level=EvidenceRequirementLevel.SUPPORTING,
                role=EvidenceRole.SUPPORTING,
                origin=origin,
            )

        saved_requirements = (
            requirement("gateway"),
            requirement("terminal"),
            requirement("market_data"),
            requirement("system_asset"),
            requirement("incident_record"),
            requirement("recovery_test"),
            requirement("source_metric"),
            requirement("financial_claim", EvidenceOrigin.CROSS_PILLAR),
        )
        semantic_types, raw_types = (
            ClaimMaterializationService._registry_query_evidence_types(
                ClaimType.INFRASTRUCTURE,
                saved_requirements,
            )
        )

        self.assertEqual(
            set(semantic_types),
            {
                "GATEWAY",
                "TERMINAL",
                "MARKET_DATA",
                "SYSTEM_ASSET",
                "INCIDENT_RECORD",
                "RECOVERY_TEST",
                "SOURCE_METRIC",
            },
        )
        self.assertEqual(
            set(raw_types),
            {
                "GATEWAY",
                "TERMINAL",
                "MARKET_DATA",
                "INSTITUTIONAL_SOURCE_RECORD",
                "SOURCE_METRIC",
            },
        )
        self.assertNotIn("FINANCIAL_CLAIM", semantic_types)

        # The compatibility path remains the static canonical matrix when no
        # saved contract is supplied. No maximum-record threshold is applied.
        _static_semantic, static_raw = (
            ClaimMaterializationService._registry_query_evidence_types(
                ClaimType.INFRASTRUCTURE
            )
        )
        self.assertIn("TERMINAL", static_raw)

    def test_materializer_fetch_and_eligibility_share_the_same_requirement_profile(self) -> None:
        source = MATERIALIZER_PATH.read_text(encoding="utf-8")
        self.assertIn("requirement_profile = self._requirement_profile_for_claim(claim)", source)
        self.assertIn("registry_requirements=registry_requirements", source)
        self.assertIn("requirement_profile=requirement_profile", source)
        self.assertIn("self._registry_requirements_for_claim(", source)
        self.assertIn("self._registry_query_evidence_types(", source)

    def test_registry_flat_and_grouped_views_share_nested_payloads_not_top_level_rows(self) -> None:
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
        # Separate top-level dictionaries preserve independent annotation
        # semantics, while dict() shallow-copying retains references to the
        # large nested canonical/provenance payloads.
        self.assertIn("projected_record = dict(serialized_record)", projection_source)
        self.assertIn('"canonical_payload": canonical_payload', source)
        self.assertIn('"provenance_payload": provenance_payload', source)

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


    def test_compact_eligibility_keeps_identical_detail_counts_without_detail_rows(self) -> None:
        requirement = EvidenceRequirement(
            evidence_type="trade",
            level=EvidenceRequirementLevel.REQUIRED,
            role=EvidenceRole.PRIMARY,
            origin=EvidenceOrigin.ACQUISITION,
        )
        evidence = {
            "evidence_type": "TRADE",
            "canonical_evidence_id": "trade-detail-1",
            "trade_id": "trade-detail-1",
            "symbol": "EURUSD",
            "entry_price": 1.1,
            "exit_price": 1.2,
        }
        full_rows, full_summary = ClaimEvidenceEligibilityResolver._map_evidence_details(
            obj=evidence,
            claim_type=ClaimType.TRADING,
            evidence_type="TRADE",
            matches=(requirement,),
            custom_surface=None,
            retain_detail_payloads=True,
        )
        compact_rows, compact_summary = ClaimEvidenceEligibilityResolver._map_evidence_details(
            obj=evidence,
            claim_type=ClaimType.TRADING,
            evidence_type="TRADE",
            matches=(requirement,),
            custom_surface=None,
            retain_detail_payloads=False,
        )

        self.assertTrue(full_rows)
        self.assertEqual(compact_rows, ())
        self.assertEqual(compact_summary, full_summary)
        self.assertGreater(compact_summary["field_total"], 0)
        self.assertEqual(
            bool(compact_summary["contract_field_count"]),
            True,
        )

    def test_background_eligibility_releases_only_unmapped_raw_registry_items(self) -> None:
        requirement = EvidenceRequirement(
            evidence_type="trade",
            level=EvidenceRequirementLevel.REQUIRED,
            role=EvidenceRole.PRIMARY,
            origin=EvidenceOrigin.ACQUISITION,
            source_engines=("DESKTOP_TRADING_ENGINE",),
        )
        resolver = ClaimEvidenceEligibilityResolver(
            evidence_matrix={ClaimType.TRADING: (requirement,)},
        )
        matched = {
            "canonical_evidence_id": "trade-retained-1",
            "evidence_id": "trade-retained-1",
            "evidence_type": "TRADE",
            "origin": "ACQUISITION",
            "source_engine": "DESKTOP_TRADING_ENGINE",
            "workspace_id": 1,
            "trade_id": "trade-retained-1",
            "timestamp": "2026-10-12T10:00:00Z",
            "symbol": "EURUSD",
        }
        unmapped = {
            "canonical_evidence_id": "document-unmapped-1",
            "evidence_id": "document-unmapped-1",
            "evidence_type": "DOCUMENT",
            "origin": "REGISTRY_DERIVED",
            "workspace_id": 1,
        }
        registry_context = {
            "evidence": {"trade": [matched, unmapped]},
            "metadata": {},
        }

        result = resolver.resolve(
            claim_type=ClaimType.TRADING,
            scope=ClaimScope(),
            registry_context=registry_context,
            release_unmapped_evidence=True,
            retain_detail_payloads=False,
        )

        normalized_trade_bucket = registry_context["evidence"]["trades"]
        self.assertIs(normalized_trade_bucket[0], matched)
        self.assertIsNone(normalized_trade_bucket[1])
        self.assertEqual(result.counts["registered"], 2)
        self.assertEqual(result.counts["mapped"], 1)
        self.assertEqual(result.counts["eligible"], 1)
        self.assertIn(matched, result.claim_evidence["trades"])
        self.assertIn(matched, result.eligible_evidence["trades"])
        self.assertEqual(len(result.records), 2)
        self.assertEqual(result.records[0].metadata["detail_fields"], ())


    def test_heap_trim_runs_after_registry_cleanup_and_records_memory_boundaries(self) -> None:
        source = MATERIALIZER_PATH.read_text(encoding="utf-8")
        self.assertIn("from .memory_telemetry import process_memory_snapshot, trim_process_heap", source)
        self.assertIn("heap_trim_result = trim_process_heap()", source)
        self.assertIn("memory_after_heap_trim = process_memory_snapshot()", source)
        self.assertIn('"[UCS DEBUG][MATERIALIZE][SNAPSHOT_HEAP_RELEASE]"', source)
        self.assertIn('"heap_trim_result": snapshot_heap_trim_result', source)
        self.assertIn('"memory_after_heap_trim": memory_after_snapshot_heap_trim', source)

        collected = source.index("collected_objects = gc.collect()")
        trimmed = source.index("heap_trim_result = trim_process_heap()", collected)
        downstream = source.index('"phase": "downstream"', trimmed)
        self.assertLess(collected, trimmed)
        self.assertLess(trimmed, downstream)

    def test_background_persistence_releases_snapshot_cache_and_trims_heap(self) -> None:
        source = MATERIALIZER_PATH.read_text(encoding="utf-8")
        save = source.index("save_snapshot = self.claim_service.save_snapshot")
        save_result = source.index("bundle = save_snapshot(**save_snapshot_kwargs)", save)
        self.assertLess(save, save_result)
        background_release = source.index(
            "if not retain_evidence_details:",
            save,
        )
        cache_invalidation = source.index(
            "self.claim_service.snapshot_cache.invalidate(",
            background_release,
        )
        bundle_release = source.index("bundle = None", cache_invalidation)
        collected = source.index(
            "collected_post_persistence_objects = gc.collect()",
            bundle_release,
        )
        trimmed = source.index(
            "post_persistence_heap_trim_result = trim_process_heap()",
            collected,
        )
        post_trim_memory = source.index(
            "memory_after_post_persistence_trim = process_memory_snapshot()",
            trimmed,
        )
        completion = source.index(
            'print("[UCS DEBUG][MATERIALIZE][DONE]"',
            post_trim_memory,
        )

        self.assertIn('"[UCS DEBUG][MATERIALIZE][POST_PERSISTENCE_HEAP_RELEASE]"', source)
        self.assertIn('"snapshot_cache_entry_invalidated": snapshot_cache_entry_invalidated', source)
        self.assertIn('"heap_trim_result": post_persistence_heap_trim_result', source)
        self.assertLess(save, cache_invalidation)
        self.assertLess(cache_invalidation, bundle_release)
        self.assertLess(bundle_release, collected)
        self.assertLess(collected, trimmed)
        self.assertLess(trimmed, post_trim_memory)
        self.assertLess(post_trim_memory, completion)

    def test_snapshot_identity_lookup_does_not_hydrate_previous_revision_payload(self) -> None:
        repository = (
            BACKEND_ROOT
            / "app"
            / "services"
            / "claim_operations_v2"
            / "snapshot_revision_repository.py"
        ).read_text(encoding="utf-8")
        self.assertIn("def _latest_snapshot_revision_identity(", repository)
        self.assertIn("UCSClaimSnapshotRevision.revision_number,", repository)
        self.assertIn("UCSClaimSnapshotRevision.snapshot_revision_id,", repository)
        self.assertIn("UCSClaimSnapshotRevision.composite_snapshot_id,", repository)
        self.assertIn("latest = _latest_snapshot_revision_identity(", repository)
        allocation_start = repository.index("def _latest_snapshot_revision_identity(")
        allocation_end = repository.index("def append_snapshot_revision(", allocation_start)
        lookup = repository[allocation_start:allocation_end]
        self.assertNotIn("UCSClaimSnapshotRevision.bundle_json", lookup)
        self.assertNotIn("UCSClaimSnapshotRevision.trust_projection_json", lookup)

if __name__ == "__main__":
    unittest.main()
