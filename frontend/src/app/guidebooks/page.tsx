"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import {
  ArrowDownToLine,
  ArrowRight,
  BookOpen,
  CheckCircle2,
  ClipboardCheck,
  FileCheck2,
  Layers3,
  LockKeyhole,
  SearchCheck,
  ShieldCheck,
  Workflow,
} from "lucide-react";
import { useAuth } from "@/components/AuthProvider";
import {
  GUIDEBOOKS,
  GUIDEBOOK_RELEASE_WORKFLOW,
  V2_DOMAIN_GUIDEBOOKS,
} from "@/lib/guidebooks";

const workflowIcons = [SearchCheck, ClipboardCheck, Workflow, FileCheck2];

function StateLabel({ children, tone = "neutral" }: { children: React.ReactNode; tone?: "neutral" | "review" | "available" }) {
  const styles = {
    neutral: "border-slate-200 bg-slate-50 text-slate-600",
    review: "border-amber-200 bg-amber-50 text-amber-800",
    available: "border-emerald-200 bg-emerald-50 text-emerald-800",
  };
  return <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.12em] ${styles[tone]}`}>{children}</span>;
}

export default function GuidebooksPage() {
  const { isAuthenticated, loading, workspaces } = useAuth();
  const [selectedWorkspaceId, setSelectedWorkspaceId] = useState("");
  const activeWorkspaceId = selectedWorkspaceId || String(workspaces[0]?.workspace_id ?? "");
  const selectedWorkspace = useMemo(
    () => workspaces.find((workspace) => String(workspace.workspace_id) === activeWorkspaceId) ?? null,
    [activeWorkspaceId, workspaces],
  );

  const domainHref = (route: string) =>
    isAuthenticated && activeWorkspaceId
      ? `/workspace/${activeWorkspaceId}/${route}`
      : "/login";

  return (
    <main className="min-h-screen bg-[#f5f7fb] text-slate-950">
      <div className="mx-auto w-full max-w-[1440px] px-4 pb-16 pt-8 sm:px-6 lg:px-8 lg:pt-12">
        <section className="relative overflow-hidden rounded-[30px] border border-slate-800 bg-[#07111f] px-6 py-8 text-white shadow-[0_28px_80px_-45px_rgba(2,6,23,0.65)] sm:px-9 sm:py-10 lg:px-12 lg:py-12">
          <div aria-hidden="true" className="pointer-events-none absolute -right-24 -top-28 h-80 w-80 rounded-full border border-blue-300/10 bg-blue-400/10 blur-3xl" />
          <div aria-hidden="true" className="pointer-events-none absolute bottom-0 right-1/4 h-px w-2/3 bg-gradient-to-r from-transparent via-cyan-300/30 to-transparent" />
          <div className="relative grid gap-8 xl:grid-cols-[minmax(0,1.4fr)_minmax(250px,0.6fr)] xl:items-end">
            <div>
              <div className="flex flex-wrap items-center gap-2 text-[10px] font-bold uppercase tracking-[0.2em] text-blue-200/75">
                <BookOpen className="h-4 w-4" />
                Trading Truth Layer · Knowledge & operating standards
              </div>
              <h1 className="mt-4 max-w-4xl text-3xl font-semibold tracking-[-0.045em] sm:text-4xl lg:text-[48px] lg:leading-[1.08]">
                Institutional Guidebooks
              </h1>
              <p className="mt-5 max-w-3xl text-sm leading-7 text-slate-300 sm:text-base">
                The official publication library and the controlled V2 documentation programme.
                Public volumes explain the institutional thesis. Operational guidebooks explain
                what TTL actually does, how each domain works, and how its controls are governed.
              </p>
              <div className="mt-7 flex flex-wrap gap-2">
                <a href="#publications" className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-white px-4 py-2.5 text-xs font-bold text-slate-950 transition hover:bg-blue-50">
                  <BookOpen className="h-4 w-4" /> Public volumes
                </a>
                <a href="#v2-domains" className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-white/20 bg-white/5 px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-white/10">
                  V2 domain programme <ArrowRight className="h-4 w-4" />
                </a>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-2 sm:gap-3">
              {[
                ["04", "Public volumes"],
                ["08", "V2 domains"],
                ["09", "Access areas"],
                ["01", "Release workflow"],
              ].map(([value, label]) => (
                <div key={label} className="rounded-2xl border border-white/10 bg-white/[0.055] p-4 backdrop-blur">
                  <div className="text-2xl font-semibold tabular-nums text-white sm:text-3xl">{value}</div>
                  <div className="mt-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-400">{label}</div>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="mt-5 grid gap-3 lg:grid-cols-[1.15fr_0.85fr]">
          <div className="rounded-2xl border border-blue-200 bg-blue-50/70 p-4 sm:p-5">
            <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.16em] text-blue-800">
              <ShieldCheck className="h-4 w-4" /> Architecture baseline
            </div>
            <p className="mt-2 text-sm leading-6 text-blue-950">
              Eight institutional domains are the canonical operating structure. Dashboard is the
              cross-domain workspace overview. It is not a ninth institutional domain.
            </p>
          </div>
          <div className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
            <div className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-[0.16em] text-slate-500">
              <LockKeyhole className="h-4 w-4" /> Access model
            </div>
            <p className="mt-2 text-sm leading-6 text-slate-700">
              Nine access areas comprise Dashboard plus the eight domains. Membership, access level,
              resource scope, elevated permissions and workflow approval remain separate controls.
            </p>
          </div>
        </section>

        <section id="publications" className="scroll-mt-6 pt-12">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-blue-700">Publication library</div>
              <h2 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">Public guidebook volumes</h2>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">The published series is kept distinct from operational V2 documentation and internal audit records.</p>
            </div>
            <StateLabel tone="available">Publication series</StateLabel>
          </div>
          <div className="mt-5 grid gap-4 lg:grid-cols-2">
            {GUIDEBOOKS.map((guidebook, index) => {
              const available = guidebook.status === "AVAILABLE";
              return (
                <article key={guidebook.volume} className="flex h-full flex-col rounded-2xl border border-slate-200 bg-white p-5 shadow-sm transition hover:-translate-y-0.5 hover:shadow-md sm:p-6">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl border border-slate-200 bg-slate-50 text-xs font-extrabold tracking-wide text-slate-700">{String(index + 1).padStart(2, "0")}</div>
                      <div>
                        <div className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">{guidebook.volume}</div>
                        <div className="mt-1 text-sm font-semibold text-slate-950">{guidebook.title}</div>
                      </div>
                    </div>
                    <StateLabel tone={available ? "available" : "review"}>
                      {available ? <CheckCircle2 className="h-3 w-3" /> : null}
                      {guidebook.statusLabel}
                    </StateLabel>
                  </div>
                  <p className="mt-5 flex-1 text-sm leading-6 text-slate-600">{guidebook.description}</p>
                  {available ? (
                    <div className="mt-5 flex flex-wrap gap-2 border-t border-slate-100 pt-4">
                      <a href={guidebook.readUrl} target="_blank" rel="noreferrer" className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-slate-300 px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50">
                        <BookOpen className="h-3.5 w-3.5" /> Read online
                      </a>
                      <a href={guidebook.downloadUrl} target="_blank" rel="noreferrer" className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-slate-950 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-slate-800">
                        <ArrowDownToLine className="h-3.5 w-3.5" /> Download PDF
                      </a>
                    </div>
                  ) : (
                    <div className="mt-5 rounded-xl border border-amber-100 bg-amber-50/70 px-3.5 py-3 text-xs leading-5 text-amber-900">
                      Public release is paused until the domain map, system ownership and V2 workflow descriptions have been reconciled and validated.
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        </section>

        <section id="v2-domains" className="scroll-mt-6 pt-14">
          <div className="flex flex-col gap-4 xl:flex-row xl:items-end xl:justify-between">
            <div>
              <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-cyan-800">V2 operational documentation</div>
              <h2 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">Eight domain guidebooks</h2>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">Each guidebook follows the actual product: page → system/module → workflow → data ownership → authorization → evidence → acceptance.</p>
            </div>
            <div className="w-full max-w-sm rounded-xl border border-slate-200 bg-white p-3">
              <label htmlFor="guidebook-workspace" className="block text-[9px] font-bold uppercase tracking-[0.15em] text-slate-500">Workspace for audit access</label>
              <select
                id="guidebook-workspace"
                value={activeWorkspaceId}
                onChange={(event) => setSelectedWorkspaceId(event.target.value)}
                disabled={loading || !isAuthenticated || workspaces.length === 0}
                className="mt-2 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-xs font-semibold text-slate-800 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200 disabled:bg-slate-50 disabled:text-slate-400"
              >
                {!isAuthenticated ? <option value="">Sign in to choose a workspace</option> : null}
                {workspaces.map((workspace) => (
                  <option key={workspace.workspace_id} value={String(workspace.workspace_id)}>
                    {workspace.workspace_name || `Workspace #${workspace.workspace_id}`}
                  </option>
                ))}
              </select>
              <div className="mt-2 text-[10px] leading-4 text-slate-500">
                {selectedWorkspace ? `Current audit target: ${selectedWorkspace.workspace_name || `Workspace #${selectedWorkspace.workspace_id}`}` : isAuthenticated ? "No accessible workspace was returned for this account." : "Sign in to open a selected workspace domain."}
              </div>
            </div>
          </div>

          <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {V2_DOMAIN_GUIDEBOOKS.map((domain) => (
              <article key={domain.number} className="flex min-h-[245px] flex-col rounded-2xl border border-slate-200 bg-white p-5 shadow-sm transition hover:border-slate-300 hover:shadow-md">
                <div className="flex items-start justify-between gap-2">
                  <div className="text-[10px] font-extrabold tracking-[0.16em] text-slate-400">DOMAIN {domain.number}</div>
                  <StateLabel>Audit pending</StateLabel>
                </div>
                <h3 className="mt-4 text-lg font-semibold tracking-tight text-slate-950">{domain.title}</h3>
                <div className="mt-1 text-[9px] font-bold uppercase tracking-[0.12em] text-blue-700">{domain.descriptor}</div>
                <p className="mt-3 flex-1 text-xs leading-5 text-slate-600">{domain.description}</p>
                <Link href={domainHref(domain.route)} className="mt-5 inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-xs font-semibold text-slate-700 transition hover:border-slate-400 hover:bg-slate-50">
                  {isAuthenticated && activeWorkspaceId ? "Open domain for audit" : "Sign in to audit"} <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </article>
            ))}
          </div>
          <div className="mt-4 rounded-2xl border border-dashed border-slate-300 bg-white p-5">
            <div className="flex items-start gap-3">
              <Layers3 className="mt-0.5 h-5 w-5 shrink-0 text-slate-500" />
              <div>
                <h3 className="text-sm font-semibold text-slate-900">Cross-domain overview and system ownership</h3>
                <p className="mt-1 text-xs leading-5 text-slate-600">
                  Dashboard provides workspace-wide oversight across the eight domains. Systems, engines and agents are documented under their owning domain—for example, TVS is a verification system within Claim Operations, not an institutional domain. Trust Intelligence is a separate domain with eleven lower pillars and the Institutional Trust synthesis node.
                </p>
                <Link href={domainHref("dashboard")} className="mt-3 inline-flex items-center gap-2 text-xs font-semibold text-blue-800 hover:text-blue-950">
                  Open workspace dashboard <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            </div>
          </div>
        </section>

        <section className="pt-14">
          <div className="flex items-end justify-between gap-3">
            <div>
              <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-blue-700">Controlled release cycle</div>
              <h2 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">Audit, implement, validate, publish</h2>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-slate-600">Work is completed domain-by-domain. A guidebook does not become authoritative merely because a draft has been written.</p>
            </div>
          </div>
          <div className="mt-5 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {GUIDEBOOK_RELEASE_WORKFLOW.map((step, index) => {
              const Icon = workflowIcons[index];
              return (
                <article key={step.number} className="relative rounded-2xl border border-slate-200 bg-white p-5">
                  <div className="flex items-center justify-between">
                    <span className="text-[10px] font-extrabold tracking-[0.16em] text-slate-400">STEP {step.number}</span>
                    <Icon className="h-4 w-4 text-slate-500" />
                  </div>
                  <h3 className="mt-4 text-base font-semibold text-slate-950">{step.title}</h3>
                  <p className="mt-2 text-xs leading-5 text-slate-600">{step.description}</p>
                </article>
              );
            })}
          </div>
          <div className="mt-4 rounded-2xl border border-slate-800 bg-[#0b1728] p-5 text-white sm:p-6">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-cyan-200">First release gate</div>
                <h3 className="mt-1 text-lg font-semibold">No V2 domain guidebook is marked accepted yet</h3>
                <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-300">Each domain must have a live audit record, ownership map, workflow walkthrough, authorization review, implementation outcomes and focused acceptance evidence.</p>
              </div>
              <StateLabel tone="review">Audit phase</StateLabel>
            </div>
          </div>
        </section>

        <div className="mt-12 flex flex-col gap-3 border-t border-slate-200 pt-5 text-[10px] leading-5 text-slate-500 sm:flex-row sm:items-center sm:justify-between">
          <span>Trading Truth Layer · V2 Guidebook Programme</span>
          <span>Architecture reference: eight institutional domains · nine access areas</span>
        </div>
      </div>
    </main>
  );
}
