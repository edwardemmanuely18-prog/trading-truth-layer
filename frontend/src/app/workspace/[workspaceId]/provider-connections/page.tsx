import { notFound } from "next/navigation";
import ProviderConnectionsOverviewClient from "@/components/provider-connections/ProviderConnectionsOverviewClient";

export default async function ProviderConnectionsPage({
    params,
}: {
    params: Promise<{ workspaceId: string }>;
}) {
    const { workspaceId: workspaceIdParam } = await params;
    const workspaceId = Number(workspaceIdParam);

    if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
        notFound();
    }

    return <ProviderConnectionsOverviewClient workspaceId={workspaceId} />;
}
