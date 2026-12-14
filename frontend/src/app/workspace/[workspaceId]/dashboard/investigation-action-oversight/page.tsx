import { notFound } from "next/navigation";
import InvestigationActionOversightClient from "@/components/dashboard-v2/InvestigationActionOversightClient";

type PageProps = {
  params: Promise<{ workspaceId: string }>;
};

export default async function InvestigationActionOversightPage({ params }: PageProps) {
  const { workspaceId: rawWorkspaceId } = await params;
  const workspaceId = Number(rawWorkspaceId);
  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) notFound();
  return <InvestigationActionOversightClient workspaceId={workspaceId} />;
}
