"use client";

import { ReactNode, useEffect, useMemo } from "react";
import { useParams, usePathname, useRouter } from "next/navigation";
import { useAuth } from "../../../components/AuthProvider";
import { WorkspaceTimeProvider } from "../../../components/WorkspaceTimeProvider";
import NotificationRuntimeProvider from "../../../components/notifications-v2/NotificationRuntimeProvider";
import { getStoredActiveWorkspaceId, setStoredActiveWorkspaceId } from "../../../lib/api";
import { getWorkspaceLandingPath } from "../../../lib/active-workspace-api";

export default function WorkspaceRouteLayout({
  children,
}: {
  children: ReactNode;
}) {
  const params = useParams();
  const pathname = usePathname();
  const router = useRouter();
  const { user, workspaces, loading } = useAuth();

  const workspaceId = useMemo(() => {
    const raw = Array.isArray(params?.workspaceId)
      ? params.workspaceId[0]
      : params?.workspaceId;
    const parsed = Number(raw);
    return Number.isNaN(parsed) ? null : parsed;
  }, [params]);

  const workspaceMembership = useMemo(() => {
    if (!workspaceId) return null;
    return workspaces.find((w) => w.workspace_id === workspaceId) ?? null;
  }, [workspaceId, workspaces]);

  useEffect(() => {
    if (loading) return;

    if (!user) {
      const redirect = pathname || "/";
      router.replace(`/login?redirect=${encodeURIComponent(redirect)}`);
      return;
    }

    if (!workspaceId) {
      router.replace("/");
      return;
    }

    if (workspaceMembership) {
      // The URL is the visible workspace context; storage is only a last-used UI preference.
      if (getStoredActiveWorkspaceId() !== workspaceMembership.workspace_id) {
        setStoredActiveWorkspaceId(workspaceMembership.workspace_id);
      }
      return;
    }

    if (workspaces.length === 1) {
      const onlyWorkspaceId = workspaces[0].workspace_id;
      setStoredActiveWorkspaceId(onlyWorkspaceId);
      void getWorkspaceLandingPath(onlyWorkspaceId).then((landingPath) => {
        router.replace(landingPath);
      });
      return;
    }
    if (workspaces.length > 1) {
      router.replace("/workspaces/select");
      return;
    }
    router.replace("/");
  }, [loading, user, workspaceId, workspaceMembership, workspaces, pathname, router]);

  if (loading) {
    return (
      <div className="min-h-screen bg-slate-950 px-5 py-8 text-slate-900 sm:px-8">
        <div className="mx-auto max-w-[1440px] overflow-hidden rounded-3xl border border-slate-700/70 bg-slate-900 shadow-2xl">
          <div className="border-b border-slate-800 bg-slate-950 px-6 py-5 sm:px-8">
            <div className="flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-white text-xs font-bold text-slate-950">
                TTL
              </div>
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-500">
                  Trading Truth Layer
                </div>
                <div className="mt-1 text-sm font-semibold text-white">
                  Institutional workspace
                </div>
              </div>
            </div>
          </div>
          <div className="px-6 py-14 sm:px-8">
            <div className="h-2 w-28 animate-pulse rounded-full bg-slate-700" />
            <div className="mt-4 h-4 w-56 animate-pulse rounded bg-slate-800" />
            <div className="mt-3 h-3 w-80 max-w-full animate-pulse rounded bg-slate-800" />
          </div>
        </div>
      </div>
    );
  }

  if (!user || !workspaceId || !workspaceMembership) {
    return (
      <div className="min-h-screen bg-slate-950 px-5 py-8 text-slate-900 sm:px-8">
        <div className="mx-auto max-w-[1440px] overflow-hidden rounded-3xl border border-slate-700/70 bg-white shadow-2xl">
          <div className="border-b border-slate-200 bg-slate-950 px-6 py-5 text-white sm:px-8">
            <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-400">
              Workspace Control Plane
            </div>
            <div className="mt-1 text-base font-semibold">
              Checking workspace access
            </div>
          </div>
          <div className="px-6 py-10 sm:px-8">
            <p className="text-sm leading-6 text-slate-600">
              Validating the selected workspace and your current membership before the institutional workspace is rendered.
            </p>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[radial-gradient(circle_at_top,rgba(15,23,42,0.05),transparent_34%),#f1f5f9] text-slate-950">
      <div className="min-h-screen border-x border-slate-200/80 bg-slate-50/70 shadow-[0_0_90px_rgba(15,23,42,0.05)]">
        <div className="mx-auto min-h-screen max-w-[1600px]">
          <a
            href="#workspace-content"
            className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[100] focus:rounded-xl focus:bg-slate-950 focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-white"
          >
            Skip to workspace content
          </a>
          <div id="workspace-content"><NotificationRuntimeProvider workspaceId={workspaceId}><WorkspaceTimeProvider workspaceId={workspaceId}>{children}</WorkspaceTimeProvider></NotificationRuntimeProvider></div>
        </div>
      </div>
    </div>
  );
}
