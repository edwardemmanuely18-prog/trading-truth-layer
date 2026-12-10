"use client";

import { useParams } from "next/navigation";
import { Building2 } from "lucide-react";
import Navbar from "@/components/Navbar";
import ProfileFoundationWorkspace from "@/components/public-trust-layer/ProfileFoundationWorkspace";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";

import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
export default function FundInstitutionStrategyProfilePage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    return <div className="p-6"><WorkspaceRequestFailureNotice error={new Error("A valid workspace ID is required.")} areaLabel="the profile workspace" /></div>;
  }

  return (
    <EntitlementPageGate entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" featureLabel="Public Trust Layer">
    <div className="min-h-screen bg-slate-50">
      <Navbar workspaceId={workspaceId} />
      <div className="mx-auto w-full max-w-[1600px] space-y-5 p-4 md:p-6">
        <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
        <Building2 className="h-4 w-4" /> Public Trust Layer
        </div>
        <ProfileFoundationWorkspace workspaceId={workspaceId} />
      </div>
    </div>
    </EntitlementPageGate>
  );
}
