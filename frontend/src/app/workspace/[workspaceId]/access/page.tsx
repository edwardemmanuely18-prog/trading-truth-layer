"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { getMyWorkspaceAuthorizationV2, type MyWorkspaceAuthorizationV2 } from "@/lib/active-workspace-api";
import { resolveWorkspaceLandingPath } from "@/lib/active-workspace-context";
import { getWorkspaceNavigationEntitlementsV2 } from "@/lib/billing-v2-api";
import type { WorkspaceNavigationEntitlementsV2 } from "@/lib/billing-v2-contracts";

const DOMAIN_LABELS: Record<string, string> = {
  dashboard: "Dashboard",
  evidence_acquisition: "Evidence Acquisition",
  evidence_registry: "Evidence Registry",
  claim_operations: "Claim Operations",
  market_environment: "Market Environment",
  trust_intelligence: "Trust Intelligence",
  iis: "Institutional Investigation Centre",
  public_trust_layer: "Public Trust Layer",
  administration: "Administration",
};

const ACCESS_LABELS: Record<string, string> = {
  operating: "Operating",
  read_only: "Read-only",
  no_access: "No access",
};

export default function WorkspaceAccessOverviewPage() {
  const params = useParams<{ workspaceId: string }>();
  const router = useRouter();
  const searchParams = useSearchParams();
  const workspaceId = Number(params.workspaceId);
  const verificationUnavailable = searchParams.get("verification") === "unavailable";
  const [authorization, setAuthorization] = useState<MyWorkspaceAuthorizationV2 | null>(null);
  const [navigation, setNavigation] = useState<WorkspaceNavigationEntitlementsV2 | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
      setError("The workspace address is not valid.");
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [current, currentNavigation] = await Promise.all([
        getMyWorkspaceAuthorizationV2(workspaceId),
        getWorkspaceNavigationEntitlementsV2(workspaceId),
      ]);
      if (currentNavigation.workspace_id !== workspaceId) {
        throw new Error("TTL returned navigation permissions for a different workspace.");
      }
      setAuthorization(current);
      setNavigation(currentNavigation);
      if (verificationUnavailable) {
        router.replace(`/workspace/${workspaceId}/access`);
      }
    } catch (reason) {
      setAuthorization(null);
      setNavigation(null);
      setError(reason instanceof Error
        ? reason.message
        : "TTL could not verify your current workspace permissions.");
    } finally {
      setLoading(false);
    }
  }, [workspaceId, verificationUnavailable, router]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const domains = useMemo(() => Object.entries(authorization?.domain_access ?? {})
    .map(([key, value]) => ({
      key,
      label: DOMAIN_LABELS[key] ?? key.replace(/_/g, " "),
      level: String(value ?? "no_access").toLowerCase(),
    }))
    .sort((a, b) => a.label.localeCompare(b.label)), [authorization]);

  const hasAnyModuleAccess = domains.some((item) => item.level === "read_only" || item.level === "operating");
  const hasAvailableLandingPage = Boolean(
    authorization &&
    navigation &&
    resolveWorkspaceLandingPath(workspaceId, navigation, authorization) !== `/workspace/${workspaceId}/access`
  );

  return (
    <main className="min-h-screen bg-slate-50 px-5 py-12 text-slate-950">
      <section className="mx-auto max-w-3xl rounded-2xl border border-slate-200 bg-white p-7 shadow-sm sm:p-9">
        <div className="text-xs font-semibold uppercase tracking-[0.18em] text-slate-500">Trading Truth Layer · Workspace {workspaceId}</div>
        <h1 className="mt-3 text-2xl font-semibold tracking-tight">Your workspace access</h1>
        {loading ? (
          <p role="status" className="mt-4 text-sm text-slate-600">Verifying your current workspace permissions…</p>
        ) : error ? (
          <div role="alert" className="mt-5 rounded-xl border border-amber-200 bg-amber-50 p-4">
            <h2 className="font-semibold text-amber-950">Access verification unavailable</h2>
            <p className="mt-2 text-sm leading-6 text-amber-900">{error}</p>
            <button type="button" onClick={() => void refresh()} className="mt-4 rounded-lg bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white">Retry verification</button>
          </div>
        ) : authorization ? (
          <>
            <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4">
              <p className="text-sm leading-6 text-slate-700">
                You are an active member of this workspace. The module list below is based on your current access assignment and workspace page entitlements. This page does not grant or change permissions.
              </p>
            </div>
            {hasAvailableLandingPage ? (
              <div className="mt-5 rounded-xl border border-blue-200 bg-blue-50 p-4">
                <h2 className="font-semibold text-blue-950">An authorized module is available</h2>
                <p className="mt-1 text-sm leading-6 text-blue-900">Your permissions currently identify at least one module you can open. Use the workspace entry link or retry the landing-page check. Direct access to other modules remains separately protected.</p>
                <Link href={`/workspace/${workspaceId}`} className="mt-3 inline-flex rounded-lg bg-slate-950 px-4 py-2 text-sm font-semibold text-white">Open available module</Link>
              </div>
            ) : hasAnyModuleAccess ? (
              <div className="mt-5 rounded-xl border border-amber-200 bg-amber-50 p-4">
                <h2 className="font-semibold text-amber-950">No module page is currently available</h2>
                <p className="mt-1 text-sm leading-6 text-amber-900">Your assignment includes domain access, but no eligible module landing page is currently available. Ask the workspace administrator to review your page access and the workspace plan.</p>
              </div>
            ) : (
              <div className="mt-5 rounded-xl border border-amber-200 bg-amber-50 p-4">
                <h2 className="font-semibold text-amber-950">No module access is assigned</h2>
                <p className="mt-1 text-sm leading-6 text-amber-900">Ask the Workspace Owner or an authorized Workspace Administrator to assign an appropriate published access profile or review your existing assignment.</p>
              </div>
            )}
            <h2 className="mt-7 text-sm font-semibold text-slate-900">Your effective domain access</h2>
            <div className="mt-3 grid gap-2 sm:grid-cols-2">
              {domains.map((item) => (
                <div key={item.key} className="flex items-center justify-between gap-3 rounded-lg border border-slate-200 px-3 py-2.5">
                  <span className="text-sm text-slate-700">{item.label}</span>
                  <span className="shrink-0 text-xs font-semibold text-slate-600">{ACCESS_LABELS[item.level] ?? "Not available"}</span>
                </div>
              ))}
            </div>
            <p className="mt-5 text-xs leading-5 text-slate-500">
              Workspace membership, domain access, individual page entitlements and elevated actions are separate controls. An access profile assignment does not bypass page, resource or workflow authorization.
            </p>
          </>
        ) : null}
        <div className="mt-7 flex flex-wrap gap-3 border-t border-slate-100 pt-5">
          <Link href="/workspaces/select" className="rounded-lg border border-slate-300 px-4 py-2.5 text-sm font-semibold text-slate-700">Choose another workspace</Link>
          <Link href="/" className="rounded-lg px-4 py-2.5 text-sm font-semibold text-slate-600 underline">Return to TTL home</Link>
        </div>
      </section>
    </main>
  );
}
