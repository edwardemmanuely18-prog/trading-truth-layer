
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
from typing import Any

from app.services.evidence_contract_v2.registry import build_evidence_inventory

from .models import (
    PerformanceContext,
    PerformanceCoverageState,
    PerformanceDataState,
    PerformanceEvidenceProfile,
    PerformanceLimitation,
    PerformanceScope,
)


class PerformanceContextError(ValueError):
    """Raised when the TPS input context is structurally invalid."""


def _field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _sequence(value: Any) -> tuple[Any, ...]:
    if value is None:
        return ()
    if isinstance(value, tuple):
        return value
    if isinstance(value, list):
        return tuple(value)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return tuple(value)
    raise PerformanceContextError(
        f"Evidence collection must be a sequence, got {type(value)!r}."
    )


def _unique(values: Sequence[Any]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []

    for value in values:
        if value is None:
            continue
        value = str(value).strip()
        if value and value not in seen:
            seen.add(value)
            result.append(value)

    return tuple(result)


def _infer_time(
    objects: Sequence[Any],
    names: Sequence[str],
    *,
    latest: bool = False,
) -> datetime | None:
    values: list[datetime] = []

    for obj in objects:
        for name in names:
            value = _field(obj, name)
            if isinstance(value, datetime):
                parsed = value
            elif isinstance(value, date):
                parsed = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
            elif isinstance(value, str):
                try:
                    parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
                except ValueError:
                    continue
            else:
                continue
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            else:
                parsed = parsed.astimezone(timezone.utc)
            values.append(parsed)

    if not values:
        return None

    return max(values) if latest else min(values)


def _build_profile(
    context: PerformanceContext,
) -> PerformanceEvidenceProfile:
    trading = context.trading_objects()
    market = context.market_objects()
    account = context.account_financial_objects()
    financial = context.financial_infrastructure_objects()

    calculation_objects = (
        *trading, *market, *account, *financial,
        *context.supplementary_evidence_objects(),
        *context.time_series_observations,
    )
    mapped_source_ids = {
        str(_field(obj, "source_evidence_id"))
        for obj in calculation_objects
        if _field(obj, "source_evidence_id") is not None
        and isinstance(_field(obj, "metadata"), Mapping)
        and isinstance(_field(_field(obj, "metadata"), "source_native_projection"), Mapping)
    }
    inventory_only_objects = tuple(
        obj for obj in context.source_native_inventory()
        if str(_field(obj, "canonical_evidence_id") or _field(obj, "evidence_id") or _field(obj, "id") or "") not in mapped_source_ids
    )
    all_objects = (*calculation_objects, *inventory_only_objects)
    semantic_inventory = build_evidence_inventory({"evidence": {
        "trades": context.trades, "orders": context.orders, "executions": context.executions, "deals": context.deals, "positions": context.positions,
        "symbols": context.symbols, "prices": context.prices, "quotes": context.quotes, "market_data": context.market_data,
        "balances": context.balances, "equities": context.equities, "margins": context.margins, "buying_power": context.buying_power,
        "cash_balances": context.cash_balances, "cash_transfers": context.cash_transfers, "funding_events": context.funding_events,
        "settlement_instructions": context.settlement_instructions, "settlement_confirmations": context.settlement_confirmations, "custody_holdings": context.custody_holdings, "corporate_actions": context.corporate_actions, "bank_statements": context.bank_statements, "letters_of_credit": context.letters_of_credit, "bank_guarantees": context.bank_guarantees, "collateral": context.collateral, "payments": context.payments,
        "deposits": context.deposits, "withdrawals": context.withdrawals, "activities": context.activities, "history": context.history, "dividend_income": context.dividend_income, "fee_commissions": context.fee_commissions, "adjustments": context.adjustments, "accounts": context.accounts, "instruments": context.instruments, "gateway": context.gateway, "sessions": context.sessions, "authentications": context.authentications, "endpoints": context.endpoints, "connections": context.connections,
        "institutional_source_records": context.institutional_source_records,
        "time_series_observations": context.time_series_observations,
        "source_metrics": context.source_metrics,
        "unmapped_source_evidence": context.unmapped_source_evidence,
    }})

    providers = _unique(
        _field(obj, "provider_name")
        or _field(obj, "provider")
        or _field(obj, "source_system")
        for obj in all_objects
    )

    evidence_types = _unique(
        _field(obj, "evidence_type")
        or _field(obj, "type")
        or obj.__class__.__name__
        for obj in all_objects
    )

    state = (
        PerformanceDataState.UNAVAILABLE
        if not all_objects
        else PerformanceDataState.AVAILABLE
    )

    configured_coverage = context.evidence_profile.coverage_state
    if configured_coverage != PerformanceCoverageState.UNKNOWN:
        coverage_state = configured_coverage
    elif context.scope.period_start and context.scope.period_end:
        coverage_state = PerformanceCoverageState.PARTIAL
    else:
        coverage_state = PerformanceCoverageState.UNKNOWN

    coverage_start = context.evidence_profile.coverage_start
    coverage_end = context.evidence_profile.coverage_end

    if coverage_start is None:
        coverage_start = _infer_time(
            all_objects,
            (
                "opened_at",
                "created_at",
                "trade_time",
                "execution_time",
                "deal_time",
                "snapshot_time",
                "event_time",
                "observation_time",
                "observed_at",
                "valuation_time",
                "measurement_time",
                "period_start",
                "period_end",
                "source_native_observed_at",
                "source_native_period_start",
                "source_native_period_end",
                "timestamp",
            ),
        )

    if coverage_end is None:
        coverage_end = _infer_time(
            all_objects,
            (
                "closed_at",
                "updated_at",
                "trade_time",
                "execution_time",
                "deal_time",
                "snapshot_time",
                "event_time",
                "observation_time",
                "observed_at",
                "valuation_time",
                "measurement_time",
                "period_end",
                "source_native_observed_at",
                "source_native_period_end",
                "timestamp",
            ),
            latest=True,
        )

    return PerformanceEvidenceProfile(
        state=state,
        total_objects=len(all_objects),
        trading_objects=len(trading),
        market_objects=len(market),
        account_financial_objects=len(account),
        financial_infrastructure_objects=len(financial),
        providers=providers,
        evidence_types=evidence_types,
        evidence_type_counts=semantic_inventory.get("evidence_type_counts", {}),
        observed_field_counts=semantic_inventory.get("field_presence", {}),
        semantic_catalog_version=semantic_inventory.get("catalog_version"),
        coverage_state=coverage_state,
        coverage_start=coverage_start,
        coverage_end=coverage_end,
        reconciliation_state=context.evidence_profile.reconciliation_state,
        freshness_state=context.evidence_profile.freshness_state,
        registry_snapshot_id=context.evidence_profile.registry_snapshot_id,
        limitations=context.evidence_profile.limitations,
        metadata=dict(context.evidence_profile.metadata),
    )


def build_performance_context(
    *,
    scope: PerformanceScope,
    evidence: Mapping[str, Sequence[Any]],
    evidence_profile: PerformanceEvidenceProfile | None = None,
    reconciliation_context: Mapping[str, Any] | None = None,
    coverage_context: Mapping[str, Any] | None = None,
    freshness_context: Mapping[str, Any] | None = None,
    warnings=(),
    limitations: Sequence[PerformanceLimitation] = (),
    metadata: Mapping[str, Any] | None = None,
    normalized_calculation_context: Any | None = None,
) -> PerformanceContext:
    """
    Construct the semantic TPS context from already-resolved canonical evidence.

    The function intentionally has no provider, database, or registry-query
    logic. Those remain upstream responsibilities.
    """

    context = PerformanceContext(
        scope=scope,

        trades=_sequence(evidence.get("trades")),
        orders=_sequence(evidence.get("orders")),
        executions=_sequence(evidence.get("executions")),
        deals=_sequence(evidence.get("deals")),
        positions=_sequence(evidence.get("positions")),
        deposits=_sequence(evidence.get("deposits")), withdrawals=_sequence(evidence.get("withdrawals")), activities=_sequence(evidence.get("activities")), history=_sequence(evidence.get("history")), dividend_income=_sequence(evidence.get("dividend_income")), fee_commissions=_sequence(evidence.get("fee_commissions")), adjustments=_sequence(evidence.get("adjustments")), accounts=_sequence(evidence.get("accounts")), instruments=_sequence(evidence.get("instruments")), gateway=_sequence(evidence.get("gateway")), sessions=_sequence(evidence.get("sessions")), authentications=_sequence(evidence.get("authentications")), endpoints=_sequence(evidence.get("endpoints")), connections=_sequence(evidence.get("connections")),

        symbols=_sequence(evidence.get("symbols")),
        prices=_sequence(evidence.get("prices")),
        quotes=_sequence(evidence.get("quotes")),
        market_data=_sequence(evidence.get("market_data")),

        balances=_sequence(evidence.get("balances")),
        equities=_sequence(evidence.get("equities")),
        margins=_sequence(evidence.get("margins")),
        buying_power=_sequence(evidence.get("buying_power")),

        cash_balances=_sequence(evidence.get("cash_balances")),
        cash_transfers=_sequence(evidence.get("cash_transfers")),
        funding_events=_sequence(evidence.get("funding_events")),
        settlement_instructions=_sequence(
            evidence.get("settlement_instructions")
        ),
        settlement_confirmations=_sequence(
            evidence.get("settlement_confirmations")
        ),
        custody_holdings=_sequence(evidence.get("custody_holdings")),
        corporate_actions=_sequence(evidence.get("corporate_actions")),
        bank_statements=_sequence(evidence.get("bank_statements")),
        letters_of_credit=_sequence(evidence.get("letters_of_credit")),
        bank_guarantees=_sequence(evidence.get("bank_guarantees")),
        collateral=_sequence(evidence.get("collateral")),
        payments=_sequence(evidence.get("payments")),
        time_series_observations=_sequence(evidence.get("time_series_observations")),
        institutional_source_records=_sequence(evidence.get("institutional_source_records")),
        source_metrics=_sequence(evidence.get("source_metrics")),
        unmapped_source_evidence=_sequence(evidence.get("unmapped_source_evidence")),

        evidence_profile=evidence_profile
        or PerformanceEvidenceProfile(),

        reconciliation_context=reconciliation_context or {},
        coverage_context=coverage_context or {},
        freshness_context=freshness_context or {},

        warnings=tuple(warnings),
        limitations=tuple(limitations),

        metadata=dict(metadata or {}),
        normalized_calculation_context=normalized_calculation_context,
    )

    context.evidence_profile = _build_profile(context)
    validate_performance_context(context)

    return context


def validate_performance_context(
    context: PerformanceContext,
) -> None:
    if context is None:
        raise PerformanceContextError(
            "PerformanceContext cannot be None."
        )

    if context.scope is None:
        raise PerformanceContextError(
            "PerformanceContext.scope is required."
        )

    if context.scope.workspace_id <= 0:
        raise PerformanceContextError(
            "PerformanceScope.workspace_id must be positive."
        )

    if (
        context.scope.period_start is not None
        and context.scope.period_end is not None
        and context.scope.period_start > context.scope.period_end
    ):
        raise PerformanceContextError(
            "PerformanceScope.period_start cannot be after period_end."
        )

    collections = (
        "trades",
        "orders",
        "executions",
        "deals",
        "positions",
        "symbols",
        "prices",
        "quotes",
        "market_data",
        "balances",
        "equities",
        "margins",
        "buying_power",
        "cash_balances",
        "cash_transfers",
        "funding_events",
        "settlement_instructions",
        "settlement_confirmations",
        "custody_holdings",
        "corporate_actions",
        "bank_statements",
        "letters_of_credit",
        "bank_guarantees",
        "collateral",
        "payments",
        "time_series_observations",
        "institutional_source_records",
        "source_metrics",
        "unmapped_source_evidence",
    )

    for name in collections:
        if getattr(context, name) is None:
            raise PerformanceContextError(
                f"PerformanceContext.{name} cannot be None."
            )
