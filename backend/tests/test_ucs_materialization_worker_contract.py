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
        self.assertIn("_MATERIALIZATION_EXECUTOR.submit", api)
        self.assertIn("retain_evidence_details=False", api)


if __name__ == "__main__":
    unittest.main()
