"""Deterministic, explainable IIS evidence-to-requirement relevance assessment.

This module evaluates Registry descriptors only. It does not establish evidence
authenticity, sufficiency, legal admissibility, or source independence. Unknown
facts remain UNKNOWN; the assessment never fabricates values or field contents.
"""
from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timezone
from typing import Any, Mapping, Sequence

METHODOLOGY_VERSION = "IIS-ERM-1.0.0"
MAX_NODES = 900
MAX_DEPTH = 6
MAX_ITEMS = 100

# Requirement field labels are mapped only to semantically equivalent Registry
# keys. This avoids treating arbitrary similarly named metadata as a match.
FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "transactiondate": ("transaction_date", "transaction_datetime", "trade_date", "execution_date", "executed_at", "event_date", "booking_date", "value_date"),
    "date": ("date", "transaction_date", "trade_date", "execution_date", "event_date", "registered_date"),
    "amount": ("amount", "transaction_amount", "gross_amount", "net_amount", "deposit_amount", "withdrawal_amount", "value_amount"),
    "currency": ("currency", "currency_code", "account_currency", "transaction_currency"),
    "accountid": ("account_id", "broker_account_id", "provider_account_id", "account_number", "account_reference"),
    "accountname": ("account_name", "broker_account_name", "account_display_name"),
    "entityid": ("entity_id", "legal_entity_id", "organization_id", "party_id"),
    "subjectid": ("subject_id", "subject_reference", "investigated_subject_id"),
    "balance": ("balance", "closing_balance", "opening_balance", "available_balance", "ledger_balance"),
    "quantity": ("quantity", "volume", "units", "shares", "lots"),
    "price": ("price", "execution_price", "unit_price", "market_price"),
    "instrument": ("instrument", "instrument_id", "symbol", "security_identifier", "ticker"),
    "counterparty": ("counterparty", "counterparty_name", "counterparty_id", "beneficiary", "payer"),
    "reference": ("reference", "transaction_reference", "external_reference", "document_reference"),
    "periodstart": ("period_start", "report_period_start", "statement_period_start", "from_date", "start_date", "coverage_start"),
    "periodend": ("period_end", "report_period_end", "statement_period_end", "to_date", "end_date", "coverage_end"),
}

# Compatibility is deliberately explicit and conservative. "match" means the
# evidence type is ordinarily capable of addressing the family. "partial" means
# it can establish context/state but ordinarily cannot establish activity alone.
FAMILY_TYPE_COMPATIBILITY: dict[str, dict[str, set[str]]] = {
    "accountactivity": {
        "match": {"bankstatement", "brokerstatement", "accountstatement", "statement", "transactionhistory", "cashactivity", "deposit", "withdrawal", "transfer", "tradehistory", "execution", "orderhistory", "dealhistory"},
        "partial": {"account", "accountprofile", "balance", "balancehistory", "position", "positionhistory"},
    },
    "accountrecords": {
        "match": {"account", "accountprofile", "accountstatement", "bankstatement", "brokerstatement"},
        "partial": {"balance", "balancehistory", "transactionhistory", "deposit", "withdrawal"},
    },
    "tradingactivity": {
        "match": {"trade", "tradehistory", "execution", "fill", "deal", "dealhistory", "order", "orderhistory", "position", "positionhistory", "transactionhistory"},
        "partial": {"account", "accountprofile", "balance", "balancehistory"},
    },
    "financialreporting": {
        "match": {"financialstatement", "incomestatement", "incomestatement", "balancesheet", "cashflowstatement", "annualreport", "auditreport"},
        "partial": {"accountstatement", "bankstatement", "brokerstatement", "transactionhistory"},
    },
    "marketdata": {
        "match": {"marketdata", "marketprice", "quote", "tick", "bar", "candle", "orderbook", "pricehistory"},
        "partial": {"execution", "trade", "fill"},
    },
    "risk": {
        "match": {"riskreport", "exposure", "marginreport", "drawdownreport", "varreport", "stresstest", "stresstest", "riskmetric"},
        "partial": {"balance", "position", "tradehistory", "execution"},
    },
    "governance": {
        "match": {"boardminutes", "resolution", "policy", "approval", "committeeminutes", "governancereport"},
        "partial": {"auditreport", "financialstatement"},
    },
}

COUNTRY_ALIASES: dict[str, set[str]] = {
    "tanzania": {"tanzania", "tz", "tza", "unitedrepublicoftanzania"},
    "unitedstates": {"unitedstates", "usa", "us", "unitedstatesofamerica"},
    "unitedkingdom": {"unitedkingdom", "uk", "gb", "gbr", "greatbritain"},
}

MISSING_SENTINELS = {"", "null", "none", "unknown", "n/a", "na", "not available", "not supplied", "-", "—", "unspecified"}


def _token(value: Any) -> str:
    return "".join(ch for ch in str(value or "").casefold() if ch.isalnum())


def _as_mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, Mapping) else {}
        except (TypeError, ValueError):
            return {}
    return {}


def _as_list(value: Any) -> list[Any]:
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return list(parsed) if isinstance(parsed, (list, tuple)) else ([parsed] if parsed else [])
        except (TypeError, ValueError):
            return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return list(value[:MAX_ITEMS])
    return []


def _usable(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return True  # False can be a meaningful, present value.
    if isinstance(value, str):
        return value.strip().casefold() not in MISSING_SENTINELS
    if isinstance(value, (int, float)):
        return not (isinstance(value, float) and not math.isfinite(value))
    if isinstance(value, Mapping):
        return bool(value)
    if isinstance(value, (list, tuple, set)):
        return bool(value)
    return bool(str(value).strip())


def _sections(record: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
    provider = record.get("provider") if isinstance(record.get("provider"), Mapping) else {}
    metadata = record.get("metadata") if isinstance(record.get("metadata"), Mapping) else {}
    canonical = record.get("canonical_payload") if isinstance(record.get("canonical_payload"), Mapping) else {}
    provenance = record.get("provenance_payload") if isinstance(record.get("provenance_payload"), Mapping) else {}
    return provider, metadata, canonical, provenance


def _walk_fields(sections: Sequence[Mapping[str, Any]]) -> dict[str, list[Any]]:
    found: dict[str, list[Any]] = {}
    stack: list[tuple[Any, int]] = [(section, 0) for section in sections]
    visited = 0
    while stack and visited < MAX_NODES:
        current, depth = stack.pop()
        visited += 1
        if isinstance(current, Mapping):
            for key, value in current.items():
                norm_key = _token(key)
                if norm_key and _usable(value):
                    found.setdefault(norm_key, []).append(value)
                if depth < MAX_DEPTH and isinstance(value, Mapping):
                    stack.append((value, depth + 1))
                elif depth < MAX_DEPTH and isinstance(value, (list, tuple)):
                    for child in value[:MAX_ITEMS]:
                        if isinstance(child, (Mapping, list, tuple)):
                            stack.append((child, depth + 1))
        elif isinstance(current, (list, tuple)):
            for child in current[:MAX_ITEMS]:
                if isinstance(child, (Mapping, list, tuple)):
                    stack.append((child, depth + 1))
    return found


def _field_key_candidates(label: str) -> set[str]:
    token = _token(label)
    aliases = FIELD_ALIASES.get(token, ())
    return {token, *(_token(item) for item in aliases)}


def _values_for_keys(fields: Mapping[str, list[Any]], names: Sequence[str]) -> list[Any]:
    values: list[Any] = []
    for name in names:
        values.extend(fields.get(_token(name), []))
    return values


def _named_values(fields: Mapping[str, list[Any]], names: Sequence[str]) -> list[Any]:
    return _values_for_keys(fields, names)


def _normal_country(value: Any) -> str:
    token = _token(value)
    for canonical, aliases in COUNTRY_ALIASES.items():
        if token in aliases:
            return canonical
    return token


def _parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw or raw.casefold() in MISSING_SENTINELS:
        return None
    try:
        # ISO date and datetime strings, including timezone offsets.
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(raw[:40], fmt).date()
        except ValueError:
            continue
    return None


def _dimension(key: str, label: str, status: str, summary: str, *, matched: Sequence[str] = (), missing: Sequence[str] = ()) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "status": status,
        "summary": summary[:500],
        "matched_items": [str(item)[:100] for item in list(matched)[:20]],
        "missing_items": [str(item)[:100] for item in list(missing)[:20]],
    }


def _type_dimension(record: Mapping[str, Any], requirement: Mapping[str, Any]) -> dict[str, Any]:
    actual = _token(record.get("evidence_type") or "")
    actual_label = str(record.get("evidence_type") or "Unknown evidence type").replace("_", " ").title()
    required_types = [str(item).strip() for item in _as_list(requirement.get("record_types_json") or requirement.get("record_types")) if str(item).strip()]
    family = str(requirement.get("evidence_family") or "").strip()
    family_token = _token(family)

    type_aliases = {
        "statement": {"statement", "bankstatement", "brokerstatement", "accountstatement"},
        "transactionhistory": {"transactionhistory", "accounttransactionhistory", "activityhistory"},
        "deposit": {"deposit", "cashdeposit", "depositrecord"},
        "withdrawal": {"withdrawal", "cashwithdrawal", "withdrawalrecord"},
        "execution": {"execution", "executionreport", "fill", "tradeexecution"},
        "tradehistory": {"tradehistory", "tradinghistory", "dealhistory"},
        "account": {"account", "accountprofile", "accountrecord"},
        "balance": {"balance", "balancehistory", "accountbalance"},
        "position": {"position", "positionhistory", "openposition"},
    }
    direct_matches: list[str] = []
    for item in required_types:
        expected = _token(item)
        accepted = type_aliases.get(expected, {expected})
        if actual in accepted or expected in type_aliases.get(actual, {actual}):
            direct_matches.append(item)
    if direct_matches:
        family_text = f" and is compatible with the {family} evidence family" if family else ""
        return _dimension("evidence_type", "Evidence-type compatibility", "MATCH",
                          f"{actual_label} matches the configured record-type requirement{family_text}.", matched=direct_matches)

    compatibility = FAMILY_TYPE_COMPATIBILITY.get(family_token)
    if compatibility:
        if actual in compatibility["match"]:
            status = "PARTIAL" if required_types else "MATCH"
            summary = (
                f"{actual_label} is compatible with the {family} family, but is not one of the explicitly listed record types."
                if required_types else f"{actual_label} is compatible with the {family} evidence family."
            )
            return _dimension("evidence_type", "Evidence-type compatibility", status, summary, matched=[actual_label])
        if actual in compatibility["partial"]:
            return _dimension("evidence_type", "Evidence-type compatibility", "PARTIAL",
                              f"{actual_label} can provide contextual or account-state information for {family}, but does not ordinarily establish the full activity requirement.", matched=[actual_label])

    if actual in {"unknown", "other", "document", "file", "artifact", "custom"}:
        return _dimension("evidence_type", "Evidence-type compatibility", "UNKNOWN",
                          f"The Registry uses the generic type {actual_label}; the underlying content type requires inspection.", missing=required_types)
    if required_types:
        return _dimension("evidence_type", "Evidence-type compatibility", "MISMATCH",
                          f"{actual_label} does not match the explicitly configured record types.", missing=required_types)
    if family:
        return _dimension("evidence_type", "Evidence-type compatibility", "UNKNOWN",
                          f"No approved compatibility rule establishes whether {actual_label} addresses the {family} family.")
    return _dimension("evidence_type", "Evidence-type compatibility", "NOT_SPECIFIED",
                      "The requirement does not specify an evidence family or accepted record types.")


def _field_dimension(fields: Mapping[str, list[Any]], requirement: Mapping[str, Any]) -> dict[str, Any]:
    raw = requirement.get("required_fields_json") or requirement.get("required_fields") or []
    required = [str(item).strip() for item in _as_list(raw) if str(item).strip()][:40]
    if not required:
        return _dimension("required_fields", "Required-field coverage", "NOT_SPECIFIED",
                          "The requirement does not specify required metadata fields.")
    matched: list[str] = []
    missing: list[str] = []
    for label in required:
        candidates = _field_key_candidates(label)
        if any(fields.get(candidate) for candidate in candidates):
            matched.append(label)
        else:
            missing.append(label)
    if not missing:
        status = "MATCH"
        summary = f"Available field metadata contains usable, non-empty values for all {len(required)} required fields."
    elif matched:
        status = "PARTIAL"
        summary = f"Available field metadata contains usable values for {len(matched)} of {len(required)} required fields; {len(missing)} are not established."
    else:
        status = "UNKNOWN"
        summary = f"Available field metadata does not establish a usable value for any of the {len(required)} required fields."
    return _dimension("required_fields", "Required-field coverage", status, summary,
                      matched=matched, missing=missing)


def _subject_dimension(fields: Mapping[str, list[Any]], scope: Mapping[str, Any]) -> dict[str, Any]:
    subjects = scope.get("included_subjects") or []
    if not isinstance(subjects, (list, tuple)) or not subjects:
        return _dimension("subject", "Subject correspondence", "NOT_SPECIFIED",
                          "No included-subject constraint is defined in the approved scope.")
    groups = {
        "subject_id": ("subject_id", "subject_reference", "investigated_subject_id"),
        "entity_id": ("entity_id", "legal_entity_id", "organization_id", "party_id"),
        "account_id": ("account_id", "broker_account_id", "provider_account_id", "account_number", "account_reference"),
        "name": ("subject_name", "entity_name", "legal_name", "customer_name", "client_name", "party_name", "organization_name", "full_name", "investigated_party_name"),
        "account_name": ("account_name", "broker_account_name", "account_display_name"),
        "reference": ("reference", "external_reference", "subject_reference"),
    }
    expected: dict[str, set[str]] = {}
    for subject in subjects[:MAX_ITEMS]:
        if isinstance(subject, Mapping):
            # A plain `name` is valid only on the approved scope subject object;
            # record-side comparison still uses explicitly labelled identity keys.
            if _usable(subject.get("name")):
                expected.setdefault("name", set()).add(_token(subject.get("name")))
            for group, aliases in groups.items():
                for alias in aliases:
                    value = subject.get(alias)
                    if _usable(value):
                        expected.setdefault(group, set()).add(_token(value))
        elif _usable(subject):
            expected.setdefault("any", set()).add(_token(subject))
    actual: dict[str, list[Any]] = {group: _named_values(fields, aliases) for group, aliases in groups.items()}
    comparable: list[str] = []
    for group, values in expected.items():
        if group == "any":
            comparable.extend(_token(value) for bucket in actual.values() for value in bucket)
        else:
            comparable.extend(_token(value) for value in actual.get(group, []))
    comparable = [value for value in comparable if value]
    expected_tokens = {value for values in expected.values() for value in values}
    if not expected_tokens:
        return _dimension("subject", "Subject correspondence", "UNKNOWN",
                          "The approved included-subject entries do not contain comparable identity descriptors.")
    if any(value in expected_tokens for value in comparable):
        return _dimension("subject", "Subject correspondence", "MATCH",
                          "A semantically labelled Registry identity field matches an included investigation subject.")
    if comparable:
        return _dimension("subject", "Subject correspondence", "MISMATCH",
                          "The available labelled Registry identity fields do not match the included investigation subjects.")
    return _dimension("subject", "Subject correspondence", "UNKNOWN",
                      "The Registry descriptors do not establish an included investigation subject.")


def _temporal_dimension(fields: Mapping[str, list[Any]], scope: Mapping[str, Any]) -> dict[str, Any]:
    window = scope.get("time_window") if isinstance(scope.get("time_window"), Mapping) else {}
    required_start = _parse_date(window.get("start_at") or window.get("start"))
    required_end = _parse_date(window.get("end_at") or window.get("end"))
    if not required_start and not required_end:
        return _dimension("temporal_scope", "Temporal correspondence", "NOT_SPECIFIED",
                          "The approved scope does not specify a usable investigation time window.")

    evidence_start_values = _named_values(fields, ("period_start", "report_period_start", "statement_period_start", "from_date", "start_date", "coverage_start", "evidence_period_start"))
    evidence_end_values = _named_values(fields, ("period_end", "report_period_end", "statement_period_end", "to_date", "end_date", "coverage_end", "evidence_period_end"))
    point_values = _named_values(fields, ("transaction_date", "transaction_datetime", "trade_date", "execution_date", "executed_at", "event_date", "document_date", "statement_date", "date"))
    evidence_start = next((_parse_date(v) for v in evidence_start_values if _parse_date(v)), None)
    evidence_end = next((_parse_date(v) for v in evidence_end_values if _parse_date(v)), None)
    evidence_point = next((_parse_date(v) for v in point_values if _parse_date(v)), None)

    if evidence_point:
        outside = (required_start and evidence_point < required_start) or (required_end and evidence_point > required_end)
        if outside:
            return _dimension("temporal_scope", "Temporal correspondence", "MISMATCH",
                              "The registered event date falls outside the approved investigation time window.")
        return _dimension("temporal_scope", "Temporal correspondence", "MATCH",
                          "A registered event date falls within the approved investigation time window.")
    if evidence_start and evidence_end:
        if evidence_start > evidence_end:
            return _dimension("temporal_scope", "Temporal correspondence", "UNKNOWN",
                              "The Registry period boundaries are internally inconsistent and require inspection.")
        if required_start and evidence_end < required_start:
            return _dimension("temporal_scope", "Temporal correspondence", "MISMATCH",
                              "The registered evidence period ends before the approved investigation time window.")
        if required_end and evidence_start > required_end:
            return _dimension("temporal_scope", "Temporal correspondence", "MISMATCH",
                              "The registered evidence period begins after the approved investigation time window.")
        return _dimension("temporal_scope", "Temporal correspondence", "MATCH",
                          "The registered evidence period overlaps the approved investigation time window.")
    if evidence_start or evidence_end:
        if evidence_end and required_start and evidence_end < required_start:
            return _dimension("temporal_scope", "Temporal correspondence", "MISMATCH",
                              "The known end of the registered evidence period precedes the approved time window.")
        if evidence_start and required_end and evidence_start > required_end:
            return _dimension("temporal_scope", "Temporal correspondence", "MISMATCH",
                              "The known start of the registered evidence period follows the approved time window.")
        return _dimension("temporal_scope", "Temporal correspondence", "PARTIAL",
                          "Only one evidence-period boundary is available; full temporal coverage cannot be established.")
    return _dimension("temporal_scope", "Temporal correspondence", "UNKNOWN",
                      "The Registry descriptors do not establish an evidence date or period.")


def _jurisdiction_dimension(fields: Mapping[str, list[Any]], scope: Mapping[str, Any]) -> dict[str, Any]:
    expected_values = scope.get("jurisdictions") or scope.get("jurisdiction") or []
    if isinstance(expected_values, str):
        expected_values = [expected_values]
    if not isinstance(expected_values, (list, tuple)) or not expected_values:
        return _dimension("jurisdiction", "Jurisdiction correspondence", "NOT_SPECIFIED",
                          "The approved scope does not specify a jurisdiction constraint.")
    actual_values = _named_values(fields, ("jurisdiction", "country", "country_code", "operating_jurisdiction", "incorporation_jurisdiction", "registration_country"))
    expected = {_normal_country(value) for value in expected_values if _normal_country(value)}
    actual = {_normal_country(value) for value in actual_values if _normal_country(value)}
    if not actual:
        return _dimension("jurisdiction", "Jurisdiction correspondence", "UNKNOWN",
                          "The Registry descriptors do not establish the evidence jurisdiction.")
    if actual & expected:
        return _dimension("jurisdiction", "Jurisdiction correspondence", "MATCH",
                          "The registered jurisdiction corresponds to an approved investigation jurisdiction.")
    return _dimension("jurisdiction", "Jurisdiction correspondence", "MISMATCH",
                      "The registered jurisdiction conflicts with the approved investigation jurisdictions.")


def _source_dimension(record: Mapping[str, Any], fields: Mapping[str, list[Any]], scope: Mapping[str, Any], source_category: str | None) -> dict[str, Any]:
    provider, _metadata, _canonical, provenance = _sections(record)
    accepted_categories = scope.get("source_categories") or scope.get("accepted_source_categories") or []
    accepted_providers = scope.get("accepted_providers") or scope.get("required_providers") or []
    accepted_systems = scope.get("source_systems") or scope.get("accepted_source_systems") or []
    if isinstance(accepted_categories, str): accepted_categories = [accepted_categories]
    if isinstance(accepted_providers, str): accepted_providers = [accepted_providers]
    if isinstance(accepted_systems, str): accepted_systems = [accepted_systems]
    has_constraints = any(isinstance(v, (list, tuple)) and v for v in (accepted_categories, accepted_providers, accepted_systems))

    provider_values = [provider.get("provider_name"), provider.get("provider_platform"), provider.get("broker_server"), record.get("provider_name")]
    provider_values = [value for value in provider_values if _usable(value)]
    system_values = _named_values(fields, ("source_system", "source_adapter_family", "dispatch_family", "acquisition_route", "acquisition_type", "source_kind", "source_provider"))
    source_refs = provenance.get("source_references") if isinstance(provenance, Mapping) else None
    provenance_present = bool(provider_values or system_values or (isinstance(source_refs, (list, tuple)) and source_refs) or (isinstance(provenance, Mapping) and provenance.get("acquisition")))

    if not has_constraints:
        if provenance_present:
            return _dimension("source_provenance", "Source and provenance correspondence", "NOT_SPECIFIED",
                              "Provider and/or provenance descriptors are available; the requirement defines no source restriction.", matched=["Source descriptors recorded"])
        return _dimension("source_provenance", "Source and provenance correspondence", "UNKNOWN",
                          "The Registry record does not expose enough provider or provenance descriptors to assess source lineage.")

    comparisons: list[bool] = []
    expected_categories = {_token(value) for value in accepted_categories if _token(value)}
    if expected_categories:
        actual_category = _token(source_category or "")
        comparisons.append(bool(actual_category and actual_category in expected_categories))
    expected_providers = {_token(value) for value in accepted_providers if _token(value)}
    if expected_providers:
        actual_providers = {_token(value) for value in provider_values if _token(value)}
        comparisons.append(bool(actual_providers & expected_providers))
    expected_systems = {_token(value) for value in accepted_systems if _token(value)}
    if expected_systems:
        actual_systems = {_token(value) for value in system_values if _token(value)}
        comparisons.append(bool(actual_systems & expected_systems))
    if comparisons and all(comparisons):
        return _dimension("source_provenance", "Source and provenance correspondence", "MATCH",
                          "The recorded provider/source descriptors satisfy the explicit source constraints.")
    if comparisons and not any(comparisons) and provenance_present:
        return _dimension("source_provenance", "Source and provenance correspondence", "MISMATCH",
                          "The available provider/source descriptors conflict with the explicit source constraints.")
    return _dimension("source_provenance", "Source and provenance correspondence", "UNKNOWN",
                      "The available provider/provenance descriptors cannot establish all explicit source constraints.")


def assess_evidence_relevance(
    record: Mapping[str, Any],
    requirement: Mapping[str, Any],
    *,
    source_category: str | None = None,
) -> dict[str, Any]:
    """Return a versioned, non-probabilistic, record-specific relevance assessment."""
    provider, metadata, canonical, provenance = _sections(record)
    fields = _walk_fields((provider, metadata, canonical, provenance))
    scope = _as_mapping(requirement.get("scope_json") or requirement.get("scope"))

    dimensions = [
        _type_dimension(record, requirement),
        _field_dimension(fields, requirement),
        _subject_dimension(fields, scope),
        _temporal_dimension(fields, scope),
        _jurisdiction_dimension(fields, scope),
        _source_dimension(record, fields, scope, source_category),
    ]
    hard_mismatches = [item for item in dimensions if item["status"] == "MISMATCH"]
    support_statuses = {"MATCH", "PARTIAL"}
    supported = [item for item in dimensions if item["status"] in support_statuses]
    unknowns = [item for item in dimensions if item["status"] == "UNKNOWN"]

    if hard_mismatches:
        state = "NOT_MATCH"
        explanation = "One or more explicit evidence-requirement constraints conflict with the registered descriptors."
    else:
        type_state = dimensions[0]["status"]
        field_state = dimensions[1]["status"]
        specified_scope = [item for item in dimensions[2:] if item["status"] != "NOT_SPECIFIED"]
        all_required_supported = field_state in {"MATCH", "NOT_SPECIFIED"}
        scope_confirmed = all(item["status"] == "MATCH" for item in specified_scope)
        if type_state == "MATCH" and all_required_supported and scope_confirmed:
            state = "STRONG_MATCH"
            explanation = "The evidence type, required-field coverage and all specified scope dimensions are supported by registered descriptors."
        elif supported:
            state = "POTENTIAL_MATCH"
            explanation = "Some requirement dimensions are supported, but other required fields or scope dimensions remain partial or unknown."
        else:
            state = "INSUFFICIENT_METADATA"
            explanation = "Available Registry descriptors do not establish a meaningful match; inspect the canonical record before deciding whether to link it."

    reasons = [item["summary"] for item in dimensions if item["status"] not in {"NOT_SPECIFIED"}]
    if dimensions[0]["status"] in {"MATCH", "PARTIAL"} and requirement.get("evidence_family"):
        reasons.insert(0, f"Evidence type is compatible with the {str(requirement.get('evidence_family'))} evidence family.")
    if dimensions[1]["matched_items"]:
        reasons.append("Available field metadata includes usable values for: " + ", ".join(dimensions[1]["matched_items"][:8]) + ".")
    if not reasons:
        reasons = ["No requirement-specific relevance dimensions could be evaluated from the supplied metadata."]
    limitations = [item["summary"] for item in dimensions if item["status"] in {"PARTIAL", "UNKNOWN"}]
    return {
        "methodology_version": METHODOLOGY_VERSION,
        "state": state,
        "explanation": explanation,
        "dimensions": dimensions,
        "limitations": limitations[:8],
        "reasons": reasons[:8],
        "is_probability": False,
    }
