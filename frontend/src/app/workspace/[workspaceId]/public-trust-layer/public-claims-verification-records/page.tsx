import Navbar from "@/components/Navbar";
import WorkspaceRequestFailureNotice from "@/components/WorkspaceRequestFailureNotice";
import PublicClaimsVerificationWorkspace from "@/components/public-trust-layer/PublicClaimsVerificationWorkspace";
import { FileCheck2 } from "lucide-react";

import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
export default async function PublicClaimsVerificationRecordsPage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId: rawWorkspaceId } = await params;
  const workspaceId = Number(rawWorkspaceId);

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    return (
      <div className="p-6">
        <WorkspaceRequestFailureNotice error={new Error("A valid workspace ID is required.")} areaLabel="PTL public claim records" />
      </div>
    );
  }

  return (
    <EntitlementPageGate entitlementKey="feature.public_trust.page.public_claims_verification_records.access" featureLabel="Public Trust Layer">
    <div className="min-h-screen bg-slate-50">
      <Navbar workspaceId={workspaceId} />
      <div className="mx-auto w-full max-w-[1600px] space-y-5 p-4 md:p-6">
        <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">
          <FileCheck2 className="h-4 w-4" aria-hidden="true" /> Public Trust Layer
        </div>
        <PublicClaimsVerificationWorkspace workspaceId={workspaceId} />
      </div>
    </div>
    </EntitlementPageGate>
  );
}
