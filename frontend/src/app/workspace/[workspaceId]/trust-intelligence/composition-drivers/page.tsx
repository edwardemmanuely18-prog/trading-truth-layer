"use client";

import { useParams } from "next/navigation";

import TrustIntelligenceSubdomainPage from "@/components/trust-intelligence-v2/TrustIntelligenceSubdomainPage";

export default function TrustIntelligencecomposition_driversPage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  return <TrustIntelligenceSubdomainPage workspaceId={workspaceId} slug="composition-drivers" />;
}
