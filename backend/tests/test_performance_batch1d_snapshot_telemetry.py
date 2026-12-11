from __future__ import annotations

import ast
import os
from pathlib import Path
import unittest


def _backend_root() -> Path:
    override = os.getenv("TTL_BATCH1D_TEST_BACKEND_ROOT")
    if override:
        return Path(override).resolve()
    base = Path(__file__).resolve().parents[1]
    if (base / "app").is_dir():
        return base
    packaged_backend = base / "patch" / "backend"
    if (packaged_backend / "app").is_dir():
        return packaged_backend
    return base


BACKEND = _backend_root()
CLAIM = BACKEND / "app/services/claim_operations_v2/claim_service.py"
TEMPORAL = BACKEND / "app/services/temporal_trust_v2/service.py"


def _read(path: Path) -> str:
    if not path.is_file():
        raise AssertionError(f"Required source file missing: {path}")
    return path.read_text(encoding="utf-8")


def _method(source: str, method_name: str, class_name: str) -> ast.FunctionDef:
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            matches = [n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == method_name]
            if matches:
                return matches[-1]
    raise AssertionError(f"{class_name}.{method_name} not found")


class SnapshotPersistenceTelemetryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.claim = _read(CLAIM)
        cls.temporal = _read(TEMPORAL)
        ast.parse(cls.claim)
        ast.parse(cls.temporal)

    def test_snapshot_stage_timings_are_emitted(self) -> None:
        node = _method(self.claim, "save_snapshot_bundle", "SQLAlchemyUCSApplicationPersistence")
        source = ast.get_source_segment(self.claim, node) or ""
        for marker in (
            "canonical_serialize_seconds",
            "ti_compaction_seconds",
            "ti_manifest_seconds",
            "values_assembly_seconds",
            "SNAPSHOT_REVISION_WRITE_STAGES",
            "payload_diagnostics_seconds",
        ):
            self.assertIn(marker, source)

    def test_snapshot_writer_does_not_add_a_new_hash_pass(self) -> None:
        node = _method(self.claim, "save_snapshot_bundle", "SQLAlchemyUCSApplicationPersistence")
        source = ast.get_source_segment(self.claim, node) or ""
        self.assertIn("canonical_hash_computed=False", source)
        self.assertIn("canonical_hash_seconds=None", source)
        self.assertNotIn("hashlib.sha256", source)

    def test_durable_commit_remains_before_hot_cache_put(self) -> None:
        node = _method(self.claim, "save_snapshot", "ClaimOperationsService")
        source = ast.get_source_segment(self.claim, node) or ""
        self.assertIn("persistence_call_seconds", source)
        self.assertIn("commit_seconds", source)
        self.assertIn("hot_cache_put_seconds", source)
        self.assertLess(source.index("commit()"), source.index("self.snapshot_cache.put"))
        self.assertIn("SNAPSHOT_SAVE_BOUNDARY", source)

    def test_temporal_observation_batch_semantics_are_preserved_and_timed(self) -> None:
        node = _method(self.temporal, "record_observed_analytical_changes", "TemporalTrustService")
        source = ast.get_source_segment(self.temporal, node) or ""
        self.assertIn("from time import perf_counter", self.temporal)
        for marker in (
            "event_id_hash_seconds",
            "json_serialization_seconds",
            "payload_hash_seconds",
            "batch_execute_seconds_total",
            "batch_commit_seconds_total",
            "PERSISTENCE_TIMING",
        ):
            self.assertIn(marker, source)
        self.assertIn("batch_size = 250", source)
        self.assertIn("ON CONFLICT (event_id) DO NOTHING", source)
        self.assertIn("self.db.commit()", source)
        self.assertIn("_payload_hash(payload)", source)
        self.assertLess(source.index("before_state_json = json.dumps"), source.index("after_state_json = json.dumps"))
        self.assertLess(source.index("after_state_json = json.dumps"), source.index("observation_payload_hash = _payload_hash"))
        self.assertLess(source.index("observation_payload_hash = _payload_hash"), source.index("metadata_json = json.dumps"))
        self.assertLess(source.index("self.db.execute(statement, rows)"), source.index("self.db.commit()"))

    def test_no_evidence_or_snapshot_payload_reduction_was_added(self) -> None:
        node = _method(self.claim, "save_snapshot_bundle", "SQLAlchemyUCSApplicationPersistence")
        source = ast.get_source_segment(self.claim, node) or ""
        self.assertIn('"bundle_json": payload', source)
        self.assertIn('"trust_projection_json": trust_projection_json', source)
        self.assertIn("append_snapshot_revision", source)
        self.assertIn('bundle_json=payload', source)
        self.assertIn('trust_projection_json=trust_projection_json', source)
        self.assertNotIn("on_conflict_do_update", source)
        self.assertNotIn("UCSClaimSnapshot(", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
