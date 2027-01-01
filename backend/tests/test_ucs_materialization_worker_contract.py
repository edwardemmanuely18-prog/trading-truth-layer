from __future__ import annotations

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT.parent / path).read_text(encoding="utf-8")


class UCSMaterializationWorkerContractTests(unittest.TestCase):
    def test_external_cutover_is_closed_by_default(self) -> None:
        config = read("backend/app/core/config.py")
        self.assertIn("TTL_UCS_MATERIALIZATION_EXTERNAL_WORKER_ENABLED: bool = False", config)
        self.assertIn("TTL_UCS_MATERIALIZATION_WORKER_ENABLED: bool = False", config)

    def test_worker_is_separate_and_uses_rls_enforced_runtime_role(self) -> None:
        db = read("backend/app/core/db.py")
        worker = read("backend/app/services/claim_operations_v2/materialization_worker.py")
        self.assertIn('"ucs_materialization_worker": ("ttl_ucs_materialization_worker_login", 3, 0)', db)
        self.assertIn("def get_worker_db()", db)
        self.assertIn("verified_workspace_rls_scope", worker)
        self.assertIn("_resolve_v2_workspace_authorization", worker)
        self.assertIn("set_rls_user_context", worker)
        self.assertIn('require_capability(access.context, "claims.manage")', worker)
        self.assertIn("_try_claim_durable_snapshot_request", worker)
        self.assertIn("db_factory=get_worker_db", worker)

    def test_queue_locator_is_narrow_and_fenced(self) -> None:
        sql = read(
            "backend/app/services/claim_operations_v2/sql/materialization_worker/"
            "002_ucs_materialization_worker_apply.sql"
        )
        self.assertIn("SECURITY DEFINER", sql)
        self.assertIn("session_user <> 'ttl_ucs_materialization_worker_login'", sql)
        self.assertIn("GRANT ttl_app_runtime TO ttl_ucs_materialization_worker_login", sql)
        self.assertIn("TO ttl_ucs_materialization_worker_login", sql)
        self.assertIn("REVOKE ALL ON FUNCTION", sql)
        self.assertIn("FOR UPDATE OF r SKIP LOCKED", sql)
        self.assertIn("r.operation_code = 'MATERIALIZE'", sql)
        self.assertIn("m.membership_status = 'active'", sql)
        self.assertIn("u.email_verified IS TRUE", sql)
        self.assertIn("r.lease_expires_at <= pg_catalog.clock_timestamp()", sql)
        self.assertIn("REVOKE ALL ON FUNCTION", sql)
        self.assertIn("GRANT EXECUTE", sql)
        postcheck = read(
            "backend/app/services/claim_operations_v2/sql/materialization_worker/"
            "003_ucs_materialization_worker_postcheck_read_only.sql"
        )
        self.assertIn("pg_catalog.aclexplode", postcheck)
        self.assertIn("acl.grantee = 0", postcheck)
        self.assertIn("ttl_app_runtime", postcheck)
        self.assertIn("ttl_ucs_materialization_worker_login", postcheck)

    def test_compaction_drops_only_detail_graphs(self) -> None:
        eligibility = read("backend/app/services/claim_operations_v2/evidence_eligibility.py")
        start = eligibility.index("def without_detail_payloads")
        end = eligibility.index("class ClaimEvidenceEligibilityResolver", start)
        method = eligibility[start:end]
        for token in ("records=()", "eligible_evidence={}", "excluded_evidence={}", "claim_evidence={}"):
            self.assertIn(token, method)
        for token in ("counts=", "requirements=", "matched_requirement_keys=", "missing_required_requirements="):
            self.assertNotIn(token, method)

    def test_progress_events_are_lease_fenced_and_durable(self) -> None:
        repository = read("backend/app/services/claim_operations_v2/snapshot_revision_repository.py")
        api = read("backend/app/api/routes/claim_operations_v2.py")
        self.assertIn("def record_snapshot_request_progress", repository)
        self.assertIn("_assert_snapshot_request_lease_owner(request, lease_owner=lease_owner)", repository)
        self.assertIn('event_type="REQUEST_PROGRESS"', repository)
        self.assertIn('event_type == "REQUEST_PROGRESS"', api)

    def test_worker_bundle_release_helper_drops_source_graph_references(self) -> None:
        import gc
        import weakref
        from dataclasses import fields

        from app.services.claim_operations_v2.claim_service import (
            _release_canonical_snapshot_bundle_references,
        )
        from app.services.claim_operations_v2.models import CanonicalSnapshotBundle

        class LargeSourcePayload:
            def __init__(self) -> None:
                self.items = [bytearray(4096) for _ in range(32)]

        payload = LargeSourcePayload()
        payload_reference = weakref.ref(payload)
        bundle = object.__new__(CanonicalSnapshotBundle)
        for item in fields(CanonicalSnapshotBundle):
            object.__setattr__(bundle, item.name, payload if item.name == "evidence" else None)
        del payload

        _release_canonical_snapshot_bundle_references(bundle)
        gc.collect()
        self.assertIsNone(payload_reference())
        for item in fields(CanonicalSnapshotBundle):
            self.assertIsNone(getattr(bundle, item.name))

    def test_worker_snapshot_persistence_uses_compact_receipt_and_final_temporal_identity(self) -> None:
        materializer = read("backend/app/services/claim_operations_v2/claim_materialization.py")
        service = read("backend/app/services/claim_operations_v2/claim_service.py")
        temporal = read("backend/app/services/temporal_trust_v2/service.py")
        route = read("backend/app/api/routes/claim_operations_v2.py")

        self.assertIn("derive_snapshot_revision_id(revision_request_id)", materializer)
        self.assertIn("composite_snapshot_id=final_composite_id", materializer)
        self.assertIn('save_snapshot_kwargs["release_bundle_after_persistence"]', materializer)
        self.assertIn('save_snapshot_kwargs["release_bundle_after_persistence"] = (', materializer)
        self.assertIn('not retain_evidence_details', materializer)
        self.assertIn('supports_snapshot_release', materializer)
        self.assertIn("prepared_dependencies=prepared_temporal_dependencies", materializer)
        self.assertIn("bundle=(bundle if retain_evidence_details else None)", materializer)
        self.assertIn("tuple(prepared_dependencies)", temporal)
        self.assertIn("AFTER_SOURCE_BUNDLE_RELEASE_BEFORE_REVISION_APPEND", service)
        self.assertIn("return SnapshotPersistenceReceipt(", service)
        self.assertIn('progress_phase != "temporal_trust"', route)

    def test_temporal_dependency_preparation_binds_final_snapshot_identity(self) -> None:
        from types import SimpleNamespace
        from app.services.temporal_trust_v2.service import TemporalTrustService

        final_snapshot_id = "ucs-v2r:101:3:final-revision"
        bundle = SimpleNamespace(
            composite_snapshot_id=final_snapshot_id,
            calculation_run_id="calculation-run-1",
            normalized_calculation_context=None,
            evidence={},
            evidence_reasoning_context=None,
            trust_intelligence={},
        )
        dependencies = TemporalTrustService.dependency_keys_for_bundle(
            workspace_id=7,
            claim_id=101,
            version_number=3,
            bundle=bundle,
        )
        snapshot_dependencies = [
            item for item in dependencies if item.dependency_type == "SNAPSHOT"
        ]
        self.assertEqual(len(snapshot_dependencies), 1)
        self.assertEqual(snapshot_dependencies[0].dependency_key, f"snapshot:{final_snapshot_id}")
        self.assertEqual(snapshot_dependencies[0].snapshot_id, final_snapshot_id)
        self.assertEqual(snapshot_dependencies[0].calculation_run_id, "calculation-run-1")

    def test_1152_registry_detail_objects_are_released_without_changing_decisions(self) -> None:
        from app.services.claim_operations_v2.evidence_eligibility import (
            ClaimEvidenceEligibilityResult,
        )

        records = tuple({"evidence_id": index} for index in range(1152))
        requirements = (object(), object())
        matched = ("TRADES",)
        missing = ("ORDERS",)
        counts = {
            "registered": 1152,
            "mapped": 1152,
            "eligible": 800,
            "excluded": 352,
        }
        metadata = {"resolver_version": "test-fixture"}
        result = ClaimEvidenceEligibilityResult(
            claim_type=object(),
            scope=object(),
            records=records,
            eligible_evidence={"TRADES": records[:800]},
            excluded_evidence={"ORDERS": records[800:]},
            requirements=requirements,
            matched_requirement_keys=matched,
            missing_required_requirements=missing,
            counts=counts,
            metadata=metadata,
            claim_evidence={"TRADES": records},
        )

        compact = result.without_detail_payloads()

        self.assertEqual(compact.records, ())
        self.assertEqual(compact.eligible_evidence, {})
        self.assertEqual(compact.excluded_evidence, {})
        self.assertEqual(compact.claim_evidence, {})
        self.assertIs(compact.requirements, requirements)
        self.assertIs(compact.matched_requirement_keys, matched)
        self.assertIs(compact.missing_required_requirements, missing)
        self.assertIs(compact.counts, counts)
        self.assertIs(compact.metadata, metadata)

    def test_1152_record_compaction_releases_measurable_detail_memory(self) -> None:
        import gc
        import tracemalloc

        from app.services.claim_operations_v2.evidence_eligibility import (
            ClaimEvidenceEligibilityResult,
        )

        def build_and_compact():
            records = tuple(
                {
                    "evidence_id": index,
                    # Force a distinct payload allocation per source object;
                    # a repeated constant string can be shared by CPython and
                    # would not exercise the intended retained-object graph.
                    "payload": f"{index:04d}:" + ("x" * 4096),
                }
                for index in range(1152)
            )
            result = ClaimEvidenceEligibilityResult(
                claim_type=object(),
                scope=object(),
                records=records,
                eligible_evidence={"TRADES": records[:800]},
                excluded_evidence={"ORDERS": records[800:]},
                requirements=("TRADES", "ORDERS"),
                matched_requirement_keys=("TRADES",),
                missing_required_requirements=("ORDERS",),
                counts={
                    "registered": 1152,
                    "mapped": 1152,
                    "eligible": 800,
                    "excluded": 352,
                },
                metadata={"resolver_version": "memory-stress-fixture"},
                claim_evidence={"ALL": records},
            )
            before_release, _ = tracemalloc.get_traced_memory()
            compact = result.without_detail_payloads()
            del result
            del records
            gc.collect()
            after_release, _ = tracemalloc.get_traced_memory()
            return compact, before_release, after_release

        tracemalloc.start()
        try:
            compact, before_release, after_release = build_and_compact()
        finally:
            tracemalloc.stop()

        self.assertGreater(
            before_release - after_release,
            3 * 1024 * 1024,
            "Expected the 1,152-record detail graph to release at least 3 MiB.",
        )
        self.assertEqual(compact.counts["registered"], 1152)
        self.assertEqual(compact.counts["eligible"], 800)
        self.assertEqual(compact.counts["excluded"], 352)
        self.assertEqual(compact.matched_requirement_keys, ("TRADES",))
        self.assertEqual(compact.missing_required_requirements, ("ORDERS",))

    def test_precomputed_temporal_observations_bind_to_final_revision_identity(self) -> None:
        from app.services.claim_operations_v2.claim_materialization import (
            _bind_analytical_observations_to_snapshot,
        )

        observation = {
            "observation_key": "stable-key",
            "source_reference": "temporary-pre-save-id",
            "metadata": {
                "snapshot_id": "temporary-pre-save-id",
                "current_snapshot_id": "temporary-pre-save-id",
                "previous_snapshot_id": "previous-revision",
                "metric_key": "net_profit",
            },
        }
        bound = _bind_analytical_observations_to_snapshot(
            (observation,),
            "ucs-v2r:50:1:immutable-revision",
        )

        self.assertEqual(
            bound[0]["source_reference"],
            "ucs-v2r:50:1:immutable-revision",
        )
        self.assertEqual(
            bound[0]["metadata"]["snapshot_id"],
            "ucs-v2r:50:1:immutable-revision",
        )
        self.assertEqual(
            bound[0]["metadata"]["current_snapshot_id"],
            "ucs-v2r:50:1:immutable-revision",
        )
        self.assertEqual(
            bound[0]["metadata"]["previous_snapshot_id"],
            "previous-revision",
        )
        self.assertEqual(observation["source_reference"], "temporary-pre-save-id")

    def test_existing_local_executor_remains_default(self) -> None:
        api = read("backend/app/api/routes/claim_operations_v2.py")
        self.assertIn('getattr(settings, "TTL_UCS_MATERIALIZATION_EXTERNAL_WORKER_ENABLED", False)', api)
        self.assertIn("submit_materialization_operation(", api)
        self.assertIn("_MATERIALIZATION_EXECUTOR = _UCS_HEAVY_OPERATION_EXECUTOR", api)
        self.assertIn("retain_evidence_details=False", api)


    def test_interrupted_materialization_reuses_same_durable_request(self) -> None:
        api = read("backend/app/api/routes/claim_operations_v2.py")
        start = api.index("def _find_latest_reusable_materialization_request(")
        end = api.index("SNAPSHOT_REQUEST_LEASE_DURATION =", start)
        recovery = api[start:end]
        for token in (
            "claim_id == int(claim_id)",
            "version_number == int(version_number)",
            'operation_code == "MATERIALIZE"',
            'status.in_(("QUEUED", "RUNNING"))',
            "int(latest.requested_by_user_id or 0) != int(requested_by_user_id)",
            "reservation.source_claim_hash.casefold()",
            'semantic_request.get("claim_type")',
            "load_snapshot_request(",
        ):
            self.assertIn(token, recovery)
        for forbidden in ("db.delete(", "db.add(", "transition_snapshot_request(", "append_snapshot_revision("):
            self.assertNotIn(forbidden, recovery)
        self.assertIn("_find_latest_reusable_materialization_request(", api)
        self.assertIn("REUSING_INCOMPLETE_REQUEST", api)

    def test_materialization_lease_is_short_and_renewed(self) -> None:
        api = read("backend/app/api/routes/claim_operations_v2.py")
        self.assertIn("SNAPSHOT_REQUEST_LEASE_DURATION = timedelta(minutes=3)", api)
        self.assertIn("SNAPSHOT_REQUEST_HEARTBEAT_SECONDS = 30", api)
        self.assertIn("renew_snapshot_request_lease(", api)
        self.assertIn("_assert_snapshot_request_lease_owner(request, lease_owner=lease_owner)", read(
            "backend/app/services/claim_operations_v2/snapshot_revision_repository.py"
        ))

    def test_api_shutdown_drains_tracked_materialization_jobs_without_database_mutations(self) -> None:
        api = read("backend/app/api/routes/claim_operations_v2.py")
        main = read("backend/app/main.py")
        start = api.index("def drain_materialization_executor(")
        end = api.index("@dataclass", start)
        drain = api[start:end]
        self.assertIn("_MATERIALIZATION_EXECUTOR_DRAINING = True", drain)
        self.assertIn("wait_for_futures(", drain)
        self.assertIn("durable request retained; retry after lease expiry", drain)
        for forbidden in ("db.delete(", "db.add(", "transition_snapshot_request(", "append_snapshot_revision("):
            self.assertNotIn(forbidden, drain)
        self.assertIn("drain_materialization_executor(timeout_seconds=20)", main)
        shutdown_start = main.index('@app.on_event("shutdown")')
        self.assertLess(
            main.index("drain_materialization_executor(timeout_seconds=20)"),
            main.index("stop_embedded_billing_processor(app)", shutdown_start),
        )

    def test_local_executor_submission_is_tracked_and_rejected_during_shutdown(self) -> None:
        api = read("backend/app/api/routes/claim_operations_v2.py")
        start = api.index("def submit_materialization_operation(")
        end = api.index("def drain_materialization_executor(", start)
        submit = api[start:end]
        self.assertIn("_MATERIALIZATION_EXECUTOR_DRAINING", submit)
        self.assertIn("_MATERIALIZATION_FUTURES.add(future)", submit)
        self.assertIn("future.add_done_callback(discard_completed)", submit)
        self.assertIn("submit_materialization_operation(", api)
        self.assertNotIn("_MATERIALIZATION_EXECUTOR.submit(\n                    _run_materialization_operation", api)

    def test_shutdown_rejection_preserves_the_durable_running_request(self) -> None:
        api = read("backend/app/api/routes/claim_operations_v2.py")
        start = api.index("def materialize_ucs_claim(")
        end = api.index("def get_ucs_claim_materialization_status(", start)
        route = api[start:end]
        draining = route.index('str(exc) == "MATERIALIZATION_EXECUTOR_DRAINING"')
        failed_request = route.index("_fail_durable_snapshot_request(", draining)
        preserved_path = route[draining:failed_request]
        self.assertIn("db.rollback()", preserved_path)
        self.assertIn('"code": "materialization_api_shutting_down"', preserved_path)
        self.assertIn("durable materialization request was preserved", preserved_path)
        self.assertNotIn("_fail_durable_snapshot_request(", preserved_path)

    def test_status_exposes_current_durable_lease_expiry(self) -> None:
        api = read("backend/app/api/routes/claim_operations_v2.py")
        fields_start = api.index("def _durable_request_response_fields(")
        fields_end = api.index("def _publish_claim_notification_best_effort(", fields_start)
        fields = api[fields_start:fields_end]
        self.assertIn('"lease_expires_at"', fields)
        status_start = api.index("def get_ucs_claim_materialization_status(")
        status_end = api.index('@router.get(\n    "/workspaces/{workspace_id}/claims/ucs"', status_start)
        status = api[status_start:status_end]
        self.assertIn("_durable_request_response_fields(db, durable_for_status)", status)
        self.assertIn("_durable_request_response_fields(db, durable_for_status)", status)


    def test_background_materialization_releases_eligibility_result_after_persist(self) -> None:
        materializer = read("backend/app/services/claim_operations_v2/claim_materialization.py")
        route = read("backend/app/api/routes/claim_operations_v2.py")

        self.assertIn("eligibility: ClaimEvidenceEligibilityResult | None", materializer)
        self.assertIn(
            "eligibility=eligibility,",
            materializer,
        )
        engine_projection_start = materializer.index(
            "registry_for_engines = self._build_engine_registry_context("
        )
        verification_projection_start = materializer.index(
            "registry_for_verification = self._build_engine_registry_context(",
            engine_projection_start,
        )
        compact_eligibility_release = materializer.index(
            "eligibility = eligibility.without_detail_payloads()",
            verification_projection_start,
        )
        engine_projection = materializer[
            engine_projection_start:verification_projection_start
        ]
        verification_projection = materializer[
            verification_projection_start:compact_eligibility_release
        ]
        self.assertIn("eligibility=eligibility", engine_projection)
        self.assertIn("eligibility=eligibility", verification_projection)
        self.assertLess(engine_projection_start, verification_projection_start)
        self.assertLess(verification_projection_start, compact_eligibility_release)
        worker_start = route.index("def _run_materialization_operation(")
        worker_end = route.index("def _run_lifecycle_operation(", worker_start)
        worker = route[worker_start:worker_end]
        compact_return = worker.index("materialized = None")
        service_release = worker.index("materializer = None", compact_return)
        claim_service_release = worker.index("claim_service = None", service_release)
        claim_release = worker.index("claim = None", claim_service_release)
        heap_trim = worker.index("worker_result_heap_trim = trim_process_heap()", claim_release)
        completed_state = worker.index('"stage": "Materialization complete"', heap_trim)

        self.assertLess(compact_return, service_release)
        self.assertLess(service_release, claim_service_release)
        self.assertLess(claim_service_release, claim_release)
        self.assertLess(claim_release, heap_trim)
        self.assertLess(heap_trim, completed_state)
        self.assertIn('"eligibility_result_retained": False', worker)

    def test_background_compaction_does_not_change_synchronous_materialization_result(self) -> None:
        materializer = read("backend/app/services/claim_operations_v2/claim_materialization.py")
        route = read("backend/app/api/routes/claim_operations_v2.py")
        self.assertIn("eligibility=eligibility,", materializer)
        import ast

        route_tree = ast.parse(route)
        synchronous_node = next(
            node
            for node in ast.walk(route_tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "materialize_ucs_claim"
        )
        route_lines = route.splitlines()
        synchronous_route = "\n".join(
            route_lines[synchronous_node.lineno - 1 : synchronous_node.end_lineno]
        )
        self.assertIn("materializer.materialize(", synchronous_route)
        self.assertNotIn("retain_evidence_details=False", synchronous_route)

if __name__ == "__main__":
    unittest.main()
