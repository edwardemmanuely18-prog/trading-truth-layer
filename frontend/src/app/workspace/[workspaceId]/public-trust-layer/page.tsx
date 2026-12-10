import Navbar from "@/components/Navbar";
import PublicTrustLayerHomeContent from "@/components/public-trust-layer/PublicTrustLayerHomeContent";

export default async function PublicTrustLayerHomePage({
  params,
}: {
  params: Promise<{ workspaceId: string }>;
}) {
  const { workspaceId } = await params;
  return (
    <div className="min-h-screen bg-slate-50">
      <Navbar workspaceId={Number(workspaceId)} />
      <PublicTrustLayerHomeContent workspaceId={Number(workspaceId)} />
    </div>
  );
}
