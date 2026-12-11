"use client";

import type { ReactNode } from "react";
import { useParams } from "next/navigation";
import Navbar from "@/components/Navbar";
import IISDomainShell from "@/components/institutional-investigation-v2/domain/IISDomainShell";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
import IISCommercialPageGate from "@/components/institutional-investigation-v2/security/IISCommercialPageGate";

export default function InstitutionalInvestigationV2Layout({ children }: { children: ReactNode }) {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    return <div className="mx-auto max-w-3xl p-8 text-sm text-rose-800">A valid workspace identifier is required to open the Investigation Centre.</div>;
  }

  return (
    <>
      <Navbar workspaceId={workspaceId} />
      <IISDomainShell workspaceId={workspaceId}>
        <EntitlementPageGate
          entitlementKey="feature.iis.access"
          featureLabel="Institutional Investigation Centre"
        >
          <IISCommercialPageGate>{children}</IISCommercialPageGate>
        </EntitlementPageGate>
      </IISDomainShell>
    </>
  );
}
