"use client";

import { useParams } from "next/navigation";
import { ShieldCheck } from "lucide-react";
import Navbar from "@/components/Navbar";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import InstitutionalProfileAccessWorkspace from "@/components/public-trust-layer/InstitutionalProfileAccessWorkspace";

export default function InstitutionalProfileAccessPage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    return <div className="p-6"><WorkspaceRequestFailureNotice error={new Error("A valid workspace ID is required.")} areaLabel="institutional profile access" /></div>;
  }

  return (
    <EntitlementPageGate entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" featureLabel="Public Trust Layer">
      <div className="min-h-screen bg-slate-50">
        <Navbar workspaceId={workspaceId} />
        <div className="mx-auto w-full max-w-[1600px] space-y-5 p-4 md:p-6">
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
            <ShieldCheck className="h-4 w-4" aria-hidden="true" /> Public Trust Layer
          </div>
          <InstitutionalProfileAccessWorkspace workspaceId={workspaceId} />
        </div>
      </div>
    </EntitlementPageGate>
  );
}
