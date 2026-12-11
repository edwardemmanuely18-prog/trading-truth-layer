from __future__ import annotations

from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.services.claim_operations_v2.models import CanonicalSnapshotBundle, ObservedEvidenceScope
from app.services.claim_operations_v2.claim_service import (
    SQLAlchemyUCSApplicationPersistence,
    _PUBLIC_CLAIM_DIRECTORY_PROJECTION_VERSION,
    _PUBLIC_CLAIM_DIRECTORY_PROJECTION_CONTRACT,
    _PUBLIC_CLAIM_DIRECTORY_PROJECTION_MAX_BYTES,
    _PUBLIC_CLAIM_DIRECTORY_SCOPE_FIELDS,
    _build_public_claim_directory_projection,
    _TI_PROJECTION_STORAGE_CONTRACT,
    _TI_PROJECTION_VERSION,
    _TI_WORKSPACE_ANALYTICS_FIELDS,
    _TI_WORKSPACE_PERFORMANCE_FIELDS,
    _build_ti_projection_manifest,
    _build_ti_v13_materialized_projection_envelope,
    _compact_source_metric_inventory_for_ti_projection,
    _workspace_ti_projection_from_row,
    _workspace_ti_projection_jsonb_columns,
)


def test_v13_manifest_is_bounded_and_points_to_canonical_bundle() -> None:
    inventory = {
        "status": "AVAILABLE",
        "contract_version": "1",
        "summary": {"source_metric_records": 2},
        "items": [{"native_key": "reported", "value_disclosed": True}],
    }
    manifest = _build_ti_projection_manifest(
        composite_snapshot_id="ucs-v2:61:1:registry",
        generated_at="2026-11-20T00:00:00Z",
        analytics_available=True,
        source_metric_inventory=inventory,
        verification={"verification_state": "VERIFIED"},
        claim_intelligence={"intelligence_summary": "bounded"},
    )

    assert manifest["projection_version"] == _TI_PROJECTION_VERSION == 13
    assert manifest["storage_contract"] == _TI_PROJECTION_STORAGE_CONTRACT
    assert manifest["canonical_source"] == "bundle_json"
    assert manifest["analytics_available"] is True
    assert manifest["source_metric_inventory"] == inventory
    assert manifest["verification"]["verification_state"] == "VERIFIED"
    assert manifest["claim_intelligence"]["intelligence_summary"] == "bounded"

    # Large canonical structures must not be duplicated in the manifest.
    forbidden = {
        "analytics",
        "trust_intelligence",
        "elite_analytics",
        "canonical_state",
        "subdomains",
        "pillar_intelligence",
        "pillar_relationships",
        "dependency_manifest",
    }
    assert forbidden.isdisjoint(manifest.keys())


def test_source_metric_inventory_manifest_keeps_disclosure_boundary() -> None:
    compact = _compact_source_metric_inventory_for_ti_projection(
        {
            "contract_version": "inventory-v1",
            "summary": {"source_metric_records": 2, "unapproved_extra": 99},
            "items": [
                {
                    "native_key": "disclosed_metric",
                    "value_disclosed": True,
                    "source_reported_value": 12.5,
                },
                {
                    "native_key": "withheld_metric",
                    "value_disclosed": False,
                    "source_reported_value": 99.0,
                },
            ],
        }
    )

    assert compact["items"][0]["source_reported_value"] == 12.5
    assert "source_reported_value" not in compact["items"][1]
    assert "unapproved_extra" not in compact["summary"]
    assert compact["source_reported_not_independently_verified"] is True


def test_workspace_projection_selects_paths_not_whole_jsonb_documents() -> None:
    columns = _workspace_ti_projection_jsonb_columns()
    statement = select(*columns)
    sql = str(statement.compile(dialect=postgresql.dialect()))
    selected_column_names = set(statement.selected_columns.keys())

    expected_count = (
        5
        + len(_TI_WORKSPACE_ANALYTICS_FIELDS)
        + 4
        + len(_TI_WORKSPACE_PERFORMANCE_FIELDS)
    )
    assert len(columns) == expected_count
    assert "ws_ti_analytics_domain_outputs" in sql
    assert "ws_ti_analytics_metrics" in sql
    assert "ws_ti_source_metric_inventory" in sql
    assert "ws_ti_verification" in sql
    assert "ws_ti_claim_intelligence" in sql
    assert "ws_ti_performance_derived_outputs" in sql
    assert "COALESCE" in sql.upper()
    # Inner UNION aliases are not outer result columns.
    assert "bundle_json" not in selected_column_names
    assert "trust_projection_json" not in selected_column_names


def test_workspace_projection_row_preserves_false_empty_and_bounded_values() -> None:
    analytics_values = [
        {},  # domain_outputs: empty mapping remains meaningful
        {},  # domain_output_states
        {},  # domain_output_metadata
        0.0,
        "analytics-v2",
        "registry-1",
        0,
        0,
        0,
        0,
        0,
        0,
        (),
        (),
        (),
        (),  # metrics
        {},  # metric_contexts
        (),
        (),
        None,
        "2026-11-20T00:00:00Z",
    ]
    inventory = {
        "status": "AVAILABLE",
        "items": [{"native_key": "safe", "value_disclosed": True, "source_reported_value": 7}],
    }
    verification = {"available": False, "verification_state": "NOT_ESTABLISHED"}
    claim_intelligence = {}
    performance_values = [False, "tps-v2", 0] + [None] * (len(_TI_WORKSPACE_PERFORMANCE_FIELDS) - 3)
    row = (
        31,
        2,
        "snapshot-31-2",
        "2026-11-20T00:00:00Z",
        False,
        *analytics_values,
        inventory,
        verification,
        claim_intelligence,
        13,
        *performance_values,
    )

    key, projection = _workspace_ti_projection_from_row(row)

    assert key == (31, 2)
    assert projection["analytics"]["available"] is False
    assert projection["analytics"]["domain_outputs"] == {}
    assert projection["analytics"]["analytical_coverage_ratio"] == 0.0
    assert projection["analytics"]["source_metric_inventory"] == inventory
    assert projection["analytics"]["performance"]["available"] is False
    assert projection["analytics"]["performance"]["trade_count"] == 0
    assert projection["verification"] == verification
    assert projection["claim_intelligence"] == {}
    assert projection["projection_version"] == 13


def test_v13_materialized_envelope_restores_elite_and_subdomain_fallbacks() -> None:
    manifest = {"projection_version": 13}
    canonical_ti = {
        "state": "LIMITED",
        "elite_analytics": {},
        "subdomains": {},
        "canonical_state": {"state": "LIMITED"},
        "pillar_intelligence": {"RISK": {"state": "OBSERVED"}},
        "pillar_relationships": ({"source": "RISK", "target": "TRADING"},),
        "dependency_manifest": {"required_count": 11},
        "temporal_context": {"mode": "PERIOD"},
    }
    fallback = {
        "graph_summary": {"nodes": 11},
        "subdomains": {"TI-01": {"state": "ESTABLISHED"}},
    }

    envelope = _build_ti_v13_materialized_projection_envelope(
        manifest=manifest,
        canonical_trust_intelligence=canonical_ti,
        elite_fallback=fallback,
    )

    assert envelope is not None
    assert envelope["projection_version"] == 13
    assert envelope["trust_intelligence"]["elite_analytics"] == {
        "graph_summary": {"nodes": 11}
    }
    assert envelope["trust_intelligence"]["subdomains"] == fallback["subdomains"]
    assert envelope["canonical_state"] == canonical_ti["canonical_state"]
    assert envelope["pillar_intelligence"] == canonical_ti["pillar_intelligence"]
    assert envelope["pillar_relationships"] == canonical_ti["pillar_relationships"]


def test_v13_materialized_envelope_does_not_override_existing_canonical_values() -> None:
    canonical_ti = {
        "elite_analytics": {"graph_summary": {"nodes": 5}},
        "subdomains": {"TI-02": {"state": "OBSERVED"}},
        "canonical_state": {"state": "ESTABLISHED"},
    }
    fallback = {
        "graph_summary": {"nodes": 99},
        "subdomains": {"TI-01": {"state": "FALLBACK"}},
    }

    envelope = _build_ti_v13_materialized_projection_envelope(
        manifest={"projection_version": 13},
        canonical_trust_intelligence=canonical_ti,
        elite_fallback=fallback,
    )

    assert envelope is not None
    assert envelope["trust_intelligence"]["elite_analytics"] == canonical_ti["elite_analytics"]
    assert envelope["trust_intelligence"]["subdomains"] == canonical_ti["subdomains"]
    assert envelope["canonical_state"] == canonical_ti["canonical_state"]


def test_v13_materialized_envelope_requires_canonical_ti_mapping() -> None:
    assert _build_ti_v13_materialized_projection_envelope(
        manifest={"projection_version": 13},
        canonical_trust_intelligence=None,
        elite_fallback={"graphs": {}},
    ) is None


def test_public_claim_directory_projection_is_bounded_and_identity_scoped() -> None:
    verification = {
        "available": True,
        "certificate_id": "tvs-cert-101-v3",
        "state": "VERIFIED",
        "band": "A",
        "score": 91,
        "verification_maximum": 100,
        "version": "TVS-4",
        "generated_at": "2026-11-28T08:00:00+00:00",
        "notes": ["TVS source note"],
        "limitations": ["TVS limitation"],
        "component_details": {"large_unused_detail": ["x" * 50000]},
    }
    evidence = {
        "workspace_id": 7,
        "claim_id": 101,
        "version_number": 3,
        "source_snapshot_id": "registry-snapshot-101-v3",
        "evidence_profile": {
            "claim_scoped": True,
            "registered_object_count": 12,
            "evidence_count": 12,
            "evidence_type_count": 5,
            "evidence_types": ["TRADE", "POSITION", "ACCOUNT", "ORDER", "DEAL"],
            "evidence_type_counts": {
                "TRADE": 5, "POSITION": 3, "ACCOUNT": 2, "ORDER": 1, "DEAL": 1
            },
            "evidence_quality": "SUFFICIENT",
            "coverage": {
                "coverage_ratio": 0.9,
                "required_evidence_coverage_ratio": 0.8,
            },
            "requirement_status": {"large_unused_map": {"payload": "x" * 50000}},
            "capabilities": [{"unused_payload": "x" * 50000}],
        },
        "observed_scope": {"source_count": 3, "evidence_count": 12},
        "provenance": {"source_count": 99},
    }
    observed_scope = {
        "period_start": "2026-01-01",
        "period_end": "2026-10-31",
        "asset_classes": ["METALS"],
        "symbols": ["XAUUSD"],
        "strategies": ["STRATEGY-A"],
        "currencies": ["USD"],
        "jurisdictions": ["GB"],
        "evidence_types": ["TRADE", "POSITION"],
        "entity_ids": ["entity-1"],
        "registry_evidence_ids": ["registry-1", "registry-2"],
        "timeline_events": [{"event": "must-not-be-copied"}],
        "timeline_summary": {"event_count": 1},
    }
    payload = {
        "verification": verification,
        "evidence": evidence,
        "observed_scope": observed_scope,
        "trust_intelligence": {"large": "canonical TI remains elsewhere"},
    }

    projection = _build_public_claim_directory_projection(
        workspace_id=7,
        claim_id=101,
        version_number=3,
        composite_snapshot_id="ucs-snapshot-101-v3",
        generated_at="2026-11-28T08:00:00+00:00",
        canonical_payload=payload,
    )

    assert projection["projection_version"] == _PUBLIC_CLAIM_DIRECTORY_PROJECTION_VERSION == 2
    assert projection["projection_contract"] == _PUBLIC_CLAIM_DIRECTORY_PROJECTION_CONTRACT
    assert projection["workspace_id"] == 7
    assert projection["claim_id"] == 101
    assert projection["version_number"] == 3
    assert projection["composite_snapshot_id"] == "ucs-snapshot-101-v3"
    assert projection["certificate_id"] == "tvs-cert-101-v3"
    assert projection["verification"] == {
        "certificate_id": "tvs-cert-101-v3",
        "state": "VERIFIED",
        "band": "A",
        "score": 91,
        "maximum": 100,
        "version": "TVS-4",
        "generated_at": "2026-11-28T08:00:00+00:00",
        "limitations": ["TVS limitation"],
        "notes": ["TVS source note"],
    }
    assert projection["evidence"] == {
        "evidence_count": 12,
        "evidence_type_count": 5,
        "source_count": 3,
        "coverage_ratio": 0.9,
        "required_evidence_coverage_ratio": 0.8,
        "evidence_quality": "SUFFICIENT",
    }
    assert set(projection["observed_scope"]) == set(_PUBLIC_CLAIM_DIRECTORY_SCOPE_FIELDS)
    assert projection["observed_scope"] == {
        key: observed_scope[key] for key in _PUBLIC_CLAIM_DIRECTORY_SCOPE_FIELDS
    }
    assert "trust_intelligence" not in projection
    assert "component_details" not in projection["verification"]
    assert "requirement_status" not in projection["evidence"]
    assert "capabilities" not in projection["evidence"]
    assert len(projection["verification"]) == 9
    assert len(projection["evidence"]) == 6
    assert "timeline_events" not in projection["observed_scope"]
    assert "registry_evidence_ids" not in projection["observed_scope"]

    # The projection builder must not mutate the canonical source payload.
    assert payload["observed_scope"] == observed_scope
    assert payload["verification"] == verification
    assert payload["evidence"] == evidence


def test_public_claim_directory_projection_preserves_missing_evidence_as_null() -> None:
    projection = _build_public_claim_directory_projection(
        workspace_id=7,
        claim_id=101,
        version_number=3,
        composite_snapshot_id="ucs-snapshot-101-v3",
        generated_at="2026-11-28T08:00:00+00:00",
        canonical_payload={"verification": {}, "evidence": None, "observed_scope": {}},
    )

    assert projection["evidence"] == {
        "evidence_count": None,
        "evidence_type_count": None,
        "source_count": None,
        "coverage_ratio": None,
        "required_evidence_coverage_ratio": None,
        "evidence_quality": None,
    }


def test_public_claim_directory_projection_retains_legacy_direct_evidence_summary() -> None:
    projection = _build_public_claim_directory_projection(
        workspace_id=7,
        claim_id=101,
        version_number=3,
        composite_snapshot_id="ucs-snapshot-101-v3",
        generated_at="2026-11-28T08:00:00+00:00",
        canonical_payload={
            "verification": {},
            "evidence": {
                "evidence_count": 6,
                "evidence_type_count": 3,
                "source_count": 2,
                "coverage_ratio": 0.5,
                "required_evidence_coverage_ratio": 0.4,
                "evidence_quality": "PARTIAL",
            },
            "observed_scope": {},
        },
    )

    assert projection["evidence"] == {
        "evidence_count": 6,
        "evidence_type_count": 3,
        "source_count": 2,
        "coverage_ratio": 0.5,
        "required_evidence_coverage_ratio": 0.4,
        "evidence_quality": "PARTIAL",
    }


def test_public_claim_directory_projection_rejects_invalid_identity() -> None:
    payload = {"verification": {}, "evidence": {}, "observed_scope": {}}

    try:
        _build_public_claim_directory_projection(
            workspace_id=0,
            claim_id=101,
            version_number=3,
            composite_snapshot_id="ucs-snapshot-101-v3",
            generated_at=None,
            canonical_payload=payload,
        )
    except ValueError as exc:
        assert "identity must be positive" in str(exc)
    else:
        raise AssertionError("Invalid projection identity was accepted")


def test_public_claim_directory_projection_rejects_missing_snapshot_id() -> None:
    payload = {"verification": {}, "evidence": {}, "observed_scope": {}}

    try:
        _build_public_claim_directory_projection(
            workspace_id=7,
            claim_id=101,
            version_number=3,
            composite_snapshot_id="",
            generated_at=None,
            canonical_payload=payload,
        )
    except ValueError as exc:
        assert "requires composite_snapshot_id" in str(exc)
    else:
        raise AssertionError("Missing snapshot identity was accepted")



def test_snapshot_revision_append_persists_canonical_and_consumer_projections(monkeypatch) -> None:
    captured_append_calls = []
    captured_meter_calls = []

    revision = SimpleNamespace(
        snapshot_revision_id="11111111-1111-4111-8111-111111111111",
        composite_snapshot_id="ucs-v2r:101:3:11111111-1111-4111-8111-111111111111",
    )

    def capture_append(db, **kwargs):
        captured_append_calls.append((db, kwargs))
        return revision

    def capture_meter(db, **kwargs):
        captured_meter_calls.append((db, kwargs))
        return {"recorded": True}

    monkeypatch.setattr(
        "app.services.claim_operations_v2.snapshot_revision_repository.append_snapshot_revision",
        capture_append,
    )

    monkeypatch.setattr(
        "app.services.claim_operations_v2.claim_service.record_successful_claim_materialization",
        capture_meter,
    )

    class FakeSession:
        bind = SimpleNamespace(dialect=postgresql.dialect())

    persistence = SQLAlchemyUCSApplicationPersistence(FakeSession())

    bundle = CanonicalSnapshotBundle(
        evidence={
            "workspace_id": 7,
            "claim_id": 101,
            "version_number": 3,
            "source_snapshot_id": "registry-snapshot-101-v3",
            "evidence_profile": {
                "claim_scoped": True,
                "registered_object_count": 4,
                "evidence_count": 4,
                "evidence_type_count": 2,
                "evidence_types": ["TRADE", "POSITION"],
                "evidence_type_counts": {"TRADE": 3, "POSITION": 1},
                "coverage": {"coverage_ratio": 0.75},
                "evidence_quality": "SUFFICIENT",
            },
            "observed_scope": {"source_count": 1, "evidence_count": 4},
            "provenance": {"source_count": 1},
            "metadata": {"projection_contract": "UCS-V2-EVIDENCE-4.1"},
        },
        verification={
            "certificate_id": "tvs-cert-101-v3",
            "verification_state": "VERIFIED",
            "verification_band": "A",
            "verification_score": 91,
            "verification_maximum": 100,
        },
        observed_scope=ObservedEvidenceScope(
            period_start="2026-01-01",
            period_end="2026-10-31",
            asset_classes=("METALS",),
            symbols=("XAUUSD",),
            strategies=("STRATEGY-A",),
            currencies=("USD",),
            jurisdictions=("GB",),
            evidence_types=("TRADE", "POSITION"),
            registry_evidence_ids=("large-id-list-is-not-copied",),
        ),
        trust_intelligence={"canonical_ti_value": {"state": "UNCHANGED"}},
        composite_snapshot_id="ucs-snapshot-101-v3",
        generated_at="2026-11-28T08:00:00+00:00",
    )

    snapshot_dg_context = {
        "schema_version": "1.0",
        "workspace_id": 7,
        "record_type_code": "CLAIM_SNAPSHOT",
        "catalogue_status": "ACTIVE_AND_EFFECTIVE",
        "classification_status": "CLASSIFIED",
        "classification_level": "CONFIDENTIAL",
        "sensitivity_level": "CONFIDENTIAL",
        "assignment_version": 2,
        "source_mapping_status": "MAPPED_METADATA_ONLY",
        "source_mapping_binding_status": "MATCH",
        "record_path_status": "READY_METADATA_ONLY",
        "activation_enabled": False,
        "catalogue_default_used": False,
        "context_semantics": "SNAPSHOT_WRITE_TIME_METADATA_ONLY",
    }

    dg_resolver_calls = []

    monkeypatch.setattr(
        "app.services.claim_operations_v2.claim_service.resolve_claim_snapshot_context",
        lambda db, *, workspace_id: (
            dg_resolver_calls.append((db, workspace_id))
            or dict(snapshot_dg_context)
        ),
    )

    revision_request_id = "00000000-0000-4000-8000-000000000101"
    source_claim_hash = "a" * 64

    persistence.save_snapshot_bundle(
        workspace_id=7,
        claim_id=101,
        version_number=3,
        bundle=bundle,
        revision_request_id=revision_request_id,
        source_claim_hash=source_claim_hash,
    )

    assert dg_resolver_calls == [(persistence.db, 7)]

    # The service must append one immutable revision using the caller's
    # durable request identity and captured source hash.
    assert len(captured_append_calls) == 1

    append_db, append_args = captured_append_calls[0]

    assert append_db is persistence.db

    assert set(append_args) == {
        "workspace_id",
        "request_id",
        "source_claim_hash",
        "bundle_json",
        "trust_projection_json",
        "public_claim_directory_projection_json",
        "data_governance_context_json",
        "evidence_snapshot_id",
        "performance_snapshot_id",
        "verification_snapshot_id",
        "generated_at",
        "actor_user_id",
        "lease_owner",
    }

    assert append_args["workspace_id"] == 7
    assert append_args["request_id"] == revision_request_id
    assert append_args["source_claim_hash"] == source_claim_hash

    assert append_args["evidence_snapshot_id"] is None
    assert append_args["performance_snapshot_id"] is None
    assert append_args["verification_snapshot_id"] is None
    assert append_args["actor_user_id"] is None
    assert append_args["lease_owner"] is None

    canonical_bundle = append_args["bundle_json"]
    ti_projection = append_args["trust_projection_json"]
    inserted_projection = append_args["public_claim_directory_projection_json"]
    dg_context_sidecar = append_args["data_governance_context_json"]

    assert dg_context_sidecar == snapshot_dg_context

    assert "data_governance_context_json" not in canonical_bundle
    assert "data_governance_context_json" not in inserted_projection
    assert "data_governance_context_json" not in ti_projection

    assert canonical_bundle["trust_intelligence"]["canonical_ti_value"]["state"] == "UNCHANGED"

    assert ti_projection["canonical_source"] == "bundle_json"
    assert ti_projection["projection_version"] == _TI_PROJECTION_VERSION

    assert "trust_intelligence" not in inserted_projection

    assert inserted_projection["projection_version"] == 2
    assert inserted_projection["workspace_id"] == 7
    assert inserted_projection["claim_id"] == 101
    assert inserted_projection["version_number"] == 3
    assert inserted_projection["certificate_id"] == "tvs-cert-101-v3"

    assert set(inserted_projection["verification"]) == {
        "certificate_id",
        "state",
        "band",
        "score",
        "maximum",
        "version",
        "generated_at",
        "limitations",
        "notes",
    }

    assert inserted_projection["evidence"]["evidence_count"] == 4

    assert set(inserted_projection["evidence"]) == {
        "evidence_count",
        "evidence_type_count",
        "source_count",
        "coverage_ratio",
        "required_evidence_coverage_ratio",
        "evidence_quality",
    }

    assert inserted_projection["observed_scope"]["symbols"] == ["XAUUSD"]
    assert "registry_evidence_ids" not in inserted_projection["observed_scope"]

    # Successful materialization metering must reference the immutable
    # revision returned by the repository, within the same caller-owned session.
    assert len(captured_meter_calls) == 1

    meter_db, meter_args = captured_meter_calls[0]

    assert meter_db is persistence.db

    assert meter_args == {
        "workspace_id": 7,
        "claim_id": 101,
        "version_number": 3,
        "snapshot_revision_id": revision.snapshot_revision_id,
        "actor_user_id": None,
    }



def test_public_claim_directory_projection_rejects_oversized_read_model() -> None:
    payload = {
        "verification": {"certificate_id": "cert-large", "notes": ["x" * 70000]},
        "evidence": {},
        "observed_scope": {},
    }
    try:
        _build_public_claim_directory_projection(
            workspace_id=7,
            claim_id=101,
            version_number=3,
            composite_snapshot_id="ucs-snapshot-101-v3",
            generated_at="2026-11-28T08:00:00+00:00",
            canonical_payload=payload,
        )
    except ValueError as exc:
        assert "64 KiB storage contract" in str(exc)
    else:
        raise AssertionError("Oversized PTL directory projection was persisted by the builder")

    assert _PUBLIC_CLAIM_DIRECTORY_PROJECTION_MAX_BYTES == 64 * 1024
