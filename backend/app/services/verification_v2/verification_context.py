from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.services.evidence_contract_v2.registry import build_evidence_inventory, claim_analytical_contract
from app.services.source_native_contract_v2 import (
    DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG,
    MappingRule,
    SourceNativeMappingCatalog,
    build_source_metric_inventory,
    build_source_native_record_inventory,
)

from .verification_models import (
    EvidenceProfile,
    VerificationDataState,
    VerificationScope,
)


class VerificationContextError(ValueError):
    """Raised when the canonical TVS V2 context is structurally invalid."""


SEMANTIC_KEYS = {
    # Layer I
    "identity",
    "infrastructure",

    # Layer II
    "trading",
    "risk",
    "governance",

    # Financial is intentionally its own evidence family.
    "financial",

    # Supporting / analytical evidence
    "reviews",
    "disputes",
    "audit_events",
    "integrity_scans",
    "integrity_alerts",
}


class VerificationContext:
    """
    Canonical V2 input boundary to TVS.

    The context is claim-scoped. Evidence is already canonicalized upstream
    by Evidence Registry and constrained upstream by UCS.

    TVS consumes this context; it does not acquire provider evidence.
    """

    __slots__ = (
        "scope",
        "claim",
        "workspace",
        "evidence",
        "eligible_evidence_records",
        "source_metric_support_records",
        "evidence_profile",
        "evidence_assessment_context",
        "reconciliation_context",
        "coverage_context",
        "freshness_context",
        "authority_context",
        "independence_context",
        "dependency_context",
        "representation_context",
        "sufficiency_context",
        "tps_performance",
        "das_result",
        "normalized_calculation_context",
        "evidence_reasoning_context",
        "governance_context",
        "integrity_context",
        "review_context",
        "dispute_context",
        "transparency_context",
        "metadata",
    )

    def __init__(
        self,
        *,
        scope: VerificationScope,
        claim: Any = None,
        workspace: Any = None,
        evidence: Mapping[str, Sequence[Any]] | None = None,
        evidence_profile: EvidenceProfile | None = None,
        eligible_evidence_records: Sequence[Any] | None = None,
        source_metric_support_records: Sequence[Any] | None = None,
        reconciliation_context: Mapping[str, Any] | None = None,
        coverage_context: Mapping[str, Any] | None = None,
        freshness_context: Mapping[str, Any] | None = None,
        authority_context: Mapping[str, Any] | None = None,
        independence_context: Mapping[str, Any] | None = None,
        dependency_context: Mapping[str, Any] | None = None,
        representation_context: Mapping[str, Any] | None = None,
        sufficiency_context: Mapping[str, Any] | None = None,
        tps_performance: Any = None,
        das_result: Any = None,
        normalized_calculation_context: Any = None,
        evidence_reasoning_context: Any = None,
        governance_context: Mapping[str, Any] | None = None,
        integrity_context: Mapping[str, Any] | None = None,
        review_context: Mapping[str, Any] | None = None,
        dispute_context: Mapping[str, Any] | None = None,
        transparency_context: Mapping[str, Any] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        self.scope = scope
        self.claim = claim
        self.workspace = workspace

        self.evidence = {
            key: tuple(value or ())
            for key, value in (evidence or {}).items()
        }

        self.eligible_evidence_records = tuple(
            eligible_evidence_records or ()
        )
        # Kept separate from the canonical evidence universe: optional source
        # metrics may support a capped TVS bonus, but cannot satisfy required
        # evidence classes or alter ordinary evidence counts/traceability.
        self.source_metric_support_records = tuple(source_metric_support_records or ())

        if not self.eligible_evidence_records:
            flattened: list[Any] = []
            for collection in self.evidence.values():
                flattened.extend(collection)
            self.eligible_evidence_records = tuple(flattened)

        self.evidence_profile = (
            evidence_profile or EvidenceProfile()
        )

        self.evidence_assessment_context = dict(
            evidence_profile.metadata
        )

        self.reconciliation_context = dict(
            reconciliation_context or {}
        )
        self.coverage_context = dict(
            coverage_context or {}
        )
        self.freshness_context = dict(
            freshness_context or {}
        )
        self.authority_context = dict(
            authority_context or {}
        )
        self.independence_context = dict(
            independence_context or {}
        )
        self.dependency_context = dict(
            dependency_context or {}
        )
        self.sufficiency_context = dict(
            sufficiency_context or {}
        )

        self.tps_performance = tps_performance
        self.das_result = das_result
        self.normalized_calculation_context = normalized_calculation_context
        self.evidence_reasoning_context = evidence_reasoning_context

        self.governance_context = dict(
            governance_context or {}
        )
        self.integrity_context = dict(
            integrity_context or {}
        )
        self.review_context = dict(
            review_context or {}
        )
        self.dispute_context = dict(
            dispute_context or {}
        )
        # Transparency is a first-class, canonical V2 input. It is deliberately
        # separate from untrusted/general metadata so legacy flat boolean flags
        # cannot satisfy the production scoring contract.
        self.transparency_context = dict(
            transparency_context or {}
        )

        self.metadata = dict(metadata or {})

    @property
    def claim_schema_id(self) -> int:
        return self.scope.claim_schema_id

    @property
    def workspace_id(self) -> int:
        return self.scope.workspace_id

    def evidence_collection(
        self,
        key: str,
    ) -> tuple[Any, ...]:
        return tuple(self.evidence.get(key, ()))

    def all_evidence(self) -> tuple[Any, ...]:
        objects: list[Any] = []

        for collection in self.evidence.values():
            objects.extend(collection)

        return tuple(objects)


def build_verification_context(
    *,
    scope: VerificationScope,
    registry_context: Any,
    claim: Any = None,
    workspace: Any = None,
    tps_performance: Any = None,
    das_result: Any = None,
    normalized_calculation_context: Any = None,
    evidence_reasoning_context: Any = None,
    source_native_mapping_rules: Sequence[MappingRule] = (),
    source_native_mapping_catalog: SourceNativeMappingCatalog | None = None,
) -> VerificationContext:
    """
    Build a claim-scoped TVS context from canonical Registry output.

    Registry context may be a mapping or an object exposing equivalent
    attributes. No database or provider access occurs here.
    """

    envelope = _normalize_registry_context(registry_context)
    mapping_catalog = source_native_mapping_catalog or (
        SourceNativeMappingCatalog(rules=tuple(source_native_mapping_rules))
        if source_native_mapping_rules else DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG
    )
    source_native_mapping_rules = mapping_catalog.rules
    inventory = build_evidence_inventory(envelope)
    source_metrics = []
    source_records = []
    raw_evidence = envelope.get("evidence") or {}
    if isinstance(raw_evidence, Mapping):
        for key, collection in raw_evidence.items():
            token = str(getattr(key, "value", key)).strip().upper().replace("-", "_").replace(" ", "_")
            if isinstance(collection, (list, tuple)):
                values = list(collection)
            elif collection is None:
                values = []
            else:
                values = [collection]
            if token in {"SOURCE_METRIC", "SOURCE_METRICS"}:
                source_metrics.extend(values)
            elif token in {"INSTITUTIONAL_SOURCE_RECORD", "INSTITUTIONAL_SOURCE_RECORDS"}:
                source_records.extend(values)
    source_metric_inventory = build_source_metric_inventory(source_metrics, mapping_rules=source_native_mapping_rules)
    source_record_inventory = build_source_native_record_inventory(source_records, mapping_rules=source_native_mapping_rules)
    existing_profile = _coerce_profile(envelope.get("evidence_profile"))
    raw_claim_type = scope.metadata.get("claim_type") if isinstance(scope.metadata, Mapping) else None
    claim_contract = claim_analytical_contract(raw_claim_type)
    existing_profile = EvidenceProfile(
        state=existing_profile.state, total_objects=existing_profile.total_objects or inventory["evidence_object_count"],
        identity_objects=existing_profile.identity_objects, infrastructure_objects=existing_profile.infrastructure_objects,
        trading_objects=existing_profile.trading_objects, financial_objects=existing_profile.financial_objects,
        risk_objects=existing_profile.risk_objects, governance_objects=existing_profile.governance_objects,
        providers=existing_profile.providers or inventory["observed_providers"],
        evidence_types=existing_profile.evidence_types or inventory["observed_types"],
        evidence_type_counts=inventory["evidence_type_counts"], observed_field_counts=inventory["field_presence"],
        semantic_catalog_version=inventory["catalog_version"], coverage_state=existing_profile.coverage_state,
        freshness_state=existing_profile.freshness_state, reconciliation_state=existing_profile.reconciliation_state,
        limitations=existing_profile.limitations, registry_snapshot_id=existing_profile.registry_snapshot_id,
        metadata={
            **dict(existing_profile.metadata),
            "v2_evidence_inventory": inventory,
            "v2_claim_analytical_contract": claim_contract,
            "v2_source_metric_inventory": source_metric_inventory,
            "v2_source_native_record_inventory": source_record_inventory,
            "v2_source_metric_policy": "SOURCE_REPORT_IS_NOT_PROOF_OF_TRUTH; UNMAPPED_METRICS_DO_NOT_GAIN_REQUIREMENT_CREDIT",
            "v2_source_native_mapping_catalog": mapping_catalog.describe(),
        },
    )
    envelope["evidence_profile"] = existing_profile

    context = VerificationContext(
        scope=scope,
        claim=claim,
        workspace=workspace,
        evidence=envelope["evidence"],
        eligible_evidence_records=envelope.get(
            "eligible_evidence_records",
            (),
        ),
        source_metric_support_records=envelope.get(
            "source_metric_support_records",
            (),
        ),
        evidence_profile=_coerce_profile(
            envelope.get("evidence_profile")
        ),
        reconciliation_context=envelope.get(
            "reconciliation_context"
        ),
        coverage_context=envelope.get(
            "coverage_context"
        ),
        freshness_context=envelope.get(
            "freshness_context"
        ),
        authority_context=envelope.get(
            "authority_context"
        ),
        independence_context=envelope.get(
            "independence_context",
        ),
        dependency_context=envelope.get(
            "dependency_context"
        ),
        representation_context=envelope.get(
            "representation_context"
        ),
        sufficiency_context=envelope.get(
            "sufficiency_context"
        ),
        tps_performance=tps_performance,
        das_result=das_result,
        normalized_calculation_context=normalized_calculation_context,
        evidence_reasoning_context=evidence_reasoning_context,
        governance_context=envelope.get(
            "governance_context"
        ),
        integrity_context=envelope.get(
            "integrity_context"
        ),
        review_context=envelope.get(
            "review_context"
        ),
        dispute_context=envelope.get(
            "dispute_context"
        ),
        transparency_context=_build_transparency_context(
            scope=scope,
            claim=claim,
            evidence_profile=existing_profile,
            registry_context=envelope,
        ),
        metadata=envelope.get("metadata"),
    )

    validate_verification_context(context)
    return context


def _read_value(obj: Any, *names: str, default: Any = None) -> Any:
    """Read a value from a mapping or canonical object without coercing it."""
    for name in names:
        if isinstance(obj, Mapping):
            value = obj.get(name)
        else:
            value = getattr(obj, name, None)
        if value is not None:
            return value
    return default


def _token(value: Any) -> str | None:
    if value is None:
        return None
    raw = getattr(value, "value", value)
    text = str(raw).strip().upper()
    return text or None


def _has_content(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, Mapping):
        return bool(value)
    if isinstance(value, (tuple, list, set, frozenset)):
        return bool(value)
    return True


def _transparency_artifact(status: str, reason: str, **facts: Any) -> dict[str, Any]:
    return {"status": status, "reason": reason, **facts}


def _build_transparency_context(
    *,
    scope: VerificationScope,
    claim: Any,
    evidence_profile: EvidenceProfile,
    registry_context: Mapping[str, Any],
) -> dict[str, Any]:
    """Resolve V2 transparency artifacts from canonical claim and Registry state.

    This boundary intentionally ignores legacy ``metadata.transparency_context``
    booleans. It does not generate a TVS certificate, require a PDF, or acquire
    evidence; it describes artifacts already supplied by UCS/Evidence Registry.
    """
    specification = _read_value(claim, "specification")
    identity = _read_value(specification, "identity")
    lineage = _read_value(claim, "lineage")
    lifecycle = _read_value(claim, "lifecycle")
    lifecycle_state = _token(_read_value(lifecycle, "lifecycle"))
    visibility = _token(_read_value(lifecycle, "visibility"))
    claim_type = _token(_read_value(specification, "claim_type"))

    version_number = _read_value(identity, "version_number")
    if version_number is None:
        version_number = _read_value(lineage, "version_number")
    try:
        version_number = int(version_number) if version_number is not None else None
    except (TypeError, ValueError):
        version_number = None

    claim_hash = _read_value(lineage, "claim_hash")
    claim_hash_text = str(claim_hash).strip() if claim_hash is not None else ""
    claim_hash_format_valid = (
        len(claim_hash_text) == 64
        and all(character in "0123456789abcdefABCDEF" for character in claim_hash_text)
    )
    identity_claim_id = _read_value(identity, "claim_id")
    identity_workspace_id = _read_value(identity, "workspace_id")
    lineage_version_number = _read_value(lineage, "version_number")
    identity_binding_valid = (
        (identity_claim_id is None or str(identity_claim_id) == str(scope.claim_schema_id))
        and (identity_workspace_id is None or str(identity_workspace_id) == str(scope.workspace_id))
        and (lineage_version_number is None or version_number is None or str(lineage_version_number) == str(version_number))
    )

    # 1. Public disclosure is derived from the canonical lifecycle policy.
    if lifecycle_state == "LOCKED" and visibility == "PUBLIC":
        public_artifact = _transparency_artifact(
            "PRESENT", "The canonical claim lifecycle is LOCKED and visibility is PUBLIC.",
            lifecycle=lifecycle_state, visibility=visibility,
        )
    elif lifecycle_state == "LOCKED" and visibility != "PUBLIC":
        public_artifact = _transparency_artifact(
            "INVALID", "A LOCKED claim must have PUBLIC visibility under the V2 lifecycle policy.",
            lifecycle=lifecycle_state, visibility=visibility,
        )
    else:
        public_artifact = _transparency_artifact(
            "MISSING", "The claim has not reached the LOCKED/PUBLIC disclosure state.",
            lifecycle=lifecycle_state, visibility=visibility,
        )

    # 2. Claim verification provenance is distinct from the TVS certificate.
    verified_at = _read_value(claim, "verified_at")
    verified_by = _read_value(claim, "verified_by")
    if lifecycle_state in {"VERIFIED", "PUBLISHED", "LOCKED"} and _has_content(verified_at) and _has_content(verified_by):
        verification_artifact = _transparency_artifact(
            "PRESENT", "The canonical claim verification timestamp and actor are available.",
            verified_at=str(verified_at), verified_by=str(verified_by),
        )
    elif _has_content(verified_at) or _has_content(verified_by):
        verification_artifact = _transparency_artifact(
            "INVALID", "Verification provenance is incomplete or inconsistent with the lifecycle state.",
            verified_at=str(verified_at) if verified_at is not None else None,
            verified_by=str(verified_by) if verified_by is not None else None,
        )
    else:
        verification_artifact = _transparency_artifact(
            "MISSING", "No canonical claim verification event is available."
        )

    # 3. V2 lineage is nested under CanonicalClaim.lineage. This validates the
    # SHA-256 representation only; TVS does not claim to recompute the digest.
    if version_number is not None and version_number > 0 and claim_hash_format_valid and identity_binding_valid:
        lineage_artifact = _transparency_artifact(
            "PRESENT", "Canonical claim lineage is bound to this claim/workspace/version and exposes a SHA-256-formatted claim digest.",
            claim_id=scope.claim_schema_id,
            workspace_id=scope.workspace_id,
            version_number=version_number,
            root_claim_id=_read_value(lineage, "root_claim_id"),
            parent_claim_id=_read_value(lineage, "parent_claim_id"),
            claim_hash=claim_hash_text,
            hash_validation="FORMAT_ONLY_CANONICAL_DIGEST_RECOMPUTATION_OWNED_BY_UCS",
        )
    elif _has_content(claim_hash):
        lineage_artifact = _transparency_artifact(
            "INVALID", "The stored claim hash, lineage version or canonical claim/workspace binding fails the V2 transparency contract.",
            claim_id=scope.claim_schema_id, workspace_id=scope.workspace_id,
            version_number=version_number, lineage_version_number=lineage_version_number,
            identity_claim_id=identity_claim_id, identity_workspace_id=identity_workspace_id,
            claim_hash=claim_hash_text,
        )
    else:
        lineage_artifact = _transparency_artifact(
            "MISSING", "Canonical claim lineage hash is unavailable.", version_number=version_number,
        )

    metadata = registry_context.get("metadata")
    metadata = metadata if isinstance(metadata, Mapping) else {}
    registry_snapshot_id = (
        evidence_profile.registry_snapshot_id
        or registry_context.get("source_snapshot_id")
        or registry_context.get("registry_snapshot_id")
        or metadata.get("transparency_registry_snapshot_id")
    )
    registry_snapshot_id = str(registry_snapshot_id).strip() if registry_snapshot_id is not None else ""

    # Trust Intelligence is not a provider/Registry-evidence claim. Its source
    # manifest is the exact cross-pillar dependency snapshot set assembled by
    # Claim Operations, not an invented Evidence Registry snapshot identifier.
    cross_pillar_states = metadata.get("cross_pillar_dependency_states")
    cross_pillar_states = cross_pillar_states if isinstance(cross_pillar_states, Mapping) else {}
    cross_pillar_summary = metadata.get("cross_pillar_dependency_summary")
    cross_pillar_summary = cross_pillar_summary if isinstance(cross_pillar_summary, Mapping) else {}
    cross_pillar_snapshot_ids = tuple(
        str(_read_value(state, "snapshot_id")).strip()
        for state in cross_pillar_states.values()
        if isinstance(state, Mapping)
        and _has_content(_read_value(state, "snapshot_id"))
    )
    cross_pillar_snapshot_ids = tuple(dict.fromkeys(cross_pillar_snapshot_ids))

    # 4. Snapshot identity is a source-neutral manifest. Registry-backed claim
    # types use the Registry snapshot; cross-pillar synthesis uses the canonical
    # lower-pillar snapshot set.
    if claim_type == "TRUST_INTELLIGENCE":
        if cross_pillar_snapshot_ids:
            snapshot_artifact = _transparency_artifact(
                "PRESENT", "Canonical lower-pillar snapshot references are enumerated for this Trust Intelligence claim.",
                snapshot_ids=cross_pillar_snapshot_ids,
                snapshot_count=len(cross_pillar_snapshot_ids),
                dependency_count=int(cross_pillar_summary.get("selected_count", len(cross_pillar_states)) or 0),
                current_count=int(cross_pillar_summary.get("current_count", 0) or 0),
                stale_count=int(cross_pillar_summary.get("stale_count", 0) or 0),
                missing_count=int(cross_pillar_summary.get("missing_count", 0) or 0),
                source="CANONICAL_UCS_CROSS_PILLAR_PROJECTIONS",
                claim_id=scope.claim_schema_id,
                workspace_id=scope.workspace_id,
                version_number=version_number,
            )
        elif metadata.get("cross_pillar_dependency_summary") is not None:
            snapshot_artifact = _transparency_artifact(
                "MISSING", "Cross-pillar dependencies were enumerated but no materialized lower-pillar snapshot references were available.",
                dependency_count=int(cross_pillar_summary.get("selected_count", 0) or 0),
                source="CANONICAL_UCS_CROSS_PILLAR_PROJECTIONS",
            )
        else:
            snapshot_artifact = _transparency_artifact(
                "UNKNOWN", "The Trust Intelligence cross-pillar snapshot manifest was not supplied."
            )
    elif registry_snapshot_id and claim is not None:
        snapshot_artifact = _transparency_artifact(
            "PRESENT", "A canonical source snapshot identifier is available for this claim-scoped TVS request.",
            snapshot_id=registry_snapshot_id,
            claim_id=scope.claim_schema_id,
            workspace_id=scope.workspace_id,
            version_number=version_number,
            source="EVIDENCE_REGISTRY_V2",
        )
    elif registry_snapshot_id:
        snapshot_artifact = _transparency_artifact(
            "UNKNOWN", "A Registry snapshot identifier is available, but no canonical claim object was supplied to establish claim/version binding.",
            snapshot_id=registry_snapshot_id,
            source="EVIDENCE_REGISTRY_V2",
        )
    else:
        snapshot_artifact = _transparency_artifact(
            "MISSING", "No canonical Evidence Registry snapshot identifier is available."
        )

    # 5. A populated manifest requires canonical evidence/dependency objects.
    try:
        evidence_count = int(evidence_profile.total_objects or 0)
    except (TypeError, ValueError):
        evidence_count = 0
    if claim_type == "TRUST_INTELLIGENCE":
        cross_pillar_input_count = int(
            metadata.get("cross_pillar_claim_count", 0) or
            len(metadata.get("cross_pillar_claim_inputs") or ())
        )
        if cross_pillar_input_count > 0:
            evidence_manifest = _transparency_artifact(
                "PRESENT", "The canonical Trust Intelligence dependency manifest contains lower-pillar claim/version inputs.",
                evidence_count=cross_pillar_input_count,
                evidence_types=tuple(sorted(str(key) for key in cross_pillar_states)),
                source="CANONICAL_UCS_CROSS_PILLAR_CLAIMS",
                snapshot_ids=cross_pillar_snapshot_ids,
            )
        elif metadata.get("cross_pillar_claim_inputs") is not None:
            evidence_manifest = _transparency_artifact(
                "MISSING", "Cross-pillar inputs were enumerated but no lower-pillar claim/version inputs were selected.",
                evidence_count=0, source="CANONICAL_UCS_CROSS_PILLAR_CLAIMS",
            )
        else:
            evidence_manifest = _transparency_artifact(
                "UNKNOWN", "The Trust Intelligence dependency manifest was not supplied."
            )
    elif registry_snapshot_id and evidence_count > 0 and claim is not None:
        evidence_manifest = _transparency_artifact(
            "PRESENT", "The claim-scoped evidence inventory contains canonical evidence objects.",
            evidence_count=evidence_count,
            snapshot_id=registry_snapshot_id,
            evidence_types=tuple(evidence_profile.evidence_types or ()),
            providers=tuple(evidence_profile.providers or ()),
        )
    elif registry_snapshot_id and evidence_count > 0:
        evidence_manifest = _transparency_artifact(
            "UNKNOWN", "Registry evidence objects are available, but no canonical claim object was supplied to establish claim/version attribution.",
            evidence_count=evidence_count, snapshot_id=registry_snapshot_id,
        )
    else:
        evidence_manifest = _transparency_artifact(
            "MISSING", "A populated claim-scoped evidence manifest is not available.",
            evidence_count=evidence_count, snapshot_id=registry_snapshot_id or None,
        )

    # 6. Scope disclosure is the actual ClaimSpecification.scope object; no
    # synthetic legacy scope_hash is generated.
    claim_scope = _read_value(specification, "scope")
    scope_fields = (
        "period_start", "period_end", "entity_ids", "account_ids", "member_ids",
        "asset_classes", "symbols", "strategies", "currencies", "jurisdictions",
        "aggregation_level", "source_ids", "boundaries", "scope_notes",
    )
    populated_scope_fields = tuple(
        name for name in scope_fields if _has_content(_read_value(claim_scope, name))
    )
    scope_resolution = _token(_read_value(claim_scope, "resolution_status"))
    if claim_scope is not None and (
        populated_scope_fields or scope_resolution in {"DEFINED", "PARTIAL", "CONFLICTED", "UNSATISFIABLE"}
    ):
        scope_artifact = _transparency_artifact(
            "PRESENT", "The canonical claim scope is explicitly represented.",
            resolution_status=scope_resolution, populated_fields=populated_scope_fields,
        )
    else:
        scope_artifact = _transparency_artifact(
            "MISSING", "The canonical claim does not expose a materially defined scope manifest.",
            resolution_status=scope_resolution, populated_fields=populated_scope_fields,
        )

    # 7. Lifecycle history requires persisted, enumerated audit events; current
    # lifecycle timestamps alone are not treated as an audit trail.
    def _count(*keys: str) -> int:
        for key in keys:
            raw = metadata.get(key)
            if raw is None:
                continue
            try:
                return max(0, int(raw))
            except (TypeError, ValueError):
                return 0
        return 0

    canonical_enumerated = metadata.get("canonical_audit_events_enumerated") is True
    governance_enumerated = metadata.get("governance_audit_events_enumerated") is True
    canonical_count = _count("canonical_audit_event_count")
    governance_count = _count("governance_audit_event_count")
    governance_history = _read_value(registry_context.get("governance_context"), "governance_history", default={})
    if not isinstance(governance_history, Mapping):
        governance_history = {}
    governance_timeline_count = len(governance_history.get("audit_timeline") or ())
    audit_event_count = max(canonical_count + governance_count, governance_timeline_count)
    if claim is not None and audit_event_count > 0 and (canonical_enumerated or governance_enumerated or governance_timeline_count > 0):
        lifecycle_audit_artifact = _transparency_artifact(
            "PRESENT", "At least one persisted claim-version audit event is available from a canonical audit or governance stream.",
            canonical_event_count=canonical_count,
            governance_event_count=max(governance_count, governance_timeline_count),
            audit_service_source=metadata.get("audit_service_source"),
            claim_id=scope.claim_schema_id,
            workspace_id=scope.workspace_id,
            version_number=version_number,
        )
    elif claim is None and audit_event_count > 0 and (canonical_enumerated or governance_enumerated or governance_timeline_count > 0):
        lifecycle_audit_artifact = _transparency_artifact(
            "UNKNOWN", "Audit events were enumerated, but no canonical claim object was supplied to establish claim/version attribution.",
            canonical_event_count=canonical_count,
            governance_event_count=max(governance_count, governance_timeline_count),
        )
    elif canonical_enumerated or governance_enumerated:
        lifecycle_audit_artifact = _transparency_artifact(
            "MISSING", "The claim-version audit streams were enumerated but contain no events.",
            canonical_event_count=canonical_count, governance_event_count=governance_count,
        )
    else:
        lifecycle_audit_artifact = _transparency_artifact(
            "UNKNOWN", "Claim-version audit history was not confirmed at the TVS boundary."
        )

    # 8. A completed Integrity Monitor observation is a disclosure artifact,
    # not a prerequisite generated by the current TVS certificate.
    integrity_scan = registry_context.get("transparency_integrity_scan")
    if integrity_scan is None:
        integrity_context = registry_context.get("integrity_context")
        integrity_scan = _read_value(integrity_context, "scan", "integrity_scan")
    scan_id = _read_value(integrity_scan, "scan_id")
    scan_source = _read_value(integrity_scan, "source_engine")
    scan_claim_id = _read_value(integrity_scan, "claim_id")
    scan_workspace_id = _read_value(integrity_scan, "workspace_id")
    scan_version = _read_value(integrity_scan, "version_number")
    scan_completed_at = _read_value(integrity_scan, "completed_at")
    scan_identity_matches = (
        str(scan_claim_id) == str(scope.claim_schema_id)
        and str(scan_workspace_id) == str(scope.workspace_id)
        and (version_number is None or str(scan_version) == str(version_number))
    )
    scan_status = _token(_read_value(integrity_scan, "status"))
    try:
        scanned_record_count = int(_read_value(integrity_scan, "scanned_record_count", default=0) or 0)
    except (TypeError, ValueError):
        scanned_record_count = 0
    if (
        claim is not None
        and _has_content(scan_id)
        and scan_source == "INTEGRITY_MONITOR_V2"
        and _has_content(scan_completed_at)
        and scan_identity_matches
        and scan_status in {"VALID", "WARNING", "COMPROMISED"}
        and scanned_record_count > 0
    ):
        integrity_artifact = _transparency_artifact(
            "PRESENT", "A completed Integrity Monitor V2 observation is bound to this claim version and covers at least one source record.",
            scan_id=str(scan_id),
            scan_status=scan_status,
            scanned_record_count=scanned_record_count,
            registry_snapshot_id=_read_value(integrity_scan, "registry_snapshot_id"),
            claim_id=scope.claim_schema_id,
            workspace_id=scope.workspace_id,
            version_number=version_number,
            completed_at=str(scan_completed_at),
        )
    elif claim is None and integrity_scan is not None:
        integrity_artifact = _transparency_artifact(
            "UNKNOWN", "An Integrity Monitor observation exists, but no canonical claim object was supplied to establish claim/version binding.",
            scan_id=str(scan_id) if scan_id is not None else None,
            scan_source=scan_source,
            scan_claim_id=scan_claim_id,
            scan_workspace_id=scan_workspace_id,
            scan_version=scan_version,
        )
    elif (
        _has_content(scan_id)
        and scan_source == "INTEGRITY_MONITOR_V2"
        and _has_content(scan_completed_at)
        and scan_identity_matches
        and scan_status == "UNKNOWN"
        and scanned_record_count == 0
    ):
        integrity_artifact = _transparency_artifact(
            "UNKNOWN", "The Integrity Monitor completed but had no source records to assess; no integrity assessment point is awarded.",
            scan_id=str(scan_id), scan_status=scan_status, scanned_record_count=0,
        )
    elif integrity_scan is not None:
        integrity_artifact = _transparency_artifact(
            "INVALID", "An integrity observation exists but its producer, completion state or claim/version binding is invalid.",
            scan_id=str(scan_id) if scan_id is not None else None,
            scan_source=scan_source, scan_claim_id=scan_claim_id,
            scan_workspace_id=scan_workspace_id, scan_version=scan_version,
        )
    else:
        integrity_artifact = _transparency_artifact(
            "UNKNOWN", "No Integrity Monitor V2 observation was supplied to the transparency assessment."
        )

    return {
        "schema_version": "2.0",
        "claim_binding": {
            "claim_id": scope.claim_schema_id,
            "workspace_id": scope.workspace_id,
            "claim_type": claim_type,
            "version_number": version_number,
        },
        "artifacts": {
            "public_disclosure": public_artifact,
            "verification_attestation": verification_artifact,
            "claim_lineage": lineage_artifact,
            "source_snapshot_manifest": snapshot_artifact,
            "evidence_manifest": evidence_manifest,
            "scope_manifest": scope_artifact,
            "lifecycle_audit_trail": lifecycle_audit_artifact,
            "integrity_assessment": integrity_artifact,
        },
        "source": (
            "CANONICAL_UCS_V2_CROSS_PILLAR_PROJECTIONS"
            if claim_type == "TRUST_INTELLIGENCE"
            else "CANONICAL_UCS_V2_AND_EVIDENCE_REGISTRY_V2"
        ),
        "legacy_metadata_flags_used": False,
    }

def validate_verification_context(
    context: VerificationContext,
) -> None:
    if context is None:
        raise VerificationContextError(
            "VerificationContext cannot be None."
        )

    if context.scope.claim_schema_id <= 0:
        raise VerificationContextError(
            "VerificationScope.claim_schema_id must be positive."
        )

    if context.scope.workspace_id <= 0:
        raise VerificationContextError(
            "VerificationScope.workspace_id must be positive."
        )

    if (
        context.scope.period_start is not None
        and context.scope.period_end is not None
        and context.scope.period_start > context.scope.period_end
    ):
        raise VerificationContextError(
            "VerificationScope.period_start cannot be after period_end."
        )

    for key, collection in context.evidence.items():
        if collection is None:
            raise VerificationContextError(
                f"Evidence collection '{key}' cannot be None."
            )


def _normalize_registry_context(
    registry_context: Any,
) -> dict[str, Any]:
    if registry_context is None:
        raise VerificationContextError(
            "Evidence Registry context cannot be None."
        )

    if isinstance(registry_context, Mapping):
        envelope = dict(registry_context)
    else:
        envelope = {
            "evidence": getattr(
                registry_context,
                "evidence",
                {},
            ),
            "eligible_evidence_records": getattr(
                registry_context,
                "eligible_evidence_records",
                (),
            ),
            "source_metric_support_records": getattr(
                registry_context,
                "source_metric_support_records",
                (),
            ),
            "evidence_profile": getattr(
                registry_context,
                "evidence_profile",
                None,
            ),
            "reconciliation_context": getattr(
                registry_context,
                "reconciliation_context",
                getattr(
                    registry_context,
                    "reconciliation",
                    {},
                ),
            ),
            "coverage_context": getattr(
                registry_context,
                "coverage_context",
                getattr(
                    registry_context,
                    "coverage",
                    {},
                ),
            ),
            "freshness_context": getattr(
                registry_context,
                "freshness_context",
                getattr(
                    registry_context,
                    "freshness",
                    {},
                ),
            ),
            "authority_context": getattr(
                registry_context,
                "authority_context",
                getattr(
                    registry_context,
                    "authority",
                    {},
                ),
            ),
            "independence_context": getattr(
                registry_context,
                "independence_context",
                getattr(
                    registry_context,
                    "independence",
                    {},
                ),
            ),
            "dependency_context": getattr(
                registry_context,
                "dependency_context",
                getattr(
                    registry_context,
                    "dependency",
                    {},
                ),
            ),
            "sufficiency_context": getattr(
                registry_context,
                "sufficiency_context",
                getattr(
                    registry_context,
                    "sufficiency",
                    {},
                ),
            ),
            "governance_context": getattr(
                registry_context,
                "governance_context",
                {},
            ),
            "integrity_context": getattr(
                registry_context,
                "integrity_context",
                {},
            ),
            "review_context": getattr(
                registry_context,
                "review_context",
                {},
            ),
            "dispute_context": getattr(
                registry_context,
                "dispute_context",
                {},
            ),
            "transparency_integrity_scan": getattr(
                registry_context,
                "transparency_integrity_scan",
                None,
            ),
            "source_snapshot_id": getattr(
                registry_context,
                "source_snapshot_id",
                None,
            ),
            "registry_snapshot_id": getattr(
                registry_context,
                "registry_snapshot_id",
                None,
            ),
            "metadata": getattr(
                registry_context,
                "metadata",
                {},
            ),
        }

    evidence = envelope.get("evidence")
    if not isinstance(evidence, Mapping):
        raise VerificationContextError(
            "Registry context must provide an 'evidence' mapping."
        )

    normalized = {
        str(key): _as_collection(value)
        for key, value in evidence.items()
    }

    return {
        **envelope,
        "evidence": normalized,
    }


def _as_collection(value: Any) -> tuple[Any, ...]:
    if value is None:
        return ()

    if isinstance(value, tuple):
        return value

    if isinstance(value, list):
        return tuple(value)

    if isinstance(value, Sequence) and not isinstance(
        value,
        (str, bytes),
    ):
        return tuple(value)

    raise VerificationContextError(
        f"Evidence collection must be a sequence; got {type(value)!r}."
    )


def _coerce_profile(
    value: Any,
) -> EvidenceProfile:
    if value is None:
        return EvidenceProfile()

    if isinstance(value, EvidenceProfile):
        return value

    if not isinstance(value, Mapping):
        raise VerificationContextError(
            "evidence_profile must be a mapping or EvidenceProfile."
        )

    allowed = EvidenceProfile.__dataclass_fields__

    return EvidenceProfile(
        **{
            key: item
            for key, item in value.items()
            if key in allowed
        }
    )


# Lightweight profile refresh. Actual Registry truth stays upstream.
def refresh_profile_from_context(
    context: VerificationContext,
) -> EvidenceProfile:
    objects = context.all_evidence()

    if not objects:
        state = VerificationDataState.UNAVAILABLE
    else:
        state = VerificationDataState.AVAILABLE

    def count(*keys: str) -> int:
        return sum(
            len(context.evidence_collection(key))
            for key in keys
        )

    providers = _unique_strings(
        _field(obj, "provider_name")
        or _field(obj, "provider")
        or _field(obj, "source_system")
        for obj in objects
    )

    evidence_types = _unique_strings(
        _field(obj, "evidence_type")
        or _field(obj, "type")
        or obj.__class__.__name__
        for obj in objects
    )

    profile = EvidenceProfile(
        state=state,
        total_objects=len(objects),
        identity_objects=count("identity"),
        infrastructure_objects=count("infrastructure"),
        trading_objects=count("trading"),
        financial_objects=count("financial"),
        risk_objects=count("risk"),
        governance_objects=count("governance"),
        providers=providers,
        evidence_types=evidence_types,
        coverage_state=_state_value(
            context.coverage_context,
        ),
        freshness_state=_state_value(
            context.freshness_context,
        ),
        reconciliation_state=_state_value(
            context.reconciliation_context,
        ),
        registry_snapshot_id=_first_metadata(
            context.metadata,
            "registry_snapshot_id",
            "evidence_snapshot_id",
            "snapshot_id",
        ),
        limitations=tuple(
            context.evidence_profile.limitations
        ),
        metadata=dict(
            context.evidence_profile.metadata
        ),
    )

    context.evidence_profile = profile
    return profile


def _field(
    obj: Any,
    name: str,
    default: Any = None,
) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)

    return getattr(obj, name, default)


def _unique_strings(
    values: Sequence[Any],
) -> tuple[str, ...]:
    seen: set[str] = set()
    output: list[str] = []

    for value in values:
        if value is None:
            continue

        text = str(value).strip()

        if text and text not in seen:
            seen.add(text)
            output.append(text)

    return tuple(output)


def _state_value(
    context: Mapping[str, Any],
) -> str:
    if not context:
        return "unknown"

    return str(
        context.get(
            "state",
            context.get(
                "status",
                "unknown",
            ),
        )
    )


def _first_metadata(
    metadata: Mapping[str, Any],
    *keys: str,
) -> str | None:
    for key in keys:
        value = metadata.get(key)
        if value is not None:
            return str(value)

    return None
