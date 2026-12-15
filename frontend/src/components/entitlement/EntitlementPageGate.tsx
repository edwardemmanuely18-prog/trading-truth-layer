"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import type { ReactNode } from "react";
import { useWorkspacePageAccessV2 } from "@/hooks/useWorkspaceEntitlementsV2";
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
  const { decision, state, refresh, errorCode } = useWorkspacePageAccessV2(workspaceId, entitlementKey);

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
            Ask the workspace Authorization administrator to review the active membership and its effective V2 domain access. Dashboard viewing requires at least Read-only Dashboard access.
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
