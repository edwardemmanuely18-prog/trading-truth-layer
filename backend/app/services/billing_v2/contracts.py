from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


PlanKey = Literal["professional", "firm", "institutional"]
BillingInterval = Literal["month", "year"]


class CheckoutIntentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    plan_key: PlanKey
    billing_interval: BillingInterval
    idempotency_key: str = Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")


class CancellationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    # Batch 2.0 deliberately supports scheduled end-of-period cancellation only.
    # Immediate cancellation policy and provider execution are handled in later batches.
    idempotency_key: str = Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")


class BillingActionAccepted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command_id: str
    command_status: str
    requested_action: str
    effective_from: str | None = None
    provider_execution: str = "pending_processor"


class CheckoutIntentAccepted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    checkout_attempt_id: str
    checkout_status: str
    plan_key: str
    billing_interval: str
    currency: str
    amount_minor: int
    provider_checkout_url: str | None = None
    provider_execution: str = "pending_processor"
