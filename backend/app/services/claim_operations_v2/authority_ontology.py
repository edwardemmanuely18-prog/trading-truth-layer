from __future__ import annotations

"""Governed aliases for native authority terminology.

Instrument labels are preserved separately from the type of the authority holder.
Recognizing a document name never creates an authority basis: the source must
still explicitly declare the holder/source and the authority it establishes.
"""

import re
from typing import Any

AUTHORITY_ONTOLOGY_VERSION = "TTL-AUTHORITY-ONTOLOGY-V1"


def _norm(value: Any) -> str:
    value = getattr(value, "value", value)
    return re.sub(r"[^A-Z0-9]+", "_", str(value or "").strip().upper()).strip("_")


_AUTHORITY_TYPE_ALIASES: dict[str, str] = {
    "PERSON": "PERSON",
    "INDIVIDUAL": "PERSON",
    "NATURAL_PERSON": "PERSON",
    "AUTHORIZED_SIGNATORY": "PERSON",
    "AUTHORISED_SIGNATORY": "PERSON",
    "SIGNATORY": "PERSON",
    "AUTHORIZED_PERSON": "PERSON",
    "AUTHORISED_PERSON": "PERSON",
    "ORGANIZATION": "ORGANIZATION",
    "ORGANISATION": "ORGANIZATION",
    "LEGAL_ENTITY": "ORGANIZATION",
    "CORPORATE_ENTITY": "ORGANIZATION",
    "COMPANY": "ORGANIZATION",
    "INSTITUTION": "ORGANIZATION",
    "BROKER": "BROKER",
    "BROKERAGE": "BROKER",
    "BROKER_DEALER": "BROKER",
    "EXECUTING_BROKER": "BROKER",
    "CUSTODIAN": "CUSTODIAN",
    "CUSTODY_PROVIDER": "CUSTODIAN",
    "CUSTODY_INSTITUTION": "CUSTODIAN",
    "BANK": "BANK",
    "BANKING_INSTITUTION": "BANK",
    "PAYMENT_BANK": "BANK",
    "MARKET_OPERATOR": "MARKET_OPERATOR",
    "EXCHANGE": "MARKET_OPERATOR",
    "TRADING_VENUE": "MARKET_OPERATOR",
    "REGULATOR": "REGULATOR",
    "REGULATORY_AUTHORITY": "REGULATOR",
    "AUDITOR": "AUDITOR",
    "EXTERNAL_AUDITOR": "AUDITOR",
    "AUDIT_FIRM": "AUDITOR",
    "INDEPENDENT_REVIEWER": "INDEPENDENT_REVIEWER",
    "INDEPENDENT_REVIEW_FIRM": "INDEPENDENT_REVIEWER",
    "INTERNAL_GOVERNANCE": "INTERNAL_GOVERNANCE",
    "BOARD": "INTERNAL_GOVERNANCE",
    "BOARD_OF_DIRECTORS": "INTERNAL_GOVERNANCE",
    "GOVERNANCE_COMMITTEE": "INTERNAL_GOVERNANCE",
    "SYSTEM": "SYSTEM",
    "TECHNICAL_SYSTEM": "SYSTEM",
    "SYSTEM_SERVICE": "SYSTEM",
    "CONTRACT": "CONTRACT",
    "CONTRACTUAL_INSTRUMENT": "CONTRACT",
    "LEGAL_AGREEMENT": "CONTRACT",
}

_AUTHORITY_INSTRUMENT_ALIASES: dict[str, str] = {
    "AUTHORIZED_SIGNATORY_REGISTER": "AUTHORIZED_SIGNATORY_REGISTER",
    "AUTHORISED_SIGNATORY_REGISTER": "AUTHORIZED_SIGNATORY_REGISTER",
    "SIGNATORY_REGISTER": "AUTHORIZED_SIGNATORY_REGISTER",
    "BOARD_RESOLUTION": "BOARD_RESOLUTION",
    "CORPORATE_RESOLUTION": "CORPORATE_RESOLUTION",
    "ACCOUNT_MANDATE": "ACCOUNT_MANDATE",
    "TRADING_ACCOUNT_MANDATE": "ACCOUNT_MANDATE",
    "POWER_OF_ATTORNEY": "POWER_OF_ATTORNEY",
    "POA": "POWER_OF_ATTORNEY",
    "DELEGATION_OF_AUTHORITY": "DELEGATION_OF_AUTHORITY",
    "AUTHORITY_LETTER": "AUTHORITY_LETTER",
    "AUTHORIZATION_LETTER": "AUTHORITY_LETTER",
    "AUTHORISATION_LETTER": "AUTHORITY_LETTER",
    "COMPANY_REGISTRY_EXTRACT": "COMPANY_REGISTRY_EXTRACT",
    "CORPORATE_REGISTRY_EXTRACT": "COMPANY_REGISTRY_EXTRACT",
    "DIRECTORSHIP_REGISTER": "DIRECTORSHIP_REGISTER",
    "ACCOUNT_CONTROL_AGREEMENT": "ACCOUNT_CONTROL_AGREEMENT",
    "BROKER_ACCOUNT_AUTHORIZATION": "BROKER_ACCOUNT_AUTHORIZATION",
    "BROKER_ACCOUNT_MANDATE": "BROKER_ACCOUNT_AUTHORIZATION",
}


def normalize_authority_type(value: Any) -> str | None:
    """Return a canonical AuthorityType token only for governed aliases."""
    token = _norm(value)
    return _AUTHORITY_TYPE_ALIASES.get(token)


def normalize_authority_instrument(value: Any) -> str | None:
    """Canonicalize known instrument labels while retaining unknown source text elsewhere."""
    token = _norm(value)
    if not token:
        return None
    return _AUTHORITY_INSTRUMENT_ALIASES.get(token)


def authority_alias_manifest() -> dict[str, dict[str, str]]:
    """Expose a copy for audit/UI diagnostics and tests."""
    return {
        "ontology_version": AUTHORITY_ONTOLOGY_VERSION,
        "authority_type_aliases": dict(_AUTHORITY_TYPE_ALIASES),
        "authority_instrument_aliases": dict(_AUTHORITY_INSTRUMENT_ALIASES),
    }
