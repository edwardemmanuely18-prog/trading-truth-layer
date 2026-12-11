"use client";

import type { ReactNode } from "react";
import { useWorkspacePageAccessV2 } from "@/hooks/useWorkspaceEntitlementsV2";

const PROFILE_PAGE_KEY = "feature.public_trust.page.fund_institution_strategy_profile.access";

type Props = {
  workspaceId: number;
  operationLabel: string;
  children: ReactNode;
};

/**
 * Retains V1-compatible controls while Entitlements V2 is disabled. Once V2
 * is enabled, hides operations that have no approved D05 commercial key.
 * Backend service guards remain authoritative and fail closed independently.
 */
export default function PTLOperationPendingGate({ workspaceId, operationLabel, children }: Props) {
  const { state } = useWorkspacePageAccessV2(workspaceId, PROFILE_PAGE_KEY);
  if (state === "disabled") return <>{children}</>;
  if (state === "loading") return <span className="text-[11px] text-slate-500" role="status">Verifying operation availability…</span>;
  if (state === "error") return <span className="text-[11px] text-amber-800" role="note">{operationLabel} is unavailable because entitlement verification could not be completed.</span>;
  return <span className="text-[11px] text-amber-800" role="note">{operationLabel} is temporarily unavailable until its plan-specific commercial capability is approved and mapped.</span>;
}
