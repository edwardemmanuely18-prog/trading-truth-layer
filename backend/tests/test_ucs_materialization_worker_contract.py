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
        self.assertIn('"ucs_materialization_worker": ("ttl_app_runtime", 3, 0)', db)
        self.assertIn("def get_worker_db()", db)
        self.assertIn("verified_workspace_rls_scope", worker)
        self.assertIn("_try_claim_durable_snapshot_request", worker)
        self.assertIn("db_factory=get_worker_db", worker)

    def test_queue_locator_is_narrow_and_fenced(self) -> None:
        sql = read(
            "backend/app/services/claim_operations_v2/sql/materialization_worker/"
            "002_ucs_materialization_worker_apply.sql"
        )
        self.assertIn("SECURITY DEFINER", sql)
        self.assertIn("session_user <> 'ttl_app_runtime'", sql)
        self.assertIn("FOR UPDATE OF r SKIP LOCKED", sql)
        self.assertIn("r.operation_code = 'MATERIALIZE'", sql)
        self.assertIn("r.lease_expires_at <= pg_catalog.clock_timestamp()", sql)
        self.assertIn("REVOKE ALL ON FUNCTION", sql)
        self.assertIn("GRANT EXECUTE", sql)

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

    def test_existing_local_executor_remains_default(self) -> None:
        api = read("backend/app/api/routes/claim_operations_v2.py")
        self.assertIn('getattr(settings, "TTL_UCS_MATERIALIZATION_EXTERNAL_WORKER_ENABLED", False)', api)
        self.assertIn("_MATERIALIZATION_EXECUTOR.submit", api)
        self.assertIn("retain_evidence_details=False", api)


if __name__ == "__main__":
    unittest.main()
