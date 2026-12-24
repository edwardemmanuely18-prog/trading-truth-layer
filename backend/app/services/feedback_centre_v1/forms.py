"""Versioned dynamic form and safe contextual-capture contracts for Feedback Centre V1."""
from __future__ import annotations

import re
from typing import Any


FORM_VERSION = "1.0"
MAX_FORM_ANSWER_FIELDS = 12
MAX_FORM_ANSWER_CHARACTERS = 8000

_RELEASE_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9._+-]{1,80}$")

# Route identifiers are stable application surface codes, never URLs or query strings.
ALLOWED_CONTEXT_ROUTE_KEYS = frozenset(
    {
        "dashboard.overview",
        "evidence.acquisition",
        "evidence.registry",
        "claim.operations",
        "trust.intelligence",
        "investigation.centre",
        "public.trust.layer",
        "workspace.administration",
        "provider.connections",
        "windows.agent",
        "billing",
        "guidebooks",
        "feedback.centre",
    }
)

_FORM_FIELDS: dict[str, tuple[dict[str, Any], ...]] = {
    "positive_feedback": (
        {"key": "what_worked_well", "label": "What worked well?", "field_type": "textarea", "required": False, "max_length": 2000, "help_text": "Describe the feature or workflow that helped."},
        {"key": "benefit", "label": "What was the benefit?", "field_type": "textarea", "required": False, "max_length": 1200, "help_text": "Describe the outcome without including confidential records."},
    ),
    "negative_experience": (
        {"key": "issue_summary", "label": "What was difficult?", "field_type": "textarea", "required": False, "max_length": 2000, "help_text": "Describe the user-experience problem."},
        {"key": "expected_experience", "label": "What did you expect?", "field_type": "textarea", "required": False, "max_length": 1500, "help_text": "Describe the expected behaviour."},
        {"key": "workaround", "label": "Did you use a workaround?", "field_type": "textarea", "required": False, "max_length": 1200, "help_text": "Do not include credentials or private customer data."},
    ),
    "improvement_suggestion": (
        {"key": "current_process", "label": "How do you handle this today?", "field_type": "textarea", "required": False, "max_length": 1800, "help_text": "Describe the current process."},
        {"key": "desired_outcome", "label": "What would be better?", "field_type": "textarea", "required": False, "max_length": 1800, "help_text": "Describe the improvement you want."},
    ),
    "feature_request": (
        {"key": "target_user", "label": "Who would benefit?", "field_type": "text", "required": False, "max_length": 240, "help_text": "Describe the user group, not a named individual."},
        {"key": "capability_requested", "label": "What capability is missing?", "field_type": "textarea", "required": False, "max_length": 1800, "help_text": "Describe the capability."},
        {"key": "expected_benefit", "label": "What outcome would it create?", "field_type": "textarea", "required": False, "max_length": 1500, "help_text": "Describe the expected benefit."},
    ),
    "bug_report": (
        {"key": "workaround", "label": "Workaround", "field_type": "textarea", "required": False, "max_length": 1200, "help_text": "Describe any safe workaround."},
    ),
    "performance": (
        {"key": "operation_name", "label": "Which operation was slow?", "field_type": "text", "required": False, "max_length": 160, "help_text": "Name the page or operation."},
        {"key": "approximate_duration", "label": "Approximate duration", "field_type": "text", "required": False, "max_length": 120, "help_text": "For example: about 8 seconds."},
        {"key": "affected_scope", "label": "What was affected?", "field_type": "text", "required": False, "max_length": 300, "help_text": "Describe the affected workflow or scope."},
        {"key": "occurrence_time_utc", "label": "Approximate time (UTC)", "field_type": "text", "required": False, "max_length": 64, "help_text": "An approximate timestamp is sufficient."},
        {"key": "non_secret_error_code", "label": "Non-sensitive error code", "field_type": "text", "required": False, "max_length": 120, "help_text": "Never include tokens, credentials, URLs with query strings or raw logs."},
    ),
    "reliability": (
        {"key": "operation_name", "label": "Which operation failed?", "field_type": "text", "required": False, "max_length": 160, "help_text": "Name the page or operation."},
        {"key": "failure_pattern", "label": "How often does it happen?", "field_type": "text", "required": False, "max_length": 180, "help_text": "Describe the frequency or pattern."},
        {"key": "recovery_details", "label": "How did you recover?", "field_type": "textarea", "required": False, "max_length": 1200, "help_text": "Describe the recovery steps."},
        {"key": "occurrence_time_utc", "label": "Approximate time (UTC)", "field_type": "text", "required": False, "max_length": 64, "help_text": "An approximate timestamp is sufficient."},
    ),
    "data_quality": (
        {"key": "field_or_record", "label": "Which field or record is incorrect?", "field_type": "text", "required": False, "max_length": 240, "help_text": "Identify the affected field without pasting private records."},
        {"key": "expected_state", "label": "Expected state", "field_type": "textarea", "required": False, "max_length": 1500, "help_text": "Describe the expected value or state."},
        {"key": "observed_state", "label": "Observed state", "field_type": "textarea", "required": False, "max_length": 1500, "help_text": "Describe the observed issue without attaching canonical evidence."},
    ),
    "integration": (
        {"key": "provider_or_connector", "label": "Provider or connector", "field_type": "text", "required": False, "max_length": 160, "help_text": "Name the provider or connector; never include account identifiers."},
        {"key": "operation_stage", "label": "Operation stage", "field_type": "text", "required": False, "max_length": 160, "help_text": "For example: authorization, connection test or synchronization."},
        {"key": "software_version", "label": "Software version", "field_type": "text", "required": False, "max_length": 80, "help_text": "Use a version number only."},
        {"key": "non_secret_error_code", "label": "Non-sensitive error code", "field_type": "text", "required": False, "max_length": 120, "help_text": "Do not include tokens, credentials or raw diagnostic logs."},
        {"key": "occurrence_time_utc", "label": "Approximate time (UTC)", "field_type": "text", "required": False, "max_length": 64, "help_text": "An approximate timestamp is sufficient."},
    ),
    "usability": (
        {"key": "page_or_workflow", "label": "Which page or workflow?", "field_type": "text", "required": False, "max_length": 180, "help_text": "Name the page or workflow."},
        {"key": "confusion_point", "label": "What was confusing or missing?", "field_type": "textarea", "required": False, "max_length": 1600, "help_text": "Describe the usability issue."},
        {"key": "desired_behavior", "label": "What would make it clearer?", "field_type": "textarea", "required": False, "max_length": 1600, "help_text": "Describe the desired behaviour."},
    ),
    "documentation": (
        {"key": "guide_or_topic", "label": "Which guide or topic?", "field_type": "text", "required": False, "max_length": 180, "help_text": "Name the guide or topic."},
        {"key": "missing_information", "label": "What information is missing?", "field_type": "textarea", "required": False, "max_length": 1600, "help_text": "Describe the missing information."},
        {"key": "suggested_correction", "label": "Suggested correction", "field_type": "textarea", "required": False, "max_length": 1600, "help_text": "Describe the improvement."},
    ),
    "billing": (
        {"key": "billing_area", "label": "Which billing area?", "field_type": "text", "required": False, "max_length": 160, "help_text": "For example: checkout, invoice or entitlement. Never include card or payment credentials."},
        {"key": "expected_vs_observed", "label": "Expected versus observed", "field_type": "textarea", "required": False, "max_length": 1600, "help_text": "Describe the issue without payment secrets."},
    ),
    "accessibility": (
        {"key": "page_or_component", "label": "Page or component", "field_type": "text", "required": False, "max_length": 180, "help_text": "Identify the interface component."},
        {"key": "assistive_technology", "label": "Assistive technology (optional)", "field_type": "text", "required": False, "max_length": 180, "help_text": "Share only what is relevant to reproducing the interface issue."},
        {"key": "barrier_description", "label": "What barrier occurred?", "field_type": "textarea", "required": False, "max_length": 1600, "help_text": "Describe the barrier and its impact."},
    ),
    "customer_support": (
        {"key": "interaction_reference", "label": "Support interaction reference", "field_type": "text", "required": False, "max_length": 120, "help_text": "Use a non-sensitive reference only."},
        {"key": "unresolved_need", "label": "What remains unresolved?", "field_type": "textarea", "required": False, "max_length": 1600, "help_text": "Describe the outstanding need."},
        {"key": "preferred_resolution", "label": "Preferred resolution", "field_type": "textarea", "required": False, "max_length": 1200, "help_text": "Describe the outcome you would like."},
    ),
    "other": (
        {"key": "context_details", "label": "Additional context", "field_type": "textarea", "required": False, "max_length": 1800, "help_text": "Include only information needed to understand the feedback."},
    ),
}

_FORM_LABELS = {
    "positive_feedback": ("Positive feedback", "Tell us what worked well."),
    "negative_experience": ("Negative experience", "Tell us what did not work as expected."),
    "improvement_suggestion": ("Improvement suggestion", "Describe a better way to complete the workflow."),
    "feature_request": ("Feature request", "Describe a missing capability and its expected benefit."),
    "bug_report": ("Bug or defect", "Provide safe reproduction information."),
    "performance": ("Performance", "Describe latency or responsiveness."),
    "reliability": ("Reliability", "Describe interruptions or recovery issues."),
    "data_quality": ("Data quality", "Describe an incorrect or missing value without attaching canonical evidence."),
    "integration": ("Integration or Agent", "Describe provider, gateway or desktop-agent behaviour without secrets."),
    "usability": ("Usability", "Describe a confusing page or workflow."),
    "documentation": ("Documentation", "Describe missing or unclear guidebook content."),
    "billing": ("Billing", "Describe checkout, invoice or entitlement feedback without payment details."),
    "accessibility": ("Accessibility", "Describe an interface barrier."),
    "customer_support": ("Customer support", "Describe the support outcome needed."),
    "other": ("Other feedback", "Choose this when no other type fits."),
}


def validate_form_version(value: str) -> str:
    if value != FORM_VERSION:
        raise ValueError("FEEDBACK_FORM_VERSION_UNSUPPORTED")
    return value


def validate_context_route_key(value: str | None) -> str | None:
    if value is None:
        return None
    if value not in ALLOWED_CONTEXT_ROUTE_KEYS:
        raise ValueError("route_key must be an allowlisted stable product-surface code")
    return value


def validate_release_identifier(value: str | None) -> str | None:
    if value is None:
        return None
    if not _RELEASE_IDENTIFIER_PATTERN.fullmatch(value):
        raise ValueError("release_identifier must be a non-sensitive version identifier")
    return value


def validate_bug_report_fields(
    feedback_type_code: str,
    *,
    expected_outcome: str | None,
    actual_outcome: str | None,
    reproduction_steps: str | None,
) -> None:
    if feedback_type_code != "bug_report":
        return
    missing = [
        name
        for name, value in (
            ("expected_outcome", expected_outcome),
            ("actual_outcome", actual_outcome),
            ("reproduction_steps", reproduction_steps),
        )
        if not value or not str(value).strip()
    ]
    if missing:
        raise ValueError("FEEDBACK_BUG_REPORT_REQUIRED_FIELDS:" + ",".join(missing))


def validate_active_feedback_selections(
    active_categories: list[dict[str, Any]],
    payload: dict[str, Any],
) -> None:
    active_by_kind = {
        kind: {row["code"] for row in active_categories if row["category_kind"] == kind}
        for kind in ("TYPE", "SENTIMENT", "PRODUCT_AREA", "FREQUENCY")
    }

    if payload.get("feedback_type_code") not in active_by_kind["TYPE"]:
        raise ValueError("FEEDBACK_TYPE_CODE_INACTIVE_OR_INVALID")
    if payload.get("product_area_code") not in active_by_kind["PRODUCT_AREA"]:
        raise ValueError("FEEDBACK_PRODUCT_AREA_INACTIVE_OR_INVALID")
    if payload.get("sentiment_code", "unspecified") not in active_by_kind["SENTIMENT"]:
        raise ValueError("FEEDBACK_SENTIMENT_INACTIVE_OR_INVALID")
    frequency = payload.get("frequency_code")
    if frequency is not None and frequency not in active_by_kind["FREQUENCY"]:
        raise ValueError("FEEDBACK_FREQUENCY_INACTIVE_OR_INVALID")


def validate_form_answers(feedback_type_code: str, answers: object) -> dict[str, str]:
    if feedback_type_code not in _FORM_FIELDS:
        raise ValueError("FEEDBACK_FORM_TYPE_UNSUPPORTED")
    if answers is None:
        return {}
    if not isinstance(answers, dict):
        raise ValueError("form_answers must be an object")
    if len(answers) > MAX_FORM_ANSWER_FIELDS:
        raise ValueError(f"form_answers may contain at most {MAX_FORM_ANSWER_FIELDS} fields")
    permitted = {field["key"]: field for field in _FORM_FIELDS[feedback_type_code]}
    normalized: dict[str, str] = {}
    total_length = 0
    for key, value in answers.items():
        if not isinstance(key, str) or key not in permitted:
            raise ValueError("FEEDBACK_FORM_FIELD_NOT_ALLOWED_FOR_TYPE")
        if not isinstance(value, str):
            raise ValueError("FEEDBACK_FORM_FIELD_MUST_BE_TEXT")
        clean = value.replace("\x00", "").strip()
        maximum = int(permitted[key]["max_length"])
        if len(clean) > maximum:
            raise ValueError(f"FEEDBACK_FORM_FIELD_TOO_LONG:{key}")
        total_length += len(clean)
        normalized[key] = clean
    if total_length > MAX_FORM_ANSWER_CHARACTERS:
        raise ValueError("FEEDBACK_FORM_ANSWERS_TOO_LARGE")
    return normalized


def get_feedback_form_catalogue(active_type_codes: set[str] | None = None) -> dict[str, Any]:
    common_fields = [
        {"key": "feedback_type_code", "label": "Feedback type", "field_type": "select", "required": True},
        {"key": "sentiment_code", "label": "Sentiment", "field_type": "select", "required": False},
        {"key": "product_area_code", "label": "Product area", "field_type": "select", "required": True},
        {"key": "title", "label": "Title", "field_type": "text", "required": True, "max_length": 160},
        {"key": "description", "label": "Description", "field_type": "textarea", "required": True, "max_length": 10000, "help_text": "Do not include credentials, account identifiers, full logs or unrelated customer records."},
        {"key": "expected_outcome", "label": "Expected result", "field_type": "textarea", "required": True, "max_length": 5000, "visible_for": ["bug_report"]},
        {"key": "actual_outcome", "label": "Observed result", "field_type": "textarea", "required": True, "max_length": 5000, "visible_for": ["bug_report"]},
        {"key": "reproduction_steps", "label": "Steps to reproduce", "field_type": "textarea", "required": True, "max_length": 5000, "visible_for": ["bug_report"], "help_text": "Use numbered text only; do not paste scripts or executable markup."},
        {"key": "frequency_code", "label": "Frequency", "field_type": "select", "required": False, "options": ["once", "intermittent", "frequent", "every_attempt", "unknown"], "visible_for": ["improvement_suggestion", "feature_request", "bug_report", "performance", "reliability", "integration"]},
        {"key": "user_reported_impact", "label": "Impact level", "field_type": "select", "required": False, "options": ["LOW", "MEDIUM", "HIGH", "CRITICAL"]},
        {"key": "user_impact", "label": "Describe the impact", "field_type": "textarea", "required": False, "max_length": 2500},
        {"key": "visibility", "label": "Visibility", "field_type": "select", "required": True, "default": "PRIVATE", "options": ["PRIVATE", "WORKSPACE_SHARED"], "help_text": "Private means only you can see your submission. Workspace-shared makes it visible to authorized workspace members."},
        {"key": "allow_contact", "label": "May TTL contact you in-app?", "field_type": "boolean", "required": True, "default": True},
    ]
    forms = []
    for code, fields in _FORM_FIELDS.items():
        if active_type_codes is not None and code not in active_type_codes:
            continue
        display_name, description = _FORM_LABELS[code]
        forms.append({
            "type_code": code,
            "display_name": display_name,
            "description": description,
            "fields": [dict(field) for field in fields],
        })
    return {
        "version": FORM_VERSION,
        "default_visibility": "PRIVATE",
        "common_fields": common_fields,
        "forms": forms,
        "context_capture": {
            "route_key_allowlist": sorted(ALLOWED_CONTEXT_ROUTE_KEYS),
            "release_identifier": {"max_length": 80, "pattern": "^[A-Za-z0-9._+-]{1,80}$"},
            "capture_query_strings": False,
            "capture_page_content": False,
            "capture_credentials": False,
            "capture_provider_or_trading_data": False,
        },
        "attachments": {
            "enabled": False,
            "state": "POLICY_APPROVED_RUNTIME_STORAGE_AND_SCANNER_ACCEPTANCE_PENDING",
            "max_file_bytes": 10 * 1024 * 1024,
            "max_files_per_feedback_item": 5,
            "max_total_bytes_per_feedback_item": 25 * 1024 * 1024,
            "allowed_media_types": [
                "image/png", "image/jpeg", "image/webp",
                "application/pdf", "text/plain", "text/csv",
            ],
            "workflow": [
                "AUTHORIZED_INTENT",
                "PRIVATE_QUARANTINE",
                "CONTENT_VALIDATION",
                "CLAMAV_SCAN",
                "CLEAN_PRIVATE_OBJECT",
                "AUTHORIZED_DOWNLOAD",
                "CLOSED_ITEM_RETENTION",
                "AUDITED_PURGE",
            ],
            "retention_clock_starts": "GOVERNED_FEEDBACK_CLOSURE",
            "instruction": "The approved limits are enforced, but uploads remain disabled until private bucket ACLs, encryption/versioning/deletion checks, ClamAV health, and an approved configurable retention policy are accepted.",
        },
        "form_version_validation": {
            "submitted_version_required": True,
            "current_version": FORM_VERSION,
            "unknown_version_behavior": "REJECT_WITH_422",
        },
        "security_privacy": {
            "ordinary_intake_available": False,
            "instruction": "Security and privacy concerns must use a restricted secure intake flow; do not put vulnerability details in ordinary feedback.",
        },
    }
