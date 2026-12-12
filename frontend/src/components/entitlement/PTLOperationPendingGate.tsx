"use client";

import type { ReactNode } from "react";
import { useWorkspacePageAccessV2 } from "@/hooks/useWorkspaceEntitlementsV2";
import { isPageAccessGranted } from "@/lib/billing-v2-contracts";

type Props = {
  workspaceId: number;
  entitlementKey: string;
  operationLabel: string;
  children: ReactNode;
};

/**
 * Retains V1-compatible controls while Entitlements V2 is disabled. Once V2
 * is enabled, hides operations that have no approved D05 commercial key.
 * Backend service guards remain authoritative and fail closed independently.
 */
export default function PTLOperationPendingGate({ workspaceId, entitlementKey, operationLabel, children }: Props) {
  const { decision, state, refresh } = useWorkspacePageAccessV2(workspaceId, entitlementKey);

  if (state === "disabled") return <>{children}</>;
  if (state === "loading") {
    return <span className="text-[11px] text-slate-500" role="status">Verifying operation availability…</span>;
  }
  if (state === "error") {
    return (
      <span className="text-[11px] text-amber-800" role="note">
        {operationLabel} is unavailable because entitlement verification could not be completed.{" "}
        <button type="button" onClick={refresh} className="underline underline-offset-2">Retry</button>
      </span>
    );
  }
  if (isPageAccessGranted(decision)) return <>{children}</>;

  return (
    <span className="text-[11px] text-amber-800" role="note">
      {operationLabel} is not included in this workspace&apos;s current effective entitlement grants.
    </span>
  );
}
