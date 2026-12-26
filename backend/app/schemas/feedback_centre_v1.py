"""Pydantic contracts for Feedback Centre V1 customer and platform read surfaces."""
from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.feedback_centre_v1.forms import (
    FORM_VERSION,
    validate_context_route_key,
    validate_form_answers,
    validate_release_identifier,
    validate_bug_report_fields,
)

FeedbackSentiment = Literal["positive", "negative", "neutral", "mixed", "unspecified"]
FeedbackVisibility = Literal["PRIVATE", "WORKSPACE_SHARED"]
FeedbackFrequency = Literal["once", "intermittent", "frequent", "every_attempt", "unknown"]
FeedbackImpact = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]


class FeedbackCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feedback_type_code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    sentiment_code: FeedbackSentiment = "unspecified"
    product_area_code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=10000)
    expected_outcome: str | None = Field(default=None, max_length=5000)
    actual_outcome: str | None = Field(default=None, max_length=5000)
    reproduction_steps: str | None = Field(default=None, max_length=5000)
    frequency_code: FeedbackFrequency | None = None
    user_reported_impact: FeedbackImpact | None = None
    user_impact: str | None = Field(default=None, max_length=2500)
    visibility: FeedbackVisibility = "PRIVATE"
    allow_contact: bool = True
    contact_channel: Literal["IN_APP", "EMAIL_OPT_IN"] = "IN_APP"
    route_key: str | None = Field(default=None, max_length=160, pattern=r"^[a-zA-Z0-9/_{}.-]{1,160}$")
    release_identifier: str | None = Field(default=None, max_length=80, pattern=r"^[a-zA-Z0-9._+-]{1,80}$")
    form_answers: dict[str, str] = Field(default_factory=dict)

    @field_validator("title", "description", "expected_outcome", "actual_outcome", "reproduction_steps", "user_impact", mode="before")
    @classmethod
    def normalize_text(cls, value):
        if value is None:
            return value
        if not isinstance(value, str):
            return value
        normalized = value.replace("\x00", "").strip()
        return normalized

    @field_validator("contact_channel")
    @classmethod
    def contact_policy(cls, value):
        # Email delivery remains deferred to the approved Notifications V2 recipient contract.
        if value == "EMAIL_OPT_IN":
            raise ValueError("Email contact is not enabled in FC-P02; use in-app contact.")
        return value

    @field_validator("route_key")
    @classmethod
    def allowlisted_context_route(cls, value):
        return validate_context_route_key(value)

    @field_validator("release_identifier")
    @classmethod
    def safe_release_identifier(cls, value):
        return validate_release_identifier(value)

    @model_validator(mode="after")
    def validate_submission_contract(self):
        if self.feedback_type_code == "security_privacy":
            raise ValueError("Security/privacy submission uses the restricted intake flow, which is not enabled in FC-P02.")
        self.form_answers = validate_form_answers(self.feedback_type_code, self.form_answers)
        validate_bug_report_fields(
            self.feedback_type_code,
            expected_outcome=self.expected_outcome,
            actual_outcome=self.actual_outcome,
            reproduction_steps=self.reproduction_steps,
        )
        return self


class FeedbackMessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body_text: str = Field(min_length=1, max_length=10000)

    @field_validator("body_text", mode="before")
    @classmethod
    def normalize_body(cls, value):
        return value.replace("\x00", "").strip() if isinstance(value, str) else value


class FeedbackCategoryResponse(BaseModel):
    category_kind: str
    code: str
    display_name: str
    description: str
    sort_order: int


class FeedbackItemCustomerResponse(BaseModel):
    feedback_id: UUID
    workspace_id: int
    public_reference: str
    feedback_type_code: str
    sentiment_code: FeedbackSentiment
    product_area_code: str
    title: str
    description: str
    expected_outcome: str | None
    actual_outcome: str | None
    reproduction_steps: str | None
    frequency_code: str | None
    user_impact: str | None
    form_version: str
    form_answers: dict[str, str] = Field(default_factory=dict)
    visibility: FeedbackVisibility
    customer_status_label: str
    customer_status_summary: str | None
    customer_reply_allowed: bool = True
    customer_decision_code: str | None
    customer_decision_rationale: str | None
    created_at: datetime
    updated_at: datetime
    row_version: int
    messages: list["FeedbackMessageCustomerResponse"] = Field(default_factory=list)
    timeline_events: list["FeedbackTimelineEventResponse"] = Field(default_factory=list)
    attachments: list["FeedbackAttachmentSummaryResponse"] = Field(default_factory=list)


class FeedbackMessageCustomerResponse(BaseModel):
    message_id: UUID
    author_kind: Literal["CUSTOMER", "TTL_STAFF", "SYSTEM"]
    body_text: str
    created_at: datetime


class FeedbackTimelineEventResponse(BaseModel):
    event_id: UUID
    event_code: Literal["SUBMITTED", "WITHDRAWAL_REQUESTED"]
    occurred_at: datetime


class FeedbackPageResponse(BaseModel):
    items: list[FeedbackItemCustomerResponse]
    limit: int
    next_cursor: str | None = None


class FeedbackCreateResponse(BaseModel):
    feedback_id: UUID
    public_reference: str
    form_version: str = FORM_VERSION
    workflow_status: str
    created_at: datetime
    duplicate_request: bool = False


class FeedbackAttachmentSummaryResponse(BaseModel):
    attachment_id: UUID
    filename: str
    media_type: str
    byte_length: int
    scan_status: Literal["CLEAN"]
    scanned_at: datetime
    retention_expires_at: datetime | None = None
    download_path: str


class FeedbackAttachmentIntentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=255)
    media_type: str = Field(min_length=3, max_length=160)
    byte_length: int = Field(ge=1, le=10 * 1024 * 1024)
    sha256_hex: str = Field(pattern=r"^[0-9a-fA-F]{64}$")


class FeedbackAttachmentIntentResponse(BaseModel):
    attachment_id: UUID
    feedback_id: UUID
    filename: str
    media_type: str
    byte_length: int
    sha256_hex: str
    scan_status: Literal["PENDING"]
    upload_expires_at: datetime
    upload_intent_ttl_seconds: int
    upload_path: str


class FeedbackAttachmentCustomerResponse(BaseModel):
    attachment_id: UUID
    feedback_id: UUID
    filename: str
    media_type: str
    byte_length: int
    scan_status: Literal["CLEAN"]
    scanned_at: datetime
    retention_expires_at: datetime | None = None
    download_path: str


class FeedbackWithdrawalResponse(BaseModel):
    feedback_id: UUID
    event_id: UUID
    workflow_status: str
    withdrawal_requested: bool
    duplicate_request: bool
    requested_at: datetime


class FeedbackQueueItemResponse(BaseModel):
    feedback_id: UUID
    workspace_id: int
    public_reference: str
    feedback_type_code: str
    sentiment_code: str
    product_area_code: str
    title: str
    workflow_status: str
    user_reported_impact: str | None
    internal_severity: str | None
    internal_priority: str | None
    assigned_team_code: str | None = None
    row_version: int = 1
    created_at: datetime
    updated_at: datetime


FeedbackItemCustomerResponse.model_rebuild()


class FeedbackOperationsMessageResponse(BaseModel):
    message_id: UUID
    author_user_id: int
    author_kind: Literal["CUSTOMER", "TTL_STAFF", "SYSTEM"]
    visibility_class: Literal["CUSTOMER_VISIBLE", "INTERNAL_ONLY"]
    body_text: str
    created_at: datetime


class FeedbackOperationsEventResponse(BaseModel):
    event_id: UUID
    event_code: str
    actor_user_id: int | None
    actor_kind: Literal["CUSTOMER", "TTL_STAFF", "SYSTEM"]
    from_status: str | None
    to_status: str | None
    visibility_class: Literal["CUSTOMER_VISIBLE", "INTERNAL_ONLY"]
    safe_metadata: dict[str, object]
    occurred_at: datetime


class FeedbackOperationsAssignmentResponse(BaseModel):
    assignment_id: UUID
    assigned_user_id: int | None
    assigned_team_code: str | None
    assigned_by_user_id: int
    assignment_reason: str
    effective_from: datetime
    effective_to: datetime | None


class FeedbackOperationsDecisionResponse(BaseModel):
    decision_id: UUID
    decision_code: str
    internal_rationale: str
    customer_rationale: str | None
    customer_visible: bool
    decision_version: int
    decided_by_user_id: int
    created_at: datetime


class FeedbackOperationsLinkResponse(BaseModel):
    link_id: UUID
    link_kind: Literal["ENGINEERING", "INCIDENT", "ROADMAP", "RELEASE", "PULL_REQUEST", "DEPLOYMENT", "DOCUMENTATION"]
    target_system: str
    target_reference: str
    target_uri: str | None
    link_status: Literal["ACTIVE", "RETIRED"]
    created_by_user_id: int
    created_at: datetime
    retired_at: datetime | None


class FeedbackOperationsItemData(BaseModel):
    feedback_id: UUID
    workspace_id: int
    submitter_user_id: int
    public_reference: str
    feedback_type_code: str
    sentiment_code: FeedbackSentiment
    product_area_code: str
    title: str
    description: str
    expected_outcome: str | None
    actual_outcome: str | None
    reproduction_steps: str | None
    frequency_code: str | None
    user_impact: str | None
    form_answers: dict[str, str]
    visibility: FeedbackVisibility
    workflow_status: str
    user_reported_impact: str | None
    internal_severity: str | None
    internal_priority: str | None
    assigned_team_code: str | None
    customer_status_label: str
    customer_status_summary: str | None
    customer_decision_code: str | None
    customer_decision_rationale: str | None
    decision_visibility: Literal["HIDDEN", "SUMMARY_ONLY", "FULL_APPROVED"]
    route_key: str | None
    release_identifier: str | None
    row_version: int
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    closed_at: datetime | None


class FeedbackOperationsItemResponse(BaseModel):
    item: FeedbackOperationsItemData
    messages: list[FeedbackOperationsMessageResponse] = Field(default_factory=list)
    events: list[FeedbackOperationsEventResponse] = Field(default_factory=list)
    assignments: list[FeedbackOperationsAssignmentResponse] = Field(default_factory=list)
    decisions: list[FeedbackOperationsDecisionResponse] = Field(default_factory=list)
    links: list[FeedbackOperationsLinkResponse] = Field(default_factory=list)


class FeedbackAssignmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: int = Field(ge=1)
    assigned_user_id: int | None = Field(default=None, gt=0)
    assigned_team_code: str | None = Field(default=None, min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    assignment_reason: str = Field(min_length=5, max_length=1000)

    @field_validator("assignment_reason", mode="before")
    @classmethod
    def normalize_assignment_reason(cls, value):
        return value.replace("\\x00", "").strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def require_one_assignment_target(self):
        if (self.assigned_user_id is None) == (self.assigned_team_code is None):
            raise ValueError("Provide exactly one assigned user or team.")
        return self


class FeedbackWorkflowUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: int = Field(ge=1)
    workflow_status: Literal["TRIAGE", "UNDER_REVIEW", "INVESTIGATION", "AWAITING_SUBMITTER", "ACTION_TRACKING", "RESOLVED", "DUPLICATE", "CLOSED"]
    internal_severity: Literal["P0", "P1", "P2", "P3"] | None = None
    internal_priority: Literal["P0", "P1", "P2", "P3"] | None = None
    customer_status_summary: str | None = Field(default=None, max_length=500)

    @field_validator("customer_status_summary", mode="before")
    @classmethod
    def normalize_customer_summary(cls, value):
        return value.replace("\\x00", "").strip() if isinstance(value, str) else value


class FeedbackInternalNoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body_text: str = Field(min_length=1, max_length=10000)

    @field_validator("body_text", mode="before")
    @classmethod
    def normalize_internal_note(cls, value):
        return value.replace("\\x00", "").strip() if isinstance(value, str) else value


class FeedbackPlatformResponseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body_text: str = Field(min_length=1, max_length=10000)

    @field_validator("body_text", mode="before")
    @classmethod
    def normalize_platform_response(cls, value):
        return value.replace("\\x00", "").strip() if isinstance(value, str) else value


class FeedbackDecisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: int = Field(ge=1)
    decision_code: Literal["UNDECIDED", "ACCEPTED", "PLANNED", "DEFERRED", "DECLINED", "CANNOT_REPRODUCE", "OUT_OF_SCOPE", "DUPLICATE"]
    internal_rationale: str = Field(min_length=1, max_length=10000)
    customer_visibility: Literal["HIDDEN", "SUMMARY_ONLY", "FULL_APPROVED"] = "HIDDEN"
    customer_rationale: str | None = Field(default=None, max_length=1000)

    @field_validator("internal_rationale", "customer_rationale", mode="before")
    @classmethod
    def normalize_decision_text(cls, value):
        return value.replace("\\x00", "").strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_customer_decision_visibility(self):
        if self.customer_visibility == "HIDDEN" and self.customer_rationale:
            raise ValueError("A hidden decision cannot contain customer rationale.")
        if self.customer_visibility != "HIDDEN" and not self.customer_rationale:
            raise ValueError("Customer rationale is required for a visible decision.")
        return self


class FeedbackLinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: int = Field(ge=1)
    link_kind: Literal["ENGINEERING", "INCIDENT", "ROADMAP", "RELEASE", "PULL_REQUEST", "DEPLOYMENT", "DOCUMENTATION"]
    target_system: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_-]{1,63}$")
    target_reference: str = Field(min_length=1, max_length=256)
    target_uri: str | None = Field(default=None, max_length=2048)

    @field_validator("target_reference", mode="before")
    @classmethod
    def normalize_target_reference(cls, value):
        return value.replace("\\x00", "").strip() if isinstance(value, str) else value

    @field_validator("target_uri")
    @classmethod
    def validate_safe_target_uri(cls, value):
        from app.services.feedback_centre_v1.operations_contracts import validate_feedback_target_uri
        return validate_feedback_target_uri(value)


class FeedbackAssignmentResult(BaseModel):
    assignment_id: UUID
    row_version: int


class FeedbackWorkflowUpdateResult(BaseModel):
    feedback_id: UUID
    workflow_status: str
    customer_status_label: str
    customer_status_summary: str | None
    row_version: int


class FeedbackOperationsMessageResult(BaseModel):
    message_id: UUID
    author_kind: Literal["TTL_STAFF"]
    visibility_class: Literal["CUSTOMER_VISIBLE", "INTERNAL_ONLY"]
    body_text: str
    created_at: datetime


class FeedbackDecisionResult(BaseModel):
    decision_id: UUID
    feedback_id: UUID
    decision_code: str
    decision_version: int
    customer_visible: bool
    decision_visibility: str
    row_version: int


class FeedbackLinkResult(BaseModel):
    link_id: UUID
    feedback_id: UUID
    link_kind: str
    target_system: str
    target_reference: str
    target_uri: str | None
    link_status: Literal["ACTIVE", "RETIRED"]
    created_at: datetime
    row_version: int
