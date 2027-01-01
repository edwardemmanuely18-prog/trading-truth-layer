from __future__ import annotations
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Mapping

from app.services.evidence_contract_v2.registry import CLAIM_ANALYTICAL_CONTRACTS, ENGINE_SOURCE_EVIDENCE_TYPES, EVIDENCE_EXPLORER_TYPES, EVIDENCE_TYPE_SPECS, institutional_supporting_record_types
from .evidence_taxonomy import (
    EVIDENCE_TYPE_SEMANTIC_MAP,
    INSTITUTIONAL_RECORD_TYPE_SEMANTIC_MAP,
    canonical_evidence_type,
    semantic_types_for_evidence_type,
)
from .source_metric_intelligence import SOURCE_METRIC_CLAIM_APPLICABILITY
from .requirement_metric_alternative_policy import resolve_requirement_metric_keys
from .claim_type_questions import CANONICAL_QUESTIONS_BY_CLAIM_TYPE

CANONICAL_EVIDENCE_CONTRACT_VERSION = "UCS-V2-EVIDENCE-8"

class TrustLayer(str, Enum):
    LAYER_I_FOUNDATIONAL = "LAYER_I_FOUNDATIONAL"
    LAYER_II_OPERATIONAL = "LAYER_II_OPERATIONAL"
    LAYER_III_VERIFICATION = "LAYER_III_VERIFICATION"
    LAYER_IV_MARKET = "LAYER_IV_MARKET"

class ClaimType(str, Enum):
    IDENTITY="IDENTITY"; INFRASTRUCTURE="INFRASTRUCTURE"; FINANCIAL="FINANCIAL"
    TRADING="TRADING"; RISK="RISK"; GOVERNANCE="GOVERNANCE"
    DUE_DILIGENCE="DUE_DILIGENCE"; TRANSPARENCY="TRANSPARENCY"; INTEGRITY="INTEGRITY"
    COMPLIANCE="COMPLIANCE"; REPUTATION="REPUTATION"; TRUST_INTELLIGENCE="TRUST_INTELLIGENCE"

class ClaimLifecycle(str, Enum):
    DRAFT="DRAFT"; VERIFIED="VERIFIED"; PUBLISHED="PUBLISHED"; LOCKED="LOCKED"

class ClaimVisibility(str, Enum):
    PRIVATE="PRIVATE"; UNLISTED="UNLISTED"; PUBLIC="PUBLIC"

class VersionRelationship(str, Enum):
    ROOT="ROOT"; REVISION="REVISION"; CLONE="CLONE"

class EvidenceRequirementLevel(str, Enum):
    REQUIRED="REQUIRED"; SUPPORTING="SUPPORTING"; OPTIONAL="OPTIONAL"

class EvidenceRole(str, Enum):
    PRIMARY="PRIMARY"; SUPPORTING="SUPPORTING"; CORROBORATING="CORROBORATING"

class EvidenceOrigin(str, Enum):
    ACQUISITION = "ACQUISITION"
    REGISTRY_DERIVED = "REGISTRY_DERIVED"
    SUBSYSTEM_DERIVED = "SUBSYSTEM_DERIVED"
    CROSS_PILLAR = "CROSS_PILLAR"

class VerificationDepth(str, Enum):
    STANDARD = "STANDARD"
    ENHANCED = "ENHANCED"
    INSTITUTIONAL = "INSTITUTIONAL"

class SufficiencyOutcome(str, Enum):
    SUFFICIENT = "SUFFICIENT"
    PARTIAL = "PARTIAL"
    INSUFFICIENT = "INSUFFICIENT"
    INCONCLUSIVE = "INCONCLUSIVE"
    CONDITIONAL = "CONDITIONAL"


class EvidenceState(str, Enum):
    AVAILABLE = "AVAILABLE"
    PARTIAL = "PARTIAL"
    MISSING = "MISSING"
    UNKNOWN = "UNKNOWN"
    UNOBSERVABLE = "UNOBSERVABLE"
    STALE = "STALE"
    CONFLICT = "CONFLICT"


class EvidenceCapabilityState(str, Enum):
    """
    Claim-scoped analytical capability state.

    This describes what the available evidence enables TTL to establish
    or derive. It is deliberately separate from EvidenceState so that
    "evidence exists" and "analytics are computable" remain distinct.
    """

    OBSERVED = "OBSERVED"
    COMPUTABLE = "COMPUTABLE"
    PARTIAL = "PARTIAL"
    UNAVAILABLE = "UNAVAILABLE"
    INSUFFICIENT = "INSUFFICIENT"
    UNKNOWN = "UNKNOWN"


class MaterialityLevel(str, Enum):
    LOW = "LOW"
    MODERATE = "MODERATE"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"

class AuthorityRequirement(str, Enum):
    REQUIRED="REQUIRED"; CONDITIONAL="CONDITIONAL"; PREFERRED="PREFERRED"; NOT_REQUIRED="NOT_REQUIRED"

@dataclass(frozen=True, slots=True)
class PillarDefinition:
    claim_type: ClaimType; layer: TrustLayer; number: int; title: str
    institutional_question: str; purpose: str
    canonical_examples: tuple[str,...]; default_evidence_types: tuple[str,...]
    default_source_engines: tuple[str,...]

@dataclass(frozen=True, slots=True)
class ClaimIdentity:
    """Canonical identity for one UCS V2 claim version.

    ``claim_id`` is the internal/global persistence identity.
    ``claim_number`` is the human-facing claim number scoped to one workspace.
    The workspace-local number remains stable across revisions of the same claim.
    """
    claim_id: int|None
    workspace_id: int
    claim_number: int|None = None
    root_claim_id: int|None = None
    parent_claim_id: int|None = None
    version_number: int = 1
    version_relationship: VersionRelationship = VersionRelationship.ROOT


class AuthorityType(str, Enum):
    PERSON = "PERSON"
    ORGANIZATION = "ORGANIZATION"
    BROKER = "BROKER"
    CUSTODIAN = "CUSTODIAN"
    BANK = "BANK"
    MARKET_OPERATOR = "MARKET_OPERATOR"
    REGULATOR = "REGULATOR"
    AUDITOR = "AUDITOR"
    INDEPENDENT_REVIEWER = "INDEPENDENT_REVIEWER"
    INTERNAL_GOVERNANCE = "INTERNAL_GOVERNANCE"
    SYSTEM = "SYSTEM"
    CONTRACT = "CONTRACT"


class ScopeBoundaryType(str, Enum):
    ENTITY = "ENTITY"
    ACCOUNT = "ACCOUNT"
    MEMBER = "MEMBER"
    ASSET = "ASSET"
    STRATEGY = "STRATEGY"
    CURRENCY = "CURRENCY"
    JURISDICTION = "JURISDICTION"
    PERIOD = "PERIOD"
    SOURCE = "SOURCE"
    SOURCE_ENVIRONMENT = "SOURCE_ENVIRONMENT"
    INSTITUTIONAL_SOURCE_CONNECTION = "INSTITUTIONAL_SOURCE_CONNECTION"
    AGGREGATION = "AGGREGATION"


class ScopeInclusionMode(str, Enum):
    INCLUDE = "INCLUDE"
    EXCLUDE = "EXCLUDE"


class AuthorityStatus(str, Enum):
    NOT_REQUIRED = "NOT_REQUIRED"
    REQUIRED = "REQUIRED"
    ESTABLISHED = "ESTABLISHED"
    PARTIAL = "PARTIAL"
    UNESTABLISHED = "UNESTABLISHED"
    CONFLICTED = "CONFLICTED"


class AuthorityApplicability(str, Enum):
    """Whether authority is a lifecycle requirement for this claim assertion.

    CONDITIONAL is the default for claim-type templates: the template may name
    relevant authority concepts, but those concepts do not become a gate until
    the claim's explicit requirement profile activates authority. REQUIRED is
    reserved for an explicit claim-level or requirement-profile obligation.
    """

    REQUIRED = "REQUIRED"
    CONDITIONAL = "CONDITIONAL"
    NOT_REQUIRED = "NOT_REQUIRED"
    UNRESOLVED = "UNRESOLVED"


class ScopeResolutionStatus(str, Enum):
    UNSET = "UNSET"
    DEFINED = "DEFINED"
    PARTIAL = "PARTIAL"
    CONFLICTED = "CONFLICTED"
    UNSATISFIABLE = "UNSATISFIABLE"


@dataclass(frozen=True, slots=True)
class ScopeBoundary:
    boundary_type: ScopeBoundaryType
    values: tuple[str, ...] = ()
    mode: ScopeInclusionMode = ScopeInclusionMode.INCLUDE
    source: str | None = None
    required: bool = True
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class ClaimScope:
    period_start: str | None = None
    period_end: str | None = None
    entity_ids: tuple[str, ...] = ()
    account_ids: tuple[str, ...] = ()
    member_ids: tuple[str, ...] = ()
    asset_classes: tuple[str, ...] = ()
    symbols: tuple[str, ...] = ()
    strategies: tuple[str, ...] = ()
    currencies: tuple[str, ...] = ()
    jurisdictions: tuple[str, ...] = ()
    aggregation_level: str | None = None
    source_ids: tuple[str, ...] = ()
    boundaries: tuple[ScopeBoundary, ...] = ()
    resolution_status: ScopeResolutionStatus = ScopeResolutionStatus.UNSET
    scope_notes: str | None = None

    @property
    def has_period(self) -> bool:
        return bool(
            self.period_start
            or self.period_end
        )

    @property
    def has_explicit_entity_boundary(self) -> bool:
        return bool(self.entity_ids)

    @property
    def has_explicit_account_boundary(self) -> bool:
        return bool(self.account_ids)

    @property
    def has_explicit_source_boundary(self) -> bool:
        return bool(
            self.source_ids
            or any(
                item.boundary_type in {
                    ScopeBoundaryType.SOURCE,
                    ScopeBoundaryType.INSTITUTIONAL_SOURCE_CONNECTION,
                }
                for item in self.boundaries
            )
        )


@dataclass(frozen=True, slots=True)
class EvidenceRequirement:
    evidence_type: str
    level: EvidenceRequirementLevel
    role: EvidenceRole
    origin: EvidenceOrigin
    source_engines: tuple[str,...]=()
    authority: AuthorityRequirement=AuthorityRequirement.NOT_REQUIRED
    min_independent_sources: int=0; coverage_required: bool=True
    freshness_required: bool=False; reconciliation_required: bool=False
    conditional_required: bool=False
    notes: str|None=None
    # Institutional-source eligibility is separate from engine ownership.
    # These constraints only select potentially eligible registered evidence;
    # they do not alter claim sufficiency or TVS verification.
    source_adapter_families: tuple[str, ...] = ()
    source_metric_keys: tuple[str, ...] = ()
    # Governs cross-class substitution through exact approved target bindings or catalog policy.
    # The metadata records additive canonical-hash defaults so pre-existing JSON payloads
    # that predate these fields retain their original hash shape after reconstruction.
    source_metric_alternatives_mode: str = field(
        default="GOVERNED_MAPPING",
        metadata={"hash_compatibility_default": "GOVERNED_MAPPING"},
    )
    # Separate semantic mapping eligibility from lifecycle obligation enforcement.
    lifecycle_enforcement: str = field(
        default="AUTO",
        metadata={"hash_compatibility_default": "AUTO"},
    )
    # Internal, non-persisted provenance used only to preserve which additive fields
    # were present in the original canonical JSON payload. None means a new claim.
    _persisted_hash_fields: frozenset[str] | None = field(
        default=None,
        repr=False,
        compare=False,
        metadata={"canonical_hash": False, "canonical_persistence": False},
    )
    # For accepted legacy enum aliases, retain (persisted_value, normalized_value)
    # pairs so hash verification and JSON round-trips preserve the exact historical
    # token while business logic sees the current canonical enum. The override is
    # applied only while the field still has the normalized value; an intentional
    # later edit automatically disables it. This metadata is never itself hashed
    # or persisted.
    _persisted_hash_values: tuple[tuple[str, Any, Any], ...] | None = field(
        default=None,
        repr=False,
        compare=False,
        metadata={"canonical_hash": False, "canonical_persistence": False},
    )

    @property
    def is_lifecycle_required(self) -> bool:
        return is_lifecycle_required_requirement(self)


def is_lifecycle_required_requirement(requirement: Any) -> bool:
    """Return whether a requirement is an explicit lifecycle obligation."""
    level = str(getattr(getattr(requirement, "level", None), "value", getattr(requirement, "level", "")) or "").strip().upper()
    if level != "REQUIRED":
        return False
    raw_mode = getattr(requirement, "lifecycle_enforcement", None)
    if raw_mode is None:
        return True
    mode = str(raw_mode or "AUTO").strip().upper()
    origin = str(getattr(getattr(requirement, "origin", None), "value", getattr(requirement, "origin", "")) or "").strip().upper()
    if mode == "REQUIRED":
        return True
    if mode in {"ELIGIBILITY_ONLY", "NON_BLOCKING", "NOT_REQUIRED", "DISABLED"}:
        return False
    if mode == "AUTO":
        return origin != "ACQUISITION"
    return False

@dataclass(frozen=True, slots=True)
class EvidenceRequirementProfile:
    claim_type: ClaimType
    requirements: tuple[EvidenceRequirement,...]
    minimum_sufficiency: str = "SUFFICIENT"
    verification_depth: VerificationDepth = VerificationDepth.STANDARD
    methodology_version: str = CANONICAL_EVIDENCE_CONTRACT_VERSION
    revalidation_required: bool = False
    # Claim-level authority policy is deliberately separate from each
    # EvidenceRequirement.authority flag, which describes source/evidence-level
    # authority expectations rather than whether the entire claim needs an
    # authority basis to transition lifecycle. None means inherit the claim's
    # explicit AuthorityModel applicability/template default.
    authority_applicability: "AuthorityApplicability | None" = None
    authority_requirement_reason: str | None = None

    @property
    def required_requirements(self) -> tuple[EvidenceRequirement, ...]:
        return tuple(
            item for item in self.requirements
            if item.is_lifecycle_required
            and not item.conditional_required
        )

    @property
    def conditional_required_requirements(self) -> tuple[EvidenceRequirement, ...]:
        return tuple(
            item for item in self.requirements
            if item.level is EvidenceRequirementLevel.REQUIRED
            and item.conditional_required
            and item.is_lifecycle_required
        )

    @property
    def acquisition_requirements(self) -> tuple[EvidenceRequirement, ...]:
        return tuple(
            item for item in self.requirements
            if item.origin is EvidenceOrigin.ACQUISITION
        )

    @property
    def derived_requirements(self) -> tuple[EvidenceRequirement, ...]:
        return tuple(
            item for item in self.requirements
            if item.origin is not EvidenceOrigin.ACQUISITION
        )

    @property
    def evidence_types(self) -> tuple[str, ...]:
        """Return all evidence classes declared by this claim contract."""
        return tuple(
            dict.fromkeys(
                item.evidence_type
                for item in self.requirements
                if item.evidence_type
            )
        )

    @property
    def required_evidence_types(self) -> tuple[str, ...]:
        """Return only evidence classes at REQUIRED level."""
        return tuple(
            dict.fromkeys(
                item.evidence_type
                for item in self.required_requirements
                if item.evidence_type
            )
        )

    @property
    def requirements_by_evidence_type(
        self,
    ) -> Mapping[str, tuple[EvidenceRequirement, ...]]:
        """Group the claim requirement contract by evidence class."""
        grouped: dict[str, list[EvidenceRequirement]] = {}
        for item in self.requirements:
            if not item.evidence_type:
                continue
            grouped.setdefault(item.evidence_type, []).append(item)
        return {
            evidence_type: tuple(items)
            for evidence_type, items in grouped.items()
        }

    @property
    def minimum_independent_sources(self) -> int:
        return max(
            (
                item.min_independent_sources
                for item in self.required_requirements
            ),
            default=0,
        )

    @property
    def source_engines(self) -> tuple[str, ...]:
        return tuple(
            sorted({
                engine
                for item in self.requirements
                for engine in item.source_engines
            })
        )



def coerce_evidence_requirement(value: Any, *, index: int | None = None) -> EvidenceRequirement:
    """Reconstruct one persisted evidence requirement at a domain boundary.

    UCS JSON hydration is intentionally backward compatible and may retain a
    nested requirement as a Mapping when an older enum token cannot be decoded
    by the generic dataclass hydrator. Lifecycle policy must not operate on that
    raw Mapping: requirement fields are semantically typed and are used by
    identity comparisons throughout the evidence contract.

    This adapter accepts the canonical persisted field names, normalizes
    case/spacing for enum tokens, preserves additive-field presence for
    historical canonical-hash compatibility, and fails with a field-specific
    message when a required semantic value is not recognized.
    """
    if isinstance(value, EvidenceRequirement):
        return value
    if not isinstance(value, Mapping):
        location = f" at index {index}" if index is not None else ""
        raise TypeError(
            f"Evidence requirement{location} must be an EvidenceRequirement "
            f"or persisted mapping; received {type(value).__name__}."
        )

    raw_type = value.get("evidence_type")
    evidence_type = str(getattr(raw_type, "value", raw_type) or "").strip()
    location = (
        f" at index {index} ({evidence_type or 'unknown evidence type'})"
        if index is not None
        else f" ({evidence_type or 'unknown evidence type'})"
    )
    if not evidence_type:
        raise ValueError(f"Persisted evidence requirement{location} has no evidence_type.")

    aliases: dict[type[Enum], dict[str, str]] = {
        # Historical canonical-matrix defect: bank_statement was authored with
        # EvidenceRole.CORROBORATING in the level field. The only safe level
        # equivalent is SUPPORTING; preserve its corroborating role separately.
        EvidenceRequirementLevel: {
            "CORROBORATING": "SUPPORTING",
        },
        EvidenceRole: {
            "CORROBORATION": "CORROBORATING",
            "CORROBORATIVE": "CORROBORATING",
        },
        EvidenceOrigin: {
            "REGISTRY": "REGISTRY_DERIVED",
            "DERIVED": "SUBSYSTEM_DERIVED",
            "SYSTEM_DERIVED": "SUBSYSTEM_DERIVED",
            "SUBSYSTEM": "SUBSYSTEM_DERIVED",
        },
        AuthorityRequirement: {
            "NONE": "NOT_REQUIRED",
            "NOT_APPLICABLE": "NOT_REQUIRED",
        },
    }

    persisted_hash_values: dict[str, tuple[Any, Any]] = {}

    def enum_field(
        field_name: str,
        enum_type: type[Enum],
        *,
        default: Enum | None = None,
    ) -> Enum:
        raw = value.get(field_name, default)
        raw = getattr(raw, "value", raw)
        raw_persisted = raw
        token = str(raw or "").strip().upper().replace("-", "_").replace(" ", "_")
        if not token:
            if default is not None:
                return default
            raise ValueError(
                f"Persisted evidence requirement{location} is missing required "
                f"field '{field_name}'."
            )
        canonical_token = aliases.get(enum_type, {}).get(token, token)
        if canonical_token != raw_persisted:
            # Keep the source token for integrity hashing / canonical JSON. A
            # legacy alias may be normalized for current logic, but silently
            # replacing it here would change the historical claim hash.
            persisted_hash_values[field_name] = (raw_persisted, canonical_token)
        token = canonical_token
        try:
            return enum_type(token)
        except (TypeError, ValueError) as exc:
            allowed = ", ".join(str(item.value) for item in enum_type)
            raise ValueError(
                f"Persisted evidence requirement{location} has unsupported "
                f"{field_name}={raw!r}; expected one of: {allowed}."
            ) from exc

    def sequence_field(field_name: str) -> tuple[str, ...]:
        raw = value.get(field_name, ())
        if raw is None:
            return ()
        if isinstance(raw, str):
            items = (raw,)
        elif isinstance(raw, (tuple, list, set, frozenset)):
            items = tuple(raw)
        else:
            raise ValueError(
                f"Persisted evidence requirement{location} has invalid "
                f"{field_name}; expected a string or sequence."
            )
        return tuple(
            str(getattr(item, "value", item)).strip()
            for item in items
            if str(getattr(item, "value", item)).strip()
        )

    def boolean_field(field_name: str, default: bool) -> bool:
        raw = value.get(field_name, default)
        if isinstance(raw, bool):
            return raw
        if raw in (0, 1):
            return bool(raw)
        token = str(raw or "").strip().upper()
        if token in {"TRUE", "YES", "Y", "1"}:
            return True
        if token in {"FALSE", "NO", "N", "0", ""}:
            return False if raw is not None else default
        raise ValueError(
            f"Persisted evidence requirement{location} has invalid "
            f"{field_name}={raw!r}; expected a boolean."
        )

    try:
        min_sources = int(value.get("min_independent_sources", 0) or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Persisted evidence requirement{location} has invalid "
            "min_independent_sources."
        ) from exc
    if min_sources < 0:
        raise ValueError(
            f"Persisted evidence requirement{location} has negative "
            "min_independent_sources."
        )

    authority = enum_field(
        "authority",
        AuthorityRequirement,
        default=AuthorityRequirement.NOT_REQUIRED,
    )

    notes = value.get("notes")
    if notes is not None and not isinstance(notes, str):
        notes = str(notes)

    return EvidenceRequirement(
        evidence_type=evidence_type,
        level=enum_field("level", EvidenceRequirementLevel),
        role=enum_field("role", EvidenceRole),
        origin=enum_field("origin", EvidenceOrigin),
        source_engines=sequence_field("source_engines"),
        authority=authority,
        min_independent_sources=min_sources,
        coverage_required=boolean_field("coverage_required", True),
        freshness_required=boolean_field("freshness_required", False),
        reconciliation_required=boolean_field("reconciliation_required", False),
        conditional_required=boolean_field("conditional_required", False),
        notes=notes,
        source_adapter_families=sequence_field("source_adapter_families"),
        source_metric_keys=sequence_field("source_metric_keys"),
        source_metric_alternatives_mode=str(
            value.get("source_metric_alternatives_mode", "GOVERNED_MAPPING")
            or "GOVERNED_MAPPING"
        ),
        lifecycle_enforcement=str(
            value.get("lifecycle_enforcement", "AUTO") or "AUTO"
        ),
        _persisted_hash_fields=frozenset(str(key) for key in value.keys()),
        _persisted_hash_values=tuple(
            (field_name, original, normalized)
            for field_name, (original, normalized) in sorted(persisted_hash_values.items())
        ) or None,
    )


def normalize_lifecycle_requirement_profile(
    profile: EvidenceRequirementProfile | None,
) -> EvidenceRequirementProfile | None:
    """Normalize legacy/default evidence classes into non-blocking mapping targets.

    The canonical claim-type matrix is an acquisition vocabulary and semantic
    mapping surface; it is not a universal checklist of native provider record
    names. Only requirements explicitly marked ``lifecycle_enforcement=REQUIRED``
    may turn a missing evidence class into a lifecycle blocker. Legacy profiles
    with no enforcement marker are normalized deterministically: REQUIRED
    ACQUISITION rows remain semantic mapping targets with ELIGIBILITY_ONLY
    enforcement, while REQUIRED derived and cross-pillar obligations remain required.
    """
    if profile is None:
        return None
    normalized: list[EvidenceRequirement] = []
    iec_family = "INSTITUTIONAL_SOURCE_ADAPTER"
    profile_claim_type = str(
        getattr(getattr(profile, "claim_type", None), "value", getattr(profile, "claim_type", ""))
        or ""
    ).strip().upper()
    for index, raw_requirement in enumerate(tuple(getattr(profile, "requirements", ()) or ())):
        # Persisted JSON may retain a nested requirement mapping when the
        # generic hydrator encounters a legacy enum token. Reconstruct it here
        # before applying lifecycle policy; never call dataclasses.replace on
        # an untyped mapping.
        requirement = coerce_evidence_requirement(raw_requirement, index=index)
        level_token = str(getattr(getattr(requirement, "level", None), "value", getattr(requirement, "level", "")) or "").strip().upper()
        origin_token = str(getattr(getattr(requirement, "origin", None), "value", getattr(requirement, "origin", "")) or "").strip().upper()
        mode = str(getattr(requirement, "lifecycle_enforcement", "AUTO") or "AUTO").strip().upper()
        new_level = getattr(requirement, "level", None)

        if mode in {"", "AUTO"}:
            if level_token == "REQUIRED" and origin_token == "ACQUISITION":
                mode = "ELIGIBILITY_ONLY"
            elif level_token == "REQUIRED":
                mode = "REQUIRED"
            else:
                mode = "NON_BLOCKING"
        elif mode in {"ELIGIBILITY_ONLY", "NON_BLOCKING", "NOT_REQUIRED", "DISABLED"} and level_token == "REQUIRED":
            # Keep canonical semantic level for mapping and display; lifecycle
            # enforcement is independently controlled by this policy marker.
            pass

        changes: dict[str, Any] = {}
        # Identity AUTHENTICATION is a provider-neutral acquisition fact.
        # Provider OAuth (Desktop Trading Engine) and gateway handshake
        # (Gateway Engine) are both legitimate sources. Keep the required
        # lifecycle obligation intact; only normalize the permitted producer
        # set for persisted Identity profiles created under older contracts.
        if (
            profile_claim_type == ClaimType.IDENTITY.value
            and canonical_evidence_type(requirement.evidence_type) == "AUTHENTICATION"
            and origin_token == EvidenceOrigin.ACQUISITION.value
            and level_token == EvidenceRequirementLevel.REQUIRED.value
        ):
            permitted_engines = tuple(dict.fromkeys((
                *(str(value).strip().upper() for value in (requirement.source_engines or ()) if str(value).strip()),
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            )))
            current_engines = tuple(
                str(value).strip().upper()
                for value in (requirement.source_engines or ())
                if str(value).strip()
            )
            if current_engines != permitted_engines:
                changes["source_engines"] = permitted_engines

        if new_level is not getattr(requirement, "level", None):
            changes["level"] = new_level
        if mode != str(getattr(requirement, "lifecycle_enforcement", "AUTO") or "AUTO").strip().upper():
            changes["lifecycle_enforcement"] = mode
        # IEC mappings are governed acquisition paths for every claim type. They
        # may qualify as eligible evidence without promoting their native class to
        # a lifecycle requirement. Trust Intelligence still consumes cross-pillar
        # claim states rather than provider records in its own dedicated profile.
        if origin_token == "ACQUISITION":
            families = tuple(getattr(requirement, "source_adapter_families", ()) or ())
            if iec_family not in {str(value).strip().upper() for value in families}:
                changes["source_adapter_families"] = tuple(dict.fromkeys((*families, iec_family)))
        if changes:
            normalized.append(replace(requirement, **changes))
        else:
            normalized.append(requirement)

    # Re-version the normalized profile so persisted snapshots cannot look current
    # after the policy meaning of REQUIRED has changed.
    return replace(
        profile,
        requirements=tuple(normalized),
        methodology_version=CANONICAL_EVIDENCE_CONTRACT_VERSION,
    )



@dataclass(frozen=True, slots=True)
class EvidenceCapability:
    """
    Canonical analytical capability of one evidence class.

    This does not calculate any metric. It declares what the evidence
    semantically establishes, what downstream processing may derive from it,
    which processing domain owns that derivation, and which institutional
    domains may consume the result.
    """

    evidence_type: str

    establishes: tuple[str, ...] = ()
    derived_outputs: tuple[str, ...] = ()

    processing_domain: str | None = None

    downstream_domains: tuple[str, ...] = ()

    minimum_inputs: tuple[str, ...] = ()

    notes: str | None = None


@dataclass(frozen=True, slots=True)
class AuthorityBasis:
    authority_type: AuthorityType
    source_id: str | None = None
    source_name: str | None = None
    basis: str | None = None
    contract_id: str | None = None
    jurisdiction: str | None = None
    effective_from: str | None = None
    effective_to: str | None = None
    scope_description: str | None = None
    authority_weight: float = 1.0
    independent: bool = False
    limitations: tuple[str, ...] = ()
    # Preserve provider/source terminology after the canonical type is resolved.
    native_authority_type: str | None = None
    authority_instrument: str | None = None
    native_authority_instrument: str | None = None


@dataclass(frozen=True, slots=True)
class AuthorityModel:
    required_authority_classes: tuple[str, ...] = ()
    preferred_authority_classes: tuple[str, ...] = ()
    required_authority_types: tuple[AuthorityType, ...] = ()
    preferred_authority_types: tuple[AuthorityType, ...] = ()
    authority_bases: tuple[AuthorityBasis, ...] = ()
    independent_authority_required: bool = False
    effective_period_start: str | None = None
    effective_period_end: str | None = None
    jurisdiction: str | None = None
    contract_id: str | None = None
    scope: str | None = None
    status: AuthorityStatus = AuthorityStatus.NOT_REQUIRED
    limitations: tuple[str, ...] = ()
    authority_notes: str | None = None
    # None denotes a legacy serialized model that predates applicability.
    # The canonical context builder normalizes it against the current profile.
    applicability: AuthorityApplicability | None = None

    @property
    def has_authority_basis(self) -> bool:
        return bool(self.authority_bases)

    @property
    def independent_basis_count(self) -> int:
        return sum(
            1
            for basis in self.authority_bases
            if basis.independent
        )


@dataclass(frozen=True, slots=True)
class ReliabilityPolicy:
    freshness_window_seconds: int|None=None
    revalidation_interval_seconds: int|None=None
    stale_evidence_policy: str="FLAG"
    conflict_policy: str="BLOCK_ESTABLISHMENT"

@dataclass(frozen=True, slots=True)
class ConsumerProfile:
    intended_consumers: tuple[str,...]=()
    disclosure_class: str="INTERNAL"; reliance_class: str="NONE"
    portability: str="RESTRICTED"; reliance_limitations: tuple[str,...]=()

@dataclass(frozen=True, slots=True)
class SufficiencyRule:
    minimum_required_items: int = 1
    minimum_required_coverage_ratio: float = 1.0
    minimum_independent_sources: int = 0
    require_authority: bool = False
    require_reconciliation: bool = False
    allow_partial: bool = True
    allow_conditional: bool = True
    block_on_conflict: bool = True
    block_on_unknown: bool = True
    block_on_unobservable_required: bool = True
    block_on_stale_required: bool = False
    required_outcome: SufficiencyOutcome = SufficiencyOutcome.SUFFICIENT


@dataclass(frozen=True, slots=True)
class MaterialityContext:
    materiality_basis: tuple[str, ...] = ()
    decision_impact_dimensions: tuple[str, ...] = ()
    material_findings: tuple[str, ...] = ()
    default_level: MaterialityLevel = MaterialityLevel.MODERATE
    threshold_policy: str = "CLAIM_SPECIFIC"
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class FreshnessRevalidationPolicy:
    # Structured Plane-A freshness/revalidation contract. The legacy
    # ``policy_mode`` / ``policy_basis`` names remain supported for existing
    # persisted claims and downstream consumers.
    freshness_mode: str = "UNSPECIFIED"
    freshness_basis: str | None = None
    expected_freshness_seconds: int | None = None
    evidence_age_limit_seconds: int | None = None
    change_sensitive: bool = False
    event_triggers: tuple[str, ...] = ()
    review_conditions: tuple[str, ...] = ()
    revalidation_scope: tuple[str, ...] = ()
    adaptive_monitoring: bool = True
    stale_outcome: EvidenceState = EvidenceState.STALE
    # Explicit semantic policy state. These describe the contract rather than
    # asserting that evidence is currently stale.
    policy_mode: str = "UNSPECIFIED"
    policy_basis: str | None = None
    stale_policy: str | None = None
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class VerificationMethod:
    engine: str = "TVS_V2"
    version: str = "2.0"
    rules: tuple[str, ...] = ()
    required_reconciliations: tuple[str, ...] = ()
    representation_reality_test: bool = False
    notes: str | None = None


class CompositionChapter(str, Enum):
    CLAIM_IDENTITY = "CLAIM_IDENTITY"
    INSTITUTIONAL_PURPOSE = "INSTITUTIONAL_PURPOSE"
    EVIDENCE_PROVENANCE = "EVIDENCE_PROVENANCE"
    EVIDENCE_SCOPE = "EVIDENCE_SCOPE"
    VERIFICATION = "VERIFICATION"
    CLAIM_FINDINGS = "CLAIM_FINDINGS"
    TRUST_INTELLIGENCE = "TRUST_INTELLIGENCE"
    ANALYTICS = "ANALYTICS"
    GOVERNANCE = "GOVERNANCE"
    RELATIONSHIPS = "RELATIONSHIPS"
    PUBLIC_TRUST = "PUBLIC_TRUST"
    GOVERNANCE_HISTORY = "GOVERNANCE_HISTORY"


class CompositionValueSource(str, Enum):
    UCS = "UCS"
    EVIDENCE_REGISTRY = "EVIDENCE_REGISTRY"
    TPS = "TPS"
    TVS = "TVS"
    TRUST_INTELLIGENCE = "TRUST_INTELLIGENCE"
    GOVERNANCE = "GOVERNANCE"
    PUBLIC_TRUST = "PUBLIC_TRUST"
    INVESTIGATION = "INVESTIGATION"


@dataclass(frozen=True, slots=True)
class CompositionField:
    key: str
    label: str
    source: CompositionValueSource
    required: bool = False
    repeatable: bool = False
    presentation: str = "VALUE"
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class ClaimComposition:
    """
    Canonical Universal Claim Specification composition.

    This defines what a claim page/report exposes. It does not calculate the
    values; each value remains owned by its canonical subsystem.
    """

    chapters: tuple[CompositionChapter, ...]
    fields_by_chapter: tuple[
        tuple[CompositionChapter, tuple[CompositionField, ...]],
        ...,
    ]

    def fields(
        self,
        chapter: CompositionChapter,
    ) -> tuple[CompositionField, ...]:
        for current, fields in self.fields_by_chapter:
            if current is chapter:
                return fields
        return ()

    @property
    def chapter_keys(self) -> tuple[str, ...]:
        return tuple(
            chapter.value
            for chapter in self.chapters
        )


@dataclass(frozen=True, slots=True)
class ClaimOutputProfile:
    claim_type: ClaimType
    layer: TrustLayer
    pillar_number: int
    title: str
    purpose: str
    institutional_question: str
    chapter_composition: ClaimComposition
    primary_outputs: tuple[str, ...] = ()
    primary_consumers: tuple[str, ...] = ()
    source_domains: tuple[str, ...] = ()
    output_notes: str | None = None



class ClaimStateStatus(str, Enum):
    DEFINED = "DEFINED"
    EVIDENCE_READY = "EVIDENCE_READY"
    VERIFIED = "VERIFIED"
    PUBLISHED = "PUBLISHED"
    LOCKED = "LOCKED"
    BLOCKED = "BLOCKED"
    STALE = "STALE"
    REVALIDATION_REQUIRED = "REVALIDATION_REQUIRED"


class CanonicalStateSource(str, Enum):
    UCS = "UCS"
    EVIDENCE_REGISTRY = "EVIDENCE_REGISTRY"
    TPS = "TPS"
    TVS = "TVS"
    TRUST_INTELLIGENCE = "TRUST_INTELLIGENCE"
    GOVERNANCE = "GOVERNANCE"


@dataclass(frozen=True, slots=True)
class EvidenceStateSummary:
    source_count: int = 0
    evidence_count: int = 0
    evidence_type_count: int = 0
    evidence_type_counts: Mapping[str, int] = field(default_factory=dict)
    # Count of unique canonical Registry objects that passed claim eligibility,
    # grouped by canonical semantic evidence class.
    eligible_evidence_type_counts: Mapping[str, int] = field(default_factory=dict)
    coverage_ratio: float | None = None
    # Eligible object coverage is eligible / registered, never a proxy for
    # required-evidence coverage. Kept under the legacy name for compatibility.
    object_coverage_ratio: float | None = None
    eligible_object_coverage_ratio: float | None = None
    evidence_class_coverage_ratio: float | None = None
    # Distinct required evidence classes observed in the claim-mapped population.
    observed_required_evidence_class_count: int | None = None
    # Canonical required evidence-class denominator.
    required_evidence_class_count: int | None = None
    # Distinct required evidence classes that crossed strict eligibility.
    eligible_required_evidence_class_count: int | None = None
    # Eligible required-class coverage is kept separate from observed class coverage.
    eligible_evidence_class_coverage_ratio: float | None = None
    required_evidence_coverage_ratio: float | None = None
    source_count_state: str = "UNAVAILABLE"
    # Explicit canonical count of independently identified evidence sources.
    # None means the Registry did not provide an explicit independent-source
    # determination; UCS must not infer one from ordinary source volume.
    independent_source_count: int | None = None
    coverage_basis: str | None = None
    mapped_count: int | None = None
    eligible_count: int | None = None
    excluded_count: int | None = None
    mapped_excluded_count: int | None = None
    unmapped_count: int | None = None
    non_eligible_or_unmapped_count: int | None = None
    required_requirement_count: int = 0
    # Requirements with at least one governed Registry representation, whether
    # or not that representation passed claim-scope eligibility.
    mapped_required_requirement_count: int = 0
    requirement_mapping_coverage_ratio: float | None = None
    # Requirements supported by at least one eligible claim-scoped object.
    matched_required_requirement_count: int = 0
    missing_required_requirement_count: int = 0
    requirement_status: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    evidence_quality: str | None = None
    primary_tier: str | None = None
    freshness_status: str | None = None
    reconciliation_status: str | None = None
    missing_required: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    capabilities: tuple[Mapping[str, Any], ...] = ()
    registry_snapshot_id: str | None = None
    # TTL projection time and source Registry snapshot time are distinct.
    # The former is supplied by UCS; the latter remains unavailable unless the
    # source Registry actually reports it.
    registry_generated_at: str | None = None
    generated_at: str | None = None
    # Server-evaluated proof-alternative groups. These are consumed by Verify;
    # acquisition coverage alone never grants claim verification.
    proof_alternative_decisions: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PerformanceStateSummary:
    available: bool = False
    version: str | None = None
    trade_count: int | None = None
    net_profit: float | None = None
    gross_profit: float | None = None
    gross_loss: float | None = None
    profit_factor: float | None = None
    expectancy: float | None = None
    average_win: float | None = None
    average_loss: float | None = None
    payoff_ratio: float | None = None
    winning_trades: int | None = None
    losing_trades: int | None = None
    win_rate: float | None = None
    loss_rate: float | None = None
    max_drawdown: float | None = None
    recovery_factor: float | None = None
    volatility: float | None = None
    sharpe: float | None = None
    sortino: float | None = None
    performance_band: str | None = None
    workspace_scope: bool = False
    generated_at: str | None = None
    derived_outputs: Mapping[str, Any] = field(default_factory=dict)
    derived_output_metadata: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    derived_output_states: Mapping[str, str] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class VerificationStateSummary:
    available: bool = False
    version: str | None = None
    verification_score: float | None = None
    verification_maximum: float | None = None
    assessed_verification_score: float | None = None
    assessed_verification_maximum: float | None = None
    score_basis: str | None = None
    verification_band: str | None = None
    verification_state: str | None = None
    evidence_score: float | None = None
    integrity_score: float | None = None
    governance_score: float | None = None
    transparency_score: float | None = None
    stability_score: float | None = None
    network_score: float | None = None
    review_score: float | None = None
    dispute_score: float | None = None
    # TVS-owned denominators for transparent score presentation. These are read
    # from the verification certificate components; UCS never invents them.
    evidence_maximum: float | None = None
    integrity_maximum: float | None = None
    governance_maximum: float | None = None
    transparency_maximum: float | None = None
    stability_maximum: float | None = None
    network_maximum: float | None = None
    review_maximum: float | None = None
    dispute_maximum: float | None = None
    # Canonical TVS component assessment states.
    component_states: Mapping[str, str] = field(default_factory=dict)
    component_details: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    certificate_id: str | None = None
    notes: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    # When supplied by the upstream Registry, distinct from the UCS projection
    # generation timestamp. Never synthesize this from the materialization time.
    registry_generated_at: str | None = None
    generated_at: str | None = None


@dataclass(frozen=True, slots=True)
class ObservedEvidenceScope:
    """
    Canonical observed scope derived from materialized Evidence Registry state.

    This is deliberately distinct from ClaimScope: ClaimScope is the declared
    boundary of the claim, while ObservedEvidenceScope describes what the
    materialized evidence actually contains. UCS transports this state and
    never infers it from page presentation.
    """

    period_start: str | None = None
    period_end: str | None = None
    entity_ids: tuple[str, ...] = ()
    account_ids: tuple[str, ...] = ()
    member_ids: tuple[str, ...] = ()
    asset_classes: tuple[str, ...] = ()
    symbols: tuple[str, ...] = ()
    strategies: tuple[str, ...] = ()
    currencies: tuple[str, ...] = ()
    jurisdictions: tuple[str, ...] = ()
    # Actual source/source-connection identifiers; never Registry object IDs.
    source_ids: tuple[str, ...] = ()
    # Unique canonical Registry object IDs eligible in this materialized scope.
    registry_evidence_ids: tuple[str, ...] = ()
    provider_names: tuple[str, ...] = ()
    provider_platforms: tuple[str, ...] = ()
    broker_servers: tuple[str, ...] = ()
    evidence_types: tuple[str, ...] = ()
    evidence_count: int = 0
    source_count: int = 0
    resolution_status: str = "UNSET"
    scope_notes: str | None = None
    generated_at: str | None = None
    period_timezone_state: str = "NOT_ASSESSED"
    # Bounded, payload-free event projections built from eligible Registry records.
    # The full source payload remains owned by Evidence Registry.
    timeline_events: tuple[Mapping[str, Any], ...] = ()
    timeline_summary: Mapping[str, Any] = field(default_factory=dict)
    # Only set when supplied by an explicit workspace/claim display-timezone setting.
    display_timezone: str | None = None


@dataclass(frozen=True, slots=True)
class ClaimFindingsState:
    """
    Materialized claim findings owned by UCS/downstream governance state.

    The core narrative fields remain backward compatible while the extended
    fields carry the canonical Plane-B finding metadata produced by the
    downstream claim materialization layer. These fields are transport state;
    UCS does not calculate the underlying analytical signals itself.
    """

    institutional_verdict: str | None = None
    key_findings: tuple[str, ...] = ()
    strengths: tuple[str, ...] = ()
    weaknesses: tuple[str, ...] = ()
    observed_risks: tuple[str, ...] = ()
    observed_controls: tuple[str, ...] = ()
    confidence: float | str | None = None
    recommendations: tuple[str, ...] = ()

    # Canonical Plane-B finding metadata used by downstream materialization.
    claim_type: str | None = None
    profile_version: str | None = None
    intelligence_version: str | None = None
    institutional_question: str | None = None
    purpose: str | None = None
    decision_context: str | None = None
    scope_summary: str | None = None
    intelligence_summary: str | None = None
    evidence_posture: Mapping[str, Any] = field(default_factory=dict)
    analytical_posture: Mapping[str, Any] = field(default_factory=dict)
    reasoning_posture: Mapping[str, Any] = field(default_factory=dict)
    verification_posture: Mapping[str, Any] = field(default_factory=dict)
    temporal_posture: Mapping[str, Any] = field(default_factory=dict)
    materiality_posture: Mapping[str, Any] = field(default_factory=dict)
    trust_contribution: Mapping[str, Any] = field(default_factory=dict)
    public_trust_posture: Mapping[str, Any] = field(default_factory=dict)
    intelligence_rule_ids: tuple[str, ...] = ()
    intelligence_relationships: tuple[Mapping[str, Any], ...] = ()
    finding_records: tuple[Mapping[str, Any], ...] = ()
    material_finding_count: int = 0
    affected_metrics: tuple[str, ...] = ()
    verification_impact: tuple[str, ...] = ()
    trust_impact: tuple[str, ...] = ()
    revalidation_impact: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    analytical_interpretations: tuple[Mapping[str, Any], ...] = ()
    claim_intelligence_status: str = "NOT_MATERIALIZED"

    generated_at: str | None = None


@dataclass(frozen=True, slots=True)
class AnalyticsState:
    """
    Already-computed domain analytics for the canonical claim state.

    TPS remains the owner of trading-performance state exposed through
    ``performance`` and the legacy metric-oriented fields. DAS owns
    deterministic non-TPS domain analytics exposed through ``domain_outputs``.
    UCS transports and composes these results; it does not calculate them.
    """

    available: bool = False

    # Existing TPS-backed analytics retained for compatibility.
    equity_curve: Any | None = None
    metrics: tuple[Mapping[str, Any], ...] = ()
    timeline: tuple[Mapping[str, Any], ...] = ()
    trade_distribution: Any | None = None
    performance: Any | None = None
    exposure: Any | None = None
    pnl: Any | None = None

    # DAS-backed deterministic domain analytics.
    domain_outputs: Mapping[str, Any] = field(default_factory=dict)
    domain_output_states: Mapping[str, str] = field(default_factory=dict)
    domain_output_metadata: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    metric_contexts: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    # Claim-scoped inventory of source-reported metrics supplied through IEC.
    # It is descriptive, read-only, and does not mean the values are verified.
    source_metric_inventory: Mapping[str, Any] = field(default_factory=dict)
    # ``domain_output_count`` is the declared output denominator. Keep the
    # computed numerator separate so every claim type uses the same semantics.
    domain_output_count: int = 0
    domain_computed_count: int = 0
    domain_unavailable_count: int = 0
    domain_insufficient_count: int = 0
    domain_not_applicable_count: int = 0
    domain_unknown_count: int = 0
    analytical_coverage_ratio: float | None = None
    # Claim-level analytical interpretation metadata. TPS/DAS remain owners of
    # the underlying measurements.
    claim_type: str | None = None
    claim_profile_version: str | None = None
    analytics_families: tuple[str, ...] = ()
    elite_relationships: tuple[str, ...] = ()
    applicable_output_count: int = 0
    applicable_output_coverage_ratio: float | None = None
    interpretation: str | None = None
    population_context: Mapping[str, Any] = field(default_factory=dict)
    domains_executed: tuple[str, ...] = ()
    analytics_version: str | None = None
    registry_snapshot_id: str | None = None
    warnings: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    generated_at: str | None = None


@dataclass(frozen=True, slots=True)
class GovernanceState:
    """Materialized governance state; no browser-side reconstruction."""

    materialization_status: str = "NOT_MATERIALIZED"
    lifecycle: str | None = None
    version: int | str | None = None
    claim_graph: tuple[Any, ...] = ()
    lineage: tuple[Any, ...] = ()
    audit: tuple[Any, ...] = ()
    network: tuple[Any, ...] = ()
    exposure: Any | None = None
    publication: Any | None = None
    generated_at: str | None = None


@dataclass(frozen=True, slots=True)
class RelationshipState:
    """Materialized claim dependency and consumer relationships."""

    materialization_status: str = "NOT_MATERIALIZED"
    supports: tuple[Any, ...] = ()
    consumed_by: tuple[Any, ...] = ()
    depends_on: tuple[Any, ...] = ()
    related_claims: tuple[Any, ...] = ()
    verification_certificate: str | None = None
    capital_assessment: Any | None = None
    # Claim Intelligence relationship projection. These are structured graph
    # records, not acquisition or verification truth.
    source_nodes: tuple[Mapping[str, Any], ...] = ()
    processing_nodes: tuple[Mapping[str, Any], ...] = ()
    institutional_consumers: tuple[str, ...] = ()
    relationship_edges: tuple[Mapping[str, Any], ...] = ()
    relationship_summary: str | None = None
    intelligence_version: str | None = None
    generated_at: str | None = None


@dataclass(frozen=True, slots=True)
class PublicTrustState:
    """
    Materialized public-trust/disclosure state.

    Claim-specific disclosure metadata is transported from the downstream
    materialization layer; UCS does not invent public exposure or verification
    results.
    """

    materialization_status: str = "NOT_MATERIALIZED"
    claim_type: str | None = None
    profile_version: str | None = None
    # Canonical claim-owned policy context; populated without inventing public outputs.
    visibility: str | None = None
    lifecycle: str | None = None
    disclosure_class: str | None = None
    reliance_class: str | None = None
    portability: str | None = None
    public_url: str | None = None
    verification_url: str | None = None
    qr: Any | None = None
    disclosure: Any | None = None
    redactions: tuple[Any, ...] = ()
    public_summary: str | None = None
    institutional_summary: str | None = None
    permitted_fields: tuple[str, ...] = ()
    disclosure_eligible: bool = False
    disclosure_reasons: tuple[str, ...] = ()
    currentness: str | None = None
    posture_summary: str | None = None
    publication_basis: tuple[str, ...] = ()
    blocked_fields: tuple[str, ...] = ()
    blocking_conditions: tuple[str, ...] = ()
    verification_limitations: tuple[str, ...] = ()
    lifecycle_dependency: str | None = None
    revalidation_triggers: tuple[str, ...] = ()
    intelligence_summary: str | None = None
    limitations: tuple[str, ...] = ()
    generated_at: str | None = None


@dataclass(frozen=True, slots=True)
class GovernanceHistoryState:
    """Materialized historical governance records."""

    materialization_status: str = "NOT_MATERIALIZED"
    audit_timeline: tuple[Any, ...] = ()
    disputes: tuple[Any, ...] = ()
    reviews: tuple[Any, ...] = ()
    challenges: tuple[Any, ...] = ()
    approvals: tuple[Any, ...] = ()
    generated_at: str | None = None


@dataclass(frozen=True, slots=True)
class ClaimStateSnapshot:
    """
    Canonical read model for UCS.

    It contains the latest already-computed state from Evidence Registry,
    TPS, TVS, governance, and Trust Intelligence. It never recalculates
    those subsystem outputs.

    Governance metadata and Trust Intelligence are first-class state domains
    rather than being discarded during UCS assembly.
    """

    claim_id: int | None
    workspace_id: int
    version_number: int
    status: ClaimStateStatus
    lifecycle: ClaimLifecycle
    visibility: ClaimVisibility
    evidence: EvidenceStateSummary
    performance: PerformanceStateSummary
    verification: VerificationStateSummary
    observed_scope: ObservedEvidenceScope = field(default_factory=ObservedEvidenceScope)
    findings: ClaimFindingsState = field(default_factory=ClaimFindingsState)
    # First-class bounded claim-level intelligence projection. The legacy
    # ``findings`` field remains as a compatibility projection of this state.
    claim_intelligence: Mapping[str, Any] = field(default_factory=dict)
    analytics: AnalyticsState = field(default_factory=AnalyticsState)
    governance: GovernanceState = field(default_factory=GovernanceState)
    relationships: RelationshipState = field(default_factory=RelationshipState)
    public_trust: PublicTrustState = field(default_factory=PublicTrustState)
    governance_history: GovernanceHistoryState = field(default_factory=GovernanceHistoryState)
    governance_metadata: Mapping[str, Any] = field(default_factory=dict)
    trust_intelligence: Mapping[str, Any] = field(default_factory=dict)
    normalized_calculation_context: Any | None = None
    das_result: Any | None = None
    evidence_reasoning_context: Any | None = None
    calculation_run_id: str | None = None
    generated_at: str | None = None
    state_source: CanonicalStateSource = CanonicalStateSource.UCS
    snapshot_id: str | None = None
    stale: bool = False
    revalidation_required: bool = False
    blockers: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=dict)





@dataclass(frozen=True, slots=True)
class CanonicalIntegrationEnvelope:
    """
    Already-materialized upstream state for one UCS assembly.

    UCS adapts these objects; it does not recompute their domain semantics.
    """
    registry_snapshot: Any | None = None
    tps_result: Any | None = None
    tvs_certificate: Any | None = None
    observed_scope: ObservedEvidenceScope = field(default_factory=ObservedEvidenceScope)
    findings: ClaimFindingsState = field(default_factory=ClaimFindingsState)
    claim_intelligence: Mapping[str, Any] = field(default_factory=dict)
    analytics: AnalyticsState = field(default_factory=AnalyticsState)
    governance: GovernanceState = field(default_factory=GovernanceState)
    relationships: RelationshipState = field(default_factory=RelationshipState)
    public_trust: PublicTrustState = field(default_factory=PublicTrustState)
    governance_history: GovernanceHistoryState = field(default_factory=GovernanceHistoryState)
    governance_metadata: Mapping[str, Any] = field(default_factory=dict)
    trust_intelligence: Mapping[str, Any] = field(default_factory=dict)
    normalized_calculation_context: Any | None = None
    das_result: Any | None = None
    evidence_reasoning_context: Any | None = None
    calculation_run_id: str | None = None
    snapshot_id: str | None = None
    generated_at: str | None = None



class SnapshotAvailability(str, Enum):
    MISS = "MISS"
    HIT = "HIT"
    STALE = "STALE"
    INVALID = "INVALID"
    BYPASS = "BYPASS"


class SnapshotSourceType(str, Enum):
    EVIDENCE_REGISTRY = "EVIDENCE_REGISTRY"
    TPS = "TPS"
    TVS = "TVS"
    COMPOSITE = "COMPOSITE"


@dataclass(frozen=True, slots=True)
class SnapshotMetadata:
    snapshot_id: str
    source_type: SnapshotSourceType
    workspace_id: int
    claim_id: int | None = None
    version_number: int | None = None
    created_at: str | None = None
    expires_at: str | None = None
    source_version: str | None = None
    availability: SnapshotAvailability = SnapshotAvailability.HIT
    stale: bool = False
    metadata: Mapping[str, Any] = field(
        default_factory=dict
    )





@dataclass(frozen=True, slots=True)
class UCSFinalGateResult:
    passed: bool
    twelve_pillar_passed: bool
    lifecycle_passed: bool
    persistence_boundary_passed: bool
    warm_path_passed: bool
    max_claim_latency_seconds: float
    total_claim_latency_seconds: float
    case_count: int
    passed_case_count: int
    failures: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ClaimE2EAcceptanceCase:
    claim_type: ClaimType
    expected_layer: TrustLayer
    expected_pillar_number: int
    required_tps: bool
    required_tvs: bool
    expected_chapter_count: int = 12


@dataclass(frozen=True, slots=True)
class ClaimE2EAcceptanceResult:
    claim_type: ClaimType
    passed: bool
    failures: tuple[str, ...] = ()
    latency_seconds: float = 0.0
    lifecycle_valid: bool = False
    composition_valid: bool = False
    canonical_state_valid: bool = False
    tps_integrated: bool = False
    tvs_integrated: bool = False


@dataclass(frozen=True, slots=True)
class PersistenceLookup:
    """
    Exact lookup key for one claim/version.

    This contract intentionally has no workspace-wide query semantics.
    """
    workspace_id: int
    claim_id: int
    version_number: int | None = None


@dataclass(frozen=True, slots=True)
class PersistenceOperationResult:
    found: bool
    claim: Any | None = None
    snapshot_bundle: CanonicalSnapshotBundle | None = None
    source: str = "APPLICATION_PERSISTENCE"
    cache_status: SnapshotAvailability = SnapshotAvailability.MISS
    metadata: Mapping[str, Any] = field(
        default_factory=dict
    )


@dataclass(frozen=True, slots=True)
class CanonicalSnapshotBundle:
    evidence: Any | None = None
    performance: Any | None = None
    verification: Any | None = None
    observed_scope: ObservedEvidenceScope = field(default_factory=ObservedEvidenceScope)
    findings: ClaimFindingsState = field(default_factory=ClaimFindingsState)
    claim_intelligence: Mapping[str, Any] = field(default_factory=dict)
    analytics: AnalyticsState = field(default_factory=AnalyticsState)
    governance: GovernanceState = field(default_factory=GovernanceState)
    relationships: RelationshipState = field(default_factory=RelationshipState)
    public_trust: PublicTrustState = field(default_factory=PublicTrustState)
    governance_history: GovernanceHistoryState = field(default_factory=GovernanceHistoryState)
    governance_metadata: Mapping[str, Any] = field(
        default_factory=dict
    )
    trust_intelligence: Mapping[str, Any] = field(
        default_factory=dict
    )
    normalized_calculation_context: Any | None = None
    das_result: Any | None = None
    evidence_reasoning_context: Any | None = None
    calculation_run_id: str | None = None
    evidence_meta: SnapshotMetadata | None = None
    performance_meta: SnapshotMetadata | None = None
    verification_meta: SnapshotMetadata | None = None
    composite_snapshot_id: str | None = None
    generated_at: str | None = None


@dataclass(frozen=True, slots=True)
class ClaimStateAssemblyRequest:
    """
    Immutable service input for assembling canonical claim state.

    The contained domains are already-produced subsystem outputs. UCS
    transports them and never recalculates their underlying semantics.
    """

    evidence: EvidenceStateSummary = field(
        default_factory=EvidenceStateSummary
    )
    performance: PerformanceStateSummary = field(
        default_factory=PerformanceStateSummary
    )
    verification: VerificationStateSummary = field(
        default_factory=VerificationStateSummary
    )
    observed_scope: ObservedEvidenceScope = field(default_factory=ObservedEvidenceScope)
    findings: ClaimFindingsState = field(default_factory=ClaimFindingsState)
    claim_intelligence: Mapping[str, Any] = field(default_factory=dict)
    analytics: AnalyticsState = field(default_factory=AnalyticsState)
    governance: GovernanceState = field(default_factory=GovernanceState)
    relationships: RelationshipState = field(default_factory=RelationshipState)
    public_trust: PublicTrustState = field(default_factory=PublicTrustState)
    governance_history: GovernanceHistoryState = field(default_factory=GovernanceHistoryState)
    governance_metadata: Mapping[str, Any] = field(
        default_factory=dict
    )
    trust_intelligence: Mapping[str, Any] = field(
        default_factory=dict
    )
    normalized_calculation_context: Any | None = None
    das_result: Any | None = None
    evidence_reasoning_context: Any | None = None
    calculation_run_id: str | None = None
    snapshot_id: str | None = None
    generated_at: str | None = None


@dataclass(frozen=True, slots=True)
class ClaimSpecification:
    identity: ClaimIdentity
    name: str
    claim_type: ClaimType
    layer: TrustLayer
    pillar_number: int
    purpose: str
    institutional_question: str
    business_context: str | None = None
    decision_context: str | None = None
    scope: ClaimScope = field(default_factory=ClaimScope)
    authority_model: AuthorityModel = field(default_factory=AuthorityModel)
    evidence_requirements: EvidenceRequirementProfile | None = None
    reliability_policy: ReliabilityPolicy = field(
        default_factory=ReliabilityPolicy
    )
    consumers: ConsumerProfile = field(
        default_factory=ConsumerProfile
    )
    sufficiency_rules: SufficiencyRule = field(
        default_factory=SufficiencyRule
    )
    materiality_context: MaterialityContext = field(
        default_factory=MaterialityContext
    )
    freshness_revalidation: FreshnessRevalidationPolicy = field(
        default_factory=FreshnessRevalidationPolicy
    )
    verification_method: VerificationMethod = field(
        default_factory=VerificationMethod
    )
    output_profile: ClaimOutputProfile | None = None
    canonical_state: ClaimStateSnapshot | None = None
    methodology_notes: str | None = None


@dataclass(frozen=True, slots=True)
class LifecycleState:
    lifecycle: ClaimLifecycle; visibility: ClaimVisibility
    mutable: bool; terminal: bool

@dataclass(frozen=True, slots=True)
class ClaimLineage:
    root_claim_id: int|None; parent_claim_id: int|None; version_number: int
    previous_claim_hash: str|None=None; claim_hash: str|None=None

@dataclass(frozen=True, slots=True)
class ClaimAuditEvent:
    event_type: str; claim_id: int|None; workspace_id: int
    old_state: ClaimLifecycle|None; new_state: ClaimLifecycle|None
    old_visibility: ClaimVisibility|None; new_visibility: ClaimVisibility|None
    actor_id: str|None=None; reason: str|None=None; claim_hash: str|None=None
    metadata: Mapping[str,Any]=field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LifecycleCompatibilityProfile:
    """
    Locked V1 semantics preserved by UCS V2.

    The profile is declarative; the engine remains the authority for
    transition enforcement.
    """

    draft_visibility: ClaimVisibility = ClaimVisibility.PRIVATE
    verified_visibility: ClaimVisibility = ClaimVisibility.PRIVATE
    published_visibility: ClaimVisibility = ClaimVisibility.UNLISTED
    locked_visibility: ClaimVisibility = ClaimVisibility.PUBLIC

    draft_mutable: bool = True
    verified_mutable: bool = False
    published_mutable: bool = False
    locked_mutable: bool = False

    draft_terminal: bool = False
    verified_terminal: bool = False
    published_terminal: bool = False
    locked_terminal: bool = True

    allowed_transitions: tuple[
        tuple[ClaimLifecycle, ClaimLifecycle],
        ...
    ] = (
        (ClaimLifecycle.DRAFT, ClaimLifecycle.VERIFIED),
        (ClaimLifecycle.VERIFIED, ClaimLifecycle.PUBLISHED),
        (ClaimLifecycle.PUBLISHED, ClaimLifecycle.LOCKED),
    )


@dataclass(frozen=True, slots=True)
class LifecycleCompatibilityResult:
    lifecycle: ClaimLifecycle
    visibility: ClaimVisibility
    mutable: bool
    terminal: bool
    compatible: bool = True
    violations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CanonicalClaim:
    specification: ClaimSpecification; lifecycle: LifecycleState; lineage: ClaimLineage
    created_at: str|None=None; updated_at: str|None=None
    verified_at: str|None=None; published_at: str|None=None; locked_at: str|None=None
    created_by: str|None=None; verified_by: str|None=None
    published_by: str|None=None; locked_by: str|None=None

@dataclass(frozen=True, slots=True)
class ClaimOperationResult:
    claim: CanonicalClaim; audit_event: ClaimAuditEvent
    message: str; warnings: tuple[str,...]=()

@dataclass(frozen=True, slots=True)
class ClaimTypeProfile:
    definition: PillarDefinition
    evidence_requirements: EvidenceRequirementProfile

ENGINE_EVIDENCE_TYPES = {
"DESKTOP_TRADING_ENGINE": ("terminal","user","broker","server","account","balance","margin","equity","buying_power","symbol","price","order","execution","position","trade"),
"GATEWAY_ENGINE": ("gateway","session","authentication","endpoint","connection","account","instrument","market_data","quote","order","execution","position","trade"),
"FINANCIAL_ENGINE": ("cash_balance","cash_transfer","settlement_instruction","settlement_confirmation","custody_holding","funding_event","corporate_action","bank_statement","letter_of_credit","bank_guarantee","collateral","margin","payment"),
}

_LAYER1 = TrustLayer.LAYER_I_FOUNDATIONAL; _LAYER2 = TrustLayer.LAYER_II_OPERATIONAL
_LAYER3 = TrustLayer.LAYER_III_VERIFICATION; _LAYER4 = TrustLayer.LAYER_IV_MARKET

def _p(t,l,n,title,q,purpose,examples,ev,eng): return PillarDefinition(t,l,n,title,q,purpose,examples,ev,eng)

PILLAR_DEFINITIONS = {
ClaimType.IDENTITY:_p(ClaimType.IDENTITY,_LAYER1,1,"Identity",CANONICAL_QUESTIONS_BY_CLAIM_TYPE["IDENTITY"],"Establish the identity of the trading participant.",("Identity Verified","Organization Verified","Broker Account Verified","Ownership Verified","Provider Identity Verified"),("user","broker","account","authentication"),("DESKTOP_TRADING_ENGINE","GATEWAY_ENGINE","FINANCIAL_ENGINE")),
ClaimType.INFRASTRUCTURE:_p(ClaimType.INFRASTRUCTURE,_LAYER1,2,"Infrastructure",CANONICAL_QUESTIONS_BY_CLAIM_TYPE["INFRASTRUCTURE"],"Establish trust in the operating environment.",("Desktop Environment Verified","Gateway Connectivity Verified","Trading Environment Verified","Platform Integrity Verified","Authentication Verified","Provider Synchronization Verified"),("terminal","server","gateway","session","authentication","connection","endpoint"),("DESKTOP_TRADING_ENGINE","GATEWAY_ENGINE")),
ClaimType.FINANCIAL:_p(ClaimType.FINANCIAL,_LAYER1,3,"Financial",CANONICAL_QUESTIONS_BY_CLAIM_TYPE["FINANCIAL"],"Establish financial legitimacy.",("Capital Verified","Funding Verified","Settlement Verified","Custody Verified","Cash Flow Verified","Collateral Verified","Payment Verification"),("cash_balance","cash_transfer","settlement_confirmation","custody_holding","funding_event","balance","corporate_action","balance_adjustment","collateral","payment"),("FINANCIAL_ENGINE",)),
ClaimType.TRADING:_p(ClaimType.TRADING,_LAYER2,4,"Trading",CANONICAL_QUESTIONS_BY_CLAIM_TYPE["TRADING"],"Measure trading operations.",("Trading Performance","Execution Quality","Position Management","Portfolio Performance","Trade History","Strategy Statistics"),("order","execution","position","trade","symbol","instrument","price","quote","market_data","history","trade_cost","corporate_action","equity","provider_report"),("DESKTOP_TRADING_ENGINE","GATEWAY_ENGINE")),
ClaimType.RISK:_p(ClaimType.RISK,_LAYER2,5,"Risk",CANONICAL_QUESTIONS_BY_CLAIM_TYPE["RISK"],"Measure institutional risk discipline.",("Risk Management","Drawdown Control","Exposure Control","Position Sizing","Margin Discipline","Leverage Management","Concentration Risk"),("position","margin","equity","balance","buying_power","symbol","instrument","price","quote","market_data","order","trade","balance_adjustment","collateral","risk_position","risk_snapshot","risk_limit","risk_limit_breach","risk_override_event","stress_test","source_metric"),("DESKTOP_TRADING_ENGINE","GATEWAY_ENGINE","FINANCIAL_ENGINE")),
ClaimType.GOVERNANCE:_p(ClaimType.GOVERNANCE,_LAYER2,6,"Governance",CANONICAL_QUESTIONS_BY_CLAIM_TYPE["GOVERNANCE"],"Measure operational governance.",("Governance Framework","Policy Compliance","Operational Governance","Decision Governance","Workflow Governance","Control Framework"),("account","audit_event","authentication","session","connection","endpoint","gateway","terminal","activity","order","execution","trade","position"),("DESKTOP_TRADING_ENGINE","GATEWAY_ENGINE")),
ClaimType.DUE_DILIGENCE:_p(ClaimType.DUE_DILIGENCE,_LAYER3,7,"Due Diligence",CANONICAL_QUESTIONS_BY_CLAIM_TYPE["DUE_DILIGENCE"],"Establish institutional review readiness.",("Due Diligence Ready","Allocator Ready","Institutional Review Ready","Investment Committee Ready","Operational Review Ready"),("identity_claim","financial_claim","trading_claim","risk_claim","governance_claim","evidence_record","verification_result"),("DESKTOP_TRADING_ENGINE","GATEWAY_ENGINE","FINANCIAL_ENGINE")),
ClaimType.TRANSPARENCY:_p(ClaimType.TRANSPARENCY,_LAYER3,8,"Transparency",CANONICAL_QUESTIONS_BY_CLAIM_TYPE["TRANSPARENCY"],"Establish evidence visibility.",("Evidence Transparency","Disclosure Completeness","Traceability","Audit Trail","Evidence Availability"),("evidence_record","audit_event","registry_snapshot","verification_artifact","history","activity","provider_report"),("DESKTOP_TRADING_ENGINE","GATEWAY_ENGINE","FINANCIAL_ENGINE")),
ClaimType.INTEGRITY:_p(ClaimType.INTEGRITY,_LAYER3,9,"Integrity",CANONICAL_QUESTIONS_BY_CLAIM_TYPE["INTEGRITY"],"Establish evidence authenticity.",("Evidence Integrity","Provenance Verified","Manipulation Detection","Data Consistency","Evidence Authenticity"),("evidence_record","provenance","hash","integrity_scan","evidence_graph","activity","provider_report"),("DESKTOP_TRADING_ENGINE","GATEWAY_ENGINE","FINANCIAL_ENGINE")),
ClaimType.COMPLIANCE:_p(ClaimType.COMPLIANCE,_LAYER4,10,"Compliance",CANONICAL_QUESTIONS_BY_CLAIM_TYPE["COMPLIANCE"],"Establish regulatory trust.",("Account & Identity Evidence","Authentication & Access","Broker / Provider Verification","Operational Activity Monitoring","Account Controls","System Controls","Compliance Evidence Completeness"),("user","account","authentication","broker","session","connection","endpoint","gateway","trade","order","position","execution","balance","equity","margin"),("DESKTOP_TRADING_ENGINE","GATEWAY_ENGINE")),
ClaimType.REPUTATION:_p(ClaimType.REPUTATION,_LAYER4,11,"Reputation",CANONICAL_QUESTIONS_BY_CLAIM_TYPE["REPUTATION"],"Establish market confidence.",("Independent Reviews","Institutional References","Counterparty Reputation","Professional Reputation","External Validation"),("review","reference","counterparty_record","external_validation"),("DESKTOP_TRADING_ENGINE","GATEWAY_ENGINE","FINANCIAL_ENGINE")),
ClaimType.TRUST_INTELLIGENCE:_p(ClaimType.TRUST_INTELLIGENCE,_LAYER4,12,"Trust Intelligence",CANONICAL_QUESTIONS_BY_CLAIM_TYPE["TRUST_INTELLIGENCE"],"Synthesize institutional trust across lower pillars.",("Institutional Trust Score","Capital Allocation Readiness","Trust Stability","Trust Trend","Confidence Rating","Institutional Confidence Index"),("identity_claim","infrastructure_claim","financial_claim","trading_claim","risk_claim","governance_claim","due_diligence_claim","transparency_claim","integrity_claim","compliance_claim","reputation_claim"),("DESKTOP_TRADING_ENGINE","GATEWAY_ENGINE","FINANCIAL_ENGINE")),
}


# Semantic evidence types produced directly by the three acquisition engines.
# These names are deliberately provider-neutral.
ENGINE_EVIDENCE_TYPES = {
    engine: tuple(value.lower() for value in values)
    for engine, values in ENGINE_SOURCE_EVIDENCE_TYPES.items()
}

# Evidence Explorer exposes a few semantic classes that historically were not
# listed in the engine vocabulary even though the Registry can persist them. Add
# them to the aggregate acquisition vocabulary without inventing provider
# ownership in the claim contracts. The requirement source_engines still decide
# which producer is admissible for a specific requirement.
_ENGINE_SEMANTIC_EXTRAS: dict[str, tuple[str, ...]] = {
    "DESKTOP_TRADING_ENGINE": (
        "history",
        "activity",
        "trade_cost",
        "balance_adjustment",
        "provider_report",
    ),
    "GATEWAY_ENGINE": (
        "history",
        "activity",
        "trade_cost",
        "balance_adjustment",
        "provider_report",
    ),
    "FINANCIAL_ENGINE": (
        "activity",
        "balance_adjustment",
        "provider_report",
    ),
}
ENGINE_EVIDENCE_TYPES = {
    engine: tuple(dict.fromkeys(tuple(values) + _ENGINE_SEMANTIC_EXTRAS.get(engine, ())))
    for engine, values in ENGINE_EVIDENCE_TYPES.items()
}
DERIVED_EVIDENCE_TYPES = (
    "audit_event", "approval_record", "policy_record", "decision_record",
    "workflow_record", "claim", "evidence_record", "verification_result",
    "registry_snapshot", "verification_artifact", "provenance", "hash",
    "integrity_scan", "evidence_graph", "authorization", "jurisdiction",
    "compliance_record", "review", "reference", "counterparty_record",
    "external_validation", "performance_metrics", "risk_metrics",
    "identity_claim", "infrastructure_claim",
    "financial_claim", "trading_claim", "risk_claim", "governance_claim",
    "due_diligence_claim", "transparency_claim", "integrity_claim",
    "compliance_claim", "reputation_claim",
)


def _requirement(
    evidence_type: str,
    *,
    level: EvidenceRequirementLevel,
    role: EvidenceRole,
    origin: EvidenceOrigin,
    source_engines: tuple[str, ...] = (),
    authority: AuthorityRequirement = AuthorityRequirement.NOT_REQUIRED,
    min_independent_sources: int = 0,
    coverage_required: bool = True,
    freshness_required: bool = False,
    reconciliation_required: bool = False,
    conditional_required: bool = False,
    notes: str | None = None,
    source_adapter_families: tuple[str, ...] = (),
    source_metric_keys: tuple[str, ...] = (),
    lifecycle_required: bool = False,
) -> EvidenceRequirement:
    if not isinstance(level, EvidenceRequirementLevel):
        raise TypeError(
            "Evidence requirement level must be an EvidenceRequirementLevel; "
            f"received {type(level).__name__}."
        )
    if not isinstance(role, EvidenceRole):
        raise TypeError(
            "Evidence requirement role must be an EvidenceRole; "
            f"received {type(role).__name__}."
        )
    if not isinstance(origin, EvidenceOrigin):
        raise TypeError(
            "Evidence requirement origin must be an EvidenceOrigin; "
            f"received {type(origin).__name__}."
        )

    origin_token = str(getattr(origin, "value", origin) or "").strip().upper()
    level_token = str(getattr(level, "value", level) or "").strip().upper()
    if level_token == "REQUIRED" and origin_token == "ACQUISITION" and not lifecycle_required:
        # Keep the canonical concept available for mapping/role checks, but do
        # not turn a static acquisition class into a universal lifecycle blocker.
        # A claim-specific contract may opt in with lifecycle_required=True.
        lifecycle_enforcement = "ELIGIBILITY_ONLY"
    elif level_token == "REQUIRED":
        lifecycle_enforcement = "REQUIRED"
    else:
        lifecycle_enforcement = "NON_BLOCKING"
    return EvidenceRequirement(
        evidence_type=evidence_type,
        level=level,
        role=role,
        origin=origin,
        source_engines=source_engines,
        authority=authority,
        min_independent_sources=min_independent_sources,
        coverage_required=coverage_required,
        freshness_required=freshness_required,
        reconciliation_required=reconciliation_required,
        conditional_required=conditional_required,
        notes=notes,
        source_adapter_families=source_adapter_families,
        source_metric_keys=source_metric_keys,
        lifecycle_enforcement=lifecycle_enforcement,
    )


_ACQ = EvidenceOrigin.ACQUISITION
_REG = EvidenceOrigin.REGISTRY_DERIVED
_SYS = EvidenceOrigin.SUBSYSTEM_DERIVED
_XP = EvidenceOrigin.CROSS_PILLAR
_REQ = EvidenceRequirementLevel.REQUIRED
_SUP = EvidenceRequirementLevel.SUPPORTING
_OPT = EvidenceRequirementLevel.OPTIONAL
_PRIMARY = EvidenceRole.PRIMARY
_SUPPORT = EvidenceRole.SUPPORTING
_CORR = EvidenceRole.CORROBORATING


# ---------------------------------------------------------------------------
# Canonical evidence capability catalog
# ---------------------------------------------------------------------------
#
# This catalog answers:
#
#     "What can this evidence class establish or legitimately support?"
#
# It does NOT say whether the evidence is actually available for a claim.
# Availability is resolved later from the Evidence Registry + eligibility.
#
# It also does NOT calculate any metric.
# Domain engines such as TPS, execution analytics, risk analytics,
# reconciliation, etc. remain the owners of computation.
#
# ---------------------------------------------------------------------------
# Canonical cross-pillar claim-state capability catalog
# ---------------------------------------------------------------------------
#
# Trust Intelligence consumes lower-pillar claim states, not provider evidence
# objects. These capability descriptors therefore describe the semantic
# contribution of a versioned canonical claim projection without pretending
# that the projection is raw evidence or calculating any analytics.
#
CROSS_PILLAR_CLAIM_CAPABILITIES: dict[str, EvidenceCapability] = {
    f"{claim_type}_CLAIM": EvidenceCapability(
        evidence_type=f"{claim_type}_CLAIM",
        establishes=(f"canonical_{claim_type.lower()}_claim_state",),
        derived_outputs=(),
        processing_domain="CLAIM_STATE_PROJECTION",
        downstream_domains=("TRUST_INTELLIGENCE",),
        minimum_inputs=(f"{claim_type}_CLAIM",),
        notes=(
            "Canonical versioned lower-pillar claim state projected into Trust "
            "Intelligence. The projection preserves claim/version lineage and "
            "does not substitute for source evidence or TVS verification."
        ),
    )
    for claim_type in (
        "IDENTITY",
        "INFRASTRUCTURE",
        "FINANCIAL",
        "TRADING",
        "RISK",
        "GOVERNANCE",
        "DUE_DILIGENCE",
        "TRANSPARENCY",
        "INTEGRITY",
        "COMPLIANCE",
        "REPUTATION",
    )
}


EVIDENCE_CAPABILITIES: dict[str, EvidenceCapability] = {

    "TRADE": EvidenceCapability(
        evidence_type="TRADE",
        establishes=(
            "trade_identity",
            "trade_lifecycle",
            "trade_direction",
            "trade_timestamps",
            "entry_exit_state",
            "trade_volume",
            "trade_prices",
            "trade_strategy_attribution",
            "trade_pnl",
        ),
        derived_outputs=(
            "trade_count",
            "gross_profit",
            "gross_loss",
            "net_profit",
            "win_rate",
            "loss_rate",
            "average_win",
            "average_loss",
            "payoff_ratio",
            "profit_factor",
            "expectancy",
            "trade_duration",
            "trade_frequency",
            "drawdown",
            "recovery_factor",
            "strategy_performance",
        ),
        processing_domain="TRADING_PERFORMANCE",
        downstream_domains=(
            "TPS",
            "TVS",
            "RISK",
            "INVESTIGATION",
            "DUE_DILIGENCE",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=(
            "TRADE",
        ),
        notes=(
            "Canonical trade evidence is the primary lifecycle source for "
            "trade-level performance analytics."
        ),
    ),

    "ORDER": EvidenceCapability(
        evidence_type="ORDER",
        establishes=(
            "order_identity",
            "order_instruction",
            "order_side",
            "order_quantity",
            "order_type",
            "order_state",
            "order_timestamps",
            "order_fill_state",
        ),
        derived_outputs=(
            "order_count",
            "fill_rate",
            "unfilled_rate",
            "cancellation_rate",
            "rejection_rate",
            "order_to_trade_conversion",
            "order_lifecycle_duration",
            "partial_fill_rate",
        ),
        processing_domain="EXECUTION_ANALYTICS",
        downstream_domains=(
            "TRADING",
            "RISK",
            "GOVERNANCE",
            "INVESTIGATION",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=(
            "ORDER",
        ),
        notes=(
            "Order evidence represents intended trading instructions and "
            "must not be treated as completed trade evidence."
        ),
    ),

    "EXECUTION": EvidenceCapability(
        evidence_type="EXECUTION",
        establishes=(
            "fill_identity",
            "fill_quantity",
            "fill_price",
            "fill_timestamp",
            "fill_direction",
            "entry_exit_classification",
        ),
        derived_outputs=(
            "execution_count",
            "fill_quality",
            "execution_latency",
            "slippage",
            "execution_cost",
            "average_execution_price",
            "fill_distribution",
            "execution_consistency",
        ),
        processing_domain="EXECUTION_ANALYTICS",
        downstream_domains=(
            "TRADING",
            "RISK",
            "DUE_DILIGENCE",
            "INTEGRITY",
            "INVESTIGATION",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=(
            "EXECUTION",
        ),
        notes=(
            "Execution analytics require the provider to expose actual fill "
            "evidence and sufficient reference information."
        ),
    ),

    "POSITION": EvidenceCapability(
        evidence_type="POSITION",
        establishes=(
            "position_identity",
            "position_side",
            "position_quantity",
            "position_state",
            "position_open_price",
            "position_current_price",
            "position_timestamps",
            "position_exposure",
        ),
        derived_outputs=(
            "open_position_count",
            "gross_exposure",
            "net_exposure",
            "position_concentration",
            "holding_duration",
            "position_turnover",
            "exposure_utilization",
            "unrealized_pnl",
        ),
        processing_domain="RISK_EXPOSURE_ANALYTICS",
        downstream_domains=(
            "TRADING",
            "RISK",
            "CAPITAL",
            "INVESTIGATION",
            "DUE_DILIGENCE",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=(
            "POSITION",
        ),
        notes=(
            "Position evidence describes exposure state rather than a "
            "completed trade."
        ),
    ),

    "DEAL": EvidenceCapability(
        evidence_type="DEAL",
        establishes=(
            "native_transaction_identity",
            "deal_fill",
            "deal_quantity",
            "deal_price",
            "deal_timestamp",
            "deal_financial_effect",
        ),
        derived_outputs=(
            "realized_pnl_reconciliation",
            "commission_reconciliation",
            "fee_reconciliation",
            "swap_reconciliation",
            "deal_to_trade_reconciliation",
            "deal_to_execution_reconciliation",
        ),
        processing_domain="FINANCIAL_RECONCILIATION",
        downstream_domains=(
            "TRADING",
            "FINANCIAL",
            "INTEGRITY",
            "INVESTIGATION",
            "DUE_DILIGENCE",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=(
            "DEAL",
        ),
        notes=(
            "Native deal evidence is preserved as source evidence and is "
            "not reconstructed from other evidence classes."
        ),
    ),

    "ACCOUNT": EvidenceCapability(
        evidence_type="ACCOUNT",
        establishes=(
            "account_identity",
            "account_state",
            "account_currency",
            "account_environment",
            "account_permissions",
            "broker_server_context",
        ),
        derived_outputs=(
            "account_scope",
            "analytical_authority_context",
            "account_operating_state",
        ),
        processing_domain="ACCOUNT_CONTEXT",
        downstream_domains=(
            "IDENTITY",
            "INFRASTRUCTURE",
            "TRADING",
            "RISK",
            "COMPLIANCE",
            "DUE_DILIGENCE",
        ),
        minimum_inputs=(
            "ACCOUNT",
        ),
    ),

    "BALANCE": EvidenceCapability(
        evidence_type="BALANCE",
        establishes=(
            "ledger_balance",
            "cash_state",
            "capital_state",
            "balance_timestamp",
        ),
        derived_outputs=(
            "capital_trajectory",
            "cash_flow_state",
            "capital_return_basis",
            "starting_capital_anchor",
        ),
        processing_domain="CAPITAL_ANALYTICS",
        downstream_domains=(
            "FINANCIAL",
            "TRADING",
            "RISK",
            "DUE_DILIGENCE",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=(
            "BALANCE",
        ),
    ),

    "EQUITY": EvidenceCapability(
        evidence_type="EQUITY",
        establishes=(
            "equity_value",
            "equity_timestamp",
            "account_value_state",
            "floating_value_state",
        ),
        derived_outputs=(
            "equity_curve",
            "periodic_returns",
            "volatility",
            "sharpe",
            "sortino",
            "drawdown",
            "equity_growth",
            "return_stability",
        ),
        processing_domain="PERFORMANCE_RISK_ANALYTICS",
        downstream_domains=(
            "TRADING",
            "RISK",
            "FINANCIAL",
            "DUE_DILIGENCE",
            "INVESTIGATION",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=(
            "EQUITY",
        ),
        notes=(
            "Risk-adjusted metrics require a sufficiently ordered equity "
            "time series; a single equity observation is not enough."
        ),
    ),

    "MARGIN": EvidenceCapability(
        evidence_type="MARGIN",
        establishes=(
            "used_margin",
            "free_margin",
            "margin_level",
            "margin_state",
        ),
        derived_outputs=(
            "margin_utilization",
            "margin_headroom",
            "leverage_utilization",
            "margin_stress",
            "capital_efficiency",
        ),
        processing_domain="RISK_CAPITAL_ANALYTICS",
        downstream_domains=(
            "RISK",
            "TRADING",
            "FINANCIAL",
            "DUE_DILIGENCE",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=(
            "MARGIN",
        ),
    ),

    "SYMBOL": EvidenceCapability(
        evidence_type="SYMBOL",
        establishes=(
            "instrument_identity",
            "asset_class",
            "market",
            "exchange",
            "instrument_economics",
            "price_precision",
        ),
        derived_outputs=(
            "notional_value",
            "contract_value",
            "tick_economics",
            "point_economics",
            "instrument_normalization",
            "risk_unit_normalization",
        ),
        processing_domain="INSTRUMENT_ANALYTICS",
        downstream_domains=(
            "TRADING",
            "RISK",
            "FINANCIAL",
            "INVESTIGATION",
            "DUE_DILIGENCE",
        ),
        minimum_inputs=(
            "SYMBOL",
        ),
        notes=(
            "Instrument economics must be sourced authoritatively; TTL must "
            "not infer futures economics from price movement alone."
        ),
    ),

    "PRICE": EvidenceCapability(
        evidence_type="PRICE",
        establishes=(
            "point_in_time_price",
            "price_timestamp",
            "price_source",
        ),
        derived_outputs=(
            "mark_to_market",
            "price_validation",
            "execution_price_comparison",
            "valuation_reference",
        ),
        processing_domain="MARKET_VALUATION",
        downstream_domains=(
            "TRADING",
            "RISK",
            "INTEGRITY",
            "INVESTIGATION",
        ),
        minimum_inputs=(
            "PRICE",
        ),
    ),

    "QUOTE": EvidenceCapability(
        evidence_type="QUOTE",
        establishes=(
            "bid",
            "ask",
            "quote_timestamp",
            "quote_source",
        ),
        derived_outputs=(
            "spread",
            "spread_at_execution",
            "bid_ask_quality",
            "quote_freshness",
            "execution_price_context",
        ),
        processing_domain="MARKET_MICROSTRUCTURE",
        downstream_domains=(
            "TRADING",
            "EXECUTION_ANALYTICS",
            "RISK",
            "INVESTIGATION",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=(
            "QUOTE",
        ),
    ),

    "MARKET_DATA": EvidenceCapability(
        evidence_type="MARKET_DATA",
        establishes=(
            "market_observation",
            "market_timestamp",
            "market_interval",
            "market_volume",
        ),
        derived_outputs=(
            "market_volatility",
            "market_regime",
            "benchmark_context",
            "relative_performance",
            "market_timing_context",
            "execution_context",
        ),
        processing_domain="MARKET_CONTEXT_ANALYTICS",
        downstream_domains=(
            "TRADING",
            "RISK",
            "INVESTIGATION",
            "DUE_DILIGENCE",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=(
            "MARKET_DATA",
        ),
    ),

    "HISTORY": EvidenceCapability(
        evidence_type="HISTORY",
        establishes=(
            "collection_period",
            "coverage_interval",
            "record_counts",
            "historical_collection_state",
        ),
        derived_outputs=(
            "coverage_completeness",
            "missing_period_detection",
            "record_reconciliation",
            "historical_scope_validation",
        ),
        processing_domain="COVERAGE_INTEGRITY",
        downstream_domains=(
            "VERIFICATION",
            "INTEGRITY",
            "TRANSPARENCY",
            "DUE_DILIGENCE",
            "INVESTIGATION",
        ),
        minimum_inputs=(
            "HISTORY",
        ),
    ),

    "TERMINAL": EvidenceCapability(
        evidence_type="TERMINAL",
        establishes=(
            "terminal_identity",
            "terminal_environment",
            "terminal_operating_state",
        ),
        derived_outputs=(
            "desktop_environment_context",
            "terminal_operating_state",
        ),
        processing_domain="INFRASTRUCTURE_CONTEXT",
        downstream_domains=(
            "IDENTITY",
            "INFRASTRUCTURE",
            "TRADING",
            "VERIFICATION",
            "INTEGRITY",
            "DUE_DILIGENCE",
            "INVESTIGATION",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=("TERMINAL",),
        notes=(
            "Terminal evidence establishes the desktop trading environment "
            "without by itself establishing authenticated gateway connectivity."
        ),
    ),

    "SERVER": EvidenceCapability(
        evidence_type="SERVER",
        establishes=(
            "server_identity",
            "server_environment",
            "server_operating_context",
        ),
        derived_outputs=(
            "server_environment_context",
            "server_operating_state",
        ),
        processing_domain="INFRASTRUCTURE_CONTEXT",
        downstream_domains=(
            "INFRASTRUCTURE",
            "VERIFICATION",
            "INTEGRITY",
            "DUE_DILIGENCE",
            "INVESTIGATION",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=("SERVER",),
        notes=(
            "Server evidence establishes the backend/server environment "
            "context without by itself establishing an authenticated session."
        ),
    ),

    "GATEWAY": EvidenceCapability(
        evidence_type="GATEWAY",
        establishes=(
            "gateway_identity",
            "gateway_type",
            "gateway_environment",
            "gateway_version",
            "gateway_endpoint_context",
            "gateway_connectivity_context",
        ),
        derived_outputs=(
            "gateway_environment_context",
            "gateway_connectivity_state",
            "gateway_endpoint_context",
        ),
        processing_domain="INFRASTRUCTURE_CONTEXT",
        downstream_domains=(
            "IDENTITY",
            "INFRASTRUCTURE",
            "TRADING",
            "VERIFICATION",
            "INTEGRITY",
            "TRANSPARENCY",
            "DUE_DILIGENCE",
            "INVESTIGATION",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=("GATEWAY",),
        notes=(
            "Gateway evidence establishes gateway presence and operating "
            "context. It does not by itself establish authenticated session "
            "state or end-to-end channel connectivity."
        ),
    ),

    "SESSION": EvidenceCapability(
        evidence_type="SESSION",
        establishes=(
            "session_identity",
            "session_status",
            "session_environment",
            "session_activity_state",
            "session_authentication_state",
            "session_lifecycle",
        ),
        derived_outputs=(
            "session_operating_state",
            "authenticated_session_state",
            "session_lifecycle_state",
            "session_liveness_context",
        ),
        processing_domain="INFRASTRUCTURE_CONTEXT",
        downstream_domains=(
            "IDENTITY",
            "INFRASTRUCTURE",
            "TRADING",
            "VERIFICATION",
            "INTEGRITY",
            "TRANSPARENCY",
            "DUE_DILIGENCE",
            "INVESTIGATION",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=("SESSION",),
        notes=(
            "Session evidence establishes the gateway operating-session "
            "context and its authenticated/lifecycle state."
        ),
    ),

    "AUTHENTICATION": EvidenceCapability(
        evidence_type="AUTHENTICATION",
        establishes=(
            "authentication_identity",
            "authenticated_principal",
            "authentication_state",
            "authentication_method",
            "authentication_permissions",
            "authentication_account_context",
        ),
        derived_outputs=(
            "authentication_state",
            "authenticated_principal_context",
            "authorization_context",
        ),
        processing_domain="INFRASTRUCTURE_CONTEXT",
        downstream_domains=(
            "IDENTITY",
            "INFRASTRUCTURE",
            "COMPLIANCE",
            "VERIFICATION",
            "INTEGRITY",
            "TRANSPARENCY",
            "DUE_DILIGENCE",
            "INVESTIGATION",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=("AUTHENTICATION",),
        notes=(
            "Authentication evidence establishes provider-supplied "
            "authentication identity and state. Authorization conclusions "
            "remain limited to permissions explicitly present in the evidence."
        ),
    ),

    "CONNECTION": EvidenceCapability(
        evidence_type="CONNECTION",
        establishes=(
            "connection_identity",
            "connection_status",
            "connection_lifecycle",
            "connection_health_context",
            "connection_security_context",
        ),
        derived_outputs=(
            "connection_operating_state",
            "connection_lifecycle_state",
            "connection_latency_context",
            "connection_security_context",
        ),
        processing_domain="INFRASTRUCTURE_CONTEXT",
        downstream_domains=(
            "INFRASTRUCTURE",
            "TRADING",
            "VERIFICATION",
            "INTEGRITY",
            "TRANSPARENCY",
            "DUE_DILIGENCE",
            "INVESTIGATION",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=("CONNECTION",),
        notes=(
            "Connection evidence establishes the supplied channel state, "
            "lifecycle, heartbeat/latency context, and explicit security state."
        ),
    ),

    "PERFORMANCE_METRICS": EvidenceCapability(
        evidence_type="PERFORMANCE_METRICS",
        establishes=(
            "subsystem_computed_performance_state",
        ),
        derived_outputs=(),
        processing_domain="TPS",
        downstream_domains=(
            "TRADING",
            "RISK",
            "DUE_DILIGENCE",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=(
            "TPS",
        ),
        notes=(
            "Subsystem-derived performance state. This must never be "
            "represented as provider-source evidence."
        ),
    ),

    "EVIDENCE_RECORD": EvidenceCapability(
        evidence_type="EVIDENCE_RECORD",
        establishes=(
            "canonical_evidence_identity",
            "evidence_provenance",
            "evidence_scope",
            "evidence_registration_state",
            "evidence_reconciliation_context",
        ),
        derived_outputs=(
            "evidence_record_count",
            "evidence_coverage",
            "evidence_reconciliation_state",
            "evidence_availability",
            "disclosure_completeness",
            "traceability",
        ),
        processing_domain="EVIDENCE_REGISTRY_V2",
        downstream_domains=(
            "DUE_DILIGENCE",
            "TRANSPARENCY",
            "INTEGRITY",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=("EVIDENCE_REGISTRY_V2",),
        notes=(
            "A semantic projection of durable Evidence Registry records. "
            "Each projected object retains its originating canonical evidence "
            "identifier and registry provenance; no synthetic evidence object is created."
        ),
    ),

    "PROVENANCE": EvidenceCapability(
        evidence_type="PROVENANCE",
        establishes=(
            "evidence_provenance",
            "source_lineage",
            "registration_lineage",
        ),
        derived_outputs=(
            "provenance_coverage",
            "evidence_integrity_coverage",
        ),
        processing_domain="EVIDENCE_REGISTRY",
        downstream_domains=(
            "INTEGRITY",
            "TRANSPARENCY",
            "DUE_DILIGENCE",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=("EVIDENCE_REGISTRY_V2",),
        notes=(
            "Semantic projection of explicit provenance facts already present on "
            "durable Registry records; no provenance quality is inferred."
        ),
    ),

    "HASH": EvidenceCapability(
        evidence_type="HASH",
        establishes=(
            "evidence_hash",
            "content_integrity_identifier",
        ),
        derived_outputs=(
            "hash_coverage",
            "evidence_integrity_coverage",
        ),
        processing_domain="EVIDENCE_REGISTRY",
        downstream_domains=(
            "INTEGRITY",
            "DUE_DILIGENCE",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=("EVIDENCE_REGISTRY_V2",),
        notes=(
            "Semantic projection of explicit evidence hashes already stored by "
            "the durable Registry."
        ),
    ),

    "REGISTRY_SNAPSHOT": EvidenceCapability(
        evidence_type="REGISTRY_SNAPSHOT",
        establishes=(
            "registry_snapshot_identity",
            "registry_query_boundary",
            "claim_scoped_registry_context",
        ),
        derived_outputs=(
            "disclosure_completeness",
        ),
        processing_domain="EVIDENCE_REGISTRY_V2",
        downstream_domains=(
            "TRANSPARENCY",
            "INTEGRITY",
            "DUE_DILIGENCE",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=("EVIDENCE_REGISTRY_V2",),
        notes=(
            "A semantic projection of the canonical Registry context boundary. "
            "It represents the actual claim-scoped Registry snapshot identity "
            "returned by the read service and is not a provider observation."
        ),
    ),

    "AUDIT_EVENT": EvidenceCapability(
        evidence_type="AUDIT_EVENT",
        establishes=(
            "audit_history",
            "audit_lineage",
            "workflow_event_visibility",
        ),
        derived_outputs=(
            "audit_coverage",
        ),
        processing_domain="GOVERNANCE",
        downstream_domains=(
            "TRANSPARENCY",
            "DUE_DILIGENCE",
            "INTEGRITY",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=("GOVERNANCE",),
        notes=(
            "Claim-scoped audit history supplied by the canonical Governance "
            "producer; DAS does not infer source semantics from event presence."
        ),
    ),

    "VERIFICATION_ARTIFACT": EvidenceCapability(
        evidence_type="VERIFICATION_ARTIFACT",
        establishes=(
            "verification_artifact_identity",
            "verification_artifact_availability",
        ),
        derived_outputs=(),
        processing_domain="TVS",
        downstream_domains=(
            "TRANSPARENCY",
            "INTEGRITY",
            "DUE_DILIGENCE",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=("TVS",),
        notes=(
            "A read-only projection of an already-produced TVS verification "
            "artifact. It is not recomputed by DAS."
        ),
    ),

    "VERIFICATION_RESULT": EvidenceCapability(
        evidence_type="VERIFICATION_RESULT",
        establishes=(
            "claim_verification_state",
            "verification_certificate_identity",
            "verification_lifecycle_state",
        ),
        derived_outputs=(
            "verification_result_count",
            "verification_coverage",
            "verification_gap_count",
        ),
        processing_domain="TVS",
        downstream_domains=(
            "DUE_DILIGENCE",
            "TRANSPARENCY",
            "INTEGRITY",
            "TRUST_INTELLIGENCE",
        ),
        minimum_inputs=("TVS",),
        notes=(
            "A read-only projection of already-materialized TVS verification state "
            "for dependent claim versions. It is never treated as provider evidence."
        ),
    ),
}



def _install_v2_semantic_capabilities() -> None:
    for _etype in EVIDENCE_EXPLORER_TYPES:
        if _etype in EVIDENCE_CAPABILITIES:
            continue
        _spec = EVIDENCE_TYPE_SPECS.get(_etype, {})
        _downstream = []
        for _contract in CLAIM_ANALYTICAL_CONTRACTS.values():
            _uses = tuple(_contract.get("primary", ())) + tuple(_contract.get("supporting", ())) + tuple(_contract.get("corroborating", ()))
            if _etype in _uses:
                _downstream.extend(_contract.get("tps", ()))
                _downstream.extend(_contract.get("das", ()))
                _downstream.extend(_contract.get("tvs", ()))
        EVIDENCE_CAPABILITIES[_etype] = EvidenceCapability(
            evidence_type=_etype,
            establishes=tuple(_spec.get("fields", ()))[:12],
            derived_outputs=(),
            processing_domain="SEMANTIC_EVIDENCE_CONTEXT",
            downstream_domains=tuple(dict.fromkeys(_downstream)),
            minimum_inputs=(_etype,),
            notes="V2 shared evidence-contract surface; availability and sufficiency remain runtime states.",
        )

_install_v2_semantic_capabilities()


def _install_canonical_semantic_capabilities() -> None:
    """Expose every frozen semantic evidence class to Plane-B capability output."""
    _notes = {
        "HISTORY": "Coverage/context record; never substitutes for the underlying trading records.",
        "ACTIVITY": "Operational activity context; it is not equivalent to a governance audit event.",
        "TRADE_COST": "Provider-reported trading cost detail; it enriches execution/trade economics.",
        "BALANCE_ADJUSTMENT": "Provider-reported balance adjustment detail; it is not itself a cash ledger authority.",
        "PROVIDER_REPORT": "Provider/report surface; report-specific metrics remain source-reported and are not recomputed here.",
    }
    _semantic_groups = list(EVIDENCE_TYPE_SEMANTIC_MAP.values()) + list(
        INSTITUTIONAL_RECORD_TYPE_SEMANTIC_MAP.values()
    )
    for _semantic_types in _semantic_groups:
        for _semantic in _semantic_types:
            _key = str(_semantic).strip().upper()
            if not _key or _key in EVIDENCE_CAPABILITIES:
                continue
            EVIDENCE_CAPABILITIES[_key] = EvidenceCapability(
                evidence_type=_key,
                establishes=(),
                derived_outputs=(),
                processing_domain="SEMANTIC_EVIDENCE_CONTEXT",
                downstream_domains=(),
                minimum_inputs=(_key,),
                notes=_notes.get(
                    _key,
                    "Canonical semantic evidence class; availability and sufficiency remain runtime states.",
                ),
            )


_install_canonical_semantic_capabilities()

# Canonical three-engine × twelve-claim-type requirement matrix.
#
# A requirement may be supplied directly by Desktop/Gateway/Financial or may
# be derived by a canonical downstream subsystem. This distinction prevents
# UCS from pretending that, for example, a TVS result is provider evidence.
CLAIM_EVIDENCE_MATRIX = {
    ClaimType.IDENTITY: (
        # USER evidence is supporting corroboration when a provider exposes a
        # distinct operator/user record. Identity must remain computable from
        # required ACCOUNT + AUTHENTICATION evidence when USER is unavailable.
        _requirement(
            "user", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE",),
            authority=AuthorityRequirement.NOT_REQUIRED,
            min_independent_sources=0,
            coverage_required=False,
            notes=(
                "Supporting user/operator evidence. It may enrich or corroborate "
                "identity when explicitly supplied, but its absence must not "
                "block Identity when required account and authentication evidence "
                "is available."
            ),
        ),
        _requirement(
            "authentication", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
            lifecycle_required=True,
        ),
        _requirement(
            "account", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
                "PROVIDER_REPORTING_ENGINE",
            ),
            lifecycle_required=True,
        ),
        _requirement(
            "broker", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
                "FINANCIAL_ENGINE",
            ),
        ),
        _requirement(
            "custody_holding", level=_SUP, role=_CORR, origin=_ACQ,
            source_engines=("FINANCIAL_ENGINE",),
            authority=AuthorityRequirement.PREFERRED,
        ),
    ),

    ClaimType.INFRASTRUCTURE: (
        # Contextual desktop infrastructure evidence. These establish the
        # operating environment but do not, by themselves, establish that
        # the gateway operating session was authenticated and connected.
        _requirement(
            "terminal", level=_SUP, role=_PRIMARY, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE",),
            authority=AuthorityRequirement.NOT_REQUIRED,
            min_independent_sources=0,
            notes=(
                "Supporting desktop environment evidence. It contextualizes "
                "the operating environment but does not constitute institutional "
                "authority on its own."
            ),
        ),
        _requirement(
            "server", level=_SUP, role=_PRIMARY, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE",),
            authority=AuthorityRequirement.NOT_REQUIRED,
            min_independent_sources=0,
            notes=(
                "Supporting server/environment evidence. It is operational "
                "evidence and does not establish institutional authority."
            ),
        ),
        # Infrastructure is an operational claim. The lifecycle contract must
        # follow the evidence actually acquired by Desktop/Gateway engines.
        # Gateway/session/authentication/connection are therefore required
        # operational evidence classes, while institutional authority and
        # independent-source corroboration are not implicit obligations.
        _requirement(
            "gateway", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
            authority=AuthorityRequirement.NOT_REQUIRED,
            min_independent_sources=0,
            lifecycle_required=True,
        ),
        _requirement(
            "session", level=_REQ, role=_SUPPORT, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
            authority=AuthorityRequirement.NOT_REQUIRED,
            min_independent_sources=0,
            lifecycle_required=True,
        ),
        _requirement(
            "authentication", level=_REQ, role=_SUPPORT, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
            authority=AuthorityRequirement.NOT_REQUIRED,
            min_independent_sources=0,
            lifecycle_required=True,
        ),
        _requirement(
            "connection", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
            authority=AuthorityRequirement.NOT_REQUIRED,
            min_independent_sources=0,
            lifecycle_required=True,
        ),
        _requirement(
            "endpoint", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
            coverage_required=False,
            notes="Endpoint metadata maps the concrete Gateway connection surface; it does not replace connection/session evidence.",
        ),
    ),

    ClaimType.FINANCIAL: (
        _requirement(
            "cash_balance", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=("FINANCIAL_ENGINE",),
            freshness_required=True,
            reconciliation_required=True,
            lifecycle_required=True,
        ),
        _requirement(
            "cash_transfer", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("FINANCIAL_ENGINE",),
            freshness_required=True,
            reconciliation_required=True,
        ),
        # Direct directional funding evidence is a first-class Financial
        # requirement. These records are persisted by the Registry under their
        # native DEPOSIT / WITHDRAWAL evidence classes and may originate from
        # any of the canonical funding-producing engines. Keeping these as
        # supporting requirements makes their absence non-fatal while ensuring
        # eligible direct evidence is not rejected merely because it came from
        # Gateway or Provider Reporting rather than Financial Engine.
        _requirement(
            "deposit", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "GATEWAY_ENGINE",
                "FINANCIAL_ENGINE",
                "PROVIDER_REPORTING_ENGINE",
            ),
            freshness_required=True,
            reconciliation_required=True,
            coverage_required=False,
            notes="Direct DEPOSIT evidence is admitted under its native evidence class; amount-dependent analytics remain separately bounded by explicit numeric fields.",
        ),
        _requirement(
            "withdrawal", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "GATEWAY_ENGINE",
                "FINANCIAL_ENGINE",
                "PROVIDER_REPORTING_ENGINE",
            ),
            freshness_required=True,
            reconciliation_required=True,
            coverage_required=False,
            notes="Direct WITHDRAWAL evidence is admitted under its native evidence class; amount-dependent analytics remain separately bounded by explicit numeric fields.",
        ),
        _requirement(
            "balance", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
                "FINANCIAL_ENGINE",
            ),
            freshness_required=True,
        ),
        _requirement(
            "settlement_confirmation", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=("FINANCIAL_ENGINE",),
            freshness_required=True,
            reconciliation_required=True,
            lifecycle_required=True,
        ),
        _requirement(
            "custody_holding", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=("FINANCIAL_ENGINE",),
            freshness_required=True,
            lifecycle_required=True,
        ),
        _requirement(
            "funding_event", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("FINANCIAL_ENGINE",),
            freshness_required=True,
        ),
        _requirement(
            "corporate_action", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("FINANCIAL_ENGINE",),
            freshness_required=True,
            coverage_required=False,
        ),
        _requirement(
            "balance_adjustment", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
                "FINANCIAL_ENGINE",
            ),
            freshness_required=True,
            coverage_required=False,
        ),
        _requirement(
            "bank_statement", level=_SUP, role=_CORR, origin=_ACQ,
            source_engines=("FINANCIAL_ENGINE",),
            authority=AuthorityRequirement.PREFERRED,
            reconciliation_required=True,
        ),
        _requirement(
            "collateral", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("FINANCIAL_ENGINE",),
            freshness_required=True,
        ),
        _requirement(
            "payment", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("FINANCIAL_ENGINE",),
            freshness_required=True,
        ),
    ),

    ClaimType.TRADING: (
        _requirement(
            "order", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
            lifecycle_required=True,
        ),
        _requirement(
            "execution", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
            lifecycle_required=True,
        ),
        _requirement(
            "position", level=_REQ, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
            lifecycle_required=True,
        ),
        _requirement(
            "trade", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
            lifecycle_required=True,
        ),
        _requirement(
            "price", level=_SUP, role=_CORR, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE",),
            freshness_required=True,
            reconciliation_required=True,
        ),
        _requirement(
            "quote", level=_SUP, role=_CORR, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
            freshness_required=True,
        ),
        _requirement(
            "market_data", level=_SUP, role=_CORR, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
            freshness_required=True,
        ),
        _requirement(
            "symbol", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
            coverage_required=False,
        ),
        _requirement(
            "instrument", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
            coverage_required=False,
        ),
        _requirement(
            "history", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
            coverage_required=False,
            freshness_required=False,
            notes="History is a coverage/context record; it does not replace underlying trade/order/execution records.",
        ),
        _requirement(
            "trade_cost", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
            freshness_required=True,
            coverage_required=False,
        ),
        _requirement(
            "corporate_action", level=_OPT, role=_CORR, origin=_ACQ,
            source_engines=("FINANCIAL_ENGINE",),
            coverage_required=False,
            notes="Optional total-return/portfolio context; not a universal Trading prerequisite.",
        ),
        _requirement(
            "equity", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
            coverage_required=False,
        ),
        _requirement(
            "provider_report", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE", "FINANCIAL_ENGINE"),
            coverage_required=False,
            notes="Only claim-compatible report surfaces are eligible; source-reported metrics are not recomputed by the mapper.",
        ),
    ),

    ClaimType.RISK: (
        _requirement(
            "position", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
            lifecycle_required=True,
        ),
        _requirement(
            "margin", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
                "FINANCIAL_ENGINE",
            ),
            freshness_required=True,
            lifecycle_required=True,
        ),
        _requirement(
            "equity", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE",),
            freshness_required=True,
            lifecycle_required=True,
        ),
        _requirement(
            "balance", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
            freshness_required=True,
        ),
        _requirement(
            "buying_power", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE",),
            freshness_required=True,
        ),
        _requirement(
            "collateral", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("FINANCIAL_ENGINE",),
            freshness_required=True,
        ),
        _requirement(
            "symbol", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
            coverage_required=False,
        ),
        _requirement(
            "instrument", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
            coverage_required=False,
        ),
        _requirement(
            "price", level=_SUP, role=_CORR, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE",),
            coverage_required=False,
        ),
        _requirement(
            "quote", level=_SUP, role=_CORR, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
            coverage_required=False,
        ),
        _requirement(
            "market_data", level=_SUP, role=_CORR, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
            coverage_required=False,
        ),
        _requirement(
            "order", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
            coverage_required=False,
        ),
        _requirement(
            "trade", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
            coverage_required=False,
        ),
        _requirement(
            "balance_adjustment", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE", "FINANCIAL_ENGINE"),
            coverage_required=False,
        ),
    ),

    ClaimType.GOVERNANCE: (
        # ACCOUNT is supporting operating context for Governance. It is not a
        # governance proof by itself; its purpose is to materialize the
        # explicit account/environment/provider boundary used by Plan B.
        _requirement(
            "account", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
                "PROVIDER_REPORTING_ENGINE",
            ),
            notes=(
                "Supporting account operating context. Account evidence may be "
                "supplied by Desktop, Gateway, or Provider Reporting acquisition "
                "paths. It informs the Governance Plan-B operating environment "
                "projection but does not by itself establish governance "
                "effectiveness or verification."
            ),
        ),
        # Source-originated audit events are conditionally required only when
        # their Desktop/Gateway source semantics are explicitly verified.  The
        # conditional requirement is represented by a note and is excluded from
        # unconditional lifecycle sufficiency until activation is explicit.
        _requirement(
            "audit_event", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
            coverage_required=False,
            conditional_required=True,
            notes=(
                "Conditionally required only where a genuinely source-originated "
                "Desktop/Gateway audit event is present and its source semantics "
                "are explicitly verified. Application-generated audit events do not "
                "satisfy this source-originated requirement."
            ),
            lifecycle_required=True,
        ),
        _requirement(
            "authentication", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
        ),
        _requirement(
            "session", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
        ),
        _requirement(
            "connection", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
        ),
        _requirement(
            "endpoint", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
        ),
        _requirement(
            "gateway", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
        ),
        _requirement(
            "terminal", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE",),
        ),
        _requirement(
            "order", level=_SUP, role=_CORR, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
        ),
        _requirement(
            "execution", level=_SUP, role=_CORR, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
        ),
        _requirement(
            "trade", level=_SUP, role=_CORR, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
        ),
        _requirement(
            "position", level=_SUP, role=_CORR, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
        ),
        _requirement(
            "activity", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE", "FINANCIAL_ENGINE"),
            coverage_required=False,
            notes="Operational activity context. ACTIVITY must not be treated as an equivalent substitute for source-originated audit_event.",
        ),
        # Canonical registry-derived governance records remain available to the
        # claim context for governance process analysis.
        _requirement(
            "approval_record", level=_SUP, role=_SUPPORT, origin=_REG,
        ),
        _requirement(
            "policy_record", level=_SUP, role=_SUPPORT, origin=_REG,
        ),
        _requirement(
            "decision_record", level=_SUP, role=_SUPPORT, origin=_REG,
        ),
        _requirement(
            "workflow_record", level=_SUP, role=_SUPPORT, origin=_REG,
        ),
    ),

    ClaimType.DUE_DILIGENCE: (
        # DD consumes already-established lower-pillar claims as exact
        # cross-pillar dependencies. Their independent-source sufficiency is
        # established by the source claim, not re-required at DD level.
        _requirement(
            "identity_claim", level=_REQ, role=_PRIMARY, origin=_XP,
            min_independent_sources=0,
        ),
        _requirement(
            "financial_claim", level=_REQ, role=_PRIMARY, origin=_XP,
            min_independent_sources=0,
        ),
        _requirement(
            "trading_claim", level=_REQ, role=_PRIMARY, origin=_XP,
            min_independent_sources=0,
        ),
        _requirement(
            "risk_claim", level=_REQ, role=_PRIMARY, origin=_XP,
            min_independent_sources=0,
        ),
        _requirement(
            "governance_claim", level=_SUP, role=_SUPPORT, origin=_XP,
        ),
        # Registry evidence remains required, but DD no longer makes the
        # Registry's reconciliation verdict a lifecycle prerequisite.
        _requirement(
            "evidence_record", level=_REQ, role=_PRIMARY, origin=_REG,
            reconciliation_required=False,
        ),
        _requirement(
            "verification_result", level=_REQ, role=_PRIMARY, origin=_SYS,
            notes="TVS V2 result used as a downstream verification input.",
        ),
    ),

    ClaimType.TRANSPARENCY: (
        _requirement(
            "evidence_record", level=_REQ, role=_PRIMARY, origin=_REG,
            coverage_required=True,
        ),
        _requirement(
            "audit_event", level=_SUP, role=_SUPPORT, origin=_REG,
        ),
        _requirement(
            "registry_snapshot", level=_REQ, role=_PRIMARY, origin=_REG,
            coverage_required=True,
            reconciliation_required=True,
        ),
        _requirement(
            "verification_artifact", level=_SUP, role=_SUPPORT, origin=_SYS,
        ),
        _requirement(
            "history", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"),
            coverage_required=False,
            notes="Registry coverage context supporting transparency/readiness; it does not substitute for evidence_record.",
        ),
        _requirement(
            "activity", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE", "FINANCIAL_ENGINE"),
            coverage_required=False,
        ),
        _requirement(
            "provider_report", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE", "FINANCIAL_ENGINE"),
            coverage_required=False,
        ),
    ),

    ClaimType.INTEGRITY: (
        _requirement(
            "evidence_record", level=_REQ, role=_PRIMARY, origin=_REG,
            coverage_required=True,
            reconciliation_required=True,
        ),
        _requirement(
            "provenance", level=_REQ, role=_PRIMARY, origin=_REG,
            min_independent_sources=1,
        ),
        _requirement(
            "hash", level=_REQ, role=_PRIMARY, origin=_REG,
        ),
        _requirement(
            "integrity_scan", level=_REQ, role=_PRIMARY, origin=_SYS,
        ),
        _requirement(
            "evidence_graph", level=_SUP, role=_SUPPORT, origin=_SYS,
            reconciliation_required=True,
        ),
        _requirement(
            "activity", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE", "FINANCIAL_ENGINE"),
            coverage_required=False,
        ),
        _requirement(
            "provider_report", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE", "FINANCIAL_ENGINE"),
            coverage_required=False,
        ),
    ),

    ClaimType.COMPLIANCE: (
        # Lifecycle-required evidence is limited to canonical TTL acquisition
        # classes that are currently produced and persisted by the platform.
        # Regulatory-specific classes (KYC/AML/legal authorization/jurisdiction/
        # licensing/compliance records) remain future acquisition capabilities
        # until TTL has an explicit producer for each semantic class.
        _requirement(
            "user", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("DESKTOP_TRADING_ENGINE",),
            coverage_required=False,
            notes="Supporting operator/user identity context when explicitly exposed by the acquisition source.",
        ),
        _requirement(
            "account", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
                "PROVIDER_REPORTING_ENGINE",
            ),
            coverage_required=True,
            lifecycle_required=True,
        ),
        _requirement(
            "authentication", level=_REQ, role=_PRIMARY, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
            coverage_required=True,
            lifecycle_required=True,
        ),
        _requirement(
            "broker", level=_SUP, role=_CORR, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
            authority=AuthorityRequirement.PREFERRED,
        ),
        _requirement(
            "session", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
        ),
        _requirement(
            "connection", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
        ),
        _requirement(
            "endpoint", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
        ),
        _requirement(
            "gateway", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=("GATEWAY_ENGINE",),
        ),
        _requirement(
            "trade", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
        ),
        _requirement(
            "order", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
        ),
        _requirement(
            "position", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
        ),
        _requirement(
            "execution", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
        ),
        _requirement(
            "balance", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
                "FINANCIAL_ENGINE",
            ),
        ),
        _requirement(
            "equity", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
            ),
        ),
        _requirement(
            "margin", level=_SUP, role=_SUPPORT, origin=_ACQ,
            source_engines=(
                "DESKTOP_TRADING_ENGINE",
                "GATEWAY_ENGINE",
                "FINANCIAL_ENGINE",
            ),
        ),
    ),

    ClaimType.REPUTATION: (
        _requirement(
            "review", level=_REQ, role=_PRIMARY, origin=_REG,
            min_independent_sources=2,
        ),
        _requirement(
            "reference", level=_SUP, role=_CORR, origin=_REG,
            min_independent_sources=2,
        ),
        _requirement(
            "counterparty_record", level=_SUP, role=_SUPPORT, origin=_REG,
            min_independent_sources=2,
        ),
        _requirement(
            "external_validation", level=_SUP, role=_CORR, origin=_REG,
            min_independent_sources=2,
            freshness_required=True,
        ),
    ),

    ClaimType.TRUST_INTELLIGENCE: (
        _requirement(
            "identity_claim", level=_REQ, role=_PRIMARY, origin=_XP,
        ),
        _requirement(
            "infrastructure_claim", level=_REQ, role=_PRIMARY, origin=_XP,
        ),
        _requirement(
            "financial_claim", level=_REQ, role=_PRIMARY, origin=_XP,
        ),
        _requirement(
            "trading_claim", level=_REQ, role=_PRIMARY, origin=_XP,
        ),
        _requirement(
            "risk_claim", level=_REQ, role=_PRIMARY, origin=_XP,
        ),
        _requirement(
            "governance_claim", level=_REQ, role=_PRIMARY, origin=_XP,
        ),
        _requirement(
            "due_diligence_claim", level=_REQ, role=_PRIMARY, origin=_XP,
        ),
        _requirement(
            "transparency_claim", level=_REQ, role=_PRIMARY, origin=_XP,
        ),
        _requirement(
            "integrity_claim", level=_REQ, role=_PRIMARY, origin=_XP,
        ),
        _requirement(
            "compliance_claim", level=_REQ, role=_PRIMARY, origin=_XP,
        ),
        _requirement(
            "reputation_claim", level=_REQ, role=_PRIMARY, origin=_XP,
        ),
    ),
}


def _merge_v2_claim_analytical_contracts() -> None:
    derived = {str(value).upper() for value in DERIVED_EVIDENCE_TYPES}
    for _claim_name, _contract in CLAIM_ANALYTICAL_CONTRACTS.items():
        try:
            _claim_type = ClaimType[str(_claim_name).upper()]
        except KeyError:
            continue
        _existing = {
            str(req.evidence_type).strip().lower()
            for req in CLAIM_EVIDENCE_MATRIX.get(_claim_type, ())
        }
        _requirements = list(CLAIM_EVIDENCE_MATRIX.get(_claim_type, ()))
        for _role_name, _level, _role in (("primary", _REQ, _PRIMARY), ("supporting", _SUP, _SUPPORT), ("corroborating", _OPT, _CORR)):
            for _evidence_type in tuple(_contract.get(_role_name, ())):
                _etype = str(_evidence_type).strip().upper()
                if not _etype or _etype in derived or _etype.endswith("_CLAIM"):
                    continue
                _semantic_types = semantic_types_for_evidence_type(_etype)
                # Raw/provider aliases are never promoted to standalone claim
                # evidence requirements. For multi-semantic raw types such as
                # DEAL -> (execution, deal), discard the raw self-label and retain
                # the canonical claim semantic (execution). Multi-semantic
                # transfers such as DEPOSIT/WITHDRAWAL retain their distinct
                # semantic contributions because neither equals the raw label.
                if len(_semantic_types) > 1:
                    _semantic_types = tuple(
                        value
                        for value in _semantic_types
                        if str(value).strip().lower() != _etype.lower()
                    )
                _spec = EVIDENCE_TYPE_SPECS.get(_etype, {})
                for _semantic_type in _semantic_types:
                    _semantic_lower = _semantic_type.lower()
                    if not _semantic_lower or _semantic_lower in _existing:
                        continue
                    _requirements.append(_requirement(
                        _semantic_lower, level=_level, role=_role, origin=_ACQ,
                        source_engines=tuple(_spec.get("source_engines", ())),
                        authority=AuthorityRequirement.REQUIRED if _role is _PRIMARY else AuthorityRequirement.NOT_REQUIRED,
                        coverage_required=_role is not _CORR,
                        freshness_required=_etype in {"TRADE","ORDER","EXECUTION","POSITION","BALANCE","EQUITY","MARGIN","ACCOUNT","SESSION","CONNECTION"},
                        reconciliation_required=_role is _PRIMARY and _claim_type in {ClaimType.TRADING,ClaimType.RISK,ClaimType.FINANCIAL,ClaimType.DUE_DILIGENCE},
                        notes="V2 analytical contract semantic mapping; runtime availability, detail completeness and sufficiency are evaluated separately.",
                    ))
                    _existing.add(_semantic_lower)
        CLAIM_EVIDENCE_MATRIX[_claim_type] = tuple(_requirements)

_merge_v2_claim_analytical_contracts()


# Canonical UCS extension for institutional-source evidence. These are all
# SUPPORTING requirements: a source adapter can contribute evidence without
# silently replacing existing required evidence or changing TVS sufficiency.
# Trust Intelligence is intentionally excluded because it consumes canonical
# lower-pillar states rather than directly acquired raw source records.
_INSTITUTIONAL_CLAIM_SUPPORT: dict[ClaimType, dict[str, tuple[str, ...]]] = {
    ClaimType.IDENTITY: {
        "records": institutional_supporting_record_types(ClaimType.IDENTITY),
        "metrics": tuple(sorted(key for key, claims in SOURCE_METRIC_CLAIM_APPLICABILITY.items() if ClaimType.IDENTITY.value in claims)),
    },
    ClaimType.INFRASTRUCTURE: {
        "records": institutional_supporting_record_types(ClaimType.INFRASTRUCTURE),
        "metrics": tuple(sorted(key for key, claims in SOURCE_METRIC_CLAIM_APPLICABILITY.items() if ClaimType.INFRASTRUCTURE.value in claims)),
    },
    ClaimType.FINANCIAL: {
        "records": institutional_supporting_record_types(ClaimType.FINANCIAL),
        "metrics": tuple(sorted(key for key, claims in SOURCE_METRIC_CLAIM_APPLICABILITY.items() if ClaimType.FINANCIAL.value in claims)),
    },
    ClaimType.TRADING: {
        "records": institutional_supporting_record_types(ClaimType.TRADING),
        "metrics": tuple(sorted(key for key, claims in SOURCE_METRIC_CLAIM_APPLICABILITY.items() if ClaimType.TRADING.value in claims)),
    },
    ClaimType.RISK: {
        "records": institutional_supporting_record_types(ClaimType.RISK),
        "metrics": tuple(sorted(key for key, claims in SOURCE_METRIC_CLAIM_APPLICABILITY.items() if ClaimType.RISK.value in claims)),
    },
    ClaimType.GOVERNANCE: {
        "records": institutional_supporting_record_types(ClaimType.GOVERNANCE),
        "metrics": tuple(sorted(key for key, claims in SOURCE_METRIC_CLAIM_APPLICABILITY.items() if ClaimType.GOVERNANCE.value in claims)),
    },
    ClaimType.DUE_DILIGENCE: {
        "records": institutional_supporting_record_types(ClaimType.DUE_DILIGENCE),
        "metrics": tuple(sorted(key for key, claims in SOURCE_METRIC_CLAIM_APPLICABILITY.items() if ClaimType.DUE_DILIGENCE.value in claims)),
    },
    ClaimType.TRANSPARENCY: {
        "records": institutional_supporting_record_types(ClaimType.TRANSPARENCY),
        "metrics": tuple(sorted(key for key, claims in SOURCE_METRIC_CLAIM_APPLICABILITY.items() if ClaimType.TRANSPARENCY.value in claims)),
    },
    ClaimType.INTEGRITY: {
        "records": institutional_supporting_record_types(ClaimType.INTEGRITY),
        "metrics": tuple(sorted(key for key, claims in SOURCE_METRIC_CLAIM_APPLICABILITY.items() if ClaimType.INTEGRITY.value in claims)),
    },
    ClaimType.COMPLIANCE: {
        "records": institutional_supporting_record_types(ClaimType.COMPLIANCE),
        "metrics": tuple(sorted(key for key, claims in SOURCE_METRIC_CLAIM_APPLICABILITY.items() if ClaimType.COMPLIANCE.value in claims)),
    },
    ClaimType.REPUTATION: {
        "records": institutional_supporting_record_types(ClaimType.REPUTATION),
        "metrics": tuple(sorted(key for key, claims in SOURCE_METRIC_CLAIM_APPLICABILITY.items() if ClaimType.REPUTATION.value in claims)),
    },
}



def _append_institutional_source_supporting_requirements() -> None:
    for claim_type, support in _INSTITUTIONAL_CLAIM_SUPPORT.items():
        definition = PILLAR_DEFINITIONS.get(claim_type)
        if definition is not None:
            added_types = tuple(support["records"]) + (("source_metric",) if support["metrics"] else ())
            PILLAR_DEFINITIONS[claim_type] = replace(
                definition,
                default_evidence_types=tuple(dict.fromkeys((*definition.default_evidence_types, *added_types))),
            )
        requirements = list(CLAIM_EVIDENCE_MATRIX.get(claim_type, ()))
        existing = {
            (str(item.evidence_type).strip().lower(), tuple(item.source_adapter_families), tuple(item.source_metric_keys))
            for item in requirements
        }
        for semantic_type in support["records"]:
            key = (semantic_type, ("INSTITUTIONAL_SOURCE_ADAPTER",), ())
            if key in existing:
                continue
            requirements.append(_requirement(
                semantic_type,
                level=_SUP,
                role=_SUPPORT,
                origin=_ACQ,
                coverage_required=False,
                source_adapter_families=("INSTITUTIONAL_SOURCE_ADAPTER",),
                notes=(
                    "Institutional-source supporting evidence mapped through an explicitly allow-listed native-record semantic "
                    "from the provisional IEC crosswalk. Eligibility is claim-specific and does not establish "
                    "sufficiency or independent source authority."
                ),
            ))
            existing.add(key)
        metric_keys = tuple(dict.fromkeys(str(value).strip().lower() for value in support["metrics"] if str(value).strip()))
        if metric_keys:
            key = ("source_metric", ("INSTITUTIONAL_SOURCE_ADAPTER",), metric_keys)
            if key not in existing:
                requirements.append(_requirement(
                    "source_metric",
                    level=_SUP,
                    role=_SUPPORT,
                    origin=_ACQ,
                    coverage_required=False,
                    source_adapter_families=("INSTITUTIONAL_SOURCE_ADAPTER",),
                    source_metric_keys=metric_keys,
                    notes=(
                        "Source-produced metrics are eligible only for the explicitly allow-listed metric keys. "
                        "They remain producer-attributed observations and are not TTL-derived analytics or verification verdicts."
                    ),
                ))
        # A source-native risk snapshot and its source-computed 99% one-day VaR
        # must be acquired together when the institutional adapter is expected to
        # preserve typed input lineage inside one canonical registration batch.
        # This is a supporting-only composite requirement; it does not replace the
        # independent raw risk_snapshot or source_metric entries above.
        if claim_type == ClaimType.RISK:
            composite_key = (
                "risk_snapshot",
                ("INSTITUTIONAL_SOURCE_ADAPTER",),
                ("var_99_1d",),
            )
            if composite_key not in existing:
                requirements.append(_requirement(
                    "risk_snapshot",
                    level=_SUP,
                    role=_SUPPORT,
                    origin=_ACQ,
                    coverage_required=False,
                    source_adapter_families=("INSTITUTIONAL_SOURCE_ADAPTER",),
                    source_metric_keys=("var_99_1d",),
                    notes=(
                        "Composite institutional-source support: acquire the source-native RISK_SNAPSHOT and "
                        "producer-attributed var_99_1d in the same acquisition result so typed input lineage "
                        "can be resolved through the canonical Registry. Supporting-only; this is not a risk "
                        "verification verdict or a claim-sufficiency decision."
                    ),
                ))
        CLAIM_EVIDENCE_MATRIX[claim_type] = tuple(requirements)


_append_institutional_source_supporting_requirements()


def _apply_catalogued_metric_alternatives_to_required_profiles() -> None:
    """Seed exact catalog-approved alternatives into current default profiles.

    Empty fields in older persisted profiles inherit the same versioned policy
    transiently in the producer/gate; they are not silently rewritten here.
    The raw requirement remains REQUIRED and every source, scope, period,
    authority, reconciliation, freshness, independence and conflict control stays
    mandatory where the target requirement declares it.
    """
    for claim_type, requirements in tuple(CLAIM_EVIDENCE_MATRIX.items()):
        claim_name = claim_type.value if isinstance(claim_type, ClaimType) else str(claim_type)
        claim_metric_keys = tuple(sorted(
            key for key, claims in SOURCE_METRIC_CLAIM_APPLICABILITY.items()
            if claim_name in claims
        ))
        updated = []
        for requirement in requirements:
            level = str(getattr(getattr(requirement, "level", None), "value", getattr(requirement, "level", ""))).upper()
            if level != "REQUIRED":
                updated.append(requirement)
                continue
            alternative_mode = str(getattr(requirement, "source_metric_alternatives_mode", "GOVERNED_MAPPING") or "GOVERNED_MAPPING").strip().upper()
            if alternative_mode in {"STRICT_EXPLICIT", "REQUIRE_EXPLICIT_ALLOWLIST", "DISABLED", "DENY", "NONE", "NO_ALTERNATIVES", "METRIC_ALTERNATIVES_DISABLED"}:
                updated.append(requirement)
                continue
            target = str(getattr(requirement, "evidence_type", "") or "").strip().upper()
            approved_keys, rule, permission_source = resolve_requirement_metric_keys(
                claim_name, target, (requirement,), claim_metric_keys=claim_metric_keys,
            )
            if not isinstance(rule, Mapping) or not approved_keys:
                updated.append(requirement)
                continue
            # A non-empty profile allow-list narrows the shared catalog. Empty
            # fields in legacy persisted profiles inherit only the exact catalog
            # pair, avoiding a claim edit while preserving fail-closed semantics.
            notes = str(getattr(requirement, "notes", "") or "").strip()
            policy_note = (
                f"Catalogued source-metric alternative under {rule['catalog_version']} ({rule['rule_id']}); "
                f"permission source {permission_source}; the requirement remains REQUIRED and every source/period/freshness/authority/reconciliation/conflict control applies."
            )
            updated.append(replace(
                requirement,
                source_metric_keys=approved_keys,
                source_metric_alternatives_mode="CATALOG_DEFAULTS",
                notes=(f"{notes} {policy_note}".strip()),
            ))
        CLAIM_EVIDENCE_MATRIX[claim_type] = tuple(updated)


_apply_catalogued_metric_alternatives_to_required_profiles()


def _add_governed_iec_ingress_to_required_acquisition_profiles() -> None:
    """Let exact server-mapped IEC evidence enter required acquisition contracts.

    This adds an acquisition route, not a waiver: the resolver still requires an
    exact approved source-native mapping for the exact claim type and canonical
    requirement, and REQUIRED mappings must have the REQUIRED role. Source-metric
    cross-class alternatives remain governed by the separate exact catalog.
    Trust Intelligence remains dependent on canonical lower-pillar states.
    """
    iec_family = "INSTITUTIONAL_SOURCE_ADAPTER"
    for claim_type, requirements in tuple(CLAIM_EVIDENCE_MATRIX.items()):
        if claim_type == ClaimType.TRUST_INTELLIGENCE:
            continue
        updated = []
        for requirement in requirements:
            level = str(getattr(getattr(requirement, "level", None), "value", getattr(requirement, "level", ""))).upper()
            origin = str(getattr(getattr(requirement, "origin", None), "value", getattr(requirement, "origin", ""))).upper()
            if level != "REQUIRED" or origin != "ACQUISITION":
                updated.append(requirement)
                continue
            families = tuple(dict.fromkeys(
                str(value).strip().upper()
                for value in ((*tuple(getattr(requirement, "source_adapter_families", ()) or ()), iec_family))
                if str(value).strip()
            ))
            updated.append(replace(requirement, source_adapter_families=families))
        CLAIM_EVIDENCE_MATRIX[claim_type] = tuple(updated)


_add_governed_iec_ingress_to_required_acquisition_profiles()

# Replace the previous ad-hoc default evidence names with the canonical matrix.
# The pillar definitions remain the human-readable summary surface.

__all__ = [
    "AuthorityModel",
    "ScopeResolutionStatus",
    "ScopeInclusionMode",
    "ScopeBoundaryType",
    "ScopeBoundary",
    "AuthorityType",
    "AuthorityStatus",
    "AuthorityBasis",
    "CANONICAL_EVIDENCE_CONTRACT_VERSION",
    "normalize_lifecycle_requirement_profile",
    "is_lifecycle_required_requirement",
    "EVIDENCE_TYPE_SEMANTIC_MAP",
    "AuthorityRequirement",
    "CanonicalClaim",
    "UCSFinalGateResult",
    "ClaimE2EAcceptanceResult",
    "ClaimE2EAcceptanceCase",
    "LifecycleCompatibilityResult",
    "LifecycleCompatibilityProfile",
    "PersistenceOperationResult",
    "PersistenceLookup",
    "SnapshotSourceType",
    "SnapshotMetadata",
    "SnapshotAvailability",
    "CanonicalSnapshotBundle",
    "CanonicalIntegrationEnvelope",
    "ClaimStateAssemblyRequest",
    "VerificationStateSummary",
    "PerformanceStateSummary",
    "EvidenceStateSummary",
    "ObservedEvidenceScope",
    "ClaimFindingsState",
    "AnalyticsState",
    "GovernanceState",
    "RelationshipState",
    "PublicTrustState",
    "GovernanceHistoryState",
    "ClaimStateStatus",
    "ClaimStateSnapshot",
    "CanonicalStateSource",
    "CompositionValueSource",
    "CompositionField",
    "CompositionChapter",
    "ClaimOutputProfile",
    "ClaimComposition",
    "ClaimAuditEvent",
    "ClaimIdentity",
    "ClaimLifecycle",
    "ClaimLineage",
    "ClaimOperationResult",
    "ClaimScope",
    "ClaimSpecification",
    "ClaimType",
    "ClaimTypeProfile",
    "ClaimVisibility",
    "ConsumerProfile",
    "CLAIM_EVIDENCE_MATRIX",
    "DERIVED_EVIDENCE_TYPES",
    "ENGINE_EVIDENCE_TYPES",
    "EvidenceCapability",
    "EvidenceCapabilityState",
    "CROSS_PILLAR_CLAIM_CAPABILITIES",
    "EVIDENCE_CAPABILITIES",
    "EvidenceOrigin",
    "EvidenceRequirement",
    "coerce_evidence_requirement",
    "EvidenceRequirementLevel",
    "EvidenceRequirementProfile",
    "EvidenceRole",
    "VerificationMethod",
    "SufficiencyRule",
    "SufficiencyOutcome",
    "MaterialityLevel",
    "MaterialityContext",
    "FreshnessRevalidationPolicy",
    "EvidenceState",
    "LifecycleState",
    "PILLAR_DEFINITIONS",
    "PillarDefinition",
    "ReliabilityPolicy",
    "TrustLayer",
    "VerificationDepth",
    "VersionRelationship",
]
