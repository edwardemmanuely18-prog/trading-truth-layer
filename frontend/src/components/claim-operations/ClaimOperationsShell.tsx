"use client";

import type { ReactNode } from "react";
import Navbar from "@/components/Navbar";
import WorkspacePageStateBanner, {
  type WorkspacePageState,
} from "@/components/WorkspacePageStateBanner";
import { UCS_CHAPTERS } from "./ucsV2Model";

type Subdomain =
  | "overview"
  | "builder"
  | "library"
  | "evidence-review"
  | "schema-registry"
  | "templates"
  | "governance";

const SUBDOMAIN_LABELS: Record<Subdomain, string> = {
  overview: "Overview",
  builder: "Claim Builder",
  library: "Claim Library",
  "evidence-review": "Evidence Review",
  "schema-registry": "Schema Registry",
  templates: "Templates",
  governance: "Governance",
};

const SUBDOMAIN_CONTEXT: Record<Subdomain, string> = {
  overview: "Claim Operations",
  builder: "Claim Definition",
  library: "Claim Records",
  "evidence-review": "Evidence Control",
  "schema-registry": "Canonical Schema",
  templates: "Governed Templates",
  governance: "Governance Control",
};

export default function ClaimOperationsPageShell({
  workspaceId,
  current,
  eyebrow,
  title,
  description,
  pageState,
  pageStateContext,
  onPageStateRetry,
  children,
}: {
  workspaceId: number;
  current: Subdomain;
  eyebrow: string;
  title: string;
  description: string;
  pageState?: WorkspacePageState | null;
  pageStateContext?: string;
  onPageStateRetry?: () => void;
  children: ReactNode;
}) {
  const currentLabel = SUBDOMAIN_LABELS[current];
  const contextLabel = SUBDOMAIN_CONTEXT[current];

  return (
    <div className="min-h-screen bg-[#f5f7fa] text-slate-950">
      <Navbar workspaceId={workspaceId} />

      <main className="mx-auto w-full max-w-[1480px] px-4 pb-16 sm:px-6 lg:px-8">
        <header className="relative overflow-hidden border-b border-slate-200 py-7 sm:py-9">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-slate-300 to-transparent"
          />
          <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">
                <span className="text-slate-400">TTL Control Plane</span>
                <span className="text-slate-300">/</span>
                <span>{contextLabel}</span>
                <span className="text-slate-300">/</span>
                <span className="text-slate-700">Workspace #{workspaceId}</span>
              </div>

              <div className="mt-4 flex flex-wrap items-center gap-3">
                <div className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-700 shadow-sm">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" aria-hidden="true" />
                  Canonical workspace surface
                </div>
                <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-400">
                  {currentLabel}
                </div>
              </div>

              <h1 className="mt-4 max-w-5xl text-3xl font-semibold tracking-[-0.025em] text-slate-950 sm:text-4xl">
                {title}
              </h1>
              <p className="mt-3 max-w-5xl text-sm leading-7 text-slate-600 sm:text-[15px]">
                {description}
              </p>
            </div>

            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-2">
              <ContextFact label="Workspace" value={`#${workspaceId}`} />
              <ContextFact label="System" value="Claim Operations" />
              <ContextFact label="Surface" value="Internal" />
              <ContextFact label="Context" value={currentLabel} />
            </div>
          </div>
        </header>

        <div className="pt-6">
          {pageState ? (
            <div className="mb-6">
              <WorkspacePageStateBanner
                state={
                  pageState.state === "service_unavailable"
                    ? { ...pageState, onRetry: onPageStateRetry }
                    : pageState
                }
                context={pageStateContext}
              />
            </div>
          ) : null}
          {children}
        </div>
      </main>
    </div>
  );
}

function ContextFact({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0 rounded-xl border border-slate-200 bg-white px-3.5 py-3 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
      <div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-400">{label}</div>
      <div className="mt-1 truncate text-xs font-semibold text-slate-800">{value}</div>
    </div>
  );
}

export function Panel({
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
    <section
      className={`min-w-0 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-[0_1px_3px_rgba(15,23,42,0.05)] ${className}`}
    >
      <div className="border-b border-slate-100 px-5 py-4 sm:px-6">
        <div className="flex min-w-0 items-start justify-between gap-4">
          <div className="min-w-0">
            <h2 className="text-lg font-semibold tracking-tight text-slate-950 sm:text-xl">{title}</h2>
            {description ? (
              <p className="mt-1.5 max-w-5xl text-sm leading-6 text-slate-500">{description}</p>
            ) : null}
          </div>
          <div className="mt-1 hidden h-1.5 w-1.5 shrink-0 rounded-full bg-slate-300 sm:block" aria-hidden="true" />
        </div>
      </div>
      <div className="min-w-0 p-5 sm:p-6">{children}</div>
    </section>
  );
}

export function Metric({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail?: string;
}) {
  return (
    <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-4.5">
      <div className="flex items-center gap-2">
        <span className="h-1.5 w-1.5 rounded-full bg-slate-400" aria-hidden="true" />
        <div className="truncate text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">{label}</div>
      </div>
      <div className="mt-2 break-words text-xl font-semibold leading-7 tracking-tight text-slate-950 sm:text-[22px]">{value}</div>
      {detail ? <div className="mt-1 break-words text-xs leading-5 text-slate-500">{detail}</div> : null}
    </div>
  );
}

export function Badge({
  value,
  tone = "neutral",
}: {
  value: string;
  tone?: "neutral" | "success" | "warning" | "danger" | "info";
}) {
  const display = value.replace(/_/g, " ").replace(/\s+/g, " ").trim();
  const classes = {
    neutral: "border-slate-200 bg-slate-50 text-slate-700",
    success: "border-emerald-200 bg-emerald-50 text-emerald-700",
    warning: "border-amber-200 bg-amber-50 text-amber-700",
    danger: "border-rose-200 bg-rose-50 text-rose-700",
    info: "border-blue-200 bg-blue-50 text-blue-700",
  } as const;
  return (
    <span
      className={`inline-flex min-w-0 max-w-full items-center whitespace-normal break-words rounded-md border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.1em] ${classes[tone]}`}
    >
      {display}
    </span>
  );
}

export function MiniTag({
  value,
  tone = "neutral",
}: {
  value: string;
  tone?: "neutral" | "info" | "success" | "warning";
}) {
  const display = value.replace(/_/g, " ").replace(/\s+/g, " ").trim();
  const classes = {
    neutral: "border-slate-200 bg-slate-50 text-slate-700",
    info: "border-blue-200 bg-blue-50 text-blue-700",
    success: "border-emerald-200 bg-emerald-50 text-emerald-700",
    warning: "border-amber-200 bg-amber-50 text-amber-800",
  } as const;
  return (
    <span
      className={`inline-flex min-w-0 max-w-full whitespace-normal break-words rounded-md border px-2 py-1 text-[10px] font-semibold uppercase tracking-[0.08em] leading-4 ${classes[tone]}`}
    >
      {display}
    </span>
  );
}

export function ChapterAvailability({ chapterNames = [] }: { chapterNames?: string[] }) {
  const normalize = (name: string) => name.toLowerCase().trim().replace(/[_-]+/g, " ");
  const available = new Set(chapterNames.map(normalize));

  return (
    <div className="grid gap-px overflow-hidden rounded-xl border border-slate-200 bg-slate-200 md:grid-cols-2 xl:grid-cols-3">
      {UCS_CHAPTERS.map(([number, name]) => {
        const present = available.has(normalize(name));
        return (
          <div key={number} className="min-w-0 bg-white p-4">
            <div className="flex items-center justify-between gap-3">
              <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-400">Chapter {number}</div>
              <span
                className={`h-1.5 w-1.5 rounded-full ${present ? "bg-emerald-500" : "bg-slate-300"}`}
                aria-label={present ? "Present" : "Not exposed"}
              />
            </div>
            <div className="mt-1 break-words text-sm font-semibold text-slate-900">{name}</div>
            <div className="mt-2 break-words text-xs leading-5 text-slate-500">
              {present ? "Present in canonical UCS payload." : "Not exposed by the current bounded payload."}
            </div>
          </div>
        );
      })}
    </div>
  );
}
