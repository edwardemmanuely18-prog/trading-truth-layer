import { notFound } from "next/navigation";
import InstitutionalOverviewClient from "@/components/dashboard-v2/InstitutionalOverviewClient";

export default async function WorkspaceDashboardV2Page({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId: workspaceIdParam } = await params;
  const workspaceId = Number(workspaceIdParam);

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    notFound();
  }

  return <InstitutionalOverviewClient workspaceId={workspaceId} />;
}
