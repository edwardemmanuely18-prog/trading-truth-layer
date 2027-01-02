from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping

from app.services.evidence_contract_v2.registry import institutional_supporting_record_types

from .evidence_taxonomy import canonical_evidence_type
from .requirement_metric_alternative_policy import (
    METRIC_ALTERNATIVE_CATALOG_VERSION,
    catalog_rule_matches_candidate,
    get_requirement_metric_alternative_rule,
    resolve_requirement_metric_keys,
)
from .source_metric_intelligence import source_metric_keys_for_claim
from .authority_ontology import AUTHORITY_ONTOLOGY_VERSION
from .requirement_policy import (
    REQUIREMENT_POLICY_VERSION,
    evaluate_requirement_profile,
    requirement_profile_summary_matches,
    resolve_authority_requirement,
)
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

    VERSION = "2.5"

    # Requirement-level alternative evidence is accepted only when the claim
    # profile explicitly allow-lists the source metric key and the Registry
    # materialization emits the complete, approved resolution contract below.
    # This is intentionally not a global alias table.
    METRIC_ALTERNATIVE_POLICY_VERSION = "TTL-REQUIREMENT-ALTERNATIVES-V3"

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
        if snapshot is not None:
            # Publish the evidence that is present in the current materialized
            # snapshot so lifecycle diagnostics do not imply the claim has no
            # evidence merely because it has unmet primary requirements. This
            # check is intentionally non-blocking: supporting IEC records and
            # source-reported metrics do not automatically satisfy mandatory
            # raw evidence, verification, authority or disclosure requirements.
            self._add_institutional_evidence_awareness(
                claim=claim,
                evidence=getattr(snapshot, "evidence", None),
                checks=checks,
                blockers=blockers,
            )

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

    @staticmethod
    def _institutional_evidence_summary(
        evidence: Any,
        claim_type: ClaimType,
    ) -> tuple[str, str]:
        """Describe claim-relevant IEC raw records and source metrics in Plane B.

        Eligible per-class counts take precedence. If only observed inventory
        counts are available, describe them as observed but eligibility-unproven.
        The summary never changes required-evidence matching or a lifecycle result.
        """
        configured = institutional_supporting_record_types(claim_type)
        relevant_types = {canonical_evidence_type(value) for value in configured}
        relevant_types.add("SOURCE_METRIC")

        def normalized_counts(raw: Any) -> dict[str, int]:
            if not isinstance(raw, Mapping):
                return {}
            counts: dict[str, int] = {}
            for key, value in raw.items():
                canonical = canonical_evidence_type(key)
                if canonical not in relevant_types:
                    continue
                try:
                    count = max(0, int(value or 0))
                except (TypeError, ValueError):
                    continue
                if count:
                    counts[canonical] = max(counts.get(canonical, 0), count)
            return counts

        eligible = normalized_counts(getattr(evidence, "eligible_evidence_type_counts", {}))
        observed = normalized_counts(getattr(evidence, "evidence_type_counts", {}))
        def format_counts(values: Mapping[str, int]) -> str:
            labels = {
                "ACCOUNT_IDENTITY": "Account identity",
                "LEGAL_ENTITY": "Legal entity",
                "OWNERSHIP_RECORD": "Ownership record",
                "SOURCE_METRIC": "Source metric",
            }
            return ", ".join(
                f"{labels.get(key, key.replace('_', ' ').title())}: {values[key]}"
                for key in sorted(values)
            )

        if eligible:
            return (
                "SUPPORTING_EVIDENCE_OBSERVED",
                "Eligible claim-scoped institutional evidence is present in the materialized summary: "
                f"{format_counts(eligible)}. These records contribute as claim-specific supporting context; "
                "source metrics remain producer-attributed and do not replace primary evidence requirements.",
            )
        if observed:
            return (
                "SUPPORTING_EVIDENCE_ELIGIBILITY_UNCONFIRMED",
                "The materialized inventory reports institutional evidence/source metrics: "
                f"{format_counts(observed)}, but eligible per-class counts are not established in this snapshot. "
                "The lifecycle gate will not treat observed counts alone as eligible or sufficient evidence.",
            )
        return (
            "NO_INSTITUTIONAL_SUPPORT_REPORTED",
            "No claim-relevant institutional supporting records or source metrics are represented in the "
            "materialized evidence summary. This does not prove that no source records exist upstream; "
            "the canonical snapshot must include them before lifecycle assessment can use them.",
        )

    def _add_institutional_evidence_awareness(
        self,
        *,
        claim: CanonicalClaim,
        evidence: Any,
        checks: list[LifecycleGateCheck],
        blockers: list[str],
    ) -> None:
        status, detail = self._institutional_evidence_summary(
            evidence,
            claim.specification.claim_type,
        )
        self._add_check(
            checks,
            blockers,
            key="institutional_supporting_evidence",
            label="IEC raw evidence and source metrics",
            passed=status == "SUPPORTING_EVIDENCE_OBSERVED",
            required=False,
            status=status,
            detail=detail,
            source="EVIDENCE_REGISTRY",
        )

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

    @staticmethod
    def _normalized_token(value: Any) -> str:
        return str(getattr(value, "value", value) or "").strip().upper().replace("-", "_").replace(" ", "_")

    @classmethod
    def _metric_alternative_is_approved(
        cls,
        *,
        candidate: Mapping[str, Any],
        target_requirement: str,
        claim_type: ClaimType,
        allowed_metric_keys: set[str],
        requirement: Any,
        profile_allowed_metric_keys: set[str] | None = None,
        profile_policy_error: str | None = None,
    ) -> tuple[bool, str]:
        """Validate one pre-resolved IEC source-metric alternative.

        The lifecycle gate does not perform semantic matching from names. It
        consumes a materialized, versioned decision attached to the target
        requirement and independently checks its audit fields against either an
        exact approved mapping-to-target binding or the legacy exact-pair catalog.
        A profile key allow-list narrows the mapping route only in strict mode.

        Required candidate fields:
          resolution_policy_version, alternative_type, claim_type,
          target_requirement, target_semantic_type, source_metric_key,
          native_key, mapping_status, mapping_version, mapping_fingerprint,
          approved_requirement_targets when using the generic mapping-bound path,
          evidence_id, source_system_id, source_schema_version,
          metric_definition_id (or quantity_dimension), source_reported_value,
          scope_eligible=True, period_covered=True.
        """
        if cls._normalized_token(candidate.get("resolution_policy_version")) != cls._normalized_token(cls.METRIC_ALTERNATIVE_POLICY_VERSION):
            return False, "alternative resolution policy version is missing or unsupported"
        alternative_type = cls._normalized_token(candidate.get("alternative_type") or candidate.get("evidence_type"))
        if alternative_type != "SOURCE_METRIC":
            return False, "alternative is not an eligible source-produced metric"
        if cls._normalized_token(candidate.get("claim_type")) != cls._normalized_token(claim_type):
            return False, "alternative is not explicitly scoped to this claim type"
        if canonical_evidence_type(candidate.get("target_requirement")) != target_requirement:
            return False, "alternative target requirement does not match the missing requirement"
        # The source metric's own semantic class remains SOURCE_METRIC. Its
        # separate ``target_requirement`` relationship identifies the canonical
        # requirement it may satisfy; that relationship is accepted only when
        # either a current server-approved MappingRule explicitly binds it to the
        # target or the versioned catalog authorizes the exact pair, and the
        # profile has not disabled or explicitly narrowed that permission.
        # Requiring target_semantic_type == target_requirement would confuse the
        # metric's evidence class with the claim requirement and reject legitimate
        # governed alternatives.
        if canonical_evidence_type(candidate.get("target_semantic_type")) != "SOURCE_METRIC":
            return False, "candidate semantic type is not SOURCE_METRIC"

        metric_key = str(candidate.get("source_metric_key") or candidate.get("canonical_metric_key") or candidate.get("metric_key") or candidate.get("native_key") or "").strip().lower()
        if not metric_key:
            return False, "canonical/native source metric identity is missing"

        declared_targets = {
            cls._normalized_token(value)
            for value in (candidate.get("approved_requirement_targets") or ())
            if cls._normalized_token(value)
        }
        mapping_target_authorized = (
            cls._normalized_token(candidate.get("authorization_basis")) == "APPROVED_SOURCE_NATIVE_REQUIREMENT_TARGET"
            and target_requirement in declared_targets
        )
        if profile_policy_error:
            return False, profile_policy_error
        if profile_allowed_metric_keys is not None and metric_key not in profile_allowed_metric_keys:
            return False, "metric key is outside the explicit claim-specific profile allow-list"

        if mapping_target_authorized:
            if cls._normalized_token(candidate.get("evidence_role")) not in {"REQUIRED", "REQUIREMENT_ALTERNATIVE"}:
                return False, "target-bound mapping does not carry REQUIRED or REQUIREMENT_ALTERNATIVE role"
        else:
            if metric_key not in allowed_metric_keys:
                return False, "metric key is not allow-listed by this required claim-profile entry or governed catalog"
            catalog_rule = get_requirement_metric_alternative_rule(
                claim_type,
                target_requirement,
                claim_metric_keys=source_metric_keys_for_claim(claim_type),
            )
            catalog_ok, catalog_reason = catalog_rule_matches_candidate(
                rule=catalog_rule,
                candidate=dict(candidate),
                claim_type=claim_type,
                target_requirement=target_requirement,
                metric_key=metric_key,
            )
            if not catalog_ok:
                return False, catalog_reason
        if cls._normalized_token(candidate.get("mapping_status")) != "APPROVED":
            return False, "semantic mapping is not approved"
        if not str(candidate.get("mapping_version") or "").strip():
            return False, "approved mapping version is missing"
        if not str(candidate.get("mapping_fingerprint") or "").strip():
            return False, "approved mapping fingerprint is missing"
        if candidate.get("mapping_current") is not True:
            return False, "mapping was not confirmed current at requirement-resolution time"
        if not str(candidate.get("evidence_id") or candidate.get("registry_object_id") or "").strip():
            return False, "Registry evidence identity is missing"
        if not str(candidate.get("source_system_id") or "").strip():
            return False, "source system identity is missing"
        if not str(candidate.get("source_schema_version") or "").strip():
            return False, "source schema version is missing"
        if not str(candidate.get("metric_definition_id") or candidate.get("quantity_dimension") or "").strip():
            return False, "metric definition or quantity dimension is missing"
        # Zero is a valid source-reported metric value, so only None is rejected.
        if candidate.get("source_reported_value") is None:
            return False, "source-reported metric value is missing"
        if candidate.get("scope_eligible") is not True:
            return False, "metric has not passed explicit claim-scope eligibility"
        if candidate.get("period_covered") is not True:
            return False, "metric has not established required-period coverage"

        freshness = cls._normalized_token(candidate.get("freshness_status"))
        if freshness in {"STALE", "EXPIRED", "INVALID", "OUT_OF_PERIOD"}:
            return False, f"metric freshness/period state is {freshness}"
        if bool(getattr(requirement, "freshness_required", False)) and freshness not in {
            "FRESH", "CURRENT", "VALID", "IN_PERIOD", "NOT_STALE"
        }:
            return False, "required freshness has not been explicitly established for the metric"

        authority_requirement = cls._normalized_token(getattr(requirement, "authority", "NOT_REQUIRED"))
        if authority_requirement == "REQUIRED":
            authority_status = cls._normalized_token(candidate.get("source_authority_status"))
            authority_basis = candidate.get("source_authority_basis_id") or candidate.get("authority_basis_id")
            if authority_status not in {"ESTABLISHED", "VERIFIED", "AUTHORIZED", "QUALIFIED", "CANONICAL_SUPPLIED"} or not str(authority_basis or "").strip():
                return False, "the requirement's source-authority basis is not established for the metric"

        if bool(getattr(requirement, "reconciliation_required", False)):
            reconciliation = cls._normalized_token(candidate.get("reconciliation_status"))
            if reconciliation not in cls._POSITIVE_RECONCILIATION:
                return False, "the requirement's reconciliation condition is not satisfied by the metric"

        if cls._normalized_token(candidate.get("conflict_status")) in {"CONFLICT", "CONFLICTED", "UNRESOLVED", "AMBIGUOUS"}:
            return False, "the alternative metric has an unresolved conflict state"
        return True, "approved, scoped and period-eligible source metric matches the explicit requirement contract"

    @classmethod
    def _resolve_required_metric_alternatives(
        cls,
        *,
        evidence: Any,
        requirement_profile: Any,
        requirement_decisions: tuple[Any, ...],
        claim_type: ClaimType,
        missing_required: tuple[Any, ...],
        missing_count: int,
    ) -> dict[str, Any]:
        """Resolve only explicitly permitted, materialized metric alternatives.

        A profile must place ``source_metric_keys`` on the *target required
        EvidenceRequirement*. A standalone SUPPORTING SOURCE_METRIC requirement
        does not imply that the metric may replace AUTHENTICATION, CONNECTION,
        or any other primary class. The Registry must attach an
        ``approved_alternative_evidence`` list to that target requirement's
        ``requirement_status`` row using the schema described in
        ``_metric_alternative_is_approved``.
        """
        raw_status = getattr(evidence, "requirement_status", {}) or {}
        if not isinstance(raw_status, Mapping):
            raw_status = {}
        status_by_type: dict[str, Mapping[str, Any]] = {}
        for raw_key, raw_value in raw_status.items():
            if isinstance(raw_value, Mapping):
                status_by_type[canonical_evidence_type(raw_key)] = raw_value

        decisions_by_type: dict[str, list[Any]] = {}
        for decision in requirement_decisions:
            decisions_by_type.setdefault(decision.canonical_evidence_type, []).append(decision)
        active_required = {
            key for key, decisions in decisions_by_type.items()
            if any(getattr(item, "required", None) is True for item in decisions)
        }

        missing_keys = {
            canonical_evidence_type(item) for item in missing_required
            if str(item or "").strip()
        }
        # Requirement statuses can be more precise than the aggregate missing list.
        status_missing = {
            key for key, status in status_by_type.items()
            if key in active_required and bool(status.get("required_missing", False))
        }
        reported_missing = missing_keys | status_missing
        resolved: dict[str, str] = {}
        rejected: list[str] = []
        requirements = tuple(getattr(requirement_profile, "requirements", ()) or ()) if requirement_profile is not None else ()
        requirements_by_type: dict[str, list[Any]] = {}
        for requirement in requirements:
            key = canonical_evidence_type(getattr(requirement, "evidence_type", ""))
            requirements_by_type.setdefault(key, []).append(requirement)

        for target in sorted(reported_missing & active_required):
            target_status = status_by_type.get(target, {})
            target_states = {
                cls._normalized_token(target_status.get(name))
                for name in ("availability_state", "requirement_state", "requirement_result", "state", "status")
                if target_status.get(name) is not None
            }
            missing_target_states = {
                "MISSING", "UNAVAILABLE", "NOT_OBSERVED", "EXPECTED_BUT_NOT_ACQUIRED",
                "EXPECTED_NOT_REPRESENTED", "UNSATISFIED", "NOT_SATISFIED", "MISSING_REQUIRED",
                "UNMET", "NO_ELIGIBLE_EVIDENCE",
            }
            positive_requirement_states = {
                "SUPPORTED", "SATISFIED", "MATCHED", "PASSED", "RESOLVED", "FULLY_SUPPORTED",
                "VERIFIED", "ESTABLISHED", "COMPLETED", "COMPLETE",
            }
            explicitly_missing = bool(target_status.get("required_missing", False)) or bool(
                target_states & missing_target_states
            )
            if target_states & positive_requirement_states or not explicitly_missing:
                rejected.append(
                    f"{target}: alternative not applied because the canonical requirement state is not explicitly missing"
                )
                continue
            declared = requirements_by_type.get(target, [])
            # Multiple declarations for one canonical requirement are treated
            # conservatively: every active required declaration must explicitly
            # permit the candidate key.
            active_declarations = [
                item for item in declared
                if any(
                    getattr(decision, "required", None) is True
                    for decision in decisions_by_type.get(target, ())
                    if decision.requirement_key == str(getattr(item, "evidence_type", "") or target)
                )
            ] or declared
            allowed_metric_key_tuple, catalog_rule, permission_source = resolve_requirement_metric_keys(
                claim_type,
                target,
                active_declarations,
                claim_metric_keys=source_metric_keys_for_claim(claim_type),
            )
            allowed_keys = set(allowed_metric_key_tuple)

            # Independently re-check any requirement-level opt-out or explicit
            # source-metric narrowing. An approved mapping target avoids a global
            # metric-name catalog, but it never overrides a profile-level denial.
            explicit_key_sets: list[set[str]] = []
            profile_modes: set[str] = set()
            for declaration in active_declarations:
                mode = cls._normalized_token(getattr(declaration, "source_metric_alternatives_mode", ""))
                if mode:
                    profile_modes.add(mode)
                raw_keys = getattr(declaration, "source_metric_keys", ()) or ()
                if isinstance(raw_keys, str):
                    raw_keys = (raw_keys,)
                keys = {str(value).strip().lower() for value in raw_keys if str(value).strip()}
                if keys:
                    explicit_key_sets.append(keys)
            strict_modes = {"REQUIRE_EXPLICIT_ALLOWLIST", "STRICT_EXPLICIT"}
            profile_allowed_keys = (
                set.intersection(*explicit_key_sets)
                if explicit_key_sets and bool(profile_modes & strict_modes)
                else None
            )
            disabled_modes = {"DISABLED", "DENY", "NONE", "NO_ALTERNATIVES", "METRIC_ALTERNATIVES_DISABLED"}
            allowed_modes = {
                "CATALOG_DEFAULTS", "INHERIT_CATALOG", "CATALOG_POLICY", "GOVERNED_MAPPING",
                "MAPPING_BOUND", "REQUIRE_EXPLICIT_ALLOWLIST", "STRICT_EXPLICIT",
            }
            unknown_modes = profile_modes - disabled_modes - allowed_modes
            if profile_modes & disabled_modes:
                profile_policy_error = "metric alternatives EXPLICITLY_DISABLED by the claim requirement profile"
            elif unknown_modes:
                profile_policy_error = "unrecognized claim-specific metric alternative mode: " + ", ".join(sorted(unknown_modes))
            elif profile_modes & {"REQUIRE_EXPLICIT_ALLOWLIST", "STRICT_EXPLICIT"} and not explicit_key_sets:
                profile_policy_error = "claim-specific metric allow-list is required but empty"
            else:
                profile_policy_error = None

            candidates = target_status.get("approved_alternative_evidence", ()) or ()
            producer_diagnostics = target_status.get("source_metric_alternative_resolution", {})
            if isinstance(producer_diagnostics, Mapping):
                diagnostic_rows = producer_diagnostics.get("rejected_candidates", ()) or ()
                if isinstance(diagnostic_rows, str):
                    diagnostic_rows = (diagnostic_rows,)
                if isinstance(diagnostic_rows, (list, tuple)):
                    rejected.extend(
                        f"{target}: producer diagnostic {str(item)}"
                        for item in diagnostic_rows if str(item or "").strip()
                    )
            if isinstance(candidates, Mapping):
                candidates = (candidates,)
            if not isinstance(candidates, (list, tuple)):
                rejected.append(f"{target}: alternative-evidence declaration has an invalid shape")
                continue
            if not allowed_keys and not candidates:
                rejected.append(
                    f"{target}: no catalog allow-list or approved target-bound mapping candidate is available ({permission_source})"
                )
            valid_candidate_key: str | None = None
            valid_candidate: Mapping[str, Any] | None = None
            for candidate in candidates:
                if not isinstance(candidate, Mapping):
                    rejected.append(f"{target}: non-structured alternative candidate ignored")
                    continue
                # A target-level conflict or unresolved/unknown assessment state
                # prevents an alternative from papering over the underlying issue.
                non_substitutable_states = {
                    "CONFLICT", "CONFLICTED", "AMBIGUOUS", "UNRESOLVED", "UNKNOWN",
                    "MAPPING_UNRESOLVED", "UNRESOLVED_MAPPING", "POLICY_CONFLICT",
                }
                if target_states & non_substitutable_states or target_status.get("conflicts"):
                    rejected.append(f"{target}: target requirement has unresolved or conflicting state")
                    continue
                ok, reason = cls._metric_alternative_is_approved(
                    candidate=candidate,
                    target_requirement=target,
                    claim_type=claim_type,
                    allowed_metric_keys=allowed_keys,
                    requirement=active_declarations[0],
                    profile_allowed_metric_keys=profile_allowed_keys,
                    profile_policy_error=profile_policy_error,
                )
                if ok:
                    valid_candidate = candidate
                    valid_candidate_key = str(candidate.get("source_metric_key") or candidate.get("metric_key")).strip().lower()
                    break
                rejected.append(f"{target}: {reason}")
            if not valid_candidate_key and not allowed_keys:
                has_exact_target_binding = any(
                    isinstance(candidate, Mapping)
                    and cls._normalized_token(candidate.get("authorization_basis")) == "APPROVED_SOURCE_NATIVE_REQUIREMENT_TARGET"
                    and target in {
                        cls._normalized_token(value)
                        for value in (candidate.get("approved_requirement_targets") or ())
                        if cls._normalized_token(value)
                    }
                    for candidate in candidates
                )
                if not has_exact_target_binding and not any("no effective metric-alternative permission" in item for item in rejected if item.startswith(f"{target}:")):
                    rejected.append(
                        f"{target}: no effective metric-alternative permission is available under the shared catalog/profile policy ({permission_source})"
                    )
            if valid_candidate_key and valid_candidate is not None:
                minimum_independent = max(
                    int(getattr(item, "min_independent_sources", 0) or 0)
                    for item in active_declarations
                )
                if minimum_independent > 0:
                    try:
                        independent_count = int(
                            target_status.get("independent_source_count", valid_candidate.get("independent_source_count", 0))
                        )
                    except (TypeError, ValueError):
                        independent_count = 0
                    if independent_count < minimum_independent:
                        rejected.append(
                            f"{target}: resolved metric evidence represents {independent_count} independent source(s); "
                            f"the requirement needs {minimum_independent}"
                        )
                        continue
                resolved[target] = valid_candidate_key

        base_missing_count = max(int(missing_count or 0), len(reported_missing))
        resolved_count = len(resolved)
        effective_missing_count = max(0, base_missing_count - resolved_count)
        remaining_missing_keys = tuple(sorted(reported_missing - set(resolved)))
        unidentified_missing_count = max(0, effective_missing_count - len(remaining_missing_keys))
        return {
            "policy_version": cls.METRIC_ALTERNATIVE_POLICY_VERSION,
            "resolved_requirements": resolved,
            "resolved_count": resolved_count,
            "reported_missing": tuple(sorted(reported_missing)),
            "remaining_missing": remaining_missing_keys,
            "unidentified_missing_count": unidentified_missing_count,
            "effective_missing_count": effective_missing_count,
            "rejected_candidates": tuple(dict.fromkeys(rejected)),
        }


    @classmethod
    def _resolve_required_proof_alternatives(
        cls,
        *,
        evidence: Any,
        requirement_profile: Any,
        requirement_decisions: tuple[Any, ...],
        claim_type: ClaimType,
        missing_required: tuple[Any, ...],
        missing_count: int,
        excluded_targets: set[str] | None = None,
    ) -> dict[str, Any]:
        """Resolve only materialized, active, source-qualified proof groups.

        A proof group is one mandatory semantic obligation. Alternatives inside
        that group are OR-composed by the materializer; distinct active groups
        for the same semantic label remain AND-composed here. The canonical
        claim requirement policy, not the acquisition mapping, decides whether
        the obligation is lifecycle-required.
        """
        raw_groups = getattr(evidence, "proof_alternative_decisions", {}) or {}
        if not isinstance(raw_groups, Mapping):
            raw_groups = {}
        raw_status = getattr(evidence, "requirement_status", {}) or {}
        if not isinstance(raw_status, Mapping):
            raw_status = {}

        status_by_type: dict[str, Mapping[str, Any]] = {}
        for key, value in raw_status.items():
            if isinstance(value, Mapping):
                status_by_type[canonical_evidence_type(key)] = value

        requirements = tuple(
            getattr(requirement_profile, "requirements", ()) or ()
        ) if requirement_profile is not None else ()
        decisions = tuple(requirement_decisions or ())
        policy_rows = tuple(zip(requirements, decisions))

        # Lifecycle blockers come only from canonical, active REQUIRED
        # claim requirements. Evidence Eligibility also reports supporting and
        # optional semantic classes (often UNAVAILABLE); those states are useful
        # diagnostics, but must never be promoted into lifecycle missing labels.
        active_required_target_counts: dict[str, int] = {}
        for requirement, decision in policy_rows:
            if not (
                cls._normalized_token(getattr(requirement, "level", "")) == "REQUIRED"
                and getattr(decision, "required", None) is True
                and (
                    (
                        bool(getattr(requirement, "conditional_required", False))
                        and getattr(decision, "state", "") == "CONDITION_ACTIVATED"
                    )
                    or (
                        not bool(getattr(requirement, "conditional_required", False))
                        and getattr(decision, "state", "") == "REQUIRED"
                    )
                )
            ):
                continue
            target = canonical_evidence_type(getattr(requirement, "evidence_type", ""))
            if target:
                active_required_target_counts[target] = active_required_target_counts.get(target, 0) + 1
        active_required_targets = set(active_required_target_counts)
        missing_keys = {
            canonical_evidence_type(value)
            for value in missing_required
            if str(value or "").strip()
        } & active_required_targets
        missing_states = {
            "MISSING", "UNAVAILABLE", "NOT_OBSERVED", "EXPECTED_BUT_NOT_ACQUIRED",
            "EXPECTED_NOT_REPRESENTED", "UNSATISFIED", "NOT_SATISFIED",
            "MISSING_REQUIRED", "UNMET", "NO_ELIGIBLE_EVIDENCE",
        }
        status_missing = {
            target
            for target, status in status_by_type.items()
            if target in active_required_targets
            and (
                status.get("required_missing") is True
                or any(
                    cls._normalized_token(status.get(name)) in missing_states
                    for name in (
                        "availability_state", "requirement_state",
                        "requirement_result", "state", "status",
                    )
                    if status.get(name) is not None
                )
            )
        }
        reported_missing = (missing_keys | status_missing) - {
            canonical_evidence_type(value) for value in (excluded_targets or set())
        }

        grouped: dict[str, list[tuple[str, Mapping[str, Any]]]] = {}
        # A malformed proof descriptor for an active target poisons that target,
        # but is not itself counted as a second canonical mandatory obligation.
        blocked_targets: set[str] = set()
        rejected: list[str] = []
        seen_group_ids: set[str] = set()
        claim_token = cls._normalized_token(claim_type)

        for raw_group_id, raw_group in raw_groups.items():
            group_id = str(raw_group_id or "").strip()
            if not group_id or group_id in seen_group_ids:
                rejected.append("proof alternative group has a missing or duplicate group identifier")
                continue
            seen_group_ids.add(group_id)
            if not isinstance(raw_group, Mapping):
                rejected.append(f"{group_id}: proof alternative decision has an invalid shape")
                continue

            target = canonical_evidence_type(raw_group.get("target_requirement"))
            group_claim_type = cls._normalized_token(raw_group.get("claim_type"))
            level = cls._normalized_token(raw_group.get("requirement_level"))
            role = cls._normalized_token(raw_group.get("requirement_role"))
            conditional = raw_group.get("conditional_required")
            required_flag = raw_group.get("required")

            # Identify an active canonical lifecycle obligation before trusting
            # group metadata. This allows a malformed REQUIRED group to poison
            # its own target instead of silently disappearing beside a valid
            # sibling group and accidentally weakening AND semantics.
            active_target_rows = [
                (requirement, decision)
                for requirement, decision in policy_rows
                if (
                    target
                    and canonical_evidence_type(getattr(requirement, "evidence_type", "")) == target
                    and cls._normalized_token(getattr(requirement, "level", "")) == "REQUIRED"
                    and isinstance(conditional, bool)
                    and bool(getattr(requirement, "conditional_required", False)) is conditional
                    and getattr(decision, "required", None) is True
                    and (
                        (conditional and getattr(decision, "state", "") == "CONDITION_ACTIVATED")
                        or (not conditional and getattr(decision, "state", "") == "REQUIRED")
                    )
                )
            ]

            if group_claim_type != claim_token:
                # This descriptor is explicitly for another claim type.
                continue

            if (
                not target
                or not str(raw_group.get("registry_version") or "").strip()
                or not str(raw_group.get("claim_family") or "").strip()
                or not isinstance(raw_group.get("pillar_refs"), (list, tuple))
                or not raw_group.get("pillar_refs")
                or level != "REQUIRED"
                or not role
                or not isinstance(conditional, bool)
                or not isinstance(required_flag, bool)
            ):
                rejected.append(f"{group_id}: proof group contract is incomplete or does not match this claim")
                if target and active_target_rows and level == "REQUIRED":
                    blocked_targets.add(target)
                continue

            # The materializer marks unconditional groups required. Conditional
            # groups remain dormant until the canonical policy evaluator activates
            # the matching claim requirement.
            if (not conditional and required_flag is not True) or (conditional and required_flag is not False):
                rejected.append(f"{group_id}: proof group required/conditional flags are inconsistent")
                if active_target_rows:
                    blocked_targets.add(target)
                continue

            matching_policy_rows = []
            for requirement, decision in policy_rows:
                if (
                    canonical_evidence_type(getattr(requirement, "evidence_type", ""))
                    != target
                    or cls._normalized_token(getattr(requirement, "level", ""))
                    != level
                    or cls._normalized_token(getattr(requirement, "role", ""))
                    != role
                    or bool(getattr(requirement, "conditional_required", False)) is not conditional
                ):
                    continue
                if (
                    getattr(decision, "required", None) is True
                    and (
                        (conditional and getattr(decision, "state", "") == "CONDITION_ACTIVATED")
                        or (not conditional and getattr(decision, "state", "") == "REQUIRED")
                    )
                ):
                    matching_policy_rows.append((requirement, decision))

            if not matching_policy_rows:
                # An AUTO acquisition row is not promoted into a claim obligation
                # merely because an IEC mapping calls it REQUIRED. But when the
                # target is active and the group otherwise declares REQUIRED,
                # a role/condition mismatch is a malformed competing obligation;
                # it cannot be ignored while a sibling group clears the target.
                if active_target_rows:
                    rejected.append(
                        f"{group_id}: proof group does not uniquely match the active canonical requirement role"
                    )
                    blocked_targets.add(target)
                continue
            if len(matching_policy_rows) != 1:
                rejected.append(
                    f"{group_id}: proof group matches multiple active canonical obligations and is ambiguous"
                )
                blocked_targets.add(target)
                continue

            if target not in reported_missing:
                rejected.append(
                    f"{group_id}: canonical requirement is not explicitly missing; proof alternative was not applied"
                )
                continue

            target_status = status_by_type.get(target, {})
            target_states = {
                cls._normalized_token(target_status.get(name))
                for name in (
                    "availability_state", "requirement_state",
                    "requirement_result", "state", "status",
                )
                if target_status.get(name) is not None
            }
            positive_states = {
                "SUPPORTED", "SATISFIED", "MATCHED", "PASSED", "RESOLVED",
                "FULLY_SUPPORTED", "VERIFIED", "ESTABLISHED", "COMPLETED", "COMPLETE",
            }
            if target_states & positive_states:
                rejected.append(f"{group_id}: target requirement has a positive/conflicting state")
                continue
            conflict_states = {
                "CONFLICT", "CONFLICTED", "AMBIGUOUS", "UNRESOLVED",
                "UNKNOWN", "POLICY_CONFLICT", "MAPPING_UNRESOLVED",
                "UNRESOLVED_MAPPING",
            }
            if target_status.get("conflicts") or target_states & conflict_states:
                rejected.append(f"{group_id}: target requirement has unresolved evidence conflicts")
                continue

            freshness_states = {
                cls._normalized_token(target_status.get("freshness_status")),
                cls._normalized_token(target_status.get("freshness")),
                cls._normalized_token(getattr(evidence, "freshness_status", "")),
            } | (target_states & {"STALE", "EXPIRED"})
            if freshness_states & {"STALE", "EXPIRED"}:
                rejected.append(f"{group_id}: expired or stale evidence cannot satisfy a proof alternative")
                continue

            if raw_group.get("eligible") is not True:
                alternative_reasons = raw_group.get("rejected_alternatives", {})
                reason_values = []
                if isinstance(alternative_reasons, Mapping):
                    for values in alternative_reasons.values():
                        if isinstance(values, str):
                            reason_values.append(values)
                        elif isinstance(values, (list, tuple)):
                            reason_values.extend(str(value) for value in values)
                reason = ", ".join(sorted(set(value for value in reason_values if value)))
                rejected.append(
                    f"{group_id}: no approved proof alternative satisfied all controls"
                    + (f" ({reason})" if reason else "")
                )
                grouped.setdefault(target, []).append((group_id, {"eligible": False}))
                continue

            satisfied_ids = raw_group.get("satisfied_alternative_ids")
            if (
                not isinstance(satisfied_ids, (list, tuple))
                or not satisfied_ids
                or any(not str(value or "").strip() for value in satisfied_ids)
            ):
                rejected.append(f"{group_id}: eligible proof group has no satisfied alternative identity")
                grouped.setdefault(target, []).append((group_id, {"eligible": False}))
                continue

            grouped.setdefault(target, []).append((group_id, {"eligible": True}))

        resolved_group_targets: dict[str, str] = {}
        resolved_targets: set[str] = set()
        resolved_count = 0
        for target, group_rows in sorted(grouped.items()):
            # Malformed competing descriptors poison the semantic target. They do
            # not create a second canonical obligation, but they cannot disappear
            # beside a valid sibling and weaken AND semantics.
            if target in blocked_targets:
                continue
            # Every valid active group for one semantic target must pass. This
            # preserves AND between distinct mandatory groups with the same label.
            if not group_rows or not all(row.get("eligible") is True for _, row in group_rows):
                continue
            resolved_targets.add(target)
            for group_id, _row in group_rows:
                resolved_group_targets[group_id] = target
            resolved_count += len(group_rows)

        # Evidence Eligibility's raw missing_count can include supporting or
        # optional semantic classes. Preserve its count only for active canonical
        # REQUIRED obligations that have no per-type status row; otherwise the
        # requirement-status projection is authoritative. This avoids both
        # false blockers and an inflated minimum-coverage denominator.
        excluded = {
            canonical_evidence_type(value) for value in (excluded_targets or set())
        }
        unreported_required_count = sum(
            count
            for target, count in active_required_target_counts.items()
            if target not in status_by_type
            and target not in missing_keys
            and target not in excluded
        )
        # Distinct active proof groups for one semantic target remain separate
        # mandatory obligations (AND). One satisfied sibling cannot erase an
        # unsatisfied group, and every satisfied group receives distinct credit.
        additional_active_groups = sum(
            max(0, len(group_rows) - 1)
            for target, group_rows in grouped.items()
            if target in reported_missing and target not in excluded
        )
        raw_missing_count = max(0, int(missing_count or 0))
        unidentified_from_raw = min(
            max(0, raw_missing_count - len(reported_missing)),
            unreported_required_count,
        )
        unidentified = max(additional_active_groups, unidentified_from_raw)
        base_missing_count = len(reported_missing) + unidentified
        resolved_count = min(resolved_count, base_missing_count)
        remaining = tuple(sorted(reported_missing - resolved_targets))
        effective_missing = max(0, base_missing_count - resolved_count)
        unidentified = max(0, effective_missing - len(remaining))
        return {
            "policy_version": "TTL-PROOF-ALTERNATIVE-LIFECYCLE-V1",
            "resolved_group_targets": resolved_group_targets,
            "resolved_targets": tuple(sorted(resolved_targets)),
            "resolved_count": resolved_count,
            "reported_missing": tuple(sorted(reported_missing)),
            "remaining_missing": remaining,
            "unidentified_missing_count": unidentified,
            "effective_missing_count": effective_missing,
            "rejected_candidates": tuple(dict.fromkeys(rejected)),
        }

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
        governance_metadata = (
            snapshot.governance_metadata
            if isinstance(getattr(snapshot, "governance_metadata", None), Mapping)
            else {}
        )
        authority_materialization = governance_metadata.get("authority_materialization")
        if not isinstance(authority_materialization, Mapping):
            authority_materialization = {}

        # Evaluate every declared evidence requirement using the same shared
        # policy engine as materialization. Mandatory records remain governed by
        # the canonical Registry summary below; this check verifies that the
        # profile itself is current and that unknown requirement levels are not
        # silently treated as optional. Conditional requirements lacking an
        # explicit activation remain visible as unresolved and are never counted
        # as satisfied or mandatory by inference.
        specification = claim.specification
        requirement_profile = getattr(specification, "evidence_requirements", None)
        requirement_activations = getattr(evidence, "requirement_status", {}) or {}
        requirement_decisions = evaluate_requirement_profile(
            requirement_profile,
            activations=requirement_activations if isinstance(requirement_activations, Mapping) else {},
        )
        invalid_requirement_policy = tuple(
            decision for decision in requirement_decisions
            if decision.state in {"UNRESOLVED_REQUIREMENT_LEVEL", "UNRESOLVED_LIFECYCLE_ENFORCEMENT"}
        )
        conditional_unresolved = tuple(
            decision for decision in requirement_decisions
            if decision.state == "CONDITION_UNRESOLVED"
        )
        stored_requirement_summary = authority_materialization.get("requirement_profile_summary")
        summary_is_current = requirement_profile_summary_matches(
            stored_requirement_summary,
            requirement_profile,
            activations=requirement_activations if isinstance(requirement_activations, Mapping) else {},
        )
        self._add_check(
            checks,
            blockers,
            key="requirement_policy_consistency",
            label="Canonical requirement policy",
            passed=summary_is_current and not invalid_requirement_policy,
            required=True,
            status=(
                "PASSED" if summary_is_current and not invalid_requirement_policy
                else "UNRESOLVED_REQUIREMENT_POLICY"
            ),
            detail=(
                "The current snapshot contains the same versioned requirement evaluation used by the lifecycle gate."
                if summary_is_current and not invalid_requirement_policy
                else (
                    "The requirement-profile evaluation is missing, stale, or inconsistent with the current canonical profile. "
                    "Refresh the canonical materialization before lifecycle authorization."
                    if not summary_is_current
                    else "The profile contains an unrecognized requirement level or lifecycle-enforcement mode; policy must be resolved before lifecycle authorization."
                )
            ),
            source="REQUIREMENT_POLICY",
        )
        if not summary_is_current:
            required_actions.append("Refresh the canonical snapshot under the current requirement policy.")
        if invalid_requirement_policy:
            required_actions.append("Correct unrecognized evidence requirement levels in the canonical claim profile.")
        if conditional_unresolved:
            labels = ", ".join(item.canonical_evidence_type for item in conditional_unresolved)
            warnings.append(
                "Conditional evidence applicability remains unresolved for " + labels + ". "
                "These requirements were not counted as satisfied or as active mandatory requirements; "
                "resolve their activation policy where the claim assertion depends on them."
            )
            self._add_check(
                checks,
                blockers,
                key="conditional_requirement_applicability",
                label="Conditional evidence applicability",
                passed=False,
                required=False,
                status="CONDITION_UNRESOLVED",
                detail=(
                    "Conditional requirements lack an explicit activation decision: " + labels + ". "
                    "The gate preserves this as unresolved rather than inferring applicability from record absence."
                ),
                source="REQUIREMENT_POLICY",
            )

        missing_required_raw = tuple(getattr(evidence, "missing_required", ()) or ())
        missing_count_raw = int(
            getattr(evidence, "missing_required_requirement_count", 0) or 0
        )
        metric_alternative_resolution = self._resolve_required_metric_alternatives(
            evidence=evidence,
            requirement_profile=requirement_profile,
            requirement_decisions=requirement_decisions,
            claim_type=specification.claim_type,
            missing_required=missing_required_raw,
            missing_count=missing_count_raw,
        )
        proof_alternative_resolution = self._resolve_required_proof_alternatives(
            evidence=evidence,
            requirement_profile=requirement_profile,
            requirement_decisions=requirement_decisions,
            claim_type=specification.claim_type,
            # A requirement already resolved by the legacy, explicitly approved
            # metric path must not receive duplicate credit from a second resolver.
            missing_required=metric_alternative_resolution["remaining_missing"],
            missing_count=metric_alternative_resolution["effective_missing_count"],
            excluded_targets=set(metric_alternative_resolution["resolved_requirements"]),
        )
        resolved_metric_requirements = set(
            metric_alternative_resolution["resolved_requirements"].keys()
        )
        resolved_proof_requirements = set(
            proof_alternative_resolution["resolved_targets"]
        )
        resolved_requirements = resolved_metric_requirements | resolved_proof_requirements
        missing_required = tuple(
            value for value in missing_required_raw
            if canonical_evidence_type(value) not in resolved_requirements
        )
        missing_count = int(proof_alternative_resolution["effective_missing_count"])
        resolved_metric_count = (
            int(metric_alternative_resolution["resolved_count"])
            + int(proof_alternative_resolution["resolved_count"])
        )
        # This flag is consumed by the coverage calculation below even when the
        # materialization reports no missing requirements. Initialize it on every
        # execution path; a clean requirement state must not raise UnboundLocalError.
        alternative_applied = resolved_metric_count > 0

        proof_alternatives_applied = int(proof_alternative_resolution["resolved_count"]) > 0
        alternative_applied = alternative_applied or proof_alternatives_applied

        metric_rejected = tuple(metric_alternative_resolution["rejected_candidates"])
        proof_rejected = tuple(proof_alternative_resolution["rejected_candidates"])
        if metric_alternative_resolution["reported_missing"] or missing_count_raw or proof_alternative_resolution["reported_missing"]:
            details = []
            if metric_alternative_resolution["resolved_requirements"]:
                details.append(
                    "Approved source metrics applied: "
                    + ", ".join(
                        f"{requirement} via {metric_key}"
                        for requirement, metric_key in sorted(metric_alternative_resolution["resolved_requirements"].items())
                    )
                    + "."
                )
            if proof_alternative_resolution["resolved_group_targets"]:
                details.append(
                    "Approved source-native proof groups applied: "
                    + ", ".join(sorted(proof_alternative_resolution["resolved_group_targets"]))
                    + "."
                )
            combined_rejected = tuple(dict.fromkeys((*metric_rejected, *proof_rejected)))
            if combined_rejected:
                details.append("Rejected candidates: " + "; ".join(combined_rejected) + ".")
                warnings.append(
                    "One or more governed evidence alternatives did not satisfy the canonical requirement contract; "
                    "those candidates were not counted as satisfying required evidence."
                )
            if not details:
                details.append(
                    "No approved requirement-level alternative was materialized. "
                    "Raw required evidence remains authoritative unless the canonical claim requirement explicitly permits an alternative."
                )
            self._add_check(
                checks,
                blockers,
                key="required_evidence_alternative_resolution",
                label="Governed evidence alternatives",
                passed=alternative_applied,
                required=False,
                status=(
                    "APPROVED_ALTERNATIVES_APPLIED" if alternative_applied
                    else "ALTERNATIVE_CANDIDATES_REJECTED" if combined_rejected
                    else "NO_APPROVED_ALTERNATIVES"
                ),
                detail=" ".join(details),
                source="REQUIREMENT_POLICY",
            )

        remaining_missing_labels = list(proof_alternative_resolution["remaining_missing"])
        unidentified_missing_count = int(proof_alternative_resolution["unidentified_missing_count"])
        missing_description_parts = remaining_missing_labels[:]
        if unidentified_missing_count:
            missing_description_parts.append(
                f"{unidentified_missing_count} additional unresolved requirement(s)"
            )
        missing_detail = ", ".join(missing_description_parts) or str(missing_count)

        self._add_check(
            checks,
            blockers,
            key="required_evidence",
            label="Required evidence",
            passed=(missing_count == 0),
            detail=(
                "All required evidence obligations are satisfied under the active requirement policy."
                if missing_count == 0
                else f"Missing required evidence after governed alternative resolution: {missing_detail}."
            ),
            source="EVIDENCE_REGISTRY",
        )
        if missing_count:
            required_actions.append("Resolve missing required evidence or provide an approved, claim-specific alternative that satisfies the requirement contract.")

        matched_raw = int(getattr(evidence, "matched_required_requirement_count", 0) or 0)
        required_count = int(getattr(evidence, "required_requirement_count", 0) or 0)
        effective_required_denominator = max(required_count, missing_count_raw, matched_raw + missing_count_raw)
        matched = min(effective_required_denominator, matched_raw + resolved_metric_count) if effective_required_denominator else matched_raw + resolved_metric_count
        if required_count:
            self._add_check(
                checks,
                blockers,
                key="required_requirement_matching",
                label="Required requirement matching",
                passed=(matched >= required_count and missing_count == 0),
                detail=(
                    f"{matched}/{required_count} required requirements matched; "
                    f"{resolved_metric_count} explicitly approved source-metric alternative(s) applied."
                ),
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
        if alternative_applied and effective_required_denominator > 0:
            # Recompute the lower bound after adding only specifically resolved
            # obligations. The original materialized coverage may predate these
            # alternatives; a generic Registry population ratio never grants credit.
            alternative_coverage = min(1.0, matched / effective_required_denominator)
            if observed_coverage is None:
                observed_coverage = alternative_coverage
            else:
                try:
                    observed_coverage = max(float(observed_coverage), alternative_coverage)
                except (TypeError, ValueError):
                    observed_coverage = alternative_coverage
        if minimum_coverage is not None:
            active_required_count = max(
                required_count,
                effective_required_denominator if alternative_applied else missing_count,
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
                evidence, {"UNKNOWN", "UNRESOLVED", "AMBIGUOUS"},
                ignored_requirements=resolved_requirements,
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
                evidence, {"UNOBSERVABLE", "NOT_OBSERVABLE"},
                ignored_requirements=resolved_requirements,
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
                evidence, {"STALE", "EXPIRED"},
                ignored_requirements=resolved_requirements,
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

        # One shared requirement-policy evaluator is authoritative across the
        # claim profile, materialization snapshot and lifecycle authorization.
        # Template vocabulary alone cannot make authority a universal gate.
        specification = claim.specification
        authority_model = getattr(specification, "authority_model", None)
        authority_decision = resolve_authority_requirement(
            authority_model,
            getattr(specification, "evidence_requirements", None),
            getattr(specification, "sufficiency_rules", None),
        )
        snapshot_policy_version = str(
            authority_materialization.get("requirement_policy_version") or ""
        )
        snapshot_ontology_version = str(
            authority_materialization.get("authority_ontology_version") or ""
        )

        if snapshot_policy_version != REQUIREMENT_POLICY_VERSION or snapshot_ontology_version != AUTHORITY_ONTOLOGY_VERSION:
            self._add_check(
                checks,
                blockers,
                key="requirement_policy_freshness",
                label="Canonical requirement policy snapshot",
                passed=False,
                required=True,
                status="STALE_POLICY_SNAPSHOT",
                detail=(
                    "The snapshot was evaluated under a different or unknown requirement-policy "
                    "version. Refresh the canonical materialization before lifecycle authorization. "
                    f"Snapshot policy: {snapshot_policy_version or 'NOT RECORDED'}; "
                    f"current policy: {REQUIREMENT_POLICY_VERSION}; "
                    f"snapshot authority ontology: {snapshot_ontology_version or 'NOT RECORDED'}; "
                    f"current authority ontology: {AUTHORITY_ONTOLOGY_VERSION}."
                ),
                source="REQUIREMENT_POLICY",
            )
            required_actions.append("Refresh the canonical claim snapshot under the current requirement policy.")
        elif authority_decision.required is None:
            self._add_check(
                checks,
                blockers,
                key="authority_basis",
                label="Authority applicability",
                passed=False,
                required=True,
                status=authority_decision.state,
                detail=authority_decision.reason,
                source=authority_decision.source,
            )
            required_actions.append("Resolve the conflicting or unresolved authority requirement policy.")
        elif authority_decision.required is False:
            # The authority vocabulary may still be useful context, but absence
            # of a basis cannot block a claim whose current requirement profile
            # does not activate authority. This is an evaluated policy result,
            # not an inferred positive authority assertion.
            self._add_check(
                checks,
                blockers,
                key="authority_basis",
                label="Authority basis",
                passed=True,
                required=False,
                status=(
                    "CONDITIONAL_NOT_ACTIVATED"
                    if authority_decision.applicability == "CONDITIONAL"
                    else "NOT_APPLICABLE"
                ),
                detail=authority_decision.reason,
                source=authority_decision.source,
            )
        else:
            authority_status = self._authority_materialization_status(
                governance_metadata
            )
            passed = authority_status in {
                "MATERIALIZED",
                "ESTABLISHED",
                "COMPLETED",
                "SATISFIED",
                "CANONICAL_SUPPLIED",
            }
            # An explicit partial/conflicted authority state is never silently
            # downgraded merely because a source uses an alias label.
            self._add_check(
                checks,
                blockers,
                key="authority_basis",
                label="Authority basis",
                passed=passed,
                required=True,
                status=authority_status or "UNESTABLISHED",
                detail=(
                    f"{authority_decision.reason} Authority materialization status: "
                    f"{authority_status or 'NOT RESOLVED'}."
                ),
                source="GOVERNANCE",
            )
            if not passed:
                required_actions.append(
                    "Materialize the source-specific authority basis using an approved native-terminology mapping where applicable."
                )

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
        *,
        ignored_requirements: set[str] | None = None,
    ) -> tuple[str, ...]:
        raw = getattr(evidence, "requirement_status", {}) or {}
        hits: list[str] = []
        ignored = {canonical_evidence_type(item) for item in (ignored_requirements or set())}
        if isinstance(raw, Mapping):
            for requirement, status in raw.items():
                if canonical_evidence_type(requirement) in ignored:
                    continue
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
