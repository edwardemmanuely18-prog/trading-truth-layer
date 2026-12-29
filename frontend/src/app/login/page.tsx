"use client";

import { FormEvent, Suspense, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { api, getStoredActiveWorkspaceId, setStoredActiveWorkspaceId } from "../../lib/api";
import {
  clearPostAuthRedirect,
  normalizeBillingPlanKey,
  normalizeBillingInterval,
  normalizeSafeInternalRedirect,
  PENDING_INVITE_SESSION_KEY,
  storePostAuthRedirect,
} from "../../lib/active-workspace-context";
import { resolvePostAuthenticationDestinationWithAccess } from "../../lib/active-workspace-api";
import { useAuth } from "../../components/AuthProvider";

const MFA_CHALLENGE_KEY = "ttl_mfa_challenge";
const MFA_SETUP_KEY = "ttl_mfa_setup_required";
const MFA_PASSKEY_KEY = "ttl_mfa_passkey_available";
const MFA_TOTP_KEY = "ttl_mfa_totp_available";

function LoginPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { refresh, user, workspaces, loading: authLoading, isAuthenticated } = useAuth();
  const inviteToken = useMemo(
    () => searchParams.get("token") || searchParams.get("invite_token") || "",
    [searchParams]
  );
  const redirect = useMemo(() => searchParams.get("redirect") || null, [searchParams]);
  const prefilledEmail = useMemo(() => searchParams.get("email") || "", [searchParams]);
  const registered = useMemo(() => searchParams.get("registered"), [searchParams]);
  const billingOnboarding = useMemo(() => searchParams.get("onboarding") === "billing" || registered === "true", [searchParams, registered]);
  const billingPlan = useMemo(() => normalizeBillingPlanKey(searchParams.get("plan")), [searchParams]);
  const billingInterval = useMemo(() => normalizeBillingInterval(searchParams.get("interval")), [searchParams]);
  const expired = useMemo(() => searchParams.get("expired"), [searchParams]);
  const logoutSucceeded = useMemo(() => searchParams.get("logout") === "success", [searchParams]);
  const [email, setEmail] = useState(prefilledEmail);
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [redirecting, setRedirecting] = useState(false);
  const postAuthNavigationStarted = useRef(false);
  const [error, setError] = useState<string | null>(null);
  const [showResendVerification, setShowResendVerification] = useState(false);
  const [resendMessage, setResendMessage] = useState("");
  const [resending, setResending] = useState(false);

  useEffect(() => {
    if (inviteToken && typeof window !== "undefined") {
      window.sessionStorage.setItem(PENDING_INVITE_SESSION_KEY, inviteToken);
    }
  }, [inviteToken]);

  const safeRedirect = useMemo(
    () => normalizeSafeInternalRedirect(redirect),
    [redirect],
  );

  useEffect(() => {
    if (prefilledEmail) setEmail(prefilledEmail);
  }, [prefilledEmail]);

  useEffect(() => {
    // The submit handler performs the post-login redirect while loading.
    // Avoid starting a second navigation from the authenticated-session effect.
    if (authLoading || loading || postAuthNavigationStarted.current || !isAuthenticated || !user) return;
    postAuthNavigationStarted.current = true;
    setRedirecting(true);
    let active = true;
    void (async () => {
      try {
        const pendingInvite = window.sessionStorage.getItem(PENDING_INVITE_SESSION_KEY);
        const billingOnboardingPending = billingOnboarding || window.sessionStorage.getItem("ttl_billing_onboarding_pending") === "true";
        const destination = await resolvePostAuthenticationDestinationWithAccess(workspaces, {
          pendingInvite: Boolean(pendingInvite),
          billingOnboarding: billingOnboardingPending,
          billingPlan: billingPlan ?? window.sessionStorage.getItem("ttl_billing_onboarding_plan"),
          billingInterval: billingInterval ?? window.sessionStorage.getItem("ttl_billing_onboarding_interval"),
          preferredWorkspaceId: getStoredActiveWorkspaceId(),
          redirect: safeRedirect,
        });
        if (!active) return;
        if (destination.workspaceId !== null) {
          setStoredActiveWorkspaceId(destination.workspaceId);
        }
        if (destination.reason === "billing_onboarding") {
          window.sessionStorage.removeItem("ttl_billing_onboarding_pending");
          window.sessionStorage.removeItem("ttl_billing_onboarding_plan");
          window.sessionStorage.removeItem("ttl_billing_onboarding_interval");
        }
        router.replace(destination.href);
      } catch {
        if (!active) return;
        postAuthNavigationStarted.current = false;
        setRedirecting(false);
        setError("Your session is active, but TTL could not resolve an authorized destination. Refresh this page or sign in again.");
      }
    })();
    return () => { active = false; };
  }, [authLoading, loading, isAuthenticated, user, safeRedirect, workspaces, router, billingOnboarding, billingPlan, billingInterval]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    try {
      setLoading(true); setError(null); setShowResendVerification(false);
      clearPostAuthRedirect(window.sessionStorage);
      if (billingOnboarding) window.sessionStorage.setItem("ttl_billing_onboarding_pending", "true");
      if (billingPlan) window.sessionStorage.setItem("ttl_billing_onboarding_plan", billingPlan);
      if (billingInterval) window.sessionStorage.setItem("ttl_billing_onboarding_interval", billingInterval);
      const result = await api.login({ email: email.trim(), password });
      if (result.challenge_token) {
        postAuthNavigationStarted.current = true;
        setRedirecting(true);
        storePostAuthRedirect(window.sessionStorage, safeRedirect);
        window.sessionStorage.setItem(MFA_CHALLENGE_KEY, result.challenge_token);
        window.sessionStorage.setItem(MFA_SETUP_KEY, result.mfa_setup_required ? "true" : "false");
        window.sessionStorage.setItem(MFA_PASSKEY_KEY, result.passkey_available ? "true" : "false");
        window.sessionStorage.setItem(MFA_TOTP_KEY, result.totp_available ? "true" : "false");
        router.push("/mfa");
        return;
      }
      await refresh();
      const pendingInvite = window.sessionStorage.getItem(PENDING_INVITE_SESSION_KEY);
      const destination = await resolvePostAuthenticationDestinationWithAccess(result.workspaces || [], {
        pendingInvite: Boolean(pendingInvite),
        billingOnboarding: billingOnboarding || window.sessionStorage.getItem("ttl_billing_onboarding_pending") === "true",
        billingPlan: billingPlan ?? window.sessionStorage.getItem("ttl_billing_onboarding_plan"),
        billingInterval: billingInterval ?? window.sessionStorage.getItem("ttl_billing_onboarding_interval"),
        preferredWorkspaceId: getStoredActiveWorkspaceId(),
        redirect: safeRedirect,
      });
      clearPostAuthRedirect(window.sessionStorage);
      postAuthNavigationStarted.current = true;
      setRedirecting(true);
      if (destination.workspaceId !== null) {
        setStoredActiveWorkspaceId(destination.workspaceId);
      }
      if (destination.reason === "billing_onboarding") {
        window.sessionStorage.removeItem("ttl_billing_onboarding_pending");
        window.sessionStorage.removeItem("ttl_billing_onboarding_plan");
        window.sessionStorage.removeItem("ttl_billing_onboarding_interval");
      }
      router.push(destination.href);
    } catch (err) {
      postAuthNavigationStarted.current = false;
      setRedirecting(false);
      clearPostAuthRedirect(window.sessionStorage);
      const message = err instanceof Error ? err.message : "Login failed";
      setError(message);
      if (message.toLowerCase().includes("verify your email")) setShowResendVerification(true);
    } finally { setLoading(false); }
  }

  async function handleResendVerification() {
    try {
      setResending(true);
      const result = await api.resendVerification({ email: email.trim() });
      setResendMessage(result.message);
    } catch (err) {
      setResendMessage(err instanceof Error ? err.message : "Unable to request verification email");
    } finally { setResending(false); }
  }

  if (authLoading) {
    return <main className="min-h-screen bg-slate-50 px-6 py-16 text-slate-900"><div className="mx-auto max-w-md rounded-2xl border bg-white p-8 shadow-sm">Loading session...</div></main>;
  }

  if (redirecting) {
    return (
      <main className="min-h-screen bg-slate-50 px-6 py-16 text-slate-900">
        <div className="mx-auto max-w-md rounded-2xl border bg-white p-8 shadow-sm">
          <div role="status" aria-live="polite" className="flex items-center gap-3 text-sm font-medium text-slate-700">
            <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-300 border-t-slate-900" aria-hidden="true" />
            {postAuthNavigationStarted.current ? "Authentication accepted. Opening the next secure step…" : "Session confirmed. Opening your workspace…"}
          </div>
          <p className="mt-3 text-sm leading-6 text-slate-500">
            Your credentials have been accepted. TTL is completing the next authorization and workspace-routing step.
          </p>
        </div>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-slate-50 px-6 py-16 text-slate-900">
      <div className="mx-auto max-w-md rounded-2xl border bg-white p-8 shadow-sm">
        <div className="mb-6">
          <div className="text-sm text-slate-500">Trading Truth Layer</div>
          <h1 className="mt-2 text-3xl font-bold">Login</h1>
          <p className="mt-2 text-sm text-slate-600">Sign in to access your workspace operations surface.</p>
        </div>
        {registered ? <div className="mb-4 rounded-xl border border-green-200 bg-green-50 p-4 text-sm text-green-700">If your account was created, verification instructions have been sent. Verify your email before signing in.</div> : null}
        {expired ? <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-700">Your session expired. Please sign in again.</div> : null}
        {logoutSucceeded ? <div role="status" className="mb-4 rounded-xl border border-green-200 bg-green-50 p-4 text-sm text-green-700">You have been signed out successfully.</div> : null}
        {inviteToken ? <div className="mb-4 rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-800">Sign in using the email address the invitation was sent to. You will confirm acceptance on the next page.</div> : null}
        <form onSubmit={onSubmit} aria-busy={loading} className="space-y-4">
          <fieldset disabled={loading || redirecting} className="min-w-0 space-y-4 disabled:opacity-70">
          <div><label className="mb-2 block text-sm font-medium">Email</label><input type="email" className="w-full rounded-xl border border-slate-300 px-4 py-3 outline-none focus:border-slate-500" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" required /></div>
          <div><label className="mb-2 block text-sm font-medium">Password</label><div className="relative"><input type={showPassword ? "text" : "password"} className="w-full rounded-xl border border-slate-300 px-4 py-3 pr-20 outline-none focus:border-slate-500" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required /><button type="button" onClick={() => setShowPassword(!showPassword)} className="absolute right-3 top-1/2 -translate-y-1/2 text-sm text-slate-600">{showPassword ? "Hide" : "Show"}</button></div></div>
          {error ? <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</div> : null}
          {showResendVerification ? <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800"><button type="button" onClick={() => void handleResendVerification()} disabled={resending} className="font-semibold underline">{resending ? "Requesting..." : "Request verification email"}</button>{resendMessage ? <p className="mt-2">{resendMessage}</p> : null}</div> : null}
          <button type="submit" disabled={loading || redirecting} className="w-full rounded-xl bg-slate-900 px-5 py-3 text-sm font-semibold text-white disabled:opacity-60">{loading ? "Signing in..." : "Sign In"}</button>
          </fieldset>
        </form>
        <div className="mt-6 flex justify-between gap-3 border-t pt-4 text-sm"><Link href="/forgot-password" onClick={() => { if (typeof window !== "undefined") window.sessionStorage.setItem("ttl_password_recovery_email", email.trim()); }} className="text-slate-700 hover:underline">Forgot password?</Link><Link href={`/register${email ? `?email=${encodeURIComponent(email)}` : ""}`} className="font-medium text-slate-900 hover:underline">Create account</Link></div>
      </div>
    </main>
  );
}

export default function LoginPage() {
  return <Suspense fallback={<main className="min-h-screen bg-slate-50 p-10">Loading login page...</main>}><LoginPageInner /></Suspense>;
}
