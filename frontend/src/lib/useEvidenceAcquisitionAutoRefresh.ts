"use client";

import { useEffect, useRef } from "react";
import {
  WORKSPACE_EVIDENCE_UPDATED_EVENT,
  WORKSPACE_EVIDENCE_UPDATED_STORAGE_KEY,
  type WorkspaceEvidenceUpdatedDetail,
} from "./evidence-acquisition-events";

export function useEvidenceAcquisitionAutoRefresh(
  workspaceId: number,
  refresh: () => void,
  intervalMs = 15_000,
): void {
  const refreshRef = useRef(refresh);

  useEffect(() => {
    refreshRef.current = refresh;
  }, [refresh]);

  useEffect(() => {
    let lastRefreshAt = 0;
    const runRefresh = () => {
      if (document.visibilityState !== "visible") return;
      const now = Date.now();
      // Focus + visibility can fire together; coalesce the duplicate signal.
      if (now - lastRefreshAt < 1_000) return;
      lastRefreshAt = now;
      refreshRef.current();
    };

    const handleWorkspaceEvent = (event: Event) => {
      const detail = (event as CustomEvent<WorkspaceEvidenceUpdatedDetail>).detail;
      if (detail?.workspaceId === workspaceId) runRefresh();
    };
    const handleStorage = (event: StorageEvent) => {
      if (event.key !== WORKSPACE_EVIDENCE_UPDATED_STORAGE_KEY || !event.newValue) return;
      try {
        const detail = JSON.parse(event.newValue) as WorkspaceEvidenceUpdatedDetail;
        if (detail.workspaceId === workspaceId) runRefresh();
      } catch {
        // Ignore malformed cross-tab notifications.
      }
    };

    const intervalId = window.setInterval(runRefresh, intervalMs);
    document.addEventListener("visibilitychange", runRefresh);
    window.addEventListener("focus", runRefresh);
    window.addEventListener(WORKSPACE_EVIDENCE_UPDATED_EVENT, handleWorkspaceEvent);
    window.addEventListener("storage", handleStorage);

    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", runRefresh);
      window.removeEventListener("focus", runRefresh);
      window.removeEventListener(WORKSPACE_EVIDENCE_UPDATED_EVENT, handleWorkspaceEvent);
      window.removeEventListener("storage", handleStorage);
    };
  }, [workspaceId, intervalMs]);
}
