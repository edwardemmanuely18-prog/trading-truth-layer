"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AccountSecurityShell } from "../../../components/AccountSecurityShell";
import { AccountSecurityStepUpDialog } from "../../../components/AccountSecurityStepUpDialog";
import {
  accountSecurityApi,
  type AccountSecurityEvent,
  type BrowserSession,
  type StepUpChallenge,
} from "../../../lib/account-security-api";
import { getPasskeyAssertion } from "../../../lib/webauthn";

type PendingAction =
  | { type: "revoke-one"; sessionId: number }
  | { type: "revoke-others" };

type DeviceSummary = {
  title: string;
  subtitle: string;
};

const MFA_FRESHNESS_MS = 14 * 60 * 1000;

const EVENT_LABELS: Record<string, string> = {
  register: "Account created",
  email_verified: "Email address verified",
  verification_resent: "Verification email requested",
  password_reset_delivery_failed: "Password reset email delivery failed",
  password_reset_requested: "Password reset requested",
  password_reset_completed: "Password reset completed",
  login_failed: "Unsuccessful sign-in attempt",
  login_mfa_challenge_issued: "Multi-factor sign-in challenge issued",
  login_success: "Sign-in successful",
  mfa_pending_secret_rotated: "Authenticator setup key rotated",
  mfa_manual_key_revealed: "Authenticator setup key revealed",
  mfa_enrolled: "Multi-factor authentication enabled",
  mfa_login_success: "Multi-factor sign-in successful",
  passkey_registered: "Passkey registered",
  passkey_revoked: "Passkey revoked",
  mfa_passkey_login_success: "Passkey sign-in successful",
  mfa_step_up_challenge_issued: "Security verification requested",
  mfa_step_up_success: "Security verification successful",
  mfa_step_up_failed: "Security verification failed",
  session_revoked: "A device session was revoked",
  sessions_revoked_others: "Other device sessions were signed out",
};

function formatDate(value: string | null | undefined): string {
  if (!value) return "Not available";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "Not available";
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(parsed);
}

function isMfaRecent(value: string | null | undefined): boolean {
  if (!value) return false;
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) && Date.now() - timestamp < MFA_FRESHNESS_MS;
}

function describeDevice(userAgent: string | null | undefined): DeviceSummary {
  const ua = userAgent || "";
  if (!ua) return { title: "Unknown browser", subtitle: "Device details unavailable" };

  let browser = "Browser";
  if (/Edg\//i.test(ua)) browser = "Microsoft Edge";
  else if (/OPR\//i.test(ua)) browser = "Opera";
  else if (/Firefox\//i.test(ua)) browser = "Firefox";
  else if (/Chrome\//i.test(ua) && !/Chromium/i.test(ua)) browser = "Google Chrome";
  else if (/Safari\//i.test(ua) && !/Chrome\//i.test(ua)) browser = "Safari";

  let platform = "Unknown platform";
  if (/Windows NT/i.test(ua)) platform = "Windows";
  else if (/iPhone|iPad|iPod/i.test(ua)) platform = "iOS / iPadOS";
  else if (/Android/i.test(ua)) platform = "Android";
  else if (/Mac OS X|Macintosh/i.test(ua)) platform = "macOS";
  else if (/Linux/i.test(ua)) platform = "Linux";

  let formFactor = "Computer";
  if (/iPad|Tablet/i.test(ua)) formFactor = "Tablet";
  else if (/Mobile|iPhone|Android/i.test(ua)) formFactor = "Mobile device";

  return {
    title: `${browser} on ${platform}`,
    subtitle: formFactor,
  };
}

function eventLabel(eventType: string): string {
  if (EVENT_LABELS[eventType]) return EVENT_LABELS[eventType];
  return eventType
    .split("_")
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function eventTone(eventType: string): string {
  if (eventType.includes("failed")) return "border-amber-200 bg-amber-50 text-amber-800";
  if (eventType.includes("revoked") || eventType.includes("reset_completed")) {
    return "border-slate-200 bg-slate-100 text-slate-700";
  }
  return "border-blue-100 bg-blue-50 text-blue-800";
}

function ErrorNotice({ children }: { children: string }) {
  return (
    <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">
      {children}
    </div>
  );
}

export default function SessionsAndDevicesPage() {
  const [sessions, setSessions] = useState<BrowserSession[]>([]);
  const [events, setEvents] = useState<AccountSecurityEvent[]>([]);
  const [truncated, setTruncated] = useState(false);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busyAction, setBusyAction] = useState(false);
  const [pendingAction, setPendingAction] = useState<PendingAction | null>(null);
  const [stepUpChallenge, setStepUpChallenge] = useState<StepUpChallenge | null>(null);
  const [stepUpError, setStepUpError] = useState("");
  const [stepUpBusy, setStepUpBusy] = useState(false);

  const loadPage = useCallback(async (initial = false) => {
    if (initial) setLoading(true);
    else setRefreshing(true);
    setError("");
    try {
      const [sessionResult, eventResult] = await Promise.all([
        accountSecurityApi.listSessions(),
        accountSecurityApi.listEvents(),
      ]);
      setSessions(sessionResult.sessions || []);
      setTruncated(Boolean(sessionResult.truncated));
      setEvents(eventResult.events || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load account security information.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadPage(true);
  }, [loadPage]);

  const currentSession = useMemo(
    () => sessions.find((session) => session.is_current) || null,
    [sessions],
  );
  const otherSessions = useMemo(
    () => sessions.filter((session) => !session.is_current),
    [sessions],
  );
  const recentMfa = isMfaRecent(currentSession?.mfa_verified_at);

  async function executeAction(action: PendingAction) {
    setBusyAction(true);
    setError("");
    setNotice("");
    try {
      if (action.type === "revoke-one") {
        await accountSecurityApi.revokeSession(action.sessionId);
        setNotice("The selected device session has been revoked.");
      } else {
        await accountSecurityApi.revokeOtherSessions();
        setNotice("All other browser sessions have been signed out. This browser remains active.");
      }
      await loadPage(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "The session action could not be completed.");
    } finally {
      setBusyAction(false);
    }
  }

  async function beginProtectedAction(action: PendingAction) {
    setError("");
    setNotice("");
    const confirmed = action.type === "revoke-one"
      ? window.confirm("Revoke this device session? That browser will need to sign in again.")
      : window.confirm("Sign out every other browser session on this account? This browser will remain active.");
    if (!confirmed) return;

    setBusyAction(true);
    try {
      const latest = await accountSecurityApi.listSessions();
      setSessions(latest.sessions || []);
      setTruncated(Boolean(latest.truncated));
      const current = latest.sessions.find((session) => session.is_current);
      if (!current) throw new Error("The current browser session could not be identified. Refresh and try again.");

      if (!isMfaRecent(current.mfa_verified_at)) {
        const challenge = await accountSecurityApi.issueStepUpChallenge();
        setPendingAction(action);
        setStepUpChallenge(challenge);
        setStepUpError("");
        setStepUpBusy(false);
        setBusyAction(false);
        return;
      }

      setBusyAction(false);
      await executeAction(action);
    } catch (err) {
      setBusyAction(false);
      setError(err instanceof Error ? err.message : "Unable to prepare this security action.");
    }
  }

  function closeStepUp() {
    if (stepUpBusy) return;
    setStepUpChallenge(null);
    setPendingAction(null);
    setStepUpError("");
  }

  async function finishStepUp() {
    const action = pendingAction;
    setStepUpChallenge(null);
    setPendingAction(null);
    setStepUpError("");
    await loadPage(false);
    if (action) await executeAction(action);
  }

  async function verifyStepUpTotp(code: string) {
    if (!stepUpChallenge || !code.trim()) return;
    setStepUpBusy(true);
    setStepUpError("");
    try {
      await accountSecurityApi.verifyStepUpTotp(stepUpChallenge.challenge_token, code.trim());
      await finishStepUp();
    } catch (err) {
      setStepUpError(err instanceof Error ? err.message : "Verification failed. Try a fresh code.");
    } finally {
      setStepUpBusy(false);
    }
  }

  async function submitPasskey() {
    if (!stepUpChallenge) return;
    setStepUpBusy(true);
    setStepUpError("");
    try {
      const options = await accountSecurityApi.getStepUpPasskeyOptions(stepUpChallenge.challenge_token);
      const credential = await getPasskeyAssertion(options.public_key);
      await accountSecurityApi.verifyStepUpPasskey(
        options.challenge_token,
        stepUpChallenge.challenge_token,
        credential,
      );
      await finishStepUp();
    } catch (err) {
      setStepUpError(err instanceof Error ? err.message : "Passkey verification failed. Try again.");
    } finally {
      setStepUpBusy(false);
    }
  }

  return (
    <AccountSecurityShell
      activeTab="sessions"
      title="Sessions & Devices"
      description="Review where your account is signed in, identify this browser, and revoke sessions you no longer recognize."
    >
      <div className="space-y-6">
        {error ? <ErrorNotice>{error}</ErrorNotice> : null}
        {notice ? (
          <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
            {notice}
          </div>
        ) : null}

        <section className="grid gap-3 sm:grid-cols-3" aria-label="Session overview">
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Active sessions shown</p>
            <p className="mt-2 text-3xl font-bold tabular-nums text-slate-950">{loading ? "—" : sessions.length}</p>
            <p className="mt-1 text-xs text-slate-500">Up to 50 most recently active sessions</p>
          </div>
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Other browsers</p>
            <p className="mt-2 text-3xl font-bold tabular-nums text-slate-950">{loading ? "—" : otherSessions.length}</p>
            <p className="mt-1 text-xs text-slate-500">Sessions that can be revoked here</p>
          </div>
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Sensitive changes</p>
            <p className="mt-2 text-lg font-bold text-slate-950">{loading ? "Checking…" : recentMfa ? "MFA recently verified" : "Verification may be required"}</p>
            <p className="mt-1 text-xs text-slate-500">Recent MFA is required to revoke sessions</p>
          </div>
        </section>

        <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
          <div className="flex flex-col justify-between gap-3 border-b border-slate-200 p-5 sm:flex-row sm:items-center sm:p-6">
            <div>
              <h2 className="text-lg font-semibold text-slate-950">Your signed-in devices</h2>
              <p className="mt-1 text-sm text-slate-600">The current browser is marked. Other sessions can be ended individually.</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void loadPage(false)}
                disabled={refreshing || loading}
                className="rounded-xl border border-slate-300 px-3.5 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                {refreshing ? "Refreshing…" : "Refresh"}
              </button>
              <button
                type="button"
                onClick={() => void beginProtectedAction({ type: "revoke-others" })}
                disabled={busyAction || loading || otherSessions.length === 0}
                className="rounded-xl border border-red-200 px-3.5 py-2 text-sm font-semibold text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Sign out other sessions
              </button>
            </div>
          </div>

          {truncated ? (
            <div className="border-b border-amber-200 bg-amber-50 px-5 py-3 text-sm text-amber-900">
              This list is limited to the 50 most recently active sessions. The sign-out-other-sessions action applies to all other sessions on the account.
            </div>
          ) : null}

          {loading ? (
            <div className="space-y-3 p-6" aria-label="Loading sessions">
              {[0, 1].map((item) => <div key={item} className="h-28 animate-pulse rounded-xl bg-slate-100" />)}
            </div>
          ) : sessions.length === 0 ? (
            <div className="p-8 text-center text-sm text-slate-600">No active browser sessions were returned. Refresh the page or sign in again.</div>
          ) : (
            <div className="divide-y divide-slate-200">
              {sessions.map((session) => {
                const device = describeDevice(session.user_agent);
                return (
                  <article key={session.id} className="p-5 sm:p-6">
                    <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-start">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="font-semibold text-slate-950">{device.title}</h3>
                          {session.is_current ? (
                            <span className="rounded-full bg-emerald-100 px-2.5 py-1 text-xs font-semibold text-emerald-800">Current session</span>
                          ) : null}
                          {!session.is_current ? (
                            <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-600">Other device</span>
                          ) : null}
                        </div>
                        <p className="mt-1 text-sm text-slate-600">{device.subtitle} <span className="px-1 text-slate-300">·</span> Session #{session.id}</p>
                        <div className="mt-4 grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2 xl:grid-cols-3">
                          <div>
                            <p className="text-xs font-medium text-slate-500">Last active</p>
                            <p className="mt-1 text-slate-800">{formatDate(session.last_seen_at)}</p>
                          </div>
                          <div>
                            <p className="text-xs font-medium text-slate-500">First signed in</p>
                            <p className="mt-1 text-slate-800">{formatDate(session.created_at)}</p>
                          </div>
                          <div>
                            <p className="text-xs font-medium text-slate-500">Idle timeout</p>
                            <p className="mt-1 text-slate-800">{formatDate(session.idle_expires_at)}</p>
                          </div>
                          <div>
                            <p className="text-xs font-medium text-slate-500">Absolute expiry</p>
                            <p className="mt-1 text-slate-800">{formatDate(session.absolute_expires_at)}</p>
                          </div>
                          <div>
                            <p className="text-xs font-medium text-slate-500">MFA last verified</p>
                            <p className="mt-1 text-slate-800">{formatDate(session.mfa_verified_at)}</p>
                          </div>
                          <div>
                            <p className="text-xs font-medium text-slate-500">Network hint</p>
                            <p className="mt-1 text-slate-800">{session.ip_address_masked || "Not available"}</p>
                          </div>
                        </div>
                      </div>
                      {!session.is_current ? (
                        <button
                          type="button"
                          onClick={() => void beginProtectedAction({ type: "revoke-one", sessionId: session.id })}
                          disabled={busyAction}
                          className="shrink-0 rounded-xl border border-red-200 px-4 py-2.5 text-sm font-semibold text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          Revoke session
                        </button>
                      ) : (
                        <div className="max-w-xs rounded-xl bg-emerald-50 px-4 py-3 text-xs leading-5 text-emerald-900">
                          This session is protected from the other-session revocation action. Use your normal sign-out control to end it.
                        </div>
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>

        <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-200 p-5 sm:p-6">
            <h2 className="text-lg font-semibold text-slate-950">Recent security activity</h2>
            <p className="mt-1 text-sm text-slate-600">Account-level authentication and session events. Workspace activity is shown separately.</p>
          </div>
          {events.length === 0 ? (
            <p className="p-6 text-sm text-slate-600">No account-security events are available yet.</p>
          ) : (
            <ol className="divide-y divide-slate-100">
              {events.map((event) => (
                <li key={event.id} className="flex flex-col gap-2 px-5 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
                  <div className="flex min-w-0 items-center gap-3">
                    <span aria-hidden="true" className="h-2.5 w-2.5 shrink-0 rounded-full bg-slate-400" />
                    <span className="text-sm font-medium text-slate-800">{eventLabel(event.event_type)}</span>
                    <span className={`hidden rounded-full border px-2 py-0.5 text-[11px] font-medium sm:inline-flex ${eventTone(event.event_type)}`}>
                      {event.event_type.includes("failed") ? "Review" : "Account security"}
                    </span>
                  </div>
                  <time dateTime={event.created_at} className="pl-5 text-xs text-slate-500 sm:pl-0">{formatDate(event.created_at)}</time>
                </li>
              ))}
            </ol>
          )}
          <div className="border-t border-slate-100 px-5 py-3 text-xs text-slate-500 sm:px-6">
            Showing up to the 50 most recent account-security events.
          </div>
        </section>

        <div className="rounded-xl border border-blue-100 bg-blue-50 p-4 text-sm leading-6 text-blue-900">
          <strong>Security note:</strong> device addresses are masked before they are returned to this page. TTL does not display session cookies, token hashes or other authentication secrets here.
        </div>
      </div>

      {stepUpChallenge ? (
        <AccountSecurityStepUpDialog
          challenge={stepUpChallenge}
          busy={stepUpBusy}
          error={stepUpError}
          onClose={closeStepUp}
          onVerifyTotp={verifyStepUpTotp}
          onVerifyPasskey={submitPasskey}
        />
      ) : null}
    </AccountSecurityShell>
  );
}
