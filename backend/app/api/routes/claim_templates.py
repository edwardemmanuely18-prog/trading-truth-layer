from __future__ import annotations

import ast
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.authorization_deps import require_workspace_context
from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.claim_schema_preset import ClaimSchemaPreset
from app.models.user import User
from app.services.authorization.engine.authorization_service import AuthorizationService
from app.services.authorization.registry.capability_catalog import REPORT_READ
from app.services.entitlements import enforce_workspace_page_access


router = APIRouter(
    prefix="/claim-templates",
    tags=["Claim Templates"],
)


BLUEPRINT_PREFIX = "UCS_V2_BLUEPRINT:"
LEGACY_BLUEPRINT_PREFIXES = (
    "TTL_UCS_V2_BLUEPRINT:",
)


def _clean_optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _clean_required_text(value: Any, field_name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{field_name} is required.",
        )
    return text


def _parse_jsonish_list(value: Any) -> list[Any]:
    """
    Read both proper JSON and the historical Python-list representation used by
    the original claim-template route.
    """
    if value is None:
        return []

    if isinstance(value, list):
        return value

    if isinstance(value, tuple):
        return list(value)

    if not isinstance(value, str):
        return []

    raw = value.strip()
    if not raw:
        return []

    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        pass

    try:
        parsed = ast.literal_eval(raw)
        return list(parsed) if isinstance(parsed, (list, tuple)) else []
    except (ValueError, SyntaxError):
        return []


def _serialize_blueprint_in_notes(
    methodology_notes: str,
    blueprint: dict[str, Any] | None,
) -> str:
    """
    Preserve the existing ClaimSchemaPreset schema while giving the template
    system a canonical structured blueprint channel.

    The model currently exposes methodology_notes but does not expose a
    dedicated blueprint JSON column. The prefix is intentionally versioned so
    future schema migration can extract the structured payload without changing
    the stored template contract today.
    """
    base = str(methodology_notes or "").strip()

    if not blueprint:
        return base

    encoded = json.dumps(
        blueprint,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    marker = f"{BLUEPRINT_PREFIX}{encoded}"

    if BLUEPRINT_PREFIX in base:
        # Replace the existing structured envelope rather than accumulating
        # multiple competing blueprint records in one text field.
        before = base.split(BLUEPRINT_PREFIX, 1)[0].rstrip()
        return f"{before}\n{marker}".strip()

    if not base:
        return marker

    return f"{base}\n\n{marker}"


def _extract_blueprint(
    methodology_notes: Any,
) -> dict[str, Any] | None:
    if not isinstance(methodology_notes, str):
        return None

    prefixes = (
        BLUEPRINT_PREFIX,
        *LEGACY_BLUEPRINT_PREFIXES,
    )

    for prefix in prefixes:
        prefix_index = methodology_notes.find(prefix)

        if prefix_index < 0:
            continue

        raw = methodology_notes[
            prefix_index + len(prefix):
        ].strip()

        if not raw:
            continue

        # Canonical storage places the blueprint JSON after the
        # versioned prefix. Parse the first line first so legacy
        # methodology text after the JSON does not invalidate it.
        first_line = raw.split("\n", 1)[0].strip()

        if first_line:
            try:
                parsed = json.loads(first_line)

                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass

        # Defensive compatibility with a compact single-line JSON
        # envelope or historical records that contain no newline.
        try:
            parsed = json.loads(raw)

            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    return None


def _methodology_notes_without_blueprint(
    methodology_notes: str,
) -> str:
    text = str(methodology_notes or "").strip()

    positions = [
        text.find(BLUEPRINT_PREFIX),
        *[
            text.find(prefix)
            for prefix in LEGACY_BLUEPRINT_PREFIXES
        ],
    ]

    positions = [
        position
        for position in positions
        if position >= 0
    ]

    if not positions:
        return text

    return text[: min(positions)].rstrip()


def _preset_to_dict(preset: ClaimSchemaPreset) -> dict[str, Any]:
    methodology_notes = getattr(preset, "methodology_notes", "") or ""
    blueprint = _extract_blueprint(methodology_notes)

    included_member_ids = _parse_jsonish_list(
        getattr(preset, "included_member_ids_json", None)
    )
    included_symbols = _parse_jsonish_list(
        getattr(preset, "included_symbols_json", None)
    )

    return {
        "id": getattr(preset, "id", None),
        "workspace_id": getattr(preset, "workspace_id", None),
        "name": getattr(preset, "name", None),
        "description": getattr(preset, "description", None),
        "template_type": getattr(preset, "preset_type", None),
        "preset_type": getattr(preset, "preset_type", None),
        "included_member_ids_json": included_member_ids,
        "included_symbols_json": included_symbols,
        "excluded_trade_ids_json": (
            blueprint.get("scope", {}).get("excluded_trade_ids", [])
            if isinstance(blueprint, dict)
            else []
        ),
        "methodology_notes": _methodology_notes_without_blueprint(
            methodology_notes,
        ),
        "visibility": getattr(preset, "default_visibility", None),
        "default_visibility": getattr(preset, "default_visibility", None),
        "active": bool(getattr(preset, "is_active", False)),
        "is_active": bool(getattr(preset, "is_active", False)),
        "is_system": bool(getattr(preset, "is_system", False)),
        "blueprint": blueprint,
        "created_at": getattr(preset, "created_at", None),
        "updated_at": getattr(preset, "updated_at", None),
    }


class CreateTemplateRequest(BaseModel):
    # Accept both snake_case and the camelCase form used by some browser-side
    # builder code. This prevents a harmless transport naming mismatch from
    # becoming a generic "Field required" failure.
    workspace_id: int | None = None
    workspaceId: int | None = None

    name: str | None = None
    template_name: str | None = None
    templateName: str | None = None

    description: str | None = None
    template_type: str | None = "custom"
    templateType: str | None = None

    included_member_ids_json: list[int] = Field(default_factory=list)
    includedMemberIdsJson: list[int] = Field(default_factory=list)

    included_symbols_json: list[str] = Field(default_factory=list)
    includedSymbolsJson: list[str] = Field(default_factory=list)

    excluded_trade_ids_json: list[int] = Field(default_factory=list)
    excludedTradeIdsJson: list[int] = Field(default_factory=list)

    methodology_notes: str = ""
    methodologyNotes: str | None = None

    visibility: str | None = "private"
    default_visibility: str | None = None
    defaultVisibility: str | None = None

    active: bool = True

    # Structured blueprint supplied by the upgraded Templates page.
    blueprint: dict[str, Any] | None = None
    claim_blueprint: dict[str, Any] | None = None
    claimBlueprint: dict[str, Any] | None = None

    def resolved_workspace_id(self) -> int:
        candidate = self.workspace_id or self.workspaceId
        if candidate is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="workspace_id is required.",
            )
        if int(candidate) < 1:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="workspace_id must be a positive integer.",
            )
        return int(candidate)

    def resolved_name(self) -> str:
        return _clean_required_text(
            self.name or self.template_name or self.templateName,
            "name",
        )

    def resolved_template_type(self) -> str:
        return _clean_required_text(
            self.template_type or self.templateType or "custom",
            "template_type",
        ).lower()

    def resolved_member_ids(self) -> list[int]:
        return list(
            self.included_member_ids_json
            or self.includedMemberIdsJson
            or []
        )

    def resolved_symbols(self) -> list[str]:
        return [
            str(symbol).strip()
            for symbol in (
                self.included_symbols_json
                or self.includedSymbolsJson
                or []
            )
            if str(symbol).strip()
        ]

    def resolved_excluded_trade_ids(self) -> list[int]:
        return list(
            self.excluded_trade_ids_json
            or self.excludedTradeIdsJson
            or []
        )

    def resolved_methodology_notes(self) -> str:
        return str(
            self.methodology_notes
            or self.methodologyNotes
            or ""
        ).strip()

    def resolved_visibility(self) -> str:
        return _clean_required_text(
            self.visibility
            or self.default_visibility
            or self.defaultVisibility
            or "private",
            "visibility",
        ).lower()

    def resolved_blueprint(self) -> dict[str, Any] | None:
        blueprint = (
            self.blueprint
            or self.claim_blueprint
            or self.claimBlueprint
        )
        return dict(blueprint) if isinstance(blueprint, dict) else None


class UpdateTemplateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    template_type: str | None = None
    methodology_notes: str | None = None
    visibility: str | None = None
    active: bool | None = None
    included_member_ids_json: list[int] | None = None
    included_symbols_json: list[str] | None = None
    excluded_trade_ids_json: list[int] | None = None
    blueprint: dict[str, Any] | None = None
    claim_blueprint: dict[str, Any] | None = None


@router.post("")
def create_template(
    payload: CreateTemplateRequest,
    workspace_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    context=Depends(require_workspace_context("claim_templates")),
):
    del current_user  # Authorization is handled by the workspace context/capability layer.

    AuthorizationService.require_capability(
        context.access,
        REPORT_READ,
    )

    # The workspace-context dependency resolves workspace scope from the
    # request query/path context, not from a JSON body field. Keep accepting
    # workspace_id in the body for backward compatibility, but require the
    # request-level workspace scope for authorization.
    request_workspace_id = int(workspace_id) if workspace_id is not None else None
    body_workspace_id = payload.resolved_workspace_id()

    if request_workspace_id is None:
        request_workspace_id = body_workspace_id

    if request_workspace_id != body_workspace_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="workspace_id in the request query must match workspace_id in the template payload.",
        )

    workspace_id = request_workspace_id

    enforce_workspace_page_access(
        workspace_id=workspace_id,
        db=db,
        page="claim_templates",
        action="create Claim Template",
    )

    name = payload.resolved_name()
    template_type = payload.resolved_template_type()
    methodology_notes = payload.resolved_methodology_notes()
    visibility = payload.resolved_visibility()
    member_ids = payload.resolved_member_ids()
    symbols = payload.resolved_symbols()
    excluded_trade_ids = payload.resolved_excluded_trade_ids()
    blueprint = payload.resolved_blueprint()

    # Always preserve the scope fields inside the structured blueprint envelope
    # when they are supplied through the legacy top-level request fields.
    if blueprint is None:
        blueprint = {}

    scope = blueprint.get("scope")
    if not isinstance(scope, dict):
        scope = {}

    if member_ids:
        scope["included_member_ids"] = member_ids
    if symbols:
        scope["included_symbols"] = symbols
    if excluded_trade_ids:
        scope["excluded_trade_ids"] = excluded_trade_ids

    blueprint["scope"] = scope

    preset = ClaimSchemaPreset(
        workspace_id=workspace_id,
        name=name,
        description=_clean_optional_text(payload.description),
        preset_type=template_type,
        included_member_ids_json=json.dumps(member_ids),
        included_symbols_json=json.dumps(symbols),
        methodology_notes=_serialize_blueprint_in_notes(
            methodology_notes,
            blueprint if blueprint else None,
        ),
        default_visibility=visibility,
        is_system=False,
        is_active=bool(payload.active),
    )

    db.add(preset)
    db.commit()
    db.refresh(preset)

    response = _preset_to_dict(preset)
    response["status"] = "created"
    return response


@router.get("/workspace/{workspace_id}")
def list_templates(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    context=Depends(require_workspace_context("claim_templates")),
):
    del current_user

    AuthorizationService.require_capability(
        context.access,
        REPORT_READ,
    )

    if workspace_id < 1:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="workspace_id must be a positive integer.",
        )

    enforce_workspace_page_access(
        workspace_id=workspace_id,
        db=db,
        page="claim_templates",
        action="access Claim Templates",
    )

    templates = (
        db.query(ClaimSchemaPreset)
        .filter(
            (ClaimSchemaPreset.workspace_id == workspace_id)
            | (ClaimSchemaPreset.is_system.is_(True))
        )
        .order_by(
            ClaimSchemaPreset.is_system.desc(),
            ClaimSchemaPreset.name.asc(),
            ClaimSchemaPreset.id.asc(),
        )
        .all()
    )

    return [_preset_to_dict(template) for template in templates]


@router.get("/{template_id}")
def get_template(
    template_id: int,
    workspace_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    context=Depends(require_workspace_context("claim_templates")),
):
    del current_user

    AuthorizationService.require_capability(
        context.access,
        REPORT_READ,
    )

    preset = (
        db.query(ClaimSchemaPreset)
        .filter(ClaimSchemaPreset.id == template_id)
        .first()
    )

    if preset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim template not found.",
        )

    preset_workspace_id = getattr(preset, "workspace_id", None)
    is_system = bool(getattr(preset, "is_system", False))

    if not is_system:
        target_workspace_id = workspace_id or preset_workspace_id
        if target_workspace_id is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The claim template has no workspace scope.",
            )

        enforce_workspace_page_access(
            workspace_id=int(target_workspace_id),
            db=db,
            page="claim_templates",
            action="access Claim Template",
        )

        if workspace_id is not None and int(workspace_id) != int(preset_workspace_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Claim template not found in the requested workspace.",
            )
    elif workspace_id is not None:
        enforce_workspace_page_access(
            workspace_id=int(workspace_id),
            db=db,
            page="claim_templates",
            action="access Claim Template",
        )

    return _preset_to_dict(preset)


@router.put("/{template_id}")
def update_template(
    template_id: int,
    payload: UpdateTemplateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    context=Depends(require_workspace_context("claim_templates")),
):
    del current_user

    AuthorizationService.require_capability(
        context.access,
        REPORT_READ,
    )

    preset = (
        db.query(ClaimSchemaPreset)
        .filter(ClaimSchemaPreset.id == template_id)
        .first()
    )

    if preset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim template not found.",
        )

    if bool(getattr(preset, "is_system", False)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="System claim templates are read-only.",
        )

    preset_workspace_id = getattr(preset, "workspace_id", None)
    if preset_workspace_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The claim template has no workspace scope.",
        )

    enforce_workspace_page_access(
        workspace_id=int(preset_workspace_id),
        db=db,
        page="claim_templates",
        action="update Claim Template",
    )

    if payload.name is not None:
        preset.name = _clean_required_text(payload.name, "name")

    if payload.description is not None:
        preset.description = _clean_optional_text(payload.description)

    if payload.template_type is not None:
        preset.preset_type = _clean_required_text(
            payload.template_type,
            "template_type",
        ).lower()

    if payload.visibility is not None:
        preset.default_visibility = _clean_required_text(
            payload.visibility,
            "visibility",
        ).lower()

    if payload.active is not None:
        preset.is_active = bool(payload.active)

    if payload.included_member_ids_json is not None:
        preset.included_member_ids_json = json.dumps(
            payload.included_member_ids_json
        )

    if payload.included_symbols_json is not None:
        preset.included_symbols_json = json.dumps(
            [
                str(item).strip()
                for item in payload.included_symbols_json
                if str(item).strip()
            ]
        )

    existing_blueprint = _extract_blueprint(
        getattr(preset, "methodology_notes", "") or ""
    ) or {}

    if payload.excluded_trade_ids_json is not None:
        existing_scope = existing_blueprint.get("scope")
        if not isinstance(existing_scope, dict):
            existing_scope = {}
        existing_scope["excluded_trade_ids"] = payload.excluded_trade_ids_json
        existing_blueprint["scope"] = existing_scope

    incoming_blueprint = payload.blueprint or payload.claim_blueprint
    if incoming_blueprint is not None:
        existing_blueprint = dict(incoming_blueprint)

    if payload.methodology_notes is not None:
        methodology_notes = payload.methodology_notes.strip()
    else:
        methodology_notes = (
            getattr(preset, "methodology_notes", "") or ""
        ).split(BLUEPRINT_PREFIX, 1)[0].strip()

    preset.methodology_notes = _serialize_blueprint_in_notes(
        methodology_notes,
        existing_blueprint if existing_blueprint else None,
    )

    db.commit()
    db.refresh(preset)

    return {
        **_preset_to_dict(preset),
        "status": "updated",
    }


@router.delete("/{template_id}")
def delete_template(
    template_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    context=Depends(require_workspace_context("claim_templates")),
):
    del current_user

    AuthorizationService.require_capability(
        context.access,
        REPORT_READ,
    )

    preset = (
        db.query(ClaimSchemaPreset)
        .filter(ClaimSchemaPreset.id == template_id)
        .first()
    )

    if preset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Claim template not found.",
        )

    if bool(getattr(preset, "is_system", False)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="System claim templates are read-only.",
        )

    preset_workspace_id = getattr(preset, "workspace_id", None)
    if preset_workspace_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The claim template has no workspace scope.",
        )

    enforce_workspace_page_access(
        workspace_id=int(preset_workspace_id),
        db=db,
        page="claim_templates",
        action="delete Claim Template",
    )

    db.delete(preset)
    db.commit()

    return {
        "id": template_id,
        "status": "deleted",
    }
