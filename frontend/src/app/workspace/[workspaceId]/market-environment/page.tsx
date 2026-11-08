"use client";

import { useParams } from "next/navigation";
import MarketEnvironmentOverview from "../../../../components/market-environment/MarketEnvironmentOverview";
import { ErrorNotice, MarketEnvironmentFrame } from "../../../../components/market-environment/MarketEnvironmentUI";

export default function MarketEnvironmentOverviewPage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  if (!Number.isInteger(workspaceId) || workspaceId < 1) {
    return <div className="p-8"><ErrorNotice message="A valid workspace ID is required to open Market Environment." /></div>;
  }
  return <MarketEnvironmentFrame workspaceId={workspaceId} activeSection="overview"><MarketEnvironmentOverview workspaceId={workspaceId} /></MarketEnvironmentFrame>;
}
