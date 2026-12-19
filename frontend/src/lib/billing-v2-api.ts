import { apiFetch } from "@/lib/api";
import type {
  BillingCancellationAcceptedV2,
  BillingCheckoutIntentV2,
  BillingCheckoutStatusV2,
  BillingInvoiceV2,
  BillingSummaryV2,
  BillingTransactionV2,
  EffectiveEntitlementProjectionV2,
  PublicBillingCatalogueV2,
  WorkspaceBillingCatalogueV2,
  PageAccessDecisionV2,
  QuotaProjectionV2,
  BillingIntervalV2,
  WorkspaceNavigationEntitlementsV2,
} from "@/lib/billing-v2-contracts";

function workspacePath(workspaceId: number, suffix: string): string {
  if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
    throw new Error("A valid workspace ID is required.");
  }
  return `/billing/v2/workspaces/${workspaceId}${suffix}`;
}

export function getPublicBillingCatalogue(): Promise<PublicBillingCatalogueV2> {
  return apiFetch<PublicBillingCatalogueV2>("/billing/v2/catalogue/public");
}

export function getWorkspaceBillingCatalogue(workspaceId: number): Promise<WorkspaceBillingCatalogueV2> {
  return apiFetch<WorkspaceBillingCatalogueV2>(workspacePath(workspaceId, "/catalogue"), { cache: "no-store" });
}

export function getWorkspaceNavigationEntitlementsV2(
  workspaceId: number,
): Promise<WorkspaceNavigationEntitlementsV2> {
  if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
    throw new Error("A valid workspace ID is required.");
  }
  return apiFetch<WorkspaceNavigationEntitlementsV2>(
    `/entitlements/v2/workspaces/${workspaceId}/navigation`,
    { cache: "no-store" },
  );
}

export function getWorkspaceBillingSummary(workspaceId: number): Promise<BillingSummaryV2> {
  return apiFetch<BillingSummaryV2>(workspacePath(workspaceId, "/summary"));
}

export async function getWorkspaceBillingInvoices(workspaceId: number): Promise<BillingInvoiceV2[]> {
  const result = await apiFetch<{ workspace_id: number; invoices: BillingInvoiceV2[] }>(
    workspacePath(workspaceId, "/invoices?limit=100")
  );
  return Array.isArray(result.invoices) ? result.invoices : [];
}

export async function getWorkspaceBillingTransactions(workspaceId: number): Promise<BillingTransactionV2[]> {
  const result = await apiFetch<{ workspace_id: number; transactions: BillingTransactionV2[] }>(
    workspacePath(workspaceId, "/transactions?limit=100")
  );
  return Array.isArray(result.transactions) ? result.transactions : [];
}

export function createWorkspaceCheckout(
  workspaceId: number,
  payload: { plan_key: string; billing_interval: BillingIntervalV2; idempotency_key: string },
): Promise<BillingCheckoutIntentV2> {
  return apiFetch<BillingCheckoutIntentV2>(workspacePath(workspaceId, "/checkout"), {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getWorkspaceCheckoutStatus(
  workspaceId: number,
  checkoutAttemptId: string,
): Promise<BillingCheckoutStatusV2> {
  return apiFetch<BillingCheckoutStatusV2>(workspacePath(workspaceId, `/checkout/${encodeURIComponent(checkoutAttemptId)}`));
}

export function requestWorkspaceSubscriptionCancellation(
  workspaceId: number,
  subscriptionId: string,
  idempotencyKey: string,
): Promise<BillingCancellationAcceptedV2> {
  return apiFetch<BillingCancellationAcceptedV2>(
    workspacePath(workspaceId, `/subscriptions/${encodeURIComponent(subscriptionId)}/cancel`),
    {
      method: "POST",
      body: JSON.stringify({ idempotency_key: idempotencyKey }),
    },
  );
}

export function getPageAccessDecision(
  workspaceId: number,
  entitlementKey: string,
): Promise<PageAccessDecisionV2> {
  if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
    throw new Error("A valid workspace ID is required.");
  }
  if (!entitlementKey || entitlementKey.length > 128) {
    throw new Error("A valid page entitlement key is required.");
  }
  return apiFetch<PageAccessDecisionV2>(
    `/entitlements/v2/workspaces/${workspaceId}/page-access/${encodeURIComponent(entitlementKey)}`
  );
}

export type WorkspaceEntitlementReconciliationResultV2 = {
  workspace_id: number;
  reconciliation: {
    workspace_id: number;
    grant_source: string;
    plan_version_id: string | null;
    subscription_id: string | null;
    materialized_grants: number;
    ended_fallback_grants: number;
    skipped_internal_workspace: boolean;
  };
  effective_entitlements: EffectiveEntitlementProjectionV2;
};

export function reconcileWorkspacePlanEntitlements(
  workspaceId: number,
): Promise<WorkspaceEntitlementReconciliationResultV2> {
  if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
    throw new Error("A valid workspace ID is required.");
  }
  return apiFetch<WorkspaceEntitlementReconciliationResultV2>(
    `/entitlements/v2/workspaces/${workspaceId}/reconcile`,
    { method: "POST" },
  );
}

export function getEffectiveEntitlementProjection(
  workspaceId: number,
): Promise<EffectiveEntitlementProjectionV2> {
  if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
    throw new Error("A valid workspace ID is required.");
  }
  return apiFetch<EffectiveEntitlementProjectionV2>(`/entitlements/v2/workspaces/${workspaceId}/effective`);
}

export function getWorkspaceQuotaProjection(
  workspaceId: number,
  quotaKey: string,
): Promise<QuotaProjectionV2> {
  if (!Number.isSafeInteger(workspaceId) || workspaceId <= 0) {
    throw new Error("A valid workspace ID is required.");
  }
  return apiFetch<QuotaProjectionV2>(`/entitlements/v2/workspaces/${workspaceId}/quotas/${encodeURIComponent(quotaKey)}`);
}
