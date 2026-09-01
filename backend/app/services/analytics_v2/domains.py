from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from .analytics_context import AnalyticsContext
from .models import AnalyticsOutput, AnalyticsOutputState


def _read(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(obj, Mapping):
            value = obj.get(name)
        else:
            value = getattr(obj, name, None)
        if value is not None:
            return value
    return default


def _number(obj: Any, *names: str) -> float | None:
    value = _read(obj, *names)
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _text(obj: Any, *names: str) -> str | None:
    value = _read(obj, *names)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _values(objects: Iterable[Any], *names: str) -> list[float]:
    return [
        value
        for obj in objects
        if (value := _number(obj, *names)) is not None
    ]


def _computed(
    key: str,
    value: Any,
    *,
    domain: str,
    methodology: str,
    required_inputs: tuple[str, ...],
    source_evidence: tuple[str, ...],
    limitations: tuple[str, ...] = (),
) -> AnalyticsOutput:
    return AnalyticsOutput(
        key=key,
        value=value,
        state=AnalyticsOutputState.COMPUTED,
        domain=domain,
        methodology=methodology,
        required_inputs=required_inputs,
        source_evidence=source_evidence,
        limitations=limitations,
    )


def _unavailable(
    key: str,
    *,
    domain: str,
    reason: str,
    required_inputs: tuple[str, ...],
) -> AnalyticsOutput:
    return AnalyticsOutput(
        key=key,
        value=None,
        state=AnalyticsOutputState.UNAVAILABLE,
        domain=domain,
        methodology="UNAVAILABLE",
        required_inputs=required_inputs,
        limitations=(reason,),
    )


def risk_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    positions = context.get("positions")
    margins = context.get("margins")
    balances = context.get("balances")
    equities = context.get("equities")
    buying_power = context.get("buying_power")

    outputs: dict[str, AnalyticsOutput] = {}

    position_values = _values(
        positions,
        "notional_value",
        "market_value",
        "exposure",
        "position_exposure",
        "position_value",
        "market_value_usd",
    )
    gross_exposure = (
        sum(abs(value) for value in position_values)
        if position_values else None
    )
    net_exposure = sum(position_values) if position_values else None

    capital_values = _values(
        equities,
        "equity",
        "equity_value",
        "account_equity",
        "value",
        "market_value",
    )
    balance_values = _values(
        balances, "balance", "ledger_balance", "available_balance"
    )
    capital_base = (
        capital_values[-1]
        if capital_values
        else balance_values[-1]
        if balance_values
        else None
    )

    margin_values = _values(
        margins,
        "margin_used",
        "used_margin",
        "posted_margin",
        "required_margin",
        "used_margin_amount",
    )
    margin_used = margin_values[-1] if margin_values else None

    buying_power_values = _values(
        buying_power,
        "buying_power",
        "available_buying_power",
        "available",
        "available_balance",
    )
    bp = buying_power_values[-1] if buying_power_values else None

    leverage = None
    if gross_exposure is not None and capital_base not in (None, 0):
        leverage = gross_exposure / abs(capital_base)

    outputs["leverage"] = (
        _computed(
            "leverage",
            leverage,
            domain="RISK_ANALYTICS",
            methodology="gross_exposure / latest_capital_base",
            required_inputs=("POSITION", "EQUITY_OR_BALANCE"),
            source_evidence=("positions", "equities_or_balances"),
        )
        if leverage is not None
        else _unavailable(
            "leverage",
            domain="RISK_ANALYTICS",
            reason="Requires position exposure and a non-zero capital base.",
            required_inputs=("POSITION", "EQUITY_OR_BALANCE"),
        )
    )

    if margin_used is not None and capital_base not in (None, 0):
        utilization = margin_used / abs(capital_base)
        outputs["margin_utilization"] = _computed(
            "margin_utilization",
            utilization,
            domain="RISK_CAPITAL_ANALYTICS",
            methodology="used_margin / capital_base",
            required_inputs=("MARGIN", "EQUITY_OR_BALANCE"),
            source_evidence=("margins", "equities_or_balances"),
        )
    else:
        outputs["margin_utilization"] = _unavailable(
            "margin_utilization",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="Requires margin and a non-zero capital base.",
            required_inputs=("MARGIN", "EQUITY_OR_BALANCE"),
        )

    if margin_used is not None and bp is not None:
        outputs["margin_headroom"] = _computed(
            "margin_headroom",
            bp - margin_used,
            domain="RISK_CAPITAL_ANALYTICS",
            methodology="buying_power - used_margin",
            required_inputs=("MARGIN", "BUYING_POWER"),
            source_evidence=("margins", "buying_power"),
        )
    else:
        outputs["margin_headroom"] = _unavailable(
            "margin_headroom",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="Requires margin and buying-power evidence.",
            required_inputs=("MARGIN", "BUYING_POWER"),
        )

    if gross_exposure is not None and capital_base not in (None, 0):
        outputs["leverage_utilization"] = _computed(
            "leverage_utilization",
            gross_exposure / abs(capital_base),
            domain="RISK_CAPITAL_ANALYTICS",
            methodology="gross_exposure / capital_base",
            required_inputs=("POSITION", "EQUITY_OR_BALANCE"),
            source_evidence=("positions", "equities_or_balances"),
        )
    else:
        outputs["leverage_utilization"] = _unavailable(
            "leverage_utilization",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="Requires position exposure and a non-zero capital base.",
            required_inputs=("POSITION", "EQUITY_OR_BALANCE"),
        )

    if margin_used is not None and bp is not None and bp >= 0:
        stress = (
            margin_used / bp
            if bp > 0
            else None
        )
    else:
        stress = None

    outputs["margin_stress"] = (
        _computed(
            "margin_stress",
            stress,
            domain="RISK_CAPITAL_ANALYTICS",
            methodology="used_margin / buying_power",
            required_inputs=("MARGIN", "BUYING_POWER"),
            source_evidence=("margins", "buying_power"),
        )
        if stress is not None
        else _unavailable(
            "margin_stress",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="Requires positive buying-power and margin evidence.",
            required_inputs=("MARGIN", "BUYING_POWER"),
        )
    )

    if gross_exposure is not None and capital_base not in (None, 0):
        outputs["capital_efficiency"] = _computed(
            "capital_efficiency",
            abs(capital_base) / gross_exposure if gross_exposure else None,
            domain="RISK_CAPITAL_ANALYTICS",
            methodology="capital_base / gross_exposure",
            required_inputs=("POSITION", "EQUITY_OR_BALANCE"),
            source_evidence=("positions", "equities_or_balances"),
        )
    else:
        outputs["capital_efficiency"] = _unavailable(
            "capital_efficiency",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="Requires position exposure and a non-zero capital base.",
            required_inputs=("POSITION", "EQUITY_OR_BALANCE"),
        )

    if position_values and gross_exposure and gross_exposure > 0:
        outputs["concentration"] = _computed(
            "concentration",
            max(abs(value) for value in position_values) / gross_exposure,
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology="largest absolute position / gross exposure",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
        )
        outputs["exposure"] = _computed(
            "exposure",
            gross_exposure,
            domain="RISK_EXPOSURE_ANALYTICS",
            methodology="sum(abs(position exposure))",
            required_inputs=("POSITION",),
            source_evidence=("positions",),
        )
    else:
        outputs["concentration"] = _unavailable(
            "concentration",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="Requires position exposure records.",
            required_inputs=("POSITION",),
        )
        outputs["exposure"] = _unavailable(
            "exposure",
            domain="RISK_EXPOSURE_ANALYTICS",
            reason="Requires position exposure records.",
            required_inputs=("POSITION",),
        )

    if margin_used is not None:
        outputs["margin"] = _computed(
            "margin",
            margin_used,
            domain="RISK_CAPITAL_ANALYTICS",
            methodology="latest observed used margin",
            required_inputs=("MARGIN",),
            source_evidence=("margins",),
        )
    else:
        outputs["margin"] = _unavailable(
            "margin",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="No margin evidence supplied.",
            required_inputs=("MARGIN",),
        )

    if bp is not None:
        outputs["buying_power"] = _computed(
            "buying_power",
            bp,
            domain="RISK_CAPITAL_ANALYTICS",
            methodology="latest observed buying power",
            required_inputs=("BUYING_POWER",),
            source_evidence=("buying_power",),
        )
    else:
        outputs["buying_power"] = _unavailable(
            "buying_power",
            domain="RISK_CAPITAL_ANALYTICS",
            reason="No buying-power evidence supplied.",
            required_inputs=("BUYING_POWER",),
        )

    return outputs


def capital_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    balances = _values(
        context.get("balances"),
        "balance",
        "ledger_balance",
        "available_balance",
    )
    equities = _values(
        context.get("equities"),
        "equity",
        "value",
        "market_value",
    )
    cash = _values(
        context.get("cash_balances"),
        "available_balance",
        "ledger_balance",
        "booked_balance",
    )

    outputs: dict[str, AnalyticsOutput] = {}

    starting = balances[0] if balances else equities[0] if equities else None
    latest_balance = balances[-1] if balances else None
    latest_equity = equities[-1] if equities else None
    latest_cash = cash[-1] if cash else None

    if balances:
        outputs["starting_capital_anchor"] = _computed(
            "starting_capital_anchor",
            starting,
            domain="CAPITAL_ANALYTICS",
            methodology="earliest valid balance evidence",
            required_inputs=("BALANCE",),
            source_evidence=("balances",),
        )
        outputs["capital_trajectory"] = _computed(
            "capital_trajectory",
            tuple(balances),
            domain="CAPITAL_ANALYTICS",
            methodology="ordered balance observations",
            required_inputs=("BALANCE",),
            source_evidence=("balances",),
        )
    else:
        outputs["starting_capital_anchor"] = _unavailable(
            "starting_capital_anchor",
            domain="CAPITAL_ANALYTICS",
            reason="No balance or equity capital anchor supplied.",
            required_inputs=("BALANCE_OR_EQUITY",),
        )
        outputs["capital_trajectory"] = _unavailable(
            "capital_trajectory",
            domain="CAPITAL_ANALYTICS",
            reason="No ordered capital series supplied.",
            required_inputs=("BALANCE",),
        )

    if latest_balance is not None and latest_equity is not None and latest_balance != 0:
        return_basis = (latest_equity - latest_balance) / abs(latest_balance)
    else:
        return_basis = None

    outputs["capital_return_basis"] = (
        _computed(
            "capital_return_basis",
            return_basis,
            domain="CAPITAL_ANALYTICS",
            methodology="(latest_equity - latest_balance) / abs(latest_balance)",
            required_inputs=("BALANCE", "EQUITY"),
            source_evidence=("balances", "equities"),
        )
        if return_basis is not None
        else _unavailable(
            "capital_return_basis",
            domain="CAPITAL_ANALYTICS",
            reason="Requires latest balance and equity observations with non-zero balance.",
            required_inputs=("BALANCE", "EQUITY"),
        )
    )

    if latest_cash is not None:
        outputs["cash_balance"] = _computed(
            "cash_balance",
            latest_cash,
            domain="CAPITAL_ANALYTICS",
            methodology="latest observed cash balance",
            required_inputs=("CASH_BALANCE",),
            source_evidence=("cash_balances",),
        )
    else:
        outputs["cash_balance"] = _unavailable(
            "cash_balance",
            domain="CAPITAL_ANALYTICS",
            reason="No cash balance evidence supplied.",
            required_inputs=("CASH_BALANCE",),
        )

    return outputs


def financial_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    outputs: dict[str, AnalyticsOutput] = {}

    def latest_numeric(key: str, *evidence_keys: str, field_names: tuple[str, ...]) -> AnalyticsOutput:
        values: list[float] = []
        sources: list[str] = []
        for evidence_key in evidence_keys:
            collection = context.get(evidence_key)
            field_values = _values(collection, *field_names)
            if field_values:
                values.extend(field_values)
                sources.append(evidence_key)
        if values:
            return _computed(
                key,
                values[-1] if key in {"cash_balance", "assets", "liabilities", "net_income"} else sum(values),
                domain="FINANCIAL_ANALYTICS",
                methodology="explicitly observed financial values; no synthetic accounting reconstruction",
                required_inputs=tuple(evidence_keys),
                source_evidence=tuple(sources),
            )
        return _unavailable(
            key,
            domain="FINANCIAL_ANALYTICS",
            reason="No explicit supporting financial field was supplied.",
            required_inputs=tuple(evidence_keys),
        )

    outputs["revenue"] = latest_numeric(
        "revenue",
        "financial",
        "financial_statements",
        "revenues",
        field_names=("revenue", "gross_revenue", "total_revenue", "reported_revenue"),
    )
    outputs["gross_profit"] = latest_numeric(
        "gross_profit",
        "financial",
        "financial_statements",
        "revenues",
        field_names=("gross_profit", "reported_gross_profit"),
    )
    outputs["net_income"] = latest_numeric(
        "net_income",
        "financial",
        "financial_statements",
        field_names=("net_income", "net_profit", "reported_net_income"),
    )
    outputs["assets"] = latest_numeric(
        "assets",
        "financial",
        "financial_statements",
        "assets",
        field_names=("assets", "total_assets", "reported_assets"),
    )
    outputs["liabilities"] = latest_numeric(
        "liabilities",
        "financial",
        "financial_statements",
        "liabilities",
        field_names=("liabilities", "total_liabilities", "reported_liabilities"),
    )

    cash_flow_values = _values(
        context.get("cash_flows"),
        "cash_flow",
        "net_cash_flow",
        "amount",
    )
    outputs["cash_flow"] = (
        _computed(
            "cash_flow",
            sum(cash_flow_values),
            domain="FINANCIAL_ANALYTICS",
            methodology="sum of explicitly observed cash-flow amounts",
            required_inputs=("CASH_FLOW",),
            source_evidence=("cash_flows",),
        )
        if cash_flow_values
        else _unavailable(
            "cash_flow",
            domain="FINANCIAL_ANALYTICS",
            reason="No explicit cash-flow evidence supplied.",
            required_inputs=("CASH_FLOW",),
        )
    )

    if "cash_balance" not in outputs or outputs["cash_balance"].state == AnalyticsOutputState.UNAVAILABLE:
        cash_objects = context.get("cash_balances")
        cash_values = _values(
            cash_objects,
            "cash_balance",
            "available_balance",
            "ledger_balance",
            "booked_balance",
            "balance",
            "amount",
        )
        if cash_values:
            outputs["cash_balance"] = _computed(
                "cash_balance",
                cash_values[-1],
                domain="FINANCIAL_ANALYTICS",
                methodology="latest explicit cash balance observation",
                required_inputs=("CASH_BALANCE",),
                source_evidence=("cash_balances",),
            )
        else:
            outputs["cash_balance"] = _unavailable(
                "cash_balance",
                domain="FINANCIAL_ANALYTICS",
                reason="No explicit cash balance evidence supplied.",
                required_inputs=("CASH_BALANCE",),
            )
    return outputs


def identity_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    outputs: dict[str, AnalyticsOutput] = {}

    users = context.get("user")
    accounts = context.get("account")
    authentication = context.get("authentication")
    brokers = context.get("broker")

    outputs["subjects"] = (
        _computed(
            "subjects",
            tuple(
                value
                for obj in users
                if (value := _read(obj, "subject_id", "user_id", "id", "name")) is not None
            ),
            domain="IDENTITY_ANALYTICS",
            methodology="explicit identity subjects from user evidence",
            required_inputs=("USER",),
            source_evidence=("user",),
        )
        if users
        else _unavailable(
            "subjects",
            domain="IDENTITY_ANALYTICS",
            reason="No user/subject evidence supplied.",
            required_inputs=("USER",),
        )
    )

    outputs["accounts"] = (
        _computed(
            "accounts",
            tuple(
                value
                for obj in accounts
                if (value := _read(obj, "account_id", "id", "number", "login")) is not None
            ),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account identifiers from account evidence",
            required_inputs=("ACCOUNT",),
            source_evidence=("account",),
        )
        if accounts
        else _unavailable(
            "accounts",
            domain="ACCOUNT_CONTEXT",
            reason="No account evidence supplied.",
            required_inputs=("ACCOUNT",),
        )
    )

    ownership_values = [
        _read(obj, "ownership", "owner", "beneficial_owner")
        for obj in (*users, *accounts)
        if _read(obj, "ownership", "owner", "beneficial_owner") is not None
    ]
    outputs["ownership"] = (
        _computed(
            "ownership",
            tuple(ownership_values),
            domain="IDENTITY_ANALYTICS",
            methodology="explicitly observed ownership attributes only",
            required_inputs=("USER_OR_ACCOUNT",),
            source_evidence=("user", "account"),
        )
        if ownership_values
        else _unavailable(
            "ownership",
            domain="IDENTITY_ANALYTICS",
            reason="No explicit ownership attributes supplied.",
            required_inputs=("USER_OR_ACCOUNT",),
        )
    )

    authority_values = [
        _read(obj, "authority", "role", "permissions", "account_permissions")
        for obj in (*users, *accounts, *authentication)
        if _read(obj, "authority", "role", "permissions", "account_permissions") is not None
    ]
    outputs["authority"] = (
        _computed(
            "authority",
            tuple(authority_values),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit authority/permission attributes only",
            required_inputs=("AUTHENTICATION_OR_ACCOUNT",),
            source_evidence=("authentication", "account"),
        )
        if authority_values
        else _unavailable(
            "authority",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit authority or permission evidence supplied.",
            required_inputs=("AUTHENTICATION_OR_ACCOUNT",),
        )
    )

    outputs["account_scope"] = (
        _computed(
            "account_scope",
            tuple(
                _read(obj, "account_scope", "scope", "account_type")
                for obj in accounts
                if _read(obj, "account_scope", "scope", "account_type") is not None
            ),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account scope attributes only",
            required_inputs=("ACCOUNT",),
            source_evidence=("account",),
        )
        if any(
            _read(obj, "account_scope", "scope", "account_type") is not None
            for obj in accounts
        )
        else _unavailable(
            "account_scope",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account scope attribute supplied.",
            required_inputs=("ACCOUNT",),
        )
    )

    outputs["account_operating_state"] = (
        _computed(
            "account_operating_state",
            tuple(
                _read(obj, "account_state", "operating_state", "status", "state")
                for obj in accounts
                if _read(obj, "account_state", "operating_state", "status", "state") is not None
            ),
            domain="ACCOUNT_CONTEXT",
            methodology="explicit account operating state only",
            required_inputs=("ACCOUNT",),
            source_evidence=("account",),
        )
        if any(
            _read(obj, "account_state", "operating_state", "status", "state") is not None
            for obj in accounts
        )
        else _unavailable(
            "account_operating_state",
            domain="ACCOUNT_CONTEXT",
            reason="No explicit account operating state supplied.",
            required_inputs=("ACCOUNT",),
        )
    )

    outputs["identity_score"] = _unavailable(
        "identity_score",
        domain="IDENTITY_ANALYTICS",
        reason="Institutional identity scoring belongs to verification/assessment, not deterministic DAS.",
        required_inputs=("USER", "AUTHENTICATION", "ACCOUNT"),
    )

    return outputs


def infrastructure_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    gateways = context.get("gateway")
    sessions = context.get("sessions")
    auth = context.get("authentication")
    sync = context.get("synchronization") or context.get("sync")
    terminals = context.get("terminal")

    outputs: dict[str, AnalyticsOutput] = {}

    gateway_status = next(
        (
            _read(obj, "status", "state", "gateway_status")
            for obj in gateways
            if _read(obj, "status", "state", "gateway_status") is not None
        ),
        None,
    )
    outputs["gateway_status"] = (
        _computed(
            "gateway_status",
            gateway_status,
            domain="INFRASTRUCTURE_ANALYTICS",
            methodology="latest explicit gateway state",
            required_inputs=("GATEWAY",),
            source_evidence=("gateway",),
        )
        if gateway_status is not None
        else _unavailable(
            "gateway_status",
            domain="INFRASTRUCTURE_ANALYTICS",
            reason="No explicit gateway state supplied.",
            required_inputs=("GATEWAY",),
        )
    )

    outputs["session_count"] = _computed(
        "session_count",
        len(sessions),
        domain="INFRASTRUCTURE_ANALYTICS",
        methodology="count of explicit session observations",
        required_inputs=("SESSIONS",),
        source_evidence=("sessions",),
    ) if sessions else _unavailable(
        "session_count",
        domain="INFRASTRUCTURE_ANALYTICS",
        reason="No session evidence supplied.",
        required_inputs=("SESSIONS",),
    )

    authentication_state = next(
        (
            _read(obj, "state", "status", "authentication_state")
            for obj in auth
            if _read(obj, "state", "status", "authentication_state") is not None
        ),
        None,
    )
    outputs["authentication_state"] = (
        _computed(
            "authentication_state",
            authentication_state,
            domain="INFRASTRUCTURE_ANALYTICS",
            methodology="latest explicit authentication state",
            required_inputs=("AUTHENTICATION",),
            source_evidence=("authentication",),
        )
        if authentication_state is not None
        else _unavailable(
            "authentication_state",
            domain="INFRASTRUCTURE_ANALYTICS",
            reason="No explicit authentication state supplied.",
            required_inputs=("AUTHENTICATION",),
        )
    )

    sync_state = next(
        (
            _read(obj, "state", "status", "sync_state", "synchronization_state")
            for obj in sync
            if _read(obj, "state", "status", "sync_state", "synchronization_state") is not None
        ),
        None,
    )
    outputs["sync_state"] = (
        _computed(
            "sync_state",
            sync_state,
            domain="INFRASTRUCTURE_ANALYTICS",
            methodology="latest explicit synchronization state",
            required_inputs=("SYNCHRONIZATION",),
            source_evidence=("synchronization", "sync"),
        )
        if sync_state is not None
        else _unavailable(
            "sync_state",
            domain="INFRASTRUCTURE_ANALYTICS",
            reason="No explicit synchronization state supplied.",
            required_inputs=("SYNCHRONIZATION",),
        )
    )

    explicit_scores = _values(
        (*terminals, *gateways),
        "environment_score",
        "score",
    )
    outputs["environment_score"] = (
        _computed(
            "environment_score",
            sum(explicit_scores) / len(explicit_scores),
            domain="INFRASTRUCTURE_ANALYTICS",
            methodology="mean of explicitly supplied infrastructure scores",
            required_inputs=("TERMINAL_OR_GATEWAY",),
            source_evidence=("terminal", "gateway"),
        )
        if explicit_scores
        else _unavailable(
            "environment_score",
            domain="INFRASTRUCTURE_ANALYTICS",
            reason="No explicit environment score supplied; DAS does not infer one.",
            required_inputs=("TERMINAL_OR_GATEWAY",),
        )
    )
    return outputs


def governance_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    counts = {
        "policy_count": len(context.get("policies")),
        "approval_count": len(context.get("approvals")),
        "workflow_count": len(context.get("workflows")),
        "control_count": len(context.get("controls")),
    }
    outputs: dict[str, AnalyticsOutput] = {}

    for key, value in counts.items():
        evidence_key = key.removesuffix("_count") + "s"
        outputs[key] = (
            _computed(
                key,
                value,
                domain="GOVERNANCE_ANALYTICS",
                methodology=f"count of explicit {evidence_key} evidence",
                required_inputs=(evidence_key.upper(),),
                source_evidence=(evidence_key,),
            )
            if value
            else _unavailable(
                key,
                domain="GOVERNANCE_ANALYTICS",
                reason=f"No {evidence_key} evidence supplied.",
                required_inputs=(evidence_key.upper(),),
            )
        )

    outputs["governance_score"] = _unavailable(
        "governance_score",
        domain="GOVERNANCE_ANALYTICS",
        reason="Governance scoring remains a TVS verification assessment.",
        required_inputs=("GOVERNANCE_STATE",),
    )
    return outputs


def transparency_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    evidence_total = len(context.all_objects())
    disclosures = len(context.get("disclosures"))
    audit_events = len(context.get("audit_events"))

    outputs: dict[str, AnalyticsOutput] = {}

    outputs["evidence_availability"] = _computed(
        "evidence_availability",
        evidence_total,
        domain="TRANSPARENCY_ANALYTICS",
        methodology="count of claim-scoped canonical evidence objects",
        required_inputs=("CANONICAL_EVIDENCE",),
        source_evidence=("registry_snapshot",),
    ) if evidence_total else _unavailable(
        "evidence_availability",
        domain="TRANSPARENCY_ANALYTICS",
        reason="No claim-scoped evidence supplied.",
        required_inputs=("CANONICAL_EVIDENCE",),
    )

    outputs["disclosure_completeness"] = (
        _computed(
            "disclosure_completeness",
            1.0 if disclosures else 0.0,
            domain="TRANSPARENCY_ANALYTICS",
            methodology="binary presence of explicit disclosure evidence",
            required_inputs=("DISCLOSURES",),
            source_evidence=("disclosures",),
        )
        if disclosures
        else _unavailable(
            "disclosure_completeness",
            domain="TRANSPARENCY_ANALYTICS",
            reason="No disclosure evidence supplied; completeness is not inferred.",
            required_inputs=("DISCLOSURES",),
        )
    )

    outputs["audit_coverage"] = (
        _computed(
            "audit_coverage",
            audit_events,
            domain="TRANSPARENCY_ANALYTICS",
            methodology="count of explicit audit events",
            required_inputs=("AUDIT_EVENTS",),
            source_evidence=("audit_events",),
        )
        if audit_events
        else _unavailable(
            "audit_coverage",
            domain="TRANSPARENCY_ANALYTICS",
            reason="No audit event evidence supplied.",
            required_inputs=("AUDIT_EVENTS",),
        )
    )

    outputs["traceability"] = _unavailable(
        "traceability",
        domain="TRANSPARENCY_ANALYTICS",
        reason="Requires canonical Evidence Graph lineage assessment.",
        required_inputs=("EVIDENCE_GRAPH",),
    )

    outputs["transparency_score"] = _unavailable(
        "transparency_score",
        domain="TRANSPARENCY_ANALYTICS",
        reason="Transparency scoring remains a TVS verification assessment.",
        required_inputs=("TRANSPARENCY_STATE",),
    )
    return outputs


def integrity_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    records = context.get("integrity_records")
    total = len(records)

    provenance = [
        obj for obj in records
        if _read(obj, "provenance", "provenance_id", "source_id") is not None
    ]
    hashes = [
        obj for obj in records
        if _read(obj, "hash", "content_hash", "sha256") is not None
    ]
    alerts = [
        obj for obj in records
        if _read(obj, "alert", "alert_code", "integrity_alert") is not None
    ]

    outputs: dict[str, AnalyticsOutput] = {}

    outputs["provenance_coverage"] = (
        _computed(
            "provenance_coverage",
            len(provenance) / total,
            domain="INTEGRITY_ANALYTICS",
            methodology="records with explicit provenance / integrity records",
            required_inputs=("INTEGRITY_RECORDS",),
            source_evidence=("integrity_records",),
        )
        if total
        else _unavailable(
            "provenance_coverage",
            domain="INTEGRITY_ANALYTICS",
            reason="No integrity records supplied.",
            required_inputs=("INTEGRITY_RECORDS",),
        )
    )
    outputs["hash_coverage"] = (
        _computed(
            "hash_coverage",
            len(hashes) / total,
            domain="INTEGRITY_ANALYTICS",
            methodology="records with explicit content hashes / integrity records",
            required_inputs=("INTEGRITY_RECORDS",),
            source_evidence=("integrity_records",),
        )
        if total
        else _unavailable(
            "hash_coverage",
            domain="INTEGRITY_ANALYTICS",
            reason="No integrity records supplied.",
            required_inputs=("INTEGRITY_RECORDS",),
        )
    )
    outputs["integrity_alerts"] = (
        _computed(
            "integrity_alerts",
            tuple(
                _read(obj, "alert", "alert_code", "integrity_alert")
                for obj in alerts
            ),
            domain="INTEGRITY_ANALYTICS",
            methodology="explicit integrity alert observations",
            required_inputs=("INTEGRITY_RECORDS",),
            source_evidence=("integrity_records",),
        )
        if total
        else _unavailable(
            "integrity_alerts",
            domain="INTEGRITY_ANALYTICS",
            reason="No integrity records supplied.",
            required_inputs=("INTEGRITY_RECORDS",),
        )
    )
    outputs["consistency"] = _unavailable(
        "consistency",
        domain="INTEGRITY_ANALYTICS",
        reason="Consistency requires canonical reconciliation semantics not yet supplied to DAS.",
        required_inputs=("RECONCILIATION_STATE",),
    )
    outputs["integrity_score"] = _unavailable(
        "integrity_score",
        domain="INTEGRITY_ANALYTICS",
        reason="Integrity scoring remains a TVS verification assessment.",
        required_inputs=("INTEGRITY_STATE",),
    )
    return outputs


def compliance_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    evidence = context.get("compliance")
    licensing = context.get("licensing")
    jurisdictions = context.get("jurisdictions")

    def first_value(collection: tuple[Any, ...], *names: str) -> Any:
        for item in collection:
            value = _read(item, *names)
            if value is not None:
                return value
        return None

    outputs: dict[str, AnalyticsOutput] = {}

    for key, names, collections in (
        ("kyc", ("kyc", "kyc_status"), (evidence,)),
        ("aml", ("aml", "aml_status"), (evidence,)),
        ("licensing", ("license", "licensing", "license_status"), (licensing, evidence)),
        ("jurisdiction", ("jurisdiction", "country", "region"), (jurisdictions, evidence)),
    ):
        value = next(
            (result for collection in collections if (result := first_value(collection, *names)) is not None),
            None,
        )
        outputs[key] = (
            _computed(
                key,
                value,
                domain="COMPLIANCE_ANALYTICS",
                methodology="explicit compliance state; no inference beyond supplied evidence",
                required_inputs=("COMPLIANCE_EVIDENCE",),
                source_evidence=("compliance", "licensing", "jurisdictions"),
            )
            if value is not None
            else _unavailable(
                key,
                domain="COMPLIANCE_ANALYTICS",
                reason=f"No explicit {key} state supplied.",
                required_inputs=("COMPLIANCE_EVIDENCE",),
            )
        )

    outputs["compliance_score"] = _unavailable(
        "compliance_score",
        domain="COMPLIANCE_ANALYTICS",
        reason="Compliance scoring remains an assessment/verification concern, not deterministic DAS.",
        required_inputs=("COMPLIANCE_STATE",),
    )
    return outputs


def reputation_analytics(context: AnalyticsContext) -> Mapping[str, AnalyticsOutput]:
    reviews = context.get("reviews")
    references = context.get("references")
    counterparties = context.get("counterparties")
    validations = context.get("external_validations")

    outputs: dict[str, AnalyticsOutput] = {
        "review_count": (
            _computed(
                "review_count",
                len(reviews),
                domain="REPUTATION_ANALYTICS",
                methodology="count of explicit review evidence",
                required_inputs=("REVIEWS",),
                source_evidence=("reviews",),
            )
            if reviews else _unavailable(
                "review_count",
                domain="REPUTATION_ANALYTICS",
                reason="No review evidence supplied.",
                required_inputs=("REVIEWS",),
            )
        ),
        "reference_count": (
            _computed(
                "reference_count",
                len(references),
                domain="REPUTATION_ANALYTICS",
                methodology="count of explicit reference evidence",
                required_inputs=("REFERENCES",),
                source_evidence=("references",),
            )
            if references else _unavailable(
                "reference_count",
                domain="REPUTATION_ANALYTICS",
                reason="No reference evidence supplied.",
                required_inputs=("REFERENCES",),
            )
        ),
        "external_validation": (
            _computed(
                "external_validation",
                tuple(
                    _read(item, "result", "status", "validation")
                    for item in validations
                ),
                domain="REPUTATION_ANALYTICS",
                methodology="explicit external validation observations",
                required_inputs=("EXTERNAL_VALIDATIONS",),
                source_evidence=("external_validations",),
            )
            if validations else _unavailable(
                "external_validation",
                domain="REPUTATION_ANALYTICS",
                reason="No external validation evidence supplied.",
                required_inputs=("EXTERNAL_VALIDATIONS",),
            )
        ),
    }

    counterparty_scores = _values(
        counterparties, "score", "counterparty_score", "rating"
    )
    outputs["counterparty_score"] = (
        _computed(
            "counterparty_score",
            sum(counterparty_scores) / len(counterparty_scores),
            domain="REPUTATION_ANALYTICS",
            methodology="mean of explicitly supplied counterparty scores",
            required_inputs=("COUNTERPARTIES",),
            source_evidence=("counterparties",),
        )
        if counterparty_scores
        else _unavailable(
            "counterparty_score",
            domain="REPUTATION_ANALYTICS",
            reason="No explicit counterparty score evidence supplied.",
            required_inputs=("COUNTERPARTIES",),
        )
    )

    outputs["reputation_score"] = _unavailable(
        "reputation_score",
        domain="REPUTATION_ANALYTICS",
        reason="Reputation scoring is an assessment and requires an explicit canonical methodology.",
        required_inputs=("REVIEWS", "REFERENCES", "COUNTERPARTIES", "EXTERNAL_VALIDATIONS"),
    )
    return outputs
