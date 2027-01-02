"""Request and response contracts for Notifications V2 recipient operations."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


InboxStateFilter = Literal["ALL", "UNREAD", "READ", "ARCHIVED"]
RecipientInboxState = Literal["UNREAD", "READ", "ARCHIVED"]
NotificationSeverity = Literal["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"]


class NotificationInboxItemResponse(BaseModel):
    notification_id: str
    source_domain: str
    source_event_type: str
    source_entity_type: str
    severity: NotificationSeverity | None
    occurred_at: datetime
    title_text: str
    summary_text: str
    recipient_state: RecipientInboxState
    created_at: datetime
    updated_at: datetime
    read_at: datetime | None
    archived_at: datetime | None


class NotificationInboxPageResponse(BaseModel):
    workspace_id: int
    items: list[NotificationInboxItemResponse]
    unread_count: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    next_cursor: str | None = None


class NotificationTransportEventResponse(BaseModel):
    """Identifier-only real-time signal; content remains in the inbox API."""
    notification_id: str
    created_at: datetime


class NotificationUpdatesResponse(BaseModel):
    workspace_id: int
    events: list[NotificationTransportEventResponse]
    unread_count: int = Field(ge=0)
    cursor: str
    has_more: bool = False


class NotificationInboxStateUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_updated_at: datetime
    recipient_state: RecipientInboxState

    @field_validator("expected_updated_at")
    @classmethod
    def require_timezone_aware_version(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("expected_updated_at must include a timezone offset.")
        return value


class NotificationInboxStateResponse(BaseModel):
    workspace_id: int
    notification_id: str
    recipient_state: RecipientInboxState
    created_at: datetime
    updated_at: datetime
    read_at: datetime | None
    archived_at: datetime | None


class NotificationPreferenceResponse(BaseModel):
    workspace_id: int
    user_id: int
    in_app_enabled: bool
    email_enabled: bool
    preference_version: int = Field(ge=0)
    updated_at: datetime | None


class NotificationPreferenceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=0)
    in_app_enabled: bool | None = None
    email_enabled: bool | None = None

    @model_validator(mode="after")
    def require_at_least_one_preference(self):
        supplied = self.model_fields_set.intersection({"in_app_enabled", "email_enabled"})
        if not supplied:
            raise ValueError("At least one notification preference must be supplied.")
        if any(getattr(self, field) is None for field in supplied):
            raise ValueError("Supplied notification preferences cannot be null.")
        return self


class WorkspaceNotificationPolicyResponse(BaseModel):
    workspace_id: int
    notifications_enabled: bool
    in_app_enabled: bool
    email_enabled: bool
    email_delivery_available: bool = False
    policy_version: int = Field(ge=0)
    updated_at: datetime | None


class WorkspaceNotificationPolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=0)
    change_reason: str = Field(min_length=5, max_length=500)
    notifications_enabled: bool | None = None
    in_app_enabled: bool | None = None
    email_enabled: bool | None = None

    @field_validator("change_reason", mode="before")
    @classmethod
    def normalize_change_reason(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def require_at_least_one_policy_field(self):
        fields = {"notifications_enabled", "in_app_enabled", "email_enabled"}
        supplied = self.model_fields_set.intersection(fields)
        if not supplied:
            raise ValueError("At least one workspace notification policy field must be supplied.")
        if any(getattr(self, field) is None for field in supplied):
            raise ValueError("Supplied workspace notification policy fields cannot be null.")
        if len(self.change_reason.strip()) < 5:
            raise ValueError("A substantive change reason is required.")
        return self
