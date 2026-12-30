from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.ptl_artifacts_v2 import PTLArtifactCreate


def test_verification_certificate_requires_one_exact_claim_version() -> None:
    payload = PTLArtifactCreate(
        artifact_type="VERIFICATION_CERTIFICATE",
        claim={"claim_id": 41, "version_number": 3},
    )
    assert payload.claim is not None
    assert payload.claim.claim_id == 41
    assert payload.claim.version_number == 3


def test_institutional_claim_report_accepts_exact_claim_version_and_title() -> None:
    payload = PTLArtifactCreate(
        artifact_type="INSTITUTIONAL_CLAIM_REPORT",
        title="Institutional claim report — period and scope",
        claim={"claim_id": 42, "version_number": 1},
    )
    assert payload.title == "Institutional claim report — period and scope"
    assert payload.claim is not None


def test_allocator_report_requires_active_subject_reference_and_explicit_claims() -> None:
    subject_id = uuid4()
    payload = PTLArtifactCreate(
        artifact_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
        subject_id=subject_id,
        claims=[{"claim_id": 10, "version_number": 2}],
    )
    assert payload.subject_id == subject_id
    assert [(item.claim_id, item.version_number) for item in payload.claims] == [(10, 2)]


def test_allocator_report_rejects_duplicate_claim_versions() -> None:
    with pytest.raises(ValidationError, match="unique"):
        PTLArtifactCreate(
            artifact_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
            subject_id=uuid4(),
            claims=[
                {"claim_id": 10, "version_number": 2},
                {"claim_id": 10, "version_number": 2},
            ],
        )


def test_browser_cannot_submit_raw_report_content_or_metadata() -> None:
    with pytest.raises(ValidationError):
        PTLArtifactCreate(
            artifact_type="INSTITUTIONAL_CLAIM_REPORT",
            claim={"claim_id": 10, "version_number": 1},
            sections=[{"title": "Injected report content", "body": "arbitrary"}],
        )
    with pytest.raises(ValidationError):
        PTLArtifactCreate(
            artifact_type="VERIFICATION_CERTIFICATE",
            claim={"claim_id": 10, "version_number": 1},
            publication_authorized=True,
        )


def test_investigation_projection_requires_opaque_ptl_handoff_reference() -> None:
    with pytest.raises(ValidationError, match="handoff reference is invalid"):
        PTLArtifactCreate(
            artifact_type="INVESTIGATION_REPORT_PROJECTION",
            handoff_id="CASE-HANDOFF-123456",
        )
    valid = PTLArtifactCreate(
        artifact_type="INVESTIGATION_REPORT_PROJECTION",
        handoff_id="IIS-RPT-DIST-1234567890",
    )
    assert valid.handoff_id == "IIS-RPT-DIST-1234567890"


def test_evidence_bundle_requires_unique_existing_artifact_versions() -> None:
    artifact_id = uuid4()
    with pytest.raises(ValidationError, match="unique"):
        PTLArtifactCreate(
            artifact_type="EVIDENCE_BUNDLE",
            included_artifacts=[
                {"artifact_id": artifact_id, "artifact_version": 1},
                {"artifact_id": artifact_id, "artifact_version": 1},
            ],
        )

    payload = PTLArtifactCreate(
        artifact_type="EVIDENCE_BUNDLE",
        included_artifacts=[{"artifact_id": artifact_id, "artifact_version": 2}],
    )
    assert payload.included_artifacts[0].artifact_version == 2


def test_service_reuses_canonical_report_renderer_and_storage_contracts() -> None:
    backend_root = Path(__file__).resolve().parents[4]
    source = (backend_root / "app/services/public_trust_layer_v2/services/artifact_service.py").read_text(encoding="utf-8")
    assert "ReportRenderService" in source
    assert "PDFRenderer" in source
    assert "LocalArtifactStorage" in source
    assert "_project_public_claim(" in source
    assert "_snapshot_public_claim_projections(" in source
    assert "_locate_public_verification_records(" in source
    assert "get_ptl_iis_disclosure_handoff(" in source


def test_restricted_investigation_artifact_is_revalidated_at_every_access() -> None:
    backend_root = Path(__file__).resolve().parents[4]
    source = (backend_root / "app/services/public_trust_layer_v2/services/artifact_service.py").read_text(encoding="utf-8")
    assert "def _revalidate_restricted_sources(" in source
    assert 'row.artifact_type == "INVESTIGATION_REPORT_PROJECTION"' in source
    assert 'get_ptl_iis_disclosure_handoff(db, workspace_id=workspace_id, handoff_id=handoff_id)' in source
    assert "_revalidate_restricted_sources(db, workspace_id=workspace_id, row=row)" in source


def test_artifact_index_never_records_publication_or_external_access() -> None:
    backend_root = Path(__file__).resolve().parents[4]
    source = (backend_root / "app/services/public_trust_layer_v2/services/artifact_service.py").read_text(encoding="utf-8")
    assert 'publication_authorized=False' in source
    assert 'external_access_enabled=False' in source
    assert 'GENERATED_INTERNAL_PREVIEW' in source
    assert 'PTL_EVIDENCE_BUNDLE_GENERATED' in source


def test_artifact_register_revalidates_before_exposing_restricted_metadata() -> None:
    backend_root = Path(__file__).resolve().parents[4]
    source = (backend_root / "app/services/public_trust_layer_v2/services/artifact_service.py").read_text(encoding="utf-8")
    listing = source.split("def list_artifacts(", 1)[1].split("\ndef _revalidate_restricted_sources", 1)[0]
    assert "_revalidate_restricted_sources(db, workspace_id=workspace_id, row=row)" in listing
    assert "except PTLArtifactNotFound" in listing


def test_artifact_routes_require_workspace_policies_and_only_elevated_download_authority() -> None:
    backend_root = Path(__file__).resolve().parents[4]
    source = (backend_root / "app/api/routes/public_trust_layer_v2.py").read_text(encoding="utf-8")
    for route in (
        '@router.get("/artifacts")',
        '@router.post("/artifacts", status_code=201)',
        '@router.get("/artifacts/{artifact_id}")',
        '@router.get("/artifacts/{artifact_id}/download")',
    ):
        assert route in source
    artifact_routes = source.split('# PTL-07 — private, workspace-scoped artifact generation and retrieval.', 1)[1]
    from app.services.authorization_v2.route_policy_registry import get_route_policy

    expected_policies = {
        "ptl.artifacts.list": (
            "read_only",
            "GET|/api/workspaces/{workspace_id}/public-trust-layer/artifacts|app.api.routes.public_trust_layer_v2.get_ptl_artifacts",
            None,
        ),
        "ptl.artifacts.create": (
            "operating",
            "POST|/api/workspaces/{workspace_id}/public-trust-layer/artifacts|app.api.routes.public_trust_layer_v2.post_ptl_artifact",
            "publish",
        ),
        "ptl.artifacts.read": (
            "read_only",
            "GET|/api/workspaces/{workspace_id}/public-trust-layer/artifacts/{artifact_id}|app.api.routes.public_trust_layer_v2.get_ptl_artifact",
            None,
        ),
        "ptl.artifacts.download": (
            "read_only",
            "GET|/api/workspaces/{workspace_id}/public-trust-layer/artifacts/{artifact_id}/download|app.api.routes.public_trust_layer_v2.download_ptl_artifact",
            "publish",
        ),
    }

    for policy_id, (minimum_level, route_id, expected_elevated_action) in expected_policies.items():
        assert f'Depends(require_route_policy("{policy_id}"))' in artifact_routes

        policy = get_route_policy(policy_id)
        assert policy.domain.value == "public_trust_layer"
        assert policy.minimum_level.value == minimum_level
        assert policy.scope_kind == "workspace"
        actual_elevated_action = policy.elevated_action.value if policy.elevated_action is not None else None
        assert actual_elevated_action == expected_elevated_action
        assert policy.route_ids == (route_id,)
    assert "X-PTL-External-Access\": \"disabled\"" in artifact_routes


def test_claim_artifact_uses_exact_current_public_projection_and_verification_locator(monkeypatch) -> None:
    from types import SimpleNamespace

    from app.services.public_trust_layer_v2.services import artifact_service

    workspace_id, claim_id, version_number = 1, 61, 1
    certificate_id = "TVS2-canonical-claim-61-v1"
    calls: dict[str, object] = {}

    identity = SimpleNamespace(
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
        claim_number="CLM-061",
    )
    specification = SimpleNamespace(
        identity=identity,
        name="Institutional Trust Assessment",
        claim_type="TRUST_INTELLIGENCE",
        purpose="Assess institutional readiness",
        institutional_question="What can be relied upon?",
        scope=SimpleNamespace(),
        verification_method=SimpleNamespace(),
    )
    claim = SimpleNamespace(
        specification=specification,
        lifecycle=SimpleNamespace(lifecycle="LOCKED", visibility="PUBLIC"),
        lineage=SimpleNamespace(claim_hash="claim-hash-61"),
    )

    class FakeUCS:
        def load_claim_state(self, **kwargs):
            calls["load_claim_state"] = kwargs
            return SimpleNamespace(found=True, claim=claim)

    projection = {
        "canonical_workspace_id": "1",
        "canonical_claim_id": "61",
        "canonical_version_number": "1",
        "canonical_lifecycle": "LOCKED",
        "canonical_visibility": "PUBLIC",
        "composite_snapshot_id": "ucs-v2:61:1:registry",
        "snapshot_generated_at": "2026-11-30T00:00:00+00:00",
        "certificate_id": certificate_id,
    }
    locator_result = {certificate_id: (workspace_id, claim_id, version_number)}
    ambiguous_ids = frozenset()

    def fake_snapshot_projection(db, *, workspace_id, claim_versions):
        calls["snapshot_projection"] = (workspace_id, claim_versions)
        return {(claim_id, version_number): projection}

    def fake_locators(db, *, certificate_ids):
        calls["certificate_ids"] = certificate_ids
        return locator_result, ambiguous_ids

    def fake_project(**kwargs):
        calls["project_kwargs"] = kwargs
        return {"verification": {"available": True, "certificate_id": certificate_id}}

    monkeypatch.setattr(artifact_service, "_snapshot_public_claim_projections", fake_snapshot_projection)
    monkeypatch.setattr(artifact_service, "_locate_public_verification_records", fake_locators)
    monkeypatch.setattr(artifact_service, "_project_public_claim", fake_project)

    result = artifact_service._clean_source_claim(
        db=SimpleNamespace(),
        ucs=FakeUCS(),
        workspace_id=workspace_id,
        claim_id=claim_id,
        version_number=version_number,
    )

    assert calls["snapshot_projection"] == (workspace_id, ((claim_id, version_number),))
    assert calls["certificate_ids"] == (certificate_id,)
    project_kwargs = calls["project_kwargs"]
    assert project_kwargs["workspace_id"] == workspace_id
    assert project_kwargs["snapshot_projection"] is projection
    assert project_kwargs["verification_locators"] is locator_result
    assert project_kwargs["ambiguous_locator_ids"] is ambiguous_ids
    assert "verifier" not in project_kwargs
    assert result["canonical_snapshot_ref"] == "ucs-v2:61:1:registry"
    assert result["public_claim"]["verification"]["available"] is True


def test_claim_artifact_fails_closed_when_exact_public_projection_is_missing(monkeypatch) -> None:
    from types import SimpleNamespace

    from app.services.public_trust_layer_v2.services import artifact_service

    identity = SimpleNamespace(
        workspace_id=1, claim_id=61, version_number=1, claim_number="CLM-061"
    )
    claim = SimpleNamespace(
        specification=SimpleNamespace(
            identity=identity,
            name="Institutional Trust Assessment",
            claim_type="TRUST_INTELLIGENCE",
            purpose=None,
            institutional_question=None,
            scope=SimpleNamespace(),
            verification_method=SimpleNamespace(),
        ),
        lifecycle=SimpleNamespace(lifecycle="LOCKED", visibility="PUBLIC"),
        lineage=SimpleNamespace(claim_hash="claim-hash-61"),
    )

    class FakeUCS:
        def load_claim_state(self, **_kwargs):
            return SimpleNamespace(found=True, claim=claim)

    monkeypatch.setattr(artifact_service, "_snapshot_public_claim_projections", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(
        artifact_service,
        "_locate_public_verification_records",
        lambda *_args, **_kwargs: pytest.fail("Locator must not run without an exact canonical projection"),
    )
    monkeypatch.setattr(
        artifact_service,
        "_project_public_claim",
        lambda **_kwargs: pytest.fail("Projector must not run without an exact canonical projection"),
    )

    with pytest.raises(artifact_service.PTLArtifactSourceUnavailable, match="exact canonical public claim projection"):
        artifact_service._clean_source_claim(
            db=SimpleNamespace(), ucs=FakeUCS(), workspace_id=1, claim_id=61, version_number=1
        )





def test_allocator_profile_crosswalk_requires_exact_claim_version() -> None:
    from app.services.public_trust_layer_v2.services.artifact_service import (
        _profile_mapping_crosswalk,
    )

    selected = [
        {"claim_id": 61, "claim_number": "CLM-061", "claim_type": "IDENTITY", "version_number": 2},
        {"claim_id": 61, "claim_number": "CLM-061", "claim_type": "IDENTITY", "version_number": 1},
        {"claim_id": 62, "claim_number": "CLM-062", "claim_type": "RISK", "version_number": 1},
    ]
    mapping = {
        "availability": "AVAILABLE",
        "mapped_claims": [{
            "claim_id": 61,
            "version_number": 2,
            "pillar_number": 1,
            "attribution": "DIRECT_PROFILE_MAPPING",
        }],
    }

    result = _profile_mapping_crosswalk(selected, mapping)

    assert [item["mapping_status"] for item in result] == [
        "EXACT_VERSION_MAPPED",
        "CLAIM_MAPPED_AT_DIFFERENT_VERSION",
        "NOT_MAPPED_TO_THIS_PROFILE",
    ]
    assert result[0]["mapped_pillars"] == [1]
    assert result[1]["mapped_pillars"] == []
    assert result[2]["mapped_pillars"] == []


def test_allocator_profile_publication_rejects_expired_validity_window() -> None:
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    from app.services.public_trust_layer_v2.services.artifact_service import (
        _profile_publication_context,
    )

    now = datetime.now(timezone.utc)
    publication = SimpleNamespace(
        publication_id=uuid4(),
        publication_version=4,
        source_profile_version=3,
        valid_from=now - timedelta(days=3),
        valid_to=now - timedelta(seconds=1),
        published_at=now - timedelta(days=3),
    )

    class Query:
        def filter(self, *_args, **_kwargs):
            return self

        def order_by(self, *_args, **_kwargs):
            return self

        def limit(self, *_args, **_kwargs):
            return self

        def all(self):
            return [publication]

    class FakeDB:
        def query(self, *_args, **_kwargs):
            return Query()

    subject = SimpleNamespace(
        version=3,
        profile_status="ACTIVE",
        subject_type="INSTITUTION",
        subject_id=uuid4(),
    )
    result = _profile_publication_context(
        FakeDB(), workspace_id=1, subject=subject,
    )

    assert result["availability"] == "PUBLICATION_NOT_CURRENT"
    assert result["publication_status"] == "PUBLISHED_PROFILE_VALIDITY_EXPIRED"
    assert "disclosure is not reused" in result["notice"]
    assert "disclosure_snapshot_id" not in result


def test_allocator_report_integrates_profile_context_and_all_claim_modules(monkeypatch) -> None:
    from types import SimpleNamespace
    from uuid import uuid4

    from app.services.public_trust_layer_v2.services import artifact_service

    subject_id = uuid4()
    subject = SimpleNamespace(
        subject_id=subject_id,
        subject_type="INSTITUTION",
        subject_code="INST-001",
        display_name="Example Institution",
        legal_name="Example Institution Ltd",
        jurisdiction="GB",
        version=7,
        profile_status="ACTIVE",
        description="Internal test subject",
    )
    claim_context = {
        "claim_id": 61,
        "claim_number": "CLM-061",
        "claim_type": "IDENTITY",
        "claim_name": "Institution identity",
        "version_number": 2,
        "claim_hash": "a" * 64,
        "canonical_snapshot_ref": "ucs-v2:61:2:registry",
        "scope": {"period_start": "2026-01-01", "period_end": "2026-12-01"},
        "method": {"engine": "TVS", "version": "2.0"},
        "public_claim": {
            "claim": {
                "claim_number": "CLM-061",
                "name": "Institution identity",
                "claim_type": "IDENTITY",
            },
            "claim_lifecycle": {"status": "LOCKED"},
            "verification": {"state": "VERIFIED", "certificate_id": "TVS-61-v2"},
        },
    }
    mapping_context = {
        "availability": "AVAILABLE",
        "source": "INSTITUTION_PROFILE_CANONICAL_SOURCE_CONNECTION_CLAIM_MAPPING",
        "pillars": [{
            "pillar_number": 1,
            "pillar_key": "identity",
            "claim_type": "IDENTITY",
            "title": "Identity",
            "role": "DIRECT",
            "assessment_status": "REPRESENTED",
        }],
        "mapped_claims": [{
            "claim_id": 61,
            "version_number": 2,
            "pillar_number": 1,
            "attribution": "DIRECT_PROFILE_MAPPING",
        }],
        "total_mapped_claim_versions": 1,
    }
    publication_context = {
        "availability": "AVAILABLE",
        "publication_status": "PUBLISHED_APPROVED_CURRENT",
        "subject_version": 7,
        "publication_id": str(uuid4()),
        "publication_version": 5,
        "source_profile_version": 7,
        "disclosure_snapshot_id": str(uuid4()),
        "disclosure_sha256": "b" * 64,
        "source_snapshot_id": str(uuid4()),
        "source_snapshot_sha256": "c" * 64,
        "audience_class": "ALLOCATOR",
        "purpose_code": "ALLOCATOR_DUE_DILIGENCE",
        "disclosed_identity": {"display_name": "Example Institution"},
        "permitted_fields": ["display_name"],
        "redacted_fields": ["legal_name"],
        "approval_stage_status": {
            "INSTITUTIONAL_ATTESTATION": "APPROVED",
            "TTL_PUBLICATION_APPROVAL": "APPROVED",
        },
        "independent_approvers": True,
        "governance_event_chain_valid": True,
        "notice": "Exact current approved allocator disclosure.",
    }
    analytics_result = {
        "availability": "AVAILABLE",
        "claim": {
            "claim_id": 61,
            "claim_number": "CLM-061",
            "claim_type": "IDENTITY",
            "version_number": 2,
            "claim_hash": "a" * 64,
        },
        "analytics": {
            "analytics_version": "3.1",
            "das": {
                "availability": "AVAILABLE",
                "output_count": 1,
                "outputs": {
                    "identity_control_coverage": 0.9,
                    "identity_relationship_graph": {
                        "nodes": [{"id": "A"}, {"id": "B"}],
                        "edges": [{"source": "A", "target": "B", "relationship": "source_reference", "label": "Registry reference", "explicit": True}],
                    },
                    "identity_evidence_class_profile": [
                        {"evidence_class": "LEGAL_IDENTITY_RECORD", "count": 4, "observed": True},
                    ],
                    "identity_evidence_coverage_profile": {
                        "observations": [{
                            "dimension": "Legal identity",
                            "coverage": 0.8,
                            "required": 5,
                            "observed_count": 4,
                            "covered": False,
                        }],
                    },
                    "account_context": {
                        "account_evidence_count": 12,
                        "providers": [{"name": "MT5", "evidence_count": 7}],
                        "evidence_types": [{"type": "TRADE_HISTORY", "count": 5}],
                    },
                },
                "output_states": {
                    "identity_control_coverage": "COMPUTED",
                    "identity_relationship_graph": "AVAILABLE",
                    "identity_evidence_class_profile": "AVAILABLE",
                    "identity_evidence_coverage_profile": "AVAILABLE",
                    "account_context": "AVAILABLE",
                    "unavailable_identity_context": "NOT_REPORTED",
                },
            },
            "tps": {"availability": "NOT_APPLICABLE", "metrics": []},
        },
        "provenance": {
            "source_claim_hash": "a" * 64,
            "provenance_status": "CURRENT_HASH_MATCH",
            "composite_snapshot_id": "ucs-v2r:61:2:analytics",
        },
        "notice": "Exact-version profile analytics.",
    }
    calls = {}
    class Query:
        def filter(self, *_args, **_kwargs):
            return self

        def first(self):
            return subject

    class FakeDB:
        def query(self, *_args, **_kwargs):
            return Query()

    monkeypatch.setattr(artifact_service, "_clean_source_claim", lambda **_kwargs: dict(claim_context))
    monkeypatch.setattr(artifact_service, "_load_enrichment", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(artifact_service, "_profile_claim_mapping_context", lambda *_args, **_kwargs: mapping_context)
    monkeypatch.setattr(artifact_service, "_profile_publication_context", lambda *_args, **_kwargs: publication_context)
    monkeypatch.setattr(artifact_service, "_explicit_subject_relationships", lambda *_args, **_kwargs: [{
        "relationship_id": str(uuid4()),
        "relationship_type": "INSTITUTION_HAS_FUND",
        "direction": "OUTGOING",
        "related_subject_type": "FUND",
        "related_subject_name": "Example Fund",
        "related_subject_version": 2,
        "related_subject_status": "ACTIVE",
        "effective_from": "2026-01-01",
        "effective_to": None,
        "authority": "PTL_SUBJECT_RELATIONSHIP_V2",
    }])
    monkeypatch.setattr(artifact_service, "_load_subject_claim_analytics", lambda *_args, **_kwargs: analytics_result)
    def fake_claim_sections(_context, **kwargs):
        calls["include_analytics"] = kwargs.get("include_analytics")
        return []
    monkeypatch.setattr(artifact_service, "_claim_sections", fake_claim_sections)
    monkeypatch.setattr(artifact_service, "_log_ptl_performance", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        artifact_service,
        "_report_document",
        lambda **kwargs: SimpleNamespace(sections=kwargs["sections"]),
    )

    payload = SimpleNamespace(
        subject_id=subject_id,
        title=None,
        claims=[SimpleNamespace(claim_id=61, version_number=2)],
    )
    document, lineage, scope, title = artifact_service._build_allocator_report(
        db=FakeDB(),
        ucs=SimpleNamespace(),
        workspace_id=1,
        payload=payload,
        artifact_id=uuid4(),
        artifact_version=1,
    )

    section_ids = {section.section_id for section in document.sections}
    source_domains = {item["source_domain"] for item in lineage["sources"]}
    from app.services.reporting_v2.contracts.report_blocks import TableBlock
    analytics_section = next(section for section in document.sections if section.section_id == "profile_linked_claim_analytics")
    analytics_tables = {
        block.title: block
        for block in analytics_section.blocks
        if isinstance(block, TableBlock)
    }
    assert "Institution and Account profile analytics availability" in analytics_tables
    assert "Source-reported DAS and TPS metrics" in analytics_tables
    assert "Source-reported relationship graph summary" in analytics_tables
    assert "Evidence-class profile" in analytics_tables
    assert "Coverage and requirement schedule" in analytics_tables
    assert "Account scope and context" in analytics_tables
    assert "Account context source schedules" in analytics_tables
    assert any("CLM-061" in str(row[0]) for row in analytics_tables["Evidence-class profile"].rows)
    assert calls["include_analytics"] is True
    assert {
        "profile_publication_context",
        "subject_relationship_matrix",
        "profile_pillar_mapping",
        "profile_linked_claim_analytics",
    }.issubset(section_ids)
    assert {
        "PTL_PROFILE_CLAIM_MAPPING",
        "PTL_PROFILE_PUBLICATION",
        "PTL_SUBJECT_RELATIONSHIP_V2",
        "PROFILE_LINKED_DAS_TPS",
    }.issubset(source_domains)
    assert scope["profile_publication_status"] == "PUBLISHED_APPROVED_CURRENT"
    assert scope["explicit_subject_relationship_count"] == 1
    assert "Allocator Due-Diligence Report" in title
    assert lineage["internal_source_refs"]["profile_publication_id"] == publication_context["publication_id"]



def test_claim_analytical_module_withholds_mismatched_canonical_claim_hash() -> None:
    from app.services.public_trust_layer_v2.services.claim_analytical_report_modules import (
        build_claim_analytical_sections,
    )

    context = {
        "claim_id": 61,
        "version_number": 2,
        "claim_hash": "a" * 64,
        "public_claim": {
            "claim": {"claim_id": 61, "claim_number": "CLM-061", "claim_type": "IDENTITY"},
        },
        "claim_evidence_intelligence_detail": {
            "availability": "AVAILABLE",
            "snapshot": {
                "provenance_status": "CURRENT_HASH_MATCH",
                "source_claim_hash": "b" * 64,
            },
            "groups": {
                "assessment": {
                    "decision_summary": {
                        "state": "ESTABLISHED",
                        "summary": "Should not be rendered.",
                    }
                }
            },
        },
    }

    sections = build_claim_analytical_sections(context)

    assert any(section.section_id == "analytical_identity_withheld" for section in sections)
    overview = next(section for section in sections if section.section_id == "analytical_identity_overview")
    availability = overview.blocks[1]
    assert availability.title == "CEI source availability: No current hash-matched snapshot available"
    assert "reconcile to the selected canonical claim SHA-256" in availability.text



def test_allocator_relationship_matrix_includes_all_persisted_subject_links() -> None:
    from datetime import date, datetime, timedelta, timezone
    from types import SimpleNamespace
    from uuid import uuid4

    from app.models.public_trust_layer_v2 import PTLSubjectRelationshipV2, PTLSubjectV2
    from app.services.public_trust_layer_v2.services.artifact_service import (
        _explicit_subject_relationships,
    )

    subject_id = uuid4()
    active_id = uuid4()
    future_id = uuid4()
    ended_id = uuid4()
    today = datetime.now(timezone.utc).date()
    active = SimpleNamespace(
        relationship_id=uuid4(), source_subject_id=subject_id, target_subject_id=active_id,
        relationship_type="INSTITUTION_MANAGES_FUND", effective_from=today - timedelta(days=2),
        effective_to=None, ended_at=None,
    )
    future = SimpleNamespace(
        relationship_id=uuid4(), source_subject_id=subject_id, target_subject_id=future_id,
        relationship_type="INSTITUTION_MANAGES_FUND", effective_from=today + timedelta(days=2),
        effective_to=None, ended_at=None,
    )
    ended = SimpleNamespace(
        relationship_id=uuid4(), source_subject_id=subject_id, target_subject_id=ended_id,
        relationship_type="INSTITUTION_MANAGES_FUND", effective_from=today - timedelta(days=20),
        effective_to=today - timedelta(days=1),
        ended_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    related = [
        SimpleNamespace(
            subject_id=item,
            subject_type="FUND",
            display_name=f"Fund {index}",
            version=2,
            profile_status="ACTIVE",
        )
        for index, item in enumerate((active_id, future_id, ended_id), start=1)
    ]

    class Query:
        def __init__(self, rows):
            self.rows = rows
        def filter(self, *_args, **_kwargs):
            return self
        def order_by(self, *_args, **_kwargs):
            return self
        def limit(self, *_args, **_kwargs):
            return self
        def all(self):
            return self.rows

    class FakeDB:
        def query(self, model):
            if model is PTLSubjectRelationshipV2:
                return Query([active, future, ended])
            if model is PTLSubjectV2:
                return Query(related)
            raise AssertionError(f"Unexpected model query: {model}")

    subject = SimpleNamespace(subject_id=subject_id)
    result = _explicit_subject_relationships(
        FakeDB(), workspace_id=1, subject=subject,
    )

    assert len(result) == 3
    assert {item["related_subject_id"] for item in result} == {
        str(active_id), str(future_id), str(ended_id)
    }
    active_result = next(item for item in result if item["related_subject_id"] == str(active_id))
    future_result = next(item for item in result if item["related_subject_id"] == str(future_id))
    ended_result = next(item for item in result if item["related_subject_id"] == str(ended_id))
    assert active_result["relationship_type"] == "INSTITUTION_MANAGES_FUND"
    assert active_result["related_subject_name"] == "Fund 1"
    assert active_result["relationship_effective_state"] == "EFFECTIVE_DATED"
    assert future_result["relationship_effective_state"] == "FUTURE_EFFECTIVE"
    assert ended_result["relationship_effective_state"] == "ENDED"


def _run_bundle_builder_for_test(monkeypatch, *, recipient_access_ready: bool = False):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    import hashlib
    import io
    import json
    import zipfile
    from app.services.public_trust_layer_v2.services import artifact_service

    content = b"%PDF-1.7\nPTL test artifact"
    created_at = datetime(2026, 12, 1, 10, 30, tzinfo=timezone.utc)
    row = SimpleNamespace(
        workspace_id=1,
        artifact_id=uuid4(),
        artifact_version=3,
        artifact_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
        artifact_status="GENERATED_INTERNAL_PREVIEW",
        external_access_enabled=False,
        publication_authorized=False,
        intended_audience="ALLOCATOR",
        purpose_code="ALLOCATOR_DUE_DILIGENCE",
        classification="CONFIDENTIAL",
        integrity_artifact_id=uuid4() if recipient_access_ready else None,
        integrity_manifest_sha256="b" * 64 if recipient_access_ready else None,
        media_type="application/pdf",
        file_name="allocator-report-v3.pdf",
        storage_key="ptl/test/allocator-report-v3.pdf",
        content_sha256=hashlib.sha256(content).hexdigest(),
        byte_length=len(content),
        created_at=created_at,
        title="Allocator report",
        source_lineage_json={
            "sources": [{
                "source_ref": "Canonical claim CLM-061 v2",
                "source_domain": "CLAIM_OPERATIONS_UCS",
                "object_type": "LOCKED_PUBLIC_CLAIM_VERSION",
                "source_version": "2",
                "source_snapshot_ref": "ucs-v2:61:2",
                "content_sha256": "a" * 64,
                "scope": "2026",
                "relationship": "SELECTED_REPORT_INPUT",
                "captured_at": created_at,
            }]
        },
        scope_json={"claim_count": 1},
    )

    class Query:
        def filter(self, *_args, **_kwargs):
            return self
        def first(self):
            return row

    class FakeDB:
        def query(self, *_args, **_kwargs):
            return Query()

    monkeypatch.setattr(artifact_service, "_revalidate_restricted_sources", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(artifact_service, "read_ptl_artifact_bytes", lambda *_args, **_kwargs: content)
    monkeypatch.setattr(artifact_service, "_storage", lambda: object())

    result = artifact_service._build_bundle(
        db=FakeDB(),
        workspace_id=1,
        included=[SimpleNamespace(artifact_id=row.artifact_id, artifact_version=row.artifact_version)],
        artifact_id=uuid4(),
        artifact_version=1,
        recipient_access_ready=recipient_access_ready,
    )
    bundle_bytes, storage_key, lineage, scope, title = result
    with zipfile.ZipFile(io.BytesIO(bundle_bytes), "r") as archive:
        manifest_bytes = archive.read("MANIFEST.json")
        checksum_bytes = archive.read("MANIFEST.sha256")
        manifest = json.loads(manifest_bytes)
        artifact_file = next(name for name in archive.namelist() if name.startswith("artifacts/"))
        assert hashlib.sha256(archive.read(artifact_file)).hexdigest() == row.content_sha256
    assert checksum_bytes.decode("ascii") == f"{hashlib.sha256(manifest_bytes).hexdigest()}  MANIFEST.json\n"
    assert lineage["snapshot_sha256"] == hashlib.sha256(manifest_bytes).hexdigest()
    assert scope["artifact_count"] == 1
    assert title == "PTL Evidence Bundle — 1 artifacts"
    return manifest, archive.namelist(), lineage, scope


def test_evidence_bundle_contains_structured_provenance_capture_and_integrity_indexes(monkeypatch) -> None:
    manifest, names, lineage, scope = _run_bundle_builder_for_test(monkeypatch)

    assert manifest["manifest_schema"] == "PTL_EVIDENCE_DOSSIER_1.1"
    assert manifest["publication_authorized"] is False
    assert manifest["external_access_enabled"] is False
    assert manifest["dossier"]["artifact_count"] == 1
    assert len(manifest["provenance_index"]) == 1
    assert manifest["provenance_index"][0]["source_domain"] == "CLAIM_OPERATIONS_UCS"
    assert any(item["event"] == "ARTIFACT_INCLUDED" for item in manifest["capture_chronology"])
    assert any(item["event"] == "SOURCE_CAPTURE_RECORDED" for item in manifest["capture_chronology"])
    integrity = manifest["integrity_manifest"]
    assert integrity["algorithm"] == "SHA-256"
    assert integrity["entries"][0]["sha256"]
    assert integrity["entries"][0]["byte_length"] > 0
    assert "MANIFEST.json" in names
    assert "MANIFEST.sha256" in names
    assert manifest["provenance_index"][0]["source_domain"] == "CLAIM_OPERATIONS_UCS"
    assert lineage["sources"][0]["source_domain"] == "PUBLIC_TRUST_LAYER"
    assert scope["recipient_access_ready"] is False


def test_recipient_ready_evidence_bundle_excludes_source_level_internal_lineage(monkeypatch) -> None:
    manifest, names, lineage, scope = _run_bundle_builder_for_test(
        monkeypatch, recipient_access_ready=True,
    )

    assert manifest["recipient_access_ready"] is True
    assert manifest["provenance_index"] == [{
        "artifact_file": manifest["contents"][0]["file"],
        "artifact_type": "ALLOCATOR_DUE_DILIGENCE_REPORT",
        "artifact_version": 3,
        "provenance_authority": "PTL_ARTIFACT_INDEX_AND_AIV2",
        "content_sha256": manifest["contents"][0]["content_sha256"],
        "aiv2_manifest_sha256": "b" * 64,
        "source_level_internal_lineage_included": False,
    }]
    assert "source_lineage" not in manifest["contents"][0]
    assert "source_ref" not in str(manifest["provenance_index"])
    assert "source_snapshot_ref" not in str(manifest)
    assert "CLAIM_OPERATIONS_UCS" not in str(manifest)
    assert manifest["integrity_manifest"]["entries"][0]["integrity_authority"] == "AIV2"
    assert "MANIFEST.sha256" in names
    assert scope["recipient_access_ready"] is True
    assert lineage["limitations"]
    assert "source-level internal lineage remains protected" in " ".join(lineage["limitations"])


def test_pdf_source_read_state_release_expunge_and_collect(monkeypatch):
    from app.services.public_trust_layer_v2.services import artifact_service

    class FakeSession:
        def __init__(self):
            self.identity_map = {1: object(), 2: object()}
            self.expunged = False

        def expunge_all(self):
            self.expunged = True
            self.identity_map.clear()

    session = FakeSession()
    monkeypatch.setattr(artifact_service.gc, "collect", lambda: 7)

    artifact_service._release_artifact_source_read_state(
        session,
        workspace_id=1,
        artifact_type="ALLOCATOR_DUE_DILIGENCE_REPORT",
    )

    assert session.expunged is True
    assert session.identity_map == {}


def test_pdf_artifact_generation_is_single_flight():
    from threading import Event, Thread

    from app.services.public_trust_layer_v2.services.artifact_service import (
        PTLArtifactSourceUnavailable,
        _serialize_pdf_artifact_generation,
    )

    entered = Event()
    release = Event()
    finished = Event()

    class Payload:
        artifact_type = "ALLOCATOR_DUE_DILIGENCE_REPORT"

    @_serialize_pdf_artifact_generation
    def fake_create_artifact(db, *, payload):
        entered.set()
        assert release.wait(timeout=5)
        finished.set()
        return "created"

    results = []

    def first_request():
        results.append(fake_create_artifact(object(), payload=Payload()))

    worker = Thread(target=first_request)
    worker.start()
    assert entered.wait(timeout=5)

    with pytest.raises(PTLArtifactSourceUnavailable, match="Another internal PDF artifact"):
        fake_create_artifact(object(), payload=Payload())

    release.set()
    worker.join(timeout=5)

    assert not worker.is_alive()
    assert finished.is_set()
    assert results == ["created"]



def test_ptl_heap_release_reports_allocator_trim(monkeypatch):
    from types import SimpleNamespace

    from app.services.public_trust_layer_v2.services import artifact_service

    class FakeMallocTrim:
        def __init__(self):
            self.argtypes = None
            self.restype = None
            self.calls = []

        def __call__(self, pad):
            self.calls.append(pad)
            return 1

    malloc_trim = FakeMallocTrim()
    monkeypatch.setattr(
        artifact_service.ctypes,
        "CDLL",
        lambda library: SimpleNamespace(malloc_trim=malloc_trim),
    )

    assert artifact_service._trim_released_process_heap() is True
    assert malloc_trim.argtypes == [artifact_service.ctypes.c_size_t]
    assert malloc_trim.restype is artifact_service.ctypes.c_int
    assert malloc_trim.calls == [0]


def test_ptl_heap_release_is_portable_when_malloc_trim_is_unavailable(monkeypatch):
    from app.services.public_trust_layer_v2.services import artifact_service

    monkeypatch.setattr(
        artifact_service.ctypes,
        "CDLL",
        lambda library: (_ for _ in ()).throw(OSError("libc unavailable")),
    )

    assert artifact_service._trim_released_process_heap() is False

def test_ptl_report_documents_use_registered_layout_versions_and_render() -> None:
    from app.services.public_trust_layer_v2.services.artifact_service import _report_document
    from app.services.reporting_v2.contracts import ParagraphBlock, ReportSection
    from app.services.reporting_v2.layouts import LAYOUTS
    from app.services.reporting_v2.renderers.html_document import HTMLDocumentRenderer

    renderer = HTMLDocumentRenderer()
    for layout_id, layout in LAYOUTS.items():
        document = _report_document(
            artifact_id=uuid4(),
            artifact_version=1,
            artifact_type="VERIFICATION_CERTIFICATE",
            title="PTL verification certificate",
            audience="ALLOCATOR",
            classification="CONFIDENTIAL",
            subject="Layout version regression",
            sections=[
                ReportSection(
                    section_id="executive-summary",
                    title="Executive summary",
                    blocks=(ParagraphBlock(
                        block_id="summary",
                        text="A governed PTL report document uses the registered layout version.",
                    ),),
                )
            ],
            source_lineage={
                "snapshot_ref": "ptl-layout-version-regression:v1",
                "snapshot_sha256": "a" * 64,
                "sources": [],
                "methods": [],
            },
            footer="INTERNAL PREVIEW — NOT PUBLISHED",
            layout_id=layout_id,
        )

        assert document.layout_version == layout.layout_version
        html = renderer.render_html(document)
        assert f'<meta name="layout-id" content="{layout_id}"/>' in html
        assert f'<meta name="layout-version" content="{layout.layout_version}"/>' in html

def test_render_uses_native_pdf_renderer_for_every_ptl_pdf_type_on_render(monkeypatch) -> None:
    from app.services.public_trust_layer_v2.services.artifact_service import (
        _use_native_ptl_pdf_renderer,
    )

    monkeypatch.setenv("RENDER", "true")
    for artifact_type in (
        "VERIFICATION_CERTIFICATE",
        "INSTITUTIONAL_CLAIM_REPORT",
        "ALLOCATOR_DUE_DILIGENCE_REPORT",
        "INVESTIGATION_REPORT_PROJECTION",
    ):
        assert _use_native_ptl_pdf_renderer(artifact_type) is True

    # Non-PTL artifact classes retain the general Chromium renderer.
    assert _use_native_ptl_pdf_renderer("EVIDENCE_BUNDLE") is False
    assert _use_native_ptl_pdf_renderer("OTHER_REPORT") is False

    monkeypatch.setenv("RENDER", "false")
    assert _use_native_ptl_pdf_renderer("VERIFICATION_CERTIFICATE") is False

def test_claim_report_observed_evidence_period_serializes_as_scalar_table_value() -> None:
    from app.services.public_trust_layer_v2.services.artifact_service import _claim_sections
    from app.services.reporting_v2.contracts import TableBlock

    period = {
        "period_start": "2026-10-21T04:28:00Z",
        "period_end": "2026-10-21T11:28:00Z",
        "basis": "CANONICAL_UCS_OBSERVED_EVIDENCE_SCOPE",
        "not_claim_declared_scope": True,
        "timezone_state": "EXPLICIT_TIMEZONE_NORMALIZED_TO_UTC",
    }
    context = {
        "public_claim": {
            "claim": {
                "name": "Institutional Risk Discipline",
                "claim_number": "CLM-054",
                "claim_type": "RISK",
                "version": 1,
            },
            "claim_lifecycle": {"status": "LOCKED", "visibility": "PUBLIC"},
            "verification": {},
            "evidence_basis": {},
        },
        "scope": {},
        "evidence_transparency": {
            "source_context": {},
            "coverage": {},
            "observed_evidence_scope": {"period": period},
            "freshness": {},
            "disclosure": {},
            "limitations": [],
        },
    }

    sections = _claim_sections(context, include_evidence=True)
    section = next(item for item in sections if item.section_id == "evidence_transparency")
    table = next(block for block in section.blocks if isinstance(block, TableBlock) and block.title == "Observed evidence window")
    observed = dict(table.rows)

    assert observed["Start"] == "21 October 2026, 04:28:00 UTC"
    assert observed["End"] == "21 October 2026, 11:28:00 UTC"
    assert observed["Observed duration"] == "7 hours"
    assert observed["Timezone"] == "Normalized to UTC"
    assert observed["Separate from declared claim period"] == "Yes"
    assert all("period_start" not in str(row) and "period_end" not in str(row) for row in table.rows)


def test_table_display_value_renders_structured_values_as_readable_fields() -> None:
    from app.services.public_trust_layer_v2.services.artifact_service import _table_display_value

    assert _table_display_value("CANONICAL_STATUS") == "CANONICAL_STATUS"
    assert _table_display_value(7) == 7
    rendered = _table_display_value({"b": 2, "a": 1})
    assert "a: 1" in rendered
    assert "b: 2" in rendered
    assert "{" not in rendered and "}" not in rendered
    assert _table_display_value([]) == "Not supplied"

def test_allocator_lineage_source_refs_are_unique_per_exact_claim_version() -> None:
    from app.services.public_trust_layer_v2.services.artifact_service import _claim_scoped_source_ref
    from app.services.reporting_v2.contracts import SourceReference, SourceLineage

    source_id = "TVS certificate TVS-SHARED-REFERENCE"
    first_context = {"claim_id": 41, "claim_number": "CLM-041", "version_number": 3}
    second_context = {"claim_id": 42, "claim_number": "CLM-042", "version_number": 1}

    first_ref = _claim_scoped_source_ref(source_id, first_context)
    second_ref = _claim_scoped_source_ref(source_id, second_context)

    assert first_ref != second_ref
    assert source_id in first_ref and source_id in second_ref
    assert "claim CLM-041 (ID 41) version 3" in first_ref
    assert "claim CLM-042 (ID 42) version 1" in second_ref

    lineage = SourceLineage(
        snapshot_ref="PTL_RENDER_INPUT:allocator-lineage-regression:v1",
        sources=(
            SourceReference(
                source_ref=first_ref,
                source_domain="TVS",
                object_type="CANONICAL_VERIFICATION_RESULT",
                source_version="1",
                source_snapshot_ref="snapshot:claim-41:v3",
                content_sha256="a" * 64,
                scope="Exact selected claim 41 version 3",
                relationship="VERIFICATION_REFERENCE",
            ),
            SourceReference(
                source_ref=second_ref,
                source_domain="TVS",
                object_type="CANONICAL_VERIFICATION_RESULT",
                source_version="1",
                source_snapshot_ref="snapshot:claim-42:v1",
                content_sha256="b" * 64,
                scope="Exact selected claim 42 version 1",
                relationship="VERIFICATION_REFERENCE",
            ),
        ),
    )
    assert len({source.source_ref for source in lineage.sources}) == 2



@pytest.mark.parametrize(
    ("source_hash", "expected_availability"),
    (("a" * 64, "AVAILABLE"), ("b" * 64, "UNRESOLVED_MAPPING")),
)
def test_allocator_profile_analytics_requires_exact_claim_hash(
    monkeypatch, source_hash: str, expected_availability: str
) -> None:
    from types import SimpleNamespace
    from uuid import uuid4

    from app.api.routes import institutional_profile_intelligence_v2
    from app.services.public_trust_layer_v2.services.artifact_service import (
        _load_subject_claim_analytics,
    )

    monkeypatch.setattr(
        institutional_profile_intelligence_v2,
        "get_institutional_subject_claim_version_analytics",
        lambda **_kwargs: {
            "availability": "AVAILABLE",
            "analytics": {
                "analytics_version": "1.9",
                "das": {
                    "availability": "AVAILABLE",
                    "output_count": 1,
                    "outputs": {"identity_reference_coverage": 1},
                    "output_states": {"identity_reference_coverage": "COMPUTED"},
                },
                "tps": {"availability": "NOT_APPLICABLE", "metrics": []},
            },
            "provenance": {
                "source_claim_hash": source_hash,
                "provenance_status": "CURRENT_HASH_MATCH",
                "composite_snapshot_id": "ucs-v2r:59:1:test",
            },
        },
    )
    result = _load_subject_claim_analytics(
        SimpleNamespace(),
        ucs=SimpleNamespace(),
        workspace_id=1,
        subject=SimpleNamespace(subject_type="INSTITUTION", subject_id=uuid4()),
        mapping_context={
            "mapped_claims": [{
                "claim_id": 59,
                "version_number": 1,
                "pillar_number": 10,
                "attribution": "DIRECT",
            }]
        },
        claim={
            "claim_id": 59,
            "claim_number": "CLM-059",
            "claim_type": "COMPLIANCE",
            "version_number": 1,
            "claim_hash": "a" * 64,
        },
    )

    assert result["availability"] == expected_availability
    assert result["claim"]["claim_id"] == 59
    assert result["claim"]["version_number"] == 1
    assert result["claim"]["claim_type"] == "COMPLIANCE"
    if expected_availability == "AVAILABLE":
        assert result["analytics"]["analytics_version"] == "1.9"
    else:
        assert "analytics" not in result
        assert "UNRESOLVED_MAPPING" in result["availability"]


def test_allocator_relationship_reader_preserves_related_subject_draft_status() -> None:
    from types import SimpleNamespace
    from uuid import uuid4

    from app.models.public_trust_layer_v2 import PTLSubjectRelationshipV2, PTLSubjectV2
    from app.services.public_trust_layer_v2.services.artifact_service import (
        _explicit_subject_relationships,
    )

    subject_id, related_id = uuid4(), uuid4()
    relationship = SimpleNamespace(
        relationship_id=uuid4(),
        source_subject_id=subject_id,
        target_subject_id=related_id,
        relationship_type="INSTITUTION_HAS_FUND",
        effective_from=None,
        effective_to=None,
        ended_at=None,
    )
    related = SimpleNamespace(
        subject_id=related_id,
        subject_type="FUND",
        display_name="Draft Fund",
        version=2,
        profile_status="DRAFT",
    )

    class Query:
        def __init__(self, rows):
            self.rows = rows

        def filter(self, *_args, **_kwargs):
            return self

        def order_by(self, *_args, **_kwargs):
            return self

        def limit(self, *_args, **_kwargs):
            return self

        def all(self):
            return self.rows

    class FakeDB:
        def query(self, model):
            if model is PTLSubjectRelationshipV2:
                return Query([relationship])
            if model is PTLSubjectV2:
                return Query([related])
            raise AssertionError(f"Unexpected model query: {model}")

    result = _explicit_subject_relationships(
        FakeDB(), workspace_id=1, subject=SimpleNamespace(subject_id=subject_id),
    )
    assert len(result) == 1
    assert result[0]["related_subject_status"] == "DRAFT"
    assert result[0]["relationship_effective_state"] == "EFFECTIVE_DATE_NOT_SUPPLIED"
