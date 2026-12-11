from __future__ import annotations

import ast
from pathlib import Path

from app.services.entitlements_v2.resource_mappings import (
    IEC_CONTROL_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]

EXPECTED = {
    "feature.iec.institution.register": ("operation", "iec.institutional_profile.create"),
    "feature.iec.source_topology.manage": ("operation", "iec.source_node.attach"),
    "feature.iec.relationships.manage": ("operation", "iec.source_relationship.manage"),
    "feature.iec.authorization_grants.manage": ("operation", "iec.authorization_grant.manage"),
    "feature.iec.internal_systems.register": ("operation", "iec.institutional_system.register"),
    "feature.iec.audit.read": ("operation", "iec.audit.events.read"),
}


def _decorated_route(name: str):
    path = BACKEND_ROOT / "app/api/routes/institutional_evidence_connectivity.py"
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    node = next(
        n for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
    )
    return "\n".join(ast.get_source_segment(source, d) or "" for d in node.decorator_list)


def test_iec_operation_mapping_crosswalk_is_exact_and_registered():
    assert IEC_CONTROL_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS == EXPECTED
    for key, value in EXPECTED.items():
        assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[key] == value


def test_institution_registration_has_separate_commercial_gate():
    dec = _decorated_route("create_profile")
    assert "_require_workspace_operator" in dec
    assert "_IEC_MANAGE" in dec
    assert "_IEC_INSTITUTION_REGISTER" in dec


def test_topology_attach_and_relationship_mutations_have_distinct_gates():
    attach = _decorated_route("attach_source")
    relationship = _decorated_route("create_relationship")
    assert "_IEC_SOURCE_TOPOLOGY_MANAGE" in attach
    assert "_IEC_RELATIONSHIPS_MANAGE" in relationship
    assert "_IEC_MANAGE" in attach and "_IEC_MANAGE" in relationship


def test_authorization_grant_create_and_revoke_share_manage_entitlement():
    create = _decorated_route("create_authorization_grant")
    revoke = _decorated_route("revoke_authorization_grant")
    assert "_IEC_AUTHORIZATION_GRANTS_MANAGE" in create
    assert "_IEC_AUTHORIZATION_GRANTS_MANAGE" in revoke
    assert "_require_workspace_operator" in create and "_require_workspace_operator" in revoke


def test_institutional_system_registration_has_specific_gate():
    dec = _decorated_route("create_institutional_system")
    assert "_IEC_INTERNAL_SYSTEMS_REGISTER" in dec
    assert "_require_workspace_operator" in dec and "_IEC_MANAGE" in dec


def test_iec_audit_events_read_has_exact_read_gate():
    dec = _decorated_route("list_events")
    assert "_IEC_AUDIT_READ" in dec


def test_read_only_profile_routes_do_not_require_management_operations():
    assert "_IEC_INSTITUTION_REGISTER" not in _decorated_route("list_profiles")
    assert "_IEC_AUTHORIZATION_GRANTS_MANAGE" not in _decorated_route("list_authorization_grants")
