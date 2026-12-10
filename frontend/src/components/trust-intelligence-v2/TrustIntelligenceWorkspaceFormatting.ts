"use client";

import { useCallback, useMemo } from "react";
import { useWorkspaceTime } from "@/components/WorkspaceTimeProvider";
import {
  formatWorkspaceDateOnly,
  formatWorkspaceDateTimeWithPreferences,
  type WorkspaceDatePreferences,
  type WorkspaceDateTimeOptions,
} from "@/lib/workspace-time";

export type TIWorkspaceDatePreferences = WorkspaceDatePreferences;

function normalizeExplicitTimezoneSuffix(value: string): string {
  return value.trim()
    .replace(/\s+EAT(?:\s*\(UTC\+03:00\))?$/i, "+03:00")
    .replace(/\s+GMT([+-])(\d{1,2})(?::?(\d{2}))?(?:\s*\(UTC\))?$/i, (_match, sign: string, hours: string, minutes?: string) => `${sign}${hours.padStart(2, "0")}:${(minutes ?? "00").padStart(2, "0")}`)
    .replace(/\s+UTC$/i, "Z");
}

function hasExplicitTimezone(value: string): boolean {
  return /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value.trim());
}

function normalizeDateInput(value: unknown): string | Date | null {
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value;
  if (typeof value === "number" && Number.isFinite(value)) {
    const milliseconds = value < 10_000_000_000 ? value * 1000 : value;
    const parsed = new Date(milliseconds);
    return Number.isNaN(parsed.getTime()) ? null : parsed;
  }
  if (typeof value === "string" && value.trim()) {
    const trimmed = value.trim();
    if (/^-?\d{9,13}(?:\.\d+)?$/.test(trimmed)) {
      const numeric = Number(trimmed);
      const milliseconds = Math.abs(numeric) < 10_000_000_000 ? numeric * 1000 : numeric;
      const parsed = new Date(milliseconds);
      return Number.isNaN(parsed.getTime()) ? null : parsed;
    }
    return trimmed;
  }
  return null;
}

/**
 * Provides the current workspace's regional display preferences to Trust
 * Intelligence V2 presentation surfaces. This helper formats display values
 * only; it never changes source timestamps, analytical time axes or snapshots.
 */
export function useTIWorkspacePresentation() {
  const { timezone, locale, dateFormat } = useWorkspaceTime();
  const preferences = useMemo<TIWorkspaceDatePreferences>(() => ({
    timezone: timezone || "UTC",
    locale: locale || "en-US",
    dateFormat: dateFormat || "YYYY-MM-DD",
  }), [timezone, locale, dateFormat]);

  const formatDateTime = useCallback((
    value: unknown,
    options: WorkspaceDateTimeOptions = { dateStyle: "medium", timeStyle: "short" },
    fallback = "Timestamp not supplied",
  ): string => {
    if (typeof value === "string") {
      const trimmed = value.trim();
      if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) {
        return formatWorkspaceDateOnly(trimmed, preferences.timezone, preferences.locale, preferences.dateFormat);
      }
      const normalizedText = normalizeExplicitTimezoneSuffix(trimmed);
      const isIsoDateTime = /^\d{4}-\d{2}-\d{2}[T\s]/.test(trimmed);
      // An unqualified ISO wall-clock value has no trustworthy offset. Keep its
      // source text rather than silently assigning the browser or workspace zone.
      if (isIsoDateTime && !hasExplicitTimezone(normalizedText)) return trimmed;
      value = normalizedText;
    }
    const normalized = normalizeDateInput(value);
    if (normalized === null) return fallback;
    const formatted = formatWorkspaceDateTimeWithPreferences(normalized, preferences, options);
    return formatted === "Not recorded" ? fallback : formatted;
  }, [preferences]);

  const formatTimestamp = useCallback((value: unknown, fallback = "Not established"): string =>
    formatDateTime(value, {
      day: "2-digit",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      timeZoneName: "short",
    }, fallback), [formatDateTime]);

  const formatDate = useCallback((value: unknown, fallback = "Not established"): string => {
    if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value.trim())) {
      return formatWorkspaceDateOnly(value.trim(), preferences.timezone, preferences.locale, preferences.dateFormat);
    }
    return formatDateTime(value, { day: "2-digit", month: "short", year: "numeric" }, fallback);
  }, [formatDateTime, preferences]);

  const formatTime = useCallback((value: unknown, fallback = "Time not supplied"): string =>
    formatDateTime(value, { hour: "2-digit", minute: "2-digit", timeZoneName: "short" }, fallback), [formatDateTime]);

  /** Compact chart ticks use the workspace timezone and locale, while retaining
   * their chart-specific granularity instead of forcing the full date format. */
  const formatAxisDate = useCallback((
    value: unknown,
    options: WorkspaceDateTimeOptions = { day: "2-digit", month: "short", year: "numeric" },
    fallback = "Date unavailable",
  ): string => {
    if (typeof value === "string") {
      const trimmed = value.trim();
      if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) {
        return formatWorkspaceDateOnly(trimmed, preferences.timezone, preferences.locale, preferences.dateFormat);
      }
      const normalizedText = normalizeExplicitTimezoneSuffix(trimmed);
      const isIsoDateTime = /^\d{4}-\d{2}-\d{2}[T\s]/.test(trimmed);
      // Match timestamp-detail handling: never infer a timezone for naive source values.
      if (isIsoDateTime && !hasExplicitTimezone(normalizedText)) return trimmed;
      value = normalizedText;
    }
    const normalized = normalizeDateInput(value);
    if (normalized === null) return fallback;
    const parsed = normalized instanceof Date ? normalized : new Date(normalized);
    if (Number.isNaN(parsed.getTime())) return typeof value === "string" ? value : fallback;
    try {
      return new Intl.DateTimeFormat(preferences.locale, {
        calendar: "gregory",
        ...options,
        timeZone: preferences.timezone,
      }).format(parsed);
    } catch {
      return parsed.toISOString();
    }
  }, [preferences]);

  const formatNumber = useCallback((value: number, options?: Intl.NumberFormatOptions): string =>
    value.toLocaleString(preferences.locale, options), [preferences]);

  return useMemo(() => ({
    timezone: preferences.timezone,
    locale: preferences.locale,
    dateFormat: preferences.dateFormat,
    preferences,
    formatDateTime,
    formatTimestamp,
    formatDate,
    formatTime,
    formatAxisDate,
    formatNumber,
  }), [preferences, formatDateTime, formatTimestamp, formatDate, formatTime, formatAxisDate, formatNumber]);
}
