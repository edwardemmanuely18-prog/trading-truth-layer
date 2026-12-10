from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path
from typing import Any

V01_REL = Path("app/services/notifications_v2/candidate_registry_05g3c/registry_candidate_v0_1.json")
V02_REL = Path("app/services/notifications_v2/candidate_registry_05g3d/registry_candidate_v0_2.json")
SCHEMA_REL = Path("app/services/notifications_v2/candidate_registry_05g3d/registry_candidate_v0_2.schema.json")
DIRECT_ADAPTERS = {
    "Provider Connections": ("app/services/provider_connections/notifications.py", "provider_connections", "provider_connection", re.compile(r"^PROVIDER_CONNECTION_SYNC_(?:COMPLETED|COMPLETED_WITH_WARNINGS|FAILED)$")),
    "Provider Reporting": ("app/services/provider_reporting_engine/notifications.py", "provider_reporting", "provider_reporting_connection", re.compile(r"^PROVIDER_REPORT_SYNC_(?:COMPLETED|COMPLETED_WITH_WARNINGS|FAILED)$")),
    "Provider Source Context": ("app/services/provider_source_context/notifications.py", "provider_source_context", "provider_source_context", re.compile(r"^PROVIDER_SOURCE_CONTEXT_(?:CREATED|DISCOVERY_UPDATED|STATE_CHANGED)$")),
    "Claim Operations": ("app/services/claim_operations_v2/notifications.py", "claim_operations", None, re.compile(r"^CLAIM_(?:VERIFIED|PUBLISHED|LOCKED|REVIEW_RECORDED|DISPUTE_RECORDED|CHALLENGE_RECORDED|APPROVAL_RECORDED|GOVERNANCE_STATUS_CHANGED)$")),
    "Temporal Trust": ("app/services/temporal_trust_v2/notifications.py", "temporal_trust", "temporal_change_event", re.compile(r"^TEMPORAL_REVALIDATION_REQUIRED$")),
}


def _load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Required file missing: {path}")
    obj = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(obj, dict):
        raise ValueError(f"Expected JSON object: {path.name}")
    return obj


def _tree(path: Path) -> ast.Module:
    if not path.is_file():
        raise FileNotFoundError(f"Required source file missing: {path}")
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))


def _assignments(tree: ast.Module) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        else:
            continue
        if value is None:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                try:
                    result[target.id] = ast.literal_eval(value)
                except Exception:
                    pass
    return result


def _strings(tree: ast.Module) -> set[str]:
    return {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def _direct_inventory(root: Path) -> dict[str, tuple[str, str, dict[str, str]]]:
    result: dict[str, tuple[str, str, dict[str, str]]] = {}
    for family, (relative, domain, entity, pattern) in DIRECT_ADAPTERS.items():
        tree = _tree(root/relative)
        assigns = _assignments(tree)
        if assigns.get("SOURCE_DOMAIN") != domain:
            raise ValueError(f"{family}: SOURCE_DOMAIN mismatch")
        codes = {s for s in _strings(tree) if pattern.fullmatch(s)}
        if not codes:
            raise ValueError(f"{family}: no source event codes found")
        entity_by_code: dict[str, str] = {}
        if family == "Claim Operations":
            lifecycle_entity = assigns.get("LIFECYCLE_ENTITY_TYPE")
            governance_entity = assigns.get("GOVERNANCE_ENTITY_TYPE")
            if {lifecycle_entity, governance_entity} != {"ucs_claim", "ucs_claim_governance"}:
                raise ValueError("Claim Operations entity declarations changed")
            for code in codes:
                entity_by_code[code] = lifecycle_entity if code in {"CLAIM_VERIFIED", "CLAIM_PUBLISHED", "CLAIM_LOCKED"} else governance_entity
        else:
            if assigns.get("SOURCE_ENTITY_TYPE") != entity:
                raise ValueError(f"{family}: SOURCE_ENTITY_TYPE mismatch")
            entity_by_code = {code: entity for code in codes}
        result[family] = (domain, relative, entity_by_code)
    return result


def _outbox(root: Path) -> dict[tuple[str, str], tuple[str, tuple[str, ...]]]:
    tree = _tree(root/"app/services/notifications_v2/source_projector/eligibility.py")
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "_EVENT_CONTRACTS" and isinstance(node.value, ast.Dict):
            result: dict[tuple[str, str], tuple[str, tuple[str, ...]]] = {}
            for key_node, value_node in zip(node.value.keys, node.value.values):
                key = ast.literal_eval(key_node)
                entity = ast.literal_eval(value_node.elts[0])
                policy_call = value_node.elts[1]
                policies = tuple(sorted(ast.literal_eval(policy_call.args[0])))
                result[(key[0], key[1])] = (entity, policies)
            return result
    raise ValueError("source projector _EVENT_CONTRACTS map missing")


def _by_id(registry: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(x["catalogue_id"]): x for x in registry["catalogue_disposition_overlay"]}


def _diff_paths(left: Any, right: Any, prefix: str = "") -> set[str]:
    paths: set[str] = set()
    if isinstance(left, dict) and isinstance(right, dict):
        for key in set(left) | set(right):
            path = f"{prefix}/{key}"
            if key not in left or key not in right:
                paths.add(path)
            else:
                paths |= _diff_paths(left[key], right[key], path)
    elif isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            paths.add(prefix + "/length")
        else:
            for index, (a, b) in enumerate(zip(left, right)):
                paths |= _diff_paths(a, b, f"{prefix}/{index}")
    elif left != right:
        paths.add(prefix)
    return paths


def validate(root: Path) -> list[str]:
    errors: list[str] = []
    v01 = _load(root/V01_REL)
    v02 = _load(root/V02_REL)
    schema = _load(root/SCHEMA_REL)
    parent_sha = hashlib.sha256((root/V01_REL).read_bytes()).hexdigest()
    if v02.get("source_basis", {}).get("derived_from_candidate_v0_1_sha256") != parent_sha:
        errors.append("v0.2 parent candidate SHA256 does not match the installed v0.1 artifact")
    if v02.get("registry_version") != "0.2.0-candidate" or v02.get("schema_version") != "0.2.0":
        errors.append("v0.2 registry/schema version markers are incorrect")
    for key, expected in {
        "is_frozen": False, "effective_for_runtime": False, "runtime_enforcement_mode": "report_only",
        "implementation_change_authorized": False, "database_change_authorized": False,
        "projector_enabled": False, "email_delivery_activation_authorized": False,
        "realtime_02c_02d_activation_authorized": False, "legacy_v1_modification_authorized": False,
    }.items():
        if v02.get(key) != expected:
            errors.append(f"v0.2 {key} must remain {expected!r}")
    if schema.get("properties", {}).get("registry_version", {}).get("const") != "0.2.0-candidate":
        errors.append("v0.2 JSON Schema does not constrain the candidate version")

    # Compare v0.2 with v0.1 after reverting only the explicitly allowed version metadata
    # and the two corrected AD alias classifications. Any other difference is a blocker.
    import copy
    v01_rows, v02_rows = _by_id(v01), _by_id(v02)
    for cid in ("AD-001", "AD-002"):
        if cid not in v01_rows or cid not in v02_rows:
            errors.append(f"{cid}: required catalogue row missing")
    corrections = v02.get("normalization_corrections") or []
    if len(corrections) != 2 or {x.get("catalogue_id") for x in corrections} != {"AD-001", "AD-002"}:
        errors.append("v0.2 must contain exactly the two approved source-domain metadata corrections")
    for correction in corrections:
        if correction.get("field") != "compatibility_overlay.source_domain_alias_state" or correction.get("previous_value") != "PRESERVE_LOGICAL_DOMAIN_ALIAS_PENDING_ONE_TO_ONE_VALIDATION" or correction.get("corrected_value") != "NOT_REQUIRED_EXACT_MATCH" or correction.get("runtime_effect") != "NONE":
            errors.append(f"{correction.get('catalogue_id')}: correction record does not accurately describe the non-runtime normalization")
    for cid in ("AD-001", "AD-002"):
        c = v02_rows.get(cid, {}).get("compatibility_overlay", {})
        if c.get("source_domain_alias_state") != "NOT_REQUIRED_EXACT_MATCH":
            errors.append(f"{cid}: source-domain alias must be exact because 05F alignment is MATCH")
    normalized_v02 = copy.deepcopy(v02)
    for key in ("batch", "candidate_id", "registry_version", "schema_version", "schema_file"):
        normalized_v02[key] = v01.get(key)
    normalized_v02.get("source_basis", {}).pop("derived_from_candidate_v0_1_sha256", None)
    normalized_v02.pop("normalization_corrections", None)
    normalized_rows = _by_id(normalized_v02)
    for cid in ("AD-001", "AD-002"):
        if cid in normalized_rows and cid in v01_rows:
            normalized_rows[cid]["compatibility_overlay"]["source_domain_alias_state"] = v01_rows[cid]["compatibility_overlay"]["source_domain_alias_state"]
    remaining_diff = _diff_paths(v01, normalized_v02)
    if remaining_diff:
        errors.append(f"v0.2 changed fields outside the two alias corrections and version metadata: {sorted(remaining_diff)}")

    # Cross-verify every direct adapter's source-domain/event/entity triple.
    try:
        direct = _direct_inventory(root)
        direct_rows = (v02.get("delivery_path_inventory") or {}).get("direct_receipt_enqueue", {}).get("events", [])
        candidate_by_family: dict[str, dict[str, str]] = {}
        for row in direct_rows:
            candidate_by_family.setdefault(str(row.get("producer_family")), {})[str(row.get("source_event_type"))] = str(row.get("source_event_type"))
        for family, (domain, _path, actual_map) in direct.items():
            expected_codes = set(candidate_by_family.get(family, {}))
            if set(actual_map) != expected_codes:
                errors.append(f"{family}: direct event code set differs; expected={sorted(expected_codes)} actual={sorted(actual_map)}")
            for event, entity in actual_map.items():
                matching_rows = [x for x in direct_rows if x.get("source_event_type") == event and x.get("producer_family") == family]
                if len(matching_rows) != 1:
                    errors.append(f"{family}/{event}: candidate direct code must occur exactly once")
        if len(direct_rows) != 18:
            errors.append("candidate direct inventory must retain exactly 18 event codes")
    except Exception as exc:
        errors.append(f"direct source inventory failure: {type(exc).__name__}: {exc}")
        direct = {}

    try:
        outbox_actual = _outbox(root)
        outbox_rows = (v02.get("delivery_path_inventory") or {}).get("source_outbox_projector", {}).get("events", [])
        outbox_candidate = {
            (str(x.get("source_domain")), str(x.get("source_event_type"))): (
                str(x.get("source_entity_type")), tuple(sorted(str(y) for y in x.get("recipient_policy_keys", [])))
            ) for x in outbox_rows
        }
        if outbox_actual != outbox_candidate:
            errors.append("source outbox domain/event/entity/recipient policy matrix differs from actual eligibility.py")
        if len(outbox_actual) != 8:
            errors.append("actual projector allowlist must remain exactly eight contracts")
    except Exception as exc:
        errors.append(f"outbox source contract failure: {type(exc).__name__}: {exc}")
        outbox_actual = {}

    direct_meta: dict[str, tuple[str, str]] = {}
    for family, (domain, _path, entity_map) in direct.items():
        for event, entity in entity_map.items():
            direct_meta[event] = (domain, entity)
    outbox_meta = {event: (domain, entity_policy[0]) for (domain, event), entity_policy in outbox_actual.items()}
    for cid, row in v02_rows.items():
        evidence = row.get("current_implementation_evidence") or {}
        comp = row.get("compatibility_overlay") or {}
        event = evidence.get("current_event_type")
        if event:
            actual = direct_meta.get(str(event))
            if actual is None and str(event) in outbox_meta:
                actual = outbox_meta[str(event)]
            if actual:
                actual_domain, actual_entity = actual
                annotated_domain = str(evidence.get("technical_source_domain") or "").split(" (", 1)[0].strip()
                if annotated_domain != actual_domain:
                    errors.append(f"{cid}: technical source-domain annotation does not match actual source domain")
                if evidence.get("technical_entity_type") != actual_entity:
                    errors.append(f"{cid}: technical entity type does not match actual source event contract")
                logical_domain = comp.get("logical_source_domain_02a")
                expected_domain_state = "NOT_REQUIRED_EXACT_MATCH" if logical_domain == actual_domain else "PRESERVE_LOGICAL_DOMAIN_ALIAS_PENDING_ONE_TO_ONE_VALIDATION"
                if comp.get("source_domain_alias_state") != expected_domain_state:
                    errors.append(f"{cid}: source-domain alias state does not reflect exact source-domain alignment")
                logical_entity = comp.get("logical_entity_type_02a")
                expected_entity_state = "NOT_REQUIRED_EXACT_MATCH" if logical_entity == actual_entity else "PRESERVE_TECHNICAL_ENTITY_ALIAS_PENDING_ONE_TO_ONE_VALIDATION"
                if comp.get("entity_alias_state") != expected_entity_state:
                    errors.append(f"{cid}: entity alias state does not reflect exact source-entity alignment")
        if comp.get("runtime_alias_active") is not False or row.get("runtime_eligible") is not False:
            errors.append(f"{cid}: candidate aliases and rows must remain runtime-inactive")

    # Exact explicit outcomes: semantic PSC mismatch is not an event alias; conditionals stay inactive.
    for cid in ("CL-004", "CL-005", "CL-006", "TT-001"):
        comp = v02_rows.get(cid, {}).get("compatibility_overlay", {})
        if comp.get("event_alias_state") != "CONDITIONAL_ALIAS_PENDING_COMPATIBILITY_TESTS":
            errors.append(f"{cid}: conditional event alias status changed")
        if comp.get("logical_event_alias") != comp.get("catalogue_event_type_02a"):
            errors.append(f"{cid}: logical alias no longer equals the original catalogue event name")
    for cid in ("PSC-001", "PSC-002", "PSC-003"):
        row = v02_rows.get(cid, {})
        if row.get("compatibility_overlay", {}).get("event_alias_state") != "NOT_APPROVED_SEMANTIC_MISMATCH" or row.get("runtime_eligible") is not False:
            errors.append(f"{cid}: PSC semantic mismatch must remain held")

    # PC/PR retry limits and critical severity control remain explicit.
    policies = v02.get("policy_controls", {})
    idem = policies.get("idempotency", {})
    if idem.get("provider_connections_cross_request_retry_guarantee") is not False or idem.get("provider_reporting_cross_request_retry_guarantee") is not False:
        errors.append("PC/PR cross-request retry guarantees must remain false")
    pc_source = (root/"app/services/provider_connections/notifications.py").read_text(encoding="utf-8-sig")
    pr_source = (root/"app/services/provider_reporting_engine/notifications.py").read_text(encoding="utf-8-sig")
    if "uuid4()" not in pc_source or "uuid4()" not in pr_source:
        errors.append("PC/PR UUID fallback source changed; idempotency requires re-review")
    psc_source = (root/"app/services/provider_source_context/notifications.py").read_text(encoding="utf-8-sig")
    if '"REVOKED": "CRITICAL"' in psc_source and policies.get("severity", {}).get("psc_critical_mapping_approved") is not False:
        errors.append("PSC REVOKED=CRITICAL remains an observed but unapproved source mapping")

    eligibility = (root/"app/services/notifications_v2/source_projector/eligibility.py").read_text(encoding="utf-8-sig")
    for token in ('_UNRESOLVED_SOURCE_ASSIGNMENT_KEYS = frozenset({"assigned_reviewer", "designated_internal_owner"})', "if key in _UNRESOLVED_SOURCE_ASSIGNMENT_KEYS", "membership_status == \"active\"", "snapshot.membership_version", "resolve_member_access", "_canonical_admin_access"):
        if token not in eligibility:
            errors.append(f"recipient authorization guard missing or changed: {token}")
    temporal = (root/"app/services/temporal_trust_v2/notifications.py").read_text(encoding="utf-8-sig")
    for token in ("TEMPORAL_REVALIDATION_REQUIRED", "TI_PILLAR_", "TI_STATE_", "IEC", "IIS"):
        if token not in temporal:
            errors.append(f"Temporal Trust separation guard missing: {token}")
    if "CLAIM_REVALIDATION_COMPLETED" in temporal:
        errors.append("Temporal completion event appeared without persisted approved completion contract")

    extras = v02.get("observed_noncanonical", [])
    if {x.get("event_type") for x in extras} != {"CLAIM_APPROVAL_RECORDED", "PROVIDER_SOURCE_CONTEXT_CREATED", "PROVIDER_SOURCE_CONTEXT_DISCOVERY_UPDATED"}:
        errors.append("three observed noncanonical event types must remain separately listed")
    if any(x.get("canonical_active_allowlist_member") is not False for x in extras):
        errors.append("observed noncanonical events must remain outside canonical active allowlist")

    approval = v02.get("approval_record", {})
    if approval.get("registry_freeze_authorized") is not False or approval.get("runtime_activation_authorized") is not False:
        errors.append("founder decision must not be represented as registry freeze/runtime activation")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline source and candidate v0.2 reconciliation audit")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--backend-root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    try:
        errors = validate(args.backend_root.resolve())
    except Exception as exc:
        print("TTL_NOTIFICATIONS_05G3D_VALIDATION=ERROR")
        print(f"ERROR: {type(exc).__name__}: {exc}")
        return 2
    if errors:
        print("TTL_NOTIFICATIONS_05G3D_VALIDATION=FAIL")
        for error in errors:
            print(f"ERROR: {error}")
        return 1
    print("TTL_NOTIFICATIONS_05G3D_VALIDATION=PASS")
    print("MODE=OFFLINE_REPORT_ONLY")
    print("CANDIDATE_VERSION=0.2.0-candidate")
    print("CORRECTIONS=2_SOURCE_DOMAIN_ALIAS_CLASSIFICATIONS")
    print("DATABASE_CONNECTIONS=0")
    print("SOURCE_EVENTS_PUBLISHED=0")
    print("WORKERS_STARTED=0")
    print("EMAIL_DISPATCHED=0")
    print("RUNTIME_ENFORCEMENT_CHANGED=0")
    print("V0_1_OVERWRITTEN=0")
    print("REGISTRY_FREEZE_AUTHORIZED=0")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
