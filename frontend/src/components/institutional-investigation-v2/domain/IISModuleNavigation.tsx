"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

function normalizePath(value: string): string {
  return value.replace(/\/+$/, "") || "/";
}

const IIS_MODULES = [
  { code: "IIS-01", label: "Intake & Triage", description: "Receive referrals, classify concerns and assess whether the matter warrants formal investigation", href: "intake", available: true },
  { code: "IIS-02", label: "Authority, Scope & Planning", description: "Establish mandate, jurisdiction, permitted scope, objectives, questions, hypotheses and approved workplans", available: false },
  { code: "IIS-03", label: "Case Governance & Access", description: "Govern case assignment, confidentiality, separation of duties, conflicts and access enforcement", available: false },
  { code: "IIS-04", label: "Evidence Coordination & Preservation", description: "Coordinate evidence requirements, canonical evidence links, acquisition and preservation", available: false },
  { code: "IIS-05", label: "Temporal Reconstruction", description: "Reconstruct event chronology, historical states, evidence availability and temporal limitations", available: false },
  { code: "IIS-06", label: "Investigative Analysis", description: "Investigate discrepancies, test hypotheses, compare explanations and maintain analytical workpapers", available: false },
  { code: "IIS-07", label: "Findings, Conclusions & Actions", description: "Develop evidence-supported findings, independent review, conclusions and accountable actions", available: false },
  { code: "IIS-08", label: "Reporting, Disclosure & Closure", description: "Prepare approved reports, control disclosure and distribution, preserve closure and govern reopening", available: false },
] as const;

export default function IISModuleNavigation({ workspaceId }: { workspaceId: number }) {
  const pathname = normalizePath(usePathname() || "");
  const root = `/workspace/${workspaceId}/institutional-investigation-v2`;

  return (
    <section aria-label="Investigation workspace navigation" className="space-y-3">
      <div>
        <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">Investigation modules</div>
        <p className="mt-1 text-xs text-slate-500">The complete IIS structure is shown below. Modules become navigable as their governed workflows are delivered.</p>
      </div>
      <nav aria-label="Institutional Investigation Centre modules" className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {IIS_MODULES.map((module) => {
          if (module.available) {
            const href = `${root}/${module.href}`;
            const active = pathname === normalizePath(href) || pathname.startsWith(`${normalizePath(href)}/`);
            return (
              <Link
                key={module.code}
                href={href}
                aria-current={active ? "page" : undefined}
                title={module.description}
                className={active
                  ? "flex min-h-[96px] flex-col justify-between rounded-xl border border-slate-900 bg-slate-950 p-3 text-white shadow-sm"
                  : "flex min-h-[96px] flex-col justify-between rounded-xl border border-slate-200 bg-white p-3 text-slate-800 transition hover:border-slate-300 hover:bg-slate-50"}
              >
                <span className={active ? "text-[9px] font-bold tracking-[0.14em] text-slate-300" : "text-[9px] font-bold tracking-[0.14em] text-slate-400"}>{module.code}</span>
                <span className="mt-2 text-xs font-semibold leading-4">{module.label}</span>
                <span className={active ? "mt-2 text-[9px] font-semibold uppercase tracking-wide text-emerald-300" : "mt-2 text-[9px] font-semibold uppercase tracking-wide text-emerald-700"}>Available</span>
              </Link>
            );
          }
          return (
            <div
              key={module.code}
              aria-disabled="true"
              title={`${module.description}. Navigation will be enabled after the module workflow is implemented.`}
              className="flex min-h-[96px] flex-col justify-between rounded-xl border border-dashed border-slate-200 bg-slate-50 p-3 text-slate-400"
            >
              <span className="text-[9px] font-bold tracking-[0.14em] text-slate-400">{module.code}</span>
              <span className="mt-2 text-xs font-semibold leading-4 text-slate-700">{module.label}</span>
              <span className="mt-2 text-[9px] font-semibold uppercase tracking-wide text-slate-400">Planned</span>
            </div>
          );
        })}
      </nav>
    </section>
  );
}
