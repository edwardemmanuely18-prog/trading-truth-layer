"""Canonical language/locale and date-format choices for workspace preferences.

The legacy value ``English`` remains accepted for existing workspaces. New
selections use BCP-47 locale identifiers so Intl.DateTimeFormat can apply
language- and region-aware conventions consistently.
"""
from __future__ import annotations

SUPPORTED_WORKSPACE_LOCALES: dict[str, str] = {
    "en-US": "English (United States)",
    "en-GB": "English (United Kingdom)",
    "en-001": "English (International)",
    "sw-TZ": "Kiswahili (Tanzania)",
    "fr-FR": "French (France)",
    "fr-CA": "French (Canada)",
    "de-DE": "German (Germany)",
    "es-ES": "Spanish (Spain)",
    "es-MX": "Spanish (Mexico)",
    "pt-BR": "Portuguese (Brazil)",
    "pt-PT": "Portuguese (Portugal)",
    "ar-SA": "Arabic (Saudi Arabia)",
    "hi-IN": "Hindi (India)",
    "ja-JP": "Japanese (Japan)",
    "zh-CN": "Chinese (Simplified, China)",
    "zh-TW": "Chinese (Traditional, Taiwan)",
    "it-IT": "Italian (Italy)",
    "nl-NL": "Dutch (Netherlands)",
}

# Existing rows use this human-readable default. Preserve it until an
# administrator explicitly chooses a locale; the frontend maps it to en-US.
LEGACY_WORKSPACE_LANGUAGES = frozenset({"English"})

SUPPORTED_WORKSPACE_DATE_FORMATS: dict[str, str] = {
    "YYYY-MM-DD": "2026-11-22 — ISO 8601",
    "DD/MM/YYYY": "22/11/2026 — Day / Month / Year",
    "MM/DD/YYYY": "11/22/2026 — Month / Day / Year",
    "DD.MM.YYYY": "22.11.2026 — Day.Month.Year",
    "DD-MM-YYYY": "22-11-2026 — Day-Month-Year",
    "YYYY/MM/DD": "2026/11/22 — Year / Month / Day",
    "DD MMM YYYY": "22 Nov 2026 — Day abbreviated month year",
    "MMM DD, YYYY": "Nov 22, 2026 — Month day, year",
    "DD MMMM YYYY": "22 November 2026 — Day full month year",
}


def normalize_workspace_language(value: str) -> str:
    """Return a supported canonical BCP-47 locale or the preserved legacy value."""
    candidate = str(value or "").strip()
    if not candidate or len(candidate) > 35:
        raise ValueError("A supported workspace language/locale is required.")
    if candidate in LEGACY_WORKSPACE_LANGUAGES:
        return candidate
    by_casefold = {key.casefold(): key for key in SUPPORTED_WORKSPACE_LOCALES}
    canonical = by_casefold.get(candidate.casefold())
    if canonical is None:
        raise ValueError(f"Unsupported workspace language/locale: {candidate!r}.")
    return canonical


def normalize_workspace_date_format(value: str) -> str:
    """Validate one explicit, supported workspace calendar date convention."""
    candidate = str(value or "").strip()
    if candidate not in SUPPORTED_WORKSPACE_DATE_FORMATS:
        raise ValueError(f"Unsupported workspace date format: {candidate!r}.")
    return candidate
