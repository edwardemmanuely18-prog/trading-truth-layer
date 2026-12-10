from __future__ import annotations

import unittest
from dataclasses import replace

from app.services.claim_operations_v2.claim_engine import ClaimOperationsEngine
from app.services.claim_operations_v2.claim_service import (
    _canonical_from_json,
    _canonical_to_json,
)
from app.services.claim_operations_v2.models import (
    ClaimLifecycle,
    ClaimType,
    EvidenceRequirementLevel,
    EvidenceRole,
    normalize_lifecycle_requirement_profile,
)


class LegacyEvidenceRequirementHashCompatibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = ClaimOperationsEngine()

    def _new_financial_claim(self):
        specification = self.engine.build_specification(
            workspace_id=1,
            claim_type=ClaimType.FINANCIAL,
            name="Financial legacy hash compatibility test",
            claim_id=52,
            claim_number=52,
        )
        return self.engine.create_claim(
            specification,
            actor_id="hash-compatibility-test",
            now="2026-10-30T08:00:00+00:00",
        ).claim

    @staticmethod
    def _bank_statement_requirement(claim):
        profile = claim.specification.evidence_requirements
        return next(
            item for item in profile.requirements
            if item.evidence_type == "bank_statement"
        )

    def _legacy_financial_claim(self):
        claim = self._new_financial_claim()
        profile = claim.specification.evidence_requirements
        bank_statement = self._bank_statement_requirement(claim)

        # Reproduce the historic canonical-matrix cross-wire: an EvidenceRole
        # enum was stored in the level field, so its persisted/hash token was
        # CORROBORATING even though the field's declared enum is RequirementLevel.
        legacy_requirement = replace(
            bank_statement,
            level=EvidenceRole.CORROBORATING,
            _persisted_hash_fields=None,
            _persisted_hash_values=None,
        )
        legacy_requirements = tuple(
            legacy_requirement if item.evidence_type == "bank_statement" else item
            for item in profile.requirements
        )
        legacy_profile = replace(profile, requirements=legacy_requirements)
        legacy_claim = replace(
            claim,
            specification=replace(
                claim.specification,
                evidence_requirements=legacy_profile,
            ),
        )
        legacy_hash = self.engine.compute_claim_hash(legacy_claim)
        legacy_claim = replace(
            legacy_claim,
            lineage=replace(legacy_claim.lineage, claim_hash=legacy_hash),
        )
        return legacy_claim, legacy_hash

    def test_legacy_financial_level_alias_preserves_hash_and_json_roundtrip(self) -> None:
        legacy_claim, stored_hash = self._legacy_financial_claim()
        original_payload = _canonical_to_json(legacy_claim)

        raw_bank_statement = next(
            item for item in original_payload["specification"]["evidence_requirements"]["requirements"]
            if item["evidence_type"] == "bank_statement"
        )
        self.assertEqual(raw_bank_statement["level"], "CORROBORATING")

        reloaded = _canonical_from_json(original_payload)
        requirement = self._bank_statement_requirement(reloaded)

        # Business logic sees the corrected level/role split, while integrity
        # verification retains the exact historical token from canonical JSON.
        self.assertIs(requirement.level, EvidenceRequirementLevel.SUPPORTING)
        self.assertIs(requirement.role, EvidenceRole.CORROBORATING)
        self.assertEqual(requirement.authority.value, "PREFERRED")
        self.assertTrue(requirement.reconciliation_required)
        self.assertEqual(self.engine.compute_claim_hash(reloaded), stored_hash)
        self.assertEqual(_canonical_to_json(reloaded), original_payload)

        # Lifecycle policy can consume the corrected requirement without
        # rewriting the persisted historical representation.
        normalized_profile = normalize_lifecycle_requirement_profile(
            reloaded.specification.evidence_requirements
        )
        normalized_requirement = next(
            item for item in normalized_profile.requirements
            if item.evidence_type == "bank_statement"
        )
        self.assertIs(normalized_requirement.level, EvidenceRequirementLevel.SUPPORTING)
        self.assertIs(normalized_requirement.role, EvidenceRole.CORROBORATING)
        self.assertFalse(normalized_requirement.is_lifecycle_required)
        self.assertEqual(self.engine.compute_claim_hash(reloaded), stored_hash)

    def test_verify_transition_roundtrips_legacy_hash_without_bypassing_integrity(self) -> None:
        legacy_claim, stored_hash = self._legacy_financial_claim()
        reloaded = _canonical_from_json(_canonical_to_json(legacy_claim))

        result = self.engine.transition(
            reloaded,
            ClaimLifecycle.VERIFIED,
            actor_id="hash-compatibility-test",
            reason="legacy enum hash compatibility regression",
            now="2026-10-31T08:30:00+00:00",
        )

        self.assertIs(result.claim.lifecycle.lifecycle, ClaimLifecycle.VERIFIED)
        self.assertNotEqual(result.claim.lineage.claim_hash, stored_hash)
        persisted_after_transition = _canonical_to_json(result.claim)
        raw_requirement = next(
            item for item in persisted_after_transition["specification"]["evidence_requirements"]["requirements"]
            if item["evidence_type"] == "bank_statement"
        )
        self.assertEqual(raw_requirement["level"], "CORROBORATING")

        reloaded_after_transition = _canonical_from_json(persisted_after_transition)
        self.assertEqual(
            self.engine.compute_claim_hash(reloaded_after_transition),
            result.claim.lineage.claim_hash,
        )

    def test_legacy_hash_override_does_not_mask_a_later_semantic_edit(self) -> None:
        legacy_claim, stored_hash = self._legacy_financial_claim()
        reloaded = _canonical_from_json(_canonical_to_json(legacy_claim))
        profile = reloaded.specification.evidence_requirements
        bank_statement = self._bank_statement_requirement(reloaded)

        edited_requirement = replace(
            bank_statement,
            level=EvidenceRequirementLevel.REQUIRED,
        )
        edited_requirements = tuple(
            edited_requirement if item.evidence_type == "bank_statement" else item
            for item in profile.requirements
        )
        edited_claim = replace(
            reloaded,
            specification=replace(
                reloaded.specification,
                evidence_requirements=replace(profile, requirements=edited_requirements),
            ),
        )

        edited_payload = _canonical_to_json(edited_claim)
        edited_raw_requirement = next(
            item for item in edited_payload["specification"]["evidence_requirements"]["requirements"]
            if item["evidence_type"] == "bank_statement"
        )
        self.assertEqual(edited_raw_requirement["level"], "REQUIRED")
        self.assertNotEqual(self.engine.compute_claim_hash(edited_claim), stored_hash)

    def test_new_financial_matrix_uses_supporting_level_and_corroborating_role(self) -> None:
        claim = self._new_financial_claim()
        requirement = self._bank_statement_requirement(claim)
        self.assertIs(requirement.level, EvidenceRequirementLevel.SUPPORTING)
        self.assertIs(requirement.role, EvidenceRole.CORROBORATING)


if __name__ == "__main__":
    unittest.main()
