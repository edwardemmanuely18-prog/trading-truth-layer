from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest

from app.services.institutional_evidence_connectivity.contracts.common import MetricPolicy, Pillar
from app.services.institutional_evidence_connectivity.services.ucs_requirement_mapping import (
    DEFAULT_MAPPING_REGISTRY_VERSION,
    UCSRequirementMapping,
    UCSRequirementMappingError,
    UCSRequirementMappingRegistry,
)
from app.services.institutional_evidence_connectivity.services.ucs_claim_request_bridge import (
    build_iec_request_from_ucs_claim,
)

UCS_VERSION = "UCS-V2-EVIDENCE-4"
REGISTRY_VERSION = DEFAULT_MAPPING_REGISTRY_VERSION


@dataclass(frozen=True)
class CanonicalRequirement:
    evidence_type: str = "risk_snapshot"
    level: str = "SUPPORTING"
    role: str = "SUPPORTING"
    origin: str = "ACQUISITION"
    source_engines: tuple[str, ...] = ()
    source_adapter_families: tuple[str, ...] = ("INSTITUTIONAL_SOURCE_ADAPTER",)
    source_metric_keys: tuple[str, ...] = ()
    conditional_required: bool = False
    min_independent_sources: int = 0
    coverage_required: bool = False


@dataclass(frozen=True)
class CanonicalProfile:
    claim_type: str = "RISK"
    requirements: tuple[CanonicalRequirement, ...] = (CanonicalRequirement(),)
    methodology_version: str = UCS_VERSION


@dataclass(frozen=True)
class ExistingEngineRequirement:
    evidence_type: str = "position"
    level: str = "REQUIRED"
    role: str = "PRIMARY"
    origin: str = "ACQUISITION"
    source_engines: tuple[str, ...] = ("DESKTOP_TRADING_ENGINE",)
    source_adapter_families: tuple[str, ...] = ()
    source_metric_keys: tuple[str, ...] = ()
    conditional_required: bool = False


class UCSRequirementMappingRegistryTests(unittest.TestCase):
    def _claim(self, claim_type="RISK"):
        return SimpleNamespace(specification=SimpleNamespace(claim_type=claim_type))

    def _mapping(self, requirement=None, **overrides):
        requirement = requirement or CanonicalRequirement()
        values = {
            "mapping_id": "risk-snapshot-v1",
            "registry_version": REGISTRY_VERSION,
            "ucs_methodology_version": UCS_VERSION,
            "approval_status": "APPROVED",
            "approval_reference": "ADR-IEC-MAPPING-001",
            "claim_type": "RISK",
            "semantic_evidence_type": requirement.evidence_type,
            "requirement_level": requirement.level,
            "requirement_role": requirement.role,
            "source_engines": requirement.source_engines,
            "source_adapter_families": requirement.source_adapter_families,
            "source_metric_keys": requirement.source_metric_keys,
            "conditional_required": requirement.conditional_required,
            "pillar_refs": (Pillar.RISK,),
            "claim_family": "RISK_CONTROLS",
            "evidence_family": "RISK",
            "record_types": ("RISK_SNAPSHOT",),
            "required_fields": ("portfolio_id", "observed_at", "gross_exposure"),
            "optional_fields": ("net_exposure",),
            "granularity": "PORTFOLIO_SNAPSHOT",
            "minimum_coverage_ratio": 0.95,
            "minimum_independent_sources": 1,
            "source_metric_policy": MetricPolicy.RAW_EVIDENCE_REQUIRED,
            "accepted_source_metric_keys": (),
        }
        values.update(overrides)
        return UCSRequirementMapping(**values)

    def test_exact_approved_mapping_resolves_to_uec_requirement(self):
        profile = CanonicalProfile()
        mapping = self._mapping(profile.requirements[0])
        registry = UCSRequirementMappingRegistry(mappings=(mapping,))

        coverage = registry.coverage(canonical_claim=self._claim(), requirement_profile=profile)
        resolved = registry.resolve(canonical_claim=self._claim(), requirement_profile=profile)

        self.assertTrue(coverage.ready)
        self.assertEqual((coverage.requirement_count, coverage.resolved_count), (1, 1))
        self.assertEqual(coverage.mapping_scope, "INSTITUTIONAL_SOURCE_SUPPORT_ONLY")
        self.assertEqual(coverage.canonical_acquisition_requirement_count, 1)
        self.assertEqual(coverage.excluded_non_institutional_acquisition_requirement_count, 0)
        self.assertEqual(len(resolved), 1)
        self.assertEqual(resolved[0].metadata["ucs_mapping_scope"], "INSTITUTIONAL_SOURCE_SUPPORT_ONLY")
        self.assertEqual(resolved[0].evidence_family, "RISK")
        self.assertEqual(resolved[0].record_types, ("RISK_SNAPSHOT",))
        self.assertEqual(resolved[0].required_fields, ("gross_exposure", "observed_at", "portfolio_id"))
        self.assertEqual(resolved[0].metadata["ucs_mapping_approval_reference"], "ADR-IEC-MAPPING-001")

    def test_mapping_covers_only_explicit_institutional_support_slice(self):
        institutional = CanonicalRequirement(evidence_type="risk_snapshot")
        engine_owned = ExistingEngineRequirement()
        profile = CanonicalProfile(requirements=(engine_owned, institutional))
        registry = UCSRequirementMappingRegistry(mappings=(self._mapping(institutional),))

        coverage = registry.coverage(canonical_claim=self._claim(), requirement_profile=profile)
        resolved = registry.resolve(canonical_claim=self._claim(), requirement_profile=profile)

        self.assertTrue(coverage.ready)
        self.assertEqual(coverage.requirement_count, 1)
        self.assertEqual(coverage.resolved_count, 1)
        self.assertEqual(coverage.canonical_acquisition_requirement_count, 2)
        self.assertEqual(coverage.excluded_non_institutional_acquisition_requirement_count, 1)
        self.assertEqual(len(resolved), 1)
        self.assertEqual(resolved[0].metadata["canonical_semantic_evidence_type"], "risk_snapshot")

    def test_mapping_rejects_non_institutional_adapter_family(self):
        requirement = ExistingEngineRequirement()
        with self.assertRaisesRegex(UCSRequirementMappingError, "must explicitly target the INSTITUTIONAL_SOURCE_ADAPTER"):
            self._mapping(
                requirement,
                source_engines=requirement.source_engines,
                source_adapter_families=(),
            )

    def test_profile_with_only_existing_engine_acquisition_is_out_of_iec_scope(self):
        profile = CanonicalProfile(requirements=(ExistingEngineRequirement(),))
        with self.assertRaisesRegex(UCSRequirementMappingError, "no institutional-source acquisition requirements"):
            UCSRequirementMappingRegistry().coverage(canonical_claim=self._claim(), requirement_profile=profile)

    def test_empty_registry_reports_missing_mapping_and_fails_closed(self):
        profile = CanonicalProfile()
        registry = UCSRequirementMappingRegistry()
        coverage = registry.coverage(canonical_claim=self._claim(), requirement_profile=profile)
        self.assertFalse(coverage.ready)
        self.assertEqual(coverage.resolved_count, 0)
        self.assertIn("MISSING_APPROVED_MAPPING", coverage.unresolved[0])
        with self.assertRaisesRegex(UCSRequirementMappingError, "mapping coverage is incomplete"):
            registry.resolve(canonical_claim=self._claim(), requirement_profile=profile)

    def test_claim_type_must_match_requirement_profile(self):
        registry = UCSRequirementMappingRegistry()
        with self.assertRaisesRegex(UCSRequirementMappingError, "must match exactly"):
            registry.coverage(
                canonical_claim=self._claim("TRADING"),
                requirement_profile=CanonicalProfile(claim_type="RISK"),
            )

    def test_trust_intelligence_raw_acquisition_is_rejected(self):
        with self.assertRaisesRegex(UCSRequirementMappingError, "must not acquire raw evidence"):
            UCSRequirementMappingRegistry().coverage(
                canonical_claim=self._claim("TRUST_INTELLIGENCE"),
                requirement_profile=CanonicalProfile(claim_type="TRUST_INTELLIGENCE"),
            )

    def test_wrong_ucs_methodology_version_does_not_resolve(self):
        profile = CanonicalProfile()
        mapping = self._mapping(profile.requirements[0], ucs_methodology_version="UCS-V2-EVIDENCE-OLD")
        coverage = UCSRequirementMappingRegistry(mappings=(mapping,)).coverage(
            canonical_claim=self._claim(), requirement_profile=profile
        )
        self.assertFalse(coverage.ready)
        self.assertIn("UCS_METHODOLOGY_VERSION_MISMATCH", coverage.unresolved[0])

    def test_unapproved_mapping_is_rejected_at_construction(self):
        with self.assertRaisesRegex(UCSRequirementMappingError, "only APPROVED"):
            self._mapping(approval_status="DRAFT")

    def test_approval_reference_is_mandatory(self):
        with self.assertRaisesRegex(UCSRequirementMappingError, "approval_reference"):
            self._mapping(approval_reference=" ")

    def test_duplicate_signature_is_rejected(self):
        first = self._mapping()
        second = self._mapping(mapping_id="risk-snapshot-v2")
        with self.assertRaisesRegex(UCSRequirementMappingError, "duplicate active mapping signature"):
            UCSRequirementMappingRegistry(mappings=(first, second))

    def test_duplicate_mapping_ids_are_rejected_even_when_signatures_differ(self):
        first = self._mapping(mapping_id="duplicate-id")
        second_requirement = CanonicalRequirement(evidence_type="risk_position")
        second = self._mapping(second_requirement, mapping_id="duplicate-id", semantic_evidence_type="risk_position")
        with self.assertRaisesRegex(UCSRequirementMappingError, "duplicate mapping_id"):
            UCSRequirementMappingRegistry(mappings=(first, second))

    def test_mapping_registry_version_must_match(self):
        with self.assertRaisesRegex(UCSRequirementMappingError, "registry version differs"):
            UCSRequirementMappingRegistry(
                mappings=(self._mapping(registry_version="TTL-IEC-UCS-REQUIREMENT-MAP-0.9"),)
            )

    def test_raw_mapping_requires_explicit_records_and_fields(self):
        with self.assertRaisesRegex(UCSRequirementMappingError, "record_types and required_fields"):
            self._mapping(record_types=(), required_fields=())

    def test_mapping_rejects_overlap_between_required_and_optional_fields(self):
        with self.assertRaisesRegex(UCSRequirementMappingError, "must be disjoint"):
            self._mapping(optional_fields=("observed_at",))

    def test_profile_with_no_acquisition_requirements_is_not_resolved(self):
        profile = CanonicalProfile(requirements=())
        with self.assertRaisesRegex(UCSRequirementMappingError, "no acquisition requirements"):
            UCSRequirementMappingRegistry().coverage(canonical_claim=self._claim(), requirement_profile=profile)

    def test_non_acquisition_requirements_are_not_mapped(self):
        derived = CanonicalRequirement(origin="REGISTRY_DERIVED")
        profile = CanonicalProfile(requirements=(derived,))
        with self.assertRaisesRegex(UCSRequirementMappingError, "no acquisition requirements"):
            UCSRequirementMappingRegistry().coverage(canonical_claim=self._claim(), requirement_profile=profile)

    def test_source_metric_mapping_requires_explicit_approved_keys(self):
        requirement = CanonicalRequirement(
            evidence_type="source_metric",
            source_metric_keys=("gross_exposure", "net_exposure"),
        )
        profile = CanonicalProfile(requirements=(requirement,))
        mapping = self._mapping(
            requirement,
            mapping_id="risk-source-metrics-v1",
            semantic_evidence_type="source_metric",
            record_types=(),
            required_fields=(),
            optional_fields=(),
            granularity="PORTFOLIO_SNAPSHOT",
            source_metric_policy=MetricPolicy.SOURCE_METRIC_ACCEPTABLE,
            accepted_source_metric_keys=("gross_exposure", "net_exposure"),
        )
        registry = UCSRequirementMappingRegistry(mappings=(mapping,))
        resolved = registry.resolve(canonical_claim=self._claim(), requirement_profile=profile)
        self.assertEqual(resolved[0].accepted_source_metric_keys, ("gross_exposure", "net_exposure"))
        self.assertEqual(resolved[0].source_metric_policy, MetricPolicy.SOURCE_METRIC_ACCEPTABLE)

    def test_source_metric_mapping_cannot_widen_or_silently_drop_canonical_keys(self):
        requirement = CanonicalRequirement(
            evidence_type="source_metric",
            source_metric_keys=("gross_exposure", "net_exposure"),
        )
        profile = CanonicalProfile(requirements=(requirement,))
        mapping = self._mapping(
            requirement,
            mapping_id="risk-source-metrics-v1",
            semantic_evidence_type="source_metric",
            record_types=(),
            required_fields=(),
            optional_fields=(),
            source_metric_policy=MetricPolicy.SOURCE_METRIC_ACCEPTABLE,
            source_metric_keys=requirement.source_metric_keys,
            accepted_source_metric_keys=("gross_exposure",),
        )
        coverage = UCSRequirementMappingRegistry(mappings=(mapping,)).coverage(
            canonical_claim=self._claim(), requirement_profile=profile
        )
        self.assertFalse(coverage.ready)
        self.assertIn("METRIC_POLICY_NOT_SUPPORTED_BY_CANONICAL_REQUIREMENT", coverage.unresolved[0])

    def test_mapping_cannot_sneak_in_noncanonical_metric_keys(self):
        requirement = CanonicalRequirement(source_metric_keys=("gross_exposure",))
        with self.assertRaisesRegex(UCSRequirementMappingError, "source_metric_keys"):
            self._mapping(requirement, accepted_source_metric_keys=("gross_exposure", "hidden_metric"))

    def test_mapping_metadata_cannot_contain_secrets(self):
        with self.assertRaisesRegex(UCSRequirementMappingError, "secret"):
            self._mapping(metadata={"bearer_token": "do-not-store"})

    def test_staging_only_trading_deal_mapping_resolves_one_canonical_requirement_through_bridge(self):
        """Use the real UCS Trading matrix but keep the fixture map out of production defaults."""
        # This filtered review archive omits app/core and ORM dependencies. The
        # full local repository has them; skip this source-dependent test only in
        # the filtered archive rather than substituting invented canonical data.
        try:
            from importlib.util import find_spec
            core_spec = find_spec("app.core")
        except ModuleNotFoundError:
            core_spec = None
        if core_spec is None:
            self.skipTest("Filtered review bundle omitted app.core; run in the complete local repository")

        from app.services.claim_operations_v2.models import (
            CANONICAL_EVIDENCE_CONTRACT_VERSION,
            CLAIM_EVIDENCE_MATRIX,
            ClaimIdentity,
            ClaimScope,
            ClaimType,
            EvidenceRequirementProfile,
            ScopeBoundary,
            ScopeBoundaryType,
            ScopeInclusionMode,
            ScopeResolutionStatus,
        )

        canonical_requirements = CLAIM_EVIDENCE_MATRIX[ClaimType.TRADING]
        institutional_acquisition_requirements = [
            requirement
            for requirement in canonical_requirements
            if tuple(requirement.source_adapter_families) == ("INSTITUTIONAL_SOURCE_ADAPTER",)
            and str(getattr(requirement.origin, "value", requirement.origin)).strip().upper() == "ACQUISITION"
        ]
        deal_alias_matches = [
            requirement
            for requirement in institutional_acquisition_requirements
            if str(getattr(requirement.evidence_type, "value", requirement.evidence_type)).strip().lower() == "deal"
        ]
        self.assertEqual(
            len(deal_alias_matches),
            0,
            "native DEAL is a source record type, not a standalone canonical UCS requirement",
        )
        execution_matches = [
            requirement
            for requirement in institutional_acquisition_requirements
            if str(getattr(requirement.evidence_type, "value", requirement.evidence_type)).strip().lower() == "execution"
        ]
        self.assertEqual(
            len(execution_matches),
            1,
            "the canonical UCS Trading matrix must expose exactly one institutional EXECUTION requirement",
        )
        canonical_execution = execution_matches[0]
        profile = EvidenceRequirementProfile(
            claim_type=ClaimType.TRADING,
            requirements=tuple(canonical_requirements),
            methodology_version=CANONICAL_EVIDENCE_CONTRACT_VERSION,
        )

        # This entry exists only in this synthetic test. The reference is an explicit
        # fixture label, not a governance approval and never loaded by production.
        mapping = UCSRequirementMapping(
            mapping_id="staging-trading-deal-fixture-v1",
            registry_version=REGISTRY_VERSION,
            ucs_methodology_version=profile.methodology_version,
            approval_status="APPROVED",
            approval_reference="SYNTHETIC_FIXTURE_ONLY_NOT_A_PRODUCTION_APPROVAL",
            claim_type="TRADING",
            semantic_evidence_type=canonical_execution.evidence_type,
            requirement_level=canonical_execution.level,
            requirement_role=canonical_execution.role,
            source_engines=canonical_execution.source_engines,
            source_adapter_families=canonical_execution.source_adapter_families,
            source_metric_keys=canonical_execution.source_metric_keys,
            conditional_required=canonical_execution.conditional_required,
            pillar_refs=(Pillar.TRADING,),
            claim_family="TRADING_PERFORMANCE",
            evidence_family="TRADING_ACTIVITY",
            record_types=("DEAL",),
            required_fields=("deal_id", "account_id", "deal_time", "symbol", "realized_pnl"),
            optional_fields=("commission",),
            granularity="TRANSACTION",
            minimum_coverage_ratio=0.0,
            minimum_independent_sources=1,
            source_metric_policy=MetricPolicy.RAW_EVIDENCE_REQUIRED,
            accepted_source_metric_keys=(),
            metadata={
                "deployment_tier": "STAGING_ONLY",
                "fixture_marker": "SYNTHETIC_FIXTURE_ONLY",
                "not_for_production": True,
            },
        )
        registry = UCSRequirementMappingRegistry(mappings=(mapping,))

        # The full profile intentionally remains incompletely mapped. The selected
        # mapping only opens the exact DEAL support slice and cannot imply claim sufficiency.
        full_coverage = registry.coverage(
            canonical_claim=SimpleNamespace(specification=SimpleNamespace(claim_type=ClaimType.TRADING)),
            requirement_profile=profile,
        )
        self.assertFalse(full_coverage.ready)
        self.assertEqual(full_coverage.resolved_count, 1)
        self.assertGreater(full_coverage.requirement_count, 1)

        now = datetime.now(timezone.utc).replace(microsecond=0)
        period_start = now - timedelta(days=7)
        scope = ClaimScope(
            period_start=period_start.isoformat(),
            period_end=now.isoformat(),
            account_ids=("fixture-account-001",),
            boundaries=(
                ScopeBoundary(
                    boundary_type=ScopeBoundaryType.SOURCE_ENVIRONMENT,
                    values=("TEST",),
                    mode=ScopeInclusionMode.INCLUDE,
                ),
            ),
            resolution_status=ScopeResolutionStatus.DEFINED,
        )
        canonical_claim = SimpleNamespace(
            specification=SimpleNamespace(
                identity=ClaimIdentity(claim_id=101, workspace_id=77, version_number=1),
                claim_type=ClaimType.TRADING,
                scope=scope,
                evidence_requirements=profile,
            )
        )

        # Mapping selection is server-controlled by this resolver closure. Nothing
        # from the acquisition request can name a mapping or widen its fields.
        def resolve_fixture_deal(*, canonical_claim, requirement_profile):
            return registry.resolve_selected(
                canonical_claim=canonical_claim,
                requirement_profile=requirement_profile,
                mapping_ids=(mapping.mapping_id,),
            )

        request = build_iec_request_from_ucs_claim(
            canonical_claim=canonical_claim,
            institutional_profile_id="staging-profile-77",
            requirement_resolver=resolve_fixture_deal,
            idempotency_key="staging-deal-idempotency-001",
            correlation_id="staging-deal-correlation-001",
        )

        self.assertEqual(len(request.requirements), 1)
        mapped = request.requirements[0]
        self.assertEqual(mapped.record_types, ("DEAL",))
        self.assertEqual(
            mapped.required_fields,
            ("account_id", "deal_id", "deal_time", "realized_pnl", "symbol"),
        )
        self.assertEqual(mapped.optional_fields, ("commission",))
        self.assertEqual(mapped.evidence_family, "TRADING_ACTIVITY")
        self.assertEqual(mapped.metadata["fixture_marker"], "SYNTHETIC_FIXTURE_ONLY")
        self.assertTrue(mapped.metadata["ucs_mapping_subset_does_not_establish_claim_sufficiency"])
        self.assertEqual(request.scope.account_ids, ("fixture-account-001",))
        self.assertEqual(request.requirements[0].time_scope.start, period_start)
        self.assertEqual(request.requirements[0].time_scope.end, now)
        self.assertEqual(request.claim_ref, "ucs:77:101:v1")
        self.assertFalse(request.canonical_claim_scope_resolved)
        self.assertIsNone(request.source_environment_scope)

    def test_multiple_source_qualified_mappings_resolve_as_one_or_group(self):
        profile = CanonicalProfile()
        first = self._mapping(
            profile.requirements[0],
            mapping_id="risk-snapshot-institution-a",
            source_profile_id="institution-profile-a",
            source_evidence_profile_version=1,
            source_schema_version="nav-schema-v1",
            source_adapter_ref="institutional-adapter-a:v1",
        )
        second = self._mapping(
            profile.requirements[0],
            mapping_id="risk-snapshot-institution-b",
            source_profile_id="institution-profile-b",
            source_evidence_profile_version=3,
            source_schema_version="portfolio-schema-v3",
            source_adapter_ref="institutional-adapter-b:v3",
            record_types=("NAV_REPORT",),
            required_fields=("portfolio_id", "valuation_date", "currency", "nav"),
        )
        registry = UCSRequirementMappingRegistry(mappings=(first, second))

        coverage = registry.coverage(
            canonical_claim=self._claim(), requirement_profile=profile
        )
        resolved = registry.resolve(
            canonical_claim=self._claim(), requirement_profile=profile
        )

        self.assertTrue(coverage.ready)
        self.assertEqual(coverage.resolved_count, 1)
        self.assertEqual(coverage.proof_alternative_count, 2)
        self.assertEqual(len(resolved), 2)
        self.assertEqual(
            {item.proof_alternative_group_id for item in resolved},
            {first.proof_alternative_group_id},
        )
        self.assertEqual(
            {item.proof_alternative_id for item in resolved},
            {first.mapping_id, second.mapping_id},
        )
        persisted_registry_payloads = resolved[0].metadata["proof_alternative_registry_contracts"]
        self.assertEqual(
            {item["alternative_id"] for item in persisted_registry_payloads},
            {first.mapping_id, second.mapping_id},
        )
        self.assertTrue(
            all(
                item.metadata["proof_alternative_registry_contracts"] == persisted_registry_payloads
                for item in resolved
            )
        )
        alternatives = registry.proof_alternative_registry.alternatives_for(
            "RISK", "risk_snapshot",
            group_id=first.proof_alternative_group_id,
        )
        self.assertEqual(
            {item.alternative_id for item in alternatives},
            {first.mapping_id, second.mapping_id},
        )

    def test_distinct_claim_families_and_pillars_keep_separate_mandatory_groups(self):
        profile = CanonicalProfile()
        risk_group = self._mapping(
            profile.requirements[0],
            mapping_id="risk-family-proof",
            source_profile_id="institution-profile-risk",
            source_evidence_profile_version=1,
            source_schema_version="risk-v1",
            source_adapter_ref="risk-adapter:v1",
            claim_family="RISK_CONTROLS",
            pillar_refs=(Pillar.RISK,),
        )
        portfolio_group = self._mapping(
            profile.requirements[0],
            mapping_id="portfolio-family-proof",
            source_profile_id="institution-profile-portfolio",
            source_evidence_profile_version=1,
            source_schema_version="portfolio-v1",
            source_adapter_ref="portfolio-adapter:v1",
            claim_family="PORTFOLIO_GOVERNANCE",
            pillar_refs=(Pillar.FINANCIAL,),
        )
        registry = UCSRequirementMappingRegistry(
            mappings=(risk_group, portfolio_group)
        )

        self.assertNotEqual(
            risk_group.proof_alternative_group_id,
            portfolio_group.proof_alternative_group_id,
        )
        group_ids = registry.proof_alternative_registry.group_ids_for(
            "RISK", "risk_snapshot"
        )
        self.assertEqual(
            set(group_ids),
            {
                risk_group.proof_alternative_group_id,
                portfolio_group.proof_alternative_group_id,
            },
        )

    def test_multiple_mappings_require_complete_source_qualification(self):
        profile = CanonicalProfile()
        legacy = self._mapping(profile.requirements[0])
        qualified = self._mapping(
            profile.requirements[0],
            mapping_id="risk-snapshot-qualified",
            source_profile_id="institution-profile-a",
            source_evidence_profile_version=1,
            source_schema_version="nav-schema-v1",
            source_adapter_ref="institutional-adapter-a:v1",
        )
        with self.assertRaisesRegex(
            UCSRequirementMappingError,
            "cannot be mixed with an unqualified legacy mapping",
        ):
            UCSRequirementMappingRegistry(mappings=(legacy, qualified))

    def test_selected_mapping_requires_exact_profile_signature_and_server_selected_id(self):
        profile = CanonicalProfile()
        mapping = self._mapping(profile.requirements[0], mapping_id="selected-risk-snapshot")
        registry = UCSRequirementMappingRegistry(mappings=(mapping,))
        resolved = registry.resolve_selected(
            canonical_claim=self._claim(),
            requirement_profile=profile,
            mapping_ids=(mapping.mapping_id,),
        )
        self.assertEqual(len(resolved), 1)
        with self.assertRaisesRegex(UCSRequirementMappingError, "not present in the active approved registry"):
            registry.resolve_selected(
                canonical_claim=self._claim(),
                requirement_profile=profile,
                mapping_ids=("client-invented-mapping",),
            )


if __name__ == "__main__":
    unittest.main()
