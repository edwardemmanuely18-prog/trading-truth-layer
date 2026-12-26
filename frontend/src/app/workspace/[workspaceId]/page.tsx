"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { getWorkspaceLandingPath } from "@/lib/active-workspace-api";

export default function WorkspaceLandingRoute() {
  const params = useParams<{ workspaceId: string }>();
  const router = useRouter();
  const workspaceId = Number(params.workspaceId);
  const [unavailable, setUnavailable] = useState(false);

  useEffect(() => {
    let active = true;
    if (!Number.isSafeInteger(workspaceId) || workspaceId < 1) {
      router.replace("/workspaces/select");
      return () => { active = false; };
    }

    void getWorkspaceLandingPath(workspaceId).then((path) => {
      if (active) router.replace(path);
    }).catch(() => {
      if (active) setUnavailable(true);
    });

    return () => { active = false; };
  }, [workspaceId, router]);

  return (
    <main className="min-h-screen bg-slate-50 px-5 py-16 text-slate-950">
      <section className="mx-auto max-w-xl rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="text-xl font-semibold">Opening your workspace</h1>
        <p role="status" className="mt-3 text-sm leading-6 text-slate-600">
          {unavailable
            ? "We could not confirm a workspace landing page. Please open the access overview or retry."
            : "Checking your current workspace permissions and available modules."}
        </p>
        {unavailable ? (
          <button
            type="button"
            onClick={() => router.replace(`/workspace/${workspaceId}/access?verification=unavailable`)}
            className="mt-5 rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white"
          >
            View access overview
          </button>
        ) : null}
      </section>
    </main>
  );
}
