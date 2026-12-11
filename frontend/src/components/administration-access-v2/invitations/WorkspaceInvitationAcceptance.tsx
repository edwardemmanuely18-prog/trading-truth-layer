"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api } from "../../../lib/api";
import { useAuth } from "../../AuthProvider";

type AcceptedInvite = Awaited<ReturnType<typeof api.acceptWorkspaceInvite>>;

type WorkspaceInvitationAcceptanceProps = {
  /** Token supplied only by the legacy /invite/[token] compatibility route. */
  initialToken?: string | null;
};

const PENDING_INVITE_KEY = "ttl_pending_invite_token";

function clearInviteFragment(): void {
  if (typeof window === "undefined") return;
  window.history.replaceState({}, "", `${window.location.pathname}${window.location.search}`);
}

export default function WorkspaceInvitationAcceptance({
  initialToken = null,
}: WorkspaceInvitationAcceptanceProps) {
  const router = useRouter();
  const { user, isAuthenticated, refresh, loading: authLoading, workspaces } = useAuth();
  const [token, setToken] = useState<string | null>(null);
  const [loadingToken, setLoadingToken] = useState(true);
  const [saving, setSaving] = useState(false);
  const [refreshingSession, setRefreshingSession] = useState(false);
  const [storageAvailable, setStorageAvailable] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [result, setResult] = useState<AcceptedInvite | null>(null);

  useEffect(() => {
    let resolvedToken = typeof initialToken === "string" ? initialToken.trim() : "";
    let canRetain = true;

    try {
      const fragment = window.location.hash.startsWith("#")
        ? window.location.hash.slice(1)
        : window.location.hash;
      const fragmentToken = new URLSearchParams(fragment).get("token")?.trim() || "";
      if (!resolvedToken) resolvedToken = fragmentToken;
      if (!resolvedToken) {
        resolvedToken = window.sessionStorage.getItem(PENDING_INVITE_KEY)?.trim() || "";
      }

      if (resolvedToken) {
        try {
          // Session-scoped only: existing login/register flows use this key to
          // return the authenticated recipient to the acceptance page.
          window.sessionStorage.setItem(PENDING_INVITE_KEY, resolvedToken);
        } catch {
          canRetain = false;
          setStorageAvailable(false);
        }
        setToken(resolvedToken);
      }

      if (initialToken) {
        // Replace the token-bearing legacy path immediately. If browser storage
        // is unavailable, use a fragment fallback (not a server-visible query).
        router.replace(
          canRetain
            ? "/invites/accept"
            : `/invites/accept#token=${encodeURIComponent(resolvedToken)}`
        );
        return;
      }

      if (fragmentToken && canRetain) clearInviteFragment();
    } catch {
      setError("The invitation link could not be read in this browser. Reopen the original invitation link or ask the administrator to renew it.");
    } finally {
      setLoadingToken(false);
    }
  }, [initialToken, router]);

  async function handleAccept() {
    if (!isAuthenticated) {
      setError("Sign in with the email address that received this invitation before accepting it.");
      return;
    }
    if (user?.email_verified !== true) {
      setError("Email verification is required before this invitation can activate.");
      return;
    }
    if (!token || saving || result) return;

    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const accepted = await api.acceptWorkspaceInvite(token);
      if (
        accepted.v2_access_activation !== "active" ||
        accepted.membership?.membership_status !== "active" ||
        !accepted.membership?.workspace_id
      ) {
        throw new Error(
          "The invitation was accepted, but membership activation was not confirmed. Do not reuse the link; contact the workspace administrator for reconciliation."
        );
      }

      // Consume the one-time token only after server-confirmed V2 activation.
      try {
        window.sessionStorage.removeItem(PENDING_INVITE_KEY);
      } catch {
        setNotice("Membership is active. Close this tab after reviewing the confirmation; this browser could not clear its temporary invitation state.");
      }
      clearInviteFragment();
      setToken(null);
      setResult(accepted);
      await refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Invitation acceptance could not be completed.");
    } finally {
      setSaving(false);
    }
  }

  async function handleRefreshSession() {
    setRefreshingSession(true);
    setNotice(null);
    try {
      await refresh();
      setNotice("Your authentication state has been refreshed. Continue only when the invited account shows as email-verified.");
    } finally {
      setRefreshingSession(false);
    }
  }

  function clearPendingToken() {
    try {
      window.sessionStorage.removeItem(PENDING_INVITE_KEY);
    } catch {
      // The in-memory token is still cleared if browser storage is unavailable.
    }
    setToken(null);
    setError(null);
    setNotice("The pending invitation token was cleared. Request a new invitation link if needed.");
    clearInviteFragment();
  }

  const acceptedWorkspaceId = result?.membership?.workspace_id ?? null;
  const workspaceAvailable = acceptedWorkspaceId
    ? workspaces.some((workspace) => workspace.workspace_id === acceptedWorkspaceId)
    : false;
  const profile = result?.access?.profile;
  const pendingElevatedCount = result?.access?.elevated_permissions?.filter(
    (grant) => grant.status === "pending_approval"
  ).length ?? 0;

  if (loadingToken || authLoading) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600 shadow-sm">
          Preparing secure invitation confirmation…
        </div>
      </main>
    );
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-slate-50 px-4 py-10 text-slate-900">
      <section className="w-full max-w-2xl rounded-3xl border border-slate-200 bg-white p-7 shadow-sm sm:p-9">
        <div className="text-xs font-semibold uppercase tracking-[0.18em] text-slate-500">Trading Truth Layer · Administration </div>
        <h1 className="mt-3 text-2xl font-semibold text-slate-950">Workspace invitation</h1>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          Review and explicitly accept the invitation using the authenticated account associated with the invited email address.
          Saving or opening an invitation never activates workspace access by itself.
        </p>

        {result ? (
          <div className="mt-6 space-y-4">
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-950">
              <div className="font-semibold">Invitation accepted · membership active</div>
              <p className="mt-1">{result.message || "The authenticated identity has been associated with the workspace and the proposed access assignment has been activated."}</p>
            </div>
            <dl className="grid gap-3 rounded-xl bg-slate-50 p-4 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-xs text-slate-500">Authenticated account</dt>
                <dd className="mt-1 break-all font-medium text-slate-900">{result.user?.email || user?.email || "Verified account"}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Workspace</dt>
                <dd className="mt-1 font-medium text-slate-900">#{acceptedWorkspaceId}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Membership state</dt>
                <dd className="mt-1 font-medium text-slate-900">{result.membership.membership_status}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Access assignment version</dt>
                <dd className="mt-1 font-medium text-slate-900">v{result.membership.access_assignment_version ?? "—"}</dd>
              </div>
            </dl>
            <div className="rounded-xl border border-slate-200 p-4 text-sm">
              <div className="font-medium text-slate-900">Activated base access</div>
              {profile ? (
                <p className="mt-1 text-slate-600">{profile.profile_name} · profile version {profile.version_number}</p>
              ) : (
                <p className="mt-1 text-slate-600">Manually configured domain-access assignment.</p>
              )}
              <p className="mt-2 text-xs leading-5 text-slate-500">
                {pendingElevatedCount > 0
                  ? `${pendingElevatedCount} elevated permission request(s) remain pending separate approval.`
                  : "No elevated permission authority is implied by Operating access."}{" "}
                Approve, Publish, Lock, Export and Administer remain separately governed.
              </p>
            </div>
            {notice ? <p role="status" className="text-xs text-amber-800">{notice}</p> : null}
            <Link
              href={acceptedWorkspaceId ? `/workspace/${acceptedWorkspaceId}/dashboard` : "/"}
              className="inline-flex rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
            >
              {workspaceAvailable ? "Open workspace" : "Continue to TTL"}
            </Link>
          </div>
        ) : !token ? (
          <div className="mt-6 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
            <div className="font-semibold">No usable invitation token</div>
            <p className="mt-1">This page does not contain a pending one-time invitation. Ask the workspace administrator to issue or renew the invitation.</p>
          </div>
        ) : !isAuthenticated ? (
          <div className="mt-6 space-y-4">
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
              <div className="font-semibold">Sign in before accepting</div>
              <p className="mt-1">Use the exact email address that received the invitation. The backend verifies the authenticated identity and email verification before activating membership.</p>
            </div>
            <div className="flex flex-wrap gap-3">
              {storageAvailable ? (
                <>
                  <Link href="/login" className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white">Sign in</Link>
                  <Link href="/register" className="rounded-lg border border-slate-300 px-4 py-2.5 text-sm font-semibold text-slate-700">Create account</Link>
                </>
              ) : (
                <a href="/login" target="_blank" rel="noreferrer" className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white">Sign in in a new tab</a>
              )}
              <button type="button" onClick={() => void handleRefreshSession()} disabled={refreshingSession} className="rounded-lg border border-slate-300 px-4 py-2.5 text-sm font-semibold text-slate-700 disabled:opacity-50">
                {refreshingSession ? "Refreshing…" : "Refresh authentication"}
              </button>
            </div>
            {storageAvailable ? (
              <p className="text-xs leading-5 text-slate-500">The token is retained only in this browser tab&apos;s session storage so the existing sign-in and registration flow can return here. It is removed after successful activation.</p>
            ) : (
              <p className="text-xs leading-5 text-amber-800">Browser session storage is unavailable. Sign in in a separate tab, return here and refresh authentication; this page retains the token in memory only.</p>
            )}
          </div>
        ) : user?.email_verified !== true ? (
          <div className="mt-6 space-y-4">
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950">
              <div className="font-semibold">Email verification required</div>
              <p className="mt-1">Signed in as <strong>{user?.email}</strong>. Verify this account&apos;s email address, then refresh authentication here. The invitation remains pending until the backend confirms verification and acceptance.</p>
            </div>
            <button type="button" onClick={() => void handleRefreshSession()} disabled={refreshingSession} className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50">
              {refreshingSession ? "Refreshing…" : "I've verified my email — refresh session"}
            </button>
          </div>
        ) : (
          <div className="mt-6 space-y-4">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
              Authenticated as <strong>{user.email}</strong> · Email verified.
              <p className="mt-1 text-xs text-slate-500">The server checks that this account matches the invitation recipient. This page does not accept a different account on the recipient&apos;s behalf.</p>
            </div>
            <div className="rounded-xl border border-slate-200 p-4 text-sm text-slate-700">
              <div className="font-semibold text-slate-900">Activation conditions</div>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-5 text-slate-600">
                <li>The invitation token is valid, pending and unexpired.</li>
                <li>The authenticated account email matches the invitation target.</li>
                <li>The account email is verified.</li>
                <li>The backend confirms the member assignment is active.</li>
              </ul>
            </div>
            {error ? (
              <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900">
                <div className="font-semibold">Acceptance not completed</div>
                <p className="mt-1 break-words">{error}</p>
                <p className="mt-2 text-xs leading-5">The token has been retained for retry. Expired, revoked or invalid invitations must be renewed by the workspace administrator.</p>
              </div>
            ) : null}
            {notice ? <p role="status" className="text-xs text-slate-600">{notice}</p> : null}
            <div className="flex flex-wrap items-center gap-3">
              <button type="button" onClick={() => void handleAccept()} disabled={saving || !token} className="rounded-lg bg-slate-900 px-5 py-3 text-sm font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50">
                {saving ? "Accepting invitation…" : "Confirm and accept invitation"}
              </button>
              <button type="button" onClick={clearPendingToken} disabled={saving} className="rounded-lg border border-slate-300 px-4 py-3 text-sm font-medium text-slate-600 disabled:opacity-50">
                Clear pending link
              </button>
            </div>
            <p className="text-xs leading-5 text-slate-500">Acceptance is never automatic. The one-time token is sent to the backend in the request body. The page consumes it only after the server confirms active membership and access-assignment activation.</p>
          </div>
        )}

        {error && (!token || !isAuthenticated || user?.email_verified !== true) ? (
          <div role="alert" className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">{error}</div>
        ) : null}
      </section>
    </main>
  );
}
