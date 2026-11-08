"use client";

import { useParams } from "next/navigation";
import { createContext, useContext, useState, type ReactNode } from "react";

import { formatTimestamp, titleCase } from "./TrustIntelligenceUtils";

const DomainReadModelGeneratedAtContext = createContext<((value: unknown | null) => void) | null>(null);

export function useDomainReadModelGeneratedAtPublisher() {
  return useContext(DomainReadModelGeneratedAtContext);
}

function formatDomainGeneratedAt(value: unknown): string {
  const raw = value === null || value === undefined ? "" : String(value);
  if (!raw) return "Not available";
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return raw;
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Nairobi",
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? "";
  return `${part("day")} ${part("month")} ${part("year")}, ${part("hour")}:${part("minute")} GMT+3`;
}

export default function TrustIntelligenceDomainShell({
  children,
  workspaceId: suppliedWorkspaceId,
  title = "Institutional Trust",
  description = "Institutional synthesis of governed lower-pillar state, evidence coverage, verification context, temporal change and reliance boundaries.",
  state,
  generatedAt,
}: {
  children: ReactNode;
  workspaceId?: number;
  title?: string;
  description?: string;
  state?: unknown;
  generatedAt?: unknown;
}) {
  const params = useParams<{ workspaceId: string }>();
  const resolved = suppliedWorkspaceId ?? Number(params.workspaceId);
  const workspaceId = Number.isInteger(resolved) && resolved > 0 ? String(resolved) : String(params.workspaceId ?? "");
  const stateText = state ? titleCase(state) : "Governed institutional synthesis";
  const [childGeneratedAt, setChildGeneratedAt] = useState<unknown>(null);

  return <div className="mx-auto w-full max-w-[1680px] px-4 py-5 sm:px-6 lg:px-8 lg:py-7">
    <div className="overflow-hidden rounded-[28px] border border-slate-200 bg-white shadow-[0_28px_90px_-54px_rgba(15,23,42,0.34)]">
      <header className="border-b border-slate-200 bg-[linear-gradient(135deg,#ffffff_0%,#f8fbff_58%,#edf7f6_100%)]">
        <div className="px-5 py-6 sm:px-7 lg:px-10 lg:py-8">
          <div className="flex flex-col gap-5 xl:flex-row xl:items-start xl:justify-between">
            <div className="max-w-5xl">
              <div className="flex items-center gap-2 text-[9px] font-semibold uppercase tracking-[0.2em] text-slate-500"><span>Institutional Intelligence</span><span className="text-slate-300">/</span><span>Institutional Trust</span></div>
              <h1 className="mt-2 text-3xl font-semibold tracking-[-0.04em] text-slate-950 sm:text-4xl">{title}</h1>
              <p className="mt-3 max-w-4xl text-sm leading-6 text-slate-600 sm:text-[15px]">{description}</p>
            </div>
            <div className="min-w-[190px] rounded-2xl border border-slate-200 bg-white/90 px-4 py-3 shadow-sm">
              <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">Domain context</div>
              <div className="mt-1 text-sm font-semibold text-slate-950">Institutional Trust</div>
              <div className="mt-1 text-xs text-slate-500">Workspace {workspaceId || "—"}</div>
              {childGeneratedAt ? <div className="mt-1 text-[10px] text-slate-500">Generated at {formatDomainGeneratedAt(childGeneratedAt)}</div> : null}
              {state ? <div className="mt-2"><span className="rounded-full border border-blue-200 bg-blue-50 px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.08em] text-blue-900">{stateText}</span></div> : null}
            </div>
          </div>
          {generatedAt ? <div className="mt-4 text-right text-[10px] text-slate-500">Latest governed observation · {formatTimestamp(generatedAt)}</div> : null}
        </div>
      </header>
      <DomainReadModelGeneratedAtContext.Provider value={setChildGeneratedAt}>
        <section className="bg-[#f7f9fc] px-5 py-6 sm:px-7 lg:px-10 lg:py-8">{children}</section>
      </DomainReadModelGeneratedAtContext.Provider>
    </div>
  </div>;
}
