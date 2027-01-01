"""Request/response contracts for Institutional Workspace Settings V2."""
from __future__ import annotations

from datetime import date
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.workspace_regional_preferences import (
    normalize_workspace_date_format,
    normalize_workspace_language,
)


class WorkspaceIdentityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_updated_at: str = Field(min_length=1, max_length=64)
    change_reason: str = Field(min_length=5, max_length=500)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_requested_fields(self):
        supplied = self.model_fields_set.intersection({"name", "description"})
        if not supplied:
            raise ValueError("At least one workspace identity field must be supplied.")
        if "name" in supplied and (self.name is None or not self.name.strip()):
            raise ValueError("Workspace name cannot be empty.")
        if len(self.change_reason.strip()) < 5:
            raise ValueError("A change reason of at least five non-whitespace characters is required.")
        return self


class WorkspaceRegionalSettingsUpdate(BaseModel):
    """Audited workspace timezone, language/locale and date conventions."""
    model_config = ConfigDict(extra="forbid")

    expected_preferences_updated_at: str | None = Field(default=None, max_length=64)
    change_reason: str = Field(min_length=5, max_length=500)
    timezone: str | None = Field(default=None, min_length=1, max_length=128)
    language: str | None = Field(default=None, min_length=1, max_length=35)
    date_format: str | None = Field(default=None, min_length=1, max_length=32)
    currency: str | None = Field(default=None, min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$")

    @field_validator("timezone", "language", "date_format", "currency", mode="before")
    @classmethod
    def normalize_regional_input(cls, value, info):
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Regional preference values must be strings.")
        candidate = value.strip()
        if not candidate:
            raise ValueError("Regional preference values cannot be blank.")
        if info.field_name == "language":
            return normalize_workspace_language(candidate)
        if info.field_name == "date_format":
            return normalize_workspace_date_format(candidate)
        if info.field_name == "currency":
            return candidate.upper()
        return candidate

    @field_validator("change_reason", mode="before")
    @classmethod
    def normalize_change_reason(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_requested_fields(self):
        supplied = self.model_fields_set.intersection({"timezone", "language", "date_format", "currency"})
        if not supplied:
            raise ValueError("At least one regional preference must be supplied.")
        if any(getattr(self, field) is None for field in supplied):
            raise ValueError("Supplied regional preferences cannot be null.")
        if len(self.change_reason.strip()) < 5:
            raise ValueError("A substantive reason for the regional settings change is required.")
        return self

INSTITUTIONAL_PROFILE_FIELDS = (
    "legal_entity_name",
    "legal_entity_type",
    "registration_jurisdiction",
    "registration_authority",
    "registration_number",
    "incorporation_date",
    "institution_type",
    "industry_sector",
    "activity_description",
    "brand_name",
    "website_url",
    "tagline",
    "primary_brand_color",
)


class WorkspaceInstitutionalProfileUpdate(BaseModel):
    """Partial, audited update contract for the workspace institutional profile."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=0, strict=True)
    change_reason: str = Field(min_length=5, max_length=500)

    legal_entity_name: str | None = Field(default=None, max_length=200)
    legal_entity_type: str | None = Field(default=None, max_length=80)
    registration_jurisdiction: str | None = Field(default=None, max_length=120)
    registration_authority: str | None = Field(default=None, max_length=160)
    registration_number: str | None = Field(default=None, max_length=120)
    incorporation_date: date | None = None
    institution_type: str | None = Field(default=None, max_length=100)
    industry_sector: str | None = Field(default=None, max_length=100)
    activity_description: str | None = Field(default=None, max_length=2000)
    brand_name: str | None = Field(default=None, max_length=200)
    website_url: str | None = Field(default=None, max_length=320)
    tagline: str | None = Field(default=None, max_length=300)
    primary_brand_color: str | None = Field(default=None, max_length=7)

    @field_validator(
        "legal_entity_name",
        "legal_entity_type",
        "registration_jurisdiction",
        "registration_authority",
        "registration_number",
        "institution_type",
        "industry_sector",
        "activity_description",
        "brand_name",
        "website_url",
        "tagline",
        "primary_brand_color",
        mode="before",
    )
    @classmethod
    def normalize_optional_text(cls, value):
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Institutional profile text fields must be strings or null.")
        return value.strip() or None

    @field_validator("change_reason", mode="before")
    @classmethod
    def normalize_change_reason(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("website_url")
    @classmethod
    def validate_website_url(cls, value):
        if value is None:
            return None
        try:
            parsed = urlsplit(value)
            # Accessing .port performs urllib's numeric/range validation.
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("Website URL must be a valid absolute HTTP or HTTPS URL.") from exc
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or not parsed.hostname
            or any(character.isspace() for character in parsed.netloc)
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError("Website URL must be an absolute HTTP or HTTPS URL without embedded credentials or whitespace.")
        return value

    @field_validator("primary_brand_color")
    @classmethod
    def validate_brand_color(cls, value):
        if value is not None:
            import re
            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
                raise ValueError("Primary brand color must use the #RRGGBB format.")
        return value

    @model_validator(mode="after")
    def validate_requested_fields(self):
        supplied = self.model_fields_set.intersection(INSTITUTIONAL_PROFILE_FIELDS)
        if not supplied:
            raise ValueError("At least one institutional profile field must be supplied.")
        if len(self.change_reason.strip()) < 5:
            raise ValueError("A change reason of at least five non-whitespace characters is required.")
        return self




class WorkspacePublicTrustPreferencesUpdate(BaseModel):
    """Partial update for the four workspace-wide Public Trust & Verification gates."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=0)
    change_reason: str = Field(min_length=5, max_length=500)
    public_profile_publication: bool | None = Field(default=None, strict=True)
    public_reports_and_certificates: bool | None = Field(default=None, strict=True)
    registered_recipient_file_distribution: bool | None = Field(default=None, strict=True)
    public_artifact_verification: bool | None = Field(default=None, strict=True)

    @field_validator("change_reason", mode="before")
    @classmethod
    def normalize_public_trust_change_reason(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_public_trust_update(self):
        fields = {
            "public_profile_publication",
            "public_reports_and_certificates",
            "registered_recipient_file_distribution",
            "public_artifact_verification",
        }
        supplied = self.model_fields_set.intersection(fields)
        if not supplied:
            raise ValueError("At least one Public Trust & Verification preference must be supplied.")
        if any(getattr(self, field) is None for field in supplied):
            raise ValueError("Supplied Public Trust & Verification preferences cannot be null.")
        if len(self.change_reason.strip()) < 5:
            raise ValueError("A substantive change reason of at least five non-whitespace characters is required.")
        return self
