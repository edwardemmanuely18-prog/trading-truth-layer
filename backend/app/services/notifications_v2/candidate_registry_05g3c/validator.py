"""Offline, report-only validator for the TTL Notifications 05G.3C candidate registry.

This module is deliberately not imported by application startup or publisher code.
It performs filesystem and AST inspection only; it never connects to a database,
starts a worker, publishes events, or changes runtime enforcement.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REGISTRY_PATH = HERE / "registry_candidate_v0_1.json"
SCHEMA_PATH = HERE / "registry_candidate_v0_1.schema.json"

DIRECT_ADAPTERS = {
    "provider_connections": "app/services/provider_connections/notifications.py",
    "provider_reporting": "app/services/provider_reporting_engine/notifications.py",
    "provider_source_context": "app/services/provider_source_context/notifications.py",
    "claim_operations": "app/services/claim_operations_v2/notifications.py",
    "temporal_trust": "app/services/temporal_trust_v2/notifications.py",
}

_DIRECT_PREFIX = re.compile(
    r"^(?:PROVIDER_CONNECTION_|PROVIDER_REPORT_|PROVIDER_SOURCE_CONTEXT_|CLAIM_|TEMPORAL_REVALIDATION_)"
)
_DIRECT_NOISE = {
    "CLAIM_ID",
    "CLAIM_NOTIFICATION_",
    "CLAIM_NOTIFICATION_AUDIT_EVENT_REQUIRED",
    "CLAIM_NOTIFICATION_CONTROLLED_VALUE_INVALID",
    "CLAIM_NOTIFICATION_GOVERNANCE_ACTOR_MISMATCH",
    "CLAIM_NOTIFICATION_GOVERNANCE_AUDIT_ID_INVALID",
    "CLAIM_NOTIFICATION_GOVERNANCE_HASH_INVALID",
    "CLAIM_NOTIFICATION_GOVERNANCE_TYPE_UNSUPPORTED",
    "CLAIM_NOTIFICATION_GOVERNANCE_WORKSPACE_MISMATCH",
    "CLAIM_NOTIFICATION_LIFECYCLE_ACTION_UNSUPPORTED",
    "PROVIDER_SOURCE_CONTEXT_NOTIFICATION_ACTOR_MISMATCH",
    "PROVIDER_SOURCE_CONTEXT_NOTIFICATION_VERIFIED_SCOPE_REQUIRED",
}


def load_registry(path: Path = REGISTRY_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError("Candidate registry root must be an object")
    return value


def validate_schema_document(path: Path = SCHEMA_PATH) -> list[str]:
    """Validate the shipped JSON Schema document's required shape, dependency-free."""
    errors: list[str] = []
    with path.open("r", encoding="utf-8") as handle:
        schema = json.load(handle)
    if schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema":
        errors.append("schema must declare JSON Schema draft 2020-12")
    if schema.get("type") != "object" or not isinstance(schema.get("required"), list):
        errors.append("schema must define an object with a required-property list")
    props = schema.get("properties") or {}
    for key, value in {
        "registry_version": "0.1.0-candidate",
        "registry_state": "CANDIDATE_ONLY_PENDING_TECHNICAL_GATES",
        "is_frozen": False,
        "effective_for_runtime": False,
        "runtime_enforcement_mode": "report_only",
    }.items():
        if (props.get(key) or {}).get("const") != value:
            errors.append(f"schema property {key} must constrain the candidate value")
    return errors


def _duplicate_values(items: list[dict[str, Any]], key: str) -> list[str]:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for item in items:
        value = str(item.get(key, ""))
        if value in seen:
            duplicates.add(value)
        seen.add(value)
    return sorted(duplicates)


def validate_registry(registry: dict[str, Any]) -> list[str]:
    """Return structural/governance invariant violations; empty means candidate-valid."""
    errors: list[str] = validate_schema_document()
    required_flags = {
        "registry_version": "0.1.0-candidate",
        "registry_state": "CANDIDATE_ONLY_PENDING_TECHNICAL_GATES",
        "schema_version": "0.1.0",
        "runtime_enforcement_mode": "report_only",
        "is_frozen": False,
        "effective_for_runtime": False,
        "implementation_change_authorized": False,
        "email_delivery_activation_authorized": False,
        "realtime_02c_02d_activation_authorized": False,
        "legacy_v1_modification_authorized": False,
        "database_change_authorized": False,
        "projector_enabled": False,
    }
    for key, expected in required_flags.items():
        if registry.get(key) != expected:
            errors.append(f"{key} must equal {expected!r}")

    catalogue = registry.get("catalogue_source_snapshot")
    overlay = registry.get("catalogue_disposition_overlay")
    decisions = registry.get("approved_event_decisions")
    owners = registry.get("approved_domain_platform_decisions")
    extras = registry.get("observed_noncanonical")
    inventory = registry.get("delivery_path_inventory")
    gates = registry.get("freeze_gate_statuses")
    for name, value in (("catalogue_source_snapshot", catalogue), ("catalogue_disposition_overlay", overlay),
                        ("approved_event_decisions", decisions), ("approved_domain_platform_decisions", owners),
                        ("observed_noncanonical", extras), ("freeze_gate_statuses", gates)):
        if not isinstance(value, list):
            errors.append(f"{name} must be an array")

    if not isinstance(catalogue, list) or len(catalogue) != 40:
        errors.append("catalogue_source_snapshot must contain exactly 40 rows")
    if not isinstance(overlay, list) or len(overlay) != 40:
        errors.append("catalogue_disposition_overlay must contain exactly 40 rows")
    if isinstance(catalogue, list) and isinstance(overlay, list):
        source_ids = [str(x.get("catalogue_id", "")) for x in catalogue]
        overlay_ids = [str(x.get("catalogue_id", "")) for x in overlay]
        if len(set(source_ids)) != 40:
            errors.append("02A catalogue IDs must be unique")
        if set(source_ids) != set(overlay_ids):
            errors.append("disposition overlay IDs must exactly match original 02A IDs")
        if _duplicate_values(overlay, "catalogue_id"):
            errors.append("catalogue disposition IDs contain duplicates")
        for item in overlay:
            if item.get("runtime_eligible") is not False:
                errors.append(f"{item.get('catalogue_id')}: runtime_eligible must remain false")
            comp = item.get("compatibility_overlay") or {}
            if not comp.get("alias_contract_version"):
                errors.append(f"{item.get('catalogue_id')}: alias contract version is required")
            if comp.get("runtime_alias_active") is not False:
                errors.append(f"{item.get('catalogue_id')}: runtime alias must remain inactive")

    if not isinstance(decisions, list) or len(decisions) != 43:
        errors.append("approved_event_decisions must contain exactly 43 rows")
    elif _duplicate_values(decisions, "decision_id"):
        errors.append("approved event decision IDs contain duplicates")
    elif any(x.get("owner_decision") != "APPROVE_RECOMMENDATION" for x in decisions):
        errors.append("all 43 event decisions must retain APPROVE_RECOMMENDATION")
    elif any(x.get("implementation_change_authorized") != "NO" for x in decisions):
        errors.append("all 43 event decisions must keep implementation_change_authorized=NO")
    else:
        source_ids = {str(x.get("catalogue_id")) for x in catalogue or []}
        decision_ids = {str(x.get("decision_id")) for x in decisions}
        extra_ids = {"EXTRA:CLAIM_APPROVAL_RECORDED", "EXTRA:PROVIDER_SOURCE_CONTEXT_CREATED", "EXTRA:PROVIDER_SOURCE_CONTEXT_DISCOVERY_UPDATED"}
        if decision_ids != source_ids | extra_ids:
            errors.append("event decisions must be exactly 40 catalogue-linked rows plus the 3 approved EXTRA rows")

    if not isinstance(owners, list) or len(owners) != 14:
        errors.append("approved_domain_platform_decisions must contain exactly 14 rows")
    elif _duplicate_values(owners, "domain"):
        errors.append("domain/platform decision domains contain duplicates")
    else:
        if any(x.get("owner_decision") != "APPROVE_RECOMMENDATION" for x in owners):
            errors.append("all 14 domain/platform decisions must retain APPROVE_RECOMMENDATION")
        if any(x.get("implementation_change_authorized") != "NO" for x in owners):
            errors.append("all 14 domain/platform decisions must keep implementation_change_authorized=NO")
        approval = registry.get("approval_record") or {}
        for x in owners:
            if x.get("approval_date") != approval.get("approval_date"):
                errors.append(f"{x.get('domain')}: founder approval date mismatch")
            if not str(x.get("decision_reference", "")).startswith(str(approval.get("approval_record_id", ""))):
                errors.append(f"{x.get('domain')}: founder approval reference mismatch")

    if not isinstance(extras, list) or len(extras) != 3:
        errors.append("observed_noncanonical must contain exactly three entries")
    else:
        expected_extra_types = {"CLAIM_APPROVAL_RECORDED", "PROVIDER_SOURCE_CONTEXT_CREATED", "PROVIDER_SOURCE_CONTEXT_DISCOVERY_UPDATED"}
        actual_extra_types = {str(x.get("event_type")) for x in extras}
        if actual_extra_types != expected_extra_types:
            errors.append("observed_noncanonical must contain exactly the three founder-dispositioned implementation-only codes")
        if any(x.get("canonical_active_allowlist_member") is not False for x in extras):
            errors.append("implementation-only events must remain outside canonical active allowlist")
        if any(x.get("existing_emitter_must_remain_unchanged_in_05g3c") is not True for x in extras):
            errors.append("implementation-only existing emitters must remain unchanged in 05G.3C")

    if not isinstance(inventory, dict):
        errors.append("delivery_path_inventory must be an object")
    else:
        outbox = inventory.get("source_outbox_projector") or {}
        direct = inventory.get("direct_receipt_enqueue") or {}
        outbox_events = outbox.get("events") or []
        direct_events = direct.get("events") or []
        outbox_codes = [x.get("source_event_type") for x in outbox_events]
        direct_codes = [x.get("source_event_type") for x in direct_events]
        if outbox.get("count") != 8 or len(outbox_codes) != 8 or len(set(outbox_codes)) != 8:
            errors.append("source_outbox_projector inventory must contain exactly eight unique events")
        if direct.get("count") != 18 or len(direct_codes) != 18 or len(set(direct_codes)) != 18:
            errors.append("direct_receipt_enqueue inventory must contain exactly eighteen unique events")
        if set(outbox_codes) & set(direct_codes):
            errors.append("direct and outbox event inventories must be disjoint")
        if inventory.get("sets_are_disjoint") is not True:
            errors.append("delivery path disjointness must be explicitly recorded")
        if outbox.get("runtime_enabled") is not False:
            errors.append("source outbox projector inventory must remain runtime-disabled")
        if direct.get("enforcement_mode") != "report_only":
            errors.append("direct publisher inventory must remain report_only")

    if not isinstance(gates, list) or len(gates) != 13:
        errors.append("freeze_gate_statuses must contain exactly 13 gates")
    else:
        if _duplicate_values(gates, "gate_id"):
            errors.append("freeze gate IDs contain duplicates")
        gate_map = {x.get("gate_id"): x for x in gates}
        for gate_id in ("GATE-03", "GATE-04"):
            if not str(gate_map.get(gate_id, {}).get("status_after_05G_3C", "")).startswith("PASS_"):
                errors.append(f"{gate_id} must retain founder-approved pass status")
        if gate_map.get("GATE-13", {}).get("status_after_05G_3C") != "BLOCKED_FORMAL_FREEZE_PENDING_TECHNICAL_CLOSEOUT":
            errors.append("GATE-13 must remain blocked; this phase does not freeze the registry")

    controls = registry.get("policy_controls") or {}
    severity = controls.get("severity") or {}
    recipients = controls.get("recipients") or {}
    idem = controls.get("idempotency") or {}
    if severity.get("critical_requires_source_owned_immediate_response_rationale") is not True:
        errors.append("CRITICAL must require source-owned immediate-response rationale")
    if severity.get("infer_critical_from_generic_state_change") is not False:
        errors.append("CRITICAL must not be inferred from generic state changes")
    if severity.get("psc_critical_mapping_approved") is not False:
        errors.append("PSC CRITICAL mapping must remain unapproved")
    if recipients.get("browser_supplied_recipient_ids_or_emails_allowed") is not False:
        errors.append("browser-supplied recipient IDs/emails must remain prohibited")
    if recipients.get("external_iean_participant_recipients_allowed") is not False:
        errors.append("external IEAN participants must not be notification recipients")
    if "request owner only" not in str(recipients.get("iean", "")).lower():
        errors.append("IEAN recipient rule must remain request-owner-only")
    if "fail-closed" not in str(recipients.get("iean", "")).lower():
        errors.append("IEAN unresolved reviewer/designated-owner paths must remain fail-closed")
    if idem.get("provider_connections_cross_request_retry_guarantee") is not False:
        errors.append("Provider Connections cross-request retry guarantee must remain false")
    if idem.get("provider_reporting_cross_request_retry_guarantee") is not False:
        errors.append("Provider Reporting cross-request retry guarantee must remain false")
    if idem.get("global_exactly_once_claim_authorized") is not False:
        errors.append("global exactly-once semantics must not be claimed")

    approval = registry.get("approval_record") or {}
    if approval.get("registry_freeze_authorized") is not False or approval.get("runtime_activation_authorized") is not False:
        errors.append("founder approval must not be represented as registry freeze/runtime activation")
    return errors


def extract_projector_event_contracts(source_path: Path) -> set[tuple[str, str]]:
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "_EVENT_CONTRACTS" and isinstance(node.value, ast.Dict):
            result: set[tuple[str, str]] = set()
            for key_node in node.value.keys:
                key = ast.literal_eval(key_node)
                result.add((str(key[0]), str(key[1])))
            return result
    raise ValueError("Could not locate source projector _EVENT_CONTRACTS map")


def extract_direct_event_codes(backend_root: Path) -> set[str]:
    found: set[str] = set()
    for rel in DIRECT_ADAPTERS.values():
        path = backend_root / rel
        if not path.is_file():
            raise FileNotFoundError(f"Missing direct publisher adapter: {rel}")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                value = node.value
                if _DIRECT_PREFIX.match(value) and value not in _DIRECT_NOISE:
                    found.add(value)
    return found


def validate_repository_inventory(backend_root: Path, registry: dict[str, Any]) -> list[str]:
    """Report-only source inventory: return mismatches without changing publishers."""
    errors: list[str] = []
    inventory = registry["delivery_path_inventory"]
    expected_outbox = {(x["source_domain"], x["source_event_type"]) for x in inventory["source_outbox_projector"]["events"]}
    observed_outbox = extract_projector_event_contracts(
        backend_root / "app/services/notifications_v2/source_projector/eligibility.py"
    )
    if expected_outbox != observed_outbox:
        errors.append("source-outbox inventory differs from the current projector allowlist")

    expected_direct = {x["source_event_type"] for x in inventory["direct_receipt_enqueue"]["events"]}
    observed_direct = extract_direct_event_codes(backend_root)
    if expected_direct != observed_direct:
        missing = sorted(expected_direct - observed_direct)
        new = sorted(observed_direct - expected_direct)
        errors.append(f"direct publisher report-only inventory mismatch; missing={missing}; unregistered_or_unexpected={new}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline report-only TTL Notifications candidate registry validator")
    parser.add_argument("--check", action="store_true", help="validate candidate registry and local source inventory")
    parser.add_argument("--backend-root", type=Path, default=Path.cwd(), help="backend repository root; run from backend/")
    args = parser.parse_args(argv)
    try:
        registry = load_registry()
        errors = validate_registry(registry)
        if args.check:
            errors.extend(validate_repository_inventory(args.backend_root.resolve(), registry))
        if errors:
            print("TTL_NOTIFICATIONS_05G3C_VALIDATION=FAIL")
            for error in errors:
                print(f"ERROR: {error}")
            return 1
        print("TTL_NOTIFICATIONS_05G3C_VALIDATION=PASS")
        print("MODE=OFFLINE_REPORT_ONLY")
        print("DATABASE_CONNECTIONS=0")
        print("SOURCE_EVENTS_PUBLISHED=0")
        print("WORKERS_STARTED=0")
        print("EMAIL_DISPATCHED=0")
        print("RUNTIME_ENFORCEMENT_CHANGED=0")
        print("CATALOGUE_ROWS=40 EVENT_DECISIONS=43 OWNER_DECISIONS=14 OUTBOX_EVENTS=8 DIRECT_EVENTS=18")
        return 0
    except Exception as exc:
        print("TTL_NOTIFICATIONS_05G3C_VALIDATION=ERROR")
        print(f"ERROR: {type(exc).__name__}: {exc}")
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
