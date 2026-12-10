from __future__ import annotations

from app.services.public_trust_layer_v2.services.entity_discovery_engine import (
    extract_entity_observations,
    extract_relationship_observation,
    identity_key_sha256,
    normalize_name,
    relationship_observation_fingerprint,
    value_fingerprint,
)


def test_fund_identity_uses_explicit_fund_fields_and_preserves_distinct_labels():
    observations = extract_entity_observations(
        metadata={
            "institutional_source_fields": {
                "fund_id": "MCC-FUND-001",
                "fund_name": "Meridian Global Fund",
                "fund_display_name": "Meridian Global",
                "fund_legal_name": "Meridian Global Fund ICAV",
            },
            "institutional_source_scope": {"fund_name": "Meridian Global Fund"},
        },
        canonical_payload={"custom_fields": {"fund_name": "Meridian Global Fund"}},
    )
    fund = next(item for item in observations if item.entity_kind == "FUND")
    assert fund.native_entity_id == "MCC-FUND-001"
    assert fund.display_name == "Meridian Global Fund"
    assert fund.legal_name == "Meridian Global Fund ICAV"
    assert fund.identity_basis == "SOURCE_NATIVE_ID"
    assert {item.field_path for item in fund.field_observations} >= {
        "metadata.institutional_source_fields.fund_id",
        "metadata.institutional_source_fields.fund_name",
        "metadata.institutional_source_fields.fund_display_name",
        "metadata.institutional_source_fields.fund_legal_name",
    }


def test_strategy_id_can_fall_back_to_canonical_trading_strategy_id():
    observations = extract_entity_observations(
        metadata={
            "institutional_source_fields": {"strategy_name": "Global Macro"},
            "institutional_source_scope": {},
        },
        canonical_payload={
            "trading": {"strategy_id": "MCC-STRAT-GLOBAL-MACRO", "strategy_name": "Global Macro"}
        },
    )
    strategy = next(item for item in observations if item.entity_kind == "STRATEGY")
    assert strategy.native_entity_id == "MCC-STRAT-GLOBAL-MACRO"
    assert strategy.display_name == "Global Macro"
    assert strategy.identity_basis == "SOURCE_NATIVE_ID"


def test_name_only_identity_is_explicitly_unresolved_and_deterministic():
    observations = extract_entity_observations(
        metadata={"institutional_source_fields": {"fund_name": "  Meridian   Opportunities  "}},
        canonical_payload={},
    )
    fund = next(item for item in observations if item.entity_kind == "FUND")
    assert fund.native_entity_id is None
    assert fund.identity_basis == "NAME_ONLY"
    assert fund.identity_label == "Meridian   Opportunities"
    first = identity_key_sha256(
        workspace_id=1,
        institutional_profile_id="iec-profile-1",
        entity_kind="FUND",
        source_namespace_key="meridian-source",
        native_entity_id=None,
        identity_label=fund.identity_label,
    )
    second = identity_key_sha256(
        workspace_id=1,
        institutional_profile_id="iec-profile-1",
        entity_kind="FUND",
        source_namespace_key="meridian-source",
        native_entity_id=None,
        identity_label="meridian opportunities",
    )
    assert first == second
    assert normalize_name("  Meridian   Opportunities ") == "meridian opportunities"


def test_vehicle_is_not_implicitly_promoted_to_fund():
    observations = extract_entity_observations(
        metadata={
            "institutional_source_fields": {
                "vehicle_id": "MCC-VEHICLE-001",
                "vehicle_name": "Meridian Master Vehicle",
            }
        },
        canonical_payload={},
    )
    assert observations == ()


def test_generic_entity_fields_are_used_only_with_explicit_fund_or_strategy_type():
    not_typed = extract_entity_observations(
        metadata={"institutional_source_fields": {"entity_id": "E-1", "entity_name": "Entity One"}},
        canonical_payload={},
    )
    typed = extract_entity_observations(
        metadata={"institutional_source_fields": {
            "entity_id": "E-1", "entity_name": "Fund One", "entity_type": "FUND"
        }},
        canonical_payload={},
    )
    assert not_typed == ()
    assert len(typed) == 1
    assert typed[0].entity_kind == "FUND"
    assert typed[0].native_entity_id == "E-1"


def test_relationship_extractor_preserves_raw_source_fields_without_semantic_mapping():
    relationship = extract_relationship_observation(
        metadata={
            "institutional_source_fields": {
                "relationship_id": "REL-01",
                "relationship_type": "MANAGES",
                "parent_entity_ref": "MCC-GP-001",
                "child_entity_ref": "MCC-FUND-001",
            }
        },
        canonical_payload={},
    )
    assert relationship is not None
    assert relationship.relationship_type == "MANAGES"
    assert relationship.parent_entity_ref == "MCC-GP-001"
    assert relationship.child_entity_ref == "MCC-FUND-001"
    assert relationship.parent_ref_field_path == "metadata.institutional_source_fields.parent_entity_ref"


def test_source_namespace_is_part_of_identity_key_and_connection_id_is_not():
    common = {
        "workspace_id": 1,
        "institutional_profile_id": "iec-profile-1",
        "entity_kind": "FUND",
        "native_entity_id": "FUND-001",
        "identity_label": "Fund One",
    }
    first = identity_key_sha256(source_namespace_key="system-a", **common)
    second = identity_key_sha256(source_namespace_key="system-b", **common)
    assert first != second
    # The function has no connection-id parameter by design: connection
    # replacement does not change the source-native identity namespace.
    assert first == identity_key_sha256(source_namespace_key="system-a", **common)


def test_field_and_relationship_fingerprints_are_stable():
    relationship = extract_relationship_observation(
        metadata={"institutional_source_fields": {
            "relationship_id": "REL-01", "relationship_type": "MANAGES",
            "parent_entity_ref": "FIRM-1", "child_entity_ref": "FUND-1",
        }},
        canonical_payload={},
    )
    assert relationship is not None
    assert value_fingerprint("MCC-FUND-001") == value_fingerprint("MCC-FUND-001")
    args = {
        "workspace_id": 1,
        "institutional_profile_id": "iec-profile-1",
        "canonical_evidence_id": "CE-001",
        "evidence_version": 1,
        "source_system_key": "meridian-source",
        "relationship": relationship,
    }
    assert relationship_observation_fingerprint(**args) == relationship_observation_fingerprint(**args)


def test_fund_does_not_infer_identity_from_strategy_trading_payload():
    observations = extract_entity_observations(
        metadata={"institutional_source_fields": {}},
        canonical_payload={"trading": {"fund_id": "NOT-A-FUND", "fund_name": "Wrong namespace"}},
    )
    assert not any(item.entity_kind == "FUND" for item in observations)


def test_relationship_extractor_requires_explicit_source_fields():
    relationship = extract_relationship_observation(
        metadata={"institutional_source_scope": {
            "relationship_id": "SCOPE-ONLY",
            "relationship_type": "MANAGES",
            "parent_entity_ref": "PARENT",
            "child_entity_ref": "CHILD",
        }},
        canonical_payload={"custom_fields": {"relationship_type": "MANAGES"}},
    )
    assert relationship is None


def test_overlength_native_identifier_falls_back_to_name_only_without_fabricating_an_id():
    observations = extract_entity_observations(
        metadata={
            "institutional_source_fields": {
                "fund_id": "F" * 513,
                "fund_name": "Bounded Fund Name",
            }
        },
        canonical_payload={},
    )
    fund = next(item for item in observations if item.entity_kind == "FUND")
    assert fund.native_entity_id is None
    assert fund.identity_basis == "NAME_ONLY"
    assert all(len(item.value) <= 512 for item in fund.field_observations)
