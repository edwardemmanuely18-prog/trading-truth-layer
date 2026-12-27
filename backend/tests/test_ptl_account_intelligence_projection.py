from __future__ import annotations

from types import SimpleNamespace

from app.services.public_trust_layer_v2.account_intelligence import (
    ACCOUNT_PILLARS,
    account_pillar_numbers_for_claim_type,
    canonical_account_pillars,
    classify_account_claim_scope,
    safe_account_claim_projection,
)


def _boundary(boundary_type: str, values: tuple[str, ...], mode: str = "INCLUDE"):
    return SimpleNamespace(boundary_type=boundary_type, values=values, mode=mode)


def _claim(*boundaries, account_ids=(), claim_type="IDENTITY", pillar=1):
    return SimpleNamespace(
        specification=SimpleNamespace(
            scope=SimpleNamespace(boundaries=tuple(boundaries), account_ids=tuple(account_ids)),
            identity=SimpleNamespace(
                workspace_id=41,
                claim_id=901,
                claim_number=12,
                version_number=3,
            ),
            name="Account-scoped identity claim",
            claim_type=claim_type,
            pillar_number=pillar,
        ),
        lifecycle=SimpleNamespace(lifecycle="DRAFT", visibility="PRIVATE"),
        lineage=SimpleNamespace(claim_hash="a" * 64),
        verified_at=None,
        published_at=None,
    )


def test_account_catalogue_contains_twelve_domain_pillars_and_no_trust_synthesis():
    pillars = canonical_account_pillars()
    assert len(ACCOUNT_PILLARS) == len(pillars) == 12
    assert [item["pillar_number"] for item in pillars] == list(range(1, 13))
    assert all(item["role"] == "DOMAIN_PILLAR" for item in pillars)
    assert all(item["synthesis_of_pillars"] == [] for item in pillars)
    assert pillars[11]["pillar_key"] == "ACCOUNT_CONNECTIVITY"
    assert pillars[11]["title"] == "Connectivity, Reconciliation & Audit"
    assert pillars[11]["assessment_status"] == "NOT_ASSESSED_BY_PTL"


def test_canonical_account_boundary_maps_one_exact_workspace_account_directly():
    claim = _claim(
        _boundary("ACCOUNT", ("workspace-account-1",)),
        account_ids=("native-100",),
    )
    attribution = classify_account_claim_scope(
        claim,
        workspace_account_id="workspace-account-1",
        native_account_id="native-100",
        native_account_id_is_unique=False,
    )
    assert attribution == "DIRECT_ACCOUNT_SCOPE"


def test_canonical_account_boundary_rejects_mismatched_native_compatibility_scope():
    claim = _claim(
        _boundary("ACCOUNT", ("workspace-account-1",)),
        account_ids=("native-from-another-account",),
    )
    attribution = classify_account_claim_scope(
        claim,
        workspace_account_id="workspace-account-1",
        native_account_id="native-100",
        native_account_id_is_unique=True,
    )
    assert attribution == "UNRESOLVED_ACCOUNT_SCOPE"


def test_multi_account_boundary_is_contextual_not_direct():
    claim = _claim(
        _boundary("ACCOUNT", ("workspace-account-1", "workspace-account-2")),
        account_ids=("native-100",),
    )
    attribution = classify_account_claim_scope(
        claim,
        workspace_account_id="workspace-account-1",
        native_account_id="native-100",
        native_account_id_is_unique=True,
    )
    assert attribution == "AGGREGATE_ACCOUNT_CONTEXT"


def test_account_plus_iec_claim_is_mixed_source_context():
    claim = _claim(
        _boundary("ACCOUNT", ("workspace-account-1",)),
        _boundary("INSTITUTIONAL_SOURCE_CONNECTION", ("iec-connection-1",)),
        account_ids=("native-100",),
    )
    attribution = classify_account_claim_scope(
        claim,
        workspace_account_id="workspace-account-1",
        native_account_id="native-100",
        native_account_id_is_unique=True,
    )
    assert attribution == "MIXED_SOURCE_CONTEXT"


def test_legacy_native_account_scope_requires_unique_workspace_resolution():
    claim = _claim(account_ids=("native-100",))
    direct = classify_account_claim_scope(
        claim,
        workspace_account_id="workspace-account-1",
        native_account_id="native-100",
        native_account_id_is_unique=True,
    )
    ambiguous = classify_account_claim_scope(
        claim,
        workspace_account_id="workspace-account-1",
        native_account_id="native-100",
        native_account_id_is_unique=False,
    )
    assert direct == "DIRECT_ACCOUNT_SCOPE_LEGACY_UNIQUE"
    assert ambiguous == "UNRESOLVED_LEGACY_ACCOUNT_SCOPE"


def test_all_eligible_claim_is_not_attributed_to_every_account():
    claim = _claim(account_ids=())
    attribution = classify_account_claim_scope(
        claim,
        workspace_account_id="workspace-account-1",
        native_account_id="native-100",
        native_account_id_is_unique=True,
    )
    assert attribution is None


def test_account_exclusion_boundary_does_not_map_claim_to_excluded_subject():
    claim = _claim(_boundary("ACCOUNT", ("workspace-account-1",), mode="EXCLUDE"))
    attribution = classify_account_claim_scope(
        claim,
        workspace_account_id="workspace-account-1",
        native_account_id="native-100",
        native_account_id_is_unique=True,
    )
    assert attribution is None


def test_claim_type_mapping_is_relevance_only_and_never_uses_ti_as_account_synthesis():
    assert account_pillar_numbers_for_claim_type("RISK") == (9,)
    assert account_pillar_numbers_for_claim_type("TRUST_INTELLIGENCE") == ()
    assert account_pillar_numbers_for_claim_type("unknown") == ()


def test_account_claim_projection_preserves_canonical_identity_and_limits():
    claim = _claim(_boundary("ACCOUNT", ("workspace-account-1",)))
    projection = safe_account_claim_projection(
        claim,
        attribution="DIRECT_ACCOUNT_SCOPE",
        account_pillar_number=1,
    )
    assert projection["claim_id"] == 901
    assert projection["version_number"] == 3
    assert projection["canonical_claim_pillar_number"] == 1
    assert projection["pillar_number"] == 1
    assert projection["direct_account_evidence"] is True
    assert projection["assessment_status"] == "NOT_ASSESSED_BY_PTL"
    assert "scope" not in projection
    assert "canonical_json" not in projection
