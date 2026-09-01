from __future__ import annotations

"""
TTL V2 claim materialization orchestration.

This service is an orchestration boundary only.

It never calculates performance, domain analytics, or verification metrics itself.
TPS, DAS, and TVS remain the computation authorities for their respective domains.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import inspect
from time import perf_counter
from typing import Any, Mapping

from .claim_service import (
    CanonicalIntegrationEnvelope,
    ClaimOperationsService,
)
from .downstream_materialization import DownstreamMaterializationService
from .evidence_eligibility import (
    ClaimEvidenceEligibilityResolver,
    ClaimEvidenceEligibilityResult,
)
from .models import (
    CLAIM_EVIDENCE_MATRIX,
    EVIDENCE_CAPABILITIES,
    EvidenceCapabilityState,
    AnalyticsState,
    ClaimFindingsState,
    ClaimScope,
    ClaimType,
    GovernanceHistoryState,
    GovernanceState,
    ObservedEvidenceScope,
    PublicTrustState,
    RelationshipState,
)

from app.services.evidence_registry_v2_service import (
    get_v2_claim_registry_context,
)
from app.services.performance_v2.models import (
    PerformanceScope,
    PerformancePeriodType,
)
from app.services.performance_v2.performance_service import TPSService
from app.services.analytics_v2.analytics_service import DASService
from app.services.analytics_v2.models import AnalyticsScope
from app.services.verification_v2.runtime.runtime_service import TVSRuntime


class ClaimMaterializationError(RuntimeError):
    """Raised when a claim cannot be materialized safely."""


@dataclass(frozen=True, slots=True)
class ClaimMaterializationResult:
    """Result of one claim/version materialization run."""

    workspace_id: int
    claim_id: int
    version_number: int
    claim_type: ClaimType
    eligibility: ClaimEvidenceEligibilityResult
    tps_result: Any | None
    tvs_certificate: Any | None
    snapshot_bundle: Any
    composite_snapshot_id: str
    generated_at: str
    elapsed_seconds: float
    metadata: Mapping[str, Any]
    das_result: Any | None = None

    @property
    def tps_available(self) -> bool:
        return self.tps_result is not None

    @property
    def tvs_available(self) -> bool:
        return self.tvs_certificate is not None

    @property
    def das_available(self) -> bool:
        return self.das_result is not None


class ClaimMaterializationService:
    """
    Coordinates canonical Evidence Registry -> TPS/DAS -> TVS -> UCS snapshot.

    Dependencies are injected so this class never owns database/provider
    access and never duplicates TPS/TVS algorithms.
    """

    TPS_REQUIRED_CLAIM_TYPES = {
        ClaimType.TRADING,
        ClaimType.RISK,
        ClaimType.FINANCIAL,
        ClaimType.TRUST_INTELLIGENCE,
    }

    def __init__(
        self,
        *,
        claim_service: ClaimOperationsService,
        tps_service: TPSService | None = None,
        das_service: DASService | None = None,
        tvs_runtime: TVSRuntime | None = None,
        eligibility_resolver: ClaimEvidenceEligibilityResolver | None = None,
    ) -> None:
        self.claim_service = claim_service
        self.tps_service = tps_service or TPSService()
        self.das_service = das_service or DASService()
        self.tvs_runtime = tvs_runtime or TVSRuntime()
        self.eligibility_resolver = (
            eligibility_resolver
            or ClaimEvidenceEligibilityResolver()
        )
        self.downstream_service = DownstreamMaterializationService()

    def materialize(
        self,
        *,
        claim: Any,
        workspace: Any,
        registry_context: Any | None = None,
        claim_type: ClaimType | None = None,
        scope: ClaimScope | None = None,
        governance_metadata: Mapping[str, Any] | None = None,
        trust_intelligence: Mapping[str, Any] | None = None,
        snapshot_id: str | None = None,
        generated_at: str | None = None,
    ) -> ClaimMaterializationResult:
        started = perf_counter()

        resolved_claim_type = self._resolve_claim_type(
            claim,
            claim_type,
        )
        resolved_scope = self._resolve_scope(
            claim,
            scope,
        )
        claim_id = self._require_claim_id(claim)
        workspace_id = self._require_workspace_id(
            claim,
            workspace,
        )
        version_number = self._require_version(claim)

        phase_started = perf_counter()

        if registry_context is None:
            registry_context = self._load_registry_context(
                workspace_id=workspace_id,
                claim_id=claim_id,
                claim_type=resolved_claim_type,
                scope=resolved_scope,
            )

        registry_elapsed = perf_counter() - phase_started

        if registry_context is None:
            raise ClaimMaterializationError(
                "V2 Evidence Registry returned no claim materialization context."
            )

        # Record the evidence universe returned by the Registry. The current
        # claim matrix is interpreted by the eligibility resolver; it does not
        # restrict the Registry to only the current claim's evidence classes.
        expected_registry_types = {
            str(
                getattr(
                    requirement.evidence_type,
                    "value",
                    requirement.evidence_type,
                )
            ).strip().upper()
            for requirement in CLAIM_EVIDENCE_MATRIX.get(
                resolved_claim_type,
                (),
            )
            if requirement.evidence_type
        }

        returned_registry_types: set[str] = set()
        if isinstance(registry_context, Mapping):
            raw_evidence = registry_context.get(
                "evidence",
                {},
            )
            if isinstance(raw_evidence, Mapping):
                returned_registry_types = {
                    str(
                        getattr(
                            key,
                            "value",
                            key,
                        )
                    ).strip().upper()
                    for key in raw_evidence.keys()
                    if str(
                        getattr(
                            key,
                            "value",
                            key,
                        )
                    ).strip()
                }

        missing_registry_types = sorted(
            expected_registry_types - returned_registry_types
        )

        phase_started = perf_counter()
        eligibility = self.eligibility_resolver.resolve(
            claim_type=resolved_claim_type,
            scope=resolved_scope,
            registry_context=registry_context,
        )

        eligibility_elapsed = perf_counter() - phase_started

        if eligibility.counts.get("mapped", 0) <= 0:
            raise ClaimMaterializationError(
                "Evidence Registry returned no evidence that maps to the "
                f"{resolved_claim_type.value} claim contract. "
                "The snapshot was not persisted because there is no "
                "claim-relevant evidence to materialize."
            )

        # Analytics engines receive the strict scope-eligible view. TVS and
        # downstream composition also receive the complete claim-mapped view,
        # with eligible/excluded evidence preserved as separate fields.
        registry_for_engines = self._build_engine_registry_context(
            registry_context=registry_context,
            eligibility=eligibility,
            include_mapped_evidence=False,
        )
        registry_for_verification = self._build_engine_registry_context(
            registry_context=registry_context,
            eligibility=eligibility,
            include_mapped_evidence=True,
        )

        # DAS receives the same strict claim-scoped eligible evidence projection
        # that crosses the Claim Operations -> analytical-engine boundary.
        # It performs deterministic domain analytics only. It never acquires
        # provider data, re-queries the Registry, or computes TVS verification.
        das_scope = self._build_das_scope(
            claim=claim,
            scope=resolved_scope,
        )
        phase_started = perf_counter()
        das_result = self.das_service.compute_from_registry(
            scope=das_scope,
            registry_context=registry_for_engines,
        )
        das_elapsed = perf_counter() - phase_started

        tps_result = None
        tps_elapsed = 0.0
        if resolved_claim_type in self.TPS_REQUIRED_CLAIM_TYPES:
            phase_started = perf_counter()
            tps_scope = self._build_tps_scope(
                claim=claim,
                scope=resolved_scope,
            )
            tps_result = self.tps_service.compute_claim_performance_from_registry(
                scope=tps_scope,
                registry_context=registry_for_engines,
            )
            tps_elapsed = perf_counter() - phase_started

        phase_started = perf_counter()
        tvs_certificate = self._run_tvs(
            claim=claim,
            workspace=workspace,
            claim_id=claim_id,
            workspace_id=workspace_id,
            registry_context=registry_for_verification,
            tps_result=tps_result,
            scope=resolved_scope,
            snapshot_id=(
                snapshot_id
                or self._registry_snapshot_id(registry_context)
            ),
        )
        tvs_elapsed = perf_counter() - phase_started

        generated = generated_at or self._now_iso()
        composite_id = (
            snapshot_id
            or self._build_composite_snapshot_id(
                registry_context=registry_context,
                claim_id=claim_id,
                version_number=version_number,
            )
        )

        base_governance_metadata = dict(governance_metadata or {})
        observed_scope = self._build_observed_evidence_scope(
            registry_context=registry_for_verification,
            eligibility=eligibility,
            generated_at=generated,
        )
        analytics = self._build_analytics_state(
            tps_result=tps_result,
            das_result=das_result,
            generated_at=generated,
        )

        # Downstream institutional state is materialized from the canonical
        # inputs produced by Evidence Registry, TPS and TVS. Each domain keeps
        # its own semantic ownership; UCS only composes the resulting state.
        evidence_summary = self.claim_service._adapt_registry_snapshot(
            registry_for_verification
        )
        performance_summary = self.claim_service._adapt_tps_result(
            tps_result
        )
        verification_summary = self.claim_service._adapt_tvs_certificate(
            tvs_certificate
        )
        downstream = self.downstream_service.materialize(
            claim=claim,
            evidence=evidence_summary,
            performance=performance_summary,
            verification=verification_summary,
            analytics=analytics,
            observed_scope=observed_scope,
            governance_metadata=base_governance_metadata,
            snapshot_id=composite_id,
            generated_at=generated,
        )
        findings = downstream.findings
        governance = downstream.governance
        relationships = downstream.relationships
        public_trust = downstream.public_trust
        governance_history = downstream.governance_history
        trust_intelligence = downstream.trust_intelligence

        # Preserve caller-supplied metadata while making the newly materialized
        # domain state addressable from the canonical snapshot metadata.
        base_governance_metadata = dict(
            base_governance_metadata,
            downstream_materialization=downstream.metadata,
        )

        envelope = CanonicalIntegrationEnvelope(
            registry_snapshot=registry_for_verification,
            tps_result=tps_result,
            tvs_certificate=tvs_certificate,
            observed_scope=observed_scope,
            findings=findings,
            analytics=analytics,
            governance=governance,
            relationships=relationships,
            public_trust=public_trust,
            governance_history=governance_history,
            governance_metadata=base_governance_metadata,
            trust_intelligence=dict(trust_intelligence),
            snapshot_id=composite_id,
            generated_at=generated,
        )

        bundle = self.claim_service.build_snapshot_bundle(
            envelope=envelope,
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )

        # Use the canonical persistence boundary already owned by Claim Operations.
        phase_started = perf_counter()
        self.claim_service.save_snapshot(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            bundle=bundle,
        )
        persistence_elapsed = perf_counter() - phase_started

        elapsed = perf_counter() - started

        return ClaimMaterializationResult(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            claim_type=resolved_claim_type,
            eligibility=eligibility,
            tps_result=tps_result,
            tvs_certificate=tvs_certificate,
            snapshot_bundle=bundle,
            composite_snapshot_id=composite_id,
            generated_at=generated,
            elapsed_seconds=elapsed,
            das_result=das_result,
            metadata={
                "tps_required": resolved_claim_type
                in self.TPS_REQUIRED_CLAIM_TYPES,
                "tps_available": tps_result is not None,
                "das_available": das_result is not None,
                "das_computed_output_count": (
                    getattr(das_result, "computed_output_count", 0)
                    if das_result is not None
                    else 0
                ),
                "das_unavailable_output_count": (
                    len(getattr(das_result, "unavailable_outputs", {}))
                    if das_result is not None
                    else 0
                ),
                "das_domains_executed": tuple(
                    getattr(
                        getattr(das_result, "metadata", None),
                        "domains_executed",
                        (),
                    )
                    or ()
                ),
                "das_analytics_version": (
                    getattr(
                        getattr(das_result, "metadata", None),
                        "calculation_version",
                        None,
                    )
                    if das_result is not None
                    else None
                ),
                "tvs_available": tvs_certificate is not None,
                "registered_evidence": eligibility.counts["registered"],
                "mapped_evidence": eligibility.counts.get("mapped", 0),
                "eligible_evidence": eligibility.counts["eligible"],
                "excluded_evidence": eligibility.counts["excluded"],
                "expected_registry_types": tuple(sorted(expected_registry_types)),
                "returned_registry_types": tuple(sorted(returned_registry_types)),
                "missing_registry_types": tuple(missing_registry_types),
                "missing_required_requirements": eligibility.counts[
                    "missing_required_requirements"
                ],
                "phase_seconds": {
                    "registry": registry_elapsed,
                    "eligibility": eligibility_elapsed,
                    "tps": tps_elapsed,
                    "tvs": tvs_elapsed,
                    "persistence": persistence_elapsed,
                    "total": elapsed,
                },
                "performance_target_seconds": 1.0,
                "within_performance_target": elapsed < 1.0,
            },
        )


    @staticmethod
    def _read_value(obj: Any, *names: str, default: Any = None) -> Any:
        """Read the first available key/attribute without inventing data."""
        if obj is None:
            return default

        if isinstance(obj, Mapping):
            for name in names:
                if name in obj:
                    return obj[name]
            return default

        for name in names:
            if hasattr(obj, name):
                return getattr(obj, name)

        return default

    @classmethod
    def _read_evidence_value(
        cls,
        obj: Any,
        *names: str,
        default: Any = None,
    ) -> Any:
        """
        Read a canonical evidence value from the object itself and, when
        appropriate, from its identity/provenance containers.

        This does not infer values from arbitrary payloads.
        """
        value = cls._read_value(
            obj,
            *names,
            default=None,
        )
        if value is not None:
            return value

        for container_name in (
            "identity",
            "provenance",
            "metadata",
        ):
            container = cls._read_value(
                obj,
                container_name,
                default=None,
            )
            value = cls._read_value(
                container,
                *names,
                default=None,
            )
            if value is not None:
                return value

        return default

    @classmethod
    def _iter_evidence_objects(
        cls,
        *,
        registry_context: Mapping[str, Any],
        eligibility: ClaimEvidenceEligibilityResult,
    ) -> list[Any]:
        """
        Return evidence mapped to the claim, including objects excluded by
        later scope eligibility.

        Eligibility remains authoritative for whether an object may be used
        operationally. Materialization must nevertheless retain mapped
        evidence and its exclusion reason for downstream verification.
        """
        selected: list[Any] = []

        claim_evidence = getattr(
            eligibility,
            "claim_evidence",
            {},
        )
        if isinstance(claim_evidence, Mapping):
            for values in claim_evidence.values():
                if isinstance(values, (list, tuple)):
                    selected.extend(values)

        if selected:
            return selected

        evidence = registry_context.get("claim_evidence")
        if not isinstance(evidence, Mapping):
            evidence = registry_context.get("evidence", {})
        if isinstance(evidence, Mapping):
            for values in evidence.values():
                if isinstance(values, (list, tuple)):
                    selected.extend(values)

        return selected

    @classmethod
    def _build_observed_evidence_scope(
        cls,
        *,
        registry_context: Mapping[str, Any],
        eligibility: ClaimEvidenceEligibilityResult,
        generated_at: str,
    ) -> ObservedEvidenceScope:
        """
        Materialize observed scope from claim-mapped Registry evidence.

        This is deliberately different from the requested ClaimScope. It
        describes what the selected evidence actually contains, including
        evidence that is mapped to the claim but excluded from current scope
        eligibility.
        """
        objects = cls._iter_evidence_objects(
            registry_context=registry_context,
            eligibility=eligibility,
        )

        def collect(*names: str) -> tuple[str, ...]:
            values: set[str] = set()

            for obj in objects:
                value = cls._read_evidence_value(
                    obj,
                    *names,
                    default=None,
                )

                if value is None:
                    continue

                if isinstance(value, (list, tuple, set)):
                    candidates = value
                else:
                    candidates = (value,)

                for candidate in candidates:
                    if candidate is None:
                        continue

                    if isinstance(candidate, Mapping):
                        continue

                    rendered = str(
                        getattr(candidate, "value", candidate)
                    ).strip()

                    if rendered:
                        values.add(rendered)

            return tuple(sorted(values))

        observed_scope = ObservedEvidenceScope(
            period_start=next(
                (
                    cls._read_value(obj, "timestamp", "event_time", "occurred_at")
                    for obj in objects
                    if cls._read_value(
                        obj, "timestamp", "event_time", "occurred_at"
                    ) is not None
                ),
                None,
            ),
            period_end=None,
            entity_ids=collect(
                "entity_id",
                "entity_ids",
                "original_entity_id",
            ),
            account_ids=collect(
                "broker_account_id",
                "account_id",
                "account_ids",
            ),
            member_ids=collect(
                "member_id",
                "member_ids",
            ),
            asset_classes=collect(
                "asset_class",
                "asset_classes",
            ),
            symbols=collect(
                "symbol",
                "symbols",
            ),
            strategies=collect(
                "strategy",
                "strategy_tag",
                "strategies",
            ),
            currencies=collect(
                "currency",
                "account_currency",
                "currencies",
            ),
            jurisdictions=collect(
                "jurisdiction",
                "jurisdictions",
            ),
            source_ids=collect(
                "source_id",
                "source_ids",
                "canonical_evidence_id",
                "evidence_id",
            ),
            provider_names=collect(
                "provider_name",
            ),
            provider_platforms=collect(
                "provider_platform",
            ),
            broker_servers=collect(
                "broker_server",
            ),
            evidence_types=tuple(
                sorted(
                    {
                        str(
                            cls._read_value(
                                obj,
                                "evidence_type",
                                default="",
                            )
                        ).upper()
                        for obj in objects
                        if cls._read_value(
                            obj,
                            "evidence_type",
                            default=None,
                        ) is not None
                    }
                )
            ),
            evidence_count=len(objects),
            source_count=len(
                {
                    str(value)
                    for value in (
                        collect("provider_name")
                        + collect("provider_platform")
                        + collect("source_id")
                    )
                    if value
                }
            ),
            resolution_status="OBSERVED",
            scope_notes=(
                "Observed from claim-eligible Evidence Registry objects; "
                "does not modify the declared ClaimScope."
            ),
            generated_at=generated_at,
        )

        return observed_scope

    @classmethod
    def _build_analytics_state(
        cls,
        *,
        tps_result: Any | None,
        das_result: Any | None,
        generated_at: str,
    ) -> AnalyticsState:
        """
        Compose already-computed TPS and DAS outputs into canonical AnalyticsState.

        This method performs adaptation only. It never recalculates a metric.
        """
        metric_rows: list[Mapping[str, Any]] = []

        def add_metric(
            name: str,
            source: Any,
            field_name: str,
        ) -> None:
            value = cls._read_value(
                source,
                field_name,
                default=None,
            )
            if value is not None:
                metric_rows.append(
                    {
                        "name": name,
                        "value": value,
                    }
                )

        if tps_result is not None:
            claim_metrics = tps_result

            # Profitability
            add_metric("net_profit", claim_metrics.profitability, "net_profit")
            add_metric("gross_profit", claim_metrics.profitability, "gross_profit")
            add_metric("gross_loss", claim_metrics.profitability, "gross_loss")
            add_metric("profit_factor", claim_metrics.profitability, "profit_factor")
            add_metric("expectancy", claim_metrics.profitability, "expectancy")

            # Win / loss
            add_metric("trade_count", claim_metrics.win_loss, "trade_count")
            add_metric("winning_trades", claim_metrics.win_loss, "winning_trades")
            add_metric("losing_trades", claim_metrics.win_loss, "losing_trades")
            add_metric("win_rate", claim_metrics.win_loss, "win_rate")
            add_metric("loss_rate", claim_metrics.win_loss, "loss_rate")
            add_metric("average_win", claim_metrics.win_loss, "average_win")
            add_metric("average_loss", claim_metrics.win_loss, "average_loss")
            add_metric("payoff_ratio", claim_metrics.win_loss, "payoff_ratio")

            # Risk
            add_metric("max_drawdown", claim_metrics.risk, "max_drawdown")
            add_metric("recovery_factor", claim_metrics.risk, "recovery_factor")
            add_metric("volatility", claim_metrics.risk, "volatility")
            add_metric("sharpe", claim_metrics.risk, "sharpe")
            add_metric("sortino", claim_metrics.risk, "sortino")

            # Capital
            add_metric("latest_balance", claim_metrics.capital, "latest_balance")
            add_metric("latest_equity", claim_metrics.capital, "latest_equity")
            add_metric(
                "latest_buying_power",
                claim_metrics.capital,
                "latest_buying_power",
            )
            add_metric("latest_margin", claim_metrics.capital, "latest_margin")
            add_metric(
                "latest_cash_balance",
                claim_metrics.capital,
                "latest_cash_balance",
            )
            add_metric("capital_return", claim_metrics.capital, "capital_return")

            # Execution
            add_metric(
                "execution_count",
                claim_metrics.execution,
                "execution_count",
            )
            add_metric(
                "deal_count",
                claim_metrics.execution,
                "deal_count",
            )
            add_metric(
                "average_slippage",
                claim_metrics.execution,
                "average_slippage",
            )
            add_metric(
                "total_commission",
                claim_metrics.execution,
                "total_commission",
            )
            add_metric(
                "total_fees",
                claim_metrics.execution,
                "total_fees",
            )

            # Exposure
            add_metric(
                "open_position_count",
                claim_metrics.exposure,
                "open_position_count",
            )
            add_metric(
                "latest_exposure",
                claim_metrics.exposure,
                "latest_exposure",
            )
            add_metric(
                "gross_exposure",
                claim_metrics.exposure,
                "gross_exposure",
            )
            add_metric(
                "net_exposure",
                claim_metrics.exposure,
                "net_exposure",
            )

        domain_outputs: dict[str, Any] = {}
        domain_output_states: dict[str, str] = {}
        domains_executed: tuple[str, ...] = ()
        analytics_version: str | None = None
        registry_snapshot_id: str | None = None
        warnings: list[str] = []
        limitations: list[str] = []

        if das_result is not None:
            for key, output in getattr(das_result, "outputs", {}).items():
                domain_outputs[key] = cls._read_value(
                    output,
                    "value",
                    default=None,
                )
                state = cls._read_value(
                    output,
                    "state",
                    default=None,
                )
                state_value = getattr(state, "value", state)
                domain_output_states[key] = (
                    str(state_value)
                    if state_value is not None
                    else "UNAVAILABLE"
                )

            das_metadata = getattr(das_result, "metadata", None)
            domains_executed = tuple(
                cls._read_value(
                    das_metadata,
                    "domains_executed",
                    default=(),
                )
                or ()
            )
            analytics_version = cls._read_value(
                das_metadata,
                "calculation_version",
                default=None,
            )
            registry_snapshot_id = cls._read_value(
                das_metadata,
                "registry_snapshot_id",
                default=None,
            )

            for warning in getattr(das_result, "warnings", ()):
                message = cls._read_value(
                    warning,
                    "message",
                    default=str(warning),
                )
                warnings.append(str(message))

            for limitation in getattr(das_result, "limitations", ()):
                message = cls._read_value(
                    limitation,
                    "message",
                    default=str(limitation),
                )
                limitations.append(str(message))

        computed_count = sum(
            state == "COMPUTED"
            for state in domain_output_states.values()
        )
        unavailable_count = sum(
            state == "UNAVAILABLE"
            for state in domain_output_states.values()
        )

        return AnalyticsState(
            available=bool(
                tps_result is not None
                or das_result is not None
            ),
            equity_curve=(
                cls._read_value(
                    tps_result,
                    "equity_curve",
                    default=None,
                )
                if tps_result is not None
                else None
            ),
            metrics=tuple(metric_rows),
            timeline=tuple(
                cls._read_value(
                    tps_result,
                    "timeline",
                    default=(),
                )
                or ()
            ),
            trade_distribution=(
                cls._read_value(
                    tps_result,
                    "trade_distribution",
                    default=None,
                )
                if tps_result is not None
                else None
            ),
            performance=tps_result,
            exposure=(
                cls._read_value(
                    tps_result,
                    "exposure",
                    default=None,
                )
                if tps_result is not None
                else None
            ),
            pnl=(
                cls._read_value(
                    tps_result,
                    "pnl",
                    default=None,
                )
                if tps_result is not None
                else None
            ),
            domain_outputs=domain_outputs,
            domain_output_states=domain_output_states,
            domain_output_count=computed_count,
            domain_unavailable_count=unavailable_count,
            domains_executed=domains_executed,
            analytics_version=analytics_version,
            registry_snapshot_id=registry_snapshot_id,
            warnings=tuple(warnings),
            limitations=tuple(limitations),
            generated_at=generated_at,
        )

    @classmethod
    def _build_findings_state(
        cls,
        *,
        governance_metadata: Mapping[str, Any],
        generated_at: str,
    ) -> ClaimFindingsState:
        payload = governance_metadata.get("findings")
        if not isinstance(payload, Mapping):
            return ClaimFindingsState(generated_at=generated_at)

        return ClaimFindingsState(
            institutional_verdict=cls._read_value(
                payload, "institutional_verdict", "verdict"
            ),
            key_findings=tuple(cls._read_value(payload, "key_findings", default=()) or ()),
            strengths=tuple(cls._read_value(payload, "strengths", default=()) or ()),
            weaknesses=tuple(cls._read_value(payload, "weaknesses", default=()) or ()),
            observed_risks=tuple(cls._read_value(payload, "observed_risks", default=()) or ()),
            observed_controls=tuple(cls._read_value(payload, "observed_controls", default=()) or ()),
            confidence=cls._read_value(payload, "confidence"),
            recommendations=tuple(cls._read_value(payload, "recommendations", default=()) or ()),
            generated_at=generated_at,
        )

    @classmethod
    def _build_governance_state(
        cls,
        *,
        claim: Any,
        governance_metadata: Mapping[str, Any],
        generated_at: str,
    ) -> GovernanceState:
        payload = governance_metadata.get("governance")
        payload = payload if isinstance(payload, Mapping) else {}

        specification = getattr(claim, "specification", None)
        lifecycle = getattr(
            getattr(claim, "lifecycle", None),
            "lifecycle",
            None,
        )
        if lifecycle is not None:
            lifecycle = getattr(lifecycle, "value", lifecycle)

        return GovernanceState(
            lifecycle=lifecycle,
            version=cls._read_value(
                getattr(specification, "identity", None),
                "version_number",
            ),
            claim_graph=tuple(cls._read_value(payload, "claim_graph", default=()) or ()),
            lineage=tuple(cls._read_value(payload, "lineage", default=()) or ()),
            audit=tuple(cls._read_value(payload, "audit", default=()) or ()),
            network=tuple(cls._read_value(payload, "network", default=()) or ()),
            exposure=cls._read_value(payload, "exposure"),
            publication=cls._read_value(payload, "publication"),
            generated_at=generated_at,
        )

    @classmethod
    def _build_relationship_state(
        cls,
        *,
        governance_metadata: Mapping[str, Any],
        tvs_certificate: Any | None,
        generated_at: str,
    ) -> RelationshipState:
        payload = governance_metadata.get("relationships")
        payload = payload if isinstance(payload, Mapping) else {}

        certificate_id = cls._read_value(
            tvs_certificate,
            "certificate_id",
            "verification_certificate_id",
        )

        return RelationshipState(
            supports=tuple(cls._read_value(payload, "supports", default=()) or ()),
            consumed_by=tuple(cls._read_value(payload, "consumed_by", default=()) or ()),
            depends_on=tuple(cls._read_value(payload, "depends_on", default=()) or ()),
            related_claims=tuple(
                cls._read_value(payload, "related_claims", default=()) or ()
            ),
            verification_certificate=(
                str(certificate_id) if certificate_id is not None else None
            ),
            capital_assessment=cls._read_value(
                payload, "capital_assessment"
            ),
            generated_at=generated_at,
        )

    @classmethod
    def _build_public_trust_state(
        cls,
        *,
        governance_metadata: Mapping[str, Any],
        generated_at: str,
    ) -> PublicTrustState:
        payload = governance_metadata.get("public_trust")
        payload = payload if isinstance(payload, Mapping) else {}

        return PublicTrustState(
            public_url=cls._read_value(payload, "public_url"),
            verification_url=cls._read_value(payload, "verification_url"),
            qr=cls._read_value(payload, "qr"),
            disclosure=cls._read_value(payload, "disclosure"),
            redactions=tuple(cls._read_value(payload, "redactions", default=()) or ()),
            public_summary=cls._read_value(payload, "public_summary"),
            institutional_summary=cls._read_value(
                payload, "institutional_summary"
            ),
            generated_at=generated_at,
        )

    @classmethod
    def _build_governance_history_state(
        cls,
        *,
        governance_metadata: Mapping[str, Any],
        generated_at: str,
    ) -> GovernanceHistoryState:
        payload = governance_metadata.get("governance_history")
        payload = payload if isinstance(payload, Mapping) else {}

        return GovernanceHistoryState(
            audit_timeline=tuple(
                cls._read_value(payload, "audit_timeline", default=()) or ()
            ),
            disputes=tuple(cls._read_value(payload, "disputes", default=()) or ()),
            reviews=tuple(cls._read_value(payload, "reviews", default=()) or ()),
            challenges=tuple(cls._read_value(payload, "challenges", default=()) or ()),
            approvals=tuple(cls._read_value(payload, "approvals", default=()) or ()),
            generated_at=generated_at,
        )


    @staticmethod
    def _claim_evidence_universe_types() -> tuple[str, ...]:
        """Return all evidence classes declared across the canonical claim matrix.

        Materialization first discovers the registered evidence universe and
        only then applies the current claim's requirement contract. This keeps
        claim requirements from becoming a retrieval whitelist while retaining
        the Registry's bounded type query.
        """
        values: set[str] = set()
        for requirements in CLAIM_EVIDENCE_MATRIX.values():
            for requirement in requirements:
                evidence_type = getattr(
                    requirement,
                    "evidence_type",
                    None,
                )
                if evidence_type:
                    values.add(
                        str(
                            getattr(
                                evidence_type,
                                "value",
                                evidence_type,
                            )
                        ).strip().upper()
                    )
        return tuple(sorted(values))


    @staticmethod
    def _load_registry_context(
        *,
        workspace_id: int,
        claim_id: int,
        claim_type: ClaimType,
        scope: ClaimScope,
    ) -> Any:
        """
        Request the canonical Registry evidence universe supported by the
        currently-installed registry service. The current claim's requirement
        profile is interpreted after retrieval so it cannot become a retrieval
        whitelist.
        """
        loader = get_v2_claim_registry_context
        parameters = inspect.signature(loader).parameters
        # The claim matrix is the single source of truth for which evidence
        # classes a claim may consume. Normalize only representation here:
        # evidence class semantics remain owned by the matrix/registry.
        required_types = ClaimMaterializationService._claim_evidence_universe_types()

        kwargs: dict[str, Any] = {}
        if "source_snapshot_id" in parameters:
            kwargs["source_snapshot_id"] = None
        if "claim_id" in parameters:
            kwargs["claim_id"] = claim_id
        if "claim_type" in parameters:
            kwargs["claim_type"] = claim_type
        if "scope" in parameters:
            kwargs["scope"] = scope
        if "required_evidence_types" in parameters:
            kwargs["required_evidence_types"] = required_types
        elif "evidence_types" in parameters:
            kwargs["evidence_types"] = required_types

        return loader(workspace_id, **kwargs)

    def _run_tvs(
        self,
        *,
        claim: Any,
        workspace: Any,
        claim_id: int,
        workspace_id: int,
        registry_context: Mapping[str, Any],
        tps_result: Any,
        scope: ClaimScope,
        snapshot_id: str | None,
    ) -> Any:
        generated_at = self._now_datetime()
        verification_scope = self._build_verification_scope(
            claim_id=claim_id,
            workspace_id=workspace_id,
            scope=scope,
            claim=claim,
        )

        # TVS owns verification computation. The materializer only creates a
        # request-ready snapshot and delegates verification to the TVS runtime.
        # The TPS result is carried as already-computed state in snapshot metadata
        # so the existing VerificationSnapshot constructor remains compatible.
        from app.services.verification_v2.runtime.models import (
            VerificationSnapshot,
        )

        snapshot = VerificationSnapshot(
            claim_schema_id=claim_id,
            workspace_id=workspace_id,
            claim=claim,
            workspace=workspace,
            registry_context=dict(registry_context),
            created_at=self._now_datetime().timestamp(),
            source_snapshot_id=snapshot_id,
            metadata={
                "purpose": verification_scope.purpose,
                "period_start": verification_scope.period_start,
                "period_end": verification_scope.period_end,
                "claim_type": (
                    getattr(
                        getattr(
                            getattr(claim, "specification", None),
                            "claim_type",
                            None,
                        ),
                        "value",
                        getattr(
                            getattr(claim, "specification", None),
                            "claim_type",
                            None,
                        ),
                    )
                ),
                "tps_performance": tps_result,
                "materialization_snapshot_id": snapshot_id,
            },
        )

        result = self.tvs_runtime.verify_snapshot(
            snapshot
        )

        _ = generated_at
        return result.certificate

    @staticmethod
    def _build_das_scope(
        *,
        claim: Any,
        scope: ClaimScope,
    ) -> AnalyticsScope:
        """Build a claim-scoped DAS analytics boundary from canonical claim scope."""
        claim_id = ClaimMaterializationService._require_claim_id(claim)
        workspace_id = ClaimMaterializationService._require_workspace_id(
            claim,
            None,
        )
        claim_type = getattr(
            getattr(claim, "specification", None),
            "claim_type",
            None,
        )
        claim_version = getattr(
            getattr(
                getattr(claim, "specification", None),
                "identity",
                None,
            ),
            "version_number",
            None,
        )

        return AnalyticsScope(
            workspace_id=workspace_id,
            claim_id=claim_id,
            period_start=scope.period_start,
            period_end=scope.period_end,
            metadata={
                "claim_type": (
                    claim_type.value
                    if claim_type is not None and hasattr(claim_type, "value")
                    else claim_type
                ),
                "claim_version": claim_version,
            },
        )

    @staticmethod
    def _build_tps_scope(
        *,
        claim: Any,
        scope: ClaimScope,
    ) -> PerformanceScope:
        claim_id = ClaimMaterializationService._require_claim_id(claim)
        return PerformanceScope(
            workspace_id=ClaimMaterializationService._require_workspace_id(claim, None),
            claim_schema_id=claim_id,
            period_type=PerformancePeriodType.CLAIM,
            period_start=scope.period_start,
            period_end=scope.period_end,
            member_ids=tuple(scope.member_ids),
            account_ids=tuple(scope.account_ids),
            symbols=tuple(scope.symbols),
            strategy_tags=tuple(
                getattr(scope, "strategies", ())
            ),
            excluded_trade_ids=tuple(
                getattr(scope, "excluded_trade_ids", ())
            ),
            locked_trade_ids=tuple(
                getattr(scope, "locked_trade_ids", ())
            ),
            metadata={
                "claim_type": getattr(
                    getattr(claim, "specification", None),
                    "claim_type",
                    None,
                ).value
                if getattr(
                    getattr(claim, "specification", None),
                    "claim_type",
                    None,
                ) is not None
                else None,
            },
        )

    @staticmethod
    def _build_verification_scope(
        *,
        claim_id: int,
        workspace_id: int,
        scope: ClaimScope,
        claim: Any,
    ) -> Any:
        from app.services.verification_v2.verification_models import (
            VerificationScope,
        )

        verification_method = getattr(
            getattr(claim, "specification", None),
            "verification_method",
            None,
        )
        methodology = None
        if verification_method is not None:
            methodology = getattr(
                verification_method,
                "engine",
                None,
            )

        return VerificationScope(
            claim_schema_id=claim_id,
            workspace_id=workspace_id,
            purpose="CLAIM_VERIFICATION",
            methodology=methodology,
            period_start=scope.period_start,
            period_end=scope.period_end,
            metadata={
                "claim_type": getattr(
                    getattr(claim, "specification", None),
                    "claim_type",
                    None,
                ).value
                if getattr(
                    getattr(claim, "specification", None),
                    "claim_type",
                    None,
                ) is not None
                else None,
            },
        )

    @staticmethod
    def _build_engine_registry_context(
        *,
        registry_context: Any,
        eligibility: ClaimEvidenceEligibilityResult,
        include_mapped_evidence: bool = False,
    ) -> dict[str, Any]:
        if isinstance(registry_context, Mapping):
            envelope = dict(registry_context)
        else:
            envelope = {
                "evidence": getattr(
                    registry_context,
                    "evidence",
                    {},
                ),
                "evidence_profile": getattr(
                    registry_context,
                    "evidence_profile",
                    None,
                ),
                "reconciliation_context": getattr(
                    registry_context,
                    "reconciliation_context",
                    {},
                ),
                "coverage_context": getattr(
                    registry_context,
                    "coverage_context",
                    {},
                ),
                "freshness_context": getattr(
                    registry_context,
                    "freshness_context",
                    {},
                ),
                "authority_context": getattr(
                    registry_context,
                    "authority_context",
                    {},
                ),
                "independence_context": getattr(
                    registry_context,
                    "independence_context",
                    {},
                ),
                "dependency_context": getattr(
                    registry_context,
                    "dependency_context",
                    {},
                ),
                "sufficiency_context": getattr(
                    registry_context,
                    "sufficiency_context",
                    {},
                ),
                "metadata": getattr(
                    registry_context,
                    "metadata",
                    {},
                ),
            }

        envelope["eligible_evidence"] = dict(
            eligibility.eligible_evidence
        )
        envelope["excluded_evidence"] = dict(
            eligibility.excluded_evidence
        )
        envelope["claim_evidence"] = dict(
            eligibility.claim_evidence
        )
        envelope["evidence"] = dict(
            eligibility.claim_evidence
            if include_mapped_evidence
            else eligibility.eligible_evidence
        )

        # The Evidence Registry context is workspace-scoped upstream. Once
        # eligibility has been resolved, only the claim-scoped projection may
        # cross the Claim Operations -> TPS/TVS boundary. In particular, the
        # original workspace evidence_profile must not leak its total_objects
        # value into the claim state (for example 67,527 workspace objects on
        # a Trading claim).
        original_profile = envelope.get("evidence_profile")
        profile = dict(original_profile) if isinstance(original_profile, Mapping) else {}
        # Preserve claim-relevant Registry quality/state metadata.
        #
        # The Registry remains the authority for these states. We only promote
        # already-computed values into the claim-scoped profile so UCS can
        # expose them through EvidenceStateSummary.
        context_aliases = (
            ("coverage_context", "coverage"),
            ("freshness_context", "freshness"),
            ("reconciliation_context", "reconciliation"),
        )

        for context_key, profile_key in context_aliases:
            context_value = envelope.get(context_key)

            if not isinstance(context_value, Mapping):
                continue

            if profile.get(profile_key) is None:
                profile_value = (
                    context_value.get(profile_key)
                    or context_value.get("state")
                    or context_value.get("status")
                )
                if profile_value is not None:
                    profile[profile_key] = profile_value

        # Promote already-computed quality metadata using explicit aliases.
        if profile.get("evidence_quality") is None:
            for key in (
                "quality",
                "evidence_quality",
                "quality_state",
                "overall_quality",
            ):
                value = profile.get(key)
                if value is not None:
                    profile["evidence_quality"] = value
                    break

        if profile.get("primary_tier") is None:
            for key in (
                "primary_tier",
                "primary_evidence_tier",
                "tier",
            ):
                value = profile.get(key)
                if value is not None:
                    profile["primary_tier"] = value
                    break
        eligible_count = eligibility.counts["eligible"]
        mapped_count = eligibility.counts.get("mapped", 0)
        claim_evidence_types = tuple(
            sorted(eligibility.claim_evidence.keys())
        )
        claim_evidence_type_counts = {
            str(key).upper(): len(values)
            for key, values in eligibility.claim_evidence.items()
            if isinstance(values, (list, tuple, set))
        }
        eligible_types = tuple(sorted(eligibility.eligible_evidence.keys()))
        eligible_type_counts = {
            str(key).upper(): len(values)
            for key, values in eligibility.eligible_evidence.items()
            if isinstance(values, (list, tuple, set))
        }
        eligible_sources = tuple(
            sorted(
                {
                    str(provider).strip()
                    for record in eligibility.records
                    if record.eligible
                    for provider in (
                        (
                            ClaimMaterializationService._read_evidence_value(
                                ClaimMaterializationService._eligible_record_value(record),
                                "provider_name",
                                "provider",
                                default=None,
                            )
                        ),
                    )
                    if provider is not None and str(provider).strip()
                }
            )
        )

        evidence_capabilities = (
            ClaimMaterializationService._build_evidence_capabilities(
                eligibility=eligibility,
            )
        )

        profile.update(
            {
                "claim_scoped": True,
                "total_objects": mapped_count,
                "evidence_count": mapped_count,
                "total_records": mapped_count,
                "evidence_types": list(claim_evidence_types),
                "evidence_type_count": len(claim_evidence_types),
                "evidence_type_counts": dict(claim_evidence_type_counts),
                "eligible_evidence_count": eligible_count,
                "eligible_evidence_types": list(eligible_types),
                "eligible_evidence_type_counts": dict(eligible_type_counts),
                "providers": list(eligible_sources),
                "provider_count": len(eligible_sources),
                "claim_evidence_by_type": dict(
                    eligibility.metadata.get(
                        "claim_evidence_by_type",
                        {},
                    )
                ),
                "claim_evidence_types": list(
                    eligibility.metadata.get(
                        "claim_evidence_types",
                        (),
                    )
                ),
                "excluded_evidence_by_type": dict(
                    eligibility.metadata.get(
                        "excluded_evidence_by_type",
                        {},
                    )
                ),
                "required_evidence_types": list(
                    eligibility.metadata.get("required_evidence_types", ())
                ),
                "eligible_evidence_by_type": dict(
                    eligibility.metadata.get("eligible_evidence_by_type", {})
                ),
                "eligible_evidence_types": list(
                    eligibility.metadata.get("eligible_evidence_types", ())
                ),
                "missing_required": list(
                    eligibility.missing_required_requirements
                ),
                "evidence_capabilities": list(
                    evidence_capabilities
                ),
            }
        )

        required_count = eligibility.counts["required_requirements"]
        missing_count = eligibility.counts["missing_required_requirements"]
        matched_required = max(required_count - missing_count, 0)

        # This is requirement-presence coverage, not a fabricated object-level
        # ratio. Preserve the basis in the payload so consumers can distinguish
        # it from a registry-computed object coverage metric.
        profile["required_requirement_count"] = required_count
        profile["matched_required_requirement_count"] = matched_required
        profile["missing_required_requirement_count"] = missing_count
        profile["coverage_ratio"] = (
            matched_required / required_count
            if required_count > 0
            else None
        )
        profile["coverage"] = {
            "coverage_ratio": profile["coverage_ratio"],
            "basis": "required_evidence_requirement_presence",
        }

        envelope["evidence_profile"] = profile

        metadata = dict(envelope.get("metadata") or {})
        metadata.update(
            {
                "claim_evidence_eligibility": {
                    "registered": eligibility.counts["registered"],
                    "eligible": eligibility.counts["eligible"],
                    "excluded": eligibility.counts["excluded"],
                    "required_requirements": eligibility.counts["required_requirements"],
                    "missing_required_requirements": eligibility.missing_required_requirements,
                    "claim_scoped": True,
                    "required_evidence_types": eligibility.metadata.get(
                        "required_evidence_types", ()
                    ),
                    "eligible_evidence_by_type": eligibility.metadata.get(
                        "eligible_evidence_by_type", {}
                    ),
                    "evidence_capabilities": evidence_capabilities,
                },
            }
        )
        envelope["metadata"] = metadata
        return envelope


    @staticmethod
    def _build_evidence_capabilities(
        *,
        eligibility: ClaimEvidenceEligibilityResult,
    ) -> tuple[Mapping[str, Any], ...]:
        """
        Build the claim-scoped evidence capability map.

        This is a semantic projection only. It does not calculate any
        analytics and does not determine institutional sufficiency.

        The capability catalog describes what an evidence class can support;
        eligibility determines whether that evidence is actually available
        for this claim.
        """
        capabilities: list[Mapping[str, Any]] = []

        requirements_by_type: dict[str, list[Any]] = {}

        for requirement in eligibility.requirements:
            evidence_type = str(
                getattr(
                    requirement,
                    "evidence_type",
                    "",
                )
            ).upper()

            if not evidence_type:
                continue

            requirements_by_type.setdefault(
                evidence_type,
                [],
            ).append(requirement)

        claim_evidence_by_type = getattr(
            eligibility,
            "claim_evidence",
            {},
        )
        eligible_by_type = eligibility.eligible_evidence

        for evidence_type, requirements in requirements_by_type.items():
            capability = EVIDENCE_CAPABILITIES.get(
                evidence_type
            )

            if capability is None:
                continue

            # Eligibility stores evidence under semantic collection keys
            # (e.g. trades, executions, orders, positions), while the
            # requirement catalog uses evidence-class names (e.g. TRADE,
            # EXECUTION, ORDER, POSITION). Resolve both forms canonically
            # before declaring the capability unavailable.
            observed_items = ()

            expected_key = str(evidence_type).strip().lower().replace("-", "_").replace(" ", "_")
            expected_key = {
                "trade": "trades",
                "order": "orders",
                "execution": "executions",
                "position": "positions",
                "deal": "deals",
                "balance": "balances",
                "equity": "equities",
                "margin": "margins",
                "buying_power": "buying_power",
                "collateral": "collateral",
                "price": "prices",
                "quote": "quotes",
                "market_data": "market_data",
            }.get(expected_key, expected_key)

            for key, values in claim_evidence_by_type.items():
                normalized_key = (
                    str(key)
                    .strip()
                    .lower()
                    .replace("-", "_")
                    .replace(" ", "_")
                )
                if normalized_key == expected_key:
                    observed_items = values
                    break

            observed_count = len(observed_items)

            eligible_items = ()
            for key, values in eligible_by_type.items():
                normalized_key = (
                    str(key)
                    .strip()
                    .lower()
                    .replace("-", "_")
                    .replace(" ", "_")
                )
                if normalized_key == expected_key:
                    eligible_items = values
                    break

            eligible_count_for_type = len(eligible_items)

            levels = tuple(
                sorted(
                    {
                        str(
                            getattr(
                                requirement.level,
                                "value",
                                requirement.level,
                            )
                        )
                        for requirement in requirements
                    }
                )
            )

            roles = tuple(
                sorted(
                    {
                        str(
                            getattr(
                                requirement.role,
                                "value",
                                requirement.role,
                            )
                        )
                        for requirement in requirements
                    }
                )
            )

            if eligible_count_for_type > 0:
                state = EvidenceCapabilityState.OBSERVED.value
            elif observed_count > 0:
                state = EvidenceCapabilityState.PARTIAL.value
            else:
                state = EvidenceCapabilityState.UNAVAILABLE.value

            capabilities.append(
                {
                    "evidence_type": evidence_type,
                    "state": state,
                    "observed_count": observed_count,
                    "eligible_count": eligible_count_for_type,
                    "requirement_levels": levels,
                    "roles": roles,
                    "establishes": capability.establishes,
                    "derived_outputs": capability.derived_outputs,
                    "processing_domain": capability.processing_domain,
                    "downstream_domains": capability.downstream_domains,
                    "minimum_inputs": capability.minimum_inputs,
                    "notes": capability.notes,
                }
            )

        return tuple(
            sorted(
                capabilities,
                key=lambda item: str(
                    item.get("evidence_type", "")
                ),
            )
        )


    @classmethod
    def _eligible_record_value(cls, record: Any) -> Any:
        """Return the underlying Registry evidence object when available."""
        for name in (
            "evidence",
            "evidence_object",
            "object",
            "registry_object",
            "source_record",
        ):
            value = cls._read_value(record, name, default=None)
            if value is not None:
                return value
        return record


    @staticmethod
    def _resolve_claim_type(
        claim: Any,
        requested: ClaimType | None,
    ) -> ClaimType:
        if requested is not None:
            return requested

        value = getattr(
            getattr(claim, "specification", None),
            "claim_type",
            None,
        )
        if isinstance(value, ClaimType):
            return value
        if value is not None:
            return ClaimType(str(value))
        raise ClaimMaterializationError(
            "Claim does not expose a canonical claim_type."
        )

    @staticmethod
    def _resolve_scope(
        claim: Any,
        requested: ClaimScope | None,
    ) -> ClaimScope:
        if requested is not None:
            return requested

        specification = getattr(claim, "specification", None)
        scope = getattr(specification, "scope", None)
        if isinstance(scope, ClaimScope):
            return scope

        raise ClaimMaterializationError(
            "Claim does not expose a canonical ClaimScope."
        )

    @staticmethod
    def _require_claim_id(claim: Any) -> int:
        identity = getattr(
            getattr(claim, "specification", None),
            "identity",
            None,
        )
        claim_id = getattr(identity, "claim_id", None)
        if claim_id is None:
            raise ClaimMaterializationError(
                "Canonical claim identity is missing claim_id."
            )
        return int(claim_id)

    @staticmethod
    def _require_workspace_id(
        claim: Any,
        workspace: Any | None,
    ) -> int:
        if workspace is not None:
            workspace_id = getattr(workspace, "id", None)
            if workspace_id is not None:
                return int(workspace_id)

        identity = getattr(
            getattr(claim, "specification", None),
            "identity",
            None,
        )
        workspace_id = getattr(identity, "workspace_id", None)
        if workspace_id is None:
            raise ClaimMaterializationError(
                "Canonical claim identity is missing workspace_id."
            )
        return int(workspace_id)

    @staticmethod
    def _require_version(claim: Any) -> int:
        identity = getattr(
            getattr(claim, "specification", None),
            "identity",
            None,
        )
        version = getattr(identity, "version_number", None)
        if version is None:
            raise ClaimMaterializationError(
                "Canonical claim identity is missing version_number."
            )
        return int(version)

    @staticmethod
    def _registry_snapshot_id(registry_context: Any) -> str | None:
        if isinstance(registry_context, Mapping):
            metadata = registry_context.get("metadata") or {}
            return str(
                metadata.get("registry_snapshot_id")
                or metadata.get("snapshot_id")
                or registry_context.get("source_snapshot_id")
            ) if (
                metadata.get("registry_snapshot_id")
                or metadata.get("snapshot_id")
                or registry_context.get("source_snapshot_id")
            ) else None

        return getattr(
            registry_context,
            "source_snapshot_id",
            None,
        )

    @classmethod
    def _build_composite_snapshot_id(
        cls,
        *,
        registry_context: Any,
        claim_id: int,
        version_number: int,
    ) -> str:
        registry_id = cls._registry_snapshot_id(registry_context)
        base = registry_id or "registry"
        return f"ucs-v2:{claim_id}:{version_number}:{base}"

    @staticmethod
    def _now_datetime() -> datetime:
        return datetime.now(timezone.utc)

    @classmethod
    def _now_iso(cls) -> str:
        return (
            cls._now_datetime()
            .astimezone(timezone.utc)
            .isoformat()
            .replace("+00:00", "Z")
        )


__all__ = [
    "ClaimMaterializationError",
    "ClaimMaterializationResult",
    "ClaimMaterializationService",
]
