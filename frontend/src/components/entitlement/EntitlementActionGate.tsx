"use client";

import type { ReactNode } from "react";
import { useWorkspacePageAccessV2 } from "@/hooks/useWorkspaceEntitlementsV2";
import { isPageAccessGranted } from "@/lib/billing-v2-contracts";

type Props = {
  workspaceId: number;
  entitlementKey: string;
  children: ReactNode;
};

/** Narrow operation-level UI projection; backend route and service checks remain authoritative. */
export default function EntitlementActionGate({ workspaceId, entitlementKey, children }: Props) {
  const { decision, state } = useWorkspacePageAccessV2(workspaceId, entitlementKey);
  if (state === "disabled" || isPageAccessGranted(decision)) return <>{children}</>;
  if (state === "loading") return <span className="text-[11px] text-slate-500" role="status">Verifying operation access…</span>;
  return <span className="text-[11px] text-slate-500" role="note">This operation is unavailable until workspace entitlement verification succeeds.</span>;
}
