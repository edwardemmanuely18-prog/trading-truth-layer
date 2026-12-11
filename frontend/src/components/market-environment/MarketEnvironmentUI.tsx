"use client";

import type { ReactNode } from "react";
import { useCallback, useMemo } from "react";
import { AlertCircle, ArrowUpRight, CheckCircle2, Database, Info, RefreshCw } from "lucide-react";
import Navbar from "../Navbar";
import { useWorkspaceTime } from "../WorkspaceTimeProvider";
import {
  formatWorkspaceDateOnly,
  formatWorkspaceDateTimeWithPreferences,
  type WorkspaceDatePreferences,
} from "../../lib/workspace-time";

export type MarketEnvironmentSection =
  | "overview"
  | "sources"
  | "connectors"
  | "datasets"
  | "series"
  | "observations"
  | "releases"
  | "analytics"
  | "states"
  | "acquisition"
  | "claim-context"
  | "audit";

export const MARKET_ENVIRONMENT_MODULES: Array<{
  key: MarketEnvironmentSection;
  label: string;
  description: string;
}> = [
  { key: "overview", label: "Overview", description: "Domain status" },
  { key: "sources", label: "Sources", description: "Authority registry" },
  { key: "connectors", label: "Connectors", description: "Provider adapters" },
  { key: "datasets", label: "Datasets", description: "Dataset catalog" },
  { key: "series", label: "Series", description: "Indicator catalog" },
  { key: "observations", label: "Observations", description: "Source records" },
  { key: "releases", label: "Releases", description: "Publication history" },
  { key: "analytics", label: "Analytics", description: "Deterministic methods" },
  { key: "states", label: "Dimension states", description: "Coverage snapshots" },
  { key: "acquisition", label: "Acquisition", description: "Ingestion operations" },
  { key: "claim-context", label: "Claim context", description: "Point-in-time snapshots" },
  { key: "audit", label: "Audit events", description: "Change history" },
];

export function MarketEnvironmentFrame({
  workspaceId,
  activeSection,
  children,
}: {
  workspaceId: number;
  activeSection: MarketEnvironmentSection;
  children: ReactNode;
}) {
  const current = useMemo(
    () => MARKET_ENVIRONMENT_MODULES.find((item) => item.key === activeSection),
    [activeSection],
  );

  return (
    <div className="min-h-screen bg-slate-50">
      <Navbar workspaceId={workspaceId} />
      <main className="mx-auto w-full max-w-[1500px] px-4 py-7 sm:px-6 lg:px-8">
        <div className="mb-6 flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 pb-5">
          <div className="max-w-4xl">
            <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.2em] text-slate-500">
              <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-700">
                <Database className="h-3.5 w-3.5" />
              </span>
              TTL · Market Environment
            </div>
            <h1 className="mt-3 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">
              {current?.label ?? "Market Environment"}
            </h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">
              {current?.description ?? "Canonical macroeconomic and market data infrastructure."} · Workspace #{workspaceId}
            </p>
          </div>
          <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">
            <span className="h-2 w-2 rounded-full bg-slate-400" />
            Source-governed data domain
          </div>
        </div>
        {children}
      </main>
    </div>
  );
}

export function PageHeading({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description: string;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="max-w-4xl">
        {eyebrow ? <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-400">{eyebrow}</div> : null}
        <h2 className="mt-1 text-xl font-semibold tracking-tight text-slate-950">{title}</h2>
        <p className="mt-1.5 text-sm leading-6 text-slate-600">{description}</p>
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

export type MetricCardTone = "plain" | "blue" | "indigo" | "violet" | "cyan" | "emerald" | "amber";

const METRIC_CARD_TONES: Record<MetricCardTone, {
  border: string;
  background: string;
  rail: string;
  label: string;
  value: string;
  note: string;
}> = {
  plain: { border: "border-slate-200", background: "bg-white", rail: "", label: "text-slate-400", value: "text-slate-950", note: "text-slate-500" },
  blue: { border: "border-blue-200", background: "bg-gradient-to-br from-blue-50/90 to-white", rail: "bg-blue-500", label: "text-blue-700", value: "text-blue-950", note: "text-blue-800/75" },
  indigo: { border: "border-indigo-200", background: "bg-gradient-to-br from-indigo-50/90 to-white", rail: "bg-indigo-500", label: "text-indigo-700", value: "text-indigo-950", note: "text-indigo-800/75" },
  violet: { border: "border-violet-200", background: "bg-gradient-to-br from-violet-50/90 to-white", rail: "bg-violet-500", label: "text-violet-700", value: "text-violet-950", note: "text-violet-800/75" },
  cyan: { border: "border-cyan-200", background: "bg-gradient-to-br from-cyan-50/90 to-white", rail: "bg-cyan-500", label: "text-cyan-800", value: "text-cyan-950", note: "text-cyan-900/75" },
  emerald: { border: "border-emerald-200", background: "bg-gradient-to-br from-emerald-50/90 to-white", rail: "bg-emerald-500", label: "text-emerald-700", value: "text-emerald-950", note: "text-emerald-800/75" },
  amber: { border: "border-amber-200", background: "bg-gradient-to-br from-amber-50/90 to-white", rail: "bg-amber-500", label: "text-amber-800", value: "text-amber-950", note: "text-amber-900/75" },
};

export function MetricCard({
  label,
  value,
  note,
  tone = "plain",
}: {
  label: string;
  value: ReactNode;
  note?: string;
  tone?: MetricCardTone;
}) {
  const palette = METRIC_CARD_TONES[tone];
  return (
    <div className={`relative overflow-hidden rounded-2xl border ${palette.border} ${palette.background} p-4 ${tone === "plain" ? "shadow-sm shadow-slate-900/[0.02]" : "pl-5 shadow-sm shadow-slate-900/[0.025]"}`}>
      {tone !== "plain" ? <span aria-hidden="true" className={`absolute inset-y-0 left-0 w-1 ${palette.rail}`} /> : null}
      <div className={`text-[10px] font-bold uppercase tracking-[0.14em] ${palette.label}`}>{label}</div>
      <div className={`mt-2 text-2xl font-semibold tabular-nums tracking-tight ${palette.value}`}>{value}</div>
      {note ? <div className={`mt-1.5 text-xs leading-5 ${palette.note}`}>{note}</div> : null}
    </div>
  );
}

export function Panel({ title, description, action, children, className = "" }: {
  title: string;
  description?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-2xl border border-slate-200 bg-white shadow-sm shadow-slate-900/[0.02] ${className}`}>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
          {description ? <p className="mt-1 text-xs leading-5 text-slate-500">{description}</p> : null}
        </div>
        {action}
      </div>
      <div className="p-5">{children}</div>
    </section>
  );
}

const ACRONYMS = new Set([
  "FRED", "BLS", "BEA", "EIA", "OFR", "ECB", "BIS", "CBOE", "NYFED",
  "API", "VIX", "GDP", "FX", "USD", "EUR", "CPI", "PCE", "SOFR", "EFFR", "TGCR", "BGCR",
]);

/** Convert backend enum / machine tokens into human-readable interface labels. */
export function formatUiLabel(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not reported";
  const raw = String(value).trim();
  if (!raw) return "Not reported";
  const normalized = raw.replace(/[_.-]+/g, " ").replace(/\s+/g, " ").trim();
  return normalized.split(" ").map((part) => {
    const upper = part.toUpperCase();
    if (ACRONYMS.has(upper)) return upper;
    if (/^\d+$/.test(part)) return part;
    return part.charAt(0).toUpperCase() + part.slice(1).toLowerCase();
  }).join(" ");
}

export function StatusPill({ value }: { value: unknown }) {
  const raw = String(value ?? "NOT_REPORTED").trim().toUpperCase().replace(/[.\s-]+/g, "_");
  const label = formatUiLabel(value);
  // Exact semantic tokens only. In particular, NOT_ESTABLISHED must never be
  // green merely because it contains the substring ESTABLISHED.
  const good = new Set([
    "ACTIVE", "ENABLED", "PUBLIC", "CURRENT", "COMPLETE", "COMPLETED",
    "SUCCEEDED", "COMPUTED", "ESTABLISHED", "FRESH", "COHERENT",
    "LAST_SUCCESSFUL", "CONFIGURED", "NOT_REQUIRED", "PUBLIC_ACCESS",
  ]);
  const warning = new Set([
    "PENDING", "RUNNING", "REVIEW", "CONDITIONAL", "STALE", "PARTIAL",
    "REQUIRED", "ENTITLEMENT_REQUIRED", "CREDENTIALS_MISSING", "LICENSE_REQUIRED",
    "RECENT_FAILURE",
  ]);
  const bad = new Set([
    "FAILED", "BLOCKED", "ERROR", "DIVERGENT", "NOT_FOUND",
  ]);
  const color = bad.has(raw)
    ? "border-rose-200 bg-rose-50 text-rose-700"
    : good.has(raw)
      ? "border-emerald-200 bg-emerald-50 text-emerald-700"
      : warning.has(raw)
        ? "border-amber-200 bg-amber-50 text-amber-800"
        : "border-slate-200 bg-slate-50 text-slate-600";
  return <span className={`inline-flex whitespace-nowrap rounded-full border px-2.5 py-1 text-[10px] font-semibold tracking-[0.02em] ${color}`}>{label}</span>;
}

export type TableColumn = {
  key: string;
  label: string;
  className?: string;
  render?: (value: unknown, row: Record<string, unknown>) => ReactNode;
};

function displayValue(value: unknown): ReactNode {
  if (value === null || value === undefined || value === "") return <span className="text-slate-300">—</span>;
  if (typeof value === "boolean") return <StatusPill value={value ? "ENABLED" : "DISABLED"} />;
  if (Array.isArray(value)) return value.length ? value.map((item) => formatUiLabel(item)).join(", ") : "—";
  if (typeof value === "object") {
    const encoded = JSON.stringify(value, null, 2);
    return (
      <details className="max-w-[280px]">
        <summary className="cursor-pointer text-xs font-semibold text-blue-700">View details</summary>
        <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-slate-950 p-3 text-[10px] leading-4 text-slate-100">{encoded}</pre>
      </details>
    );
  }
  const text = String(value);
  const humanized = /[_]/.test(text) ? formatUiLabel(text) : text;
  return humanized.length > 110 ? `${humanized.slice(0, 107)}…` : humanized;
}

export function DataTable({
  columns,
  rows,
  emptyTitle = "No records available",
  emptyDescription = "The API returned no records for this view. No sample data is being substituted.",
  rowKey,
}: {
  columns: TableColumn[];
  rows: unknown[];
  emptyTitle?: string;
  emptyDescription?: string;
  rowKey?: (row: Record<string, unknown>, index: number) => string;
}) {
  if (!rows.length) {
    return <EmptyState title={emptyTitle} description={emptyDescription} />;
  }
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full border-separate border-spacing-0 text-left">
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.key} className={`border-b border-slate-200 px-3 py-3 text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400 ${column.className ?? ""}`}>
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((value, index) => {
            const row = value as Record<string, unknown>;
            return (
              <tr key={rowKey?.(row, index) ?? String(row.id ?? row.source_code ?? row.series_code ?? index)} className="group hover:bg-slate-50/80">
                {columns.map((column) => (
                  <td key={column.key} className={`max-w-[360px] border-b border-slate-100 px-3 py-3 align-top text-xs leading-5 text-slate-700 ${column.className ?? ""}`}>
                    {column.render ? column.render(row[column.key], row) : displayValue(row[column.key])}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function EmptyState({ title, description, action }: { title: string; description: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-slate-50/70 px-6 py-12 text-center">
      <div className="grid h-10 w-10 place-items-center rounded-full border border-slate-200 bg-white text-slate-400"><Database className="h-4 w-4" /></div>
      <h4 className="mt-3 text-sm font-semibold text-slate-800">{title}</h4>
      <p className="mt-1 max-w-xl text-xs leading-5 text-slate-500">{description}</p>
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

export function ErrorNotice({ message, onDismiss }: { message: string; onDismiss?: () => void }) {
  return (
    <div role="alert" className="mb-5 flex items-start gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
      <div className="min-w-0 flex-1">{message}</div>
      {onDismiss ? <button type="button" onClick={onDismiss} className="text-xs font-semibold underline">Dismiss</button> : null}
    </div>
  );
}

export function InfoNotice({ children }: { children: ReactNode }) {
  return <div className="flex items-start gap-2 rounded-xl border border-blue-100 bg-blue-50/70 px-4 py-3 text-xs leading-5 text-blue-900"><Info className="mt-0.5 h-4 w-4 shrink-0" /><div>{children}</div></div>;
}

export function LoadingState({ label = "Loading Market Environment data…" }: { label?: string }) {
  return <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-8 text-sm text-slate-500"><RefreshCw className="h-4 w-4 animate-spin" />{label}</div>;
}

export function ActionButton({ children, onClick, disabled, variant = "dark", type = "button" }: {
  children: ReactNode;
  onClick?: () => void;
  disabled?: boolean;
  variant?: "dark" | "light" | "danger";
  type?: "button" | "submit";
}) {
  const styles = variant === "danger"
    ? "border-rose-200 bg-white text-rose-700 hover:bg-rose-50"
    : variant === "light"
      ? "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
      : "border-slate-950 bg-slate-950 text-white hover:bg-slate-800";
  return <button type={type} onClick={onClick} disabled={disabled} className={`inline-flex min-h-9 items-center justify-center gap-2 rounded-lg border px-3.5 py-2 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-50 ${styles}`}>{children}</button>;
}

export function ExternalLink({ href, children }: { href: string; children: ReactNode }) {
  return <a href={href} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs font-semibold text-blue-700 hover:text-blue-900">{children}<ArrowUpRight className="h-3 w-3" /></a>;
}

export function SuccessMessage({ children }: { children: ReactNode }) {
  return <div className="mb-4 flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs leading-5 text-emerald-800"><CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />{children}</div>;
}

export function useMarketEnvironmentRegionalTime() {
  const { timezone, locale, dateFormat } = useWorkspaceTime();
  const preferences = useMemo<WorkspaceDatePreferences>(() => ({
    timezone: timezone || "UTC",
    locale: locale || "en-US",
    dateFormat,
  }), [timezone, locale, dateFormat]);

  const formatTimestamp = useCallback((value?: string | Date | null) => {
    if (value == null || value === "") return "—";
    let presentationValue: string | Date = value;
    if (typeof value === "string") {
      const raw = value.trim();
      if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) {
        return formatWorkspaceDateOnly(raw, preferences.timezone, preferences.locale, preferences.dateFormat);
      }
      const timestampShape = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(raw);
      let normalized = raw
        .replace(/\s+EAT(?:\s*\(UTC\+03:00\))?$/i, "+03:00")
        .replace(/\s+UTC$/i, "+00:00")
        .replace(/\s+GMT([+-])(\d{1,2})(?::?(\d{2}))?$/i, (_match, sign: string, hours: string, minutes?: string) => `${sign}${hours.padStart(2, "0")}:${(minutes ?? "00").padStart(2, "0")}`);
      const hasExplicitZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized);
      if (timestampShape && !hasExplicitZone) {
        return `${raw} · Source timezone not supplied`;
      }
      presentationValue = normalized;
    }
    return formatWorkspaceDateTimeWithPreferences(presentationValue, preferences, {
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      timeZoneName: "short",
    });
  }, [preferences]);

  const formatDateOnly = useCallback((value?: string | null, fallback = "Not recorded") => {
    if (!value) return fallback;
    const calendarDate = String(value).slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(calendarDate)) return calendarDate;
    return formatWorkspaceDateOnly(calendarDate, preferences.timezone, preferences.locale, preferences.dateFormat);
  }, [preferences]);

  return useMemo(() => ({
    preferences,
    formatTimestamp,
    formatDateOnly,
  }), [preferences, formatTimestamp, formatDateOnly]);
}
