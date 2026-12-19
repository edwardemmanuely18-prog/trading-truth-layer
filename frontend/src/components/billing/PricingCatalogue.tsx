"use client";

import Link from "next/link";
import { useEffect, useState, useSyncExternalStore } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/AuthProvider";
import { getPublicBillingCatalogue } from "@/lib/billing-v2-api";
import { getStoredActiveWorkspaceId } from "@/lib/api";
import { resolveBillingWorkspace } from "@/lib/active-workspace-context";
import { formatMinorAmount, type PublishedBillingPriceV2 } from "@/lib/billing-v2-contracts";
import publicPricingContent from "@/data/public-pricing-content.json";

type PlanName = "Sandbox" | "Professional" | "Firm" | "Institutional";
type BillingInterval = "month" | "year";
type PriceDisplay = {
  billing_interval: BillingInterval;
  currency: string;
  amount_minor: number;
  source: "published" | "local_preview";
};

const PLAN_KEYS: Record<PlanName, string> = {
  Sandbox: "sandbox",
  Professional: "professional",
  Firm: "firm",
  Institutional: "institutional",
};

// Approved display references are available only in local development builds.
// Production prices are sourced exclusively from published catalogue records.
const LOCAL_PREVIEW_PRICES = process.env.NODE_ENV === "development" ? {
  professional: { month: { currency: "USD", amount_minor: 4900 }, year: { currency: "USD", amount_minor: 49000 } },
  firm: { month: { currency: "USD", amount_minor: 24900 }, year: { currency: "USD", amount_minor: 249000 } },
  institutional: { month: { currency: "USD", amount_minor: 99900 }, year: { currency: "USD", amount_minor: 999000 } },
} : {};


function subscribeToLocalPreview(): () => void {
  // The host does not change without a navigation/reload, so no subscription is needed.
  return () => {};
}

function getLocalPreviewSnapshot(): boolean {
  if (typeof window === "undefined") return false;
  const hostname = window.location.hostname.toLowerCase();
  const loopbackHost = hostname === "localhost" || hostname === "127.0.0.1" || hostname === "::1";
  return process.env.NODE_ENV === "development" && loopbackHost;
}

function getLocalPreviewServerSnapshot(): boolean {
  return false;
}

function latestPublishedPrice(
  rows: PublishedBillingPriceV2[],
  plan: PlanName,
  interval: BillingInterval,
): PriceDisplay | null {
  const matches = rows
    .filter((row) => row.plan_key.toLowerCase() === PLAN_KEYS[plan]
      && row.billing_interval === interval
      && row.currency
      && Number.isInteger(row.amount_minor)
      && (plan === "Sandbox" ? row.amount_minor === 0 : row.amount_minor > 0))
    .sort((a, b) => (b.version_number ?? 0) - (a.version_number ?? 0));
  const match = matches[0];
  return match ? {
    billing_interval: match.billing_interval,
    currency: match.currency,
    amount_minor: match.amount_minor,
    source: "published",
  } : null;
}

function localPreviewPrice(plan: PlanName, interval: BillingInterval): PriceDisplay | null {
  if (plan === "Sandbox") return null;
  const row = LOCAL_PREVIEW_PRICES[PLAN_KEYS[plan] as keyof typeof LOCAL_PREVIEW_PRICES]?.[interval];
  return row ? {
    billing_interval: interval,
    currency: row.currency,
    amount_minor: row.amount_minor,
    source: "local_preview",
  } : null;
}

export default function PricingCatalogue() {
  const router = useRouter();
  const { user, workspaces, loading: authLoading } = useAuth();
  const [publishedPrices, setPublishedPrices] = useState<PublishedBillingPriceV2[]>([]);
  const [checkoutEnabled, setCheckoutEnabled] = useState(false);
  const [commercialStatus, setCommercialStatus] = useState<"publication_pending" | "activation_pending" | "operational">("publication_pending");
  const [catalogueLoading, setCatalogueLoading] = useState(true);
  const [catalogueUnavailable, setCatalogueUnavailable] = useState(false);
  const localPreviewEnabled = useSyncExternalStore(
    subscribeToLocalPreview,
    getLocalPreviewSnapshot,
    getLocalPreviewServerSnapshot,
  );
  const [interval, setInterval] = useState<BillingInterval>("month");
  const [retryCount, setRetryCount] = useState(0);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void getPublicBillingCatalogue()
      .then((result) => {
        if (!active) return;
        setPublishedPrices(Array.isArray(result?.plans) ? result.plans : []);
        setCheckoutEnabled(result?.checkout_enabled === true);
        setCommercialStatus(result?.commercial_status ?? "publication_pending");
      })
      .catch(() => {
        if (!active) return;
        setPublishedPrices([]);
        setCheckoutEnabled(false);
        setCommercialStatus("publication_pending");
        setCatalogueUnavailable(true);
      })
      .finally(() => {
        if (active) setCatalogueLoading(false);
      });
    return () => { active = false; };
  }, [retryCount]);

  const retryCatalogue = () => {
    setCatalogueLoading(true);
    setCatalogueUnavailable(false);
    setCheckoutEnabled(false);
    setCommercialStatus("publication_pending");
    setRetryCount((current) => current + 1);
  };

  const getPrice = (plan: PlanName): PriceDisplay | null => {
    const published = latestPublishedPrice(publishedPrices, plan, interval);
    if (published) return published;
    return localPreviewEnabled ? localPreviewPrice(plan, interval) : null;
  };

  const hasLocalPreviewForInterval = localPreviewEnabled && (Object.keys(PLAN_KEYS) as PlanName[])
    .some((plan) => plan !== "Sandbox" && !latestPublishedPrice(publishedPrices, plan, interval));

  const hasCompletePublishedCatalogue = (Object.keys(PLAN_KEYS) as PlanName[])
    .filter((plan) => plan !== "Sandbox")
    .every((plan) =>
      (["month", "year"] as BillingInterval[]).every(
        (billingInterval) => latestPublishedPrice(publishedPrices, plan, billingInterval) !== null,
      ),
    );

  const catalogueStatus = catalogueUnavailable
    ? "Unavailable"
    : catalogueLoading
      ? "Verifying publication"
      : hasCompletePublishedCatalogue && checkoutEnabled && commercialStatus === "operational"
        ? "Operational"
        : localPreviewEnabled && !hasCompletePublishedCatalogue
          ? "Local preview only"
          : hasCompletePublishedCatalogue || commercialStatus === "activation_pending"
            ? "Published offers — activation pending"
            : localPreviewEnabled
              ? "Local preview only"
              : "Publication pending";

  const priceUnavailableLabel = catalogueUnavailable
    ? "Subscription pricing is temporarily unavailable"
    : catalogueLoading
      ? "Checking published pricing…"
      : "Pricing has not been published yet";

  const resolveWorkspaceDestination = () => resolveBillingWorkspace(
    workspaces,
    getStoredActiveWorkspaceId(),
  );

  const openWorkspace = () => {
    if (!user) {
      router.push(`/register?redirect=${encodeURIComponent("/pricing")}`);
      return;
    }
    const destination = resolveWorkspaceDestination();
    if (destination.reason === "no_workspace") {
      setMessage("No active workspace is associated with this account. Create or join a workspace to continue.");
      return;
    }
    if (destination.reason === "workspace_selection") {
      router.push("/workspaces/select");
      return;
    }
    router.push(`/workspace/${destination.workspaceId}/dashboard`);
  };

  const openPlanBilling = (plan: PlanName) => {
    if (!user) {
      const redirectPath = `/pricing?plan=${PLAN_KEYS[plan]}&interval=${interval}`;
      router.push(`/register?redirect=${encodeURIComponent(redirectPath)}`);
      return;
    }

    const destination = resolveWorkspaceDestination();
    if (destination.reason === "no_workspace") {
      setMessage("No active workspace is associated with this account. Create or join a workspace to continue.");
      return;
    }
    if (destination.reason === "workspace_selection") {
      const query = new URLSearchParams({
        billing_plan: PLAN_KEYS[plan],
        billing_interval: interval,
      });
      router.push(`/workspaces/select?${query.toString()}`);
      return;
    }

    router.push(`/workspace/${destination.workspaceId}/billing?plan=${PLAN_KEYS[plan]}&interval=${interval}`);
  };
  return (
    <div className="mt-9 space-y-8">
      <section className="flex flex-col gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:flex-row sm:items-center sm:justify-between" aria-label="Billing interval selection">
        <div>
          <h2 className="text-base font-semibold text-slate-950">Choose your billing interval</h2>
          <p className="mt-1 text-sm text-slate-600">Published prices appear when the corresponding commercial terms are available. Billing is always opened in the active workspace you selected.</p>
        </div>
        <div className="flex flex-wrap items-center gap-3 sm:ml-auto">
          <span
            className={`rounded-full border px-3 py-1.5 text-xs font-semibold ${
              catalogueStatus === "Operational"
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : "border-amber-200 bg-amber-50 text-amber-900"
            }`}
            role="status"
            aria-label={`Pricing catalogue status: ${catalogueStatus}`}
          >
            {catalogueStatus}
          </span>
          <div className="inline-flex self-start rounded-full border border-slate-200 bg-slate-50 p-1 sm:self-auto" role="group" aria-label="Billing interval">
            <button type="button" onClick={() => setInterval("month")} aria-pressed={interval === "month"} className={`rounded-full px-4 py-2 text-sm font-semibold ${interval === "month" ? "bg-slate-950 text-white" : "text-slate-600 hover:text-slate-950"}`}>Monthly</button>
            <button type="button" onClick={() => setInterval("year")} aria-pressed={interval === "year"} className={`rounded-full px-4 py-2 text-sm font-semibold ${interval === "year" ? "bg-slate-950 text-white" : "text-slate-600 hover:text-slate-950"}`}>Annual</button>
          </div>
        </div>
      </section>

      {hasLocalPreviewForInterval ? (
        <p className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900" role="status">
          Purchases unavailable. Prices shown in this local preview are approved display references only; purchases and subscription changes are disabled.
        </p>
      ) : null}
      {catalogueUnavailable && !localPreviewEnabled ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900" role="status">
          <span>Published pricing could not be retrieved. No purchase action is available until the catalogue can be verified.</span>
          <button type="button" onClick={retryCatalogue} className="rounded-lg border border-amber-300 px-3 py-1.5 font-semibold hover:bg-amber-100">
            Retry pricing
          </button>
        </div>
      ) : null}
      {message ? <p className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900" role="status">{message}</p> : null}

      <section aria-label="Commercial plans" className="grid items-stretch gap-5 md:grid-cols-2">
        {publicPricingContent.plans.map((plan) => {
          const planName = plan.display_name as PlanName;
          const price = getPrice(planName);
          return (
            <article key={plan.display_name} className={`flex min-w-0 flex-col rounded-[24px] border bg-white p-6 shadow-sm sm:p-7 ${plan.display_name === "Institutional" ? "border-slate-800 ring-1 ring-slate-800/10" : "border-slate-200"}`}>
              <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-blue-800">{plan.eyebrow}</div>
              <div className="mt-2 flex flex-wrap items-start justify-between gap-3">
                <h2 className="text-2xl font-semibold tracking-tight text-slate-950">{plan.display_name}</h2>
                <div className="shrink-0 rounded-xl bg-slate-950 px-4 py-3 text-white">
                  {price ? (
                    <>
                      <div className="text-xl font-semibold tracking-tight">
                        {planName === "Sandbox" ? "Free" : formatMinorAmount(price.amount_minor, price.currency)}
                      </div>
                      {planName === "Sandbox" ? (
                        <div className="mt-1 text-xs text-slate-300">No subscription checkout</div>
                      ) : (
                        <div className="mt-1 text-xs text-slate-300">per {price.billing_interval === "month" ? "month" : "year"}</div>
                      )}
                      {price.source === "local_preview" ? <div className="mt-1.5 text-[11px] font-semibold text-amber-200">Local preview only</div> : null}
                    </>
                  ) : (
                    <>
                      <div className="text-sm font-semibold">{planName === "Sandbox" ? "Evaluation access" : priceUnavailableLabel}</div>
                      <div className="mt-1 text-[11px] text-slate-300">{planName === "Sandbox" ? "No subscription checkout" : "No purchase action available"}</div>
                    </>
                  )}
                </div>
              </div>
              <p className="mt-4 text-sm font-medium leading-6 text-slate-700">{plan.audience}</p>
              <p className="mt-3 text-base font-semibold leading-7 text-slate-950">{plan.outcome}</p>

              <div className="mt-5">
                <h3 className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-700">Key capabilities</h3>
                <ul className="mt-3 grid gap-2 sm:grid-cols-2">
                  {plan.highlights.map((highlight) => (
                    <li key={`${plan.display_name}:${highlight}`} className="flex items-start gap-2 rounded-lg bg-slate-50 px-3 py-2.5 text-sm leading-5 text-slate-700">
                      <span aria-hidden="true" className="mt-0.5 text-emerald-700">✓</span>
                      <span>{highlight}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <div className="mt-auto flex flex-col gap-3 pt-7">
                {planName === "Sandbox" ? (
                  <button type="button" onClick={openWorkspace} className="w-full rounded-xl border border-slate-300 px-5 py-3 text-sm font-semibold text-slate-800 transition hover:bg-slate-50">
                    {authLoading ? "Loading account…" : user ? "Open workspace" : "Create an account"}
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={!price || price.source !== "published" || !checkoutEnabled || authLoading}
                    onClick={() => openPlanBilling(planName)}
                    className={`w-full rounded-xl px-5 py-3 text-sm font-semibold transition ${price?.source === "published" ? "bg-slate-950 text-white hover:bg-slate-800" : "cursor-not-allowed bg-slate-200 text-slate-500"}`}
                    aria-disabled={!price || price.source !== "published" || !checkoutEnabled || authLoading}
                  >
                    {authLoading ? "Loading account…" : price?.source === "published" && checkoutEnabled ? "Review plan in workspace billing" : price?.source === "local_preview" ? "Published offer required" : price?.source === "published" ? "Checkout activation pending" : "Unavailable until published"}
                  </button>
                )}
              </div>
            </article>
          );
        })}
      </section>

      <section className="flex flex-col gap-3 rounded-2xl border border-blue-100 bg-blue-50/60 p-5 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-base font-semibold text-slate-950">Need to compare the complete capabilities?</h2>
          <p className="mt-1 max-w-2xl text-sm leading-6 text-slate-600">Review domain and page access, service availability, external trust capabilities and claim coverage across all four plans.</p>
        </div>
        <Link href="/pricing/compare" className="inline-flex w-fit shrink-0 items-center justify-center rounded-xl bg-slate-950 px-5 py-3 text-sm font-semibold text-white transition hover:bg-slate-800">
          View full plan comparison
        </Link>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-semibold text-slate-900">Important service and access notes</h2>
        <ul className="mt-3 list-disc space-y-2 pl-5 text-xs leading-5 text-slate-600">
          <li>Plan access describes commercial scope; it does not grant actor authority or bypass workspace security.</li>
          <li>Connector availability depends on supported providers, adapter validation, permissions and source rights.</li>
          <li>Capacity allowances are not displayed until the applicable schedules and meters are approved.</li>
        </ul>
      </section>

      {!authLoading && user && workspaces.length === 0 ? <p className="text-xs text-slate-500">This account does not currently have a workspace available.</p> : null}
      <div className="text-center text-xs text-slate-500"><Link href="/terms" className="underline underline-offset-4">Terms of Service</Link><span className="px-2">·</span><Link href="/refund" className="underline underline-offset-4">Refund Policy</Link></div>
    </div>
  );
}
