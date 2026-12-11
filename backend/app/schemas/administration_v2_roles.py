"""Request contracts for Roles & Permissions V2."""
from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.administration_v2_members import (
    AccessScopeInput,
    DomainAccessInput,
)


ProfileCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{2,63}$", strip_whitespace=True, to_lower=True)]


class AccessProfileCreateInput(BaseModel):
    profile_code: ProfileCode
    name: str = Field(min_length=3, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    domain_access: list[DomainAccessInput] = Field(default_factory=list)
    change_reason: str = Field(min_length=10, max_length=2000)


class AccessProfileVersionCreateInput(BaseModel):
    domain_access: list[DomainAccessInput] = Field(default_factory=list)
    change_reason: str = Field(min_length=10, max_length=2000)


class AccessProfileAssignmentInput(BaseModel):
    profile_version_id: int = Field(gt=0)
    reason: str = Field(min_length=10, max_length=2000)
    overrides: list[DomainAccessInput] = Field(default_factory=list)
    scopes: list[AccessScopeInput] = Field(default_factory=list)


class AccessProfileArchiveInput(BaseModel):
    reason: str = Field(min_length=10, max_length=2000)


class AccessProfileVersionRetireInput(BaseModel):
    reason: str = Field(min_length=10, max_length=2000)


class AccessElevatedDecisionInput(BaseModel):
    """Reasoned, separately governed elevated permission decision."""

    reason: str = Field(min_length=10, max_length=2000)
