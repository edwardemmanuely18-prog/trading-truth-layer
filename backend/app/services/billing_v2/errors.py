from __future__ import annotations


class BillingV2Error(Exception):
    """Typed billing-domain error suitable for safe API translation."""

    def __init__(self, code: str, message: str, http_status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


class BillingAccountNotProvisioned(BillingV2Error):
    def __init__(self) -> None:
        super().__init__(
            "billing_account_not_provisioned",
            "This workspace does not yet have a Billing V2 account mapping.",
            409,
        )


class PlanNotPurchasable(BillingV2Error):
    def __init__(self) -> None:
        super().__init__(
            "plan_not_purchasable",
            "The requested plan and billing interval are not published for purchase.",
            409,
        )


class BillingRecordNotFound(BillingV2Error):
    def __init__(self, resource: str) -> None:
        super().__init__(
            "billing_record_not_found",
            f"The requested {resource} was not found in this workspace.",
            404,
        )


class BillingAccountMappingAmbiguous(BillingV2Error):
    def __init__(self) -> None:
        super().__init__(
            "billing_account_mapping_ambiguous",
            "The workspace has an inconsistent Billing V2 account mapping. Contact support.",
            500,
        )


class BillingIdempotencyConflict(BillingV2Error):
    def __init__(self) -> None:
        super().__init__(
            "billing_idempotency_key_reused",
            "This idempotency key was already used for a different billing request.",
            409,
        )


class ActiveSubscriptionExists(BillingV2Error):
    def __init__(self) -> None:
        super().__init__(
            "active_subscription_exists",
            "This billing account already has a pending or active subscription. Use an authorized subscription change flow instead.",
            409,
        )


class CheckoutAlreadyInProgress(BillingV2Error):
    def __init__(self) -> None:
        super().__init__(
            "checkout_already_in_progress",
            "A checkout attempt is already open for this billing account. Complete it or wait for it to expire before starting another.",
            409,
        )


class CancellationAlreadyPending(BillingV2Error):
    def __init__(self) -> None:
        super().__init__(
            "cancellation_already_pending",
            "A subscription cancellation request is already pending provider confirmation.",
            409,
        )
