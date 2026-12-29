"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import Navbar from "@/components/Navbar";
import PlanComparison from "@/components/billing/PlanComparison";
import { useWorkspaceTime } from "@/components/WorkspaceTimeProvider";
import { formatWorkspaceDateTime } from "@/lib/workspace-time";
import { getApiErrorCode, isApiError } from "@/lib/api";
import { useAuth } from "@/components/AuthProvider";
import { normalizeBillingInterval, normalizeBillingPlanKey } from "@/lib/active-workspace-context";
import {
  createWorkspaceCheckout,
  getEffectiveEntitlementProjection,
  getWorkspaceBillingCatalogue,
  getWorkspaceBillingInvoices,
  getWorkspaceBillingSummary,
  getWorkspaceBillingTransactions,
  getWorkspaceCheckoutStatus,
  getWorkspaceNavigationEntitlementsV2,
  requestWorkspaceSubscriptionCancellation,
} from "@/lib/billing-v2-api";
import {
  checkoutStatusAction,
  createBillingIdempotencyKey,
  formatMinorAmount,
  groupPublishedPrices,
  isSecureExternalUrl,
  type BillingCheckoutStatusV2,
  type BillingIntervalV2,
  type BillingInvoiceV2,
  type BillingSummaryV2,
  type BillingTransactionV2,
  type EffectiveEntitlementProjectionV2,
  type PublishedBillingPriceV2,
  type WorkspaceNavigationEntitlementsV2,
} from "@/lib/billing-v2-contracts";

const BLOCKED_CHECKOUT_STATUSES = new Set(["pending", "trialing", "active", "past_due", "paused"]);

function displayLabel(value: unknown): string {
  return String(value ?? "—").replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
}

const DOMAIN_LABELS: Record<string, string> = {
  dashboard: "Dashboard",
  evidence_acquisition: "Evidence Acquisition",
  acquisition: "Evidence Acquisition",
  evidence_registry: "Evidence Registry",
  registry: "Evidence Registry",
  claim_operations: "Claim Operations",
  claims: "Claim Operations",
  market_environment: "Market Environment",
  trust_intelligence: "Trust Intelligence",
  investigation: "Investigation Center",
  investigation_center: "Investigation Center",
  iis: "Investigation Center",
  public_trust: "Public Trust Layer",
  public_trust_layer: "Public Trust Layer",
  administration: "Administration",
  admin: "Administration",
};

const QUOTA_LABELS: Record<string, string> = {
  "quota.accounts": "Connected accounts",
  "quota.api_requests.monthly": "API requests",
  "quota.claims.monthly": "Claims",
  "quota.external_requests.monthly": "External requests",
  "quota.iean.external_requests.monthly": "IEAN external requests",
  "quota.iec.active_grants": "Active connectivity grants",
  "quota.iec.institutions": "Registered institutions",
  "quota.iec.internal_systems": "Registered internal systems",
  "quota.iec.provider_sources": "Provider sources",
  "quota.investigations.active": "Active investigations",
  "quota.provider_connections": "Provider connections",
  "quota.records.monthly": "Evidence records",
  "quota.seats": "Team seats",
  "quota.storage.bytes": "Storage",
  "quota.workspaces": "Workspaces",
};

function formatQuotaValue(value: unknown, key: string, unitLabel?: string | null): string {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return String(value ?? "—");
  if (key === "quota.storage.bytes") {
    const gib = numeric / (1024 ** 3);
    if (gib >= 1024) return `${(gib / 1024).toFixed(1)} TB`;
    return `${gib.toFixed(gib >= 100 ? 0 : 1)} GB`;
  }
  const formatted = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(numeric);
  return unitLabel ? `${formatted} ${unitLabel}` : formatted;
}

function quotaWindowLabel(value?: string | null): string {
  const normalized = String(value ?? "").toLowerCase();
  if (normalized.includes("month")) return "per month";
  if (normalized.includes("day")) return "per day";
  if (normalized.includes("year")) return "per year";
  return "total allowance";
}

type PlanCardProfile = {
  eyebrow: string;
  description: string;
  seats: string;
  workspaces: string;
  providerConnections: string;
  highlights: string[];
};

const PLAN_CARD_PROFILES: Record<string, PlanCardProfile> = {
  professional: {
    eyebrow: "For independent operators",
    description: "A focused workspace for governed evidence, claims and core trading-trust workflows.",
    seats: "3 seats",
    workspaces: "1 workspace",
    providerConnections: "3 connections",
    highlights: [
      "Core dashboard analytics",
      "Standard evidence connectors",
      "Claim creation and verification",
    ],
  },
  firm: {
    eyebrow: "For growing teams",
    description: "A collaborative operating layer with advanced analytics and team review workflows.",
    seats: "10 seats",
    workspaces: "3 workspaces",
    providerConnections: "10 connections",
    highlights: [
      "Advanced dashboard analytics",
      "Team review workflows",
      "Extended evidence lineage",
    ],
  },
  institutional: {
    eyebrow: "Complete platform coverage",
    description: "Full published page coverage with investigation and institutional connectivity capabilities.",
    seats: "25 seats",
    workspaces: "10 workspaces",
    providerConnections: "25 connections",
    highlights: [
      "All 53 published plan pages",
      "Investigation Center access",
      "Institutional connectivity",
    ],
  },
};

function getUsagePercent(used: unknown, reserved: unknown, limit: unknown): number | null {
  const total = Number(limit);
  const consumed = Number(used ?? 0) + Number(reserved ?? 0);
  if (!Number.isFinite(total) || total <= 0 || !Number.isFinite(consumed)) return null;
  return Math.min(100, Math.max(0, Math.round((consumed / total) * 100)));
}


function checkoutFailureMessage(error: unknown): string {
  if (!isApiError(error)) {
    return "The checkout request could not reach the billing service. No Paddle checkout was confirmed. Retry once the connection is restored.";
  }

  const parts = [`Checkout request rejected (HTTP ${error.status}).`];
  const code = error.payload?.code;
  const message = error.payload?.message || error.payload?.detail;
  const reference = error.payload?.request_id || error.payload?.cf_ray_id;

  if (code) parts.push(`Code: ${displayLabel(code)}.`);
  if (message) parts.push(message);
  if (reference) parts.push(`Support reference: ${reference}.`);

  return parts.join(" ");
}


function billingReadErrorMessage(error: unknown): string {
  switch (getApiErrorCode(error)) {
    case "billing_v2_disabled":
      return "Billing information is temporarily unavailable for this workspace. Please try again later or contact your administrator.";
    case "billing_account_not_provisioned":
      return "A billing account has not yet been linked to this workspace. Subscription status cannot be confirmed.";
    case "billing_account_mapping_ambiguous":
      return "The workspace has an inconsistent billing-account mapping. Billing access is temporarily blocked pending administrator review.";
    case "missing_workspace_capability":
      return "Your current workspace role does not have the billing-read authority required to view this workspace's billing records.";
    default:
      return "Billing details are temporarily unavailable for this workspace. Please try again later or contact your workspace administrator.";
  }
}

function entitlementReadErrorMessage(error: unknown): string {
  switch (getApiErrorCode(error)) {
    case "entitlements_v2_disabled":
      return "Plan access information is temporarily unavailable. Your existing workspace access permissions remain in effect.";
    case "usage_metering_v2_disabled":
      return "Usage information is not currently available. Your existing workspace access permissions remain in effect.";
    default:
      return "Plan access details could not be retrieved. Workspace access controls remain enforced.";
  }
}

function statusClass(value: string): string {
  const normalized = value.toLowerCase();
  if (["active", "paid", "completed", "issued"].includes(normalized)) return "bg-emerald-50 text-emerald-800 ring-emerald-200";
  if (["past_due", "pending", "processing", "scheduled", "provider_pending"].includes(normalized)) return "bg-amber-50 text-amber-800 ring-amber-200";
  if (["failed", "cancelled", "expired", "void"].includes(normalized)) return "bg-rose-50 text-rose-800 ring-rose-200";
  return "bg-slate-100 text-slate-700 ring-slate-200";
}

function StatusPill({ value }: { value: string }) {
  return <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold capitalize ring-1 ring-inset ${statusClass(value)}`}>{displayLabel(value)}</span>;
}

function Panel({ title, children, action }: { title: string; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4 sm:px-6">
        <h2 className="text-base font-semibold text-slate-950">{title}</h2>
        {action}
      </div>
      <div className="p-5 sm:p-6">{children}</div>
    </section>
  );
}

export default function WorkspaceBillingConsole() {
  const params = useParams<{ workspaceId: string }>();
  const { workspaces } = useAuth();
  const {
    timezone: workspaceTimezone,
    locale: workspaceLocale,
    dateFormat: workspaceDateFormat,
    status: workspaceTimeStatus,
  } = useWorkspaceTime();
  const workspaceId = Number(params.workspaceId);
  const validWorkspace = Number.isSafeInteger(workspaceId) && workspaceId > 0;

  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [catalogueUnavailable, setCatalogueUnavailable] = useState(false);
  const [checkoutEnabled, setCheckoutEnabled] = useState(false);
  const [checkoutMode, setCheckoutMode] = useState<"product_wide" | "restricted_live_acceptance" | "activation_pending">("activation_pending");
  const [processorEnvironment, setProcessorEnvironment] = useState<"sandbox" | "production" | null>(null);
  const [entitlementUnavailableMessage, setEntitlementUnavailableMessage] = useState<string | null>(null);
  const [optionalErrors, setOptionalErrors] = useState<string[]>([]);
  const [prices, setPrices] = useState<PublishedBillingPriceV2[]>([]);
  const [summary, setSummary] = useState<BillingSummaryV2 | null>(null);
  const [invoices, setInvoices] = useState<BillingInvoiceV2[]>([]);
  const [transactions, setTransactions] = useState<BillingTransactionV2[]>([]);
  const [entitlements, setEntitlements] = useState<EffectiveEntitlementProjectionV2 | null>(null);
  const [quotaProjection, setQuotaProjection] = useState<Pick<WorkspaceNavigationEntitlementsV2, "quota_limits" | "quota_usage">>({ quota_limits: {}, quota_usage: {} });
  const [navigationEntitlements, setNavigationEntitlements] = useState<WorkspaceNavigationEntitlementsV2 | null>(null);
  const [selectedPlan, setSelectedPlan] = useState("professional");
  const [billingInterval, setBillingInterval] = useState<BillingIntervalV2>("month");
  const [checkoutBusy, setCheckoutBusy] = useState(false);
  const [cancellationBusy, setCancellationBusy] = useState(false);
  const [checkoutAttemptId, setCheckoutAttemptId] = useState<string | null>(null);
  const [checkoutStatus, setCheckoutStatus] = useState<BillingCheckoutStatusV2 | null>(null);
  const [checkoutMessage, setCheckoutMessage] = useState<string | null>(null);
  const [checkoutPolling, setCheckoutPolling] = useState(false);
  const [actionMessage, setActionMessage] = useState<string | null>(null);

  useEffect(() => {
    // Registration and post-MFA onboarding carry a validated published offer
    // in the Billing URL. Restore it before billing data finishes loading.
    const query = new URLSearchParams(window.location.search);
    const requestedPlan = normalizeBillingPlanKey(query.get("plan"));
    const requestedInterval = normalizeBillingInterval(query.get("interval"));

    if (requestedPlan && requestedPlan !== "sandbox") {
      setSelectedPlan(requestedPlan);
    }
    if (requestedInterval) {
      setBillingInterval(requestedInterval);
    }
  }, []);

  const formatBillingDate = useCallback((value?: string | null): string => {
    if (!value) return "—";
    if (workspaceTimeStatus === "loading") return "Loading workspace time…";
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) return "—";
    return formatWorkspaceDateTime(
      parsed,
      workspaceTimezone,
      {
        year: "numeric",
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        timeZoneName: "short",
      },
      workspaceLocale,
      workspaceDateFormat,
    );
  }, [workspaceDateFormat, workspaceLocale, workspaceTimeStatus, workspaceTimezone]);

  const workspaceTimezoneLabel = workspaceTimeStatus === "ready"
    ? workspaceTimezone
    : workspaceTimeStatus === "loading"
      ? "Loading workspace time…"
      : "UTC fallback — workspace regional settings unavailable";

  const publishedPlans = useMemo(
    () => groupPublishedPrices(prices.filter((price) => price.plan_key !== "sandbox")),
    [prices],
  );
  const currentWorkspace = workspaces.find((workspace) => workspace.workspace_id === workspaceId) ?? null;
  const subscription = summary?.subscription ?? null;
  const workspacePlanKey = String(summary?.workspace_plan_key ?? "").toLowerCase();
  const hasProviderBillingActivity = transactions.length > 0;
  const isBillingReconciliationPending = !subscription && hasProviderBillingActivity;
  const isSandboxActive = workspacePlanKey === "sandbox" && !subscription && !hasProviderBillingActivity;
  const subscriptionStatus = String(subscription?.subscription_status ?? "").toLowerCase();
  const checkoutBlocked = BLOCKED_CHECKOUT_STATUSES.has(subscriptionStatus) || !checkoutEnabled;
  const canCancel = Boolean(
    subscription &&
    ["active", "trialing", "past_due"].includes(subscriptionStatus) &&
    !subscription.cancel_at_period_end
  );
  const selectedPublishedPrice = prices.find(
    (price) => price.plan_key === selectedPlan
      && price.plan_key !== "sandbox"
      && price.billing_interval === billingInterval,
  );

  const domainCards = useMemo(
    () => Object.entries(navigationEntitlements?.domains ?? {})
      .map(([key, included]) => ({
        key,
        label: DOMAIN_LABELS[key] ?? displayLabel(key),
        included: included === true,
      }))
      .sort((a, b) => a.label.localeCompare(b.label)),
    [navigationEntitlements],
  );

  const pageAccessSummary = useMemo(() => {
    const pageValues = Object.values(navigationEntitlements?.pages ?? {});
    const operationValues = Object.values(navigationEntitlements?.operations ?? {});
    return {
      pagesGranted: pageValues.filter(Boolean).length,
      pagesTotal: pageValues.length,
      operationsGranted: operationValues.filter(Boolean).length,
      operationsTotal: operationValues.length,
      lockedPages: pageValues.filter((value) => !value).length,
    };
  }, [navigationEntitlements]);

  const quotaCards = useMemo(
    () => Object.entries(quotaProjection.quota_limits)
      .map(([key, limit]) => ({
        key,
        label: QUOTA_LABELS[key] ?? displayLabel(key.replace(/^quota\\./, "")),
        limit: limit.limit,
        unitLabel: limit.unit_label,
        window: quotaWindowLabel(limit.window_type),
        usage: quotaProjection.quota_usage[key],
      }))
      .sort((a, b) => a.label.localeCompare(b.label)),
    [quotaProjection],
  );

  const load = useCallback(async () => {
    if (!validWorkspace) {
      setLoadError("The workspace identifier is invalid.");
      setLoading(false);
      return;
    }

    setLoading(true);
    setLoadError(null);
    setOptionalErrors([]);

    const [catalogueResult, summaryResult, invoiceResult, transactionResult, entitlementResult, navigationResult] = await Promise.allSettled([
      getWorkspaceBillingCatalogue(workspaceId),
      getWorkspaceBillingSummary(workspaceId),
      getWorkspaceBillingInvoices(workspaceId),
      getWorkspaceBillingTransactions(workspaceId),
      getEffectiveEntitlementProjection(workspaceId),
      getWorkspaceNavigationEntitlementsV2(workspaceId),
    ]);

    const coreErrors: string[] = [];
    const secondaryErrors: string[] = [];

    if (catalogueResult.status === "fulfilled") {
      setPrices(Array.isArray(catalogueResult.value.plans) ? catalogueResult.value.plans : []);
      setCheckoutEnabled(catalogueResult.value.checkout_enabled === true);
      setCheckoutMode(catalogueResult.value.checkout_mode ?? "activation_pending");
      setProcessorEnvironment(catalogueResult.value.processor_environment ?? null);
      setCatalogueUnavailable(false);
    } else {
      // Catalogue publication is independent from the workspace billing account.
      // A catalogue outage must not hide a successfully retrieved account/subscription.
      setPrices([]);
      setCheckoutEnabled(false);
      setCheckoutMode("activation_pending");
      setProcessorEnvironment(null);
      setCatalogueUnavailable(true);
    }

    if (summaryResult.status === "fulfilled") {
      setSummary(summaryResult.value);
    } else {
      setSummary(null);
      coreErrors.push(billingReadErrorMessage(summaryResult.reason));
    }

    if (invoiceResult.status === "fulfilled") setInvoices(invoiceResult.value);
    else {
      setInvoices([]);
      secondaryErrors.push("Invoice history is temporarily unavailable.");
    }

    if (transactionResult.status === "fulfilled") setTransactions(transactionResult.value);
    else {
      setTransactions([]);
      secondaryErrors.push("Transaction history is temporarily unavailable.");
    }

    if (entitlementResult.status === "fulfilled") {
      setEntitlements(entitlementResult.value);
      setEntitlementUnavailableMessage(null);
    } else {
      setEntitlements(null);
      setEntitlementUnavailableMessage(entitlementReadErrorMessage(entitlementResult.reason));
      secondaryErrors.push("Effective plan access could not be retrieved.");
    }

    if (navigationResult.status === "fulfilled") {
      setNavigationEntitlements(navigationResult.value);
      setQuotaProjection({
        quota_limits: navigationResult.value.quota_limits ?? {},
        quota_usage: navigationResult.value.quota_usage ?? {},
      });
      const unavailableQuotaCount = Object.values(navigationResult.value.quota_usage ?? {})
        .filter((projection) => projection.status !== "available").length;
      if (unavailableQuotaCount > 0) {
        secondaryErrors.push(
          `${unavailableQuotaCount} usage projection(s) are not currently available. Where a source mapping is not validated, TTL will show the reason rather than an inferred usage value.`,
        );
      }
    } else {
      setNavigationEntitlements(null);
      setQuotaProjection({ quota_limits: {}, quota_usage: {} });
      secondaryErrors.push("Workspace usage projections are temporarily unavailable. Workspace access controls remain enforced.");
    }

    setOptionalErrors(secondaryErrors);
    setLoadError(coreErrors.length ? coreErrors.join(" ") : null);
    setLoading(false);
  }, [validWorkspace, workspaceId]);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const query = new URLSearchParams(window.location.search);
    const requestedPlan = query.get("plan");
    const requestedInterval = query.get("interval");
    if (requestedPlan && ["professional", "firm", "institutional"].includes(requestedPlan)) setSelectedPlan(requestedPlan);
    if (requestedInterval === "month" || requestedInterval === "year") setBillingInterval(requestedInterval);
  }, []);

  useEffect(() => {
    if (!checkoutAttemptId || !checkoutPolling || !validWorkspace) return;
    let active = true;
    let elapsed = 0;
    let inFlight = false;

    const poll = async () => {
      if (!active || inFlight) return;
      inFlight = true;
      try {
        const result = await getWorkspaceCheckoutStatus(workspaceId, checkoutAttemptId);
        if (!active) return;
        setCheckoutStatus(result);
        const action = checkoutStatusAction(result.checkout_status, result.checkout_url);
        if (action === "redirect" && isSecureExternalUrl(result.checkout_url)) {
          setCheckoutPolling(false);
          window.location.assign(result.checkout_url);
          return;
        }
        if (action === "completed") {
          setCheckoutPolling(false);
          setCheckoutBusy(false);
          setCheckoutMessage("Paddle has confirmed checkout completion. Refreshing the workspace billing record.");
          await load();
          return;
        }
        if (action === "failed") {
          setCheckoutPolling(false);
          setCheckoutBusy(false);
          setCheckoutMessage("The payment processor could not complete this checkout. Please try again or contact support.");
          return;
        }
        elapsed += 1;
        if (elapsed >= 45) {
          setCheckoutPolling(false);
          setCheckoutMessage("The checkout request is still being processed. This page has stopped automatic status checks; use Refresh status to continue safely.");
        }
      } catch {
        if (!active) return;
        setCheckoutPolling(false);
        setCheckoutMessage("Checkout status could not be retrieved. Please retry shortly.");
      } finally {
        inFlight = false;
      }
    };

    void poll();
    const timer = window.setInterval(() => { void poll(); }, 2000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [checkoutAttemptId, checkoutPolling, load, validWorkspace, workspaceId]);

  const beginCheckout = async () => {
    if (selectedPlan === "sandbox" || !selectedPublishedPrice || checkoutBlocked || checkoutBusy) return;
    setCheckoutBusy(true);
    setCheckoutMessage(null);
    setActionMessage(null);
    setCheckoutStatus(null);
    try {
      const result = await createWorkspaceCheckout(workspaceId, {
        plan_key: selectedPlan,
        billing_interval: billingInterval,
        idempotency_key: createBillingIdempotencyKey("ttl-checkout"),
      });
      setCheckoutAttemptId(result.checkout_attempt_id);
      setCheckoutStatus({
        workspace_id: workspaceId,
        checkout_attempt_id: result.checkout_attempt_id,
        checkout_status: result.checkout_status,
        checkout_url: result.provider_checkout_url ?? null,
        plan_key: result.plan_key,
        billing_interval: result.billing_interval,
        currency: result.currency,
        amount_minor: result.amount_minor,
      });
      setCheckoutPolling(true);
      setCheckoutMessage("Checkout request accepted. Waiting for the Paddle billing processor to create a secure checkout session.");
    } catch (error) {
      setCheckoutBusy(false);
      setCheckoutMessage(checkoutFailureMessage(error));
    }
  };

  const refreshCheckoutStatus = async () => {
    if (!checkoutAttemptId || !validWorkspace) return;
    setCheckoutPolling(true);
    setCheckoutMessage("Resuming checkout status checks.");
  };

  const cancelSubscription = async () => {
    if (!subscription || !canCancel || cancellationBusy) return;
    const confirmed = window.confirm("Schedule this subscription to end at the next billing period? Your current workspace access remains in effect until the scheduled end takes effect.");
    if (!confirmed) return;
    setCancellationBusy(true);
    setActionMessage(null);
    try {
      const result = await requestWorkspaceSubscriptionCancellation(
        workspaceId,
        subscription.subscription_id,
        createBillingIdempotencyKey("ttl-cancel"),
      );
      setActionMessage(`Cancellation request accepted (${displayLabel(result.command_status)}). The requested effective point is ${displayLabel(result.effective_from)}. The billing processor will execute the scheduled change.`);
      await load();
    } catch {
      setActionMessage("The cancellation request could not be submitted. Please try again or contact support.");
    } finally {
      setCancellationBusy(false);
    }
  };

  const openInvoice = (invoice: BillingInvoiceV2) => {
    if (!isSecureExternalUrl(invoice.invoice_url)) return;
    window.open(invoice.invoice_url, "_blank", "noopener,noreferrer");
  };

  if (!validWorkspace) {
    return <div className="p-8 text-sm text-rose-700">Invalid workspace identifier.</div>;
  }

  return (
    <>
      <Navbar workspaceId={workspaceId} />
      <main className="mx-auto w-full max-w-[1440px] space-y-7 px-4 py-8 sm:px-6 lg:px-9">
        <header className="relative isolate overflow-hidden rounded-[26px] border border-slate-800 bg-[#07172d] px-6 py-7 text-white shadow-[0_18px_50px_rgba(2,8,23,0.14)] sm:px-8 sm:py-9"><div aria-hidden="true" className="pointer-events-none absolute -right-16 -top-20 -z-10 h-64 w-64 rounded-full bg-blue-500/15 blur-3xl" /><div className="flex flex-col gap-5 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <div className="text-[10px] font-bold uppercase tracking-[0.22em] text-blue-200">Administration · Commercial authority</div>
            <h1 className="mt-3 text-3xl font-semibold tracking-tight text-white sm:text-4xl">Workspace billing</h1>
            <p className="mt-3 max-w-3xl text-sm leading-7 text-slate-300">Govern subscriptions, Paddle payment activity, plan entitlements and metered workspace capacity from one authoritative commercial record.</p>
            <div className="mt-5 flex flex-wrap items-center gap-2 text-xs">
              <span className="rounded-lg border border-white/15 bg-white/10 px-3 py-1.5 text-slate-100">{currentWorkspace?.workspace_name || `Workspace #${workspaceId}`}</span>
              <span className="rounded-lg border border-white/15 bg-white/10 px-3 py-1.5 text-slate-100">Workspace ID {workspaceId}</span>
              <span className={`rounded-lg px-3 py-1.5 font-semibold ${checkoutEnabled ? "bg-emerald-400/15 text-emerald-200" : "bg-amber-300/15 text-amber-100"}`}>{checkoutEnabled && checkoutMode === "product_wide" ? "Checkout operational" : "Checkout not ready"}</span>
            </div>
          </div>
          <Link href="/pricing" className="inline-flex w-fit items-center rounded-xl border border-white/25 bg-white/5 px-4 py-2.5 text-sm font-semibold text-white hover:bg-white/10">View published plans</Link>
        </div></header>

        {loadError ? (
          <section className="rounded-2xl border border-amber-200 bg-amber-50 p-5 text-sm text-amber-950">
            <h2 className="font-semibold">Billing information is temporarily unavailable</h2>
            <p className="mt-2 leading-6">{loadError}</p>
            <button type="button" onClick={() => void load()} className="mt-4 rounded-lg bg-slate-950 px-4 py-2 text-sm font-semibold text-white">Try again</button>
          </section>
        ) : null}

        {actionMessage ? <div role="status" className="rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-900">{actionMessage}</div> : null}

        {loading ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-8 text-sm text-slate-600">Loading workspace billing and access information…</div>
        ) : (
          <>
            <div className="grid gap-4 md:grid-cols-4">
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Billing authority</div>
                <div className="mt-2 text-lg font-semibold text-slate-950">{summary ? "Trading Truth Layer" : "Unavailable"}</div>
                <p className="mt-1 text-xs text-slate-500">Payment processor: {displayLabel(summary?.provider ?? "Paddle")}</p>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Billing account</div>
                <div className="mt-2 text-lg font-semibold capitalize text-slate-950">{summary ? displayLabel(summary.billing_account_status) : "Unavailable"}</div>
                <p className="mt-1 text-xs text-slate-500">Type: {summary ? displayLabel(summary.billing_account_type) : "Not available"}</p>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Workspace billing record</div>
                <div className="mt-2 text-lg font-semibold text-slate-950">{subscription?.plan_label ?? (isBillingReconciliationPending ? "Awaiting subscription confirmation" : summary?.workspace_plan_label ?? "No plan selected")}</div>
                <div className="mt-2">{subscription ? <StatusPill value={subscription.subscription_status} /> : <span className="text-xs text-slate-500">{isBillingReconciliationPending ? "Paddle activity received · subscription not reconciled" : summary ? (workspacePlanKey === "sandbox" ? "Free Sandbox plan" : "No paid subscription recorded") : "Billing status could not be retrieved"}</span>}</div>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Checkout posture</div>
                <div className="mt-2 text-lg font-semibold text-slate-950">
                  {checkoutEnabled && checkoutMode === "product_wide" ? "Operational" : "Not yet available"}
                </div>
                <p className="mt-1 text-xs text-slate-500">
                  {processorEnvironment === "production" ? "Paddle Live environment" : processorEnvironment === "sandbox" ? "Paddle Sandbox environment" : "Processor environment not confirmed"}
                </p>
              </div>
            </div>

            <Panel title="Current subscription" action={subscription ? <StatusPill value={subscription.subscription_status} /> : undefined}>
              {!summary ? (
                <p className="text-sm leading-6 text-slate-600">Subscription information is temporarily unavailable. No conclusion about the current subscription can be made until the billing record is retrieved.</p>
              ) : subscription ? (
                <div className="grid gap-6">
                  {subscriptionStatus === "past_due" ? (
                    <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-6 text-amber-950">
                      <div className="font-semibold">Payment requires attention</div>
                      {subscription.grace_period_ends_at ? (
                        <p className="mt-1">The recorded payment-recovery deadline is {formatBillingDate(subscription.grace_period_ends_at)}. Entitlement availability is determined by the server-side billing state and effective grants.</p>
                      ) : (
                        <p className="mt-1">A payment-recovery deadline is not available. Contact billing support to resolve the subscription state.</p>
                      )}
                    </div>
                  ) : null}
                  <div className="grid gap-6 lg:grid-cols-[1fr_auto]">
                  <div className="space-y-3">
                    <p className="text-xs text-slate-500">All dates and times use your workspace timezone: <span className="font-semibold text-slate-700">{workspaceTimezoneLabel}</span>.</p>
                    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                    <div><div className="text-xs text-slate-500">Plan</div><div className="mt-1 font-semibold text-slate-950">{subscription.plan_label}</div></div>
                    <div><div className="text-xs text-slate-500">Recurring price</div><div className="mt-1 font-semibold text-slate-950">{subscription.amount_minor != null && subscription.currency ? formatMinorAmount(subscription.amount_minor, subscription.currency) : "Not available"} <span className="text-xs font-normal text-slate-500">/ {subscription.billing_interval === "year" ? "year" : "month"}</span></div></div>
                    <div><div className="text-xs text-slate-500">Current period ends</div><div className="mt-1 font-semibold text-slate-950">{formatBillingDate(subscription.current_period_end)}</div></div>
                    <div><div className="text-xs text-slate-500">Current period begins</div><div className="mt-1 font-semibold text-slate-950">{formatBillingDate(subscription.current_period_start)}</div></div>
                    <div><div className="text-xs text-slate-500">Subscription created</div><div className="mt-1 font-semibold text-slate-950">{formatBillingDate(subscription.created_at)}</div></div>
                    <div><div className="text-xs text-slate-500">Scheduled cancellation</div><div className="mt-1 font-semibold text-slate-950">{subscription.cancel_at_period_end ? "Yes — period end" : "No"}</div></div>
                    </div>
                  </div>
                  <div className="lg:min-w-52 lg:border-l lg:border-slate-100 lg:pl-6">
                    <button type="button" disabled={!canCancel || cancellationBusy} onClick={() => void cancelSubscription()} className="w-full rounded-xl border border-rose-300 px-4 py-3 text-sm font-semibold text-rose-800 hover:bg-rose-50 disabled:cursor-not-allowed disabled:border-slate-200 disabled:text-slate-400">{cancellationBusy ? "Submitting…" : subscription.cancel_at_period_end ? "Cancellation scheduled" : "Cancel subscription"}</button>
                    <p className="mt-2 text-xs leading-5 text-slate-500">Cancellation is scheduled for the next billing period. Immediate cancellation and self-service plan changes are not available in this release.</p>
                  </div>
                  </div>
                </div>
              ) : isBillingReconciliationPending ? (
                <div className="space-y-3">
                  <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 p-4">
                    <div className="font-semibold text-amber-950">Paddle subscription confirmation is still being reconciled</div>
                    <p className="mt-2 text-sm leading-6 text-amber-900">TTL has received transaction activity, but the signed subscription lifecycle notification and subscription record have not yet been confirmed. The latest recorded transaction status is {displayLabel(transactions[0]?.transaction_status ?? "pending")}.</p>
                    <p className="mt-2 text-sm leading-6 text-amber-900">Until the subscription ID is recorded, TTL cannot safely show a cancellation action or assign the paid plan entitlements. Use the subscription-management link in your Paddle confirmation email to manage or cancel the trial in the meantime.</p>
                  </div>
                </div>
              ) : (
                <div className="space-y-3"><p className="text-sm leading-6 text-slate-600">{isSandboxActive ? "Sandbox is currently the recorded workspace plan. If you have just completed a Paddle checkout, the subscription will appear here after Paddle's signed subscription notification has been processed." : "No paid subscription is currently recorded for this workspace. The baseline workspace plan is " + (summary?.workspace_plan_label ?? "not confirmed") + "."}</p>{isSandboxActive ? <Link href={`/workspace/${workspaceId}/dashboard`} className="inline-flex items-center justify-center rounded-xl bg-slate-950 px-5 py-3 text-sm font-semibold text-white transition hover:bg-slate-800">Continue with Sandbox</Link> : null}</div>
              )}
            </Panel>

            <section className="rounded-2xl border border-blue-100 bg-blue-50/70 p-4 sm:p-5">
              <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                <div>
                  <div className="text-xs font-bold uppercase tracking-[0.16em] text-blue-900">New paid subscriptions</div>
                  <h2 className="mt-1 text-base font-semibold text-slate-950">30-day free trial on Professional, Firm and Institutional</h2>
                  <p className="mt-1 text-sm leading-6 text-slate-700">A valid payment method is required at checkout. No subscription charge applies during the 30-day trial; the selected recurring price applies after the trial unless the subscription is cancelled under the applicable terms.</p>
                </div>
                <span className="w-fit shrink-0 rounded-lg border border-blue-200 bg-white px-3 py-1.5 text-xs font-semibold text-blue-900">30 days · card required</span>
              </div>
            </section>

            <Panel title="Choose a workspace plan">
              {isSandboxActive ? (
                <div className="mb-5 flex flex-col gap-3 rounded-xl border border-blue-100 bg-blue-50/50 p-4 sm:flex-row sm:items-center sm:justify-between">
                  <div>
                    <div className="font-semibold text-slate-950">Sandbox is available at no cost</div>
                    <p className="mt-1 text-sm leading-6 text-slate-600">Continue with the existing Sandbox plan, or compare the paid Professional, Firm and Institutional offers below.</p>
                  </div>
                  <Link href={`/workspace/${workspaceId}/dashboard`} className="inline-flex shrink-0 items-center justify-center rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 hover:bg-slate-50">Continue with Sandbox</Link>
                </div>
              ) : null}
              {BLOCKED_CHECKOUT_STATUSES.has(subscriptionStatus) ? (
                <div className="mb-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-6 text-amber-900">This workspace already has a {subscriptionStatus.replace(/_/g, " ")} subscription. A second checkout and self-service plan changes are blocked until the current subscription state has been reconciled.</div>
              ) : null}
              {publishedPlans.length > 0 && !checkoutEnabled && !catalogueUnavailable ? (
                <div className="mb-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-6 text-amber-900">Published offers can be viewed, but checkout is temporarily unavailable until every required billing, entitlement, usage and processor readiness check passes.</div>
              ) : null}
              {publishedPlans.length === 0 ? (
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-5 text-sm leading-6 text-slate-600">{catalogueUnavailable ? "Published subscription offers could not be retrieved. No checkout can be started from this page until billing information is available." : "There are currently no paid subscription offers available to purchase. Only offers that have completed publication are displayed here."} Review the <Link href="/pricing" className="font-semibold text-blue-800 underline">pricing page</Link> for the current publication state.</div>
              ) : (
                <div className="grid gap-5 lg:grid-cols-[minmax(0,1.35fr)_minmax(260px,0.65fr)]">
                  <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                    {publishedPlans.map((plan) => {
                      const active = selectedPlan === plan.planKey;
                      const price = plan.prices.find((item) => item.billing_interval === billingInterval);
                      const profile = PLAN_CARD_PROFILES[plan.planKey] ?? {
                        eyebrow: "Published workspace plan",
                        description: "A governed workspace plan with published platform capabilities.",
                        seats: "See plan limits",
                        workspaces: "See plan limits",
                        providerConnections: "See plan limits",
                        highlights: ["Published platform capabilities", "Governed workspace access", "Usage limits enforced by TTL"],
                      };
                      const tierStyle = plan.planKey === "institutional"
                        ? "border-t-blue-900"
                        : plan.planKey === "firm"
                          ? "border-t-indigo-600"
                          : "border-t-slate-400";
                      return (
                        <button
                          key={`${plan.planKey}:${plan.versionNumber}`}
                          type="button"
                          onClick={() => setSelectedPlan(plan.planKey)}
                          aria-pressed={active}
                          className={`flex min-h-[330px] w-full min-w-0 flex-col rounded-xl border border-t-4 p-4 text-left transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 ${tierStyle} ${active ? "border-slate-950 bg-slate-50 ring-1 ring-slate-950 shadow-sm" : "border-slate-200 bg-white hover:border-slate-400 hover:shadow-sm"}`}
                        >
                          <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
                            <div className="min-w-0 flex-1">
                              <span className="break-words text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500">{profile.eyebrow}</span>
                              <div className="mt-1 break-words text-base font-semibold text-slate-950">{plan.planLabel}</div>
                            </div>
                            {active ? (
                              <span className="shrink-0 rounded-full bg-blue-50 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide text-blue-800">Selected</span>
                            ) : (
                              <span className="shrink-0 rounded-full bg-slate-100 px-2.5 py-1 text-[10px] font-semibold text-slate-500">Select plan</span>
                            )}
                          </div>

                          <p className="mt-3 min-h-[58px] min-w-0 break-words text-xs leading-5 text-slate-600 [overflow-wrap:anywhere]">{profile.description}</p>

                          <div className="mt-3 border-y border-slate-200 py-3">
                            <div className="text-2xl font-semibold tracking-tight text-slate-950">{price ? formatMinorAmount(price.amount_minor, price.currency) : "Unavailable"}</div>
                            <div className="mt-1 text-xs text-slate-500">{billingInterval === "month" ? "per month · billed monthly" : "per year · billed annually"}</div>
                          </div>

                          <dl className="mt-3 grid min-w-0 grid-cols-1 gap-1.5">
                            {[
                              ["Seats", profile.seats],
                              ["Workspaces", profile.workspaces],
                              ["Provider connections", profile.providerConnections],
                            ].map(([label, value]) => (
                              <div key={label} className="flex min-w-0 items-center justify-between gap-3 rounded-lg bg-slate-100/80 px-3 py-2">
                                <dt className="min-w-0 break-words text-[11px] leading-4 text-slate-600">{label}</dt>
                                <dd className="min-w-0 max-w-[55%] break-words text-right text-xs font-semibold leading-4 text-slate-900">{value}</dd>
                              </div>
                            ))}
                          </dl>

                          <div className="mt-auto pt-4">
                            <div className="mb-2 text-[10px] font-bold uppercase tracking-[0.12em] text-slate-500">Plan highlights</div>
                            <ul className="space-y-1.5">
                              {profile.highlights.map((highlight) => (
                                <li key={highlight} className="flex items-start gap-2 text-[11px] leading-4 text-slate-700">
                                  <span aria-hidden="true" className="mt-0.5 font-bold text-blue-700">✓</span>
                                  <span className="min-w-0 break-words [overflow-wrap:anywhere]">{highlight}</span>
                                </li>
                              ))}
                            </ul>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                  <div className="rounded-xl bg-slate-950 p-5 text-white">
                    <div className="text-xs font-semibold uppercase tracking-[0.16em] text-slate-300">Checkout selection</div>
                    <div className="mt-3 text-xl font-semibold">{publishedPlans.find((plan) => plan.planKey === selectedPlan)?.planLabel ?? "Select a plan"}</div>
                    <div className="mt-5 inline-flex rounded-full bg-white/10 p-1" role="group" aria-label="Billing interval">
                      <button type="button" aria-pressed={billingInterval === "month"} onClick={() => setBillingInterval("month")} className={`rounded-full px-3 py-2 text-xs font-semibold ${billingInterval === "month" ? "bg-white text-slate-950" : "text-white"}`}>Monthly</button>
                      <button type="button" aria-pressed={billingInterval === "year"} onClick={() => setBillingInterval("year")} className={`rounded-full px-3 py-2 text-xs font-semibold ${billingInterval === "year" ? "bg-white text-slate-950" : "text-white"}`}>Annual</button>
                    </div>
                    <div className="mt-4 text-2xl font-semibold">{selectedPublishedPrice ? formatMinorAmount(selectedPublishedPrice.amount_minor, selectedPublishedPrice.currency) : "Not published"}</div>
                    <div className="mt-1 text-xs text-slate-300">{selectedPublishedPrice ? `Billed ${billingInterval === "month" ? "monthly" : "annually"}` : "This plan and interval are not currently purchasable."}</div>
                    <button type="button" disabled={!selectedPublishedPrice || checkoutBlocked || checkoutBusy || checkoutPolling} onClick={() => void beginCheckout()} className="mt-6 w-full rounded-xl bg-white px-4 py-3 text-sm font-semibold text-slate-950 hover:bg-slate-100 disabled:cursor-not-allowed disabled:bg-slate-500 disabled:text-slate-300">{checkoutBusy || checkoutPolling ? "Preparing secure checkout…" : checkoutEnabled && checkoutMode === "product_wide" ? "Continue with Paddle checkout" : "Checkout currently unavailable"}</button>
                    <p className="mt-3 text-xs leading-5 text-slate-300">The checkout request is recorded by TTL and fulfilled asynchronously by the Paddle processor. No payment is taken until you complete Paddle checkout.</p>
                  </div>
                </div>
              )}
              {checkoutMessage ? <div role="status" className="mt-5 rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm leading-6 text-blue-900">{checkoutMessage}{checkoutAttemptId ? <div className="mt-2 flex flex-wrap items-center gap-3"><span className="font-mono text-xs">Request reference: {checkoutAttemptId}</span>{!checkoutPolling && checkoutStatus?.checkout_status !== "completed" ? <button type="button" onClick={() => void refreshCheckoutStatus()} className="font-semibold underline underline-offset-4">Refresh status</button> : null}</div> : null}{checkoutStatus ? <div className="mt-2">Payment status: <StatusPill value={checkoutStatus.checkout_status} /></div> : null}</div> : null}
            </Panel>

            <div className="grid gap-6 xl:grid-cols-2">
              <p className="col-span-full -mb-3 text-xs text-slate-500">
                Invoice and transaction timestamps are displayed in the workspace timezone: <span className="font-semibold text-slate-700">{workspaceTimezoneLabel}</span>.
              </p>
              <Panel title="Invoices">
                {optionalErrors.includes("Invoice history is temporarily unavailable.") ? <p className="text-sm text-slate-500">Invoice history is temporarily unavailable.</p> : invoices.length === 0 ? subscriptionStatus === "trialing" ? <div className="rounded-xl border border-blue-100 bg-blue-50/60 p-4"><div className="font-semibold text-slate-950">Your free trial is active</div><p className="mt-2 text-sm leading-6 text-slate-700">No paid invoice has been issued during the trial. Your first invoice is expected when the trial ends, provided the subscription remains active.</p><div className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-sm"><span><strong>Trial ends:</strong> {formatBillingDate(subscription?.current_period_end)}</span><span><strong>After trial:</strong> {subscription?.amount_minor != null ? formatMinorAmount(subscription.amount_minor, subscription.currency ?? "USD") : "See subscription terms"} {subscription?.billing_interval === "year" ? "/year" : "/month"}</span></div></div> : isBillingReconciliationPending ? <p className="text-sm leading-6 text-slate-600">No invoice is recorded yet because the subscription notification has not been reconciled into TTL. Paddle issues the first paid invoice after the free trial ends, if the subscription remains active.</p> : <p className="text-sm text-slate-500">No invoice has been issued for this billing account yet. Invoice documents appear here after the provider issues them.</p> : <div className="overflow-x-auto"><table className="w-full min-w-[560px] text-left text-sm"><thead className="text-xs uppercase tracking-wide text-slate-500"><tr><th className="pb-3 pr-4">Invoice</th><th className="pb-3 pr-4">Issued (workspace time)</th><th className="pb-3 pr-4">Total</th><th className="pb-3 pr-4">Status</th><th className="pb-3">Document</th></tr></thead><tbody className="divide-y divide-slate-100">{invoices.map((invoice) => <tr key={invoice.billing_invoice_id}><td className="py-3 pr-4 font-mono text-xs text-slate-700">{invoice.billing_invoice_id.slice(0, 12)}</td><td className="py-3 pr-4 text-slate-600">{formatBillingDate(invoice.issued_at ?? invoice.created_at)}</td><td className="py-3 pr-4 font-medium text-slate-900">{formatMinorAmount(invoice.total_minor, invoice.currency)}</td><td className="py-3 pr-4"><StatusPill value={invoice.invoice_status} /></td><td className="py-3">{isSecureExternalUrl(invoice.invoice_url) ? <button type="button" onClick={() => openInvoice(invoice)} className="font-semibold text-blue-800 underline underline-offset-4">Open invoice</button> : <span className="text-xs text-slate-400">Unavailable</span>}</td></tr>)}</tbody></table></div>}
              </Panel>
              <Panel title="Transactions">
                {optionalErrors.includes("Transaction history is temporarily unavailable.") ? (
                  <p className="text-sm text-slate-500">Transaction history is temporarily unavailable.</p>
                ) : transactions.length === 0 ? (
                  <p className="text-sm text-slate-500">No transaction records are currently available for this billing account.</p>
                ) : (
                  <div className="max-h-[360px] overflow-auto rounded-lg border border-slate-200" aria-label="Transaction history">
                    <table className="w-full min-w-[560px] text-left text-sm">
                      <thead className="sticky top-0 z-10 bg-slate-50 text-xs uppercase tracking-wide text-slate-500 shadow-[0_1px_0_0_rgba(15,23,42,0.08)]">
                        <tr>
                          <th scope="col" className="bg-slate-50 px-3 py-3 pr-4">Transaction</th>
                          <th scope="col" className="bg-slate-50 px-3 py-3 pr-4">Date (workspace time)</th>
                          <th scope="col" className="bg-slate-50 px-3 py-3 pr-4">Total</th>
                          <th scope="col" className="bg-slate-50 px-3 py-3">Status</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {transactions.map((transaction: BillingTransactionV2) => (
                          <tr key={transaction.billing_transaction_id} className="hover:bg-slate-50/70">
                            <td className="px-3 py-3 pr-4 font-mono text-xs text-slate-700">{transaction.billing_transaction_id.slice(0, 12)}</td>
                            <td className="px-3 py-3 pr-4 text-slate-600">{formatBillingDate(transaction.provider_occurred_at ?? transaction.created_at)}</td>
                            <td className="px-3 py-3 pr-4 font-medium text-slate-900">{formatMinorAmount(transaction.total_minor, transaction.currency)}</td>
                            <td className="px-3 py-3"><StatusPill value={transaction.transaction_status} /></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Panel>
            </div>

            <Panel title="Plan access and usage">
              {!entitlements ? (
                <p className="text-sm leading-6 text-slate-600">{entitlementUnavailableMessage ?? "Plan access details are not currently available. Please try again later."}</p>
              ) : (
                <div className="space-y-6">
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                      <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Current plan</div>
                      <div className="mt-2 text-lg font-semibold text-slate-950">{subscription?.plan_label ?? summary?.workspace_plan_label ?? "Workspace plan"}</div>
                      <div className="mt-1 text-xs text-slate-500">{subscription ? displayLabel(subscription.subscription_status) : "No paid subscription recorded"}</div>
                    </div>
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                      <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Page access</div>
                      <div className="mt-2 text-lg font-semibold text-slate-950">{pageAccessSummary.pagesGranted} of {pageAccessSummary.pagesTotal}</div>
                      <div className="mt-1 text-xs text-slate-500">Pages available to your workspace role</div>
                    </div>
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                      <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Operations</div>
                      <div className="mt-2 text-lg font-semibold text-slate-950">{pageAccessSummary.operationsGranted} of {pageAccessSummary.operationsTotal}</div>
                      <div className="mt-1 text-xs text-slate-500">Actions available under current permissions</div>
                    </div>
                  </div>

                  <section>
                    <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
                      <div>
                        <h3 className="text-sm font-semibold text-slate-950">Domain access</h3>
                        <p className="mt-1 text-xs leading-5 text-slate-500">Access reflects your active plan, workspace role and the platform&apos;s operational controls.</p>
                      </div>
                    </div>
                    {domainCards.length === 0 ? (
                      <p className="rounded-xl border border-slate-200 p-4 text-sm text-slate-500">Domain access information is not currently available.</p>
                    ) : (
                      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                        {domainCards.map((domain) => (
                          <div key={domain.key} className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-4 py-3">
                            <span className="text-sm font-medium text-slate-800">{domain.label}</span>
                            <span className={`shrink-0 rounded-full px-2.5 py-1 text-[11px] font-semibold ${domain.included ? "bg-emerald-50 text-emerald-800" : "bg-amber-50 text-amber-800"}`}>
                              {domain.included ? "Available" : "Access check"}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </section>

                  <section>
                    <div className="mb-3">
                      <h3 className="text-sm font-semibold text-slate-950">Usage allowances</h3>
                      <p className="mt-1 text-xs leading-5 text-slate-500">Your plan limits and measured usage are shown below. Usage may update as workspace activity is recorded.</p>
                    </div>
                    {quotaCards.length === 0 ? (
                      <p className="rounded-xl border border-slate-200 p-4 text-sm text-slate-500">Usage allowances are not currently available.</p>
                    ) : (
                      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                        {quotaCards.map((quota) => (
                          <div key={quota.key} className="rounded-xl border border-slate-200 p-4">
                            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">{quota.label}</div>
                            <div className="mt-2 text-xl font-semibold text-slate-950">{formatQuotaValue(quota.limit, quota.key, quota.unitLabel)}</div>
                            <div className="mt-1 text-xs text-slate-500">{quota.window}</div>
                            {Number(quota.limit) === 0 ? (
                              <div className="mt-3 border-t border-slate-100 pt-3">
                                <div className="rounded-md bg-slate-100 px-2.5 py-2 text-xs font-medium text-slate-500">Not included in this plan</div>
                              </div>
                            ) : quota.usage?.status === "available" ? (() => {
                              const progress = getUsagePercent(quota.usage.used, quota.usage.reserved, quota.limit);
                              return (
                                <div className="mt-3 border-t border-slate-100 pt-3 text-xs leading-5 text-slate-600">
                                  {progress == null ? (
                                    <div className="rounded-md bg-slate-100 px-2.5 py-2 text-xs text-slate-500">Usage percentage unavailable</div>
                                  ) : (
                                    <div className="mb-3">
                                      <div
                                        role="progressbar"
                                        aria-label={`${quota.label} usage`}
                                        aria-valuemin={0}
                                        aria-valuemax={100}
                                        aria-valuenow={progress}
                                        className="relative h-6 overflow-hidden rounded-md bg-slate-200"
                                      >
                                        <div
                                          className="absolute inset-y-0 left-0 rounded-md bg-gradient-to-r from-blue-500 to-blue-600 transition-[width] duration-300"
                                          style={{ width: `${progress}%` }}
                                        />
                                        <span className="absolute inset-0 flex items-center justify-center text-[11px] font-bold text-slate-950">
                                          {progress}% used
                                        </span>
                                      </div>
                                    </div>
                                  )}
                                  <div>{formatQuotaValue(quota.usage.used ?? "0", quota.key, quota.unitLabel)} used{Number(quota.usage.reserved ?? 0) > 0 ? ` · ${formatQuotaValue(quota.usage.reserved, quota.key, quota.unitLabel)} reserved` : ""}</div>
                                  <div className="font-medium text-slate-800">{formatQuotaValue(quota.usage.remaining ?? "0", quota.key, quota.unitLabel)} remaining</div>
                                </div>
                              );
                            })() : (
                              <div className="mt-3 border-t border-slate-100 pt-3 text-xs leading-5 text-slate-500">Usage detail is not currently available.</div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </section>

                  {pageAccessSummary.lockedPages > 0 ? (
                    <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm leading-6 text-amber-950">
                      <strong>Some pages still require an access check.</strong> A paid plan provides its approved features, while workspace-role permissions, validated resource mappings and operational certification checks remain in force. The page counters above show the effective access currently available.
                    </div>
                  ) : null}
                </div>
              )}
              {entitlements && Object.keys(entitlements.blocked_entitlements ?? {}).length > 0 ? <div className="mt-5 rounded-xl border border-amber-200 bg-amber-50 p-4"><h3 className="text-sm font-semibold text-amber-950">Some plan features could not be evaluated</h3><p className="mt-2 text-xs leading-5 text-amber-900">The platform is keeping these features unavailable until their access requirements are verified.</p></div> : null}
              {entitlements?.snapshot ? <p className="mt-4 text-xs text-slate-500">Access information last updated {formatBillingDate(entitlements.snapshot.created_at)}.</p> : null}
            </Panel>

            <section className="rounded-2xl border border-slate-200 bg-white shadow-sm">
              <details className="group">
                <summary className="flex cursor-pointer list-none flex-col gap-2 px-5 py-4 marker:content-none sm:flex-row sm:items-center sm:justify-between sm:px-6 [&::-webkit-details-marker]:hidden">
                  <span>
                    <span className="block text-base font-semibold text-slate-950">Compare published plan capabilities</span>
                    <span className="mt-1 block text-sm font-normal text-slate-600">Review the complete domain, service, external trust and claim coverage comparison.</span>
                  </span>
                  <span className="inline-flex w-fit items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 group-open:bg-slate-50">
                    <span className="group-open:hidden">Show comparison</span>
                    <span className="hidden group-open:inline">Hide comparison</span>
                    <span aria-hidden="true" className="text-base leading-none group-open:rotate-180">⌄</span>
                  </span>
                </summary>
                <div className="border-t border-slate-100 p-5 sm:p-6">
                  <p className="mb-6 rounded-xl border border-blue-100 bg-blue-50/60 px-4 py-3 text-sm leading-6 text-blue-950">This is the general published plan comparison. It does not replace the effective workspace access and usage information shown above, which remains specific to this workspace.</p>
                  <PlanComparison />
                  <div className="mt-6 border-t border-slate-200 pt-4">
                    <Link href="/pricing/compare" className="text-sm font-semibold text-blue-800 underline underline-offset-4">Open the full public plan comparison</Link>
                  </div>
                </div>
              </details>
            </section>

            {optionalErrors.length > 0 ? <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"><div className="font-semibold">Some billing or access information is unavailable</div><ul className="mt-2 list-disc space-y-1 pl-5">{optionalErrors.map((message) => <li key={message}>{message}</li>)}</ul></div> : null}
            <footer className="text-xs leading-5 text-slate-500">Trading Truth Layer manages workspace plans, subscriptions and access records. Paddle securely processes payments. Subscription changes and invoice availability are updated after the payment provider confirms the relevant event.</footer>
          </>
        )}
      </main>
    </>
  );
}
