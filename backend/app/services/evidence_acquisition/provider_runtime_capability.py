"""Provider runtime capability and adapter-readiness contract.

This contract deliberately separates:
- provider identity and roadmap maturity;
- adapter implementation and declared capabilities;
- automated test evidence versus live-provider verification;
- process-local runtime registration; and
- workspace-persisted connection state.

No read path in this module initializes an adapter, probes a provider, opens a
socket, reads credentials, or mutates runtime/workspace state.
"""
from __future__ import annotations

import ast
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from .provider_identity import (
    TransportIdentity,
    load_provider_identity_catalogue,
    resolve_provider_identity,
)


CAPABILITY_STATES = frozenset({
    "implemented",
    "partial",
    "not_implemented",
    "not_applicable",
    "unknown",
})
ADAPTER_STATES = frozenset({
    "present",
    "present_unverified",
    "partial",
    "absent",
    "compatibility_only",
})
VERIFICATION_STATES = frozenset({
    "contract_tested",
    "offline_pipeline_tested",
    "partial",
    "not_verified",
})
VERIFIED_TEST_STATES = frozenset({
    "contract_tested",
    "offline_pipeline_tested",
})
READINESS_STATES = frozenset({
    "not_implemented",
    "implementation_incomplete",
    "capability_gap",
    "verification_pending",
    "adapter_contract_verified",
    "compatibility_only",
    "transport_only",
    "unknown",
})


def _contract_path() -> Path:
    return Path(__file__).with_name("provider_runtime_capability_catalogue.json")


def _backend_root() -> Path:
    # .../backend/app/services/evidence_acquisition -> .../backend
    return Path(__file__).resolve().parents[3]


@lru_cache(maxsize=2)
def load_provider_runtime_capability_catalogue(
    *,
    validate_evidence_paths: bool = False,
) -> dict[str, Any]:
    """Load and validate the capability contract.

    Adapter modules are always inspected because they are part of runtime
    behavior. Repository test paths are checked only by CI/test callers:
    deployed application packages need not ship the test suite itself.
    """
    path = _contract_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"TTL provider runtime capability contract is unavailable: {path}"
        ) from exc

    if (
        payload.get("schema_version") != 1
        or payload.get("contract_id") != "ttl.provider-runtime-capability"
        or payload.get("contract_version") != "1.0.0"
    ):
        raise RuntimeError("Unsupported TTL provider runtime capability contract.")

    identity_contract = load_provider_identity_catalogue()
    identity_by_id = {
        str(item["provider_id"]): str(item["engine_id"])
        for item in identity_contract["providers"]
    }
    entries = payload.get("providers")
    if not isinstance(entries, list):
        raise RuntimeError("Provider runtime capability contract has no providers.")

    seen: set[str] = set()
    root = _backend_root()
    for entry in entries:
        provider_id = str(entry.get("provider_id") or "").strip()
        engine_id = str(entry.get("engine_id") or "").strip()
        if not provider_id or provider_id in seen:
            raise RuntimeError(f"Duplicate or empty capability provider_id: {provider_id!r}")
        if identity_by_id.get(provider_id) != engine_id:
            raise RuntimeError(
                f"Capability identity mismatch for {provider_id!r}: {engine_id!r}"
            )
        seen.add(provider_id)

        adapter = entry.get("adapter") or {}
        adapter_status = adapter.get("status")
        if adapter_status not in ADAPTER_STATES:
            raise RuntimeError(
                f"Invalid adapter status for {provider_id!r}: {adapter_status!r}"
            )
        if adapter_status == "absent":
            if adapter.get("module") is not None or adapter.get("entrypoint") is not None:
                raise RuntimeError(
                    f"Absent adapter {provider_id!r} must not declare a module or entrypoint."
                )
        else:
            module = str(adapter.get("module") or "").strip()
            entrypoint = str(adapter.get("entrypoint") or "").strip()
            source = root / module
            if not module or not entrypoint or not source.is_file():
                raise RuntimeError(
                    f"Adapter source is missing for capability provider {provider_id!r}: {module!r}"
                )
            try:
                parsed = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
            except (OSError, SyntaxError) as exc:
                raise RuntimeError(
                    f"Adapter source cannot be inspected for {provider_id!r}: {source}"
                ) from exc
            declared_classes = {
                node.name for node in ast.walk(parsed) if isinstance(node, ast.ClassDef)
            }
            if entrypoint not in declared_classes:
                raise RuntimeError(
                    f"Adapter entrypoint {entrypoint!r} is not declared in {module!r}."
                )

        capabilities = entry.get("capabilities")
        if not isinstance(capabilities, dict):
            raise RuntimeError(f"Capabilities are missing for {provider_id!r}.")
        if any(value not in CAPABILITY_STATES for value in capabilities.values()):
            raise RuntimeError(f"Unknown capability state in provider {provider_id!r}.")

        engine_contract = (payload.get("engines") or {}).get(engine_id) or {}
        required_capabilities = engine_contract.get("required_capabilities") or []
        capability_owners = engine_contract.get("capability_owners") or {}
        if set(capability_owners) != set(required_capabilities):
            raise RuntimeError(
                f"Capability ownership does not match required capabilities for engine {engine_id!r}."
            )
        if any(owner not in payload.get("capability_owner_kinds", []) for owner in capability_owners.values()):
            raise RuntimeError(f"Unknown capability owner kind for engine {engine_id!r}.")
        implementations = entry.get("capability_implementation")
        if not isinstance(implementations, dict):
            raise RuntimeError(f"Capability implementation ownership is missing for {provider_id!r}.")
        for capability in required_capabilities:
            implementation = implementations.get(capability)
            if not isinstance(implementation, dict):
                raise RuntimeError(
                    f"Capability implementation is missing for {provider_id!r}: {capability}"
                )
            if implementation.get("state") != capabilities.get(capability):
                raise RuntimeError(
                    f"Capability state mismatch for {provider_id!r}: {capability}"
                )
            if implementation.get("owner") != capability_owners.get(capability):
                raise RuntimeError(
                    f"Capability owner mismatch for {provider_id!r}: {capability}"
                )
            implementation_evidence = implementation.get("verification_evidence") or []
            if not isinstance(implementation_evidence, list):
                raise RuntimeError(
                    f"Capability verification evidence must be a list: {provider_id!r}/{capability}"
                )
            if validate_evidence_paths:
                for evidence_path in implementation_evidence:
                    if not (root / str(evidence_path)).is_file():
                        raise RuntimeError(
                            f"Capability evidence is missing for {provider_id!r}/{capability}: {evidence_path}"
                        )
            if capabilities.get(capability) == "implemented" and not implementation_evidence:
                raise RuntimeError(
                    f"Implemented capability requires evidence: {provider_id!r}/{capability}"
                )

        verification = entry.get("verification") or {}
        verification_status = verification.get("status")
        if verification_status not in VERIFICATION_STATES:
            raise RuntimeError(
                f"Invalid verification state for {provider_id!r}: {verification_status!r}"
            )
        evidence = verification.get("evidence") or []
        if not isinstance(evidence, list):
            raise RuntimeError(f"Verification evidence must be a list for {provider_id!r}.")
        if validate_evidence_paths:
            for evidence_path in evidence:
                test_path = root / str(evidence_path)
                if not test_path.is_file():
                    raise RuntimeError(
                        f"Verification evidence is missing for {provider_id!r}: {evidence_path}"
                    )
        if verification_status in VERIFIED_TEST_STATES and not evidence:
            raise RuntimeError(
                f"Verified test state requires evidence for {provider_id!r}."
            )
        if verification.get("live_provider_connection") != "not_verified":
            raise RuntimeError(
                f"Capability contract cannot claim live provider verification for {provider_id!r}."
            )

    if seen != set(identity_by_id):
        missing = sorted(set(identity_by_id) - seen)
        extra = sorted(seen - set(identity_by_id))
        raise RuntimeError(
            f"Provider capability contract does not match identity catalogue; missing={missing}, extra={extra}"
        )

    required_by_engine = payload.get("engines") or {}
    for engine_id in payload.get("canonical_engine_ids", identity_contract["canonical_engine_ids"]):
        required = required_by_engine.get(engine_id, {}).get("required_capabilities")
        if not isinstance(required, list) or not required:
            raise RuntimeError(f"Required capabilities are missing for engine {engine_id!r}.")
        for entry in entries:
            if entry["engine_id"] == engine_id:
                missing = set(required) - set(entry["capabilities"])
                if missing:
                    raise RuntimeError(
                        f"{entry['provider_id']!r} omits required capability keys: {sorted(missing)}"
                    )

    transports = payload.get("transports") or []
    identity_transport_ids = {
        str(item["transport_id"]) for item in identity_contract.get("transports", [])
    }
    seen_transports: set[str] = set()
    for item in transports:
        transport_id = str(item.get("transport_id") or "").strip()
        if not transport_id or transport_id in seen_transports:
            raise RuntimeError(f"Duplicate or empty transport capability ID: {transport_id!r}")
        if transport_id not in identity_transport_ids:
            raise RuntimeError(f"Unknown transport capability ID: {transport_id!r}")
        if item.get("provider_connection_eligible") is not False:
            raise RuntimeError(f"Transport {transport_id!r} cannot be provider-connection eligible.")
        adapter = item.get("adapter") or {}
        if adapter.get("status") == "absent":
            if adapter.get("module") is not None or adapter.get("entrypoint") is not None:
                raise RuntimeError(
                    f"Absent transport adapter {transport_id!r} must not declare a source."
                )
        else:
            module = str(adapter.get("module") or "").strip()
            entrypoint = str(adapter.get("entrypoint") or "").strip()
            source = root / module
            if not module or not entrypoint or not source.is_file():
                raise RuntimeError(
                    f"Transport adapter source is missing for {transport_id!r}: {module!r}"
                )
            try:
                parsed = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
            except (OSError, SyntaxError) as exc:
                raise RuntimeError(
                    f"Transport adapter source cannot be inspected for {transport_id!r}."
                ) from exc
            declared_classes = {
                node.name for node in ast.walk(parsed) if isinstance(node, ast.ClassDef)
            }
            if entrypoint not in declared_classes:
                raise RuntimeError(
                    f"Transport adapter entrypoint {entrypoint!r} is not declared in {module!r}."
                )
        verification = item.get("verification") or {}
        if verification.get("status") not in VERIFICATION_STATES:
            raise RuntimeError(f"Invalid transport verification state for {transport_id!r}.")
        if validate_evidence_paths:
            for evidence_path in verification.get("evidence") or []:
                if not (root / str(evidence_path)).is_file():
                    raise RuntimeError(
                        f"Transport verification evidence is missing: {evidence_path}"
                    )
        seen_transports.add(transport_id)
    if seen_transports != identity_transport_ids:
        raise RuntimeError(
            f"Transport capability contract does not match identity catalogue: missing={sorted(identity_transport_ids - seen_transports)}"
        )

    return payload


def get_provider_runtime_capability(
    provider: Any,
    *,
    engine_hint: Any = None,
) -> dict[str, Any] | None:
    """Resolve a provider alias and return its declared capability record.

    Transport identities intentionally do not resolve to provider records.
    """
    identity = resolve_provider_identity(provider, engine_hint=engine_hint)
    if identity is None or isinstance(identity, TransportIdentity):
        return None
    entries = load_provider_runtime_capability_catalogue()["providers"]
    return next(
        (
            dict(item)
            for item in entries
            if item["provider_id"] == identity.provider_id
            and item["engine_id"] == identity.engine_id
        ),
        None,
    )


def evaluate_provider_runtime_readiness(
    provider: Any,
    *,
    engine_hint: Any = None,
    runtime_registered: bool = False,
    connection_state: str = "unknown",
    engine_registry_registered: bool = False,
    certified: bool = False,
) -> dict[str, Any]:
    """Return a read-only readiness assessment for a provider identity.

    `adapter_contract_verified` means the declared required capability set is
    implemented and has repository test evidence. It does not mean a live
    broker/bank connection was exercised, a workspace connection is configured,
    or the provider is connected.
    """
    identity = resolve_provider_identity(provider, engine_hint=engine_hint)
    if identity is None:
        return {
            "identity_kind": "unknown",
            "readiness_state": "unknown",
            "runtime_registered": bool(runtime_registered),
            "runtime_state": "registered" if runtime_registered else "not_registered",
            "engine_registry_registered": bool(engine_registry_registered),
            "certified": bool(certified),
            "connection_state": connection_state,
            "connection_test_eligible": False,
            "new_connection_eligible": False,
            "can_acquire_evidence": False,
            "live_provider_connection": "not_verified",
        }

    if isinstance(identity, TransportIdentity):
        return {
            "identity_kind": "transport",
            "transport_id": identity.transport_id,
            "engine_id": identity.engine_id,
            "readiness_state": "transport_only",
            "runtime_registered": bool(runtime_registered),
            "runtime_state": "registered" if runtime_registered else "not_registered",
            "engine_registry_registered": bool(engine_registry_registered),
            "certified": bool(certified),
            "connection_state": connection_state,
            "connection_test_eligible": False,
            "new_connection_eligible": False,
            "can_acquire_evidence": False,
            "live_provider_connection": "not_verified",
        }

    record = get_provider_runtime_capability(
        identity.provider_id,
        engine_hint=identity.engine_id,
    )
    if record is None:
        state = "unknown"
        missing: list[str] = []
        unknown: list[str] = []
        adapter: Mapping[str, Any] = {}
        verification: Mapping[str, Any] = {}
        capabilities: Mapping[str, str] = {}
        required: list[str] = []
    else:
        adapter = record["adapter"]
        verification = record["verification"]
        capabilities = record["capabilities"]
        required = load_provider_runtime_capability_catalogue()["engines"][
            identity.engine_id
        ]["required_capabilities"]
        missing = [
            capability
            for capability in required
            if capabilities.get(capability) in {"partial", "not_implemented", "not_applicable"}
        ]
        unknown = [
            capability
            for capability in required
            if capabilities.get(capability, "unknown") == "unknown"
        ]
        if adapter["status"] == "absent":
            state = "not_implemented"
        elif adapter["status"] == "compatibility_only":
            state = "compatibility_only"
        elif adapter["status"] == "partial":
            state = "implementation_incomplete"
        elif missing:
            state = "capability_gap"
        elif unknown or verification["status"] not in VERIFIED_TEST_STATES:
            state = "verification_pending"
        elif adapter["status"] != "present":
            state = "verification_pending"
        else:
            state = "adapter_contract_verified"

    registered = bool(runtime_registered)
    adapter_verified = state == "adapter_contract_verified"
    # Roadmap/legacy identity maturity is not runtime readiness. Only identities
    # whose contract stage permits connection work can pass the enrollment gate.
    connection_maturity_eligible = (
        identity.maturity in {
            "validated_existing",
            "in_progress",
            "existing_implementation",
            "legacy_compatibility",
        }
        and identity.provider_id not in {
            "ibkr_desktop_legacy",
            "trading_technologies_desktop_legacy",
            "bank",
        }
    )
    eligible = adapter_verified and connection_maturity_eligible
    return {
        "provider_id": identity.provider_id,
        "engine_id": identity.engine_id,
        "identity_kind": "provider",
        "identity_maturity": identity.maturity,
        "adapter_status": adapter.get("status") if record else "unknown",
        "adapter_module": adapter.get("module") if record else None,
        "adapter_entrypoint": adapter.get("entrypoint") if record else None,
        "capabilities": dict(capabilities),
        "required_capabilities": list(required),
        "missing_required_capabilities": missing,
        "unknown_required_capabilities": unknown if record else list(required),
        "verification_status": verification.get("status") if record else "not_verified",
        "verification_evidence": list(verification.get("evidence") or []) if record else [],
        "verification_scope": verification.get("scope") if record else None,
        "live_provider_connection": "not_verified",
        "readiness_state": state,
        "runtime_registered": registered,
        "runtime_state": "registered" if registered else "not_registered",
        "engine_registry_registered": bool(engine_registry_registered),
        "certified": bool(certified),
        "connection_state": connection_state,
        "adapter_contract_verified": adapter_verified,
        "identity_maturity_eligible": connection_maturity_eligible,
        "connection_test_eligible": eligible,
        "new_connection_eligible": eligible,
        "can_acquire_evidence": (
            eligible
            and registered
            and bool(engine_registry_registered)
            and bool(certified)
            and connection_state == "connected"
        ),
    }


__all__ = [
    "ADAPTER_STATES",
    "CAPABILITY_STATES",
    "READINESS_STATES",
    "VERIFICATION_STATES",
    "evaluate_provider_runtime_readiness",
    "get_provider_runtime_capability",
    "load_provider_runtime_capability_catalogue",
]
