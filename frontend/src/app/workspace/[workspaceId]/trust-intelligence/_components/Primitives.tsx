import type { ReactNode } from "react";
import { record, stringValue, tone } from "./data";
import type { TIRecord } from "./types";

export function StateBadge({ value }: { value: unknown }) {
  const palette = tone(value);
  const classes =
    palette === "positive"
      ? "border-emerald-200 bg-emerald-50 text-emerald-800"
      : palette === "caution"
        ? "border-amber-200 bg-amber-50 text-amber-900"
        : palette === "negative"
          ? "border-rose-200 bg-rose-50 text-rose-800"
          : "border-slate-200 bg-slate-50 text-slate-700";

  return (
    <span className={`inline-flex rounded-full border px-2.5 py-1 text-[11px] font-semibold ${classes}`}>
      {stringValue(value)}
    </span>
  );
}

export function MetricCard({
  label,
  value,
  detail,
}: {
  label: string;
  value: unknown;
  detail?: string | null;
}) {
  return (
    <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">{label}</div>
      <div className="mt-2 break-words text-xl font-semibold tracking-tight text-slate-950">{stringValue(value)}</div>
      {detail ? <div className="mt-1 text-xs leading-5 text-slate-500">{detail}</div> : null}
    </article>
  );
}

export function SectionCard({
  title,
  description,
  children,
  className = "",
}: {
  title: string;
  description?: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-2xl border border-slate-200 bg-white shadow-sm ${className}`}>
      <div className="border-b border-slate-200 px-5 py-4">
        <h2 className="text-sm font-semibold text-slate-950">{title}</h2>
        {description ? <p className="mt-1 text-xs leading-5 text-slate-500">{description}</p> : null}
      </div>
      <div className="p-5">{children}</div>
    </section>
  );
}

export function DefinitionGrid({ entries }: { entries: Array<{ label: string; value: unknown }> }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {entries.map((entry) => (
        <div key={entry.label} className="rounded-xl border border-slate-200 bg-slate-50/80 p-3">
          <div className="text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">{entry.label}</div>
          <div className="mt-1 break-words text-sm font-medium text-slate-900">{stringValue(entry.value)}</div>
        </div>
      ))}
    </div>
  );
}

export function BulletList({ items }: { items: unknown[] }) {
  if (!items.length) {
    return <div className="text-sm text-slate-500">No canonical items are currently established.</div>;
  }
  return (
    <ul className="space-y-2">
      {items.map((item, index) => (
        <li key={index} className="flex gap-3 text-sm leading-6 text-slate-700">
          <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-slate-400" />
          <span>{stringValue(item)}</span>
        </li>
      ))}
    </ul>
  );
}

export function KeyValueList({ value }: { value: unknown }) {
  const obj = record(value);
  const entries = Object.entries(obj);
  if (!entries.length) {
    return <div className="text-sm text-slate-500">No additional canonical context is currently available.</div>;
  }
  return (
    <div className="divide-y divide-slate-200 rounded-xl border border-slate-200">
      {entries.map(([key, item]) => (
        <div key={key} className="grid gap-2 px-4 py-3 sm:grid-cols-[220px_1fr]">
          <div className="text-xs font-semibold text-slate-500">{key.replace(/_/g, " ")}</div>
          <div className="break-words text-sm text-slate-800">{renderValue(item)}</div>
        </div>
      ))}
    </div>
  );
}

export function renderValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not established";
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return value.map(renderValue).join(", ");
  if (typeof value === "object") return JSON.stringify(value);
  return "Not established";
}

export function StateTable({
  rows,
  columns,
}: {
  rows: TIRecord[];
  columns: Array<{ key: string; label: string; badge?: boolean }>;
}) {
  if (!rows.length) {
    return (
      <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 px-4 py-6 text-center text-sm text-slate-500">
        No canonical records are currently available for this view.
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200">
      <table className="min-w-[960px] w-full text-left text-sm">
        <thead className="bg-slate-50">
          <tr>
            {columns.map((column) => (
              <th key={column.key} className="px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={`${String(row.id ?? row.pillar ?? row.name ?? index)}`} className="border-t border-slate-200 align-top">
              {columns.map((column) => (
                <td key={column.key} className="px-4 py-3 text-slate-700">
                  {column.badge ? <StateBadge value={row[column.key]} /> : renderValue(row[column.key])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
