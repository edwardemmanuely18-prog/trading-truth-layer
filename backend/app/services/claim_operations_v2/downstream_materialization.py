from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Mapping, Sequence

from .trust_intelligence_claim_engine import TrustIntelligenceClaimEngine
from .claim_intelligence_engine import ClaimIntelligenceEngine
from .claim_evidence_intelligence import merge_downstream_claim_finding_candidates
from .claim_intelligence_profiles import get_claim_intelligence_profile
from .models import (
    AnalyticsState,
    ClaimFindingsState,
    EvidenceStateSummary,
    GovernanceHistoryState,
    GovernanceState,
    ObservedEvidenceScope,
    PerformanceStateSummary,
    PublicTrustState,
    RelationshipState,
    VerificationStateSummary,
)


@dataclass(frozen=True, slots=True)
class DownstreamMaterializationResult:
    """Materialized institutional downstream state for one canonical claim."""

    findings: ClaimFindingsState
    claim_intelligence: Mapping[str, Any]
    governance: GovernanceState
    relationships: RelationshipState
    public_trust: PublicTrustState
    governance_history: GovernanceHistoryState
    trust_intelligence: Mapping[str, Any]
    metadata: Mapping[str, Any]


class DownstreamMaterializationService:
    """
    Materializes institutional downstream read-state from canonical inputs.

    This service does not replace subsystem authorities. Evidence Registry owns
    evidence truth, TPS owns performance, and TVS owns verification. These
    projections only interpret those already-materialized outputs into the
    first-class UCS downstream state domains.
    """

    VERSION = "2.0"

    # TPS is intentionally applicable only to claim types whose canonical
    # materialization contract declares TPS-backed performance state.
    TPS_APPLICABLE_CLAIM_TYPES = {
        "TRADING",
        "RISK",
        "FINANCIAL",
        "TRUST_INTELLIGENCE",
    }

    def materialize(
        self,
        *,
        claim: Any,
        evidence: EvidenceStateSummary,
        performance: PerformanceStateSummary,
        verification: VerificationStateSummary,
        analytics: AnalyticsState,
        observed_scope: ObservedEvidenceScope,
        governance_metadata: Mapping[str, Any],
        trust_intelligence: Mapping[str, Any] | None = None,
        evidence_reasoning_context: Any | None = None,
        temporal_state: Any | None = None,
        normalized_calculation_context: Any | None = None,
        authoring_contract: Mapping[str, Any] | None = None,
        snapshot_id: str,
        generated_at: str,
    ) -> DownstreamMaterializationResult:
        intelligence = ClaimIntelligenceEngine.compose(
            claim=claim,
            evidence=evidence,
            performance=performance,
            verification=verification,
            analytics=analytics,
            observed_scope=observed_scope,
            evidence_reasoning_context=evidence_reasoning_context,
            temporal_state=temporal_state,
            normalized_calculation_context=normalized_calculation_context,
            authoring_contract=authoring_contract,
            snapshot_id=snapshot_id,
        )

        # Preserve canonical Plane A precedence at the Plane B downstream
        # boundary. This also protects legacy/stale CIL payloads from
        # overwriting the authored question with profile/default wording.
        specification = self._read(
            claim,
            "specification",
        )
        # The upgraded CIL result owns explicit canonical/submitted/effective
        # question fields. Keep the legacy alias canonical as well; do not let
        # a stored claim specification or authoring payload overwrite it.
        canonical_institutional_question = (
            self._read(intelligence, "canonical_institutional_question")
            or self._read(
                self._read(intelligence, "claim_evidence_intelligence"),
                "questions",
            )
        )
        if isinstance(canonical_institutional_question, Mapping):
            canonical_institutional_question = canonical_institutional_question.get("canonical_question")
        canonical_institutional_question = (
            str(canonical_institutional_question).strip()
            if canonical_institutional_question is not None else ""
        ) or str(self._read(specification, "institutional_question", default="") or "").strip()
        if canonical_institutional_question:
            intelligence = dict(intelligence)
            intelligence["institutional_question"] = canonical_institutional_question

        findings = self._findings(
            claim=claim,
            evidence=evidence,
            performance=performance,
            verification=verification,
            governance_metadata=governance_metadata,
            analytics=analytics,
            generated_at=generated_at,
            intelligence=intelligence,
        )
        # Claim-type rules can append risk/control narratives after the first CIL
        # composition pass. Project those final outputs into CEI as review-required
        # candidates, retaining the independent support and trust-driver gates.
        intelligence = dict(intelligence)
        final_risks = self._read(findings, "observed_risks", default=()) or ()
        final_controls = self._read(findings, "observed_controls", default=()) or ()
        intelligence["observed_risks"] = tuple(final_risks)
        intelligence["observed_controls"] = tuple(final_controls)
        cei_payload = intelligence.get("claim_evidence_intelligence")
        if isinstance(cei_payload, Mapping):
            intelligence["claim_evidence_intelligence"] = merge_downstream_claim_finding_candidates(
                cei_payload,
                observed_risks=final_risks,
                observed_controls=final_controls,
            )
        governance = self._governance(
            claim=claim,
            governance_metadata=governance_metadata,
            snapshot_id=snapshot_id,
            generated_at=generated_at,
        )
        relationships = self._relationships(
            claim=claim,
            evidence=evidence,
            performance=performance,
            verification=verification,
            governance_metadata=governance_metadata,
            observed_scope=observed_scope,
            generated_at=generated_at,
            intelligence=intelligence,
        )
        public_trust = self._public_trust(
            claim=claim,
            verification=verification,
            governance_metadata=governance_metadata,
            generated_at=generated_at,
            intelligence=intelligence,
        )
        governance_history = self._governance_history(
            governance_metadata=governance_metadata,
            generated_at=generated_at,
        )
        trust_intelligence_state = self._trust_intelligence(
            supplied=trust_intelligence,
            claim=claim,
            evidence=evidence,
            performance=performance,
            verification=verification,
            analytics=analytics,
            observed_scope=observed_scope,
            findings=findings,
            generated_at=generated_at,
        )

        return DownstreamMaterializationResult(
            findings=findings,
            claim_intelligence=dict(intelligence),
            governance=governance,
            relationships=relationships,
            public_trust=public_trust,
            governance_history=governance_history,
            trust_intelligence=trust_intelligence_state,
            metadata={
                "version": self.VERSION,
                "snapshot_id": snapshot_id,
                "generated_at": generated_at,
                "domains": [
                    "findings",
                    "governance",
                    "relationships",
                    "public_trust",
                    "governance_history",
                    "trust_intelligence",
                ],
                "domain_statuses": {
                    "governance": governance.materialization_status,
                    "relationships": relationships.materialization_status,
                    "public_trust": public_trust.materialization_status,
                    "governance_history": governance_history.materialization_status,
                    "trust_intelligence": trust_intelligence_state.get("materialization_status"),
                "claim_intelligence": "MATERIALIZED",
                },
            },
        )

    @staticmethod
    def _read(obj: Any, *names: str, default: Any = None) -> Any:
        for name in names:
            if isinstance(obj, Mapping):
                value = obj.get(name)
            else:
                value = getattr(obj, name, None)
            if value is not None:
                return value
        return default

    @classmethod
    def _tuple(cls, value: Any) -> tuple[Any, ...]:
        if value is None:
            return ()
        if isinstance(value, (list, tuple, set)):
            return tuple(value)
        return (value,)

    @classmethod
    def _requirements(cls, claim: Any) -> tuple[Any, ...]:
        specification = cls._read(claim, "specification")
        profile = cls._read(specification, "evidence_requirements")
        requirements = cls._read(profile, "requirements", default=())
        return tuple(requirements or ())

    @classmethod
    def _claim_consumers(cls, claim: Any) -> tuple[str, ...]:
        specification = cls._read(claim, "specification")
        consumers = cls._read(specification, "consumers")
        values = cls._read(consumers, "intended_consumers", default=())
        return tuple(str(v) for v in (values or ()) if v is not None)

    @classmethod
    def _primary_outputs(cls, claim: Any) -> tuple[str, ...]:
        specification = cls._read(claim, "specification")
        output_profile = cls._read(specification, "output_profile")
        values = cls._read(output_profile, "primary_outputs", default=())
        return tuple(str(v) for v in (values or ()) if v is not None)

    @classmethod
    def _findings(
        cls,
        *,
        claim: Any,
        evidence: EvidenceStateSummary,
        performance: PerformanceStateSummary,
        verification: VerificationStateSummary,
        governance_metadata: Mapping[str, Any],
        analytics: AnalyticsState,
        generated_at: str,
        intelligence: Mapping[str, Any] | None = None,
    ) -> ClaimFindingsState:
        """
        Materialize findings for exactly one canonical claim/version.

        The ClaimFindingsState envelope is common across TTL, but the contents
        are claim-type specific. Findings are generated only from:
          1. explicit authored findings supplied for this claim;
          2. evidence belonging to this claim type;
          3. outputs owned by the applicable subsystem; and
          4. actual verification/evidence limitations.

        Empty fields remain empty when there is no supported observation.
        No generic statement is inserted merely to make the UI look complete.
        """
        explicit = (
            governance_metadata.get("findings")
            if isinstance(governance_metadata, Mapping)
            else None
        )
        payload = (
            dict(explicit)
            if isinstance(explicit, Mapping)
            else {}
        )

        key_findings = [
            str(v)
            for v in cls._tuple(payload.get("key_findings"))
        ]
        strengths = [
            str(v)
            for v in cls._tuple(payload.get("strengths"))
        ]
        weaknesses = [
            str(v)
            for v in cls._tuple(payload.get("weaknesses"))
        ]
        observed_risks = [
            str(v)
            for v in cls._tuple(payload.get("observed_risks"))
        ]
        observed_controls = [
            str(v)
            for v in cls._tuple(payload.get("observed_controls"))
        ]
        recommendations = [
            str(v)
            for v in cls._tuple(payload.get("recommendations"))
        ]

        specification = cls._read(claim, "specification")
        claim_type = cls._read(specification, "claim_type")
        claim_type_value = str(
            cls._read(
                claim_type,
                "value",
                default=claim_type,
            )
            or ""
        ).upper()

        profile = get_claim_intelligence_profile(claim_type_value)

        # Automatic findings must describe only evidence that crossed the current
        # claim's strict eligibility boundary. Registered/mapped candidates remain
        # available in the separate evidence summary, but must not be described as
        # observations that this claim actually establishes.
        evidence_counts = {
            str(key).strip().lower().replace("-", "_"): int(value or 0)
            for key, value in (evidence.eligible_evidence_type_counts or {}).items()
        }

        def matches_type(actual: str, expected: str) -> bool:
            actual_key = actual.strip().lower().replace("-", "_")
            expected_key = expected.strip().lower().replace("-", "_")
            return actual_key == expected_key or actual_key.startswith(expected_key + "_")

        def count_for(*names: str) -> int:
            return sum(
                count for actual, count in evidence_counts.items()
                if count > 0 and any(matches_type(actual, name) for name in names)
            )

        def present_for(*names: str) -> tuple[str, ...]:
            return tuple(
                sorted(
                    actual for actual, count in evidence_counts.items()
                    if count > 0 and any(matches_type(actual, name) for name in names)
                )
            )

        # Only evidence classes explicitly relevant to this claim type can
        # produce automatic claim findings.
        domain_map: dict[str, tuple[str, ...]] = {
            "IDENTITY": (
                "user", "broker", "account", "authentication", "ownership",
            ),
            "INFRASTRUCTURE": (
                "terminal", "server", "gateway", "session",
                "authentication", "connection", "endpoint",
            ),
            "FINANCIAL": (
                "cash_balance", "cash_transfer", "settlement_instruction",
                "settlement_confirmation", "custody_holding", "funding_event",
                "collateral", "payment", "bank_statement",
            ),
            "TRADING": (
                "trade", "order", "execution", "position", "price",
                "quote", "market_data",
            ),
            "RISK": (
                "position", "margin", "equity", "balance", "buying_power",
                "collateral", "order", "trade",
            ),
            "GOVERNANCE": (
                "audit_event", "configuration", "authentication", "session",
                "connection", "endpoint", "gateway", "terminal",
                "order", "execution", "trade", "deal", "position",
                "approval_record", "policy_record", "decision_record",
                "workflow_record", "control_record",
            ),
            "DUE_DILIGENCE": (
                "claim", "evidence_record", "verification_result", "audit_event",
            ),
            "TRANSPARENCY": (
                "evidence_record", "audit_event", "registry_snapshot",
                "verification_artifact",
            ),
            "INTEGRITY": (
                "evidence_record", "provenance", "hash",
                "integrity_scan", "evidence_graph",
            ),
            "COMPLIANCE": (
                "identity", "authorization", "jurisdiction",
                "compliance_record",
            ),
            "REPUTATION": (
                "review", "reference", "counterparty_record",
                "external_validation",
            ),
            "TRUST_INTELLIGENCE": (
                "identity_claim", "infrastructure_claim", "financial_claim",
                "trading_claim", "risk_claim", "governance_claim",
                "due_diligence_claim", "transparency_claim", "integrity_claim",
                "compliance_claim", "reputation_claim",
            ),
        }

        relevant_types = domain_map.get(
            claim_type_value,
            (),
        )
        observed_relevant_types = present_for(
            *relevant_types,
        )

        if observed_relevant_types:
            key_findings.append(
                "Eligible claim-specific evidence composition: "
                + "; ".join(
                    f"{item.replace('_', ' ')} ({evidence_counts.get(item, 0):,})"
                    for item in observed_relevant_types
                )
                + ". Counts include only Registry objects that passed this claim version's eligibility boundary."
            )

        # --------------------------------------------------------------
        # Claim-type-specific findings.
        # --------------------------------------------------------------
        if claim_type_value == "IDENTITY":
            computed = tuple(
                key
                for key, state in (
                    analytics.domain_output_states or {}
                ).items()
                if str(state).upper() == "COMPUTED"
                and key in {
                    "subjects",
                    "accounts",
                    "ownership",
                    "authority",
                    "account_scope",
                    "account_operating_state",
                }
            )
            if computed:
                key_findings.append(
                    "Identity analytics are computed for: "
                    + ", ".join(sorted(computed))
                    + "."
                )
                observed_controls.append(
                    "Identity-domain analytical checks are computed within the claim scope."
                )

        elif claim_type_value == "INFRASTRUCTURE":
            if count_for(
                "gateway",
                "session",
                "connection",
                "authentication",
            ):
                observed_controls.append(
                    "Infrastructure connectivity and authentication evidence is observed "
                    "within the claim scope."
                )
            if count_for("terminal", "server"):
                key_findings.append(
                    "Trading-environment infrastructure evidence is present within the claim scope."
                )

        elif claim_type_value == "FINANCIAL":
            if count_for(
                "cash_balance",
                "cash_transfer",
                "funding_event",
                "bank_statement",
            ):
                key_findings.append(
                    "Financial evidence covering capital, funding, or cash-state activity "
                    "is materialized for this claim scope."
                )
            if count_for(
                "settlement_confirmation",
                "custody_holding",
                "collateral",
            ):
                observed_controls.append(
                    "Settlement, custody, or collateral evidence is observed."
                )

        elif claim_type_value == "TRADING":
            # Claim Intelligence is the canonical claim-level synthesis for
            # trading observations. Do not duplicate its strengths here or
            # convert ordinary order/execution evidence into controls.
            if not intelligence and performance.available and performance.trade_count is not None:
                key_findings.append(
                    f"TPS performance population contains {performance.trade_count:,} claim-scoped trades."
                )
            if not intelligence and performance.available and performance.max_drawdown is not None and performance.max_drawdown > 0:
                observed_risks.append(
                    f"Observed maximum drawdown is {performance.max_drawdown:,.2f}."
                )

        elif claim_type_value == "RISK":
            if (
                performance.available
                and performance.max_drawdown is not None
                and performance.max_drawdown > 0
            ):
                observed_risks.append(
                    f"Observed maximum drawdown is {performance.max_drawdown:,.2f}."
                )
            if (
                performance.available
                and performance.volatility is not None
            ):
                key_findings.append(
                    f"Observed performance volatility is {performance.volatility:.2f}."
                )

            # Ordinary position / margin / buying-power / collateral records are
            # analytical evidence, not governed controls. Only explicit control
            # or policy records may populate Observed Controls.
            explicit_control_types = (
                "risk_limit",
                "limit_record",
                "control_record",
                "governed_control",
                "control_evidence",
                "policy_record",
                "risk_policy",
            )
            explicit_control_count = count_for(*explicit_control_types)
            if explicit_control_count:
                observed_controls.append(
                    "Explicit governed Risk control evidence is materialized for "
                    f"{explicit_control_count:,} claim-scoped record(s) across: "
                    + ", ".join(
                        label.replace("_", " ").title()
                        for label in explicit_control_types
                        if count_for(label)
                    )
                    + "."
                )

        elif claim_type_value == "GOVERNANCE":
            if count_for(
                "configuration",
                "authentication",
                "session",
                "connection",
                "endpoint",
                "gateway",
                "terminal",
            ):
                observed_controls.append(
                    "Governance control-perimeter evidence covering configuration, "
                    "access, sessions, connectivity, endpoints, gateways, or the "
                    "trading environment is present within the claim scope."
                )

            if count_for(
                "order",
                "execution",
                "trade",
                "deal",
                "position",
            ):
                observed_controls.append(
                    "Governed activity evidence covering orders, executions, trades, "
                    "deals, or resulting positions is present within the claim scope."
                )

            if count_for(
                "audit_event",
                "approval_record",
                "policy_record",
                "decision_record",
                "workflow_record",
                "control_record",
            ):
                key_findings.append(
                    "Governance control records are available for this claim scope."
                )

            computed = tuple(
                key
                for key, state in (
                    analytics.domain_output_states or {}
                ).items()
                if str(state).upper() == "COMPUTED"
                and key in {
                    "audit_event_count",
                    "configuration_count",
                    "authentication_count",
                    "session_count",
                    "connection_count",
                    "endpoint_count",
                    "gateway_count",
                    "terminal_count",
                    "order_count",
                    "execution_count",
                    "trade_count",
                    "deal_count",
                    "position_count",
                    "policy_count",
                    "approval_count",
                    "decision_count",
                    "workflow_count",
                    "control_count",
                    "control_perimeter_class_count",
                    "governed_activity_count",
                    "governance_control_record_count",
                    "governance_evidence_class_count",
                    "audit_source_verified_count",
                }
            )
            if computed:
                key_findings.append(
                    "Governance analytics are computed for: "
                    + ", ".join(sorted(computed))
                    + "."
                )

            governed_activity = analytics.domain_outputs.get(
                "governed_activity_count"
            )
            if isinstance(governed_activity, (int, float)) and governed_activity > 0:
                observed_controls.append(
                    f"DAS identified {int(governed_activity):,} governed-activity evidence objects "
                    "within the claim scope."
                )

            audit_count = analytics.domain_outputs.get("audit_event_count")
            audit_verified = analytics.domain_outputs.get(
                "audit_source_verified_count"
            )
            if (
                isinstance(audit_count, (int, float))
                and audit_count > 0
                and (
                    not isinstance(audit_verified, (int, float))
                    or audit_verified == 0
                )
            ):
                weaknesses.append(
                    "Audit events are present, but no source-originated Desktop/Gateway "
                    "audit-event semantics are currently verified."
                )

        elif claim_type_value == "DUE_DILIGENCE":
            if verification.available:
                key_findings.append(
                    "The claim has a materialized TVS verification result available "
                    "for institutional review."
                )
            if count_for(
                "evidence_record",
                "verification_result",
                "audit_event",
            ):
                observed_controls.append(
                    "Due-diligence supporting records are present in the claim scope."
                )

        elif claim_type_value == "TRANSPARENCY":
            if evidence.evidence_count:
                key_findings.append(
                    f"Transparency review covers {evidence.evidence_count:,} "
                    f"claim-scoped evidence objects across "
                    f"{evidence.evidence_type_count} evidence classes."
                )
            if evidence.coverage_ratio is not None:
                coverage = float(evidence.coverage_ratio)
                if coverage >= 0.80:
                    strengths.append(
                        f"Claim-scoped evidence coverage is {coverage:.1%}."
                    )
                elif coverage < 0.80:
                    weaknesses.append(
                        f"Claim-scoped evidence coverage is {coverage:.1%}, below the "
                        "defined 80% observation threshold."
                    )
            if count_for("audit_event", "registry_snapshot", "verification_artifact"):
                observed_controls.append(
                    "Traceability and disclosure-supporting records are present in the claim scope."
                )

        elif claim_type_value == "INTEGRITY":
            if evidence.conflicts:
                observed_risks.append(
                    f"{len(evidence.conflicts)} evidence conflict(s) remain recorded "
                    "for this claim."
                )
                recommendations.append(
                    "Resolve the recorded evidence conflicts before relying on the claim "
                    "for higher-assurance institutional decisions."
                )
            elif count_for(
                "provenance",
                "hash",
                "integrity_scan",
                "evidence_graph",
            ):
                observed_controls.append(
                    "Integrity/provenance evidence is present within the claim scope."
                )
                strengths.append(
                    "Integrity-supporting provenance or hash evidence is materially present."
                )

        elif claim_type_value == "COMPLIANCE":
            if count_for(
                "authorization",
                "jurisdiction",
                "compliance_record",
            ):
                key_findings.append(
                    "Compliance-relevant authorization, jurisdiction, or regulatory "
                    "records are present in the claim scope."
                )
                observed_controls.append(
                    "Compliance-supporting control records are present."
                )

        elif claim_type_value == "REPUTATION":
            if count_for(
                "review",
                "reference",
                "counterparty_record",
                "external_validation",
            ):
                key_findings.append(
                    "Independent reputation or external-validation records are "
                    "present in the claim scope."
                )
                observed_controls.append(
                    "Independent review/reference evidence is present within the claim scope."
                )

        elif claim_type_value == "TRUST_INTELLIGENCE":
            # TI is a synthesis domain. Never convert lower-pillar raw evidence
            # or TPS/TVS metrics into a second trading finding.
            ti_payload = (
                governance_metadata.get("trust_intelligence")
                if isinstance(governance_metadata, Mapping)
                else None
            )
            if isinstance(ti_payload, Mapping) and ti_payload:
                key_findings.append(
                    "Trust Intelligence output is explicitly supplied for this claim version."
                )
            else:
                weaknesses.append(
                    "No canonical Trust Intelligence output was supplied for this claim "
                    "version; trust synthesis is not established."
                )
                recommendations.append(
                    "Supply the canonical lower-pillar claim inputs required for Trust Intelligence "
                    "before using this claim for institutional trust synthesis."
                )

        # --------------------------------------------------------------
        # Universal claim-scoped deficiency observations.
        # --------------------------------------------------------------
        if evidence.missing_required:
            missing = ", ".join(
                cls._display(v)
                for v in evidence.missing_required
            )
            weaknesses.append(
                "Required evidence remains missing: "
                + missing
                + "."
            )
            recommendations.append(
                "Provide the missing required evidence before relying on this claim "
                "for higher-assurance institutional decisions."
            )

        source_metric_limitation_text: str | None = None
        metric_inventory = analytics.source_metric_inventory if isinstance(analytics.source_metric_inventory, Mapping) else {}
        metric_summary = metric_inventory.get("summary", {}) if isinstance(metric_inventory, Mapping) else {}
        if isinstance(metric_summary, Mapping):
            metric_total = metric_summary.get("source_metric_records")
            metric_eligible = metric_summary.get("eligible_supporting")
            metric_candidates = metric_summary.get("unmapped_candidates")
            metric_excluded = metric_summary.get("mapped_but_excluded")
            try:
                metric_total_num = int(metric_total) if metric_total is not None else None
                metric_eligible_num = int(metric_eligible) if metric_eligible is not None else None
                metric_candidates_num = int(metric_candidates) if metric_candidates is not None else None
                metric_excluded_num = int(metric_excluded) if metric_excluded is not None else None
            except (TypeError, ValueError):
                metric_total_num = metric_eligible_num = metric_candidates_num = metric_excluded_num = None
            if metric_total_num is not None and metric_total_num > 0 and metric_eligible_num == 0:
                metric_parts = [f"{metric_total_num:,} source-reported metric record(s) inventoried"]
                if metric_candidates_num is not None:
                    metric_parts.append(f"{metric_candidates_num:,} unmapped or applicability candidates")
                if metric_excluded_num is not None:
                    metric_parts.append(f"{metric_excluded_num:,} mapped-but-excluded record(s)")
                source_metric_limitation_text = (
                    "Source-metric applicability limitation: " + "; ".join(metric_parts)
                    + "; none currently meet the approved mapping, claim-applicability, eligibility, numeric-value and quantity-dimension requirements for supporting inputs."
                )
                weaknesses.append(source_metric_limitation_text)
                recommendations.append(
                    "Reconcile source-native keys, adapter/schema identity, methodology, measurement period, quantity dimension and approved claim-type applicability before expecting source metrics to affect TVS, governed findings or analytical series."
                )

        if evidence.conflicts and claim_type_value != "INTEGRITY":
            observed_risks.append(
                f"{len(evidence.conflicts)} evidence conflict(s) remain recorded for this claim."
            )
            recommendations.append(
                "Review and reconcile the recorded evidence conflicts before higher-assurance reliance."
            )

        # --------------------------------------------------------------
        # Actual TVS limitation state.
        # --------------------------------------------------------------
        verification_state = str(
            verification.verification_state or ""
        ).upper()
        verification_band = str(
            verification.verification_band or ""
        ).upper()

        verification_limited = (
            verification.available
            and (
                verification_state in {
                    "INCONCLUSIVE",
                    "BLOCKED",
                    "CONTEXT_INCOMPLETE",
                    "V2_SCORE_LIMITED",
                }
                or verification_band in {
                    "LIMITED",
                    "DEVELOPING",
                    "INSUFFICIENT",
                    "INCONCLUSIVE",
                }
            )
        )

        if verification_limited:
            limitations_text = (
                verification.verification_band
                or verification.verification_state
                or "limited verification state"
            )
            weaknesses.append(
                f"TVS reports {limitations_text} for this claim."
            )
            recommendations.append(
                "Review the TVS limitations and resolve the underlying evidence or verification "
                "conditions before higher-assurance reliance."
            )

        # --------------------------------------------------------------
        # Confidence and verdict are explicit where supplied; otherwise they
        # are derived only from actual evidence/verification posture.
        # --------------------------------------------------------------
        explicit_confidence = payload.get("confidence")
        if explicit_confidence is not None:
            confidence = explicit_confidence
        elif evidence.missing_required or evidence.conflicts:
            confidence = "LIMITED"
        elif verification_limited:
            confidence = "MODERATE"
        elif verification.available:
            confidence = "HIGH"
        elif observed_relevant_types:
            confidence = "MODERATE"
        else:
            confidence = "LIMITED"

        # Due Diligence owns its institutional interpretation in DAS. When
        # the canonical DD analytics output is present, downstream findings
        # must preserve that authoritative verdict rather than replacing it
        # with the generic evidence/TVS finding heuristic.
        das_verdict = None
        if claim_type_value == "DUE_DILIGENCE":
            domain_outputs = analytics.domain_outputs or {}
            candidate = domain_outputs.get("institutional_diligence_verdict")
            if candidate is not None:
                das_verdict = str(candidate)

            blocking = domain_outputs.get("verdict_blocking_conditions")
            if isinstance(blocking, (list, tuple)) and blocking:
                weaknesses.append(
                    "Institutional diligence conditions remain open: "
                    + ", ".join(str(item) for item in blocking)
                    + "."
                )

        explicit_verdict = (
            das_verdict
            or payload.get("institutional_verdict")
            or payload.get("verdict")
        )

        if explicit_verdict:
            verdict = str(explicit_verdict)
        elif evidence.missing_required:
            verdict = "INSUFFICIENT EVIDENCE"
        elif verification_limited or evidence.conflicts:
            verdict = "SUPPORTED WITH LIMITATIONS"
        elif verification.available:
            verdict = "SUPPORTED"
        elif observed_relevant_types:
            verdict = "EVIDENCE MATERIALIZED · VERIFICATION PENDING"
        else:
            verdict = "MATERIALIZED · VERIFICATION PENDING"

        verification_impact: list[str] = []
        trust_impact: list[str] = []
        revalidation_impact: list[str] = []
        finding_records: list[Mapping[str, Any]] = []

        if source_metric_limitation_text:
            finding_records.append({
                "finding_type": "SOURCE_METRIC_APPLICABILITY_LIMITATION",
                "materiality": "MODERATE",
                "observation": source_metric_limitation_text,
                "claim_type": claim_type_value,
                "analytical_impact": ("source_metric_inputs_not_eligible",),
                "revalidation_impact": ("source_metric_mapping_or_contract_change",),
                "profile_version": "3.0",
            })
            trust_impact.append("source-reported metrics are not currently eligible supporting inputs for this claim")
            revalidation_impact.append("revalidate after approved source-metric mapping or claim applicability changes")

        if evidence.missing_required:
            finding_records.append({
                "finding_type": "REQUIRED_EVIDENCE_GAP",
                "materiality": "HIGH",
                "observation": "Required claim evidence remains missing.",
                "evidence": tuple(str(v) for v in evidence.missing_required),
                "verification_impact": ("verification_scope_limited",),
                "trust_impact": ("current_trust_state_limited",),
                "revalidation_impact": ("required_evidence_change",),
            })
            verification_impact.append("required evidence gap may limit TVS establishment")
            trust_impact.append("current trust contribution remains bounded by evidence sufficiency")
            revalidation_impact.append("revalidate when required evidence changes")

        if evidence.conflicts:
            finding_records.append({
                "finding_type": "EVIDENCE_CONFLICT",
                "materiality": "HIGH",
                "observation": "Conflicting claim-scoped evidence is present.",
                "evidence": tuple(str(v) for v in evidence.conflicts),
                "verification_impact": ("conflict_context_carried_to_tvs",),
                "trust_impact": ("trust_state_carries_unresolved_conflict",),
                "revalidation_impact": ("resolve_or_reconcile_conflict",),
            })
            verification_impact.append("evidence conflict is carried into verification context")
            trust_impact.append("unresolved conflict constrains trust contribution")
            revalidation_impact.append("reconcile or resolve conflicting evidence")

        if verification_limited:
            finding_records.append({
                "finding_type": "VERIFICATION_LIMITATION",
                "materiality": "MODERATE",
                "observation": str(verification.verification_band or verification.verification_state or "limited"),
                "verification_impact": ("verification_limited",),
                "trust_impact": ("claim_trust_state_limited",),
                "revalidation_impact": ("revalidation_review",),
            })
            verification_impact.append("TVS verification is currently limited")
            trust_impact.append("claim-level trust contribution is limited")
            revalidation_impact.append("review verification limitations before higher-assurance reliance")

        finding_records.extend(
            {
                "finding_type": "ANALYTICAL_SIGNAL",
                "materiality": "MODERATE",
                "observation": text,
                "claim_type": claim_type_value,
                "profile_version": "3.0",
            }
            for text in key_findings
        )

        affected_metrics = tuple(dict.fromkeys(
            str(name) for name in profile.analytics_families if name
        ))
        for signal in profile.finding_signals:
            if any(signal.replace("_", " ") in text.lower() for text in key_findings + weaknesses + observed_risks):
                finding_records.append({
                    "finding_type": "PROFILE_SIGNAL",
                    "materiality": "MODERATE",
                    "signal": signal,
                    "claim_type": claim_type_value,
                    "profile_version": "3.0",
                })

        intelligence = intelligence or {}
        intelligence_records = tuple(intelligence.get("finding_records") or ())
        merged_records = tuple(intelligence_records) or tuple(finding_records)
        merged_key_findings = tuple(dict.fromkeys(tuple(intelligence.get("key_findings") or ()) + tuple(key_findings)))
        merged_strengths = tuple(dict.fromkeys(tuple(intelligence.get("strengths") or ()) + tuple(strengths)))
        intelligence_limitations = tuple(
            intelligence.get("limitations") or intelligence.get("weaknesses") or ()
        )
        merged_weaknesses = tuple(dict.fromkeys(intelligence_limitations + tuple(weaknesses)))
        merged_risks = tuple(dict.fromkeys(tuple(intelligence.get("observed_risks") or ()) + tuple(observed_risks)))
        merged_controls = tuple(dict.fromkeys(tuple(intelligence.get("observed_controls") or ()) + tuple(observed_controls)))
        merged_recommendations = tuple(dict.fromkeys(tuple(intelligence.get("recommendations") or ()) + tuple(recommendations)))
        merged_verification_impact = tuple(dict.fromkeys(tuple(intelligence.get("verification_impact") or ()) + tuple(verification_impact)))
        merged_trust_impact = tuple(dict.fromkeys(tuple(intelligence.get("trust_impact") or ()) + tuple(trust_impact)))
        merged_revalidation_impact = tuple(dict.fromkeys(tuple(intelligence.get("revalidation_impact") or ()) + tuple(revalidation_impact)))
        return ClaimFindingsState(
            claim_type=claim_type_value,
            profile_version=str(intelligence.get("profile_version") or "3.0"),
            intelligence_version=str(intelligence.get("version") or ClaimIntelligenceEngine.VERSION),
            institutional_question=(
                cls._read(
                    specification,
                    "institutional_question",
                )
                or intelligence.get("institutional_question")
            ),
            purpose=intelligence.get("purpose"),
            decision_context=intelligence.get("decision_context"),
            scope_summary=intelligence.get("scope_summary"),
            intelligence_summary=intelligence.get("intelligence_summary"),
            evidence_posture=dict(intelligence.get("evidence_posture") or {}),
            analytical_posture=dict(intelligence.get("analytical_posture") or {}),
            reasoning_posture=dict(intelligence.get("reasoning_posture") or {}),
            verification_posture=dict(intelligence.get("verification_posture") or {}),
            temporal_posture=dict(intelligence.get("temporal_posture") or {}),
            materiality_posture=dict(intelligence.get("materiality_posture") or {}),
            trust_contribution=dict(intelligence.get("trust_contribution") or {}),
            public_trust_posture=dict(intelligence.get("public_trust_posture") or {}),
            intelligence_rule_ids=tuple(intelligence.get("intelligence_rule_ids") or ()),
            intelligence_relationships=tuple(intelligence.get("relationships") or ()),
            institutional_verdict=str(intelligence.get("institutional_verdict") or verdict),
            key_findings=merged_key_findings,
            strengths=merged_strengths,
            weaknesses=merged_weaknesses,
            observed_risks=merged_risks,
            observed_controls=merged_controls,
            confidence=intelligence.get("confidence", confidence),
            recommendations=merged_recommendations,
            finding_records=merged_records,
            analytical_interpretations=tuple(
                item for item in (intelligence.get("analytical_interpretations") or ())
                if isinstance(item, Mapping)
            ),
            claim_intelligence_status=str(
                intelligence.get("claim_intelligence_status") or "MATERIALIZED"
            ),
            material_finding_count=int(intelligence.get("material_finding_count") or sum(1 for item in merged_records if str(item.get("materiality", "")).upper() in {"HIGH", "CRITICAL"})),
            affected_metrics=tuple(intelligence.get("affected_metrics") or affected_metrics),
            verification_impact=merged_verification_impact,
            trust_impact=merged_trust_impact,
            revalidation_impact=merged_revalidation_impact,
            limitations=tuple(dict.fromkeys(intelligence_limitations + tuple(weaknesses))),
            generated_at=generated_at,
        )

    @classmethod
    def _governance(cls, *, claim: Any, governance_metadata: Mapping[str, Any], snapshot_id: str, generated_at: str) -> GovernanceState:
        payload = governance_metadata.get("governance") if isinstance(governance_metadata, Mapping) else None
        payload = payload if isinstance(payload, Mapping) else {}
        supplied_present = isinstance(governance_metadata, Mapping) and isinstance(
            governance_metadata.get("governance"), Mapping
        )
        has_payload_records = any(
            cls._tuple(payload.get(key)) or payload.get(key) is not None
            for key in (
                "claim_graph", "lineage", "audit", "network", "exposure", "publication"
            )
        )
        materialization_status = (
            "MATERIALIZED" if has_payload_records else
            "CANONICAL_CLAIM_CONTEXT" if cls._read(payload, "lifecycle") is not None or cls._read(payload, "version") is not None else
            "MATERIALIZED_EMPTY" if supplied_present else
            "NOT_MATERIALIZED"
        )
        return GovernanceState(
            materialization_status=materialization_status,
            lifecycle=cls._read(payload, "lifecycle"),
            version=cls._read(payload, "version"),
            claim_graph=tuple(cls._tuple(payload.get("claim_graph"))),
            lineage=tuple(cls._tuple(payload.get("lineage"))),
            audit=tuple(cls._tuple(payload.get("audit"))),
            network=tuple(cls._tuple(payload.get("network"))),
            exposure=payload.get("exposure"),
            publication=payload.get("publication"),
            generated_at=generated_at,
        )


    @classmethod
    def _relationships(
        cls,
        *,
        claim: Any,
        evidence: EvidenceStateSummary,
        performance: PerformanceStateSummary,
        verification: VerificationStateSummary,
        governance_metadata: Mapping[str, Any],
        observed_scope: ObservedEvidenceScope,
        generated_at: str,
        intelligence: Mapping[str, Any] | None = None,
    ) -> RelationshipState:
        """Materialize a compact institutional relationship graph.

        Individual Registry objects are deliberately *not* graph nodes. The
        graph is semantic: evidence groups, processing domains, verification,
        CIL, downstream bounded consumers and explicit claim edges. Individual
        evidence objects remain queryable from Evidence Registry.
        """
        intelligence = intelligence or {}
        specification = cls._read(claim, "specification")
        claim_type_obj = cls._read(specification, "claim_type")
        claim_type_value = str(cls._read(claim_type_obj, "value", default=claim_type_obj) or "").upper()
        profile = get_claim_intelligence_profile(claim_type_value)
        consumers = cls._claim_consumers(claim)
        requirements = cls._requirements(claim)

        explicit = isinstance(governance_metadata, Mapping) and isinstance(
            governance_metadata.get("relationships"), Mapping
        )
        payload = dict(governance_metadata.get("relationships")) if explicit else {}

        canonical_depends_on = tuple(
            {
                "type": str(getattr(getattr(req, "evidence_type", None), "value", getattr(req, "evidence_type", None))),
                "required": str(getattr(getattr(req, "level", None), "value", getattr(req, "level", "")) or "").upper() == "REQUIRED",
                "role": str(getattr(getattr(req, "role", None), "value", getattr(req, "role", "")) or ""),
                "source": "CANONICAL_CLAIM_DEFINITION",
            }
            for req in requirements
            if getattr(req, "evidence_type", None) is not None
        )

        supports = tuple(cls._tuple(payload.get("supports"))) if explicit else ()
        depends_on = tuple(cls._tuple(payload.get("depends_on"))) if explicit and payload.get("depends_on") else canonical_depends_on
        consumed_by = tuple(cls._tuple(payload.get("consumed_by"))) if explicit and payload.get("consumed_by") else consumers
        related_claims = tuple(cls._tuple(payload.get("related_claims"))) if explicit else ()
        certificate = cls._read(payload, "verification_certificate") if explicit else None
        certificate = certificate or getattr(verification, "certificate_id", None)
        capital_assessment = payload.get("capital_assessment") if explicit else None

        intelligence_edges = tuple(intelligence.get("relationships") or ())

        # Group observed acquisition sources into compact semantic nodes.
        provider_names = tuple(str(v) for v in (getattr(observed_scope, "provider_names", ()) or ()) if str(v).strip())
        provider_platforms = tuple(str(v) for v in (getattr(observed_scope, "provider_platforms", ()) or ()) if str(v).strip())
        source_ids = tuple(str(v) for v in (getattr(observed_scope, "source_ids", ()) or ()) if str(v).strip())
        source_nodes_list: list[Mapping[str, Any]] = []
        for name in dict.fromkeys(provider_names):
            source_nodes_list.append({
                "id": f"PROVIDER:{name}",
                "label": name,
                "type": "ACQUISITION_PROVIDER",
                "state": "OBSERVED",
                "object_count": int(getattr(evidence, "source_count", 0) or 0) if len(provider_names) == 1 else None,
            })
        for platform in dict.fromkeys(provider_platforms):
            source_nodes_list.append({
                "id": f"PLATFORM:{platform}",
                "label": platform,
                "type": "ACQUISITION_PLATFORM",
                "state": "OBSERVED",
            })
        counts = {str(k).upper(): int(v or 0) for k, v in (getattr(evidence, "evidence_type_counts", {}) or {}).items()}
        for evidence_type, count in sorted(counts.items()):
            if count <= 0:
                continue
            source_nodes_list.append({
                "id": f"EVIDENCE:{evidence_type}",
                "label": evidence_type.replace("_", " ").title(),
                "type": "EVIDENCE_CLASS",
                "state": "OBSERVED",
                "object_count": count,
            })
        # Keep the graph bounded even for large provider sets.
        source_nodes = tuple(source_nodes_list[:64])

        processing_nodes = (
            {"id": "CNS", "label": "Canonical State Normalizer", "type": "PROCESSING_DOMAIN", "state": "MATERIALIZED"},
            {"id": "TPS", "label": "Trading Performance System", "type": "PROCESSING_DOMAIN", "state": "MATERIALIZED" if performance.available else "NOT_AVAILABLE"},
            {"id": "DAS", "label": "Deterministic Analytics System", "type": "PROCESSING_DOMAIN", "state": "MATERIALIZED" if intelligence.get("analytical_posture") else "NOT_MATERIALIZED"},
            {"id": "EVIDENCE_REASONING", "label": "Evidence Reasoning", "type": "PROCESSING_DOMAIN", "state": "MATERIALIZED" if intelligence.get("reasoning_posture") else "NOT_MATERIALIZED"},
            {"id": "TVS", "label": "Trading Verification System", "type": "PROCESSING_DOMAIN", "state": str(getattr(verification, "verification_state", None) or "NOT_AVAILABLE").upper()},
            {"id": "CIL", "label": "Claim Intelligence", "type": "PROCESSING_DOMAIN", "state": "MATERIALIZED" if intelligence else "NOT_MATERIALIZED"},
        )

        # Ensure authoritative subsystem edges exist even when a legacy graph
        # producer supplied no CIL edges. These are semantic ownership edges,
        # not verification or investigation conclusions.
        edges = list(intelligence_edges)
        claim_node = f"CLAIM:{getattr(cls._read(specification, 'identity'), 'claim_id', None) or cls._read(cls._read(specification, 'identity'), 'claim_id') or 'UNIDENTIFIED'}"
        if not any(str(edge.get("relationship")) == "NORMALIZED_BY" for edge in edges if isinstance(edge, Mapping)):
            edges.append({"source": claim_node, "relationship": "NORMALIZED_BY", "target": "CNS", "direction": "FORWARD", "state": "MATERIALIZED", "basis": "CANONICAL_STATE_COMPOSITION", "generated_at": generated_at})
        if not any(str(edge.get("relationship")) == "ANALYZED_BY" and str(edge.get("target")) == "TPS" for edge in edges if isinstance(edge, Mapping)) and performance.available:
            edges.append({"source": claim_node, "relationship": "ANALYZED_BY", "target": "TPS", "direction": "FORWARD", "state": "COMPUTED", "basis": "TPS_STATE", "evidence_basis": ["TRADE"], "generated_at": generated_at})
        if not any(str(edge.get("relationship")) == "ANALYZED_BY" and str(edge.get("target")) == "DAS" for edge in edges if isinstance(edge, Mapping)):
            edges.append({"source": claim_node, "relationship": "ANALYZED_BY", "target": "DAS", "direction": "FORWARD", "state": "MATERIALIZED", "basis": "DAS_STATE", "generated_at": generated_at})
        if not any(str(edge.get("relationship")) == "REASONED_BY" for edge in edges if isinstance(edge, Mapping)):
            edges.append({"source": claim_node, "relationship": "REASONED_BY", "target": "Evidence Reasoning", "direction": "FORWARD", "state": "MATERIALIZED" if intelligence.get("reasoning_posture") else "NOT_MATERIALIZED", "basis": "EVIDENCE_REASONING_STATE", "generated_at": generated_at})
        if not any(str(edge.get("relationship")) == "VERIFIED_BY" for edge in edges if isinstance(edge, Mapping)):
            edges.append({"source": claim_node, "relationship": "VERIFIED_BY", "target": "TVS", "direction": "FORWARD", "state": str(getattr(verification, "verification_state", None) or "NOT_AVAILABLE").upper(), "basis": "TVS_VERIFICATION_STATE", "generated_at": generated_at})
        if not any(str(edge.get("relationship")) == "CONTRIBUTES_TO" for edge in edges if isinstance(edge, Mapping)):
            edges.append({"source": claim_node, "relationship": "CONTRIBUTES_TO", "target": "Trust Intelligence", "direction": "FORWARD", "state": "BOUNDED_CLAIM_LEVEL_INPUT", "basis": "CIL_BOUNDARY", "generated_at": generated_at})

        # Claim-contract dependency edges are compact and separate from the
        # materialized evidence-class nodes.
        for req in canonical_depends_on:
            evidence_type = req.get("type")
            if evidence_type and not any(
                isinstance(edge, Mapping)
                and edge.get("relationship") == "DEPENDS_ON"
                and edge.get("target") == evidence_type
                for edge in edges
            ):
                edges.append({
                    "source": claim_node,
                    "relationship": "DEPENDS_ON",
                    "target": str(evidence_type),
                    "direction": "FORWARD",
                    "state": "REQUIRED" if req.get("required") else "SUPPORTING",
                    "basis": "CANONICAL_CLAIM_DEFINITION",
                    "evidence_basis": [str(evidence_type)],
                    "generated_at": generated_at,
                })

        summary = str(intelligence.get("intelligence_summary") or f"{claim_type_value.title()} relationship graph: claim intent, evidence classes, processing owners, verification and bounded consumers.")
        status = "MATERIALIZED" if edges or source_nodes else "MATERIALIZED_EMPTY"
        return RelationshipState(
            materialization_status=status,
            supports=supports,
            consumed_by=consumed_by,
            depends_on=depends_on,
            related_claims=related_claims,
            verification_certificate=str(certificate) if certificate is not None else None,
            capital_assessment=capital_assessment,
            source_nodes=source_nodes,
            processing_nodes=processing_nodes,
            institutional_consumers=consumers,
            relationship_edges=tuple(edges),
            relationship_summary=summary,
            intelligence_version=str(intelligence.get("version") or ClaimIntelligenceEngine.VERSION),
            generated_at=generated_at,
        )

    @classmethod
    def _public_trust(
        cls,
        *,
        claim: Any,
        verification: VerificationStateSummary,
        governance_metadata: Mapping[str, Any],
        generated_at: str,
        intelligence: Mapping[str, Any] | None = None,
    ) -> PublicTrustState:
        """Project public-trust policy or explicit Public Verification output.

        Claim lifecycle, visibility and consumer disclosure/reliance posture form
        canonical policy context. URLs, QR artifacts and public summaries are not
        invented here; they require the Public Trust/Public Verification producer.
        """
        explicit = (
            isinstance(governance_metadata, Mapping)
            and isinstance(governance_metadata.get("public_trust"), Mapping)
        )
        payload = dict(governance_metadata.get("public_trust")) if explicit else {}

        artifact_fields = (
            "public_url", "verification_url", "qr", "disclosure",
            "redactions", "public_summary", "institutional_summary",
        )
        has_artifact_state = any(
            payload.get(key) not in (None, (), [], {}, "")
            for key in artifact_fields
        )

        lifecycle_obj = cls._read(claim, "lifecycle")
        lifecycle = cls._read(lifecycle_obj, "lifecycle", default=lifecycle_obj)
        visibility = cls._read(lifecycle_obj, "visibility", default=None)
        consumers = cls._read(cls._read(claim, "specification"), "consumers", default=None)

        lifecycle_value = cls._read(lifecycle, "value", default=lifecycle)
        visibility_value = cls._read(visibility, "value", default=visibility)

        if explicit:
            status = "MATERIALIZED" if has_artifact_state else "MATERIALIZED_EMPTY"
        else:
            status = "CANONICAL_POLICY_CONTEXT"

        claim_type_obj = cls._read(cls._read(claim, "specification"), "claim_type")
        claim_type_value = str(cls._read(claim_type_obj, "value", default=claim_type_obj) or "").upper()
        profile = get_claim_intelligence_profile(claim_type_value)
        disclosure_class = cls._read(payload, "disclosure_class", default=cls._read(consumers, "disclosure_class"))
        reliance_class = cls._read(payload, "reliance_class", default=cls._read(consumers, "reliance_class"))
        portability = cls._read(payload, "portability", default=cls._read(consumers, "portability"))
        lifecycle_value = str(lifecycle_value or "").upper()
        visibility_value = str(visibility_value or "").upper()
        disclosure_class_value = str(disclosure_class or "").upper()
        disclosure_eligible = lifecycle_value in {"PUBLISHED", "LOCKED"} and visibility_value == "PUBLIC" and disclosure_class_value not in {"INTERNAL", "PRIVATE", ""}
        reasons: list[str] = []
        if lifecycle_value not in {"PUBLISHED", "LOCKED"}:
            reasons.append("claim is not published or locked")
        if visibility_value != "PUBLIC":
            reasons.append("claim visibility is not PUBLIC")
        if disclosure_class_value in {"INTERNAL", "PRIVATE", ""}:
            reasons.append("disclosure class does not authorize public exposure")

        limitations = tuple(cls._tuple(payload.get("limitations")))
        intelligence = intelligence or {}
        pub = dict(intelligence.get("public_trust_posture") or {})
        verification_limitations = tuple(
            str(item)
            for item in (pub.get("verification_limitations") or verification.limitations or ())
        )
        blocking_conditions = tuple(
            str(item)
            for item in (pub.get("blocking_conditions") or reasons)
        )
        return PublicTrustState(
            materialization_status=status,
            claim_type=claim_type_value,
            profile_version=str(intelligence.get("profile_version") or "3.0"),
            visibility=visibility_value or None,
            lifecycle=lifecycle_value or None,
            disclosure_class=disclosure_class,
            reliance_class=reliance_class,
            portability=portability,
            public_url=payload.get("public_url"),
            verification_url=payload.get("verification_url"),
            qr=payload.get("qr"),
            disclosure=payload.get("disclosure"),
            redactions=tuple(cls._tuple(payload.get("redactions"))),
            public_summary=payload.get("public_summary"),
            institutional_summary=payload.get("institutional_summary"),
            permitted_fields=tuple(profile.public_fields),
            disclosure_eligible=disclosure_eligible,
            disclosure_reasons=tuple(reasons),
            currentness=pub.get("currentness") or ("CURRENT" if lifecycle_value in {"PUBLISHED", "LOCKED"} else "NOT_PUBLISHED"),
            posture_summary=pub.get("summary") or ("Public Trust is bounded by lifecycle, visibility and disclosure policy."),
            publication_basis=tuple(pub.get("publication_basis") or ("LIFECYCLE", "VISIBILITY", "DISCLOSURE_CLASS", "TVS_VERIFICATION_STATE")),
            blocked_fields=tuple(pub.get("blocked_fields") or ("private_internal_evidence", "investigation_state")),
            blocking_conditions=blocking_conditions,
            verification_limitations=verification_limitations,
            lifecycle_dependency=str(pub.get("lifecycle_dependency") or "PUBLISHED_OR_LOCKED_AND_PUBLIC_VISIBILITY"),
            revalidation_triggers=tuple(get_claim_intelligence_profile(claim_type_value).revalidation_triggers),
            intelligence_summary=str(pub.get("summary") or ""),
            limitations=limitations,
            generated_at=generated_at,
        )

    @classmethod
    def _governance_history(
        cls,
        *,
        governance_metadata: Mapping[str, Any],
        generated_at: str,
    ) -> GovernanceHistoryState:
        payload = governance_metadata.get("governance_history") if isinstance(governance_metadata, Mapping) else None
        payload = dict(payload) if isinstance(payload, Mapping) else {}
        has_history = any(
            cls._tuple(payload.get(key))
            for key in ("audit_timeline", "disputes", "reviews", "challenges", "approvals")
        )
        materialization_status = (
            "MATERIALIZED" if has_history else
            "MATERIALIZED_EMPTY" if isinstance(governance_metadata, Mapping) and "governance_history" in governance_metadata else
            "NOT_MATERIALIZED"
        )
        return GovernanceHistoryState(
            materialization_status=materialization_status,
            audit_timeline=tuple(cls._tuple(payload.get("audit_timeline"))),
            disputes=tuple(cls._tuple(payload.get("disputes"))),
            reviews=tuple(cls._tuple(payload.get("reviews"))),
            challenges=tuple(cls._tuple(payload.get("challenges"))),
            approvals=tuple(cls._tuple(payload.get("approvals"))),
            generated_at=generated_at,
        )

    @classmethod
    def _trust_intelligence(
        cls,
        *,
        supplied: Mapping[str, Any] | None,
        claim: Any,
        evidence: EvidenceStateSummary,
        performance: PerformanceStateSummary,
        verification: VerificationStateSummary,
        analytics: AnalyticsState,
        observed_scope: ObservedEvidenceScope,
        findings: ClaimFindingsState,
        generated_at: str,
    ) -> Mapping[str, Any]:
        """Feed canonical claim state into the claim-facing TI synthesis engine."""
        specification = cls._read(claim, "specification")
        identity = cls._read(specification, "identity")
        claim_type = cls._read(specification, "claim_type")
        claim_type_value = str(
            cls._read(
                claim_type,
                "value",
                default=claim_type,
            )
            or ""
        ).upper()

        claim_id = cls._read(identity, "claim_id")
        version_number = cls._read(identity, "version_number")

        performance_outputs = (
            performance.derived_outputs
            if isinstance(getattr(performance, "derived_outputs", None), Mapping)
            else {}
        )
        def performance_value(key: str) -> Any:
            value = getattr(performance, key, None)
            if value is not None:
                return value
            return performance_outputs.get(key)

        metric_inventory = analytics.source_metric_inventory if isinstance(analytics.source_metric_inventory, Mapping) else {}
        metric_summary = metric_inventory.get("summary", {}) if isinstance(metric_inventory, Mapping) else {}
        if not isinstance(metric_summary, Mapping):
            metric_summary = {}
        observed_scope_counts = {
            "entities": len(tuple(getattr(observed_scope, "entity_ids", ()) or ())),
            "accounts": len(tuple(getattr(observed_scope, "account_ids", ()) or ())),
            "members": len(tuple(getattr(observed_scope, "member_ids", ()) or ())),
            "asset_classes": len(tuple(getattr(observed_scope, "asset_classes", ()) or ())),
            "symbols": len(tuple(getattr(observed_scope, "symbols", ()) or ())),
            "strategies": len(tuple(getattr(observed_scope, "strategies", ()) or ())),
            "currencies": len(tuple(getattr(observed_scope, "currencies", ()) or ())),
            "jurisdictions": len(tuple(getattr(observed_scope, "jurisdictions", ()) or ())),
            "providers": len(tuple(getattr(observed_scope, "provider_names", ()) or ())),
            "platforms": len(tuple(getattr(observed_scope, "provider_platforms", ()) or ())),
            "servers": len(tuple(getattr(observed_scope, "broker_servers", ()) or ())),
        }
        current_state = {
            "claim_type": claim_type_value,
            "evidence_objects": evidence.evidence_count,
            "evidence_classes": evidence.evidence_type_count,
            "evidence_type_counts": dict(evidence.evidence_type_counts or {}),
            "eligible_evidence_type_counts": dict(evidence.eligible_evidence_type_counts or {}),
            "required_evidence_coverage_ratio": evidence.required_evidence_coverage_ratio,
            "evidence_class_coverage_ratio": evidence.evidence_class_coverage_ratio,
            "observed_required_evidence_class_count": getattr(evidence, "observed_required_evidence_class_count", None),
            "required_evidence_class_count": getattr(evidence, "required_evidence_class_count", None),
            "mapped_objects": evidence.mapped_count,
            "eligible_objects": evidence.eligible_count,
            "observed_source_count": getattr(observed_scope, "source_count", None),
            "observed_scope_counts": observed_scope_counts,
            "source_metric_summary": dict(metric_summary),
            "verification_components": {
                "evidence": {"score": verification.evidence_score, "maximum": verification.evidence_maximum},
                "integrity": {"score": verification.integrity_score, "maximum": verification.integrity_maximum},
                "governance": {"score": verification.governance_score, "maximum": verification.governance_maximum},
                "transparency": {"score": verification.transparency_score, "maximum": verification.transparency_maximum},
                "stability": {"score": verification.stability_score, "maximum": verification.stability_maximum},
                "network": {"score": verification.network_score, "maximum": verification.network_maximum},
                "reviews": {"score": verification.review_score, "maximum": verification.review_maximum},
                "disputes": {"score": verification.dispute_score, "maximum": verification.dispute_maximum},
            },
            "analytics_domain_output_states": dict(analytics.domain_output_states or {}),
            "analytics_domain_output_count": analytics.domain_output_count,
            "unresolved_conflicts": len(evidence.conflicts),
            "verification_available": verification.available,
            "verification_state": verification.verification_state,
            "verification_band": verification.verification_band,
            "performance_available": performance.available,
            "trade_count": performance_value("trade_count"),
            "net_profit": performance_value("net_profit"),
            "profit_factor": performance_value("profit_factor"),
            "execution_count": performance_value("execution_count"),
            "order_count": performance_value("order_count"),
            "order_execution_conversion": performance_value("order_execution_conversion"),
            "execution_trade_conversion": performance_value("execution_trade_conversion"),
            "analytics_available": analytics.available,
            "findings_available": bool(
                findings.key_findings
                or findings.strengths
                or findings.weaknesses
                or findings.observed_risks
                or findings.observed_controls
                or findings.recommendations
            ),
            "revalidation_triggers": tuple(findings.revalidation_impact),
        }

        supplied_map = (
            dict(supplied)
            if isinstance(supplied, Mapping)
            else {}
        )

        historical_states = supplied_map.get("historical_states")
        if not isinstance(historical_states, (list, tuple)):
            historical_states = ()

        events = supplied_map.get("events")
        if not isinstance(events, (list, tuple)):
            events = ()

        pillar_states = supplied_map.get("pillar_states")
        if not isinstance(pillar_states, Mapping):
            pillar_states = None

        synthesis = TrustIntelligenceClaimEngine.synthesize_claim(
            claim_type=claim_type_value,
            claim_id=claim_id,
            version_number=version_number,
            current_state=current_state,
            historical_states=historical_states,
            events=events,
            pillar_states=pillar_states,
        )

        profile = get_claim_intelligence_profile(claim_type_value)
        return {
            "version": "1.0",
            "claim_profile_version": "1.0",
            "analytics_families": tuple(profile.analytics_families),
            "elite_relationships": tuple(profile.elite_relationships),
            "trust_drivers": tuple(synthesis.trust_drivers) or tuple(profile.trust_drivers),
            "revalidation_triggers": tuple(synthesis.revalidation_triggers) or tuple(profile.revalidation_triggers),
            "elite_relationships": tuple(synthesis.elite_relationships) or tuple(profile.elite_relationships),
            "materialization_status": synthesis.materialization_status,
            "state": synthesis.state,
            "source_domain": claim_type_value,
            "source_claim_id": claim_id,
            "source_version": version_number,
            "current_trust_state": synthesis.current_trust_state,
            "historical_trust_state": synthesis.historical_trust_state,
            "trust_trend": synthesis.trust_trend,
            "revalidation_trigger_state": synthesis.revalidation_trigger_state,
            "confidence": synthesis.confidence,
            "synthesis_status": synthesis.synthesis_status,
            "pillar_count": synthesis.pillar_count,
            "established_pillar_count": synthesis.established_pillar_count,
            "limited_pillar_count": synthesis.limited_pillar_count,
            "unavailable_pillar_count": synthesis.unavailable_pillar_count,
            "explanation": synthesis.explanation,
            "improvement_priorities": synthesis.improvement_priorities,
            "revalidation_reasons": synthesis.revalidation_reasons,
            "dependencies": synthesis.dependencies,
            "institutional_question": findings.institutional_question,
            "claim_purpose": findings.purpose,
            "decision_context": findings.decision_context,
            "scope_summary": findings.scope_summary,
            "reliance_class": cls._read(cls._read(specification, "consumers"), "reliance_class", default="NONE"),
            "intended_consumers": list(cls._read(cls._read(specification, "consumers"), "intended_consumers", default=()) or ()),
            "claim_intelligence_summary": findings.intelligence_summary,
            "claim_intelligence_findings": tuple(findings.finding_records),
            "claim_intelligence_relationships": tuple(findings.intelligence_relationships),
            "claim_intelligence_drivers": tuple(findings.trust_contribution.get("drivers", ())) if isinstance(findings.trust_contribution, Mapping) else (),
            "claim_intelligence_revalidation_implications": tuple(findings.revalidation_impact),
            "generated_at": generated_at,
            "engine_metadata": dict(synthesis.metadata),
        }

    @staticmethod
    def _display(value: Any) -> str:
        if value is None:
            return "Not available"
        return str(value).replace("_", " ").strip()


__all__ = ["DownstreamMaterializationResult", "DownstreamMaterializationService"]
