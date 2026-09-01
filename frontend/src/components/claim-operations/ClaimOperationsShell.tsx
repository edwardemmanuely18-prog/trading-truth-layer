"use client";

import type { ReactNode } from "react";
import Navbar from "@/components/Navbar";
import { UCS_CHAPTERS } from "./ucsV2Model";

type Subdomain =
  | "overview"
  | "builder"
  | "library"
  | "evidence-review"
  | "schema-registry"
  | "templates";

export default function ClaimOperationsPageShell({ workspaceId, current, eyebrow, title, description, children }: { workspaceId: number; current: Subdomain; eyebrow: string; title: string; description: string; children: ReactNode; }) {
  void current;
  return (
    <div className="min-h-screen bg-slate-50 text-slate-950">
      <Navbar workspaceId={workspaceId} />
      <main className="mx-auto w-full max-w-[1440px] px-4 pb-16 sm:px-6 lg:px-8">
        <header className="border-b border-slate-200 py-7 sm:py-8">
          <div className="max-w-6xl">
            <div className="text-[11px] font-semibold uppercase tracking-[0.22em] text-slate-400">{eyebrow}</div>
            <h1 className="mt-3 text-3xl font-semibold tracking-tight text-slate-950 sm:text-4xl">{title}</h1>
            <p className="mt-3 max-w-5xl text-sm leading-7 text-slate-600 sm:text-base">{description}</p>
          </div>
        </header>
        <div className="pt-6">{children}</div>
      </main>
    </div>
  );
}

export function Panel({ title, description, children, className = "" }: { title: string; description?: string; children: ReactNode; className?: string; }) {
  return (
    <section className={`min-w-0 overflow-hidden rounded-3xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6 ${className}`}>
      <div className="min-w-0">
        <h2 className="text-lg font-semibold tracking-tight text-slate-950 sm:text-xl">{title}</h2>
        {description ? <p className="mt-2 max-w-5xl text-sm leading-6 text-slate-500">{description}</p> : null}
      </div>
      <div className="mt-5 min-w-0">{children}</div>
    </section>
  );
}

export function Metric({ label, value, detail }: { label: string; value: string; detail?: string; }) {
  return (
    <div className="min-w-0 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="truncate text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-400">{label}</div>
      <div className="mt-2 break-words text-xl font-semibold leading-7 text-slate-950 sm:text-2xl">{value}</div>
      {detail ? <div className="mt-1 break-words text-xs leading-5 text-slate-500">{detail}</div> : null}
    </div>
  );
}

export function Badge({ value, tone = "neutral" }: { value: string; tone?: "neutral" | "success" | "warning" | "danger" | "info"; }) {
  const classes = { neutral: "border-slate-200 bg-slate-50 text-slate-700", success: "border-emerald-200 bg-emerald-50 text-emerald-700", warning: "border-amber-200 bg-amber-50 text-amber-700", danger: "border-rose-200 bg-rose-50 text-rose-700", info: "border-blue-200 bg-blue-50 text-blue-700" } as const;
  return <span className={`inline-flex max-w-full rounded-full border px-2.5 py-1 text-xs font-semibold ${classes[tone]}`}>{value}</span>;
}

export function ChapterAvailability({ chapterNames = [] }: { chapterNames?: string[]; }) {
  const available = new Set(chapterNames.map((name) => name.toLowerCase().trim()));
  return (
    <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
      {UCS_CHAPTERS.map(([number, name]) => {
        const present = available.has(name.toLowerCase());
        return <div key={number} className={`min-w-0 rounded-2xl border p-4 ${present ? "border-emerald-200 bg-emerald-50/60" : "border-slate-200 bg-slate-50"}`}>
          <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-400">Chapter {number}</div>
          <div className="mt-1 break-words text-sm font-semibold text-slate-900">{name}</div>
          <div className="mt-2 break-words text-xs leading-5 text-slate-500">{present ? "Present in canonical UCS payload." : "Not exposed by the current bounded payload."}</div>
        </div>;
      })}
    </div>
  );
}
