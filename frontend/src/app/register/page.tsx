"use client";

import Link from "next/link";
import { FormEvent, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { api, getStoredActiveWorkspaceId, setStoredActiveWorkspaceId, type RegistrationRequirementsResponse } from "../../lib/api";
import {
  PENDING_INVITE_SESSION_KEY,
  normalizeBillingPlanKey,
  normalizeBillingInterval,
  normalizeSafeInternalRedirect,
} from "../../lib/active-workspace-context";
import { resolvePostAuthenticationDestinationWithAccess } from "../../lib/active-workspace-api";
import { publicLegalDocuments } from "../../lib/public-legal-documents/registry";
import { useAuth } from "../../components/AuthProvider";


function RegisterPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { user, workspaces, loading: authLoading, isAuthenticated } = useAuth();
  const inviteToken = useMemo(() => searchParams.get("token") || searchParams.get("invite_token") || "", [searchParams]);
  const prefilledEmail = useMemo(() => searchParams.get("email") || "", [searchParams]);
  const requestedRedirect = useMemo(() => searchParams.get("redirect") || null, [searchParams]);
  const selectedBillingIntent = useMemo(() => {
    const safeRedirect = normalizeSafeInternalRedirect(requestedRedirect);
    if (!safeRedirect) return { plan: null, interval: null };
    try {
      const parsed = new URL(safeRedirect, "https://ttl.invalid");
      if (parsed.pathname !== "/pricing") return { plan: null, interval: null };
      return {
        plan: normalizeBillingPlanKey(parsed.searchParams.get("plan")),
        interval: normalizeBillingInterval(parsed.searchParams.get("interval")),
      };
    } catch {
      return { plan: null, interval: null };
    }
  }, [requestedRedirect]);
  const [name, setName] = useState("");
  const [email, setEmail] = useState(prefilledEmail);
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [workspaceName, setWorkspaceName] = useState("");
  const [termsAccepted, setTermsAccepted] = useState(false);
  const [ageConfirmed, setAgeConfirmed] = useState(false);
  const [registrationRequirements, setRegistrationRequirements] = useState<RegistrationRequirementsResponse | null>(null);
  const [requirementsLoading, setRequirementsLoading] = useState(true);
  const [requirementsError, setRequirementsError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [redirecting, setRedirecting] = useState(false);
  const postAuthNavigationStarted = useRef(false);
  const [error, setError] = useState<string | null>(null);

  const termsRequirement = registrationRequirements?.required_acceptances?.find(
    (item) => item.document_key === "terms_of_service"
  ) || null;
  const displayedTerms = publicLegalDocuments.terms_of_service;
  const termsContentMatchesServer = Boolean(
    termsRequirement &&
    displayedTerms.documentKey === termsRequirement.document_key &&
    displayedTerms.version === termsRequirement.version &&
    displayedTerms.contentSha256 === termsRequirement.content_sha256 &&
    displayedTerms.lifecycleStatus === termsRequirement.lifecycle_status
  );
  const registrationEnabled = registrationRequirements?.registration_enabled === true && Boolean(termsRequirement) && termsContentMatchesServer;
  const registrationBlockedMessage = !termsContentMatchesServer && termsRequirement
    ? "The displayed Terms document does not match the server-authoritative registration revision. Registration is paused until the documents are aligned."
    : registrationRequirements?.message;

  useEffect(() => { if (prefilledEmail) setEmail(prefilledEmail); }, [prefilledEmail]);
  useEffect(() => { if (inviteToken) window.sessionStorage.setItem(PENDING_INVITE_SESSION_KEY, inviteToken); }, [inviteToken]);
  useEffect(() => {
    let active = true;
    setRequirementsLoading(true);
    setRequirementsError(null);
    api.getRegistrationRequirements()
      .then((result) => {
        if (active) setRegistrationRequirements(result);
      })
      .catch(() => {
        if (active) {
          setRegistrationRequirements(null);
          setRequirementsError("We could not verify the current Terms of Service. Registration is paused until the legal requirement can be verified.");
        }
      })
      .finally(() => { if (active) setRequirementsLoading(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (authLoading || !isAuthenticated || !user || postAuthNavigationStarted.current) return;
    postAuthNavigationStarted.current = true;
    const pendingInvite = window.sessionStorage.getItem(PENDING_INVITE_SESSION_KEY);
    const billingOnboarding = (
      selectedBillingIntent.plan !== null
      && selectedBillingIntent.interval !== null
    ) || window.sessionStorage.getItem("ttl_billing_onboarding_pending") === "true";
    if (billingOnboarding) {
      window.sessionStorage.setItem("ttl_billing_onboarding_pending", "true");
      if (selectedBillingIntent.plan) window.sessionStorage.setItem("ttl_billing_onboarding_plan", selectedBillingIntent.plan);
      if (selectedBillingIntent.interval) window.sessionStorage.setItem("ttl_billing_onboarding_interval", selectedBillingIntent.interval);
    }
    setRedirecting(true);
    void (async () => {
      try {
        const destination = await resolvePostAuthenticationDestinationWithAccess(workspaces, {
          pendingInvite: Boolean(pendingInvite),
          billingOnboarding,
          billingPlan: selectedBillingIntent.plan ?? window.sessionStorage.getItem("ttl_billing_onboarding_plan"),
          billingInterval: selectedBillingIntent.interval ?? window.sessionStorage.getItem("ttl_billing_onboarding_interval"),
          preferredWorkspaceId: getStoredActiveWorkspaceId(),
        });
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
        postAuthNavigationStarted.current = false;
        setRedirecting(false);
        setError("Your session is active, but TTL could not resolve an authorized destination. Refresh this page or sign in again.");
      }
    })();
  }, [authLoading, isAuthenticated, user, workspaces, router, selectedBillingIntent]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!registrationEnabled || !termsRequirement) {
      setError(registrationRequirements?.message || requirementsError || "Registration is unavailable until the Terms of Service are approved and effective.");
      return;
    }
    if (!ageConfirmed) {
      setError("You must confirm that you are at least 18 years old before creating a TTL account.");
      return;
    }
    if (!termsAccepted) {
      setError("You must read and agree to the Terms & Conditions before creating an account.");
      return;
    }
    try {
      setLoading(true); setError(null);
      await api.register({
        name: name.trim(),
        email: email.trim(),
        password,
        workspace_name: inviteToken ? undefined : workspaceName.trim(),
        ...(!inviteToken && selectedBillingIntent.plan && selectedBillingIntent.interval
          ? {
              billing_plan_key: selectedBillingIntent.plan,
              billing_interval: selectedBillingIntent.interval,
            }
          : {}),
        age_confirmed: true,
        terms_acceptance: {
          document_key: termsRequirement.document_key,
          version: termsRequirement.version,
          content_sha256: termsRequirement.content_sha256,
          accepted: true,
        },
      });
      if (!inviteToken) {
        window.sessionStorage.setItem("ttl_billing_onboarding_pending", "true");
        if (selectedBillingIntent.plan) {
          window.sessionStorage.setItem("ttl_billing_onboarding_plan", selectedBillingIntent.plan);
        }
        if (selectedBillingIntent.interval) {
          window.sessionStorage.setItem("ttl_billing_onboarding_interval", selectedBillingIntent.interval);
        }
      }
      const onboardingQuery = inviteToken ? "" : (() => {
        const query = new URLSearchParams({ onboarding: "billing" });
        if (selectedBillingIntent.plan && selectedBillingIntent.interval) {
          query.set("plan", selectedBillingIntent.plan);
          query.set("interval", selectedBillingIntent.interval);
        }
        return `&${query.toString()}`;
      })();
      setRedirecting(true);
      router.replace(`/login?email=${encodeURIComponent(email.trim())}&registered=true${onboardingQuery}`);
    } catch (err) {
      setRedirecting(false);
      setError(err instanceof Error ? err.message : "Registration failed. Please check your details and try again.");
    } finally { setLoading(false); }
  }

  if (authLoading) return <main className="min-h-screen bg-slate-50 px-6 py-16"><div className="mx-auto max-w-md rounded-2xl border bg-white p-8">Loading session...</div></main>;

  if (redirecting) {
    return (
      <main className="min-h-screen bg-slate-50 px-6 py-16 text-slate-900">
        <div className="mx-auto max-w-md rounded-2xl border bg-white p-8 shadow-sm">
          <div role="status" aria-live="polite" className="flex items-center gap-3 text-sm font-medium text-slate-700">
            <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-300 border-t-slate-900" aria-hidden="true" />
            Account created. Opening secure sign-in…
          </div>
          <p className="mt-3 text-sm leading-6 text-slate-500">
            Verify your email, complete multi-factor authentication, then choose a plan for your new workspace.
          </p>
        </div>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-slate-50 px-6 py-16 text-slate-900">
      <div className="mx-auto max-w-md rounded-2xl border bg-white p-8 shadow-sm">
        <div className="mb-6"><div className="text-sm text-slate-500">Trading Truth Layer</div><h1 className="mt-2 text-3xl font-bold">Create Account</h1><p className="mt-2 text-sm text-slate-600">Create your account, verify your email, then choose Sandbox or a paid plan for your new workspace.</p></div>
        {inviteToken ? <div className="mb-4 rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-800">Use the email address the invitation was sent to. The invitation will not be accepted until you explicitly confirm it after verification and sign-in.</div> : null}

        {requirementsLoading ? (
          <div role="status" className="mb-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">Checking the current Terms of Service requirement...</div>
        ) : null}
        {!requirementsLoading && !registrationEnabled ? (
          <div role="alert" className="mb-4 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950">
            <p className="font-semibold">Registration temporarily unavailable</p>
            <p className="mt-1">{requirementsError || registrationBlockedMessage || "The current Terms of Service are not yet approved and effective. Registration cannot proceed until an effective document is available."}</p>
            {termsRequirement ? <p className="mt-2 text-xs">Current document: {termsRequirement.title}, version {termsRequirement.version} ({termsRequirement.lifecycle_status}).</p> : null}
          </div>
        ) : null}

        <form onSubmit={onSubmit} aria-busy={loading} className="space-y-4">
          <fieldset disabled={loading} className="min-w-0 space-y-4 disabled:opacity-70">
          <div><label htmlFor="register-name" className="mb-2 block text-sm font-medium">Name</label><input id="register-name" type="text" className="w-full rounded-xl border border-slate-300 px-4 py-3" value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" required /></div>
          <div><label htmlFor="register-email" className="mb-2 block text-sm font-medium">Email</label><input id="register-email" type="email" className="w-full rounded-xl border border-slate-300 px-4 py-3" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" required /></div>
          <div><label htmlFor="register-password" className="mb-2 block text-sm font-medium">Password</label><div className="relative"><input id="register-password" type={showPassword ? "text" : "password"} className="w-full rounded-xl border border-slate-300 px-4 py-3 pr-20" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" minLength={12} required /><button type="button" onClick={() => setShowPassword(!showPassword)} className="absolute right-3 top-1/2 -translate-y-1/2 text-sm text-slate-600">{showPassword ? "Hide" : "Show"}</button></div><p className="mt-2 text-xs text-slate-500">Password must contain at least 12 characters.</p></div>
          {!inviteToken ? <div><label htmlFor="register-workspace" className="mb-2 block text-sm font-medium">Workspace Name</label><input id="register-workspace" type="text" className="w-full rounded-xl border border-slate-300 px-4 py-3" value={workspaceName} onChange={(e) => setWorkspaceName(e.target.value)} placeholder="My Trading Workspace" minLength={3} required /><p className="mt-2 text-xs text-slate-500">Your workspace will be created with you as its owner.</p></div> : null}

          <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
            <label htmlFor="register-terms-acceptance" className="flex items-start gap-3 text-sm text-slate-800">
              <input
                id="register-terms-acceptance"
                type="checkbox"
                className="mt-0.5 h-4 w-4 rounded border-slate-300"
                checked={termsAccepted}
                onChange={(event) => setTermsAccepted(event.target.checked)}
                required
                disabled={!registrationEnabled || requirementsLoading}
                aria-describedby="register-terms-description"
              />
              <span>
                I have read and agree to the <Link href="/terms" target="_blank" rel="noreferrer" className="font-semibold text-blue-700 underline">Terms &amp; Conditions</Link>
                {termsRequirement ? <span className="block text-xs text-slate-500">Version {termsRequirement.version}</span> : null}
              </span>
            </label>
            <p id="register-terms-description" className="mt-2 text-xs text-slate-500">
              Your agreement will be recorded against the exact effective document version and content hash.
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
            <label htmlFor="register-age-confirmation" className="flex items-start gap-3 text-sm text-slate-800">
              <input
                id="register-age-confirmation"
                type="checkbox"
                className="mt-0.5 h-4 w-4 rounded border-slate-300"
                checked={ageConfirmed}
                onChange={(event) => setAgeConfirmed(event.target.checked)}
                required
                aria-describedby="register-age-description"
              />
              <span>I confirm that I am at least 18 years old and eligible to create a TTL account.</span>
            </label>
            <p id="register-age-description" className="mt-2 text-xs text-slate-500">TTL accounts are restricted to individuals aged 18 and above.</p>
          </div>

          {error ? <div role="alert" className="break-words rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</div> : null}
          <button type="submit" disabled={loading || redirecting || requirementsLoading || !registrationEnabled || !termsAccepted || !ageConfirmed} className="w-full rounded-xl bg-slate-900 px-5 py-3 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50">{loading ? "Creating account..." : "Create Account"}</button>
          </fieldset>
        </form>
        <div className="mt-6 border-t pt-4 text-sm text-slate-600">Already have an account? <Link href={`/login${email ? `?email=${encodeURIComponent(email.trim())}` : ""}`} className="font-medium text-slate-900 hover:underline">Sign in</Link></div>
      </div>
    </main>
  );
}

export default function RegisterPage() {
  return <Suspense fallback={<main className="min-h-screen bg-slate-50 px-6 py-16">Loading registration page...</main>}><RegisterPageInner /></Suspense>;
}
