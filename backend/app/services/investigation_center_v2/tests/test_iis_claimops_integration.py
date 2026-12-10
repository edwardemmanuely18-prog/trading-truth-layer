from __future__ import annotations

from datetime import datetime, timezone
from types import ModuleType, SimpleNamespace
from unittest.mock import patch
import sys

import pytest

from app.services.investigation_center_v2.integrations.claim_intelligence_handoff import (
    ClaimIntelligenceHandoffAdapter,
    ClaimIntelligenceHandoffUnavailable,
)
from app.services.investigation_center_v2.services.canonical_subject_resolution import (
    resolve_intake_subject_reference,
)
from app.services.investigation_center_v2.services.intake_subject_resolution import (
    normalize_intake_subject_reference,
)


class _Rows:
    def __init__(self, row):
        self.row = row

    def first(self):
        return self.row


class _Result:
    def __init__(self, row):
        self.row = row

    def mappings(self):
        return _Rows(self.row)


class _ClaimDb:
    def __init__(self, row=None):
        self.row = row
        self.calls = 0

    def execute(self, *_args, **_kwargs):
        self.calls += 1
        return _Result(self.row)


class _AccountRepo:
    def __init__(self, account=None, bindings=None, error=None):
        self.account = account
        self.bindings = bindings or []
        self.error = error
        self.workspace_reads = []
        self.binding_reads = []

    def list_workspace_accounts(self, workspace_id):
        self.workspace_reads.append(workspace_id)
        if self.error:
            raise self.error
        return [self.account] if self.account else []

    def list_bindings(self, workspace_id, workspace_account_id=None):
        self.binding_reads.append((workspace_id, workspace_account_id))
        if self.error:
            raise self.error
        return self.bindings


def _claim_row():
    return {
        "claim_id": 61,
        "workspace_id": 1,
        "version_number": 1,
        "claim_type": "INSTITUTIONAL_TRUST",
        "name": "Synthetic institutional trust claim",
        "lifecycle": "DRAFT",
        "claim_hash": "claim-hash-61-v1",
        "composite_snapshot_id": "ucs-snapshot-61-v1",
        "generated_at": datetime(2026, 11, 14, 10, 0, tzinfo=timezone.utc),
    }


def _verified_account():
    return SimpleNamespace(
        workspace_account_id="acct:canonical-61",
        workspace_id=1,
        account_key="1|provider-a|live|native-61",
        provider_id="provider-a",
        provider_name="Synthetic Broker",
        environment="LIVE",
        provider_account_id="native-61",
        account_name="Synthetic Account 61",
        identity_state="VERIFIED",
    )


def _active_binding():
    return SimpleNamespace(
        binding_id="binding:61",
        workspace_id=1,
        workspace_account_id="acct:canonical-61",
        source_type="PROVIDER_CONNECTION",
        source_id="connection:61",
        provider_connection_id="connection:61",
        psc_id=None,
        state="ACTIVE",
    )


def _install_account_modules(monkeypatch, repo):
    package = ModuleType("app.services.institutional_source_topology")
    package.__path__ = []
    models = ModuleType("app.services.institutional_source_topology.models")
    models.AccountBindingState = SimpleNamespace(ACTIVE=SimpleNamespace(value="ACTIVE"))
    models.AccountIdentityState = SimpleNamespace(VERIFIED=SimpleNamespace(value="VERIFIED"))
    models.AccountSourceType = SimpleNamespace(
        PROVIDER_CONNECTION=SimpleNamespace(value="PROVIDER_CONNECTION"),
        PROVIDER_SOURCE_CONTEXT=SimpleNamespace(value="PROVIDER_SOURCE_CONTEXT"),
    )
    persistence = ModuleType("app.services.institutional_source_topology.persistence")
    persistence.workspace_account_repository = repo
    monkeypatch.setitem(sys.modules, "app.services.institutional_source_topology", package)
    monkeypatch.setitem(sys.modules, "app.services.institutional_source_topology.models", models)
    monkeypatch.setitem(sys.modules, "app.services.institutional_source_topology.persistence", persistence)


def test_normalizer_never_promotes_user_supplied_id_to_canonical_identity():
    subject, status = normalize_intake_subject_reference({
        "type": "ACCOUNT",
        "id": "acct:made-up",
        "reported_label": "Reported account",
    })
    assert status == "PENDING"
    assert subject == {
        "type": "ACCOUNT",
        "reported_label": "Reported account",
        "candidate_id": "acct:made-up",
    }
    assert "id" not in subject


def test_account_resolves_only_from_verified_topology_identity_with_active_source_binding(monkeypatch):
    repo = _AccountRepo(account=_verified_account(), bindings=[_active_binding()])
    _install_account_modules(monkeypatch, repo)
    subject, status = resolve_intake_subject_reference(
        _ClaimDb(), workspace_id=1,
        subject_reference={"type": "ACCOUNT", "id": "acct:canonical-61", "reported_label": "Synthetic Account 61"},
    )
    assert status == "RESOLVED"
    assert subject["id"] == "acct:canonical-61"
    assert subject["resolution"]["owner_domain"] == "INSTITUTIONAL_SOURCE_TOPOLOGY"
    assert subject["resolution"]["source_bindings"][0]["binding_id"] == "binding:61"
    assert repo.workspace_reads == [1]
    assert repo.binding_reads == [(1, "acct:canonical-61")]


def test_account_registry_backfill_alone_does_not_resolve_an_account(monkeypatch):
    backfill = SimpleNamespace(
        binding_id="binding:backfill",
        workspace_id=1,
        workspace_account_id="acct:canonical-61",
        source_type="EVIDENCE_REGISTRY_BACKFILL",
        source_id="registry:61",
        provider_connection_id=None,
        psc_id=None,
        state="ACTIVE",
    )
    repo = _AccountRepo(account=_verified_account(), bindings=[backfill])
    _install_account_modules(monkeypatch, repo)
    subject, status = resolve_intake_subject_reference(
        _ClaimDb(), workspace_id=1,
        subject_reference={"type": "ACCOUNT", "id": "acct:canonical-61", "reported_label": "Synthetic Account 61"},
    )
    assert status == "PENDING"
    assert "id" not in subject
    assert subject["resolution"]["owner_domain"] == "INSTITUTIONAL_SOURCE_TOPOLOGY"


def test_account_source_unavailable_preserves_subject_as_pending(monkeypatch):
    repo = _AccountRepo(error=RuntimeError("topology unavailable"))
    _install_account_modules(monkeypatch, repo)
    subject, status = resolve_intake_subject_reference(
        _ClaimDb(), workspace_id=1,
        subject_reference={"type": "ACCOUNT", "id": "acct:candidate", "reported_label": "Synthetic account"},
    )
    assert status == "PENDING"
    assert subject["resolution"]["outcome"] == "SOURCE_UNAVAILABLE"
    assert "id" not in subject


def test_institution_profile_is_verified_within_the_same_workspace():
    row = {
        "institutional_profile_id": "iec-profile:1",
        "legal_name": "TTL Verification Sandbox",
        "institution_type": "INTERNAL_SANDBOX",
        "jurisdiction": "ZZ",
        "operating_model": "SYNTHETIC",
    }
    subject, status = resolve_intake_subject_reference(
        _ClaimDb(row), workspace_id=1,
        subject_reference={"type": "INSTITUTION", "id": "iec-profile:1", "reported_label": "TTL Verification Sandbox"},
    )
    assert status == "RESOLVED"
    assert subject["id"] == "iec-profile:1"
    assert subject["resolution"]["owner_domain"] == "IEC_INSTITUTIONAL_PROFILE"


def test_institution_profile_from_another_workspace_remains_pending():
    subject, status = resolve_intake_subject_reference(
        _ClaimDb(None), workspace_id=1,
        subject_reference={"type": "INSTITUTION", "id": "iec-profile:other", "reported_label": "Other institution"},
    )
    assert status == "PENDING"
    assert "id" not in subject
    assert subject["resolution"]["owner_domain"] == "IEC_INSTITUTIONAL_PROFILE"


def test_claim_requires_exact_workspace_claim_version_and_composite_snapshot():
    subject, status = resolve_intake_subject_reference(
        _ClaimDb(_claim_row()), workspace_id=1,
        subject_reference={"type": "CLAIM", "id": "61", "reported_label": "Synthetic institutional trust claim"},
        claim_id=61, claim_version=1, composite_snapshot_id="ucs-snapshot-61-v1",
    )
    assert status == "RESOLVED"
    assert subject["id"] == "61"
    assert subject["resolution"]["owner_domain"] == "CLAIM_OPERATIONS"
    assert subject["resolution"]["composite_snapshot_id"] == "ucs-snapshot-61-v1"


def test_claim_version_or_snapshot_mismatch_is_rejected():
    with pytest.raises(ValueError, match="exact Claim Library record"):
        resolve_intake_subject_reference(
            _ClaimDb(None), workspace_id=1,
            subject_reference={"type": "CLAIM", "id": "61", "reported_label": "Synthetic claim"},
            claim_id=61, claim_version=1, composite_snapshot_id="wrong-snapshot",
        )


def test_linked_claim_is_validated_even_when_primary_subject_is_account(monkeypatch):
    repo = _AccountRepo(account=_verified_account(), bindings=[_active_binding()])
    db = _ClaimDb(None)
    _install_account_modules(monkeypatch, repo)
    with pytest.raises(ValueError, match="exact Claim Library record"):
        resolve_intake_subject_reference(
            db, workspace_id=1,
            subject_reference={"type": "ACCOUNT", "id": "acct:canonical-61", "reported_label": "Synthetic Account 61"},
            claim_id=61, claim_version=1, composite_snapshot_id="wrong-snapshot",
        )
    assert db.calls == 1


def test_unsupported_subject_types_remain_pending_even_when_candidate_id_is_typed():
    subject, status = resolve_intake_subject_reference(
        _ClaimDb(), workspace_id=1,
        subject_reference={"type": "FUND", "id": "fund:invented", "reported_label": "Reported fund"},
    )
    assert status == "PENDING"
    assert "id" not in subject
    assert subject["candidate_id"] == "fund:invented"
    assert subject["resolution"]["owner_domain"] == "UNRESOLVED_OWNER"


def _claim_intelligence_snapshot():
    return {
        "workspace_id": 1,
        "claim_id": 61,
        "version_number": 1,
        "composite_snapshot_id": "ucs-snapshot-61-v1",
        "generated_at": datetime(2026, 11, 14, 10, 0, tzinfo=timezone.utc),
        "claim_intelligence": {
            "claim_intelligence_status": "MATERIALIZED_BUT_LIMITED",
            "claim_evidence_intelligence_version": "1.8.0",
            "iis_handoff_signals": [
                {"signal_id": "CIL-SIGNAL-1", "signal_type": "TRADE_COMPLETENESS_GAP", "materiality": "HIGH", "observation": "Trade lifecycle continuity is incomplete.", "boundary": "HANDOFF_ONLY"},
                {"signal_id": "UNBOUNDED-1", "signal_type": "INTERNAL_NOTE", "boundary": "INTERNAL_ONLY"},
            ],
            "claim_evidence_intelligence": {
                "schema_version": "1.8.0",
                "questions": {
                    "canonical_question": "What does the evidence support?",
                    "effective_decision_question": "What can be relied upon?",
                    "alignment_state": "ALIGNED",
                },
                "profile": {"claim_type": "INSTITUTIONAL_TRUST", "profile_id": "profile-trust", "version": "1.0"},
                "requirement_summary": {"applicable": 4, "assessed": 4},
                "requirement_assessments": [{"requirement_code": "CROSS_PILLAR_COHERENCE", "state": "SUPPORTED"}],
                "sections": {
                    "key_findings": {"title": "Key Findings", "state": "MATERIALIZED", "item_count": 1, "items": [{"title": "Cross-pillar coherence", "observation": "Supported within scope."}]},
                    "strengths": {"title": "Supporting Findings", "state": "MATERIALIZED", "item_count": 1, "items": [{"title": "Supporting proposition", "text": "A bounded supporting finding."}]},
                    "weaknesses_limitations": {"title": "Weaknesses / Limitations", "state": "MATERIALIZED", "item_count": 1, "items": [{"title": "Temporal gap", "observation": "History is not represented."}]},
                    "observed_controls": {"title": "Observed Controls", "state": "EMPTY", "item_count": 0, "items": [], "empty_state_explanation": "No control observation met the evidence-linkage threshold."},
                    "observed_risks": {"title": "Observed Risks", "state": "EMPTY", "item_count": 0, "items": []},
                },
            },
        },
    }


def test_claim_intelligence_projection_preserves_exact_identity_sections_and_only_handoff_signals():
    projected = ClaimIntelligenceHandoffAdapter.project_snapshot(
        _claim_intelligence_snapshot(), workspace_id=1, claim_id=61,
        claim_version=1, composite_snapshot_id="ucs-snapshot-61-v1",
    )
    assert projected["projection_status"] == "AVAILABLE"
    assert projected["claim_identity"]["composite_snapshot_id"] == "ucs-snapshot-61-v1"
    assert projected["sections"]["key_findings"]["item_count"] == 1
    assert projected["sections"]["observed_controls"]["empty_state_explanation"] == "No control observation met the evidence-linkage threshold."
    assert [item["signal_id"] for item in projected["iis_handoff_signals"]] == ["CIL-SIGNAL-1"]
    assert projected["iis_handoff_signals"][0]["boundary"] == "HANDOFF_ONLY"


def test_claim_intelligence_projection_refuses_any_other_snapshot():
    with pytest.raises(ClaimIntelligenceHandoffUnavailable, match="does not match"):
        ClaimIntelligenceHandoffAdapter.project_snapshot(
            _claim_intelligence_snapshot(), workspace_id=1, claim_id=61,
            claim_version=2, composite_snapshot_id="ucs-snapshot-61-v1",
        )


def test_receipt_hash_matches_exact_bounded_content_after_size_truncation():
    from app.services.investigation_center_v2.integrations import claim_intelligence_handoff as module

    snapshot = _claim_intelligence_snapshot()
    sections = snapshot["claim_intelligence"]["claim_evidence_intelligence"]["sections"]
    # Force the receipt through its deterministic size-bound truncation path.
    for section_key in module._SECTION_KEYS:
        sections[section_key] = {
            "title": section_key,
            "state": "MATERIALIZED",
            "item_count": 50,
            "items": [{"title": f"{section_key}-{index}", "observation": "x" * 2000} for index in range(50)],
        }
    with patch.object(module.UCSAnalysisAdapter, "load_exact", return_value=snapshot):
        receipt = ClaimIntelligenceHandoffAdapter.build_receipt_for_exact_snapshot(
            object(), workspace_id=1, claim_id=61, claim_version=1,
            composite_snapshot_id="ucs-snapshot-61-v1",
        )
    assert receipt["claim_intelligence_hash"] == module._hash(receipt["claim_intelligence"])
    assert any(section.get("items_truncated") for section in receipt["claim_intelligence"]["sections"].values())
    assert len(module.canonical_json(receipt).encode("utf-8")) <= module._MAX_RECEIPT_BYTES


def test_receipt_contains_projection_hash_and_never_substitutes_snapshot():
    from app.services.investigation_center_v2.integrations import claim_intelligence_handoff as module

    db = object()
    with patch.object(module.UCSAnalysisAdapter, "load_exact", return_value=_claim_intelligence_snapshot()) as load_exact:
        receipt = ClaimIntelligenceHandoffAdapter.build_receipt_for_exact_snapshot(
            db, workspace_id=1, claim_id=61, claim_version=1,
            composite_snapshot_id="ucs-snapshot-61-v1",
        )
    assert receipt["receipt_status"] == "PINNED"
    assert receipt["claim_intelligence_hash"]
    assert receipt["claim_identity"]["composite_snapshot_id"] == "ucs-snapshot-61-v1"
    load_exact.assert_called_once_with(
        db, workspace_id=1, claim_id=61, version_number=1,
        composite_snapshot_id="ucs-snapshot-61-v1",
    )


def test_iis_handoff_review_is_not_automatically_a_finding_or_acquisition_request():
    source = __import__("pathlib").Path(__file__).parents[1] / "services" / "investigative_analysis.py"
    contents = source.read_text(encoding="utf-8")
    assert '"investigative_question_created": False' in contents
    assert '"finding_created": False' in contents
    assert '"evidence_acquisition_requested": False' in contents
    assert "HANDOFF_ONLY" in contents
    assert "CASE_CLAIM_INTELLIGENCE_SNAPSHOT_PINNED" in contents


def test_analysis_view_declares_claim_operations_as_a_first_class_provider():
    source = __import__("pathlib").Path(__file__).parents[1] / "projections" / "analysis_views.py"
    contents = source.read_text(encoding="utf-8")
    assert '"CLAIM_OPERATIONS"' in contents



def test_claim_intelligence_projection_is_bounded_and_keeps_empty_state_semantics():
    snapshot = _claim_intelligence_snapshot()
    cei = snapshot["claim_intelligence"]["claim_evidence_intelligence"]
    cei["sections"]["key_findings"]["items"] = [
        {"title": f"Finding {index}", "observation": "x" * 2500, "deep": {"values": list(range(100))}}
        for index in range(75)
    ]
    cei["sections"]["key_findings"]["item_count"] = 75
    cei["evidence_timeline"] = {
        "summary": {"entry_count": 5000, "during_period": 1000},
        "items": [{"event": "large"} for _ in range(5000)],
    }
    cei["relationship_dependencies"] = {
        "evidence_backed_edges": [{"edge": str(index)} for index in range(5000)],
        "graph": {"nodes": [{"node": str(index)} for index in range(5000)]},
        "evidence_backed_edge_count": 5000,
        "boundary": "CANDIDATES_ARE_NOT_ESTABLISHED_EDGES",
    }

    projected = ClaimIntelligenceHandoffAdapter.project_snapshot(
        snapshot, workspace_id=1, claim_id=61, claim_version=1,
        composite_snapshot_id="ucs-snapshot-61-v1",
    )

    key_findings = projected["sections"]["key_findings"]
    assert key_findings["item_count"] == 75
    assert key_findings["items_truncated"] is True
    assert len(key_findings["items"]) == 50
    assert len(key_findings["items"][0]["observation"]) < 2_100
    assert projected["evidence_timeline_summary"]["summary"]["entry_count"] == 5000
    assert "items" not in projected["evidence_timeline_summary"]
    assert projected["relationship_summary"]["evidence_backed_edge_count"] == 5000
    assert "graph" not in projected["relationship_summary"]
