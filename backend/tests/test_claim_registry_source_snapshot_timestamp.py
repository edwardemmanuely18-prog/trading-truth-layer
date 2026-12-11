from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.claim_operations_v2.claim_materialization import (
    ClaimMaterializationService,
)
from app.services.claim_operations_v2.models import ClaimType


TTL_PROJECTION_TIME = "2026-10-31T13:47:14Z"
REGISTRY_CONTEXT_TIME = "2026-10-31T13:47:12Z"


def _canonical_projection(registry_context):
    eligibility = SimpleNamespace(
        counts={
            "registered": 0,
            "mapped": 0,
            "eligible": 0,
            "mapped_excluded": 0,
            "unmapped": 0,
            "excluded": 0,
            "non_eligible_or_unmapped": 0,
            "required_requirements": 0,
            "mapped_required_requirements": 0,
            "missing_required_requirements": 0,
        },
        metadata={},
        records=(),
        claim_evidence={},
        eligible_evidence={},
        eligible_count=0,
    )
    return ClaimMaterializationService._build_canonical_evidence_context(
        registry_context=registry_context,
        eligibility=eligibility,
        claim_id=53,
        version_number=1,
        claim_type=ClaimType.TRADING,
        generated_at=TTL_PROJECTION_TIME,
        requirement_profile=None,
        claim_scope=None,
        source_metric_inventory={"items": []},
    )


def test_registry_generated_at_falls_back_to_registry_provenance_generated_at_utc():
    projection = _canonical_projection(
        {
            "workspace_id": 1,
            "source_snapshot_id": "registry-workspace-1:claim-53:type-TRADING",
            "evidence_profile": {},
            "provenance": {"generated_at_utc": REGISTRY_CONTEXT_TIME},
        }
    )

    assert projection["registry_generated_at"] == REGISTRY_CONTEXT_TIME
    assert projection["evidence_profile"]["registry_generated_at"] == REGISTRY_CONTEXT_TIME
    assert projection["generated_at"] == TTL_PROJECTION_TIME
    assert projection["generated_at"] != projection["registry_generated_at"]


def test_explicit_registry_timestamp_takes_precedence_over_generated_at_utc():
    explicit_registry_time = "2026-10-31T13:40:00Z"
    projection = _canonical_projection(
        {
            "workspace_id": 1,
            "registry_generated_at": explicit_registry_time,
            "evidence_profile": {},
            "provenance": {"generated_at_utc": REGISTRY_CONTEXT_TIME},
        }
    )

    assert projection["registry_generated_at"] == explicit_registry_time


def test_missing_registry_timestamp_is_not_fabricated_from_ttl_projection_time():
    projection = _canonical_projection(
        {
            "workspace_id": 1,
            "evidence_profile": {},
            "provenance": {},
        }
    )

    assert projection["registry_generated_at"] is None
    assert projection["evidence_profile"]["registry_generated_at"] is None
    assert projection["generated_at"] == TTL_PROJECTION_TIME
