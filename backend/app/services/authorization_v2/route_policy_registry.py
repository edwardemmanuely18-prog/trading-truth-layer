"""Canonical route-level authorization policy registry for TTL V2.

The checked-in route-policy inventory is the single declaration source for
route identity, domain, minimum access level and optional elevated action.
This registry does not grant access; Administration V2 assignments remain the
source of each member's effective permissions.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
from types import MappingProxyType
from typing import Final, Mapping

from app.services.administration_v2.access_catalog import (
    DomainAccessLevel,
    ElevatedPermissionAction,
    TTLDomain,
    require_access_level,
    require_domain,
    require_elevated_action,
)


@dataclass(frozen=True, slots=True)
class RoutePolicy:
    policy_id: str
    domain: TTLDomain
    minimum_level: DomainAccessLevel
    scope_kind: str = "workspace"
    elevated_action: ElevatedPermissionAction | None = None
    route_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class LegacyDuplicateRouteExemption:
    """One exact, source-controlled legacy collision group.

    Exemptions suppress only the duplicate-collision release blocker. They do
    not remove route records, grant access, or mark legacy handlers as V2.
    """
    method: str
    path: str
    route_ids: tuple[str, ...]
    legacy_route_ids: tuple[str, ...]
    canonical_route_id: str | None
    rationale: str


_INVENTORY_PATH = Path(__file__).with_name("route_policy_inventory.json")
_INVENTORY = json.loads(_INVENTORY_PATH.read_text(encoding="utf-8"))
_ROUTE_INVENTORY: tuple[dict, ...] = tuple(_INVENTORY["routes"])


def _build_legacy_duplicate_exemptions() -> tuple[LegacyDuplicateRouteExemption, ...]:
    """Load exact duplicate groups approved as V1 compatibility collisions.

    A mixed V1/V2 group is exempt only if its canonical V2 route is explicitly
    named and the validator later confirms that FastAPI registers it first.
    """
    by_route_id = {str(row["route_id"]): row for row in _ROUTE_INVENTORY}
    result: list[LegacyDuplicateRouteExemption] = []
    seen_keys: set[tuple[str, str]] = set()
    seen_ids: set[str] = set()

    for raw in _INVENTORY.get("legacy_duplicate_exemptions", ()):
        method = str(raw.get("method", "")).upper()
        path = str(raw.get("path", ""))
        route_ids = tuple(str(value) for value in raw.get("route_ids", ()))
        legacy_ids = tuple(str(value) for value in raw.get("legacy_route_ids", ()))
        canonical_raw = raw.get("canonical_route_id")
        canonical_id = str(canonical_raw) if canonical_raw else None
        rationale = str(raw.get("rationale", "")).strip()
        key = (method, path)

        if not method or not path or key in seen_keys:
            raise RuntimeError(f"Invalid or duplicate legacy route exemption key: {key!r}.")
        if len(route_ids) < 2 or len(route_ids) != len(set(route_ids)):
            raise RuntimeError(f"Legacy route exemption {key!r} must declare unique duplicate route IDs.")
        if not legacy_ids or len(legacy_ids) != len(set(legacy_ids)):
            raise RuntimeError(f"Legacy route exemption {key!r} must declare unique legacy route IDs.")
        if set(route_ids) != set(legacy_ids) | ({canonical_id} if canonical_id else set()):
            raise RuntimeError(f"Legacy route exemption {key!r} has inconsistent route classifications.")
        if canonical_id and canonical_id in legacy_ids:
            raise RuntimeError(f"Canonical route cannot also be legacy in exemption {key!r}.")
        if not rationale:
            raise RuntimeError(f"Legacy route exemption {key!r} requires a rationale.")

        for route_id in route_ids:
            row = by_route_id.get(route_id)
            if row is None:
                raise RuntimeError(f"Legacy route exemption {key!r} references unknown route {route_id!r}.")
            if str(row.get("method", "")).upper() != method or str(row.get("path", "")) != path:
                raise RuntimeError(f"Legacy route exemption {key!r} references a route on another method/path.")
            if route_id in seen_ids:
                raise RuntimeError(f"Route {route_id!r} is assigned to multiple duplicate exemptions.")
            seen_ids.add(route_id)

        for route_id in legacy_ids:
            if by_route_id[route_id].get("lifecycle_class") != "legacy_compatibility":
                raise RuntimeError(f"Legacy route {route_id!r} lacks legacy_compatibility classification.")
        if canonical_id:
            canonical_row = by_route_id[canonical_id]
            if canonical_row.get("lifecycle_class") != "canonical_v2":
                raise RuntimeError(f"Canonical route {canonical_id!r} lacks canonical_v2 classification.")
            if not canonical_row.get("policy_id") or canonical_row.get("coverage_status") != "v2_route_policy_registry":
                raise RuntimeError(f"Canonical route {canonical_id!r} is not bound to a V2 route policy.")

        result.append(LegacyDuplicateRouteExemption(
            method=method,
            path=path,
            route_ids=route_ids,
            legacy_route_ids=legacy_ids,
            canonical_route_id=canonical_id,
            rationale=rationale,
        ))
        seen_keys.add(key)

    return tuple(result)


def _build_registry() -> dict[str, RoutePolicy]:
    """Build policy objects and validate every route bound to each policy.

    A policy may be shared by multiple operations, but every bound operation
    must have the same workspace scope, domain, minimum level and elevated
    action. This preserves one authorization contract instead of inventing
    duplicate policy IDs for handlers that intentionally reuse one guard.
    """
    rows_by_policy: dict[str, list[dict]] = {}
    for row in _ROUTE_INVENTORY:
        policy_id = row.get("policy_id")
        if policy_id:
            rows_by_policy.setdefault(str(policy_id), []).append(row)

    result: dict[str, RoutePolicy] = {}
    globally_bound_route_ids: set[str] = set()
    for policy_id, bound_rows in rows_by_policy.items():
        if not bound_rows:
            raise RuntimeError(f"Route policy {policy_id!r} has no registered operations.")

        route_ids: list[str] = []
        contracts: set[tuple[str, str, str | None, str]] = set()
        for row in bound_rows:
            route_id = str(row["route_id"])
            route_path = str(row["path"])
            if route_id in globally_bound_route_ids:
                raise RuntimeError(f"Route {route_id!r} is bound to more than one route policy.")
            globally_bound_route_ids.add(route_id)
            route_ids.append(route_id)

            if "{workspace_id}" not in route_path:
                raise RuntimeError(
                    f"Workspace route policy {policy_id!r} is bound to an operation without {{workspace_id}} path scope."
                )

            domain_raw = row.get("required_domain")
            level_raw = row.get("minimum_level")
            if not domain_raw or not level_raw:
                raise RuntimeError(
                    f"Route policy {policy_id!r} is missing its required domain or minimum level."
                )
            elevated_raw = row.get("elevated_action")
            scope_raw = str(row.get("scope_kind") or "workspace")
            if scope_raw != "workspace":
                raise RuntimeError(
                    f"Route policy {policy_id!r} is bound to unsupported scope {scope_raw!r}; "
                    "only workspace-scoped operations are supported."
                )
            contracts.add((str(domain_raw), str(level_raw), str(elevated_raw) if elevated_raw else None, scope_raw))

        if len(contracts) != 1:
            raise RuntimeError(
                f"Route policy {policy_id!r} has inconsistent access contracts across its bound operations: "
                f"{sorted(contracts, key=repr)!r}."
            )

        domain_raw, level_raw, elevated_raw, scope_raw = next(iter(contracts))
        result[policy_id] = RoutePolicy(
            policy_id=policy_id,
            domain=require_domain(domain_raw),
            minimum_level=require_access_level(level_raw),
            elevated_action=require_elevated_action(elevated_raw) if elevated_raw else None,
            scope_kind=scope_raw,
            route_ids=tuple(route_ids),
        )
    return result


ROUTE_POLICY_REGISTRY: Final[Mapping[str, RoutePolicy]] = MappingProxyType(_build_registry())
ROUTE_INVENTORY: Final[tuple[dict, ...]] = _ROUTE_INVENTORY
LEGACY_DUPLICATE_ROUTE_EXEMPTIONS: Final[tuple[LegacyDuplicateRouteExemption, ...]] = _build_legacy_duplicate_exemptions()
ROUTE_INVENTORY_SUMMARY: Final[dict] = {
    "router_registration_count": int(_INVENTORY["router_registration_count"]),
    "route_registration_count": int(_INVENTORY["route_registration_count"]),
    "unique_method_path_count": int(_INVENTORY["unique_method_path_count"]),
}


def get_route_policy(policy_id: str) -> RoutePolicy:
    key = str(policy_id or "").strip()
    try:
        return ROUTE_POLICY_REGISTRY[key]
    except KeyError as exc:
        raise KeyError(f"TTL route policy is not registered: {key!r}") from exc


def list_route_policies() -> tuple[RoutePolicy, ...]:
    return tuple(ROUTE_POLICY_REGISTRY[key] for key in sorted(ROUTE_POLICY_REGISTRY))


__all__ = [
    "RoutePolicy",
    "LegacyDuplicateRouteExemption",
    "LEGACY_DUPLICATE_ROUTE_EXEMPTIONS",
    "ROUTE_POLICY_REGISTRY",
    "ROUTE_INVENTORY",
    "ROUTE_INVENTORY_SUMMARY",
    "get_route_policy",
    "list_route_policies",
]
