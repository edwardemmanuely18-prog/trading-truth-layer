"use client";

import { useEffect, useRef } from "react";
import { WORKSPACE_EVIDENCE_UPDATED_EVENT } from "./evidence-acquisition-events";

export function useEvidenceAcquisitionAutoRefresh(
  refresh: () => void,
  intervalMs = 15_000,
): void {
  const refreshRef = useRef(refresh);

  useEffect(() => {
    refreshRef.current = refresh;
  }, [refresh]);

  useEffect(() => {
    const refreshWhenVisible = () => {
      if (document.visibilityState === "visible") {
        refreshRef.current();
      }
    };

    const intervalId = window.setInterval(refreshWhenVisible, intervalMs);
    document.addEventListener("visibilitychange", refreshWhenVisible);
    window.addEventListener("focus", refreshWhenVisible);
    window.addEventListener(WORKSPACE_EVIDENCE_UPDATED_EVENT, refreshWhenVisible);

    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", refreshWhenVisible);
      window.removeEventListener("focus", refreshWhenVisible);
      window.removeEventListener(WORKSPACE_EVIDENCE_UPDATED_EVENT, refreshWhenVisible);
    };
  }, [intervalMs]);
}
