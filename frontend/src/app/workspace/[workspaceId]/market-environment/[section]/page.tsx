"use client";

import { useParams } from "next/navigation";
import MarketEnvironmentSectionPage from "../../../../../components/market-environment/MarketEnvironmentSection";
import { ErrorNotice, MarketEnvironmentFrame, type MarketEnvironmentSection } from "../../../../../components/market-environment/MarketEnvironmentUI";

const allowedSections: Exclude<MarketEnvironmentSection, "overview">[] = [
  "sources", "connectors", "datasets", "series", "observations", "releases",
  "analytics", "states", "acquisition", "claim-context", "audit",
];

export default function MarketEnvironmentSectionRoute() {
  const params = useParams<{ workspaceId: string; section: string }>();
  const workspaceId = Number(params.workspaceId);
  const section = params.section as MarketEnvironmentSection;
  if (!Number.isInteger(workspaceId) || workspaceId < 1) {
    return <div className="p-8"><ErrorNotice message="A valid workspace ID is required to open Market Environment." /></div>;
  }
  if (!allowedSections.includes(section as Exclude<MarketEnvironmentSection, "overview">)) {
    return <MarketEnvironmentFrame workspaceId={workspaceId} activeSection="overview"><ErrorNotice message="The requested Market Environment module does not exist." /></MarketEnvironmentFrame>;
  }
  return (
    <MarketEnvironmentFrame workspaceId={workspaceId} activeSection={section}>
      <MarketEnvironmentSectionPage workspaceId={workspaceId} section={section as Exclude<MarketEnvironmentSection, "overview">} />
    </MarketEnvironmentFrame>
  );
}
