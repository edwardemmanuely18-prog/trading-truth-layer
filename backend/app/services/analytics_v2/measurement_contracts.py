"""Canonical TPS/DAS measurement metadata for analytical outputs.

This registry describes units and value-shape semantics for known owner/key
contracts only. It never guesses a currency denomination or derives a measurement
from the observed value. Producer-owned numeric values remain unchanged.
"""
from __future__ import annotations

from typing import Any, Mapping
import re


def _spec(unit: str, display_unit: str, **extra: Any) -> dict[str, Any]:
    return {"unit": unit, "display_unit": display_unit, **extra}


# Values in these DAS outputs are proportions in [0, 1]. Scaling is only for
# presentation; persisted source values remain unchanged.
_RATE_KEYS = frozenset({
    "account_context_completeness", "access_authority_coverage",
    "account_control_coverage", "account_identity_evidence_coverage",
    "activity_class_coverage", "activity_consistency", "analytical_coverage",
    "audit_coverage", "audit_integrity_coverage", "authenticated_session_ratio",
    "authentication_access_coverage", "authentication_account_concordance",
    "broker_provider_verification_coverage", "compliance_control_surface_coverage",
    "compliance_evidence_completeness", "control_completeness", "control_consistency",
    "control_coverage", "control_perimeter_coverage", "cross_pillar_coverage",
    "dependency_analytics_version_alignment", "dependency_lifecycle_coverage",
    "dependency_materialization_coverage", "dependency_scope_alignment",
    "disclosure_completeness", "excluded_evidence_rate", "financial_evidence_coverage",
    "funding_evidence_coverage", "identity_consistency", "identity_evidence_coverage",
    "infrastructure_evidence_coverage", "operational_activity_monitoring_coverage",
    "operational_environment_coverage", "provenance_coverage",
    "provenance_hash_alignment_coverage", "provider_attribution_coverage",
    "required_pillar_coverage", "session_authentication_coverage", "source_attribution_coverage",
    "system_control_evidence_coverage", "traceability", "tvs_verification_breadth",
    "compliance_evidence_breadth", "hash_coverage", "supporting_pillar_coverage",
    "price_validation", "pillar_coverage_profile",
    "verification_coverage", "evidence_class_coverage", "evidence_coverage",
    "financial_analytics_coverage", "governance_analytics_coverage", "identity_analytics_coverage",
    "risk_analytics_coverage", "trading_analytics_coverage",
    "evidence_hash_coverage", "evidence_integrity_coverage", "evidence_provenance_coverage",
    "evidence_record_coverage", "evidence_source_attribution_coverage",
    "governance_record_coverage", "integrity_clear_record_coverage",
    "integrity_control_coverage", "transaction_completion_rate",
})

# Dimensionless ratios/multiples. In particular, leverage is a multiple, not a
# percentage, so values are shown with the multiplication sign and are not scaled.
_RATIO_KEYS = frozenset({
    "leverage", "leverage_utilization", "leverage_series", "capital_efficiency",
    "capital_to_exposure_series", "margin_stress", "margin_stress_series",
    "margin_utilization", "margin_utilization_series", "exposure_utilization",
    "exposure_utilization_series", "position_concentration", "concentration_series",
    "net_to_gross_exposure_ratio", "long_exposure_ratio", "short_exposure_ratio",
    "net_exposure_ratio", "gross_to_net_exposure_ratio", "margin_level_ratio",
    "concentration", "top_n_exposure_concentration", "relative_spread",
    "bid_ask_quality", "position_turnover", "capital_return_basis",
    "order_to_trade_conversion",
})

_COUNT_KEYS = frozenset({
    "balance_observation_count", "cash_balance_observation_count", "critical_verification_exception_count",
    "deposit_count", "evidence_record_count", "evidence_source_diversity_count", "funding_activity_count",
    "governed_activity_count", "integrity_alerts", "integrity_critical_alerts",
    "integrity_high_severity_alerts", "integrity_warning_alerts", "material_gap_count",
    "open_position_count", "session_count", "transparency_audit_event_count", "verification_gap_count",
    "verified_required_pillar_count", "withdrawal_count", "distinct_source_count",
    "critical_alert_count", "high_severity_alert_count", "warning_count", "event_count",
    "position_count", "account_count", "provider_count", "review_count", "reference_count",
    "evidence_availability", "compliance_source_diversity", "claim_count", "execution_count",
    "external_validation_count", "order_count", "symbol_count", "verification_result_count",
    "reputation_independent_source_count", "reputation_source_diversity_count",
    "verification_band_profile", "evidence_composition_profile",
})

_CURRENCY_KEYS = frozenset({
    "balance", "balance_change", "balance_series", "buying_power", "available_buying_power",
    "cash", "cash_balance", "cash_balance_series", "cash_flow", "capital_base_series",
    "deposit_amount", "funding_amount", "funding_flow_series", "gross_deposits", "gross_exposure",
    "gross_exposure_series", "gross_profit", "gross_loss", "gross_withdrawals", "liabilities",
    "margin", "margin_used", "margin_headroom", "margin_series", "margin_headroom_series",
    "symbol_exposure_composition", "max_position_exposure", "median_position_exposure",
    "exposure", "position_size_dispersion",
    "net_exposure", "net_exposure_series", "net_funding_flow", "net_income", "revenue",
    "starting_capital_anchor", "unrealized_pnl", "mark_to_market", "equity", "equity_curve",
    "position_exposure_series", "exposure_series", "available_margin", "free_margin",
    "margin_available", "net_profit", "total_balance", "total_equity", "account_balance",
    "assets", "capital_trajectory", "position_size_distribution", "latest_balance",
})

_DURATION_KEYS = frozenset({"drawdown_duration", "recovery_duration", "holding_duration", "time_in_drawdown", "time_to_recover"})
_PRICE_DELTA_KEYS = frozenset({"spread"})
_BASIS_POINT_KEYS = frozenset({"spread_bps"})
_DURATION_MS_KEYS = frozenset({"execution_latency_ms", "latency_ms", "response_time_ms"})

# These descriptors are aligned to the TPS output measurement registry.
# Exact owner/key semantics are authoritative for units and value shape; explicit
# source denomination, methodology and lineage remain source-owned. No fallback
# invents a monetary denomination.
_TPS_RATE_KEYS = frozenset({
    "capital_return", "win_rate", "loss_rate", "fill_rate", "unfilled_rate",
    "partial_fill_rate", "cancellation_rate", "rejection_rate", "fill_quality",
    "price_validation", "order_execution_conversion", "execution_trade_conversion",
    "deal_trade_conversion", "lifecycle_completeness", "trade_lifecycle_completeness",
    "relative_performance", "bid_ask_quality", "equity_growth",
})
_TPS_RATIO_KEYS = frozenset({
    "profit_factor", "payoff_ratio", "order_to_trade_conversion", "position_turnover",
    "position_concentration", "exposure_utilization", "execution_consistency", "sharpe",
    "sortino", "recovery_factor",
})
_TPS_COUNT_KEYS = frozenset({
    "trade_count", "order_count", "execution_count", "deal_count", "open_position_count",
    "symbol_count", "winning_trades", "losing_trades",
})
_TPS_CURRENCY_KEYS = frozenset({
    "net_profit", "gross_profit", "gross_loss", "expectancy", "average_win", "average_loss",
    "max_drawdown", "drawdown", "gross_exposure", "net_exposure", "unrealized_pnl",
    "latest_balance", "latest_equity", "latest_buying_power", "latest_margin",
    "latest_cash_balance", "execution_cost", "total_commission", "total_fees", "mark_to_market",
})
_TPS_DURATION_KEYS = frozenset({"trade_duration", "holding_duration", "order_lifecycle_duration", "quote_freshness"})
_TPS_PRICE_DELTA_KEYS = frozenset({"slippage", "spread", "spread_at_execution", "execution_price_context", "execution_price_comparison", "execution_context"})
_TPS_PRICE_QUOTE_KEYS = frozenset({"average_execution_price", "valuation_reference"})
_TPS_RETURN_STDDEV_KEYS = frozenset({"market_volatility", "volatility", "return_stability"})
_TPS_STRUCTURED_KEYS = frozenset({
    "execution_distribution", "fill_distribution", "pnl_distribution", "p_and_l_distribution",
    "symbol_performance", "symbol_attribution", "strategy_performance", "strategy_attribution",
    "equity_curve", "equity_return_series", "periodic_returns", "benchmark_context",
})

# Exact structured-output contracts copied from the TPS producer registry.
# These units describe payload semantics; monetary series/compositions retain
# reporting-currency denomination only when the source explicitly supplies it.
_TPS_SPECIAL_SPECS = {
    "market_timing_context": _spec(
        "SCORE", "score", quantity_kind="SOURCE_DEFINED_SCORE",
        measurement_dimension="SCORE",
    ),
    "benchmark_context": _spec(
        "BENCHMARK_CONTEXT", "Benchmark context", quantity_kind="STRUCTURED_OUTPUT",
        measurement_dimension="STRUCTURE",
    ),
    "fill_distribution": _spec(
        "FILL_DISTRIBUTION", "Fill distribution", quantity_kind="STRUCTURED_DISTRIBUTION",
        measurement_dimension="STRUCTURE",
    ),
    "pnl_distribution": _spec(
        "CURRENCY_SERIES_SUMMARY", "Currency series summary", quantity_kind="MONETARY_SERIES_SUMMARY",
        measurement_dimension="STRUCTURE", currency_source="reporting_currency",
    ),
    "p_and_l_distribution": _spec(
        "CURRENCY_SERIES_SUMMARY", "Currency series summary", quantity_kind="MONETARY_SERIES_SUMMARY",
        measurement_dimension="STRUCTURE", currency_source="reporting_currency",
    ),
    "symbol_performance": _spec(
        "CURRENCY_BY_SYMBOL", "Currency by symbol", quantity_kind="MONETARY_COMPOSITION",
        measurement_dimension="STRUCTURE", currency_source="reporting_currency",
    ),
    "symbol_attribution": _spec(
        "CURRENCY_BY_SYMBOL", "Currency by symbol", quantity_kind="MONETARY_COMPOSITION",
        measurement_dimension="STRUCTURE", currency_source="reporting_currency",
    ),
    "strategy_performance": _spec(
        "CURRENCY_BY_STRATEGY", "Currency by strategy", quantity_kind="MONETARY_COMPOSITION",
        measurement_dimension="STRUCTURE", currency_source="reporting_currency",
    ),
    "strategy_attribution": _spec(
        "CURRENCY_BY_STRATEGY", "Currency by strategy", quantity_kind="MONETARY_COMPOSITION",
        measurement_dimension="STRUCTURE", currency_source="reporting_currency",
    ),
    "equity_return_series": _spec(
        "RETURN_SERIES_SUMMARY", "Return series summary", quantity_kind="RETURN_SERIES_SUMMARY",
        measurement_dimension="RETURN",
    ),
    "equity_curve": _spec(
        "CURRENCY_SERIES", "Currency series", quantity_kind="MONETARY_SERIES",
        measurement_dimension="CURRENCY", currency_source="reporting_currency",
    ),
    "periodic_returns": _spec(
        "RATE_SERIES", "Return rate series", quantity_kind="RETURN_SERIES",
        measurement_dimension="RATE",
    ),
    "data_sufficiency": _spec(
        "DIAGNOSTIC_STATE", "Diagnostic state", quantity_kind="DIAGNOSTIC_STATE",
        measurement_dimension="STATE",
    ),
    "analytical_sufficiency": _spec(
        "DIAGNOSTIC_STATE", "Diagnostic state", quantity_kind="DIAGNOSTIC_STATE",
        measurement_dimension="STATE",
    ),
}

# DAS outputs that have a governed shape/state/text meaning but are not scalar
# numeric measurements. Keeping these explicit prevents broad suffix rules from
# misclassifying graph/profile/state outputs as scalar series.
_DAS_GRAPH_KEYS = frozenset({
    "compliance_control_graph", "due_diligence_dependency_graph",
    "identity_relationship_graph", "integrity_control_graph",
    "reputation_relationship_graph", "transparency_visibility_graph",
})
_DAS_STRUCTURED_KEYS = frozenset({
    "account_context", "account_scope", "accounts", "authority", "external_validation", "ownership",
    "subjects", "governance_activity_mix", "governance_evidence_composition",
    "symbol_concentration", "compliance_control_coverage_profile",
    "compliance_evidence_class_profile", "endpoint_availability_profile", "gateway_connectivity_timeline",
    "governance_control_surface_profile", "governance_coverage_profile", "integrity_alert_severity_profile",
    "reputation_evidence_coverage_profile", "reputation_signal_composition_profile", "reputation_source_profile",
    "reputation_temporal_profile", "session_authentication_timeline", "transparency_audit_source_profile",
    "transparency_evidence_composition_profile", "transparency_traceability_profile",
})
_DAS_STATE_KEYS = frozenset({
    "consistency", "governance_evidence_consistency", "account_operating_state", "approval_state",
    "audit_evidence_state", "audit_source_verification_state", "authentication_state", "challenge_state",
    "control_evidence_state", "decision_state", "dispute_state", "gateway_status",
    "governance_reconciliation_state", "policy_evidence_state",
    "reputation_independence_state", "reputation_review_requirement_state", "review_state",
    "sync_state", "workflow_state",
})
_DAS_STATUS_KEYS = frozenset({
    "diligence_completeness_state", "institutional_diligence_verdict", "lowest_tvs_verification_band",
    "primary_dd_risk_driver", "tvs_verification_quality",
})
_DAS_TEXT_KEYS = frozenset({"institutional_diligence_interpretation"})
_DAS_SCORE_KEYS = frozenset({"counterparty_score"})
_DAS_STATUS_SET_KEYS = frozenset({"verdict_blocking_conditions"})

# The DAS producer contains explicit measurement_map entries for these outputs.
# Their payloads may be structured profiles, but the unit describes the declared
# constituent measure and must not be overwritten by a generic *_profile fallback.
_DAS_OUTPUT_SPECIAL_SPECS = {
    "compliance_control_coverage_profile": _spec(
        "RATE", "%", quantity_kind="RATE_PROFILE", measurement_dimension="RATE",
    ),
    "compliance_evidence_class_profile": _spec(
        "COUNT", "count", quantity_kind="COUNT_PROFILE", measurement_dimension="COUNT",
    ),
    "endpoint_availability_profile": _spec(
        "RATE", "%", quantity_kind="RATE_PROFILE", measurement_dimension="RATE",
    ),
    "governance_coverage_profile": _spec(
        "RATE", "ratio", quantity_kind="RATE_PROFILE", measurement_dimension="RATE",
    ),
    "identity_consistency": _spec(
        "STATUS", "status", quantity_kind="CATEGORICAL_STATUS", measurement_dimension="STATE",
    ),
    "integrity_alert_severity_profile": _spec(
        "COUNT", "count", quantity_kind="COUNT_PROFILE", measurement_dimension="COUNT",
    ),
    "integrity_scan_status": _spec(
        "STATUS", "status", quantity_kind="CATEGORICAL_STATUS", measurement_dimension="STATE",
    ),
    "reputation_evidence_coverage_profile": _spec(
        "CATEGORY", "category", quantity_kind="CATEGORY_PROFILE", measurement_dimension="STRUCTURE",
    ),
    "reputation_signal_composition_profile": _spec(
        "COUNT", "count", quantity_kind="COUNT_PROFILE", measurement_dimension="COUNT",
    ),
    "reputation_source_profile": _spec(
        "SOURCE", "source", quantity_kind="SOURCE_PROFILE", measurement_dimension="STRUCTURE",
    ),
    "reputation_temporal_profile": _spec(
        "OBSERVATION", "observation", quantity_kind="OBSERVATION_PROFILE", measurement_dimension="STRUCTURE",
    ),
    "transparency_audit_source_profile": _spec(
        "COUNT", "count", quantity_kind="COUNT_PROFILE", measurement_dimension="COUNT",
    ),
    "transparency_evidence_composition_profile": _spec(
        "COUNT", "count", quantity_kind="COUNT_PROFILE", measurement_dimension="COUNT",
    ),
    "transparency_traceability_profile": _spec(
        "RATE", "%", quantity_kind="RATE_PROFILE", measurement_dimension="RATE",
    ),
}

_CURRENCY_BEARING_UNITS = frozenset({
    "CURRENCY", "CURRENCY_SERIES", "CURRENCY_SERIES_SUMMARY",
    "CURRENCY_BY_SYMBOL", "CURRENCY_BY_STRATEGY",
})

_UNKNOWN = {"", "UNKNOWN", "NOT ESTABLISHED", "UNIT NOT ESTABLISHED", "UNKNOWN UNIT", "N/A", "NA", "NONE", "NULL", "UNDEFINED", "NOT SUPPLIED", "UNSPECIFIED", "UNSPECIFIED UNIT"}
_MEASUREMENT_CONTAINERS = (
    "measurement_metadata", "measurementMetadata", "measurement_contract", "measurementContract",
    "unit_metadata", "unitMetadata", "measurement", "measure", "unit_details", "unitDetails",
    "units", "unit", "display_unit", "displayUnit", "unit_symbol", "unitSymbol",
    "metadata", "output_metadata", "outputMetadata", "measurement_spec", "measurementSpec",
    "unit_descriptor", "unitDescriptor", "descriptor", "descriptor_metadata", "descriptorMetadata",
    "spec", "normalization", "currency_normalization", "currencyNormalization",
    "currency_metadata", "currencyMetadata", "currency", "denomination", "denomination_metadata",
    "denominationMetadata", "unit_spec", "unitSpec", "unit_definition", "unitDefinition",
    "measurement_definition", "measurementDefinition", "output_unit_metadata", "outputUnitMetadata",
    "unit_contract", "unitContract", "metric_measurement", "metricMeasurement",
)
_MEASUREMENT_FIELDS = (
    "unit", "display_unit", "unit_label", "unit_symbol", "measure_unit",
    "quantity_kind", "measurement_dimension", "denomination", "currency_code",
    "currency", "currency_source", "display_scale", "precision", "decimal_places",
    "display_precision", "display_format", "value_format", "number_format",
    "unit_consistent", "methodology_consistent", "methodology", "calculation_basis",
    "methodology_version", "calculation_version", "evidence_basis",
)
_TEXT_FIELDS = {
    "unit", "display_unit", "unit_label", "unit_symbol", "measure_unit",
    "quantity_kind", "measurement_dimension", "denomination", "currency_code",
    "currency", "currency_source", "display_format", "value_format", "number_format",
}
_ALIASES = {
    "unit": ("unit", "canonical_unit", "canonicalUnit", "measurement_unit", "measurementUnit", "unit_code", "unitCode", "unit_kind", "unitKind", "unit_type", "unitType", "uom", "uom_code", "unit_name", "unitName", "type", "kind", "code"),
    "display_unit": ("display_unit", "displayUnit", "display_symbol", "displaySymbol", "unit_symbol", "unitSymbol", "symbol", "display", "short_label", "shortLabel", "abbreviation", "abbr", "suffix"),
    "unit_label": ("unit_label", "display_name", "label", "name"),
    "unit_symbol": ("unit_symbol", "unitSymbol", "display_symbol", "displaySymbol", "symbol", "suffix"),
    "measure_unit": ("measure_unit", "measurement_unit", "unit_name"),
    "quantity_kind": ("quantity_kind", "quantityKind", "measure_kind", "measureKind", "kind"),
    "measurement_dimension": ("measurement_dimension", "measurementDimension", "dimension"),
    # Generic reporting_currency is handled separately below so it only becomes
    # a denomination for monetary outputs. It must not relabel rates/ratios.
    "denomination": ("denomination", "iso_currency_code", "isoCurrencyCode", "currency_code", "currencyCode", "reporting_currency_code", "reportingCurrencyCode", "account_currency", "accountCurrency", "account_currency_code", "accountCurrencyCode", "base_currency", "baseCurrency", "quote_currency", "quoteCurrency"),
    "currency_code": ("currency_code", "currencyCode", "iso_currency_code", "isoCurrencyCode", "reporting_currency_code", "reportingCurrencyCode", "account_currency_code", "accountCurrencyCode", "account_currency", "accountCurrency", "base_currency", "baseCurrency", "quote_currency", "quoteCurrency", "currency", "denomination"),
    "currency": ("currency", "currency_code", "account_currency", "account_currency_code", "denomination"),
    "currency_source": ("currency_source", "denomination_source"),
    "display_scale": ("display_scale", "displayScale", "scale"),
    "precision": ("precision", "decimal_places", "decimalPlaces", "display_precision", "displayPrecision"),
    "decimal_places": ("decimal_places", "decimalPlaces", "precision", "display_precision", "displayPrecision"),
    "display_precision": ("display_precision", "displayPrecision", "precision", "decimal_places", "decimalPlaces"),
    "display_format": ("display_format", "value_format", "number_format", "format"),
    "value_format": ("value_format", "display_format", "number_format", "format"),
    "number_format": ("number_format", "display_format", "value_format", "format"),
    "unit_consistent": ("unit_consistent",),
    "methodology_consistent": ("methodology_consistent",),
    "methodology": ("methodology", "calculation_method", "method"),
    "calculation_basis": ("calculation_basis", "methodology", "calculation_method"),
    "methodology_version": ("methodology_version", "calculation_version", "schema_version"),
    "calculation_version": ("calculation_version", "methodology_version", "schema_version"),
    "evidence_basis": ("evidence_basis", "source_evidence"),
}
_KNOWN_UNIT_CODES = {
    "RATE", "RATE_PER_SECOND", "RATIO", "COUNT", "COUNT_PER_DAY", "CURRENCY",
    "SECONDS", "MILLISECONDS", "PRICE_DELTA", "PRICE_QUOTE", "BASIS_POINTS",
    "RETURN_STDDEV", "STRUCTURED", "STRUCTURED_OUTPUT", "CURRENCY_SERIES",
    "CURRENCY_SERIES_SUMMARY", "CURRENCY_BY_SYMBOL", "CURRENCY_BY_STRATEGY",
    "RATE_SERIES", "RETURN_SERIES_SUMMARY", "CURRENCY_BY_STRATEGY",
    "FILL_DISTRIBUTION", "BENCHMARK_CONTEXT", "DIAGNOSTIC_STATE", "GRAPH", "STATUS",
    "STATUS_SET", "TEXT", "CATEGORY", "SOURCE", "OBSERVATION", "STATE", "SCORE", "PERCENT",
    "PERCENTAGE", "MULTIPLE", "DIMENSIONLESS", "TIME", "MONEY",
}

_UNIT_CODE_ALIASES = {
    "PERCENT": "RATE", "PERCENTAGE": "RATE", "PCT": "RATE", "PROPORTION": "RATE",
    "RATIO_OR_MULTIPLE": "RATIO", "MULTIPLE": "RATIO", "MULTIPLIER": "RATIO", "DIMENSIONLESS": "RATIO",
    "MONEY": "CURRENCY", "MONETARY_AMOUNT": "CURRENCY", "CURRENCY_AMOUNT": "CURRENCY",
    "SECOND": "SECONDS", "SEC": "SECONDS", "S": "SECONDS",
    "MILLISECOND": "MILLISECONDS", "MSEC": "MILLISECONDS", "MS": "MILLISECONDS",
    "BPS": "BASIS_POINTS", "BASIS_POINT": "BASIS_POINTS",
    "PRICE_DIFFERENCE": "PRICE_DELTA", "PRICE_DIFFERENTIAL": "PRICE_DELTA",
}
_DISPLAY_UNIT_ALIASES = {
    "PERCENT": "%", "PERCENTAGE": "%", "PCT": "%", "RATE": "%",
    "RATIO": "×", "RATIO_OR_MULTIPLE": "×", "X": "×", "TIMES": "×", "MULTIPLE": "×", "MULTIPLIER": "×", "DIMENSIONLESS": "×",
    "SECOND": "s", "SECONDS": "s", "SEC": "s",
    "MILLISECOND": "ms", "MILLISECONDS": "ms", "MSEC": "ms",
    "BPS": "bps", "BASIS_POINT": "bps", "BASIS_POINTS": "bps",
    "COUNT": "count", "COUNT_PER_DAY": "count/day",
}

def _canonical_unit_value(value: Any) -> Any:
    """Canonicalize synonymous declared unit tokens without guessing from values."""
    if not isinstance(value, str):
        return value
    token = value.strip().upper().replace("-", "_").replace(" ", "_")
    return _UNIT_CODE_ALIASES.get(token, token) if token else value

def _canonical_display_unit_value(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    token = value.strip().upper().replace("-", "_").replace(" ", "_")
    return _DISPLAY_UNIT_ALIASES.get(token, value.strip()) if token else value

def canonical_metric_key(key: Any) -> str:
    """Normalize metric labels/keys for exact registry lookup (not for display)."""
    value = str(key or "").strip()
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    value = re.sub(r"[^A-Za-z0-9]+", "_", value).strip("_")
    return value.lower()

def _usable(field: str, value: Any) -> bool:
    if value is None or isinstance(value, (Mapping, list, tuple, set, frozenset)):
        return False
    if isinstance(value, str):
        normalized = " ".join(value.strip().upper().replace("_", " ").split())
        if not normalized or (field in _TEXT_FIELDS and normalized in _UNKNOWN):
            return False
    return True

def _unit_code(value: Any, *, allow_descriptor_alias: bool = False) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or text.upper().replace("_", " ") in _UNKNOWN:
        return None
    upper = text.upper().replace(" ", "_").replace("-", "_")
    if upper in _KNOWN_UNIT_CODES or re.fullmatch(r"[A-Z]{3}", upper):
        return upper
    if allow_descriptor_alias and re.fullmatch(r"[A-Z][A-Z0-9_/%.-]{0,39}", upper):
        return upper
    return None

def _flatten_measurement(supplied: Mapping[str, Any] | None) -> dict[str, Any]:
    """Flatten nested producer descriptors; never stringify descriptor objects."""
    source = dict(supplied or {})
    records: list[tuple[Mapping[str, Any], bool]] = [(source, False)]
    queue: list[tuple[Mapping[str, Any], bool]] = []
    for container in _MEASUREMENT_CONTAINERS:
        nested = source.get(container)
        if isinstance(nested, Mapping):
            queue.append((nested, True))
    seen: set[int] = set()
    while queue:
        record, is_descriptor = queue.pop(0)
        if id(record) in seen:
            continue
        seen.add(id(record))
        records.append((record, is_descriptor))
        for container in _MEASUREMENT_CONTAINERS:
            child = record.get(container)
            if isinstance(child, Mapping):
                queue.append((child, True))
    result: dict[str, Any] = {}
    # Preserve nested currency descriptors such as currency={code: "USD"}.
    # Currency is a denomination field, not the measurement dimension itself.
    for record, _is_descriptor in records:
        currency_descriptor = record.get("currency")
        if isinstance(currency_descriptor, Mapping):
            for alias in ("currency_code", "currencyCode", "iso_currency_code", "isoCurrencyCode", "reporting_currency_code", "reportingCurrencyCode", "account_currency_code", "accountCurrencyCode", "code", "denomination", "value"):
                code = _unit_code(currency_descriptor.get(alias))
                if code and re.fullmatch(r"[A-Z]{3}", code):
                    result.setdefault("currency_code", code)
                    result.setdefault("denomination", code)
                    result.setdefault("currency", code)
                    break
    # Explicit scalar fields win. A nested descriptor fills only absent/invalid fields.
    for record, is_descriptor in records:
        for target in _MEASUREMENT_FIELDS:
            if target in result and _usable(target, result[target]):
                continue
            aliases = _ALIASES.get(target, (target,))
            for alias in aliases:
                candidate = record.get(alias)
                if target == "unit" and not _usable(target, candidate):
                    # Some producers encode descriptors as {type: RATE} or {value: RATE}.
                    # Accept these only inside a recognizable descriptor object.
                    for special in (("unit_kind", "unit_type", "unitKind", "unitType", "kind", "type", "name", "value", "canonical_unit", "canonicalUnit") if is_descriptor else ()):
                        possible = _unit_code(record.get(special), allow_descriptor_alias=True)
                        if possible:
                            candidate = possible
                            break
                if target == "currency_code":
                    candidate_code = _unit_code(candidate)
                    if candidate_code and re.fullmatch(r"[A-Z]{3}", candidate_code):
                        result[target] = candidate_code
                        break
                    continue
                if target == "denomination":
                    candidate_code = _unit_code(candidate)
                    if candidate_code and re.fullmatch(r"[A-Z]{3}", candidate_code):
                        result[target] = candidate_code
                        break
                    continue
                if target == "unit" and is_descriptor:
                    candidate = _unit_code(candidate, allow_descriptor_alias=True) or candidate
                if target == "unit":
                    candidate = _canonical_unit_value(candidate)
                elif target in {"display_unit", "unit_symbol"}:
                    candidate = _canonical_display_unit_value(candidate)
                if _usable(target, candidate):
                    result[target] = candidate
                    break
    # The explicit code is the strongest denomination contract. Mirror it to currency.
    code = result.get("currency_code") or result.get("denomination")
    if isinstance(code, str) and re.fullmatch(r"[A-Z]{3}", code.upper()):
        result.setdefault("currency_code", code.upper())
        result.setdefault("denomination", code.upper())
        result.setdefault("currency", code.upper())
    # Prevent descriptor objects from escaping under any presentation field.
    for field in _MEASUREMENT_FIELDS:
        if isinstance(result.get(field), (Mapping, list, tuple, set, frozenset)):
            result.pop(field, None)
    return result

def _has_canonical_owner_key_contract(owner: str | None, key: str | None) -> bool:
    """Whether this owner/key pair has an explicit semantic contract.

    This is deliberately narrower than the suffix fallbacks in
    ``measurement_metadata_for``. The exact contracts can repair stale or
    malformed persisted metadata; suffix fallbacks may only fill missing fields.
    """
    owner_key = str(owner or "").strip().upper()
    metric_key = canonical_metric_key(key)
    das_owners = {"DAS", "DOMAIN_ANALYTICS", "DOMAIN ANALYTICS SYSTEM", "ANALYTICS"}
    tps_owners = {"TPS", "PERFORMANCE", "TRADING_PERFORMANCE", "TRADING PERFORMANCE SYSTEM"}
    if owner_key in das_owners:
        explicit = (
            _RATE_KEYS | _RATIO_KEYS | _COUNT_KEYS | _CURRENCY_KEYS | _DURATION_KEYS
            | _PRICE_DELTA_KEYS | _BASIS_POINT_KEYS | _DURATION_MS_KEYS
            | _DAS_GRAPH_KEYS | _DAS_STRUCTURED_KEYS | _DAS_STATE_KEYS
            | _DAS_TEXT_KEYS | _DAS_SCORE_KEYS | _DAS_STATUS_SET_KEYS | _DAS_STATUS_KEYS
            | set(_DAS_OUTPUT_SPECIAL_SPECS)
            | {"drawdown_series", "rolling_drawdown", "drawdown_velocity"}
        )
        return metric_key in explicit
    if owner_key in tps_owners:
        explicit = (
            _TPS_RATE_KEYS | _TPS_RATIO_KEYS | _TPS_COUNT_KEYS | _TPS_CURRENCY_KEYS
            | _TPS_DURATION_KEYS | _TPS_PRICE_DELTA_KEYS | _TPS_PRICE_QUOTE_KEYS
            | _TPS_RETURN_STDDEV_KEYS | _TPS_STRUCTURED_KEYS
            | {"trade_frequency", "execution_latency", "execution_latency_ms", "latency_ms",
               "market_regime", "data_sufficiency", "analytical_sufficiency", "market_timing_context",
               "execution_consistency", "execution_context", "price_validation", "valuation_reference",
               "equity_growth", "return_stability", "spread_bps"}
        )
        return metric_key in explicit
    return False


def _is_iso_currency_token(value: Any) -> str | None:
    token = _unit_code(value)
    if token and re.fullmatch(r"[A-Z]{3}", token) and token not in _KNOWN_UNIT_CODES:
        return token
    return None


def measurement_metadata_for(owner: str | None, key: str | None) -> dict[str, Any]:
    """Return an exact owner/key measurement fallback without overriding source metadata."""
    owner_key = str(owner or "").strip().upper()
    metric_key = canonical_metric_key(key)
    das_owners = {"DAS", "DOMAIN_ANALYTICS", "DOMAIN ANALYTICS SYSTEM", "ANALYTICS"}
    tps_owners = {"TPS", "PERFORMANCE", "TRADING_PERFORMANCE", "TRADING PERFORMANCE SYSTEM"}
    if owner_key in tps_owners:
        if metric_key in _TPS_SPECIAL_SPECS:
            return dict(_TPS_SPECIAL_SPECS[metric_key])
        if metric_key in _TPS_RATE_KEYS:
            return _spec("RATE", "%", display_scale=100, precision=2,
                         quantity_kind="PROPORTION", measurement_dimension="RATE")
        if metric_key in _TPS_RATIO_KEYS:
            return _spec("RATIO", "×", display_scale=1, precision=4,
                         quantity_kind="RATIO_OR_MULTIPLE", measurement_dimension="DIMENSIONLESS")
        if metric_key in _TPS_COUNT_KEYS or metric_key.endswith(("_count", "_counts")):
            return _spec("COUNT", "count", display_scale=1, precision=0,
                         quantity_kind="COUNT", measurement_dimension="COUNT")
        if metric_key == "trade_frequency":
            return _spec("COUNT_PER_DAY", "count/day", display_scale=1, precision=2,
                         quantity_kind="FREQUENCY", measurement_dimension="COUNT_PER_TIME")
        if metric_key in _TPS_CURRENCY_KEYS or metric_key.endswith(("_amount", "_pnl", "_exposure")):
            return _spec("CURRENCY", "CURRENCY", display_scale=1, precision=2,
                         quantity_kind="MONETARY_AMOUNT", measurement_dimension="CURRENCY",
                         currency_source="TPS reporting currency; denomination is not inferred unless supplied")
        if metric_key in _TPS_DURATION_KEYS:
            return _spec("SECONDS", "s", display_scale=1, precision=2,
                         quantity_kind="DURATION", measurement_dimension="TIME")
        if metric_key in {"execution_latency", "latency_ms", "execution_latency_ms"}:
            return _spec("MILLISECONDS", "ms", display_scale=1, precision=2,
                         quantity_kind="DURATION", measurement_dimension="TIME")
        if metric_key in _TPS_PRICE_DELTA_KEYS:
            return _spec("PRICE_DELTA", "price delta", display_scale=1, precision=5,
                         quantity_kind="PRICE_DIFFERENCE", measurement_dimension="PRICE",
                         currency_source="mixed or instrument quote; not forcibly converted")
        if metric_key in _TPS_PRICE_QUOTE_KEYS:
            return _spec("PRICE_QUOTE", "instrument quote price", display_scale=1, precision=5,
                         quantity_kind="PRICE_QUOTE", measurement_dimension="PRICE",
                         currency_source="instrument quote; not forcibly converted")
        if metric_key in _TPS_RETURN_STDDEV_KEYS:
            return _spec("RETURN_STDDEV", "return standard deviation", display_scale=1, precision=6,
                         quantity_kind="RETURN_VOLATILITY", measurement_dimension="RETURN")
        if metric_key in _TPS_STRUCTURED_KEYS:
            return _spec("STRUCTURED", "Structured output", quantity_kind="STRUCTURED_OUTPUT",
                         measurement_dimension="STRUCTURE")
        if metric_key in {"market_regime", "data_sufficiency", "analytical_sufficiency"}:
            return _spec("STATE", "State", quantity_kind="CATEGORICAL_STATE",
                         measurement_dimension="STATE")
        return {}
    if owner_key not in das_owners:
        return {}
    if metric_key in _DAS_OUTPUT_SPECIAL_SPECS:
        return dict(_DAS_OUTPUT_SPECIAL_SPECS[metric_key])
    if metric_key in _RATE_KEYS:
        return _spec("RATE", "%", display_scale=100, precision=2,
                     quantity_kind="PROPORTION", measurement_dimension="RATE")
    if metric_key in {"drawdown_series", "rolling_drawdown"}:
        return _spec("RATE", "%", display_scale=100, precision=2,
                     quantity_kind="DRAWDOWN_FRACTION", measurement_dimension="RATE")
    if metric_key == "drawdown_velocity":
        # DAS defines this as drawdown-fraction change per elapsed second.
        # Scaling is presentation-only: fraction/second -> percentage points/second.
        return _spec("RATE_PER_SECOND", "%/s", display_scale=100, precision=4,
                     quantity_kind="DRAWDOWN_CHANGE_RATE", measurement_dimension="RATE_PER_TIME")
    if metric_key in _RATIO_KEYS:
        return _spec("RATIO", "×", display_scale=1, precision=4,
                     quantity_kind="RATIO_OR_MULTIPLE", measurement_dimension="DIMENSIONLESS")
    if metric_key in _COUNT_KEYS or metric_key.endswith(("_count", "_counts")):
        return _spec("COUNT", "count", display_scale=1, precision=0,
                     quantity_kind="COUNT", measurement_dimension="COUNT")
    if metric_key in _CURRENCY_KEYS or metric_key.endswith(("_amount", "_balance", "_pnl", "_exposure")):
        return _spec("CURRENCY", "CURRENCY", display_scale=1, precision=2,
                     quantity_kind="MONETARY_AMOUNT", measurement_dimension="CURRENCY",
                     currency_source="source reporting/account currency; denomination is not inferred")
    if metric_key in _DURATION_KEYS:
        return _spec("SECONDS", "s", display_scale=1, precision=2,
                     quantity_kind="DURATION", measurement_dimension="TIME")
    if metric_key in _PRICE_DELTA_KEYS:
        return _spec("PRICE_DELTA", "price delta", display_scale=1, precision=5,
                     quantity_kind="PRICE_DIFFERENCE", measurement_dimension="PRICE")
    if metric_key in _BASIS_POINT_KEYS:
        return _spec("BASIS_POINTS", "bps", display_scale=1, precision=2,
                     quantity_kind="BASIS_POINT_DIFFERENCE", measurement_dimension="RATE")
    if metric_key in _DURATION_MS_KEYS:
        return _spec("MILLISECONDS", "ms", display_scale=1, precision=2,
                     quantity_kind="DURATION", measurement_dimension="TIME")
    if metric_key in _DAS_GRAPH_KEYS:
        return _spec("GRAPH", "relationships", quantity_kind="RELATIONSHIP_GRAPH",
                     measurement_dimension="STRUCTURE")
    if metric_key in _DAS_STRUCTURED_KEYS:
        return _spec("STRUCTURED", "Structured output", quantity_kind="STRUCTURED_OUTPUT",
                     measurement_dimension="STRUCTURE")
    if metric_key in _DAS_STATUS_KEYS:
        return _spec("STATUS", "status", quantity_kind="CATEGORICAL_STATUS",
                     measurement_dimension="STATE")
    if metric_key in _DAS_STATE_KEYS:
        return _spec("STATE", "State", quantity_kind="CATEGORICAL_STATE",
                     measurement_dimension="STATE")
    if metric_key in _DAS_TEXT_KEYS:
        return _spec("TEXT", "Text", quantity_kind="TEXT", measurement_dimension="TEXT")
    if metric_key in _DAS_SCORE_KEYS:
        return _spec("SCORE", "score", quantity_kind="SOURCE_DEFINED_SCORE",
                     measurement_dimension="SCORE")
    if metric_key in _DAS_STATUS_SET_KEYS:
        return _spec("STATUS_SET", "conditions", quantity_kind="CATEGORICAL_SET",
                     measurement_dimension="STATE_SET")
    if metric_key.endswith(("_state", "_status", "_classification", "_posture")):
        return _spec("STATE", "State", quantity_kind="CATEGORICAL_STATE",
                     measurement_dimension="STATE")
    if metric_key.endswith(("_series", "_timeline", "_profile", "_context", "_details", "_breakdown")):
        return _spec("STRUCTURED", "Structured output", quantity_kind="STRUCTURED_OUTPUT",
                     measurement_dimension="STRUCTURE")
    return {}


def _declared_reporting_currency(*sources: Mapping[str, Any] | None) -> str | None:
    """Read an explicitly declared reporting currency from producer context.

    This is intentionally separate from unit aliases: reporting currency may
    label monetary amounts, but must not turn a rate, ratio or price quote into
    a currency-denominated metric.
    """
    visited: set[int] = set()
    queue: list[Mapping[str, Any]] = [source for source in sources if isinstance(source, Mapping)]
    while queue:
        record = queue.pop(0)
        if id(record) in visited:
            continue
        visited.add(id(record))
        for key in ("reporting_currency", "reportingCurrency"):
            candidate = _unit_code(record.get(key))
            if candidate and re.fullmatch(r"[A-Z]{3}", candidate):
                return candidate
        for container in _MEASUREMENT_CONTAINERS:
            nested = record.get(container)
            if isinstance(nested, Mapping):
                queue.append(nested)
        # Currency normalization is an explicit producer context, not a value
        # series. Traverse it, but never inspect arbitrary metric values.
        for container in ("currency_normalization", "currencyNormalization", "scope", "workspace_currency_context"):
            nested = record.get(container)
            if isinstance(nested, Mapping):
                queue.append(nested)
    return None


def _is_monetary_measurement(metadata: Mapping[str, Any]) -> bool:
    tokens = " ".join(
        str(metadata.get(field) or "")
        for field in ("unit", "quantity_kind", "measurement_dimension", "display_format", "value_format", "number_format")
    ).upper().replace("_", " ")
    return any(token in tokens for token in ("CURRENCY", "MONEY", "MONETARY", "MONETARY AMOUNT"))


def normalize_measurement_metadata(
    owner: str | None,
    key: str | None,
    supplied: Mapping[str, Any] | None = None,
    *,
    context: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a normalized owner/key measurement contract without changing values.

    Exact owner/key registry definitions are authoritative for measurement kind,
    dimension, display unit and scale. Source metadata remains authoritative for
    calculation methodology, lineage, and a genuinely explicit denomination of a
    monetary/quoted-price output. When a known contract conflicts with legacy
    metadata, the canonical contract is emitted and the conflicting declaration
    is preserved as a diagnostic instead of silently changing the metric's unit.

    For keys without an exact contract, producer metadata keeps precedence and
    registry suffix rules only fill omissions. Currency is never inferred from
    numeric values, broker names, or arbitrary strings.
    """
    explicit = _flatten_measurement(supplied)
    context_fields = _flatten_measurement(context)
    if isinstance(explicit.get("unit"), str):
        explicit["unit"] = _canonical_unit_value(explicit["unit"])
    if isinstance(context_fields.get("unit"), str):
        context_fields["unit"] = _canonical_unit_value(context_fields["unit"])
    for source in (explicit, context_fields):
        for field in ("display_unit", "unit_symbol"):
            if isinstance(source.get(field), str):
                source[field] = _canonical_display_unit_value(source[field])

    fallback = measurement_metadata_for(owner, key)
    exact_contract = _has_canonical_owner_key_contract(owner, key)
    canonical_unit = fallback.get("unit") if exact_contract else None
    issues: list[str] = []
    reported_unit = explicit.get("unit") or context_fields.get("unit")

    # Legacy outputs sometimes store the ISO denomination in `unit`. Interpret
    # that only for a key whose canonical contract is a currency amount or a
    # quote/price delta; all other three-letter tokens remain untrusted units.
    unit_was_denomination = False
    if exact_contract and canonical_unit in {"CURRENCY", "PRICE_QUOTE", "PRICE_DELTA"}:
        for source in (explicit, context_fields):
            raw_unit = source.get("unit")
            code = _is_iso_currency_token(raw_unit)
            if code:
                source.setdefault("currency_code", code)
                source.setdefault("denomination", code)
                source["unit"] = canonical_unit
                unit_was_denomination = True

    reported_normalized = _canonical_unit_value(reported_unit) if isinstance(reported_unit, str) else reported_unit
    if unit_was_denomination:
        reported_normalized = canonical_unit
    expected_normalized = _canonical_unit_value(canonical_unit) if isinstance(canonical_unit, str) else canonical_unit
    unit_conflict = bool(
        exact_contract and reported_normalized and expected_normalized
        and reported_normalized != expected_normalized
    )
    if unit_conflict:
        issues.append(
            f"Declared unit {reported_unit!r} conflicts with the canonical {owner or 'unknown'} metric contract {canonical_unit!r}; the canonical contract was applied."
        )

    # A source display unit that disagrees with a known contract is also a
    # contract conflict. Canonical display labels win; source labels are kept
    # only for auditability.
    reported_display = explicit.get("display_unit") or context_fields.get("display_unit")
    expected_display = fallback.get("display_unit") if exact_contract else None
    display_conflict = bool(
        exact_contract and reported_display and expected_display
        and str(reported_display).strip().casefold() != str(expected_display).strip().casefold()
    )
    if display_conflict:
        issues.append(
            f"Declared display unit {reported_display!r} conflicts with the canonical display unit {expected_display!r}; the canonical display unit was applied."
        )

    # Currency is a denomination, not a universal metric attribute. Never let a
    # reporting currency relabel ratios, rates, counts, durations, states or graphs.
    allow_denomination = (
        canonical_unit in _CURRENCY_BEARING_UNITS | {"PRICE_QUOTE", "PRICE_DELTA"}
        if exact_contract
        else _is_monetary_measurement({**context_fields, **fallback, **explicit})
    )
    if not allow_denomination:
        for source in (explicit, context_fields):
            for field in ("currency_code", "denomination", "currency"):
                if _usable(field, source.get(field)):
                    issues.append(
                        f"Currency denomination supplied for non-monetary {owner or 'unknown'} metric {key!r} was not applied."
                    )
                    source.pop(field, None)

    result: dict[str, Any] = dict(fallback)
    # Merge non-canonical source details, preserving producer priority for
    # methodology, limits, denomination and precision unless the unit conflict
    # makes its scale/precision unsafe.
    conflict_blocks = {
        "display_scale", "precision", "decimal_places", "display_precision",
        "display_format", "value_format", "number_format",
    } if unit_conflict else set()
    for source in (context_fields, explicit):
        for field in _MEASUREMENT_FIELDS:
            if exact_contract and field in {"unit", "display_unit", "quantity_kind", "measurement_dimension"}:
                continue
            if field in conflict_blocks:
                continue
            value = source.get(field)
            if not _usable(field, value):
                continue
            if field in {"currency_code", "denomination"}:
                code = _unit_code(value)
                if not code or not re.fullmatch(r"[A-Z]{3}", code):
                    continue
                value = code
            result[field] = value

    if exact_contract:
        # Exact owner/key declarations are the canonical unit contract.
        for field in ("unit", "display_unit", "display_scale", "quantity_kind", "measurement_dimension"):
            if field in fallback:
                result[field] = fallback[field]
        if unit_conflict or display_conflict:
            for field in ("precision", "decimal_places", "display_precision", "display_format", "value_format", "number_format"):
                if field in fallback:
                    result[field] = fallback[field]
                else:
                    result.pop(field, None)

    # Preserve an explicitly declared reporting denomination only for outputs
    # whose established contract can carry one. Prefer output-specific source
    # denomination, then the canonical reporting currency in producer context.
    if allow_denomination and _is_monetary_measurement(result):
        code = result.get("currency_code") or result.get("denomination")
        if not (isinstance(code, str) and re.fullmatch(r"[A-Z]{3}", code.upper())):
            code = _declared_reporting_currency(supplied, context)
        if isinstance(code, str) and re.fullmatch(r"[A-Z]{3}", code.upper()):
            result["currency_code"] = code.upper()
            result["denomination"] = code.upper()
            result["currency"] = code.upper()

    # For non-monetary keys, output-specific denomination is always removed;
    # price quotes/deltas may retain a denomination only when it came explicitly
    # from the output itself, never from workspace-level reporting currency.
    if exact_contract and canonical_unit not in _CURRENCY_BEARING_UNITS | {"PRICE_QUOTE", "PRICE_DELTA"}:
        for field in ("currency_code", "denomination", "currency"):
            result.pop(field, None)
    elif exact_contract and canonical_unit in {"PRICE_QUOTE", "PRICE_DELTA"}:
        explicit_code = explicit.get("currency_code") or explicit.get("denomination") or explicit.get("currency")
        context_fields.pop("currency_code", None)
        context_fields.pop("denomination", None)
        context_fields.pop("currency", None)
        if explicit_code:
            code = _unit_code(explicit_code)
            if code and re.fullmatch(r"[A-Z]{3}", code):
                result["currency_code"] = result["denomination"] = result["currency"] = code
        else:
            result.pop("currency_code", None)
            result.pop("denomination", None)
            result.pop("currency", None)

    result = {field: value for field, value in result.items() if _usable(field, value)}
    if issues:
        result["measurement_contract_status"] = "CANONICALIZED_SOURCE_CONFLICT"
        result["reported_unit"] = reported_unit
        result["reported_display_unit"] = reported_display
        result["measurement_contract_issues"] = tuple(dict.fromkeys(issues))
    return result

def merge_measurement_metadata(owner: str | None, key: str | None,
                               supplied: dict[str, Any] | None = None) -> dict[str, Any]:
    """Backward-compatible alias for canonical producer-first unit normalization."""
    explicit = _flatten_measurement(supplied)
    fallback = measurement_metadata_for(owner, key)
    explicit_unit = explicit.get("unit")
    fallback_unit = fallback.get("unit")
    if explicit_unit and fallback_unit and str(explicit_unit).strip().upper() != str(fallback_unit).strip().upper():
        for field in ("display_scale", "precision", "decimal_places", "quantity_kind", "measurement_dimension", "unit_consistent", "methodology_consistent"):
            fallback.pop(field, None)
    fallback.update(explicit)
    return normalize_measurement_metadata(owner, key, fallback)
