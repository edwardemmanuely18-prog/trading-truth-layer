"use client";

import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";
import type { ReactNode } from "react";
import { humanizeKey, isRecord, arrayStrings, statusClass, stringValue, titleCase } from "./TrustIntelligenceUtils";

export function StateBadge({ value }: { value: unknown }) {
  return <span className={`inline-flex max-w-full items-center rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.08em] ${statusClass(value)}`}>{titleCase(value)}</span>;
}

function displayMetricValue(value: unknown): string {
  if (typeof value === "string") return titleCase(value, value);
  return stringValue(value);
}

export function MetricCard({ label, value, detail, accent = "blue", valueClassName = "" }: { label: string; value: unknown; detail?: ReactNode; accent?: "blue" | "teal" | "amber" | "slate" | "cyan"; valueClassName?: string }) {
  const accents = {
    blue: "border-slate-300 border-l-4 border-l-blue-700 bg-white",
    teal: "border-slate-300 border-l-4 border-l-teal-600 bg-white",
    cyan: "border-slate-300 border-l-4 border-l-cyan-600 bg-white",
    amber: "border-slate-300 border-l-4 border-l-amber-500 bg-white",
    slate: "border-slate-300 border-l-4 border-l-slate-600 bg-white",
  };
  return <article className={`min-w-0 rounded-xl border p-4 shadow-[0_8px_24px_-20px_rgba(15,23,42,0.55)] ${accents[accent]}`}>
    <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">{label}</div>
    <div className={`mt-2 break-words text-[18px] font-semibold leading-6 tracking-[-0.02em] text-slate-950 ${valueClassName}`}>{displayMetricValue(value)}</div>
    {detail ? <div className="mt-1.5 text-xs leading-5 text-slate-500">{detail}</div> : null}
  </article>;
}

export function SectionCard({ title, description, children, className = "" }: { title: string; description?: string; children: ReactNode; className?: string }) {
  return <section className={`rounded-xl border border-slate-300 bg-white shadow-[0_10px_28px_-24px_rgba(15,23,42,0.55)] ${className}`}>
    <div className="border-b border-slate-200 bg-slate-50/60 px-5 py-4 sm:px-6">
      <div className="flex items-start gap-3">
        <div className="mt-1 h-6 w-1 shrink-0 rounded-full bg-cyan-600" />
        <div className="min-w-0">
          <h2 className="text-sm font-semibold tracking-[-0.01em] text-slate-950">{title}</h2>
          {description ? <p className="mt-1 text-xs leading-5 text-slate-500">{description}</p> : null}
        </div>
      </div>
    </div>
    <div className="p-5 sm:p-6">{children}</div>
  </section>;
}

export function Field({ label, value, emphasize = false, detail }: { label: string; value: unknown; emphasize?: boolean; detail?: ReactNode }) {
  return <div className="min-w-0 rounded-lg border border-slate-300 bg-[#f8fafc] p-3.5">
    <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">{label}</div>
    <div className={`mt-1.5 break-words leading-5 ${emphasize ? "text-sm font-semibold text-slate-950" : "text-sm font-medium text-slate-800"}`}><ReadableValue value={value} /></div>
    {detail ? <div className="mt-2 break-words text-xs leading-5 text-slate-500">{detail}</div> : null}
  </div>;
}

export function DefinitionGrid({ entries }: { entries: Array<{ label: string; value: unknown; emphasize?: boolean }> }) {
  const visible = entries.filter((entry) => entry.value !== undefined && entry.value !== null && entry.value !== "");
  return <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">{visible.map((entry) => <Field key={entry.label} {...entry} />)}</div>;
}

export function TagList({ title, items }: { title: string; items: unknown }) {
  const values = arrayStrings(items);
  return <div className="rounded-lg border border-slate-300 bg-[#f8fafc] p-4">
    <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">{title}</div>
    {values.length ? <div className="mt-3 flex flex-wrap gap-2">{values.map((value, index) => <span key={`${value}-${index}`} className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700">{titleCase(value)}</span>)}</div> : <div className="mt-3 text-sm text-slate-500">None currently established.</div>}
  </div>;
}

export function Limitations({ items }: { items: unknown }) {
  const values = arrayStrings(items);
  return <div className="rounded-2xl border border-amber-200 bg-amber-50/70 p-4">
    <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-amber-800">Reliance limitations</div>
    {values.length ? <ul className="mt-3 space-y-2 text-sm leading-6 text-amber-950">{values.map((value, index) => <li key={`${value}-${index}`}>• {titleCase(value)}</li>)}</ul> : <div className="mt-3 text-sm text-amber-950">No additional limitations were supplied by the governed read model.</div>}
  </div>;
}

function isDateLike(value: unknown): boolean {
  return typeof value === "string" && /(?:^\d{4}-\d{2}-\d{2}|T\d{2}:\d{2}|_at$|_on$)/i.test(value);
}

export function ReadableValue({ value, depth = 0 }: { value: unknown; depth?: number }) {
  const presentation = useTIWorkspacePresentation();
  if (value === null || value === undefined || value === "") return <span className="text-slate-400">Not established</span>;
  if (typeof value === "boolean") return <StateBadge value={value ? "SUPPORTED" : "NOT_ESTABLISHED"} />;
  if (typeof value === "number") return <span className="tabular-nums">{value.toLocaleString("en-US")}</span>;
  if (typeof value === "string") return <span className="break-words">{isDateLike(value) ? presentation.formatTimestamp(value, value) : titleCase(value, value)}</span>;
  if (Array.isArray(value)) {
    if (!value.length) return <span className="text-slate-400">None</span>;
    const primitive = value.every((item) => !isRecord(item) && !Array.isArray(item));
    if (primitive) return <div className="flex flex-wrap gap-1.5">{value.slice(0, 12).map((item, index) => <span key={index} className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700">{titleCase(item, String(item))}</span>)}</div>;
    return <div className="space-y-2">{value.slice(0, 10).map((item, index) => <div key={index} className="rounded-lg border border-slate-200 bg-white p-2.5"><ReadableValue value={item} depth={depth + 1} /></div>)}</div>;
  }
  if (isRecord(value)) {
    if (depth >= 2) return <span>{stringValue(value)}</span>;
    const entries = Object.entries(value).filter(([, item]) => item !== null && item !== undefined && item !== "");
    if (!entries.length) return <span className="text-slate-400">None</span>;
    return <div className="min-w-0 space-y-2">{entries.slice(0, 12).map(([key, item]) => <div key={key} className="min-w-0 rounded-lg border border-slate-200 bg-white p-3">
      <div className="break-words text-[8px] font-semibold uppercase tracking-[0.12em] text-slate-500">{humanizeKey(key)}</div>
      <div className="mt-1 min-w-0 break-words text-xs leading-5 text-slate-800"><ReadableValue value={item} depth={depth + 1} /></div>
    </div>)}</div>;
  }
  return <span>{String(value)}</span>;
}

export function KeyValueTable({ value }: { value: unknown }) {
  const record = isRecord(value) ? value : {};
  const entries = Object.entries(record).filter(([, item]) => item !== null && item !== undefined && item !== "");
  if (!entries.length) return <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 px-4 py-6 text-sm text-slate-500">No additional governed details are available.</div>;
  return <div className="overflow-hidden rounded-lg border border-slate-300">
    <table className="min-w-full text-left text-sm">
      <tbody className="divide-y divide-slate-100">{entries.map(([key, rawValue]) => <tr key={key} className="align-top">
        <th className="w-[30%] bg-slate-100 px-4 py-3 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">{humanizeKey(key)}</th>
        <td className="px-4 py-3 text-slate-800"><ReadableValue value={rawValue} /></td>
      </tr>)}</tbody>
    </table>
  </div>;
}

export function EmptyState({ title, description }: { title: string; description: string }) {
  return <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50 px-6 py-11 text-center"><div className="text-sm font-semibold text-slate-900">{title}</div><p className="mx-auto mt-2 max-w-2xl text-sm leading-6 text-slate-500">{description}</p></div>;
}

export function SurfaceIntro({ eyebrow, title, description, availability }: { eyebrow: string; title: string; description: string; availability?: unknown }) {
  const availabilityRecord = isRecord(availability) ? availability : null;
  return <div className="flex flex-col gap-5 xl:flex-row xl:items-start xl:justify-between"><div className="max-w-5xl"><div className="text-[9px] font-semibold uppercase tracking-[0.2em] text-slate-500">{eyebrow}</div><h1 className="mt-2 text-2xl font-semibold tracking-[-0.03em] text-slate-950 sm:text-3xl">{title}</h1><p className="mt-3 text-sm leading-6 text-slate-600">{description}</p></div>{availabilityRecord ? <StateBadge value={availabilityRecord.status} /> : null}</div>;
}
