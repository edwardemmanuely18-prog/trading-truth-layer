import { formatWorkspaceDateTimeWithPreferences, type WorkspaceDatePreferences } from "@/lib/workspace-time";
import type { TIRecord } from "./types";

export function isRecord(value: unknown): value is TIRecord {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function record(value: unknown): TIRecord {
  return isRecord(value) ? value : {};
}

export function arrayOfRecords(value: unknown): TIRecord[] {
  if (!Array.isArray(value)) return [];
  return value.filter(isRecord);
}

export function pick(value: unknown, ...keys: string[]): unknown {
  if (!isRecord(value)) return undefined;
  for (const key of keys) {
    if (value[key] !== undefined && value[key] !== null && value[key] !== "") {
      return value[key];
    }
  }
  return undefined;
}

export function stringValue(value: unknown, fallback = "Not established"): string {
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}

export function numberValue(value: unknown, fallback = "Not established"): string {
  return typeof value === "number" && Number.isFinite(value)
    ? value.toLocaleString("en-US")
    : stringValue(value, fallback);
}

export function formatTimestamp(value: unknown, preferences?: WorkspaceDatePreferences): string {
  if (!value) return "Not supplied";
  if (!preferences) return typeof value === "string" ? value : String(value);
  const parsed = value instanceof Date ? value : new Date(String(value));
  if (Number.isNaN(parsed.getTime())) return String(value);
  return formatWorkspaceDateTimeWithPreferences(parsed, preferences, { dateStyle: "medium", timeStyle: "short" });
}

export function recordsFrom(value: unknown, ...keys: string[]): TIRecord[] {
  const candidate = pick(value, ...keys);
  return arrayOfRecords(candidate);
}

export function stringList(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((item) => {
    if (typeof item === "string" || typeof item === "number" || typeof item === "boolean") {
      return [String(item)];
    }
    if (isRecord(item)) {
      const candidate = pick(item, "label", "name", "title", "state", "value", "description");
      return candidate === undefined ? [] : [stringValue(candidate)];
    }
    return [];
  });
}

export function tone(value: unknown): "positive" | "caution" | "negative" | "neutral" {
  const normalized = stringValue(value, "NOT_ESTABLISHED").trim().toUpperCase();
  if (["ESTABLISHED", "READY", "STABLE", "AVAILABLE", "CURRENT", "COMPLETE", "SUPPORTED"].includes(normalized)) {
    return "positive";
  }
  if (["LIMITED", "CONDITIONAL", "PARTIAL", "WATCH", "REVALIDATION_REQUIRED", "STALE", "DEVELOPING"].includes(normalized)) {
    return "caution";
  }
  if (["BLOCKED", "INSUFFICIENT", "UNAVAILABLE", "UNKNOWN", "FAILED", "CONFLICTED"].includes(normalized)) {
    return "negative";
  }
  return "neutral";
}

export function firstAvailableRecord(value: unknown, ...keys: string[]): TIRecord {
  for (const key of keys) {
    const candidate = pick(value, key);
    if (isRecord(candidate)) return candidate;
  }
  return {};
}
