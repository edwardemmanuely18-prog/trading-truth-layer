"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { useAuth } from "@/components/AuthProvider";
import { useWorkspacePageAccessV2 } from "@/hooks/useWorkspaceEntitlementsV2";
import { reconcileWorkspacePlanEntitlements } from "@/lib/billing-v2-api";
import { isPageAccessGranted } from "@/lib/billing-v2-contracts";

type Props = {
  entitlementKey: string;
  featureLabel: string;
  children: ReactNode;
};

export default function EntitlementPageGate({ entitlementKey, featureLabel, children }: Props) {
  const params = useParams();
  const rawWorkspaceId = Array.isArray(params?.workspaceId) ? params.workspaceId[0] : params?.workspaceId;
  const workspaceId = Number(rawWorkspaceId);
  const { hasWorkspaceRole } = useAuth();
  const isWorkspaceOwner = hasWorkspaceRole(workspaceId, ["owner"]);
  const { decision, state, refresh, errorCode } = useWorkspacePageAccessV2(workspaceId, entitlementKey);
  const [reconciling, setReconciling] = useState(false);
  const [reconciliationError, setReconciliationError] = useState<string | null>(null);
  const [reconciliationMessage, setReconciliationMessage] = useState<string | null>(null);

  const handleReconcile = async () => {
    setReconciling(true);
    setReconciliationError(null);
    setReconciliationMessage(null);
    try {
      const result = await reconcileWorkspacePlanEntitlements(workspaceId);
      if (result.reconciliation.skipped_internal_workspace) {
        setReconciliationMessage("This internal workspace uses its separately managed compensation entitlements.");
      } else {
        setReconciliationMessage(
          `Workspace plan entitlements reconciled. ${result.reconciliation.materialized_grants} grants materialized from ${result.reconciliation.grant_source}.`
        );
      }
      refresh();
    } catch (reason: unknown) {
      setReconciliationError(
        reason instanceof Error
          ? reason.message
          : "Workspace plan reconciliation failed. Contact platform support."
      );
    } finally {
      setReconciling(false);
    }
  };

  // Keep the existing V1 access path operational until the V2 rollout flag is enabled.
  // Once enabled, missing, blocked or malformed grants deny access in this UI boundary.
  if (state === "disabled") return <>{children}</>;

  if (state === "loading") {
    return (
      <div className="mx-auto max-w-4xl px-6 py-20">
        <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
          <div className="h-2 w-28 animate-pulse rounded-full bg-slate-200" />
          <p className="mt-5 text-sm text-slate-600">Verifying this workspace&apos;s commercial access.</p>
        </div>
      </div>
    );
  }

  if (state === "denied") {
    const dashboardDomainDenied = errorCode === "workspace_domain_access_denied";
    const missingAssignment = errorCode === "workspace_access_assignment_missing";
    return (
      <div className="mx-auto max-w-4xl px-6 py-20">
        <section className="rounded-2xl border border-rose-200 bg-white p-8 shadow-sm">
          <h1 className="text-xl font-semibold text-slate-950">Workspace authorization required</h1>
          <p className="mt-3 text-sm leading-6 text-slate-600">
            {dashboardDomainDenied
              ? "Your current member access assignment does not include the Dashboard Read-only permission. The workspace's commercial entitlement is checked separately."
              : missingAssignment
                ? "This membership does not have one active, effective Authorization V2 access assignment for the workspace."
                : "Your current workspace authorization does not permit this page. The workspace's commercial entitlement is checked separately."}
          </p>
          <p className="mt-3 text-sm leading-6 text-slate-600">
            Ask the workspace Authorization administrator to review your active workspace membership and assigned domain access. Dashboard viewing requires at least Read-only Dashboard access.
          </p>
          {errorCode ? <p className="mt-3 text-xs text-slate-500">Authorization result: {errorCode.replace(/_/g, " ")}</p> : null}
          <button type="button" onClick={refresh} className="mt-5 rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white">
            Retry authorization
          </button>
        </section>
      </div>
    );
  }

  if (state === "error") {
    return (
      <div className="mx-auto max-w-4xl px-6 py-20">
        <section className="rounded-2xl border border-amber-200 bg-white p-8 shadow-sm">
          <h1 className="text-xl font-semibold text-slate-950">Access verification unavailable</h1>
          <p className="mt-3 text-sm leading-6 text-slate-600">
            TTL could not verify the current entitlement state. The protected page remains unavailable until verification succeeds.
          </p>
          <button type="button" onClick={refresh} className="mt-5 rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white">
            Retry verification
          </button>
        </section>
      </div>
    );
  }

  if (isPageAccessGranted(decision)) return <>{children}</>;

  const blockedReason = decision?.reason;
  return (
    <div className="mx-auto max-w-4xl px-6 py-20">
      <section className="rounded-2xl border border-slate-200 bg-white p-9 shadow-sm">
        <div className="text-xs font-bold uppercase tracking-[0.18em] text-slate-500">Workspace entitlement</div>
        <h1 className="mt-3 text-2xl font-semibold tracking-tight text-slate-950">{featureLabel} is not included</h1>
        <p className="mt-3 text-sm leading-7 text-slate-600">
          The current effective commercial record does not grant access to this capability. Access is determined by the workspace&apos;s time-effective entitlement grants, not by a client-selected plan label.
        </p>
        {blockedReason ? <p className="mt-3 text-xs text-slate-500">Verification state: {blockedReason.replace(/_/g, " ")}</p> : null}
        {isWorkspaceOwner && blockedReason === "no_effective_grant" ? (
          <div className="mt-5 rounded-xl border border-blue-100 bg-blue-50/60 p-4">
            <p className="text-xs leading-5 text-slate-700">
              The workspace owner can request a controlled reconciliation of the current published plan. This does not change member access assignments or purchase a subscription.
            </p>
            <button
              type="button"
              onClick={() => void handleReconcile()}
              disabled={reconciling}
              className="mt-3 rounded-xl bg-slate-950 px-4 py-2.5 text-xs font-semibold text-white disabled:cursor-wait disabled:opacity-60"
            >
              {reconciling ? "Reconciling workspace plan…" : "Reconcile workspace plan access"}
            </button>
            {reconciliationMessage ? <p role="status" className="mt-2 text-xs text-emerald-800">{reconciliationMessage}</p> : null}
            {reconciliationError ? <p role="alert" className="mt-2 text-xs text-rose-700">{reconciliationError}</p> : null}
          </div>
        ) : null}
        <div className="mt-6 flex flex-wrap gap-3">
          <Link href="/pricing" className="rounded-xl bg-slate-950 px-5 py-3 text-sm font-semibold text-white">
            Review published plans
          </Link>
          <Link href={`/workspace/${workspaceId}/dashboard`} className="rounded-xl border border-slate-300 px-5 py-3 text-sm font-semibold text-slate-700">
            Return to dashboard
          </Link>
        </div>
      </section>
    </div>
  );
}
