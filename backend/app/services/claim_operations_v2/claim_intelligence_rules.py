from __future__ import annotations

"""Deterministic shared Claim Intelligence reasoning rules."""

from datetime import datetime, timezone
from typing import Any, Mapping

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

from .claim_intelligence_contract import (
    AnalyticalInterpretation,
    ClaimFinding,
    ClaimIntent,
    DecisionDimensionAssessment,
    DecisionDimensionSpec,
    FindingLineage,
)


class ClaimIntelligenceRules:
    """Shared deterministic interpretation rules used by every claim type."""

    @staticmethod
    def _read(obj: Any, *names: str, default: Any = None) -> Any:
        if obj is None:
            return default
        if isinstance(obj, Mapping):
            for name in names:
                if name in obj and obj[name] is not None:
                    return obj[name]
            return default
        for name in names:
            value = getattr(obj, name, None)
            if value is not None:
                return value
        return default

    @staticmethod
    def _token(value: Any) -> str:
        return str(getattr(value, "value", value) or "").strip().upper()

    @staticmethod
    def _text(value: Any, default: str = "") -> str:
        if value is None:
            return default
        text = str(value).strip()
        return text or default

    @staticmethod
    def _format_text_timestamp(value: Any) -> str:
        """Render machine timestamps into concise EAT presentation text."""
        if value is None:
            return "not supplied"
        raw = str(value).strip()
        if not raw:
            return "not supplied"

        # Epoch seconds / milliseconds.
        if raw.isdigit() and len(raw) in {10, 13}:
            try:
                seconds = int(raw) if len(raw) == 10 else int(raw) / 1000.0
                dt = datetime.fromtimestamp(seconds, tz=timezone.utc)
                if ZoneInfo is not None:
                    dt = dt.astimezone(ZoneInfo("Africa/Nairobi"))
                    return dt.strftime("%d %b %Y, %H:%M:%S EAT")
                return dt.strftime("%d %b %Y, %H:%M:%S UTC")
            except (ValueError, OSError, OverflowError):
                return raw

        if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
            try:
                return datetime.strptime(raw, "%Y-%m-%d").strftime("%d %b %Y")
            except ValueError:
                return raw

        try:
            normalized = raw.replace("Z", "+00:00")
            dt = datetime.fromisoformat(normalized)
            if dt.tzinfo is not None and ZoneInfo is not None:
                dt = dt.astimezone(ZoneInfo("Africa/Nairobi"))
                return dt.strftime("%d %b %Y, %H:%M:%S EAT")
            return dt.strftime("%d %b %Y, %H:%M:%S")
        except ValueError:
            return raw

    @classmethod
    def _format_metric_value(
        cls,
        metric: str,
        data: Mapping[str, Any] | None,
        *,
        max_items: int = 4,
    ) -> str:
        """Format materialized values without exposing raw Python/JSON reprs."""
        if not data:
            return "not supplied"
        value = data.get("value")
        if value is None:
            return "not supplied"

        unit = str(data.get("unit") or data.get("display_unit") or "").strip().upper()

        def scalar(item: Any) -> str:
            if item is None:
                return "not supplied"
            if isinstance(item, bool):
                return "Yes" if item else "No"
            if isinstance(item, (int, float)) and not isinstance(item, bool):
                if isinstance(item, float):
                    if not item == item or item in {float("inf"), float("-inf")}:
                        return "not available"
                if unit == "CURRENCY":
                    return f"{float(item):,.2f}"
                if unit == "RATE":
                    numeric = float(item)
                    return f"{numeric * 100:.2f}%" if abs(numeric) <= 1 else f"{numeric:.2f}%"
                if unit in {"RATIO", "MULTIPLE"}:
                    return f"{float(item):.4f}"
                if metric.endswith("_count") or metric in {"open_position_count", "accounts"}:
                    return f"{float(item):,.0f}"
                return f"{float(item):,.4f}"
            text = str(item).strip()
            return cls._format_text_timestamp(text) if cls._looks_like_timestamp(text) else text

        if isinstance(value, (list, tuple)):
            items = [item for item in value if item is not None]
            if not items:
                return "none recorded"

            # Canonical temporal series: summarize count + first/latest observation.
            if metric.endswith("_series") and all(isinstance(item, Mapping) for item in items):
                rows: list[tuple[str, Any]] = []
                for item in items:
                    ts = item.get("timestamp") or item.get("date") or item.get("period")
                    val = item.get("value")
                    if ts is not None and val is not None:
                        rows.append((str(ts), val))
                if rows:
                    first_ts, first_val = rows[0]
                    last_ts, last_val = rows[-1]
                    if len(rows) == 1:
                        return f"1 timestamped observation at {cls._format_text_timestamp(first_ts)} = {scalar(last_val)}"
                    return (
                        f"{len(rows)} timestamped observations; first {cls._format_text_timestamp(first_ts)} = {scalar(first_val)}; "
                        f"latest {cls._format_text_timestamp(last_ts)} = {scalar(last_val)}"
                    )

            # Account inventory and state inventory should read as inventory, not object repr.
            if metric == "accounts" and all(isinstance(item, Mapping) for item in items):
                labels: list[str] = []
                for item in items[:max_items]:
                    ident = item.get("account_id") or item.get("accountId") or item.get("id")
                    name = item.get("account_name") or item.get("accountName") or item.get("name")
                    label = " · ".join(str(x).strip() for x in (name, ident) if x not in (None, ""))
                    if label:
                        labels.append(label)
                suffix = "" if len(items) <= max_items else f"; +{len(items)-max_items} more"
                return f"{len(items)} account observations: " + "; ".join(labels) + suffix

            if metric == "account_operating_state" and all(isinstance(item, Mapping) for item in items):
                state_values = []
                for item in items:
                    state = item.get("environment") or item.get("state") or item.get("operating_state") or item.get("account_state")
                    if state:
                        state_values.append(str(state).upper())
                unique_states = list(dict.fromkeys(state_values))
                return f"{len(items)} account-state observations: " + (", ".join(unique_states[:max_items]) or "state not supplied")

            if all(isinstance(item, Mapping) for item in items):
                compact: list[str] = []
                for item in items[:max_items]:
                    label = item.get("symbol") or item.get("label") or item.get("name") or item.get("key")
                    item_value = item.get("value") if "value" in item else item.get("amount")
                    if label is not None and item_value is not None:
                        compact.append(f"{label}={scalar(item_value)}")
                    else:
                        pairs = []
                        for key, child in list(item.items())[:3]:
                            pairs.append(f"{str(key).replace('_', ' ')}={scalar(child)}")
                        compact.append(", ".join(pairs))
                suffix = "" if len(items) <= max_items else f"; +{len(items)-max_items} more"
                return "; ".join(compact) + suffix

            return "; ".join(scalar(item) for item in items[:max_items]) + (f"; +{len(items)-max_items} more" if len(items) > max_items else "")

        if isinstance(value, Mapping):
            parts: list[str] = []
            for key, child in list(value.items())[:max_items]:
                child_data = {
                    "value": child,
                    "unit": "",
                }
                if isinstance(child, Mapping):
                    nested = []
                    for nested_key, nested_value in list(child.items())[:3]:
                        nested.append(
                            f"{str(nested_key).replace('_', ' ').title()}="
                            f"{cls._format_text_timestamp(str(nested_value)) if isinstance(nested_value, str) and cls._looks_like_timestamp(nested_value) else scalar(nested_value)}"
                        )
                    rendered_child = ", ".join(nested)
                else:
                    rendered_child = scalar(child)
                parts.append(f"{str(key).replace('_', ' ').title()}={rendered_child}")
            suffix = "" if len(value) <= max_items else f"; +{len(value)-max_items} more"
            return "; ".join(parts) + suffix

        return scalar(value)

    @staticmethod
    def _looks_like_timestamp(value: str) -> bool:
        raw = value.strip()
        return (
            (len(raw) == 10 and raw[4] == "-" and raw[7] == "-")
            or "T" in raw and len(raw) >= 16
            or (raw.isdigit() and len(raw) in {10, 13})
        )

    @classmethod
    def _risk_dimension_observation(
        cls,
        *,
        spec: DecisionDimensionSpec,
        state: str,
        evidence_refs: tuple[str, ...],
        expected_refs: tuple[str, ...],
        analytic_refs: tuple[str, ...],
        counts: Mapping[str, int],
        metrics: Mapping[str, Mapping[str, Any]],
        verification_band: str,
        conflicts: int,
    ) -> str:
        state_text = state.replace("_", " ").title()
        mapped = ", ".join(evidence_refs) if evidence_refs else "none directly mapped"
        registered = [f"{key}={int(counts.get(key, 0) or 0)}" for key in expected_refs if int(counts.get(key, 0) or 0) > 0]
        registered_text = ", ".join(registered) if registered else "no registered count available for expected classes"
        analytics_parts = []
        for key in analytic_refs[:6]:
            data = metrics.get(key) or {}
            if str(data.get("state", "")).upper() == "COMPUTED":
                analytics_parts.append(f"{key.replace('_', ' ')}: {cls._format_metric_value(key, data, max_items=3)}")
        analytics_text = "; ".join(analytics_parts) if analytics_parts else "no computed analytical output"
        if analytic_refs:
            analytics_sentence = (
                f"Observed analytical outputs: {analytics_text}."
            )
        else:
            analytics_sentence = "No qualifying computed analytical output is currently materialized."

        text = (
            f"{spec.title} is {state_text}. "
            f"Directly represented evidence classes: {mapped}. "
            f"Claim-scoped registered counts for expected evidence classes: {registered_text}. "
            f"{analytics_sentence} "
            "The analytical values describe observed claim state and do not establish a policy breach "
            "or operational control unless separate governed control evidence is present."
        )
        missing = [key for key in expected_refs if key not in evidence_refs]
        if missing:
            text += f" Direct mapped evidence not represented: {', '.join(missing)}."
        if conflicts:
            text += f" Evidence Reasoning retains {conflicts:,} unresolved reconciliation conflict(s)."
        if verification_band and verification_band != "NOT_AVAILABLE":
            text += f" TVS verification posture: {verification_band}."
        return text

    @staticmethod
    def _ratio(value: Any) -> float | None:
        if value is None:
            return None
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return None
        return numeric / 100.0 if numeric > 1 else numeric

    @classmethod
    def _evidence_counts(cls, evidence: Any) -> dict[str, int]:
        raw = cls._read(evidence, "evidence_type_counts", default={}) or {}
        return {str(k).upper(): int(v or 0) for k, v in raw.items()}

    @classmethod
    def _metric_catalog(cls, performance: Any, analytics: Any) -> dict[str, dict[str, Any]]:
        """Expose canonical TPS/DAS outputs without recalculating them.

        The materialized performance object has appeared in several bounded
        representations over the V2 rollout (flattened fields, nested
        ``claim_metrics`` and ``derived_outputs``). CIL normalizes those
        representations into one read-only catalog so reasoning can compare
        already-computed outputs without becoming their owner.
        """
        catalog: dict[str, dict[str, Any]] = {}
        fields = (
            "trade_count", "order_count", "execution_count", "deal_count",
            "net_profit", "gross_profit", "gross_loss", "profit_factor",
            "expectancy", "average_win", "average_loss", "payoff_ratio",
            "winning_trades", "losing_trades", "win_rate", "loss_rate",
            "max_drawdown", "recovery_factor", "volatility", "sharpe", "sortino",
            "open_position_count", "capital_return", "execution_trade_conversion",
            "deal_trade_conversion", "order_execution_conversion",
            "order_to_trade_conversion", "lifecycle_completeness",
            "trade_lifecycle_completeness", "fill_rate", "unfilled_rate",
            "partial_fill_rate", "price_validation", "execution_consistency",
            "position_turnover", "holding_duration", "trade_duration",
        )

        performance_sources = [
            performance,
            cls._read(performance, "claim_metrics", "workspace_metrics"),
            cls._read(performance, "derived_outputs"),
        ]
        nested_metric_sources = [
            cls._read(performance, "profitability"),
            cls._read(performance, "win_loss"),
            cls._read(performance, "risk"),
            cls._read(performance, "execution"),
            cls._read(performance, "exposure"),
            cls._read(performance, "capital"),
        ]
        performance_sources.extend(nested_metric_sources)

        metadata = cls._read(performance, "metadata")
        metadata_candidates = [
            cls._read(metadata, "derived_output_metadata", "output_measurement_metadata", "measurement_metadata"),
            cls._read(performance, "derived_output_metadata", "output_measurement_metadata", "measurement_metadata"),
        ]

        def resolve(key: str) -> Any:
            for source in performance_sources:
                value = cls._read(source, key)
                if value is not None:
                    return value
            return None

        def resolve_state(key: str, value: Any) -> str:
            for candidate in metadata_candidates:
                if not isinstance(candidate, Mapping):
                    continue
                entry = candidate.get(key)
                if isinstance(entry, Mapping):
                    state = cls._token(entry.get("state"))
                    if state:
                        return state
            available = bool(cls._read(performance, "available", default=False))
            return "COMPUTED" if value is not None and available else "UNAVAILABLE"

        def unit_for(key: str) -> str | None:
            if key.endswith("_count") or key in {"winning_trades", "losing_trades", "open_position_count"}:
                return "COUNT"
            if key in {"net_profit", "gross_profit", "gross_loss", "expectancy", "average_win", "average_loss", "max_drawdown"}:
                return "CURRENCY"
            if key in {"profit_factor", "payoff_ratio", "win_rate", "loss_rate", "sharpe", "sortino", "capital_return", "position_turnover", "execution_trade_conversion", "deal_trade_conversion", "order_execution_conversion", "order_to_trade_conversion", "lifecycle_completeness", "trade_lifecycle_completeness", "fill_rate", "unfilled_rate", "partial_fill_rate", "price_validation", "execution_consistency"}:
                return "RATIO"
            if key in {"volatility", "market_volatility"}:
                return "RETURN_STDDEV"
            if key in {"holding_duration", "trade_duration"}:
                return "SECONDS"
            return None

        for field in fields:
            value = resolve(field)
            if value is None:
                continue
            catalog[field] = {
                "value": value,
                "unit": unit_for(field),
                "source": "TPS",
                "state": resolve_state(field, value),
            }

        domain_outputs = cls._read(analytics, "domain_outputs", default={}) or {}
        domain_states = cls._read(analytics, "domain_output_states", default={}) or {}
        if isinstance(domain_outputs, Mapping):
            for key, value in domain_outputs.items():
                token = str(key)
                catalog[token] = {
                    "value": value,
                    "unit": None,
                    "source": "DAS",
                    "state": str(
                        domain_states.get(key, "COMPUTED" if value is not None else "UNAVAILABLE")
                    ).upper(),
                }
        return catalog

    @classmethod
    def _verification_state(cls, verification: Any) -> tuple[str, str]:
        state = cls._token(cls._read(verification, "verification_state", "state", default="NOT_AVAILABLE")) or "NOT_AVAILABLE"
        band = cls._token(cls._read(verification, "verification_band", "band", default="NOT_AVAILABLE")) or "NOT_AVAILABLE"
        return state, band

    @classmethod
    def _reasoning_conflicts(cls, reasoning: Any) -> int:
        if reasoning is None:
            return 0
        direct = cls._read(reasoning, "unresolved_conflict_count", default=0)
        rec = cls._read(reasoning, "reconciliation_context")
        return int(cls._read(rec, "unresolved_conflict_count", default=direct) or 0)

    @classmethod
    def _dimension_is_applicable(cls, spec: DecisionDimensionSpec, intent: ClaimIntent) -> bool:
        blob = " ".join(
            (
                intent.institutional_question,
                intent.purpose,
                intent.decision_supported,
                intent.business_context or "",
                " ".join(intent.reliance_limitations),
            )
        ).lower()
        if spec.core:
            return True
        if not spec.intent_terms:
            return True
        return any(term.lower() in blob for term in spec.intent_terms)

    @classmethod
    def _analytic_refs(cls, spec: DecisionDimensionSpec, metrics: Mapping[str, Mapping[str, Any]]) -> tuple[str, ...]:
        """Resolve only semantically-bound computed outputs.

        Explicit ``analytics_keys`` are authoritative for upgraded profiles.
        ``analytics_terms`` remains a backwards-compatible semantic matcher for
        claim types that have not yet been promoted to explicit key bindings.
        There is deliberately no "first N computed metrics" fallback: an
        unrelated metric must never become decision support merely because it is
        present.
        """
        computed = {
            str(key).strip(): data
            for key, data in metrics.items()
            if str(data.get("state", "")).upper() == "COMPUTED"
        }
        if spec.analytics_keys:
            ordered: list[str] = []
            for configured in spec.analytics_keys:
                configured_l = str(configured).strip().lower()
                for key in computed:
                    key_l = key.lower()
                    if key_l == configured_l or key_l.replace("-", "_") == configured_l.replace("-", "_"):
                        ordered.append(key)
                        break
            return tuple(dict.fromkeys(ordered))

        refs: list[str] = []
        for key in computed:
            key_l = key.lower()
            if any(term.lower() in key_l for term in spec.analytics_terms):
                refs.append(key)
        return tuple(dict.fromkeys(refs))

    @classmethod
    def _evidence_refs(cls, spec: DecisionDimensionSpec, counts: Mapping[str, int]) -> tuple[str, ...]:
        return tuple(
            evidence_type
            for evidence_type in spec.evidence_types
            if int(counts.get(str(evidence_type).upper(), 0) or 0) > 0
        )

    @classmethod
    def assess_dimensions(
        cls,
        *,
        intent: ClaimIntent,
        dimension_specs: tuple[DecisionDimensionSpec, ...],
        evidence: Any,
        performance: Any,
        analytics: Any,
        verification: Any,
        reasoning: Any,
        claim_id: int | None,
        version_number: int | None,
        profile_version: str,
        generated_at: str | None,
    ) -> tuple[DecisionDimensionAssessment, ...]:
        counts = cls._evidence_counts(evidence)
        metrics = cls._metric_catalog(performance, analytics)
        verification_state, verification_band = cls._verification_state(verification)
        conflicts = cls._reasoning_conflicts(reasoning)
        results: list[DecisionDimensionAssessment] = []
        limiting_bands = {"LIMITED", "INCONCLUSIVE", "INSUFFICIENT", "BLOCKED"}

        for spec in dimension_specs:
            if not cls._dimension_is_applicable(spec, intent):
                continue

            expected_refs = tuple(dict.fromkeys(str(v).upper() for v in spec.evidence_types if str(v).strip()))
            evidence_refs = cls._evidence_refs(spec, counts)
            analytic_refs = cls._analytic_refs(spec, metrics)
            missing_evidence = tuple(v for v in expected_refs if v not in evidence_refs)
            evidence_present = bool(evidence_refs)
            analytics_present = bool(analytic_refs)

            limitations: list[str] = []
            if spec.requires_evidence and missing_evidence:
                limitations.append(
                    "Expected evidence not directly represented in the claim-scoped mapped population: "
                    + ", ".join(missing_evidence)
                    + "."
                )
            if spec.requires_analytics and not analytics_present:
                limitations.append("No qualifying analytical output was computed for this decision dimension.")
            if conflicts:
                limitations.append(
                    f"{conflicts} unresolved reconciliation conflict(s) remain in the claim-scoped reasoning state."
                )
            if spec.full_support_requires_verification and verification_band in limiting_bands:
                limitations.append(f"Current TVS verification posture is {verification_band}.")

            # A computed analytic population is legitimate claim support even
            # when its direct Registry representation is incomplete. It is not
            # upgraded to full support; the missing evidence remains explicit.
            if spec.requires_evidence and not evidence_present and not analytics_present:
                state = "NOT_SUPPORTED"
            elif spec.requires_evidence and not evidence_present and analytics_present:
                state = "SUPPORTED_WITH_LIMITATIONS"
                limitations.insert(0, "Analytical support is present, but the direct evidence classes required by the decision dimension are not fully represented.")
            elif spec.requires_analytics and not analytics_present:
                state = "PARTIALLY_SUPPORTED" if evidence_present else "NOT_SUPPORTED"
            elif verification_band in limiting_bands:
                state = "SUPPORTED_WITH_LIMITATIONS"
            elif conflicts:
                state = "SUPPORTED_WITH_LIMITATIONS" if (evidence_present or analytics_present) else "CONFLICTED"
            else:
                state = "SUPPORTED"

            expected_label = ", ".join(expected_refs) if expected_refs else "the claim-defined evidence contract"
            observed_label = ", ".join(evidence_refs) if evidence_refs else "none directly represented"
            analytics_label = ", ".join(analytic_refs) if analytic_refs else "none"

            is_risk_dimension = spec.key in {
                "EXPOSURE",
                "LEVERAGE_MARGIN",
                "CONCENTRATION",
                "POSITION_SIZING",
                "DRAWDOWN_STRESS",
                "RISK_CONTROLS_AND_CONTINUITY",
            }
            if is_risk_dimension:
                observation = cls._risk_dimension_observation(
                    spec=spec,
                    state=state,
                    evidence_refs=evidence_refs,
                    expected_refs=expected_refs,
                    analytic_refs=analytic_refs,
                    counts=counts,
                    metrics=metrics,
                    verification_band=verification_band,
                    conflicts=conflicts,
                )
            elif evidence_present and analytics_present:
                observation = (
                    f"Observed evidence {observed_label} and analytical outputs {analytics_label} are available for "
                    f"the {spec.title.lower()} decision dimension. The evidence contract expects {expected_label}."
                )
            elif evidence_present:
                observation = (
                    f"Observed evidence {observed_label} is available for the {spec.title.lower()} dimension; "
                    f"analytics are {analytics_label}. The evidence contract expects {expected_label}."
                )
            elif analytics_present:
                observation = (
                    f"Analytical outputs {analytics_label} are available for {spec.title.lower()}, but direct mapped "
                    f"evidence is {observed_label}. The evidence contract expects {expected_label}."
                )
            else:
                observation = (
                    f"No direct evidence or analytical support is currently materialized for {spec.title.lower()}. "
                    f"The evidence contract expects {expected_label}."
                )

            if state == "SUPPORTED":
                interpretation = f"The current materialized state supports assessment of {spec.title.lower()} within the authored claim scope."
            elif state == "SUPPORTED_WITH_LIMITATIONS":
                interpretation = (
                    f"The current state supports assessment of {spec.title.lower()}, but the conclusion is bounded by "
                    "evidence representation, reconciliation or verification limitations."
                )
            elif state == "PARTIALLY_SUPPORTED":
                interpretation = (
                    f"The current state supports part of the {spec.title.lower()} assessment, but the claim lacks the "
                    "full evidence/analytics context required for a complete institutional conclusion."
                )
            elif state == "CONFLICTED":
                interpretation = f"The {spec.title.lower()} assessment is materially affected by unresolved contradictory or reconciliation state."
            else:
                interpretation = f"The current materialized state does not establish sufficient support for {spec.title.lower()}."

            if spec.materiality_weight.upper() == "HIGH" or spec.key in set(intent.materiality_dimensions):
                decision_impact = "MATERIAL"
            else:
                decision_impact = "CONTEXTUAL"
            reliance_impact = (
                "CONSTRAINED"
                if state != "SUPPORTED" or verification_band in limiting_bands
                else "NO_ADDITIONAL_LIMITATION"
            )
            materiality = spec.materiality_weight.upper()
            recommendation = None
            if state != "SUPPORTED":
                recommendation = (
                    f"Review the {spec.title.lower()} evidence, analytical and verification limitations "
                    "before higher-assurance reliance."
                )

            results.append(
                DecisionDimensionAssessment(
                    dimension=spec.key,
                    title=spec.title,
                    description=spec.description,
                    state=state,
                    support_state=state,
                    decision_impact=decision_impact,
                    reliance_impact=reliance_impact,
                    materiality=materiality,
                    interpretation=interpretation,
                    observation=observation,
                    evidence_refs=evidence_refs,
                    expected_evidence_refs=expected_refs,
                    analytic_refs=analytic_refs,
                    reasoning_refs=(f"RECONCILIATION_CONFLICTS:{conflicts}",) if conflicts else (),
                    verification_refs=(f"TVS:{verification_state}",) if verification_state != "NOT_AVAILABLE" else (),
                    limitations=tuple(dict.fromkeys(limitations)),
                    recommendation=recommendation,
                    applicable=True,
                    generated_at=generated_at,
                )
            )
        return tuple(results)

    @classmethod
    def build_analytical_interpretations(
        cls,
        *,
        intent: ClaimIntent,
        profile: Any,
        dimension_specs: tuple[DecisionDimensionSpec, ...],
        analytics: Any,
        performance: Any,
        evidence: Any,
        claim_id: int | None,
        version_number: int | None,
        generated_at: str | None,
    ) -> tuple[AnalyticalInterpretation, ...]:
        metrics = cls._metric_catalog(performance, analytics)
        evidence_counts = cls._evidence_counts(evidence)
        population = {
            "TPS_trade_count": cls._read(performance, "trade_count"),
            "Registry_trade_count": evidence_counts.get("TRADE", 0),
            "registered_objects": cls._read(evidence, "evidence_count", "registered_object_count", default=0),
            "mapped_objects": cls._read(evidence, "mapped_count", default=0),
            "eligible_objects": cls._read(evidence, "eligible_count", default=0),
            "mapped_excluded_objects": cls._read(evidence, "mapped_excluded_count", default=0),
            "unmapped_objects": cls._read(evidence, "unmapped_count", default=0),
        }
        interpretations: list[AnalyticalInterpretation] = []
        is_risk_claim = str(getattr(profile, "claim_type", "")).upper() == "RISK"

        for metric, data in metrics.items():
            state = str(data.get("state", "UNAVAILABLE")).upper()
            value = data.get("value")
            relevant_specs_list: list[DecisionDimensionSpec] = []
            for spec in dimension_specs:
                if not cls._dimension_is_applicable(spec, intent):
                    continue
                explicit_refs = cls._analytic_refs(spec, metrics)
                if is_risk_claim and spec.analytics_keys:
                    # Risk profiles are deliberately key-bound. Do not fall back
                    # to broad analytics_terms, which can pull TPS Trading/P&L
                    # metrics such as payoff_ratio into a Risk interpretation.
                    if metric in explicit_refs:
                        relevant_specs_list.append(spec)
                    continue
                if metric in explicit_refs or any(
                    term.lower() in metric.lower() for term in spec.analytics_terms
                ):
                    relevant_specs_list.append(spec)

            relevant_specs = tuple(relevant_specs_list)
            decision_dimensions = tuple(dict.fromkeys(spec.key for spec in relevant_specs))
            if is_risk_claim and not decision_dimensions:
                # A materialized metric that is not declared in a Risk decision
                # dimension is not claim-level Risk decision support. Leave it
                # visible to DAS/UI consumers, but do not promote it into CIL.
                continue
            evidence_refs = tuple(dict.fromkeys(
                evidence_type
                for spec in relevant_specs
                for evidence_type in cls._evidence_refs(spec, evidence_counts)
            ))
            reasoning_refs: tuple[str, ...] = ()
            verification_refs: tuple[str, ...] = ()
            if cls._read(evidence, "conflicts", default=()) or cls._read(evidence, "reconciliation_status"):
                reasoning_refs = ("CLAIM_REASONING_STATE",)
            if decision_dimensions:
                verification_refs = ("TVS:CLAIM_SCOPED_VERIFICATION",)

            materiality = max(
                (str(spec.materiality_weight or "MODERATE").upper() for spec in relevant_specs),
                key={"LOW": 0, "MODERATE": 1, "HIGH": 2, "CRITICAL": 3}.get,
                default="MODERATE",
            ) if relevant_specs else "MODERATE"
            decision_impact = "MATERIAL" if materiality in {"HIGH", "CRITICAL"} else "CONTEXTUAL"

            limitations: list[str] = []
            if metric == "trade_count" and population["Registry_trade_count"] and value is not None and population["Registry_trade_count"] != value:
                limitations.append(
                    f"TPS population ({value}) differs from direct Registry TRADE population ({population['Registry_trade_count']}); the two populations are not interchangeable."
                )

            dimension_label = ", ".join(spec.title for spec in relevant_specs) or "the authored claim decision context"
            state_phrase = {
                "COMPUTED": "computed",
                "INSUFFICIENT": "insufficient for computation",
                "UNAVAILABLE": "unavailable",
                "NOT_APPLICABLE": "not applicable",
            }.get(state, state.lower())
            value_text = cls._format_metric_value(metric, data)
            text = (
                f"{metric.replace('_', ' ').title()} is {state_phrase}"
                f" for the governed analytical population, with value {value_text}. "
                f"Its claim-level relevance is {dimension_label}."
            )
            if metric == "trade_count" and value is not None:
                text += f" The TPS trade population is {value}; the direct Registry TRADE population is {population['Registry_trade_count']}."
            if limitations:
                text += " " + " ".join(limitations)

            if str(getattr(profile, "claim_type", "")).upper() == "RISK":
                risk_text = cls._risk_metric_interpretation(
                    metric=metric,
                    value=value,
                    state=state,
                    metrics=metrics,
                    evidence=evidence,
                )
                if risk_text:
                    text = risk_text

            if decision_dimensions:
                text += " This interpretation does not recalculate the owning engine's output."

            interpretations.append(
                AnalyticalInterpretation(
                    metric=metric,
                    title=metric.replace("_", " ").title(),
                    state=state,
                    value=value,
                    unit=data.get("unit"),
                    population=population if metric in {"trade_count", "net_profit", "profit_factor", "max_drawdown", "sharpe", "sortino"} else None,
                    scope=intent.scope_summary,
                    source=data.get("source"),
                    calculation_basis="Already-materialized TPS/DAS output; CIL does not recalculate the value.",
                    interpretation=text,
                    limitations=tuple(dict.fromkeys(limitations)),
                    decision_dimensions=decision_dimensions,
                    evidence_refs=evidence_refs,
                    reasoning_refs=reasoning_refs,
                    verification_refs=verification_refs,
                    materiality=materiality,
                    decision_impact=decision_impact,
                    generated_at=generated_at,
                )
            )
        return tuple(interpretations)


    @classmethod
    def _risk_metric_interpretation(
        cls,
        *,
        metric: str,
        value: Any,
        state: str,
        metrics: Mapping[str, Mapping[str, Any]],
        evidence: Any,
    ) -> str | None:
        """Return a claim-specific descriptive interpretation for Risk metrics."""
        if state != "COMPUTED":
            return None

        limits = cls._explicit_risk_limits(evidence=evidence, metrics=metrics)
        numeric = cls._numeric(value)

        if metric in {"exposure_series", "gross_exposure_series", "net_exposure_series"}:
            return (
                "The claim-scoped Risk evidence contains an explicit timestamped exposure series. "
                "The series describes observed gross/net position exposure over the represented timestamps; it does not imply a policy threshold or risk-limit compliance conclusion."
            )
        if metric == "leverage":
            text = (
                f"Observed gross exposure relative to the latest explicit capital base is {numeric:.4f}. "
                "This is an observed leverage ratio, not a breach assessment."
                if numeric is not None
                else "Observed leverage is materialized from the owning Risk analytics engine."
            )
            if "leverage" in limits and numeric is not None:
                text += " An explicit leverage limit is also present in the claim context; any excess assessment is bounded to that independently evidenced limit."
            else:
                text += " No explicit leverage limit is evidenced in the current claim context."
            return text
        if metric in {"margin_utilization", "margin_stress", "margin_headroom"}:
            if numeric is None:
                return "The owning Risk engine has materialized the claim-scoped margin relationship; its source semantics remain authoritative."
            if metric == "margin_headroom":
                return (
                    f"Observed margin headroom is {numeric:,.2f} under the source expression used by DAS. "
                    "Reliance on this quantity is bounded by the source definition of buying_power."
                )
            label = metric.replace("_", " ")
            return f"Observed {label} is {numeric:.4f}. This is descriptive state derived from the supplied margin/capital or buying-power fields; no arbitrary threshold is applied."
        if metric in {"concentration", "symbol_concentration", "top_n_exposure_concentration"}:
            if metric == "concentration" and numeric is not None:
                return f"Observed latest identified-symbol concentration is {numeric:.2%}. This describes exposure composition and is not itself a control-limit breach."
            return "Observed symbol-level concentration is materialized from explicitly identified position evidence."
        if metric in {"position_size_distribution", "max_position_exposure", "median_position_exposure", "position_size_dispersion"}:
            return "The claim-scoped Risk evidence contains an observed position-size population; no standard or assumed position-size threshold is applied."
        if metric in {"drawdown_series", "rolling_drawdown", "drawdown_duration", "drawdown_velocity", "recovery_duration"}:
            return "Observed drawdown/recovery behavior is derived from explicit timestamped equity observations. The interpretation describes the represented equity path and does not infer unobserved periods."
        if metric in {"relative_spread", "spread_bps"}:
            if numeric is not None:
                return f"Observed quote liquidity is represented by an average relative spread of {numeric:.4f}{' bps' if metric == 'spread_bps' else ''} across valid quote observations. No liquidity threshold is assumed."
            return "Observed quote liquidity is represented by materialized relative-spread evidence."
        if metric in {"account_scope", "account_operating_state", "accounts"}:
            return "Account context is surfaced only from explicit account evidence; broker/provider identity is not used to infer environment or operating state."
        if metric in {"exposure_utilization", "exposure_utilization_series", "net_to_gross_exposure_ratio", "capital_to_exposure_series", "long_exposure_ratio", "short_exposure_ratio"}:
            return "This metric describes the observed relationship among claim-scoped position, capital and/or buying-power evidence; no policy threshold is inferred."
        return None

    @classmethod
    def _metric_value(
        cls,
        performance: Any,
        key: str,
        metrics: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> tuple[Any, str]:
        data = (metrics or {}).get(key)
        if data is not None:
            return data.get("value"), str(data.get("state", "UNAVAILABLE")).upper()
        value = cls._read(performance, key)
        return value, "COMPUTED" if value is not None else "UNAVAILABLE"

    @classmethod
    def _numeric(cls, value: Any) -> float | None:
        if isinstance(value, bool) or value is None:
            return None
        try:
            result = float(value)
        except (TypeError, ValueError):
            return None
        return result if result == result and abs(result) != float("inf") else None

    @classmethod
    def _relative_difference(cls, observed: Any, expected: Any) -> float | None:
        left = cls._numeric(observed)
        right = cls._numeric(expected)
        if left is None or right is None:
            return None
        scale = max(abs(left), abs(right), 1.0)
        return abs(left - right) / scale

    @classmethod
    def _negative_signal(cls, value: Any) -> bool:
        token = cls._token(value)
        return token in {
            "FAILED", "INVALID", "MISMATCH", "CONFLICT", "CONFLICTED", "BROKEN",
            "INCOMPLETE", "INSUFFICIENT", "LIMITED", "BLOCKED", "UNRECONCILED",
            "STALE", "EXPIRED", "REQUIRED", "NOT_RECONCILED", "NOT_SUPPORTED",
        }

    @classmethod
    def _reasoning_conflict_clusters(cls, reasoning: Any) -> list[dict[str, Any]]:
        raw = cls._read(reasoning, "conflicts", default=()) or ()
        clusters: dict[tuple[str, str], dict[str, Any]] = {}
        for item in raw:
            dimension = cls._token(cls._read(item, "dimension", default="UNKNOWN")) or "UNKNOWN"
            details = cls._read(item, "details", default={}) or {}
            key_type = cls._token(cls._read(details, "key_type", default="UNKNOWN")) or "UNKNOWN"
            cluster_key = (dimension, key_type)
            cluster = clusters.setdefault(
                cluster_key,
                {"dimension": dimension, "key_type": key_type, "count": 0, "evidence_ids": [], "conflict_ids": []},
            )
            cluster["count"] += 1
            evidence_ids = cls._read(item, "evidence_ids", default=()) or ()
            conflict_id = cls._read(item, "conflict_id")
            cluster["evidence_ids"].extend(str(v) for v in evidence_ids if v is not None)
            if conflict_id:
                cluster["conflict_ids"].append(str(conflict_id))
        for cluster in clusters.values():
            cluster["evidence_ids"] = list(dict.fromkeys(cluster["evidence_ids"]))[:12]
            cluster["conflict_ids"] = list(dict.fromkeys(cluster["conflict_ids"]))[:12]
        return sorted(clusters.values(), key=lambda item: (-int(item["count"]), item["dimension"], item["key_type"]))

    @classmethod
    def _deep_trading_signal_findings(
        cls,
        *,
        evidence: Any,
        performance: Any,
        analytics: Any,
        reasoning: Any,
        verification: Any,
        temporal: Any,
        claim_id: int | None,
        version_number: int | None,
        generated_at: str | None,
        profile: Any,
    ) -> tuple[list[ClaimFinding], list[Mapping[str, Any]]]:
        """Emit conservative higher-order trading findings.

        These checks only compare already-materialized state or consume explicit
        reconciliation/validation state. They never replace a TPS/DAS/TVS value.
        """
        metrics = cls._metric_catalog(performance, analytics)
        counts = cls._evidence_counts(evidence)
        findings: list[ClaimFinding] = []
        iis_signals: list[Mapping[str, Any]] = []

        profile_signals = {str(item).strip() for item in getattr(profile, "finding_signals", ())}

        def add_signal(
            signal: str,
            *,
            title: str,
            observation: str,
            materiality: str,
            decision_dimension: str | None,
            analytical_basis: tuple[str, ...] = (),
            evidence_basis: tuple[str, ...] = (),
            reasoning_basis: tuple[str, ...] = (),
            verification_basis: tuple[str, ...] = (),
            recommendation: str | None = None,
            confidence: str = "HIGH",
            trust_impact: str | None = None,
            revalidation_impact: str | None = None,
        ) -> None:
            if signal not in profile_signals:
                return
            reasoning_basis = tuple(dict.fromkeys(reasoning_basis))
            evidence_basis = tuple(dict.fromkeys(evidence_basis))
            analytical_basis = tuple(dict.fromkeys(analytical_basis))
            verification_basis = tuple(dict.fromkeys(verification_basis))
            finding = ClaimFinding(
                finding_type=signal.upper(),
                title=title,
                observation=observation,
                analytical_signal=signal,
                evidence_basis=evidence_basis,
                analytical_basis=analytical_basis,
                reasoning_basis=reasoning_basis,
                affected_metrics=analytical_basis,
                affected_evidence=evidence_basis,
                materiality=materiality,
                verification_impact=(
                    f"Current TVS state is {cls._token(cls._read(verification, 'verification_state', 'state', default='NOT_AVAILABLE'))}."
                    if verification is not None else "TVS state is not materialized."
                ),
                trust_impact=trust_impact or "Claim-level trust contribution should remain bounded by this signal until the relevant state is reconciled.",
                revalidation_impact=revalidation_impact or "Revalidate this signal when the underlying evidence or analytical state materially changes.",
                confidence=confidence,
                status="MATERIALIZED",
                recommendation=recommendation,
                decision_dimension=decision_dimension,
                decision_impact="MATERIAL" if materiality in {"HIGH", "CRITICAL"} else "CONTEXTUAL",
                reliance_impact="CONSTRAINED" if materiality in {"HIGH", "CRITICAL"} else "INFORMATIONAL",
                interpretation=observation,
                lineage=FindingLineage(
                    rule_id=f"CIL.SIGNAL.{signal}",
                    claim_id=claim_id,
                    version_number=version_number,
                    evidence_refs=evidence_basis,
                    analytic_refs=analytical_basis,
                    reasoning_refs=reasoning_basis,
                    verification_refs=verification_basis,
                    decision_dimension=decision_dimension,
                    generated_at=generated_at,
                    source_profile=getattr(getattr(profile, "contract", None), "contract_version", None),
                ),
            )
            findings.append(finding)
            if materiality in {"HIGH", "CRITICAL"}:
                iis_signals.append({
                    "signal_type": signal.upper(),
                    "materiality": materiality,
                    "observation": observation,
                    "decision_dimension": decision_dimension,
                    "evidence_refs": list(evidence_basis),
                    "analytics_refs": list(analytical_basis),
                    "reasoning_refs": list(reasoning_basis),
                    "verification_refs": list(verification_basis),
                    "boundary": "HANDOFF_ONLY",
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "generated_at": generated_at,
                })

        net_profit, net_state = cls._metric_value(performance, "net_profit", metrics)
        gross_profit, gp_state = cls._metric_value(performance, "gross_profit", metrics)
        gross_loss, gl_state = cls._metric_value(performance, "gross_loss", metrics)
        if all(state == "COMPUTED" for state in (net_state, gp_state, gl_state)):
            expected_net = cls._numeric(gross_profit)
            gross_loss_num = cls._numeric(gross_loss)
            observed_net = cls._numeric(net_profit)
            if expected_net is not None and gross_loss_num is not None and observed_net is not None:
                expected_net -= gross_loss_num
                diff_ratio = cls._relative_difference(observed_net, expected_net)
                if diff_ratio is not None and diff_ratio > 1e-6:
                    add_signal(
                        "performance_reproduction_gap",
                        title="Performance reproduction gap",
                        observation=(
                            f"The materialized TPS profitability identity does not reconcile: net profit {observed_net} "
                            f"differs from gross profit {gross_profit} minus gross loss {gross_loss}."
                        ),
                        materiality="HIGH",
                        decision_dimension="PERFORMANCE",
                        analytical_basis=("net_profit", "gross_profit", "gross_loss"),
                        evidence_basis=("TRADE",),
                        recommendation="Audit the owning TPS population and source P&L observations before relying on the reported performance result.",
                        confidence="HIGH",
                    )

        # Execution lifecycle representation.
        for key, label in (
            ("order_execution_conversion", "Order-to-execution representation"),
            ("execution_trade_conversion", "Execution-to-trade representation"),
            ("deal_trade_conversion", "Deal-to-trade representation"),
        ):
            value, state = cls._metric_value(performance, key, metrics)
            numeric = cls._numeric(value)
            if state == "COMPUTED" and numeric is not None and numeric < 0.999999:
                add_signal(
                    "execution_representation_gap",
                    title="Execution representation gap",
                    observation=f"{label} is {numeric:.3f}, so the materialized execution chain is not fully represented in downstream trading records.",
                    materiality="HIGH",
                    decision_dimension="EXECUTION",
                    analytical_basis=(key,),
                    evidence_basis=("ORDER", "EXECUTION", "TRADE") if key != "deal_trade_conversion" else ("DEAL", "TRADE"),
                    recommendation="Review the source linkage and conversion population before treating execution evidence as complete.",
                    confidence="HIGH",
                    revalidation_impact="Revalidate after order/execution/trade linkage is corrected or materially changed.",
                )
                break

        # Position-specific reconciliation conflicts.
        position_conflicts = [
            item for item in cls._reasoning_conflict_clusters(reasoning)
            if "POSITION" in str(item.get("key_type", "")) or "POSITION" in str(item.get("dimension", ""))
        ]
        if position_conflicts:
            total = sum(int(item["count"]) for item in position_conflicts)
            evidence_ids = tuple(
                eid
                for item in position_conflicts
                for eid in item.get("evidence_ids", ())
            )[:12]
            add_signal(
                "position_reconciliation_break",
                title="Position reconciliation break",
                observation=f"The evidence-reasoning state contains {total} unresolved position-related reconciliation conflict(s).",
                materiality="HIGH",
                decision_dimension="POSITION_MANAGEMENT",
                evidence_basis=("POSITION",),
                reasoning_basis=tuple(f"CONFLICT_CLUSTER:{item['dimension']}:{item['key_type']}" for item in position_conflicts),
                recommendation="Resolve the position reconciliation population before making higher-assurance position-management claims.",
                confidence="HIGH",
                revalidation_impact="Revalidate position continuity after the affected source records are reconciled.",
            )

        # Pricing validation / reconciliation signal.
        price_validation, pv_state = cls._metric_value(performance, "price_validation", metrics)
        pv_numeric = cls._numeric(price_validation)
        price_conflicts = [
            item for item in cls._reasoning_conflict_clusters(reasoning)
            if str(item.get("dimension", "")).upper() == "PRICE"
        ]
        if (pv_state == "COMPUTED" and pv_numeric is not None and pv_numeric < 0.999999) or price_conflicts:
            add_signal(
                "pricing_anomaly",
                title="Pricing validation exception",
                observation=(
                    f"Price validation is {pv_numeric:.3f}." if pv_numeric is not None else
                    f"The evidence-reasoning state contains {sum(int(item['count']) for item in price_conflicts)} unresolved price conflict(s)."
                ),
                materiality="HIGH" if price_conflicts else "MODERATE",
                decision_dimension="MARKET_CONTEXT",
                analytical_basis=("price_validation",) if pv_numeric is not None else (),
                evidence_basis=("PRICE", "QUOTE"),
                reasoning_basis=tuple(f"CONFLICT_CLUSTER:{item['dimension']}:{item['key_type']}" for item in price_conflicts),
                recommendation="Review price-source provenance, timing and execution-price reconciliation before relying on price-context conclusions.",
                confidence="HIGH" if price_conflicts or pv_numeric is not None else "MODERATE",
            )

        # Trade lifecycle completeness.
        lifecycle_value = None
        lifecycle_key = None
        for key in ("trade_lifecycle_completeness", "lifecycle_completeness"):
            candidate, state = cls._metric_value(performance, key, metrics)
            numeric = cls._numeric(candidate)
            if state == "COMPUTED" and numeric is not None:
                lifecycle_value = numeric
                lifecycle_key = key
                break
        if lifecycle_value is not None and lifecycle_value < 0.999999:
            add_signal(
                "trade_completeness_gap",
                title="Trade lifecycle completeness gap",
                observation=f"{lifecycle_key} is {lifecycle_value:.3f}; the materialized trading lifecycle does not provide complete order/execution/trade/deal continuity.",
                materiality="HIGH",
                decision_dimension="TRADING_ACTIVITY",
                analytical_basis=(lifecycle_key,),
                evidence_basis=("TRADE", "ORDER", "EXECUTION", "DEAL"),
                recommendation="Review missing or unlinked lifecycle records before treating the trading activity population as complete.",
                confidence="HIGH",
            )

        # Explicit temporal trigger; this is a state signal, not an invented
        # prediction. It keeps the claim-level intelligence aligned with the
        # Temporal Trust owner.
        temporal_required = cls._read(temporal, "revalidation_required", default=None)
        temporal_state = cls._token(cls._read(temporal, "current_state", "state", default=""))
        temporal_reasons = tuple(str(v) for v in (cls._read(temporal, "reasons", "revalidation_reasons", default=()) or ()))
        if temporal_required is True and "revalidation_requirement" in profile_signals:
            add_signal(
                "revalidation_requirement",
                title="Revalidation requirement",
                observation=(
                    f"Temporal Trust requires targeted revalidation for the claim. Current temporal state is {temporal_state or 'NOT_MATERIALIZED'}."
                    + (f" Reasons: {'; '.join(temporal_reasons[:5])}." if temporal_reasons else "")
                ),
                materiality="HIGH",
                decision_dimension=None,
                reasoning_basis=("TEMPORAL_TRUST",),
                recommendation="Revalidate only the claim-scoped inputs identified by Temporal Trust before higher-assurance reliance.",
                confidence="HIGH",
                revalidation_impact="Temporal Trust has an open revalidation requirement.",
            )

        return findings, iis_signals

    @classmethod
    def _analytical_consistency_findings(
        cls,
        *,
        performance: Any,
        analytics: Any,
        evidence: Any,
        claim_id: int | None,
        version_number: int | None,
        generated_at: str | None,
        profile: Any,
        verification: Any,
    ) -> list[ClaimFinding]:
        """Check internal coherence of already-materialized metrics.

        These are control tests over outputs owned by TPS/DAS. A failed check
        becomes a finding; CIL never substitutes a corrected metric value.
        """
        metrics = cls._metric_catalog(performance, analytics)
        findings: list[ClaimFinding] = []

        checks: list[tuple[str, str, tuple[str, ...], tuple[str, ...], str]] = []
        pairs = (
            ("profit_factor", "gross_profit", "gross_loss"),
            ("expectancy", "net_profit", "trade_count"),
            ("payoff_ratio", "average_win", "average_loss"),
            ("win_rate", "winning_trades", "trade_count"),
            ("loss_rate", "losing_trades", "trade_count"),
            ("recovery_factor", "net_profit", "max_drawdown"),
        )
        for target, left, right in pairs:
            tv, ts = cls._metric_value(performance, target, metrics)
            lv, ls = cls._metric_value(performance, left, metrics)
            rv, rs = cls._metric_value(performance, right, metrics)
            if not all(state == "COMPUTED" for state in (ts, ls, rs)):
                continue
            t = cls._numeric(tv); l = cls._numeric(lv); r = cls._numeric(rv)
            if t is None or l is None or r is None:
                continue
            if target == "profit_factor":
                if r <= 0:
                    continue
                expected = l / r
            elif target == "expectancy":
                if r <= 0:
                    continue
                expected = l / r
            elif target == "payoff_ratio":
                if r <= 0:
                    continue
                expected = l / r
            elif target in {"win_rate", "loss_rate"}:
                if r <= 0:
                    continue
                expected = l / r
            else:
                if r <= 0:
                    continue
                expected = l / r
            rel = cls._relative_difference(t, expected)
            if rel is not None and rel > 1e-6:
                checks.append((
                    target,
                    f"{target.replace('_', ' ').title()} is {t:.6g}, while the materialized inputs imply {expected:.6g}.",
                    (target, left, right),
                    ("TRADE",),
                    "HIGH" if target in {"profit_factor", "expectancy", "payoff_ratio"} else "MODERATE",
                ))

        # Claim-scoped TPS drawdown is calculated from the ordered trade P&L path.
        # Therefore the maximum drawdown cannot exceed the absolute sum of
        # negative P&L observations from that same trade population. A breach is
        # an analytical integrity exception; CIL does not replace either metric.
        workspace_scope = bool(cls._read(performance, "workspace_scope", default=False))
        max_drawdown, max_drawdown_state = cls._metric_value(
            performance,
            "max_drawdown",
            metrics,
        )
        gross_loss, gross_loss_state = cls._metric_value(
            performance,
            "gross_loss",
            metrics,
        )
        drawdown = cls._numeric(max_drawdown)
        gross_loss_numeric = cls._numeric(gross_loss)
        if (
            not workspace_scope
            and max_drawdown_state == "COMPUTED"
            and gross_loss_state == "COMPUTED"
            and drawdown is not None
            and gross_loss_numeric is not None
        ):
            tolerance = max(abs(gross_loss_numeric) * 1e-9, 1e-9)
            if drawdown > gross_loss_numeric + tolerance:
                checks.append((
                    "risk_population_integrity",
                    (
                        f"Claim-scoped TPS max drawdown {drawdown:,.2f} exceeds the "
                        f"gross-loss bound {gross_loss_numeric:,.2f} for the same "
                        "materialized trading result. Under the claim trade-P&L "
                        "risk path, this indicates a population/state integrity "
                        "exception rather than a value to be corrected by CIL."
                    ),
                    ("max_drawdown", "gross_loss", "trade_count"),
                    ("TRADE",),
                    "HIGH",
                ))

        # Registry/TPS population difference is a scope finding, not a failed
        # calculation. It becomes material only when both populations exist.
        trade_count, trade_state = cls._metric_value(performance, "trade_count", metrics)
        registry_count = cls._evidence_counts(evidence).get("TRADE", 0)
        tc = cls._numeric(trade_count)
        if trade_state == "COMPUTED" and tc is not None and registry_count > 0 and abs(tc - registry_count) > 0:
            rel_gap = abs(tc - registry_count) / max(tc, registry_count, 1.0)
            if rel_gap >= 0.01:
                checks.append((
                    "population_scope_difference",
                    f"TPS reports a trading population of {int(tc)} while the direct Registry TRADE population is {registry_count}. These populations are not interchangeable without a governed eligibility explanation.",
                    ("trade_count",),
                    ("TRADE",),
                    "HIGH" if rel_gap >= 0.10 else "MODERATE",
                ))

        for check, observation, analytic_basis, evidence_basis, materiality in checks:
            findings.append(
                ClaimFinding(
                    finding_type="ANALYTICAL_CONSISTENCY",
                    title=observation.split(".")[0],
                    observation=observation,
                    analytical_signal=check,
                    evidence_basis=evidence_basis,
                    analytical_basis=analytic_basis,
                    reasoning_basis=(),
                    affected_metrics=analytic_basis,
                    affected_evidence=evidence_basis,
                    materiality=materiality,
                    verification_impact="The verification layer remains authoritative; this finding identifies an analytical consistency exception only.",
                    trust_impact="The claim-level interpretation should remain bounded until the consistency exception is explained by the owning calculation context.",
                    revalidation_impact="Revalidate after the owning analytical population or calculation context changes.",
                    confidence="HIGH",
                    status="MATERIALIZED",
                    recommendation="Audit the owning TPS/DAS output and its governed population; do not replace the canonical metric in Claim Intelligence.",
                    decision_dimension="PERFORMANCE" if check != "population_scope_difference" else "REPRESENTATION",
                    decision_impact="MATERIAL" if materiality == "HIGH" else "CONTEXTUAL",
                    reliance_impact="CONSTRAINED",
                    interpretation=observation,
                    lineage=FindingLineage(
                        rule_id=f"CIL.CHECK.{check}",
                        claim_id=claim_id,
                        version_number=version_number,
                        evidence_refs=evidence_basis,
                        analytic_refs=analytic_basis,
                        verification_refs=(),
                        decision_dimension="PERFORMANCE" if check != "population_scope_difference" else "REPRESENTATION",
                        generated_at=generated_at,
                        source_profile=getattr(getattr(profile, "contract", None), "contract_version", None),
                    ),
                )
            )
        return findings

    @classmethod
    def _explicit_risk_limits(
        cls,
        *,
        evidence: Any,
        metrics: Mapping[str, Mapping[str, Any]],
    ) -> dict[str, tuple[float, str]]:
        """Resolve only explicitly supplied risk-limit facts.

        Limits are never inferred from common market practice, from observed
        metrics, or from a default policy. A limit must be present under an
        explicitly named limit/ceiling field in materialized evidence or an
        already-materialized analytics output.
        """
        aliases = {
            "leverage": (
                "leverage_limit",
                "max_leverage",
                "leverage_ceiling",
                "allowed_leverage",
            ),
            "concentration": (
                "concentration_limit",
                "max_concentration",
                "concentration_ceiling",
                "allowed_concentration",
            ),
            "position_size": (
                "position_size_limit",
                "max_position_size",
                "position_exposure_limit",
                "max_position_exposure_limit",
            ),
            "margin_stress": (
                "margin_stress_limit",
                "max_margin_stress",
                "margin_stress_ceiling",
                "margin_utilization_limit",
                "max_margin_utilization",
                "margin_limit",
                "max_margin",
            ),
        }
        resolved: dict[str, tuple[float, str]] = {}

        def add_from_mapping(mapping: Any, source: str, depth: int = 0) -> None:
            if depth > 4 or not isinstance(mapping, Mapping):
                return
            for risk_name, keys in aliases.items():
                if risk_name in resolved:
                    continue
                for key in keys:
                    if key not in mapping:
                        continue
                    numeric = cls._numeric(mapping.get(key))
                    if numeric is not None:
                        resolved[risk_name] = (numeric, f"{source}.{key}")
                        break
            for key in ("risk_limits", "limits", "risk_policy", "control_limits"):
                nested = mapping.get(key)
                if isinstance(nested, Mapping):
                    add_from_mapping(nested, f"{source}.{key}", depth + 1)

        add_from_mapping(evidence, "evidence")

        # Materialized analytics may carry an explicit policy/limit record. The
        # observed metric itself is never treated as a limit.
        for risk_name, keys in aliases.items():
            if risk_name in resolved:
                continue
            for key in keys:
                data = metrics.get(key)
                if not isinstance(data, Mapping):
                    continue
                if str(data.get("state", "")).upper() != "COMPUTED":
                    continue
                numeric = cls._numeric(data.get("value"))
                if numeric is not None:
                    resolved[risk_name] = (numeric, f"analytics.{key}")
                    break

        return resolved

    @classmethod
    def _risk_series_rows(
        cls,
        metrics: Mapping[str, Mapping[str, Any]],
        key: str,
    ) -> list[tuple[str, float]]:
        data = metrics.get(key) or {}
        if str(data.get("state", "")).upper() != "COMPUTED":
            return []
        value = data.get("value")
        raw = list(value) if isinstance(value, (list, tuple)) else []
        rows: list[tuple[str, float]] = []
        for item in raw:
            if not isinstance(item, Mapping):
                continue
            timestamp = cls._text(item.get("timestamp") or item.get("date") or item.get("period"))
            numeric = cls._numeric(item.get("value"))
            if timestamp and numeric is not None:
                rows.append((timestamp, numeric))
        return rows

    @classmethod
    def _risk_claim_narratives(
        cls,
        *,
        metrics: Mapping[str, Mapping[str, Any]],
        evidence: Any,
        reasoning: Any,
        verification: Any,
        profile: Any,
    ) -> tuple[list[str], list[str], list[str], list[str], list[str], list[str]]:
        """Produce value-bearing, bounded Risk observations from DAS/TVS state."""
        strengths: list[str] = []
        limitations: list[str] = []
        risks: list[str] = []
        controls: list[str] = []
        recommendations: list[str] = []
        revalidation: list[str] = []

        def data(key: str) -> Mapping[str, Any]:
            value = metrics.get(key) or {}
            return value if isinstance(value, Mapping) else {}

        def computed(key: str) -> bool:
            return str(data(key).get("state", "")).upper() == "COMPUTED"

        def value(key: str) -> Any:
            return data(key).get("value")

        def numeric(key: str) -> float | None:
            return cls._numeric(value(key)) if computed(key) else None

        def latest_series(key: str) -> tuple[float | None, str | None]:
            rows = cls._risk_series_rows(metrics, key)
            if not rows:
                return (None, None)
            value, timestamp = rows[-1][1], rows[-1][0]
            return value, cls._format_text_timestamp(timestamp)

        def fmt_number(value_: float | None) -> str:
            return "not supplied" if value_ is None else f"{value_:,.4f}"

        def fmt_percent(value_: float | None) -> str:
            return "not supplied" if value_ is None else f"{value_:.2%}"

        # Exposure: show actual materialized state rather than merely saying the
        # dimension is observable. Prefer the timestamped Risk series when present.
        gross = numeric("gross_exposure")
        net = numeric("net_exposure")
        latest_gross, gross_ts = latest_series("gross_exposure_series")
        latest_net, net_ts = latest_series("net_exposure_series")
        if latest_gross is not None or gross is not None:
            gross_value = latest_gross if latest_gross is not None else gross
            net_value = latest_net if latest_net is not None else net
            timestamp_note = f" at {cls._format_text_timestamp(gross_ts)}" if gross_ts else ""
            strengths.append(
                f"Observed Risk exposure{timestamp_note}: gross exposure {fmt_number(gross_value)} and net exposure {fmt_number(net_value)} are materialized for the claim-scoped population."
            )
        else:
            limitations.append(
                "Claim-scoped Risk exposure cannot currently be characterized from computed DAS outputs."
            )

        # Concentration: use the actual latest identified-symbol concentration.
        concentration = numeric("symbol_concentration")
        if concentration is None:
            concentration = numeric("concentration")
        latest_conc, conc_ts = latest_series("concentration_series")
        if latest_conc is not None:
            concentration = latest_conc
        if concentration is not None:
            ts_note = f" at {cls._format_text_timestamp(conc_ts)}" if conc_ts else ""
            strengths.append(
                f"Observed identified-symbol concentration is {fmt_percent(concentration)}{ts_note}; this describes exposure composition and is not itself a limit-breach finding."
            )
        else:
            limitations.append("Symbol-level concentration could not be characterized from the materialized Risk evidence.")

        # Leverage / margin: actual values plus explicit-limit boundary.
        leverage = numeric("leverage")
        latest_lev, lev_ts = latest_series("leverage_series")
        if latest_lev is not None:
            leverage = latest_lev
        margin_util = numeric("margin_utilization")
        latest_mu, mu_ts = latest_series("margin_utilization_series")
        if latest_mu is not None:
            margin_util = latest_mu
        margin_stress = numeric("margin_stress")
        latest_ms, ms_ts = latest_series("margin_stress_series")
        if latest_ms is not None:
            margin_stress = latest_ms

        if leverage is not None or margin_util is not None or margin_stress is not None:
            fragments: list[str] = []
            if leverage is not None:
                fragments.append(f"leverage {leverage:.4f}x")
            if margin_util is not None:
                fragments.append(f"margin utilization {fmt_percent(margin_util)}")
            if margin_stress is not None:
                fragments.append(f"margin stress {margin_stress:.4f}")
            timestamp = lev_ts or mu_ts or ms_ts
            suffix = f" at {cls._format_text_timestamp(timestamp)}" if timestamp else ""
            strengths.append(
                "Observed leverage/margin state" + suffix + ": " + "; ".join(fragments) + "."
            )
        else:
            limitations.append("Leverage and margin state are not sufficiently materialized to describe current Risk financing state.")

        # Position sizing.
        max_position = numeric("max_position_exposure")
        median_position = numeric("median_position_exposure")
        if max_position is not None or median_position is not None:
            fragments = []
            if max_position is not None:
                fragments.append(f"maximum observed position exposure {max_position:,.2f}")
            if median_position is not None:
                fragments.append(f"median position exposure {median_position:,.2f}")
            strengths.append(
                "Observed position sizing: " + "; ".join(fragments) + ". No standard or assumed size limit is applied."
            )

        # Drawdown / recovery.
        drawdown, dd_ts = latest_series("drawdown_series")
        recovery = numeric("recovery_duration")
        if drawdown is not None:
            text = f"Latest observed drawdown is {drawdown:.4f}" + (f" at {cls._format_text_timestamp(dd_ts)}" if dd_ts else "") + "."
            if recovery is not None:
                text += f" Longest materialized recovery duration is {recovery:,.0f} seconds."
            strengths.append(text)
        elif computed("max_drawdown"):
            max_dd = numeric("max_drawdown")
            strengths.append(f"Maximum drawdown is materialized at {fmt_number(max_dd)} from the owning Risk/financial analytical state.")
        else:
            limitations.append("Timestamped equity observations are insufficient to establish a temporal drawdown/recovery path.")

        # Account context. This may be projected from explicit account fields embedded
        # in Risk evidence; it is still explicit and never inferred from provider identity.
        accounts = value("accounts")
        account_scope = value("account_scope")
        account_state = value("account_operating_state")
        account_count = len(accounts) if isinstance(accounts, (list, tuple, set)) else 0
        if computed("accounts") and account_count:
            strengths.append(f"Explicit account identity context covers {account_count} distinct account observation(s) in the Risk evidence population.")
        else:
            limitations.append(
                "Risk account identity context is unavailable because no explicit account identifier was present in the claim-scoped Risk evidence."
            )
        if computed("account_scope") and account_scope:
            strengths.append("Explicit account environment/scope attributes are materialized; no environment is inferred from provider identity.")
        if computed("account_operating_state") and account_state:
            strengths.append("Explicit account operating-state observations are materialized and remain bounded to the supplied state fields.")

        # Explicit limit gating. Absence of a limit is a limitation, not an implied breach.
        limits = cls._explicit_risk_limits(evidence=evidence, metrics=metrics)
        if not limits:
            limitations.append(
                "No explicit leverage, concentration, position-size, or margin-stress limit evidence is materialized; threshold-excess conclusions are therefore not established."
            )
        else:
            controlled = ", ".join(sorted(limits.keys()))
            controls.append(f"Explicit Risk limit evidence is materialized for: {controlled}. Threshold conclusions are bounded to those supplied limits.")

        # Controls are ONLY explicit governed control/policy records. Position, margin,
        # buying-power and other Risk-state evidence are deliberately not reclassified as controls.
        counts = cls._evidence_counts(evidence)
        explicit_control_classes = (
            "RISK_LIMIT", "LIMIT_RECORD", "CONTROL_RECORD", "GOVERNED_CONTROL",
            "CONTROL_EVIDENCE", "POLICY_RECORD", "RISK_POLICY",
        )
        observed_control_classes = [
            f"{key}={int(counts.get(key, 0))}"
            for key in explicit_control_classes
            if int(counts.get(key, 0) or 0) > 0
        ]
        if observed_control_classes:
            controls.append(
                "Explicit governed Risk-control evidence is present: " + ", ".join(observed_control_classes) + "."
            )
        else:
            limitations.append(
                "No explicit governed Risk-control or policy record is materialized; POSITION, MARGIN, BUYING_POWER and other Risk-state evidence are observations, not controls."
            )

        conflicts = cls._reasoning_conflicts(reasoning)
        if conflicts:
            risks.append(
                f"Evidence Reasoning retains {conflicts:,} unresolved reconciliation conflict(s) affecting the claim-scoped Risk state."
            )
            recommendations.append(
                "Resolve the affected reconciliation population before higher-assurance reliance on the impacted Risk dimensions."
            )

        if computed("relative_spread") or computed("spread_bps"):
            spread_bps = numeric("spread_bps")
            if spread_bps is not None:
                strengths.append(f"Observed quote liquidity is materialized at an average relative spread of {spread_bps:.2f} bps across valid quote observations.")
            else:
                strengths.append("Observed quote liquidity is materialized through relative-spread evidence from valid bid/ask observations.")

        if computed("margin_headroom"):
            limitations.append(
                "Margin headroom is source-semantic (buying power minus used margin in the owning DAS expression); reliance depends on the source definition of buying_power."
            )

        verification_state, verification_band = cls._verification_state(verification)
        if verification_band in {"LIMITED", "INCONCLUSIVE", "INSUFFICIENT", "BLOCKED"}:
            limitations.append(
                f"TVS reports {verification_band}; higher-assurance reliance on the Risk interpretation remains bounded by the current verification state."
            )

        declared_triggers = tuple(getattr(profile, "revalidation_triggers", ()) or ())
        for trigger in declared_triggers:
            revalidation.append(
                f"Revalidate Risk interpretation after material change to {str(trigger).replace('_', ' ')} or its claim-scoped evidence/analytics state."
            )

        return (
            list(dict.fromkeys(strengths)),
            list(dict.fromkeys(limitations)),
            list(dict.fromkeys(risks)),
            list(dict.fromkeys(controls)),
            list(dict.fromkeys(recommendations)),
            list(dict.fromkeys(revalidation)),
        )

    @classmethod
    def _deep_risk_signal_findings(
        cls,
        *,
        evidence: Any,
        performance: Any,
        analytics: Any,
        reasoning: Any,
        verification: Any,
        temporal: Any,
        claim_id: int | None,
        version_number: int | None,
        generated_at: str | None,
        profile: Any,
    ) -> tuple[list[ClaimFinding], list[Mapping[str, Any]]]:
        """Emit bounded Risk signals from materialized observations only."""
        metrics = cls._metric_catalog(performance, analytics)
        profile_signals = {str(item).strip() for item in getattr(profile, "finding_signals", ())}
        limits = cls._explicit_risk_limits(evidence=evidence, metrics=metrics)
        findings: list[ClaimFinding] = []
        iis_signals: list[Mapping[str, Any]] = []

        def add_signal(
            signal: str,
            *,
            title: str,
            observation: str,
            materiality: str,
            decision_dimension: str | None,
            analytical_basis: tuple[str, ...] = (),
            evidence_basis: tuple[str, ...] = (),
            reasoning_basis: tuple[str, ...] = (),
            recommendation: str | None = None,
            confidence: str = "HIGH",
            revalidation_impact: str | None = None,
        ) -> None:
            if signal not in profile_signals:
                return
            finding = ClaimFinding(
                finding_type=signal.upper(),
                title=title,
                observation=observation,
                analytical_signal=signal,
                evidence_basis=tuple(dict.fromkeys(evidence_basis)),
                analytical_basis=tuple(dict.fromkeys(analytical_basis)),
                reasoning_basis=tuple(dict.fromkeys(reasoning_basis)),
                affected_metrics=tuple(dict.fromkeys(analytical_basis)),
                affected_evidence=tuple(dict.fromkeys(evidence_basis)),
                materiality=materiality,
                verification_impact=(
                    f"Current TVS state is {cls._token(cls._read(verification, 'verification_state', 'state', default='NOT_AVAILABLE'))}."
                ),
                trust_impact="Claim-level trust contribution remains bounded by the observed Risk signal and its evidence scope.",
                revalidation_impact=revalidation_impact or "Revalidate when the underlying Risk evidence, analytics or verification state materially changes.",
                confidence=confidence,
                status="MATERIALIZED",
                recommendation=recommendation,
                decision_dimension=decision_dimension,
                decision_impact="MATERIAL" if materiality in {"HIGH", "CRITICAL"} else "CONTEXTUAL",
                reliance_impact="CONSTRAINED" if materiality in {"HIGH", "CRITICAL"} else "INFORMATIONAL",
                interpretation=observation,
                lineage=FindingLineage(
                    rule_id=f"CIL.RISK.SIGNAL.{signal}",
                    claim_id=claim_id,
                    version_number=version_number,
                    evidence_refs=tuple(dict.fromkeys(evidence_basis)),
                    analytic_refs=tuple(dict.fromkeys(analytical_basis)),
                    reasoning_refs=tuple(dict.fromkeys(reasoning_basis)),
                    decision_dimension=decision_dimension,
                    generated_at=generated_at,
                    source_profile=getattr(getattr(profile, "contract", None), "contract_version", None),
                ),
            )
            findings.append(finding)
            if materiality in {"HIGH", "CRITICAL"}:
                iis_signals.append({
                    "signal_type": signal.upper(),
                    "materiality": materiality,
                    "observation": observation,
                    "decision_dimension": decision_dimension,
                    "evidence_refs": list(dict.fromkeys(evidence_basis)),
                    "analytics_refs": list(dict.fromkeys(analytical_basis)),
                    "reasoning_refs": list(dict.fromkeys(reasoning_basis)),
                    "verification_refs": [],
                    "boundary": "HANDOFF_ONLY",
                    "claim_id": claim_id,
                    "version_number": version_number,
                    "generated_at": generated_at,
                })

        def metric(key: str) -> tuple[Any, str]:
            return cls._metric_value(performance, key, metrics)

        # A material unresolved reconciliation population is a bounded Risk
        # investigation handoff when it affects the current claim scope. This
        # does not attribute intent or create an investigative hypothesis.
        unresolved_conflicts = cls._reasoning_conflicts(reasoning)
        if unresolved_conflicts > 0:
            conflict_clusters = cls._reasoning_conflict_clusters(reasoning)
            affected_types = tuple(sorted({
                str(item.get("key_type")).upper()
                for item in conflict_clusters
                if item.get("key_type")
            }))
            affected_dimensions = tuple(sorted({
                str(item.get("dimension")).upper()
                for item in conflict_clusters
                if item.get("dimension")
            }))
            add_signal(
                "material_reconciliation_exception",
                title="Material reconciliation exception affecting Risk state",
                observation=(
                    f"Evidence Reasoning retains {unresolved_conflicts:,} unresolved reconciliation conflict(s) in the claim-scoped Risk state."
                    + (f" Affected evidence classes include: {', '.join(affected_types[:8])}." if affected_types else "")
                    + (f" Affected reasoning dimensions include: {', '.join(affected_dimensions[:6])}." if affected_dimensions else "")
                    + " This is a bounded data/reconciliation exception, not a misconduct or intent conclusion."
                ),
                materiality="HIGH",
                decision_dimension="RISK_CONTROLS_AND_CONTINUITY",
                evidence_basis=affected_types or ("CLAIM_SCOPE",),
                reasoning_basis=("CLAIM_REASONING_STATE",),
                recommendation="Resolve the affected reconciliation population and revalidate the impacted Risk dimensions before higher-assurance reliance.",
            )

        # Deterioration is based on direction across explicit timestamps, not on
        # an arbitrary severity threshold.
        drawdown_rows = cls._risk_series_rows(metrics, "drawdown_series")
        if len(drawdown_rows) >= 2:
            previous = drawdown_rows[-2][1]
            latest = drawdown_rows[-1][1]
            if latest < previous:
                add_signal(
                    "drawdown_deterioration",
                    title="Observed drawdown deterioration",
                    observation=(
                        f"The latest materialized drawdown is {latest:.4f}, more negative than the previous observed value {previous:.4f}."
                    ),
                    materiality="HIGH",
                    decision_dimension="DRAWDOWN_STRESS",
                    analytical_basis=("drawdown_series",),
                    evidence_basis=("EQUITY",),
                    recommendation="Review the timestamped equity path and associated evidence around the observed deterioration before higher-assurance reliance.",
                )

        concentration_rows = cls._risk_series_rows(metrics, "concentration_series")
        if len(concentration_rows) >= 1:
            latest_conc = concentration_rows[-1][1]
            add_signal(
                "exposure_concentration_observed",
                title="Observed exposure concentration",
                observation=(
                    f"The latest timestamped Risk snapshot has identified-symbol concentration of {latest_conc:.2%}. This is an observation, not a breach assessment."
                ),
                materiality="CONTEXTUAL",
                decision_dimension="CONCENTRATION",
                analytical_basis=("concentration_series", "symbol_concentration"),
                evidence_basis=("POSITION", "SYMBOL"),
                confidence="HIGH",
            )
            if len(concentration_rows) >= 2 and latest_conc > concentration_rows[-2][1]:
                add_signal(
                    "exposure_concentration",
                    title="Observed concentration increase",
                    observation=(
                        f"Symbol concentration increased from {concentration_rows[-2][1]:.2%} to {latest_conc:.2%} across the last two timestamped Risk snapshots."
                    ),
                    materiality="HIGH",
                    decision_dimension="CONCENTRATION",
                    analytical_basis=("concentration_series",),
                    evidence_basis=("POSITION", "SYMBOL"),
                    recommendation="Review the affected symbol exposure population and any explicitly governed concentration limit evidence.",
                )

        margin_value, margin_state = metric("margin_stress")
        margin_numeric = cls._numeric(margin_value)
        if margin_state == "COMPUTED" and margin_numeric is not None:
            add_signal(
                "margin_stress_observed",
                title="Observed margin stress",
                observation=(
                    f"Materialized margin stress is {margin_numeric:.4f} as observed from used margin relative to buying power; no policy threshold is assumed."
                ),
                materiality="CONTEXTUAL",
                decision_dimension="LEVERAGE_MARGIN",
                analytical_basis=("margin_stress",),
                evidence_basis=("MARGIN", "BUYING_POWER"),
            )
            if margin_numeric > 1 and "margin_stress" in limits:
                limit, source = limits["margin_stress"]
                if margin_numeric > limit:
                    add_signal(
                        "margin_stress",
                        title="Observed margin stress exceeds explicit limit",
                        observation=(
                            f"Observed margin stress is {margin_numeric:.4f} against an explicitly materialized margin-stress limit of {limit:.4f} from {source}."
                        ),
                        materiality="HIGH",
                        decision_dimension="LEVERAGE_MARGIN",
                        analytical_basis=("margin_stress", "margin_headroom"),
                        evidence_basis=("MARGIN", "BUYING_POWER", "RISK_LIMIT"),
                        recommendation="Review the explicit margin-stress limit and affected margin population before higher-assurance reliance.",
                    )

        # Explicit-limit gating: no threshold-excess finding is emitted unless
        # the threshold itself is evidenced independently of the observed metric.
        leverage_value, leverage_state = metric("leverage")
        leverage_numeric = cls._numeric(leverage_value)
        if leverage_state == "COMPUTED" and leverage_numeric is not None and "leverage" in limits:
            limit, source = limits["leverage"]
            if leverage_numeric > limit:
                add_signal(
                    "leverage_excess",
                    title="Observed leverage exceeds explicit limit",
                    observation=(
                        f"Observed leverage is {leverage_numeric:.4f} against an explicitly materialized limit of {limit:.4f} from {source}."
                    ),
                    materiality="CRITICAL",
                    decision_dimension="LEVERAGE_MARGIN",
                    analytical_basis=("leverage",),
                    evidence_basis=("MARGIN", "BUYING_POWER", "RISK_LIMIT"),
                    recommendation="Review the explicit leverage-limit evidence and the affected position population before higher-assurance reliance.",
                )

        position_value, position_state = metric("max_position_exposure")
        position_numeric = cls._numeric(position_value)
        if position_state == "COMPUTED" and position_numeric is not None and "position_size" in limits:
            limit, source = limits["position_size"]
            if position_numeric > limit:
                add_signal(
                    "position_sizing_exception",
                    title="Observed position size exceeds explicit limit",
                    observation=(
                        f"Maximum observed position exposure is {position_numeric:,.2f}, above the explicitly materialized position-size limit of {limit:,.2f} from {source}."
                    ),
                    materiality="HIGH",
                    decision_dimension="POSITION_SIZING",
                    analytical_basis=("max_position_exposure",),
                    evidence_basis=("POSITION", "RISK_LIMIT"),
                    recommendation="Review the affected position and governing position-size limit evidence.",
                )

        concentration_value, concentration_state = metric("concentration")
        concentration_numeric = cls._numeric(concentration_value)
        if concentration_state == "COMPUTED" and concentration_numeric is not None and "concentration" in limits:
            limit, source = limits["concentration"]
            if concentration_numeric > limit:
                add_signal(
                    "exposure_concentration",
                    title="Observed concentration exceeds explicit limit",
                    observation=(
                        f"Observed symbol concentration is {concentration_numeric:.2%}, above the explicitly materialized concentration limit of {limit:.2%} from {source}."
                    ),
                    materiality="CRITICAL",
                    decision_dimension="CONCENTRATION",
                    analytical_basis=("concentration",),
                    evidence_basis=("POSITION", "SYMBOL", "RISK_LIMIT"),
                    recommendation="Review the affected symbol concentration and governing concentration-limit evidence.",
                )

        spread_value, spread_state = metric("spread_bps")
        spread_numeric = cls._numeric(spread_value)
        if spread_state == "COMPUTED" and spread_numeric is not None:
            add_signal(
                "liquidity_spread_observed",
                title="Observed quote-spread condition",
                observation=(
                    f"The materialized average quote spread is {spread_numeric:.2f} bps. A deterioration signal is emitted only as an observation; no liquidity threshold is assumed."
                ),
                materiality="CONTEXTUAL",
                decision_dimension="DRAWDOWN_STRESS",
                analytical_basis=("spread_bps", "relative_spread"),
                evidence_basis=("QUOTE",),
            )

        recovery_value, recovery_state = metric("recovery_duration")
        recovery_numeric = cls._numeric(recovery_value)
        if recovery_state == "COMPUTED" and recovery_numeric is not None:
            add_signal(
                "drawdown_recovery_delay",
                title="Observed drawdown recovery duration",
                observation=(
                    f"The longest materialized recovery episode spans {recovery_numeric:,.0f} seconds from the preceding equity peak to recovery."
                ),
                materiality="CONTEXTUAL",
                decision_dimension="DRAWDOWN_STRESS",
                analytical_basis=("recovery_duration", "drawdown_series"),
                evidence_basis=("EQUITY",),
            )

        account_state_data = metrics.get("account_operating_state") or {}
        if str(account_state_data.get("state", "")).upper() == "COMPUTED":
            states = set()
            for item in account_state_data.get("value") or ():
                if isinstance(item, Mapping) and item.get("state") is not None:
                    states.add(str(item.get("state")))
            if len(states) > 1:
                add_signal(
                    "account_operating_state_variation",
                    title="Multiple explicit account operating states observed",
                    observation=(
                        "The claim-scoped account evidence contains more than one explicit operating-state value; the state transition cannot be treated as a control event without timestamps or explicit history evidence."
                    ),
                    materiality="CONTEXTUAL",
                    decision_dimension="RISK_CONTROLS_AND_CONTINUITY",
                    analytical_basis=("account_operating_state",),
                    evidence_basis=("ACCOUNT",) if cls._evidence_counts(evidence).get("ACCOUNT", 0) else ("POSITION", "BALANCE", "MARGIN", "BUYING_POWER"),
                )

        # Continuity gap is emitted only when the evidence population exists but
        # timestamped temporal series cannot be computed.
        position_count = cls._evidence_counts(evidence).get("POSITION", 0)
        equity_count = cls._evidence_counts(evidence).get("EQUITY", 0)
        if (position_count or equity_count) and not cls._risk_series_rows(metrics, "exposure_series") and not cls._risk_series_rows(metrics, "drawdown_series"):
            add_signal(
                "risk_data_continuity_gap",
                title="Risk temporal continuity is not established",
                observation=(
                    "Risk evidence objects are present, but the materialized state does not contain enough explicit timestamps to establish temporal exposure/drawdown continuity."
                ),
                materiality="HIGH",
                decision_dimension="RISK_CONTROLS_AND_CONTINUITY",
                analytical_basis=("exposure_series", "drawdown_series"),
                evidence_basis=tuple(
                    key for key, count in (("POSITION", position_count), ("EQUITY", equity_count)) if count
                ),
                recommendation="Preserve explicit observation timestamps in the upstream evidence projection before relying on temporal Risk conclusions.",
            )

        risk_state_series = metrics.get("risk_state_series") or {}
        if str(risk_state_series.get("state", "")).upper() == "COMPUTED":
            values = []
            for item in risk_state_series.get("value") or ():
                if isinstance(item, Mapping) and item.get("state") is not None:
                    values.append(str(item.get("state")))
            if len(set(values)) > 1:
                add_signal(
                    "risk_state_discontinuity",
                    title="Explicit Risk state discontinuity observed",
                    observation="The materialized Risk state series contains multiple explicit state values across the represented observations.",
                    materiality="HIGH",
                    decision_dimension="RISK_CONTROLS_AND_CONTINUITY",
                    analytical_basis=("risk_state_series",),
                    evidence_basis=("HISTORY", "ACTIVITY"),
                )

        return findings, iis_signals

    @classmethod
    def _trading_claim_narratives(
        cls,
        *,
        metrics: Mapping[str, Mapping[str, Any]],
        evidence: Any,
        reasoning: Any,
        verification: Any,
    ) -> tuple[list[str], list[str], list[str], list[str], list[str], list[str]]:
        """Build concise, claim-specific trading observations and limitations.

        These are presentation-level narratives over authoritative state. They do
        not recalculate TPS/DAS/TVS outputs and they do not classify analytics as
        operational controls unless explicit control evidence is present.
        """
        strengths: list[str] = []
        limitations: list[str] = []
        risks: list[str] = []
        controls: list[str] = []
        recommendations: list[str] = []
        revalidation: list[str] = []

        counts = cls._evidence_counts(evidence)

        def metric(key: str) -> tuple[Any, str]:
            data = metrics.get(key) or {}
            return data.get("value"), str(data.get("state", "UNAVAILABLE")).upper()

        def number(value: Any) -> float | None:
            return cls._numeric(value)

        def render(
            key: str,
            value: Any,
            *,
            decimals: int = 2,
            percent: bool = False,
        ) -> str:
            if value is None:
                return "not supplied"
            numeric = number(value)
            if numeric is None:
                return str(value)
            if percent:
                return f"{numeric:.2%}"
            data = metrics.get(key) or {}
            unit = str(data.get("unit") or "").upper()
            if unit == "CURRENCY":
                return f"{numeric:,.2f}"
            if key.endswith("_count") or key in {
                "winning_trades",
                "losing_trades",
                "order_count",
                "execution_count",
                "deal_count",
            }:
                return f"{numeric:,.0f}"
            return f"{numeric:,.{decimals}f}"

        trade_count, trade_state = metric("trade_count")
        net_profit, net_state = metric("net_profit")
        gross_profit, gp_state = metric("gross_profit")
        gross_loss, gl_state = metric("gross_loss")
        profit_factor, pf_state = metric("profit_factor")
        order_count, order_state = metric("order_count")
        execution_count, execution_state = metric("execution_count")
        order_exec, order_exec_state = metric("order_execution_conversion")
        exec_trade, exec_trade_state = metric("execution_trade_conversion")
        lifecycle_key = "trade_lifecycle_completeness"
        lifecycle, lifecycle_state = metric(lifecycle_key)
        if lifecycle_state != "COMPUTED":
            lifecycle_key = "lifecycle_completeness"
            lifecycle, lifecycle_state = metric(lifecycle_key)

        # Keep the trading strengths compact and non-duplicative. These are
        # claim-level observations over authoritative TPS output; they do not
        # imply verification or investment suitability.
        if trade_state == "COMPUTED" and number(trade_count) is not None:
            strengths.append(
                f"Claim-scoped trading population: {render('trade_count', trade_count)} trades were materialized for the authored scope."
            )

        if net_state == "COMPUTED" and pf_state == "COMPUTED":
            profitability = (
                f"Observed profitability metrics are available: net profit {render('net_profit', net_profit)} "
                f"and profit factor {render('profit_factor', profit_factor)}."
            )
            if gp_state == "COMPUTED" and gl_state == "COMPUTED":
                profitability += (
                    f" Gross profit {render('gross_profit', gross_profit)}; gross loss {render('gross_loss', gross_loss)}."
                )
            strengths.append(profitability)

        if order_state == "COMPUTED" and execution_state == "COMPUTED":
            execution_observation = (
                f"Execution population is observable: {render('order_count', order_count)} orders and "
                f"{render('execution_count', execution_count)} executions are materialized in claim scope."
            )
            if exec_trade_state == "COMPUTED" and number(exec_trade) is not None and number(exec_trade) >= 0.999999:
                execution_observation += " Execution-to-trade conversion is 100.00% for the represented metric population."
            strengths.append(execution_observation)
        elif exec_trade_state == "COMPUTED" and number(exec_trade) is not None:
            if number(exec_trade) >= 0.999999:
                strengths.append("Execution-to-trade conversion is 100.00% for the represented metric population.")
            else:
                limitations.append(
                    f"Execution-to-trade conversion is {render('execution_trade_conversion', exec_trade, percent=True)}, leaving part of the observed execution population unlinked."
                )

        if order_exec_state == "COMPUTED" and number(order_exec) is not None and number(order_exec) < 0.999999:
            limitations.append(
                f"Order-to-execution conversion is {render('order_execution_conversion', order_exec, percent=True)}, so the order population is not fully represented by linked executions."
            )
            recommendations.append(
                "Review order-to-execution linkage and source coverage before relying on the execution representation as complete."
            )

        if lifecycle_state == "COMPUTED" and number(lifecycle) is not None and number(lifecycle) < 0.999999:
            limitations.append(
                f"{lifecycle_key.replace('_', ' ').title()} is {render(lifecycle_key, lifecycle, percent=True)}, indicating incomplete observed continuity across the available trading record types."
            )
            recommendations.append(
                "Review missing or unlinked lifecycle records before treating the materialized trading history as fully represented."
            )

        registry_trade_count = int(counts.get("TRADE", 0) or 0)
        tps_trade_count = number(trade_count)
        if trade_state == "COMPUTED" and tps_trade_count is not None:
            if registry_trade_count == 0:
                limitations.append(
                    f"TPS materialized {int(tps_trade_count):,} trades, while the claim-scoped Registry projection exposes no direct TRADE evidence objects. The performance population therefore lacks direct TRADE representation in the current evidence view."
                )
                recommendations.append(
                    "Document and review the governed representation relationship between the TPS trading population and the Registry evidence classes before higher-assurance reliance."
                )
            elif int(tps_trade_count) != registry_trade_count:
                limitations.append(
                    f"TPS materialized {int(tps_trade_count):,} trades while the claim-scoped Registry projection contains {registry_trade_count:,} direct TRADE evidence objects; the population relationship requires explicit reconciliation."
                )
                recommendations.append(
                    "Review the Registry-to-TPS population reconciliation for the affected trading claim."
                )

        conflicts = cls._reasoning_conflicts(reasoning)
        if conflicts:
            risks.append(
                f"Evidence Reasoning retains {conflicts:,} unresolved reconciliation conflict(s) in the claim-scoped state."
            )
            recommendations.append(
                "Review the affected reconciliation population before higher-assurance reliance on the impacted trading dimensions."
            )

        verification_state = cls._token(
            cls._read(verification, "verification_state", "state", default="")
        )
        verification_band = cls._token(
            cls._read(verification, "verification_band", "band", default="")
        )
        limiting = {
            "LIMITED",
            "INCONCLUSIVE",
            "INSUFFICIENT",
            "BLOCKED",
            "LIMITED_OR_CONDITIONAL",
        }
        if verification_state in limiting or verification_band in limiting:
            component_states = cls._read(verification, "component_states", default={}) or {}
            limited_components: list[str] = []
            if isinstance(component_states, Mapping):
                positive = {
                    "ASSESSED",
                    "COMPUTED",
                    "AVAILABLE",
                    "VALID",
                    "PUBLISHED",
                    "STABLE",
                    "TRANSPARENT",
                }
                for key, state in component_states.items():
                    token = cls._token(state)
                    if token and token not in positive:
                        limited_components.append(str(key).replace("_", " ").title())
            if limited_components:
                limitations.append(
                    f"TVS reports {verification_band or verification_state}; bounded component states remain for {', '.join(limited_components[:6])}."
                )
            else:
                limitations.append(
                    f"TVS reports {verification_band or verification_state}; the current verification posture remains bounded."
                )
            recommendations.append(
                "Review the canonical TVS component evidence, basis and limitations before higher-assurance reliance."
            )

        # No computed analytical output is presented as an operational control.
        # Controls are populated only when explicit control evidence exists in the
        # governed evidence/reasoning model; trading analytics alone are observations.

        revalidation.append(
            "Revalidate the trading activity assessment when the claim-scoped trading population, reconciliation state, or TVS verification state materially changes."
        )
        if order_exec_state == "COMPUTED" and number(order_exec) is not None and number(order_exec) < 0.999999:
            revalidation.append(
                "Revalidate execution representation after material changes to order-to-execution linkage."
            )
        if lifecycle_state == "COMPUTED" and number(lifecycle) is not None and number(lifecycle) < 0.999999:
            revalidation.append(
                "Revalidate lifecycle completeness after material changes to order, execution, trade or deal continuity."
            )

        def unique(items: list[str]) -> list[str]:
            return list(dict.fromkeys(item for item in items if item))

        return (
            unique(strengths),
            unique(limitations),
            unique(risks),
            unique(controls),
            unique(recommendations),
            unique(revalidation),
        )

    @classmethod
    def _format_finding_text(
        cls,
        value: Any,
        *,
        metric: str | None = None,
        max_items: int = 6,
    ) -> str:
        """Render structured materialized state as bounded institutional prose."""
        if value is None:
            return ""
        if metric:
            data = {
                "value": value,
                "state": "COMPUTED",
            }
            rendered = cls._format_metric_value(
                metric,
                data,
                max_items=max_items,
            )
        else:
            if isinstance(value, Mapping):
                parts: list[str] = []
                for key, child in list(value.items())[:max_items]:
                    parts.append(
                        f"{str(key).replace('_', ' ').title()}={cls._format_text_timestamp(str(child)) if isinstance(child, str) and cls._looks_like_timestamp(child) else child}"
                    )
                rendered = "; ".join(parts)
            elif isinstance(value, (list, tuple)):
                rendered = "; ".join(cls._format_finding_text(item, max_items=1) for item in value[:max_items])
            else:
                rendered = str(value)

        return rendered.replace("{", "").replace("}", "").replace("[", "").replace("]", "")

    @classmethod
    def build_findings(
        cls,
        *,
        intent: ClaimIntent,
        dimensions: tuple[DecisionDimensionAssessment, ...],
        analytical_interpretations: tuple[AnalyticalInterpretation, ...],
        evidence: Any,
        performance: Any,
        analytics: Any = None,
        verification: Any,
        reasoning: Any,
        temporal: Any,
        profile: Any,
        claim_id: int | None,
        version_number: int | None,
        generated_at: str | None,
    ) -> tuple[list[ClaimFinding], list[str], list[str], list[str], list[str], list[str], list[str], list[Mapping[str, Any]]]:
        evidence_counts = cls._evidence_counts(evidence)
        verification_state, verification_band = cls._verification_state(verification)
        conflicts = cls._reasoning_conflicts(reasoning)
        metrics = cls._metric_catalog(performance, analytics)
        findings: list[ClaimFinding] = []
        strengths: list[str] = []
        limitations: list[str] = []
        risks: list[str] = []
        controls: list[str] = []
        recommendations: list[str] = []
        revalidation: list[str] = []
        iis_signals: list[Mapping[str, Any]] = []
        def metric_snapshot(keys: tuple[str, ...], *, limit: int = 4) -> str:
            parts: list[str] = []
            for key in keys:
                data = metrics.get(key)
                if not data or str(data.get("state", "")).upper() != "COMPUTED":
                    continue
                rendered = cls._format_metric_value(key, data, max_items=3)
                if rendered == "not supplied":
                    continue
                parts.append(f"{key.replace('_', ' ').title()} = {rendered}")
                if len(parts) >= limit:
                    break
            return "; ".join(parts)

        is_trading_claim = str(getattr(profile, "claim_type", "")).upper() == "TRADING"

        for dim in dimensions:
            snapshot = metric_snapshot(tuple(dim.analytic_refs))
            observed = ", ".join(dim.evidence_refs) if dim.evidence_refs else "no directly mapped evidence class"
            expected = ", ".join(dim.expected_evidence_refs) if dim.expected_evidence_refs else "the authored evidence contract"
            if dim.state == "SUPPORTED":
                if not is_trading_claim:
                    strengths.append(
                        f"{dim.title}: supported by {observed}; {snapshot or 'the owning analytical outputs are materialized'}."
                    )
            else:
                limitations.append(
                    f"{dim.title}: {dim.observation} Current limitation: {', '.join(dim.limitations) if dim.limitations else 'support remains conditional on the observed evidence and verification state'}."
                )
                if dim.decision_impact == "MATERIAL":
                    risks.append(
                        f"{dim.title}: expected evidence is {expected}; observed support is {observed}; {snapshot or 'no qualifying analytical output is currently computed'}."
                    )
            if dim.recommendation:
                recommendations.append(dim.recommendation)
            if dim.reliance_impact == "CONSTRAINED":
                trigger_basis = observed if observed != "no directly mapped evidence class" else expected
                revalidation.append(
                    f"Revalidate {dim.title.lower()} after material change to {trigger_basis} or its claim-scoped analytical/verification state."
                )

            affected_metrics = tuple(dict.fromkeys(dim.analytic_refs))
            evidence_basis = tuple(dim.evidence_refs) + tuple(
                f"{item}:NOT_OBSERVED" for item in dim.expected_evidence_refs if item not in dim.evidence_refs
            )
            finding = ClaimFinding(
                finding_type="DECISION_DIMENSION",
                title=f"{dim.title}: {dim.state.replace('_', ' ').title()}",
                observation=(
                    dim.observation
                    if dim.observation
                    else (
                        f"{dim.title}: {dim.state.replace('_', ' ').title()}. "
                        f"Observed analytical state: {metric_snapshot(tuple(dim.analytic_refs)) or 'none computed'}."
                    )
                ),
                analytical_signal=dim.state,
                evidence_basis=evidence_basis,
                analytical_basis=affected_metrics,
                reasoning_basis=dim.reasoning_refs,
                affected_metrics=affected_metrics,
                affected_evidence=evidence_basis,
                materiality=dim.materiality,
                verification_impact=f"{dim.title} is affected by current verification state {verification_band}.",
                trust_impact="Claim-level trust contribution is bounded by this dimension's current support state." if dim.state != "SUPPORTED" else "No additional claim-level trust limitation was identified from this dimension.",
                revalidation_impact=(revalidation[-1] if revalidation else ""),
                confidence="LIMITED" if dim.state in {"NOT_SUPPORTED", "CONFLICTED"} else "MODERATE" if dim.state != "SUPPORTED" else "HIGH",
                status="MATERIALIZED",
                recommendation=dim.recommendation,
                decision_dimension=dim.dimension,
                decision_impact=dim.decision_impact,
                reliance_impact=dim.reliance_impact,
                interpretation=dim.interpretation,
                lineage=FindingLineage(
                    rule_id=f"CIL.DIMENSION.{dim.dimension}",
                    claim_id=claim_id,
                    version_number=version_number,
                    evidence_refs=dim.evidence_refs,
                    analytic_refs=dim.analytic_refs,
                    reasoning_refs=dim.reasoning_refs,
                    verification_refs=dim.verification_refs,
                    decision_dimension=dim.dimension,
                    generated_at=generated_at,
                    source_profile=profile.contract.contract_version if hasattr(profile, "contract") else None,
                ),
            )
            findings.append(finding)

            if dim.state == "CONFLICTED" and dim.decision_impact == "MATERIAL":
                iis_signals.append({
                    "signal_type": "MATERIAL_RECONCILIATION_EXCEPTION",
                    "materiality": dim.materiality,
                    "observation": dim.observation,
                    "decision_dimension": dim.dimension,
                    "evidence_refs": list(dim.evidence_refs),
                    "analytics_refs": list(dim.analytic_refs),
                    "reasoning_refs": list(dim.reasoning_refs),
                    "verification_refs": list(dim.verification_refs),
                    "boundary": "HANDOFF_ONLY",
                })

        if conflicts:
            risks.append(
                f"Evidence Reasoning reports {conflicts} unresolved reconciliation conflict(s); representation and reconciliation reliance remain constrained until the affected population is resolved."
            )
        if verification_band in {"LIMITED", "INCONCLUSIVE", "INSUFFICIENT", "BLOCKED"}:
            limitations.append(f"TVS reports {verification_band}; higher-assurance reliance is constrained.")
        if int(cls._read(evidence, "missing_required_requirement_count", default=0) or 0) > 0:
            missing = tuple(cls._read(evidence, "missing_required", default=()) or ())
            limitations.append("Required evidence remains missing: " + ", ".join(str(v) for v in missing))
            recommendations.append("Provide missing required evidence before higher-assurance reliance.")

        # Analytical outputs remain observations, not operational controls.
        # Controls are populated only from explicit governed control evidence.

        if is_trading_claim:
            (
                trading_strengths,
                trading_limitations,
                trading_risks,
                trading_controls,
                trading_recommendations,
                trading_revalidation,
            ) = cls._trading_claim_narratives(
                metrics=metrics,
                evidence=evidence,
                reasoning=reasoning,
                verification=verification,
            )
            strengths.extend(trading_strengths)
            limitations.extend(
                item for item in trading_limitations if item not in limitations
            )
            risks.extend(trading_risks)
            controls.extend(trading_controls)
            recommendations.extend(trading_recommendations)
            revalidation.extend(trading_revalidation)

        is_risk_claim = str(getattr(profile, "claim_type", "")).upper() == "RISK"
        if is_risk_claim:
            (
                risk_strengths,
                risk_limitations,
                risk_risks,
                risk_controls,
                risk_recommendations,
                risk_revalidation,
            ) = cls._risk_claim_narratives(
                metrics=metrics,
                evidence=evidence,
                reasoning=reasoning,
                verification=verification,
                profile=profile,
            )
            strengths.extend(risk_strengths)
            limitations.extend(item for item in risk_limitations if item not in limitations)
            risks.extend(risk_risks)
            controls.extend(risk_controls)
            recommendations.extend(risk_recommendations)
            revalidation.extend(risk_revalidation)

        # Higher-order reasoning is layered on top of the existing deterministic
        # dimension findings. It consumes authoritative TPS/DAS/Reasoning/TVS/
        # Temporal state; it never recalculates or replaces any source metric.
        if str(getattr(profile, "claim_type", "")).upper() == "TRADING":
            deep_findings, deep_iis = cls._deep_trading_signal_findings(
                evidence=evidence,
                performance=performance,
                analytics=analytics,
                reasoning=reasoning,
                verification=verification,
                temporal=temporal,
                claim_id=claim_id,
                version_number=version_number,
                generated_at=generated_at,
                profile=profile,
            )
            consistency_findings = cls._analytical_consistency_findings(
                performance=performance,
                analytics=analytics,
                evidence=evidence,
                claim_id=claim_id,
                version_number=version_number,
                generated_at=generated_at,
                profile=profile,
                verification=verification,
            )
            findings.extend(deep_findings)
            findings.extend(consistency_findings)
            iis_signals.extend(deep_iis)

        if str(getattr(profile, "claim_type", "")).upper() == "RISK":
            risk_findings, risk_iis = cls._deep_risk_signal_findings(
                evidence=evidence,
                performance=performance,
                analytics=analytics,
                reasoning=reasoning,
                verification=verification,
                temporal=temporal,
                claim_id=claim_id,
                version_number=version_number,
                generated_at=generated_at,
                profile=profile,
            )
            findings.extend(risk_findings)
            iis_signals.extend(risk_iis)

        # Temporal Trust is authoritative for revalidation. Surface an explicit
        # claim-level finding when an open requirement exists, regardless of
        # claim type. This is a state projection, not a browser-side inference.
        temporal_required = cls._read(temporal, "revalidation_required", default=None)
        if temporal_required is True and not any(
            str(item.finding_type).upper() == "REVALIDATION_REQUIREMENT" for item in findings
        ):
            temporal_state = cls._token(cls._read(temporal, "current_state", "state", default="NOT_MATERIALIZED"))
            reasons = tuple(str(v) for v in (cls._read(temporal, "reasons", "revalidation_reasons", default=()) or ()))
            observation = (
                f"Temporal Trust has an open revalidation requirement for the claim. Current temporal state is {temporal_state}."
                + (f" Reasons: {'; '.join(reasons[:5])}." if reasons else "")
            )
            findings.append(
                ClaimFinding(
                    finding_type="REVALIDATION_REQUIREMENT",
                    title="Temporal revalidation required",
                    observation=observation,
                    analytical_signal="revalidation_requirement",
                    evidence_basis=(),
                    analytical_basis=(),
                    reasoning_basis=("TEMPORAL_TRUST",),
                    affected_metrics=(),
                    affected_evidence=(),
                    materiality="HIGH",
                    verification_impact="Current verification remains subject to Temporal Trust's revalidation boundary.",
                    trust_impact="Claim-level reliance should remain bounded until the required temporal revalidation is completed.",
                    revalidation_impact=observation,
                    confidence="HIGH",
                    status="MATERIALIZED",
                    recommendation="Execute only the claim-scoped revalidation identified by Temporal Trust before higher-assurance reliance.",
                    decision_dimension=None,
                    decision_impact="MATERIAL",
                    reliance_impact="CONSTRAINED",
                    interpretation=observation,
                    lineage=FindingLineage(
                        rule_id="CIL.TEMPORAL.REVALIDATION",
                        claim_id=claim_id,
                        version_number=version_number,
                        reasoning_refs=("TEMPORAL_TRUST",),
                        generated_at=generated_at,
                        source_profile=getattr(getattr(profile, "contract", None), "contract_version", None),
                    ),
                )
            )
            revalidation.append(observation)

        return findings, strengths, limitations, risks, controls, recommendations, revalidation, iis_signals
