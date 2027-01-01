"""Application services for the institutional Workspace Settings V2 surface.

This module intentionally exposes only non-commercial workspace configuration.
Billing and entitlement state remain owned by their independent V2 domains.
"""
from __future__ import annotations

import json
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, desc, or_
from sqlalchemy.orm import Session

from app.models.audit_event import AuditEvent
from app.models.workspace import Workspace
from app.models.workspace_preferences import WorkspacePreferences
from app.models.workspace_institutional_profile_v2 import WorkspaceInstitutionalProfileV2
from app.models.notifications_v2 import WorkspaceNotificationPolicyV2
from app.services.audit_service import log_audit_event
from app.core.workspace_regional_preferences import (
    normalize_workspace_date_format,
    normalize_workspace_language,
)


class WorkspaceSettingsNotFound(LookupError):
    """The requested workspace does not exist or is not visible."""


class WorkspaceSettingsConflict(RuntimeError):
    """The workspace changed after the caller loaded its current version."""


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _parse_json_object(value: str | None) -> dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


_DATA_GOVERNANCE_AUDIT_ENTITY_TYPES = (
    "data_governance_classification",
    "data_governance_retention_policy",
    "data_governance_retention_submission",
    "data_governance_retention_decision",
)


def _workspace_settings_audit_event_filter():
    """Restrict the Settings register to workspace Settings and explicit DG events."""
    return or_(
        and_(
            AuditEvent.entity_type == "workspace",
            AuditEvent.event_type.like("workspace.settings.%"),
        ),
        and_(
            AuditEvent.entity_type.in_(_DATA_GOVERNANCE_AUDIT_ENTITY_TYPES),
            AuditEvent.event_type.like("workspace.settings.data_governance.%"),
        ),
    )


def _recent_settings_changes(
    db: Session,
    *,
    workspace_id: int,
    limit: int = 10,
) -> list[dict[str, Any]]:
    rows = (
        db.query(AuditEvent)
        .filter(
            AuditEvent.workspace_id == str(workspace_id),
            AuditEvent.provenance_scope == "WORKSPACE",
            _workspace_settings_audit_event_filter(),
        )
        .order_by(desc(AuditEvent.created_at))
        .limit(limit)
        .all()
    )
    result: list[dict[str, Any]] = []
    for row in rows:
        metadata = _parse_json_object(row.metadata_json)
        result.append({
            "event_id": int(row.id),
            "event_type": row.event_type,
            "actor_id": row.actor_id,
            "occurred_at": _iso(row.created_at),
            "old_state": _parse_json_object(row.old_state),
            "new_state": _parse_json_object(row.new_state),
            "change_reason": metadata.get("change_reason"),
            "configuration_group": metadata.get("configuration_group"),
        })
    return result


def get_workspace_settings_audit_page(
    db: Session,
    *,
    workspace_id: int,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """Return one bounded page of workspace Settings and Data Governance audit events.

    The query is restricted to the exact workspace and explicit Settings/Data
    Governance event families, uses deterministic newest-first ordering, and
    returns pagination metadata. Authorization and workspace RLS context must
    be established by the caller.
    """
    page_number = int(page)
    size = int(page_size)
    if page_number < 1:
        raise ValueError("Audit page must be at least 1.")
    if size < 1 or size > 100:
        raise ValueError("Audit page size must be between 1 and 100.")

    query = db.query(AuditEvent).filter(
        AuditEvent.workspace_id == str(workspace_id),
        AuditEvent.provenance_scope == "WORKSPACE",
        _workspace_settings_audit_event_filter(),
    )
    total_items = int(query.order_by(None).count())
    total_pages = (total_items + size - 1) // size
    resolved_page = min(page_number, max(total_pages, 1))
    rows = (
        query.order_by(desc(AuditEvent.created_at), desc(AuditEvent.id))
        .offset((resolved_page - 1) * size)
        .limit(size)
        .all()
    )

    items: list[dict[str, Any]] = []
    for row in rows:
        metadata = _parse_json_object(row.metadata_json)
        items.append({
            "event_id": int(row.id),
            "event_type": row.event_type,
            "actor_id": row.actor_id,
            "occurred_at": _iso(row.created_at),
            "old_state": _parse_json_object(row.old_state),
            "new_state": _parse_json_object(row.new_state),
            "change_reason": metadata.get("change_reason"),
            "configuration_group": metadata.get("configuration_group"),
        })

    return {
        "workspace_id": int(workspace_id),
        "items": items,
        "pagination": {
            "page": resolved_page,
            "page_size": size,
            "total_items": total_items,
            "total_pages": total_pages,
            "has_previous": resolved_page > 1,
            "has_next": resolved_page < total_pages,
        },
    }


INSTITUTIONAL_PROFILE_FIELDS = (
    "legal_entity_name", "legal_entity_type", "registration_jurisdiction",
    "registration_authority", "registration_number", "incorporation_date",
    "institution_type", "industry_sector", "activity_description",
    "brand_name", "website_url", "tagline", "primary_brand_color",
)


def _institutional_profile_has_values(profile: WorkspaceInstitutionalProfileV2 | None) -> bool:
    if profile is None:
        return False
    return any(
        getattr(profile, field, None) is not None
        and str(getattr(profile, field)).strip() != ""
        for field in INSTITUTIONAL_PROFILE_FIELDS
    )


def build_settings_overview(
    workspace: Workspace,
    preferences: WorkspacePreferences | None,
    *,
    can_manage_identity: bool,
    can_manage_regional_reporting: bool = False,
    can_read_audit: bool = False,
    can_read_institutional_profile: bool = False,
    can_manage_institutional_profile: bool = False,
    institutional_profile: WorkspaceInstitutionalProfileV2 | None = None,
    notification_policy_configured: bool = False,
    recent_changes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a strictly non-commercial Settings V2 overview response."""
    return {
        "contract_version": "2.0",
        "workspace": {
            "workspace_id": int(workspace.id),
            "name": workspace.name,
            "description": workspace.description,
            "created_at": _iso(workspace.created_at),
            "updated_at": _iso(workspace.updated_at),
        },
        "preferences": {
            "timezone": preferences.timezone if preferences else "UTC",
            "updated_at": _iso(getattr(preferences, "updated_at", None)) if preferences else None,
            "language": preferences.language if preferences else "English",
            "currency": preferences.currency if preferences else "USD",
            "date_format": preferences.date_format if preferences else "YYYY-MM-DD",
            "auto_refresh": bool(preferences.auto_refresh) if preferences else True,
            "auto_save": bool(preferences.auto_save) if preferences else True,
            "source": "workspace_preferences" if preferences else "system_defaults",
        },
        "permissions": {
            "manage_identity": bool(can_manage_identity),
            "manage_regional_reporting": bool(can_manage_regional_reporting),
            # Notifications policy writes use the existing WORKSPACE_SETTINGS_MANAGE
            # capability; expose a domain-specific presentation flag without
            # creating a second capability or weakening the route's backend gate.
            "manage_notifications": bool(can_manage_regional_reporting),
            "read_settings_audit": bool(can_read_audit),
            "read_institutional_profile": bool(can_read_institutional_profile),
            "manage_institutional_profile": bool(can_manage_institutional_profile),
        },
        "activity": {
            "settings_change_history_visible": bool(can_read_audit),
            "last_settings_change_at": (
                recent_changes[0].get("occurred_at")
                if can_read_audit and recent_changes
                else None
            ),
            "recent_changes": recent_changes if can_read_audit and recent_changes is not None else [],
        },
        # Implementation maturity is distinct from workspace-specific readiness.
        # Operational means the lifecycle control plane and fail-closed controls
        # are implemented. A workspace may still be BLOCKED or REVIEW_REQUIRED
        # for disposition until its own dependency evidence satisfies every gate.
        # The frontend consumes this server-owned map for all workspaces.
        "implementation_status": {
            "workspace_identity": "operational",
            "institutional_profile": "operational",
            "regional_reporting": "operational",
            "public_trust_preferences": "operational",
            "notifications": "operational",
            "data_governance": "operational",
            "workspace_lifecycle": "operational",
        },
        "configuration": {
            "workspace_identity": "configured" if str(workspace.name or "").strip() else "incomplete",
            "regional_reporting": "defaults_active" if preferences is None else "configured",
            "institutional_profile": (
                "configured" if _institutional_profile_has_values(institutional_profile) else "not_configured"
            ),
            "public_trust_preferences": "workspace_publication_and_verification_ceilings_default_deny_with_audited_updates",
            "notifications": "configured" if notification_policy_configured else "defaults_active",
            "data_governance": "retention_legal_hold_archival_and_controlled_disposition_fail_closed_no_source_adapter_enabled",
            "workspace_lifecycle": "controlled_operations_with_decommission_safety_gates",
        },
    }


def get_workspace_settings_overview(
    db: Session,
    *,
    workspace_id: int,
    can_manage_identity: bool,
    can_manage_regional_reporting: bool = False,
    can_read_audit: bool = False,
    can_read_institutional_profile: bool = False,
    can_manage_institutional_profile: bool = False,
) -> dict[str, Any]:
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise WorkspaceSettingsNotFound("Workspace not found.")

    preferences = (
        db.query(WorkspacePreferences)
        .filter(WorkspacePreferences.workspace_id == workspace_id)
        .first()
    )
    institutional_profile = (
        db.query(WorkspaceInstitutionalProfileV2)
        .filter(WorkspaceInstitutionalProfileV2.workspace_id == workspace_id)
        .first()
    )
    notification_policy = (
        db.query(WorkspaceNotificationPolicyV2)
        .filter(WorkspaceNotificationPolicyV2.workspace_id == workspace_id)
        .one_or_none()
    )
    recent_changes = (
        _recent_settings_changes(db, workspace_id=workspace_id)
        if can_read_audit
        else []
    )
    return build_settings_overview(
        workspace,
        preferences,
        can_manage_identity=can_manage_identity,
        can_manage_regional_reporting=can_manage_regional_reporting,
        can_read_audit=can_read_audit,
        can_read_institutional_profile=can_read_institutional_profile,
        can_manage_institutional_profile=can_manage_institutional_profile,
        institutional_profile=institutional_profile,
        notification_policy_configured=notification_policy is not None,
        recent_changes=recent_changes,
    )


def update_workspace_identity(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    expected_updated_at: str,
    can_read_audit: bool = False,
    can_manage_regional_reporting: bool = False,
    can_read_institutional_profile: bool = False,
    can_manage_institutional_profile: bool = False,
    change_reason: str,
    name: str | None = None,
    description: str | None = None,
    update_name: bool = False,
    update_description: bool = False,
) -> dict[str, Any]:
    """Update workspace identity and append its audit event atomically.

    The caller must already have passed the canonical V2 `identity.manage`
    capability dependency. The caller's request-scoped DB session carries the
    workspace RLS context established by `get_v2_workspace_authorization`.
    """
    query = db.query(Workspace).filter(Workspace.id == workspace_id)
    if hasattr(query, "with_for_update"):
        query = query.with_for_update()
    workspace = query.first()
    if workspace is None:
        raise WorkspaceSettingsNotFound("Workspace not found.")

    preferences = (
        db.query(WorkspacePreferences)
        .filter(WorkspacePreferences.workspace_id == workspace_id)
        .first()
    )

    current_version = _iso(workspace.updated_at)
    if expected_updated_at != current_version:
        raise WorkspaceSettingsConflict(
            "Workspace identity changed after it was loaded. Refresh and retry."
        )

    old_state = {
        "name": workspace.name,
        "description": workspace.description,
    }
    if update_name:
        normalized_name = str(name or "").strip()
        if not normalized_name:
            raise ValueError("Workspace name cannot be empty.")
        if len(normalized_name) > 200:
            raise ValueError("Workspace name exceeds 200 characters.")
        workspace.name = normalized_name

    if update_description:
        normalized_description = str(description or "").strip() or None
        if normalized_description is not None and len(normalized_description) > 1000:
            raise ValueError("Workspace description exceeds 1000 characters.")
        workspace.description = normalized_description

    new_state = {
        "name": workspace.name,
        "description": workspace.description,
    }
    if new_state == old_state:
        return get_workspace_settings_overview(
            db,
            workspace_id=workspace_id,
            can_manage_identity=True,
            can_manage_regional_reporting=can_manage_regional_reporting,
            can_read_audit=can_read_audit,
            can_read_institutional_profile=can_read_institutional_profile,
            can_manage_institutional_profile=can_manage_institutional_profile,
        )

    workspace.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        log_audit_event(
            db,
            event_type="workspace.settings.identity.updated",
            entity_type="workspace",
            entity_id=str(workspace.id),
            actor_id=str(actor_user_id),
            workspace_id=str(workspace.id),
            old_state=old_state,
            new_state=new_state,
            metadata={
                "settings_version": "2.0",
                "configuration_group": "workspace_identity",
                "change_reason": str(change_reason).strip(),
            },
            commit=False,
        )
        response = get_workspace_settings_overview(
            db,
            workspace_id=workspace_id,
            can_manage_identity=True,
            can_manage_regional_reporting=can_manage_regional_reporting,
            can_read_audit=can_read_audit,
            can_read_institutional_profile=can_read_institutional_profile,
            can_manage_institutional_profile=can_manage_institutional_profile,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    # Return the primitive response prepared before commit. Workspace RLS
    # context may be transaction-local and therefore reset by db.commit().
    return response


_TIMEZONE_ALIASES = {
    "UTC": "UTC",
    "ETC/UTC": "UTC",
    "GMT": "Etc/GMT",
    "ETC/GMT": "Etc/GMT",
}


def normalize_workspace_timezone(value: str) -> str:
    """Validate an IANA timezone without changing source/event timestamps.

    GMT is stored as Etc/GMT so the selected GMT label has an explicit,
    canonical IANA identifier. UTC remains the default for new workspaces.
    """
    candidate = str(value or "").strip()
    if not candidate or len(candidate) > 128:
        raise ValueError("A valid IANA workspace timezone is required.")
    candidate = _TIMEZONE_ALIASES.get(candidate.upper(), candidate)
    try:
        ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ValueError(f"Unsupported IANA timezone: {value!r}.") from exc
    return candidate


def get_workspace_time_context(db: Session, *, workspace_id: int) -> dict[str, Any]:
    """Return the minimal workspace time context for authenticated members."""
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise WorkspaceSettingsNotFound("Workspace not found.")
    preferences = (
        db.query(WorkspacePreferences)
        .filter(WorkspacePreferences.workspace_id == workspace_id)
        .first()
    )
    raw_timezone = preferences.timezone if preferences else "UTC"
    timezone_name = normalize_workspace_timezone(raw_timezone)
    language = (getattr(preferences, "language", None) or "English") if preferences else "English"
    date_format = (getattr(preferences, "date_format", None) or "YYYY-MM-DD") if preferences else "YYYY-MM-DD"
    return {
        "workspace_id": int(workspace_id),
        "timezone": timezone_name,
        "language": language,
        "date_format": date_format,
        "currency": getattr(preferences, "currency", None) or "USD",
        "preferences_updated_at": _iso(getattr(preferences, "updated_at", None)) if preferences else None,
        "source": "workspace_preferences" if preferences else "system_defaults",
    }


def update_workspace_regional_preferences(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    expected_preferences_updated_at: str | None,
    timezone_name: str | None = None,
    language: str | None = None,
    date_format: str | None = None,
    currency: str | None = None,
    change_reason: str,
    can_read_audit: bool = False,
    can_manage_identity: bool = False,
    can_read_institutional_profile: bool = False,
    can_manage_institutional_profile: bool = False,
) -> dict[str, Any]:
    """Atomically persist workspace presentation preferences and their audit event.

    Timezone changes affect display only. Language/locale and date-format changes
    affect presentation conventions only. Reporting currency selects the monetary
    reporting denomination supplied to CNS V2 consumers for derived views.
    This update does not run normalization, rewrite source amounts, or alter
    existing evidence/normalization snapshots or source timestamps.
    """
    requested_values: dict[str, str] = {}
    if timezone_name is not None:
        requested_values["timezone"] = normalize_workspace_timezone(timezone_name)
    if language is not None:
        requested_values["language"] = normalize_workspace_language(language)
    if date_format is not None:
        requested_values["date_format"] = normalize_workspace_date_format(date_format)
    if currency is not None:
        if (
            not isinstance(currency, str)
            or len(currency.strip()) != 3
            or not currency.strip().isascii()
            or not currency.strip().isalpha()
        ):
            raise ValueError("Reporting currency must be a three-letter ASCII currency code.")
        requested_values["currency"] = currency.strip().upper()
    if not requested_values:
        raise ValueError("At least one regional preference must be supplied.")
    if len(str(change_reason or "").strip()) < 5:
        raise ValueError("A substantive reason for the regional settings change is required.")

    workspace_query = db.query(Workspace).filter(Workspace.id == workspace_id)
    if hasattr(workspace_query, "with_for_update"):
        workspace_query = workspace_query.with_for_update()
    workspace = workspace_query.first()
    if workspace is None:
        raise WorkspaceSettingsNotFound("Workspace not found.")

    preferences = (
        db.query(WorkspacePreferences)
        .filter(WorkspacePreferences.workspace_id == workspace_id)
        .first()
    )
    current_updated_at = _iso(getattr(preferences, "updated_at", None)) if preferences else None
    if expected_preferences_updated_at != current_updated_at:
        raise WorkspaceSettingsConflict(
            "Regional preferences changed after they were loaded. Refresh and retry."
        )

    previous_values = {
        "timezone": normalize_workspace_timezone(getattr(preferences, "timezone", None) or "UTC"),
        "language": getattr(preferences, "language", None) or "English",
        "date_format": getattr(preferences, "date_format", None) or "YYYY-MM-DD",
        "currency": getattr(preferences, "currency", None) or "USD",
    }
    next_values = dict(previous_values)
    next_values.update(requested_values)
    changed_fields = [
        field for field in ("timezone", "language", "date_format", "currency")
        if next_values[field] != previous_values[field]
    ]
    if not changed_fields:
        return get_workspace_settings_overview(
            db,
            workspace_id=workspace_id,
            can_manage_identity=can_manage_identity,
            can_manage_regional_reporting=True,
            can_read_audit=can_read_audit,
            can_read_institutional_profile=can_read_institutional_profile,
            can_manage_institutional_profile=can_manage_institutional_profile,
        )

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        if preferences is None:
            preferences = WorkspacePreferences(
                workspace_id=workspace_id,
                timezone=next_values["timezone"],
                language=next_values["language"],
                currency=next_values["currency"],
                date_format=next_values["date_format"],
                auto_refresh=True,
                auto_save=True,
                created_at=now,
                updated_at=now,
            )
            db.add(preferences)
        else:
            for field in changed_fields:
                setattr(preferences, field, next_values[field])
            preferences.updated_at = now
        db.flush()
        log_audit_event(
            db,
            event_type="workspace.settings.regional.updated",
            entity_type="workspace",
            entity_id=str(workspace.id),
            actor_id=str(actor_user_id),
            workspace_id=str(workspace.id),
            old_state={field: previous_values[field] for field in changed_fields},
            new_state={field: next_values[field] for field in changed_fields},
            metadata={
                "configuration_group": "regional_reporting",
                "change_reason": str(change_reason).strip(),
                "changed_fields": sorted(changed_fields),
                "presentation_preferences_only": "currency" not in changed_fields,
                "reporting_currency_changed": "currency" in changed_fields,
                "display_timezone_only": changed_fields == ["timezone"],
            },
            commit=False,
        )
        response = get_workspace_settings_overview(
            db,
            workspace_id=workspace_id,
            can_manage_identity=can_manage_identity,
            can_manage_regional_reporting=True,
            can_read_audit=can_read_audit,
            can_read_institutional_profile=can_read_institutional_profile,
            can_manage_institutional_profile=can_manage_institutional_profile,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return response


def _profile_field_value(value: Any) -> Any:
    if hasattr(value, "isoformat") and not isinstance(value, str):
        try:
            return value.isoformat()
        except (TypeError, ValueError):
            pass
    return value


def _serialize_institutional_profile(
    profile: WorkspaceInstitutionalProfileV2 | None,
    *,
    workspace_id: int,
) -> dict[str, Any]:
    values = {
        field: _profile_field_value(getattr(profile, field, None)) if profile is not None else None
        for field in INSTITUTIONAL_PROFILE_FIELDS
    }
    return {
        "workspace_id": int(workspace_id),
        "profile": values,
        "version": int(profile.version) if profile is not None else 0,
        "updated_at": _iso(getattr(profile, "updated_at", None)) if profile is not None else None,
        "updated_by_user_id": (
            int(profile.updated_by_user_id)
            if profile is not None and profile.updated_by_user_id is not None
            else None
        ),
        "source": (
            "workspace_institutional_profiles_v2"
            if _institutional_profile_has_values(profile)
            else "unconfigured"
        ),
    }


def get_workspace_institutional_profile(
    db: Session,
    *,
    workspace_id: int,
) -> dict[str, Any]:
    """Read the current workspace's institutional profile or an empty version-zero profile."""
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise WorkspaceSettingsNotFound("Workspace not found.")
    profile = (
        db.query(WorkspaceInstitutionalProfileV2)
        .filter(WorkspaceInstitutionalProfileV2.workspace_id == workspace_id)
        .first()
    )
    return _serialize_institutional_profile(profile, workspace_id=workspace_id)


def update_workspace_institutional_profile(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    expected_version: int,
    updates: dict[str, Any],
    change_reason: str,
) -> dict[str, Any]:
    """Persist an institutional profile update and its audit event atomically.

    The route must enforce IDENTITY_MANAGE and the Settings mapped entitlement.
    Request-scoped RLS context is established by the shared V2 authorization dependency.
    The workspace row is locked before the profile row so initial creation is serialized.
    """
    if len(str(change_reason or "").strip()) < 5:
        raise ValueError("A substantive reason for the institutional profile change is required.")
    if not isinstance(updates, dict) or not updates:
        raise ValueError("At least one institutional profile field must be supplied.")
    unknown = set(updates) - set(INSTITUTIONAL_PROFILE_FIELDS)
    if unknown:
        raise ValueError("Unsupported institutional profile field(s): " + ", ".join(sorted(unknown)))

    normalized_updates: dict[str, Any] = {}
    for field, value in updates.items():
        if value is None:
            normalized_updates[field] = None
            continue
        if field == "incorporation_date":
            from datetime import date
            if isinstance(value, datetime):
                normalized_updates[field] = value.date()
            elif isinstance(value, date):
                normalized_updates[field] = value
            elif isinstance(value, str):
                try:
                    normalized_updates[field] = date.fromisoformat(value)
                except ValueError as exc:
                    raise ValueError("Incorporation date must use YYYY-MM-DD.") from exc
            else:
                raise ValueError("Incorporation date must use YYYY-MM-DD or null.")
        else:
            if not isinstance(value, str):
                raise ValueError(f"{field} must be text or null.")
            normalized_updates[field] = value.strip() or None

    workspace_query = db.query(Workspace).filter(Workspace.id == workspace_id)
    if hasattr(workspace_query, "with_for_update"):
        workspace_query = workspace_query.with_for_update()
    workspace = workspace_query.first()
    if workspace is None:
        raise WorkspaceSettingsNotFound("Workspace not found.")

    profile_query = db.query(WorkspaceInstitutionalProfileV2).filter(
        WorkspaceInstitutionalProfileV2.workspace_id == workspace_id
    )
    if hasattr(profile_query, "with_for_update"):
        profile_query = profile_query.with_for_update()
    profile = profile_query.first()
    current_version = int(profile.version) if profile is not None else 0
    if int(expected_version) != current_version:
        raise WorkspaceSettingsConflict(
            "Institutional profile changed after it was loaded. Refresh and retry."
        )

    old_state = {
        field: _profile_field_value(getattr(profile, field, None)) if profile is not None else None
        for field in INSTITUTIONAL_PROFILE_FIELDS
    }
    new_state = dict(old_state)
    new_state.update({field: _profile_field_value(value) for field, value in normalized_updates.items()})

    if profile is None and not any(value is not None and str(value).strip() for value in new_state.values()):
        raise ValueError("At least one institutional profile value is required when creating the profile.")
    if new_state == old_state:
        return _serialize_institutional_profile(profile, workspace_id=workspace_id)

    now = datetime.now(timezone.utc)
    try:
        if profile is None:
            profile = WorkspaceInstitutionalProfileV2(
                workspace_id=workspace_id,
                version=1,
                updated_by_user_id=actor_user_id,
                created_at=now,
                updated_at=now,
                **normalized_updates,
            )
            db.add(profile)
        else:
            for field, value in normalized_updates.items():
                setattr(profile, field, value)
            profile.version = current_version + 1
            profile.updated_by_user_id = actor_user_id
            profile.updated_at = now

        db.flush()
        log_audit_event(
            db,
            event_type="workspace.settings.institutional_profile.updated",
            entity_type="workspace",
            entity_id=str(workspace.id),
            actor_id=str(actor_user_id),
            workspace_id=str(workspace.id),
            old_state=old_state,
            new_state=new_state,
            metadata={
                "settings_version": "2.0",
                "configuration_group": "institutional_profile",
                "change_reason": str(change_reason).strip(),
                "profile_version": int(profile.version),
                "updated_fields": sorted(
                    field for field in normalized_updates
                    if old_state.get(field) != new_state.get(field)
                ),
            },
            commit=False,
        )
        response = _serialize_institutional_profile(profile, workspace_id=workspace_id)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return response



_PUBLIC_TRUST_PREFERENCE_API_FIELDS = {
    "ptl_public_profile_publication_enabled": "public_profile_publication_enabled",
    "ptl_public_report_publication_enabled": "public_report_publication_enabled",
    "ptl_recipient_file_distribution_enabled": "recipient_file_distribution_enabled",
    "ptl_public_artifact_verification_enabled": "public_artifact_verification_enabled",
}


def _serialize_public_trust_preferences(preferences: WorkspacePreferences | None, *, workspace_id: int) -> dict[str, Any]:
    return {
        "workspace_id": int(workspace_id),
        "preferences": {
            api_field: bool(getattr(preferences, db_field, False)) if preferences is not None else False
            for db_field, api_field in _PUBLIC_TRUST_PREFERENCE_API_FIELDS.items()
        },
        "updated_at": _iso(getattr(preferences, "updated_at", None)) if preferences is not None else None,
        "source": "workspace_preferences" if preferences is not None else "safe_system_defaults",
        "safety_controls": {
            "independent_publication_approval_required": True,
            "immutable_disclosure_snapshot_required": True,
            "automatic_publication_enabled": False,
        },
    }


def get_workspace_public_trust_preferences(db: Session, *, workspace_id: int) -> dict[str, Any]:
    """Read workspace-specific PTL ceilings without inserting a preferences row."""
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if workspace is None:
        raise WorkspaceSettingsNotFound("Workspace not found.")
    preferences = db.query(WorkspacePreferences).filter(
        WorkspacePreferences.workspace_id == workspace_id
    ).first()
    return _serialize_public_trust_preferences(preferences, workspace_id=workspace_id)


def update_workspace_public_trust_preferences(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    expected_preferences_updated_at: str | None,
    updates: dict[str, bool],
    change_reason: str,
) -> dict[str, Any]:
    """Atomically save PTL workspace ceilings and their immutable audit event."""
    normalized: dict[str, bool] = {}
    for api_field, value in updates.items():
        db_field = next((key for key, name in _PUBLIC_TRUST_PREFERENCE_API_FIELDS.items() if name == api_field), None)
        if db_field is None:
            raise ValueError(f"Unsupported Public Trust preference: {api_field}.")
        if not isinstance(value, bool):
            raise ValueError(f"Public Trust preference {api_field} must be a boolean.")
        normalized[db_field] = value
    if not normalized:
        raise ValueError("At least one Public Trust preference must be supplied.")
    reason = str(change_reason or "").strip()
    if len(reason) < 5:
        raise ValueError("A substantive reason for the Public Trust settings change is required.")

    workspace_query = db.query(Workspace).filter(Workspace.id == workspace_id)
    if hasattr(workspace_query, "with_for_update"):
        workspace_query = workspace_query.with_for_update()
    workspace = workspace_query.first()
    if workspace is None:
        raise WorkspaceSettingsNotFound("Workspace not found.")

    preferences_query = db.query(WorkspacePreferences).filter(WorkspacePreferences.workspace_id == workspace_id)
    if hasattr(preferences_query, "with_for_update"):
        preferences_query = preferences_query.with_for_update()
    preferences = preferences_query.first()
    current_updated_at = _iso(getattr(preferences, "updated_at", None)) if preferences is not None else None
    if expected_preferences_updated_at != current_updated_at:
        raise WorkspaceSettingsConflict("Public Trust preferences changed after they were loaded. Refresh and retry.")

    old_state = {
        api_field: bool(getattr(preferences, db_field, False)) if preferences is not None else False
        for db_field, api_field in _PUBLIC_TRUST_PREFERENCE_API_FIELDS.items()
    }
    new_state = dict(old_state)
    for db_field, value in normalized.items():
        new_state[_PUBLIC_TRUST_PREFERENCE_API_FIELDS[db_field]] = value
    changed_fields = [field for field in new_state if new_state[field] != old_state[field]]
    if not changed_fields:
        return _serialize_public_trust_preferences(preferences, workspace_id=workspace_id)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        if preferences is None:
            preferences = WorkspacePreferences(
                workspace_id=workspace_id, timezone="UTC", language="English", currency="USD",
                date_format="YYYY-MM-DD", auto_refresh=True, auto_save=True,
                created_at=now, updated_at=now, **normalized,
            )
            db.add(preferences)
        else:
            for field, value in normalized.items():
                setattr(preferences, field, value)
            preferences.updated_at = now
        db.flush()
        log_audit_event(
            db,
            event_type="workspace.settings.public_trust_preferences.updated",
            entity_type="workspace",
            entity_id=str(workspace.id),
            actor_id=str(actor_user_id),
            workspace_id=str(workspace.id),
            old_state={field: old_state[field] for field in changed_fields},
            new_state={field: new_state[field] for field in changed_fields},
            metadata={
                "configuration_group": "public_trust_preferences",
                "change_reason": reason,
                "changed_fields": sorted(changed_fields),
                "independent_publication_approval_required": True,
                "immutable_disclosure_snapshot_required": True,
                "automatic_publication_enabled": False,
            },
            commit=False,
        )
        result = _serialize_public_trust_preferences(preferences, workspace_id=workspace_id)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return result
