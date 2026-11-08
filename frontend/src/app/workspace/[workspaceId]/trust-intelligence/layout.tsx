"use client";

import type { ReactNode } from "react";
import { useParams } from "next/navigation";

import Navbar from "@/components/Navbar";
import TrustIntelligenceDomainShell from "@/components/trust-intelligence-v2/TrustIntelligenceDomainShell";

export default function TrustIntelligenceLayout({
  children,
}: {
  children: ReactNode;
}) {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);

  return (
    <>
      <Navbar workspaceId={workspaceId} />
      <TrustIntelligenceDomainShell workspaceId={workspaceId}>
        {children}
      </TrustIntelligenceDomainShell>
    </>
  );
}