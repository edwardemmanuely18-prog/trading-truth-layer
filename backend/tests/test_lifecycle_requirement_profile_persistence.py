from __future__ import annotations

from dataclasses import fields
from enum import Enum
import unittest

from app.services.claim_operations_v2.claim_service import _json_to_type
from app.services.claim_operations_v2.models import (
    CLAIM_EVIDENCE_MATRIX,
    CANONICAL_EVIDENCE_CONTRACT_VERSION,
    ClaimType,
    EvidenceRequirement,
    EvidenceRequirementLevel,
    EvidenceRole,
    EvidenceOrigin,
    EvidenceRequirementProfile,
    normalize_lifecycle_requirement_profile,
)


def _serialize_requirement(requirement: EvidenceRequirement) -> dict:
    """Mirror the canonical JSON shape for an EvidenceRequirement."""
    result = {}
    for field in fields(requirement):
        if field.metadata.get("canonical_persistence") is False:
            continue
        value = getattr(requirement, field.name)
        if isinstance(value, Enum):
            value = value.value
        elif isinstance(value, tuple):
            value = [
                item.value if isinstance(item, Enum) else item
                for item in value
            ]
        result[field.name] = value
    return result


class LifecycleRequirementPersistenceTests(unittest.TestCase):
    def test_json_hydrator_reconstructs_persisted_requirement_dataclasses(self):
        raw_requirement = {
            "evidence_type": "bank_statement",
            "level": "required",
            "role": "corroborating",
            "origin": "acquisition",
            "authority": "not_required",
            "source_engines": ["FINANCIAL_ENGINE"],
            "min_independent_sources": 1,
            "coverage_required": True,
            "freshness_required": False,
            "reconciliation_required": True,
            "conditional_required": False,
            "notes": "Persisted claim requirement",
            "source_adapter_families": ["INSTITUTIONAL_SOURCE_ADAPTER"],
            "source_metric_keys": ["ending_balance"],
            # Exercise mixed-case persisted enum tokens.
            "source_metric_alternatives_mode": "GOVERNED_MAPPING",
            "lifecycle_enforcement": "AUTO",
        }
        payload = {
            "claim_type": "FINANCIAL",
            "requirements": [raw_requirement],
            "minimum_sufficiency": "SUFFICIENT",
            "verification_depth": "ENHANCED",
            "methodology_version": "UCS-V2-EVIDENCE-6",
            "revalidation_required": True,
        }

        restored = _json_to_type(payload, EvidenceRequirementProfile)

        self.assertIsInstance(restored, EvidenceRequirementProfile)
        self.assertEqual(len(restored.requirements), 1)
        requirement = restored.requirements[0]
        self.assertIsInstance(requirement, EvidenceRequirement)
        self.assertEqual(requirement.evidence_type, "bank_statement")
        self.assertEqual(requirement.level.value, "REQUIRED")
        self.assertEqual(requirement.role.value, "CORROBORATING")
        self.assertEqual(requirement.origin.value, "ACQUISITION")
        self.assertEqual(requirement.source_engines, ("FINANCIAL_ENGINE",))
        self.assertEqual(requirement.source_metric_keys, ("ending_balance",))
        self.assertEqual(requirement.lifecycle_enforcement, "AUTO")
        self.assertEqual(
            requirement._persisted_hash_fields,
            frozenset(raw_requirement),
        )

    def test_lifecycle_normalizer_accepts_mapping_rows_and_preserves_claim_policy(self):
        raw_requirement = {
            "evidence_type": "bank_statement",
            "level": "REQUIRED",
            "role": "CORROBORATING",
            "origin": "ACQUISITION",
            "authority": "PREFERRED",
            "source_engines": ["FINANCIAL_ENGINE"],
            "min_independent_sources": 2,
            "coverage_required": True,
            "freshness_required": True,
            "reconciliation_required": True,
            "conditional_required": False,
            "notes": "Explicit persisted requirement",
            "source_adapter_families": ["BANK_ADAPTER"],
            "source_metric_keys": ["ending_balance"],
            "lifecycle_enforcement": "AUTO",
        }
        profile = EvidenceRequirementProfile(
            claim_type=ClaimType.FINANCIAL,
            requirements=(raw_requirement,),  # emulate tolerant JSON hydration
            methodology_version="UCS-V2-EVIDENCE-6",
        )

        normalized = normalize_lifecycle_requirement_profile(profile)

        self.assertIsNotNone(normalized)
        self.assertEqual(
            normalized.methodology_version,
            CANONICAL_EVIDENCE_CONTRACT_VERSION,
        )
        self.assertEqual(len(normalized.requirements), 1)
        requirement = normalized.requirements[0]
        self.assertIsInstance(requirement, EvidenceRequirement)
        # REQUIRED acquisition classes remain semantic mapping targets, not
        # universal lifecycle blockers. Existing requirement semantics remain.
        self.assertEqual(requirement.lifecycle_enforcement, "ELIGIBILITY_ONLY")
        self.assertEqual(requirement.level.value, "REQUIRED")
        self.assertEqual(requirement.role.value, "CORROBORATING")
        self.assertEqual(requirement.authority.value, "PREFERRED")
        self.assertEqual(requirement.min_independent_sources, 2)
        self.assertTrue(requirement.freshness_required)
        self.assertTrue(requirement.reconciliation_required)
        self.assertEqual(requirement.source_metric_keys, ("ending_balance",))
        self.assertEqual(
            requirement.source_adapter_families,
            ("BANK_ADAPTER", "INSTITUTIONAL_SOURCE_ADAPTER"),
        )

    def test_all_twelve_canonical_claim_matrices_survive_mapping_hydration(self):
        seen_types = set()

        for claim_type, canonical_requirements in CLAIM_EVIDENCE_MATRIX.items():
            for canonical_requirement in canonical_requirements:
                self.assertIsInstance(canonical_requirement.level, EvidenceRequirementLevel)
                self.assertIsInstance(canonical_requirement.role, EvidenceRole)
                self.assertIsInstance(canonical_requirement.origin, EvidenceOrigin)
            serialized_rows = tuple(
                _serialize_requirement(item) for item in canonical_requirements
            )
            profile = EvidenceRequirementProfile(
                claim_type=claim_type,
                requirements=serialized_rows,
                methodology_version="UCS-V2-EVIDENCE-6",
            )

            normalized = normalize_lifecycle_requirement_profile(profile)

            self.assertIsNotNone(normalized)
            self.assertTrue(
                all(
                    isinstance(item, EvidenceRequirement)
                    for item in normalized.requirements
                )
            )
            self.assertEqual(len(normalized.requirements), len(canonical_requirements))
            self.assertEqual(
                normalized.methodology_version,
                CANONICAL_EVIDENCE_CONTRACT_VERSION,
            )
            seen_types.add(claim_type)

        self.assertEqual(seen_types, set(ClaimType))

    def test_legacy_corroborating_level_is_repaired_without_changing_role(self):
        # Existing Financial claims may contain the historical canonical-matrix
        # cross-wire: CORROBORATING was serialized into the level field even
        # though it is a valid EvidenceRole, not a valid EvidenceRequirementLevel.
        raw_requirement = {
            "evidence_type": "bank_statement",
            "level": "CORROBORATING",
            "role": "CORROBORATING",
            "origin": "ACQUISITION",
            "authority": "PREFERRED",
            "reconciliation_required": True,
        }

        restored = _json_to_type(raw_requirement, EvidenceRequirement)
        self.assertIsInstance(restored, EvidenceRequirement)
        self.assertEqual(restored.level, EvidenceRequirementLevel.SUPPORTING)
        self.assertEqual(restored.role, EvidenceRole.CORROBORATING)
        self.assertEqual(restored.origin, EvidenceOrigin.ACQUISITION)
        self.assertEqual(restored.authority.value, "PREFERRED")
        self.assertTrue(restored.reconciliation_required)
        self.assertEqual(
            restored._persisted_hash_fields,
            frozenset(raw_requirement),
        )

    def test_financial_bank_statement_has_correct_level_and_corroborating_role(self):
        bank_statement = next(
            item
            for item in CLAIM_EVIDENCE_MATRIX[ClaimType.FINANCIAL]
            if item.evidence_type == "bank_statement"
        )
        self.assertEqual(bank_statement.level, EvidenceRequirementLevel.SUPPORTING)
        self.assertEqual(bank_statement.role, EvidenceRole.CORROBORATING)
        self.assertEqual(bank_statement.authority.value, "PREFERRED")
        self.assertTrue(bank_statement.reconciliation_required)
        self.assertFalse(bank_statement.is_lifecycle_required)

    def test_unknown_requirement_enum_fails_with_descriptive_contract_error(self):
        profile = EvidenceRequirementProfile(
            claim_type=ClaimType.FINANCIAL,
            requirements=({
                "evidence_type": "bank_statement",
                "level": "REQUIRED",
                "role": "UNRECOGNIZED_ROLE",
                "origin": "ACQUISITION",
            },),
        )

        with self.assertRaisesRegex(ValueError, "unsupported role"):
            normalize_lifecycle_requirement_profile(profile)


if __name__ == "__main__":
    unittest.main()
