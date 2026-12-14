import { notFound } from "next/navigation";
import OperationalHealthControlPostureClient from "@/components/dashboard-v2/OperationalHealthControlPostureClient";

export default async function OperationalHealthControlPosturePage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId: workspaceIdParam } = await params;
  const workspaceId = Number(workspaceIdParam);

  if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
    notFound();
  }

  return <OperationalHealthControlPostureClient workspaceId={workspaceId} />;
}
