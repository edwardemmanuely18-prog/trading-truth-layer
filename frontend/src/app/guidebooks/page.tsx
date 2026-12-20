"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  ClipboardCheck,
  FileSearch,
  Layers3,
  LockKeyhole,
  Network,
  Search,
  ShieldCheck,
  Users,
  Workflow,
} from "lucide-react";
import Navbar from "@/components/Navbar";
import { useAuth } from "@/components/AuthProvider";
import {
  GUIDEBOOK_DELIVERY_WORKFLOW,
  GUIDEBOOK_FAMILIES,
  V2_DOMAIN_GUIDEBOOKS,
} from "@/lib/guidebooks";

type GuidebookFamily = (typeof GUIDEBOOK_FAMILIES)[number]["id"];

const FAMILY_ICONS = {
  domains: Layers3,
  workflows: Workflow,
  roles: Users,
} as const;

const WORKFLOW_GROUPS = [
  {
    number: "01",
    title: "Evidence-to-claim governance",
    description:
      "Map how source information becomes canonical evidence, how claims are established, and where review and verification controls apply.",
    scope: "Cross-domain workflow",
  },
  {
    number: "02",
    title: "Institutional assessment and monitoring",
    description:
      "Map how claim-specific results, market context, Trust Intelligence states and monitoring information are consumed without conflating their ownership.",
    scope: "Cross-domain workflow",
  },
  {
    number: "03",
    title: "Investigation and resolution",
    description:
      "Map intake, triage, authorization, case execution, findings, recommendations, action tracking and closure.",
    scope: "IIS workflow",
  },
  {
    number: "04",
    title: "External verification and disclosure",
    description:
      "Map the authorization, evidence rights, audience, publication and withdrawal controls governing external information.",
    scope: "PTL workflow",
  },
] as const;

const ROLE_GROUPS = [
  {
    number: "01",
    title: "Workspace and access governance",
    description:
      "Document membership, access profiles, scoped assignments, permission areas and elevated actions.",
  },
  {
    number: "02",
    title: "Evidence operations",
    description:
      "Document the actual permissions and procedures for connectivity, acquisition, evidence custody and record maintenance.",
  },
  {
    number: "03",
    title: "Claim, review and decision responsibilities",
    description:
      "Map claim authoring, evidence review, verification and approval duties to the actual system authorization model.",
  },
  {
    number: "04",
    title: "Intelligence and investigation responsibilities",
    description:
      "Map access and operating duties for Trust Intelligence analysis, IIS intake, investigation, findings and action oversight.",
  },
  {
    number: "05",
    title: "External participation and verification",
    description:
      "Document external participant access and public verification boundaries separately from internal workspace membership.",
  },
] as const;

const FAMILY_DESCRIPTIONS: Record<GuidebookFamily, string> = {
  domains:
    "Understand the responsibility, architecture, pages, systems, records, procedures, outputs and controls of each institutional domain.",
  workflows:
    "Understand the institutional problem, participating domains, operational handoffs, decision gates, evidence requirements and resulting records.",
  roles:
    "Understand what a professional is authorized to do, how responsibilities map to actual TTL access profiles, and how work is handed off.",
};

function FamilyTab({
  active,
  onClick,
  icon: Icon,
  title,
  subtitle,
  count,
}: {
  active: boolean;
  onClick: () => void;
  icon: typeof Layers3;
  title: string;
  subtitle: string;
  count: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`flex min-w-0 items-start gap-3 rounded-xl border p-4 text-left transition sm:p-5 ${
        active
          ? "border-slate-900 bg-slate-950 text-white shadow-sm"
          : "border-slate-200 bg-white text-slate-800 hover:border-slate-300 hover:bg-slate-50"
      }`}
    >
      <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-lg border ${
        active ? "border-white/15 bg-white/10 text-white" : "border-slate-200 bg-slate-50 text-slate-600"
      }`}>
        <Icon className="h-4 w-4" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-sm font-semibold">{title}</span>
          <span className={`rounded-md px-2 py-0.5 text-[9px] font-bold uppercase tracking-[0.12em] ${
            active ? "bg-white/10 text-slate-200" : "bg-slate-100 text-slate-500"
          }`}>{count}</span>
        </span>
        <span className={`mt-1 block text-[10px] leading-4 ${
          active ? "text-slate-300" : "text-slate-500"
        }`}>{subtitle}</span>
      </span>
    </button>
  );
}

function SectionTitle({
  eyebrow,
  title,
  description,
  trailing,
}: {
  eyebrow: string;
  title: string;
  description: string;
  trailing?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">{eyebrow}</p>
        <h2 className="mt-1 text-lg font-semibold tracking-tight text-slate-950 sm:text-xl">{title}</h2>
        <p className="mt-1 max-w-4xl text-xs leading-5 text-slate-500">{description}</p>
      </div>
      {trailing}
    </div>
  );
}

export default function GuidebooksPage() {
  const { isAuthenticated, loading, workspaces } = useAuth();
  const [selectedWorkspaceId, setSelectedWorkspaceId] = useState("");
  const [activeFamily, setActiveFamily] = useState<GuidebookFamily>("domains");
  const [search, setSearch] = useState("");

  const activeWorkspaceId = selectedWorkspaceId || String(workspaces[0]?.workspace_id ?? "");
  const selectedWorkspace = useMemo(
    () => workspaces.find((workspace) => String(workspace.workspace_id) === activeWorkspaceId) ?? null,
    [activeWorkspaceId, workspaces],
  );

  const filteredDomains = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return V2_DOMAIN_GUIDEBOOKS;
    return V2_DOMAIN_GUIDEBOOKS.filter((domain) =>
      [domain.title, domain.descriptor, domain.description].some((value) =>
        value.toLowerCase().includes(query),
      ),
    );
  }, [search]);

  const domainHref = (route: string) =>
    isAuthenticated && activeWorkspaceId
      ? `/workspace/${activeWorkspaceId}/${route}`
      : "/login";

  return (
    <div className="min-h-screen bg-[#f5f7fa] text-slate-950">
      <Navbar workspaceId={selectedWorkspace?.workspace_id} />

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
                <span>Knowledge & Operating Standards</span>
                <span className="text-slate-300">/</span>
                <span className="text-slate-700">{selectedWorkspace ? `Workspace #${selectedWorkspace.workspace_id}` : "Guidebook Centre"}</span>
              </div>

              <div className="mt-4 flex flex-wrap items-center gap-3">
                <div className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-700 shadow-sm">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" aria-hidden="true" />
                  Institutional knowledge surface
                </div>
                <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-400">
                  V2 documentation programme
                </div>
              </div>

              <h1 className="mt-4 max-w-5xl text-3xl font-semibold tracking-[-0.025em] text-slate-950 sm:text-4xl">
                Guidebook Centre
              </h1>
              <p className="mt-3 max-w-5xl text-sm leading-7 text-slate-600 sm:text-[15px]">
                A governed knowledge layer for understanding TTL domains, institutional workflows and professional responsibilities.
                Each guidebook is prepared against the implemented product and validated operating procedures.
              </p>
            </div>

            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-2">
              <ContextFact label="Guidebook families" value="3" />
              <ContextFact label="Institutional domains" value="8" />
              <ContextFact label="Domain status" value="Audit-led" />
              <ContextFact label="Publication rule" value="Validated only" />
            </div>
          </div>
        </header>

        <section className="mt-5 grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(300px,0.8fr)]">
          <div className="rounded-xl border border-blue-100 bg-blue-50/70 p-4 sm:p-5">
            <div className="flex items-center gap-2 text-[9px] font-bold uppercase tracking-[0.16em] text-blue-800">
              <ShieldCheck className="h-4 w-4" />
              Documentation control
            </div>
            <p className="mt-2 text-xs leading-5 text-blue-950">
              Guidebooks describe verified product behaviour. A page, engine, agent or system is documented under its actual owner; it is not automatically classified as an institutional domain. Dashboard is the cross-domain workspace overview, while TVS is a verification system within Claim Operations—not a separate domain.
            </p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5">
            <div className="flex items-center gap-2 text-[9px] font-bold uppercase tracking-[0.16em] text-slate-500">
              <LockKeyhole className="h-4 w-4" />
              Workspace context
            </div>
            <label htmlFor="guidebook-workspace" className="mt-2 block text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">
              Audit workspace
            </label>
            <select
              id="guidebook-workspace"
              value={activeWorkspaceId}
              onChange={(event) => setSelectedWorkspaceId(event.target.value)}
              disabled={loading || !isAuthenticated || workspaces.length === 0}
              className="mt-1.5 min-h-10 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-800 outline-none transition focus:border-slate-400 focus:ring-2 focus:ring-slate-100 disabled:bg-slate-50 disabled:text-slate-400"
            >
              {!isAuthenticated ? <option value="">Sign in to select a workspace</option> : null}
              {workspaces.map((workspace) => (
                <option key={workspace.workspace_id} value={String(workspace.workspace_id)}>
                  {workspace.workspace_name || `Workspace #${workspace.workspace_id}`}
                </option>
              ))}
            </select>
            <p className="mt-1.5 text-[10px] leading-4 text-slate-400">
              {selectedWorkspace
                ? `Audit context: ${selectedWorkspace.workspace_name || `Workspace #${selectedWorkspace.workspace_id}`}`
                : isAuthenticated
                  ? "No accessible workspace was returned for this account."
                  : "Sign in to open internal domain pages for audit."}
            </p>
          </div>
        </section>

        <section className="mt-7">
          <SectionTitle
            eyebrow="Knowledge architecture"
            title="Browse guidebook families"
            description="Select the type of guidance required. Each family has its own scope and acceptance requirements."
          />
          <div className="mt-3 grid gap-2 md:grid-cols-3">
            {GUIDEBOOK_FAMILIES.map((family) => {
              const Icon = FAMILY_ICONS[family.id];
              const count = family.id === "domains" ? "08 domains" : family.id === "workflows" ? "Workflow library" : "Role library";
              return (
                <FamilyTab
                  key={family.id}
                  active={activeFamily === family.id}
                  onClick={() => {
                    setActiveFamily(family.id);
                    setSearch("");
                  }}
                  icon={Icon}
                  title={family.label}
                  subtitle={family.title}
                  count={count}
                />
              );
            })}
          </div>
        </section>

        {activeFamily === "domains" ? (
          <section className="mt-8">
            <SectionTitle
              eyebrow="Type 01 · Domain guidebooks"
              title="Institutional domain library"
              description="Eight institutional domains. Dashboard remains the cross-domain workspace overview; systems, engines and agents remain under their owning domain."
              trailing={
                <label className="relative block w-full sm:w-[280px]">
                  <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                  <input
                    type="search"
                    value={search}
                    onChange={(event) => setSearch(event.target.value)}
                    placeholder="Search domains..."
                    className="min-h-10 w-full rounded-lg border border-slate-200 bg-white py-2 pl-9 pr-3 text-xs text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-slate-400 focus:ring-2 focus:ring-slate-100"
                  />
                </label>
              }
            />

            <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              {filteredDomains.map((domain) => (
                <article key={domain.number} className="flex min-h-[245px] min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-[0_1px_2px_rgba(15,23,42,0.04)] transition hover:border-slate-300">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[9px] font-semibold tracking-[0.16em] text-slate-400">DOMAIN {domain.number}</span>
                    <span className="inline-flex items-center gap-1.5 rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[8px] font-bold uppercase tracking-[0.09em] text-amber-800">
                      <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
                      Audit pending
                    </span>
                  </div>
                  <h3 className="mt-4 text-base font-semibold tracking-tight text-slate-950">{domain.title}</h3>
                  <p className="mt-1 text-[9px] font-bold uppercase tracking-[0.13em] text-blue-700">{domain.descriptor}</p>
                  <p className="mt-3 flex-1 text-xs leading-5 text-slate-600">{domain.description}</p>
                  <Link
                    href={domainHref(domain.route)}
                    className="mt-5 inline-flex min-h-10 items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2 text-[10px] font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50"
                  >
                    {isAuthenticated && activeWorkspaceId ? "Open domain for audit" : "Sign in to inspect"}
                    <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                </article>
              ))}
            </div>

            {filteredDomains.length === 0 ? (
              <div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-xs text-slate-500">
                No domain matches the current search.
              </div>
            ) : null}
          </section>
        ) : null}

        {activeFamily === "workflows" ? (
          <section className="mt-8">
            <SectionTitle
              eyebrow="Type 02 · Institutional workflow guidebooks"
              title="Institutional workflow library"
              description="Workflow guidebooks will be authored from end-to-end traces across the relevant domains, including evidence handoffs, decision gates and institutional outputs."
            />
            <div className="mt-4 grid gap-3 lg:grid-cols-2">
              {WORKFLOW_GROUPS.map((item) => (
                <article key={item.number} className="rounded-xl border border-slate-200 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[9px] font-semibold tracking-[0.16em] text-slate-400">WORKFLOW {item.number}</span>
                    <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[8px] font-bold uppercase tracking-[0.09em] text-slate-500">Mapping pending</span>
                  </div>
                  <h3 className="mt-3 text-sm font-semibold text-slate-950">{item.title}</h3>
                  <p className="mt-2 text-xs leading-5 text-slate-600">{item.description}</p>
                  <div className="mt-4 border-t border-slate-100 pt-3 text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-400">{item.scope}</div>
                </article>
              ))}
            </div>
          </section>
        ) : null}

        {activeFamily === "roles" ? (
          <section className="mt-8">
            <SectionTitle
              eyebrow="Type 03 · Role-based guidebooks"
              title="Professional responsibility library"
              description="Role guidance will be mapped from the implemented access profiles, scoped assignments, page permissions and elevated actions. Professional titles will not be treated as system permissions."
            />
            <div className="mt-4 grid gap-3 lg:grid-cols-2">
              {ROLE_GROUPS.map((item) => (
                <article key={item.number} className="rounded-xl border border-slate-200 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[9px] font-semibold tracking-[0.16em] text-slate-400">RESPONSIBILITY AREA {item.number}</span>
                    <span className="rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-[8px] font-bold uppercase tracking-[0.09em] text-amber-800">Access audit pending</span>
                  </div>
                  <h3 className="mt-3 text-sm font-semibold text-slate-950">{item.title}</h3>
                  <p className="mt-2 text-xs leading-5 text-slate-600">{item.description}</p>
                </article>
              ))}
            </div>
          </section>
        ) : null}

        <section className="mt-9 rounded-xl border border-slate-200 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)] sm:p-6">
          <SectionTitle
            eyebrow="Controlled delivery"
            title="Audit, reconcile, implement, validate"
            description="The same release cycle is repeated for each domain and its related cross-domain workflows."
          />
          <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {GUIDEBOOK_DELIVERY_WORKFLOW.map((step, index) => {
              const icons = [FileSearch, ClipboardCheck, Network, CheckCircle2];
              const Icon = icons[index];
              return (
                <article key={step.number} className="rounded-lg border border-slate-100 bg-slate-50/70 p-4">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[9px] font-semibold tracking-[0.15em] text-slate-400">STEP {step.number}</span>
                    <Icon className="h-4 w-4 text-slate-500" />
                  </div>
                  <h3 className="mt-3 text-sm font-semibold text-slate-950">{step.title}</h3>
                  <p className="mt-1.5 text-[10px] leading-5 text-slate-600">{step.description}</p>
                </article>
              );
            })}
          </div>
          <div className="mt-4 flex flex-col gap-2 border-t border-slate-100 pt-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-xs font-semibold text-slate-900">Documentation is accepted after product validation</p>
              <p className="mt-1 text-[10px] leading-4 text-slate-500">Draft text does not become an authoritative guidebook until the corresponding workflow and access boundaries are verified.</p>
            </div>
            <span className="inline-flex items-center gap-1.5 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[9px] font-bold uppercase tracking-[0.1em] text-amber-800">
              <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
              Audit programme
            </span>
          </div>
        </section>

        <footer className="mt-7 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-4 text-[9px] font-medium text-slate-400">
          <span>Trading Truth Layer · Guidebook Centre</span>
          <span>Eight institutional domains · Three guidebook families</span>
        </footer>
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
