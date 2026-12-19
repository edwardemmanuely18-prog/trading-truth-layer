export type BillingIntervalV2 = "month" | "year";

export type PublishedBillingPriceV2 = {
  plan_key: string;
  plan_label: string;
  version_number?: number;
  billing_interval: BillingIntervalV2;
  currency: string;
  amount_minor: number;
};

export type PublicBillingCatalogueV2 = {
  currency_baseline: string;
  plans: PublishedBillingPriceV2[];
  checkout_enabled: boolean;
  commercial_status: "publication_pending" | "activation_pending" | "operational";
  processor_environment?: "sandbox" | "production" | null;
};

export type WorkspaceBillingCatalogueV2 = {
  workspace_id: number;
  currency_baseline: string;
  plans: PublishedBillingPriceV2[];
  checkout_enabled: boolean;
  checkout_mode: "product_wide" | "restricted_live_acceptance" | "activation_pending";
  commercial_status: "publication_pending" | "activation_pending" | "operational" | "restricted_live_acceptance";
  processor_environment?: "sandbox" | "production" | null;
};

export type EffectiveEntitlementV2 = {
  value: unknown;
  entitlement_type: string;
  value_type: string;
  unit_label?: string | null;
  enforcement_class: string;
  quota_window?: string | null;
  grant_source?: string;
  source_reference?: string | null;
  billing_account_id?: string | null;
  effective_from?: string | null;
  effective_until?: string | null;
  grant_id?: string;
};

export type EffectiveEntitlementProjectionV2 = {
  workspace_id: number;
  effective_at: string;
  snapshot: {
    revision: number;
    sha256: string;
    created_at: string;
    schema_version?: string | null;
  } | null;
  snapshot_available: boolean;
  snapshot_verified: boolean;
  entitlements: Record<string, EffectiveEntitlementV2>;
  blocked_entitlements: Record<string, string>;
  projection_source: string;
  calculation_version: string;
};

export type WorkspaceNavigationEntitlementsV2 = {
  workspace_id: number;
  enabled: boolean;
  effective_at: string | null;
  domain_access: Record<string, string>;
  domains: Record<string, boolean>;
  pages: Record<string, boolean>;
  page_reasons: Record<string, string | null>;
  operations: Record<string, boolean>;
  quota_limits: Record<string, {
    limit: string;
    unit_label?: string | null;
    window_type?: string | null;
  }>;
  quota_usage: Record<string, {
    status: "available" | "disabled" | "unavailable";
    reason?: string;
    used?: string;
    reserved?: string;
    remaining?: string;
    over_limit?: string;
    window_start?: string | null;
    window_end?: string | null;
  }>;
  projection_source?: string;
};

export type PageAccessDecisionV2 = {
  workspace_id: number;
  entitlement_key: string;
  granted: boolean;
  reason?: string | null;
  effective_at: string;
};

export type QuotaProjectionV2 = {
  workspace_id: number;
  quota_key: string;
  unit_label: string;
  window_type: string;
  window_start: string;
  window_end: string;
  limit: string;
  used: string;
  reserved: string;
  remaining: string;
  over_limit: string;
};

export type BillingSubscriptionV2 = {
  subscription_id: string;
  subscription_status: string;
  current_period_start?: string | null;
  current_period_end?: string | null;
  past_due_since?: string | null;
  grace_period_ends_at?: string | null;
  cancel_at_period_end?: boolean;
  scheduled_change?: unknown;
  created_at?: string | null;
  plan_key: string;
  plan_label: string;
  version_number: number;
  billing_interval?: BillingIntervalV2 | null;
  currency?: string | null;
  amount_minor?: number | null;
};

export type BillingSummaryV2 = {
  workspace_id: number;
  workspace_plan_key?: string | null;
  workspace_plan_label?: string | null;
  billing_account_type: string;
  billing_account_status: string;
  subscription: BillingSubscriptionV2 | null;
  commercial_authority: "billing_v2" | string;
  provider: "paddle" | string;
};

export type BillingCheckoutIntentV2 = {
  workspace_id: number;
  checkout_attempt_id: string;
  checkout_status: string;
  plan_key: string;
  billing_interval: BillingIntervalV2;
  currency?: string | null;
  amount_minor?: number | null;
  provider_checkout_url?: string | null;
  provider_execution: string;
  message?: string;
};

export type BillingCheckoutStatusV2 = {
  workspace_id: number;
  checkout_attempt_id: string;
  checkout_status: string;
  paddle_transaction_id?: string | null;
  checkout_url?: string | null;
  expires_at?: string | null;
  created_at?: string | null;
  plan_key?: string | null;
  billing_interval?: BillingIntervalV2 | null;
  currency?: string | null;
  amount_minor?: number | null;
  processor_status?: string | null;
  last_processor_error_code?: string | null;
};

export type BillingInvoiceV2 = {
  billing_invoice_id: string;
  billing_transaction_id: string;
  invoice_status: string;
  currency: string;
  total_minor: number;
  invoice_url?: string | null;
  issued_at?: string | null;
  due_at?: string | null;
  paid_at?: string | null;
  created_at?: string | null;
};

export type BillingTransactionV2 = {
  billing_transaction_id: string;
  subscription_id?: string | null;
  transaction_status: string;
  currency: string;
  subtotal_minor: number;
  tax_minor: number;
  total_minor: number;
  provider_occurred_at?: string | null;
  created_at?: string | null;
};

export type BillingCancellationAcceptedV2 = {
  workspace_id: number;
  command_id: string;
  command_status: string;
  requested_action: string;
  effective_from: string;
  provider_execution: string;
};

export function groupPublishedPrices(prices: readonly PublishedBillingPriceV2[]) {
  const order = ["professional", "firm", "institutional"];
  const grouped = new Map<string, PublishedBillingPriceV2[]>();

  for (const price of prices) {
    const current = grouped.get(price.plan_key) ?? [];
    current.push(price);
    grouped.set(price.plan_key, current);
  }

  return [...grouped.entries()]
    .map(([planKey, rows]) => ({
      planKey,
      planLabel: rows[0]?.plan_label ?? planKey,
      versionNumber: rows[0]?.version_number ?? 0,
      prices: [...rows].sort((a, b) =>
        a.billing_interval === b.billing_interval
          ? a.amount_minor - b.amount_minor
          : a.billing_interval === "month" ? -1 : 1
      ),
    }))
    .sort((a, b) => {
      const ai = order.indexOf(a.planKey);
      const bi = order.indexOf(b.planKey);
      return (ai < 0 ? 99 : ai) - (bi < 0 ? 99 : bi) || a.planLabel.localeCompare(b.planLabel);
    });
}

export function formatMinorAmount(amountMinor: number, currency: string): string {
  const amount = Number(amountMinor);
  if (!Number.isFinite(amount)) return "—";
  const code = String(currency || "USD").toUpperCase();
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency: code,
      maximumFractionDigits: 2,
    }).format(amount / 100);
  } catch {
    return `${(amount / 100).toFixed(2)} ${code}`;
  }
}

export function isSecureExternalUrl(value: string | null | undefined): value is string {
  if (!value || value.length > 2048) return false;
  try {
    const parsed = new URL(value);
    return parsed.protocol === "https:" && Boolean(parsed.hostname) && !parsed.username && !parsed.password;
  } catch {
    return false;
  }
}

export function checkoutStatusAction(status: string, checkoutUrl?: string | null): "redirect" | "completed" | "failed" | "pending" {
  const normalized = String(status || "").toLowerCase();
  if (normalized === "provider_pending" && isSecureExternalUrl(checkoutUrl)) return "redirect";
  if (normalized === "completed") return "completed";
  if (normalized === "failed" || normalized === "expired") return "failed";
  return "pending";
}

export function isPageAccessGranted(decision: PageAccessDecisionV2 | null | undefined): boolean {
  return decision?.granted === true;
}

export function createBillingIdempotencyKey(prefix: string): string {
  const normalized = String(prefix || "billing").replace(/[^A-Za-z0-9._:-]/g, "-").slice(0, 24);
  const random = typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 14)}`;
  return `${normalized}:${random}`;
}
