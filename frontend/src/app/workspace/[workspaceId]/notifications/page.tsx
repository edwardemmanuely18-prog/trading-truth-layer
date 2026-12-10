"use client";

import { useParams } from "next/navigation";
import Navbar from "../../../../components/Navbar";
import NotificationCenter from "../../../../components/notifications-v2/NotificationCenter";

export default function WorkspaceNotificationsPage() {
  const params = useParams<{ workspaceId: string | string[] }>();
  const rawWorkspaceId = params?.workspaceId;
  const workspaceId = Number(Array.isArray(rawWorkspaceId) ? rawWorkspaceId[0] : rawWorkspaceId);
  const validWorkspaceId = Number.isSafeInteger(workspaceId) && workspaceId > 0;

  return (
    <>
      <Navbar workspaceId={validWorkspaceId ? workspaceId : undefined} />
      <main className="min-h-[calc(100vh-180px)] px-4 py-8 sm:px-6 lg:px-8">
        {validWorkspaceId ? (
          <NotificationCenter workspaceId={workspaceId} />
        ) : (
          <div role="alert" className="mx-auto max-w-3xl rounded-2xl border border-rose-200 bg-rose-50 p-5 text-sm text-rose-800">
            A valid workspace could not be resolved. Return to the workspace dashboard and try again.
          </div>
        )}
      </main>
    </>
  );
}
