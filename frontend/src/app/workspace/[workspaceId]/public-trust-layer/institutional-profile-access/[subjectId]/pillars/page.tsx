"use client";

import { useParams } from "next/navigation";
import { Layers3 } from "lucide-react";
import Navbar from "@/components/Navbar";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import PTLPillarProfileDirectory from "@/components/public-trust-layer/PTLPillarProfileDirectory";

export default function PTLPillarProfileDirectoryPage() {
  const params = useParams<{ workspaceId: string; subjectId: string }>();
  const workspaceId = Number(params.workspaceId);
  const subjectId = typeof params.subjectId === "string" ? params.subjectId : "";

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1 || !subjectId.trim()) {
    return <div className="p-6"><WorkspaceRequestFailureNotice error={new Error("A valid workspace ID and PTL subject ID are required.")} areaLabel="the PTL pillar directory" /></div>;
  }

  return (
    <EntitlementPageGate entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" featureLabel="Public Trust Layer">
      <div className="min-h-screen bg-slate-50">
        <Navbar workspaceId={workspaceId} />
        <div className="mx-auto w-full max-w-[1600px] space-y-5 p-4 md:p-6">
          <PTLPillarProfileDirectory workspaceId={workspaceId} subjectId={subjectId} />
        </div>
      </div>
    </EntitlementPageGate>
  );
}
