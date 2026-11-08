"use client";

import { useEffect } from "react";
import { useParams, useRouter } from "next/navigation";

export default function LegacyTrustIntelligenceClaimRoute() {
  const params = useParams<{ workspaceId: string }>();
  const router = useRouter();

  useEffect(() => {
    const workspaceId = String(params.workspaceId ?? "");
    router.replace(`/workspace/${workspaceId}/trust-intelligence`);
  }, [params.workspaceId, router]);

  return (
    <div className="mx-auto w-full max-w-[1680px] px-4 py-10 text-sm text-slate-500">
      Redirecting to Trust Intelligence…
    </div>
  );
}
