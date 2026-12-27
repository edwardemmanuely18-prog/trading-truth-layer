from __future__ import annotations

import re
from urllib.parse import urlsplit
from uuid import UUID

SUBJECT_TYPES = frozenset({"INSTITUTION", "FUND", "STRATEGY", "ACCOUNT"})
SUBJECT_STATUSES = frozenset({"DRAFT", "ACTIVE", "ARCHIVED"})

# Section labels and boundaries follow the PTL profile content model. These
# are draft composition controls, not audience permissions or disclosure grants.
PROFILE_SECTIONS: dict[str, tuple[str, ...]] = {
    "INSTITUTION": (
        "institutional_identity",
        "ownership_and_structure",
        "leadership_and_personnel",
        "governance",
        "operational_arrangements",
        "investment_operations",
        "claims_and_representations",
        "institutional_assessment",
        "historical_development",
    ),
    "FUND": (
        "institutional_identity",
        "ownership_and_structure",
        "leadership_and_personnel",
        "governance",
        "operational_arrangements",
        "investment_operations",
        "claims_and_representations",
        "institutional_assessment",
        "historical_development",
    ),
    "ACCOUNT": (
        "account_identity",
        "account_provider",
        "account_association",
        "account_ownership",
        "account_mandate",
        "account_connections",
        "account_documents",
        "account_access_disclosure",
    ),
    "STRATEGY": (
        "strategy_identity",
        "investment_mandate",
        "investment_thesis",
        "investment_process",
        "team_and_authority",
        "risk_framework",
        "strategy_characteristics",
        "performance_history",
        "track_record_context",
        "market_context",
        "stress_period_analysis",
        "evidence_assessment",
        "verification_context",
        "historical_assessment",
    ),
}

# Directed, effective-dated subject relationships. Account and vehicle links are
# intentionally deferred until their canonical subject-reference contracts are mapped.
RELATIONSHIP_RULES: dict[tuple[str, str], frozenset[str]] = {
    ("INSTITUTION", "FUND"): frozenset({"INSTITUTION_MANAGES_FUND"}),
    ("INSTITUTION", "STRATEGY"): frozenset({"INSTITUTION_MANAGES_STRATEGY"}),
    ("FUND", "STRATEGY"): frozenset({"FUND_HAS_STRATEGY"}),
}

_CODE_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def normalize_subject_code(value: str) -> str:
    """Normalize a human-entered identifier to a bounded stable workspace code."""
    raw = str(value or "").strip().lower()
    normalized = re.sub(r"[^a-z0-9]+", "-", raw).strip("-")
    if not normalized or len(normalized) > 96 or not _CODE_RE.fullmatch(normalized):
        raise ValueError("Subject code must contain 1–96 letters/numbers separated by hyphens.")
    return normalized


def validate_website_url(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    if not normalized:
        return None
    if len(normalized) > 320:
        raise ValueError("Website URL must not exceed 320 characters.")
    parsed = urlsplit(normalized)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Website URL must be an absolute HTTP or HTTPS URL.")
    if parsed.username or parsed.password:
        raise ValueError("Website URL must not contain embedded credentials.")
    return normalized


def validate_profile_sections(
    subject_type: str,
    included_sections: list[str],
    section_order: list[str],
) -> tuple[list[str], list[str]]:
    normalized_type = str(subject_type or "").strip().upper()
    allowed = PROFILE_SECTIONS.get(normalized_type)
    if allowed is None:
        raise ValueError("Unsupported PTL profile subject type.")

    included = [str(item).strip() for item in included_sections]
    order = [str(item).strip() for item in section_order]
    if len(included) != len(set(included)):
        raise ValueError("Included profile sections must be unique.")
    if len(order) != len(set(order)):
        raise ValueError("Profile section order must not contain duplicates.")
    unknown = sorted((set(included) | set(order)) - set(allowed))
    if unknown:
        raise ValueError("Unsupported profile section(s): " + ", ".join(unknown))
    if set(order) != set(included):
        raise ValueError("Section order must contain every included section exactly once.")
    return included, order


def validate_subject_relationship(
    source_type: str,
    target_type: str,
    relationship_type: str,
    source_subject_id: UUID,
    target_subject_id: UUID,
) -> str:
    if source_subject_id == target_subject_id:
        raise ValueError("A subject cannot be related to itself.")
    key = (str(source_type).upper(), str(target_type).upper())
    relationship = str(relationship_type or "").strip().upper()
    allowed = RELATIONSHIP_RULES.get(key, frozenset())
    if relationship not in allowed:
        raise ValueError(
            f"Relationship {relationship or '(empty)'} is not valid for {key[0]} → {key[1]}."
        )
    return relationship
