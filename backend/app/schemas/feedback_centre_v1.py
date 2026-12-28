"""Pydantic contracts for Feedback Centre V1 customer and platform read surfaces."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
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
    event_code: Literal["SUBMITTED", "WITHDRAWAL_REQUESTED", "STATUS_UPDATED", "RESOLVED", "CLOSED", "DECISION_PUBLISHED"]
    occurred_at: datetime


class FeedbackPageResponse(BaseModel):
    items: list[FeedbackItemCustomerResponse]
    limit: int
    total_count: int = 0
    next_cursor: str | None = None


class FeedbackOverviewResponse(BaseModel):
    total_submissions: int
    received: int
    under_review: int
    action_tracking: int
    awaiting_customer: int
    resolved: int
    closed: int
    status_counts: dict[str, int]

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
    created_at: datetime
    updated_at: datetime
    assigned_user_id: int | None = None
    assigned_team_code: str | None = None
    row_version: int | None = None



class FeedbackOperationsTriageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: int = Field(ge=1)
    internal_priority: Literal["P0", "P1", "P2", "P3"] | None = None
    internal_severity: Literal["P0", "P1", "P2", "P3"] | None = None


class FeedbackOperationsAssignmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: int = Field(ge=1)
    assigned_user_id: int | None = Field(default=None, ge=1)
    assigned_team_code: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    assignment_reason: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def require_owner(self):
        if self.assigned_user_id is None and not (self.assigned_team_code or "").strip():
            raise ValueError("An assignee or team is required.")
        return self


class FeedbackOperationsInternalNoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: int = Field(ge=1)
    note: str = Field(min_length=1, max_length=3000)


class FeedbackOperationsDecisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: int = Field(ge=1)
    decision_code: Literal["UNDECIDED", "ACCEPTED", "PLANNED", "DEFERRED", "DECLINED", "CANNOT_REPRODUCE", "OUT_OF_SCOPE", "DUPLICATE"]
    internal_rationale: str = Field(min_length=1, max_length=10000)
    customer_visible: bool = False
    customer_rationale: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_customer_rationale(self):
        if self.customer_visible and not (self.customer_rationale or "").strip():
            raise ValueError("Customer-visible decisions require an approved customer rationale.")
        return self


class FeedbackOperationsCustomerResponseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: int = Field(ge=1)
    body_text: str = Field(min_length=1, max_length=10000)


class FeedbackOperationsTransitionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: int = Field(ge=1)
    to_status: Literal["TRIAGE", "UNDER_REVIEW", "INVESTIGATION", "AWAITING_SUBMITTER", "ACTION_TRACKING", "RESOLVED", "DUPLICATE", "CLOSED"]
    customer_visible: bool = True
    customer_summary: str | None = Field(default=None, max_length=500)
    internal_reason: str = Field(min_length=3, max_length=1000)


FeedbackItemCustomerResponse.model_rebuild()


class FeedbackOperationsOverviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    total: int
    by_status: dict[str, int]
    unassigned: int
    priority_open: int


class FeedbackOperationsItemResponse(BaseModel):
    model_config = ConfigDict(extra="allow")
    feedback_id: UUID
    workspace_id: int
    public_reference: str
    submitter_user_id: int
    feedback_type_code: str
    title: str
    description: str
    form_display_name: str | None = None
    form_answers: dict[str, str] = Field(default_factory=dict)
    form_answer_labels: dict[str, str] = Field(default_factory=dict)
    workflow_status: str
    row_version: int
    assignments: list[dict[str, Any]] = Field(default_factory=list)
    decisions: list[dict[str, Any]] = Field(default_factory=list)
    messages: list[dict[str, Any]] = Field(default_factory=list)
    events: list[dict[str, Any]] = Field(default_factory=list)
    attachments: list[dict[str, Any]] = Field(default_factory=list)


class FeedbackOperationsResponseMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message_id: UUID
    author_kind: Literal["TTL_STAFF"]
    body_text: str
    created_at: datetime
    row_version: int


# FC-P06 Product Improvement Integration contracts ---------------------------

class FeedbackProductImprovementLinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_row_version: int = Field(ge=1)
    link_kind: Literal["ENGINEERING", "INCIDENT", "ROADMAP", "RELEASE", "PULL_REQUEST", "DEPLOYMENT", "DOCUMENTATION"]
    target_system: Literal["github", "linear", "jira", "azure_devops", "internal", "other"]
    target_reference: str = Field(min_length=1, max_length=256)
    target_uri: str | None = Field(default=None, max_length=2048)

    @field_validator("target_reference", mode="before")
    @classmethod
    def normalize_target_reference(cls, value):
        if not isinstance(value, str):
            return value
        normalized = value.replace("\\x00", "").strip()
        if any(ord(char) < 32 for char in normalized):
            raise ValueError("Target references cannot contain control characters.")
        return normalized

    @field_validator("target_uri")
    @classmethod
    def require_https_uri(cls, value):
        if value is not None and value.strip() and not value.strip().lower().startswith("https://"):
            raise ValueError("External work links must use HTTPS.")
        return value.strip() if isinstance(value, str) else value


class FeedbackProductImprovementLinkResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    link_id: UUID
    feedback_id: UUID
    link_kind: str
    target_system: str
    target_reference: str
    target_uri: str | None
    link_status: Literal["ACTIVE", "RETIRED"]
    created_at: datetime
    retired_at: datetime | None


class FeedbackProductImprovementLinkListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feedback_id: UUID
    links: list[FeedbackProductImprovementLinkResponse]


class FeedbackSatisfactionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rating: int = Field(strict=True, ge=1, le=5)
    is_helpful: bool | None = None
    comment: str | None = Field(default=None, max_length=2000)

    @field_validator("comment", mode="before")
    @classmethod
    def normalize_satisfaction_comment(cls, value):
        if value is None:
            return None
        if not isinstance(value, str):
            return value
        normalized = value.replace("\\x00", "").strip()
        return normalized or None


class FeedbackSatisfactionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feedback_id: UUID
    eligible: bool
    submitted: bool
    rating: int | None
    is_helpful: bool | None
    comment: str | None
    submitted_at: datetime | None


class FeedbackSatisfactionSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_days: int
    minimum_bucket_size: int
    suppressed: bool
    response_count: int | None
    average_rating: float | None
    helpful_count: int | None
    helpful_rate: float | None
    rating_distribution: dict[str, int]
    excludes_security_privacy: Literal[True]


# FC-P05 Feedback Intelligence contracts --------------------------------------

class FeedbackIntelligenceOverviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_days: int
    total_feedback: int | None
    unresolved_feedback: int | None
    by_status: dict[str, int]
    by_type: dict[str, int]
    reported_sentiment: dict[str, int]
    daily_trend: list[dict[str, Any]]
    minimum_bucket_size: int
    small_buckets_suppressed: bool
    excludes_security_privacy: Literal[True]


class FeedbackIntelligenceProductAreaItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_area_code: str
    product_area_label: str
    feedback_count: int
    unresolved_count: int | None
    reported_sentiment: dict[str, int]


class FeedbackIntelligenceProductAreasResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_days: int
    minimum_bucket_size: int
    small_areas_suppressed: bool
    small_sentiment_buckets_suppressed: bool
    areas: list[FeedbackIntelligenceProductAreaItem]
    excludes_security_privacy: Literal[True]


class FeedbackIntelligenceRecurringCluster(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cluster_reference: str
    product_area_code: str
    feedback_type_code: str
    item_count: int
    first_seen: datetime
    last_seen: datetime
    reported_sentiment: dict[str, int]
    similarity_score: float


class FeedbackIntelligenceRecurringResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_days: int
    minimum_cluster_size: int
    candidate_limit: int
    scanned_items: int | None
    small_sample_suppressed: bool
    minimum_bucket_size: int
    truncated: bool
    clusters: list[FeedbackIntelligenceRecurringCluster]
    excludes_security_privacy: Literal[True]
    returns_item_text_or_ids: Literal[False]


class FeedbackIntelligenceAssessmentRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period_days: int = Field(default=90, ge=7, le=365)
    limit: int = Field(default=50, ge=1, le=100)


class FeedbackIntelligenceAssessmentRunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    created_count: int
    skipped_existing_count: int
    model_identifier: str
    prompt_version: str
    review_state: Literal["PENDING_HUMAN"]
    reported_sentiment_overwritten: Literal[False]
    assessments: list[dict[str, Any]]


class FeedbackIntelligenceAssessmentItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessment_id: UUID
    feedback_id: UUID
    public_reference: str
    feedback_type_code: str
    product_area_code: str
    suggested_sentiment_code: str | None
    confidence: float | None
    review_state: Literal["PENDING_HUMAN"]
    created_at: datetime


class FeedbackIntelligenceAssessmentListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessments: list[FeedbackIntelligenceAssessmentItem]


class FeedbackIntelligenceAssessmentReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_state: Literal["CONFIRMED", "REJECTED"]


class FeedbackIntelligenceAssessmentReviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessment_id: UUID
    feedback_id: UUID
    review_state: Literal["CONFIRMED", "REJECTED"]
    reviewed_by_user_id: int
    reviewed_at: datetime
    reported_sentiment_overwritten: Literal[False]



class FeedbackStaffAccessRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capability_code: Literal[
        "feedback.triage",
        "feedback.assign",
        "feedback.investigate",
        "feedback.respond",
        "feedback.decide",
        "feedback.manage",
        "feedback.analytics.read",
        "feedback.security.read",
        "feedback.security.manage",
        "feedback.access.manage",
    ]
    reason: str = Field(min_length=10, max_length=1000)

    @field_validator("reason")
    @classmethod
    def normalize_staff_access_reason(cls, value: str) -> str:
        normalized = value.replace("\x00", "").strip()
        if len(normalized) < 10:
            raise ValueError("A staff access request reason must contain at least 10 characters.")
        return normalized


class FeedbackStaffAccessDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["APPROVE", "REJECT"]
    decision_reason: str = Field(min_length=10, max_length=1000)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)

    @field_validator("decision_reason")
    @classmethod
    def normalize_staff_access_decision_reason(cls, value: str) -> str:
        normalized = value.replace("\x00", "").strip()
        if len(normalized) < 10:
            raise ValueError("A staff access decision reason must contain at least 10 characters.")
        return normalized


class FeedbackStaffAccessRevocation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revocation_reason: str = Field(min_length=10, max_length=1000)

    @field_validator("revocation_reason")
    @classmethod
    def normalize_staff_access_revocation_reason(cls, value: str) -> str:
        normalized = value.replace("\x00", "").strip()
        if len(normalized) < 10:
            raise ValueError("A staff access revocation reason must contain at least 10 characters.")
        return normalized


class PlatformFeedbackNotificationItemResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notification_id: str
    source_domain: str
    source_event_type: str
    source_entity_type: str | None = None
    severity: Literal["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"]
    occurred_at: datetime
    title_text: str
    summary_text: str
    recipient_state: Literal["UNREAD", "READ", "ARCHIVED"]
    created_at: datetime
    updated_at: datetime
    read_at: datetime | None
    archived_at: datetime | None


class PlatformFeedbackNotificationListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[PlatformFeedbackNotificationItemResponse]
    unread_count: int = Field(ge=0)
    limit: int = Field(ge=1, le=25)


class PlatformFeedbackNotificationStateUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_updated_at: datetime
    recipient_state: Literal["UNREAD", "READ", "ARCHIVED"]

    @field_validator("expected_updated_at")
    @classmethod
    def require_timezone_aware_feedback_notification_version(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("expected_updated_at must include a timezone offset.")
        return value
