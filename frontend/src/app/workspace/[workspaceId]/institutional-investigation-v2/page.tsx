"use client";

import { useParams } from "next/navigation";
import CasePortfolioCommandCentre from "@/components/institutional-investigation-v2/cases/CasePortfolioCommandCentre";

export default function InstitutionalInvestigationV2PortfolioPage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) return <p className="text-sm text-rose-700">Invalid workspace identifier.</p>;
  return <CasePortfolioCommandCentre workspaceId={workspaceId} />;
}
