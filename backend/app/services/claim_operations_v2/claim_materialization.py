from __future__ import annotations

"""
TTL V2 claim materialization orchestration.

This service is an orchestration boundary only.

It never calculates performance, domain analytics, or verification metrics itself.
TPS, DAS, and TVS remain the computation authorities for their respective domains.
"""

from dataclasses import asdict, dataclass, replace
from uuid import uuid4
from datetime import datetime, timezone
import gc
import inspect
import re
from time import perf_counter, sleep
from threading import Event, Thread
from typing import Any, Callable, Mapping, Sequence

from sqlalchemy.exc import OperationalError

from .claim_service import (
    CanonicalIntegrationEnvelope,
    ClaimOperationsService,
)
from .analytical_change_observations import build_analytical_change_observations
from .claim_context import ClaimContextBuilder
from .authority_ontology import AUTHORITY_ONTOLOGY_VERSION, normalize_authority_instrument, normalize_authority_type
from .requirement_policy import (
    REQUIREMENT_POLICY_VERSION,
    requirement_profile_summary,
    resolve_authority_requirement,
)
from .audit_service import UCSSAuditService
from .downstream_materialization import DownstreamMaterializationService
from .evidence_taxonomy import (
    canonical_evidence_type,
    raw_evidence_types_for_semantic_type,
    semantic_types_for_evidence_type,
    storage_collection_key,
)
from .evidence_eligibility import (
    ClaimEvidenceEligibilityResolver,
    ClaimEvidenceEligibilityResult,
)
from app.services.evidence_contract_v2.registry import build_evidence_inventory, claim_analytical_contract, contract_evidence_types

from .models import (
    CLAIM_EVIDENCE_MATRIX,
    CROSS_PILLAR_CLAIM_CAPABILITIES,
    EVIDENCE_CAPABILITIES,
    ENGINE_EVIDENCE_TYPES,
    AuthorityModel,
    EvidenceCapabilityState,
    AnalyticsState,
    ClaimFindingsState,
    ClaimScope,
    ClaimType,
    EvidenceOrigin,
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
from app.services.performance_v2.registry_adapter import TPSRegistryAdapter
from app.services.analytics_v2.analytics_service import DASService
from app.services.analytics_v2.registry_adapter import DASRegistryAdapter
from app.services.analytics_v2.models import AnalyticsScope
from app.services.verification_v2.runtime.runtime_service import TVSRuntime
from app.services.source_native_contract_v2 import (
    DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG,
    SourceNativeMappingCatalog,
)
import app.services.currency_v2 as currency_v2
from app.services.currency_v2 import (
    CurrencyNormalizationMode,
    normalize_registry_context_for_downstream,
)
from app.services.evidence_reasoning_v2 import EvidenceReasoningService
from app.services.temporal_trust_v2 import TemporalTrustService
from app.services.trust_intelligence_v2 import TrustIntelligenceService
from app.services.trust_intelligence_v2.pillar_intelligence import build_workspace_pillar_claim_history
from .claim_integrity_monitor import ClaimIntegrityMonitorV2
from .memory_telemetry import process_memory_snapshot, trim_process_heap

from .source_metric_intelligence import (
    build_requirement_metric_alternatives,
    build_source_metric_inventory,
)


def _registry_item_value(item: Any, *names: str) -> Any:
    """Read evidence metadata without flattening source-native keys over canonical fields."""
    for name in names:
        value = item.get(name) if isinstance(item, Mapping) else getattr(item, name, None)
        if value is not None:
            return value
    for container_name in (
        "metadata", "canonical_payload", "provenance_payload", "custom_fields",
        "source_metric", "institutional_source_fields", "institutional_source_scope",
    ):
        container = item.get(container_name) if isinstance(item, Mapping) else getattr(item, container_name, None)
        if container is None:
            continue
        for name in names:
            value = container.get(name) if isinstance(container, Mapping) else getattr(container, name, None)
            if value is not None:
                return value
    return None


# Graph projections are created by TrustIntelligenceService from canonical TI
# state, retained Temporal Trust history and source-owned event records.  The
# compact UCS analytics adapter below enriches population summaries, but it is
# not a graph projector.  Keep these graph-bearing fields when the compact
# adapter is merged into the original canonical TI elite projection.
_TI_ELITE_GRAPH_FIELDS: tuple[str, ...] = (
    "institutional_trust_state_timeline",
    "trust_pillar_matrix",
    "trust_composition_graph",
    "trust_layer_composition_graph",
    "trust_verification_composition_graph",
    "trust_analytical_composition_graph",
    "trust_driver_graph",
    "trust_state_determination_trace_graph",
    "trust_driver_interaction_graph",
    "trust_layer_driver_heatmap",
    "trust_stability_timeline",
    "verification_coverage_graph",
    "pillar_coverage_heatmap_graph",
    "capital_allocation_readiness_state_graph",
    "confidence_evidence_quality_graph",
    "cross_pillar_dependency_graph",
    "pillar_intelligence_relationship_graph",
    "analytical_relationship_graph",
    "workspace_claim_lineage_graph",
    "pillar_trust_state_evolution_graph",
    "revalidation_graph",
    "current_trust_state_timeline",
    "trust_intelligence_trust_state_timeline",
    "historical_trust_state_timeline",
    "trust_trend_timeline",
    "trust_observations",
)


def _merge_ti_elite_analytics_with_canonical_graphs(
    compact_analytics: Mapping[str, Any] | None,
    canonical_elite_analytics: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Merge compact population analytics without discarding canonical graphs.

    ``to_claim_projection`` has already built source-owned TI graph projections.
    ``_build_trust_intelligence_elite_analytics`` adds the UCS cross-pillar
    population summary but does not reproduce those graphs.  Graph fields from
    the canonical projection therefore take precedence; compact summary fields
    remain authoritative for the additional UCS population view.
    """
    merged = dict(compact_analytics or {})
    canonical = dict(canonical_elite_analytics or {})

    for key in _TI_ELITE_GRAPH_FIELDS:
        if key in canonical:
            merged[key] = canonical[key]

    canonical_graphs = canonical.get("graphs")
    if isinstance(canonical_graphs, Mapping):
        merged["graphs"] = dict(canonical_graphs)

    # Preserve the canonical semantic subdomain registry if the compact
    # adapter does not define a replacement.  The top-level TI projection also
    # retains its own subdomains sibling; this keeps both materializer shapes
    # compatible for readers on older projection generations.
    for key in ("subdomains", "subdomain_contract_version", "output_metadata"):
        if key in canonical and key not in merged:
            merged[key] = canonical[key]

    return merged


def _registry_semantic_types(registry_context: Any) -> set[str]:
    """Resolve allow-listed institutional record types/metric keys from Registry rows."""
    if not isinstance(registry_context, Mapping):
        return set()
    evidence = registry_context.get("evidence")
    if not isinstance(evidence, Mapping):
        return set()
    semantics: set[str] = set()
    for collection_type, items in evidence.items():
        fallback_type = str(getattr(collection_type, "value", collection_type)).strip()
        for item in tuple(items or ()):
            raw_type = _registry_item_value(item, "evidence_type", "type", "kind") or fallback_type
            source_record_type = _registry_item_value(
                item, "institutional_source_record_type", "source_record_type", "record_type"
            )
            metric_key = _registry_item_value(item, "source_metric_key", "metric_key")
            semantics.update(
                str(value).strip().lower()
                for value in semantic_types_for_evidence_type(
                    raw_type,
                    institutional_source_record_type=source_record_type,
                    source_metric_key=metric_key,
                )
                if str(value).strip()
            )
    return semantics


class ClaimMaterializationError(RuntimeError):
    """Raised when a claim cannot be materialized safely."""


@dataclass(frozen=True, slots=True)
class ClaimMaterializationResult:
    """Result of one claim/version materialization run."""

    workspace_id: int
    claim_id: int
    version_number: int
    claim_type: ClaimType
    eligibility: ClaimEvidenceEligibilityResult | None
    tps_result: Any | None
    tvs_certificate: Any | None
    snapshot_bundle: Any
    composite_snapshot_id: str
    generated_at: str
    elapsed_seconds: float
    metadata: Mapping[str, Any]
    das_result: Any | None = None
    normalized_calculation_context: Any | None = None
    evidence_reasoning_context: Any | None = None
    calculation_run_id: str | None = None

    @property
    def tps_available(self) -> bool:
        return self.tps_result is not None

    @property
    def tvs_available(self) -> bool:
        return self.tvs_certificate is not None

    @property
    def das_available(self) -> bool:
        return self.das_result is not None


def _bind_analytical_observations_to_snapshot(
    observations: Sequence[Mapping[str, Any]],
    snapshot_id: str,
) -> tuple[dict[str, Any], ...]:
    """Bind precomputed observations to the exact immutable revision identity.

    Observation values are computed before persistence to release the previous
    snapshot bundle, but source references must use the revision ID returned by
    the canonical persistence boundary.
    """
    token = str(snapshot_id or "").strip()
    if not token:
        raise ValueError("Analytical observations require the persisted snapshot ID.")
    bound: list[dict[str, Any]] = []
    for raw in observations or ():
        item = dict(raw)
        metadata = dict(item.get("metadata") or {})
        metadata["snapshot_id"] = token
        metadata["current_snapshot_id"] = token
        item["metadata"] = metadata
        item["source_reference"] = token
        bound.append(item)
    return tuple(bound)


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
    }

    PROGRESS_PHASES: tuple[tuple[str, str], ...] = (
        ("registry", "Evidence Registry"),
        ("cross_pillar", "Cross-Pillar Snapshot Projection"),
        ("governance", "Governance"),
        ("eligibility", "Evidence Eligibility"),
        ("registry_projections", "Evidence Projections"),
        ("cns", "Normalization"),
        ("tps", "Trading Performance"),
        ("das", "Domain Analytics"),
        ("reasoning", "Evidence Reasoning"),
        ("tvs", "Verification"),
        ("downstream", "Claim Intelligence"),
        ("snapshot_build", "Snapshot Assembly"),
        ("persistence", "Finalizing Institutional State"),
    )

    @staticmethod
    def _emit_progress(
        callback: Callable[[Mapping[str, Any]], None] | None,
        *,
        status: str,
        phase: str,
        progress_percent: int,
        stage_index: int,
        stage_count: int,
        message: str,
        snapshot_id: str | None = None,
    ) -> None:
        if callback is None:
            return
        event: dict[str, Any] = {
            "status": status,
            "phase": phase,
            "stage": message,
            "stage_index": stage_index,
            "stage_count": stage_count,
            "progress_percent": max(0, min(100, int(progress_percent))),
        }
        memory = process_memory_snapshot()
        if memory is not None:
            event["memory"] = memory
        if snapshot_id is not None:
            event["snapshot_id"] = snapshot_id
        try:
            callback(event)
        except Exception:
            pass

    def __init__(
        self,
        *,
        claim_service: ClaimOperationsService,
        tps_service: TPSService | None = None,
        das_service: DASService | None = None,
        tvs_runtime: TVSRuntime | None = None,
        eligibility_resolver: ClaimEvidenceEligibilityResolver | None = None,
        governance_service: Any | None = None,
        audit_service: Any | None = None,
        temporal_trust_service: TemporalTrustService | None = None,
        # Backward-compatible injection slot. IIS is no longer invoked from
        # Claim Operations materialization; the parameter is intentionally ignored
        # until the real Investigation Center domain contract is integrated.
        investigation_service: Any | None = None,
        currency_normalization_service: Any | None = None,
        reporting_currency_resolver: Callable[[int], str] | None = None,
        source_native_mapping_catalog: SourceNativeMappingCatalog | None = None,
        proof_alternative_registry: Any | None = None,
    ) -> None:
        self.claim_service = claim_service
        # Only a server-approved registry can define proof alternatives. The
        # default remains disabled until the owning composition root injects it.
        self.proof_alternative_registry = proof_alternative_registry
        self.source_native_mapping_catalog = source_native_mapping_catalog or DEFAULT_SOURCE_NATIVE_MAPPING_CATALOG
        # Keep CNS as an explicit injectable dependency while resolving the
        # package-level configured service at materialization time when no
        # override is supplied. This avoids freezing a mutable module-level
        # service reference during Python import.
        self.currency_normalization_service = currency_normalization_service
        self.reporting_currency_resolver = reporting_currency_resolver
        # One server-owned catalog is injected into all default downstream
        # adapters. Custom injected services must be constructed with this same
        # catalog by their owner; source payloads are never a catalog source.
        catalog = self.source_native_mapping_catalog
        self.tps_service = tps_service or TPSService(
            registry_adapter=TPSRegistryAdapter(source_native_mapping_catalog=catalog)
        )
        self.das_service = das_service or DASService(
            registry_adapter=DASRegistryAdapter(source_native_mapping_catalog=catalog)
        )
        self.tvs_runtime = tvs_runtime or TVSRuntime(source_native_mapping_catalog=catalog)
        self.eligibility_resolver = (
            eligibility_resolver
            or ClaimEvidenceEligibilityResolver(source_native_mapping_catalog=catalog)
        )
        # V2 governance and audit evidence are supplied by their owning
        # producers. The orchestrator never fabricates history or opens a new
        # source of provider evidence. Audit reads are claim/version scoped.
        self.governance_service = governance_service
        self.audit_service = audit_service
        self.downstream_service = DownstreamMaterializationService()
        self.evidence_reasoning_service = EvidenceReasoningService()
        self.temporal_trust_service = temporal_trust_service

    def _recover_failed_database_transaction(self, owner: Any | None = None) -> None:
        """Roll back an aborted SQLAlchemy Session before a fallback continues.

        Materialization deliberately treats some audit/history reads as
        non-fatal fallbacks. A PostgreSQL statement error still aborts the
        current transaction, so the shared Session must be recovered before
        another query is attempted. Session.info (including verified RLS
        context) survives rollback and is reapplied by the after_begin hook.
        """
        candidates = (
            getattr(owner, "db", None),
            getattr(self.governance_service, "db", None),
            getattr(self.temporal_trust_service, "db", None),
            getattr(getattr(self.claim_service, "persistence", None), "db", None),
        )
        seen: set[int] = set()
        for session in candidates:
            if session is None or id(session) in seen:
                continue
            seen.add(id(session))
            # Do not roll back a healthy transaction for an ordinary domain or
            # serialization fallback; recover only an inactive/failed Session.
            if getattr(session, "is_active", True) is not False:
                continue
            rollback = getattr(session, "rollback", None)
            if not callable(rollback):
                continue
            try:
                rollback()
            except Exception:
                invalidate = getattr(session, "invalidate", None)
                if callable(invalidate):
                    try:
                        invalidate()
                    except Exception:
                        pass
            return

    @staticmethod
    def _start_phase_heartbeat(
        callback: Callable[[Mapping[str, Any]], None] | None,
        *,
        phase: str,
        stage_index: int,
        stage_count: int,
        start_percent: int,
        end_percent: int,
        message_prefix: str,
        interval_seconds: float = 3.0,
    ) -> tuple[Event, Thread]:
        """Keep long-running phases observable without fabricating completion."""
        stop_event = Event()
        started = perf_counter()

        def run() -> None:
            current = max(start_percent, 0)
            while not stop_event.wait(interval_seconds):
                elapsed = perf_counter() - started
                if current < max(end_percent - 1, start_percent):
                    current += 1
                ClaimMaterializationService._emit_progress(
                    callback,
                    status="RUNNING",
                    phase=phase,
                    progress_percent=current,
                    stage_index=stage_index,
                    stage_count=stage_count,
                    message=f"{message_prefix} ({elapsed:.0f}s elapsed)",
                )

        thread = Thread(
            target=run,
            name=f"claim-materialization-{phase}-heartbeat",
            daemon=True,
        )
        thread.start()
        return stop_event, thread


    @classmethod
    def _project_reputation_evidence_for_das(
        cls,
        *,
        das_evidence: Mapping[str, Any],
        eligibility: ClaimEvidenceEligibilityResult,
    ) -> tuple[dict[str, Any], dict[str, int]]:
        """Build the canonical Reputation collections expected by DAS.

        Claim eligibility owns the admissible evidence population.  Its storage
        collections intentionally retain the canonical Registry semantics, where
        COUNTERPARTY_RECORD is represented by ``counterparty_records``.  DAS uses
        the stable analytic vocabulary ``reviews``, ``references``,
        ``counterparties`` and ``external_validations``.  This projection bridges
        only that vocabulary difference after eligibility has already approved the
        records.  It never widens scope or re-admits excluded evidence.
        """
        eligible = getattr(eligibility, "eligible_evidence", {}) or {}
        projected = dict(das_evidence)
        counts: dict[str, int] = {}

        aliases: dict[str, tuple[str, ...]] = {
            "reviews": ("reviews", "review", "REVIEW"),
            "references": ("references", "reference", "REFERENCE"),
            "counterparties": (
                "counterparty_records",
                "counterparty_record",
                "counterparties",
                "counterparty",
                "COUNTERPARTY_RECORDS",
                "COUNTERPARTY_RECORD",
            ),
            "external_validations": (
                "external_validations",
                "external_validation",
                "EXTERNAL_VALIDATIONS",
                "EXTERNAL_VALIDATION",
            ),
        }

        for target_key, source_keys in aliases.items():
            values: list[Any] = []
            seen_ids: set[str] = set()

            for source_key in source_keys:
                source_values = eligible.get(source_key)
                if source_values is None:
                    continue
                if not isinstance(source_values, (list, tuple, set)):
                    source_values = (source_values,)

                for record in source_values:
                    value = cls._eligible_record_value(record)
                    if value is None:
                        continue

                    canonical_id = cls._read_evidence_value(
                        value,
                        "canonical_evidence_id",
                        "evidence_id",
                        "registry_evidence_id",
                        "id",
                        default=None,
                    )
                    if canonical_id not in (None, ""):
                        dedupe_key = f"canonical:{canonical_id}"
                    else:
                        dedupe_key = f"object:{id(value)}"

                    if dedupe_key in seen_ids:
                        continue
                    seen_ids.add(dedupe_key)
                    values.append(value)

            projected[target_key] = tuple(values)
            counts[target_key] = len(values)

        return projected, counts


    @classmethod
    def _overlay_compliance_account_context(
        cls,
        *,
        das_evidence: Mapping[str, Any],
        registry_context: Any | None = None,
        eligibility: ClaimEvidenceEligibilityResult,
    ) -> tuple[Mapping[str, Any], ...]:
        """Enrich the DAS-facing ACCOUNT projection with explicit account context.

        Some provider acquisitions (notably cTrader) persist account identity on the
        canonical ACCOUNT record while carrying account name, environment, operating
        state and currency on other claim-scoped evidence records. CNS may normalize
        those secondary records into a shape that no longer exposes every provider
        context field needed by the DAS-facing account table.

        This boundary repairs only the DAS-facing ACCOUNT rows:
        - only already-materialized ACCOUNT rows are retained;
        - secondary context is read only from the same claim-scoped Registry projection;
        - joins use explicit account identifiers only;
        - no provider/name/platform/temporal matching is used;
        - Compliance evidence eligibility is not broadened by this overlay;
        - existing explicit ACCOUNT values are preserved;
        - multiple explicit values remain plural rather than being arbitrarily collapsed.
        """
        account_values = tuple(
            value
            for value in (das_evidence.get("account") or ())
            if value is not None
        )
        if not account_values:
            return tuple()

        identifier_names = (
            "account_id",
            "broker_account_id",
            "gateway_account_id",
            "provider_account_id",
            "authenticated_account_id",
            "accountId",
            "brokerAccountId",
            "providerAccountId",
            "account_number",
            "login",
            "id",
            "number",
        )
        state_names = (
            "operating_state",
            "operatingState",
            "account_operating_state",
            "accountOperatingState",
            "account_state",
            "accountState",
            "account_status",
            "accountStatus",
            "operating_status",
            "operatingStatus",
            "trading_status",
            "tradingStatus",
            "state_name",
            "stateName",
            "status_name",
            "statusName",
            "state",
            "status",
        )
        account_name_names = (
            "account_name",
            "broker_account_name",
            "accountName",
            "account_label",
            "accountLabel",
            "display_account_name",
            "displayAccountName",
        )
        environment_names = (
            "account_environment",
            "accountEnvironment",
            "account_type",
            "accountType",
            "environment",
        )
        currency_names = (
            "account_currency",
            "accountCurrency",
            "account_currency_code",
            "accountCurrencyCode",
            "currency_code",
            "currencyCode",
            "base_currency",
            "baseCurrency",
            "deposit_currency",
            "depositCurrency",
            "currency",
        )

        def scalar_values(value: Any) -> tuple[str, ...]:
            if value is None:
                return ()
            if isinstance(value, Mapping):
                for wrapper in (
                    "value",
                    "code",
                    "name",
                    "id",
                    "state",
                    "status",
                    "currency",
                ):
                    wrapped = value.get(wrapper)
                    if wrapped is not None and wrapped is not value:
                        return scalar_values(wrapped)
                return ()
            if isinstance(value, (list, tuple, set, frozenset)):
                result: list[str] = []
                for item in value:
                    for normalized in scalar_values(item):
                        if normalized not in result:
                            result.append(normalized)
                return tuple(result)
            token = str(value).strip()
            return (token,) if token else ()

        def read_values(obj: Any, names: tuple[str, ...]) -> tuple[str, ...]:
            result: list[str] = []
            for name in names:
                value = cls._read_evidence_value(
                    obj,
                    name,
                    default=None,
                )
                for normalized in scalar_values(value):
                    if normalized not in result:
                        result.append(normalized)
            return tuple(result)

        # Keep the same explicit-placeholder semantics used by the canonical
        # DAS account projection. Placeholder text is not an observed state or
        # currency and must not create a false multi-valued conflict with a real
        # provider value (for example cTrader LIVE + ``NOT_SEPARATELY_SUPPLIED``).
        account_context_placeholder_tokens = {
            "UNKNOWN",
            "UNAVAILABLE",
            "NOT SUPPLIED",
            "NOT OBSERVED",
            "N/A",
            "NA",
            "NONE",
            "NULL",
            "NOT SEPARATELY SUPPLIED",
            "ENVIRONMENT NOT SEPARATELY SUPPLIED",
            "ACCOUNT NAME NOT SUPPLIED",
            "ACCOUNT ID NOT SUPPLIED",
            "ACCOUNT NAME NOT SEPARATELY SUPPLIED",
        }

        def is_explicit_account_context_value(value: Any) -> bool:
            token = str(value).strip().upper().replace("_", " ").replace("-", " ")
            token = " ".join(token.split())
            return bool(token) and token not in account_context_placeholder_tokens

        rows: list[dict[str, Any]] = []
        row_by_account_id: dict[str, dict[str, Any]] = {}

        for original in account_values:
            row = dict(original) if isinstance(original, Mapping) else {}
            account_ids = list(
                scalar_values(
                    row.get("account_id_values")
                )
            )
            if not account_ids:
                account_ids.extend(
                    read_values(
                        original,
                        identifier_names,
                    )
                )

            account_names = list(
                scalar_values(
                    row.get("account_name_values")
                )
            )
            if not account_names:
                account_names.extend(
                    read_values(
                        original,
                        (
                            "account_name",
                            "broker_account_name",
                            "accountName",
                            "name",
                            "display_name",
                            "label",
                        ),
                    )
                )

            row["account_id_values"] = list(dict.fromkeys(account_ids))
            row["account_name_values"] = list(dict.fromkeys(account_names))
            row["operating_state_values"] = list(
                dict.fromkeys(
                    value
                    for value in scalar_values(row.get("operating_state_values"))
                    if is_explicit_account_context_value(value)
                )
            )
            row["currency_values"] = list(
                dict.fromkeys(
                    value.upper()
                    for value in scalar_values(row.get("currency_values"))
                    if is_explicit_account_context_value(value)
                )
            )
            row.setdefault("source_evidence", list(
                scalar_values(row.get("source_evidence"))
            ))

            if row.get("operating_state") is not None:
                for value in scalar_values(row.get("operating_state")):
                    if (
                        is_explicit_account_context_value(value)
                        and value not in row["operating_state_values"]
                    ):
                        row["operating_state_values"].append(value)
            if row.get("account_state") is not None:
                for value in scalar_values(row.get("account_state")):
                    if (
                        is_explicit_account_context_value(value)
                        and value not in row["operating_state_values"]
                    ):
                        row["operating_state_values"].append(value)
            if row.get("account_currency") is not None:
                for value in scalar_values(row.get("account_currency")):
                    if (
                        is_explicit_account_context_value(value)
                        and value.upper() not in {
                            str(existing).upper()
                            for existing in row["currency_values"]
                        }
                    ):
                        row["currency_values"].append(value.upper())

            rows.append(row)
            for account_id in row["account_id_values"]:
                token = str(account_id).strip().casefold()
                if token:
                    row_by_account_id[token] = row

        # Compliance eligibility and account-context enrichment are different
        # boundaries. The current Compliance lifecycle contract permits Desktop/
        # Gateway evidence classes, while cTrader's explicit account context is
        # persisted by the Provider Reporting acquisition path. Do not promote
        # Provider Reporting records into Compliance evidence merely to render
        # context. Instead, read their explicit account-linked fields from the
        # already claim-scoped Registry projection.
        #
        # The eligibility result remains available for diagnostics; it still owns
        # what qualifies as Compliance evidence. This overlay only materializes
        # account name/environment/state/currency context for DAS presentation.
        eligible_evidence_by_type = (
            getattr(eligibility, "eligible_evidence", {})
            or {}
        )
        eligible_evidence_records: list[Any] = []
        if isinstance(eligible_evidence_by_type, Mapping):
            for values in eligible_evidence_by_type.values():
                if isinstance(values, (list, tuple, set, frozenset)):
                    eligible_evidence_records.extend(values)
        eligible_records = tuple(eligible_evidence_records)

        # Context enrichment must read the pre-CNS claim-scoped Registry projection
        # when available. Provider Reporting evidence is intentionally not eligible
        # as Compliance proof under CLAIM_EVIDENCE_MATRIX, but its explicit account
        # context is still valid observational context and must not disappear merely
        # because CNS reshaped downstream evidence. This keeps evidence eligibility
        # and account-context presentation as separate canonical boundaries.
        claim_scoped_context_records: list[Any] = []
        seen_context_keys: set[str] = set()

        def append_context_record(record: Any) -> None:
            if record is None:
                return
            canonical_id = cls._read_evidence_value(
                record,
                "canonical_evidence_id",
                "evidence_id",
                "id",
                default=None,
            )
            evidence_type = cls._read_evidence_value(
                record,
                "evidence_type",
                "record_type",
                "kind",
                "type",
                default=None,
            )
            if canonical_id is not None:
                key = f"canonical:{str(canonical_id)}"
            else:
                key = f"object:{id(record)}:{str(evidence_type or '')}"
            if key in seen_context_keys:
                return
            seen_context_keys.add(key)
            claim_scoped_context_records.append(record)

        if isinstance(registry_context, Mapping):
            # Prefer the serialized canonical ``evidence`` collections over the
            # parallel ``records`` list.  The Registry service exposes both
            # surfaces, but the raw records can be sparse ORM/domain objects while
            # the serialized evidence projection contains the fully preserved
            # provider/metadata context (including cTrader account state/currency).
            # Deduplicating in the opposite order would let the sparse object win
            # and silently discard those fields.
            raw_evidence = registry_context.get("evidence")
            if isinstance(raw_evidence, Mapping):
                for values in raw_evidence.values():
                    if isinstance(values, (list, tuple, set, frozenset)):
                        for record in values:
                            append_context_record(record)

            # Only use the parallel records surface for identifiers that were not
            # present in the canonical serialized evidence projection.
            raw_records = registry_context.get("records")
            if isinstance(raw_records, (list, tuple, set, frozenset)):
                for record in raw_records:
                    append_context_record(record)

        # Fallback to the DAS-facing normalized projection for compatibility with
        # direct unit callers that do not supply the raw Registry envelope.
        if not claim_scoped_context_records:
            for values in das_evidence.values():
                if isinstance(values, (list, tuple, set, frozenset)):
                    for record in values:
                        append_context_record(record)

        contextual_records = tuple(claim_scoped_context_records)

        enriched_rows: set[int] = set()
        enriched_name_values = 0
        enriched_environment_values = 0
        enriched_state_values = 0
        enriched_currency_values = 0
        contextual_record_count = 0

        for evidence in contextual_records:
            refs = read_values(
                evidence,
                identifier_names,
            )
            if not refs:
                continue

            account_names = tuple(
                value
                for value in read_values(evidence, account_name_names)
                if is_explicit_account_context_value(value)
            )
            environments = tuple(
                value
                for value in read_values(evidence, environment_names)
                if is_explicit_account_context_value(value)
            )
            states = tuple(
                value
                for value in read_values(evidence, state_names)
                if is_explicit_account_context_value(value)
            )
            currencies = tuple(
                value.upper()
                for value in read_values(evidence, currency_names)
                if is_explicit_account_context_value(value)
            )
            if not account_names and not environments and not states and not currencies:
                continue

            contextual_record_count += 1

            evidence_type = cls._read_evidence_value(
                evidence,
                "evidence_type",
                "record_type",
                "kind",
                "type",
                default=None,
            )
            source_token = (
                str(getattr(evidence_type, "value", evidence_type) or "")
                .strip()
                .upper()
            )

            for account_ref in refs:
                row = row_by_account_id.get(
                    str(account_ref).strip().casefold()
                )
                if row is None:
                    continue

                account_name_values = row["account_name_values"]
                for value in account_names:
                    if value not in account_name_values:
                        account_name_values.append(value)
                        enriched_name_values += 1

                environment_values = row.get("environment_values")
                if not isinstance(environment_values, list):
                    environment_values = list(environment_values or ())
                    row["environment_values"] = environment_values
                for value in environments:
                    normalized_environment = str(value).strip().upper()
                    if normalized_environment and normalized_environment not in environment_values:
                        environment_values.append(normalized_environment)
                        enriched_environment_values += 1

                state_values = row["operating_state_values"]
                for value in states:
                    if value not in state_values:
                        state_values.append(value)
                        enriched_state_values += 1

                currency_values = row["currency_values"]
                existing_currency_keys = {
                    str(value).strip().upper()
                    for value in currency_values
                }
                for value in currencies:
                    if value not in existing_currency_keys:
                        currency_values.append(value)
                        existing_currency_keys.add(value)
                        enriched_currency_values += 1

                if source_token and source_token not in row["source_evidence"]:
                    row["source_evidence"].append(source_token)

                if len(account_name_values) == 1:
                    row["account_name"] = account_name_values[0]
                elif len(account_name_values) > 1:
                    row["account_name"] = None

                if len(environment_values) == 1:
                    row["environment"] = environment_values[0]
                elif len(environment_values) > 1:
                    row["environment"] = None

                if len(state_values) == 1:
                    row["operating_state"] = state_values[0]
                    row["account_state"] = state_values[0]
                elif len(state_values) > 1:
                    row["operating_state"] = None
                    row["account_state"] = None

                if len(currency_values) == 1:
                    row["account_currency"] = currency_values[0]
                    row["currency"] = currency_values[0]
                elif len(currency_values) > 1:
                    row["account_currency"] = None
                    row["currency"] = None

                enriched_rows.add(id(row))

        # Re-emit the same row shape used by domains.py's explicit account
        # projection. This lets the existing Compliance/Identity DAS logic consume
        # the enrichment without any provider-specific branching.
        normalized_rows: list[Mapping[str, Any]] = []
        for row in rows:
            row["account_id"] = (
                row["account_id_values"][0]
                if len(row["account_id_values"]) == 1
                else row.get("account_id")
            )
            row["account_name"] = (
                row["account_name_values"][0]
                if len(row["account_name_values"]) == 1
                else row.get("account_name")
            )
            row["operating_state_values"] = list(
                dict.fromkeys(row.get("operating_state_values") or ())
            )
            row["currency_values"] = list(
                dict.fromkeys(
                    str(value).upper()
                    for value in (row.get("currency_values") or ())
                    if str(value).strip()
                )
            )
            if len(row["operating_state_values"]) == 1:
                row["operating_state"] = row["operating_state_values"][0]
                row["account_state"] = row["operating_state_values"][0]
            if len(row["currency_values"]) == 1:
                row["currency"] = row["currency_values"][0]
                row["account_currency"] = row["currency_values"][0]
            normalized_rows.append(row)

        print(
            "[UCS DEBUG][ACCOUNT_CONTEXT][DAS_OVERLAY]",
            {
                "account_row_count": len(normalized_rows),
                "contextual_record_count": contextual_record_count,
                "eligible_record_count": len(eligible_records),
                "enriched_account_row_count": len(enriched_rows),
                "name_values_added": enriched_name_values,
                "environment_values_added": enriched_environment_values,
                "state_values_added": enriched_state_values,
                "currency_values_added": enriched_currency_values,
            },
            flush=True,
        )

        for target_account_id in ("48298956", "3"):
            for target_row in normalized_rows:
                ids = tuple(
                    str(value).strip().casefold()
                    for value in (target_row.get("account_id_values") or ())
                )
                if target_account_id.casefold() not in ids:
                    continue
                print(
                    "[UCS DEBUG][ACCOUNT_CONTEXT][TARGET_ROW]",
                    {
                        "account_id": target_account_id,
                        "account_name_values": list(target_row.get("account_name_values") or ()),
                        "environment_values": list(target_row.get("environment_values") or ()),
                        "operating_state_values": list(target_row.get("operating_state_values") or ()),
                        "currency_values": list(target_row.get("currency_values") or ()),
                        "source_evidence": list(target_row.get("source_evidence") or ()),
                    },
                    flush=True,
                )
                break

        return tuple(normalized_rows)

    @classmethod
    def lifecycle_reuse_inputs(cls, snapshot_bundle: Any | None) -> dict[str, Any]:
        """Return reusable TPS/DAS outputs from a persisted canonical snapshot.

        The raw calculation products are stored in AnalyticsState.performance
        and CanonicalSnapshotBundle.das_result. The compact PerformanceStateSummary
        is intentionally not used as a substitute for the raw TPS result because
        TVS may consume richer component/context fields.
        """
        if snapshot_bundle is None:
            return {}

        analytics = cls._read_value(snapshot_bundle, "analytics", default=None)
        tps_result = cls._read_value(analytics, "performance", default=None)
        das_result = cls._read_value(snapshot_bundle, "das_result", default=None)
        calculation_run_id = cls._read_value(
            snapshot_bundle,
            "calculation_run_id",
            default=None,
        )
        if calculation_run_id is None or not str(calculation_run_id).strip():
            # Without the original calculation-run identity, reusing calculation
            # products would create false lineage. Let the canonical engines run.
            return {}
        if tps_result is None and das_result is None:
            # A run identifier without any persisted calculation product is not
            # reusable lineage. Generate a fresh run for the recomputation.
            return {}

        return {
            "reuse_existing_calculations": True,
            "existing_tps_result": tps_result,
            "existing_das_result": das_result,
            "existing_calculation_run_id": str(calculation_run_id).strip(),
        }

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
        revision_request_id: str,
        source_claim_hash: str,
        actor_user_id: int | None = None,
        lease_owner: str | None = None,
        progress_callback: Callable[[Mapping[str, Any]], None] | None = None,
        require_temporal_trust: bool = True,
        reuse_existing_calculations: bool = False,
        existing_tps_result: Any | None = None,
        existing_das_result: Any | None = None,
        existing_calculation_run_id: str | None = None,
        retain_evidence_details: bool = True,
    ) -> ClaimMaterializationResult:
        """Materialize the claim's canonical Plane-B state.

        Lifecycle transitions may request a fresh, lifecycle-aware TVS result
        while reusing the exact persisted TPS/DAS calculation outputs from the
        current claim snapshot. Registry evidence is re-read from the canonical
        Registry, eligibility and CNS/reasoning context are re-established, and
        TVS/downstream projections are regenerated for the transitioned claim.
        The source acquisition providers and TPS/DAS calculation engines are
        not re-run when their prior canonical outputs and calculation-run ID are
        available.
        """
        started = perf_counter()
        if not str(revision_request_id or "").strip():
            raise ValueError("Materialization requires a durable snapshot revision request ID.")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", str(source_claim_hash or "").strip()):
            raise ValueError("Materialization requires the captured 64-character source claim hash.")
        generated = generated_at or self._now_iso()

        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="initializing",
            progress_percent=0,
            stage_index=0,
            stage_count=len(self.PROGRESS_PHASES),
            message="Preparing institutional materialization",
        )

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

        # Registry retrieval and Eligibility must operate on the same effective
        # requirement contract. The saved claim-specific profile can contain
        # approved source classes that are broader than CLAIM_EVIDENCE_MATRIX.
        requirement_profile = self._requirement_profile_for_claim(claim)
        registry_requirements, registry_requirement_profile_id = (
            self._registry_requirements_for_claim(
                claim_type=resolved_claim_type,
                scope=resolved_scope,
                requirement_profile=requirement_profile,
            )
        )
        semantic_required_types, registry_query_types = (
            self._registry_query_evidence_types(
                resolved_claim_type,
                registry_requirements,
            )
        )
        expected_requirement_types = set(semantic_required_types)
        expected_registry_query_types = set(registry_query_types)
        print(
            "[UCS DEBUG][MATERIALIZE][REGISTRY_REQUIREMENT_PROFILE]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "claim_type": resolved_claim_type.value,
                "profile_id": registry_requirement_profile_id,
                "requirement_count": len(registry_requirements),
                "semantic_type_count": len(semantic_required_types),
                "raw_registry_type_count": len(registry_query_types),
            },
            flush=True,
        )

        print("[UCS DEBUG][MATERIALIZE][CONTEXT]", {"workspace_id": workspace_id, "claim_id": claim_id, "version_number": version_number, "claim_type": resolved_claim_type.value}, flush=True)

        phase_started = perf_counter()
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="registry",
            progress_percent=0,
            stage_index=1,
            stage_count=13,
            message="Running Evidence Registry",
        )

        print("[UCS DEBUG][MATERIALIZE][PHASE_START]", {"phase": "registry"}, flush=True)

        topology_db = getattr(
            getattr(self.claim_service, "persistence", None),
            "db",
            None,
        )
        account_scope_filter = (
            self._registry_account_source_filters(
                workspace_id=workspace_id,
                scope=resolved_scope,
                topology_db=topology_db,
            )
            if registry_context is None
            else None
        )

        registry_heartbeat_stop: Event | None = None
        registry_heartbeat_thread: Thread | None = None
        if registry_context is None:
            registry_heartbeat_stop, registry_heartbeat_thread = self._start_phase_heartbeat(
                progress_callback,
                phase="registry",
                stage_index=1,
                stage_count=len(self.PROGRESS_PHASES),
                start_percent=1,
                end_percent=8,
                message_prefix="Evidence Registry query in progress",
            )
            try:
                registry_context = self._load_registry_context(
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                    claim_type=resolved_claim_type,
                    scope=resolved_scope,
                    registry_requirements=registry_requirements,
                    preserve_order=False,
                    account_scope_filter=account_scope_filter,
                )
            finally:
                if registry_heartbeat_stop is not None:
                    registry_heartbeat_stop.set()
                if registry_heartbeat_thread is not None:
                    registry_heartbeat_thread.join(timeout=0.25)

        registry_elapsed = perf_counter() - phase_started
        print("[UCS DEBUG][MATERIALIZE][PHASE_DONE]", {"phase": "registry", "elapsed_seconds": round(registry_elapsed, 6)}, flush=True)
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="registry",
            progress_percent=8,
            stage_index=1,
            stage_count=13,
            message="Evidence Registry complete",        )

        if registry_context is None:
            raise ClaimMaterializationError(
                "V2 Evidence Registry returned no claim materialization context."
            )

        registry_context = self._enrich_registry_context_with_canonical_account_identity(
            registry_context=registry_context,
            workspace_id=workspace_id,
            topology_db=topology_db,
            in_place=not retain_evidence_details,
        )

        # The background materializer does not return the flat compatibility
        # Registry view for claim types whose downstream stages consume the
        # grouped evidence projection. Release it immediately after account
        # enrichment, before cross-pillar augmentation and Eligibility.
        release_unmapped_evidence = (
            not retain_evidence_details
            and resolved_claim_type not in {
                ClaimType.COMPLIANCE,
                ClaimType.INTEGRITY,
                ClaimType.DUE_DILIGENCE,
                # Trust Intelligence retains its source Registry envelope
                # through cross-pillar synthesis and historical projection.
                ClaimType.TRUST_INTELLIGENCE,
            }
        )
        if release_unmapped_evidence and isinstance(registry_context, dict):
            registry_context["records"] = ()

        # Due Diligence consumes canonical lower-pillar UCS claims as
        # CROSS_PILLAR inputs. They are not provider evidence and therefore
        # must not be fetched by the Evidence Registry evidence-type query.
        # Resolve them through the canonical Claim Operations inventory, then
        # project the bounded claim records into the claim-scoped eligibility
        # envelope. This keeps Evidence Registry and Claim Operations ownership
        # boundaries intact.
        if resolved_claim_type is ClaimType.DUE_DILIGENCE:
            registry_context = self._augment_due_diligence_cross_pillar_context(
                registry_context=registry_context,
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                claim_service=self.claim_service,
            )
        if resolved_claim_type is ClaimType.TRUST_INTELLIGENCE:
            registry_context = self._augment_trust_intelligence_cross_pillar_context(
                registry_context=registry_context,
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                claim_service=self.claim_service,
                progress_callback=progress_callback,
            )

        # Record the evidence universe returned by the Registry. The Registry
        # query is claim-scoped to source/Registry evidence only; CNS/TPS/DAS/
        # Evidence Reasoning/TVS outputs and CROSS_PILLAR claim state are supplied
        # through their owning downstream boundaries.
        # Reuse the effective requirement profile that already constrained the
        # Registry query. The progress/diagnostic type universe must not diverge
        # from the source evidence universe that was actually retrieved.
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

        returned_semantic_types = {
            semantic_type
            for raw_type in returned_registry_types
            for semantic_type in semantic_types_for_evidence_type(raw_type)
        }
        returned_semantic_types.update(_registry_semantic_types(registry_context))
        expected_semantic_types = {
            semantic_type
            for raw_type in expected_requirement_types
            for semantic_type in semantic_types_for_evidence_type(raw_type)
        }
        missing_registry_types = sorted(
            expected_semantic_types - returned_semantic_types
        )

        # Governance is an explicit upstream producer for claim-scoped audit history.
        # Load it before eligibility so AUDIT_EVENT requirements can be observed by
        # the canonical eligibility resolver rather than being added only to DAS
        # after the evidence boundary has already been evaluated.

        # Transparency has two legitimate audit streams and they must remain
        # semantically distinguishable: the canonical UCS audit ledger records
        # system/lifecycle activity, while Governance records capture substantive
        # oversight artifacts (reviews, approvals, challenges, disputes). Enumerate
        # both at the Claim Operations boundary so DAS can measure audit-stream
        # availability without conflating event semantics.
        persisted_governance_history: Mapping[str, Any] | None = None
        persisted_tvs_governance_context: Mapping[str, Any] | None = None
        governance_started = perf_counter()
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="governance",
            progress_percent=13,
            stage_index=3,
            stage_count=13,
            message="Running Governance",
        )

        print("[UCS DEBUG][MATERIALIZE][PHASE_START]", {"phase": "governance"}, flush=True)
        base_governance_metadata = self._build_canonical_governance_metadata(
            claim=claim,
            supplied=governance_metadata,
            generated_at=generated,
        )
        if self.governance_service is not None:
            if hasattr(self.governance_service, "build_tvs_context"):
                persisted_tvs_governance_context = self.governance_service.build_tvs_context(
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                )
                persisted_governance_history = (
                    persisted_tvs_governance_context.get("governance_history")
                    if isinstance(persisted_tvs_governance_context, Mapping)
                    else None
                )
            else:
                persisted_governance_history = self.governance_service.list_history(
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                )
            base_governance_metadata = dict(
                base_governance_metadata,
                governance_history=persisted_governance_history,
                governance_tvs_context=(
                    dict(persisted_tvs_governance_context)
                    if isinstance(persisted_tvs_governance_context, Mapping)
                    else {}
                ),
            )
        elif isinstance(base_governance_metadata.get("governance_history"), Mapping):
            persisted_governance_history = base_governance_metadata.get("governance_history")
        canonical_audit_events: tuple[Mapping[str, Any], ...] = ()
        canonical_audit_events_enumerated = False
        audit_service_source: str | None = None

        # Transparency owns two semantically distinct audit streams:
        # 1) canonical UCSS lifecycle/system audit events;
        # 2) substantive Governance oversight records.
        #
        # Resolve the canonical UCSS audit producer without widening the
        # claim-scoped evidence boundary:
        # explicit injection -> ClaimOperationsService recorder ->
        # Governance DB -> Claim Operations persistence DB.
        audit_service = self.audit_service
        if audit_service is not None:
            audit_service_source = "EXPLICIT_INJECTION"

        if audit_service is None and self.claim_service is not None:
            candidate = getattr(self.claim_service, "audit_service", None)
            if candidate is not None:
                audit_service = candidate
                audit_service_source = "CLAIM_SERVICE"

        if audit_service is None and self.governance_service is not None:
            audit_db = getattr(self.governance_service, "db", None)
            if audit_db is not None:
                audit_service = UCSSAuditService(audit_db)
                audit_service_source = "GOVERNANCE_DB_FALLBACK"

        if audit_service is None and self.claim_service is not None:
            persistence_db = getattr(
                getattr(self.claim_service, "persistence", None),
                "db",
                None,
            )
            if persistence_db is not None:
                audit_service = UCSSAuditService(persistence_db)
                audit_service_source = "CLAIM_PERSISTENCE_DB_FALLBACK"

        if audit_service is not None:
            try:
                record_event = getattr(audit_service, "record_event", None)
                if callable(record_event):
                    record_event(
                        event_category="MATERIALIZATION",
                        event_type="claim_materialization_started",
                        workspace_id=workspace_id,
                        claim_id=claim_id,
                        version_number=version_number,
                        entity_type="ucs_claim",
                        entity_id=str(claim_id),
                        actor_type="SYSTEM",
                        source_system="TTL_UCS_V2",
                        source_event_id=f"materialization-start:{workspace_id}:{claim_id}:{version_number}",
                        summary=f"Materialization started for claim {claim_id}, version {version_number}.",
                        metadata={
                            "materialization_anchor": True,
                            "claim_type": getattr(resolved_claim_type, "value", resolved_claim_type),
                        },
                        commit=False,
                    )
            except Exception as exc:
                self._recover_failed_database_transaction(audit_service)
                print(
                    "[UCS DEBUG][MATERIALIZE][AUDIT_LEDGER]",
                    {"status": "BOOTSTRAP_FAILED", "source": audit_service_source, "error": str(exc)[:300]},
                    flush=True,
                )

            list_events = getattr(audit_service, "list_events", None)
            if callable(list_events):
                try:
                    canonical_rows = list_events(
                        workspace_id=workspace_id,
                        claim_id=claim_id,
                        version_number=version_number,
                        limit=500,
                    )
                    canonical_audit_events_enumerated = True
                except Exception as exc:
                    self._recover_failed_database_transaction(audit_service)
                    canonical_rows = []
                    print(
                        "[UCS DEBUG][MATERIALIZE][AUDIT_LEDGER]",
                        {
                            "status": "FAILED",
                            "source": audit_service_source,
                            "error": str(exc)[:300],
                        },
                        flush=True,
                    )

                normalized_audit_rows: list[Mapping[str, Any]] = []
                if isinstance(canonical_rows, (list, tuple)):
                    for row in canonical_rows:
                        if not isinstance(row, Mapping):
                            continue

                        payload = dict(row)
                        event_id = (
                            payload.get("id")
                            or payload.get("event_id")
                            or payload.get("audit_event_id")
                        )
                        metadata = payload.get("metadata")
                        if not isinstance(metadata, Mapping):
                            metadata = {}

                        canonical_id = payload.get("canonical_evidence_id")
                        if canonical_id is None:
                            canonical_id = (
                                f"UCS-AUDIT:{workspace_id}:{claim_id}:"
                                f"{version_number}:{event_id}"
                                if event_id is not None
                                else f"UCS-AUDIT:{workspace_id}:{claim_id}:{version_number}:{uuid4()}"
                            )

                        payload.update(
                            {
                                "evidence_id": str(canonical_id),
                                "canonical_evidence_id": str(canonical_id),
                                "audit_event_id": event_id,
                                "audit_stream": "UCS_AUDIT_LEDGER",
                                "audit_source": "CANONICAL_UCS_AUDIT",
                                "audit_event_category": payload.get("event_category"),
                                "audit_source_system": payload.get("source_system"),
                                "audit_source_event_id": payload.get("source_event_id"),
                                "evidence_type": "audit_event",
                                "origin": "REGISTRY_DERIVED",
                                "source_engine": "UCS_AUDIT_LEDGER",
                                "workspace_id": workspace_id,
                                "claim_id": claim_id,
                                "version_number": version_number,
                                "timestamp": (
                                    payload.get("occurred_at")
                                    or payload.get("created_at")
                                    or payload.get("event_time")
                                ),
                            }
                        )

                        governance_record_id = metadata.get(
                            "governance_audit_record_id"
                        )
                        if governance_record_id is not None:
                            payload["governance_record_id"] = governance_record_id

                        normalized_audit_rows.append(payload)

                canonical_audit_events = tuple(normalized_audit_rows)

        governance_audit_events: tuple[Mapping[str, Any], ...] = ()
        governance_enumerated = isinstance(
            persisted_governance_history,
            Mapping,
        )
        if governance_enumerated:
            governance_rows = tuple(
                persisted_governance_history.get("audit_timeline") or ()
            )
            normalized_governance_rows: list[Mapping[str, Any]] = []

            for index, record in enumerate(governance_rows):
                if isinstance(record, Mapping):
                    payload = dict(record)
                else:
                    try:
                        payload = dict(vars(record))
                    except TypeError:
                        payload = {"record": record}

                record_id = self._read_evidence_value(
                    record,
                    "id",
                    "audit_event_id",
                    "audit_id",
                    default=None,
                )
                canonical_id = (
                    f"GOV-AUDIT:{workspace_id}:{claim_id}:{version_number}:{record_id}"
                    if record_id is not None
                    else f"GOV-AUDIT:{workspace_id}:{claim_id}:{version_number}:{index}"
                )

                payload.update(
                    {
                        "evidence_id": str(canonical_id),
                        "canonical_evidence_id": str(canonical_id),
                        "audit_event_id": record_id,
                        "audit_stream": "GOVERNANCE_OVERSIGHT",
                        "audit_source": "CLAIM_GOVERNANCE",
                        "audit_event_category": "GOVERNANCE",
                        "evidence_type": "audit_event",
                        "origin": "REGISTRY_DERIVED",
                        "source_engine": "GOVERNANCE",
                        "source_system": "GOVERNANCE",
                        "workspace_id": workspace_id,
                        "claim_id": claim_id,
                        "version_number": version_number,
                        "governance_record": payload.copy(),
                        "governance_record_id": record_id,
                        "timestamp": self._read_evidence_value(
                            record,
                            "timestamp",
                            "event_time",
                            "occurred_at",
                            "created_at",
                            "recorded_at",
                            "updated_at",
                            default=None,
                        ),
                    }
                )
                normalized_governance_rows.append(payload)

            governance_audit_events = tuple(normalized_governance_rows)

        # A Governance AUDIT record can be mirrored into the UCSS audit ledger.
        # Keep one semantic event in the combined projection while preserving the
        # owning stream and linkage.
        def audit_identity(row: Mapping[str, Any]) -> str:
            stream = str(row.get("audit_stream") or "UNKNOWN")
            metadata = row.get("metadata")
            if isinstance(metadata, Mapping):
                linked = metadata.get("governance_audit_record_id")
                if linked is not None:
                    return f"GOVERNANCE_RECORD:{linked}"

            linked = row.get("governance_record_id")
            if linked is not None:
                return f"GOVERNANCE_RECORD:{linked}"

            source_event_id = (
                row.get("source_event_id")
                or row.get("audit_source_event_id")
            )
            if stream == "UCS_AUDIT_LEDGER" and source_event_id is not None:
                return f"UCS_SOURCE:{str(source_event_id)}"

            event_id = (
                row.get("audit_event_id")
                or row.get("id")
                or row.get("event_id")
            )
            return f"{stream}:{event_id or repr(sorted(row.items()))}"

        audit_projection: list[Mapping[str, Any]] = []
        seen_audit_keys: set[str] = set()
        for row in (*canonical_audit_events, *governance_audit_events):
            dedupe_key = audit_identity(row)
            if dedupe_key in seen_audit_keys:
                continue
            seen_audit_keys.add(dedupe_key)
            audit_projection.append(dict(row))

        combined_audit_events = tuple(audit_projection)

        # Refresh semantic presence diagnostics after upstream audit/governance
        # projections have been added. AUDIT_EVENT is not provider/Registry query
        # evidence, so it must not remain falsely listed as a missing Registry
        # class when the canonical audit producer supplied claim-scoped events.
        audit_evidence_required = "audit_event" in expected_semantic_types
        diagnostic_returned_types = set(returned_registry_types)
        if combined_audit_events and audit_evidence_required:
            diagnostic_returned_types.add("AUDIT_EVENT")
        diagnostic_returned_semantic_types = {
            semantic_type
            for raw_type in diagnostic_returned_types
            for semantic_type in semantic_types_for_evidence_type(raw_type)
        }
        diagnostic_returned_semantic_types.update(_registry_semantic_types(registry_context))
        missing_registry_types = sorted(
            expected_semantic_types - diagnostic_returned_semantic_types
        )

        if isinstance(registry_context, Mapping):
            registry_context = dict(registry_context)
            registry_metadata = dict(registry_context.get("metadata") or {})
            registry_metadata.update(
                {
                    "canonical_audit_events_enumerated": canonical_audit_events_enumerated,
                    "canonical_audit_event_count": len(canonical_audit_events),
                    "governance_audit_events_enumerated": governance_enumerated,
                    "governance_audit_event_count": len(governance_audit_events),
                    "audit_event_count": len(combined_audit_events),
                    "audit_event_sources": tuple(
                        dict.fromkeys(
                            str(row.get("audit_stream"))
                            for row in combined_audit_events
                            if row.get("audit_stream")
                        )
                    ),
                    "audit_streams": {
                        "UCS_AUDIT_LEDGER": len(canonical_audit_events),
                        "GOVERNANCE_OVERSIGHT": len(governance_audit_events),
                    },
                    "audit_service_source": audit_service_source,
                }
            )
            registry_context["metadata"] = registry_metadata

            evidence = dict(registry_context.get("evidence") or {})
            if combined_audit_events and audit_evidence_required:
                evidence["audit_event"] = combined_audit_events
                registry_context["evidence"] = evidence

        governance_elapsed = perf_counter() - governance_started
        print("[UCS DEBUG][MATERIALIZE][PHASE_DONE]", {"phase": "governance", "elapsed_seconds": round(governance_elapsed, 6)}, flush=True)
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="governance",
            progress_percent=17,
            stage_index=3,
            stage_count=13,
            message="Governance complete",        )

        # Trust Intelligence synthesis is deliberately deferred until the full
        # canonical cross-pillar projection, Evidence Reasoning, TVS and Temporal
        # Trust state are available. Claim Operations remains the orchestration
        # boundary; TrustIntelligenceService owns the synthesis methodology.
        if resolved_claim_type is ClaimType.TRUST_INTELLIGENCE:
            trust_intelligence = {}

        # The combined audit projection above is the single Plane-B audit-event
        # surface. Do not reconstruct it from Governance history a second time:
        # doing so would overwrite the canonical UCSS ledger projection and could
        # duplicate Governance records mirrored into that ledger.
        if (
            isinstance(registry_context, Mapping)
            and combined_audit_events
            and audit_evidence_required
        ):
            registry_context = dict(registry_context)
            evidence = dict(registry_context.get("evidence") or {})
            evidence["audit_event"] = combined_audit_events
            registry_context["evidence"] = evidence
            registry_metadata = dict(registry_context.get("metadata") or {})
            registry_metadata.update(
                {
                    "audit_event_count": len(combined_audit_events),
                    "canonical_audit_events_enumerated": canonical_audit_events_enumerated,
                    "governance_audit_events_enumerated": governance_enumerated,
                    "canonical_audit_event_count": len(canonical_audit_events),
                    "governance_audit_event_count": len(governance_audit_events),
                }
            )
            registry_context["metadata"] = registry_metadata

        # Preserve explicit claim retrieval scope for diagnostics without
        # treating missing returned classes as a fatal materialization error.
        phase_started = perf_counter()
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="eligibility",
            progress_percent=17,
            stage_index=4,
            stage_count=13,
            message="Running Evidence Eligibility",
        )

        print("[UCS DEBUG][MATERIALIZE][PHASE_START]", {"phase": "eligibility"}, flush=True)
        eligibility = self._resolve_evidence_eligibility_for_claim(
            claim=claim,
            claim_type=resolved_claim_type,
            scope=resolved_scope,
            registry_context=registry_context,
            progress_callback=progress_callback,
            requirement_profile=requirement_profile,
            release_unmapped_evidence=release_unmapped_evidence,
            retain_detail_payloads=retain_evidence_details,
        )

        if resolved_claim_type is ClaimType.DUE_DILIGENCE:
            def _count_exclusion_reasons(records: Any) -> dict[str, int]:
                counts: dict[str, int] = {}
                for item in records or ():
                    evidence_type = str(getattr(item, "evidence_type", "") or "").strip().upper()
                    if evidence_type != "EVIDENCE_RECORD":
                        continue
                    for reason in getattr(item, "excluded_reasons", ()) or ():
                        key = str(reason)
                        counts[key] = counts.get(key, 0) + 1
                return dict(sorted(counts.items()))

            print(
                "[UCS DEBUG][MATERIALIZE][DD_EVIDENCE_RECORD_REQUIREMENT]",
                {
                    "matched_requirement_keys": tuple(
                        getattr(eligibility, "matched_requirement_keys", ()) or ()
                    ),
                    "missing_required_requirements": tuple(
                        getattr(eligibility, "missing_required_requirements", ()) or ()
                    ),
                    "mapped_evidence_record_count": self._count_semantic_evidence_bucket(
                        getattr(eligibility, "claim_evidence", {}) or {},
                        "EVIDENCE_RECORD",
                    ),
                    "eligible_evidence_record_count": self._count_semantic_evidence_bucket(
                        getattr(eligibility, "eligible_evidence", {}) or {},
                        "EVIDENCE_RECORD",
                    ),
                    "excluded_evidence_record_count": self._count_semantic_evidence_bucket(
                        getattr(eligibility, "excluded_evidence", {}) or {},
                        "EVIDENCE_RECORD",
                    ),
                    "evidence_record_exclusion_reasons": _count_exclusion_reasons(
                        getattr(eligibility, "records", ())
                    ),
                    "registry_projection_alias_resolution": (
                        (getattr(eligibility, "metadata", {}) or {}).get(
                            "registry_projection_alias_diagnostics", {}
                        )
                        if isinstance(getattr(eligibility, "metadata", {}), Mapping)
                        else {}
                    ),
                    "population_counts_exclude_projection_aliases": True,
                    "projection": (
                        (registry_context.get("metadata") or {}).get(
                            "due_diligence_evidence_record_projection", {}
                        )
                        if isinstance(registry_context, Mapping)
                        else {}
                    ),
                },
                flush=True,
            )

        eligibility_elapsed = perf_counter() - phase_started
        print("[UCS DEBUG][MATERIALIZE][PHASE_DONE]", {"phase": "eligibility", "elapsed_seconds": round(eligibility_elapsed, 6), "counts": dict(eligibility.counts)}, flush=True)
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="eligibility",
            progress_percent=25,
            stage_index=4,
            stage_count=13,
            message="Evidence Eligibility complete",        )

        # A claim may be legitimately materialized with zero mapped evidence.
        # This is required for forensic state continuity: absence of qualifying
        # evidence must become an explicit insufficient/unavailable state in the
        # canonical snapshot, not a materialization failure and not fabricated data.
        # Downstream engines receive the empty claim-scoped projection and retain
        # the eligibility/missing-required state for presentation.

        # Analytics engines receive the strict scope-eligible view. TVS and
        # downstream composition also receive the complete claim-mapped view,
        # with eligible/excluded evidence preserved as separate fields.
        # Claim-specific presentation is intentionally handled by the owning
        # claim view; shared TPS computation remains reusable by Risk and
        # Financial claims and is therefore not globally pruned here.
        projection_started = perf_counter()
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="registry_projections",
            progress_percent=25,
            stage_index=5,
            stage_count=13,
            message="Running Evidence Projections",
        )

        print("[UCS DEBUG][MATERIALIZE][PHASE_START]", {"phase": "registry_projections"}, flush=True)
        # Both engine and verification projections still consume the canonical
        # eligibility result here. The background-only detail graph is released
        # below, after every projection and eligibility consumer has completed.
        registry_for_engines = self._build_engine_registry_context(
            registry_context=registry_context,
            eligibility=eligibility,
            include_mapped_evidence=False,
            generated_at=generated,
        )

        # Integrity is a claim-specific analytical consumer of semantic Registry
        # projections. The Integrity requirements intentionally keep raw provider
        # evidence out of the requirement matrix, so strict eligibility can be
        # empty even while the bounded Registry context contains the concrete
        # evidence needed to build EVIDENCE_RECORD / PROVENANCE / HASH and the
        # claim-scoped Integrity Monitor result. Do not widen eligibility and do not
        # feed these contextual/derived projections into a second truth store.
        # Instead, add the already-produced semantic projections only to the
        # engine-facing claim context used by CNS/DAS/Reasoning/TVS.
        if resolved_claim_type is ClaimType.INTEGRITY:
            source_evidence = (
                registry_context.get("evidence", {})
                if isinstance(registry_context, Mapping)
                else {}
            )
            source_evidence = (
                dict(source_evidence)
                if isinstance(source_evidence, Mapping)
                else {}
            )
            integrity_evidence = dict(
                registry_for_engines.get("evidence", {})
            )

            for semantic_key in (
                "evidence_record",
                "provenance",
                "hash",
                "integrity_scan",
            ):
                values = tuple(source_evidence.get(semantic_key) or ())
                if values:
                    integrity_evidence[semantic_key] = values

            # ACCOUNT is contextual evidence for the reusable Account & Operating
            # Environment surface. It is deliberately not promoted to an Integrity
            # requirement, so this does not alter Integrity sufficiency/eligibility.
            account_values = tuple(source_evidence.get("account") or ())
            if account_values:
                integrity_evidence["account"] = account_values

            registry_for_engines["evidence"] = integrity_evidence
            integrity_metadata = dict(
                registry_for_engines.get("metadata") or {}
            )
            integrity_metadata.update({
                "integrity_semantic_engine_overlay": True,
                "integrity_semantic_evidence_record_count": len(
                    integrity_evidence.get("evidence_record", ()) or ()
                ),
                "integrity_semantic_provenance_count": len(
                    integrity_evidence.get("provenance", ()) or ()
                ),
                "integrity_semantic_hash_count": len(
                    integrity_evidence.get("hash", ()) or ()
                ),
                "integrity_semantic_scan_count": len(
                    integrity_evidence.get("integrity_scan", ()) or ()
                ),
                "integrity_account_context_count": len(account_values),
            })
            registry_for_engines["metadata"] = integrity_metadata
        # TVS must verify only evidence that passed claim-specific eligibility.
        # Mapped-but-excluded records remain attached to the envelope through
        # ``excluded_evidence``/``claim_evidence`` for lineage and diagnostics,
        # but they must not enter the TVS evidence universe and influence a
        # verification score.
        registry_for_verification = self._build_engine_registry_context(
            registry_context=registry_context,
            eligibility=eligibility,
            include_mapped_evidence=False,
            generated_at=generated,
        )
        projection_elapsed = perf_counter() - projection_started
        print("[UCS DEBUG][MATERIALIZE][PHASE_DONE]", {"phase": "registry_projections", "elapsed_seconds": round(projection_elapsed, 6)}, flush=True)
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="registry_projections",
            progress_percent=33,
            stage_index=5,
            stage_count=13,
            message="Evidence Projections complete",        )

        # Governance history was loaded before eligibility so the same canonical
        # claim-scoped records participate in both eligibility and DAS.
        # Pass the governance producer's already-persisted process records into
        # DAS as an explicit claim-scoped analytical input. Raw acquisition
        # evidence remains untouched; these are derived governance records.
        reuse_calculation_run = bool(
            reuse_existing_calculations
            and existing_calculation_run_id
            and str(existing_calculation_run_id).strip()
        )
        calculation_run_id = (
            str(existing_calculation_run_id).strip()
            if reuse_calculation_run
            else f"calc:{uuid4().hex}"
        )
        registry_snapshot_id = self._registry_snapshot_id(registry_context)
        print(
            "[UCS DEBUG][MATERIALIZE][LIFECYCLE_CALCULATION_REUSE]",
            {
                "enabled": reuse_calculation_run,
                "calculation_run_id": calculation_run_id,
                "tps_candidate_present": existing_tps_result is not None,
                "das_candidate_present": existing_das_result is not None,
            },
            flush=True,
        )
        provider_source_context_ids = self._extract_provider_source_context_ids(
            registry_for_engines
        )
        engine_versions = {
            "CNS": "2.0",
            "TPS": getattr(self.tps_service, "VERSION", "unknown"),
            "DAS": getattr(self.das_service, "VERSION", "unknown"),
            "TVS": getattr(self.tvs_runtime.engine, "VERSION", "unknown"),
            "Reasoning": getattr(self.evidence_reasoning_service, "VERSION", "unknown"),
        }

        # CNS is the single upstream normalization stage for this materialization run.
        # The bounded, claim-eligible Registry projection is normalized once and the
        # resulting immutable context is reused by TPS, DAS, Reasoning and TVS.
        phase_started = perf_counter()
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="cns",
            progress_percent=33,
            stage_index=6,
            stage_count=13,
            message="Running Normalization",
        )

        print("[UCS DEBUG][MATERIALIZE][PHASE_START]", {"phase": "cns"}, flush=True)
        reporting_currency = self._resolve_reporting_currency(
            workspace_id=workspace_id,
            claim=claim,
            scope=resolved_scope,
        )
        normalized_projection = normalize_registry_context_for_downstream(
            registry_context=registry_for_engines,
            workspace_id=workspace_id,
            claim_id=claim_id,
            reporting_currency=reporting_currency,
            mode=self._resolve_currency_mode(claim),
            normalization_service=(
                self.currency_normalization_service
                if self.currency_normalization_service is not None
                else currency_v2.currency_normalization_service
            ),
            fail_on_incomplete=True,
            source_native_mapping_catalog=self.source_native_mapping_catalog,
            scope_metadata={
                "consumer": "ClaimOperations",
                "claim_type": resolved_claim_type.value,
                "source_native_mapping_catalog": self.source_native_mapping_catalog.describe(),
                "calculation_scope": "claim",
                "calculation_run_id": calculation_run_id,
                "registry_snapshot_id": registry_snapshot_id,
                "provider_source_context_ids": provider_source_context_ids,
                "engine_versions": engine_versions,
                "institutional_source_environment_context": dict(
                    (registry_for_engines.get("metadata") or {}).get("institutional_source_environment_context", {})
                ) if isinstance(registry_for_engines, Mapping) and isinstance((registry_for_engines.get("metadata") or {}).get("institutional_source_environment_context", {}), Mapping) else {},
            },
        )
        normalized_calculation_context = normalized_projection.normalization_context
        normalized_registry_context = normalized_projection.registry_context

        # Authority is a governance-control input, not a calculation field.
        # CNS is allowed to reshape provider/evidence payloads, but it must not
        # silently erase an explicit source-specific authority basis before
        # Evidence Reasoning receives the claim-scoped evidence. Preserve only
        # explicitly declared authority containers from the already-eligible
        # evidence population and carry them forward as a context overlay.
        #
        # This does NOT establish authority by itself: the downstream
        # Evidence Reasoning + _build_authority_materialization boundaries still
        # require an explicit authority type, basis text, and identifiable
        # source before the lifecycle gate can observe ESTABLISHED authority.
        normalized_registry_context = self._preserve_explicit_authority_context(
            source_registry_context=registry_context,
            normalized_registry_context=normalized_registry_context,
            eligibility=eligibility,
        )
        semantic_evidence_inventory = build_evidence_inventory(normalized_registry_context)
        semantic_claim_contract = claim_analytical_contract(resolved_claim_type)
        normalized_registry_context = dict(normalized_registry_context)
        normalized_registry_context["metadata"] = {**dict(normalized_registry_context.get("metadata") or {}), "v2_evidence_inventory": semantic_evidence_inventory, "v2_claim_analytical_contract": semantic_claim_contract}
        cns_elapsed = perf_counter() - phase_started
        print("[UCS DEBUG][MATERIALIZE][PHASE_DONE]", {"phase": "cns", "elapsed_seconds": round(cns_elapsed, 6), "status": getattr(normalized_calculation_context.status, "value", normalized_calculation_context.status)}, flush=True)
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="cns",
            progress_percent=42,
            stage_index=6,
            stage_count=13,
            message="Normalization complete",        )

        # DAS governance enrichment happens after the shared CNS projection has been
        # created; it is derived context and does not trigger another normalization.
        registry_for_das = dict(normalized_registry_context)
        das_evidence = dict(registry_for_das.get("evidence") or {})

        # Reputation evidence is already constrained by claim eligibility.  The
        # Reputation DAS processor consumes its own canonical analytics vocabulary
        # for the four Registry-derived evidence classes.  Keep this as a narrow
        # post-eligibility projection so the underlying Registry/eligibility
        # semantics remain unchanged for every other claim type.
        if resolved_claim_type is ClaimType.REPUTATION:
            das_evidence, reputation_projection_counts = self._project_reputation_evidence_for_das(
                das_evidence=das_evidence,
                eligibility=eligibility,
            )
            reputation_metadata = dict(registry_for_das.get("metadata") or {})
            reputation_metadata.update({
                "reputation_das_evidence_projection": True,
                "reputation_das_evidence_counts": dict(reputation_projection_counts),
                "reputation_das_evidence_classes": (
                    "REVIEW",
                    "REFERENCE",
                    "COUNTERPARTY_RECORD",
                    "EXTERNAL_VALIDATION",
                ),
            })
            registry_for_das["metadata"] = reputation_metadata

        # Compliance account context must retain explicit state/currency carried
        # by other eligible account-linked evidence. This is a bounded DAS-facing
        # projection only; eligibility, CNS and the canonical Registry remain the
        # authorities for the underlying evidence.
        if resolved_claim_type is ClaimType.COMPLIANCE:
            enriched_compliance_accounts = self._overlay_compliance_account_context(
                das_evidence=das_evidence,
                registry_context=registry_context,
                eligibility=eligibility,
            )
            if enriched_compliance_accounts:
                das_evidence["account"] = enriched_compliance_accounts

        # Financial directional funding evidence must remain distinguishable
        # after semantic eligibility normalization. The canonical taxonomy maps
        # DEPOSIT/WITHDRAWAL into cash_transfer/funding_event for shared
        # analytics, but the Financial domain also needs the raw directional
        # classes for evidence inventory and directional funding analytics.
        # Only evidence records that have already crossed the existing
        # eligibility boundary are reintroduced; no workspace-scoped raw
        # evidence bypasses Claim Operations eligibility.
        financial_raw_type_counts: dict[str, int] = {}
        if resolved_claim_type is ClaimType.FINANCIAL:
            eligible_ids: set[str] = set()
            for record in getattr(eligibility, "eligible_evidence_records", ()):
                canonical_id = self._read_evidence_value(
                    record,
                    "canonical_evidence_id",
                    "evidence_id",
                    "id",
                    default=None,
                )
                if canonical_id is not None and str(canonical_id).strip():
                    eligible_ids.add(str(canonical_id).strip())

            raw_registry_evidence = (
                registry_context.get("evidence", {})
                if isinstance(registry_context, Mapping)
                else {}
            )
            if isinstance(raw_registry_evidence, Mapping) and eligible_ids:
                for raw_key, records in raw_registry_evidence.items():
                    raw_type = str(getattr(raw_key, "value", raw_key) or "").strip().upper().replace("-", "_")
                    if raw_type not in {"DEPOSIT", "WITHDRAWAL"}:
                        continue

                    matching: list[Any] = []
                    for record in records or ():
                        canonical_id = self._read_evidence_value(
                            record,
                            "canonical_evidence_id",
                            "evidence_id",
                            "id",
                            default=None,
                        )
                        if canonical_id is not None and str(canonical_id).strip() in eligible_ids:
                            matching.append(record)

                    if matching:
                        das_key = raw_type.lower()
                        das_evidence[das_key] = tuple(matching)
                        financial_raw_type_counts[raw_type] = len(matching)

            # Preserve the directional evidence counts even when an individual
            # record lacks a numeric amount. Evidence presence and monetary
            # aggregation are separate states.
            existing_counts = (
                registry_for_das.get("metadata", {}).get("raw_evidence_type_counts", {})
                if isinstance(registry_for_das.get("metadata"), Mapping)
                else {}
            )
            if isinstance(existing_counts, Mapping):
                for raw_type in ("DEPOSIT", "WITHDRAWAL"):
                    try:
                        count = int(existing_counts.get(raw_type, 0) or 0)
                    except (TypeError, ValueError):
                        count = 0
                    if count > financial_raw_type_counts.get(raw_type, 0):
                        financial_raw_type_counts[raw_type] = count

        if resolved_claim_type in {ClaimType.DUE_DILIGENCE, ClaimType.TRUST_INTELLIGENCE}:
            cross_pillar_keys = (
                ("identity_claim", "financial_claim", "trading_claim", "risk_claim", "governance_claim")
                if resolved_claim_type is ClaimType.DUE_DILIGENCE
                else ("identity_claim", "infrastructure_claim", "financial_claim", "trading_claim", "risk_claim", "governance_claim", "due_diligence_claim", "transparency_claim", "integrity_claim", "compliance_claim", "reputation_claim")
            )
            for cross_pillar_key in cross_pillar_keys:
                das_evidence.pop(cross_pillar_key, None)
            das_metadata = dict(registry_for_das.get("metadata") or {})
            das_metadata.setdefault("claim_inputs", registry_context.get("metadata", {}).get("claim_inputs", ()) if isinstance(registry_context, Mapping) else ())
            das_metadata.setdefault("verification_result_count", registry_context.get("metadata", {}).get("verification_result_count", 0) if isinstance(registry_context, Mapping) else 0)
            das_metadata.setdefault("verification_results", registry_context.get("metadata", {}).get("verification_results", ()) if isinstance(registry_context, Mapping) else ())
            das_metadata.setdefault("verification_results_enumerated", registry_context.get("metadata", {}).get("verification_results_enumerated", False) if isinstance(registry_context, Mapping) else False)
            das_metadata.setdefault("evidence_records_enumerated", registry_context.get("metadata", {}).get("evidence_records_enumerated", False) if isinstance(registry_context, Mapping) else False)
            das_metadata.setdefault("cross_pillar_analytics", registry_context.get("metadata", {}).get("cross_pillar_analytics", {}) if isinstance(registry_context, Mapping) else {})
            registry_for_das["metadata"] = das_metadata
        governance_history = persisted_governance_history or {}
        if isinstance(governance_history, Mapping):
            for source_key, das_key in (("audit_timeline", "governance_audit_events"), ("approvals", "approvals"), ("reviews", "reviews"), ("challenges", "challenges"), ("disputes", "disputes")):
                records = governance_history.get(source_key)
                if isinstance(records, (list, tuple)) and records:
                    das_evidence[das_key] = tuple(records)

        # Transparency DAS must receive semantic evidence_record, registry_snapshot
        # and account projections after eligibility/CNS, because these are the
        # analytics-facing representations of the claim-scoped Registry universe.
        # The Registry remains the source of truth; this overlay only re-projects
        # already-eligible evidence and never widens the population.
        if resolved_claim_type is ClaimType.TRANSPARENCY:
            eligible_ids: set[str] = set()
            for values in getattr(eligibility, "eligible_evidence", {}).values():
                for record in values or ():
                    canonical_id = self._read_evidence_value(
                        record, "canonical_evidence_id", "evidence_id", "id", default=None
                    )
                    if canonical_id is not None and str(canonical_id).strip():
                        eligible_ids.add(str(canonical_id).strip())

            raw_registry_evidence = (
                registry_context.get("evidence", {})
                if isinstance(registry_context, Mapping)
                else {}
            )

            def _canonical_id(record: Any) -> str | None:
                value = self._read_evidence_value(
                    record, "canonical_evidence_id", "evidence_id", "id", default=None
                )
                return str(value).strip() if value is not None and str(value).strip() else None

            # Prefer the semantic Registry projection built by _load_registry_context;
            # fall back to rebuilding it from eligible concrete records when older
            # claim materializations do not contain the helper projection.
            semantic_records = []
            if isinstance(raw_registry_evidence, Mapping):
                semantic_records.extend(raw_registry_evidence.get("evidence_record", ()) or ())

            if semantic_records:
                filtered_semantic_records = [
                    record for record in semantic_records
                    if not eligible_ids or _canonical_id(record) in eligible_ids
                ]
            else:
                filtered_semantic_records = []

            if not filtered_semantic_records and isinstance(raw_registry_evidence, Mapping):
                seen_ids: set[str] = set()
                for collection_key, collection in raw_registry_evidence.items():
                    key_name = str(getattr(collection_key, "value", collection_key) or "").strip().upper()
                    if key_name in {"AUDIT_EVENT", "EVIDENCE_RECORD", "PROVENANCE", "HASH"}:
                        continue
                    for record in collection or ():
                        cid = _canonical_id(record)
                        if not cid or (eligible_ids and cid not in eligible_ids) or cid in seen_ids:
                            continue
                        seen_ids.add(cid)
                        filtered_semantic_records.append({
                            "evidence_id": f"evidence-record:{cid}",
                            "canonical_evidence_id": cid,
                            "registry_evidence_id": cid,
                            "evidence_type": "evidence_record",
                            "registry_evidence_type": key_name,
                            "origin": "REGISTRY_DERIVED",
                            "source_engine": "EVIDENCE_REGISTRY_V2",
                            "source_system": "EVIDENCE_REGISTRY_V2",
                            "workspace_id": workspace_id,
                            "claim_id": claim_id,
                            "version_number": version_number,
                            "provider": self._read_evidence_value(record, "provider", default=None),
                            "metadata": self._read_evidence_value(record, "metadata", default={}) or {},
                            "registered_at": self._read_evidence_value(record, "registered_at", default=None),
                            "timestamp": self._read_evidence_value(record, "timestamp", "observed_at", "registered_at", default=None),
                            "evidence_hash": self._read_evidence_value(record, "evidence_hash", default=None),
                            "synchronization_batch": self._read_evidence_value(record, "synchronization_batch", default=None),
                            "synchronization_session": self._read_evidence_value(record, "synchronization_session", default=None),
                        })

            if filtered_semantic_records:
                das_evidence["evidence_record"] = tuple(filtered_semantic_records)

            # The account context must be populated from explicit ACCOUNT evidence.
            # Filter by the same eligible canonical IDs so Transparency cannot create
            # account state from out-of-scope workspace records.
            account_records: list[Any] = []
            if isinstance(raw_registry_evidence, Mapping):
                for collection_key, collection in raw_registry_evidence.items():
                    key_name = str(getattr(collection_key, "value", collection_key) or "").strip().upper()
                    if key_name != "ACCOUNT":
                        continue
                    for record in collection or ():
                        cid = _canonical_id(record)
                        if eligible_ids and cid not in eligible_ids:
                            continue
                        account_records.append(record)
            if account_records:
                das_evidence["account"] = tuple(account_records)

            registry_snapshot_id = (
                registry_context.get("source_snapshot_id")
                or registry_context.get("registry_snapshot_id")
                or (registry_context.get("metadata") or {}).get("transparency_registry_snapshot_id")
            ) if isinstance(registry_context, Mapping) else None
            if registry_snapshot_id:
                das_evidence["registry_snapshot"] = ({
                    "snapshot_id": str(registry_snapshot_id),
                    "registry_snapshot_id": str(registry_snapshot_id),
                    "evidence_type": "registry_snapshot",
                    "origin": "REGISTRY_DERIVED",
                    "source_engine": "EVIDENCE_REGISTRY_V2",
                    "claim_id": claim_id,
                    "version_number": version_number,
                },)

            # Canonical and Governance audit streams remain separate. The first is
            # system/lifecycle history; the second is substantive governance
            # oversight. Transparency can therefore display composition without
            # pretending these records have identical semantics.
            if combined_audit_events:
                das_evidence["audit_events"] = tuple(combined_audit_events)
            if canonical_audit_events:
                das_evidence["canonical_audit_events"] = tuple(canonical_audit_events)
            if governance_audit_events:
                das_evidence["governance_audit_events"] = tuple(governance_audit_events)

            raw_metadata = registry_context.get("metadata") or {} if isinstance(registry_context, Mapping) else {}
            das_metadata = dict(registry_for_das.get("metadata") or {})
            das_metadata.update({
                "transparency_requirement_types": tuple(raw_metadata.get("transparency_requirement_types") or ("evidence_record", "registry_snapshot")),
                "transparency_registry_projection": True,
                "transparency_registry_record_count": int(raw_metadata.get("transparency_registry_record_count", len(filtered_semantic_records)) or 0),
                "evidence_records_enumerated": True,
                "evidence_record_projection_count": len(filtered_semantic_records),
                "mapped_evidence_count": int(getattr(eligibility, "counts", {}).get("mapped", 0) or 0),
                "excluded_evidence_by_type": dict(getattr(eligibility, "excluded_evidence", {}) or {}),
                "canonical_audit_events_enumerated": canonical_audit_events_enumerated,
                "canonical_audit_event_count": len(canonical_audit_events),
                "governance_audit_events_enumerated": isinstance(governance_history, Mapping),
                "governance_audit_event_count": len(governance_audit_events),
                "audit_streams": {
                    "UCS_AUDIT_LEDGER": len(canonical_audit_events),
                    "GOVERNANCE_OVERSIGHT": len(governance_audit_events),
                },
                "governance_history": governance_history,
            })
            registry_for_das["metadata"] = das_metadata

        registry_for_das["evidence"] = das_evidence
        if resolved_claim_type is not ClaimType.TRANSPARENCY:
            das_metadata = dict(registry_for_das.get("metadata") or {})
            das_metadata["governance_history"] = governance_history
            registry_for_das["metadata"] = das_metadata

        # TPS consumes the shared CNS context first, then DAS consumes the same context.
        tps_result = None
        tps_elapsed = 0.0
        tps_reused = False
        if resolved_claim_type in self.TPS_REQUIRED_CLAIM_TYPES:
            if reuse_calculation_run and existing_tps_result is not None:
                tps_result = existing_tps_result
                tps_reused = True
                self._emit_progress(
                    progress_callback,
                    status="RUNNING",
                    phase="tps",
                    progress_percent=50,
                    stage_index=7,
                    stage_count=13,
                    message="Reusing the persisted TPS result from the current calculation run",
                )
                print(
                    "[UCS DEBUG][MATERIALIZE][PHASE_REUSED]",
                    {"phase": "tps", "calculation_run_id": calculation_run_id},
                    flush=True,
                )
            else:
                phase_started = perf_counter()
                self._emit_progress(
                    progress_callback,
                    status="RUNNING",
                    phase="tps",
                    progress_percent=42,
                    stage_index=7,
                    stage_count=13,
                    message="Running Trading Performance",
                )

                print("[UCS DEBUG][MATERIALIZE][PHASE_START]", {"phase": "tps"}, flush=True)
                tps_scope = self._build_tps_scope(claim=claim, scope=resolved_scope)
                tps_result = self.tps_service.compute_claim_performance_from_calculation_context(
                    scope=tps_scope,
                    normalized_calculation_context=normalized_calculation_context,
                )
                tps_elapsed = perf_counter() - phase_started
                print("[UCS DEBUG][MATERIALIZE][PHASE_DONE]", {"phase": "tps", "elapsed_seconds": round(tps_elapsed, 6)}, flush=True)
                self._emit_progress(
                    progress_callback,
                    status="RUNNING",
                    phase="tps",
                    progress_percent=50,
                    stage_index=7,
                    stage_count=13,
                    message="Trading Performance complete",
                )

        das_scope = self._build_das_scope(claim=claim, scope=resolved_scope)
        das_reused = False
        # A lifecycle run can reuse the persisted DAS result rather than invoke
        # the analytics engine. Initialize the phase timer on both paths; the
        # recomputation branch below replaces zero with its measured duration.
        das_elapsed = 0.0
        if reuse_calculation_run and existing_das_result is not None:
            das_result = existing_das_result
            das_reused = True
            self._emit_progress(
                progress_callback,
                status="RUNNING",
                phase="das",
                progress_percent=58,
                stage_index=8,
                stage_count=13,
                message="Reusing the persisted DAS result from the current calculation run",
            )
            print(
                "[UCS DEBUG][MATERIALIZE][PHASE_REUSED]",
                {"phase": "das", "calculation_run_id": calculation_run_id},
                flush=True,
            )
        else:
            phase_started = perf_counter()
            self._emit_progress(
                progress_callback,
                status="RUNNING",
                phase="das",
                progress_percent=50,
                stage_index=8,
                stage_count=13,
                message="Running Domain Analytics",
            )

            print("[UCS DEBUG][MATERIALIZE][PHASE_START]", {"phase": "das"}, flush=True)
            das_result = self.das_service.compute_from_calculation_context(
                scope=das_scope,
                normalized_calculation_context=normalized_calculation_context,
                registry_context_override=registry_for_das,
            )
            das_elapsed = perf_counter() - phase_started
            print("[UCS DEBUG][MATERIALIZE][PHASE_DONE]", {"phase": "das", "elapsed_seconds": round(das_elapsed, 6), "computed_output_count": self._read_value(das_result, "computed_output_count", default=0)}, flush=True)
            self._emit_progress(
                progress_callback,
                status="RUNNING",
                phase="das",
                progress_percent=58,
                stage_index=8,
                stage_count=13,
                message="Domain Analytics complete",
            )

        phase_started = perf_counter()
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="reasoning",
            progress_percent=58,
            stage_index=9,
            stage_count=13,
            message="Running Evidence Reasoning",
        )

        print("[UCS DEBUG][MATERIALIZE][PHASE_START]", {"phase": "reasoning"}, flush=True)
        evidence_reasoning_context = self.evidence_reasoning_service.evaluate(
            workspace_id=workspace_id,
            claim_id=claim_id,
            claim_scope=resolved_scope,
            registry_context=normalized_registry_context,
            eligibility=eligibility,
            normalized_calculation_context=normalized_calculation_context,
            tps_result=tps_result,
            das_result=das_result,
        )
        reasoning_elapsed = perf_counter() - phase_started
        print("[UCS DEBUG][MATERIALIZE][PHASE_DONE]", {"phase": "reasoning", "elapsed_seconds": round(reasoning_elapsed, 6)}, flush=True)
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="reasoning",
            progress_percent=67,
            stage_index=9,
            stage_count=13,
            message="Evidence Reasoning complete",        )

        # The authority gate is evaluated against the final persisted Plane-B
        # snapshot. Evidence Reasoning is the claim-scoped projection that has
        # already inspected the canonical Registry evidence for explicit,
        # source-specific authority bases. Preserve that exact authority context
        # on the final verification projection so snapshot assembly does not
        # discard the bases immediately before _build_authority_materialization.
        #
        # This is a context hand-off only: no authority is inferred here. The
        # reasoning service itself accepts only explicit authority declarations
        # backed by source identity and basis text, and _build_authority_materialization
        # still validates the structured bases before they can satisfy the gate.
        reasoning_authority_context = asdict(
            evidence_reasoning_context.authority_context
        )
        reasoning_independence_context = asdict(
            evidence_reasoning_context.independence_context
        )
        reasoning_reconciliation_context = asdict(
            evidence_reasoning_context.reconciliation_context
        )

        # Evidence Reasoning remains the owner of independence and reconciliation.
        # Capture its explicit determinations now, but do not apply them to the
        # canonical EvidenceStateSummary until that summary has been constructed
        # from the final post-eligibility projection below.
        #
        # IMPORTANT: evidence_summary is intentionally not available at this
        # point in the pipeline. Creating/replacing it here caused the runtime
        # UnboundLocalError that aborted Integrity materialization after Reasoning.
        independent_source_count = reasoning_independence_context.get(
            "independent_source_anchor_count"
        )
        reconciliation_status = reasoning_reconciliation_context.get(
            "status"
        )

        print(
            "[UCS DEBUG][REASONING][LIFECYCLE_STATE]",
            {
                "claim_id": claim_id,
                "version_number": version_number,
                "independent_source_anchor_count": independent_source_count,
                "reconciliation_status": reconciliation_status,
            },
            flush=True,
        )

        registry_for_verification = dict(registry_for_verification)
        registry_for_verification["authority_context"] = reasoning_authority_context

        print(
            "[UCS DEBUG][AUTHORITY][REASONING_CONTEXT]",
            {
                "status": reasoning_authority_context.get("status"),
                "authority_bases": len(
                    reasoning_authority_context.get("authority_bases")
                    or ()
                ),
                "claim_id": claim_id,
                "version_number": version_number,
            },
            flush=True,
        )

        # Institutional Investigation System (IIS) is a separate governed domain.
        # Claim Operations must not instantiate, persist, or simulate IIS cases during
        # ordinary claim snapshot materialization. The canonical Evidence Reasoning /
        # Reconciliation context is passed to TVS here; a future IIS integration may
        # consume governed material-investigation triggers through an explicit contract.

        # Project governed reasoning back onto the normalized verification input;
        # this is a context overlay only, never a mutation of source evidence.
        tvs_registry_context = dict(normalized_registry_context)
        tvs_registry_context["authority_context"] = asdict(evidence_reasoning_context.authority_context)
        tvs_registry_context["coverage_context"] = asdict(evidence_reasoning_context.coverage_context)
        tvs_registry_context["independence_context"] = asdict(evidence_reasoning_context.independence_context)
        tvs_registry_context["dependency_context"] = asdict(evidence_reasoning_context.dependency_context)
        tvs_registry_context["reconciliation_context"] = asdict(evidence_reasoning_context.reconciliation_context)
        tvs_registry_context["representation_context"] = asdict(evidence_reasoning_context.representation_context)
        tvs_registry_context["evidence_reasoning_context"] = evidence_reasoning_context

        # Integrity Monitor is a dedicated claim-scoped observation producer.
        # TVS receives its structured result through the explicit integrity
        # context; TVS does not execute the scan and IIS is not invoked here.
        integrity_scan_values = tuple(
            (normalized_registry_context.get("evidence") or {}).get("integrity_scan", ())
            if isinstance(normalized_registry_context, Mapping)
            and isinstance(normalized_registry_context.get("evidence"), Mapping)
            else ()
        )
        if integrity_scan_values:
            integrity_scan = integrity_scan_values[0]
            tvs_registry_context["integrity_context"] = {
                "scan": integrity_scan,
                "integrity_scan": integrity_scan,
                "alerts": tuple(integrity_scan.get("alerts") or ()) if isinstance(integrity_scan, Mapping) else (),
                "status": integrity_scan.get("status") if isinstance(integrity_scan, Mapping) else None,
                "scan_available": True,
                "source": "CLAIM_INTEGRITY_MONITOR_V2",
                "version": integrity_scan.get("version") if isinstance(integrity_scan, Mapping) else None,
            }
        else:
            tvs_registry_context["integrity_context"] = {
                "scan": None,
                "alerts": (),
                "status": "UNKNOWN",
                "scan_available": False,
                "source": "CLAIM_INTEGRITY_MONITOR_V2",
            }

        # TVS requires an explicit claim-scoped sufficiency context to
        # distinguish ESTABLISHMENT_READY from LIMITED_OR_CONDITIONAL and
        # INCONCLUSIVE. Claim Operations already owns the canonical evidence
        # eligibility result, so expose that deterministic state directly rather
        # than allowing TVS to infer it or fall back to INCONCLUSIVE. No new
        # evidence or score is created here.
        required_requirement_count = int(
            eligibility.counts.get("required_requirements", 0) or 0
        )
        eligible_required_requirement_count = int(
            eligibility.counts.get("eligible_required_requirements", 0) or 0
        )
        missing_required_requirement_count = int(
            eligibility.counts.get("missing_required_requirements", 0) or 0
        )

        if missing_required_requirement_count > 0:
            sufficiency_state = "INSUFFICIENT"
        elif required_requirement_count == 0:
            sufficiency_state = "SUFFICIENT"
        elif eligible_required_requirement_count >= required_requirement_count:
            sufficiency_state = "SUFFICIENT"
        else:
            sufficiency_state = "PARTIAL"

        tvs_registry_context["sufficiency_context"] = {
            "state": sufficiency_state,
            "outcome": sufficiency_state,
            "required_requirement_count": required_requirement_count,
            "eligible_required_requirement_count": eligible_required_requirement_count,
            "missing_required_requirement_count": missing_required_requirement_count,
            "claim_scoped": True,
            "source": "CLAIM_EVIDENCE_ELIGIBILITY",
        }

        tvs_registry_context["metadata"] = {
            **dict(tvs_registry_context.get("metadata") or {}),
            "calculation_run_id": calculation_run_id,
            "cns_normalization_id": getattr(normalized_calculation_context, "normalization_id", None),
            "sufficiency_state": sufficiency_state,
        }

        # Governance metadata was loaded before DAS so its persisted process
        # records can participate in Governance Analytics. The same canonical
        # metadata is reused below for TVS and downstream snapshot composition.


        tvs_registry_context["governance_context"] = (
            self._build_tvs_governance_context(
                claim=claim,
                governance_metadata=base_governance_metadata,
            )
        )

        # Review and dispute engines consume their own semantic context
        # boundaries. They are populated from the same persisted V2 governance
        # producer; no scoring occurs in the materializer.
        if isinstance(
            persisted_tvs_governance_context,
            Mapping,
        ):
            tvs_registry_context["review_context"] = dict(
                persisted_tvs_governance_context.get(
                    "review_context",
                    {},
                )
                or {}
            )
            tvs_registry_context["dispute_context"] = dict(
                persisted_tvs_governance_context.get(
                    "dispute_context",
                    {},
                )
                or {}
            )

        persisted_calculation_context = replace(
            normalized_calculation_context,
            projected_registry_context={},
        )

        phase_started = perf_counter()
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="tvs",
            progress_percent=67,
            stage_index=10,
            stage_count=13,
            message="Running Verification",
        )

        print("[UCS DEBUG][MATERIALIZE][PHASE_START]", {"phase": "tvs"}, flush=True)
        tvs_certificate = self._run_tvs(
            claim=claim,
            workspace=workspace,
            claim_id=claim_id,
            workspace_id=workspace_id,
            registry_context=tvs_registry_context,
            tps_result=tps_result,
            das_result=das_result,
            normalized_calculation_context=persisted_calculation_context,
            evidence_reasoning_context=evidence_reasoning_context,
            scope=resolved_scope,
            snapshot_id=(
                snapshot_id
                or self._registry_snapshot_id(registry_context)
            ),
        )
        tvs_elapsed = perf_counter() - phase_started
        print("[UCS DEBUG][MATERIALIZE][PHASE_DONE]", {"phase": "tvs", "elapsed_seconds": round(tvs_elapsed, 6)}, flush=True)
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="tvs",
            progress_percent=75,
            stage_index=10,
            stage_count=13,
            message="Verification complete",        )

        # P1: freeze the complete calculation-run lineage after all specialist
        # outputs exist. TVS remains the verification authority; Evidence
        # Reasoning only records the relationship between inputs/results/claim.
        planned_snapshot_id = (
            snapshot_id
            or self._build_composite_snapshot_id(
                registry_context=registry_context,
                claim_id=claim_id,
                version_number=version_number,
            )
        )
        evidence_reasoning_context = self.evidence_reasoning_service.attach_engine_lineage(
            context=evidence_reasoning_context,
            tps_result=tps_result,
            das_result=das_result,
            tvs_certificate=tvs_certificate,
            snapshot_id=planned_snapshot_id,
        )

        # Expose the already-produced TVS certificate as the Transparency
        # VERIFICATION_ARTIFACT requirement. TVS remains the sole computation
        # authority; this is a read-only subsystem projection.
        if resolved_claim_type is ClaimType.TRANSPARENCY and tvs_certificate is not None:
            artifact_evidence = dict(registry_for_verification.get("evidence") or {})
            certificate_id = self._read_evidence_value(
                tvs_certificate, "certificate_id", "verification_certificate_id", default=None
            )
            artifact_id = certificate_id or self._build_composite_snapshot_id(
                registry_context=registry_context,
                claim_id=claim_id,
                version_number=version_number,
            )
            artifact_evidence["verification_artifact"] = (
                {
                    "evidence_id": f"verification-artifact:{artifact_id}",
                    "canonical_evidence_id": str(artifact_id),
                    "evidence_type": "verification_artifact",
                    "origin": "SUBSYSTEM_DERIVED",
                    "source_engine": "TVS",
                    "source_system": "TVS",
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "certificate_id": certificate_id,
                    "verification_state": self._read_evidence_value(
                        tvs_certificate, "verification_state", "state", default=None
                    ),
                    "verification_band": self._read_evidence_value(
                        tvs_certificate, "verification_band", "band", default=None
                    ),
                    "verification_score": self._read_evidence_value(
                        tvs_certificate, "verification_score", "score", default=None
                    ),
                    "verification_maximum": self._read_evidence_value(
                        tvs_certificate, "verification_maximum", "maximum_points", "maximum", default=None
                    ),
                    "verified_at": self._read_evidence_value(
                        tvs_certificate, "verified_at", "generated_at", default=None
                    ),
                    "artifact_hash": self._read_evidence_value(
                        tvs_certificate, "artifact_hash", "canonical_artifact_hash", "hash", default=None
                    ),
                },
            )
            registry_for_verification = dict(registry_for_verification)
            registry_for_verification["evidence"] = artifact_evidence
            verification_metadata = dict(registry_for_verification.get("metadata") or {})
            verification_metadata["verification_artifact_materialized"] = True
            verification_metadata["verification_artifact_id"] = str(artifact_id)
            registry_for_verification["metadata"] = verification_metadata

            # Re-run eligibility once after TVS so the canonical evidence matrix
            # reflects the final claim-scoped inputs that actually exist.
            eligibility = self._resolve_evidence_eligibility_for_claim(
                claim=claim,
                claim_type=resolved_claim_type,
                scope=resolved_scope,
                registry_context=registry_for_verification,
            )

        composite_id = planned_snapshot_id
        if resolved_claim_type is ClaimType.TRANSPARENCY and tvs_certificate is not None:
            # Rebuild both engine-facing projections from the final eligibility result.
            # DAS does not need the artifact, while the downstream/verification path does.
            registry_for_verification = self._build_engine_registry_context(
                registry_context=registry_for_verification,
                eligibility=eligibility,
                include_mapped_evidence=True,
                generated_at=generated,
            )

        proof_alternative_decisions = self._evaluate_proof_alternative_evidence(
            claim_type=resolved_claim_type,
            eligibility=eligibility,
            evidence_reasoning_context=evidence_reasoning_context,
        )

        observed_scope = self._build_observed_evidence_scope(
            registry_context=registry_for_verification,
            eligibility=eligibility,
            scope=resolved_scope,
            generated_at=generated,
        )
        authority_materialization = self._build_authority_materialization(
            claim=claim,
            registry_context=registry_for_verification,
            generated_at=generated,
        )
        analytics = self._build_analytics_state(
            tps_result=tps_result,
            das_result=das_result,
            registry_context=registry_for_verification,
            eligibility=eligibility,
            claim_type=resolved_claim_type,
            generated_at=generated,
        )

        # Downstream institutional state is materialized from the canonical
        # inputs produced by Evidence Registry, TPS and TVS. Each domain keeps
        # its own semantic ownership; UCS only composes the resulting state.
        # Canonical Plane-B evidence state MUST be built from the final
        # post-eligibility projection, not from an engine-specific Registry
        # projection. TPS/TVS/DAS are allowed to narrow their own inputs, but
        # the UCS evidence state must preserve the full observed/mapped/eligible
        # population and the exact requirement denominators.
        canonical_evidence_context = self._build_canonical_evidence_context(
            registry_context=registry_for_verification,
            eligibility=eligibility,
            claim_id=claim_id,
            version_number=version_number,
            claim_type=resolved_claim_type,
            generated_at=generated,
            requirement_profile=getattr(getattr(claim, "specification", None), "evidence_requirements", None),
            claim_scope=resolved_scope,
            source_metric_inventory=analytics.source_metric_inventory,
        )
        evidence_summary = self.claim_service._adapt_registry_snapshot(
            canonical_evidence_context
        )
        if proof_alternative_decisions:
            evidence_summary = replace(
                evidence_summary,
                proof_alternative_decisions=proof_alternative_decisions,
            )

        # Evidence State is the canonical lifecycle-read model. Apply the
        # explicit independence/reconciliation determinations produced by
        # Evidence Reasoning to the final EvidenceStateSummary only after that
        # summary exists. No evidence is inferred or manufactured here.
        if independent_source_count is not None or reconciliation_status is not None:
            evidence_summary = replace(
                evidence_summary,
                independent_source_count=(
                    int(independent_source_count)
                    if independent_source_count is not None
                    else evidence_summary.independent_source_count
                ),
                reconciliation_status=(
                    str(reconciliation_status).upper()
                    if reconciliation_status is not None
                    else evidence_summary.reconciliation_status
                ),
            )
            base_governance_metadata = dict(base_governance_metadata)
            base_governance_metadata.update(
                {
                    "independent_source_count": evidence_summary.independent_source_count,
                    "reconciliation_status": evidence_summary.reconciliation_status,
                    "independence_context": reasoning_independence_context,
                    "reconciliation_context": reasoning_reconciliation_context,
                }
            )

        print(
            "[UCS DEBUG][REASONING][LIFECYCLE_STATE_PROPAGATED]",
            {
                "claim_id": claim_id,
                "version_number": version_number,
                "independent_source_count": evidence_summary.independent_source_count,
                "reconciliation_status": evidence_summary.reconciliation_status,
            },
            flush=True,
        )
        performance_summary = self.claim_service._adapt_tps_result(
            tps_result
        )
        verification_summary = self.claim_service._adapt_tvs_certificate(
            tvs_certificate
        )

        # Capture the compact Integrity Monitor result before releasing the CNS
        # Registry projection. It is the only non-TI downstream consumer of this
        # normalized projection after TVS has completed.
        integrity_scan_summary = None
        if resolved_claim_type is ClaimType.INTEGRITY and isinstance(normalized_registry_context, Mapping):
            integrity_evidence = normalized_registry_context.get("evidence") or {}
            if isinstance(integrity_evidence, Mapping):
                scan_values = tuple(integrity_evidence.get("integrity_scan") or ())
                if scan_values and isinstance(scan_values[0], Mapping):
                    scan = scan_values[0]
                    integrity_scan_summary = {
                        "scan_id": scan.get("scan_id"),
                        "version": scan.get("version"),
                        "status": scan.get("status"),
                        "scanned_record_count": scan.get("scanned_record_count"),
                        "checks": dict(scan.get("checks") or {}),
                        "alert_counts": dict(scan.get("alert_counts") or {}),
                        "source_engine": scan.get("source_engine"),
                        "methodology_version": scan.get("methodology_version"),
                        "investigation_boundary": dict(scan.get("investigation_boundary") or {}),
                    }

        # Eligibility has its own Registry-backed record/object graph in
        # addition to the raw Registry projections. The background path may
        # release only those details after all eligibility consumers finish;
        # canonical decisions, counts, requirements and summary objects remain.
        eligibility_detail_record_count = len(eligibility.records or ())
        eligibility_detail_view_count = sum(
            len(values or ())
            for collection in (
                eligibility.eligible_evidence,
                eligibility.excluded_evidence,
                eligibility.claim_evidence,
            )
            for values in collection.values()
        )
        memory_before_release = process_memory_snapshot()
        if not retain_evidence_details:
            eligibility = eligibility.without_detail_payloads()

        # The raw Registry context and CNS/engine projections are execution
        # inputs, not downstream CIL or snapshot inputs. Release only projections
        # whose consumers have completed; preserve canonical summaries,
        # analytics, TVS, governance and calculation context.
        raw_evidence = None
        evidence = None
        raw_registry_evidence = None
        source_evidence = None
        integrity_evidence = None
        integrity_scan_values = None
        integrity_scan = None
        account_values = None
        das_evidence = None
        filtered_semantic_records = None
        account_records = None
        registry_for_engines = None
        registry_for_das = None
        registry_for_verification = None
        tvs_registry_context = None
        canonical_evidence_context = None
        normalized_registry_context = None
        # The CNS projection wrapper and pre-persistence calculation context
        # each retain their own reference to projected Registry data. The
        # persisted calculation context above intentionally has an empty
        # projected_registry_context, so these pre-persistence wrappers are no
        # longer required after TVS.
        normalized_projection = None
        normalized_calculation_context = None

        # Trust Intelligence's cross-pillar elite-analytics projection is the
        # only downstream CIL consumer that still reads the original Registry
        # envelope. All other claim types use their canonical summary objects.
        if resolved_claim_type is not ClaimType.TRUST_INTELLIGENCE:
            registry_context = None

        collected_objects = gc.collect()
        memory_after_release = process_memory_snapshot()
        heap_trim_result = trim_process_heap()
        memory_after_heap_trim = process_memory_snapshot()
        print(
            "[UCS DEBUG][MATERIALIZE][PRE_DOWNSTREAM_MEMORY_RELEASE]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "claim_type": resolved_claim_type.value,
                "memory_before": memory_before_release,
                "memory_after": memory_after_release,
                "memory_after_heap_trim": memory_after_heap_trim,
                "heap_trim_result": heap_trim_result,
                "gc_collected_objects": collected_objects,
                "released_registry_projections": True,
                "released_eligibility_detail_payloads": not retain_evidence_details,
                "eligibility_detail_record_count_before_release": eligibility_detail_record_count,
                "eligibility_detail_view_count_before_release": eligibility_detail_view_count,
                "preserved_claim_eligibility": True,
                "preserved_canonical_evidence_summary": True,
            },
            flush=True,
        )

        downstream_started = perf_counter()
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="downstream",
            progress_percent=75,
            stage_index=11,
            stage_count=13,
            message="Running Claim Intelligence",
        )

        print("[UCS DEBUG][MATERIALIZE][PHASE_START]", {"phase": "downstream"}, flush=True)
        temporal_state = None
        if self.temporal_trust_service is not None:
            try:
                temporal_state = self.temporal_trust_service.get_claim_temporal_state(
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                )
            except Exception as exc:
                self._recover_failed_database_transaction(self.temporal_trust_service)
                print(
                    "[UCS DEBUG][MATERIALIZE][TEMPORAL_STATE_FALLBACK]",
                    {"error_type": type(exc).__name__, "error": str(exc)},
                    flush=True,
                )


        if resolved_claim_type is ClaimType.TRUST_INTELLIGENCE:
            ti_metadata = dict(registry_context.get("metadata") or {}) if isinstance(registry_context, Mapping) else {}
            dependency_states = ti_metadata.get("cross_pillar_dependency_states")
            if not isinstance(dependency_states, Mapping):
                dependency_states = {}
            history: tuple[Mapping[str, Any], ...] = ()
            temporal_history_events: tuple[Mapping[str, Any], ...] = ()
            workspace_claim_monitoring: dict[str, Any] = {}
            try:
                workspace_claims = self.claim_service.list_claims(workspace_id=workspace_id)
                claim_projections = self.claim_service.load_workspace_trust_intelligence_claim_projections(
                    workspace_id=workspace_id
                )
                workspace_pillar_claims, workspace_claim_monitoring = build_workspace_pillar_claim_history(
                    claims=workspace_claims,
                    projections=claim_projections,
                )
                # Keep the full pillar claim profiles in the monitoring envelope
                # so the persisted TI snapshot can trace every claim/version.
                workspace_claim_monitoring["pillar_intelligence"] = workspace_pillar_claims
            except Exception as exc:
                self._recover_failed_database_transaction(self.claim_service)
                print(
                    "[UCS DEBUG][TI][WORKSPACE_CLAIM_MONITORING_FALLBACK]",
                    {"workspace_id": workspace_id, "error_type": type(exc).__name__, "error": str(exc)},
                    flush=True,
                )

            if self.temporal_trust_service is not None:
                try:
                    history = self.temporal_trust_service.list_trust_intelligence_state_history(
                        workspace_id=workspace_id,
                        claim_id=claim_id,
                        version_number=version_number,
                    )
                except Exception as exc:
                    self._recover_failed_database_transaction(self.temporal_trust_service)
                    print(
                        "[UCS DEBUG][TI][HISTORY_FALLBACK]",
                        {"error_type": type(exc).__name__, "error": str(exc)},
                        flush=True,
                    )
                try:
                    temporal_history_events = self.temporal_trust_service.list_trust_intelligence_events(
                        workspace_id=workspace_id,
                        claim_id=claim_id,
                        version_number=version_number,
                    )
                except Exception as exc:
                    self._recover_failed_database_transaction(self.temporal_trust_service)
                    print(
                        "[UCS DEBUG][TI][EVENT_HISTORY_FALLBACK]",
                        {"error_type": type(exc).__name__, "error": str(exc)},
                        flush=True,
                    )
            ti_result = TrustIntelligenceService.from_dependency_projection(
                dependency_states=dependency_states,
                historical_states=history,
                events=temporal_history_events,
                temporal_state=temporal_state,
                generated_at=generated,
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                workspace_claim_monitoring=workspace_claim_monitoring,
            )
            trust_intelligence = TrustIntelligenceService.to_claim_projection(
                ti_result,
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                generated_at=generated,
            )
            trust_intelligence["dependency_manifest"] = tuple(
                dict(item) for item in trust_intelligence.get("canonical_state", {}).get("dependency_manifest", ())
                if isinstance(item, Mapping)
            )
            trust_intelligence["temporal_context"] = dict(
                trust_intelligence.get("canonical_state", {}).get("temporal_context") or {}
            )
            trust_intelligence["historical_states"] = tuple(dict(item) for item in history)

            # Materialize the bounded institutional analytical projection that
            # consumes the canonical 11-pillar dependency state. This method is
            # deliberately a read-model adapter: it does not recalculate DAS,
            # TPS, TVS or Trust Intelligence state. The function existed as part
            # of the TI contract but was previously never wired into the actual
            # materialization path, which left the persisted TI analytics
            # projection incomplete even when every lower-pillar DAS snapshot
            # was available.
            try:
                canonical_elite_analytics = trust_intelligence.get("elite_analytics")
                compact_elite_analytics = self._build_trust_intelligence_elite_analytics(
                    registry_context=(
                        registry_context
                        if isinstance(registry_context, Mapping)
                        else {}
                    ),
                    trust_intelligence=trust_intelligence,
                    generated_at=generated,
                )
                trust_intelligence["elite_analytics"] = (
                    _merge_ti_elite_analytics_with_canonical_graphs(
                        compact_elite_analytics,
                        canonical_elite_analytics
                        if isinstance(canonical_elite_analytics, Mapping)
                        else {},
                    )
                )
            except Exception as exc:
                print(
                    "[UCS DEBUG][TI][ANALYTICS_PROJECTION_WARNING]",
                    {
                        "workspace_id": workspace_id,
                        "claim_id": claim_id,
                        "version_number": version_number,
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                    },
                    flush=True,
                )
                raise ClaimMaterializationError(
                    "Trust Intelligence analytical projection could not be materialized."
                ) from exc

            ti_elite_analytics = trust_intelligence.get("elite_analytics")
            if isinstance(ti_elite_analytics, Mapping):
                ti_analytics_distribution = ti_elite_analytics.get(
                    "analytics_materialization_distribution", {}
                )
                print(
                    "[UCS DEBUG][TI][ANALYTICS_PROJECTION_READY]",
                    {
                        "workspace_id": workspace_id,
                        "claim_id": claim_id,
                        "version_number": version_number,
                        "distribution": dict(ti_analytics_distribution)
                        if isinstance(ti_analytics_distribution, Mapping)
                        else {},
                    },
                    flush=True,
                )

            print(
                "[UCS DEBUG][TI][CANONICAL_SYNTHESIS]",
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "state": ti_result.state.current_state,
                    "confidence": ti_result.state.confidence,
                    "readiness": ti_result.state.readiness.state,
                    "stability": ti_result.state.stability,
                    "trend": ti_result.state.trend,
                    "pillars": len(ti_result.state.pillar_states),
                    "history_count": len(history),
                    "revalidation_required": bool(ti_result.state.revalidation_triggers),
                },
                flush=True,
            )

        authoring_contract: Mapping[str, Any] | None = None
        authoring_loader = getattr(self.claim_service, "get_claim_authoring_contract", None)
        if not callable(authoring_loader):
            authoring_contract = {"_authoring_contract_read_status": "NOT_SUPPORTED"}
        else:
            try:
                authoring_contract = authoring_loader(
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                )
                if authoring_contract is None:
                    authoring_contract = {"_authoring_contract_read_status": "NOT_FOUND"}
                elif isinstance(authoring_contract, Mapping):
                    authoring_contract = {**authoring_contract, "_authoring_contract_read_status": "AVAILABLE"}
            except Exception as exc:
                # Preserve the fact that the authoring contract could not be
                # read. Do not falsely report that no submitted question exists.
                authoring_contract = {"_authoring_contract_read_status": "READ_FAILED"}
                print(
                    "[UCS DEBUG][MATERIALIZE][AUTHORING_CONTRACT_WARNING]",
                    {"workspace_id": workspace_id, "claim_id": claim_id, "version_number": version_number, "error_type": type(exc).__name__},
                    flush=True,
                )

        downstream = self.downstream_service.materialize(
            claim=claim,
            evidence=evidence_summary,
            performance=performance_summary,
            verification=verification_summary,
            analytics=analytics,
            observed_scope=observed_scope,
            governance_metadata=base_governance_metadata,
            trust_intelligence=trust_intelligence,
            evidence_reasoning_context=evidence_reasoning_context,
            temporal_state=temporal_state,
            normalized_calculation_context=persisted_calculation_context,
            authoring_contract=authoring_contract,
            snapshot_id=composite_id,
            generated_at=generated,
        )
        findings = downstream.findings
        claim_intelligence = dict(downstream.claim_intelligence)
        governance = downstream.governance
        relationships = downstream.relationships
        public_trust = downstream.public_trust
        governance_history = downstream.governance_history
        downstream_trust_intelligence = dict(downstream.trust_intelligence)
        if resolved_claim_type is ClaimType.TRUST_INTELLIGENCE:
            trust_intelligence = {
                **downstream_trust_intelligence,
                **dict(trust_intelligence),
            }
        else:
            trust_intelligence = downstream_trust_intelligence

        # Claim Intelligence interpretation is attached to AnalyticsState as
        # metadata only; TPS/DAS remain the calculation owners.
        finding_meta = downstream.findings
        analytics = replace(
            analytics,
            claim_type=resolved_claim_type.value,
            claim_profile_version=finding_meta.profile_version,
            analytics_families=tuple(
                finding_meta.analytical_posture.get("families", ())
                if isinstance(finding_meta.analytical_posture, Mapping)
                else ()
            ),
            elite_relationships=tuple(
                finding_meta.intelligence_relationships[i].get("relationship")
                for i in range(len(finding_meta.intelligence_relationships))
                if isinstance(finding_meta.intelligence_relationships[i], Mapping)
                and finding_meta.intelligence_relationships[i].get("relationship")
            ),
            applicable_output_count=int(
                finding_meta.analytical_posture.get("applicable_output_count", analytics.domain_output_count)
                if isinstance(finding_meta.analytical_posture, Mapping)
                else analytics.domain_output_count
            ),
            applicable_output_coverage_ratio=(
                float(finding_meta.analytical_posture.get("computed_output_coverage"))
                if isinstance(finding_meta.analytical_posture, Mapping)
                and finding_meta.analytical_posture.get("computed_output_coverage") is not None
                else analytics.analytical_coverage_ratio
            ),
            interpretation=finding_meta.intelligence_summary,
            population_context={
                "registry_evidence_count": evidence_summary.evidence_count,
                "mapped_evidence_count": evidence_summary.mapped_count,
                "eligible_evidence_count": evidence_summary.eligible_count,
                "tps_trade_count": performance_summary.trade_count,
                "tps_version": performance_summary.version,
                "das_output_count": analytics.domain_output_count,
            },
        )
        if resolved_claim_type is ClaimType.TRUST_INTELLIGENCE:
            analytics = self._build_trust_intelligence_analytics_state(
                analytics=analytics,
                trust_intelligence=trust_intelligence,
                generated_at=generated,
            )
        downstream_elapsed = perf_counter() - downstream_started
        print("[UCS DEBUG][MATERIALIZE][PHASE_DONE]", {"phase": "downstream", "elapsed_seconds": round(downstream_elapsed, 6)}, flush=True)
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="downstream",
            progress_percent=83,
            stage_index=11,
            stage_count=13,
            message="Claim Intelligence complete",        )

        # Preserve caller-supplied metadata while making the newly materialized
        # domain state addressable from the canonical snapshot metadata.
        # Persist the same versioned generic requirement evaluation consumed by
        # lifecycle authorization. Conditional applicability is driven only by an
        # explicit Registry requirement-status decision; record absence alone is
        # not interpreted as an inactive condition.
        # Persist the same normalized requirement profile consumed by lifecycle
        # authorization. Legacy claims may have an empty/absent Plane-A vector;
        # ClaimContextBuilder supplies the canonical claim-type profile in that
        # case. The eligibility resolver below uses this same normalized profile.
        requirement_context = ClaimContextBuilder.from_existing_claim(claim)
        authority_materialization["requirement_profile_summary"] = requirement_profile_summary(
            requirement_context.evidence_requirements,
            activations=getattr(evidence_summary, "requirement_status", {}),
        )
        base_governance_metadata = dict(
            base_governance_metadata,
            authority_materialization=authority_materialization,
            downstream_materialization=downstream.metadata,
            **({"integrity_monitor": integrity_scan_summary} if integrity_scan_summary is not None else {}),
        )

        # IMPORTANT: the full Registry projection is an execution input for
        # TVS/DAS, not a persistence payload. Persist only the canonical
        # EvidenceStateSummary produced from that projection. This keeps the UCS
        # snapshot bounded while preserving all Registry-derived counts, states,
        # reconciliation information, requirement status and provenance that the
        # read model actually exposes. The full evidence projection remains alive
        # only for the current materialization run.
        # Persist only the canonical EvidenceStateSummary. The raw Registry
        # records remain owned by Evidence Registry; they are never duplicated
        # into the UCS snapshot bundle.
        persisted_evidence_summary = evidence_summary

        print(
            "[UCS DEBUG][EVIDENCE][FINAL_CANONICAL_SUMMARY]",
            {
                "claim_id": claim_id,
                "version_number": version_number,
                "evidence_count": persisted_evidence_summary.evidence_count,
                "source_count": persisted_evidence_summary.source_count,
                "independent_source_count": persisted_evidence_summary.independent_source_count,
                "reconciliation_status": persisted_evidence_summary.reconciliation_status,
                "authority_materialization_status": authority_materialization.get("status"),
                "authority_basis_required": authority_materialization.get("authority_basis_required"),
            },
            flush=True,
        )

        envelope = CanonicalIntegrationEnvelope(
            registry_snapshot=persisted_evidence_summary,
            tps_result=tps_result,
            tvs_certificate=tvs_certificate,
            observed_scope=observed_scope,
            findings=findings,
            claim_intelligence=claim_intelligence,
            analytics=analytics,
            governance=governance,
            relationships=relationships,
            public_trust=public_trust,
            governance_history=governance_history,
            governance_metadata=base_governance_metadata,
            trust_intelligence=dict(trust_intelligence),
            normalized_calculation_context=persisted_calculation_context,
            das_result=das_result,
            evidence_reasoning_context=evidence_reasoning_context,
            calculation_run_id=calculation_run_id,
            snapshot_id=composite_id,
            generated_at=generated,
        )

        snapshot_started = perf_counter()
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="snapshot_build",
            progress_percent=83,
            stage_index=12,
            stage_count=13,
            message="Running Snapshot Assembly",
        )

        print("[UCS DEBUG][MATERIALIZE][PHASE_START]", {"phase": "snapshot_build"}, flush=True)
        bundle = self.claim_service.build_snapshot_bundle(
            envelope=envelope,
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
        )

        runtime_result_metadata: dict[str, Any] = {}
        if not retain_evidence_details:
            runtime_result_metadata = {
                "tps_available": tps_result is not None,
                "das_available": das_result is not None,
                "das_computed_output_count": (
                    self._read_value(das_result, "computed_output_count", default=0)
                    if das_result is not None else 0
                ),
                "das_unavailable_output_count": (
                    len(self._read_value(das_result, "unavailable_outputs", default={}) or {})
                    if das_result is not None else 0
                ),
                "das_domains_executed": tuple(
                    self._read_value(
                        self._read_value(das_result, "metadata", default=None),
                        "domains_executed",
                        default=(),
                    ) or ()
                ),
                "das_analytics_version": (
                    self._read_value(
                        self._read_value(das_result, "metadata", default=None),
                        "calculation_version",
                        default=None,
                    ) if das_result is not None else None
                ),
                "tvs_available": tvs_certificate is not None,
                "governance_history_materialized": persisted_governance_history is not None,
                "governance_history_record_count": (
                    int(persisted_governance_history.get("record_count", 0))
                    if isinstance(persisted_governance_history, Mapping) else 0
                ),
            }
            canonical_ti_state_for_temporal = (
                trust_intelligence.get("canonical_state")
                if resolved_claim_type is ClaimType.TRUST_INTELLIGENCE
                and isinstance(trust_intelligence, Mapping)
                else None
            )
            # The bundle owns the canonical persisted values. Release duplicate
            # runtime projections before recursive serialization and JSONB flush.
            envelope = None
            downstream = None
            findings = None
            claim_intelligence = None
            governance = None
            relationships = None
            public_trust = None
            governance_history = None
            downstream_trust_intelligence = None
            analytics = None
            tps_result = None
            tvs_certificate = None
            das_result = None
            evidence_reasoning_context = None
            persisted_calculation_context = None
            persisted_evidence_summary = None
            evidence_summary = None
            performance_summary = None
            verification_summary = None
            observed_scope = None
            base_governance_metadata = None
            authoring_contract = None
            persisted_governance_history = None
            trust_intelligence = (
                {"canonical_state": canonical_ti_state_for_temporal}
                if canonical_ti_state_for_temporal is not None else None
            )
            collected_snapshot_objects = gc.collect()
            memory_before_snapshot_heap_trim = process_memory_snapshot()
            snapshot_heap_trim_result = trim_process_heap()
            memory_after_snapshot_heap_trim = process_memory_snapshot()
            print(
                "[UCS DEBUG][MATERIALIZE][SNAPSHOT_HEAP_RELEASE]",
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "gc_collected_objects": collected_snapshot_objects,
                    "memory_before_heap_trim": memory_before_snapshot_heap_trim,
                    "memory_after_heap_trim": memory_after_snapshot_heap_trim,
                    "heap_trim_result": snapshot_heap_trim_result,
                },
                flush=True,
            )

        snapshot_elapsed = perf_counter() - snapshot_started
        print("[UCS DEBUG][MATERIALIZE][PHASE_DONE]", {"phase": "snapshot_build", "elapsed_seconds": round(snapshot_elapsed, 6)}, flush=True)
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="snapshot_build",
            progress_percent=92,
            stage_index=12,
            stage_count=13,
            message="Snapshot Assembly complete",
            snapshot_id=composite_id,
        )

        # Use the canonical persistence boundary already owned by Claim Operations.
        # The durable Plane B snapshot becomes available before the separate
        # Temporal Trust dependency index is finalized. This allows the UI to
        # refresh from one coherent snapshot while Temporal Trust finishes its
        # control-plane write.
        phase_started = perf_counter()
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="persistence",
            progress_percent=92,
            stage_index=13,
            stage_count=13,
            message="Persisting canonical Plane B snapshot",
        )

        print("[UCS DEBUG][MATERIALIZE][PHASE_START]", {"phase": "persistence"}, flush=True)

        # Read the exact prior canonical version before the current snapshot is
        # persisted. The comparison is read-only and never recalculates metrics.
        prior_bundle_for_change_observation = None
        if self.temporal_trust_service is not None and version_number > 1:
            try:
                prior_bundle_for_change_observation = self.claim_service.get_snapshot_bundle(
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number - 1,
                )
            except Exception as exc:
                print(
                    "[UCS DEBUG][MATERIALIZE][ANALYTICAL_CHANGE_PRIOR_READ_WARNING]",
                    {"workspace_id": workspace_id, "claim_id": claim_id, "version_number": version_number, "error_type": type(exc).__name__, "error": str(exc)[:300]},
                    flush=True,
                )

        change_observations: list[Mapping[str, Any]] | None = None
        change_observation_build_error: str | None = None
        change_observation_build_error_type: str | None = None
        if self.temporal_trust_service is not None:
            try:
                change_observations = build_analytical_change_observations(
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                    claim_type=resolved_claim_type.value,
                    bundle=bundle,
                    prior_bundle=prior_bundle_for_change_observation,
                )
            except Exception as exc:
                # Retain only bounded diagnostic text. Keeping the exception
                # object also retains its traceback frames and may keep the
                # large current/prior bundles alive across persistence.
                change_observation_build_error = str(exc)[:300]
                change_observation_build_error_type = type(exc).__name__
            prior_bundle_for_change_observation = None

        prepared_temporal_dependencies = None
        if not retain_evidence_details and self.temporal_trust_service is not None:
            # The final immutable ID is deterministic from the durable request.
            # Extract this compact dependency set before persistence releases the
            # full canonical bundle graph.
            from .snapshot_revision_repository import derive_snapshot_revision_id
            final_revision_id = derive_snapshot_revision_id(revision_request_id)
            final_composite_id = (
                f"ucs-v2r:{int(claim_id)}:{int(version_number)}:{final_revision_id}"
            )
            dependency_bundle = replace(bundle, composite_snapshot_id=final_composite_id)
            prepared_temporal_dependencies = self.temporal_trust_service.dependency_keys_for_bundle(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                bundle=dependency_bundle,
            )
            dependency_bundle = None
            print(
                "[UCS DEBUG][MATERIALIZE][TEMPORAL_DEPENDENCIES_PREPARED]",
                {"workspace_id": workspace_id, "claim_id": claim_id,
                 "version_number": version_number,
                 "dependency_count": len(prepared_temporal_dependencies),
                 "snapshot_id": final_composite_id},
                flush=True,
            )

        save_snapshot = self.claim_service.save_snapshot
        save_snapshot_kwargs: dict[str, Any] = {
            "workspace_id": workspace_id,
            "claim_id": claim_id,
            "version_number": version_number,
            "bundle": bundle,
            "revision_request_id": revision_request_id,
            "source_claim_hash": source_claim_hash,
            "actor_user_id": actor_user_id,
        }
        if lease_owner:
            save_snapshot_kwargs["lease_owner"] = lease_owner
        # The production persistence service exposes the worker-only release
        # option. Lightweight adapters and legacy test spies keep the original
        # save_snapshot signature and must not be forced to accept new kwargs.
        try:
            save_snapshot_parameters = inspect.signature(save_snapshot).parameters
            supports_snapshot_release = (
                "release_bundle_after_persistence" in save_snapshot_parameters
                or any(
                    parameter.kind is inspect.Parameter.VAR_KEYWORD
                    for parameter in save_snapshot_parameters.values()
                )
            )
        except (TypeError, ValueError):
            supports_snapshot_release = False
        if supports_snapshot_release:
            save_snapshot_kwargs["release_bundle_after_persistence"] = (
                not retain_evidence_details
            )
        bundle = save_snapshot(**save_snapshot_kwargs)
        # The revision writer owns the final composite identity. Every later
        # Temporal Trust observation and returned result uses that exact ID.
        composite_id = bundle.composite_snapshot_id
        if change_observations is not None:
            change_observations = _bind_analytical_observations_to_snapshot(
                change_observations,
                composite_id,
            )

        # Write idempotent, observation-only analytical changes into the
        # Temporal Trust ledger. Candidate observations were calculated before
        # snapshot persistence so the previous full bundle could be released
        # before recursive serialization and the database JSONB flush.
        if self.temporal_trust_service is not None:
            try:
                if change_observation_build_error is not None:
                    raise RuntimeError(
                        f"{change_observation_build_error_type or 'ANALYTICAL_CHANGE_OBSERVATION_FAILED'}:"
                        f"{change_observation_build_error}"
                    )
                recorded_change_events = self.temporal_trust_service.record_observed_analytical_changes(
                    workspace_id=workspace_id,
                    observations=change_observations or (),
                )
                print(
                    "[UCS DEBUG][MATERIALIZE][ANALYTICAL_CHANGE_OBSERVATIONS]",
                    {
                        "workspace_id": workspace_id,
                        "claim_id": claim_id,
                        "version_number": version_number,
                        "candidate_observations": len(change_observations or ()),
                        "recorded_or_already_present": len(recorded_change_events),
                    },
                    flush=True,
                )
            except Exception as exc:
                try:
                    self.temporal_trust_service.db.rollback()
                except Exception:
                    pass
                print(
                    "[UCS DEBUG][MATERIALIZE][ANALYTICAL_CHANGE_OBSERVATION_WARNING]",
                    {"workspace_id": workspace_id, "claim_id": claim_id, "version_number": version_number, "error_type": type(exc).__name__, "error": str(exc)[:300]},
                    flush=True,
                )

        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="snapshot_persisted",
            progress_percent=96,
            stage_index=13,
            stage_count=13,
            message="Canonical Plane B snapshot persisted; finalizing Temporal Trust state",
            snapshot_id=composite_id,
        )

        temporal_trust_warning: str | None = None
        temporal_trust_status = "NOT_CONFIGURED"
        if self.temporal_trust_service is not None:
            temporal_trust_status = "COMPLETED"
            try:
                self.temporal_trust_service.register_snapshot_dependencies(
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                    bundle=(bundle if retain_evidence_details else None),
                    prepared_dependencies=prepared_temporal_dependencies,
                    calculation_run_id=calculation_run_id,
                    progress_callback=progress_callback,
                )
                if resolved_claim_type is ClaimType.TRUST_INTELLIGENCE:
                    canonical_state = trust_intelligence.get("canonical_state") if isinstance(trust_intelligence, Mapping) else None
                    if isinstance(canonical_state, Mapping):
                        temporal_context = canonical_state.get("temporal_context") or {}
                        try:
                            self.temporal_trust_service.record_trust_intelligence_state_observation(
                                workspace_id=workspace_id,
                                claim_id=claim_id,
                                version_number=version_number,
                                state_id=str(canonical_state.get("state_id") or ""),
                                current_trust_state=str(canonical_state.get("current_state") or "UNKNOWN"),
                                confidence=str(canonical_state.get("confidence") or "LIMITED"),
                                readiness=str((canonical_state.get("readiness") or {}).get("state") or "UNKNOWN"),
                                trend=str(canonical_state.get("trend") or "INSUFFICIENT_HISTORY"),
                                stability=str(canonical_state.get("stability") or "NO_PRIOR_GOVERNED_TRUST_STATE"),
                                methodology_version=str(canonical_state.get("methodology_version") or TrustIntelligenceService.METHODOLOGY_VERSION),
                                generated_at=generated,
                                prior_state=temporal_context.get("prior_state"),
                                metadata={
                                    "snapshot_id": composite_id,
                                    "claim_type": resolved_claim_type.value,
                                },
                            )
                        except Exception as exc:
                            print(
                                "[UCS DEBUG][TI][STATE_HISTORY_WARNING]",
                                {"error_type": type(exc).__name__, "error": str(exc)},
                                flush=True,
                            )
                self._emit_progress(
                    progress_callback,
                    status="RUNNING",
                    phase="temporal_trust",
                    progress_percent=98,
                    stage_index=13,
                    stage_count=13,
                    message="Temporal Trust dependency state synchronized",
                    snapshot_id=composite_id,
                )
            except OperationalError as exc:
                temporal_trust_status = "FAILED"
                temporal_trust_warning = str(exc)
                print(
                    "[UCS DEBUG][MATERIALIZE][TEMPORAL_TRUST_WARNING]",
                    {
                        "workspace_id": workspace_id,
                        "claim_id": claim_id,
                        "version_number": version_number,
                        "error": str(exc),
                        "require_temporal_trust": require_temporal_trust,
                    },
                    flush=True,
                )
                if require_temporal_trust:
                    raise
                self._emit_progress(
                    progress_callback,
                    status="RUNNING",
                    phase="temporal_trust",
                    progress_percent=98,
                    stage_index=13,
                    stage_count=13,
                    message="Temporal Trust synchronization deferred; canonical snapshot remains persisted",
                    snapshot_id=composite_id,
                )

        if not retain_evidence_details:
            # Temporal Trust has finished consuming the canonical bundle. The
            # isolated worker returns only durable status and snapshot identity,
            # so release the final full object graph before constructing result.
            # The cache entry is only a disposable read-through copy: the
            # immutable revision is committed, so the next reader can safely
            # reload it from persistence rather than pinning this large bundle
            # in the process heap after a background materialization.
            snapshot_cache_entry_invalidated = self.claim_service.snapshot_cache.invalidate(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
            )
            bundle = None
            change_observations = None
            prior_bundle_for_change_observation = None
            trust_intelligence = None
            canonical_ti_state_for_temporal = None
            collected_post_persistence_objects = gc.collect()
            memory_before_post_persistence_trim = process_memory_snapshot()
            post_persistence_heap_trim_result = trim_process_heap()
            memory_after_post_persistence_trim = process_memory_snapshot()
            print(
                "[UCS DEBUG][MATERIALIZE][POST_PERSISTENCE_HEAP_RELEASE]",
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "gc_collected_objects": collected_post_persistence_objects,
                    "snapshot_cache_entry_invalidated": snapshot_cache_entry_invalidated,
                    "memory_before_heap_trim": memory_before_post_persistence_trim,
                    "memory_after_heap_trim": memory_after_post_persistence_trim,
                    "heap_trim_result": post_persistence_heap_trim_result,
                },
                flush=True,
            )

        persistence_elapsed = perf_counter() - phase_started
        print("[UCS DEBUG][MATERIALIZE][PHASE_DONE]", {"phase": "persistence", "elapsed_seconds": round(persistence_elapsed, 6)}, flush=True)
        self._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="persistence",
            progress_percent=100,
            stage_index=13,
            stage_count=13,
            message=(
                "Canonical Plane B snapshot persisted"
                if temporal_trust_warning is None
                else "Canonical Plane B snapshot persisted with Temporal Trust warning"
            ),
            snapshot_id=composite_id,
        )

        elapsed = perf_counter() - started
        completion_status = "COMPLETED_WITH_WARNINGS" if temporal_trust_warning else "COMPLETED"
        completion_message = (
            "Materialization complete"
            if temporal_trust_warning is None
            else "Materialization complete; Temporal Trust dependency synchronization is pending"
        )
        print("[UCS DEBUG][MATERIALIZE][DONE]", {"workspace_id": workspace_id, "claim_id": claim_id, "version_number": version_number, "total_seconds": round(elapsed, 6), "status": completion_status}, flush=True)
        self._emit_progress(
            progress_callback,
            status=completion_status,
            phase="completed",
            progress_percent=100,
            stage_index=len(self.PROGRESS_PHASES),
            stage_count=len(self.PROGRESS_PHASES),
            message=completion_message,
            snapshot_id=composite_id,
        )


        return ClaimMaterializationResult(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            claim_type=resolved_claim_type,
            eligibility=eligibility,
            # The isolated worker returns durable progress and snapshot identity,
            # not another live object graph of calculations and source evidence.
            # Canonical values remain in the immutable persisted snapshot.
            tps_result=tps_result if retain_evidence_details else None,
            tvs_certificate=tvs_certificate if retain_evidence_details else None,
            snapshot_bundle=bundle if retain_evidence_details else None,
            composite_snapshot_id=composite_id,
            generated_at=generated,
            elapsed_seconds=elapsed,
            das_result=das_result if retain_evidence_details else None,
            normalized_calculation_context=(
                persisted_calculation_context if retain_evidence_details else None
            ),
            evidence_reasoning_context=(
                evidence_reasoning_context if retain_evidence_details else None
            ),
            calculation_run_id=calculation_run_id,
            metadata={
                "tps_required": resolved_claim_type
                in self.TPS_REQUIRED_CLAIM_TYPES,
                "tps_available": runtime_result_metadata.get("tps_available", tps_result is not None),
                "das_available": runtime_result_metadata.get("das_available", das_result is not None),
                "tps_reused_from_prior_calculation": tps_reused,
                "das_reused_from_prior_calculation": das_reused,
                "calculation_run_id": calculation_run_id,
                "das_computed_output_count": runtime_result_metadata.get(
                    "das_computed_output_count",
                    self._read_value(das_result, "computed_output_count", default=0)
                    if das_result is not None else 0,
                ),
                "das_unavailable_output_count": runtime_result_metadata.get(
                    "das_unavailable_output_count",
                    len(self._read_value(das_result, "unavailable_outputs", default={}) or {})
                    if das_result is not None else 0,
                ),
                "das_domains_executed": runtime_result_metadata.get(
                    "das_domains_executed",
                    tuple(
                        self._read_value(
                            self._read_value(das_result, "metadata", default=None),
                            "domains_executed",
                            default=(),
                        ) or ()
                    ),
                ),
                "das_analytics_version": runtime_result_metadata.get(
                    "das_analytics_version",
                    self._read_value(
                        self._read_value(das_result, "metadata", default=None),
                        "calculation_version",
                        default=None,
                    ) if das_result is not None else None,
                ),
                "tvs_available": runtime_result_metadata.get("tvs_available", tvs_certificate is not None),
                "governance_history_materialized": runtime_result_metadata.get(
                    "governance_history_materialized",
                    persisted_governance_history is not None,
                ),
                "governance_history_record_count": runtime_result_metadata.get(
                    "governance_history_record_count",
                    int(persisted_governance_history.get("record_count", 0))
                    if isinstance(persisted_governance_history, Mapping) else 0,
                ),
                "authority_materialization": authority_materialization,
                "registered_evidence": eligibility.counts["registered"],
                "mapped_evidence": eligibility.counts.get("mapped", 0),
                "eligible_evidence": eligibility.counts["eligible"],
                "excluded_evidence": eligibility.counts["excluded"],
                "expected_requirement_types": tuple(sorted(expected_requirement_types)),
                "expected_registry_query_types": tuple(sorted(expected_registry_query_types)),
                "returned_registry_types": tuple(sorted(diagnostic_returned_types)),
                "missing_registry_types": tuple(missing_registry_types),
                "missing_required_requirements": eligibility.counts[
                    "missing_required_requirements"
                ],
                "phase_seconds": {
                    "registry": registry_elapsed,
                    "eligibility": eligibility_elapsed,
                    "registry_projections": projection_elapsed,
                    "cns": cns_elapsed,
                    "tps": tps_elapsed,
                    "das": das_elapsed,
                    "reasoning": reasoning_elapsed,
                    "governance": governance_elapsed,
                    "tvs": tvs_elapsed,
                    "downstream": downstream_elapsed,
                    "snapshot_build": snapshot_elapsed,
                    "persistence": persistence_elapsed,
                    "total": elapsed,
                },
                "snapshot_persistence_mode": "COMPACT_EVIDENCE_STATE_SUMMARY",
                "temporal_trust_status": temporal_trust_status,
                "temporal_trust_warning": temporal_trust_warning,
                "temporal_trust_required": require_temporal_trust,
                "completion_status": completion_status,
                "completion_message": completion_message,
                "snapshot_persisted_before_temporal_trust": True,
                "performance_target_seconds": 1.0,
                "within_performance_target": elapsed < 1.0,
            },
        )


    @staticmethod
    def _resolve_currency_mode(claim: Any) -> CurrencyNormalizationMode:
        raw = ClaimMaterializationService._read_value(claim, "currency_mode", default=None)
        raw = ClaimMaterializationService._read_value(
            getattr(claim, "metadata", None), "currency_mode", default=raw
        )
        if isinstance(raw, CurrencyNormalizationMode):
            return raw
        if raw:
            try:
                return CurrencyNormalizationMode(str(raw).lower())
            except ValueError:
                pass
        return CurrencyNormalizationMode.HISTORICAL

    def _resolve_reporting_currency(self, *, workspace_id: int, claim: Any, scope: ClaimScope) -> str:
        # Active V2 routes inject a resolver backed by the already-authorized,
        # workspace-scoped Settings V2 Session. It is authoritative over claim
        # metadata because reporting denomination is a workspace preference.
        if self.reporting_currency_resolver is not None:
            candidate = self.reporting_currency_resolver(int(workspace_id))
            currency = str(candidate or "").strip().upper()
            if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
                raise ClaimMaterializationError(
                    "Workspace reporting currency resolver returned an invalid currency code."
                )
            return currency

        # Backward-compatible behavior for isolated materializer callers that
        # do not participate in the active Settings V2 route. Never consult the
        # legacy currency service; live route consumers always inject Settings V2.
        candidates = (
            ClaimMaterializationService._read_value(scope, "reporting_currency", default=None),
            ClaimMaterializationService._read_value(claim, "reporting_currency", default=None),
            ClaimMaterializationService._read_value(getattr(claim, "metadata", None), "reporting_currency", default=None),
        )
        for candidate in candidates:
            if candidate is not None and str(candidate).strip():
                currency = str(candidate).strip().upper()
                if len(currency) == 3 and currency.isascii() and currency.isalpha():
                    return currency
                raise ClaimMaterializationError("Claim reporting currency metadata is malformed.")
        return "USD"

    @staticmethod
    def _extract_provider_source_context_ids(registry_context: Any) -> tuple[str, ...]:
        evidence = registry_context.get("evidence", {}) if isinstance(registry_context, Mapping) else {}
        ids: set[str] = set()
        if isinstance(evidence, Mapping):
            collections = evidence.values()
            for collection in collections:
                records = collection if isinstance(collection, (list, tuple)) else (collection,)
                for record in records:
                    value = ClaimMaterializationService._read_value(
                        record,
                        "provider_source_context_id",
                        default=None,
                    )
                    if value is not None and str(value).strip():
                        ids.add(str(value).strip())
        return tuple(sorted(ids))


    @staticmethod
    def _count_semantic_evidence_bucket(
        collections: Any,
        evidence_type: str,
    ) -> int:
        """Count a semantic class across canonical type or storage-bucket keys."""
        if not isinstance(collections, Mapping):
            return 0
        expected_type = canonical_evidence_type(evidence_type).upper()
        expected_storage = storage_collection_key(evidence_type).casefold()
        for key, values in collections.items():
            key_token = str(getattr(key, "value", key) or "").strip()
            if (
                canonical_evidence_type(key_token).upper() == expected_type
                or key_token.casefold() == expected_storage
            ):
                return len(values or ())
        return 0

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
        """Read a canonical evidence value across its typed containers.

        Evidence Registry records can expose the same semantic fact at different
        transport layers: directly on the record, inside typed canonical
        structures (provider/instrument/etc.), or inside preserved metadata and
        payload projections. This reader follows those known canonical containers
        only; it does not invent values.
        """
        value = cls._read_value(obj, *names, default=None)
        if value is not None:
            return value

        # CanonicalEvidence stores important identity/context fields in typed
        # containers rather than flattening them onto the root object. In
        # particular, asset_class belongs to instrument and account identity
        # belongs to provider.
        for container_name in (
            "identity",
            "provider",
            "instrument",
            "execution",
            "timing",
            "financial",
            "provenance",
            "metadata",
            "custom_fields",
            "canonical_payload",
            "provenance_payload",
        ):
            container = cls._read_value(obj, container_name, default=None)
            value = cls._read_value(container, *names, default=None)
            if value is not None:
                return value

            # Metadata commonly nests account/context information one level down
            # (for example metadata.account.member_id or metadata.provider.jurisdiction).
            if isinstance(container, Mapping):
                for nested_name in (
                    "account",
                    "provider",
                    "instrument",
                    "context",
                    "scope",
                    "identity",
                ):
                    nested = container.get(nested_name)
                    value = cls._read_value(nested, *names, default=None)
                    if value is not None:
                        return value

                # Preserve values from provider/canonical payloads whose exact
                # nesting differs between adapters. Search only for the requested
                # semantic key and only to a bounded depth; no semantic value is
                # synthesized from unrelated fields.
                stack: list[tuple[Any, int]] = [(container, 0)]
                seen: set[int] = set()
                while stack:
                    current, depth = stack.pop()
                    if id(current) in seen or depth > 3:
                        continue
                    seen.add(id(current))

                    if isinstance(current, Mapping):
                        for name in names:
                            if name in current and current[name] is not None:
                                return current[name]
                        for child in current.values():
                            if isinstance(child, (Mapping, list, tuple, set)):
                                stack.append((child, depth + 1))
                    elif isinstance(current, (list, tuple, set)):
                        for child in current:
                            if isinstance(child, (Mapping, list, tuple, set)):
                                stack.append((child, depth + 1))

        return default

    @classmethod
    def _iter_evidence_objects(
        cls,
        *,
        registry_context: Mapping[str, Any],
        eligibility: ClaimEvidenceEligibilityResult,
    ) -> list[Any]:
        """Return unique objects that crossed the canonical claim eligibility gate.

        Registry candidates and claim-mapped-but-excluded rows remain available
        through the evidence reconciliation state. They must not be presented as
        the observed eligible scope.
        """
        selected: list[Any] = []
        eligible_evidence = getattr(eligibility, "eligible_evidence", {})
        if isinstance(eligible_evidence, Mapping):
            for values in eligible_evidence.values():
                if isinstance(values, (list, tuple, set)):
                    selected.extend(values)

        unique: list[Any] = []
        seen: set[tuple[str, str]] = set()
        for item in selected:
            evidence_id = cls._read_evidence_value(
                item, "canonical_evidence_id", "evidence_id", "id", "external_id", default=None
            )
            raw_type = cls._read_evidence_value(
                item, "evidence_type", "type", "kind", "source_record_type", default="UNKNOWN"
            )
            canonical_type = canonical_evidence_type(raw_type)
            dedupe_value = str(evidence_id).strip() if evidence_id is not None and str(evidence_id).strip() else f"object:{id(item)}"
            key = (canonical_type, dedupe_value)
            if key in seen:
                continue
            seen.add(key)
            unique.append(item)
        return unique

    @classmethod
    def _preserve_explicit_authority_context(
        cls,
        *,
        source_registry_context: Any,
        normalized_registry_context: Any,
        eligibility: ClaimEvidenceEligibilityResult,
    ) -> dict[str, Any]:
        """Preserve explicit authority declarations across CNS normalization.

        CNS may normalize provider evidence into a different transport shape.
        Authority, however, is a control-plane fact that must survive that
        transformation when it was explicitly declared by an already-eligible
        source record. This method therefore copies only named authority
        containers and their explicit authority-basis records. It never derives
        authority from provider identity, claim scope, or arbitrary metadata.
        """

        normalized = (
            dict(normalized_registry_context)
            if isinstance(normalized_registry_context, Mapping)
            else {}
        )

        def as_mapping(value: Any) -> Mapping[str, Any] | None:
            if isinstance(value, Mapping):
                return value
            try:
                return asdict(value)
            except (TypeError, ValueError):
                return None

        def named_authority_contexts(item: Any) -> list[Mapping[str, Any]]:
            contexts: list[Mapping[str, Any]] = []

            def add(value: Any) -> None:
                mapping = as_mapping(value)
                if mapping is not None and mapping not in contexts:
                    contexts.append(mapping)

            # First-class authority containers.
            for key in ("authority_context", "authority"):
                add(cls._read_value(item, key, default=None))

            # Durable canonical/provenance payloads explicitly preserved by
            # Evidence Registry. Do not recurse through arbitrary payloads.
            for payload_key in (
                "canonical_payload",
                "provenance_payload",
                "metadata",
            ):
                payload = cls._read_value(item, payload_key, default=None)
                payload_mapping = as_mapping(payload)
                if payload_mapping is None:
                    continue
                for key in ("authority_context", "authority"):
                    add(payload_mapping.get(key))

            return contexts

        merged_contexts: list[Mapping[str, Any]] = []

        source_mapping = as_mapping(source_registry_context)
        if source_mapping is not None:
            add_source_context = source_mapping.get("authority_context")
            mapped = as_mapping(add_source_context)
            if mapped is not None:
                merged_contexts.append(mapped)

        normalized_mapping = as_mapping(normalized.get("authority_context"))
        if normalized_mapping is not None:
            merged_contexts.append(normalized_mapping)

        for values in getattr(eligibility, "eligible_evidence", {}).values():
            if not isinstance(values, (list, tuple, set)):
                continue
            for item in values:
                merged_contexts.extend(named_authority_contexts(item))

        bases: list[dict[str, Any]] = []
        seen_basis_keys: set[tuple[str, str, str, str]] = set()

        for context in merged_contexts:
            raw_bases = context.get("authority_bases", ())
            if isinstance(raw_bases, Mapping):
                raw_bases = (raw_bases,)
            elif not isinstance(raw_bases, (list, tuple, set)):
                raw_bases = ()

            for raw_basis in raw_bases:
                basis_mapping = as_mapping(raw_basis)
                if basis_mapping is None:
                    continue

                authority_type = basis_mapping.get("authority_type")
                authority_type = getattr(
                    authority_type,
                    "value",
                    authority_type,
                )
                source_id = basis_mapping.get("source_id")
                source_name = basis_mapping.get("source_name")
                basis_text = basis_mapping.get("basis")

                # Do not carry incomplete declarations as lifecycle-authorizing
                # bases. They may remain in their originating evidence record for
                # diagnostics, but they cannot satisfy the lifecycle contract.
                if not (
                    authority_type
                    and basis_text
                    and (source_id or source_name)
                ):
                    continue

                key = (
                    str(authority_type).strip().upper(),
                    str(source_id or "").strip(),
                    str(source_name or "").strip(),
                    str(basis_text).strip(),
                )
                if key in seen_basis_keys:
                    continue
                seen_basis_keys.add(key)
                bases.append(
                    {
                        "authority_type": authority_type,
                        "native_authority_type": basis_mapping.get("native_authority_type") or authority_type,
                        "authority_instrument": basis_mapping.get("authority_instrument"),
                        "native_authority_instrument": basis_mapping.get("native_authority_instrument"),
                        "source_id": source_id,
                        "source_name": source_name,
                        "basis": basis_text,
                        "contract_id": basis_mapping.get("contract_id"),
                        "jurisdiction": basis_mapping.get("jurisdiction"),
                        "effective_from": basis_mapping.get("effective_from"),
                        "effective_to": basis_mapping.get("effective_to"),
                        "scope_description": basis_mapping.get("scope_description"),
                        "authority_weight": basis_mapping.get(
                            "authority_weight",
                            1.0,
                        ),
                        "independent": bool(
                            basis_mapping.get("independent", False)
                        ),
                        "limitations": tuple(
                            str(value)
                            for value in (
                                basis_mapping.get("limitations")
                                or ()
                            )
                        ),
                    }
                )

        existing = normalized_mapping or {}
        existing_bases = existing.get("authority_bases", ())
        if isinstance(existing_bases, Mapping):
            existing_bases = (existing_bases,)
        elif not isinstance(existing_bases, (list, tuple, set)):
            existing_bases = ()

        for raw_basis in existing_bases:
            basis_mapping = as_mapping(raw_basis)
            if basis_mapping is None:
                continue
            authority_type = getattr(
                basis_mapping.get("authority_type"),
                "value",
                basis_mapping.get("authority_type"),
            )
            source_id = basis_mapping.get("source_id")
            source_name = basis_mapping.get("source_name")
            basis_text = basis_mapping.get("basis")
            if not (
                authority_type
                and basis_text
                and (source_id or source_name)
            ):
                continue
            key = (
                str(authority_type).strip().upper(),
                str(source_id or "").strip(),
                str(source_name or "").strip(),
                str(basis_text).strip(),
            )
            if key in seen_basis_keys:
                continue
            seen_basis_keys.add(key)
            bases.append(
                {
                    "authority_type": authority_type,
                    "native_authority_type": basis_mapping.get("native_authority_type") or authority_type,
                    "authority_instrument": basis_mapping.get("authority_instrument"),
                    "native_authority_instrument": basis_mapping.get("native_authority_instrument"),
                    "source_id": source_id,
                    "source_name": source_name,
                    "basis": basis_text,
                    "contract_id": basis_mapping.get("contract_id"),
                    "jurisdiction": basis_mapping.get("jurisdiction"),
                    "effective_from": basis_mapping.get("effective_from"),
                    "effective_to": basis_mapping.get("effective_to"),
                    "scope_description": basis_mapping.get("scope_description"),
                    "authority_weight": basis_mapping.get("authority_weight", 1.0),
                    "independent": bool(basis_mapping.get("independent", False)),
                    "limitations": tuple(
                        str(value)
                        for value in (basis_mapping.get("limitations") or ())
                    ),
                }
            )

        if bases or normalized_mapping is not None:
            preserved = dict(existing)
            if bases:
                preserved["authority_bases"] = tuple(bases)
            normalized["authority_context"] = preserved

        print(
            "[UCS DEBUG][AUTHORITY][PRESERVE_PRE_CNS]",
            {
                "authority_bases": len(bases),
                "existing_authority_context": normalized_mapping is not None,
            },
            flush=True,
        )

        return normalized


    @classmethod
    def _build_authority_materialization(
        cls,
        *,
        claim: Any,
        registry_context: Mapping[str, Any],
        generated_at: str,
    ) -> dict[str, Any]:
        """
        Project explicitly supplied Registry authority state into the
        materialization snapshot without manufacturing an authority basis.

        Plane A remains the immutable claim-definition contract. This method
        records the Plane B authority materialization result so downstream
        consumers can distinguish:

        - canonical authority requirements declared by the claim; and
        - source-specific authority actually materialized by the Registry.

        The Evidence Registry is the only upstream source allowed to establish
        a source-specific authority basis here. No authority basis is inferred
        from ordinary evidence, provider names, claim scope, or the authority
        requirement flags in the evidence matrix.
        """
        specification = getattr(claim, "specification", None)
        canonical_authority = getattr(specification, "authority_model", None)
        claim_type = getattr(specification, "claim_type", None)
        evidence_requirements = getattr(specification, "evidence_requirements", None)
        supplied_sufficiency = getattr(specification, "sufficiency_rules", None)

        if canonical_authority is None:
            canonical_authority = AuthorityModel()
        if claim_type is not None:
            canonical_authority = ClaimContextBuilder.normalize_existing_authority(
                claim_type,
                canonical_authority,
                evidence_requirements,
                supplied_sufficiency,
            )
            # The current evidence requirement profile is the source of truth for
            # derived sufficiency flags. This repairs stale legacy flags before
            # the same policy decision is written into Plane B.
            if evidence_requirements is not None:
                effective_sufficiency = ClaimContextBuilder._default_sufficiency_rules(
                    claim_type,
                    evidence_requirements,
                )
            else:
                effective_sufficiency = supplied_sufficiency
        else:
            effective_sufficiency = supplied_sufficiency

        raw_context = (
            registry_context.get("authority_context")
            if isinstance(registry_context, Mapping)
            else None
        )
        authority_context = (
            raw_context
            if isinstance(raw_context, Mapping)
            else {}
        )

        raw_bases = authority_context.get("authority_bases", ())
        if isinstance(raw_bases, Mapping):
            raw_bases = (raw_bases,)
        elif not isinstance(raw_bases, (list, tuple)):
            raw_bases = ()

        # Only explicit, source-specific authority basis records with a governed
        # canonical holder type qualify. Unknown native terminology is preserved
        # as diagnostic metadata, but does not silently satisfy authority.
        bases: list[dict[str, Any]] = []
        unqualified_bases: list[dict[str, Any]] = []
        for raw_basis in raw_bases:
            if not isinstance(raw_basis, Mapping):
                continue

            native_authority_type = raw_basis.get("native_authority_type") or raw_basis.get("authority_type")
            authority_type = normalize_authority_type(raw_basis.get("authority_type") or native_authority_type)
            native_instrument = (
                raw_basis.get("native_authority_instrument")
                or raw_basis.get("authority_instrument")
                or raw_basis.get("instrument_type")
                or raw_basis.get("document_type")
            )
            authority_instrument = normalize_authority_instrument(native_instrument)
            source_id = raw_basis.get("source_id")
            source_name = raw_basis.get("source_name")
            basis_text = raw_basis.get("basis")

            # Lifecycle authority remains fail-closed: type aliases must resolve
            # through the governed ontology, and the record must contain basis
            # text plus an identifiable source. Instrument labels (e.g. Board
            # Resolution or Account Mandate) are retained but do not create a
            # holder type or an authority basis by themselves.
            if not (authority_type and basis_text and (source_id or source_name)):
                unqualified_bases.append({
                    "native_authority_type": native_authority_type,
                    "native_authority_instrument": native_instrument,
                    "source_id": source_id,
                    "source_name": source_name,
                    "has_basis_text": bool(basis_text),
                    "reason": "UNMAPPED_AUTHORITY_TYPE_OR_INCOMPLETE_SOURCE_BASIS",
                })
                continue

            bases.append(
                {
                    "authority_type": authority_type,
                    "native_authority_type": native_authority_type,
                    "authority_instrument": authority_instrument,
                    "native_authority_instrument": native_instrument,
                    "source_id": source_id,
                    "source_name": source_name,
                    "basis": basis_text,
                    "contract_id": raw_basis.get("contract_id"),
                    "jurisdiction": raw_basis.get("jurisdiction"),
                    "effective_from": raw_basis.get("effective_from"),
                    "effective_to": raw_basis.get("effective_to"),
                    "scope_description": raw_basis.get("scope_description"),
                    "authority_weight": raw_basis.get(
                        "authority_weight",
                        1.0,
                    ),
                    "independent": bool(
                        raw_basis.get(
                            "independent",
                            False,
                        )
                    ),
                    "limitations": tuple(
                        str(value)
                        for value in (
                            raw_basis.get("limitations")
                            or ()
                        )
                    ),
                }
            )

        canonical_status = cls._read_value(
            canonical_authority,
            "status",
            default=None,
        )
        canonical_status = getattr(
            canonical_status,
            "value",
            canonical_status,
        )

        required_authority_classes = tuple(
            cls._read_value(
                canonical_authority,
                "required_authority_classes",
                default=(),
            )
            or ()
        )
        required_authority_types = tuple(
            cls._read_value(
                canonical_authority,
                "required_authority_types",
                default=(),
            )
            or ()
        )
        authority_decision = resolve_authority_requirement(
            canonical_authority,
            evidence_requirements,
            effective_sufficiency,
        )
        authority_required = authority_decision.required is True

        # Requirement applicability, source declarations, and materialization
        # state are independent dimensions. A template's authority vocabulary is
        # not a mandatory gate unless the shared requirement evaluator activates it.
        if authority_decision.required is None:
            materialized_status = "UNRESOLVED"
        elif bases:
            materialized_status = "ESTABLISHED"
        elif authority_required:
            materialized_status = "UNESTABLISHED"
        else:
            materialized_status = "NOT_REQUIRED"

        return {
            # True means the authority-materialization phase completed and the
            # resulting Plane-B authority state was written to the snapshot.
            # It does not imply that authority was required or established.
            "materialized": True,
            "status": materialized_status,
            "authority_basis_required": authority_required,
            "authority_applicability": authority_decision.applicability,
            "authority_requirement_state": authority_decision.state,
            "authority_requirement_source": authority_decision.source,
            "authority_requirement_reason": authority_decision.reason,
            "authority_requirement_conflicts": authority_decision.conflicts,
            "requirement_policy_version": REQUIREMENT_POLICY_VERSION,
            "authority_ontology_version": AUTHORITY_ONTOLOGY_VERSION,
            "unqualified_authority_basis_count": len(unqualified_bases),
            "unqualified_authority_bases": tuple(unqualified_bases),
            "authority_bases": tuple(bases),
            "source": "EVIDENCE_REGISTRY_V2",
            "authority_context_source": "EVIDENCE_REASONING_V2",
            "claim_id": cls._read_value(
                getattr(specification, "identity", None),
                "claim_id",
                default=None,
            ),
            "version_number": cls._read_value(
                getattr(specification, "identity", None),
                "version_number",
                default=None,
            ),
            "required_authority_classes": required_authority_classes,
            "preferred_authority_classes": tuple(
                cls._read_value(
                    canonical_authority,
                    "preferred_authority_classes",
                    default=(),
                )
                or ()
            ),
            "required_authority_types": tuple(
                str(getattr(value, "value", value))
                for value in required_authority_types
            ),
            "preferred_authority_types": tuple(
                str(
                    getattr(value, "value", value)
                )
                for value in (
                    cls._read_value(
                        canonical_authority,
                        "preferred_authority_types",
                        default=(),
                    )
                    or ()
                )
            ),
            "independent_authority_required": bool(
                cls._read_value(
                    canonical_authority,
                    "independent_authority_required",
                    default=False,
                )
            ),
            "effective_period_start": cls._read_value(
                canonical_authority,
                "effective_period_start",
                default=None,
            ),
            "effective_period_end": cls._read_value(
                canonical_authority,
                "effective_period_end",
                default=None,
            ),
            "jurisdiction": cls._read_value(
                canonical_authority,
                "jurisdiction",
                default=None,
            ),
            "contract_id": cls._read_value(
                canonical_authority,
                "contract_id",
                default=None,
            ),
            "scope": cls._read_value(
                canonical_authority,
                "scope",
                default=None,
            ),
            "limitations": tuple(
                cls._read_value(
                    canonical_authority,
                    "limitations",
                    default=(),
                )
                or ()
            ),
            "authority_notes": cls._read_value(
                canonical_authority,
                "authority_notes",
                default=None,
            ),
            "generated_at": generated_at,
        }


    @classmethod
    def _build_observed_evidence_scope(
        cls,
        *,
        registry_context: Mapping[str, Any],
        eligibility: ClaimEvidenceEligibilityResult,
        scope: ClaimScope,
        generated_at: str,
    ) -> ObservedEvidenceScope:
        """Build the observed scope from objects eligible for this exact claim.

        The declared ClaimScope remains the contractual boundary. The observed
        period is the min/max evidence coverage/event time among *eligible*
        objects and may be narrower than the declared period; it is not copied
        from Registry-wide rollups or registration timestamps. Mapped-but-excluded
        and unmapped candidates remain represented by EvidenceStateSummary.
        """
        objects = cls._iter_evidence_objects(
            registry_context=registry_context,
            eligibility=eligibility,
        )

        def raw_value(obj: Any, *names: str) -> Any:
            return cls._read_evidence_value(obj, *names, default=None)

        def collect(*names: str, canonical: bool = False) -> tuple[str, ...]:
            """Collect explicitly named scope facts from scalar or list-valued fields.

            Registry records may expose a dimension as either a scalar (``symbol``),
            a list of scalars (``symbols``), or a list of typed records (for example
            ``members=[{"member_id": "..."}]``). Only the requested aliases are
            read from nested records; arbitrary mapping values are never promoted
            into identity, asset, account, or member scope.
            """
            values: set[str] = set()

            def add_candidate(candidate: Any, *, depth: int = 0) -> None:
                if candidate is None:
                    return
                if isinstance(candidate, (list, tuple, set)):
                    for nested in candidate:
                        add_candidate(nested, depth=depth + 1)
                    return
                if isinstance(candidate, Mapping):
                    if depth >= 3:
                        return
                    for alias in names:
                        nested_value = raw_value(candidate, alias)
                        if nested_value is not None and nested_value is not candidate:
                            add_candidate(nested_value, depth=depth + 1)
                    return
                rendered = str(getattr(candidate, "value", candidate)).strip()
                if not rendered:
                    return
                if canonical:
                    rendered = canonical_evidence_type(rendered)
                values.add(rendered)

            for obj in objects:
                # Iterate every alias rather than stopping at the first present
                # field; plural and singular representations can both carry facts.
                for name in names:
                    value = raw_value(obj, name)
                    if value is not None:
                        add_candidate(value)
            return tuple(sorted(values))

        def parse_time(value: Any) -> datetime | None:
            if value is None:
                return None
            if isinstance(value, datetime):
                parsed = value
            else:
                rendered = str(value).strip()
                if not rendered:
                    return None
                try:
                    parsed = datetime.fromisoformat(rendered.replace("Z", "+00:00"))
                except ValueError:
                    try:
                        parsed = datetime.fromisoformat(rendered[:10])
                    except ValueError:
                        return None
            # Preserve timezone-naive source values as naive. The caller may use
            # them for calendar-period coverage, but must not label them UTC.
            return parsed

        def scope_bound(value: Any, *, upper: bool, tzinfo: Any) -> datetime | None:
            if value is None:
                return None
            rendered = value.isoformat() if isinstance(value, datetime) else str(value).strip()
            if len(rendered) == 10:
                try:
                    from datetime import date, time
                    calendar_date = date.fromisoformat(rendered)
                    bound_time = time.max if upper else time.min
                    return datetime.combine(calendar_date, bound_time, tzinfo=tzinfo)
                except ValueError:
                    return None
            parsed = parse_time(value)
            if parsed is None:
                return None
            if tzinfo is not None and parsed.tzinfo is not None:
                return parsed.astimezone(tzinfo)
            return parsed

        def timezone_aware(value: datetime | None) -> bool:
            return bool(value is not None and value.tzinfo is not None and value.utcoffset() is not None)

        def safely_before(left: datetime, right: datetime) -> bool | None:
            if timezone_aware(left) != timezone_aware(right):
                return None
            return left < right

        def clipped_interval_start(start: datetime | None, end: datetime | None) -> datetime | None:
            if start is None:
                return None
            bound = scope_bound(scope.period_start, upper=False, tzinfo=start.tzinfo)
            comparison = safely_before(start, bound) if bound is not None else None
            if bound is not None and comparison is None:
                return None
            if comparison is True:
                start = bound
            upper = scope_bound(scope.period_end, upper=True, tzinfo=start.tzinfo)
            past_upper = (safely_before(upper, start) if upper is not None else None)
            if past_upper is True:
                return None
            after_end = safely_before(end, start) if end is not None else None
            if after_end is True:
                return None
            return start

        def clipped_interval_end(start: datetime | None, end: datetime | None) -> datetime | None:
            if end is None:
                return None
            lower = scope_bound(scope.period_start, upper=False, tzinfo=end.tzinfo)
            before_lower = safely_before(end, lower) if lower is not None else None
            if lower is not None and before_lower is None:
                return None
            if before_lower is True:
                return None
            upper = scope_bound(scope.period_end, upper=True, tzinfo=end.tzinfo)
            past_upper = safely_before(upper, end) if upper is not None else None
            if past_upper is True:
                end = upper
            before_start = safely_before(end, start) if start is not None else None
            if before_start is True:
                return None
            return end

        def point_in_scope(point: datetime) -> bool:
            lower = scope_bound(scope.period_start, upper=False, tzinfo=point.tzinfo)
            upper = scope_bound(scope.period_end, upper=True, tzinfo=point.tzinfo)
            # If a timestamp and a full boundary cannot be compared without
            # inventing a timezone, omit it from the aggregate observed window.
            before_lower = safely_before(point, lower) if lower is not None else False
            after_upper = safely_before(upper, point) if upper is not None else False
            if before_lower is None or after_upper is None:
                return False
            return not (before_lower or after_upper)

        # The resolver is expected to exclude points outside claim scope. This
        # projection independently refuses to report an out-of-window point if a
        # legacy/incorrect eligibility result still contains it. Coverage intervals
        # are clipped to the claim window, so a March--October report cannot make
        # the October claim's observed start appear to be March.
        observed_times: list[datetime] = []
        date_only_source_values = False
        unqualified_source_instants = False

        def is_date_only_value(value: Any) -> bool:
            rendered = value.isoformat() if hasattr(value, "isoformat") else str(value or "").strip()
            return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", rendered))

        start_keys = (
            "source_metric_period_start", "coverage_period_start",
            "evidence_period_start", "iean_period_start",
            "effective_period_start", "period_start",
        )
        end_keys = (
            "source_metric_period_end", "coverage_period_end",
            "evidence_period_end", "iean_period_end",
            "effective_period_end", "period_end",
        )
        event_keys = (
            "effective_at", "event_time", "timestamp", "occurred_at",
            "executed_at", "execution_time", "trade_time", "deal_time",
            "measurement_time", "source_metric_reported_at",
            "reported_at", "observed_at", "snapshot_time",
            "as_of_period", "as_of",
        )
        for obj in objects:
            start_raw = raw_value(obj, *start_keys)
            end_raw = raw_value(obj, *end_keys)
            for raw_temporal_value in (start_raw, end_raw):
                if raw_temporal_value is None:
                    continue
                parsed_temporal_value = parse_time(raw_temporal_value)
                if is_date_only_value(raw_temporal_value):
                    date_only_source_values = True
                elif parsed_temporal_value is not None and not timezone_aware(parsed_temporal_value):
                    unqualified_source_instants = True
            start = parse_time(start_raw)
            end = parse_time(end_raw)
            if start is not None or end is not None:
                clipped_start = clipped_interval_start(start, end)
                clipped_end = clipped_interval_end(start, end)
                if clipped_start is not None:
                    observed_times.append(clipped_start)
                if clipped_end is not None:
                    observed_times.append(clipped_end)
                continue
            point = None
            point_raw = None
            for key in event_keys:
                point_raw = raw_value(obj, key)
                point = parse_time(point_raw)
                if point is not None:
                    break
            if point is not None and point_in_scope(point):
                observed_times.append(point)
                if is_date_only_value(point_raw):
                    date_only_source_values = True
                elif not timezone_aware(point):
                    unqualified_source_instants = True

        def utc_iso(value: datetime) -> str:
            if not timezone_aware(value):
                return value.isoformat()
            return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

        aware_observed_times = [value for value in observed_times if timezone_aware(value)]
        naive_observed_times = [value for value in observed_times if not timezone_aware(value)]
        period_timezone_state = (
            "MIXED_EXPLICIT_AND_UNQUALIFIED_TIME"
            if aware_observed_times and unqualified_source_instants else
            "MIXED_DATE_ONLY_AND_EXPLICIT_TIME"
            if aware_observed_times and date_only_source_values else
            "EXPLICIT_TIMEZONE_NORMALIZED_TO_UTC"
            if aware_observed_times else
            "MIXED_DATE_ONLY_AND_UNQUALIFIED_TIME"
            if date_only_source_values and unqualified_source_instants else
            "TIMEZONE_NOT_PROVIDED_BY_SOURCE"
            if unqualified_source_instants else
            "DATE_ONLY_NO_INSTANT"
            if date_only_source_values else
            "NO_OBSERVED_TIME"
        )
        if (aware_observed_times and (unqualified_source_instants or date_only_source_values)) or (date_only_source_values and unqualified_source_instants):
            # Mixed temporal precision cannot be ordered as a single instant
            # axis. Expose only a calendar-date envelope and state the limit.
            observed_dates = [value.date() for value in observed_times]
            period_start = min(observed_dates).isoformat()
            period_end = max(observed_dates).isoformat()
        elif date_only_source_values and not unqualified_source_instants and not aware_observed_times and observed_times:
            # Date-only source semantics remain dates; never synthesize midnight.
            observed_dates = [value.date() for value in observed_times]
            period_start = min(observed_dates).isoformat()
            period_end = max(observed_dates).isoformat()
        elif observed_times:
            ordered_times = aware_observed_times or naive_observed_times
            period_start = utc_iso(min(ordered_times))
            period_end = utc_iso(max(ordered_times))
        else:
            period_start = None
            period_end = None

        # Real source identifiers are kept separate from canonical Registry
        # object identifiers. This prevents a list of evidence IDs being counted
        # as hundreds of distinct source systems.
        source_ids = collect(
            "institutional_source_connection_id", "source_connection_id",
            "source_node_id", "source_id", "source_system_id",
        )
        if not source_ids:
            source_ids = collect("provider_name", "provider")
        registry_ids = collect(
            "canonical_evidence_id", "evidence_id", "id", "external_id"
        )
        provider_names = collect("provider_name", "provider")
        evidence_types = collect(
            "evidence_type", "source_record_type",
            "institutional_source_record_type", "type", "kind",
            canonical=True,
        )

        # Build a compact timeline projection from claim-eligible Registry objects.
        # This is not a synthetic event log: records are included only when the
        # source supplies event/observation time or an explicit evidence period.
        # Registry lifecycle timestamps are exposed separately as ingestion time.
        def rendered_time(value: Any) -> str | None:
            if value is None:
                return None
            if isinstance(value, datetime):
                return value.isoformat()
            text = str(value).strip()
            return text or None

        def time_quality(value: Any) -> str:
            rendered = rendered_time(value)
            if not rendered:
                return "NOT_SUPPLIED"
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", rendered):
                return "DATE_ONLY_NO_INSTANT"
            try:
                parsed = value if isinstance(value, datetime) else datetime.fromisoformat(rendered.replace("Z", "+00:00"))
            except (TypeError, ValueError):
                return "UNPARSEABLE_SOURCE_TIME"
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                return "TIMEZONE_NOT_PROVIDED_BY_SOURCE"
            return "EXPLICIT_TIMEZONE"

        def normalized_instant(value: Any) -> str | None:
            # Never treat an unqualified source timestamp as UTC. The original
            # value remains visible with an explicit timezone-quality state.
            if not value or time_quality(value) != "EXPLICIT_TIMEZONE":
                return None
            try:
                parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
                return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
            except (TypeError, ValueError, OverflowError):
                return None

        def scalar_context(value: Any, *aliases: str) -> str | None:
            candidate = raw_value(value, *aliases)
            if isinstance(candidate, Mapping):
                candidate = candidate.get("name") or candidate.get("provider_name") or candidate.get("source_system_id")
            if candidate is None or isinstance(candidate, (list, tuple, set, dict)):
                return None
            text = str(getattr(candidate, "value", candidate)).strip()
            return text[:160] if text else None

        source_event_time_keys = (
            "effective_at", "event_time", "occurred_at", "executed_at",
            "execution_time", "trade_time", "deal_time", "measurement_time",
            "source_metric_reported_at", "reported_at", "timestamp", "as_of",
        )
        observed_time_keys = ("observed_at", "snapshot_time", "source_native_observed_at")
        period_start_keys = (
            "source_metric_period_start", "coverage_period_start", "evidence_period_start",
            "iean_period_start", "effective_period_start", "period_start", "as_of_period",
        )
        period_end_keys = (
            "source_metric_period_end", "coverage_period_end", "evidence_period_end",
            "iean_period_end", "effective_period_end", "period_end",
        )
        timeline_candidates: list[dict[str, Any]] = []
        records_without_source_time = 0
        timestamp_without_timezone = 0
        date_only_temporal_values = 0
        explicit_timezone_timestamps = 0
        period_only_records = 0
        source_metric_event_count = 0
        for obj in objects:
            evidence_id_value = raw_value(obj, "canonical_evidence_id", "evidence_id", "id", "external_id")
            evidence_id = str(evidence_id_value).strip() if evidence_id_value is not None and str(evidence_id_value).strip() else None
            raw_type = raw_value(obj, "evidence_type", "source_record_type", "institutional_source_record_type", "type", "kind")
            canonical_type = canonical_evidence_type(raw_type) or "UNKNOWN"
            source_event_raw = None
            source_event_key = None
            for candidate_key in source_event_time_keys:
                candidate_value = raw_value(obj, candidate_key)
                if rendered_time(candidate_value):
                    source_event_raw = candidate_value
                    source_event_key = candidate_key
                    break
            source_observed_raw = None
            source_observed_key = None
            for candidate_key in observed_time_keys:
                candidate_value = raw_value(obj, candidate_key)
                if rendered_time(candidate_value):
                    source_observed_raw = candidate_value
                    source_observed_key = candidate_key
                    break
            period_start_raw = next((raw_value(obj, key) for key in period_start_keys if rendered_time(raw_value(obj, key))), None)
            period_end_raw = next((raw_value(obj, key) for key in period_end_keys if rendered_time(raw_value(obj, key))), None)
            source_time_quality = time_quality(source_event_raw)
            observed_time_quality = time_quality(source_observed_raw)
            if source_event_raw is not None and source_time_quality == "EXPLICIT_TIMEZONE":
                explicit_timezone_timestamps += 1
            elif source_event_raw is not None and source_time_quality == "TIMEZONE_NOT_PROVIDED_BY_SOURCE":
                timestamp_without_timezone += 1
            elif source_event_raw is not None and source_time_quality == "DATE_ONLY_NO_INSTANT":
                date_only_temporal_values += 1
            if source_observed_raw is not None:
                if observed_time_quality == "EXPLICIT_TIMEZONE":
                    explicit_timezone_timestamps += 1
                elif observed_time_quality == "TIMEZONE_NOT_PROVIDED_BY_SOURCE":
                    timestamp_without_timezone += 1
                elif observed_time_quality == "DATE_ONLY_NO_INSTANT":
                    date_only_temporal_values += 1
            if not source_event_raw and not source_observed_raw and not period_start_raw and not period_end_raw:
                records_without_source_time += 1
                continue
            time_basis = (
                "SOURCE_EVENT_TIME" if source_event_raw is not None else
                "SOURCE_OBSERVATION_TIME" if source_observed_raw is not None else
                "SOURCE_REPORTED_PERIOD"
            )
            source_metric_key = scalar_context(obj, "source_metric_key", "native_key", "metric_key", "metric_name") if canonical_type == "SOURCE_METRIC" else None
            metric_value = None
            metric_unit = None
            metric_dimension = None
            if canonical_type == "SOURCE_METRIC":
                metric_value_candidate = raw_value(obj, "source_metric_value", "source_reported_value", "metric_value", "value")
                if isinstance(metric_value_candidate, (str, int, float, bool)):
                    metric_value = str(metric_value_candidate)[:100]
                metric_unit = scalar_context(obj, "source_metric_unit", "source_reported_unit", "metric_unit", "unit")
                metric_dimension = scalar_context(obj, "source_metric_quantity_dimension", "quantity_dimension")
                source_metric_event_count += 1
            if not source_event_raw and not source_observed_raw and (period_start_raw or period_end_raw):
                period_only_records += 1
            source_system = scalar_context(obj, "institutional_source_system_id", "source_system_id", "source_system")
            source_connection = scalar_context(obj, "institutional_source_connection_id", "source_connection_id")
            source_schema = scalar_context(obj, "institutional_source_schema_version", "source_schema_version")
            source_name = source_metric_key or scalar_context(obj, "institutional_source_record_type", "source_record_type", "record_type") or canonical_type.replace("_", " ").title()
            registered_raw = raw_value(obj, "registered_at", "received_at", "ingested_at", "metadata.received_at")
            if registered_raw is None:
                registered_raw = raw_value(obj, "registered_at", "received_at", "ingested_at")
            event = {
                "event_id": f"CIL-EVIDENCE:{evidence_id}" if evidence_id else f"CIL-EVIDENCE-UNIDENTIFIED:{len(timeline_candidates) + 1}",
                "registry_object_id": evidence_id,
                "title": f"Source metric: {source_name}" if canonical_type == "SOURCE_METRIC" else f"{source_name} evidence",
                "category": "SOURCE_METRIC_REPORT" if canonical_type == "SOURCE_METRIC" else "SOURCE_EVIDENCE_OBSERVATION",
                "evidence_type": canonical_type,
                "source_system_id": source_system,
                "source_connection_id": source_connection,
                "source_schema_version": source_schema,
                "source_event_time": rendered_time(source_event_raw),
                "source_event_time_field": source_event_key,
                "source_event_time_utc": normalized_instant(source_event_raw),
                "source_event_timezone_state": source_time_quality if source_event_raw is not None else "NOT_SUPPLIED",
                "source_observed_at": rendered_time(source_observed_raw),
                "source_observed_at_field": source_observed_key,
                "source_observed_at_utc": normalized_instant(source_observed_raw),
                "source_observation_timezone_state": observed_time_quality if source_observed_raw is not None else "NOT_SUPPLIED",
                "evidence_period_start": rendered_time(period_start_raw),
                "evidence_period_start_timezone_state": time_quality(period_start_raw) if period_start_raw is not None else "NOT_SUPPLIED",
                "evidence_period_end": rendered_time(period_end_raw),
                "evidence_period_end_timezone_state": time_quality(period_end_raw) if period_end_raw is not None else "NOT_SUPPLIED",
                "ingested_at": rendered_time(registered_raw),
                "temporal_basis": time_basis,
                "temporal_confidence": "SOURCE_DECLARED" if source_event_raw is not None or source_observed_raw is not None else "PERIOD_DECLARED",
                "eligibility_state": "ELIGIBLE_IN_MATERIALIZED_SCOPE",
                "claim_type": str(getattr(scope, "claim_type", "") or "") or None,
                "source_metric_key": source_metric_key,
                "source_metric_value": metric_value,
                "source_metric_unit": metric_unit,
                "source_metric_dimension": metric_dimension,
                "claim_period_start": scope.period_start,
                "claim_period_end": scope.period_end,
                "display_timezone": scalar_context(registry_context, "workspace_timezone", "display_timezone"),
            }
            timeline_candidates.append(event)

        def timeline_sort_key(event: Mapping[str, Any]) -> tuple[int, str, str]:
            instant = event.get("source_event_time_utc") or event.get("source_observed_at_utc")
            if instant:
                return (0, str(instant), str(event.get("event_id") or ""))
            raw_time = event.get("source_event_time") or event.get("source_observed_at") or event.get("evidence_period_start") or ""
            return (1, str(raw_time), str(event.get("event_id") or ""))

        timeline_candidates.sort(key=timeline_sort_key)
        timeline_limit = 2000
        timeline_events = timeline_candidates[:timeline_limit]
        display_timezone = scalar_context(registry_context, "workspace_timezone", "display_timezone")
        if not display_timezone:
            metadata_context = registry_context.get("metadata") if isinstance(registry_context, Mapping) else None
            if isinstance(metadata_context, Mapping):
                display_timezone = scalar_context(metadata_context, "workspace_timezone", "display_timezone")
        timeline_summary = {
            "eligible_registry_objects": len(objects),
            "records_with_timeline_temporal_basis": len(timeline_candidates),
            "timeline_events_emitted": len(timeline_events),
            "timeline_events_omitted_by_projection_limit": max(0, len(timeline_candidates) - len(timeline_events)),
            "records_without_source_event_observation_or_period_time": records_without_source_time,
            "timestamp_values_without_explicit_timezone": timestamp_without_timezone,
            "date_only_temporal_values": date_only_temporal_values,
            "timestamp_values_with_explicit_timezone": explicit_timezone_timestamps,
            "period_only_records": period_only_records,
            "source_metric_timeline_records": source_metric_event_count,
            "timeline_limit": timeline_limit,
            "lifecycle_timestamps_used_as_event_time": False,
        }
        return ObservedEvidenceScope(
            period_start=period_start,
            period_end=period_end,
            entity_ids=collect("entity_id", "original_entity_id"),
            account_ids=collect(
                "broker_account_id", "account_id", "account_number",
                "account_name", "broker_account_name",
            ),
            member_ids=collect("member_id", "member_ids", "member_name", "member_names"),
            asset_classes=collect(
                "asset_class", "asset_classes", "asset_type",
                "instrument_type", "security_type", "product_type",
            ),
            symbols=collect("symbol", "asset", "instrument", "symbols"),
            strategies=collect("strategy", "strategy_tag", "strategy_name", "strategies"),
            currencies=collect("currency", "account_currency", "base_currency", "quote_currency", "currencies"),
            jurisdictions=collect(
                "jurisdiction", "jurisdictions", "country", "region",
                "country_code", "jurisdiction_code", "legal_jurisdiction",
                "regulatory_jurisdiction",
            ),
            source_ids=source_ids,
            registry_evidence_ids=registry_ids,
            provider_names=provider_names,
            provider_platforms=collect("provider_platform", "platform_name"),
            broker_servers=collect("broker_server", "server_name"),
            evidence_types=evidence_types,
            evidence_count=len(objects),
            source_count=len(source_ids),
            resolution_status="OBSERVED" if objects else "UNOBSERVED",
            scope_notes=(
                f"Observed from {len(objects)} unique Registry objects that passed claim eligibility. "
                "The observed period is derived from eligible evidence event/coverage timestamps clipped to the declared claim window; "
                "Registry-wide rollups and registration timestamps are excluded. "
                + ("Mixed timezone-qualified and unqualified timestamps are shown only as a calendar-date envelope; precise ordering is unresolved. " if period_timezone_state == "MIXED_EXPLICIT_AND_UNQUALIFIED_TIME" else "")
                + ("Date-only values and timestamp observations are shown only as a calendar-date envelope; precise ordering is unresolved. " if period_timezone_state in {"MIXED_DATE_ONLY_AND_EXPLICIT_TIME", "MIXED_DATE_ONLY_AND_UNQUALIFIED_TIME"} else "")
                + ("The source supplied calendar dates without a time of day; no midnight instant is inferred. " if period_timezone_state == "DATE_ONLY_NO_INSTANT" else "")
                + f"Declared claim period: {scope.period_start or 'open'} to {scope.period_end or 'open'}."
            ),
            generated_at=generated_at,
            period_timezone_state=period_timezone_state,
            timeline_events=tuple(timeline_events),
            timeline_summary=timeline_summary,
            display_timezone=display_timezone,
        )

    @classmethod
    def _build_analytics_state(
        cls,
        *,
        tps_result: Any | None,
        das_result: Any | None,
        registry_context: Any | None = None,
        eligibility: ClaimEvidenceEligibilityResult | None = None,
        claim_type: ClaimType | None = None,
        generated_at: str,
    ) -> AnalyticsState:
        """Adapt TPS/DAS outputs and inventory eligible IEC source metrics.

        Source metrics are preserved as source-reported candidates. This method
        does not compute or approve a source-native mapping and does not let an
        ineligible metric into the claim's disclosed value inventory.
        """
        metric_rows: list[Mapping[str, Any]] = []
        metric_contexts: dict[str, Mapping[str, Any]] = {}

        def add_metric(name: str, source: Any, field_name: str) -> None:
            value = cls._read_value(source, field_name, default=None)
            if value is not None:
                context = dict(metric_contexts.get(name, {}))
                context.setdefault("source", "TPS")
                context.setdefault("calculation_basis", field_name)
                metric_rows.append({
                    "name": name,
                    "value": value,
                    "source": context.get("source", "TPS"),
                    "unit": context.get("unit"),
                    "display_unit": context.get("display_unit"),
                    "evidence_basis": context.get("evidence_basis", ()),
                })

        if tps_result is not None:
            tps_metadata = cls._read_value(tps_result, "metadata", default=None)
            tps_output_metadata = cls._read_value(
                tps_metadata,
                "derived_output_metadata",
                default={},
            )
            if isinstance(tps_output_metadata, Mapping):
                metric_contexts.update(
                    {
                        str(key): {
                            **dict(value),
                            "source": "TPS",
                            "population": cls._read_value(
                                tps_metadata,
                                "evidence_object_count",
                                default=None,
                            ),
                        }
                        for key, value in tps_output_metadata.items()
                        if isinstance(value, Mapping)
                    }
                )
            claim_metrics = cls._read_value(tps_result, "claim_metrics", default=tps_result)
            profitability = cls._read_value(claim_metrics, "profitability")
            win_loss = cls._read_value(claim_metrics, "win_loss")
            risk = cls._read_value(claim_metrics, "risk")
            capital = cls._read_value(claim_metrics, "capital")
            execution = cls._read_value(claim_metrics, "execution")
            exposure = cls._read_value(claim_metrics, "exposure")
            for name, source, field_name in (
                ("net_profit", profitability, "net_profit"), ("gross_profit", profitability, "gross_profit"),
                ("gross_loss", profitability, "gross_loss"), ("profit_factor", profitability, "profit_factor"),
                ("expectancy", profitability, "expectancy"), ("trade_count", win_loss, "trade_count"),
                ("winning_trades", win_loss, "winning_trades"), ("losing_trades", win_loss, "losing_trades"),
                ("win_rate", win_loss, "win_rate"), ("loss_rate", win_loss, "loss_rate"),
                ("average_win", win_loss, "average_win"), ("average_loss", win_loss, "average_loss"),
                ("payoff_ratio", win_loss, "payoff_ratio"), ("max_drawdown", risk, "max_drawdown"),
                ("recovery_factor", risk, "recovery_factor"), ("volatility", risk, "volatility"),
                ("sharpe", risk, "sharpe"), ("sortino", risk, "sortino"),
                ("latest_balance", capital, "latest_balance"), ("latest_equity", capital, "latest_equity"),
                ("latest_buying_power", capital, "latest_buying_power"), ("latest_margin", capital, "latest_margin"),
                ("latest_cash_balance", capital, "latest_cash_balance"), ("capital_return", capital, "capital_return"),
                ("execution_count", execution, "execution_count"), ("deal_count", execution, "deal_count"),
                ("average_slippage", execution, "average_slippage"), ("total_commission", execution, "total_commission"),
                ("total_fees", execution, "total_fees"), ("open_position_count", exposure, "open_position_count"),
                ("latest_exposure", exposure, "latest_exposure"), ("gross_exposure", exposure, "gross_exposure"),
                ("net_exposure", exposure, "net_exposure"),
            ):
                add_metric(name, source, field_name)

        domain_outputs: dict[str, Any] = {}
        domain_output_states: dict[str, str] = {}
        domain_output_metadata: dict[str, Mapping[str, Any]] = {}
        domains_executed: tuple[str, ...] = ()
        analytics_version: str | None = None
        registry_snapshot_id: str | None = None
        analytical_coverage_ratio: float | None = None
        warnings: list[str] = []
        limitations: list[str] = []

        if das_result is not None:
            das_outputs = cls._read_value(das_result, "outputs", default={}) or {}
            if isinstance(das_outputs, Mapping):
                for key, output in das_outputs.items():
                    value = cls._read_value(output, "value", default=None)
                    state = cls._read_value(output, "state", default=None)
                    state_value = getattr(state, "value", state)
                    domain_outputs[str(key)] = value
                    domain_output_states[str(key)] = str(state_value or "UNKNOWN").upper()
                    output_metadata = cls._read_value(output, "metadata", default={})
                    normalized_output_metadata = {
                        **(dict(output_metadata) if isinstance(output_metadata, Mapping) else {}),
                        "source": "DAS",
                        "state": str(state_value or "UNKNOWN").upper(),
                        "methodology": cls._read_value(output, "methodology", default=None),
                        "required_inputs": tuple(cls._read_value(output, "required_inputs", default=()) or ()),
                        "source_evidence": tuple(cls._read_value(output, "source_evidence", default=()) or ()),
                        "limitations": tuple(cls._read_value(output, "limitations", default=()) or ()),
                    }
                    domain_output_metadata[str(key)] = normalized_output_metadata
                    metric_contexts[str(key)] = normalized_output_metadata
            meta = cls._read_value(das_result, "metadata", default=None)
            domains_executed = tuple(cls._read_value(meta, "domains_executed", default=()) or ())
            analytics_version = cls._read_value(meta, "calculation_version", "analytics_version", default=None)
            registry_snapshot_id = cls._read_value(meta, "registry_snapshot_id", "snapshot_id", default=None)
            analytical_coverage_ratio = cls._read_value(meta, "analytical_coverage_ratio", default=None)
            for item in cls._read_value(das_result, "warnings", default=()) or ():
                warnings.append(str(cls._read_value(item, "message", default=item)))
            for item in cls._read_value(das_result, "limitations", default=()) or ():
                limitations.append(str(cls._read_value(item, "message", default=item)))

        source_metric_inventory: Mapping[str, Any] = {}
        if eligibility is not None and claim_type is not None:
            source_metric_inventory = build_source_metric_inventory(
                eligibility,
                claim_type=claim_type,
            )

        counts = {
            "COMPUTED": sum(v == "COMPUTED" for v in domain_output_states.values()),
            "UNAVAILABLE": sum(v == "UNAVAILABLE" for v in domain_output_states.values()),
            "INSUFFICIENT": sum(v == "INSUFFICIENT" for v in domain_output_states.values()),
            "NOT_APPLICABLE": sum(v == "NOT_APPLICABLE" for v in domain_output_states.values()),
            "UNKNOWN": sum(v == "UNKNOWN" for v in domain_output_states.values()),
        }

        return AnalyticsState(
            available=bool(tps_result is not None or das_result is not None),
            equity_curve=cls._read_value(tps_result, "equity_curve", default=None),
            metrics=tuple(metric_rows),
            timeline=tuple(cls._read_value(tps_result, "timeline", default=()) or ()),
            trade_distribution=cls._read_value(tps_result, "trade_distribution", default=None),
            performance=tps_result,
            exposure=cls._read_value(tps_result, "exposure", default=None),
            pnl=cls._read_value(tps_result, "pnl", default=None),
            domain_outputs=domain_outputs,
            domain_output_states=domain_output_states,
            domain_output_metadata=domain_output_metadata,
            metric_contexts=metric_contexts,
            source_metric_inventory=source_metric_inventory,
            # Total declared DAS outputs, not only computed outputs. Keeping
            # the full denominator is required to distinguish COMPUTED from
            # INSUFFICIENT/UNAVAILABLE/NOT_APPLICABLE states.
            domain_output_count=len(domain_output_states),
            domain_computed_count=counts["COMPUTED"],
            domain_unavailable_count=counts["UNAVAILABLE"],
            domain_insufficient_count=counts["INSUFFICIENT"],
            domain_not_applicable_count=counts["NOT_APPLICABLE"],
            domain_unknown_count=counts["UNKNOWN"],
            analytical_coverage_ratio=analytical_coverage_ratio,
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


    def _evaluate_proof_alternative_evidence(
        self,
        *,
        claim_type: ClaimType,
        eligibility: Any,
        evidence_reasoning_context: Any | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Evaluate approved source-native alternatives against claim-scoped evidence.

        Only descriptors emitted by Source Native Contract V2 and retained by
        the eligibility pass are considered. A legacy semantic mismatch may be
        superseded by an exact approved alternative; scope, conflicts, source
        qualification, provenance, authority, freshness, independence and
        integrity controls remain fail-closed.
        """
        records = tuple(getattr(eligibility, "records", ()) or ())

        def _token_value(value: Any) -> str:
            return str(getattr(value, "value", value) or "").strip().upper().replace("-", "_")

        registry = self.proof_alternative_registry
        if registry is None:
            # Background materialization runs in a different worker/process from
            # the IEC request. Rebuild the approved registry from fingerprint-
            # verified contracts carried by trusted source-native descriptors.
            # Each acquired observation carries the full request's approved
            # proof registry, not just the selected alternative. That preserves
            # empty mandatory groups when another group returned evidence.
            from app.services.claim_operations_v2.proof_alternative_registry import (
                ProofAlternative,
                ProofAlternativeRegistry,
                ProofAlternativeRegistryError,
            )
            by_id: dict[str, ProofAlternative] = {}
            versions: set[str] = set()
            for record in records:
                record_metadata = getattr(record, "metadata", {}) or {}
                descriptor = (
                    record_metadata.get("source_native_descriptor")
                    if isinstance(record_metadata, Mapping) else None
                )
                if not isinstance(descriptor, Mapping):
                    continue
                selected_payload = descriptor.get("proof_alternative_contract")
                if selected_payload is None:
                    continue
                selected_alternative = ProofAlternative.from_payload(selected_payload)
                if (
                    selected_alternative.alternative_id != str(descriptor.get("proof_alternative_id") or "")
                    or selected_alternative.group_id != str(descriptor.get("proof_alternative_group_id") or "")
                    or selected_alternative.source_profile_id != descriptor.get("source_profile_id")
                    or selected_alternative.source_evidence_profile_version != descriptor.get("source_evidence_profile_version")
                    or selected_alternative.source_schema_version != descriptor.get("source_schema_version")
                    or selected_alternative.source_adapter_ref != descriptor.get("source_adapter_ref")
                    or selected_alternative.source_adapter_family != _token_value(descriptor.get("source_adapter_family"))
                ):
                    raise ProofAlternativeRegistryError(
                        "persisted proof contract does not match its trusted source-native descriptor"
                    )

                registry_payloads = descriptor.get("proof_alternative_registry_contracts")
                if registry_payloads is None:
                    # Backward compatibility for existing observations: only
                    # their selected alternative is known, so no absent group
                    # can be inferred from an incomplete historical descriptor.
                    expected_alternatives = (selected_alternative,)
                else:
                    if (
                        not isinstance(registry_payloads, (list, tuple))
                        or not registry_payloads
                        or len(registry_payloads) > 500
                    ):
                        raise ProofAlternativeRegistryError(
                            "persisted proof alternative registry contracts are malformed or exceed the active limit"
                        )
                    expected_alternatives = tuple(
                        ProofAlternative.from_payload(payload)
                        for payload in registry_payloads
                    )
                    if not any(
                        item.alternative_id == selected_alternative.alternative_id
                        and item.fingerprint == selected_alternative.fingerprint
                        for item in expected_alternatives
                    ):
                        raise ProofAlternativeRegistryError(
                            "selected proof contract is not present in its persisted approved registry"
                        )
                    if any(
                        item.registry_version != selected_alternative.registry_version
                        or item.claim_type != selected_alternative.claim_type
                        for item in expected_alternatives
                    ):
                        raise ProofAlternativeRegistryError(
                            "one acquired request cannot persist mixed proof registry versions or claim types"
                        )

                for alternative in expected_alternatives:
                    previous = by_id.get(alternative.alternative_id)
                    if previous is not None and previous.fingerprint != alternative.fingerprint:
                        raise ProofAlternativeRegistryError(
                            "conflicting persisted contracts share one proof alternative ID"
                        )
                    by_id[alternative.alternative_id] = alternative
                    versions.add(alternative.registry_version)
            if not by_id:
                return {}
            if len(versions) != 1:
                raise ProofAlternativeRegistryError(
                    "one claim snapshot cannot combine proof alternative registry versions"
                )
            registry_version = next(iter(versions))
            registry = ProofAlternativeRegistry(
                registry_version=registry_version,
                alternatives=tuple(by_id[key] for key in sorted(by_id)),
            )
        alternatives = tuple(getattr(registry, "alternatives", ()) or ())
        claim_token = str(getattr(claim_type, "value", claim_type) or "").strip().upper()
        alternatives = tuple(
            item for item in alternatives
            if str(getattr(item, "claim_type", "") or "").strip().upper() == claim_token
        )
        if not alternatives:
            return {}

        results: dict[str, dict[str, Any]] = {}

        def _token(value: Any) -> str:
            return str(getattr(value, "value", value) or "").strip().upper().replace("-", "_")

        def _single(values: Sequence[Any]) -> Any:
            normalized = {str(value).strip() for value in values if value is not None and str(value).strip()}
            return next(iter(normalized)) if len(normalized) == 1 else None

        def _is_sha256(value: Any) -> bool:
            token = str(value or "").strip()
            return len(token) == 64 and all(char in "0123456789abcdefABCDEF" for char in token)

        reasoning_independence = getattr(evidence_reasoning_context, "independence_context", None)
        independence_count = getattr(reasoning_independence, "independent_source_anchor_count", None)
        independence_status = _token(getattr(reasoning_independence, "status", None))
        independence_validated = (
            not isinstance(independence_count, bool)
            and isinstance(independence_count, int)
            and independence_count >= 1
            and independence_status in {"OBSERVED", "VALIDATED", "VERIFIED"}
        )
        reasoning_authority = getattr(evidence_reasoning_context, "authority_context", None)
        authority_bases = tuple(getattr(reasoning_authority, "authority_bases", ()) or ())
        declared_authority_ids = {
            str(item.get("basis_id") or item.get("authority_basis_id") or item.get("id") or "").strip()
            for item in authority_bases if isinstance(item, Mapping)
        }
        declared_authority_ids.discard("")

        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)

        def _freshness_valid(descriptors: Sequence[Mapping[str, Any]], policy_ref: str | None) -> bool:
            if not policy_ref:
                return True
            policy = str(policy_ref).strip()
            if policy.startswith("MAX_AGE_SECONDS:"):
                try:
                    maximum_age = int(policy.split(":", 1)[1])
                except (TypeError, ValueError):
                    return False
                if maximum_age < 0:
                    return False
                for item in descriptors:
                    raw = (
                        item.get("observed_at")
                        or item.get("reported_at")
                        or item.get("period_end")
                    )
                    if not raw:
                        return False
                    try:
                        observed = raw if isinstance(raw, datetime) else datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                        if observed.tzinfo is None or observed.utcoffset() is None:
                            return False
                        age = (now - observed.astimezone(timezone.utc)).total_seconds()
                    except (TypeError, ValueError, OverflowError):
                        return False
                    if age < 0 or age > maximum_age:
                        return False
                return bool(descriptors)
            return bool(descriptors) and all(item.get("proof_freshness_valid") is True for item in descriptors)

        for alternative in alternatives:
            group_id = str(alternative.group_id)
            alternative_id = str(alternative.alternative_id)
            group = results.setdefault(
                group_id,
                {
                    "group_id": group_id,
                    "target_requirement": str(alternative.target_requirement),
                    "claim_type": claim_token,
                    "registry_version": str(alternative.registry_version),
                    "required": not bool((alternative.metadata or {}).get("conditional_required", False)),
                    "conditional_required": bool((alternative.metadata or {}).get("conditional_required", False)),
                    "claim_family": (alternative.metadata or {}).get("claim_family"),
                    "pillar_refs": tuple((alternative.metadata or {}).get("pillar_refs", ()) or ()),
                    # Verify must bind this group to an exact active canonical
                    # lifecycle requirement; source mappings cannot set that policy.
                    "requirement_level": (alternative.metadata or {}).get("requirement_level"),
                    "requirement_role": (alternative.metadata or {}).get("requirement_role"),
                    "satisfied_alternative_ids": [],
                    "rejected_alternatives": {},
                    "eligible": False,
                },
            )

            selected: list[tuple[Any, Mapping[str, Any], Mapping[str, Any]]] = []
            hard_exclusions: list[str] = []
            for record in records:
                record_metadata = getattr(record, "metadata", {}) or {}
                descriptor = record_metadata.get("source_native_descriptor") if isinstance(record_metadata, Mapping) else None
                if not isinstance(descriptor, Mapping):
                    continue
                if (
                    str(descriptor.get("proof_alternative_id") or "") != alternative_id
                    or str(descriptor.get("proof_alternative_group_id") or "") != group_id
                ):
                    continue
                reasons = tuple(str(reason) for reason in (getattr(record, "excluded_reasons", ()) or ()))
                hard = tuple(
                    reason for reason in reasons
                    if reason != "CLAIM_TYPE_EVIDENCE_MAPPING_MISMATCH"
                )
                hard_exclusions.extend(hard)
                selected.append((record, record_metadata, descriptor))

            if not selected:
                group["rejected_alternatives"][alternative_id] = (
                    "APPROVED_ALTERNATIVE_EVIDENCE_NOT_OBSERVED",
                )
                continue
            if hard_exclusions:
                group["rejected_alternatives"][alternative_id] = tuple(
                    sorted(set(hard_exclusions))
                )
                continue

            descriptors = [descriptor for _, _, descriptor in selected]
            record_types = {
                _token(item.get("native_key"))
                for item in descriptors
                if _token(item.get("object_kind")) == "INSTITUTIONAL_SOURCE_RECORD"
                and item.get("native_key")
            }
            metric_keys = {
                str(item.get("native_key") or "").strip().lower()
                for item in descriptors
                if _token(item.get("object_kind")) == "SOURCE_METRIC"
                and item.get("native_key")
            }
            observed_fields = {
                str(field_name).strip().lower()
                for item in descriptors
                for field_name in (item.get("native_field_names", ()) or ())
                if str(field_name).strip()
            }
            required_fields = {str(value).strip().lower() for value in alternative.required_fields}
            accepted_metric_keys = {str(value).strip().lower() for value in alternative.accepted_metric_keys}
            raw_ratio = (
                len(required_fields.intersection(observed_fields)) / len(required_fields)
                if required_fields else 1.0
            )
            metric_ratio = (
                len(accepted_metric_keys.intersection(metric_keys)) / len(accepted_metric_keys)
                if accepted_metric_keys else 1.0
            )
            coverage_components = []
            if alternative.proof_kind in {"RAW_RECORD", "RAW_AND_SOURCE_METRIC"}:
                coverage_components.append(raw_ratio)
            if alternative.proof_kind in {"SOURCE_METRIC", "RAW_AND_SOURCE_METRIC"}:
                coverage_components.append(metric_ratio)
            coverage_ratio = min(coverage_components) if coverage_components else 0.0

            profile_id = _single([item.get("source_profile_id") for item in descriptors])
            profile_version = _single([item.get("source_evidence_profile_version") for item in descriptors])
            schema_version = _single([item.get("source_schema_version") for item in descriptors])
            adapter_ref = _single([item.get("source_adapter_ref") for item in descriptors])
            adapter_family = _single([item.get("source_adapter_family") for item in descriptors])
            source_ids = {
                str(item.get("source_system_id") or "").strip()
                for item in descriptors
                if str(item.get("source_system_id") or "").strip()
            }
            # Evidence Reasoning is the sole owner of source independence.
            # Source IDs or descriptor assertions cannot self-certify independence.
            effective_independent_count = (
                int(independence_count)
                if not isinstance(independence_count, bool) and isinstance(independence_count, int)
                else 0
            )
            independence_valid = independence_validated
            hashes = [item.get("source_payload_hash") for item in descriptors]
            integrity_valid = bool(hashes) and all(
                _is_sha256(value)
                and item.get("proof_integrity_valid") is True
                for item, value in zip(descriptors, hashes)
            )
            origins = [_token(getattr(record, "origin", None)) for record, _, _ in selected]
            source_engines = [str(getattr(record, "source_engine", "") or "").strip() for record, _, _ in selected]
            provenance_valid = bool(selected) and all(
                origin == "ACQUISITION" for origin in origins
            ) and all(source_engines) and all((profile_id, profile_version, schema_version, adapter_ref, adapter_family))

            scope_valid = all(metadata.get("proof_scope_valid") is True for _, metadata, _ in selected)
            time_coverage_valid = all(metadata.get("proof_time_coverage_valid") is True for _, metadata, _ in selected)
            freshness_valid = _freshness_valid(descriptors, alternative.freshness_policy_ref)
            authority_policy_ids = {
                value.strip()
                for value in str(alternative.authority_policy_ref or "").split(",")
                if value.strip()
            }
            authority_valid = (
                not authority_policy_ids
                or bool(declared_authority_ids.intersection(authority_policy_ids))
            )
            if not authority_policy_ids:
                authority_valid = bool(authority_bases) or all(
                    item.get("proof_authority_valid") is True for item in descriptors
                )

            if profile_version is not None:
                try:
                    profile_version = int(profile_version)
                except (TypeError, ValueError):
                    profile_version = None
            decision = registry.evaluate(
                claim_type=claim_token,
                target_requirement=alternative.target_requirement,
                proof_alternative_group_id=group_id,
                observed_record_types=record_types,
                observed_fields=observed_fields,
                observed_metric_keys=metric_keys,
                independent_source_count=effective_independent_count,
                coverage_ratio=coverage_ratio,
                independence_valid=independence_valid,
                scope_valid=scope_valid,
                time_coverage_valid=time_coverage_valid,
                freshness_valid=freshness_valid,
                provenance_valid=provenance_valid,
                authority_valid=authority_valid,
                integrity_valid=integrity_valid,
                observed_source_profile_id=profile_id,
                observed_source_evidence_profile_version=profile_version,
                observed_source_schema_version=schema_version,
                observed_source_adapter_ref=adapter_ref,
                observed_source_adapter_family=adapter_family,
            )
            if alternative_id in decision.satisfied_alternative_ids:
                group["satisfied_alternative_ids"].append(alternative_id)
            else:
                reasons = decision.rejected_alternatives.get(
                    alternative_id, ("ALTERNATIVE_NOT_SATISFIED",)
                )
                group["rejected_alternatives"][alternative_id] = tuple(reasons)

        for result in results.values():
            result["satisfied_alternative_ids"] = tuple(sorted(set(result["satisfied_alternative_ids"])))
            result["rejected_alternatives"] = {
                key: tuple(value) for key, value in sorted(result["rejected_alternatives"].items())
            }
            result["eligible"] = bool(result["satisfied_alternative_ids"])
        return results

    def _resolve_evidence_eligibility_for_claim(
        self,
        *,
        claim: Any,
        claim_type: ClaimType,
        scope: ClaimScope,
        registry_context: Any,
        progress_callback: Callable[[Mapping[str, Any]], None] | None = None,
        requirement_profile: Any | None = None,
        release_unmapped_evidence: bool = False,
        retain_detail_payloads: bool = True,
    ) -> Any:
        """Resolve evidence eligibility using the saved, canonical temporal contract.

        Temporal scope is deliberately loaded from the claim's persisted
        authoring contract. Collapsed period_start/period_end values cannot
        distinguish a one-day PERIOD from an AS_OF assessment, so the
        materializer must not infer the mode from ClaimScope alone.
        """
        resolver = self.eligibility_resolver
        resolve_fn = resolver.resolve
        kwargs: dict[str, Any] = {
            "claim_type": claim_type,
            "scope": scope,
            "registry_context": registry_context,
        }

        try:
            parameters = inspect.signature(resolve_fn).parameters
            supports_kwargs = any(
                parameter.kind is inspect.Parameter.VAR_KEYWORD
                for parameter in parameters.values()
            )
            supports_profile = "requirement_profile" in parameters or supports_kwargs
            supports_temporal_scope = "temporal_scope" in parameters or supports_kwargs
            supports_progress_callback = "progress_callback" in parameters or supports_kwargs
            supports_release_unmapped = "release_unmapped_evidence" in parameters or supports_kwargs
            supports_retain_details = "retain_detail_payloads" in parameters or supports_kwargs
            supports_retain_records = "retain_record_details" in parameters or supports_kwargs
        except (TypeError, ValueError):
            supports_profile = False
            supports_temporal_scope = False
            supports_progress_callback = False
            supports_release_unmapped = False
            supports_retain_details = False
            supports_retain_records = False

        if supports_profile:
            # Reuse the exact contract that was used for Registry retrieval.
            # This prevents the query and eligibility stages from drifting.
            if requirement_profile is None:
                specification = getattr(claim, "specification", None)
                requirement_profile = getattr(
                    specification,
                    "evidence_requirements",
                    None,
                )
                if requirement_profile is None:
                    requirement_profile = ClaimContextBuilder.from_existing_claim(
                        claim
                    ).evidence_requirements
            kwargs["requirement_profile"] = requirement_profile

        temporal_scope: Mapping[str, Any] | None = None
        temporal_scope_source = "LEGACY_INTERVAL_FALLBACK"
        authoring_contract_status = "NOT_SUPPORTED"
        identity = getattr(getattr(claim, "specification", None), "identity", None)
        authoring_loader = getattr(
            getattr(self, "claim_service", None),
            "get_claim_authoring_contract",
            None,
        )
        if callable(authoring_loader) and identity is not None:
            try:
                contract = authoring_loader(
                    workspace_id=getattr(identity, "workspace_id", None),
                    claim_id=getattr(identity, "claim_id", None),
                    version_number=getattr(identity, "version_number", None),
                )
                if isinstance(contract, Mapping):
                    authoring_contract_status = "AVAILABLE"
                    candidate = contract.get("temporal_scope")
                    if isinstance(candidate, Mapping):
                        temporal_scope = dict(candidate)
                        temporal_scope_source = "PERSISTED_AUTHORING_CONTRACT"
                    else:
                        temporal_scope_source = "AUTHORING_CONTRACT_WITHOUT_TEMPORAL_SCOPE"
                else:
                    authoring_contract_status = "NOT_FOUND"
                    temporal_scope_source = "AUTHORING_CONTRACT_NOT_FOUND"
            except Exception as exc:
                authoring_contract_status = "READ_FAILED"
                temporal_scope_source = "AUTHORING_CONTRACT_READ_FAILED"
                print(
                    "[UCS DEBUG][MATERIALIZE][TEMPORAL_SCOPE_WARNING]",
                    {
                        "claim_id": getattr(identity, "claim_id", None),
                        "version_number": getattr(identity, "version_number", None),
                        "error_type": type(exc).__name__,
                        "fallback": "STRICT_LEGACY_INTERVAL",
                    },
                    flush=True,
                )

        if supports_temporal_scope:
            kwargs["temporal_scope"] = temporal_scope
        if supports_progress_callback and progress_callback is not None:
            kwargs["progress_callback"] = progress_callback
        if supports_release_unmapped and release_unmapped_evidence:
            kwargs["release_unmapped_evidence"] = True
        if supports_retain_details and not retain_detail_payloads:
            kwargs["retain_detail_payloads"] = False
        if supports_retain_records and not retain_detail_payloads:
            kwargs["retain_record_details"] = False

        print(
            "[UCS DEBUG][MATERIALIZE][TEMPORAL_SCOPE]",
            {
                "workspace_id": getattr(identity, "workspace_id", None),
                "claim_id": getattr(identity, "claim_id", None),
                "version_number": getattr(identity, "version_number", None),
                "claim_type": getattr(claim_type, "value", claim_type),
                "mode": (temporal_scope or {}).get("mode"),
                # AS_OF and LOOKBACK use their authored as-of anchor. PERIOD
                # uses the claim's explicit interval; a stale as_of_date field
                # in the authoring payload must not be mistaken for its window.
                "as_of_date": (
                    (temporal_scope or {}).get("as_of_date")
                    if str((temporal_scope or {}).get("mode") or "").strip().upper() in {"AS_OF", "LOOKBACK"}
                    else None
                ),
                "authored_as_of_date_ignored_for_mode": (
                    (temporal_scope or {}).get("as_of_date")
                    if str((temporal_scope or {}).get("mode") or "").strip().upper() not in {"AS_OF", "LOOKBACK"}
                    else None
                ),
                "period_start": getattr(scope, "period_start", None),
                "period_end": getattr(scope, "period_end", None),
                "lookback_value": (temporal_scope or {}).get("lookback_value"),
                "lookback_unit": (temporal_scope or {}).get("lookback_unit"),
                "source": temporal_scope_source,
                "authoring_contract_status": authoring_contract_status,
                "resolver_supports_temporal_scope": supports_temporal_scope,
            },
            flush=True,
        )
        return resolve_fn(**kwargs)

    @staticmethod
    def _claim_evidence_universe_types() -> tuple[str, ...]:
        """Return the canonical evidence vocabulary declared by all claim types."""
        values: set[str] = set()
        for requirements in CLAIM_EVIDENCE_MATRIX.values():
            for requirement in requirements:
                evidence_type = getattr(requirement, "evidence_type", None)
                if evidence_type:
                    raw = getattr(evidence_type, "value", evidence_type)
                    values.add(str(raw).strip().upper())
        return tuple(sorted(values))


    @staticmethod
    def _enrich_registry_context_with_canonical_account_identity(
        *,
        registry_context: Any,
        workspace_id: int,
        topology_service: Any | None = None,
        topology_db: Any | None = None,
        in_place: bool = False,
    ) -> Any:
        """Resolve provider source identity through active Workspace Account bindings.

        A provider-native account reference is not a canonical workspace
        identity. Only a unique active PROVIDER_SOURCE_CONTEXT or
        PROVIDER_CONNECTION binding in this workspace can attach
        workspace_account_id. Ambiguous, inactive, unavailable and conflicting
        mappings are removed before eligibility, preserving fail-closed scope.
        """
        if not isinstance(registry_context, Mapping):
            return registry_context

        # This Registry envelope is owned by the current materialization. The
        # background path can safely enrich it in place, avoiding an original
        # payload graph and a nearly identical cloned graph coexisting in RAM.
        in_place_enabled = bool(in_place and isinstance(registry_context, dict))
        result = registry_context if in_place_enabled else dict(registry_context)
        existing_registry_metadata = result.get("metadata")
        registry_metadata = (
            existing_registry_metadata
            if in_place_enabled and isinstance(existing_registry_metadata, dict)
            else dict(existing_registry_metadata or {})
        )
        # Flat and grouped Registry views share dictionary objects. Cache the
        # enriched result by input identity so each row is evaluated exactly once.
        enriched_items: dict[int, Any] = {}
        source_binding_to_accounts: dict[tuple[str, str], set[str]] = {}
        topology_error: str | None = None

        try:
            if topology_service is None:
                from app.services.institutional_source_topology.service import (
                    institutional_account_topology_service,
                )
                topology_service = institutional_account_topology_service

            repository = topology_service.repository

            # Claim Operations already has a verified, workspace-scoped
            # SQLAlchemy Session. Reuse it for topology reads so PostgreSQL RLS
            # sees the same authenticated workspace context as materialization.
            # Opening a fresh SessionLocal here can yield an empty topology view
            # when no verified workspace scope was propagated to that session.
            if topology_db is not None:
                accounts = repository.list_workspace_accounts(
                    int(workspace_id),
                    db=topology_db,
                )
                bindings = repository.list_bindings(
                    int(workspace_id),
                    db=topology_db,
                )
            else:
                accounts = repository.list_workspace_accounts(int(workspace_id))
                bindings = repository.list_bindings(int(workspace_id))
            accounts_by_id = {
                str(getattr(account, "workspace_account_id", "") or "").strip(): account
                for account in accounts
                if int(getattr(account, "workspace_id", workspace_id)) == int(workspace_id)
                and str(getattr(account, "workspace_account_id", "") or "").strip()
            }
            canonical_account_ids = set(accounts_by_id)

            for binding in bindings:
                if int(getattr(binding, "workspace_id", workspace_id)) != int(workspace_id):
                    continue
                state = getattr(binding, "state", None)
                state = str(getattr(state, "value", state) or "").strip().upper()
                source_type = getattr(binding, "source_type", None)
                source_type = str(getattr(source_type, "value", source_type) or "").strip().upper()
                if state != "ACTIVE" or source_type not in {
                    "PROVIDER_SOURCE_CONTEXT", "PROVIDER_CONNECTION"
                }:
                    continue
                account_id = str(getattr(binding, "workspace_account_id", "") or "").strip()
                if account_id not in canonical_account_ids:
                    continue
                if source_type == "PROVIDER_SOURCE_CONTEXT":
                    source_binding_id = str(
                        getattr(binding, "psc_id", None)
                        or getattr(binding, "source_id", None)
                        or ""
                    ).strip()
                else:
                    source_binding_id = str(
                        getattr(binding, "provider_connection_id", None)
                        or getattr(binding, "source_id", None)
                        or ""
                    ).strip()
                if source_binding_id:
                    source_binding_to_accounts.setdefault(
                        (source_type, source_binding_id), set()
                    ).add(account_id)
        except Exception as exc:
            # Unavailable topology must never preserve an untrusted canonical ID.
            topology_error = type(exc).__name__
            source_binding_to_accounts = {}

        counts = {"resolved": 0, "ambiguous": 0, "unresolved": 0, "identity_conflict": 0}

        def mapping(value: Any) -> Mapping[str, Any] | None:
            return value if isinstance(value, Mapping) else None

        def source_binding_ids(item: Mapping[str, Any]) -> dict[str, str]:
            """Read recorded PSC/connection identity from bounded Registry envelopes."""
            outer_metadata = mapping(item.get("metadata"))
            canonical = mapping(item.get("canonical_payload"))
            canonical_metadata = mapping(canonical.get("metadata")) if canonical else None
            raw_canonical = (
                mapping(outer_metadata.get("__ttl_canonical_payload"))
                if outer_metadata else None
            )
            raw_canonical_metadata = (
                mapping(raw_canonical.get("metadata")) if raw_canonical else None
            )
            provenance = mapping(item.get("provenance_payload"))
            holders = (
                item, outer_metadata, canonical, canonical_metadata,
                raw_canonical, raw_canonical_metadata, provenance,
            )
            result: dict[str, str] = {}
            aliases = {
                "PROVIDER_SOURCE_CONTEXT": (
                    "provider_source_context_id", "psc_id", "source_context_id"
                ),
                "PROVIDER_CONNECTION": (
                    "provider_connection_id", "source_connection_id", "connection_id"
                ),
            }
            for holder in holders:
                if not isinstance(holder, Mapping):
                    continue
                nested = [holder, mapping(holder.get("custom_fields"))]
                for container in nested:
                    if not isinstance(container, Mapping):
                        continue
                    for source_type, names in aliases.items():
                        if source_type in result:
                            continue
                        value = next(
                            (container.get(name) for name in names
                             if container.get(name) is not None and str(container.get(name)).strip()),
                            None,
                        )
                        if value is not None:
                            result[source_type] = str(value).strip()
            return result

        def enrich_item(item: Any) -> Any:
            if not isinstance(item, Mapping):
                return item

            item_identity = id(item)
            if item_identity in enriched_items:
                return enriched_items[item_identity]

            clone = item if in_place_enabled and isinstance(item, dict) else dict(item)
            existing_metadata = mapping(clone.get("metadata"))
            metadata = (
                existing_metadata
                if in_place_enabled and isinstance(existing_metadata, dict)
                else dict(existing_metadata or {})
            )
            canonical = mapping(clone.get("canonical_payload"))
            canonical_payload = (
                canonical
                if in_place_enabled and isinstance(canonical, dict)
                else dict(canonical) if canonical else None
            )
            existing_canonical_metadata = (
                mapping(canonical_payload.get("metadata"))
                if canonical_payload is not None else None
            )
            canonical_metadata = (
                existing_canonical_metadata
                if in_place_enabled and isinstance(existing_canonical_metadata, dict)
                else dict(existing_canonical_metadata or {})
                if canonical_payload is not None else None
            )

            source_ids = source_binding_ids(clone)
            binding_candidates = [
                set(source_binding_to_accounts.get((source_type, source_id), set()))
                for source_type, source_id in source_ids.items()
            ]
            if binding_candidates:
                candidates = set.intersection(*binding_candidates)
            else:
                candidates = set()

            # A provider connection or PSC can expose several accounts. Narrow its active bindings
            # with native account reference, provider and declared environment.
            # The native ID itself is never promoted into canonical identity.
            provider = mapping(clone.get("provider")) or {}
            canonical_provider = mapping(canonical.get("provider")) if canonical else {}
            canonical_custom_fields = mapping(canonical.get("custom_fields")) if canonical else {}
            native_account_id = (
                clone.get("broker_account_id")
                or provider.get("broker_account_id")
                or metadata.get("provider_account_id")
                or metadata.get("broker_account_id")
                or metadata.get("account_id")
                or ((canonical_provider or {}).get("broker_account_id"))
                or ((canonical_custom_fields or {}).get("provider_account_id"))
                or ((canonical_custom_fields or {}).get("broker_account_id"))
                or ((canonical_custom_fields or {}).get("account_id"))
            )
            if native_account_id is None and canonical_metadata is not None:
                native_account_id = (
                    canonical_metadata.get("provider_account_id")
                    or canonical_metadata.get("broker_account_id")
                    or canonical_metadata.get("account_id")
                )

            provider_name = (
                provider.get("provider_name")
                or clone.get("provider_name")
                or metadata.get("provider_name")
                or (canonical_custom_fields or {}).get("provider_name")
            )
            environment = (
                clone.get("environment")
                or metadata.get("environment")
                or metadata.get("account_environment")
                or provider.get("account_state")
                or (canonical_metadata or {}).get("environment")
                or (canonical_custom_fields or {}).get("environment")
            )

            # Validate every explicit identity dimension even when a source
            # binding currently has one candidate. A single conflicting match
            # is unresolved, not proof that the evidence belongs to that account.
            if native_account_id is not None:
                candidates = {
                    account_id for account_id in candidates
                    if str(getattr(accounts_by_id[account_id], "provider_account_id", "")).strip()
                    == str(native_account_id).strip()
                }
            if provider_name and candidates:
                try:
                    from app.services.institutional_source_topology.models import normalize_provider_id
                    normalized_provider = normalize_provider_id(provider_name)
                except Exception:
                    normalized_provider = None
                if normalized_provider:
                    candidates = {
                        account_id for account_id in candidates
                        if str(getattr(accounts_by_id[account_id], "provider_id", "")).strip().lower()
                        == normalized_provider
                    }
            if environment and candidates:
                try:
                    from app.services.institutional_source_topology.models import normalize_environment
                    normalized_environment = normalize_environment(environment)
                except Exception:
                    normalized_environment = None
                if normalized_environment and normalized_environment != "unknown":
                    candidates = {
                        account_id for account_id in candidates
                        if str(getattr(accounts_by_id[account_id], "environment", "")).strip().lower()
                        == normalized_environment
                    }

            supplied_id = (
                clone.get("workspace_account_id")
                or metadata.get("workspace_account_id")
                or (canonical_metadata or {}).get("workspace_account_id")
            )
            resolved_id: str | None = None

            if topology_error:
                status = "TOPOLOGY_BINDING_LOOKUP_UNAVAILABLE"
                counts["unresolved"] += 1
            elif not source_ids:
                status = "PROVIDER_SOURCE_BINDING_ID_NOT_SUPPLIED"
                counts["unresolved"] += 1
            elif len(candidates) > 1:
                status = "AMBIGUOUS_ACTIVE_SOURCE_BINDING"
                counts["ambiguous"] += 1
            elif not candidates:
                status = (
                    "NO_ACTIVE_BINDING_MATCH_FOR_PROVIDER_ACCOUNT_ID"
                    if native_account_id is not None and any(
                        source_binding_to_accounts.get((source_type, source_id))
                        for source_type, source_id in source_ids.items()
                    )
                    else "NO_ACTIVE_SOURCE_BINDING"
                )
                counts["unresolved"] += 1
            else:
                resolved_id = next(iter(candidates))
                if supplied_id is not None and str(supplied_id).strip() != resolved_id:
                    resolved_id = None
                    status = "EXISTING_CANONICAL_ID_CONFLICTS_WITH_ACTIVE_BINDING"
                    counts["identity_conflict"] += 1
                else:
                    status = "RESOLVED_FROM_ACTIVE_PROVIDER_ACCOUNT_SOURCE_BINDING"
                    counts["resolved"] += 1

            # Remove any pre-existing, unverified value first. Only the binding
            # resolver above is allowed to put a canonical ID back on the row.
            clone.pop("workspace_account_id", None)
            metadata.pop("workspace_account_id", None)
            if canonical_metadata is not None:
                canonical_metadata.pop("workspace_account_id", None)

            if resolved_id:
                clone["workspace_account_id"] = resolved_id
                metadata["workspace_account_id"] = resolved_id
                if canonical_metadata is not None:
                    canonical_metadata["workspace_account_id"] = resolved_id

            metadata["canonical_account_identity_resolution"] = status
            clone["metadata"] = metadata
            if canonical_payload is not None and canonical_metadata is not None:
                canonical_payload["metadata"] = canonical_metadata
                clone["canonical_payload"] = canonical_payload
            enriched_items[item_identity] = clone
            return clone

        def enrich_collection(collection: Any) -> Any:
            if isinstance(collection, list):
                if in_place_enabled:
                    for index, item in enumerate(collection):
                        collection[index] = enrich_item(item)
                    return collection
                return [enrich_item(item) for item in collection]
            if isinstance(collection, tuple):
                enriched = tuple(enrich_item(item) for item in collection)
                if all(left is right for left, right in zip(enriched, collection)):
                    return collection
                return enriched
            return enrich_item(collection)

        evidence = result.get("evidence")
        if isinstance(evidence, Mapping):
            if in_place_enabled and isinstance(evidence, dict):
                for collection_key, collection in tuple(evidence.items()):
                    evidence[collection_key] = enrich_collection(collection)
                result["evidence"] = evidence
            else:
                result["evidence"] = {
                    collection_key: enrich_collection(collection)
                    for collection_key, collection in evidence.items()
                }

        records = result.get("records")
        if isinstance(records, (list, tuple)):
            result["records"] = enrich_collection(records)

        total = sum(counts.values())
        registry_metadata["canonical_account_identity_enrichment"] = {
            "status": (
                "UNAVAILABLE" if topology_error
                else "RESOLVED" if counts["resolved"] and not any(
                    counts[key] for key in ("ambiguous", "unresolved", "identity_conflict")
                )
                else "PARTIAL" if counts["resolved"]
                else "UNRESOLVED" if total
                else "NO_CANDIDATE_EVIDENCE"
            ),
            "binding_authority": "ACTIVE_PROVIDER_CONNECTION_OR_SOURCE_CONTEXT_BINDING",
            "counts": counts,
            "topology_error_type": topology_error,
        }
        result["metadata"] = registry_metadata
        print(
            "[UCS DEBUG][MATERIALIZE][CANONICAL_ACCOUNT_ENRICHMENT]",
            {
                "workspace_id": int(workspace_id),
                "used_claim_session": topology_db is not None,
                "status": registry_metadata["canonical_account_identity_enrichment"]["status"],
                "counts": counts,
                "topology_error_type": topology_error,
            },
            flush=True,
        )
        return result

    @staticmethod
    def _requirement_profile_for_claim(claim: Any) -> Any | None:
        """Return the saved claim-specific requirement profile when available."""
        specification = getattr(claim, "specification", None)
        requirement_profile = getattr(specification, "evidence_requirements", None)
        if requirement_profile is None:
            requirement_profile = ClaimContextBuilder.from_existing_claim(
                claim
            ).evidence_requirements
        return requirement_profile

    def _registry_requirements_for_claim(
        self,
        *,
        claim_type: ClaimType,
        scope: ClaimScope,
        requirement_profile: Any | None,
    ) -> tuple[tuple[Any, ...], str]:
        """Resolve the effective requirements used by claim-scoped eligibility."""
        resolve_requirements = getattr(
            self.eligibility_resolver,
            "_requirements_for_claim_scope",
            None,
        )
        if callable(resolve_requirements):
            requirements, _mapping_rules, profile_id = resolve_requirements(
                claim_type=claim_type,
                scope=scope,
                requirement_profile=requirement_profile,
            )
            return tuple(requirements), str(profile_id or "UNSPECIFIED")

        # Compatibility for lightweight test/custom resolver adapters. Prefer
        # the saved requirement profile and use the static matrix only when no
        # persisted contract is available.
        raw_requirements = (
            requirement_profile.get("requirements", ())
            if isinstance(requirement_profile, Mapping)
            else getattr(requirement_profile, "requirements", ())
        )
        if isinstance(raw_requirements, (tuple, list)) and raw_requirements:
            return tuple(raw_requirements), "SAVED_CLAIM_REQUIREMENT_PROFILE_COMPATIBILITY"
        return tuple(CLAIM_EVIDENCE_MATRIX.get(claim_type, ())), "CANONICAL_MATRIX_FALLBACK"

    @staticmethod
    def _registry_account_source_filters(
        *,
        workspace_id: int,
        scope: ClaimScope,
        topology_db: Any | None = None,
        topology_service: Any | None = None,
    ) -> dict[str, Any] | None:
        """Resolve an explicit canonical ACCOUNT boundary to active Registry source bindings.

        The Registry query is narrowed only when the claim has a canonical
        INCLUDE boundary. Native account IDs alone are not sufficient to infer
        a canonical Workspace Account. Missing or inactive topology bindings
        produce an explicit empty filter (fail closed), never a workspace scan.
        """
        boundaries = tuple(getattr(scope, "boundaries", ()) or ())
        account_boundaries = [
            boundary for boundary in boundaries
            if str(getattr(
                getattr(boundary, "boundary_type", None),
                "value",
                getattr(boundary, "boundary_type", ""),
            ) or "").strip().upper() == "ACCOUNT"
        ]
        if not account_boundaries:
            return None

        # Exclusion-only scopes retain their established downstream exclusion
        # semantics. Positive canonical boundaries are safe to use as a
        # pre-query allow-list.
        include_boundaries = [
            boundary for boundary in account_boundaries
            if str(getattr(
                getattr(boundary, "mode", None),
                "value",
                getattr(boundary, "mode", ""),
            ) or "").strip().upper() == "INCLUDE"
        ]
        if not include_boundaries:
            return None

        exclude_boundaries = [
            boundary for boundary in account_boundaries
            if str(getattr(
                getattr(boundary, "mode", None),
                "value",
                getattr(boundary, "mode", ""),
            ) or "").strip().upper() == "EXCLUDE"
        ]
        if exclude_boundaries:
            empty_filter = {
                "enabled": True,
                "status": "UNRESOLVED",
                "reason": "CONFLICTING_ACCOUNT_INCLUDE_AND_EXCLUDE_BOUNDARIES",
                "workspace_account_ids": (),
                "broker_account_ids": (),
                "provider_source_context_ids": (),
                "provider_connection_ids": (),
                "account_source_filters": (),
            }
            return empty_filter

        canonical_ids = tuple(dict.fromkeys(
            str(value).strip()
            for boundary in include_boundaries
            for value in (getattr(boundary, "values", ()) or ())
            if str(value).strip()
        ))
        empty_filter = {
            "enabled": True,
            "status": "UNRESOLVED",
            "reason": None,
            "workspace_account_ids": canonical_ids,
            "broker_account_ids": (),
            "provider_source_context_ids": (),
            "provider_connection_ids": (),
        }
        if not canonical_ids:
            empty_filter["reason"] = "ACCOUNT_BOUNDARY_HAS_NO_CANONICAL_IDS"
            return empty_filter

        try:
            if topology_service is None:
                from app.services.institutional_source_topology.service import (
                    institutional_account_topology_service,
                )
                topology_service = institutional_account_topology_service
            repository = topology_service.repository
            if topology_db is not None:
                accounts = repository.list_workspace_accounts(
                    int(workspace_id),
                    workspace_account_ids=list(canonical_ids),
                    db=topology_db,
                )
                bindings = repository.list_bindings(
                    int(workspace_id),
                    workspace_account_ids=list(canonical_ids),
                    db=topology_db,
                )
            else:
                accounts = repository.list_workspace_accounts(
                    int(workspace_id),
                    workspace_account_ids=list(canonical_ids),
                )
                bindings = repository.list_bindings(
                    int(workspace_id),
                    workspace_account_ids=list(canonical_ids),
                )
        except Exception as exc:
            empty_filter["reason"] = f"TOPOLOGY_LOOKUP_FAILED:{type(exc).__name__}"
            return empty_filter

        accounts_by_id = {
            str(getattr(account, "workspace_account_id", "") or "").strip(): account
            for account in accounts
            if int(getattr(account, "workspace_id", workspace_id)) == int(workspace_id)
            and str(getattr(account, "workspace_account_id", "") or "").strip()
        }
        missing_accounts = sorted(set(canonical_ids) - set(accounts_by_id))
        if missing_accounts:
            empty_filter["reason"] = "CANONICAL_WORKSPACE_ACCOUNT_NOT_FOUND"
            empty_filter["missing_workspace_account_ids"] = tuple(missing_accounts)
            return empty_filter

        # Where the canonical scope also declares native IDs, require them to
        # agree with the selected canonical accounts. Never broaden to a
        # different native ID to compensate for a topology mismatch.
        declared_native_ids = {
            str(value).strip()
            for value in (getattr(scope, "account_ids", ()) or ())
            if str(value).strip()
        }
        native_ids = {
            str(getattr(accounts_by_id[account_id], "provider_account_id", "") or "").strip()
            for account_id in canonical_ids
        }
        native_ids.discard("")
        if not native_ids or (declared_native_ids and not native_ids.issubset(declared_native_ids)):
            empty_filter["reason"] = "NATIVE_ACCOUNT_SCOPE_CONFLICT_OR_UNRESOLVED"
            return empty_filter

        active_bindings_by_account: dict[str, list[Any]] = {
            account_id: [] for account_id in canonical_ids
        }
        for binding in bindings:
            if int(getattr(binding, "workspace_id", workspace_id)) != int(workspace_id):
                continue
            account_id = str(getattr(binding, "workspace_account_id", "") or "").strip()
            if account_id not in active_bindings_by_account:
                continue
            state = str(getattr(
                getattr(binding, "state", None),
                "value",
                getattr(binding, "state", ""),
            ) or "").strip().upper()
            source_type = str(getattr(
                getattr(binding, "source_type", None),
                "value",
                getattr(binding, "source_type", ""),
            ) or "").strip().upper()
            if state != "ACTIVE" or source_type not in {
                "PROVIDER_SOURCE_CONTEXT", "PROVIDER_CONNECTION"
            }:
                continue
            active_bindings_by_account[account_id].append(binding)

        accounts_without_bindings = sorted(
            account_id for account_id, rows in active_bindings_by_account.items() if not rows
        )
        if accounts_without_bindings:
            empty_filter["reason"] = "NO_ACTIVE_PROVIDER_SOURCE_BINDING"
            empty_filter["missing_workspace_account_ids"] = tuple(accounts_without_bindings)
            return empty_filter

        account_source_filters: list[dict[str, Any]] = []
        all_psc_ids: set[str] = set()
        all_connection_ids: set[str] = set()
        for account_id, rows in active_bindings_by_account.items():
            native_id = str(
                getattr(accounts_by_id[account_id], "provider_account_id", "") or ""
            ).strip()
            psc_ids: set[str] = set()
            connection_ids: set[str] = set()
            for binding in rows:
                source_type = str(getattr(
                    getattr(binding, "source_type", None),
                    "value",
                    getattr(binding, "source_type", ""),
                ) or "").strip().upper()
                if source_type == "PROVIDER_SOURCE_CONTEXT":
                    source_id = str(
                        getattr(binding, "psc_id", None)
                        or getattr(binding, "source_id", None)
                        or ""
                    ).strip()
                    if source_id:
                        psc_ids.add(source_id)
                        all_psc_ids.add(source_id)
                elif source_type == "PROVIDER_CONNECTION":
                    source_id = str(
                        getattr(binding, "provider_connection_id", None)
                        or getattr(binding, "source_id", None)
                        or ""
                    ).strip()
                    if source_id:
                        connection_ids.add(source_id)
                        all_connection_ids.add(source_id)

            if not native_id or (not psc_ids and not connection_ids):
                empty_filter["reason"] = "ACTIVE_BINDING_HAS_NO_NATIVE_ACCOUNT_OR_REGISTRY_SOURCE_ID"
                empty_filter["missing_workspace_account_ids"] = (account_id,)
                return empty_filter

            account_source_filters.append({
                "workspace_account_id": account_id,
                "broker_account_id": native_id,
                "provider_source_context_ids": tuple(sorted(psc_ids)),
                "provider_connection_ids": tuple(sorted(connection_ids)),
            })

        if not account_source_filters:
            empty_filter["reason"] = "NO_RESOLVED_ACCOUNT_SOURCE_FILTERS"
            return empty_filter

        return {
            "enabled": True,
            "status": "RESOLVED",
            "reason": None,
            "workspace_account_ids": canonical_ids,
            "broker_account_ids": tuple(sorted(native_ids)),
            "provider_source_context_ids": tuple(sorted(all_psc_ids)),
            "provider_connection_ids": tuple(sorted(all_connection_ids)),
            "account_source_filters": tuple(account_source_filters),
        }

    @staticmethod
    def _registry_query_evidence_types(
        claim_type: ClaimType,
        requirements: Sequence[Any] | None = None,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Build an evidence-type filter from the effective claim contract.

        This filter selects source/Registry classes only. Record volume is not
        capped here; the persistence adapter streams the matching set through
        bounded keyset pages.
        """
        effective_requirements = (
            tuple(requirements)
            if requirements is not None
            else tuple(CLAIM_EVIDENCE_MATRIX.get(claim_type, ()))
        )
        semantic_types: set[str] = set()
        for requirement in effective_requirements:
            evidence_type = (
                requirement.get("evidence_type")
                if isinstance(requirement, Mapping)
                else getattr(requirement, "evidence_type", None)
            )
            origin = (
                requirement.get("origin")
                if isinstance(requirement, Mapping)
                else getattr(requirement, "origin", None)
            )
            evidence_type = str(
                getattr(evidence_type, "value", evidence_type) or ""
            ).strip().upper()
            origin = str(getattr(origin, "value", origin) or "").strip().upper()
            if evidence_type and origin in {"ACQUISITION", "REGISTRY_DERIVED"}:
                semantic_types.add(evidence_type)

        raw_types = {
            raw_type
            for semantic_type in semantic_types
            for raw_type in (
                raw_evidence_types_for_semantic_type(semantic_type)
                or (semantic_type,)
            )
        }
        return tuple(sorted(semantic_types)), tuple(sorted(raw_types))

    @staticmethod
    def _load_registry_context(
        *,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        claim_type: ClaimType,
        scope: ClaimScope,
        registry_requirements: Sequence[Any] | None = None,
        preserve_order: bool = True,
        account_scope_filter: Mapping[str, Any] | None = None,
    ) -> Any:
        """Load exactly the Registry context for one claim/version boundary."""
        loader = get_v2_claim_registry_context
        parameters = inspect.signature(loader).parameters
        semantic_required_types, required_types = (
            ClaimMaterializationService._registry_query_evidence_types(
                claim_type,
                registry_requirements,
            )
        )

        # Trust Intelligence is a cross-pillar synthesis claim. Its canonical
        # requirements are lower-pillar claim states, not provider/Registry
        # evidence classes. Start from an explicit bounded empty Registry
        # envelope and let the Claim Operations projection layer add the exact
        # lower-pillar claim/version inputs.
        if claim_type is ClaimType.TRUST_INTELLIGENCE:
            # Trust Intelligence is cross-pillar only and intentionally has no
            # direct provider/Registry evidence query. Its source snapshot and
            # integrity disclosure are built later from the actual canonical
            # lower-pillar claim/version projections, never from an empty scan.
            return {
                "evidence": {},
                "records": (),
                "source_snapshot_id": None,
                "metadata": {
                    "registry_query_boundary": "CROSS_PILLAR_ONLY",
                    "claim_id": claim_id,
                    "claim_type": claim_type.value,
                },
                "reconciliation_context": {},
            }

        # Due Diligence has one Registry-derived semantic requirement
        # (EVIDENCE_RECORD), while the durable Registry stores the underlying
        # provider evidence using its concrete semantic classes (TRADE, ORDER,
        # ACCOUNT, etc.). Projecting a real Registry record into EVIDENCE_RECORD
        # is therefore only possible when the DD Registry query includes the
        # concrete evidence universe of its dependent pillars. This is still a
        # claim-scoped DD query boundary; it does not hydrate unrelated claim
        # state or materialize another claim.
        if claim_type is ClaimType.DUE_DILIGENCE:
            dependency_claim_types = (
                ClaimType.IDENTITY,
                ClaimType.FINANCIAL,
                ClaimType.TRADING,
                ClaimType.RISK,
                ClaimType.GOVERNANCE,
            )
            dependency_semantic_types = {
                str(
                    getattr(
                        getattr(req, "evidence_type", None),
                        "value",
                        getattr(req, "evidence_type", ""),
                    )
                ).strip().upper()
                for dependency_type in dependency_claim_types
                for req in CLAIM_EVIDENCE_MATRIX.get(dependency_type, ())
                if getattr(req, "evidence_type", None)
                and getattr(req, "origin", None) in {
                    EvidenceOrigin.ACQUISITION,
                    EvidenceOrigin.REGISTRY_DERIVED,
                }
                and str(
                    getattr(
                        getattr(req, "evidence_type", None),
                        "value",
                        getattr(req, "evidence_type", ""),
                    )
                ).strip()
            }
            dependency_registry_types = {
                raw_type
                for semantic_type in dependency_semantic_types
                for raw_type in (
                    raw_evidence_types_for_semantic_type(semantic_type)
                    or (semantic_type,)
                )
            }
            required_types = tuple(
                sorted(set(required_types) | dependency_registry_types)
            )

        # Transparency and Integrity are both backed by the concrete durable
        # Registry universe because their semantic evidence classes are projections
        # of actual registered records. The query remains bounded to the canonical
        # acquisition vocabulary; eligibility applies the claim scope afterwards.
        if claim_type in (ClaimType.TRANSPARENCY, ClaimType.INTEGRITY):
            concrete_registry_types = {
                str(evidence_type).strip().upper()
                for evidence_types in ENGINE_EVIDENCE_TYPES.values()
                for evidence_type in evidence_types
                if str(evidence_type).strip()
            }
            required_types = tuple(
                sorted(set(required_types) | concrete_registry_types)
            )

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
        if "preserve_order" in parameters:
            kwargs["preserve_order"] = preserve_order

        if account_scope_filter is not None:
            if "account_scope_filter" not in parameters and not any(
                parameter.kind is inspect.Parameter.VAR_KEYWORD
                for parameter in parameters.values()
            ):
                raise RuntimeError(
                    "Evidence Registry context loader does not support canonical account-scope filtering."
                )
            kwargs["account_scope_filter"] = dict(account_scope_filter)

        context = loader(workspace_id, **kwargs)

        # Build a bounded semantic projection of the actual durable Registry
        # records for the V2 transparency integrity observation. The projection
        # is claim/version-scoped, excludes canonical payload bodies, and does not
        # alter the evidence classes used by non-Transparency/non-Integrity claims.
        if isinstance(context, Mapping) and claim_type is not ClaimType.TRUST_INTELLIGENCE:
            evidence = dict(context.get("evidence") or {})
            records = tuple(context.get("records") or ())
            due_diligence_projection: dict[str, Any] | None = None

            # The raw claim-scoped Registry rows are available only at this
            # boundary. The common Registry loader removes ``records`` below to
            # prevent large payloads entering UCS snapshots. Project the DD
            # EVIDENCE_RECORD class here, before that deliberate removal.
            if claim_type is ClaimType.DUE_DILIGENCE:
                _dd_evidence_records, due_diligence_projection = (
                    ClaimMaterializationService._project_due_diligence_evidence_records(
                        evidence=evidence,
                        registry_records=records,
                        workspace_id=workspace_id,
                        claim_id=claim_id,
                        version_number=version_number,
                    )
                )
                # Make the loader-to-augmenter handoff explicit. The projector
                # also normalizes/mutates the local evidence mapping, but the
                # returned bounded projection is the authoritative handoff value.
                evidence["evidence_record"] = tuple(_dd_evidence_records)
                due_diligence_projection = {
                    **dict(due_diligence_projection),
                    "projection_source": "CLAIM_SCOPED_REGISTRY_FETCH",
                    "registry_fetch_returned_record_count": len(records),
                }

            evidence_records: list[dict[str, Any]] = []
            provenance_records: list[dict[str, Any]] = []
            hash_records: list[dict[str, Any]] = []

            for record in records:
                if not isinstance(record, Mapping):
                    continue
                canonical_id = record.get("canonical_evidence_id") or record.get("evidence_id")
                if not canonical_id:
                    continue

                registry_type = str(record.get("evidence_type") or "").strip().upper()
                provenance_payload = record.get("provenance_payload") or record.get("provenance")
                if not isinstance(provenance_payload, Mapping):
                    provenance_payload = None

                metadata_payload = record.get("metadata")
                if not isinstance(metadata_payload, Mapping):
                    metadata_payload = {}

                evidence_hash = record.get("evidence_hash")
                if evidence_hash is None and isinstance(record.get("canonical_payload"), Mapping):
                    canonical_identity = record["canonical_payload"].get("identity")
                    if isinstance(canonical_identity, Mapping):
                        evidence_hash = canonical_identity.get("evidence_hash")

                # Small semantic projection: preserve actual registry identity and
                # integrity/provenance facts without copying the large canonical
                # payload into every downstream evidence object.
                base_projection = {
                    "evidence_id": f"evidence-record:{canonical_id}",
                    "canonical_evidence_id": str(canonical_id),
                    "evidence_type": "evidence_record",
                    "origin": "REGISTRY_DERIVED",
                    "source_engine": "EVIDENCE_REGISTRY_V2",
                    "source_system": "EVIDENCE_REGISTRY_V2",
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": getattr(scope, "version_number", None),
                    "registry_evidence_id": str(canonical_id),
                    "registry_evidence_type": registry_type,
                    "provider": record.get("provider"),
                    "metadata": metadata_payload,
                    "scope": record.get("scope"),
                    "registered_at": record.get("registered_at"),
                    "timestamp": (
                        record.get("timestamp")
                        or record.get("observed_at")
                        or record.get("registered_at")
                    ),
                    "evidence_hash": evidence_hash,
                    "synchronization_batch": record.get("synchronization_batch"),
                    "synchronization_session": record.get("synchronization_session"),
                }
                evidence_records.append(base_projection)

                if provenance_payload:
                    provenance_records.append({
                        **base_projection,
                        "evidence_id": f"provenance:{canonical_id}",
                        "evidence_type": "provenance",
                        "provenance": dict(provenance_payload),
                    })

                if evidence_hash not in (None, ""):
                    hash_records.append({
                        **base_projection,
                        "evidence_id": f"hash:{canonical_id}",
                        "evidence_type": "hash",
                        "hash": str(evidence_hash),
                    })

            if evidence_records and claim_type in (ClaimType.TRANSPARENCY, ClaimType.INTEGRITY):
                evidence["evidence_record"] = tuple(evidence_records)

            # Integrity needs explicit semantic provenance and hash objects. These
            # are Registry-derived projections of facts already present on the
            # durable record; no new observation is created.
            if claim_type is ClaimType.INTEGRITY:
                evidence.pop("evidence_record", None)
                evidence["evidence_record"] = tuple(evidence_records)
                evidence["provenance"] = tuple(provenance_records)
                evidence["hash"] = tuple(hash_records)

            # ``registry_snapshot`` represents the actual Registry context envelope
            # returned for this claim. It is metadata about the evidence boundary.
            source_id = context.get("source_snapshot_id")
            if claim_type is ClaimType.TRANSPARENCY and source_id:
                evidence["registry_snapshot"] = ({
                    "evidence_id": f"registry-snapshot:{source_id}",
                    "canonical_evidence_id": str(source_id),
                    "evidence_type": "registry_snapshot",
                    "origin": "REGISTRY_DERIVED",
                    "source_engine": "EVIDENCE_REGISTRY_V2",
                    "source_system": "EVIDENCE_REGISTRY_V2",
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "snapshot_id": str(source_id),
                    "scope": context.get("metadata", {}).get("declared_scope"),
                    "registry_snapshot": {
                        "evidence_profile": context.get("evidence_profile"),
                        "observed_scope": context.get("observed_scope"),
                        "provenance": context.get("provenance"),
                    },
                },)

            metadata = dict(context.get("metadata") or {})
            metadata["registry_projection_claim_type"] = claim_type.value
            metadata["registry_projection_record_count"] = len(evidence_records)
            metadata["claim_registry_record_count"] = len(records)
            if due_diligence_projection is not None:
                metadata["due_diligence_evidence_record_projection"] = {
                    **dict(due_diligence_projection),
                    "evidence_record_count": len(
                        evidence.get("evidence_record", ()) or ()
                    ),
                }
                print(
                    "[UCS DEBUG][MATERIALIZE][DD_EVIDENCE_RECORD_LOADER_PROJECTION]",
                    {
                        **{
                            key: metadata["due_diligence_evidence_record_projection"].get(key)
                            for key in (
                                "projection_source",
                                "registry_fetch_returned_record_count",
                                "registry_records_received",
                                "registry_records_projected",
                                "merged_evidence_record_count",
                                "duplicate_registry_id_count",
                                "skipped_missing_registry_id_count",
                                "skipped_workspace_mismatch_count",
                                "evidence_record_count",
                            )
                        },
                        "evidence_record_bucket_count": len(
                            evidence.get("evidence_record", ()) or ()
                        ),
                    },
                    flush=True,
                )

            # This observation is used only as a transparency disclosure artifact
            # for every Registry-backed claim type. It is kept separate from the
            # Integrity component context so expanding transparency coverage does
            # not silently change Integrity component scoring for other domains.
            transparency_integrity_scan = ClaimIntegrityMonitorV2().scan(
                workspace_id=workspace_id,
                claim_id=claim_id,
                version_number=version_number,
                claim_type=claim_type.value,
                registry_snapshot_id=str(source_id) if source_id else None,
                scope=scope,
                evidence_records=evidence_records,
                provenance_records=provenance_records,
                hash_records=hash_records,
            )
            context = dict(context)
            context["transparency_integrity_scan"] = transparency_integrity_scan
            metadata["transparency_integrity_scan_available"] = True
            metadata["transparency_integrity_scan_id"] = transparency_integrity_scan["scan_id"]
            metadata["transparency_integrity_scan_status"] = transparency_integrity_scan["status"]

            if claim_type is ClaimType.TRANSPARENCY:
                metadata["transparency_requirement_types"] = (
                    "evidence_record",
                    "registry_snapshot",
                )
                metadata["transparency_registry_projection"] = True
                metadata["transparency_registry_record_count"] = len(records)
                metadata["transparency_registry_snapshot_id"] = source_id

            elif claim_type is ClaimType.INTEGRITY:
                metadata["integrity_requirement_types"] = (
                    "evidence_record",
                    "provenance",
                    "hash",
                    "integrity_scan",
                    "evidence_graph",
                )
                metadata["integrity_registry_projection"] = True
                metadata["integrity_registry_record_count"] = len(records)
                metadata["integrity_provenance_record_count"] = len(provenance_records)
                metadata["integrity_hash_record_count"] = len(hash_records)

                # Integrity Scan remains an eligible subsystem-derived evidence
                # object only for the Integrity claim type. The same scan is
                # surfaced separately as a disclosure artifact for all types.
                evidence["integrity_scan"] = (transparency_integrity_scan,)
                metadata["integrity_scan_available"] = True
                metadata["integrity_scan_id"] = transparency_integrity_scan["scan_id"]
                metadata["integrity_scan_status"] = transparency_integrity_scan["status"]
                metadata["integrity_scan_alert_count"] = int(
                    transparency_integrity_scan.get("alert_counts", {}).get("total", 0) or 0
                )
                metadata["integrity_scan_owner"] = ClaimIntegrityMonitorV2.SOURCE_ENGINE
                metadata["integrity_scan_version"] = ClaimIntegrityMonitorV2.VERSION

                # Evidence Graph remains a separate supporting requirement and
                # is intentionally not synthesized from the Integrity Monitor.
                metadata["evidence_graph_available"] = False

            # Never carry the full hydrated Registry record list into the
            # persistent UCS snapshot. The semantic projections above retain the
            # canonical identifiers and facts needed by eligibility/analytics,
            # while the raw records may contain very large canonical payloads.
            context.pop("records", None)
            context["evidence"] = evidence
            context["metadata"] = metadata

        return context


    @staticmethod
    def _build_canonical_governance_metadata(
        *,
        claim: Any,
        supplied: Mapping[str, Any] | None,
        generated_at: str,
    ) -> dict[str, Any]:
        """Build canonical downstream context without inventing external state.

        Plane A owns the claim definition.  It can therefore provide deterministic
        context for governance, consumer/dependency relationships and public-trust
        policy.  It cannot manufacture external relationship records, audit
        history, public verification artifacts, or Trust Intelligence outputs.
        Those must arrive through their owning subsystem as explicit payloads.
        """
        metadata = dict(supplied or {})

        specification = getattr(claim, "specification", None)
        identity = getattr(specification, "identity", None)
        lifecycle_obj = getattr(claim, "lifecycle", None)
        lifecycle = getattr(lifecycle_obj, "lifecycle", None)
        lifecycle_value = getattr(lifecycle, "value", lifecycle)
        visibility = getattr(lifecycle_obj, "visibility", None)
        visibility_value = getattr(visibility, "value", visibility)
        lineage_obj = getattr(claim, "lineage", None)
        consumers = getattr(specification, "consumers", None)
        requirements_profile = getattr(specification, "evidence_requirements", None)
        requirements = tuple(getattr(requirements_profile, "requirements", ()) or ())
        output_profile = getattr(specification, "output_profile", None)
        primary_outputs = tuple(getattr(output_profile, "primary_outputs", ()) or ())

        # --------------------------------------------------------------
        # Governance: claim-owned canonical context.
        # --------------------------------------------------------------
        governance_existing = metadata.get("governance")
        governance = dict(governance_existing) if isinstance(governance_existing, Mapping) else {}

        governance.setdefault("lifecycle", lifecycle_value)
        if identity is not None:
            governance.setdefault("version", getattr(identity, "version_number", None))

        if lineage_obj is not None and "lineage" not in governance:
            governance["lineage"] = ({
                "root_claim_id": getattr(lineage_obj, "root_claim_id", None),
                "parent_claim_id": getattr(lineage_obj, "parent_claim_id", None),
                "version_number": getattr(lineage_obj, "version_number", None),
                "previous_claim_hash": getattr(lineage_obj, "previous_claim_hash", None),
                "claim_hash": getattr(lineage_obj, "claim_hash", None),
            },)

        if "publication" not in governance:
            publication = {
                "visibility": visibility_value,
                "verified_at": getattr(claim, "verified_at", None),
                "published_at": getattr(claim, "published_at", None),
                "locked_at": getattr(claim, "locked_at", None),
                "verified_by": getattr(claim, "verified_by", None),
                "published_by": getattr(claim, "published_by", None),
                "locked_by": getattr(claim, "locked_by", None),
            }
            if any(value is not None for value in publication.values()):
                governance["publication"] = publication

        metadata["governance"] = governance
        metadata["governance_projection"] = {
            **dict(metadata.get("governance_projection") or {}),
            "source": "CANONICAL_CLAIM_DEFINITION",
            "generated_at": generated_at,
        }

        # --------------------------------------------------------------
        # Relationships: canonical claim-contract context only.
        # --------------------------------------------------------------
        if not isinstance(metadata.get("relationships"), Mapping):
            depends_on = []
            for req in requirements:
                evidence_type = getattr(req, "evidence_type", None)
                if evidence_type is None:
                    continue
                level = getattr(getattr(req, "level", None), "value", getattr(req, "level", None))
                role = getattr(getattr(req, "role", None), "value", getattr(req, "role", None))
                depends_on.append({
                    "type": str(getattr(evidence_type, "value", evidence_type)),
                    "required": str(level or "").upper() == "REQUIRED",
                    "role": str(role or ""),
                    "source": "CANONICAL_CLAIM_DEFINITION",
                })

            metadata["relationships"] = {
                "supports": tuple({
                    "output": str(getattr(value, "value", value)),
                    "source": "CANONICAL_CLAIM_DEFINITION",
                } for value in primary_outputs),
                "consumed_by": tuple(str(value) for value in (getattr(consumers, "intended_consumers", ()) or ())),
                "depends_on": tuple(depends_on),
                "related_claims": (),
                "capital_assessment": None,
                "context_source": "CANONICAL_CLAIM_DEFINITION",
            }

        metadata["relationships_projection"] = {
            **dict(metadata.get("relationships_projection") or {}),
            "source": (
                "EXPLICIT_DOWNSTREAM_SOURCE"
                if isinstance(supplied, Mapping) and isinstance(supplied.get("relationships"), Mapping)
                else "CANONICAL_CLAIM_DEFINITION"
            ),
            "generated_at": generated_at,
        }

        # --------------------------------------------------------------
        # Public Trust: policy context only until Public Verification exists.
        # --------------------------------------------------------------
        if not isinstance(metadata.get("public_trust"), Mapping):
            metadata["public_trust"] = {
                "visibility": visibility_value,
                "lifecycle": lifecycle_value,
                "disclosure_class": getattr(consumers, "disclosure_class", None),
                "reliance_class": getattr(consumers, "reliance_class", None),
                "portability": getattr(consumers, "portability", None),
                "context_source": "CANONICAL_CLAIM_DEFINITION",
            }

        metadata["public_trust_projection"] = {
            **dict(metadata.get("public_trust_projection") or {}),
            "source": (
                "EXPLICIT_PUBLIC_TRUST_SOURCE"
                if isinstance(supplied, Mapping) and isinstance(supplied.get("public_trust"), Mapping)
                else "CANONICAL_CLAIM_DEFINITION"
            ),
            "generated_at": generated_at,
        }

        # Governance history is deliberately NOT synthesized from lifecycle fields.
        # An audit/history producer must supply the actual records.
        if isinstance(metadata.get("governance_history"), Mapping):
            metadata["governance_history_projection"] = {
                **dict(metadata.get("governance_history_projection") or {}),
                "source": "EXPLICIT_GOVERNANCE_HISTORY_SOURCE",
                "generated_at": generated_at,
            }
        else:
            metadata["governance_history_projection"] = {
                "source": "NOT_SUPPLIED",
                "generated_at": generated_at,
            }

        # Trust Intelligence is deliberately pass-through only.
        if isinstance(metadata.get("trust_intelligence"), Mapping):
            metadata["trust_intelligence_projection"] = {
                "source": "EXPLICIT_TRUST_INTELLIGENCE_SOURCE",
                "generated_at": generated_at,
            }

        return metadata


    @staticmethod
    def _build_tvs_governance_context(
        *,
        claim: Any,
        governance_metadata: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Build the current claim-owned governance context consumed by TVS.

        The governance producer contributes approvals, challenges and other
        independently sourced governance facts. The persisted claim definition
        remains authoritative for the *current* lifecycle state and timestamps.
        A producer's cached lifecycle fields must never overwrite the state that
        was just persisted by the lifecycle transition.
        """
        specification = getattr(claim, "specification", None)
        identity = getattr(specification, "identity", None)
        lifecycle_obj = getattr(claim, "lifecycle", None)
        lifecycle = getattr(lifecycle_obj, "lifecycle", None)
        visibility = getattr(lifecycle_obj, "visibility", None)
        lineage = getattr(claim, "lineage", None)

        lifecycle_value = getattr(lifecycle, "value", lifecycle)
        visibility_value = getattr(visibility, "value", visibility)

        canonical_governance = governance_metadata.get("governance")
        canonical_governance = (
            dict(canonical_governance)
            if isinstance(canonical_governance, Mapping)
            else {}
        )

        claim_owned_context: dict[str, Any] = {
            "lifecycle": lifecycle_value,
            "visibility": visibility_value,
            "version": (
                getattr(identity, "version_number", None)
                if identity is not None
                else None
            ),
            "version_number": (
                getattr(identity, "version_number", None)
                if identity is not None
                else None
            ),
            "root_claim_id": (
                getattr(identity, "root_claim_id", None)
                if identity is not None
                else getattr(lineage, "root_claim_id", None)
            ),
            "parent_claim_id": (
                getattr(identity, "parent_claim_id", None)
                if identity is not None
                else getattr(lineage, "parent_claim_id", None)
            ),
            "version_relationship": getattr(
                getattr(identity, "version_relationship", None),
                "value",
                getattr(identity, "version_relationship", None),
            ),
            "created_at": getattr(claim, "created_at", None),
            "updated_at": getattr(claim, "updated_at", None),
            "verified_at": getattr(claim, "verified_at", None),
            "published_at": getattr(claim, "published_at", None),
            "locked_at": getattr(claim, "locked_at", None),
            "created_by": getattr(claim, "created_by", None),
            "verified_by": getattr(claim, "verified_by", None),
            "published_by": getattr(claim, "published_by", None),
            "locked_by": getattr(claim, "locked_by", None),
            "source": "CANONICAL_CLAIM_DEFINITION",
            # A missing current lineage is authoritative too; do not retain a
            # stale producer-supplied lineage object in that case.
            "lineage": (
                {
                    "root_claim_id": getattr(lineage, "root_claim_id", None),
                    "parent_claim_id": getattr(lineage, "parent_claim_id", None),
                    "version_number": getattr(lineage, "version_number", None),
                    "previous_claim_hash": getattr(lineage, "previous_claim_hash", None),
                    "claim_hash": getattr(lineage, "claim_hash", None),
                }
                if lineage is not None
                else None
            ),
        }

        # Producer governance is additive. Merge it first, then re-apply the
        # claim-owned current-state fields so cached governance payloads cannot
        # regress lifecycle-sensitive TVS inputs to DRAFT/VERIFIED/PUBLISHED.
        context: dict[str, Any] = dict(canonical_governance)
        supplied_tvs_context = governance_metadata.get("governance_tvs_context")
        if isinstance(supplied_tvs_context, Mapping):
            producer_governance = supplied_tvs_context.get("governance_context")
            if isinstance(producer_governance, Mapping):
                context.update(dict(producer_governance))

        context.update(claim_owned_context)

        # Preserve explicitly supplied governance-history records as-is. They
        # are owned by the governance producer and are never synthesized from
        # current lifecycle fields.
        supplied_history = governance_metadata.get("governance_history")
        if isinstance(supplied_history, Mapping):
            context["governance_history"] = dict(supplied_history)

        return {
            key: value
            for key, value in context.items()
            if value is not None
        }


    def _run_tvs(
        self,
        *,
        claim: Any,
        workspace: Any,
        claim_id: int,
        workspace_id: int,
        registry_context: Mapping[str, Any],
        tps_result: Any,
        das_result: Any | None,
        normalized_calculation_context: Any,
        evidence_reasoning_context: Any,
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
            normalized_calculation_context=normalized_calculation_context,
            tps_performance=tps_result,
            das_result=das_result,
            evidence_reasoning_context=evidence_reasoning_context,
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
                "governance_context_source": "CANONICAL_CLAIM_DEFINITION",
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

    @classmethod
    def _project_due_diligence_evidence_records(
        cls,
        *,
        evidence: dict[str, Any],
        registry_records: Any,
        workspace_id: int,
        claim_id: int,
        version_number: int,
    ) -> tuple[tuple[Any, ...], dict[str, Any]]:
        """Project claim-scoped durable Registry rows into the DD EVIDENCE_RECORD class.

        An empty typed collection is not proof that the Registry query returned no
        records. Always merge any explicit semantic EVIDENCE_RECORD rows with
        one-for-one projections of the durable claim-scoped rows. Deduplicate by
        canonical Registry identity.

        Registry registration time is retained as ``registered_at`` and is never
        promoted to the source/event ``timestamp`` used for PERIOD eligibility.
        """
        existing_records: list[Any] = []
        for key in tuple(evidence):
            if str(getattr(key, "value", key)).strip().upper() != "EVIDENCE_RECORD":
                continue
            values = evidence.get(key)
            if isinstance(values, (list, tuple)):
                existing_records.extend(values)

        raw_records = (
            tuple(registry_records)
            if isinstance(registry_records, (list, tuple))
            else ()
        )
        derived_records: list[dict[str, Any]] = []
        skipped_missing_id = 0
        skipped_workspace_mismatch = 0
        registry_type_counts: dict[str, int] = {}
        timestamp_basis_counts: dict[str, int] = {
            "SOURCE_EVENT_OR_OBSERVATION": 0,
            "NO_SOURCE_EVENT_TIMESTAMP": 0,
        }

        # These are source/event/measurement timestamps accepted by the shared
        # eligibility resolver. Registry lifecycle timestamps (registered_at,
        # created_at, synchronized_at, etc.) are intentionally excluded.
        event_timestamp_fields = (
            "effective_at", "event_time", "timestamp", "occurred_at",
            "recorded_at", "trade_time", "execution_time", "executed_at",
            "deal_time", "opened_at", "closed_at", "measurement_time",
            "source_metric_reported_at", "reported_at", "observed_at",
            "snapshot_time", "as_of_period", "as_of",
            "event_timestamp", "source_event_timestamp", "source_timestamp",
            "source_event_time", "measurement_timestamp", "event_at",
            "reported_date", "observed_date", "as_of_date", "business_date",
            # A document's own issue/statement date is a source-authored temporal
            # basis for the document itself. Registry registration/ingestion time
            # remains deliberately excluded.
            "document_date", "statement_date", "issued_at",
            "effective_date", "eventTime", "eventTimestamp",
            "sourceEventTimestamp", "sourceTimestamp", "sourceEventTime",
            "measurementTimestamp", "eventAt", "reportedAt", "observedAt",
            "asOfDate", "businessDate", "documentDate", "statementDate",
            "issuedAt", "effectiveDate", "occurredAt", "recordedAt", "snapshotTime",
        )

        # Promote only named, bounded canonical scope/provenance fields. The
        # full metadata and canonical/provenance payload bodies remain owned by
        # Evidence Registry and are not duplicated in the UCS snapshot.
        promoted_fields = (
            "source_adapter_family",
            "dispatch_family",
            "acquisition_type",
            "institutional_source_environment",
            "institutional_source_environment_label",
            "institutional_source_environment_classification_version",
            "institutional_source_connection_id",
            "source_connection_id",
            "system_connection_id",
            "institutional_profile_id",
            "source_node_id",
            "institutional_source_system_id",
            "institutional_source_record_id",
            "institutional_source_record_type",
            "institutional_source_schema_version",
            "psc_id",
            "source_schema_version",
            "source_metric_key",
            "source_metric_id",
            "source_metric_period_start",
            "source_metric_period_end",
            "source_metric_reported_at",
            "entity_id",
            "entity_ids",
            "fund_id",
            "vehicle_id",
            "strategy_id",
            "portfolio_id",
            "account_id",
            "account_ids",
            "member_id",
            "member_ids",
            "instrument_id",
            "symbol",
            "symbols",
            "currency",
            "currencies",
            "jurisdiction",
            "jurisdictions",
            "period_start",
            "period_end",
            "evidence_period_start",
            "evidence_period_end",
            "iean_period_start",
            "iean_period_end",
            "coverage_period_start",
            "coverage_period_end",
            "validity_period_start",
            "validity_period_end",
            "valid_from",
            "valid_to",
            "effective_from",
            "effective_to",
            "effective_at",
            "event_time",
            "occurred_at",
            "observed_at",
            "reported_at",
            "as_of_date",
            "issued_at",
            "document_date",
            "statement_date",
            "business_date",
            "evidence_hash",
            "evidence_version",
            "lifecycle",
            "provider_id",
            "provider_reference",
            "verification_status",
            "verification_state",
            "verification_status_reason",
            "evidence_status",
            "quality_state",
            "mapping_status",
            "mapping_state",
            "evidence_kind",
            "document_class",
            "document_type",
            "record_type",
            "event_timestamp",
            "source_event_timestamp",
            "source_timestamp",
            "measurement_timestamp",
            "document_date",
            "statement_date",
            "business_date",
            "issued_at",
            "broker_account_id",
            "broker_account_name",
            "provider_platform",
            "provider_name",
            "broker_server",
        )

        for record in raw_records:
            canonical_id = cls._read_evidence_value(
                record,
                "canonical_evidence_id",
                "evidence_id",
                "id",
                default=None,
            )
            if canonical_id is None or not str(canonical_id).strip():
                skipped_missing_id += 1
                continue

            record_workspace_id = cls._read_evidence_value(
                record, "workspace_id", default=None
            )
            if record_workspace_id is None or str(record_workspace_id) != str(workspace_id):
                skipped_workspace_mismatch += 1
                continue

            source_type = cls._read_evidence_value(
                record, "evidence_type", "type", "kind", default=None
            )
            source_type_value = str(
                getattr(source_type, "value", source_type) or "UNKNOWN"
            ).strip().upper()
            registry_type_counts[source_type_value] = (
                registry_type_counts.get(source_type_value, 0) + 1
            )

            raw_metadata = cls._read_evidence_value(
                record, "metadata", default={}
            )
            raw_provider = cls._read_evidence_value(
                record, "provider", default={}
            )

            # The projected DD wrapper is a compact eligibility/provenance
            # reference, not a second copy of the Registry payload. Retain only
            # bounded metadata fields used by source classification, verification
            # state and mapping diagnostics.
            metadata_allowlist = {
                "source_adapter_family", "dispatch_family", "acquisition_type",
                "institutional_source_environment", "institutional_source_environment_label",
                "institutional_source_environment_classification_version",
                "institutional_source_connection_id", "source_connection_id",
                "system_connection_id", "institutional_profile_id", "source_node_id",
                "institutional_source_system_id", "institutional_source_record_id",
                "institutional_source_record_type", "institutional_source_schema_version",
                "psc_id", "source_schema_version", "verification_status",
                "verification_state", "verification_status_reason", "evidence_status",
                "quality_state", "mapping_status", "mapping_state", "lifecycle",
                "status", "evidence_kind", "document_class", "document_type",
                "record_type", "source_engine", "source_system", "source_name",
                "provider_reference", "native_identifier", "native_key", "metric_key",
                "source_metric_key", "source_metric_id", "source_metric_period_start",
                "source_metric_period_end", "source_metric_reported_at",
                "entity_id", "entity_ids", "fund_id",
                "vehicle_id", "strategy_id", "portfolio_id", "account_id", "account_ids",
                "member_id", "member_ids", "instrument_id", "symbol", "symbols",
                "currency", "currencies", "jurisdiction", "jurisdictions",
                "period_start", "period_end", "evidence_period_start", "evidence_period_end",
                "validity_period_start", "validity_period_end", "valid_from", "valid_to",
                "effective_from", "effective_to", "effective_at", "event_time",
                "occurred_at", "observed_at", "reported_at", "timestamp", "event_timestamp",
                "source_event_timestamp", "source_timestamp", "measurement_timestamp",
                "document_date", "statement_date", "business_date", "as_of_date",
                "issued_at", "evidence_hash", "evidence_version", "provider_id",
                "acquisition_status", "source_native_status", "authority_class",
            }

            def _safe_metadata_value(value: Any) -> Any:
                value = getattr(value, "value", value)
                if value is None or isinstance(value, (bool, int, float)):
                    return value
                if isinstance(value, str):
                    return value[:512]
                if hasattr(value, "isoformat") and callable(value.isoformat):
                    try:
                        return value.isoformat()
                    except Exception:
                        return None
                if isinstance(value, (list, tuple, set, frozenset)):
                    source_values = sorted(value, key=repr) if isinstance(value, (set, frozenset)) else value
                    safe_values = []
                    for item in list(source_values)[:100]:
                        if item is None or isinstance(item, (bool, int, float)):
                            safe_values.append(item)
                        elif isinstance(item, str):
                            safe_values.append(item[:256])
                    return tuple(safe_values)
                return None

            metadata_projection: dict[str, Any] = {}
            if isinstance(raw_metadata, Mapping):
                for key in metadata_allowlist:
                    if key in raw_metadata:
                        safe_value = _safe_metadata_value(raw_metadata.get(key))
                        if safe_value is not None:
                            metadata_projection[key] = safe_value

            provider_allowlist = (
                "provider_name", "provider_platform", "broker_server",
                "broker_account_id", "broker_account_name", "account_state",
                "account_currency", "provider_reference",
            )
            provider_projection: dict[str, Any] = {}
            if isinstance(raw_provider, Mapping):
                for key in provider_allowlist:
                    safe_value = _safe_metadata_value(raw_provider.get(key))
                    if safe_value is not None:
                        provider_projection[key] = safe_value

            projection: dict[str, Any] = {
                # Use the canonical Registry identity itself. The original
                # payload remains owned by Evidence Registry and is not copied
                # into this claim-version evidence-class wrapper.
                "evidence_id": str(canonical_id),
                "canonical_evidence_id": str(canonical_id),
                "registry_evidence_id": str(canonical_id),
                "registry_evidence_type": source_type_value,
                "evidence_type": "evidence_record",
                # Server-owned, direct-only marker used by the DD resolver to
                # distinguish this bounded semantic alias from arbitrary source
                # rows or similarly named metadata fields.
                "_ttl_dd_registry_projection": True,
                "origin": "REGISTRY_DERIVED",
                "source_engine": "EVIDENCE_REGISTRY_V2",
                "source_system": "EVIDENCE_REGISTRY_V2",
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
            }

            # Keep Registry projection ownership separate from source-native
            # origin/engine declarations. The direct `origin` and `source_engine`
            # fields above identify this object as a Registry-derived wrapper;
            # source-native declarations are retained under explicit aliases and
            # in bounded metadata, never allowed to overwrite the wrapper class.
            for target_name, source_names in (
                ("source_native_origin", ("origin", "evidence_origin")),
                ("source_native_engine", ("source_engine", "engine", "origin_engine")),
                ("source_native_system", ("source_system", "system")),
            ):
                source_value = cls._read_evidence_value(record, *source_names, default=None)
                if source_value is not None:
                    safe_source_value = _safe_metadata_value(source_value)
                    if safe_source_value is not None:
                        projection[target_name] = safe_source_value

            if metadata_projection:
                projection["metadata"] = metadata_projection
            if provider_projection:
                projection["provider"] = provider_projection

            raw_scope = cls._read_evidence_value(record, "scope", default={})
            if isinstance(raw_scope, Mapping):
                scope_allowlist = {
                    "period_start", "period_end", "entity_ids", "account_ids",
                    "member_ids", "asset_classes", "symbols", "strategies",
                    "currencies", "jurisdictions", "source_ids", "source_connection_ids",
                    "institutional_source_connection_ids",
                }
                projected_scope = {}
                for key in scope_allowlist:
                    safe_value = _safe_metadata_value(raw_scope.get(key))
                    if safe_value is not None:
                        projected_scope[key] = safe_value
                if projected_scope:
                    projection["scope"] = projected_scope

            # Preserve Registry registration as availability/provenance data,
            # not as the date of the underlying event or measurement.
            registered_at = cls._read_evidence_value(
                record, "registered_at", "registered_at_utc", default=None
            )
            if registered_at is not None:
                safe_registered_at = _safe_metadata_value(registered_at)
                if safe_registered_at is not None:
                    projection["registered_at"] = safe_registered_at

            event_timestamp = cls._read_evidence_value(
                record, *event_timestamp_fields, default=None
            )
            if event_timestamp is not None:
                safe_event_timestamp = _safe_metadata_value(event_timestamp)
                if safe_event_timestamp is not None:
                    projection["timestamp"] = safe_event_timestamp
                    timestamp_basis_counts["SOURCE_EVENT_OR_OBSERVATION"] += 1
                else:
                    timestamp_basis_counts["NO_SOURCE_EVENT_TIMESTAMP"] += 1
            else:
                timestamp_basis_counts["NO_SOURCE_EVENT_TIMESTAMP"] += 1

            for field_name in promoted_fields:
                value = cls._read_evidence_value(
                    record, field_name, default=None
                )
                if value is not None:
                    safe_value = _safe_metadata_value(value)
                    if safe_value is not None:
                        projection[field_name] = safe_value

            derived_records.append(projection)

        def _canonical_identity(item: Any) -> str | None:
            identity = cls._read_evidence_value(
                item,
                "canonical_evidence_id",
                "registry_evidence_id",
                "evidence_id",
                "id",
                default=None,
            )
            if identity is None:
                return None
            value = str(identity).strip()
            if value.startswith("evidence-record:"):
                value = value[len("evidence-record:"):]
            return value or None

        merged: list[Any] = []
        seen: set[str] = set()
        duplicate_count = 0
        for item in (*existing_records, *derived_records):
            identity = _canonical_identity(item)
            if identity is not None:
                if identity in seen:
                    duplicate_count += 1
                    continue
                seen.add(identity)
            merged.append(item)

        # Remove all case/enum aliases before writing one canonical collection;
        # otherwise the Registry -> resolver normalizer would merge the aliases
        # a second time and duplicate the projections.
        for key in tuple(evidence):
            if str(getattr(key, "value", key)).strip().upper() == "EVIDENCE_RECORD":
                evidence.pop(key, None)
        evidence["evidence_record"] = tuple(merged)

        diagnostics = {
            "registry_records_received": len(raw_records),
            "existing_semantic_records": len(existing_records),
            "registry_records_projected": len(derived_records),
            "merged_evidence_record_count": len(merged),
            "duplicate_registry_id_count": duplicate_count,
            "skipped_missing_registry_id_count": skipped_missing_id,
            "skipped_workspace_mismatch_count": skipped_workspace_mismatch,
            "registry_evidence_type_counts": dict(sorted(registry_type_counts.items())),
            "timestamp_basis_counts": timestamp_basis_counts,
            "registered_at_used_as_event_timestamp": False,
            "raw_registry_payload_copied": False,
        }
        return tuple(merged), diagnostics

    @classmethod
    def _augment_due_diligence_cross_pillar_context(
        cls,
        *,
        registry_context: Any,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        claim_service: Any | None = None,
    ) -> dict[str, Any]:
        """Project canonical lower-pillar and Registry/TVS state into DD.

        Cross-pillar claim inputs come from the canonical Claim Operations
        inventory. Evidence records remain Registry-owned. Verification results
        remain TVS-owned and are projected only from already-materialized lower-
        pillar snapshots. No score or synthetic evidence is created here.
        """
        if claim_service is None:
            raise ClaimMaterializationError(
                "Claim Operations service is required to materialize Due Diligence cross-pillar inputs."
            )

        if isinstance(registry_context, Mapping):
            envelope = dict(registry_context)
        else:
            envelope = {
                "evidence": getattr(registry_context, "evidence", {}),
                "metadata": getattr(registry_context, "metadata", {}),
                "records": getattr(registry_context, "records", ()),
                "source_snapshot_id": getattr(registry_context, "source_snapshot_id", None),
                "reconciliation_context": getattr(registry_context, "reconciliation_context", {}),
            }

        evidence = dict(envelope.get("evidence") or {})
        metadata = dict(envelope.get("metadata") or {})
        target_types = {
            "IDENTITY": "identity_claim",
            "FINANCIAL": "financial_claim",
            "TRADING": "trading_claim",
            "RISK": "risk_claim",
            "GOVERNANCE": "governance_claim",
        }
        lifecycle_rank = {"DRAFT": 0, "VERIFIED": 1, "PUBLISHED": 2, "LOCKED": 3}

        dependency_types = tuple(
            ClaimType[claim_type_value] for claim_type_value in target_types
        )
        inventory_started = perf_counter()
        print(
            "[UCS DEBUG][MATERIALIZE][DD_DEPENDENCIES_START]",
            {"claim_types": tuple(item.value for item in dependency_types)},
            flush=True,
        )
        bounded_loader = getattr(claim_service, "list_claims_for_types", None)
        if callable(bounded_loader):
            claims = tuple(
                bounded_loader(
                    workspace_id=workspace_id,
                    claim_types=dependency_types,
                )
            )
        else:
            claims = tuple(claim_service.list_claims(workspace_id=workspace_id))
        inventory_elapsed = perf_counter() - inventory_started
        print(
            "[UCS DEBUG][MATERIALIZE][DD_DEPENDENCIES_DONE]",
            {
                "returned_count": len(claims),
                "elapsed_seconds": round(inventory_elapsed, 6),
            },
            flush=True,
        )
        selected_by_type: dict[str, Any] = {}
        for candidate in claims:
            if candidate is None:
                continue
            specification = getattr(candidate, "specification", None)
            identity = getattr(specification, "identity", None)
            raw_type = getattr(specification, "claim_type", None)
            claim_type_value = str(getattr(raw_type, "value", raw_type) or "").strip().upper()
            if claim_type_value not in target_types:
                continue
            source_claim_id = getattr(identity, "claim_id", None)
            source_version = getattr(identity, "version_number", None)
            if source_claim_id is None or source_version is None:
                continue
            if int(source_claim_id) == int(claim_id) and claim_type_value == "DUE_DILIGENCE":
                continue
            existing = selected_by_type.get(claim_type_value)
            if existing is not None:
                existing_identity = getattr(getattr(existing, "specification", None), "identity", None)
                existing_version = int(getattr(existing_identity, "version_number", 0) or 0)
                existing_lifecycle_obj = getattr(getattr(existing, "lifecycle", None), "lifecycle", "")
                candidate_lifecycle_obj = getattr(getattr(candidate, "lifecycle", None), "lifecycle", "")
                existing_lifecycle = str(getattr(existing_lifecycle_obj, "value", existing_lifecycle_obj) or "").upper()
                candidate_lifecycle = str(getattr(candidate_lifecycle_obj, "value", candidate_lifecycle_obj) or "").upper()
                if (int(source_version), lifecycle_rank.get(candidate_lifecycle, -1)) <= (existing_version, lifecycle_rank.get(existing_lifecycle, -1)):
                    continue
            selected_by_type[claim_type_value] = candidate

        selected: list[dict[str, Any]] = []
        cross_pillar_analytics: dict[str, Mapping[str, Any]] = {}
        verification_results: list[dict[str, Any]] = []

        # Resolve all dependent claim/version keys first, then fetch only the
        # persisted analytics/verification members in one bounded query. The
        # complete CanonicalSnapshotBundle is intentionally NOT hydrated here.
        projection_keys = tuple(
            (
                int(getattr(getattr(getattr(candidate, "specification", None), "identity", None), "claim_id")),
                int(getattr(getattr(getattr(candidate, "specification", None), "identity", None), "version_number")),
            )
            for candidate in selected_by_type.values()
            if candidate is not None
        )
        projection_started = perf_counter()
        print(
            "[UCS DEBUG][MATERIALIZE][DD_PROJECTIONS_START]",
            {"claim_versions": projection_keys},
            flush=True,
        )
        try:
            snapshot_projections = claim_service.load_claim_snapshot_projections(
                workspace_id=workspace_id,
                claim_versions=projection_keys,
            )
        except Exception as exc:
            snapshot_projections = {}
            projection_load_error = str(exc)
        else:
            projection_load_error = None
        projection_elapsed = perf_counter() - projection_started
        print(
            "[UCS DEBUG][MATERIALIZE][DD_PROJECTIONS_DONE]",
            {
                "requested_count": len(projection_keys),
                "returned_count": len(snapshot_projections),
                "elapsed_seconds": round(projection_elapsed, 6),
                "error": projection_load_error,
            },
            flush=True,
        )

        for claim_type_value, evidence_type in target_types.items():
            candidate = selected_by_type.get(claim_type_value)
            if candidate is None:
                continue
            specification = getattr(candidate, "specification", None)
            identity = getattr(specification, "identity", None)
            lineage = getattr(candidate, "lineage", None)
            lifecycle_obj = getattr(candidate, "lifecycle", None)
            lifecycle = getattr(lifecycle_obj, "lifecycle", None)
            lifecycle_value = str(getattr(lifecycle, "value", lifecycle) or "").strip().upper()
            source_claim_id = int(getattr(identity, "claim_id"))
            source_version = int(getattr(identity, "version_number"))
            root_claim_id = getattr(identity, "root_claim_id", None)
            parent_claim_id = getattr(identity, "parent_claim_id", None)
            claim_scope = getattr(specification, "scope", None)

            dependency_key = (source_claim_id, source_version)
            projection_state = snapshot_projections.get(dependency_key, {})
            snapshot = projection_state
            load_state_error = projection_load_error
            snapshot_materialized = dependency_key in snapshot_projections

            timestamp = (
                getattr(candidate, "locked_at", None)
                or getattr(candidate, "published_at", None)
                or getattr(candidate, "verified_at", None)
                or getattr(candidate, "updated_at", None)
                or getattr(candidate, "created_at", None)
            )
            claim_scope_payload = {
                "period_start": getattr(claim_scope, "period_start", None) if claim_scope else None,
                "period_end": getattr(claim_scope, "period_end", None) if claim_scope else None,
                "entity_ids": tuple(getattr(claim_scope, "entity_ids", ()) or ()) if claim_scope else (),
                "account_ids": tuple(getattr(claim_scope, "account_ids", ()) or ()) if claim_scope else (),
                "member_ids": tuple(getattr(claim_scope, "member_ids", ()) or ()) if claim_scope else (),
                "symbols": tuple(getattr(claim_scope, "symbols", ()) or ()) if claim_scope else (),
                "strategies": tuple(getattr(claim_scope, "strategies", ()) or ()) if claim_scope else (),
                "currencies": tuple(getattr(claim_scope, "currencies", ()) or ()) if claim_scope else (),
                "jurisdictions": tuple(getattr(claim_scope, "jurisdictions", ()) or ()) if claim_scope else (),
            }
            projection: dict[str, Any] = {
                "evidence_id": f"claim:{workspace_id}:{source_claim_id}:{source_version}",
                "canonical_evidence_id": f"claim:{workspace_id}:{source_claim_id}:{source_version}",
                "evidence_type": evidence_type,
                "origin": "CROSS_PILLAR",
                "source_engine": "UCS_CLAIM_OPERATIONS",
                "source_system": "UCS_CLAIM_OPERATIONS",
                "workspace_id": workspace_id,
                "claim_id": source_claim_id,
                "source_claim_id": source_claim_id,
                "version_number": source_version,
                "root_claim_id": root_claim_id,
                "parent_claim_id": parent_claim_id,
                "claim_type": claim_type_value,
                "claim_name": getattr(specification, "name", None),
                "claim_status": lifecycle_value,
                "lifecycle": lifecycle_value,
                "verified_at": getattr(candidate, "verified_at", None),
                "published_at": getattr(candidate, "published_at", None),
                "locked_at": getattr(candidate, "locked_at", None),
                "created_at": getattr(candidate, "created_at", None),
                "updated_at": getattr(candidate, "updated_at", None),
                "timestamp": timestamp,
                "scope": claim_scope_payload,
                "snapshot_materialized": snapshot_materialized,
                "lineage": {
                    "root_claim_id": getattr(lineage, "root_claim_id", root_claim_id),
                    "parent_claim_id": getattr(lineage, "parent_claim_id", parent_claim_id),
                    "version_number": getattr(lineage, "version_number", source_version),
                    "claim_hash": getattr(lineage, "claim_hash", None),
                    "previous_claim_hash": getattr(lineage, "previous_claim_hash", None),
                },
            }
            if load_state_error:
                projection["snapshot_load_error"] = load_state_error

            analytics = cls._read_value(snapshot, "analytics", default=None)
            analytics_outputs = cls._read_value(analytics, "domain_outputs", default={})
            analytics_states = cls._read_value(analytics, "domain_output_states", default={})
            analytics_metadata = cls._read_value(analytics, "domain_output_metadata", default={})
            analytical_coverage_ratio = cls._read_value(analytics, "analytical_coverage_ratio", default=None)
            if isinstance(analytics_outputs, Mapping) or isinstance(analytics_states, Mapping):
                cross_pillar_analytics[claim_type_value] = {
                    "domain_outputs": dict(analytics_outputs) if isinstance(analytics_outputs, Mapping) else {},
                    "domain_output_states": dict(analytics_states) if isinstance(analytics_states, Mapping) else {},
                    "domain_output_metadata": dict(analytics_metadata) if isinstance(analytics_metadata, Mapping) else {},
                    "analytical_coverage_ratio": analytical_coverage_ratio,
                    "analytics_version": cls._read_value(analytics, "analytics_version", default=None),
                    "registry_snapshot_id": cls._read_value(analytics, "registry_snapshot_id", default=None),
                }
                projection["analytics_materialized"] = True
            else:
                projection["analytics_materialized"] = False

            verification = cls._read_value(snapshot, "verification", default=None)
            verification_available = bool(cls._read_value(verification, "available", default=False))
            certificate_id = cls._read_value(verification, "certificate_id", default=None)
            verification_state = cls._read_value(verification, "verification_state", default=None)
            verification_state_value = str(getattr(verification_state, "value", verification_state) or "").strip().upper()
            if verification_available or certificate_id:
                verification_results.append(
                    {
                        "evidence_id": f"verification:{workspace_id}:{source_claim_id}:{source_version}",
                        "canonical_evidence_id": f"verification:{workspace_id}:{source_claim_id}:{source_version}",
                        "evidence_type": "verification_result",
                        "origin": "SUBSYSTEM_DERIVED",
                        "source_engine": "TVS",
                        "source_system": "TVS",
                        "workspace_id": workspace_id,
                        "claim_id": source_claim_id,
                        "source_claim_id": source_claim_id,
                        "version_number": source_version,
                        "claim_type": claim_type_value,
                        "certificate_id": certificate_id,
                        "verification_state": verification_state_value,
                        "verification_band": cls._read_value(verification, "verification_band", default=None),
                        "verified_at": cls._read_value(verification, "verified_at", "generated_at", default=None),
                        "scope": claim_scope_payload,
                    }
                )
            projection["verification_materialized"] = bool(verification_available or certificate_id)

            existing_values = evidence.get(evidence_type)
            if isinstance(existing_values, (list, tuple)):
                evidence[evidence_type] = tuple(existing_values) + (projection,)
            else:
                evidence[evidence_type] = (projection,)
            selected.append(projection)

        # EVIDENCE_RECORD is projected at the Registry loader boundary before
        # the hydrated ``records`` payload is stripped. Reuse that bounded
        # projection here. For caller-supplied/preloaded contexts that bypass the
        # loader, retain the compatibility path that projects any records still
        # present in the envelope.
        prior_projection = metadata.get("due_diligence_evidence_record_projection")
        if (
            isinstance(prior_projection, Mapping)
            and prior_projection.get("projection_source") == "CLAIM_SCOPED_REGISTRY_FETCH"
        ):
            evidence_records = tuple(evidence.get("evidence_record", ()) or ())
            evidence_record_projection = dict(prior_projection)
        else:
            evidence_records, evidence_record_projection = (
                cls._project_due_diligence_evidence_records(
                    evidence=evidence,
                    registry_records=envelope.get("records"),
                    workspace_id=workspace_id,
                    claim_id=claim_id,
                    version_number=version_number,
                )
            )
        evidence["verification_result"] = tuple(verification_results)

        metadata["claim_inputs"] = tuple(selected)
        metadata["cross_pillar_claim_inputs"] = tuple(selected)
        metadata["cross_pillar_claim_count"] = len(selected)
        metadata["cross_pillar_analytics"] = cross_pillar_analytics
        metadata["evidence_records_enumerated"] = True
        if (
            isinstance(prior_projection, Mapping)
            and prior_projection.get("projection_source") == "CLAIM_SCOPED_REGISTRY_FETCH"
        ):
            # Preserve the immutable Registry-loader diagnostic exactly. The
            # augmentation stage must not overwrite the Registry-fetch count
            # with a later collection length (which can differ in fixtures or
            # if a downstream projection is intentionally narrowed).
            metadata["due_diligence_evidence_record_projection"] = dict(
                evidence_record_projection
            )
            try:
                loader_projection_count = int(
                    evidence_record_projection.get(
                        "evidence_record_count",
                        evidence_record_projection.get("merged_evidence_record_count", 0),
                    )
                    or 0
                )
            except (TypeError, ValueError):
                loader_projection_count = None
            metadata["due_diligence_evidence_record_augmentation"] = {
                "evidence_record_count_received": len(evidence_records),
                "loader_evidence_record_count": loader_projection_count,
                "count_matches_loader_projection": (
                    loader_projection_count == len(evidence_records)
                    if loader_projection_count is not None
                    else None
                ),
            }
            print(
                "[UCS DEBUG][MATERIALIZE][DD_EVIDENCE_RECORD_AUGMENTATION]",
                {
                    "loader_evidence_record_count": loader_projection_count,
                    "evidence_record_count_received": len(evidence_records),
                    "count_matches_loader_projection": (
                        loader_projection_count == len(evidence_records)
                        if loader_projection_count is not None
                        else None
                    ),
                },
                flush=True,
            )
        else:
            metadata["due_diligence_evidence_record_projection"] = {
                **dict(evidence_record_projection),
                "evidence_record_count": len(evidence_records),
            }
        metadata["verification_results_enumerated"] = True
        metadata["verification_result_count"] = len(verification_results)
        metadata["verification_results"] = tuple(verification_results)
        metadata["cross_pillar_snapshot_materialized_count"] = sum(
            1 for item in selected if bool(item.get("snapshot_materialized"))
        )
        metadata["cross_pillar_snapshot_materialized_claims"] = tuple(
            (item.get("claim_type"), item.get("claim_id"), item.get("version_number"))
            for item in selected
            if bool(item.get("snapshot_materialized"))
        )
        metadata["verification_result_claim_ids"] = tuple(
            (item.get("claim_id"), item.get("version_number")) for item in verification_results
        )
        metadata["cross_pillar_projection"] = {
            "source": "CANONICAL_UCS_CLAIM_INVENTORY",
            "claim_id": claim_id,
            "version_number": version_number,
            "selected_claim_types": tuple(sorted(item["claim_type"] for item in selected)),
        }

        reconciliation_context = envelope.get("reconciliation_context")
        if isinstance(reconciliation_context, Mapping):
            metadata["reconciliation_context"] = dict(reconciliation_context)
            for key in ("reconciliation_status", "status", "state"):
                if reconciliation_context.get(key) is not None:
                    metadata.setdefault("reconciliation_status", reconciliation_context.get(key))
                    break

        envelope["evidence"] = evidence
        envelope["metadata"] = metadata
        envelope["cross_pillar_claims"] = tuple(selected)
        return envelope


    @classmethod
    def _augment_trust_intelligence_cross_pillar_context(
        cls,
        *,
        registry_context: Any,
        workspace_id: int,
        claim_id: int,
        version_number: int,
        claim_service: Any | None = None,
        progress_callback: Callable[[Mapping[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Project the latest canonical state of all lower pillars into TI.

        Trust Intelligence is a cross-pillar synthesis claim. Its requirements
        are canonical claim-state dependencies, not provider evidence classes.
        The projection therefore loads only the latest canonical claim for each
        lower pillar and then reads the persisted analytics/TVS projection for
        that exact claim/version. No raw provider payload is copied and no
        synthetic evidence is created.
        """
        if claim_service is None:
            raise ClaimMaterializationError(
                "Claim Operations service is required to materialize Trust Intelligence cross-pillar inputs."
            )

        ti_started = perf_counter()
        ClaimMaterializationService._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="cross_pillar",
            progress_percent=8,
            stage_index=2,
            stage_count=13,
            message="Resolving lower-pillar claim states",
        )
        ti_heartbeat_stop, ti_heartbeat_thread = ClaimMaterializationService._start_phase_heartbeat(
            progress_callback,
            phase="cross_pillar",
            stage_index=2,
            stage_count=13,
            start_percent=9,
            end_percent=12,
            message_prefix="Cross-pillar snapshot projection in progress",
        )

        if isinstance(registry_context, Mapping):
            envelope = dict(registry_context)
        else:
            envelope = {
                "evidence": getattr(registry_context, "evidence", {}),
                "metadata": getattr(registry_context, "metadata", {}),
                "records": getattr(registry_context, "records", ()),
                "source_snapshot_id": getattr(registry_context, "source_snapshot_id", None),
                "reconciliation_context": getattr(
                    registry_context, "reconciliation_context", {}
                ),
            }

        evidence = dict(envelope.get("evidence") or {})
        metadata = dict(envelope.get("metadata") or {})

        target_types = {
            "IDENTITY": "identity_claim",
            "INFRASTRUCTURE": "infrastructure_claim",
            "FINANCIAL": "financial_claim",
            "TRADING": "trading_claim",
            "RISK": "risk_claim",
            "GOVERNANCE": "governance_claim",
            "DUE_DILIGENCE": "due_diligence_claim",
            "TRANSPARENCY": "transparency_claim",
            "INTEGRITY": "integrity_claim",
            "COMPLIANCE": "compliance_claim",
            "REPUTATION": "reputation_claim",
        }
        lifecycle_rank = {
            "DRAFT": 0,
            "VERIFIED": 1,
            "PUBLISHED": 2,
            "LOCKED": 3,
        }

        dependency_types = tuple(
            ClaimType[name] for name in target_types
        )
        bounded_loader = getattr(claim_service, "list_claims_for_types", None)
        try:
            if callable(bounded_loader):
                claims = tuple(
                    bounded_loader(
                        workspace_id=workspace_id,
                        claim_types=dependency_types,
                    )
                )
            else:
                claims = tuple(
                    claim_service.list_claims(workspace_id=workspace_id)
                )
        except Exception:
            ti_heartbeat_stop.set()
            ti_heartbeat_thread.join(timeout=0.25)
            raise

        selected_by_type: dict[str, Any] = {}
        for candidate in claims:
            if candidate is None:
                continue
            specification = getattr(candidate, "specification", None)
            identity = getattr(specification, "identity", None)
            raw_type = getattr(specification, "claim_type", None)
            claim_type_value = str(
                getattr(raw_type, "value", raw_type) or ""
            ).strip().upper()
            if claim_type_value not in target_types:
                continue
            source_claim_id = getattr(identity, "claim_id", None)
            source_version = getattr(identity, "version_number", None)
            if source_claim_id is None or source_version is None:
                continue
            if int(source_claim_id) == int(claim_id):
                continue

            existing = selected_by_type.get(claim_type_value)
            if existing is not None:
                existing_identity = getattr(
                    getattr(existing, "specification", None),
                    "identity",
                    None,
                )
                existing_version = int(
                    getattr(existing_identity, "version_number", 0) or 0
                )
                existing_lifecycle_obj = getattr(
                    getattr(existing, "lifecycle", None),
                    "lifecycle",
                    "",
                )
                candidate_lifecycle_obj = getattr(
                    getattr(candidate, "lifecycle", None),
                    "lifecycle",
                    "",
                )
                existing_lifecycle = str(
                    getattr(existing_lifecycle_obj, "value", existing_lifecycle_obj)
                    or ""
                ).upper()
                candidate_lifecycle = str(
                    getattr(candidate_lifecycle_obj, "value", candidate_lifecycle_obj)
                    or ""
                ).upper()
                if (
                    int(source_version),
                    lifecycle_rank.get(candidate_lifecycle, -1),
                ) <= (
                    existing_version,
                    lifecycle_rank.get(existing_lifecycle, -1),
                ):
                    continue
            selected_by_type[claim_type_value] = candidate

        ClaimMaterializationService._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="cross_pillar",
            progress_percent=10,
            stage_index=2,
            stage_count=13,
            message=(
                f"Resolved {len(selected_by_type)} lower-pillar claim states; "
                "loading exact materialized snapshots"
            ),
        )
        print(
            "[UCS DEBUG][MATERIALIZE][TI_DEPENDENCIES_RESOLVED]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "selected_count": len(selected_by_type),
                "selected_claim_types": tuple(sorted(selected_by_type.keys())),
            },
            flush=True,
        )

        projection_keys = tuple(
            (
                int(
                    getattr(
                        getattr(
                            getattr(candidate, "specification", None),
                            "identity",
                            None,
                        ),
                        "claim_id",
                    )
                ),
                int(
                    getattr(
                        getattr(
                            getattr(candidate, "specification", None),
                            "identity",
                            None,
                        ),
                        "version_number",
                    )
                ),
            )
            for candidate in selected_by_type.values()
            if candidate is not None
        )

        snapshot_projections: Mapping[tuple[int, int], Mapping[str, Any]]
        projection_load_error: str | None = None
        projection_started = perf_counter()
        try:
            snapshot_projections = claim_service.load_trust_intelligence_dependency_projections(
                workspace_id=workspace_id,
                claim_versions=projection_keys,
            )
        except Exception as exc:
            projection_load_error = str(exc)
            print(
                "[UCS DEBUG][MATERIALIZE][TI_SNAPSHOT_PROJECTIONS_ERROR]",
                {
                    "workspace_id": workspace_id,
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "error": projection_load_error,
                },
                flush=True,
            )
            raise ClaimMaterializationError(
                "Trust Intelligence dependency projection is unavailable. "
                "Apply the Trust Intelligence projection schema migration and "
                "backfill the existing lower-pillar snapshots before materializing "
                "Trust Intelligence. See the supplied projection SQL files."
            ) from exc

        projection_elapsed = perf_counter() - projection_started
        print(
            "[UCS DEBUG][MATERIALIZE][TI_SNAPSHOT_PROJECTIONS_DONE]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "requested_count": len(projection_keys),
                "returned_count": len(snapshot_projections),
                "elapsed_seconds": round(projection_elapsed, 6),
                "state": "ERROR" if projection_load_error else "READY",
                "error": projection_load_error,
            },
            flush=True,
        )

        selected: list[dict[str, Any]] = []
        cross_pillar_analytics: dict[str, Mapping[str, Any]] = {}
        cross_pillar_dependency_states: dict[str, Mapping[str, Any]] = {}
        verification_results: list[dict[str, Any]] = []

        def _timestamp(value: Any) -> float | None:
            if value is None:
                return None
            if isinstance(value, datetime):
                dt = value
            else:
                raw = str(value).strip()
                if not raw:
                    return None
                try:
                    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                except ValueError:
                    return None
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()

        for claim_type_value, evidence_type in target_types.items():
            candidate = selected_by_type.get(claim_type_value)
            if candidate is None:
                continue

            specification = getattr(candidate, "specification", None)
            identity = getattr(specification, "identity", None)
            lineage = getattr(candidate, "lineage", None)
            lifecycle_obj = getattr(candidate, "lifecycle", None)
            lifecycle = getattr(lifecycle_obj, "lifecycle", None)
            lifecycle_value = str(
                getattr(lifecycle, "value", lifecycle) or ""
            ).strip().upper()
            source_claim_id = int(getattr(identity, "claim_id"))
            source_version = int(getattr(identity, "version_number"))
            claim_scope = getattr(specification, "scope", None)
            dependency_key = (source_claim_id, source_version)
            snapshot = snapshot_projections.get(dependency_key, {})
            snapshot_materialized = dependency_key in snapshot_projections
            snapshot_id = cls._read_value(snapshot, "composite_snapshot_id", default=None)
            snapshot_generated_at = cls._read_value(snapshot, "generated_at", default=None)

            claim_state_times = tuple(
                ts for ts in (
                    _timestamp(getattr(candidate, "updated_at", None)),
                    _timestamp(getattr(candidate, "verified_at", None)),
                    _timestamp(getattr(candidate, "published_at", None)),
                    _timestamp(getattr(candidate, "locked_at", None)),
                    _timestamp(getattr(candidate, "created_at", None)),
                )
                if ts is not None
            )
            latest_claim_state_at = max(claim_state_times) if claim_state_times else None
            snapshot_generated_epoch = _timestamp(snapshot_generated_at)

            if projection_load_error:
                snapshot_state = "PROJECTION_ERROR"
            elif not snapshot_materialized:
                snapshot_state = "MISSING"
            elif snapshot_generated_epoch is None:
                snapshot_state = "UNRESOLVED"
            elif latest_claim_state_at is not None and snapshot_generated_epoch < latest_claim_state_at:
                snapshot_state = "STALE"
            else:
                snapshot_state = "CURRENT"

            dependency_analytics = cls._read_value(snapshot, "analytics", default={})
            dependency_verification = cls._read_value(snapshot, "verification", default={})
            dependency_claim_intelligence = cls._read_value(snapshot, "claim_intelligence", default={})
            if not isinstance(dependency_analytics, Mapping):
                dependency_analytics = {}
            if not isinstance(dependency_verification, Mapping):
                dependency_verification = {}
            if not isinstance(dependency_claim_intelligence, Mapping):
                dependency_claim_intelligence = {}

            cross_pillar_dependency_states[claim_type_value] = {
                "claim_id": source_claim_id,
                "version_number": source_version,
                "claim_status": lifecycle_value,
                "snapshot_id": snapshot_id,
                "snapshot_generated_at": snapshot_generated_at,
                "snapshot_state": snapshot_state,
                "snapshot_materialized": snapshot_materialized,
                "projection_version": cls._read_value(snapshot, "projection_version", default=None),
                "freshness_state": {
                    "CURRENT": "CURRENT",
                    "STALE": "STALE",
                    "MISSING": "MISSING",
                    "PROJECTION_ERROR": "ERROR",
                    "UNRESOLVED": "UNRESOLVED",
                }.get(snapshot_state, snapshot_state),
                # Analytics availability is populated from the dedicated TI
                # dependency projection below. It is deliberately kept as a
                # first-class dependency attribute so Trust Intelligence does
                # not need to infer DAS availability from output payload shape.
                "analytics_materialized": False,
                "analytics_snapshot_available": False,
                "analytics_available": False,
                "analytics": dependency_analytics,
                "verification": dependency_verification,
                "claim_intelligence": dependency_claim_intelligence,
                "scope": (
                    dict(dependency_claim_intelligence.get("context", {}).get("scope") or {})
                    if isinstance(dependency_claim_intelligence.get("context"), Mapping)
                    and isinstance(dependency_claim_intelligence.get("context", {}).get("scope"), Mapping)
                    else {}
                ),
            }

            timestamp = (
                getattr(candidate, "locked_at", None)
                or getattr(candidate, "published_at", None)
                or getattr(candidate, "verified_at", None)
                or getattr(candidate, "updated_at", None)
                or getattr(candidate, "created_at", None)
            )
            claim_scope_payload = {
                "period_start": (
                    getattr(claim_scope, "period_start", None)
                    if claim_scope else None
                ),
                "period_end": (
                    getattr(claim_scope, "period_end", None)
                    if claim_scope else None
                ),
                "entity_ids": tuple(
                    getattr(claim_scope, "entity_ids", ()) or ()
                ) if claim_scope else (),
                "account_ids": tuple(
                    getattr(claim_scope, "account_ids", ()) or ()
                ) if claim_scope else (),
                "member_ids": tuple(
                    getattr(claim_scope, "member_ids", ()) or ()
                ) if claim_scope else (),
                "symbols": tuple(
                    getattr(claim_scope, "symbols", ()) or ()
                ) if claim_scope else (),
                "strategies": tuple(
                    getattr(claim_scope, "strategies", ()) or ()
                ) if claim_scope else (),
                "currencies": tuple(
                    getattr(claim_scope, "currencies", ()) or ()
                ) if claim_scope else (),
                "jurisdictions": tuple(
                    getattr(claim_scope, "jurisdictions", ()) or ()
                ) if claim_scope else (),
            }

            projection: dict[str, Any] = {
                "evidence_id": (
                    f"claim:{workspace_id}:{source_claim_id}:{source_version}"
                ),
                "canonical_evidence_id": (
                    f"claim:{workspace_id}:{source_claim_id}:{source_version}"
                ),
                "evidence_type": evidence_type,
                "origin": "CROSS_PILLAR",
                "source_engine": "UCS_CLAIM_OPERATIONS",
                "source_system": "UCS_CLAIM_OPERATIONS",
                "workspace_id": workspace_id,
                "claim_id": source_claim_id,
                "source_claim_id": source_claim_id,
                "version_number": source_version,
                "root_claim_id": getattr(identity, "root_claim_id", None),
                "parent_claim_id": getattr(identity, "parent_claim_id", None),
                "claim_type": claim_type_value,
                "claim_name": getattr(specification, "name", None),
                "claim_status": lifecycle_value,
                "lifecycle": lifecycle_value,
                "verified_at": getattr(candidate, "verified_at", None),
                "published_at": getattr(candidate, "published_at", None),
                "locked_at": getattr(candidate, "locked_at", None),
                "created_at": getattr(candidate, "created_at", None),
                "updated_at": getattr(candidate, "updated_at", None),
                "timestamp": timestamp,
                "scope": claim_scope_payload,
                "snapshot_materialized": snapshot_materialized,
                "snapshot_state": snapshot_state,
                "snapshot_current": snapshot_state == "CURRENT",
                "snapshot_id": snapshot_id,
                "snapshot_generated_at": snapshot_generated_at,
                "lineage": {
                    "root_claim_id": getattr(
                        lineage, "root_claim_id",
                        getattr(identity, "root_claim_id", None),
                    ),
                    "parent_claim_id": getattr(
                        lineage, "parent_claim_id",
                        getattr(identity, "parent_claim_id", None),
                    ),
                    "version_number": getattr(
                        lineage, "version_number", source_version
                    ),
                    "claim_hash": getattr(lineage, "claim_hash", None),
                    "previous_claim_hash": getattr(
                        lineage, "previous_claim_hash", None
                    ),
                },
            }
            if projection_load_error:
                projection["snapshot_load_error"] = projection_load_error

            analytics = cls._read_value(
                snapshot, "analytics", default=None
            )
            analytics_outputs = cls._read_value(
                analytics, "domain_outputs", default={}
            )
            analytics_states = cls._read_value(
                analytics, "domain_output_states", default={}
            )
            analytics_metadata = cls._read_value(
                analytics, "domain_output_metadata", default={}
            )
            nested_analytics_available = bool(
                cls._read_value(analytics, "available", default=False)
            )
            # ClaimOperations exposes the dedicated projection as a compact
            # envelope. Newer persistence versions also expose the availability
            # marker at the envelope level. Read both forms so TI remains
            # compatible with already-materialized snapshots and does not fall
            # back to output-shape inference when an explicit marker exists.
            envelope_analytics_available = bool(
                cls._read_value(snapshot, "analytics_available", default=False)
            )
            envelope_analytics_snapshot_available = bool(
                cls._read_value(
                    snapshot,
                    "analytics_snapshot_available",
                    default=False,
                )
            )
            analytics_available = bool(
                nested_analytics_available
                or envelope_analytics_available
                or envelope_analytics_snapshot_available
            )
            analytics_content_present = bool(
                isinstance(analytics, Mapping)
                and (
                    bool(analytics_outputs)
                    or bool(analytics_states)
                    or bool(analytics_metadata)
                    or cls._read_value(
                        analytics,
                        "analytical_coverage_ratio",
                        default=None,
                    )
                    is not None
                    or cls._read_value(
                        analytics,
                        "analytics_version",
                        default=None,
                    )
                    is not None
                )
            )
            analytics_projection_present = bool(
                analytics_available or analytics_content_present
            )
            analytics_snapshot_available = bool(
                envelope_analytics_snapshot_available
                or analytics_available
                or analytics_content_present
            )
            analytics_materialized = bool(
                analytics_snapshot_available
                and snapshot_state == "CURRENT"
            )
            dependency_state = cross_pillar_dependency_states[claim_type_value]
            dependency_state.update(
                {
                    "analytics_materialized": analytics_materialized,
                    "analytics_snapshot_available": analytics_snapshot_available,
                    "analytics_available": analytics_available,
                    "analytics_state": (
                        "AVAILABLE" if analytics_snapshot_available else
                        "UNAVAILABLE" if snapshot_state == "CURRENT" else snapshot_state
                    ),
                    "analytics_output_count": len(analytics_outputs)
                    if isinstance(analytics_outputs, Mapping)
                    else 0,
                }
            )
            if analytics_projection_present:
                cross_pillar_analytics[claim_type_value] = {
                    "available": analytics_available,
                    "domain_outputs": (
                        dict(analytics_outputs)
                        if isinstance(analytics_outputs, Mapping)
                        else {}
                    ),
                    "domain_output_states": (
                        dict(analytics_states)
                        if isinstance(analytics_states, Mapping)
                        else {}
                    ),
                    "domain_output_metadata": (
                        dict(analytics_metadata)
                        if isinstance(analytics_metadata, Mapping)
                        else {}
                    ),
                    "analytical_coverage_ratio": cls._read_value(
                        analytics,
                        "analytical_coverage_ratio",
                        default=None,
                    ),
                    "analytics_version": cls._read_value(
                        analytics, "analytics_version", default=None
                    ),
                    "registry_snapshot_id": cls._read_value(
                        analytics, "registry_snapshot_id", default=None
                    ),
                }
                projection["analytics_materialized"] = analytics_materialized
                projection["analytics_snapshot_available"] = analytics_snapshot_available
                projection["analytics_available"] = analytics_available
            else:
                projection["analytics_materialized"] = False
                projection["analytics_snapshot_available"] = False
                projection["analytics_available"] = False

            verification = cls._read_value(
                snapshot, "verification", default=None
            )
            verification_available = bool(
                cls._read_value(
                    verification, "available", default=False
                )
            )
            certificate_id = cls._read_value(
                verification, "certificate_id", default=None
            )
            verification_state = cls._read_value(
                verification, "verification_state", default=None
            )
            verification_state_value = str(
                getattr(
                    verification_state,
                    "value",
                    verification_state,
                ) or ""
            ).strip().upper()
            verification_band = cls._read_value(
                verification, "verification_band", default=None
            )
            verification_verified_at = cls._read_value(
                verification, "verified_at", "generated_at", default=None
            )

            # The dedicated TI dependency state is the canonical lightweight
            # read model used by Trust Intelligence analytics. Preserve the
            # authoritative TVS state/band from the persisted projection here
            # so downstream TI readers never have to infer verification from
            # provider evidence or re-run TVS.
            dependency_state = cross_pillar_dependency_states.get(claim_type_value)
            if isinstance(dependency_state, dict):
                authority_model = getattr(specification, "authority_model", None)
                authority_status = getattr(authority_model, "status", "NOT_REQUIRED")
                authority_status = getattr(authority_status, "value", authority_status)
                authority_status = str(authority_status or "NOT_REQUIRED").strip().upper()
                temporal_posture = (
                    dependency_claim_intelligence.get("temporal_posture")
                    if isinstance(dependency_claim_intelligence.get("temporal_posture"), Mapping)
                    else {}
                )
                revalidation_state = (
                    "REVALIDATION_REQUIRED"
                    if bool(temporal_posture.get("revalidation_required"))
                    else str(temporal_posture.get("current_state") or "NOT_ESTABLISHED").strip().upper()
                )
                evidence_posture = (
                    dependency_claim_intelligence.get("evidence_posture")
                    if isinstance(dependency_claim_intelligence.get("evidence_posture"), Mapping)
                    else {}
                )
                required_coverage = evidence_posture.get("required_coverage")
                if snapshot_state != "CURRENT":
                    coverage_state = snapshot_state
                elif isinstance(required_coverage, (int, float)):
                    coverage_state = "COMPLETE" if float(required_coverage) >= 1.0 else "PARTIAL"
                elif analytics_snapshot_available or verification_available or bool(evidence_posture):
                    coverage_state = "SUPPORTED"
                else:
                    coverage_state = "NOT_REPORTED"
                dependency_health = dependency_state.get("dependency_state") or dependency_state.get("dependency_health") or snapshot_state
                dependency_state.update(
                    {
                        "verification_available": verification_available,
                        "verification_state": verification_state_value or None,
                        "verification_band": (
                            str(verification_band).strip().upper()
                            if verification_band is not None and str(verification_band).strip()
                            else None
                        ),
                        "certificate_id": certificate_id,
                        "verification_verified_at": verification_verified_at,
                        "authority_state": authority_status,
                        "revalidation_state": revalidation_state,
                        "coverage_state": coverage_state,
                        "dependency_state": dependency_health,
                        "provenance": {
                            "source_system": "CANONICAL_UCS_TRUST_PROJECTION",
                            "source_projection_version": dependency_state.get("projection_version"),
                            "snapshot_id": snapshot_id,
                            "generated_at": snapshot_generated_at,
                            "claim_state_owner": "CLAIM_OPERATIONS",
                            "verification_owner": "TVS",
                            "analytics_owner": "DAS / TPS",
                            "temporal_owner": "TEMPORAL_TRUST",
                            "authority_owner": "CLAIM_OPERATIONS",
                        },
                    }
                )

            if (
                verification_available
                or certificate_id
                or verification_state_value
                or verification_band
            ):
                verification_results.append(
                    {
                        "evidence_id": (
                            f"verification:{workspace_id}:"
                            f"{source_claim_id}:{source_version}"
                        ),
                        "canonical_evidence_id": (
                            f"verification:{workspace_id}:"
                            f"{source_claim_id}:{source_version}"
                        ),
                        "evidence_type": "verification_result",
                        "origin": "SUBSYSTEM_DERIVED",
                        "source_engine": "TVS",
                        "source_system": "TVS",
                        "workspace_id": workspace_id,
                        "claim_id": source_claim_id,
                        "source_claim_id": source_claim_id,
                        "version_number": source_version,
                        "claim_type": claim_type_value,
                        "certificate_id": certificate_id,
                        "verification_state": verification_state_value,
                        "verification_band": (
                            str(verification_band).strip().upper()
                            if verification_band is not None and str(verification_band).strip()
                            else None
                        ),
                        "snapshot_state": snapshot_state,
                        "verified_at": verification_verified_at,
                        "scope": claim_scope_payload,
                    }
                )

            projection["verification_materialized"] = bool(
                (verification_available or certificate_id) and snapshot_state == "CURRENT"
            )
            projection["verification_snapshot_available"] = bool(
                verification_available or certificate_id
            )
            existing_values = evidence.get(evidence_type)
            if isinstance(existing_values, (list, tuple)):
                evidence[evidence_type] = (
                    tuple(existing_values) + (projection,)
                )
            else:
                evidence[evidence_type] = (projection,)
            selected.append(projection)

        current_count = sum(1 for item in cross_pillar_dependency_states.values() if item.get("snapshot_state") == "CURRENT")
        stale_count = sum(1 for item in cross_pillar_dependency_states.values() if item.get("snapshot_state") == "STALE")
        missing_count = sum(1 for item in cross_pillar_dependency_states.values() if item.get("snapshot_state") == "MISSING")
        error_count = sum(1 for item in cross_pillar_dependency_states.values() if item.get("snapshot_state") == "PROJECTION_ERROR")
        unresolved_count = sum(1 for item in cross_pillar_dependency_states.values() if item.get("snapshot_state") == "UNRESOLVED")

        metadata["claim_inputs"] = tuple(selected)
        metadata["cross_pillar_claim_inputs"] = tuple(selected)
        metadata["cross_pillar_claim_count"] = len(selected)
        metadata["cross_pillar_analytics"] = cross_pillar_analytics
        metadata["cross_pillar_dependency_states"] = cross_pillar_dependency_states
        metadata["cross_pillar_dependency_summary"] = {
            "required_count": len(target_types),
            "selected_count": len(selected),
            "current_count": current_count,
            "stale_count": stale_count,
            "missing_count": missing_count,
            "projection_error_count": error_count,
            "unresolved_count": unresolved_count,
            "all_current": current_count == len(target_types),
        }

        ti_elapsed = perf_counter() - ti_started
        print(
            "[UCS DEBUG][MATERIALIZE][TI_CROSS_PILLAR_COMPLETE]",
            {
                "workspace_id": workspace_id,
                "claim_id": claim_id,
                "version_number": version_number,
                "elapsed_seconds": round(ti_elapsed, 6),
                "dependency_summary": metadata["cross_pillar_dependency_summary"],
            },
            flush=True,
        )
        ti_heartbeat_stop.set()
        ti_heartbeat_thread.join(timeout=0.25)
        ClaimMaterializationService._emit_progress(
            progress_callback,
            status="RUNNING",
            phase="cross_pillar",
            progress_percent=13,
            stage_index=2,
            stage_count=13,
            message=(
                f"Cross-pillar snapshots assembled: {current_count} current, "
                f"{stale_count} stale, {missing_count} missing"
            ),
        )
        metadata["cross_pillar_projection"] = {
            "source": "CANONICAL_UCS_CLAIM_INVENTORY",
            "claim_id": claim_id,
            "version_number": version_number,
            "selected_claim_types": tuple(
                sorted(item["claim_type"] for item in selected)
            ),
        }
        metadata["verification_results"] = tuple(verification_results)
        metadata["verification_results_enumerated"] = True
        metadata["verification_result_count"] = len(verification_results)

        # Trust Intelligence has no direct provider/Registry evidence universe.
        # Run the same deterministic Integrity Monitor over its enumerated
        # canonical lower-pillar claim/version projections instead. This scan is
        # separate from the Integrity component's evidence context and is only a
        # Transparency disclosure artifact. Empty dependency sets remain UNKNOWN.
        cross_pillar_integrity_evidence: list[dict[str, Any]] = []
        cross_pillar_integrity_provenance: list[dict[str, Any]] = []
        cross_pillar_integrity_hashes: list[dict[str, Any]] = []
        for projection in selected:
            source_claim_id = projection.get("source_claim_id") or projection.get("claim_id")
            source_version = projection.get("version_number")
            if source_claim_id is None or source_version is None:
                continue
            canonical_id = f"cross-pillar-claim:{workspace_id}:{source_claim_id}:{source_version}"
            lineage_projection = projection.get("lineage")
            lineage_projection = lineage_projection if isinstance(lineage_projection, Mapping) else {}
            claim_hash = lineage_projection.get("claim_hash")
            base = {
                "canonical_evidence_id": canonical_id,
                "evidence_id": canonical_id,
                "workspace_id": workspace_id,
                "source_claim_id": source_claim_id,
                "source_version_number": source_version,
                "claim_type": projection.get("claim_type"),
                "snapshot_id": projection.get("snapshot_id"),
                "snapshot_state": projection.get("snapshot_state"),
            }
            cross_pillar_integrity_evidence.append({
                **base,
                "evidence_hash": claim_hash,
                "provider": "UCS_CLAIM_OPERATIONS",
            })
            cross_pillar_integrity_provenance.append({
                **base,
                "provenance": {
                    "source_system": "UCS_CLAIM_OPERATIONS",
                    "source_claim_id": source_claim_id,
                    "source_version_number": source_version,
                    "snapshot_id": projection.get("snapshot_id"),
                    "snapshot_state": projection.get("snapshot_state"),
                },
            })
            if claim_hash:
                cross_pillar_integrity_hashes.append({
                    **base,
                    "hash": str(claim_hash),
                })

        transparency_integrity_scan = ClaimIntegrityMonitorV2().scan(
            workspace_id=workspace_id,
            claim_id=claim_id,
            version_number=version_number,
            claim_type=ClaimType.TRUST_INTELLIGENCE.value,
            registry_snapshot_id=None,
            # Cross-pillar source scopes have already been bounded by UCS to
            # the current workspace and selected lower-pillar claim versions.
            scope=None,
            evidence_records=cross_pillar_integrity_evidence,
            provenance_records=cross_pillar_integrity_provenance,
            hash_records=cross_pillar_integrity_hashes,
        )
        metadata["transparency_integrity_scan_available"] = bool(
            transparency_integrity_scan.get("scanned_record_count", 0)
        )
        metadata["transparency_integrity_scan_id"] = transparency_integrity_scan["scan_id"]
        metadata["transparency_integrity_scan_status"] = transparency_integrity_scan["status"]

        envelope["evidence"] = evidence
        envelope["metadata"] = metadata
        envelope["cross_pillar_claims"] = tuple(selected)
        envelope["transparency_integrity_scan"] = transparency_integrity_scan
        return envelope

    @classmethod
    def _build_trust_intelligence_input(
        cls,
        *,
        registry_context: Mapping[str, Any],
        governance_history: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        """Build bounded inputs for the claim-facing TI synthesis engine."""
        metadata = dict(registry_context.get("metadata") or {})
        selected = tuple(
            item for item in (metadata.get("cross_pillar_claim_inputs") or ())
            if isinstance(item, Mapping)
        )
        verification_results = tuple(
            item for item in (metadata.get("verification_results") or ())
            if isinstance(item, Mapping)
        )

        verification_by_claim: dict[tuple[int, int], Mapping[str, Any]] = {}
        for item in verification_results:
            key = (
                int(item.get("source_claim_id") or item.get("claim_id") or 0),
                int(item.get("version_number") or 0),
            )
            if key != (0, 0) and str(item.get("snapshot_state") or "").upper() == "CURRENT":
                verification_by_claim[key] = item

        cross_pillar_analytics = metadata.get("cross_pillar_analytics")
        cross_pillar_analytics = (
            dict(cross_pillar_analytics)
            if isinstance(cross_pillar_analytics, Mapping)
            else {}
        )

        pillar_states: dict[str, Mapping[str, Any]] = {}
        for item in selected:
            claim_type = str(item.get("claim_type") or "").upper()
            if not claim_type:
                continue
            key = (
                int(item.get("source_claim_id") or item.get("claim_id") or 0),
                int(item.get("version_number") or 0),
            )
            verification = verification_by_claim.get(key, {})
            analytics_projection = (
                cross_pillar_analytics.get(claim_type)
                or cross_pillar_analytics.get(claim_type.lower())
                or {}
            )
            analytics_projection_available = (
                bool(analytics_projection.get("available"))
                if isinstance(analytics_projection, Mapping)
                else False
            )
            pillar_states[claim_type.lower()] = {
                "claim_id": item.get("source_claim_id") or item.get("claim_id"),
                "version_number": item.get("version_number"),
                "verification_band": verification.get("verification_band"),
                "verification_state": verification.get("verification_state"),
                "claim_status": item.get("claim_status"),
                "snapshot_materialized": item.get("snapshot_materialized", False),
                "snapshot_current": item.get("snapshot_current", False),
                "snapshot_state": item.get("snapshot_state"),
                "snapshot_id": item.get("snapshot_id"),
                "snapshot_generated_at": item.get("snapshot_generated_at"),
                "analytics_materialized": bool(
                    item.get("analytics_materialized")
                    or item.get("analytics_available")
                    or analytics_projection_available
                    or (
                        isinstance(analytics_projection, Mapping)
                        and (
                            analytics_projection.get("domain_outputs")
                            or analytics_projection.get("domain_output_states")
                            or analytics_projection.get("domain_output_metadata")
                            or analytics_projection.get("analytical_coverage_ratio") is not None
                            or analytics_projection.get("analytics_version")
                        )
                    )
                ),
                "analytics_snapshot_available": bool(
                    item.get("analytics_snapshot_available")
                    or item.get("analytics_available")
                    or analytics_projection_available
                    or (
                        isinstance(analytics_projection, Mapping)
                        and (
                            analytics_projection.get("domain_outputs")
                            or analytics_projection.get("domain_output_states")
                            or analytics_projection.get("domain_output_metadata")
                        )
                    )
                ),
            }

        events: list[Mapping[str, Any] | str] = []
        supplied_history = (
            governance_history
            if isinstance(governance_history, Mapping)
            else metadata.get("governance_history")
        )
        if isinstance(supplied_history, Mapping):
            for key in (
                "audit_timeline",
                "reviews",
                "challenges",
                "disputes",
                "approvals",
            ):
                records = supplied_history.get(key)
                if isinstance(records, (list, tuple)):
                    events.extend(
                        record for record in records
                        if isinstance(record, Mapping)
                    )

        dependency_states = metadata.get("cross_pillar_dependency_states")
        dependency_summary = metadata.get("cross_pillar_dependency_summary")

        return {
            "pillar_states": pillar_states,
            "cross_pillar_dependency_states": (
                dict(dependency_states) if isinstance(dependency_states, Mapping) else {}
            ),
            "cross_pillar_dependency_summary": (
                dict(dependency_summary) if isinstance(dependency_summary, Mapping) else {}
            ),
            "events": tuple(events),
            "historical_states": tuple(
                item for item in (metadata.get("historical_states") or ())
                if isinstance(item, Mapping)
            ),
        }

    @classmethod
    def _build_trust_intelligence_elite_analytics(
        cls,
        *,
        registry_context: Mapping[str, Any] | None,
        trust_intelligence: Mapping[str, Any],
        generated_at: str,
    ) -> dict[str, Any]:
        """
        Build bounded Trust Intelligence analytical projections from the
        canonical cross-pillar dependency projection.

        This is an adapter/read-model computation only. It does not create a
        new trust score, reinterpret TVS, or infer contradictions that are not
        present in canonical state.
        """
        metadata = (
            dict(registry_context.get("metadata") or {})
            if isinstance(registry_context, Mapping)
            else {}
        )
        dependency_states = metadata.get("cross_pillar_dependency_states")
        dependency_states = (
            dict(dependency_states)
            if isinstance(dependency_states, Mapping)
            else {}
        )
        dependency_summary = metadata.get("cross_pillar_dependency_summary")
        dependency_summary = (
            dict(dependency_summary)
            if isinstance(dependency_summary, Mapping)
            else {}
        )

        claim_inputs = metadata.get("cross_pillar_claim_inputs")
        claim_inputs = (
            tuple(item for item in (claim_inputs or ()) if isinstance(item, Mapping))
            if isinstance(claim_inputs, (list, tuple))
            else ()
        )

        pillars: list[dict[str, Any]] = []
        verification_distribution: dict[str, int] = {}
        verification_state_distribution: dict[str, int] = {}
        lifecycle_distribution: dict[str, int] = {}
        snapshot_distribution: dict[str, int] = {}
        analytics_distribution: dict[str, int] = {}
        dependency_health_distribution: dict[str, int] = {}

        verification_results = metadata.get("verification_results")
        verification_results = (
            tuple(item for item in (verification_results or ()) if isinstance(item, Mapping))
            if isinstance(verification_results, (list, tuple))
            else ()
        )
        verification_by_key: dict[tuple[int, int], Mapping[str, Any]] = {}
        for result in verification_results:
            key = (
                int(result.get("source_claim_id") or result.get("claim_id") or 0),
                int(result.get("version_number") or 0),
            )
            if key != (0, 0):
                verification_by_key[key] = result

        engine_metadata = trust_intelligence.get("engine_metadata")
        engine_metadata = dict(engine_metadata) if isinstance(engine_metadata, Mapping) else {}
        historical_states = engine_metadata.get("historical_states")
        historical_states = (
            tuple(item for item in (historical_states or ()) if isinstance(item, Mapping))
            if isinstance(historical_states, (list, tuple))
            else ()
        )

        for item in claim_inputs:
            claim_type = str(item.get("claim_type") or "").strip().upper()
            if not claim_type:
                continue

            dep = dependency_states.get(claim_type) or dependency_states.get(
                claim_type.lower()
            )
            dep = dict(dep) if isinstance(dep, Mapping) else {}

            source_claim_id = int(item.get("source_claim_id") or item.get("claim_id") or 0)
            source_version = int(item.get("version_number") or 0)
            verification_result = verification_by_key.get((source_claim_id, source_version), {})

            verification_state = str(
                item.get("verification_state")
                or dep.get("verification_state")
                or verification_result.get("verification_state")
                or "NOT_REPORTED"
            ).strip().upper()
            verification_band = str(
                item.get("verification_band")
                or dep.get("verification_band")
                or verification_result.get("verification_band")
                or "NOT_REPORTED"
            ).strip().upper()
            lifecycle = str(
                item.get("claim_status")
                or dep.get("claim_status")
                or "UNKNOWN"
            ).strip().upper()
            snapshot_state = str(
                item.get("snapshot_state")
                or dep.get("snapshot_state")
                or (
                    "CURRENT"
                    if item.get("snapshot_materialized")
                    else "MISSING"
                )
            ).strip().upper()

            verification_distribution[verification_band] = (
                verification_distribution.get(verification_band, 0) + 1
            )
            lifecycle_distribution[lifecycle] = (
                lifecycle_distribution.get(lifecycle, 0) + 1
            )
            snapshot_distribution[snapshot_state] = (
                snapshot_distribution.get(snapshot_state, 0) + 1
            )
            verification_state_distribution[verification_state] = (
                verification_state_distribution.get(verification_state, 0) + 1
            )
            analytics_projection = (
                metadata.get("cross_pillar_analytics", {}).get(claim_type)
                if isinstance(metadata.get("cross_pillar_analytics"), Mapping)
                else None
            )
            analytics_state = "MATERIALIZED" if (
                item.get("analytics_materialized")
                or item.get("analytics_available")
                or dep.get("analytics_materialized")
                or dep.get("analytics_available")
                or (
                    isinstance(analytics_projection, Mapping)
                    and (
                        analytics_projection.get("available")
                        or analytics_projection.get("domain_outputs")
                        or analytics_projection.get("domain_output_states")
                        or analytics_projection.get("domain_output_metadata")
                        or analytics_projection.get("analytical_coverage_ratio") is not None
                    )
                )
            ) else "UNAVAILABLE"
            analytics_distribution[analytics_state] = analytics_distribution.get(analytics_state, 0) + 1
            dependency_health = snapshot_state
            if snapshot_state == "CURRENT":
                dependency_health = (
                    "CURRENT_VERIFIED"
                    if verification_state not in {"", "NOT_REPORTED", "UNKNOWN"}
                    else "CURRENT_UNVERIFIED"
                )
            dependency_health_distribution[dependency_health] = (
                dependency_health_distribution.get(dependency_health, 0) + 1
            )

            pillars.append(
                {
                    "claim_type": claim_type,
                    "claim_id": item.get("source_claim_id") or item.get("claim_id"),
                    "version_number": item.get("version_number"),
                    "claim_status": lifecycle,
                    "snapshot_state": snapshot_state,
                    "snapshot_materialized": bool(
                        item.get("snapshot_materialized")
                        or dep.get("snapshot_materialized")
                    ),
                    "snapshot_id": item.get("snapshot_id") or dep.get("snapshot_id"),
                    "snapshot_generated_at": item.get("snapshot_generated_at")
                    or dep.get("snapshot_generated_at"),
                    "verification_state": verification_state,
                    "verification_band": verification_band,
                    "verification_available": bool(
                        item.get("verification_available")
                        or dep.get("verification_available")
                        or verification_result.get("verification_available")
                    ),
                    "certificate_id": (
                        item.get("certificate_id")
                        or dep.get("certificate_id")
                        or verification_result.get("certificate_id")
                    ),
                    "verification_verified_at": (
                        item.get("verification_verified_at")
                        or dep.get("verification_verified_at")
                        or verification_result.get("verified_at")
                    ),
                    "analytics_materialized": bool(
                        item.get("analytics_materialized")
                        or item.get("analytics_available")
                        or dep.get("analytics_materialized")
                        or dep.get("analytics_available")
                        or (
                            isinstance(analytics_projection, Mapping)
                            and analytics_projection.get("available") is True
                        )
                    ),
                    "analytics_snapshot_available": bool(
                        item.get("analytics_snapshot_available")
                        or item.get("analytics_available")
                        or dep.get("analytics_snapshot_available")
                        or dep.get("analytics_available")
                        or (
                            isinstance(analytics_projection, Mapping)
                            and (
                                analytics_projection.get("available")
                                or analytics_projection.get("domain_outputs")
                                or analytics_projection.get("domain_output_states")
                            )
                        )
                    ),
                }
            )

        required_count = int(
            dependency_summary.get("required_count")
            or len(pillars)
            or 0
        )
        current_count = int(dependency_summary.get("current_count") or 0)
        stale_count = int(dependency_summary.get("stale_count") or 0)
        missing_count = int(dependency_summary.get("missing_count") or 0)
        projection_error_count = int(
            dependency_summary.get("projection_error_count") or 0
        )
        unresolved_count = int(
            dependency_summary.get("unresolved_count") or 0
        )

        coverage_ratio = (
            current_count / required_count if required_count else None
        )

        # Bounded topology: TI depends on each lower-pillar canonical claim
        # state. No unsupported inter-pillar causal edges are invented.
        current_trust_state = trust_intelligence.get("current_trust_state")
        trust_trend = trust_intelligence.get("trust_trend")
        generated_point = generated_at

        current_trust_state_timeline = (
            (
                {
                    "timestamp": generated_point,
                    "state": str(current_trust_state),
                    "source": "TRUST_INTELLIGENCE_CLAIM_ENGINE",
                },
            )
            if current_trust_state
            else ()
        )

        historical_trust_state_timeline = tuple(
            {
                "timestamp": (
                    item.get("timestamp")
                    or item.get("generated_at")
                    or item.get("observed_at")
                    or item.get("effective_at")
                ),
                "state": (
                    item.get("current_trust_state")
                    or item.get("trust_state")
                    or item.get("verification_band")
                    or item.get("state")
                ),
                "source": "TRUST_INTELLIGENCE_CLAIM_ENGINE_HISTORY",
            }
            for item in historical_states
            if (
                item.get("timestamp")
                or item.get("generated_at")
                or item.get("observed_at")
                or item.get("effective_at")
            )
            and (
                item.get("current_trust_state")
                or item.get("trust_state")
                or item.get("verification_band")
                or item.get("state")
            )
        )

        trust_trend_timeline = (
            (
                {
                    "timestamp": generated_point,
                    "state": str(trust_trend),
                    "source": "TRUST_INTELLIGENCE_CLAIM_ENGINE",
                },
            )
            if trust_trend
            else ()
        )

        dependency_edges = [
            {
                "source": "TRUST_INTELLIGENCE",
                "relation": "DEPENDS_ON",
                "target": pillar["claim_type"],
                "state": pillar["snapshot_state"],
                "snapshot_id": pillar["snapshot_id"],
                "details": {
                    "snapshot_state": pillar["snapshot_state"],
                    "verification_state": pillar["verification_state"],
                    "verification_band": pillar["verification_band"],
                    "certificate_id": pillar["certificate_id"],
                },
            }
            for pillar in pillars
        ]

        revalidation_edges = [
            {
                "source": "TRUST_INTELLIGENCE",
                "relation": "REQUIRES_REVALIDATION",
                "target": pillar["claim_type"],
                "state": pillar["snapshot_state"],
                "reason": pillar["snapshot_state"],
            }
            for pillar in pillars
            if pillar["snapshot_state"]
            in {"STALE", "MISSING", "PROJECTION_ERROR", "UNRESOLVED"}
        ]

        return {
            "version": "1.0",
            "basis": "CANONICAL_UCS_CROSS_PILLAR_PROJECTION",
            "generated_at": generated_at,
            "summary": {
                "required_pillars": required_count,
                "selected_pillars": len(pillars),
                "current_pillars": current_count,
                "stale_pillars": stale_count,
                "missing_pillars": missing_count,
                "projection_error_pillars": projection_error_count,
                "unresolved_pillars": unresolved_count,
                "coverage_ratio": coverage_ratio,
                "trust_state": trust_intelligence.get("current_trust_state"),
                "historical_state": trust_intelligence.get("historical_trust_state"),
                "trend": trust_intelligence.get("trust_trend"),
                "confidence": trust_intelligence.get("confidence"),
            },
            "pillars": tuple(pillars),
            "verification_band_distribution": dict(
                sorted(verification_distribution.items())
            ),
            "verification_state_distribution": dict(
                sorted(verification_state_distribution.items())
            ),
            "lifecycle_distribution": dict(
                sorted(lifecycle_distribution.items())
            ),
            "snapshot_state_distribution": dict(
                sorted(snapshot_distribution.items())
            ),
            "analytics_materialization_distribution": dict(
                sorted(analytics_distribution.items())
            ),
            "dependency_health_distribution": dict(
                sorted(dependency_health_distribution.items())
            ),
            "revalidation_scope": {
                "affected_pillars": len(revalidation_edges),
                "total_pillars": len(pillars),
                "revalidation_required": bool(revalidation_edges),
            },
            "current_trust_state_timeline": current_trust_state_timeline,
            "historical_trust_state_timeline": historical_trust_state_timeline,
            "trust_trend_timeline": trust_trend_timeline,
            "dependency_graph": {
                "nodes": tuple(
                    [
                        {
                            "id": "TRUST_INTELLIGENCE",
                            "label": "TRUST INTELLIGENCE",
                            "kind": "SYNTHESIS",
                            "state": trust_intelligence.get(
                                "current_trust_state"
                            ),
                            "details": {
                                "current_trust_state": trust_intelligence.get("current_trust_state"),
                                "historical_trust_state": trust_intelligence.get("historical_trust_state"),
                                "trust_trend": trust_intelligence.get("trust_trend"),
                                "confidence": trust_intelligence.get("confidence"),
                                "revalidation_trigger_state": trust_intelligence.get("revalidation_trigger_state"),
                            },
                        }
                    ]
                    + [
                        {
                            "id": pillar["claim_type"],
                            "label": pillar["claim_type"],
                            "kind": "PILLAR",
                            "state": pillar["claim_status"],
                            "verification_state": pillar["verification_state"],
                            "verification_band": pillar["verification_band"],
                            "details": {
                                "lifecycle": pillar["claim_status"],
                                "snapshot_state": pillar["snapshot_state"],
                                "snapshot_id": pillar["snapshot_id"],
                                "snapshot_generated_at": pillar["snapshot_generated_at"],
                                "verification_state": pillar["verification_state"],
                                "verification_band": pillar["verification_band"],
                                "certificate_id": pillar["certificate_id"],
                                "analytics_materialized": pillar["analytics_materialized"],
                            },
                        }
                        for pillar in pillars
                    ]
                ),
                "edges": tuple(dependency_edges),
            },
            "revalidation_graph": {
                "nodes": tuple(
                    {
                        "id": edge["target"],
                        "kind": "DEPENDENCY",
                        "state": edge["state"],
                    }
                    for edge in revalidation_edges
                ),
                "edges": tuple(revalidation_edges),
            },
            "analytical_families": (
                "cross_pillar_state_coverage",
                "current_vs_historical_state",
                "trust_state_transitions",
                "material_change_detection",
                "affected_claim_graph",
                "revalidation_dependency_graph",
                "evidence_freshness_coverage",
                "contribution_stability",
                "trust_state_provenance",
            ),
            "relationship_contracts": tuple(
                trust_intelligence.get("elite_relationships") or ()
            ),
            "trust_drivers": tuple(
                trust_intelligence.get("trust_drivers") or ()
            ),
            "revalidation_triggers": tuple(
                trust_intelligence.get("revalidation_triggers") or ()
            ),
            "limitations": (
                "Contradiction/consistency findings are only surfaced when "
                "the canonical reasoning/TI engine explicitly supplies them; "
                "this adapter does not infer contradictions from status labels."
            ),
        }

    @classmethod
    def _build_trust_intelligence_analytics_state(
        cls,
        *,
        analytics: AnalyticsState,
        trust_intelligence: Mapping[str, Any],
        generated_at: str,
    ) -> AnalyticsState:
        """Expose bounded TI synthesis in the canonical analytics read model.

        This is an adapter only. The claim-facing TI engine owns the synthesis;
        this method does not calculate a new trust score.
        """
        outputs = dict(analytics.domain_outputs or {})
        states = dict(analytics.domain_output_states or {})
        metadata = dict(analytics.domain_output_metadata or {})

        mapping = {
            "current_trust_state": (
                "Current Trust State",
                "STATUS",
                "status",
            ),
            "historical_trust_state": (
                "Historical Trust State",
                "STATUS",
                "status",
            ),
            "trust_trend": (
                "Trust Trend",
                "STATUS",
                "status",
            ),
            "revalidation_trigger_state": (
                "Revalidation Trigger State",
                "STATUS",
                "status",
            ),
            "confidence": (
                "Confidence",
                "STATUS",
                "status",
            ),
            "pillar_count": (
                "Pillar Count",
                "COUNT",
                "count",
            ),
            "established_pillar_count": (
                "Established Pillars",
                "COUNT",
                "count",
            ),
            "limited_pillar_count": (
                "Limited Pillars",
                "COUNT",
                "count",
            ),
            "unavailable_pillar_count": (
                "Unavailable Pillars",
                "COUNT",
                "count",
            ),
        }

        synthesis_available = (
            str(trust_intelligence.get("state") or "").strip().upper()
            == "AVAILABLE"
        )
        for key, value in trust_intelligence.items():
            if key not in mapping or value is None:
                continue
            label, unit, display_unit = mapping[key]
            outputs[key] = value
            states[key] = "COMPUTED" if synthesis_available else "UNAVAILABLE"
            metadata[key] = {
                "unit": unit,
                "display_unit": display_unit,
                "source": "TRUST_INTELLIGENCE_CLAIM_ENGINE",
                "label": label,
                "evidence_basis": (
                    "cross_pillar_claim_inputs",
                    "verification_results",
                ),
            }

        elite_analytics = trust_intelligence.get("elite_analytics")
        if isinstance(elite_analytics, Mapping):
            metadata["trust_intelligence_elite"] = dict(elite_analytics)

        computed_count = sum(
            state == "COMPUTED" for state in states.values()
        )
        unavailable_count = sum(
            state == "UNAVAILABLE" for state in states.values()
        )
        insufficient_count = sum(
            state == "INSUFFICIENT" for state in states.values()
        )
        not_applicable_count = sum(
            state == "NOT_APPLICABLE" for state in states.values()
        )
        unknown_count = sum(
            state not in {
                "COMPUTED",
                "UNAVAILABLE",
                "INSUFFICIENT",
                "NOT_APPLICABLE",
            }
            for state in states.values()
        )
        total = len(states)
        coverage = (
            computed_count / total if total else None
        )

        return replace(
            analytics,
            available=bool(outputs),
            domain_outputs=outputs,
            domain_output_states=states,
            domain_output_metadata=metadata,
            # Keep total-output denominator semantics aligned with the regular
            # DAS path. `domain_computed_count` is the computed numerator.
            domain_output_count=total,
            domain_computed_count=computed_count,
            domain_unavailable_count=unavailable_count,
            domain_insufficient_count=insufficient_count,
            domain_not_applicable_count=not_applicable_count,
            domain_unknown_count=unknown_count,
            analytical_coverage_ratio=coverage,
            domains_executed=tuple(
                list(analytics.domains_executed)
                + ["TRUST_INTELLIGENCE_CLAIM_SYNTHESIS"]
            ),
            analytics_version=analytics.analytics_version or "TI-CLAIM-1.0",
            generated_at=generated_at,
        )

    @classmethod
    def _build_canonical_evidence_context(
        cls,
        *,
        registry_context: Any,
        eligibility: ClaimEvidenceEligibilityResult,
        claim_id: int,
        version_number: int,
        claim_type: ClaimType,
        generated_at: str,
        requirement_profile: Any = None,
        claim_scope: Any = None,
        source_metric_inventory: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build one authoritative post-eligibility Evidence Registry projection.

        Plane B evidence state is the observed Registry/eligibility population.
        It must never inherit denominators from the narrower TPS/TVS/DAS engine
        projections. The projection deliberately contains counts, requirement
        state, quality/provenance and bounded identifiers only. Raw evidence
        payloads remain in Evidence Registry.
        """
        if isinstance(registry_context, Mapping):
            envelope = dict(registry_context)
        else:
            envelope = {}

        counts = dict(getattr(eligibility, "counts", {}) or {})
        metadata = dict(getattr(eligibility, "metadata", {}) or {})
        profile = dict(envelope.get("evidence_profile") or {})

        registered = int(
            counts.get("registered",
                len(getattr(eligibility, "records", ()) or ()))
            or 0
        )
        mapped = int(counts.get("mapped", 0) or 0)
        eligible = int(counts.get("eligible", 0) or 0)
        mapped_excluded = int(
            counts.get("mapped_excluded", max(0, mapped - eligible)) or 0
        )
        unmapped = int(
            counts.get("unmapped", max(0, registered - mapped)) or 0
        )
        excluded = int(counts.get("excluded", mapped_excluded) or 0)
        non_eligible_or_unmapped = int(
            counts.get("non_eligible_or_unmapped", mapped_excluded + unmapped) or 0
        )

        claim_evidence = getattr(eligibility, "claim_evidence", {}) or {}
        eligible_evidence = getattr(eligibility, "eligible_evidence", {}) or {}

        def canonical_type_counts(buckets: Mapping[str, Any]) -> dict[str, int]:
            object_ids_by_type: dict[str, set[str]] = {}
            for raw_type, values in buckets.items():
                if not isinstance(values, (list, tuple, set)):
                    continue
                canonical_type = canonical_evidence_type(raw_type)
                if not canonical_type:
                    continue
                seen_ids = object_ids_by_type.setdefault(canonical_type, set())
                for record in values:
                    evidence_id = cls._read_evidence_value(
                        record, "canonical_evidence_id", "evidence_id", "id", "external_id", default=None
                    )
                    # Stable IDs deduplicate singular/plural/legacy aliases. If
                    # Registry supplied no ID, preserve a distinct object count
                    # rather than silently merging unrelated records.
                    stable_id = str(evidence_id).strip() if evidence_id is not None and str(evidence_id).strip() else f"__object__:{id(record)}"
                    seen_ids.add(stable_id)
            return {key: len(values) for key, values in sorted(object_ids_by_type.items())}

        claim_type_counts = canonical_type_counts(claim_evidence)
        eligible_type_counts = canonical_type_counts(eligible_evidence)

        coverage = metadata.get("coverage")
        if not isinstance(coverage, Mapping):
            coverage = profile.get("coverage") if isinstance(profile.get("coverage"), Mapping) else {}
        requirement_status = metadata.get("requirement_status")
        if not isinstance(requirement_status, Mapping):
            requirement_status = profile.get("requirement_status") if isinstance(profile.get("requirement_status"), Mapping) else {}
        missing_required = tuple(
            metadata.get("missing_required", ())
            or profile.get("missing_required", ())
            or ()
        )
        conflicts = tuple(
            metadata.get("conflicts", ())
            or profile.get("conflicts", ())
            or ()
        )
        # Materialize requirement-level source-metric alternatives from the same
        # claim-scoped inventory used by analytics. The producer reads the exact
        # claim profile and never infers equivalence from a native metric name.
        alternative_projection = build_requirement_metric_alternatives(
            claim_type=claim_type,
            requirement_profile=requirement_profile,
            requirement_status=requirement_status,
            source_metric_inventory=source_metric_inventory,
            claim_scope=claim_scope,
            missing_required=missing_required,
        )
        requirement_status = alternative_projection.get("requirement_status", requirement_status)
        alternative_summary = alternative_projection.get("summary", {})

        providers = metadata.get("providers")
        if not providers:
            providers = profile.get("providers", ())
        if isinstance(providers, Mapping):
            providers = tuple(str(k) for k in providers.keys())
        else:
            providers = tuple(str(v) for v in (providers or ()) if str(v).strip())

        observed_scope = envelope.get("observed_scope")
        if not isinstance(observed_scope, Mapping):
            observed_scope = {}
        observed_scope = dict(observed_scope)
        observed_scope.setdefault("source_count", len(set(providers)))
        observed_scope.setdefault("generated_at", generated_at)
        observed_scope["evidence_count"] = int(getattr(eligibility, "eligible_count", eligible) or eligible)
        observed_scope.setdefault("resolution_status", "OBSERVED" if eligible else "UNOBSERVED")

        # Small, auditable dependency manifest. Only canonical IDs are retained;
        # no payloads or full record objects cross the UCS persistence boundary.
        manifest: dict[str, Any] = {}
        for bucket_name, bucket in (
            ("mapped", claim_evidence),
            ("eligible", eligible_evidence),
        ):
            ids: list[str] = []
            for values in bucket.values():
                if not isinstance(values, (list, tuple, set)):
                    continue
                for record in values:
                    evidence_id = cls._read_evidence_value(
                        record,
                        "canonical_evidence_id",
                        "evidence_id",
                        "id",
                        "external_id",
                        default=None,
                    )
                    if evidence_id is not None and str(evidence_id).strip():
                        ids.append(str(evidence_id).strip())
            # Keep the first 500 IDs for forensic traceability; counts remain
            # authoritative even when the manifest is deliberately bounded.
            unique_ids = tuple(dict.fromkeys(ids))
            manifest[f"{bucket_name}_evidence_ids"] = list(unique_ids[:500])
            manifest[f"{bucket_name}_evidence_id_count"] = len(unique_ids)
        manifest["registered_object_count"] = registered
        manifest["mapped_count"] = mapped
        manifest["eligible_count"] = eligible
        manifest["mapped_excluded_count"] = mapped_excluded
        manifest["unmapped_count"] = unmapped

        evidence_profile = dict(profile)
        source_provenance = envelope.get("provenance") or {}
        if not isinstance(source_provenance, Mapping):
            source_provenance = {}
        # Keep the Registry's own context-generation timestamp distinct from the
        # TTL evidence-projection timestamp. The Evidence Registry read service
        # currently emits this timestamp as provenance.generated_at_utc; prefer
        # explicit registry_generated_at fields when a producer supplies them,
        # then use that Registry-owned context timestamp as the compatibility
        # fallback. Never substitute TTL generated_at or per-record registered_at.
        registry_generated_at = (
            profile.get("registry_generated_at")
            or envelope.get("registry_generated_at")
            or source_provenance.get("registry_generated_at")
            or source_provenance.get("generated_at_utc")
        )
        # Remove record-level structures before handing the canonical projection
        # to UCS. Those structures are useful to Eligibility and the engine
        # projections but have no place in the durable snapshot.
        for key in (
            "claim_evidence_by_type",
            "eligible_evidence_by_type",
            "excluded_evidence_by_type",
            "records",
            "evidence",
        ):
            evidence_profile.pop(key, None)
        evidence_profile.update(
            {
                "claim_scoped": True,
                "total_objects": registered,
                "registered_object_count": registered,
                "observed_object_count": registered,
                "evidence_count": registered,
                "total_records": registered,
                "mapped_count": mapped,
                "eligible_count": eligible,
                "mapped_excluded_count": mapped_excluded,
                "unmapped_count": unmapped,
                "non_eligible_or_unmapped_count": non_eligible_or_unmapped,
                "excluded_count": excluded,
                "generated_at": generated_at,
                "registry_generated_at": registry_generated_at,
                "evidence_types": sorted(claim_type_counts.keys()),
                "evidence_type_count": len(claim_type_counts),
                "evidence_type_counts": claim_type_counts,
                "eligible_evidence_type_counts": eligible_type_counts,
                "eligible_evidence_count": eligible,
                "eligible_evidence_types": sorted(eligible_type_counts.keys()),
                "providers": sorted(dict.fromkeys(providers)),
                "provider_count": len(set(providers)),
                "required_evidence_types": tuple(metadata.get("required_evidence_types", profile.get("required_evidence_types", ())) or ()),
                "required_requirement_count": int(counts.get("required_requirements", metadata.get("required_requirement_count", 0)) or 0),
                "mapped_required_requirement_count": int(
                    counts.get("mapped_required_requirements", metadata.get("mapped_required_requirement_count", 0)) or 0
                ),
                "matched_required_requirement_count": max(
                    int(counts.get("required_requirements", metadata.get("required_requirement_count", 0)) or 0)
                    - int(counts.get("missing_required_requirements", len(missing_required)) or 0),
                    0,
                ),
                "missing_required_requirement_count": int(
                    counts.get("missing_required_requirements", len(missing_required))
                    or 0
                ),
                "missing_required": list(missing_required),
                "requirement_status": dict(requirement_status),
                "requirement_metric_alternative_summary": dict(alternative_summary) if isinstance(alternative_summary, Mapping) else {},
                "conflicts": list(conflicts),
                "conflict_count": int(metadata.get("conflict_count", len(conflicts)) or len(conflicts)),
            }
        )
        required_count = int(evidence_profile.get("required_requirement_count", 0) or 0)
        missing_required_count = min(
            required_count,
            max(int(evidence_profile.get("missing_required_requirement_count", 0) or 0), 0),
        )
        matched_required_count = max(required_count - missing_required_count, 0)
        mapped_required_count = min(
            required_count,
            max(int(evidence_profile.get("mapped_required_requirement_count", 0) or 0), 0),
        )
        required_coverage = (matched_required_count / required_count) if required_count > 0 else None
        requirement_mapping_coverage = (mapped_required_count / required_count) if required_count > 0 else None
        object_coverage = (eligible / registered) if registered > 0 else None
        mapped_coverage = (mapped / registered) if registered > 0 else None
        coverage_class_source = coverage if isinstance(coverage, Mapping) else {}
        class_coverage = coverage_class_source.get("evidence_class_coverage_ratio")
        eligible_class_coverage = coverage_class_source.get("eligible_evidence_class_coverage_ratio")
        observed_required_class_count = coverage_class_source.get("observed_required_evidence_class_count")
        eligible_required_class_count = coverage_class_source.get("eligible_required_evidence_class_count")
        required_class_count = coverage_class_source.get("required_evidence_class_count")
        evidence_profile["coverage"] = {
            **dict(coverage),
            "requirement_mapping_coverage_ratio": requirement_mapping_coverage,
            "required_evidence_coverage_ratio": required_coverage,
            "object_coverage_ratio": object_coverage,
            "eligible_object_coverage_ratio": object_coverage,
            "mapped_object_coverage_ratio": mapped_coverage,
            "evidence_class_coverage_ratio": class_coverage,
            "eligible_evidence_class_coverage_ratio": eligible_class_coverage,
            "observed_required_evidence_class_count": observed_required_class_count,
            "eligible_required_evidence_class_count": eligible_required_class_count,
            "required_evidence_class_count": required_class_count,
            "basis": "registered=claim-scoped Registry objects; mapped=objects mapped to at least one canonical requirement; eligible=objects crossing downstream eligibility; requirement mapping coverage=required concepts with a mapped representation / active required concepts; required evidence coverage=required concepts with eligible supporting evidence / active required concepts; class coverage is based on governed semantic requirement resolution, not raw Registry class-name equality.",
            "denominators": {
                "registered_objects": registered,
                "mapped_objects": mapped,
                "eligible_objects": eligible,
                "required_requirements": required_count,
                "required_evidence_classes": required_class_count,
                "observed_required_evidence_classes": observed_required_class_count,
                "eligible_required_evidence_classes": eligible_required_class_count,
            },
        }
        evidence_profile["mapped_required_requirement_count"] = mapped_required_count
        evidence_profile["requirement_mapping_coverage_ratio"] = requirement_mapping_coverage
        evidence_profile["matched_required_requirement_count"] = matched_required_count
        evidence_profile["missing_required_requirement_count"] = missing_required_count
        evidence_profile["required_evidence_coverage_ratio"] = required_coverage
        evidence_profile["coverage_ratio"] = required_coverage
        evidence_profile["object_coverage_ratio"] = object_coverage
        evidence_profile["eligible_object_coverage_ratio"] = object_coverage
        evidence_profile["evidence_class_coverage_ratio"] = class_coverage
        evidence_profile["population_invariants"] = {
            "registered_equals_mapped_plus_unmapped": (
                registered == mapped + unmapped
            ),
            "mapped_equals_eligible_plus_mapped_excluded": (
                mapped == eligible + mapped_excluded
            ),
        }

        return {
            # The snapshot generation time is distinct from source-reported
            # event/report timestamps. ClaimService hydrates this canonical field.
            "generated_at": generated_at,
            "registry_generated_at": registry_generated_at,
            "workspace_id": int(envelope.get("workspace_id") or 0),
            "claim_id": claim_id,
            "version_number": version_number,
            "claim_type": claim_type.value,
            "source_snapshot_id": envelope.get("source_snapshot_id") or envelope.get("snapshot_id"),
            "evidence": {},
            "evidence_profile": evidence_profile,
            "observed_scope": dict(observed_scope),
            "provenance": dict(envelope.get("provenance") or {}),
            "coverage_context": dict(envelope.get("coverage_context") or {}),
            "freshness_context": dict(envelope.get("freshness_context") or {}),
            "reconciliation_context": dict(envelope.get("reconciliation_context") or {}),
            "metadata": {
                **dict(envelope.get("metadata") or {}),
                "canonical_evidence_projection_version": "2.0",
                "dependency_manifest": manifest,
                "registered_object_count": registered,
                "mapped_count": mapped,
                "eligible_count": eligible,
                "mapped_excluded_count": mapped_excluded,
                "unmapped_count": unmapped,
                "claim_id": claim_id,
                "version_number": version_number,
            },
        }

    @staticmethod
    def _build_engine_registry_context(
        *,
        registry_context: Any,
        eligibility: ClaimEvidenceEligibilityResult,
        include_mapped_evidence: bool = False,
        generated_at: str | None = None,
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

        # TVS receives the exact eligible claim-scoped evidence universe.
        # Keep the flattened record list explicit so the verification layer
        # never has to reinterpret mapped-but-excluded evidence as eligible.
        eligible_evidence_records: list[Any] = []
        for values in eligibility.eligible_evidence.values():
            if isinstance(values, (list, tuple, set)):
                eligible_evidence_records.extend(values)
        envelope["eligible_evidence_records"] = tuple(
            eligible_evidence_records
        )

        # Optional source metrics need a separate TVS support channel. They are
        # intentionally not added to eligible_evidence_records or claim evidence:
        # an in-scope metric can lack an ordinary UCS requirement match while
        # still being eligible for the separately governed, positive-only bonus.
        # The TVS scorer independently enforces exact approved mapping, mapping
        # version/fingerprint, target type, claim applicability, finite value,
        # quantity dimension, and scope. Out-of-scope or unresolved metrics fail
        # closed here and can never enter this channel.
        source_metric_support_records: list[Any] = []
        for record in eligibility.records:
            record_type = canonical_evidence_type(getattr(record, "evidence_type", None))
            metadata = getattr(record, "metadata", {}) or {}
            if record_type != "SOURCE_METRIC" or not isinstance(metadata, Mapping):
                continue
            if metadata.get("source_metric_scope_eligible") is not True:
                continue
            supplemental_metadata = dict(metadata)
            supplemental_metadata["source_metric_scoring_channel"] = "OPTIONAL_SUPPORTING_METRIC"
            source_metric_support_records.append(replace(record, metadata=supplemental_metadata))
        envelope["source_metric_support_records"] = tuple(source_metric_support_records)

        envelope["evidence"] = dict(
            eligibility.claim_evidence
            if include_mapped_evidence
            else eligibility.eligible_evidence
        )

        # This helper is used by both verification and engine projection paths.
        # Do not reference the Financial-only local variable created later in
        # ``materialize``; that variable is out of scope here and caused the
        # NameError that aborted Claim #37 materialization at registry_projections.
        # Preserve only the raw counts already attached to the claim-scoped
        # eligibility metadata. No new evidence is admitted by this step.
        raw_evidence_type_counts = eligibility.metadata.get(
            "raw_evidence_type_counts", {}
        )
        financial_raw_type_counts: dict[str, Any] = (
            dict(raw_evidence_type_counts)
            if isinstance(raw_evidence_type_counts, Mapping)
            else {}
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

        # Promote explicitly supplied Registry provenance/state metadata. No
        # quality, tier, freshness, or reconciliation score is inferred here.
        registry_provenance = envelope.get("provenance")
        if isinstance(registry_provenance, Mapping):
            for target, aliases in (
                ("evidence_quality", ("evidence_quality", "quality_status", "quality")),
                ("primary_tier", ("primary_tier",)),
                ("freshness_status", ("freshness_status", "freshness")),
                ("reconciliation_status", ("reconciliation_status", "reconciliation")),
                ("generated_at", ("generated_at_utc", "generated_at")),
            ):
                if profile.get(target) is not None:
                    continue
                for alias in aliases:
                    value = registry_provenance.get(alias)
                    if value is not None:
                        profile[target] = value
                        break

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
                # Engine projection remains claim-mapped only. The explicit
                # registered_object_count preserves the larger Registry
                # denominator for Plane-B coverage semantics without widening
                # TPS/DAS/TVS input populations.
                "total_objects": mapped_count,
                "evidence_count": mapped_count,
                "total_records": mapped_count,
                "registered_object_count": int(
                    eligibility.counts.get("registered", len(eligibility.records)) or 0
                ),
                "mapped_count": mapped_count,
                "eligible_count": eligible_count,
                "mapped_excluded_count": eligibility.counts.get("mapped_excluded", 0),
                "unmapped_count": eligibility.counts.get("unmapped", 0),
                "non_eligible_or_unmapped_count": eligibility.counts.get("non_eligible_or_unmapped", 0),
                "excluded_count": eligibility.counts["excluded"],
                "generated_at": generated_at,
                "evidence_types": list(claim_evidence_types),
                "evidence_type_count": len(claim_evidence_types),
                "evidence_type_counts": dict(claim_evidence_type_counts),
                "eligible_evidence_count": eligible_count,
                "mapped_excluded_evidence_count": eligibility.counts.get("mapped_excluded", 0),
                "unmapped_evidence_count": eligibility.counts.get("unmapped", 0),
                "eligible_evidence_types": list(eligible_types),
                "eligible_evidence_type_counts": dict(eligible_type_counts),
                "providers": list(eligible_sources),
                "provider_count": len(eligible_sources),
                "independent_source_count": eligibility.metadata.get(
                    "independent_source_count"
                ),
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
                "mapping_contract_version": eligibility.metadata.get(
                    "mapping_contract_version"
                ),
                "raw_evidence_type_counts": {
                    **dict(eligibility.metadata.get("raw_evidence_type_counts", {}) or {}),
                    **financial_raw_type_counts,
                },
                "semantic_evidence_type_counts": dict(
                    eligibility.metadata.get("semantic_evidence_type_counts", {})
                ),
                "field_mapping": dict(
                    eligibility.metadata.get("field_mapping", {})
                ),
                "limitations": tuple(
                    eligibility.metadata.get("limitations", ()) or ()
                ),
                "conflict_count": int(
                    eligibility.metadata.get("conflict_count", 0) or 0
                ),
                "required_evidence_types": list(
                    eligibility.metadata.get("required_evidence_types", ())
                ),
                "observed_required_evidence_class_count": int(
                    eligibility.metadata.get("coverage", {}).get(
                        "observed_required_evidence_class_count", 0
                    )
                    if isinstance(eligibility.metadata.get("coverage", {}), Mapping)
                    else 0
                ),
                "eligible_required_evidence_class_count": int(
                    eligibility.metadata.get("coverage", {}).get(
                        "eligible_required_evidence_class_count", 0
                    )
                    if isinstance(eligibility.metadata.get("coverage", {}), Mapping)
                    else 0
                ),
                "required_evidence_class_count": int(
                    eligibility.metadata.get("coverage", {}).get(
                        "required_evidence_class_count", 0
                    )
                    if isinstance(eligibility.metadata.get("coverage", {}), Mapping)
                    else 0
                ),
                "eligible_evidence_class_coverage_ratio": (
                    eligibility.metadata.get("coverage", {}).get(
                        "eligible_evidence_class_coverage_ratio"
                    )
                    if isinstance(eligibility.metadata.get("coverage", {}), Mapping)
                    else None
                ),
                "requirement_status": dict(
                    eligibility.metadata.get("requirement_status", {})
                ),
                "eligible_evidence_by_type": dict(
                    eligibility.metadata.get("eligible_evidence_by_type", {})
                ),
                "missing_required": list(
                    eligibility.missing_required_requirements
                ),
                "evidence_capabilities": list(
                    evidence_capabilities
                ),
                "evidence_provenance": dict(
                    registry_context.get("provenance", {})
                    if isinstance(registry_context.get("provenance"), Mapping)
                    else {}
                ),
            }
        )

        required_count = eligibility.counts["required_requirements"]
        mapped_required = int(eligibility.counts.get("mapped_required_requirements", 0) or 0)
        missing_count = eligibility.counts["missing_required_requirements"]
        matched_required = max(required_count - missing_count, 0)
        requirement_mapping_coverage = mapped_required / required_count if required_count > 0 else None

        # This is requirement-presence coverage, not a fabricated object-level
        # ratio. Preserve the basis in the payload so consumers can distinguish
        # it from a registry-computed object coverage metric.
        profile["required_requirement_count"] = required_count
        profile["mapped_required_requirement_count"] = mapped_required
        profile["requirement_mapping_coverage_ratio"] = requirement_mapping_coverage
        profile["matched_required_requirement_count"] = matched_required
        profile["missing_required_requirement_count"] = missing_count
        coverage_meta = eligibility.metadata.get("coverage", {})
        if not isinstance(coverage_meta, Mapping):
            coverage_meta = {}
        profile["coverage_ratio"] = (
            matched_required / required_count
            if required_count > 0
            else None
        )
        profile["requirement_mapping_coverage_ratio"] = requirement_mapping_coverage
        profile["object_coverage_ratio"] = coverage_meta.get("object_coverage_ratio")
        profile["evidence_class_coverage_ratio"] = coverage_meta.get("evidence_class_coverage_ratio")
        profile["eligible_evidence_class_coverage_ratio"] = coverage_meta.get(
            "eligible_evidence_class_coverage_ratio"
        )
        profile["observed_required_evidence_class_count"] = coverage_meta.get(
            "observed_required_evidence_class_count", 0
        )
        profile["eligible_required_evidence_class_count"] = coverage_meta.get(
            "eligible_required_evidence_class_count", 0
        )
        profile["required_evidence_class_count"] = coverage_meta.get(
            "required_evidence_class_count", 0
        )
        profile["eligible_required_evidence_class_count"] = coverage_meta.get(
            "eligible_required_evidence_class_count", 0
        )
        profile["required_evidence_class_count"] = coverage_meta.get(
            "required_evidence_class_count", 0
        )
        profile["required_evidence_coverage_ratio"] = coverage_meta.get(
            "required_evidence_coverage_ratio",
            profile["coverage_ratio"],
        )
        profile["coverage"] = {
            "coverage_ratio": profile["coverage_ratio"],
            "requirement_mapping_coverage_ratio": profile["requirement_mapping_coverage_ratio"],
            "object_coverage_ratio": profile["object_coverage_ratio"],
            "evidence_class_coverage_ratio": profile["evidence_class_coverage_ratio"],
            "eligible_evidence_class_coverage_ratio": profile["eligible_evidence_class_coverage_ratio"],
            "observed_required_evidence_class_count": profile["observed_required_evidence_class_count"],
            "eligible_required_evidence_class_count": profile["eligible_required_evidence_class_count"],
            "required_evidence_class_count": profile["required_evidence_class_count"],
            "required_evidence_coverage_ratio": profile["required_evidence_coverage_ratio"],
            "detail_mapping": eligibility.metadata.get("coverage", {}).get("detail_mapping")
            if isinstance(eligibility.metadata.get("coverage", {}), Mapping)
            else None,
            "basis": "CLAIM_SCOPED_REGISTRY_RECONCILIATION",
        }

        envelope["evidence_profile"] = profile

        metadata = dict(envelope.get("metadata") or {})
        observed_scope_context = envelope.get("observed_scope")
        observed_scope_context = dict(observed_scope_context) if isinstance(observed_scope_context, Mapping) else {}
        institutional_environment_context = {
            "environments": tuple(observed_scope_context.get("institutional_source_environments") or ()),
            "source_labels": tuple(observed_scope_context.get("institutional_source_environment_labels") or ()),
            "counts": dict(observed_scope_context.get("institutional_source_environment_counts") or {}),
            "unknown_count": int(observed_scope_context.get("institutional_source_environment_unknown_count", 0) or 0),
            "institutional_source_object_count": int(observed_scope_context.get("institutional_source_object_count", 0) or 0),
            "institutional_source_evidence_count": int(observed_scope_context.get("institutional_source_evidence_count", 0) or 0),
            "institutional_source_raw_evidence_count": int(observed_scope_context.get("institutional_source_raw_evidence_count", 0) or 0),
            "institutional_source_metric_count": int(observed_scope_context.get("institutional_source_metric_count", 0) or 0),
            "mixed_environments": bool(observed_scope_context.get("mixed_institutional_source_environments", False)),
            "state": str(observed_scope_context.get("institutional_source_environment_state") or "NOT_OBSERVED"),
            "classification_version": "1.0",
            "meaning": "Observed source deployment environment metadata only; not an authority or claim-sufficiency verdict.",
        }
        metadata["institutional_source_environment_context"] = institutional_environment_context
        # This helper is static, so catalog lineage must come from the
        # server-owned eligibility result rather than an instance reference or
        # an untrusted descriptor carried by the Registry envelope.
        catalog_descriptor = eligibility.metadata.get("source_native_mapping_catalog")
        metadata.pop("source_native_mapping_catalog_state", None)
        if isinstance(catalog_descriptor, Mapping):
            metadata["source_native_mapping_catalog"] = dict(catalog_descriptor)
        else:
            # Fail closed: never promote envelope-supplied catalog details when
            # the eligibility resolver did not provide an authoritative descriptor.
            metadata.pop("source_native_mapping_catalog", None)
            metadata["source_native_mapping_catalog_state"] = (
                "NOT_PROVIDED_BY_ELIGIBILITY_RESOLVER"
            )
        environment_warnings = list(envelope.get("warnings") or ())
        if institutional_environment_context["mixed_environments"]:
            environment_warnings.append("INSTITUTIONAL_SOURCE_ENVIRONMENT_MIXED")
        elif institutional_environment_context["unknown_count"]:
            environment_warnings.append("INSTITUTIONAL_SOURCE_ENVIRONMENT_UNKNOWN")
        envelope["warnings"] = tuple(dict.fromkeys(str(item) for item in environment_warnings))
        metadata.update(
            {
                "claim_evidence_eligibility": {
                    "registered": eligibility.counts["registered"],
                    "eligible": eligibility.counts["eligible"],
                    "excluded": eligibility.counts["excluded"],
                    "required_requirements": eligibility.counts["required_requirements"],
                    "missing_required_requirements": eligibility.missing_required_requirements,
                    "claim_scoped": True,
                    "source_native_contract_version": eligibility.metadata.get("source_native_contract_version"),
                    "source_native_mapping_catalog": eligibility.metadata.get("source_native_mapping_catalog"),
                    "source_native_mapping_decisions": eligibility.metadata.get("source_native_mapping_decisions", ()),
                    "required_evidence_types": eligibility.metadata.get(
                        "required_evidence_types", ()
                    ),
                    "requirement_status": eligibility.metadata.get(
                        "requirement_status", {}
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


    @classmethod
    def _repair_findings(
        cls,
        *,
        claim_type: ClaimType,
        base: ClaimFindingsState,
        evidence: Any,
        performance: Any,
        verification: Any,
        governance_metadata: Mapping[str, Any],
        generated_at: str,
    ) -> ClaimFindingsState:
        """Return deterministic, claim-specific findings without cross-pillar leakage."""
        explicit = governance_metadata.get("findings") if isinstance(governance_metadata, Mapping) else None
        if isinstance(explicit, Mapping):
            key_findings = tuple(str(v) for v in explicit.get("key_findings", ()) or ())
            strengths = tuple(str(v) for v in explicit.get("strengths", ()) or ())
            weaknesses = tuple(str(v) for v in explicit.get("weaknesses", ()) or ())
            risks = tuple(str(v) for v in explicit.get("observed_risks", ()) or ())
            controls = tuple(str(v) for v in explicit.get("observed_controls", ()) or ())
            recs = tuple(str(v) for v in explicit.get("recommendations", ()) or ())
            verdict = explicit.get("institutional_verdict") or explicit.get("verdict")
            confidence = explicit.get("confidence")
        else:
            key_findings = tuple(base.key_findings)
            strengths = tuple(base.strengths)
            weaknesses = tuple(base.weaknesses)
            risks = tuple(base.observed_risks)
            controls = tuple(base.observed_controls)
            recs = tuple(base.recommendations)
            verdict = base.institutional_verdict
            confidence = base.confidence

        if evidence.evidence_count:
            key_findings += (
                f"{evidence.evidence_count:,} claim-scoped evidence objects are materialized across {evidence.evidence_type_count} evidence classes.",
            )
        if evidence.missing_required:
            weaknesses += (
                "Required evidence remains missing: " + ", ".join(str(v).replace("_", " ") for v in evidence.missing_required),
            )

        if claim_type == ClaimType.TRADING and performance.available:
            if performance.trade_count is not None:
                key_findings += (f"TPS materialized performance for {performance.trade_count:,} trades.",)
            if performance.net_profit is not None:
                strengths += (f"Net profit is {performance.net_profit:,.2f} in the supplied claim scope.",)
            if performance.profit_factor is not None and performance.profit_factor > 1:
                strengths += (f"Profit factor is {performance.profit_factor:.2f}.",)
            if performance.max_drawdown is not None and performance.max_drawdown > 0:
                risks += (f"Observed maximum drawdown is {performance.max_drawdown:,.2f}.",)
        elif claim_type == ClaimType.RISK and performance.available and performance.max_drawdown is not None:
            risks += (f"Observed maximum drawdown is {performance.max_drawdown:,.2f}.",)
        elif claim_type == ClaimType.FINANCIAL and performance.available and performance.net_profit is not None:
            key_findings += (f"Canonical performance state reports net profit of {performance.net_profit:,.2f} within the claim scope.",)
        elif claim_type == ClaimType.TRUST_INTELLIGENCE:
            # TI must not convert raw TPS metrics into a second trading finding.
            pass

        if verification.available:
            state = str(verification.verification_state or "").upper()
            band = str(verification.verification_band or "").upper()
            if state in {"INCONCLUSIVE", "BLOCKED", "CONTEXT_INCOMPLETE"} or band in {"LIMITED", "INSUFFICIENT", "INCONCLUSIVE"}:
                verdict = verdict or "SUPPORTED WITH LIMITATIONS"
                risks += (f"TVS reports verification state {verification.verification_state or verification.verification_band}.",)
            else:
                verdict = verdict or "SUPPORTED"
        elif verdict is None:
            verdict = "INSUFFICIENT EVIDENCE" if evidence.missing_required else "MATERIALIZED · VERIFICATION PENDING"

        return ClaimFindingsState(
            institutional_verdict=verdict,
            key_findings=tuple(dict.fromkeys(key_findings)),
            strengths=tuple(dict.fromkeys(strengths)),
            weaknesses=tuple(dict.fromkeys(weaknesses)),
            observed_risks=tuple(dict.fromkeys(risks)),
            observed_controls=tuple(dict.fromkeys(controls)),
            confidence=confidence,
            recommendations=tuple(dict.fromkeys(recs)),
            generated_at=generated_at,
        )

    @classmethod
    def _repair_relationships(
        cls,
        *,
        claim: Any,
        claim_type: ClaimType,
        evidence: Any,
        verification: Any,
        generated_at: str,
    ) -> RelationshipState:
        specification = getattr(claim, "specification", None)
        consumers = getattr(getattr(specification, "consumers", None), "intended_consumers", ()) or ()
        requirements = getattr(getattr(specification, "evidence_requirements", None), "requirements", ()) or ()
        depends_on = tuple({
            str(getattr(getattr(req, "evidence_type", None), "value", getattr(req, "evidence_type", ""))).upper()
            for req in requirements
            if getattr(req, "evidence_type", None)
        })
        supports: list[Mapping[str, Any]] = [
            {"domain": "Evidence Registry", "evidence_objects": evidence.evidence_count, "evidence_classes": evidence.evidence_type_count, "snapshot_id": evidence.registry_snapshot_id},
            {"domain": "TVS", "available": verification.available, "certificate_id": verification.certificate_id},
        ]
        if claim_type in cls.TPS_REQUIRED_CLAIM_TYPES:
            supports.insert(1, {"domain": "TPS", "available": True})
        return RelationshipState(
            supports=tuple(supports),
            consumed_by=tuple(str(v) for v in consumers if v),
            depends_on=depends_on,
            related_claims=(),
            verification_certificate=verification.certificate_id,
            capital_assessment=None,
            generated_at=generated_at,
        )

    @classmethod
    def _repair_trust_intelligence(
        cls,
        *,
        claim_type: ClaimType,
        base: Mapping[str, Any],
        analytics: AnalyticsState,
        evidence: Any,
        performance: Any,
        verification: Any,
        findings: ClaimFindingsState,
        generated_at: str,
    ) -> Mapping[str, Any]:
        result = dict(base or {})
        result["claim_type"] = claim_type.value
        result["generated_at"] = generated_at
        result["evidence_state"] = {
            "objects": evidence.evidence_count,
            "classes": evidence.evidence_type_count,
            "coverage_ratio": evidence.coverage_ratio,
            "missing_required": tuple(evidence.missing_required),
        }
        result["verification_state"] = {
            "available": verification.available,
            "band": verification.verification_band,
            "state": verification.verification_state,
        }
        # Performance state is included only where that claim contract declares TPS applicability.
        if claim_type in cls.TPS_REQUIRED_CLAIM_TYPES:
            result["performance_state"] = {
                "available": performance.available,
                "net_profit": performance.net_profit,
                "max_drawdown": performance.max_drawdown,
                "performance_band": performance.performance_band,
            }
        else:
            result.pop("performance_state", None)
        result["analytics_state"] = {
            "available": analytics.available,
            "domain_output_count": analytics.domain_output_count,
            "domain_computed_count": analytics.domain_computed_count,
            "domain_output_states": dict(analytics.domain_output_states),
        }
        result["institutional_signals"] = {
            "verdict": findings.institutional_verdict,
            "key_findings": findings.key_findings,
            "observed_risks": findings.observed_risks,
        }
        return result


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
            evidence_type = canonical_evidence_type(
                getattr(
                    requirement,
                    "evidence_type",
                    "",
                )
            )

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
            requirement_origins = {
                str(
                    getattr(
                        getattr(requirement, "origin", None),
                        "value",
                        getattr(requirement, "origin", ""),
                    )
                    or ""
                ).strip().upper()
                for requirement in requirements
            }

            is_cross_pillar_requirement = "CROSS_PILLAR" in requirement_origins
            capability = (
                CROSS_PILLAR_CLAIM_CAPABILITIES.get(evidence_type)
                if is_cross_pillar_requirement
                else EVIDENCE_CAPABILITIES.get(evidence_type)
            )

            if capability is None:
                continue

            # Eligibility stores evidence under semantic collection keys
            # (e.g. trades, executions, orders, positions), while the
            # requirement catalog uses evidence-class names (e.g. TRADE,
            # EXECUTION, ORDER, POSITION). Resolve both forms canonically
            # before declaring the capability unavailable.
            observed_items = ()

            expected_key = storage_collection_key(evidence_type)

            for key, values in claim_evidence_by_type.items():
                normalized_key = storage_collection_key(str(key))
                if normalized_key == expected_key:
                    observed_items = values
                    break

            observed_count = len(observed_items)

            eligible_items = ()
            for key, values in eligible_by_type.items():
                normalized_key = storage_collection_key(str(key))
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

            # Eligibility keeps compact match counts for all evaluated records,
            # including unmapped rows whose per-record wrappers were released.
            # This preserves the original capability count without rebuilding
            # a second record list or retaining unnecessary detail objects.
            matching_record_count = int(
                (getattr(eligibility, "metadata", {}) or {}).get(
                    "record_match_counts", {}
                ).get(str(evidence_type).upper(), 0)
            )

            source_claim_versions: list[tuple[Any, Any]] = []
            snapshot_materialized_count = 0
            analytics_materialized_count = 0
            verification_materialized_count = 0

            if is_cross_pillar_requirement:
                for item in observed_items:
                    if not isinstance(item, Mapping):
                        continue
                    source_claim_versions.append(
                        (
                            item.get("source_claim_id", item.get("claim_id")),
                            item.get("version_number"),
                        )
                    )
                    if bool(item.get("snapshot_materialized")):
                        snapshot_materialized_count += 1
                    if bool(item.get("analytics_materialized")):
                        analytics_materialized_count += 1
                    if bool(item.get("verification_materialized")):
                        verification_materialized_count += 1

            capabilities.append(
                {
                    "evidence_type": evidence_type,
                    "state": state,
                    "observed_count": observed_count,
                    "eligible_count": eligible_count_for_type,
                    "requirement_levels": levels,
                    "roles": roles,
                    "origin": (
                        "CROSS_PILLAR"
                        if is_cross_pillar_requirement
                        else "REGISTRY_OR_PROVIDER"
                    ),
                    "capability_class": (
                        "CANONICAL_CLAIM_STATE"
                        if is_cross_pillar_requirement
                        else "EVIDENCE_CLASS"
                    ),
                    "establishes": capability.establishes,
                    "derived_outputs": capability.derived_outputs,
                    "processing_domain": capability.processing_domain,
                    "downstream_domains": capability.downstream_domains,
                    "minimum_inputs": capability.minimum_inputs,
                    "notes": capability.notes,
                    "source_claim_versions": tuple(source_claim_versions),
                    "snapshot_materialized_count": snapshot_materialized_count,
                    "analytics_materialized_count": analytics_materialized_count,
                    "verification_materialized_count": verification_materialized_count,
                    "matching_record_count": matching_record_count,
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
