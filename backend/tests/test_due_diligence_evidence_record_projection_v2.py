from __future__ import annotations

from app.services.claim_operations_v2.claim_materialization import (
    ClaimMaterializationService,
)
from app.services.claim_operations_v2.evidence_eligibility import (
    ClaimEvidenceEligibilityResolver,
)
from app.services.claim_operations_v2.models import (
    CLAIM_EVIDENCE_MATRIX,
    ClaimScope,
    ClaimType,
    EvidenceRequirementLevel,
    EvidenceOrigin,
    EvidenceRole,
    EvidenceRequirement,
    EvidenceRequirementProfile,
)


def _due_diligence_evidence_record_requirement():
    return next(
        requirement
        for requirement in CLAIM_EVIDENCE_MATRIX[ClaimType.DUE_DILIGENCE]
        if str(getattr(requirement, "evidence_type", "")).strip().lower()
        == "evidence_record"
        and requirement.level == EvidenceRequirementLevel.REQUIRED
    )


def test_empty_semantic_bucket_does_not_suppress_registry_record_projection():
    evidence = {
        # Registry returns an empty typed collection even though the same
        # claim-scoped query returned durable Registry rows in envelope.records.
        "evidence_record": (),
        "source_metric": (),
    }
    registry_records = (
        {
            "canonical_evidence_id": "registry-001",
            "workspace_id": 1,
            "evidence_type": "SOURCE_METRIC",
            "registered_at": "2026-11-02T04:00:00Z",
            "origin": "ACQUISITION",
            "source_engine": "IEC_ACQUISITION_ENGINE",
            "source_system": "MERIDIAN_CROWN_IEC",
            "source_metric_period_start": "2026-10-01",
            "source_metric_period_end": "2026-10-31",
            "source_metric_reported_at": "2026-10-31T23:00:00Z",
            "metadata": {
                "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "acquisition_type": "INSTITUTIONAL_SOURCE",
                "institutional_source_connection_id": "iec-connection-01",
                "institutional_source_environment": "PRODUCTION",
            },
        },
        {
            "canonical_evidence_id": "registry-002",
            "workspace_id": 1,
            "evidence_type": "GOVERNANCE_DOCUMENT",
            "registered_at": "2026-11-02T04:05:00Z",
            "document_date": "2026-10-15",
            "metadata": {"document_class": "GOVERNANCE"},
        },
    )

    projected, diagnostics = (
        ClaimMaterializationService._project_due_diligence_evidence_records(
            evidence=evidence,
            registry_records=registry_records,
            workspace_id=1,
            claim_id=56,
            version_number=1,
        )
    )

    assert len(projected) == 2
    assert [item["canonical_evidence_id"] for item in projected] == [
        "registry-001",
        "registry-002",
    ]
    assert evidence["evidence_record"] == projected
    assert diagnostics["registry_records_received"] == 2
    assert diagnostics["registry_records_projected"] == 2
    assert diagnostics["registered_at_used_as_event_timestamp"] is False

    source_metric_projection = projected[0]
    assert source_metric_projection["evidence_type"] == "evidence_record"
    assert source_metric_projection["registry_evidence_type"] == "SOURCE_METRIC"
    assert source_metric_projection["origin"] == "REGISTRY_DERIVED"
    assert source_metric_projection["source_engine"] == "EVIDENCE_REGISTRY_V2"
    assert source_metric_projection["source_system"] == "EVIDENCE_REGISTRY_V2"
    assert source_metric_projection["source_native_origin"] == "ACQUISITION"
    assert source_metric_projection["source_native_engine"] == "IEC_ACQUISITION_ENGINE"
    assert source_metric_projection["source_native_system"] == "MERIDIAN_CROWN_IEC"
    assert source_metric_projection["_ttl_dd_registry_projection"] is True
    assert source_metric_projection["source_adapter_family"] == (
        "INSTITUTIONAL_SOURCE_ADAPTER"
    )
    assert source_metric_projection["institutional_source_connection_id"] == (
        "iec-connection-01"
    )
    assert source_metric_projection["institutional_source_environment"] == "PRODUCTION"
    assert source_metric_projection["registered_at"] == "2026-11-02T04:00:00Z"
    assert source_metric_projection["timestamp"] == "2026-10-31T23:00:00Z"


def test_registry_registration_time_is_not_promoted_to_event_timestamp():
    evidence = {"evidence_record": ()}
    registry_records = (
        {
            "canonical_evidence_id": "registry-registration-only",
            "workspace_id": 1,
            "evidence_type": "DOCUMENT",
            "registered_at": "2026-10-21T08:00:00Z",
            "metadata": {},
        },
    )

    projected, diagnostics = (
        ClaimMaterializationService._project_due_diligence_evidence_records(
            evidence=evidence,
            registry_records=registry_records,
            workspace_id=1,
            claim_id=56,
            version_number=1,
        )
    )

    assert len(projected) == 1
    assert projected[0]["registered_at"] == "2026-10-21T08:00:00Z"
    assert "timestamp" not in projected[0]
    assert diagnostics["timestamp_basis_counts"]["NO_SOURCE_EVENT_TIMESTAMP"] == 1


def test_existing_semantic_registry_records_are_merged_and_deduplicated():
    existing = {
        "canonical_evidence_id": "registry-001",
        "evidence_id": "evidence-record:registry-001",
        "evidence_type": "evidence_record",
        "origin": "REGISTRY_DERIVED",
        "existing_annotation": "preserve-me",
    }
    evidence = {
        "evidence_record": (existing,),
        "EVIDENCE_RECORD": (),
    }
    registry_records = (
        {
            "canonical_evidence_id": "registry-001",
            "workspace_id": 1,
            "evidence_type": "DOCUMENT",
            "registered_at": "2026-11-02T04:00:00Z",
            "metadata": {},
        },
        {
            "canonical_evidence_id": "registry-002",
            "workspace_id": 1,
            "evidence_type": "DOCUMENT",
            "registered_at": "2026-11-02T04:05:00Z",
            "metadata": {},
        },
    )

    projected, diagnostics = (
        ClaimMaterializationService._project_due_diligence_evidence_records(
            evidence=evidence,
            registry_records=registry_records,
            workspace_id=1,
            claim_id=56,
            version_number=1,
        )
    )

    assert len(projected) == 2
    assert projected[0] is existing
    assert projected[0]["existing_annotation"] == "preserve-me"
    assert projected[1]["canonical_evidence_id"] == "registry-002"
    assert "EVIDENCE_RECORD" not in evidence
    assert diagnostics["duplicate_registry_id_count"] == 1


def test_registry_records_from_another_workspace_are_not_projected():
    evidence = {"evidence_record": ()}
    registry_records = (
        {
            "canonical_evidence_id": "foreign-registry-row",
            "workspace_id": 2,
            "evidence_type": "DOCUMENT",
            "metadata": {},
        },
    )

    projected, diagnostics = (
        ClaimMaterializationService._project_due_diligence_evidence_records(
            evidence=evidence,
            registry_records=registry_records,
            workspace_id=1,
            claim_id=56,
            version_number=1,
        )
    )

    assert projected == ()
    assert diagnostics["skipped_workspace_mismatch_count"] == 1


def test_projected_registry_row_matches_due_diligence_evidence_record_requirement():
    evidence = {"evidence_record": ()}
    registry_records = (
        {
            "canonical_evidence_id": "registry-period-row",
            "workspace_id": 1,
            "evidence_type": "SOURCE_METRIC",
            "registered_at": "2026-11-02T04:00:00Z",
            "source_metric_period_start": "2026-10-01",
            "source_metric_period_end": "2026-10-31",
            "metadata": {
                "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "institutional_source_connection_id": "iec-connection-01",
                "institutional_source_environment": "PRODUCTION",
            },
        },
    )
    projected, _diagnostics = (
        ClaimMaterializationService._project_due_diligence_evidence_records(
            evidence=evidence,
            registry_records=registry_records,
            workspace_id=1,
            claim_id=56,
            version_number=1,
        )
    )
    requirement = _due_diligence_evidence_record_requirement()
    resolver = ClaimEvidenceEligibilityResolver()
    scope = ClaimScope(
        period_start="2026-10-01",
        period_end="2026-10-31",
    )

    assert resolver._match_requirements(
        projected[0],
        (requirement,),
        claim_type=ClaimType.DUE_DILIGENCE,
        claim_scope=scope,
    ) == (requirement,)
    assert resolver._scope_exclusion_reason(projected[0], scope) is None


def test_projected_registry_evidence_is_counted_in_eligible_evidence_record_bucket():
    evidence = {"evidence_record": ()}
    raw_records = (
        {
            "canonical_evidence_id": "registry-eligible-evidence-record",
            "workspace_id": 1,
            "evidence_type": "DOCUMENT",
            "registered_at": "2026-11-02T04:00:00Z",
            "document_date": "2026-10-15",
            "metadata": {
                "document_class": "INSTITUTIONAL",
                "verification_status": "VERIFIED",
            },
        },
    )
    projected, _diagnostics = (
        ClaimMaterializationService._project_due_diligence_evidence_records(
            evidence=evidence,
            registry_records=raw_records,
            workspace_id=1,
            claim_id=56,
            version_number=1,
        )
    )
    result = ClaimEvidenceEligibilityResolver().resolve(
        claim_type=ClaimType.DUE_DILIGENCE,
        scope=ClaimScope(
            period_start="2026-10-01",
            period_end="2026-10-31",
        ),
        registry_context={
            "evidence": {"evidence_record": projected},
            "metadata": {},
            "records": (),
        },
    )

    # Document issue date is a source-authored temporal basis, distinct from
    # Registry registration time. The resulting semantic class is stored in
    # the resolver's canonical plural bucket.
    assert projected[0]["timestamp"] == "2026-10-15"
    assert len(result.eligible_evidence.get("evidence_records", ())) == 1
    assert "EVIDENCE_RECORD" in result.matched_requirement_keys
    assert "EVIDENCE_RECORD" not in result.missing_required_requirements


def test_due_diligence_diagnostic_counts_plural_eligibility_bucket():
    collections = {
        "evidence_records": ({"canonical_evidence_id": "registry-001"},),
        "source_metrics": ({"canonical_evidence_id": "metric-001"},),
    }
    assert ClaimMaterializationService._count_semantic_evidence_bucket(
        collections, "EVIDENCE_RECORD"
    ) == 1


def test_registry_wrapper_retains_iec_source_scope_classification():
    wrapper = {
        "evidence_type": "EVIDENCE_RECORD",
        "registry_evidence_type": "SOURCE_METRIC",
        "institutional_source_connection_id": "iec-connection-01",
        "institutional_source_environment": "PRODUCTION",
    }

    assert ClaimEvidenceEligibilityResolver._is_institutional_source_object(
        wrapper
    ) is True


def test_projected_iec_registry_record_obeys_connection_scope_boundary():
    from app.services.claim_operations_v2.models import (
        ScopeBoundary,
        ScopeBoundaryType,
        ScopeInclusionMode,
    )

    evidence = {"evidence_record": ()}
    raw_records = (
        {
            "canonical_evidence_id": "registry-connection-bound",
            "workspace_id": 1,
            "evidence_type": "SOURCE_METRIC",
            "source_metric_period_start": "2026-10-01",
            "source_metric_period_end": "2026-10-31",
            "metadata": {
                "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "institutional_source_connection_id": "iec-connection-01",
                "institutional_source_environment": "PRODUCTION",
            },
        },
    )
    projected, _diagnostics = (
        ClaimMaterializationService._project_due_diligence_evidence_records(
            evidence=evidence,
            registry_records=raw_records,
            workspace_id=1,
            claim_id=56,
            version_number=1,
        )
    )
    resolver = ClaimEvidenceEligibilityResolver()
    requirement = _due_diligence_evidence_record_requirement()
    allowed_scope = ClaimScope(
        period_start="2026-10-01",
        period_end="2026-10-31",
        boundaries=(
            ScopeBoundary(
                boundary_type=ScopeBoundaryType.INSTITUTIONAL_SOURCE_CONNECTION,
                mode=ScopeInclusionMode.INCLUDE,
                values=("iec-connection-01",),
            ),
        ),
    )
    denied_scope = ClaimScope(
        period_start="2026-10-01",
        period_end="2026-10-31",
        boundaries=(
            ScopeBoundary(
                boundary_type=ScopeBoundaryType.INSTITUTIONAL_SOURCE_CONNECTION,
                mode=ScopeInclusionMode.INCLUDE,
                values=("another-connection",),
            ),
        ),
    )

    assert resolver._match_requirements(
        projected[0],
        (requirement,),
        claim_type=ClaimType.DUE_DILIGENCE,
        claim_scope=allowed_scope,
    ) == (requirement,)
    assert resolver._scope_exclusion_reason(projected[0], allowed_scope) is None
    assert resolver._scope_exclusion_reason(
        projected[0], denied_scope
    ) == "OUTSIDE_INSTITUTIONAL_SOURCE_CONNECTION_SCOPE"


def test_unmapped_or_unverified_metric_is_not_reclassified_as_a_verified_metric():
    evidence = {"evidence_record": ()}
    registry_records = (
        {
            "canonical_evidence_id": "registry-metric-raw",
            "workspace_id": 1,
            "evidence_type": "SOURCE_METRIC",
            "source_metric_value": 0,
            "source_metric_key": "dd_remediation_overdue_count",
            "registered_at": "2026-11-02T04:00:00Z",
            "source_metric_period_start": "2026-10-21T07:28:00+03:00",
            "source_metric_period_end": "2026-10-21T07:28:00+03:00",
            "metadata": {
                "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "institutional_source_connection_id": "iec-connection-01",
                "institutional_source_environment": "TEST",
                "verification_status": "NOT_ESTABLISHED",
            },
        },
    )

    projected, _diagnostics = (
        ClaimMaterializationService._project_due_diligence_evidence_records(
            evidence=evidence,
            registry_records=registry_records,
            workspace_id=1,
            claim_id=56,
            version_number=1,
        )
    )

    assert projected[0]["evidence_type"] == "evidence_record"
    assert projected[0]["_ttl_dd_registry_projection"] is True
    assert projected[0]["registry_evidence_type"] == "SOURCE_METRIC"
    # The generic EVIDENCE_RECORD wrapper is an identity/scope reference, not
    # a second copy of the source metric value. The original value remains in
    # the Registry-owned SOURCE_METRIC object.
    assert "source_metric_value" not in projected[0]
    assert projected[0]["metadata"]["verification_status"] == "NOT_ESTABLISHED"
    # The projection establishes that a durable Registry object exists. It does
    # not rewrite the source metric's verification state or map it to another
    # semantic requirement.


def test_registry_loader_projects_due_diligence_rows_before_stripping_raw_records(monkeypatch):
    from app.services.claim_operations_v2 import claim_materialization as module

    raw_records = (
        {
            "canonical_evidence_id": "registry-loader-001",
            "workspace_id": 1,
            "evidence_type": "SOURCE_METRIC",
            "registered_at": "2026-11-02T04:00:00Z",
            "source_metric_period_start": "2026-10-01",
            "source_metric_period_end": "2026-10-31",
            "source_metric_reported_at": "2026-10-31T23:00:00Z",
            "metadata": {
                "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "acquisition_type": "INSTITUTIONAL_SOURCE",
                "institutional_source_connection_id": "iec-connection-01",
                "institutional_source_environment": "PRODUCTION",
                "verification_status": "NOT_ESTABLISHED",
                "private_unused_payload": {"large": "do-not-copy"},
            },
            "canonical_payload": {
                "identity": {"evidence_hash": "sha256:abc", "private_payload": "do-not-copy"},
                "custom_fields": {"source_metric": {"metric_key": "dd_readiness", "value": 1}},
            },
            "provenance_payload": {"source_engine": "IEC", "private_payload": "do-not-copy"},
        },
        {
            "canonical_evidence_id": "registry-loader-002",
            "workspace_id": 1,
            "evidence_type": "GOVERNANCE_DOCUMENT",
            "registered_at": "2026-11-02T04:05:00Z",
            "document_date": "2026-10-15",
            "metadata": {"document_class": "GOVERNANCE"},
        },
    )

    def fake_loader(workspace_id, **kwargs):
        assert workspace_id == 1
        return {
            "records": raw_records,
            "evidence": {"evidence_record": (), "source_metric": ()},
            "metadata": {},
            "source_snapshot_id": "registry-snapshot-56-v1",
            "provenance": {},
        }

    monkeypatch.setattr(module, "get_v2_claim_registry_context", fake_loader)
    context = ClaimMaterializationService._load_registry_context(
        workspace_id=1,
        claim_id=56,
        version_number=1,
        claim_type=ClaimType.DUE_DILIGENCE,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        preserve_order=False,
    )

    assert "records" not in context
    projected = context["evidence"]["evidence_record"]
    assert len(projected) == 2
    assert {item["canonical_evidence_id"] for item in projected} == {
        "registry-loader-001",
        "registry-loader-002",
    }
    assert projected[0]["institutional_source_connection_id"] == "iec-connection-01"
    assert projected[0]["institutional_source_environment"] == "PRODUCTION"
    assert projected[0]["metadata"]["verification_status"] == "NOT_ESTABLISHED"
    assert projected[0]["registered_at"] == "2026-11-02T04:00:00Z"
    assert projected[0]["timestamp"] == "2026-10-31T23:00:00Z"
    assert "canonical_payload" not in projected[0]
    assert "provenance_payload" not in projected[0]
    assert "registry_record" not in projected[0]
    assert "private_unused_payload" not in projected[0]["metadata"]
    assert "private_payload" not in repr(projected[0])

    diagnostics = context["metadata"]["due_diligence_evidence_record_projection"]
    assert diagnostics["projection_source"] == "CLAIM_SCOPED_REGISTRY_FETCH"
    assert diagnostics["registry_fetch_returned_record_count"] == 2
    assert diagnostics["registry_records_received"] == 2
    assert diagnostics["registry_records_projected"] == 2
    assert diagnostics["evidence_record_count"] == 2


def test_due_diligence_augment_preserves_loader_projection_diagnostics():
    class FakeClaimService:
        def list_claims_for_types(self, *, workspace_id, claim_types):
            assert workspace_id == 1
            return ()

        def load_claim_snapshot_projections(self, *, workspace_id, claim_versions):
            assert workspace_id == 1
            assert claim_versions == ()
            return {}

    projected = (
        {
            "canonical_evidence_id": "registry-loader-001",
            "evidence_id": "registry-loader-001",
            "evidence_type": "evidence_record",
            "workspace_id": 1,
            "origin": "REGISTRY_DERIVED",
        },
    )
    original_diagnostics = {
        "projection_source": "CLAIM_SCOPED_REGISTRY_FETCH",
        "registry_fetch_returned_record_count": 5785,
        "registry_records_received": 5785,
        "registry_records_projected": 5785,
        "evidence_record_count": 5785,
    }
    result = ClaimMaterializationService._augment_due_diligence_cross_pillar_context(
        registry_context={
            "evidence": {"evidence_record": projected},
            "metadata": {
                "due_diligence_evidence_record_projection": original_diagnostics,
            },
            # The raw Registry records are deliberately absent after the loader
            # has built the bounded evidence-record projection.
        },
        workspace_id=1,
        claim_id=56,
        version_number=1,
        claim_service=FakeClaimService(),
    )

    assert result["evidence"]["evidence_record"] == projected
    # Loader diagnostics are immutable facts about the Registry fetch/projection.
    # The augmenter's local collection length is reported separately and must
    # never overwrite the loader's original counts.
    assert result["metadata"]["due_diligence_evidence_record_projection"] == original_diagnostics
    augmentation = result["metadata"]["due_diligence_evidence_record_augmentation"]
    assert augmentation["loader_evidence_record_count"] == 5785
    assert augmentation["evidence_record_count_received"] == 1
    assert augmentation["count_matches_loader_projection"] is False


def test_due_diligence_loader_projection_survives_full_augmentation_handoff(monkeypatch):
    from app.services.claim_operations_v2 import claim_materialization as module

    raw_records = (
        {
            "canonical_evidence_id": "registry-handoff-001",
            "workspace_id": 1,
            "evidence_type": "DOCUMENT",
            "registered_at": "2026-11-02T04:00:00Z",
            "document_date": "2026-10-15",
            "metadata": {"document_class": "INSTITUTIONAL"},
        },
        {
            "canonical_evidence_id": "registry-handoff-002",
            "workspace_id": 1,
            "evidence_type": "SOURCE_METRIC",
            "registered_at": "2026-11-02T04:05:00Z",
            "source_metric_period_start": "2026-10-01",
            "source_metric_period_end": "2026-10-31",
            "source_metric_reported_at": "2026-10-31T23:00:00Z",
            "metadata": {
                "source_adapter_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                "institutional_source_connection_id": "iec-connection-01",
                "institutional_source_environment": "PRODUCTION",
            },
        },
    )

    def fake_loader(workspace_id, **kwargs):
        assert workspace_id == 1
        return {
            "records": raw_records,
            "evidence": {"evidence_record": ()},
            "metadata": {},
            "source_snapshot_id": "registry-snapshot-handoff",
            "provenance": {},
        }

    monkeypatch.setattr(module, "get_v2_claim_registry_context", fake_loader)
    loaded = ClaimMaterializationService._load_registry_context(
        workspace_id=1,
        claim_id=56,
        version_number=1,
        claim_type=ClaimType.DUE_DILIGENCE,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        preserve_order=False,
    )

    class FakeClaimService:
        def list_claims_for_types(self, *, workspace_id, claim_types):
            assert workspace_id == 1
            assert tuple(claim_types) == (
                ClaimType.IDENTITY,
                ClaimType.FINANCIAL,
                ClaimType.TRADING,
                ClaimType.RISK,
                ClaimType.GOVERNANCE,
            )
            return ()

        def load_claim_snapshot_projections(self, *, workspace_id, claim_versions):
            assert workspace_id == 1
            assert claim_versions == ()
            return {}

    augmented = ClaimMaterializationService._augment_due_diligence_cross_pillar_context(
        registry_context=loaded,
        workspace_id=1,
        claim_id=56,
        version_number=1,
        claim_service=FakeClaimService(),
    )

    projected = augmented["evidence"]["evidence_record"]
    assert len(projected) == 2
    assert {item["canonical_evidence_id"] for item in projected} == {
        "registry-handoff-001",
        "registry-handoff-002",
    }
    loader_diagnostics = augmented["metadata"]["due_diligence_evidence_record_projection"]
    assert loader_diagnostics["registry_fetch_returned_record_count"] == 2
    assert loader_diagnostics["registry_records_received"] == 2
    assert loader_diagnostics["registry_records_projected"] == 2
    assert loader_diagnostics["evidence_record_count"] == 2
    augmentation = augmented["metadata"]["due_diligence_evidence_record_augmentation"]
    assert augmentation["loader_evidence_record_count"] == 2
    assert augmentation["evidence_record_count_received"] == 2
    assert augmentation["count_matches_loader_projection"] is True


def test_period_materialization_diagnostic_distinguishes_period_bounds_from_stale_as_of_anchor():
    # The code-level contract is captured by the resolver itself: PERIOD uses
    # ClaimScope.period_start/period_end and ignores temporal_scope.as_of_date.
    from app.services.claim_operations_v2.evidence_eligibility import (
        ClaimEvidenceEligibilityResolver,
    )

    summary = ClaimEvidenceEligibilityResolver._temporal_scope_summary(
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        temporal_scope={"mode": "PERIOD", "as_of_date": "2026-11-21"},
    )
    assert summary["mode"] == "PERIOD"
    assert summary["period_start"] == "2026-10-01"
    assert summary["period_end"] == "2026-10-31"
    assert summary["resolution"] == "RESOLVED"



def _dd_alias_requirement_profile():
    return EvidenceRequirementProfile(
        claim_type=ClaimType.DUE_DILIGENCE,
        requirements=(
            EvidenceRequirement(
                evidence_type="SUPPORTING_DOCUMENT",
                level=EvidenceRequirementLevel.SUPPORTING,
                role=EvidenceRole.SUPPORTING,
                origin=EvidenceOrigin.REGISTRY_DERIVED,
                coverage_required=False,
            ),
            EvidenceRequirement(
                evidence_type="EVIDENCE_RECORD",
                level=EvidenceRequirementLevel.REQUIRED,
                role=EvidenceRole.PRIMARY,
                origin=EvidenceOrigin.REGISTRY_DERIVED,
                coverage_required=True,
            ),
        ),
    )


def _dd_registry_alias_pair(*, native_timestamp="2026-10-15T12:00:00Z", native_workspace_id=1, wrapper_workspace_id=1):
    native = {
        "evidence_id": "registry-alias-001",
        "canonical_evidence_id": "registry-alias-001",
        "workspace_id": native_workspace_id,
        "evidence_type": "SUPPORTING_DOCUMENT",
        "origin": "REGISTRY_DERIVED",
        "source_engine": "EVIDENCE_REGISTRY_V2",
        "timestamp": native_timestamp,
    }
    wrapper = {
        "evidence_id": "registry-alias-001",
        "canonical_evidence_id": "registry-alias-001",
        "registry_evidence_id": "registry-alias-001",
        "registry_evidence_type": "SUPPORTING_DOCUMENT",
        "evidence_type": "EVIDENCE_RECORD",
        "_ttl_dd_registry_projection": True,
        "origin": "REGISTRY_DERIVED",
        "source_engine": "EVIDENCE_REGISTRY_V2",
        "workspace_id": wrapper_workspace_id,
        "claim_id": 56,
        "version_number": 1,
    }
    return native, wrapper


def test_projected_registry_row_keeps_registry_identity_when_source_fields_name_iec_engine():
    evidence = {"evidence_record": ()}
    raw_registry_record = {
        "canonical_evidence_id": "registry-identity-001",
        "workspace_id": 1,
        "evidence_type": "SUPPORTING_DOCUMENT",
        "origin": "ACQUISITION",
        "source_engine": "IEC_ACQUISITION_ENGINE",
        "source_system": "MERIDIAN_CROWN_IEC",
        "timestamp": "2026-10-15T12:00:00Z",
        "metadata": {"document_class": "INSTITUTIONAL"},
    }
    projected, _diagnostics = (
        ClaimMaterializationService._project_due_diligence_evidence_records(
            evidence=evidence,
            registry_records=(raw_registry_record,),
            workspace_id=1,
            claim_id=56,
            version_number=1,
        )
    )

    wrapper = projected[0]
    assert wrapper["origin"] == "REGISTRY_DERIVED"
    assert wrapper["source_engine"] == "EVIDENCE_REGISTRY_V2"
    assert wrapper["source_system"] == "EVIDENCE_REGISTRY_V2"
    assert wrapper["source_native_origin"] == "ACQUISITION"
    assert wrapper["source_native_engine"] == "IEC_ACQUISITION_ENGINE"
    assert wrapper["source_native_system"] == "MERIDIAN_CROWN_IEC"
    assert wrapper["_ttl_dd_registry_projection"] is True

    native = {
        "evidence_id": "registry-identity-001",
        "canonical_evidence_id": "registry-identity-001",
        "workspace_id": 1,
        "evidence_type": "SUPPORTING_DOCUMENT",
        "origin": "REGISTRY_DERIVED",
        "source_engine": "EVIDENCE_REGISTRY_V2",
        "timestamp": "2026-10-15T12:00:00Z",
    }
    result = ClaimEvidenceEligibilityResolver().resolve(
        claim_type=ClaimType.DUE_DILIGENCE,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={
            "evidence": {
                "supporting_document": (native,),
                "evidence_record": projected,
            },
            "metadata": {"workspace_id": 1},
        },
        requirement_profile=_dd_alias_requirement_profile(),
    )
    alias_diagnostics = result.metadata["registry_projection_alias_diagnostics"]
    assert alias_diagnostics["projection_wrappers_seen"] == 1
    assert alias_diagnostics["projection_native_identity_intersections"] == 1
    assert alias_diagnostics["eligible_native_registry_objects_indexed"] == 1
    assert alias_diagnostics["eligible_aliases_created"] == 1
    assert "EVIDENCE_RECORD" not in result.missing_required_requirements


def test_dd_evidence_record_alias_inherits_only_exact_eligible_native_registry_record():
    native, wrapper = _dd_registry_alias_pair()
    # ACQUISITION is a valid native Registry origin for this supporting record.
    # The alias inherits only after the native resolver marks this object eligible.
    native["origin"] = "REGISTRY_DERIVED"
    native["source_engine"] = "EVIDENCE_REGISTRY_V2"
    result = ClaimEvidenceEligibilityResolver().resolve(
        claim_type=ClaimType.DUE_DILIGENCE,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={
            # Put the wrapper first deliberately: the resolver must still assess
            # native records before their semantic EVIDENCE_RECORD aliases.
            "evidence": {
                "evidence_record": (wrapper,),
                "supporting_document": (native,),
            },
            "metadata": {"workspace_id": 1},
        },
        requirement_profile=_dd_alias_requirement_profile(),
    )

    assert "EVIDENCE_RECORD" not in result.missing_required_requirements
    assert len(result.eligible_evidence.get("evidence_records", ())) == 1
    alias_record = next(
        record for record in result.records
        if record.metadata.get("registry_projection_alias") is True
    )
    assert alias_record.eligible is True
    assert alias_record.matched_requirements == ("EVIDENCE_RECORD",)
    assert alias_record.metadata["native_evidence_id"] == "registry-alias-001"
    assert alias_record.metadata["native_matched_requirements"] == ("SUPPORTING_DOCUMENT",)

    # The wrapper is a requirement-level view, not a second Registry object.
    assert result.counts["registered"] == 1
    assert result.counts["mapped"] == 1
    assert result.counts["eligible"] == 1
    assert result.metadata["registry_projection_alias_diagnostics"]["eligible_aliases_created"] == 1


def test_dd_evidence_record_alias_does_not_inherit_from_out_of_period_native_record():
    native, wrapper = _dd_registry_alias_pair(native_timestamp="2026-09-30T23:59:00Z")
    result = ClaimEvidenceEligibilityResolver().resolve(
        claim_type=ClaimType.DUE_DILIGENCE,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={
            "evidence": {
                "supporting_document": (native,),
                "evidence_record": (wrapper,),
            },
            "metadata": {"workspace_id": 1},
        },
        requirement_profile=_dd_alias_requirement_profile(),
    )

    assert "EVIDENCE_RECORD" in result.missing_required_requirements
    assert not result.eligible_evidence.get("evidence_records", ())
    assert result.metadata["registry_projection_alias_diagnostics"]["eligible_aliases_created"] == 0
    wrapper_record = next(
        record for record in result.records
        if record.metadata.get("registry_projection_wrapper") is True
    )
    assert wrapper_record.eligible is False
    assert "OUTSIDE_TEMPORAL_SCOPE" in wrapper_record.excluded_reasons or "TIMESTAMP_REQUIRED_FOR_CLAIM_SCOPE" in wrapper_record.excluded_reasons


def test_dd_evidence_record_alias_rejects_workspace_identity_mismatch():
    native, wrapper = _dd_registry_alias_pair(native_workspace_id=2, wrapper_workspace_id=1)
    result = ClaimEvidenceEligibilityResolver().resolve(
        claim_type=ClaimType.DUE_DILIGENCE,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={
            "evidence": {
                "supporting_document": (native,),
                "evidence_record": (wrapper,),
            },
            "metadata": {"workspace_id": 1},
        },
        requirement_profile=_dd_alias_requirement_profile(),
    )

    assert "EVIDENCE_RECORD" in result.missing_required_requirements
    assert result.metadata["registry_projection_alias_diagnostics"]["workspace_mismatch_rejections"] == 1
    assert result.metadata["registry_projection_alias_diagnostics"]["eligible_aliases_created"] == 0


def test_dd_evidence_record_alias_rejects_exact_id_with_registry_type_mismatch():
    native, wrapper = _dd_registry_alias_pair()
    wrapper["registry_evidence_type"] = "ACCOUNT"
    result = ClaimEvidenceEligibilityResolver().resolve(
        claim_type=ClaimType.DUE_DILIGENCE,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={
            "evidence": {
                "supporting_document": (native,),
                "evidence_record": (wrapper,),
            },
            "metadata": {"workspace_id": 1},
        },
        requirement_profile=_dd_alias_requirement_profile(),
    )
    assert "EVIDENCE_RECORD" in result.missing_required_requirements
    assert result.metadata["registry_projection_alias_diagnostics"]["eligible_aliases_created"] == 0


def test_dd_alias_prefers_canonical_registry_id_when_native_has_legacy_registry_alias():
    native, wrapper = _dd_registry_alias_pair()
    # A legacy top-level registry_evidence_id may refer to a different internal
    # alias. The canonical_evidence_id is the durable Registry primary identity
    # shared by the native row and the projection wrapper.
    native["registry_evidence_id"] = "legacy-native-alias-999"
    result = ClaimEvidenceEligibilityResolver().resolve(
        claim_type=ClaimType.DUE_DILIGENCE,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={
            "evidence": {
                "supporting_document": (native,),
                "evidence_record": (wrapper,),
            },
            "metadata": {"workspace_id": 1},
        },
        requirement_profile=_dd_alias_requirement_profile(),
    )
    assert "EVIDENCE_RECORD" not in result.missing_required_requirements
    assert result.metadata["registry_projection_alias_diagnostics"]["eligible_aliases_created"] == 1
    assert result.metadata["registry_projection_alias_diagnostics"]["identity_match_field_pairs"]


def test_dd_eligible_cross_pillar_claim_cannot_back_registry_evidence_record_alias():
    native, wrapper = _dd_registry_alias_pair()
    native.update({
        "evidence_id": "claim:1:52:1",
        "canonical_evidence_id": "claim:1:52:1",
        "evidence_type": "IDENTITY_CLAIM",
        "origin": "CROSS_PILLAR",
        "source_engine": "UCS_CLAIM_OPERATIONS",
    })
    wrapper.update({
        "evidence_id": "claim:1:52:1",
        "canonical_evidence_id": "claim:1:52:1",
        "registry_evidence_id": "claim:1:52:1",
        "registry_evidence_type": "IDENTITY_CLAIM",
    })
    profile = EvidenceRequirementProfile(
        claim_type=ClaimType.DUE_DILIGENCE,
        requirements=(
            EvidenceRequirement(
                evidence_type="IDENTITY_CLAIM",
                level=EvidenceRequirementLevel.REQUIRED,
                role=EvidenceRole.PRIMARY,
                origin=EvidenceOrigin.CROSS_PILLAR,
                coverage_required=True,
            ),
            EvidenceRequirement(
                evidence_type="EVIDENCE_RECORD",
                level=EvidenceRequirementLevel.REQUIRED,
                role=EvidenceRole.PRIMARY,
                origin=EvidenceOrigin.REGISTRY_DERIVED,
                coverage_required=True,
            ),
        ),
    )
    result = ClaimEvidenceEligibilityResolver().resolve(
        claim_type=ClaimType.DUE_DILIGENCE,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={
            "evidence": {
                "identity_claim": (native,),
                "evidence_record": (wrapper,),
            },
            "metadata": {"workspace_id": 1},
        },
        requirement_profile=profile,
    )
    diagnostics = result.metadata["registry_projection_alias_diagnostics"]
    assert diagnostics["eligible_non_registry_objects_ignored"] == 1
    assert diagnostics["eligible_aliases_created"] == 0
    assert "EVIDENCE_RECORD" in result.missing_required_requirements


def test_registry_projection_alias_logic_is_disabled_for_non_due_diligence_claims():
    wrapper = {
        "evidence_id": "registry-alias-non-dd",
        "canonical_evidence_id": "registry-alias-non-dd",
        "registry_evidence_id": "registry-alias-non-dd",
        "registry_evidence_type": "SUPPORTING_DOCUMENT",
        "evidence_type": "EVIDENCE_RECORD",
        "origin": "REGISTRY_DERIVED",
        "source_engine": "EVIDENCE_REGISTRY_V2",
        "workspace_id": 1,
        "timestamp": "2026-10-15T12:00:00Z",
    }
    result = ClaimEvidenceEligibilityResolver().resolve(
        claim_type=ClaimType.TRANSPARENCY,
        scope=ClaimScope(period_start="2026-10-01", period_end="2026-10-31"),
        registry_context={"evidence": {"evidence_record": (wrapper,)}, "metadata": {"workspace_id": 1}},
    )

    assert "registry_projection_alias_diagnostics" in result.metadata
    assert result.metadata["registry_projection_alias_diagnostics"]["enabled"] is False
    assert result.metadata["registry_projection_alias_diagnostics"]["eligible_aliases_created"] == 0
