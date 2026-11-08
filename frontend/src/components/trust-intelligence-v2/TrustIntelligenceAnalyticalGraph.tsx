"use client";

import React from "react";

type RecordValue = Record<string, unknown>;
function text(value: unknown, fallback = "Not supplied"): string {
  if (typeof value === "string" && value.trim()) return value.trim();
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}

export default function TrustIntelligenceAnalyticalGraph({
  profile,
}: {
  profile: RecordValue;
}) {
  const owners = profile.owners && typeof profile.owners === "object" && !Array.isArray(profile.owners)
    ? profile.owners as RecordValue
    : {};
  const entries = Object.entries(owners).filter(([, value]) => Number(value) > 0);
  const max = Math.max(1, ...entries.map(([, value]) => Number(value) || 0));

  if (!entries.length) {
    return <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50 p-5 text-sm text-slate-500">No canonical analytical owner observations are currently supplied.</div>;
  }

  return (
    <div className="rounded-2xl border border-slate-800 bg-[#020617] p-5 text-white">
      <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-cyan-300">Analytical ownership</div>
      <div className="mt-1 text-sm text-slate-400">Canonical output distribution by specialist engine. No metric is recalculated here.</div>
      <div className="mt-5 space-y-4">
        {entries.map(([owner, value]) => {
          const numeric = Number(value) || 0;
          return (
            <div key={owner}>
              <div className="flex items-center justify-between text-xs font-semibold">
                <span>{owner}</span>
                <span className="text-slate-400">{numeric} observations</span>
              </div>
              <div className="mt-2 h-3 overflow-hidden rounded-full bg-white/10">
                <div className={`h-full ${owner === "TPS" ? "bg-sky-400" : owner === "DAS" ? "bg-emerald-400" : "bg-amber-400"}`} style={{ width: `${(numeric / max) * 100}%` }} />
              </div>
            </div>
          );
        })}
      </div>
      <div className="mt-5 rounded-xl border border-white/10 bg-white/[0.03] p-3 text-[10px] leading-5 text-slate-400">Ownership is canonical engine metadata. It does not imply causal influence between metrics or pillars.</div>
    </div>
  );
}
