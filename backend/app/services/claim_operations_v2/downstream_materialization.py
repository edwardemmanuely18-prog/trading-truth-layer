from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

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

    VERSION = "1.2"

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
        snapshot_id: str,
        generated_at: str,
    ) -> DownstreamMaterializationResult:
        findings = self._findings(
            claim=claim,
            evidence=evidence,
            performance=performance,
            verification=verification,
            governance_metadata=governance_metadata,
            generated_at=generated_at,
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
            verification=verification,
            governance_metadata=governance_metadata,
            generated_at=generated_at,
        )
        public_trust = self._public_trust(
            claim=claim,
            verification=verification,
            governance_metadata=governance_metadata,
            generated_at=generated_at,
        )
        governance_history = self._governance_history(
            governance_metadata=governance_metadata,
            generated_at=generated_at,
        )
        trust_intelligence = self._trust_intelligence(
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
            governance=governance,
            relationships=relationships,
            public_trust=public_trust,
            governance_history=governance_history,
            trust_intelligence=trust_intelligence,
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
        generated_at: str,
    ) -> ClaimFindingsState:
        # Start from explicitly supplied persisted findings if present. The
        # canonical projection below only fills gaps with deterministic facts.
        payload = {}
        if isinstance(governance_metadata, Mapping):
            candidate = governance_metadata.get("findings")
            if isinstance(candidate, Mapping):
                payload = dict(candidate)

        key_findings = [str(v) for v in cls._tuple(payload.get("key_findings"))]
        strengths = [str(v) for v in cls._tuple(payload.get("strengths"))]
        weaknesses = [str(v) for v in cls._tuple(payload.get("weaknesses"))]
        observed_risks = [str(v) for v in cls._tuple(payload.get("observed_risks"))]
        observed_controls = [str(v) for v in cls._tuple(payload.get("observed_controls"))]
        recommendations = [str(v) for v in cls._tuple(payload.get("recommendations"))]

        # Deterministic controls are derived only from already-materialized
        # subsystem state. They are observations, not additional verification.
        if evidence.evidence_count:
            observed_controls.append(
                "Claim-scoped evidence selection was materialized."
            )
        if performance.available:
            observed_controls.append(
                "TPS performance state was materialized for the claim scope."
            )
        if verification.available:
            observed_controls.append(
                "TVS verification assessment was executed for the claim scope."
            )

        # Confidence here is a qualitative findings-state indicator, not a
        # second numerical trust score. A caller-supplied confidence always
        # remains authoritative.
        confidence = payload.get("confidence")
        if confidence is None:
            if verification.available and not evidence.missing_required and not evidence.conflicts:
                confidence = "HIGH"
            elif evidence.evidence_count and performance.available:
                confidence = "MODERATE"
            else:
                confidence = "LIMITED"

        if evidence.evidence_count:
            key_findings.append(
                f"{evidence.evidence_count:,} claim-scoped evidence objects are materialized across "
                f"{evidence.evidence_type_count} evidence classes."
            )

        if performance.available and performance.trade_count is not None:
            key_findings.append(
                f"TPS materialized performance for {performance.trade_count:,} trades."
            )
            if performance.net_profit is not None:
                strengths.append(f"Net profit is {performance.net_profit:,.2f} in the supplied claim scope.")
            if performance.profit_factor is not None and performance.profit_factor > 1:
                strengths.append(f"Profit factor is {performance.profit_factor:.2f}.")
            if performance.win_rate is not None and performance.win_rate > 0:
                strengths.append(f"Win rate is {performance.win_rate * 100:.1f}%.")
            if performance.max_drawdown is not None and performance.max_drawdown > 0:
                observed_risks.append(
                    f"Observed trading drawdown is {performance.max_drawdown:,.2f}; "
                    "do not interpret this as account-equity drawdown unless an "
                    "observed equity series supports that conclusion."
                )
        else:
            weaknesses.append("TPS performance state is not available for this claim version.")

        unavailable = [
            item for item in evidence.capabilities
            if str(cls._read(item, "state", default="UNKNOWN")).upper()
            in {"UNAVAILABLE", "INSUFFICIENT", "UNKNOWN"}
            and int(cls._read(item, "observed_count", default=0) or 0) == 0
        ]
        for item in unavailable:
            evidence_type = str(cls._read(item, "evidence_type", default="evidence")).replace("_", " ").title()
            weaknesses.append(f"{evidence_type} evidence is not currently available within claim scope.")
            outputs = cls._tuple(cls._read(item, "derived_outputs", default=()))
            if outputs:
                recommendations.append(
                    f"Acquire or materialize {evidence_type} evidence before relying on analytics such as "
                    f"{', '.join(str(v).replace('_', ' ') for v in outputs[:4])}."
                )

        if evidence.missing_required:
            verdict = "INSUFFICIENT EVIDENCE"
        elif verification.available:
            band = str(verification.verification_band or "").upper()
            state = str(verification.verification_state or "").upper()
            if band in {"LIMITED", "DEVELOPING"} or state in {
                "INCONCLUSIVE",
                "BLOCKED",
                "CONTEXT_INCOMPLETE",
                "V2_SCORE_LIMITED",
            }:
                verdict = "SUPPORTED WITH LIMITATIONS"
                observed_risks.append(
                    f"Verification posture is {cls._display(verification.verification_band)}."
                )
            else:
                verdict = "SUPPORTED"
        else:
            verdict = "MATERIALIZED · VERIFICATION PENDING"

        if evidence.missing_required:
            weaknesses.append(
                "Required evidence remains missing: "
                + ", ".join(cls._display(v) for v in evidence.missing_required)
            )

        return ClaimFindingsState(
            institutional_verdict=str(payload.get("institutional_verdict") or verdict),
            key_findings=tuple(dict.fromkeys(key_findings)),
            strengths=tuple(dict.fromkeys(strengths)),
            weaknesses=tuple(dict.fromkeys(weaknesses)),
            observed_risks=tuple(dict.fromkeys(observed_risks)),
            observed_controls=tuple(dict.fromkeys(observed_controls)),
            confidence=confidence,
            recommendations=tuple(dict.fromkeys(recommendations)),
            generated_at=generated_at,
        )

    @classmethod
    def _governance(
        cls,
        *,
        claim: Any,
        governance_metadata: Mapping[str, Any],
        snapshot_id: str,
        generated_at: str,
    ) -> GovernanceState:
        payload = governance_metadata.get("governance") if isinstance(governance_metadata, Mapping) else None
        payload = dict(payload) if isinstance(payload, Mapping) else {}
        specification = cls._read(claim, "specification")
        identity = cls._read(specification, "identity")
        lifecycle = cls._read(cls._read(claim, "lifecycle"), "lifecycle")
        lifecycle = cls._read(lifecycle, "value", default=lifecycle)
        version = cls._read(identity, "version_number")
        claim_graph = cls._tuple(payload.get("claim_graph"))
        lineage = cls._tuple(payload.get("lineage"))
        audit = cls._tuple(payload.get("audit"))
        network = cls._tuple(payload.get("network"))
        exposure = payload.get("exposure") or {
            "visibility": str(cls._read(cls._read(claim, "lifecycle"), "visibility", default="PRIVATE")),
        }
        publication = payload.get("publication") or {
            "lifecycle": str(lifecycle) if lifecycle is not None else None,
            "snapshot_id": snapshot_id,
            "published": str(lifecycle).upper() == "PUBLISHED",
            "published_at": cls._read(claim, "published_at"),
        }
        if not claim_graph:
            claim_graph = ({"relation": "ROOT"},)
        if not lineage:
            lineage = ({
                "claim_id": cls._read(identity, "claim_id"),
                "root_claim_id": cls._read(identity, "root_claim_id"),
                "parent_claim_id": cls._read(identity, "parent_claim_id"),
                "version_number": version,
            },)
        return GovernanceState(
            lifecycle=str(lifecycle) if lifecycle is not None else None,
            version=version,
            claim_graph=claim_graph,
            lineage=lineage,
            audit=audit,
            network=network,
            exposure=exposure,
            publication=publication,
            generated_at=generated_at,
        )

    @classmethod
    def _relationships(
        cls,
        *,
        claim: Any,
        evidence: EvidenceStateSummary,
        verification: VerificationStateSummary,
        governance_metadata: Mapping[str, Any],
        generated_at: str,
    ) -> RelationshipState:
        payload = governance_metadata.get("relationships") if isinstance(governance_metadata, Mapping) else None
        payload = dict(payload) if isinstance(payload, Mapping) else {}
        requirements = cls._requirements(claim)
        depends_on = list(cls._tuple(payload.get("depends_on")))
        for item in requirements:
            etype = cls._read(item, "evidence_type")
            if etype:
                depends_on.append({
                    "type": str(etype),
                    "required": str(cls._read(cls._read(item, "level"), "value", default=cls._read(item, "level", default=""))).upper() == "REQUIRED",
                    "role": str(cls._read(cls._read(item, "role"), "value", default=cls._read(item, "role", default=""))),
                })
        supports = list(cls._tuple(payload.get("supports")))
        if not supports:
            supports = [
                {
                    "domain": "Evidence Registry",
                    "evidence_objects": evidence.evidence_count,
                    "evidence_classes": evidence.evidence_type_count,
                    "snapshot_id": evidence.registry_snapshot_id,
                },
                {"domain": "TPS", "available": True},
                {
                    "domain": "TVS",
                    "available": verification.available,
                    "certificate_id": verification.certificate_id,
                },
            ]
        consumed_by = list(cls._tuple(payload.get("consumed_by")))
        if not consumed_by:
            consumed_by = list(cls._claim_consumers(claim))
            consumed_by.extend(
                domain
                for item in evidence.capabilities
                if str(cls._read(item, "observed_count", default=0)) != "0"
                for domain in cls._tuple(cls._read(item, "downstream_domains", default=()))
            )
        related_claims = list(cls._tuple(payload.get("related_claims")))
        certificate = verification.certificate_id
        return RelationshipState(
            supports=tuple(supports),
            consumed_by=tuple(dict.fromkeys(consumed_by)),
            depends_on=tuple(depends_on),
            related_claims=tuple(related_claims),
            verification_certificate=str(certificate) if certificate is not None else None,
            capital_assessment=payload.get("capital_assessment"),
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
    ) -> PublicTrustState:
        payload = governance_metadata.get("public_trust") if isinstance(governance_metadata, Mapping) else None
        payload = dict(payload) if isinstance(payload, Mapping) else {}
        lifecycle_obj = cls._read(claim, "lifecycle")
        lifecycle = cls._read(lifecycle_obj, "lifecycle", default=lifecycle_obj)
        visibility = cls._read(lifecycle_obj, "visibility", default="PRIVATE")
        visibility = cls._read(visibility, "value", default=visibility)
        disclosure = payload.get("disclosure") or {
            "visibility": str(visibility),
            "disclosure_class": cls._read(
                cls._read(cls._read(claim, "specification"), "consumers"),
                "disclosure_class",
                default="INTERNAL",
            ),
            "reliance_class": cls._read(
                cls._read(cls._read(claim, "specification"), "consumers"),
                "reliance_class",
                default="NONE",
            ),
        }
        public_summary = payload.get("public_summary")
        if public_summary is None:
            public_summary = (
                f"Claim is {str(lifecycle).lower()} with visibility {str(visibility).lower()}. "
                "Public exposure remains governed by lifecycle and disclosure policy."
            )
        institutional_summary = payload.get("institutional_summary")
        if institutional_summary is None:
            if verification.available:
                institutional_summary = (
                    f"TVS verification band: {cls._display(verification.verification_band)}. "
                    "The verification certificate remains the canonical verification output."
                )
            else:
                institutional_summary = "Verification state is not yet available for this claim version."
        return PublicTrustState(
            public_url=payload.get("public_url"),
            verification_url=payload.get("verification_url"),
            qr=payload.get("qr"),
            disclosure=disclosure,
            redactions=tuple(cls._tuple(payload.get("redactions"))),
            public_summary=str(public_summary),
            institutional_summary=str(institutional_summary),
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
        return GovernanceHistoryState(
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
        claim: Any,
        evidence: EvidenceStateSummary,
        performance: PerformanceStateSummary,
        verification: VerificationStateSummary,
        analytics: AnalyticsState,
        observed_scope: ObservedEvidenceScope,
        findings: ClaimFindingsState,
        generated_at: str,
    ) -> Mapping[str, Any]:
        verification_band = cls._display(verification.verification_band) if verification.verification_band else "Not available"
        capability_states = {
            str(cls._read(item, "evidence_type", default="UNKNOWN")): str(cls._read(item, "state", default="UNKNOWN"))
            for item in evidence.capabilities
        }
        limited_types = tuple(
            cls._display(key)
            for key, value in capability_states.items()
            if str(value).upper() not in {"OBSERVED", "COMPUTABLE"}
        )
        if evidence.missing_required:
            posture = "CONDITIONAL"
        elif verification_band.upper() in {"LIMITED", "INSUFFICIENT", "INCONCLUSIVE", "DEVELOPING"} or limited_types:
            posture = "LIMITED"
        elif not verification.available:
            posture = "PENDING VERIFICATION"
        else:
            posture = "SUPPORTED"

        return {
            "version": "1.2",
            "posture": posture,
            "verification_band": verification_band,
            "verification_state": verification.verification_state,
            "evidence_state": {
                "objects": evidence.evidence_count,
                "classes": evidence.evidence_type_count,
                "coverage_ratio": evidence.coverage_ratio,
                "limited_classes": limited_types,
                "missing_required": evidence.missing_required,
                "conflicts": evidence.conflicts,
                "evidence_quality": evidence.evidence_quality,
                "primary_tier": evidence.primary_tier,
                "freshness": evidence.freshness_status,
                "reconciliation": evidence.reconciliation_status,
            },
            "performance_state": {
                "available": performance.available,
                "net_profit": performance.net_profit,
                "max_drawdown": performance.max_drawdown,
                "performance_band": performance.performance_band,
            },
            "analytical_state": {
                "available": analytics.available,
                "observed_scope_evidence_count": observed_scope.evidence_count,
            },
            "institutional_signals": {
                "key_findings": findings.key_findings,
                "observed_risks": findings.observed_risks,
            },
            "revalidation_required": bool(evidence.missing_required or evidence.conflicts),
            "generated_at": generated_at,
        }

    @staticmethod
    def _display(value: Any) -> str:
        if value is None:
            return "Not available"
        return str(value).replace("_", " ").strip()


__all__ = ["DownstreamMaterializationResult", "DownstreamMaterializationService"]
