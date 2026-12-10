from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.workspace_settings_v2 import WorkspaceInstitutionalProfileUpdate
from app.services.workspace_settings_v2 import (
    WorkspaceSettingsConflict,
    get_workspace_institutional_profile,
    update_workspace_institutional_profile,
)


def test_institutional_profile_schema_normalizes_text_and_accepts_verified_values():
    payload = WorkspaceInstitutionalProfileUpdate(
        expected_version=0,
        change_reason="Register verified institutional details",
        legal_entity_name="  Example Capital Limited  ",
        registration_jurisdiction=" Tanzania ",
        incorporation_date="2020-04-17",
        website_url="https://example.com",
        primary_brand_color="#0F172A",
    )
    assert payload.legal_entity_name == "Example Capital Limited"
    assert payload.registration_jurisdiction == "Tanzania"
    assert payload.incorporation_date == date(2020, 4, 17)


def test_institutional_profile_schema_rejects_invalid_website_color_and_unknown_fields():
    base = {
        "expected_version": 0,
        "change_reason": "Update institutional brand profile",
        "brand_name": "Example",
    }
    with pytest.raises(ValidationError):
        WorkspaceInstitutionalProfileUpdate(**{**base, "website_url": "javascript:alert(1)"})
    with pytest.raises(ValidationError):
        WorkspaceInstitutionalProfileUpdate(**{**base, "primary_brand_color": "blue"})
    with pytest.raises(ValidationError):
        WorkspaceInstitutionalProfileUpdate(**{**base, "billing_email": "finance@example.com"})


def test_institutional_profile_schema_requires_at_least_one_profile_field():
    with pytest.raises(ValidationError):
        WorkspaceInstitutionalProfileUpdate(
            expected_version=0,
            change_reason="No profile field supplied",
        )


def test_institutional_profile_read_returns_empty_version_zero_for_new_workspace():
    workspace = SimpleNamespace(id=101)

    class FakeQuery:
        def __init__(self, row): self.row = row
        def filter(self, *_args, **_kwargs): return self
        def first(self): return self.row

    class FakeDb:
        def query(self, model):
            if model.__name__ == "Workspace": return FakeQuery(workspace)
            return FakeQuery(None)

    result = get_workspace_institutional_profile(FakeDb(), workspace_id=101)
    assert result["workspace_id"] == 101
    assert result["version"] == 0
    assert result["source"] == "unconfigured"
    assert result["profile"]["legal_entity_name"] is None


def test_institutional_profile_create_and_audit_are_atomic(monkeypatch):
    from app.services.workspace_settings_v2 import service

    now = datetime(2026, 11, 22, 6, 0, tzinfo=timezone.utc)
    workspace = SimpleNamespace(id=101)

    class FakeQuery:
        def __init__(self, db, model): self.db, self.model = db, model
        def filter(self, *_args, **_kwargs): return self
        def with_for_update(self): return self
        def first(self):
            return self.db.workspace if self.model.__name__ == "Workspace" else self.db.profile

    class FakeDb:
        def __init__(self):
            self.workspace = workspace
            self.profile = None
            self.commits = 0
            self.rollbacks = 0
            self.flushes = 0
        def query(self, model): return FakeQuery(self, model)
        def add(self, row): self.profile = row
        def flush(self): self.flushes += 1
        def commit(self): self.commits += 1
        def rollback(self): self.rollbacks += 1

    audit_events = []
    monkeypatch.setattr(service, "log_audit_event", lambda db, **kwargs: audit_events.append(kwargs))
    db = FakeDb()
    result = update_workspace_institutional_profile(
        db,
        workspace_id=101,
        actor_user_id=7,
        expected_version=0,
        updates={
            "legal_entity_name": "Example Capital Limited",
            "registration_jurisdiction": "Tanzania",
            "incorporation_date": date(2020, 4, 17),
        },
        change_reason="Record verified legal entity details",
    )
    assert result["version"] == 1
    assert result["profile"]["legal_entity_name"] == "Example Capital Limited"
    assert result["profile"]["incorporation_date"] == "2020-04-17"
    assert db.commits == 1
    assert db.rollbacks == 0
    assert db.flushes == 1
    assert len(audit_events) == 1
    assert audit_events[0]["commit"] is False
    assert audit_events[0]["event_type"] == "workspace.settings.institutional_profile.updated"
    assert audit_events[0]["metadata"]["configuration_group"] == "institutional_profile"
    assert audit_events[0]["old_state"]["legal_entity_name"] is None
    assert audit_events[0]["new_state"]["legal_entity_name"] == "Example Capital Limited"


def test_institutional_profile_rejects_stale_version_without_mutation():
    workspace = SimpleNamespace(id=101)
    profile = SimpleNamespace(
        workspace_id=101, version=3, legal_entity_name="Current Legal Name",
        legal_entity_type=None, registration_jurisdiction=None, registration_authority=None,
        registration_number=None, incorporation_date=None, institution_type=None,
        industry_sector=None, activity_description=None, brand_name=None, website_url=None,
        tagline=None, primary_brand_color=None, updated_at=datetime(2026, 11, 22, tzinfo=timezone.utc),
        updated_by_user_id=7,
    )
    class FakeQuery:
        def __init__(self, row): self.row=row
        def filter(self, *_args, **_kwargs): return self
        def with_for_update(self): return self
        def first(self): return self.row
    class FakeDb:
        commits=0
        def query(self, model): return FakeQuery(workspace if model.__name__ == "Workspace" else profile)
        def commit(self): self.commits += 1
    db=FakeDb()
    with pytest.raises(WorkspaceSettingsConflict):
        update_workspace_institutional_profile(
            db, workspace_id=101, actor_user_id=7, expected_version=2,
            updates={"legal_entity_name": "Stale Name"},
            change_reason="Update legal entity details",
        )
    assert profile.legal_entity_name == "Current Legal Name"
    assert db.commits == 0


def test_institutional_profile_capability_is_limited_to_institutional_governor():
    from app.services.authorization_v2.capabilities import IDENTITY_MANAGE, IDENTITY_READ
    from app.services.authorization_v2.policies import (
        V2_ROLE_INSTITUTIONAL_GOVERNOR, V2_ROLE_OBSERVER, capabilities_for_responsibilities,
    )
    governor = capabilities_for_responsibilities(frozenset({V2_ROLE_INSTITUTIONAL_GOVERNOR}))
    observer = capabilities_for_responsibilities(frozenset({V2_ROLE_OBSERVER}))
    assert IDENTITY_READ in governor
    assert IDENTITY_MANAGE in governor
    assert IDENTITY_READ not in observer
    assert IDENTITY_MANAGE not in observer


def test_institutional_profile_routes_require_identity_capabilities_and_settings_entitlement():
    route_path = Path(__file__).resolve().parents[1] / "app" / "api" / "routes" / "workspace_settings_v2.py"
    source = route_path.read_text(encoding="utf-8")
    get_start = source.index('@router.get("/workspaces/{workspace_id}/settings/v2/institutional-profile")')
    patch_start = source.index('@router.patch("/workspaces/{workspace_id}/settings/v2/institutional-profile")')
    get_route = source[get_start:patch_start]
    patch_route = source[patch_start:]
    assert "IDENTITY_READ" in get_route
    assert "require_v2_capability_and_optional_mapped_entitlement(" in get_route
    assert '"feature.administration.page.settings.access"' in get_route
    assert "IDENTITY_MANAGE" in patch_route
    assert "require_v2_capability_and_optional_mapped_entitlement(" in patch_route
    assert '"feature.administration.page.settings.access"' in patch_route


def test_institutional_profile_form_exposes_only_essential_brand_identity_fields():
    project_root = Path(__file__).resolve().parents[2]
    page_source = (
        project_root / "frontend" / "src" / "components" / "settings-v2"
        / "WorkspaceSettingsV2Page.tsx"
    ).read_text(encoding="utf-8")
    api_source = (
        project_root / "frontend" / "src" / "lib" / "workspace-settings-v2-api.ts"
    ).read_text(encoding="utf-8")

    assert 'label="Institutional category"' in page_source
    assert 'placeholder="e.g. Financial technology infrastructure provider"' in page_source
    assert "Brand identity" in page_source
    assert 'id="institutional-tagline"' not in page_source
    assert 'id="institutional-brand-color"' not in page_source

    assert '"tagline" | "primary_brand_color"' in api_source
    builder_start = api_source.index("export function buildWorkspaceInstitutionalProfileUpdate(")
    builder_end = api_source.index("export function getWorkspaceInstitutionalProfile(", builder_start)
    payload_builder = api_source[builder_start:builder_end]
    assert "tagline:" not in payload_builder
    assert "primary_brand_color:" not in payload_builder
    assert "institution_type: fields.institution_type" in payload_builder
    assert "brand_name: fields.brand_name" in payload_builder
    assert "website_url: fields.website_url" in payload_builder


def test_institutional_profile_legacy_brand_fields_remain_api_compatible():
    payload = WorkspaceInstitutionalProfileUpdate(
        expected_version=0,
        change_reason="Preserve legacy profile compatibility",
        brand_name="Trading Truth Layer",
        tagline="Legacy tagline",
        primary_brand_color="#0F172A",
    )
    assert payload.tagline == "Legacy tagline"
    assert payload.primary_brand_color == "#0F172A"


def test_institutional_profile_registration_fields_use_global_neutral_examples():
    project_root = Path(__file__).resolve().parents[2]
    page_source = (
        project_root / "frontend" / "src" / "components" / "settings-v2"
        / "WorkspaceSettingsV2Page.tsx"
    ).read_text(encoding="utf-8")

    assert 'placeholder="Country, state, province or territory of incorporation"' in page_source
    assert 'Examples: Singapore; United Kingdom; Delaware (United States); Germany; Tanzania.' in page_source
    assert 'placeholder="Official business or company registry"' in page_source
    assert 'ACRA (Singapore)' in page_source
    assert 'Companies House (UK)' in page_source
    assert 'Delaware Division of Corporations (US)' in page_source
    assert 'Handelsregister (Germany)' in page_source
    assert 'BRELA (Tanzania)' in page_source
    assert 'e.g. United Republic of Tanzania' not in page_source
    assert 'e.g. BRELA' not in page_source


def test_institutional_profile_registration_fields_remain_optional_free_text():
    project_root = Path(__file__).resolve().parents[2]
    page_source = (
        project_root / "frontend" / "src" / "components" / "settings-v2"
        / "WorkspaceSettingsV2Page.tsx"
    ).read_text(encoding="utf-8")

    jurisdiction_start = page_source.index('id="institutional-jurisdiction"')
    authority_start = page_source.index('id="institutional-authority"')
    registration_number_start = page_source.index('id="institutional-registration-number"')
    jurisdiction_field = page_source[jurisdiction_start:authority_start]
    authority_field = page_source[authority_start:registration_number_start]

    assert '<select' not in jurisdiction_field.lower()
    assert '<select' not in authority_field.lower()
    assert 'required' not in jurisdiction_field.lower()
    assert 'required' not in authority_field.lower()
    assert 'ProfileTextField' in jurisdiction_field
    assert 'ProfileTextField' in authority_field

