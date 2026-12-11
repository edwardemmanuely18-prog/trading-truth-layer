from __future__ import annotations

import argparse
import ast
import json
import re
from pathlib import Path
from typing import Any

PACKAGE = "candidate_contract_audit_05g3e"
REGISTRY_REL = Path("app/services/notifications_v2/candidate_registry_05g3d/registry_candidate_v0_2.json")
DIRECT_ADAPTERS = {
    "Provider Connections": ("app/services/provider_connections/notifications.py", "provider_connections", {"provider_connection"}),
    "Provider Reporting": ("app/services/provider_reporting_engine/notifications.py", "provider_reporting", {"provider_reporting_connection"}),
    "Provider Source Context": ("app/services/provider_source_context/notifications.py", "provider_source_context", {"provider_source_context"}),
    "Claim Operations": ("app/services/claim_operations_v2/notifications.py", "claim_operations", {"ucs_claim", "ucs_claim_governance"}),
    "Temporal Trust": ("app/services/temporal_trust_v2/notifications.py", "temporal_trust", {"temporal_change_event"}),
}
EVENT_PATTERNS = {
    "Provider Connections": re.compile(r"^PROVIDER_CONNECTION_SYNC_(?:COMPLETED|COMPLETED_WITH_WARNINGS|FAILED)$"),
    "Provider Reporting": re.compile(r"^PROVIDER_REPORT_SYNC_(?:COMPLETED|COMPLETED_WITH_WARNINGS|FAILED)$"),
    "Provider Source Context": re.compile(r"^PROVIDER_SOURCE_CONTEXT_(?:CREATED|DISCOVERY_UPDATED|STATE_CHANGED)$"),
    "Claim Operations": re.compile(r"^CLAIM_(?:VERIFIED|PUBLISHED|LOCKED|REVIEW_RECORDED|DISPUTE_RECORDED|CHALLENGE_RECORDED|APPROVAL_RECORDED|GOVERNANCE_STATUS_CHANGED)$"),
    "Temporal Trust": re.compile(r"^TEMPORAL_REVALIDATION_REQUIRED$"),
}


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Required candidate registry is missing: {path}")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Candidate registry root must be an object")
    return data


def _parse(path: Path) -> ast.Module:
    if not path.is_file():
        raise FileNotFoundError(f"Required source adapter is missing: {path}")
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))


def _literal_assignments(tree: ast.Module) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for node in ast.walk(tree):
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
            value = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
            value = node.value
        if value is None:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                try:
                    values[target.id] = ast.literal_eval(value)
                except Exception:
                    continue
    return values


def _string_constants(tree: ast.Module) -> set[str]:
    return {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)}


def _direct_source_inventory(backend_root: Path) -> dict[str, dict[str, Any]]:
    output: dict[str, dict[str, Any]] = {}
    for family, (relative, domain, entities) in DIRECT_ADAPTERS.items():
        tree = _parse(backend_root/relative)
        values = _literal_assignments(tree)
        if values.get("SOURCE_DOMAIN") != domain:
            raise ValueError(f"{family}: SOURCE_DOMAIN differs from the approved source contract")
        if family != "Claim Operations" and values.get("SOURCE_ENTITY_TYPE") not in entities:
            raise ValueError(f"{family}: SOURCE_ENTITY_TYPE differs from the approved source contract")
        if family == "Claim Operations":
            actual_entities = {values.get("LIFECYCLE_ENTITY_TYPE"), values.get("GOVERNANCE_ENTITY_TYPE")}
            if actual_entities != entities:
                raise ValueError("Claim Operations lifecycle/governance entity declarations changed")
        events = {value for value in _string_constants(tree) if EVENT_PATTERNS[family].fullmatch(value)}
        if not events:
            raise ValueError(f"{family}: no recognized direct event codes were found")
        output[family] = {"source_domain": domain, "entity_types": sorted(entities), "event_types": sorted(events), "path": relative}
    return output


def _extract_outbox_contracts(path: Path) -> dict[tuple[str, str], tuple[str, tuple[str, ...]]]:
    tree = _parse(path)
    for node in ast.walk(tree):
        if not isinstance(node, ast.AnnAssign) or not isinstance(node.target, ast.Name) or node.target.id != "_EVENT_CONTRACTS" or not isinstance(node.value, ast.Dict):
            continue
        contracts: dict[tuple[str, str], tuple[str, tuple[str, ...]]] = {}
        for key_node, value_node in zip(node.value.keys, node.value.values):
            key = ast.literal_eval(key_node)
            if not isinstance(key, tuple) or len(key) != 2:
                raise ValueError("Unexpected source outbox contract key")
            if not isinstance(value_node, ast.Tuple) or len(value_node.elts) != 2:
                raise ValueError(f"Malformed source outbox contract: {key}")
            entity = ast.literal_eval(value_node.elts[0])
            policies_call = value_node.elts[1]
            if not isinstance(policies_call, ast.Call) or not isinstance(policies_call.func, ast.Name) or policies_call.func.id != "frozenset":
                raise ValueError(f"Malformed source outbox recipient policy: {key}")
            policies = tuple(sorted(ast.literal_eval(policies_call.args[0])))
            contracts[(str(key[0]), str(key[1]))] = (str(entity), policies)
        return contracts
    raise ValueError("Could not locate source-projector _EVENT_CONTRACTS map")


def _overlay_map(registry: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = registry.get("catalogue_disposition_overlay")
    if not isinstance(rows, list):
        raise ValueError("Candidate registry has no catalogue disposition overlay")
    return {str(row.get("catalogue_id")): row for row in rows}


def _normalized_domain(value: Any) -> str | None:
    if value is None:
        return None
    return str(value).split(" (", 1)[0].strip()


def validate_source_contracts(backend_root: Path) -> list[str]:
    """Offline, report-only source-to-registry verification. Never imports runtime services."""
    errors: list[str] = []
    registry = _read_json(backend_root/REGISTRY_REL)
    if registry.get("is_frozen") is not False or registry.get("effective_for_runtime") is not False:
        errors.append("candidate registry must remain non-frozen and non-runtime-effective")
    if registry.get("runtime_enforcement_mode") != "report_only":
        errors.append("candidate registry must remain report_only")
    if registry.get("registry_version") != "0.2.0-candidate":
        errors.append("source audit must target the installed 0.2.0 candidate registry")
    if len(registry.get("approved_event_decisions") or []) != 43:
        errors.append("candidate must preserve all 43 founder-approved event decisions")
    if len(registry.get("approved_domain_platform_decisions") or []) != 14:
        errors.append("candidate must preserve all 14 founder-approved domain/platform decisions")
    correction_ids = {x.get("catalogue_id") for x in (registry.get("normalization_corrections") or [])}
    if correction_ids != {"AD-001", "AD-002"}:
        errors.append("v0.2 must contain only the two approved IEAN source-domain metadata corrections")
    for cid in ("AD-001", "AD-002"):
        corrected = next((x for x in registry.get("normalization_corrections", []) if x.get("catalogue_id") == cid), {})
        overlay = _overlay_map(registry).get(cid, {})
        compatibility = overlay.get("compatibility_overlay") or {}
        logical_domain = compatibility.get("logical_source_domain_02a")
        technical_domain = _normalized_domain(compatibility.get("technical_source_domain_current"))
        if logical_domain != "administration" or technical_domain != "administration":
            errors.append(f"{cid}: logical and technical source domains must both resolve to administration")
        if compatibility.get("source_domain_alias_state") != "NOT_REQUIRED_EXACT_MATCH":
            errors.append(f"{cid}: exact source-domain mapping correction is not present")
        if corrected.get("runtime_effect") != "NONE":
            errors.append(f"{cid}: metadata correction must have no runtime effect")

    try:
        direct = _direct_source_inventory(backend_root)
    except Exception as exc:
        errors.append(f"direct source adapter inventory could not be verified: {type(exc).__name__}: {exc}")
        direct = {}

    delivery = registry.get("delivery_path_inventory") or {}
    direct_rows = (delivery.get("direct_receipt_enqueue") or {}).get("events") or []
    for family, observed in direct.items():
        expected = {str(row.get("source_event_type")) for row in direct_rows if row.get("producer_family") == family}
        actual = set(observed["event_types"])
        if expected != actual:
            errors.append(f"{family}: candidate direct event codes differ from adapter constants; missing={sorted(expected-actual)}; extra={sorted(actual-expected)}")

    outbox_path = backend_root/"app/services/notifications_v2/source_projector/eligibility.py"
    try:
        actual_outbox = _extract_outbox_contracts(outbox_path)
        candidate_outbox = (delivery.get("source_outbox_projector") or {}).get("events") or []
        expected_outbox = {
            (str(row.get("source_domain")), str(row.get("source_event_type"))): (
                str(row.get("source_entity_type")), tuple(sorted(str(x) for x in row.get("recipient_policy_keys", [])))
            ) for row in candidate_outbox
        }
        if expected_outbox != actual_outbox:
            errors.append("candidate source-outbox domain/event/entity/recipient contracts differ from eligibility.py")
    except Exception as exc:
        errors.append(f"source outbox contract could not be verified: {type(exc).__name__}: {exc}")
        actual_outbox = {}

    # Every active-looking technical mapping remains explicitly non-runtime; source declarations must match it.
    overlays = _overlay_map(registry)
    direct_event_meta: dict[str, tuple[str, set[str]]] = {}
    for family, source in direct.items():
        for event in source["event_types"]:
            direct_event_meta[event] = (source["source_domain"], set(source["entity_types"]))
    outbox_event_meta = {event: (domain, entity) for (domain, event), (entity, _policies) in actual_outbox.items()}

    for catalogue_id, row in overlays.items():
        evidence = row.get("current_implementation_evidence") or {}
        compatibility = row.get("compatibility_overlay") or {}
        event_type = evidence.get("current_event_type")
        technical_entity = evidence.get("technical_entity_type")
        technical_domain = _normalized_domain(evidence.get("technical_source_domain"))
        if event_type:
            actual = direct_event_meta.get(str(event_type)) or outbox_event_meta.get(str(event_type))
            if actual is not None:
                actual_domain, actual_entity = actual
                if technical_domain != actual_domain:
                    errors.append(f"{catalogue_id}: normalized technical source domain does not match current publisher/projector source")
                if technical_entity not in actual_entity:
                    errors.append(f"{catalogue_id}: technical entity type does not match current publisher/projector source")
        if compatibility.get("runtime_alias_active") is not False:
            errors.append(f"{catalogue_id}: runtime alias must remain inactive")
        logical_entity = compatibility.get("logical_entity_type_02a")
        if technical_entity is None:
            if compatibility.get("entity_alias_state") != "NO_CURRENT_TECHNICAL_ENTITY_IMPLEMENTATION":
                errors.append(f"{catalogue_id}: missing technical entity must remain explicitly unimplemented")
        elif logical_entity == technical_entity:
            if compatibility.get("entity_alias_state") != "NOT_REQUIRED_EXACT_MATCH":
                errors.append(f"{catalogue_id}: exact entity mapping has an inconsistent alias state")
        else:
            if compatibility.get("entity_alias_state") != "PRESERVE_TECHNICAL_ENTITY_ALIAS_PENDING_ONE_TO_ONE_VALIDATION":
                errors.append(f"{catalogue_id}: differing logical/technical entity must retain pending one-to-one alias state")

    # Approved conditional aliases remain descriptive only; semantic PSC mismatches stay held.
    for cid in ("CL-004", "CL-005", "CL-006", "TT-001"):
        row = overlays.get(cid) or {}
        compatibility = row.get("compatibility_overlay") or {}
        if compatibility.get("event_alias_state") != "CONDITIONAL_ALIAS_PENDING_COMPATIBILITY_TESTS":
            errors.append(f"{cid}: approved conditional event alias state is missing")
        if compatibility.get("logical_event_alias") != compatibility.get("catalogue_event_type_02a"):
            errors.append(f"{cid}: conditional event alias must retain the exact 02A name")
        if compatibility.get("runtime_alias_active") is not False or row.get("runtime_eligible") is not False:
            errors.append(f"{cid}: conditional alias must remain inactive")
    for cid in ("PSC-001", "PSC-002", "PSC-003"):
        row = overlays.get(cid) or {}
        compatibility = row.get("compatibility_overlay") or {}
        if compatibility.get("event_alias_state") != "NOT_APPROVED_SEMANTIC_MISMATCH":
            errors.append(f"{cid}: PSC semantic mismatch must remain explicitly unapproved")
        if row.get("runtime_eligible") is not False:
            errors.append(f"{cid}: PSC semantic mismatch must remain ineligible")

    # PC/PR fallback behaviour is an explicit limitation, not an exactly-once guarantee.
    policy = registry.get("policy_controls") or {}
    idem = policy.get("idempotency") or {}
    if idem.get("provider_connections_cross_request_retry_guarantee") is not False:
        errors.append("Provider Connections cross-request retry guarantee must remain false")
    if idem.get("provider_reporting_cross_request_retry_guarantee") is not False:
        errors.append("Provider Reporting cross-request retry guarantee must remain false")
    try:
        pc_text = (backend_root/"app/services/provider_connections/notifications.py").read_text(encoding="utf-8-sig")
        pr_text = (backend_root/"app/services/provider_reporting_engine/notifications.py").read_text(encoding="utf-8-sig")
        if "uuid4()" not in pc_text or "uuid4()" not in pr_text:
            errors.append("PC/PR identifier fallback implementation changed; re-review idempotency before updating the candidate")
    except Exception as exc:
        errors.append(f"PC/PR idempotency source could not be inspected: {type(exc).__name__}: {exc}")

    # PSC CRITICAL mapping is observed but not approved; never silently promote the generic state event.
    psc_text = (backend_root/"app/services/provider_source_context/notifications.py").read_text(encoding="utf-8-sig")
    severity = policy.get("severity") or {}
    if '"REVOKED": "CRITICAL"' in psc_text and severity.get("psc_critical_mapping_approved") is not False:
        errors.append("Observed PSC REVOKED=CRITICAL requires explicit source-owned approval; candidate must keep it unapproved")
    if severity.get("critical_requires_source_owned_immediate_response_rationale") is not True:
        errors.append("CRITICAL severity must require source-owned immediate-response rationale")

    # IEAN reviewer/designated-owner paths must remain fail-closed until a source-owned assignment exists.
    eligibility_text = outbox_path.read_text(encoding="utf-8-sig")
    if "_UNRESOLVED_SOURCE_ASSIGNMENT_KEYS = frozenset({\"assigned_reviewer\", \"designated_internal_owner\"})" not in eligibility_text:
        errors.append("IEAN unresolved reviewer/designated-owner source policy changed; re-review before changing recipient contract")
    if "if key in _UNRESOLVED_SOURCE_ASSIGNMENT_KEYS" not in eligibility_text or "return False" not in eligibility_text:
        errors.append("IEAN unresolved source assignment paths are no longer visibly fail-closed")

    # Workspace authorization remains source snapshot + current membership + Authorization V2.
    required_membership_markers = (
        "membership_status == \"active\"",
        "resolve_member_access",
        "_canonical_admin_access",
        "snapshot.membership_version",
    )
    for marker in required_membership_markers:
        if marker not in eligibility_text:
            errors.append(f"Workspace membership authorization guard missing or changed: {marker}")

    # Temporal Trust must remain the sole materiality publisher; it must not emit TI/IEC/IIS events.
    temporal_text = (backend_root/"app/services/temporal_trust_v2/notifications.py").read_text(encoding="utf-8-sig")
    for marker in ("TEMPORAL_REVALIDATION_REQUIRED", "TI_PILLAR_", "TI_STATE_", "IEC", "IIS"):
        if marker not in temporal_text:
            errors.append(f"Temporal Trust separation marker missing: {marker}")
    if "CLAIM_REVALIDATION_COMPLETED" in temporal_text:
        errors.append("A Temporal completion event appeared without an approved persisted completion contract")

    # No observed source-only codes may become active in the candidate.
    extras = registry.get("observed_noncanonical") or []
    if {x.get("event_type") for x in extras} != {
        "CLAIM_APPROVAL_RECORDED", "PROVIDER_SOURCE_CONTEXT_CREATED", "PROVIDER_SOURCE_CONTEXT_DISCOVERY_UPDATED"
    }:
        errors.append("The three observed noncanonical event codes must remain separately registered")
    if any(x.get("canonical_active_allowlist_member") is not False for x in extras):
        errors.append("Observed noncanonical events must remain outside canonical active allowlist")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline report-only Notifications source contract audit")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--backend-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    try:
        errors = validate_source_contracts(args.backend_root.resolve())
    except Exception as exc:
        print("TTL_NOTIFICATIONS_05G3E_AUDIT=ERROR")
        print(f"ERROR: {type(exc).__name__}: {exc}")
        return 2
    if errors:
        print("TTL_NOTIFICATIONS_05G3E_AUDIT=FAIL")
        for error in errors:
            print(f"ERROR: {error}")
        return 1
    print("TTL_NOTIFICATIONS_05G3E_AUDIT=PASS")
    print("MODE=OFFLINE_REPORT_ONLY")
    print("DATABASE_CONNECTIONS=0")
    print("SOURCE_EVENTS_PUBLISHED=0")
    print("WORKERS_STARTED=0")
    print("EMAIL_DISPATCHED=0")
    print("RUNTIME_ENFORCEMENT_CHANGED=0")
    print("REGISTRY_FREEZE_AUTHORIZED=0")
    print("SOURCE_EMITTERS_MODIFIED=0")
    print("CANDIDATE_VERSION=0.2.0-candidate")
    print("CHECKS=direct_event_codes,outbox_event_entity_policy_contracts,domain_entity_aliases,conditional_event_aliases,PSC_semantic_hold,PC_PR_retry_limits,IEAN_fail_closed,workspace_authorization,Temporal_Trust_separation,noncanonical_event_exclusions")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
