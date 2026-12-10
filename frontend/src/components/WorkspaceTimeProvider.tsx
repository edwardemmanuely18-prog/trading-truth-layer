"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { getWorkspaceTimeContext } from "../lib/workspace-settings-v2-api";

type WorkspaceTimeStatus = "loading" | "ready" | "error";
type WorkspaceTimeValue = {
  workspaceId: number | null;
  timezone: string;
  reportingCurrency: string;
  language: string;
  locale: string;
  dateFormat: string;
  source: "workspace_preferences" | "system_defaults" | "fallback";
  preferencesUpdatedAt: string | null;
  status: WorkspaceTimeStatus;
  error: string | null;
  setWorkspaceTimezone: (timezone: string, updatedAt?: string | null) => void;
  setWorkspaceRegionalPreferences: (preferences: {
    timezone: string;
    currency?: string;
    language: string;
    dateFormat: string;
    updatedAt?: string | null;
  }) => void;
  refreshWorkspaceTime: () => Promise<void>;
};

const DEFAULT_LANGUAGE = "English";
const DEFAULT_DATE_FORMAT = "YYYY-MM-DD";
const DEFAULT_LOCALE = "en-US";

function resolveLocale(language: string): string {
  if (!language || language === DEFAULT_LANGUAGE) return DEFAULT_LOCALE;
  try {
    return Intl.getCanonicalLocales(language)[0] ?? DEFAULT_LOCALE;
  } catch {
    return DEFAULT_LOCALE;
  }
}

const WorkspaceTimeContext = createContext<WorkspaceTimeValue | null>(null);

export function WorkspaceTimeProvider({
  workspaceId,
  children,
}: {
  workspaceId: number;
  children: ReactNode;
}) {
  const [timezone, setTimezone] = useState("UTC");
  const [reportingCurrency, setReportingCurrency] = useState("USD");
  const [language, setLanguage] = useState(DEFAULT_LANGUAGE);
  const [dateFormat, setDateFormat] = useState(DEFAULT_DATE_FORMAT);
  const locale = resolveLocale(language);
  const [source, setSource] = useState<WorkspaceTimeValue["source"]>("fallback");
  const [preferencesUpdatedAt, setPreferencesUpdatedAt] = useState<string | null>(null);
  const [status, setStatus] = useState<WorkspaceTimeStatus>("loading");
  const [error, setError] = useState<string | null>(null);
  const requestVersion = useRef(0);

  const applyContext = useCallback((result: Awaited<ReturnType<typeof getWorkspaceTimeContext>>) => {
    setTimezone(result.timezone || "UTC");
    setReportingCurrency(result.currency || "USD");
    setLanguage(result.language || DEFAULT_LANGUAGE);
    setDateFormat(result.date_format || DEFAULT_DATE_FORMAT);
    setSource(result.source || "system_defaults");
    setPreferencesUpdatedAt(result.preferences_updated_at ?? null);
    setStatus("ready");
  }, []);

  const resetFallback = useCallback(() => {
    setTimezone("UTC");
    setReportingCurrency("USD");
    setLanguage(DEFAULT_LANGUAGE);
    setDateFormat(DEFAULT_DATE_FORMAT);
    setSource("fallback");
    setPreferencesUpdatedAt(null);
  }, []);

  const refreshWorkspaceTime = useCallback(async () => {
    if (!Number.isInteger(workspaceId) || workspaceId < 1) return;
    const requestId = ++requestVersion.current;
    setStatus("loading");
    setError(null);
    try {
      const result = await getWorkspaceTimeContext(workspaceId);
      if (requestId !== requestVersion.current) return;
      if (result.workspace_id !== workspaceId) {
        throw new Error("Workspace presentation context returned a different workspace.");
      }
      applyContext(result);
    } catch (err) {
      if (requestId !== requestVersion.current) return;
      resetFallback();
      setError(err instanceof Error ? err.message : "Workspace presentation preferences could not be loaded.");
      setStatus("error");
    }
  }, [workspaceId, applyContext, resetFallback]);

  useEffect(() => {
    const requestId = ++requestVersion.current;
    async function load() {
      if (!Number.isInteger(workspaceId) || workspaceId < 1) return;
      setStatus("loading");
      resetFallback();
      setError(null);
      try {
        const result = await getWorkspaceTimeContext(workspaceId);
        if (requestId !== requestVersion.current) return;
        if (result.workspace_id !== workspaceId) {
          throw new Error("Workspace presentation context returned a different workspace.");
        }
        applyContext(result);
      } catch (err) {
        if (requestId !== requestVersion.current) return;
        resetFallback();
        setError(err instanceof Error ? err.message : "Workspace presentation preferences could not be loaded.");
        setStatus("error");
      }
    }
    void load();
    return () => {
      if (requestVersion.current === requestId) requestVersion.current += 1;
    };
  }, [workspaceId, applyContext, resetFallback]);

  const setWorkspaceTimezone = useCallback((nextTimezone: string, updatedAt?: string | null) => {
    requestVersion.current += 1;
    setTimezone(nextTimezone || "UTC");
    setSource("workspace_preferences");
    setPreferencesUpdatedAt(updatedAt ?? null);
    setStatus("ready");
    setError(null);
  }, []);

  const setWorkspaceRegionalPreferences = useCallback((preferences: {
    timezone: string;
    currency?: string;
    language: string;
    dateFormat: string;
    updatedAt?: string | null;
  }) => {
    requestVersion.current += 1;
    setTimezone(preferences.timezone || "UTC");
    if (preferences.currency !== undefined) setReportingCurrency(preferences.currency || "USD");
    setLanguage(preferences.language || DEFAULT_LANGUAGE);
    setDateFormat(preferences.dateFormat || DEFAULT_DATE_FORMAT);
    setSource("workspace_preferences");
    setPreferencesUpdatedAt(preferences.updatedAt ?? null);
    setStatus("ready");
    setError(null);
  }, []);

  const value = useMemo<WorkspaceTimeValue>(() => ({
    workspaceId,
    timezone,
    reportingCurrency,
    language,
    locale,
    dateFormat,
    source,
    preferencesUpdatedAt,
    status,
    error,
    setWorkspaceTimezone,
    setWorkspaceRegionalPreferences,
    refreshWorkspaceTime,
  }), [workspaceId, timezone, reportingCurrency, language, locale, dateFormat, source, preferencesUpdatedAt, status, error, setWorkspaceTimezone, setWorkspaceRegionalPreferences, refreshWorkspaceTime]);

  return <WorkspaceTimeContext.Provider value={value}>{children}</WorkspaceTimeContext.Provider>;
}

export function useOptionalWorkspaceTime(): WorkspaceTimeValue | null {
  return useContext(WorkspaceTimeContext);
}

export function useWorkspaceTime(): WorkspaceTimeValue {
  const value = useOptionalWorkspaceTime();
  if (!value) {
    throw new Error("useWorkspaceTime must be used within WorkspaceTimeProvider.");
  }
  return value;
}
