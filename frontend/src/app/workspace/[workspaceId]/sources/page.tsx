import { notFound } from "next/navigation";
import EvidenceSourcesClient from "@/components/evidence-acquisition/EvidenceSourcesClient";

export default async function EvidenceSourcesPage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId: workspaceIdParam } = await params;
  const workspaceId = Number(workspaceIdParam);

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    notFound();
  }

  return <EvidenceSourcesClient workspaceId={workspaceId} />;
}
