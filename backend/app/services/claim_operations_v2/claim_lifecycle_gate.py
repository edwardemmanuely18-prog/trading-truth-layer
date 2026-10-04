from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

from .models import (
    CanonicalClaim,
    CanonicalSnapshotBundle,
    ClaimLifecycle,
    ClaimType,
)


@dataclass(frozen=True, slots=True)
class LifecycleGateCheck:
    key: str
    label: str
    passed: bool
    required: bool = True
    status: str = "BLOCKED"
    detail: str = ""
    source: str = "UCS"


@dataclass(frozen=True, slots=True)
class LifecycleGateDecision:
    target: ClaimLifecycle
    allowed: bool
    status: str
    evaluated_at: str
    claim_hash: str | None
    snapshot_id: str | None
    checks: tuple[LifecycleGateCheck, ...] = ()
    blockers: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    required_actions: tuple[str, ...] = ()


class ClaimLifecycleGate:
    """
    Evidence-aware V2 lifecycle gate.

    The gate consumes already-materialized UCS state. It never acquires source
    evidence, calculates TVS/TPS, or changes lifecycle state.

    ClaimOperationsService should evaluate this gate before calling
    ClaimOperationsEngine.transition().
    """

    VERSION = "1.0"

    _POSITIVE_TVS_STATES = {
        # Canonical current TVS V2 establishment state.
        "ESTABLISHMENT_READY",
        # Legacy/persisted compatibility states retained intentionally.
        "V2_SCORE_READY",
        "VERIFIED",
        "ESTABLISHED",
        "PASSED",
        "ACCEPTED",
    }
    _NEGATIVE_TVS_STATES = {
        "",
        "UNKNOWN",
        "UNAVAILABLE",
        "PENDING",
        "FAILED",
        "BLOCKED",
        "REJECTED",
    }
    _LIMITED_TVS_STATES = {
        # Legacy V2 token retained for persisted historical certificates.
        "V2_SCORE_LIMITED",
        # Canonical TVS V2 runtime state. This is a limited/conditional
        # verification state and is subject to the claim's explicit
        # allow_partial / allow_conditional policy below.
        "LIMITED_OR_CONDITIONAL",
    }
    _POSITIVE_RECONCILIATION = {
        "SATISFIED",
        "COMPLETED",
        "RECONCILED",
        "PASS",
        "PASSED",
        "NOT_REQUIRED",
    }
    _NEGATIVE_RECONCILIATION = {
        "FAILED",
        "UNSATISFIED",
        "BLOCKED",
        "CONFLICT",
        "UNAVAILABLE",
        "UNKNOWN",
        "PENDING",
    }

    def evaluate(
        self,
        claim: CanonicalClaim,
        target: ClaimLifecycle,
        snapshot: CanonicalSnapshotBundle | None,
    ) -> LifecycleGateDecision:
        checks: list[LifecycleGateCheck] = []
        blockers: list[str] = []
        warnings: list[str] = []
        required_actions: list[str] = []

        self._check_transition_shape(claim, target, checks, blockers)

        if target is ClaimLifecycle.VERIFIED:
            self._evaluate_verify(
                claim=claim,
                snapshot=snapshot,
                checks=checks,
                blockers=blockers,
                warnings=warnings,
                required_actions=required_actions,
            )
        elif target is ClaimLifecycle.PUBLISHED:
            self._evaluate_publish(
                claim=claim,
                snapshot=snapshot,
                checks=checks,
                blockers=blockers,
                warnings=warnings,
                required_actions=required_actions,
            )
        elif target is ClaimLifecycle.LOCKED:
            self._evaluate_lock(
                claim=claim,
                snapshot=snapshot,
                checks=checks,
                blockers=blockers,
                warnings=warnings,
                required_actions=required_actions,
            )

        return LifecycleGateDecision(
            target=target,
            allowed=not blockers,
            status="READY" if not blockers else "BLOCKED",
            evaluated_at=datetime.now(timezone.utc).isoformat(),
            claim_hash=claim.lineage.claim_hash,
            snapshot_id=getattr(snapshot, "snapshot_id", None) if snapshot else None,
            checks=tuple(checks),
            blockers=tuple(blockers),
            warnings=tuple(warnings),
            required_actions=tuple(required_actions),
        )

    @staticmethod
    def _add_check(
        checks: list[LifecycleGateCheck],
        blockers: list[str],
        *,
        key: str,
        label: str,
        passed: bool,
        detail: str,
        source: str,
        status: str | None = None,
        required: bool = True,
    ) -> None:
        check_status = status or ("PASSED" if passed else "BLOCKED")
        checks.append(
            LifecycleGateCheck(
                key=key,
                label=label,
                passed=passed,
                required=required,
                status=check_status,
                detail=detail,
                source=source,
            )
        )
        if required and not passed:
            blockers.append(f"{key}: {detail}")

    def _check_transition_shape(
        self,
        claim: CanonicalClaim,
        target: ClaimLifecycle,
        checks: list[LifecycleGateCheck],
        blockers: list[str],
    ) -> None:
        expected = {
            ClaimLifecycle.VERIFIED: ClaimLifecycle.DRAFT,
            ClaimLifecycle.PUBLISHED: ClaimLifecycle.VERIFIED,
            ClaimLifecycle.LOCKED: ClaimLifecycle.PUBLISHED,
        }[target]
        self._add_check(
            checks,
            blockers,
            key="correct_source_state",
            label="Correct current lifecycle",
            passed=claim.lifecycle.lifecycle is expected,
            detail=(
                f"Current state is {claim.lifecycle.lifecycle.value}; "
                f"requires {expected.value}."
            ),
            source="UCS",
        )

    def _evaluate_verify(
        self,
        *,
        claim: CanonicalClaim,
        snapshot: CanonicalSnapshotBundle | None,
        checks: list[LifecycleGateCheck],
        blockers: list[str],
        warnings: list[str],
        required_actions: list[str],
    ) -> None:
        self._add_check(
            checks,
            blockers,
            key="definition_integrity",
            label="Canonical claim definition",
            passed=bool(claim.specification.identity.version_number > 0)
            and bool(claim.specification.name.strip())
            and bool(claim.specification.purpose.strip()),
            detail="Claim identity, name and purpose must be present.",
            source="UCS",
        )

        self._require_snapshot(
            snapshot=snapshot,
            checks=checks,
            blockers=blockers,
            required_actions=required_actions,
        )
        if snapshot is None:
            return

        evidence = snapshot.evidence
        rules = claim.specification.sufficiency_rules

        missing_required = tuple(getattr(evidence, "missing_required", ()) or ())
        missing_count = int(
            getattr(evidence, "missing_required_requirement_count", 0) or 0
        )
        self._add_check(
            checks,
            blockers,
            key="required_evidence",
            label="Required evidence",
            passed=(missing_count == 0 and not missing_required),
            detail=(
                "All required evidence obligations are satisfied."
                if missing_count == 0 and not missing_required
                else f"Missing required evidence: {', '.join(missing_required) or str(missing_count)}."
            ),
            source="EVIDENCE_REGISTRY",
        )
        if missing_count or missing_required:
            required_actions.append("Resolve missing required evidence.")

        matched = int(getattr(evidence, "matched_required_requirement_count", 0) or 0)
        required_count = int(getattr(evidence, "required_requirement_count", 0) or 0)
        if required_count:
            self._add_check(
                checks,
                blockers,
                key="required_requirement_matching",
                label="Required requirement matching",
                passed=(matched >= required_count),
                detail=f"{matched}/{required_count} required requirements matched.",
                source="EVIDENCE_REGISTRY",
            )

        minimum_coverage = getattr(
            rules,
            "minimum_required_coverage_ratio",
            None,
        )
        observed_coverage = getattr(
            evidence,
            "required_evidence_coverage_ratio",
            None,
        )
        if observed_coverage is None:
            observed_coverage = getattr(evidence, "coverage_ratio", None)
        if minimum_coverage is not None:
            active_required_count = max(
                required_count,
                int(getattr(evidence, "missing_required_requirement_count", 0) or 0),
            )
            if active_required_count == 0:
                self._add_check(
                    checks,
                    blockers,
                    key="minimum_coverage",
                    label="Minimum required-evidence coverage",
                    passed=True,
                    status="NOT_APPLICABLE",
                    required=False,
                    detail=(
                        "No active required evidence obligations exist for this claim version; "
                        "minimum required-evidence coverage is not applicable."
                    ),
                    source="EVIDENCE_REGISTRY",
                )
            else:
                passed = (
                    observed_coverage is not None
                    and float(observed_coverage) >= float(minimum_coverage)
                )
                self._add_check(
                    checks,
                    blockers,
                    key="minimum_coverage",
                    label="Minimum required-evidence coverage",
                    passed=passed,
                    detail=(
                        f"Observed {observed_coverage!r}; required >= {minimum_coverage!r}."
                    ),
                    source="EVIDENCE_REGISTRY",
                )

        if getattr(rules, "block_on_conflict", False):
            conflicts = tuple(getattr(evidence, "conflicts", ()) or ())
            self._add_check(
                checks,
                blockers,
                key="conflict_control",
                label="Evidence conflict control",
                passed=not conflicts,
                detail=(
                    "No registry conflicts are present."
                    if not conflicts
                    else f"Conflicts present: {', '.join(str(x) for x in conflicts)}."
                ),
                source="EVIDENCE_REGISTRY",
            )

        if getattr(rules, "block_on_unknown", False):
            unknown = self._requirement_states(
                evidence, {"UNKNOWN", "UNRESOLVED", "AMBIGUOUS"}
            )
            self._add_check(
                checks,
                blockers,
                key="unknown_control",
                label="Unknown-state control",
                passed=not unknown,
                detail=(
                    "No required evidence requirement is unresolved."
                    if not unknown
                    else f"Unresolved required requirements: {', '.join(unknown)}."
                ),
                source="EVIDENCE_REGISTRY",
            )

        if getattr(rules, "block_on_unobservable_required", False):
            unobservable = self._requirement_states(
                evidence, {"UNOBSERVABLE", "NOT_OBSERVABLE"}
            )
            self._add_check(
                checks,
                blockers,
                key="observability_control",
                label="Required observability control",
                passed=not unobservable,
                detail=(
                    "Required evidence is observable."
                    if not unobservable
                    else f"Unobservable required requirements: {', '.join(unobservable)}."
                ),
                source="EVIDENCE_REGISTRY",
            )

        if getattr(rules, "block_on_stale_required", False):
            stale = self._requirement_states(
                evidence, {"STALE", "EXPIRED"}
            )
            freshness = str(
                getattr(evidence, "freshness_status", "") or ""
            ).strip().upper()
            stale = tuple(sorted(set(stale) | ({freshness} if freshness in {"STALE", "EXPIRED"} else set())))
            self._add_check(
                checks,
                blockers,
                key="freshness_control",
                label="Required evidence freshness",
                passed=not stale,
                detail=(
                    "No stale required evidence is reported."
                    if not stale
                    else f"Stale required evidence: {', '.join(stale)}."
                ),
                source="EVIDENCE_REGISTRY",
            )

        is_due_diligence = claim.specification.claim_type is ClaimType.DUE_DILIGENCE
        is_transparency = claim.specification.claim_type is ClaimType.TRANSPARENCY
        is_compliance = claim.specification.claim_type is ClaimType.COMPLIANCE
        is_integrity = claim.specification.claim_type is ClaimType.INTEGRITY

        if getattr(rules, "require_reconciliation", False):
            reconciliation = str(
                getattr(evidence, "reconciliation_status", "") or ""
            ).strip().upper()

            # Reconciliation remains a canonical evidence concern. However,
            # Transparency must be verifiable before later Governance actions
            # (review/challenge/dispute/approval) can create additional history.
            # Therefore an absent/unknown aggregate reconciliation state is not
            # treated as an automatic lifecycle blocker. An explicit failure
            # still blocks verification. This does not fabricate a successful
            # reconciliation; it keeps the lifecycle gate from duplicating TVS
            # and from creating a circular dependency on post-lock governance.
            explicit_negative = reconciliation in self._NEGATIVE_RECONCILIATION
            passed = reconciliation in self._POSITIVE_RECONCILIATION
            # Integrity reconciliation is performed only against explicit shared
            # canonical evidence identities. When independent sources do not assert
            # the same canonical identity, the reconciliation assessment is
            # legitimately NOT_APPLICABLE; treating that as a blocker would force
            # the system to manufacture a cross-source pairing from provider IDs.
            integrity_not_applicable = is_integrity and reconciliation == "NOT_APPLICABLE"
            required = not is_due_diligence and not is_transparency
            gate_passed = (passed or integrity_not_applicable) if required else not explicit_negative

            self._add_check(
                checks,
                blockers,
                key="reconciliation",
                label=(
                    "Required reconciliation"
                    if required
                    else "Registry reconciliation context"
                ),
                passed=gate_passed,
                required=(required or (is_transparency and explicit_negative)),
                status=(
                    None
                    if required
                    else (
                        "NOT_APPLICABLE"
                        if integrity_not_applicable
                        else "OBSERVED"
                        if passed
                        else "BLOCKED"
                        if explicit_negative
                        else "INFORMATIONAL"
                    )
                ),
                detail=(
                    (
                        "Integrity reconciliation completed; no shared canonical evidence identity was asserted across independent sources, so cross-source hash reconciliation is not applicable."
                        if integrity_not_applicable
                        else f"Reconciliation status: {reconciliation or 'NOT RESOLVED'}."
                    )
                    if required
                    else (
                        f"Explicit reconciliation failure: {reconciliation}."
                        if explicit_negative
                        else (
                            "Transparency has no explicit reconciliation failure; an "
                            "absent/unknown Registry reconciliation status is informational "
                            "at lifecycle transition time and is not treated as a fabricated pass."
                        )
                    )
                ),
                source="EVIDENCE_REGISTRY",
            )
            if required and not passed:
                required_actions.append("Complete the required reconciliation.")
            elif is_transparency and explicit_negative:
                required_actions.append("Resolve the explicit Registry reconciliation failure.")

        # Authority applicability is controlled by the canonical Plane-A
        # authority contract, not by a stale/derived sufficiency flag alone.
        # This matters for claims whose canonical authority contract is
        # explicitly NOT_REQUIRED: they must not become blocked merely because
        # an older or inconsistent SufficiencyRule still carries
        # require_authority=True. Conversely, if the canonical contract does
        # require authority, the gate remains fail-closed even if the derived
        # sufficiency flag is inconsistent.
        authority_model = getattr(
            claim.specification,
            "authority_model",
            None,
        )
        canonical_authority_required = bool(
            getattr(authority_model, "required_authority_classes", ())
            or getattr(authority_model, "required_authority_types", ())
            or getattr(authority_model, "independent_authority_required", False)
        )

        if not canonical_authority_required:
            self._add_check(
                checks,
                blockers,
                key="authority_basis",
                label="Authority basis",
                passed=True,
                required=False,
                status="NOT_APPLICABLE",
                detail=(
                    "Authority is not required by the canonical claim contract; "
                    "no source-specific authority basis is required for this "
                    "lifecycle transition."
                ),
                source="UCS",
            )
        elif getattr(rules, "require_authority", False) or canonical_authority_required:
            authority_status = self._authority_materialization_status(
                snapshot.governance_metadata
            )

            # Compliance currently has no authoritative regulator/compliance
            # producer in TTL. For the current Compliance evidence contract,
            # absence of a source-specific authority basis is informational,
            # not a lifecycle blocker. An explicitly materialized negative or
            # conflicted authority result remains subject to the normal gate.
            if is_compliance and authority_status in {
                "",
                "UNESTABLISHED",
                "NOT_MATERIALIZED",
            }:
                self._add_check(
                    checks,
                    blockers,
                    key="authority_basis",
                    label="Authority basis",
                    passed=True,
                    required=False,
                    status="INFORMATIONAL",
                    detail=(
                        "No source-specific regulatory authority basis is currently "
                        "materialized. Compliance verification uses the current TTL "
                        "acquisition evidence contract; regulatory authority remains "
                        "preferred future context."
                    ),
                    source="GOVERNANCE",
                )
            else:
                # ESTABLISHED is the canonical state for a source-specific
                # authority basis that has actually been resolved.
                passed = authority_status in {
                    "MATERIALIZED",
                    "ESTABLISHED",
                    "COMPLETED",
                    "SATISFIED",
                    "CANONICAL_SUPPLIED",
                }
                self._add_check(
                    checks,
                    blockers,
                    key="authority_basis",
                    label="Authority basis",
                    passed=passed,
                    detail=f"Authority materialization status: {authority_status or 'NOT RESOLVED'}.",
                    source="GOVERNANCE",
                )
                if not passed:
                    required_actions.append("Materialize the source-specific authority basis.")

        independent_required = int(
            getattr(rules, "minimum_independent_sources", 0) or 0
        )
        # Due Diligence is an aggregate assessment. Independent-source breadth is
        # already established by its lower-pillar dependencies and their TVS/audit
        # records; do not introduce a second aggregate source-count gate here.
        if independent_required > 0 or is_due_diligence:
            independent_count = self._independent_source_count(snapshot)
            required = (independent_required > 0) and not is_due_diligence
            passed = (
                independent_count is not None
                and independent_count >= independent_required
            ) if required else independent_count is not None
            self._add_check(
                checks,
                blockers,
                key="independent_sources",
                label=(
                    "Minimum independent sources"
                    if required
                    else "Independent-source context"
                ),
                passed=passed,
                required=required,
                status=(
                    None
                    if required
                    else ("OBSERVED" if independent_count is not None else "INFORMATIONAL")
                ),
                detail=(
                    (
                        f"Resolved independent sources: {independent_count!r}; "
                        f"required >= {independent_required}."
                    )
                    if required
                    else (
                        "DD uses independent-source evidence from its claim-scoped "
                        "lower-pillar dependencies rather than a second aggregate "
                        "source-count lifecycle gate."
                    )
                ),
                source="EVIDENCE_REGISTRY",
            )
            if required and independent_count is None:
                required_actions.append("Expose an explicit independent-source count in the canonical evidence state.")

        # V2 analytical spine prerequisites. The gate consumes materialized state only:
        # CNS/TPS/DAS/Reasoning remain computation authorities and are never invoked here.
        cns = getattr(snapshot, "normalized_calculation_context", None)

        # ClaimService persists the bounded CNS calculation context as a plain
        # mapping so it remains JSON-safe inside the canonical snapshot. The
        # lifecycle gate is a read-only consumer and therefore must support both
        # the in-memory CNS object and the persisted mapping representation.
        if isinstance(cns, Mapping):
            cns_normalization_id = cns.get("normalization_id") or cns.get(
                "cns_normalization_id"
            ) or cns.get("context_id")
            cns_calculation_run_id = cns.get("calculation_run_id") or cns.get(
                "run_id"
            )
            raw_status = cns.get("status") or cns.get("state")
        else:
            cns_normalization_id = getattr(cns, "normalization_id", None)
            cns_calculation_run_id = getattr(cns, "calculation_run_id", None)
            raw_status = getattr(cns, "status", "")

        cns_status = str(
            getattr(raw_status, "value", raw_status) or ""
        ).upper()
        cns_ready = bool(
            cns
            and cns_normalization_id
            and cns_calculation_run_id
        )
        self._add_check(
            checks, blockers,
            key="calculation_context",
            label="Shared CNS calculation context",
            passed=cns_ready,
            detail=(
                f"Shared CNS context {cns_calculation_run_id} is materialized (status {cns_status or 'UNKNOWN'})."
                if cns_ready
                else "Claim snapshot is missing the shared CNS calculation context or calculation-run lineage."
            ),
            source="CNS",
        )

        das = getattr(snapshot, "das_result", None)
        self._add_check(
            checks, blockers,
            key="das_result",
            label="DAS domain analytics",
            passed=das is not None,
            detail=(
                "DAS result is materialized for this claim version."
                if das is not None
                else "A governed DAS result is required before VERIFIED."
            ),
            source="DAS",
        )

        reasoning = getattr(snapshot, "evidence_reasoning_context", None)
        reasoning_conflicts = tuple(getattr(reasoning, "conflicts", ()) or ())
        self._add_check(
            checks, blockers,
            key="evidence_reasoning",
            label="Evidence reasoning and reconciliation context",
            passed=reasoning is not None,
            detail=(
                "Authority, coverage, independence, dependency, representation and reconciliation context is materialized."
                if reasoning is not None
                else "Evidence Reasoning context is required before VERIFIED."
            ),
            source="EVIDENCE_REASONING",
        )
        if reasoning_conflicts and getattr(rules, "block_on_conflict", False):
            self._add_check(
                checks, blockers,
                key="reasoning_conflict_control",
                label="Reasoning conflict control",
                passed=False,
                detail=f"{len(reasoning_conflicts)} unresolved reasoning conflict(s) remain.",
                source="EVIDENCE_REASONING",
            )
        elif reasoning_conflicts:
            warnings.append(f"{len(reasoning_conflicts)} reasoning conflict(s) are preserved as claim limitations.")

        tvs = snapshot.verification
        tvs_available = bool(getattr(tvs, "available", False))
        certificate_id = getattr(tvs, "certificate_id", None)
        state = str(getattr(tvs, "verification_state", "") or "").strip().upper()

        self._add_check(
            checks,
            blockers,
            key="tvs_available",
            label="TVS verification available",
            passed=tvs_available,
            detail="TVS verification state is materialized for this claim version.",
            source="TVS",
        )
        self._add_check(
            checks,
            blockers,
            key="tvs_certificate",
            label="TVS certificate",
            passed=bool(certificate_id),
            detail="A canonical TVS certificate identifier is present.",
            source="TVS",
        )

        if state in self._LIMITED_TVS_STATES:
            allow_partial = bool(getattr(rules, "allow_partial", False))
            allow_conditional = bool(getattr(rules, "allow_conditional", False))
            permitted = allow_partial or allow_conditional
            self._add_check(
                checks,
                blockers,
                key="tvs_completeness",
                label="TVS completeness",
                passed=permitted,
                status="CONDITIONAL" if permitted else "BLOCKED",
                detail=(
                    "TVS is limited, but the claim explicitly permits partial/conditional establishment."
                    if permitted
                    else "TVS is limited and the claim does not permit partial/conditional establishment."
                ),
                source="TVS",
            )
            if permitted:
                warnings.append("Verification uses an explicitly permitted limited/conditional TVS state.")
        elif state in self._POSITIVE_TVS_STATES:
            self._add_check(
                checks,
                blockers,
                key="tvs_state",
                label="TVS verification state",
                passed=True,
                detail=f"TVS state is {state}.",
                source="TVS",
            )
        elif state in self._NEGATIVE_TVS_STATES:
            self._add_check(
                checks,
                blockers,
                key="tvs_state",
                label="TVS verification state",
                passed=False,
                detail=f"TVS state is not establishment-ready: {state or 'NOT SUPPLIED'}.",
                source="TVS",
            )
        else:
            self._add_check(
                checks,
                blockers,
                key="tvs_state",
                label="TVS verification state",
                passed=False,
                detail=f"Unrecognized TVS state: {state}. V2 fails closed.",
                source="TVS",
            )

        if getattr(snapshot, "revalidation_required", False) or getattr(snapshot, "stale", False):
            self._add_check(
                checks,
                blockers,
                key="snapshot_currentness",
                label="Snapshot currentness",
                passed=False,
                detail="The canonical snapshot is stale or marked for revalidation.",
                source="UCS",
            )

    def _evaluate_publish(
        self,
        *,
        claim: CanonicalClaim,
        snapshot: CanonicalSnapshotBundle | None,
        checks: list[LifecycleGateCheck],
        blockers: list[str],
        warnings: list[str],
        required_actions: list[str],
    ) -> None:
        self._add_check(
            checks,
            blockers,
            key="verified_timestamp",
            label="Verification issuance recorded",
            passed=bool(claim.verified_at and claim.verified_by),
            detail="Publish requires an issued verification event with an identified actor.",
            source="UCS",
        )

        if snapshot is None:
            self._add_check(
                checks,
                blockers,
                key="verified_state_snapshot",
                label="Verified state snapshot",
                passed=False,
                detail="A materialized snapshot for the verified claim version is required.",
                source="UCS",
            )
            required_actions.append("Materialize the verified claim version before publishing.")
            return

        tvs = snapshot.verification
        self._add_check(
            checks,
            blockers,
            key="verified_certificate",
            label="Verified TVS certificate",
            passed=bool(
                getattr(tvs, "available", False)
                and getattr(tvs, "certificate_id", None)
            ),
            detail="Publish requires a canonical verification certificate.",
            source="TVS",
        )

        public_trust = snapshot.public_trust
        current_visibility = str(
            getattr(public_trust, "visibility", "") or ""
        ).upper()
        disclosure = str(
            getattr(public_trust, "disclosure_class", "") or ""
        ).upper()

        # VERIFIED is canonically PRIVATE. The transition to PUBLISHED is the
        # operation that establishes the next lifecycle/publication visibility
        # (UNLISTED). Requiring the snapshot to already say UNLISTED would create
        # a circular precondition: the target state could never be earned because
        # its own visibility is being required before transition.
        publication_visibility_ready = current_visibility in {
            "",
            "PRIVATE",
        }
        self._add_check(
            checks,
            blockers,
            key="publication_visibility_policy",
            label="Publication visibility policy",
            passed=publication_visibility_ready,
            detail=(
                "Current verified state is canonically PRIVATE; the successful "
                "publication transition will establish UNLISTED visibility."
                if publication_visibility_ready
                else f"Unexpected current public-trust visibility is {current_visibility}."
            ),
            source="PUBLIC_TRUST",
        )
        self._add_check(
            checks,
            blockers,
            key="disclosure_context",
            label="Disclosure context",
            passed=bool(disclosure) or bool(getattr(claim.specification.consumers, "disclosure_class", None)),
            detail="A disclosure class must be explicitly defined for external publication.",
            source="UCS",
        )

        for limitation in self._snapshot_limitations(snapshot):
            warnings.append(limitation)

    def _evaluate_lock(
        self,
        *,
        claim: CanonicalClaim,
        snapshot: CanonicalSnapshotBundle | None,
        checks: list[LifecycleGateCheck],
        blockers: list[str],
        warnings: list[str],
        required_actions: list[str],
    ) -> None:
        self._add_check(
            checks,
            blockers,
            key="publication_issuance",
            label="Publication issuance recorded",
            passed=bool(claim.published_at and claim.published_by),
            detail="Lock requires an issued publication event with an identified actor.",
            source="UCS",
        )

        if snapshot is None:
            self._add_check(
                checks,
                blockers,
                key="published_state_snapshot",
                label="Published state snapshot",
                passed=False,
                detail="A materialized snapshot for the published claim version is required.",
                source="UCS",
            )
            required_actions.append("Materialize the published claim version before locking.")
            return

        public_trust = snapshot.public_trust
        certificate_id = getattr(snapshot.verification, "certificate_id", None)
        explicit_public_url = (
            getattr(public_trust, "verification_url", None)
            or getattr(public_trust, "public_url", None)
        )
        deterministic_gateway = (
            f"/verify/claim/{certificate_id}"
            if certificate_id
            else None
        )
        self._add_check(
            checks,
            blockers,
            key="public_verification_path",
            label="Public verification gateway",
            passed=bool(explicit_public_url or deterministic_gateway),
            detail=(
                "Canonical public verification gateway is addressable from the "
                "TVS certificate identity."
                if deterministic_gateway
                else "Lock requires a canonical public verification gateway or TVS certificate identity."
            ),
            source="PUBLIC_TRUST",
        )
        certificate = explicit_public_url or certificate_id
        self._add_check(
            checks,
            blockers,
            key="artifact_identity",
            label="Verification artifact identity",
            passed=bool(certificate),
            detail="A canonical verification artifact identity is required before lock.",
            source="PUBLIC_TRUST",
        )

        for limitation in self._snapshot_limitations(snapshot):
            warnings.append(limitation)

    @staticmethod
    def _snapshot_limitations(
        snapshot: CanonicalSnapshotBundle,
    ) -> tuple[str, ...]:
        """Return explicitly materialized downstream limitations.

        CanonicalSnapshotBundle is a container for subsystem outputs; it does
        not own a top-level ``limitations`` field. Limitations belong to the
        domain state that produced them (for example TVS verification or DAS
        analytics). UCS only transports those explicit limitations.
        """
        values: list[str] = []

        verification = getattr(snapshot, "verification", None)
        for value in getattr(verification, "limitations", ()) or ():
            text = str(value).strip()
            if text:
                values.append(text)

        analytics = getattr(snapshot, "analytics", None)
        for value in getattr(analytics, "limitations", ()) or ():
            text = str(value).strip()
            if text:
                values.append(text)

        return tuple(dict.fromkeys(values))

    @staticmethod
    def _require_snapshot(
        *,
        snapshot: CanonicalSnapshotBundle | None,
        checks: list[LifecycleGateCheck],
        blockers: list[str],
        required_actions: list[str],
    ) -> None:
        passed = snapshot is not None
        ClaimLifecycleGate._add_check(
            checks,
            blockers,
            key="materialized_snapshot",
            label="Materialized claim state",
            passed=passed,
            detail=(
                "Canonical Plane B state is available."
                if passed
                else "No materialized canonical claim snapshot is available."
            ),
            source="UCS",
        )
        if not passed:
            required_actions.append("Materialize the claim version.")

    @staticmethod
    def _requirement_states(
        evidence: Any,
        states: set[str],
    ) -> tuple[str, ...]:
        raw = getattr(evidence, "requirement_status", {}) or {}
        hits: list[str] = []
        if isinstance(raw, Mapping):
            for requirement, status in raw.items():
                if not isinstance(status, Mapping):
                    continue
                state = str(
                    status.get("availability_state")
                    or status.get("state")
                    or ""
                ).strip().upper()
                required_missing = bool(status.get("required_missing", False))
                if state in states and required_missing:
                    hits.append(str(requirement))
        return tuple(sorted(set(hits)))

    @staticmethod
    def _authority_materialization_status(
        governance_metadata: Mapping[str, Any] | None,
    ) -> str:
        metadata = governance_metadata if isinstance(governance_metadata, Mapping) else {}
        candidates = [
            metadata.get("authority_materialization"),
            metadata.get("authority"),
        ]
        for candidate in candidates:
            if isinstance(candidate, Mapping):
                value = candidate.get("status")
                if value is not None:
                    return str(value).strip().upper()
        return ""

    @staticmethod
    def _independent_source_count(
        snapshot: CanonicalSnapshotBundle,
    ) -> int | None:
        evidence = snapshot.evidence
        direct = getattr(evidence, "independent_source_count", None)
        if isinstance(direct, int) and direct >= 0:
            return direct

        raw = getattr(evidence, "requirement_status", {}) or {}
        counts: list[int] = []
        if isinstance(raw, Mapping):
            for status in raw.values():
                if not isinstance(status, Mapping):
                    continue
                for key in (
                    "independent_source_count",
                    "independent_sources",
                    "independent_source_total",
                ):
                    value = status.get(key)
                    if isinstance(value, int):
                        counts.append(value)
                        break
        if counts:
            return max(counts)
        return None
