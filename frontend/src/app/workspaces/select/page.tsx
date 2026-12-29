"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "../../../components/AuthProvider";
import { setStoredActiveWorkspaceId } from "../../../lib/api";
import {
  getMyWorkspaceAuthorizationV2,
  getWorkspaceLandingPath,
} from "../../../lib/active-workspace-api";
import {
  formatWorkspaceRelationship,
  normalizeBillingInterval,
  normalizeBillingPlanKey,
  PENDING_INVITE_SESSION_KEY,
} from "../../../lib/active-workspace-context";

export default function WorkspaceSelectionPage() {
  const router = useRouter();
  const { user, workspaces, loading } = useAuth();
  const [selectingWorkspaceId, setSelectingWorkspaceId] = useState<number | null>(null);
  const [transitioning, setTransitioning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (loading) return;
    if (!user) {
      router.replace(`/login?redirect=${encodeURIComponent(typeof window !== "undefined" ? window.location.pathname + window.location.search : "/workspaces/select")}`);
      return;
    }
    if (typeof window !== "undefined" && window.sessionStorage.getItem(PENDING_INVITE_SESSION_KEY)) {
      router.replace("/invites/accept");
    }
  }, [loading, user, router]);

  async function activateWorkspace(workspaceId: number) {
    if (!Number.isSafeInteger(workspaceId) || workspaceId < 1 || selectingWorkspaceId !== null || transitioning) return;
    if (!workspaces.some((workspace) => workspace.workspace_id === workspaceId)) return;
    let navigationStarted = false;
    setError(null);
    setSelectingWorkspaceId(workspaceId);
    try {
      // Confirm the selected active membership before changing workspace context.
      await getMyWorkspaceAuthorizationV2(workspaceId);
      const params = new URLSearchParams(window.location.search);
      const billingPlan = normalizeBillingPlanKey(params.get("billing_plan"));
      const billingInterval = normalizeBillingInterval(params.get("billing_interval"));
      const destination = billingPlan && billingInterval
        ? `/workspace/${workspaceId}/billing?plan=${billingPlan}&interval=${billingInterval}`
        : await getWorkspaceLandingPath(workspaceId);
      setStoredActiveWorkspaceId(workspaceId);
      // Keep the selector replaced with a transition surface until the route
      // commits. Do not clear selectingWorkspaceId in finally after success.
      navigationStarted = true;
      setTransitioning(true);
      router.replace(destination);
    } catch {
      navigationStarted = false;
      setTransitioning(false);
      setSelectingWorkspaceId(null);
      setError("We could not confirm your access to this workspace, so it was not opened. Confirm that your membership is active and ask the workspace administrator to review your access.");
    } finally {
      if (!navigationStarted) setSelectingWorkspaceId(null);
    }
  }

  if (transitioning && selectingWorkspaceId !== null) {
    const selectedWorkspace = workspaces.find((workspace) => workspace.workspace_id === selectingWorkspaceId);
    return (
      <main className="min-h-screen bg-slate-50 px-5 py-12 text-slate-900">
        <section className="mx-auto max-w-3xl rounded-2xl border border-slate-200 bg-white p-8 shadow-sm" aria-busy="true">
          <div role="status" aria-live="polite" aria-atomic="true" className="flex items-center gap-3 text-sm font-medium text-slate-800">
            <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-300 border-t-slate-900" aria-hidden="true" />
            Opening workspace
          </div>
          <h1 className="mt-4 text-xl font-semibold tracking-tight">
            {selectedWorkspace?.workspace_name || `Workspace #${selectingWorkspaceId}`}
          </h1>
          <p className="mt-2 text-sm leading-6 text-slate-600">
            Your membership and permissions have been confirmed. TTL is opening the workspace destination for this session.
          </p>
        </section>
      </main>
    );
  }

  if (loading || !user) {
    return (
      <main className="min-h-screen bg-slate-50 px-5 py-12 text-slate-900">
        <div role="status" className="mx-auto max-w-3xl rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
          Checking your authenticated TTL identity and workspace memberships...
        </div>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-slate-50 px-5 py-12 text-slate-900">
      <section className="mx-auto max-w-3xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
        <div className="text-xs font-bold uppercase tracking-[0.18em] text-slate-500">Trading Truth Layer</div>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight">Choose your workspace</h1>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          Signed in as <span className="font-semibold text-slate-900">{user.email}</span>. Select the workspace you intend to work in. Your workspace relationship and permissions are resolved from TTL records; this selection does not change your role or grant access.
        </p>

        {error ? (
          <div role="alert" aria-live="assertive" className="mt-5 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-950">
            <div className="font-semibold">Workspace access could not be confirmed</div>
            <p className="mt-1">{error}</p>
          </div>
        ) : null}
        {selectingWorkspaceId !== null ? (
          <div role="status" aria-live="polite" aria-atomic="true" className="mt-5 rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm leading-6 text-blue-950">
            <div className="font-semibold">Checking workspace access</div>
            <p className="mt-1">Your current permissions are being confirmed before this workspace opens. This check does not change your workspace relationship or grant new permissions.</p>
          </div>
        ) : null}

        {workspaces.length ? (
          <div className="mt-6 space-y-3">
            {workspaces.map((workspace) => {
              const busy = selectingWorkspaceId === workspace.workspace_id;
              return (
                <article key={workspace.workspace_id} className="flex flex-col gap-3 rounded-xl border border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between">
                  <div className="min-w-0">
                    <h2 className="truncate text-base font-semibold text-slate-950">{workspace.workspace_name || `Workspace #${workspace.workspace_id}`}</h2>
                    <p className="mt-1 text-xs text-slate-500">Workspace relationship: <span className="font-semibold text-slate-700">{formatWorkspaceRelationship(workspace.workspace_role)}</span></p>
                    <p className="mt-1 text-[11px] text-slate-500">Your workspace relationship is separate from the permissions assigned to your account and from any IIS case assignment.</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => void activateWorkspace(workspace.workspace_id)}
                    disabled={selectingWorkspaceId !== null}
                    className="inline-flex min-h-10 shrink-0 items-center justify-center rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    {busy ? "Checking access..." : "Open workspace"}
                  </button>
                </article>
              );
            })}
          </div>
        ) : (
          <div className="mt-6 rounded-xl border border-slate-200 bg-slate-50 p-5">
            <h2 className="font-semibold">No active workspace membership</h2>
            <p className="mt-2 text-sm leading-6 text-slate-600">Your account is authenticated, but no active workspace membership is currently available. Accept a valid invitation or contact TTL support.</p>
            <Link href="/" className="mt-4 inline-flex text-sm font-semibold text-slate-800 underline">Return to TTL home</Link>
          </div>
        )}

        <div className="mt-7 border-t border-slate-100 pt-4 text-xs leading-5 text-slate-500">
          Workspace selection changes the active navigation context only. TTL checks your permissions on every protected workspace request, and IIS independently validates case-specific assignments.
        </div>
      </section>
    </main>
  );
}
