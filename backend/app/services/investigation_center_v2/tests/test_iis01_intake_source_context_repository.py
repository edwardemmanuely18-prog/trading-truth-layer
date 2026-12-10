from __future__ import annotations

from app.services.investigation_center_v2.repositories.intake_repository import IntakeRepository


class _Mappings:
    def __init__(self, rows):
        self._rows = rows

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return self._rows


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return _Mappings(self._rows)


class _DB:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def execute(self, statement, params=None):
        self.calls.append((str(statement), params or {}))
        return _Result(self.results.pop(0))


def _parent():
    return {
        "system_connection_id": "parent-connection-001",
        "source_node_id": "parent-node-001",
        "psc_id": "psc-parent-001",
        "system_key": "institution-core",
        "system_name": "Institution Core API",
        "vendor_name": "Institution",
        "source_role": "TECHNOLOGY",
        "connection_state": "CAPABILITIES_DISCOVERED",
        "last_test_at": None,
        "last_discovery_at": None,
        "source_label": "Institution Core",
        "source_category": "INSTITUTIONAL_SYSTEM",
        "topology_state": "ACTIVE",
    }


def test_resolves_parent_and_only_existing_children_with_safe_allowlisted_snapshot():
    parent = _parent()
    parent["last_test_at"] = __import__("datetime").datetime(2026, 11, 13, 8, 0, 0)
    parent["last_discovery_at"] = __import__("datetime").datetime(2026, 11, 13, 8, 5, 0)
    child = {
        "parent_system_connection_id": "parent-connection-001",
        "system_connection_id": "child-connection-001",
        "source_node_id": "child-node-001",
        "psc_id": "psc-child-001",
        "system_key": "institution-positions",
        "system_name": "Positions API",
        "vendor_name": "Institution",
        "source_role": "PORTFOLIO",
        "connection_state": "DECLARED",
        "last_test_at": None,
        "last_discovery_at": None,
        "source_label": "Positions",
        "source_category": "PORTFOLIO_DATA",
        "topology_state": "ACTIVE",
    }
    db = _DB([
        [{"institutional_profile_id": "profile-001", "legal_name": "Aurum Capital", "institution_type": "ASSET_MANAGER"}],
        [parent],
        [child],
    ])
    snapshot = IntakeRepository(db).resolve_iec_source_context(
        workspace_id=7,
        institutional_profile_id="profile-001",
        parent_system_connection_ids=["parent-connection-001"],
    )
    assert snapshot["contract"] == "TTL_IIS_INTAKE_IEC_SOURCE_CONTEXT"
    assert snapshot["institutional_profile"]["institutional_profile_id"] == "profile-001"
    selected = snapshot["selected_parent_connections"][0]
    assert selected["system_connection_id"] == "parent-connection-001"
    assert selected["registered_child_connections"][0]["system_connection_id"] == "child-connection-001"
    rendered = str(snapshot).lower()
    for forbidden in ("base_url", "credential_reference", "secret_reference", "auth_mode", "grant_id", "evidence_payload", "acquisition_path"):
        assert forbidden not in rendered
    assert snapshot["evidence_acquired"] is False
    assert snapshot["discovery_performed"] is False
    assert snapshot["connectivity_test_performed"] is False
    assert snapshot["acquisition_enabled"] is False
    assert len(db.calls) == 3
    assert all("workspace_id" in str(call[0]) for call in db.calls)


def test_rejects_parent_connection_not_resolved_from_same_profile():
    db = _DB([
        [{"institutional_profile_id": "profile-001", "legal_name": "Aurum Capital", "institution_type": "ASSET_MANAGER"}],
        [],
    ])
    try:
        IntakeRepository(db).resolve_iec_source_context(
            workspace_id=7,
            institutional_profile_id="profile-001",
            parent_system_connection_ids=["connection-from-another-profile"],
        )
    except ValueError as exc:
        assert "selected workspace profile" in str(exc)
    else:
        raise AssertionError("Expected unregistered parent connection rejection")
