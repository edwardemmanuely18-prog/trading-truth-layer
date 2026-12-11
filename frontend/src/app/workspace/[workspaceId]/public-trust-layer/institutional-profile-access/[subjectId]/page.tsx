"use client";

import { useParams } from "next/navigation";
import { ShieldCheck } from "lucide-react";
import Navbar from "@/components/Navbar";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import InstitutionalProfilePresentation from "@/components/public-trust-layer/InstitutionalProfilePresentation";

export default function InstitutionalProfilePresentationPage() {
  const params = useParams<{ workspaceId: string; subjectId: string }>();
  const workspaceId = Number(params.workspaceId);
  const subjectId = typeof params.subjectId === "string" ? params.subjectId : "";

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1 || !subjectId.trim()) {
    return <div className="p-6"><WorkspaceRequestFailureNotice error={new Error("A valid workspace ID and profile subject ID are required.")} areaLabel="institutional profile presentation" /></div>;
  }

  return (
    <EntitlementPageGate entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" featureLabel="Public Trust Layer">
      <div className="min-h-screen bg-slate-50">
        <Navbar workspaceId={workspaceId} />
        <div className="mx-auto w-full max-w-[1600px] space-y-5 p-4 md:p-6">
          <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
            <ShieldCheck className="h-4 w-4" aria-hidden="true" /> Public Trust Layer
          </div>
          <InstitutionalProfilePresentation workspaceId={workspaceId} subjectId={subjectId} />
        </div>
      </div>
    </EntitlementPageGate>
  );
}
