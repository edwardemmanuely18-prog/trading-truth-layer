"use client";

import { useParams } from "next/navigation";
import { Layers3 } from "lucide-react";
import Navbar from "@/components/Navbar";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import PTLPillarProfileWorkspace from "@/components/public-trust-layer/PTLPillarProfileWorkspace";

export default function PTLPillarProfilePage() {
  const params = useParams<{ workspaceId: string; subjectId: string; pillarSlug: string }>();
  const workspaceId = Number(params.workspaceId);
  const subjectId = typeof params.subjectId === "string" ? params.subjectId : "";
  const pillarSlug = typeof params.pillarSlug === "string" ? params.pillarSlug : "";

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1 || !subjectId.trim() || !pillarSlug.trim()) {
    return <div className="p-6"><WorkspaceRequestFailureNotice error={new Error("A valid workspace ID, PTL subject ID and pillar identifier are required.")} areaLabel="the PTL pillar profile" /></div>;
  }

  return (
    <EntitlementPageGate entitlementKey="feature.public_trust.page.fund_institution_strategy_profile.access" featureLabel="Public Trust Layer">
      <div className="min-h-screen bg-slate-50">
        <Navbar workspaceId={workspaceId} />
        <div className="mx-auto w-full max-w-[1600px] space-y-5 p-4 md:p-6">
          <PTLPillarProfileWorkspace workspaceId={workspaceId} subjectId={subjectId} pillarSlug={pillarSlug} />
        </div>
      </div>
    </EntitlementPageGate>
  );
}
