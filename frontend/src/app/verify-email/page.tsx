"use client";

export const dynamic = "force-dynamic";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "../../lib/api";
import { normalizeBillingPlanKey, normalizeBillingInterval } from "../../lib/active-workspace-context";

export default function VerifyEmailPage() {
  const [token, setToken] = useState("");
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [billingOnboarding, setBillingOnboarding] = useState(false);
  const [billingPlan, setBillingPlan] = useState<string | null>(null);
  const [billingInterval, setBillingInterval] = useState<string | null>(null);

  useEffect(() => {
    const fragment = new URLSearchParams(window.location.hash.replace(/^#/, ""));
    const params = new URLSearchParams(window.location.search);
    const supplied = fragment.get("token") || params.get("token") || "";
    const isBillingOnboarding = params.get("onboarding") === "billing";
    const selectedPlan = normalizeBillingPlanKey(params.get("plan"));
    const selectedInterval = normalizeBillingInterval(params.get("interval"));
    setBillingOnboarding(isBillingOnboarding);
    setBillingPlan(selectedPlan);
    setBillingInterval(selectedInterval);
    if (isBillingOnboarding) {
      window.sessionStorage.setItem("ttl_billing_onboarding_pending", "true");
      if (selectedPlan) window.sessionStorage.setItem("ttl_billing_onboarding_plan", selectedPlan);
      if (selectedInterval) window.sessionStorage.setItem("ttl_billing_onboarding_interval", selectedInterval);
    }
    setToken(supplied);
    // Remove the secret from browser history before any application telemetry runs.
    if (window.location.hash || params.has("token")) {
      window.history.replaceState(null, "", window.location.pathname);
    }
  }, []);

  async function confirmVerification() {
    if (!token) { setError("Verification token is missing or invalid."); return; }
    try {
      setLoading(true); setError("");
      const result = await api.verifyEmail(token);
      setStatus(result.status);
      setToken("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Verification failed");
    } finally { setLoading(false); }
  }

  return (
    <main className="min-h-screen flex items-center justify-center bg-slate-50 px-6">
      <div className="w-full max-w-md rounded-2xl border bg-white p-8 shadow-sm">
        {status === "verified" || status === "already_verified" ? <><h1 className="text-2xl font-bold">{status === "verified" ? "Email Verified" : "Already Verified"}</h1><p className="mt-4 text-slate-600">Your email verification state is confirmed. Continue to sign in.</p><Link href={billingOnboarding ? `/login?${new URLSearchParams({ onboarding: "billing", ...(billingPlan ? { plan: billingPlan } : {}), ...(billingInterval ? { interval: billingInterval } : {}) }).toString()}` : "/login"} className="mt-6 inline-block rounded-xl bg-slate-900 px-5 py-3 text-white">Continue to Login</Link></> : <><h1 className="text-2xl font-bold">Confirm Email Verification</h1><p className="mt-3 text-sm text-slate-600">Opening this page does not consume the verification link. Select the button below to verify the address.</p>{error ? <p className="mt-4 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p> : null}<button type="button" onClick={() => void confirmVerification()} disabled={!token || loading} className="mt-6 w-full rounded-xl bg-slate-900 px-5 py-3 font-semibold text-white disabled:opacity-50">{loading ? "Verifying..." : "Verify Email Address"}</button><div className="mt-4 text-sm"><Link href="/login" className="underline">Return to login</Link></div></>}
      </div>
    </main>
  );
}
