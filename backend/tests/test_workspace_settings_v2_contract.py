from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.workspace_settings_v2 import WorkspaceIdentityUpdate
from app.services.workspace_settings_v2.service import build_settings_overview


def test_settings_overview_is_strictly_non_commercial():
    now = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
    workspace = SimpleNamespace(
        id=101,
        name="Institutional Workspace",
        description="Canonical test workspace",
        created_at=now,
        updated_at=now,
    )
    preferences = SimpleNamespace(
        timezone="Africa/Dar_es_Salaam",
        language="English",
        currency="USD",
        date_format="YYYY-MM-DD",
        auto_refresh=True,
        auto_save=True,
    )

    result = build_settings_overview(
        workspace,
        preferences,
        can_manage_identity=True,
    )

    assert result["contract_version"] == "2.0"
    assert result["workspace"]["workspace_id"] == 101
    assert result["preferences"]["timezone"] == "Africa/Dar_es_Salaam"
    assert result["permissions"]["manage_identity"] is True
    assert "billing" not in result
    assert "plan_code" not in result
    assert "subscription" not in result


def test_settings_overview_uses_explicit_defaults_without_inserting_preferences():
    now = datetime(2026, 11, 20, 12, 0)
    workspace = SimpleNamespace(
        id=101,
        name="Institutional Workspace",
        description=None,
        created_at=now,
        updated_at=now,
    )

    result = build_settings_overview(
        workspace,
        None,
        can_manage_identity=False,
    )

    assert result["preferences"] == {
        "timezone": "UTC",
        "language": "English",
        "currency": "USD",
        "date_format": "YYYY-MM-DD",
        "updated_at": None,
        "auto_refresh": True,
        "auto_save": True,
        "source": "system_defaults",
    }
    assert result["permissions"]["manage_identity"] is False


def test_identity_update_requires_a_change_reason_and_expected_version():
    with pytest.raises(ValidationError):
        WorkspaceIdentityUpdate(name="New Name")

    payload = WorkspaceIdentityUpdate(
        expected_updated_at="2026-11-20T12:00:00",
        change_reason="Approved institutional rename",
        name="New Institutional Name",
    )
    assert payload.name == "New Institutional Name"
    assert payload.model_fields_set == {
        "expected_updated_at",
        "change_reason",
        "name",
    }


def test_identity_update_rejects_unknown_commercial_fields():
    with pytest.raises(ValidationError):
        WorkspaceIdentityUpdate(
            expected_updated_at="2026-11-20T12:00:00",
            change_reason="Approved institutional rename",
            name="New Name",
            billing_email="finance@example.invalid",
        )


def test_identity_update_rejects_empty_name_and_empty_update():
    with pytest.raises(ValidationError):
        WorkspaceIdentityUpdate(
            expected_updated_at="2026-11-20T12:00:00",
            change_reason="Approved institutional rename",
            name="   ",
        )

    with pytest.raises(ValidationError):
        WorkspaceIdentityUpdate(
            expected_updated_at="2026-11-20T12:00:00",
            change_reason="Approved institutional rename",
        )


def test_identity_update_writes_audit_event_in_same_transaction(monkeypatch):
    from app.services.workspace_settings_v2 import service

    now = datetime(2026, 11, 20, 12, 0)
    workspace = SimpleNamespace(
        id=101,
        name="Old Workspace Name",
        description="Old description",
        created_at=now,
        updated_at=now,
    )

    class FakeQuery:
        def __init__(self, row):
            self.row = row

        def filter(self, *_args, **_kwargs):
            return self

        def with_for_update(self):
            return self

        def first(self):
            return self.row

        def one_or_none(self):
            return self.row

    class FakeDb:
        def __init__(self):
            self.commits = 0
            self.rollbacks = 0
            self.refreshed = []

        def query(self, model):
            return FakeQuery(workspace if model.__name__ == "Workspace" else None)

        def commit(self):
            self.commits += 1

        def rollback(self):
            self.rollbacks += 1

        def refresh(self, row):
            self.refreshed.append(row)

    audit_events = []
    monkeypatch.setattr(service, "log_audit_event", lambda db, **kwargs: audit_events.append(kwargs))
    db = FakeDb()

    updated = service.update_workspace_identity(
        db,
        workspace_id=101,
        actor_user_id=7,
        expected_updated_at=now.isoformat(),
        change_reason="Approved institutional rename",
        name="New Workspace Name",
        update_name=True,
    )

    assert updated["workspace"]["name"] == "New Workspace Name"
    assert workspace.name == "New Workspace Name"
    assert db.commits == 1
    assert db.rollbacks == 0
    assert len(audit_events) == 1
    assert audit_events[0]["commit"] is False
    assert audit_events[0]["event_type"] == "workspace.settings.identity.updated"
    assert audit_events[0]["workspace_id"] == "101"
    assert audit_events[0]["actor_id"] == "7"
    assert audit_events[0]["old_state"]["name"] == "Old Workspace Name"
    assert audit_events[0]["new_state"]["name"] == "New Workspace Name"


def test_identity_update_rejects_stale_version_without_writing():
    from app.services.workspace_settings_v2 import (
        WorkspaceSettingsConflict,
        update_workspace_identity,
    )

    now = datetime(2026, 11, 20, 12, 0)
    workspace = SimpleNamespace(
        id=101,
        name="Current Workspace Name",
        description=None,
        updated_at=now,
    )

    class FakeQuery:
        def __init__(self, row):
            self.row = row

        def filter(self, *_args, **_kwargs):
            return self

        def with_for_update(self):
            return self

        def first(self):
            return self.row

    class FakeDb:
        def __init__(self):
            self.commits = 0

        def query(self, model):
            return FakeQuery(workspace if model.__name__ == "Workspace" else None)

        def commit(self):
            self.commits += 1

    db = FakeDb()
    with pytest.raises(WorkspaceSettingsConflict):
        update_workspace_identity(
            db,
            workspace_id=101,
            actor_user_id=7,
            expected_updated_at="2026-11-19T00:00:00",
            change_reason="Approved institutional rename",
            name="Stale Workspace Name",
            update_name=True,
        )

    assert workspace.name == "Current Workspace Name"
    assert db.commits == 0


def test_route_contract_uses_existing_v2_capabilities_without_commercial_routes():
    from pathlib import Path

    route_path = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "api"
        / "routes"
        / "workspace_settings_v2.py"
    )
    source = route_path.read_text(encoding="utf-8")

    assert '@router.get("/workspaces/{workspace_id}/settings/v2/overview")' in source
    assert '@router.patch("/workspaces/{workspace_id}/settings/v2/identity")' in source
    overview_start = source.index(
        '@router.get("/workspaces/{workspace_id}/settings/v2/overview")'
    )
    identity_start = source.index(
        '@router.patch("/workspaces/{workspace_id}/settings/v2/identity")'
    )
    context_start = source.index(
        '@router.get("/workspaces/{workspace_id}/settings/v2/context")'
    )

    overview_route = source[overview_start:identity_start]
    identity_route = source[identity_start:context_start]

    assert (
        "require_v2_capability_and_optional_mapped_entitlement("
        in overview_route
    )
    assert "WORKSPACE_ADMIN_READ" in overview_route
    assert '"feature.administration.page.settings.access"' in overview_route

    assert (
        "require_v2_capability_and_optional_mapped_entitlement("
        in identity_route
    )
    assert "IDENTITY_MANAGE" in identity_route
    assert '"feature.administration.page.settings.access"' in identity_route
    assert "ADMIN_AUDIT_READ" in source
    assert "/checkout" not in source
    assert "billing_email" not in source
    assert "subscription_id" not in source


def test_settings_change_register_is_only_serialized_for_audit_readers():
    now = datetime(2026, 11, 20, 12, 0)
    workspace = SimpleNamespace(
        id=101,
        name="Institutional Workspace",
        description=None,
        created_at=now,
        updated_at=now,
    )
    sample_change = [{
        "event_id": 55,
        "event_type": "workspace.settings.identity.updated",
        "actor_id": "7",
        "occurred_at": now.isoformat(),
        "old_state": {"name": "Old"},
        "new_state": {"name": "New"},
        "change_reason": "Approved rename",
        "configuration_group": "workspace_identity",
    }]

    from app.services.workspace_settings_v2.service import build_settings_overview

    authorized = build_settings_overview(
        workspace,
        None,
        can_manage_identity=True,
        can_read_audit=True,
        recent_changes=sample_change,
    )
    restricted = build_settings_overview(
        workspace,
        None,
        can_manage_identity=False,
        can_read_audit=False,
        recent_changes=sample_change,
    )

    assert authorized["activity"]["recent_changes"] == sample_change
    assert authorized["activity"]["last_settings_change_at"] == now.isoformat()
    assert restricted["activity"]["recent_changes"] == []
    assert restricted["activity"]["last_settings_change_at"] is None
    assert restricted["activity"]["settings_change_history_visible"] is False


def test_settings_overview_exposes_server_owned_maturity_for_all_settings_domains():
    now = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
    workspace = SimpleNamespace(
        id=101,
        name="Institutional Workspace",
        description=None,
        created_at=now,
        updated_at=now,
    )

    result = build_settings_overview(
        workspace,
        None,
        can_manage_identity=True,
    )

    assert result["implementation_status"] == {
        "workspace_identity": "operational",
        "institutional_profile": "operational",
        "regional_reporting": "operational",
        "public_trust_preferences": "operational",
        "notifications": "operational",
        "data_governance": "operational",
        "workspace_lifecycle": "operational",
    }
    assert "workspace_lifecycle" in result["configuration"]
    assert result["configuration"]["data_governance"] == "retention_legal_hold_archival_and_controlled_disposition_fail_closed_no_source_adapter_enabled"
    assert result["implementation_status"]["public_trust_preferences"] == "operational"


from app.schemas.workspace_settings_v2 import WorkspaceRegionalSettingsUpdate
from app.services.workspace_settings_v2.service import normalize_workspace_timezone


def test_regional_settings_update_requires_version_timezone_and_reason():
    with pytest.raises(ValidationError):
        WorkspaceRegionalSettingsUpdate(timezone="UTC")
    payload = WorkspaceRegionalSettingsUpdate(
        expected_preferences_updated_at=None,
        change_reason="Standardize workspace display time",
        timezone="Etc/GMT",
    )
    assert payload.timezone == "Etc/GMT"


def test_timezone_normalization_supports_utc_gmt_and_iana_zones():
    assert normalize_workspace_timezone("UTC") == "UTC"
    assert normalize_workspace_timezone("GMT") == "Etc/GMT"
    assert normalize_workspace_timezone("Africa/Dar_es_Salaam") == "Africa/Dar_es_Salaam"


def test_timezone_normalization_rejects_unknown_zone():
    with pytest.raises(ValueError):
        normalize_workspace_timezone("Mars/Olympus_Mons")


def test_regional_capability_is_granted_only_to_institutional_governor():
    from app.services.authorization_v2.capabilities import WORKSPACE_SETTINGS_MANAGE
    from app.services.authorization_v2.policies import (
        V2_ROLE_INSTITUTIONAL_GOVERNOR,
        V2_ROLE_OBSERVER,
        capabilities_for_responsibilities,
    )
    assert WORKSPACE_SETTINGS_MANAGE in capabilities_for_responsibilities(frozenset({V2_ROLE_INSTITUTIONAL_GOVERNOR}))
    assert WORKSPACE_SETTINGS_MANAGE not in capabilities_for_responsibilities(frozenset({V2_ROLE_OBSERVER}))


def test_timezone_routes_use_member_context_and_governor_capability():
    from pathlib import Path
    route_path = Path(__file__).resolve().parents[1] / "app" / "api" / "routes" / "workspace_settings_v2.py"
    source = route_path.read_text(encoding="utf-8")
    assert '@router.get("/workspaces/{workspace_id}/settings/v2/context")' in source
    assert 'Depends(require_v2_workspace_access)' in source
    assert '@router.patch("/workspaces/{workspace_id}/settings/v2/regional")' in source
    regional_start = source.index(
        '@router.patch("/workspaces/{workspace_id}/settings/v2/regional")'
    )
    regional_route = source[regional_start:]

    assert (
        "require_v2_capability_and_optional_mapped_entitlement("
        in regional_route
    )
    assert "WORKSPACE_SETTINGS_MANAGE" in regional_route
    assert '"feature.administration.page.settings.access"' in regional_route
    service_path = Path(__file__).resolve().parents[1] / "app" / "services" / "workspace_settings_v2" / "service.py"
    assert 'display_timezone_only' in service_path.read_text(encoding="utf-8")


def test_regional_timezone_update_creates_preferences_and_audits_atomically(monkeypatch):
    from app.services.workspace_settings_v2 import service

    now = datetime(2026, 11, 20, 12, 0)
    workspace = SimpleNamespace(
        id=101,
        name="Institutional Workspace",
        description=None,
        created_at=now,
        updated_at=now,
    )

    class FakeQuery:
        def __init__(self, row):
            self.row = row
        def filter(self, *_args, **_kwargs):
            return self
        def with_for_update(self):
            return self
        def first(self):
            return self.row

        def one_or_none(self):
            return self.row

    class FakeDb:
        def __init__(self):
            self.preferences = None
            self.commits = 0
            self.rollbacks = 0
        def query(self, model):
            if model.__name__ == "Workspace":
                return FakeQuery(workspace)
            if model.__name__ == "WorkspacePreferences":
                return FakeQuery(self.preferences)
            return FakeQuery(None)
        def add(self, row):
            self.preferences = row
        def flush(self):
            if self.preferences is not None and self.preferences.updated_at is None:
                self.preferences.updated_at = now
                self.preferences.created_at = now
        def commit(self):
            self.commits += 1
        def rollback(self):
            self.rollbacks += 1

    events = []
    monkeypatch.setattr(service, "log_audit_event", lambda db, **kwargs: events.append(kwargs))
    db = FakeDb()
    result = service.update_workspace_regional_preferences(
        db,
        workspace_id=101,
        actor_user_id=7,
        expected_preferences_updated_at=None,
        timezone_name="GMT",
        change_reason="Standardize workspace display time",
    )
    assert db.preferences.timezone == "Etc/GMT"
    assert result["preferences"]["timezone"] == "Etc/GMT"
    assert db.commits == 1
    assert db.rollbacks == 0
    assert len(events) == 1
    assert events[0]["event_type"] == "workspace.settings.regional.updated"
    assert events[0]["old_state"]["timezone"] == "UTC"
    assert events[0]["new_state"]["timezone"] == "Etc/GMT"
    assert events[0]["commit"] is False


def test_regional_timezone_update_rejects_stale_preferences_version():
    from app.services.workspace_settings_v2.service import (
        WorkspaceSettingsConflict,
        update_workspace_regional_preferences,
    )
    now = datetime(2026, 11, 20, 12, 0)
    workspace = SimpleNamespace(id=101, name="Workspace", description=None, created_at=now, updated_at=now)
    preferences = SimpleNamespace(workspace_id=101, timezone="UTC", updated_at=now)
    class FakeQuery:
        def __init__(self, row): self.row=row
        def filter(self, *_args, **_kwargs): return self
        def with_for_update(self): return self
        def first(self): return self.row
    class FakeDb:
        def __init__(self): self.commits=0
        def query(self, model):
            return FakeQuery(workspace if model.__name__ == "Workspace" else preferences if model.__name__ == "WorkspacePreferences" else None)
        def commit(self): self.commits += 1
    db=FakeDb()
    with pytest.raises(WorkspaceSettingsConflict):
        update_workspace_regional_preferences(
            db, workspace_id=101, actor_user_id=7,
            expected_preferences_updated_at="2026-11-19T00:00:00",
            timezone_name="UTC", change_reason="Standardize workspace display time",
        )
    assert db.commits == 0



def test_settings_audit_page_returns_bounded_records_and_pagination_metadata():
    from app.services.workspace_settings_v2.service import get_workspace_settings_audit_page

    now = datetime(2026, 11, 22, 3, 52, tzinfo=timezone.utc)
    rows = [
        SimpleNamespace(
            id=event_id,
            event_type="workspace.settings.identity.updated",
            actor_id="7",
            created_at=now,
            old_state='{"name":"Old"}',
            new_state='{"name":"New"}',
            metadata_json='{"change_reason":"Approved rename","configuration_group":"workspace_identity"}',
        )
        for event_id in (5, 4, 3, 2, 1)
    ]

    class FakeQuery:
        def __init__(self, data):
            self.data = data
            self.offset_value = 0
            self.limit_value = None

        def filter(self, *_args, **_kwargs):
            return self

        def order_by(self, *_args):
            return self

        def count(self):
            return len(self.data)

        def offset(self, value):
            self.offset_value = value
            return self

        def limit(self, value):
            self.limit_value = value
            return self

        def all(self):
            stop = None if self.limit_value is None else self.offset_value + self.limit_value
            return self.data[self.offset_value:stop]

    class FakeDb:
        def query(self, _model):
            return FakeQuery(rows)

    result = get_workspace_settings_audit_page(
        FakeDb(), workspace_id=101, page=2, page_size=2
    )

    assert result["workspace_id"] == 101
    assert [item["event_id"] for item in result["items"]] == [3, 2]
    assert result["items"][0]["change_reason"] == "Approved rename"
    assert result["pagination"] == {
        "page": 2,
        "page_size": 2,
        "total_items": 5,
        "total_pages": 3,
        "has_previous": True,
        "has_next": True,
    }


def test_settings_audit_page_clamps_out_of_range_page_and_rejects_oversized_page_size():
    from app.services.workspace_settings_v2.service import get_workspace_settings_audit_page

    class FakeQuery:
        def filter(self, *_args, **_kwargs):
            return self
        def order_by(self, *_args):
            return self
        def count(self):
            return 3
        def offset(self, value):
            self.offset_value = value
            return self
        def limit(self, value):
            self.limit_value = value
            return self
        def all(self):
            return []

    class FakeDb:
        def query(self, _model):
            return FakeQuery()

    result = get_workspace_settings_audit_page(
        FakeDb(), workspace_id=101, page=99, page_size=2
    )
    assert result["pagination"]["page"] == 2
    assert result["pagination"]["has_previous"] is True
    assert result["pagination"]["has_next"] is False

    with pytest.raises(ValueError):
        get_workspace_settings_audit_page(
            FakeDb(), workspace_id=101, page=1, page_size=101
        )


def test_settings_audit_route_requires_dedicated_audit_read_capability():
    from pathlib import Path

    route_path = (
        Path(__file__).resolve().parents[1]
        / "app" / "api" / "routes" / "workspace_settings_v2.py"
    )
    source = route_path.read_text(encoding="utf-8")
    route_start = source.index(
        '@router.get("/workspaces/{workspace_id}/settings/v2/audit")'
    )
    route_end = source.index(
        '@router.patch("/workspaces/{workspace_id}/settings/v2/identity")'
    )
    audit_route = source[route_start:route_end]

    assert "ADMIN_AUDIT_READ" in audit_route
    assert "require_v2_capability_and_optional_mapped_entitlement(" in audit_route
    assert "Query(20, ge=1, le=100)" in audit_route


def test_settings_overview_sidebar_has_operational_status():
    from pathlib import Path

    page_path = (
        Path(__file__).resolve().parents[2]
        / "frontend" / "src" / "components" / "settings-v2"
        / "WorkspaceSettingsV2Page.tsx"
    )
    source = page_path.read_text(encoding="utf-8")
    assert 'if (section.id === "overview") return "operational";' in source

def test_settings_audit_filter_includes_only_workspace_settings_and_data_governance_events():
    from app.services.workspace_settings_v2.service import (
        _DATA_GOVERNANCE_AUDIT_ENTITY_TYPES,
        _workspace_settings_audit_event_filter,
    )

    assert set(_DATA_GOVERNANCE_AUDIT_ENTITY_TYPES) == {
        "data_governance_classification",
        "data_governance_retention_policy",
        "data_governance_retention_submission",
        "data_governance_retention_decision",
    }
    compiled = str(
        _workspace_settings_audit_event_filter().compile(
            compile_kwargs={"literal_binds": True}
        )
    )
    assert "entity_type" in compiled
    assert "workspace.settings.%" in compiled
    assert "workspace.settings.data_governance.%" in compiled
    for entity_type in _DATA_GOVERNANCE_AUDIT_ENTITY_TYPES:
        assert entity_type in compiled
    assert "OR" in compiled


def test_recent_and_paginated_settings_audit_share_the_same_workspace_scoped_event_filter():
    from pathlib import Path
    from app.services.workspace_settings_v2 import service

    source = Path(service.__file__).read_text(encoding="utf-8")
    assert source.count("_workspace_settings_audit_event_filter()") == 3  # definition plus both query paths
    assert source.count('AuditEvent.workspace_id == str(workspace_id)') == 2
    assert source.count('AuditEvent.provenance_scope == "WORKSPACE"') == 2

    route_path = (
        Path(__file__).resolve().parents[1]
        / "app" / "api" / "routes" / "workspace_settings_v2.py"
    )
    route_source = route_path.read_text(encoding="utf-8")
    route_start = route_source.index(
        '@router.get("/workspaces/{workspace_id}/settings/v2/audit")'
    )
    route_end = route_source.index(
        '@router.patch("/workspaces/{workspace_id}/settings/v2/identity")'
    )
    audit_route = route_source[route_start:route_end]
    assert "ADMIN_AUDIT_READ" in audit_route
    assert "get_workspace_settings_audit_page" in audit_route

def test_public_trust_settings_links_keep_page_and_api_entitlements_independent():
    """The Settings shortcuts must not bypass destination page or API authorization."""
    from pathlib import Path

    repo_root = Path(__file__).resolve().parents[2]
    settings_page = (
        repo_root / "frontend" / "src" / "app" / "workspace" / "[workspaceId]" / "settings" / "page.tsx"
    ).read_text(encoding="utf-8")
    settings_panel = (
        repo_root / "frontend" / "src" / "components" / "settings-v2" / "PublicTrustSettingsPanel.tsx"
    ).read_text(encoding="utf-8")
    page_gate = (
        repo_root / "frontend" / "src" / "components" / "entitlement" / "EntitlementPageGate.tsx"
    ).read_text(encoding="utf-8")
    mappings = (
        repo_root / "backend" / "app" / "services" / "entitlements_v2" / "resource_mappings.py"
    ).read_text(encoding="utf-8")
    ptl_routes = (
        repo_root / "backend" / "app" / "api" / "routes" / "public_trust_layer_v2.py"
    ).read_text(encoding="utf-8")
    governance_routes = (
        repo_root / "backend" / "app" / "api" / "routes" / "ptl_governance_v2.py"
    ).read_text(encoding="utf-8")

    assert "EntitlementPageGate" in settings_page
    assert '"feature.administration.page.settings.access"' in settings_page
    assert "useWorkspacePageAccessV2(workspaceId, entitlementKey)" in page_gate

    destinations = (
        (
            "fund-institution-strategy-profile",
            "feature.public_trust.page.fund_institution_strategy_profile.access",
            "public_trust_layer:fund_institution_strategy_profile",
            "_PTL_PROFILE_PAGE",
            'require_route_policy("ptl.subjects.list")',
            ptl_routes,
        ),
        (
            "public-claims-verification-records",
            "feature.public_trust.page.public_claims_verification_records.access",
            "public_trust_layer:public_claims_verification_records",
            "_PTL_CLAIMS_PAGE",
            'require_route_policy("ptl.public_claims.list")',
            ptl_routes,
        ),
        (
            "institutional-reports-certificates-evidence-packages",
            "feature.public_trust.page.institutional_reports_certificates_evidence_packages.access",
            "public_trust_layer:institutional_reports_certificates_evidence_packages",
            "_PTL_REPORTS_PAGE",
            'require_route_policy("ptl.artifacts.list")',
            ptl_routes,
        ),
        (
            "publication-sharing-disclosure-governance",
            "feature.public_trust.page.publication_sharing_disclosure_governance.access",
            "public_trust_layer:publication_sharing_disclosure_governance",
            "_PTL_GOVERNANCE_PAGE",
            'require_route_policy("ptl.governance.publications.list")',
            governance_routes,
        ),
    )

    for slug, entitlement_key, resource_key, backend_gate, route_policy, route_source in destinations:
        assert f'"/public-trust-layer/{slug}"' in settings_panel
        page_path = (
            repo_root / "frontend" / "src" / "app" / "workspace" / "[workspaceId]"
            / "public-trust-layer" / slug / "page.tsx"
        )
        page_source = page_path.read_text(encoding="utf-8")
        assert "EntitlementPageGate" in page_source
        assert entitlement_key in page_source
        assert entitlement_key in mappings
        assert resource_key in mappings
        assert backend_gate in route_source
        assert route_policy in route_source
        assert f"Depends({backend_gate})" in route_source

    # The Settings panel's two inline shortcuts reuse the same already-gated
    # profile and governance pages; they do not create an alternate route.
    assert '"/public-trust-layer/fund-institution-strategy-profile"' in settings_panel
    assert '"/public-trust-layer/publication-sharing-disclosure-governance"' in settings_panel

