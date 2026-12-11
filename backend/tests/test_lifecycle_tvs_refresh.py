from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from app.services.claim_operations_v2.claim_materialization import ClaimMaterializationService


def test_lifecycle_reuse_inputs_preserves_raw_tps_das_and_calculation_lineage():
    tps_result = {"claim_metrics": {"trade_count": 17}, "metadata": {"calculation_run_id": "calc:41"}}
    das_result = {"outputs": {"governance_coverage": {"value": 0.75, "state": "COMPUTED"}}}
    bundle = SimpleNamespace(
        analytics=SimpleNamespace(performance=tps_result),
        das_result=das_result,
        calculation_run_id="calc:41",
    )

    result = ClaimMaterializationService.lifecycle_reuse_inputs(bundle)

    assert result["reuse_existing_calculations"] is True
    assert result["existing_tps_result"] is tps_result
    assert result["existing_das_result"] is das_result
    assert result["existing_calculation_run_id"] == "calc:41"


def test_lifecycle_reuse_inputs_accepts_persisted_mapping_representation():
    tps_result = {"profit_factor": 1.42}
    das_result = {"outputs": {"control_coverage": {"value": 0.8}}}
    bundle = {
        "analytics": {"performance": tps_result},
        "das_result": das_result,
        "calculation_run_id": "calc:json-roundtrip",
    }

    result = ClaimMaterializationService.lifecycle_reuse_inputs(bundle)

    assert result["existing_tps_result"] is tps_result
    assert result["existing_das_result"] is das_result
    assert result["existing_calculation_run_id"] == "calc:json-roundtrip"


def test_lifecycle_reuse_is_disabled_without_original_calculation_run_id():
    bundle = SimpleNamespace(
        analytics=SimpleNamespace(performance={"trade_count": 17}),
        das_result={"outputs": {}},
        calculation_run_id=None,
    )

    assert ClaimMaterializationService.lifecycle_reuse_inputs(bundle) == {}


def test_lifecycle_action_recomputes_tvs_and_persists_new_materialization():
    backend_root = Path(__file__).resolve().parents[1]
    route_source = (backend_root / "app/api/routes/claim_operations_v2.py").read_text(encoding="utf-8")
    materializer_source = (
        backend_root / "app/services/claim_operations_v2/claim_materialization.py"
    ).read_text(encoding="utf-8")

    lifecycle_start = route_source.index(
        "# The lifecycle transition has changed the canonical claim context."
    )
    lifecycle_end = route_source.index(
        "final_claim = claim_service.load_claim_state(", lifecycle_start
    )
    lifecycle_block = route_source[lifecycle_start:lifecycle_end]

    assert "ClaimMaterializationService.lifecycle_reuse_inputs" in lifecycle_block
    assert "materializer.materialize(" in lifecycle_block
    assert "reuse_inputs" in lifecycle_block
    assert "materialized.tvs_certificate is None" in lifecycle_block
    assert "refresh_lifecycle_snapshot(" not in lifecycle_block

    assert "if reuse_calculation_run and existing_tps_result is not None:" in materializer_source
    assert "if reuse_calculation_run and existing_das_result is not None:" in materializer_source
    assert 'phase="tvs"' in materializer_source
    assert "self._run_tvs(" in materializer_source


def test_das_analytics_projection_reads_persisted_mapping_results():
    backend_root = Path(__file__).resolve().parents[1]
    materializer_source = (
        backend_root / "app/services/claim_operations_v2/claim_materialization.py"
    ).read_text(encoding="utf-8")

    assert 'cls._read_value(das_result, "outputs", default={})' in materializer_source
    assert 'cls._read_value(das_result, "metadata", default=None)' in materializer_source


def test_frontend_hides_completed_progress_and_wraps_long_role_labels():
    repo_root = Path(__file__).resolve().parents[2]
    page_path = repo_root / "frontend/src/app/workspace/[workspaceId]/ucs/[id]/page.tsx"
    page_source = page_path.read_text(encoding="utf-8")

    assert "setProgress(null);\n            try {\n              await onCompleted();" in page_source
    assert "finally {\n              setBusy(null);\n            }" in page_source
    assert "break-all rounded-md" in page_source
    assert "w-full min-w-0 max-w-full overflow-hidden rounded-xl" in page_source


def test_analytics_state_preserves_das_mapping_outputs_after_lifecycle_reuse():
    das_result = {
        "outputs": {
            "governance_coverage": {
                "value": 0.75,
                "state": "COMPUTED",
                "methodology": "governed-v1",
                "metadata": {"unit": "ratio"},
            }
        },
        "metadata": {
            "domains_executed": ["GOVERNANCE"],
            "calculation_version": "DAS-2.0",
            "registry_snapshot_id": "registry-51-v1",
            "analytical_coverage_ratio": 0.75,
        },
        "warnings": [],
        "limitations": [],
    }

    analytics = ClaimMaterializationService._build_analytics_state(
        tps_result=None,
        das_result=das_result,
        registry_context={},
        eligibility=None,
        claim_type=None,
        generated_at="2026-10-30T00:00:00+00:00",
    )

    assert analytics.domain_outputs["governance_coverage"] == 0.75
    assert analytics.domain_output_states["governance_coverage"] == "COMPUTED"
    assert analytics.analytics_version == "DAS-2.0"
    assert analytics.registry_snapshot_id == "registry-51-v1"


def test_current_claim_lifecycle_facts_override_cached_governance_context():
    from datetime import datetime, timezone

    locked_at = datetime(2026, 10, 30, 5, 20, tzinfo=timezone.utc)
    verified_at = datetime(2026, 10, 30, 5, 10, tzinfo=timezone.utc)
    published_at = datetime(2026, 10, 30, 5, 15, tzinfo=timezone.utc)
    claim = SimpleNamespace(
        specification=SimpleNamespace(
            identity=SimpleNamespace(
                version_number=1,
                root_claim_id=51,
                parent_claim_id=None,
                version_relationship="ROOT",
            )
        ),
        lifecycle=SimpleNamespace(lifecycle="LOCKED", visibility="PRIVATE"),
        lineage=SimpleNamespace(
            root_claim_id=51,
            parent_claim_id=None,
            version_number=1,
            previous_claim_hash=None,
            claim_hash="current-claim-hash",
        ),
        created_at=None,
        updated_at=locked_at,
        verified_at=verified_at,
        published_at=published_at,
        locked_at=locked_at,
        created_by=1,
        verified_by=1,
        published_by=1,
        locked_by=1,
    )
    governance_metadata = {
        "governance": {"approval_count": 2},
        "governance_tvs_context": {
            "governance_context": {
                "lifecycle": "DRAFT",
                "visibility": "PRIVATE_DRAFT",
                "verified_at": None,
                "published_at": None,
                "locked_at": None,
                "locked_by": None,
                "review_count": 3,
                "challenge_count": 1,
            }
        },
    }

    result = ClaimMaterializationService._build_tvs_governance_context(
        claim=claim,
        governance_metadata=governance_metadata,
    )

    assert result["lifecycle"] == "LOCKED"
    assert result["visibility"] == "PRIVATE"
    assert result["verified_at"] == verified_at
    assert result["published_at"] == published_at
    assert result["locked_at"] == locked_at
    assert result["locked_by"] == 1
    assert result["lineage"]["claim_hash"] == "current-claim-hash"
    assert result["approval_count"] == 2
    assert result["review_count"] == 3
    assert result["challenge_count"] == 1


def test_current_absent_lifecycle_timestamp_does_not_retain_stale_producer_value():
    claim = SimpleNamespace(
        specification=SimpleNamespace(
            identity=SimpleNamespace(version_number=1, root_claim_id=51),
        ),
        lifecycle=SimpleNamespace(lifecycle="DRAFT", visibility="PRIVATE_DRAFT"),
        lineage=None,
        created_at=None,
        updated_at=None,
        verified_at=None,
        published_at=None,
        locked_at=None,
        created_by=1,
        verified_by=None,
        published_by=None,
        locked_by=None,
    )
    result = ClaimMaterializationService._build_tvs_governance_context(
        claim=claim,
        governance_metadata={
            "governance_tvs_context": {
                "governance_context": {
                    "lifecycle": "LOCKED",
                    "locked_at": "2026-10-30T05:20:00+00:00",
                    "locked_by": 1,
                    "lineage": {"claim_hash": "stale"},
                }
            }
        },
    )

    assert result["lifecycle"] == "DRAFT"
    assert "locked_at" not in result
    assert "locked_by" not in result
    assert "lineage" not in result


def test_lifecycle_reuse_does_not_retain_orphaned_calculation_run_id():
    bundle = SimpleNamespace(
        analytics=SimpleNamespace(performance=None),
        das_result=None,
        calculation_run_id="calc:orphaned",
    )

    assert ClaimMaterializationService.lifecycle_reuse_inputs(bundle) == {}
