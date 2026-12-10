"""Series-aware acquisition guidance and stored-coverage intelligence.

The registry describes expected series characteristics and source-adapter evidence
capabilities. Runtime availability is an inventory of records already stored in
TTL; this module does not call external providers and does not decide Claim Context
eligibility. Recommendations are conservative lookbacks, not provider release
calendars or guarantees that a provider has published a period.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable


FREQUENCY_PROFILES: dict[str, dict[str, Any]] = {
    "DAILY": {
        "label": "Daily",
        "reference_period_definition": "One calendar or business-day observation; provider trading and holiday calendars apply.",
        "lookback_days": 30,
        "lookback_label": "30-day lookback",
        "collection_guidance": "Use a date-bounded range. Weekends, market holidays and provider non-publication days may have no observation.",
    },
    "WEEKLY": {
        "label": "Weekly",
        "reference_period_definition": "A weekly reference period; the provider's week-ending convention controls the period label.",
        "lookback_days": 60,
        "lookback_label": "60-day lookback",
        "collection_guidance": "Include preceding weeks so reporting-week boundaries and delayed releases are not missed.",
    },
    "MONTHLY": {
        "label": "Monthly",
        "reference_period_definition": "A calendar-month reference period that may be published after the reference month ends.",
        "lookback_months": 4,
        "lookback_label": "4-calendar-month lookback",
        "collection_guidance": "Include preceding months because a reference-month observation may be released in the following month or later.",
    },
    "QUARTERLY": {
        "label": "Quarterly",
        "reference_period_definition": "A calendar-quarter reference period; an initial estimate or revision can be published after quarter-end.",
        "lookback_months": 6,
        "lookback_label": "6-calendar-month lookback",
        "collection_guidance": "Include prior quarters to capture delayed publications and revisions that may be relevant to the claim window.",
    },
    "ANNUAL": {
        "label": "Annual",
        "reference_period_definition": "An annual reference period; publication and revision schedules are source-specific.",
        "lookback_months": 13,
        "lookback_label": "13-calendar-month lookback",
        "collection_guidance": "Include at least the prior annual reference period; use verified provider release metadata for point-in-time selection.",
    },
    "MIXED": {
        "label": "Mixed frequency",
        "reference_period_definition": "The dataset contains series with different or unconfirmed reference-period frequencies.",
        "lookback_months": 6,
        "lookback_label": "6-calendar-month conservative default",
        "collection_guidance": "The recommendation uses the longest known selected-series lookback; confirm each series' native frequency before execution.",
    },
}

# Curated fallback for the Market Environment series currently registered in the
# uploaded project. Database columns/series_metadata take precedence when present.
# These values describe the configured series, not a fresh provider metadata call.
SERIES_PROFILES: dict[str, dict[str, Any]] = {
    # FRED Macro Core
    "DFF": {"frequency": "DAILY", "native_unit": "Percent", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "NFCI": {"frequency": "WEEKLY", "native_unit": "Index", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "DEXUSEU": {"frequency": "DAILY", "native_unit": "U.S. dollars per euro", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "DTWEXBGS": {"frequency": "DAILY", "native_unit": "Index", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "GDPC1": {"frequency": "QUARTERLY", "native_unit": "Billions of chained dollars", "seasonal_adjustment": "Seasonally adjusted annual rate", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "CPIAUCSL": {"frequency": "MONTHLY", "native_unit": "Index", "seasonal_adjustment": "Seasonally adjusted", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "PCEPI": {"frequency": "MONTHLY", "native_unit": "Index", "seasonal_adjustment": "Seasonally adjusted", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "UNRATE": {"frequency": "MONTHLY", "native_unit": "Percent", "seasonal_adjustment": "Seasonally adjusted", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "FEDFUNDS": {"frequency": "MONTHLY", "native_unit": "Percent", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "DFII10": {"frequency": "DAILY", "native_unit": "Percent", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "T10YIE": {"frequency": "DAILY", "native_unit": "Percent", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "DGS10": {"frequency": "DAILY", "native_unit": "Percent", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "DGS2": {"frequency": "DAILY", "native_unit": "Percent", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "T10Y2Y": {"frequency": "DAILY", "native_unit": "Percentage points", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    "STLFSI4": {"frequency": "WEEKLY", "native_unit": "Index", "temporal_capability": "SOURCE_VINTAGE", "vintage_support": "The connector requests a FRED real-time period and persists the returned source-vintage date."},
    # Other registered providers
    "BIS_US_NFC_CORP_CREDIT_GDP": {"frequency": "QUARTERLY", "native_unit": "Percent of GDP", "temporal_capability": "UNKNOWN_CURRENT_ADAPTER", "vintage_support": "The current BIS connector does not persist a verified source publication or vintage timestamp."},
    "BEA_REAL_GDP": {"frequency": "QUARTERLY", "native_unit": "Billions of chained dollars", "seasonal_adjustment": "Seasonally adjusted annual rate", "temporal_capability": "UNKNOWN_CURRENT_ADAPTER", "vintage_support": "The current BEA connector does not persist a verified source publication or vintage timestamp."},
    "BLS_CPI_ALL": {"frequency": "MONTHLY", "native_unit": "Index", "seasonal_adjustment": "Not seasonally adjusted", "temporal_capability": "UNKNOWN_CURRENT_ADAPTER", "vintage_support": "The current BLS connector does not persist a verified source publication or vintage timestamp."},
    "BLS_UNEMPLOYMENT": {"frequency": "MONTHLY", "native_unit": "Percent", "seasonal_adjustment": "Seasonally adjusted", "temporal_capability": "UNKNOWN_CURRENT_ADAPTER", "vintage_support": "The current BLS connector does not persist a verified source publication or vintage timestamp."},
    "ECB_USD_EUR_DAILY": {"frequency": "DAILY", "native_unit": "U.S. dollars per euro", "temporal_capability": "SOURCE_RELEASE_TIMESTAMP_CONDITIONAL", "vintage_support": "The connector records a source release timestamp only when supplied in the provider response; verify returned observations individually."},
    "EIA_WTI_SPOT": {"frequency": "DAILY", "native_unit": "U.S. dollars per barrel", "temporal_capability": "UNKNOWN_CURRENT_ADAPTER", "vintage_support": "The current EIA connector does not persist a verified source publication or vintage timestamp."},
    "NYFED_SOFR": {"frequency": "DAILY", "native_unit": "Percent", "temporal_capability": "SOURCE_RELEASE_TIMESTAMP_CONDITIONAL", "vintage_support": "The connector records a release timestamp when available; some records may remain observation-date-only."},
    "NYFED_EFFR": {"frequency": "DAILY", "native_unit": "Percent", "temporal_capability": "SOURCE_RELEASE_TIMESTAMP_CONDITIONAL", "vintage_support": "The connector records a release timestamp when available; some records may remain observation-date-only."},
    "OFR_REPO_DVP_TERM_GT30_PRELIM": {"frequency": "DAILY", "native_unit": "Percent", "temporal_capability": "UNKNOWN_CURRENT_ADAPTER", "vintage_support": "The current OFR connector does not persist a verified source publication or vintage timestamp."},
    "UST_10Y": {"frequency": "DAILY", "native_unit": "Percent", "temporal_capability": "OBSERVATION_DATE_ONLY", "vintage_support": "The current Treasury connector captures the observation date but not a source publication timestamp or vintage."},
    "UST_2Y": {"frequency": "DAILY", "native_unit": "Percent", "temporal_capability": "OBSERVATION_DATE_ONLY", "vintage_support": "The current Treasury connector captures the observation date but not a source publication timestamp or vintage."},
    "UST_REAL_10Y": {"frequency": "DAILY", "native_unit": "Percent", "temporal_capability": "OBSERVATION_DATE_ONLY", "vintage_support": "The current Treasury connector captures the observation date but not a source publication timestamp or vintage."},
    "CBOE_VIX": {"frequency": "DAILY", "native_unit": "Index points", "temporal_capability": "OBSERVATION_DATE_ONLY_LICENSED", "vintage_support": "Licensed source access is required; the current connector captures observation dates only."},
}

DATASET_PROFILES: dict[str, dict[str, Any]] = {
    "FRED_MACRO_CORE": {
        "collection_summary": "Mixed-frequency macroeconomic and financial time series. Requested dates apply to observation periods; FRED real-time/vintage dates are a separate temporal dimension.",
        "collection_method": "FRED series observations API using the configured series IDs and connector real-time period.",
        "period_selection": "Series-specific: daily, weekly, monthly and quarterly reference periods are registered.",
        "availability_method": "The current intelligence view checks TTL's stored observations only. The connector requests the selected observation window; provider-reported series metadata is not probed here.",
        "endpoint_limitations": "FRED requires a configured API key. Native series frequency and units can differ; inspect the series-level metadata before combining series.",
    },
    "BIS_GLOBAL_CREDIT_AND_STRESS": {
        "collection_summary": "Quarterly credit and debt statistics. A requested quarter range may legitimately return no observations when the provider has not published that period.",
        "collection_method": "BIS SDMX series retrieval with CSV format negotiation.",
        "period_selection": "Quarterly reference periods; the requested range should be aligned to complete calendar quarters where possible.",
        "availability_method": "TTL stored coverage is displayed. The live provider endpoint is checked only when an acquisition run is executed.",
        "endpoint_limitations": "The BIS endpoint/dataflow may return an empty-window or not-found response for unpublished periods; confirm the series identity and provider availability before treating that as a connector defect.",
    },
    "BEA_NATIONAL_ACCOUNTS": {
        "collection_summary": "National accounts tables can expose annual, quarterly or monthly frequencies; the registered series frequency controls the recommended reference-period selection.",
        "collection_method": "BEA API table and line configuration from the registered series metadata.",
        "period_selection": "Series/table-specific; the currently configured real GDP series is quarterly.",
        "availability_method": "TTL stored coverage is displayed. Table/frequency availability is determined by the provider response during acquisition.",
        "endpoint_limitations": "BEA API credentials and table/line configuration must be valid. Reference periods can be released or revised after the observation period ends.",
    },
    "BLS_PRICE_AND_LABOR": {
        "collection_summary": "Monthly labor and price index series. Reference months can be released after month-end and subsequently revised.",
        "collection_method": "BLS Public Data API series retrieval.",
        "period_selection": "Monthly reference periods; the requested range filters observation months.",
        "availability_method": "TTL stored coverage is displayed. Provider historical year limits and the configured series IDs apply during acquisition.",
        "endpoint_limitations": "BLS series may be subject to endpoint year-span limits; very large historical ranges may require multiple requests.",
    },
    "ECB_EXCHANGE_RATES": {
        "collection_summary": "Daily foreign-exchange reference-rate observations. Business-day and publication calendars apply.",
        "collection_method": "ECB Data Portal SDMX series-key retrieval.",
        "period_selection": "Daily reference periods; non-publication days do not imply missing data.",
        "availability_method": "TTL stored coverage is displayed. The connector requests the configured series key and date range during acquisition.",
        "endpoint_limitations": "The configured SDMX key and date-range syntax must match the registered flow and dimensions; the current connector's source release timestamp is conditional.",
    },
    "EIA_ENERGY_MARKET_PRICES": {
        "collection_summary": "Energy-price series with provider-specific publication timing and historical coverage.",
        "collection_method": "EIA API series retrieval.",
        "period_selection": "Series-specific; the registered WTI spot series is daily.",
        "availability_method": "TTL stored coverage is displayed; no live EIA availability probe is run by the intelligence endpoint.",
        "endpoint_limitations": "A configured EIA API key and valid series identifier are required. Daily series may not publish on weekends or holidays.",
    },
    "NYFED_REFERENCE_RATES": {
        "collection_summary": "Daily administered/reference rates; published observations commonly refer to a prior business day.",
        "collection_method": "New York Fed reference-rate API or published data endpoint.",
        "period_selection": "Daily business-day reference periods.",
        "availability_method": "TTL stored coverage is displayed. The connector's returned release timestamp is inspected per observation when supplied.",
        "endpoint_limitations": "Publication timing is rate-specific; the same publication time must not be assumed for all New York Fed series.",
    },
    "OFR_FUNDING_LIQUIDITY": {
        "collection_summary": "Funding and repo market measures. Publication schedule and preliminary/final status are series-specific.",
        "collection_method": "OFR series endpoint and configured series identifier.",
        "period_selection": "The currently configured DVP repo measure is daily; provider calendars and preliminary/final status apply.",
        "availability_method": "TTL stored coverage is displayed; endpoint availability is established by the acquisition response, not this guidance endpoint.",
        "endpoint_limitations": "The OFR endpoint enforces source-specific query parameters and date-range constraints. HTTP errors remain operational failures unless the provider contract defines them as no-data responses.",
    },
    "TREASURY_NOMINAL_YIELD_CURVE": {
        "collection_summary": "Daily nominal Treasury par-yield curve observations, subject to Treasury publication and holiday calendars.",
        "collection_method": "U.S. Treasury daily nominal yield-curve XML feed.",
        "period_selection": "Daily business-day reference periods.",
        "availability_method": "TTL stored coverage is displayed. The connector requests the selected daily range.",
        "endpoint_limitations": "The current connector captures observation dates but not source publication timestamps or vintages; holidays and non-publication days are expected.",
    },
    "TREASURY_REAL_YIELD_CURVE": {
        "collection_summary": "Daily real Treasury par-yield curve observations, subject to Treasury publication and holiday calendars.",
        "collection_method": "U.S. Treasury daily real-yield curve XML feed.",
        "period_selection": "Daily business-day reference periods.",
        "availability_method": "TTL stored coverage is displayed. The connector requests the selected daily range.",
        "endpoint_limitations": "The current connector captures observation dates but not source publication timestamps or vintages; holidays and non-publication days are expected.",
    },
    "CBOE_LICENSED_VOLATILITY": {
        "collection_summary": "Licensed volatility-index data. Collection is subject to approved data entitlement and the applicable internal-use terms.",
        "collection_method": "Licensed Cboe data endpoint configured for the institution.",
        "period_selection": "Daily reference periods.",
        "availability_method": "TTL stored coverage is displayed. No live provider probe is run without a confirmed entitlement.",
        "endpoint_limitations": "Do not acquire until licensing status and the institution's API entitlement are confirmed. The current adapter captures observation dates only.",
    },
}


def dataset_guidance_profile(dataset: Any) -> dict[str, Any]:
    """Resolve dataset collection guidance from DB configuration, then curated fallback."""
    code = str(getattr(dataset, "dataset_code", "")).upper()
    curated = DATASET_PROFILES.get(code, {
        "collection_summary": getattr(dataset, "description", None) or "No curated dataset description is registered.",
        "collection_method": "Provider-specific connector; inspect series-level details.",
        "period_selection": "Use the registered series frequency when available.",
        "availability_method": "This endpoint inventories TTL records only; provider availability is not probed live.",
        "endpoint_limitations": "No curated endpoint limitations are registered for this dataset.",
    })
    raw_config = getattr(dataset, "dataset_configuration", None) or {}
    config = dict(raw_config) if isinstance(raw_config, dict) else {}
    nested = config.get("acquisition_guidance")
    guidance_config = dict(nested) if isinstance(nested, dict) else config
    fields = (
        "collection_summary",
        "collection_method",
        "period_selection",
        "availability_method",
        "endpoint_limitations",
    )
    result = {
        field: (
            str(guidance_config[field]).strip()
            if isinstance(guidance_config.get(field), str) and guidance_config[field].strip()
            else curated.get(field)
        )
        for field in fields
    }
    result["metadata_basis"] = (
        "DATABASE_METADATA"
        if any(isinstance(guidance_config.get(field), str) and guidance_config[field].strip() for field in fields)
        else ("CURATED_DATASET_PROFILE" if code in DATASET_PROFILES else "DEFAULT_DATASET_GUIDANCE")
    )
    return result


def normalize_frequency(value: str | None, series_code: str | None = None, stored_frequency: str | None = None) -> str:
    """Normalize common registry/provider frequency labels without guessing unknown codes."""
    candidates = [value, stored_frequency]
    aliases = {
        "D": "DAILY", "B": "DAILY", "BUSINESS_DAILY": "DAILY", "BUSINESS_DAY": "DAILY", "DAY": "DAILY",
        "W": "WEEKLY", "WEEK": "WEEKLY", "WEEKLY_ENDING": "WEEKLY",
        "M": "MONTHLY", "MONTH": "MONTHLY",
        "Q": "QUARTERLY", "QUARTER": "QUARTERLY", "QUARTERLY_ENDING": "QUARTERLY",
        "A": "ANNUAL", "Y": "ANNUAL", "YEARLY": "ANNUAL", "ANNUALLY": "ANNUAL",
    }
    for candidate in candidates:
        token = str(candidate or "").strip().upper().replace("-", "_")
        token = "_".join(token.split())
        if token in FREQUENCY_PROFILES:
            return token
        if token in aliases:
            return aliases[token]
        # Common provider suffixes such as Q-DEC and M1 should not be silently
        # treated as exact native labels; use explicit curated fallback instead.
    profile = SERIES_PROFILES.get(str(series_code or "").upper())
    if profile and profile.get("frequency") in FREQUENCY_PROFILES:
        return str(profile["frequency"])
    return "MIXED"


def _subtract_months(value: date, months: int) -> date:
    month_index = value.year * 12 + (value.month - 1) - months
    year, zero_month = divmod(month_index, 12)
    month = zero_month + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _align_period_start(value: date, frequency: str) -> date:
    """Align month/quarter/year series to a calendar reference-period boundary."""
    if frequency == "MONTHLY":
        return date(value.year, value.month, 1)
    if frequency == "QUARTERLY":
        quarter_start_month = ((value.month - 1) // 3) * 3 + 1
        return date(value.year, quarter_start_month, 1)
    if frequency == "ANNUAL":
        return date(value.year, 1, 1)
    return value


def _positive_int(value: Any, default: int | None = None) -> int | None:
    try:
        candidate = int(value)
    except (TypeError, ValueError):
        return default
    return candidate if candidate > 0 else default


def series_profile(series: Any) -> dict[str, Any]:
    code = str(getattr(series, "series_code", "")).upper()
    raw_stored = getattr(series, "series_metadata", None) or {}
    stored = dict(raw_stored) if isinstance(raw_stored, dict) else {}
    curated = SERIES_PROFILES.get(code, {})
    frequency = normalize_frequency(getattr(series, "frequency", None), code, stored.get("frequency"))
    frequency_data = FREQUENCY_PROFILES[frequency]

    # Runtime metadata can supersede the curated fallback as adapters mature.
    temporal_capability = str(
        stored.get("temporal_availability_capability")
        or curated.get("temporal_capability")
        or "NOT_ASSESSED"
    ).upper()
    temporal_labels = {
        "SOURCE_VINTAGE": "Source vintage supported by connector",
        "SOURCE_RELEASE_TIMESTAMP_CONDITIONAL": "Source release timestamp when supplied",
        "OBSERVATION_DATE_ONLY": "Observation date only",
        "OBSERVATION_DATE_ONLY_LICENSED": "Observation date only; licensed data",
        "UNKNOWN_CURRENT_ADAPTER": "Publication/vintage timing not currently captured",
        "NOT_ASSESSED": "Not assessed",
    }
    temporal_label = temporal_labels.get(temporal_capability, "Provider-specific review required")

    unit = getattr(series, "native_unit", None) or stored.get("native_unit") or stored.get("unit") or curated.get("native_unit")
    seasonal = getattr(series, "seasonal_adjustment", None) or stored.get("seasonal_adjustment") or curated.get("seasonal_adjustment")
    lookback_days = _positive_int(stored.get("recommended_lookback_days"), frequency_data.get("lookback_days"))
    lookback_months = _positive_int(stored.get("recommended_lookback_months"), frequency_data.get("lookback_months"))
    if stored.get("lookback_label"):
        lookback_label = str(stored["lookback_label"])
    elif lookback_months is not None:
        lookback_label = f"{lookback_months}-calendar-month lookback"
    elif lookback_days is not None:
        lookback_label = f"{lookback_days}-day lookback"
    else:
        lookback_label = frequency_data["lookback_label"]

    return {
        "series_code": code,
        "series_name": getattr(series, "series_name", code),
        "source_series_key": getattr(series, "source_series_key", None),
        "dimension_code": getattr(series, "dimension_code", None),
        "frequency": frequency,
        "frequency_label": frequency_data["label"],
        "reference_period_definition": stored.get("reference_period_definition") or frequency_data["reference_period_definition"],
        "native_unit": unit,
        "currency_code": getattr(series, "currency_code", None) or stored.get("currency_code"),
        "seasonal_adjustment": seasonal or "Not specified in series registry",
        "temporal_capability": temporal_capability,
        "temporal_capability_label": temporal_label,
        "vintage_support": stored.get("vintage_support") or curated.get("vintage_support") or "Verify source release/vintage evidence on returned observations; registry metadata is not proof of eligibility.",
        "lookback_days": int(lookback_days) if lookback_days is not None else None,
        "lookback_months": int(lookback_months) if lookback_months is not None else None,
        "lookback_label": lookback_label,
        "collection_guidance": stored.get("collection_guidance") or frequency_data["collection_guidance"],
        "release_schedule": stored.get("release_schedule_description") or "Provider release schedule not specified in the current series registry.",
        "metadata_basis": "DATABASE_METADATA" if any((getattr(series, "frequency", None), getattr(series, "native_unit", None), getattr(series, "seasonal_adjustment", None), stored)) else ("CURATED_SERIES_PROFILE" if curated else "FREQUENCY_DEFAULT"),
    }


def _candidate_lookback_start(reference_start: date, profile: dict[str, Any]) -> tuple[date, str]:
    frequency = str(profile.get("frequency") or "MIXED").upper()
    if profile.get("lookback_months") is not None:
        months = _positive_int(profile.get("lookback_months"), 6) or 6
        candidate = _subtract_months(reference_start, months)
        candidate = _align_period_start(candidate, frequency)
        return candidate, f"{months}-calendar-month lookback, aligned to {frequency.lower()} period boundary"
    days = _positive_int(profile.get("lookback_days"), 30) or 30
    candidate = reference_start - timedelta(days=days)
    return candidate, f"{days}-day lookback"


def _build_recommendation(
    profiles: Iterable[dict[str, Any]],
    reference_start: date,
    reference_end: date,
    *,
    recommendation_type: str,
    explanation_prefix: str,
) -> dict[str, Any]:
    rows = list(profiles)
    if not rows:
        rows = [{"frequency": "MIXED", "lookback_months": 6, "lookback_days": None}]
    candidates: list[tuple[date, str]] = []
    frequencies: set[str] = set()
    for row in rows:
        frequency = str(row.get("frequency") or "MIXED").upper()
        frequencies.add(frequency)
        candidates.append(_candidate_lookback_start(reference_start, row))
    start, basis = min(candidates, key=lambda item: item[0])
    lookback_days = (reference_start - start).days
    return {
        "recommended_start_date": start.isoformat(),
        "recommended_end_date": reference_end.isoformat(),
        "lookback_days": lookback_days,
        "lookback_basis": basis,
        "frequency_scope": sorted(frequencies),
        "basis": "LONGEST_SELECTED_SERIES_LOOKBACK",
        "recommendation_type": recommendation_type,
        "explanation": (
            f"{explanation_prefix} Uses the longest selected-series lookback ({basis}). "
            "Monthly, quarterly and annual lookbacks are aligned to calendar reference-period boundaries. "
            "This is an acquisition-window heuristic, not a provider release calendar, a live availability result, "
            "or a change to the canonical claim scope. Final point-in-time eligibility is determined separately by Claim Context."
        ),
    }


def recommended_window(series_profiles: Iterable[dict[str, Any]], claim_start: date, claim_end: date) -> dict[str, Any]:
    """Recommend a lookback supporting a fixed claim scope without changing it."""
    if claim_start > claim_end:
        raise ValueError("Claim period start must be on or before claim period end.")
    result = _build_recommendation(
        series_profiles,
        claim_start,
        claim_end,
        recommendation_type="CLAIM_PERIOD_SUPPORT_LOOKBACK",
        explanation_prefix=(
            "The claim period remains authoritative. The earlier acquisition start is only a lookback to include "
            "preceding reference periods that may have been released or revised during the claim window."
        ),
    )
    result["claim_period_start"] = claim_start.isoformat()
    result["claim_period_end"] = claim_end.isoformat()
    return result


def _last_completed_month_end(as_of_date: date) -> date:
    current_month_start = date(as_of_date.year, as_of_date.month, 1)
    previous_month_end = current_month_start - timedelta(days=1)
    return previous_month_end


def _last_completed_quarter_end(as_of_date: date) -> date:
    quarter_start_month = ((as_of_date.month - 1) // 3) * 3 + 1
    current_quarter_start = date(as_of_date.year, quarter_start_month, 1)
    return current_quarter_start - timedelta(days=1)


def _last_completed_year_end(as_of_date: date) -> date:
    return date(as_of_date.year - 1, 12, 31)


def recommended_backfill_window(series_profiles: Iterable[dict[str, Any]], as_of_date: date) -> dict[str, Any]:
    """Recommend a frequency-aware recent backfill using complete calendar periods where known."""
    profiles = list(series_profiles)
    frequencies = {str(row.get("frequency") or "MIXED").upper() for row in profiles}
    end_date = as_of_date
    end_basis = "as-of date; provider calendars and publication lag still apply"
    if frequencies == {"MONTHLY"}:
        end_date = _last_completed_month_end(as_of_date)
        end_basis = "end of the last completed calendar month"
    elif frequencies == {"QUARTERLY"}:
        end_date = _last_completed_quarter_end(as_of_date)
        end_basis = "end of the last completed calendar quarter"
    elif frequencies == {"ANNUAL"}:
        end_date = _last_completed_year_end(as_of_date)
        end_basis = "end of the last completed calendar year"

    result = _build_recommendation(
        profiles,
        as_of_date,
        end_date,
        recommendation_type="FREQUENCY_AWARE_RECENT_BACKFILL",
        explanation_prefix=(
            f"This recent historical window is a conservative starting point for the selected series, ending at the {end_basis}. "
            "It is not a guarantee that the provider has published every period or that all requested dates are eligible."
        ),
    )
    result["as_of_date"] = as_of_date.isoformat()
    result["end_period_basis"] = end_basis
    return result


def coverage_status(coverage: dict[str, Any], start_date: date | None, end_date: date | None) -> str:
    total = int(coverage.get("current_observation_count", 0) or 0)
    in_window = int(coverage.get("collection_window_count", 0) or 0)
    if total == 0:
        return "NO_STORED_OBSERVATIONS"
    if (start_date or end_date) and in_window == 0:
        return "NO_OBSERVATIONS_IN_SELECTED_WINDOW"
    if (start_date or end_date) and 0 < in_window < total:
        return "PARTIAL_STORED_COVERAGE_IN_WINDOW"
    return "STORED_OBSERVATIONS_PRESENT"


def preflight_warnings(
    series_profiles: Iterable[dict[str, Any]],
    coverage_by_code: dict[str, dict[str, Any]],
    start_date: date | None,
    end_date: date | None,
    *,
    collection_mode: str = "HISTORICAL_BACKFILL",
    claim_period_start: date | None = None,
    claim_period_end: date | None = None,
    source_enabled: bool = True,
    connector_present: bool = True,
    connector_enabled: bool = True,
    licensing_class: str | None = None,
    licensing_status: str | None = None,
    missing_credentials: Iterable[str] = (),
    license_evidence_missing: bool = False,
    series_selected: bool = True,
    today: date | None = None,
) -> list[dict[str, str]]:
    rows = list(series_profiles)
    warnings: list[dict[str, str]] = []
    mode = str(collection_mode or "HISTORICAL_BACKFILL").upper()
    today = today or datetime.now(timezone.utc).date()
    frequencies = {str(row.get("frequency") or "MIXED") for row in rows}
    inventory_window_applies = bool(start_date or end_date) or mode == "HISTORICAL_BACKFILL" or (mode == "CLAIM_PERIOD_SUPPORT" and claim_period_start is not None and claim_period_end is not None)

    if not rows:
        warnings.append({"code": "NO_ENABLED_SERIES", "severity": "BLOCKING", "message": "This dataset has no enabled canonical series available for acquisition."})
    elif not series_selected:
        warnings.append({"code": "SERIES_SELECTION_REQUIRED", "severity": "BLOCKING", "message": "Select one or more canonical series before creating an acquisition run. The current panel is showing dataset-level guidance for all enabled series."})
    if not source_enabled:
        warnings.append({"code": "SOURCE_DISABLED", "severity": "BLOCKING", "message": "The provider source is disabled. Enable the source before creating an acquisition run."})
    if not connector_present:
        warnings.append({"code": "CONNECTOR_NOT_CONFIGURED", "severity": "BLOCKING", "message": "No connector configuration exists for this provider."})
    elif not connector_enabled:
        warnings.append({"code": "CONNECTOR_DISABLED", "severity": "BLOCKING", "message": "The provider connector is disabled. Enable it before creating an acquisition run."})

    missing_env = sorted({str(name) for name in missing_credentials if str(name).strip()})
    if missing_env:
        warnings.append({
            "code": "PROVIDER_CREDENTIALS_MISSING",
            "severity": "BLOCKING",
            "message": "Required provider configuration is missing: " + ", ".join(missing_env) + ". Configure the named environment variables; secret values are never displayed here.",
        })

    license_class = str(licensing_class or "UNKNOWN").upper()
    license_state = str(licensing_status or "UNCONFIRMED").upper()
    public_access = license_class in {"PUBLIC", "OPEN_GOVERNMENT", "PUBLIC_WITH_TERMS"}
    confirmed_entitlement = license_state in {"LICENSED_INTERNAL_USE", "LICENSED_RESEARCH"}
    if license_evidence_missing or (not public_access and not confirmed_entitlement):
        warnings.append({
            "code": "LICENSING_ENTITLEMENT_REQUIRED",
            "severity": "BLOCKING",
            "message": "The provider data class requires confirmed entitlement before collection. Verify the institution's license and connector entitlement settings.",
        })
    elif license_class == "PUBLIC_WITH_TERMS":
        warnings.append({
            "code": "PUBLIC_TERMS_APPLY",
            "severity": "WARNING",
            "message": "Public API access is subject to provider terms, attribution and reuse restrictions. Confirm the intended institutional use is permitted.",
        })

    if mode not in {"LATEST_COLLECTION", "HISTORICAL_BACKFILL", "CLAIM_PERIOD_SUPPORT"}:
        warnings.append({"code": "INVALID_COLLECTION_MODE", "severity": "BLOCKING", "message": "Select a supported collection mode."})
    if mode in {"HISTORICAL_BACKFILL", "CLAIM_PERIOD_SUPPORT"} and (start_date is None or end_date is None):
        warnings.append({"code": "ACQUISITION_WINDOW_REQUIRED", "severity": "BLOCKING", "message": "Provide both acquisition dates or use Latest collection."})
    if mode == "CLAIM_PERIOD_SUPPORT" and (claim_period_start is None or claim_period_end is None):
        warnings.append({"code": "CLAIM_PERIOD_REQUIRED", "severity": "BLOCKING", "message": "Provide both authoritative claim-period dates before using Claim-period support."})
    if start_date and end_date and start_date > end_date:
        warnings.append({"code": "INVALID_DATE_ORDER", "severity": "BLOCKING", "message": "Acquisition start date must be on or before end date."})
    if claim_period_start and claim_period_end and claim_period_start > claim_period_end:
        warnings.append({"code": "INVALID_CLAIM_DATE_ORDER", "severity": "BLOCKING", "message": "Claim-period start date must be on or before end date."})
    if (start_date and start_date > today) or (end_date and end_date > today):
        warnings.append({"code": "FUTURE_ACQUISITION_DATE", "severity": "BLOCKING", "message": f"Acquisition dates cannot be in the future. The latest supported date is {today.isoformat()} UTC."})
    if (claim_period_start and claim_period_start > today) or (claim_period_end and claim_period_end > today):
        warnings.append({"code": "FUTURE_CLAIM_PERIOD_DATE", "severity": "BLOCKING", "message": f"Claim-period dates cannot be in the future. The latest supported date is {today.isoformat()} UTC."})

    if start_date or end_date:
        for row in rows:
            frequency = str(row.get("frequency") or "MIXED").upper()
            if frequency == "MONTHLY":
                if start_date and start_date.day != 1:
                    warnings.append({"code": "PARTIAL_MONTH_START", "severity": "WARNING", "message": f"{row['series_name']}: the selected start date is inside a calendar month. A monthly observation may be labeled by the first day of its reference month."})
                if end_date and end_date.day != calendar.monthrange(end_date.year, end_date.month)[1]:
                    warnings.append({"code": "PARTIAL_MONTH_END", "severity": "WARNING", "message": f"{row['series_name']}: the selected end date is inside a calendar month. The last complete monthly reference period may fall outside this window."})
            elif frequency == "QUARTERLY":
                if start_date and start_date != _align_period_start(start_date, "QUARTERLY"):
                    warnings.append({"code": "PARTIAL_QUARTER_START", "severity": "WARNING", "message": f"{row['series_name']}: the selected start date is inside a calendar quarter. Consider starting at the quarter boundary when a complete quarterly reference period is required."})
                if end_date and _last_completed_quarter_end(end_date + timedelta(days=1)) != end_date:
                    warnings.append({"code": "PARTIAL_QUARTER_END", "severity": "WARNING", "message": f"{row['series_name']}: the selected end date is inside a calendar quarter rather than at quarter-end. The provider may return only completed periods."})
            elif frequency == "ANNUAL":
                if start_date and not (start_date.month == 1 and start_date.day == 1):
                    warnings.append({"code": "PARTIAL_YEAR_START", "severity": "WARNING", "message": f"{row['series_name']}: the selected start date is inside a calendar year. Consider January 1 for complete annual reference periods."})
                if end_date and not (end_date.month == 12 and end_date.day == 31):
                    warnings.append({"code": "PARTIAL_YEAR_END", "severity": "WARNING", "message": f"{row['series_name']}: the selected end date is inside a calendar year. Consider December 31 for complete annual reference periods."})

    if len(frequencies) > 1:
        warnings.append({
            "code": "MIXED_FREQUENCY_SELECTION",
            "severity": "INFO",
            "message": "Selected series use different reference-period frequencies. The recommended window uses the longest selected-series lookback; check provider calendars and release timing for each series.",
        })

    for row in rows:
        code = row["series_code"]
        coverage = coverage_by_code.get(code, {})
        total = int(coverage.get("current_observation_count", 0) or 0)
        in_window = int(coverage.get("collection_window_count", 0) or 0)
        if total == 0:
            warnings.append({
                "code": "NO_STORED_OBSERVATIONS",
                "severity": "INFO",
                "message": f"{row['series_name']}: no current canonical observations are stored yet. This is not a live provider availability result.",
            })
        elif inventory_window_applies and in_window == 0:
            warnings.append({
                "code": "NO_STORED_OBSERVATIONS_IN_WINDOW",
                "severity": "INFO",
                "message": f"{row['series_name']}: no current canonical observations are stored inside the selected observation-period window.",
            })
        temporal = str(row.get("temporal_capability") or "NOT_ASSESSED")
        if temporal in {"UNKNOWN_CURRENT_ADAPTER", "OBSERVATION_DATE_ONLY", "OBSERVATION_DATE_ONLY_LICENSED"}:
            warnings.append({
                "code": "TEMPORAL_PROVENANCE_LIMITATION",
                "severity": "WARNING",
                "message": f"{row['series_name']}: the current connector does not establish source publication/vintage timing consistently. Acquired observations may remain ineligible for point-in-time Claim Context.",
            })
        elif temporal == "SOURCE_RELEASE_TIMESTAMP_CONDITIONAL" and int(coverage.get("source_timed_observation_count", 0) or 0) == 0 and total > 0:
            warnings.append({
                "code": "CONDITIONAL_RELEASE_TIMESTAMP_UNOBSERVED",
                "severity": "WARNING",
                "message": f"{row['series_name']}: the connector can capture release timestamps when supplied, but none are present in the current stored inventory. Review individual records before using them as point-in-time evidence.",
            })
    return warnings
