"use client";

import { Fragment, useMemo, useState, type ReactNode } from "react";

export type IISRegisterColumn<T extends Record<string, unknown>> = {
  key: string;
  label: string;
  render?: (row: T, index: number) => ReactNode;
  className?: string;
  align?: "left" | "center" | "right";
  expandedContent?: (row: T, index: number) => ReactNode;
};

type Props<T extends Record<string, unknown>> = {
  rows: T[];
  columns: IISRegisterColumn<T>[];
  rowKey: (row: T, index: number) => string;
  emptyText?: string;
  loadedScopeNote?: string;
  maxHeightClass?: string;
  minWidthClass?: string;
  caption?: string;
  density?: "compact" | "comfortable";
  pageSize?: number;
};

const PAGE_SIZE = 50;

export default function IISRegisterTable<T extends Record<string, unknown>>({
  rows,
  columns,
  rowKey,
  emptyText = "No records are available in this result.",
  loadedScopeNote,
  maxHeightClass = "max-h-[34rem]",
  minWidthClass = "min-w-[1050px]",
  caption,
  density = "compact",
  pageSize = PAGE_SIZE,
}: Props<T>) {
  const comfortable = density === "comfortable";
  const effectivePageSize = Number.isFinite(pageSize) ? Math.max(1, Math.min(100, Math.floor(pageSize))) : PAGE_SIZE;
  const [page, setPage] = useState(0);
  const [expandedRowKey, setExpandedRowKey] = useState<string | null>(null);
  const totalPages = Math.max(1, Math.ceil(rows.length / effectivePageSize));
  const safePage = Math.min(page, totalPages - 1);
  const pageRows = useMemo(
    () => rows.slice(safePage * effectivePageSize, safePage * effectivePageSize + effectivePageSize),
    [rows, safePage, effectivePageSize],
  );
  const expandedColumn = columns.find((column) => Boolean(column.expandedContent));

  const start = rows.length ? safePage * effectivePageSize + 1 : 0;
  const end = Math.min(rows.length, (safePage + 1) * effectivePageSize);

  if (rows.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50/70 px-5 py-10 text-center">
        <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-400">—</div>
        <p className="mt-3 text-sm font-semibold text-slate-800">No records in this result</p>
        <p className="mt-1 text-xs text-slate-500">{emptyText}</p>
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      {caption ? (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/80 px-4 py-2.5">
          <span className={comfortable ? "text-xs font-bold uppercase tracking-[0.12em] text-slate-600" : "text-[10px] font-bold uppercase tracking-[0.14em] text-slate-500"}>{caption}</span>
          <span className={comfortable ? "text-xs font-semibold tabular-nums text-slate-600" : "text-[10px] font-semibold tabular-nums text-slate-500"}>{rows.length.toLocaleString()} returned</span>
        </div>
      ) : null}
      <div className={`overflow-auto ${maxHeightClass}`}>
        <table className={`w-full border-separate border-spacing-0 text-left ${minWidthClass}`}>
          <thead className="sticky top-0 z-20">
            <tr>
              {columns.map((column) => (
                <th
                  key={column.key}
                  scope="col"
                  className={`sticky top-0 border-b border-slate-200 bg-slate-100/95 font-bold uppercase text-slate-600 backdrop-blur ${comfortable ? "px-4 py-3.5 text-xs tracking-[0.1em]" : "px-3.5 py-3 text-[9px] tracking-[0.13em] text-slate-500"} ${column.align === "right" ? "text-right" : column.align === "center" ? "text-center" : "text-left"} ${column.className || ""}`}
                >
                  {column.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pageRows.map((row, index) => {
              const absoluteIndex = safePage * effectivePageSize + index;
              const key = rowKey(row, absoluteIndex);
              const expanded = expandedRowKey === key;
              const detailId = `iis-record-detail-${safePage}-${index}`;
              return (
                <Fragment key={key}>
                  <tr className={`group transition-colors ${expanded ? "bg-sky-50/70" : index % 2 === 0 ? "bg-white hover:bg-slate-50/80" : "bg-slate-50/35 hover:bg-slate-50"}`}>
                    {columns.map((column) => (
                      <td
                        key={column.key}
                        className={`border-b border-slate-200/90 align-top ${comfortable ? "px-4 py-4 text-sm leading-6 text-slate-800" : "px-3.5 py-3 text-xs text-slate-700"} ${column.align === "right" ? "text-right" : column.align === "center" ? "text-center" : "text-left"} ${column.className || ""}`}
                      >
                        {column.expandedContent ? (
                          <button
                            type="button"
                            aria-expanded={expanded}
                            aria-controls={detailId}
                            onClick={() => setExpandedRowKey((current) => current === key ? null : key)}
                            className={`inline-flex min-h-9 items-center justify-center gap-2 rounded-lg border px-3 py-2 font-semibold transition focus:outline-none focus:ring-2 focus:ring-sky-500 focus:ring-offset-1 ${comfortable ? "text-xs" : "text-[10px]"} ${expanded ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300 bg-white text-slate-700 hover:border-slate-500 hover:bg-slate-50"}`}
                          >
                            <span aria-hidden="true">{expanded ? "−" : "+"}</span>
                            {expanded ? "Hide details" : "View details"}
                          </button>
                        ) : column.render ? column.render(row, absoluteIndex) : String(row[column.key] ?? "—")}
                      </td>
                    ))}
                  </tr>
                  {expanded && expandedColumn?.expandedContent ? (
                    <tr className="border-b-2 border-slate-300 bg-sky-50/40">
                      <td colSpan={columns.length} className={comfortable ? "border-b border-slate-200 px-4 pb-5 pt-3" : "border-b border-slate-200 px-3.5 pb-4 pt-2.5"}>
                        <section id={detailId} aria-label="Expanded record details" className="w-full rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
                          <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                            <div className="text-xs font-bold uppercase tracking-[0.12em] text-slate-600">Complete record details</div>
                            <div className="text-[10px] text-slate-400">{absoluteIndex + 1} of {rows.length}</div>
                          </div>
                          {expandedColumn.expandedContent(row, absoluteIndex)}
                        </section>
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="flex flex-col gap-2 border-t border-slate-200 bg-slate-50/80 px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <div className={comfortable ? "text-xs leading-5 text-slate-600" : "text-[10px] text-slate-500"}>
          <span className={comfortable ? "font-semibold tabular-nums text-slate-800" : "font-semibold tabular-nums text-slate-700"}>{start.toLocaleString()}–{end.toLocaleString()}</span>
          <span> of </span>
          <span className={comfortable ? "font-semibold tabular-nums text-slate-800" : "font-semibold tabular-nums text-slate-700"}>{rows.length.toLocaleString()}</span>
          <span> returned records · {effectivePageSize} per page</span>
          {loadedScopeNote ? <span className={comfortable ? "ml-2 text-slate-500" : "ml-2 text-slate-400"}>{loadedScopeNote}</span> : null}
        </div>
        <div className="flex items-center gap-2">
          <span className={comfortable ? "mr-1 text-xs font-semibold tabular-nums text-slate-600" : "mr-1 text-[10px] font-semibold tabular-nums text-slate-500"}>Page {safePage + 1} of {totalPages}</span>
          <button
            type="button"
            onClick={() => { setExpandedRowKey(null); setPage((current) => Math.max(0, current - 1)); }}
            disabled={safePage === 0}
            className={`inline-flex min-h-9 items-center justify-center rounded-lg border border-slate-300 bg-white px-3 font-semibold text-slate-700 transition hover:border-slate-400 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-40 ${comfortable ? "text-xs" : "text-[10px]"}`}
          >
            Previous
          </button>
          <button
            type="button"
            onClick={() => { setExpandedRowKey(null); setPage((current) => Math.min(totalPages - 1, current + 1)); }}
            disabled={safePage >= totalPages - 1}
            className={`inline-flex min-h-9 items-center justify-center rounded-lg border border-slate-300 bg-white px-3 font-semibold text-slate-700 transition hover:border-slate-400 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-40 ${comfortable ? "text-xs" : "text-[10px]"}`}
          >
            Next
          </button>
        </div>
      </div>
    </div>
  );
}
