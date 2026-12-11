"""Canonical page-to-domain access registry for TTL frontend surfaces.

Page visibility is a navigation/UX projection. Every data operation must still
be authorized by its backend API route policy. Plan entitlement evaluation is
owned by Entitlements V2 and is not yet populated in this registry.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import re
from typing import Final, Mapping
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class PageAccessPolicy:
    page_id: str
    source_file: str
    access_class: str
    domain: str | None
    minimum_level: str | None
    requires_workspace: bool
    resource_scope: str
    review_status: str
    legacy_page_id: str | None = None
    entitlement_key: str | None = None


_INVENTORY_PATH = Path(__file__).with_name("page_access_inventory.json")
_INVENTORY = json.loads(_INVENTORY_PATH.read_text(encoding="utf-8"))
PAGE_ACCESS_REGISTRY: Final[Mapping[str, PageAccessPolicy]] = MappingProxyType({
    row["page_id"]: PageAccessPolicy(
        page_id=row["page_id"],
        source_file=row["source_file"],
        access_class=row["access_class"],
        domain=row.get("domain"),
        minimum_level=row.get("minimum_level"),
        requires_workspace=bool(row.get("requires_workspace")),
        resource_scope=row.get("resource_scope", "unknown"),
        review_status=row.get("review_status", "page_policy_review_required"),
        legacy_page_id=row.get("legacy_page_id"),
        entitlement_key=row.get("entitlement_key"),
    )
    for row in _INVENTORY["pages"]
})


def get_page_access_policy(page_id: str) -> PageAccessPolicy:
    key = _normalize_path(page_id)
    try:
        return PAGE_ACCESS_REGISTRY[key]
    except KeyError as exc:
        raise KeyError(f"TTL page access policy is not registered: {key!r}") from exc


def resolve_page_access_policy(path: str) -> PageAccessPolicy | None:
    """Resolve a concrete URL against Next.js route templates in the registry."""
    candidate = _normalize_path(path)
    exact = PAGE_ACCESS_REGISTRY.get(candidate)
    if exact is not None:
        return exact
    for template, policy in PAGE_ACCESS_REGISTRY.items():
        pattern = re.escape(template)
        pattern = re.sub(r"\\\{[^/]+\\\}", r"[^/]+", pattern)
        if re.fullmatch(pattern, candidate):
            return policy
    return None


def _normalize_path(path: str) -> str:
    value = str(path or "").split("?", 1)[0].strip()
    if not value.startswith("/"):
        value = "/" + value
    if len(value) > 1:
        value = value.rstrip("/")
    return value or "/"


PAGE_ACCESS_INVENTORY_SUMMARY: Final[dict] = {
    "page_count": int(_INVENTORY["page_count"]),
    "workspace_pages": sum(1 for item in PAGE_ACCESS_REGISTRY.values() if item.access_class == "workspace"),
    "public_pages": sum(1 for item in PAGE_ACCESS_REGISTRY.values() if item.access_class == "public"),
}

__all__ = [
    "PageAccessPolicy",
    "PAGE_ACCESS_REGISTRY",
    "PAGE_ACCESS_INVENTORY_SUMMARY",
    "get_page_access_policy",
    "resolve_page_access_policy",
]
