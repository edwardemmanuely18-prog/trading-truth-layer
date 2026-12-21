import { redirect } from "next/navigation";

export default async function WindowsAgentControlPlanePage({
    params,
}: {
    params: Promise<{ workspaceId: string }>;
}) {
    const { workspaceId } = await params;
    redirect(`/workspace/${encodeURIComponent(workspaceId)}/provider-connections`);
}
