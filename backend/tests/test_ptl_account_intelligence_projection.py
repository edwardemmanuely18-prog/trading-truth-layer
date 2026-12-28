from __future__ import annotations

from types import SimpleNamespace

from app.services.public_trust_layer_v2.account_intelligence import (
    ACCOUNT_PILLARS,
    account_pillar_mappings_for_claim,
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
            purpose="Establish the account identity",
            institutional_question="Does this account identity reconcile?",
            business_context=None,
            decision_context=None,
            claim_type=claim_type,
            pillar_number=pillar,
            evidence_requirements=SimpleNamespace(requirements=()),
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


def _claim_with_assertion(*, claim_type, name, purpose, evidence_types):
    claim = _claim(claim_type=claim_type)
    claim.specification = SimpleNamespace(
        **{
            **vars(claim.specification),
            "name": name,
            "purpose": purpose,
            "institutional_question": "What does this account assertion establish?",
            "evidence_requirements": SimpleNamespace(
                requirements=tuple(
                    SimpleNamespace(evidence_type=value, level="REQUIRED", role="PRIMARY")
                    for value in evidence_types
                )
            ),
        }
    )
    return claim


def test_claim_type_mapping_is_only_a_candidate_and_trust_intelligence_is_not_account_synthesis():
    assert account_pillar_numbers_for_claim_type("RISK") == (9,)
    assert account_pillar_numbers_for_claim_type("TRUST_INTELLIGENCE") == ()
    assert account_pillar_numbers_for_claim_type("unknown") == ()


def test_claim_mapping_uses_assertion_and_required_evidence_classes_not_claim_type_alone():
    identity = _claim_with_assertion(
        claim_type="IDENTITY",
        name="Account holder identity",
        purpose="Establish the legal account holder and beneficial owner",
        evidence_types=("LEGAL_ENTITY", "BENEFICIAL_OWNER"),
    )
    mappings = account_pillar_mappings_for_claim(identity)
    assert [item["pillar_number"] for item in mappings] == [2]
    assert mappings[0]["pillar_key"] == "ACCOUNT_OWNERSHIP"
    assert mappings[0]["matched_required_evidence_types"] == ["BENEFICIAL_OWNER", "LEGAL_ENTITY"]


def test_financial_claim_maps_to_funding_not_holdings_without_holdings_assertion():
    claim = _claim_with_assertion(
        claim_type="FINANCIAL",
        name="Account balance and valuation",
        purpose="Assess cash balances and available funds",
        evidence_types=("BALANCE", "EQUITY"),
    )
    mappings = account_pillar_mappings_for_claim(claim)
    assert [item["pillar_number"] for item in mappings] == [6]


def test_trading_execution_claim_uses_order_and_deal_requirements():
    claim = _claim_with_assertion(
        claim_type="TRADING",
        name="Account execution integrity",
        purpose="Assess order lifecycle, fills and trade execution",
        evidence_types=("ORDER", "DEAL"),
    )
    mappings = account_pillar_mappings_for_claim(claim)
    assert [item["pillar_number"] for item in mappings] == [8]


def test_trading_claim_is_not_mapped_to_all_candidate_pillars():
    claim = _claim_with_assertion(
        claim_type="TRADING",
        name="Trading operations",
        purpose="Measure execution records and trade history",
        evidence_types=("ORDER", "TRADE"),
    )
    mappings = account_pillar_mappings_for_claim(claim)
    assert [item["pillar_number"] for item in mappings] == [8]


def test_reputation_and_trust_intelligence_are_not_mapped_without_account_assertion_contract():
    reputation = _claim_with_assertion(
        claim_type="REPUTATION",
        name="General reputation claim",
        purpose="Assess institutional standing",
        evidence_types=("NEWS",),
    )
    trust = _claim_with_assertion(
        claim_type="TRUST_INTELLIGENCE",
        name="Trust intelligence synthesis",
        purpose="Synthesize institutional pillars",
        evidence_types=("IDENTITY", "RISK"),
    )
    assert account_pillar_mappings_for_claim(reputation) == ()
    assert account_pillar_mappings_for_claim(trust) == ()


def test_account_claim_projection_preserves_mapping_contract_reasons():
    claim = _claim(_boundary("ACCOUNT", ("workspace-account-1",)))
    mapping = {
        "pillar_key": "ACCOUNT_IDENTITY",
        "mapping_basis": "CLAIM_TYPE_AND_ASSERTION_EVIDENCE_CONTRACT",
        "matched_required_evidence_types": ["ACCOUNT"],
        "matched_assertion_terms": ["account identity"],
    }
    projection = safe_account_claim_projection(
        claim,
        attribution="DIRECT_ACCOUNT_SCOPE",
        account_pillar_number=1,
        mapping=mapping,
    )
    assert projection["claim_id"] == 901
    assert projection["version_number"] == 3
    assert projection["canonical_claim_pillar_number"] == 1
    assert projection["pillar_number"] == 1
    assert projection["pillar_key"] == "ACCOUNT_IDENTITY"
    assert projection["mapping_basis"] == "CLAIM_TYPE_AND_ASSERTION_EVIDENCE_CONTRACT"
    assert projection["mapping_evidence_types"] == ["ACCOUNT"]
    assert projection["mapping_assertion_terms"] == ["account identity"]
    assert projection["direct_account_evidence"] is True
    assert projection["assessment_status"] == "NOT_ASSESSED_BY_PTL"
    assert "scope" not in projection
    assert "canonical_json" not in projection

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


def test_account_pillar_mapping_matrix_covers_all_twelve_domain_contracts():
    cases = (
        (1, "IDENTITY", "Account identity and environment", ("ACCOUNT",)),
        (2, "IDENTITY", "Legal account holder and beneficial owner", ("LEGAL_ENTITY",)),
        (3, "INFRASTRUCTURE", "Provider and broker identity", ("PROVIDER",)),
        (4, "INFRASTRUCTURE", "Account configuration and access rights", ("ACCESS_RIGHTS",)),
        (5, "GOVERNANCE", "Account investment and trading mandate", ("MANDATE",)),
        (6, "FINANCIAL", "Account funding and available balances", ("BALANCE",)),
        (7, "FINANCIAL", "Account holdings and portfolio positions", ("POSITION",)),
        (8, "TRADING", "Account order lifecycle and execution integrity", ("ORDER",)),
        (9, "RISK", "Account margin and leverage risk", ("LEVERAGE",)),
        (10, "GOVERNANCE", "Fund and strategy capital allocation", ("FUND",)),
        (11, "GOVERNANCE", "Account agreement and fee schedule", ("AGREEMENT",)),
        (12, "INFRASTRUCTURE", "Account provider connectivity and source binding", ("CONNECTION",)),
    )
    for expected_pillar, claim_type, assertion, evidence_types in cases:
        claim = _claim_with_assertion(
            claim_type=claim_type,
            name=assertion,
            purpose=assertion,
            evidence_types=evidence_types,
        )
        mappings = account_pillar_mappings_for_claim(claim)
        assert [item["pillar_number"] for item in mappings] == [expected_pillar], assertion
        assert mappings[0]["mapping_basis"] == "CLAIM_TYPE_AND_ASSERTION_EVIDENCE_CONTRACT"
        assert mappings[0]["matched_required_evidence_types"] == list(evidence_types)


def test_supporting_optional_and_non_primary_evidence_do_not_create_pillar_mapping():
    for level, role in (
        ("SUPPORTING", "PRIMARY"),
        ("OPTIONAL", "PRIMARY"),
        ("REQUIRED", "SUPPORTING"),
        ("REQUIRED", "CORROBORATING"),
    ):
        claim = _claim(claim_type="FINANCIAL")
        claim.specification = SimpleNamespace(
            **{
                **vars(claim.specification),
                "name": "Generic financial assertion",
                "purpose": "General financial reporting",
                "institutional_question": "What is the financial state?",
                "evidence_requirements": SimpleNamespace(
                    requirements=(SimpleNamespace(
                        evidence_type="BALANCE",
                        level=level,
                        role=role,
                    ),)
                ),
            }
        )
        assert account_pillar_mappings_for_claim(claim) == (), (level, role)


def test_claim_type_without_assertion_or_primary_required_evidence_is_not_mapped():
    claim = _claim_with_assertion(
        claim_type="TRADING",
        name="General operations",
        purpose="A broad operational assertion without a pillar-specific question",
        evidence_types=(),
    )
    assert account_pillar_mappings_for_claim(claim) == ()
