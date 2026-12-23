"""Human-readable labels for typed semantic values in TTL V2 reports.

This helper is intentionally not a general text normalizer. Callers should use
it only for fields whose contract defines the value as a domain, object type,
relationship, status, classification, or audience code. Opaque identifiers,
free-form narrative, hashes, versions, and source references must be rendered
verbatim.
"""
from __future__ import annotations

from enum import Enum
import re
from typing import Any


_DISPLAY_ALIASES = {
    "TVS_V1": "TVS 1.0",
    "TVS_V2": "TVS 2.0",
    "NOT_CLASSIFIED_BY_PTL": "Not Classified by PTL",
    "ESTABLISHMENT_READY": "Establishment Ready",
    "NOT_ESTABLISHED": "Not Established",
    "GENERATED_INTERNAL_PREVIEW": "Generated Internal Preview",
    "NOT_APPROVED_FOR_PUBLICATION": "Not Approved for Publication",
    "SOURCE_UNAVAILABLE": "Source Unavailable",
    "PTL_RENDER_INPUT": "PTL Render Input",
}

_ACRONYMS = {
    "2fa": "2FA",
    "api": "API",
    "aml": "AML",
    "csv": "CSV",
    "css": "CSS",
    "html": "HTML",
    "id": "ID",
    "iis": "IIS",
    "iso": "ISO",
    "json": "JSON",
    "jwt": "JWT",
    "kyc": "KYC",
    "mfa": "MFA",
    "pdf": "PDF",
    "ptl": "PTL",
    "sha": "SHA",
    "sha1": "SHA-1",
    "sha256": "SHA-256",
    "sql": "SQL",
    "sso": "SSO",
    "ttl": "TTL",
    "tvs": "TVS",
    "ucs": "UCS",
    "ui": "UI",
    "url": "URL",
    "utc": "UTC",
    "uuid": "UUID",
    "xml": "XML",
}


def format_semantic_label(value: Any) -> str:
    """Return a readable label without mutating the underlying canonical value.

    Underscore-delimited enum/code values are converted to title case, with
    common institutional acronyms retained. Already human-readable mixed-case
    strings are returned unchanged. The function does not remove underscores
    from arbitrary prose or from opaque identifiers because it is only called
    at explicitly semantic presentation boundaries.
    """
    if value is None:
        return ""
    raw = value.value if isinstance(value, Enum) else str(value)
    raw = raw.strip()
    if not raw:
        return ""
    alias = _DISPLAY_ALIASES.get(raw.upper())
    if alias is not None:
        return alias

    # Only transform simple code tokens. Punctuation, whitespace, URI-like
    # values and opaque identifiers are left byte-for-byte unchanged, even if
    # they contain underscores.
    if not re.fullmatch(r"[A-Za-z0-9]+(?:_[A-Za-z0-9]+)*", raw):
        return raw
    if "_" not in raw and not raw.isupper():
        return raw

    tokens = [token for token in re.split(r"_+", raw) if token]
    if not tokens:
        return raw

    rendered: list[str] = []
    for token in tokens:
        key = token.lower()
        if key in _ACRONYMS:
            rendered.append(_ACRONYMS[key])
        elif token.isupper():
            rendered.append(token.title())
        else:
            rendered.append(token[:1].upper() + token[1:])
    return " ".join(rendered)
