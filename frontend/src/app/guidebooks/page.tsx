"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import {
  ArrowRight,
  BookOpen,
  Layers3,
  Search,
  ShieldCheck,
  Users,
  Workflow,
} from "lucide-react";
import Navbar from "@/components/Navbar";
import {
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
    slug: "evidence-to-claim-governance",
    title: "Evidence-to-claim governance",
    description:
      "How institutional information becomes canonical evidence, how claims are established, and where review and verification controls apply.",
    scope: "Evidence · Registry · Claim Operations",
  },
  {
    number: "02",
    slug: "institutional-assessment-and-monitoring",
    title: "Institutional assessment and monitoring",
    description:
      "How claim-specific verification, market context, Trust Intelligence and monitoring information relate without conflating their ownership.",
    scope: "Claim Operations · Market Environment · Trust Intelligence",
  },
  {
    number: "03",
    slug: "investigation-and-resolution",
    title: "Investigation and resolution",
    description:
      "How matters enter investigation, pass triage and authorization, progress through case work, and reach findings and monitored actions.",
    scope: "Investigation Centre",
  },
  {
    number: "04",
    slug: "external-verification-and-disclosure",
    title: "External verification and disclosure",
    description:
      "How authorized institutional information is prepared for external audiences, published, verified, maintained and withdrawn.",
    scope: "Public Trust Layer · Administration",
  },
] as const;

const ROLE_GROUPS = [
  {
    number: "01",
    slug: "workspace-and-access-governance",
    title: "Workspace and access governance",
    description:
      "Workspace membership, access profiles, scoped assignments, permission areas and elevated actions.",
  },
  {
    number: "02",
    slug: "evidence-operations",
    title: "Evidence operations",
    description:
      "Source connectivity, acquisition responsibilities, evidence custody and canonical record maintenance.",
  },
  {
    number: "03",
    slug: "claim-review-and-decision",
    title: "Claim, review and decision responsibilities",
    description:
      "Claim authoring, supporting evidence review, claim-specific verification and authorized decisions.",
  },
  {
    number: "04",
    slug: "intelligence-and-investigation",
    title: "Intelligence and investigation responsibilities",
    description:
      "Trust Intelligence analysis, investigation intake, case work, findings and action oversight.",
  },
  {
    number: "05",
    slug: "external-participation-and-verification",
    title: "External participation and verification",
    description:
      "External participant responsibilities and public verification boundaries, distinct from internal workspace membership.",
  },
] as const;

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

function StatusLabel({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[8px] font-bold uppercase tracking-[0.09em] text-slate-500">
      <span className="h-1.5 w-1.5 rounded-full bg-slate-400" />
      {children}
    </span>
  );
}

export default function GuidebooksPage() {
  const [activeFamily, setActiveFamily] = useState<GuidebookFamily>("domains");
  const [search, setSearch] = useState("");

  const filteredDomains = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return V2_DOMAIN_GUIDEBOOKS;
    return V2_DOMAIN_GUIDEBOOKS.filter((domain) =>
      [domain.title, domain.descriptor, domain.description].some((value) =>
        value.toLowerCase().includes(query),
      ),
    );
  }, [search]);

  return (
    <div className="min-h-screen bg-[#f5f7fa] text-slate-950">
      <Navbar />

      <main className="mx-auto w-full max-w-[1480px] px-4 pb-16 sm:px-6 lg:px-8">
        <header className="relative overflow-hidden border-b border-slate-200 py-7 sm:py-9">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-slate-300 to-transparent"
          />
          <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-end">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">
                <span className="text-slate-400">Trading Truth Layer</span>
                <span className="text-slate-300">/</span>
                <span>Knowledge & Operating Standards</span>
                <span className="text-slate-300">/</span>
                <span className="text-slate-700">Guidebook Centre</span>
              </div>

              <div className="mt-4 flex flex-wrap items-center gap-3">
                <div className="inline-flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-emerald-800">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" aria-hidden="true" />
                  Public knowledge library
                </div>
                <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-400">
                  TTL V2
                </div>
              </div>

              <h1 className="mt-4 max-w-5xl text-3xl font-semibold tracking-[-0.025em] text-slate-950 sm:text-4xl">
                Guidebook Centre
              </h1>
              <p className="mt-3 max-w-5xl text-sm leading-7 text-slate-600 sm:text-[15px]">
                Understand Trading Truth Layer through its institutional domains, end-to-end workflows and professional responsibilities.
                The Guidebook Centre is open to everyone; a TTL account is not required to read public guidance.
              </p>
              <div className="mt-5 flex flex-wrap gap-2">
                <a href="#domains" className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-slate-950 px-4 py-2 text-xs font-semibold text-white transition hover:bg-slate-800">
                  Browse domain guidebooks <ArrowRight className="h-3.5 w-3.5" />
                </a>
                <Link href="/how-it-works" className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50">
                  How TTL works <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-2">
              <ContextFact label="Guidebook families" value="3" />
              <ContextFact label="Institutional domains" value="8" />
              <ContextFact label="Reading access" value="Public" />
              <ContextFact label="Account required" value="No" />
            </div>
          </div>
        </header>

        <section className="mt-5 grid gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(300px,0.8fr)]">
          <div className="rounded-xl border border-blue-100 bg-blue-50/70 p-4 sm:p-5">
            <div className="flex items-center gap-2 text-[9px] font-bold uppercase tracking-[0.16em] text-blue-800">
              <ShieldCheck className="h-4 w-4" />
              Product and governance boundary
            </div>
            <p className="mt-2 text-xs leading-5 text-blue-950">
              Guidebooks explain product capabilities and institutional operating concepts. They do not grant workspace access or authority. Actions that read private workspace records or change institutional data remain subject to TTL authentication and authorization.
            </p>
          </div>
          <div className="rounded-xl border border-emerald-200 bg-white p-4 sm:p-5">
            <div className="flex items-center gap-2 text-[9px] font-bold uppercase tracking-[0.16em] text-emerald-800">
              <BookOpen className="h-4 w-4" />
              Open reading access
            </div>
            <p className="mt-2 text-xs leading-5 text-slate-700">
              Registered and unregistered visitors can browse the published guidebooks. Sign-in is requested only when a visitor chooses to enter a protected TTL workspace or perform an authorized operation.
            </p>
          </div>
        </section>

        <section className="mt-7">
          <SectionTitle
            eyebrow="Knowledge architecture"
            title="Browse guidebook families"
            description="Choose the type of guidance that matches the question you need answered."
          />
          <div className="mt-3 grid gap-2 md:grid-cols-3">
            {GUIDEBOOK_FAMILIES.map((family) => {
              const Icon = FAMILY_ICONS[family.id];
              const count = family.id === "domains" ? "08 domains" : family.id === "workflows" ? "04 workflows" : "05 role areas";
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
          <section id="domains" className="mt-8 scroll-mt-6">
            <SectionTitle
              eyebrow="Type 01 · Domain guidebooks"
              title="Institutional domain library"
              description="Eight institutional domains. Dashboard remains the cross-domain workspace overview; systems, engines and agents are documented under their actual owning domain."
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
                    <StatusLabel>In preparation</StatusLabel>
                  </div>
                  <h3 className="mt-4 text-base font-semibold tracking-tight text-slate-950">{domain.title}</h3>
                  <p className="mt-1 text-[9px] font-bold uppercase tracking-[0.13em] text-blue-700">{domain.descriptor}</p>
                  <p className="mt-3 flex-1 text-xs leading-5 text-slate-600">{domain.description}</p>
                  <Link
                    href={`/guidebooks/domains/${domain.slug}`}
                    className="mt-5 inline-flex min-h-10 items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2 text-[10px] font-semibold text-slate-700 transition hover:border-slate-300 hover:bg-slate-50"
                  >
                    Read public guidebook <ArrowRight className="h-3.5 w-3.5" />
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
              description="Understand the institutional problems TTL addresses and how governed work moves across domains, evidence and decision points."
            />
            <div className="mt-4 grid gap-3 lg:grid-cols-2">
              {WORKFLOW_GROUPS.map((item) => (
                <article key={item.number} className="flex min-h-[205px] flex-col rounded-xl border border-slate-200 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[9px] font-semibold tracking-[0.16em] text-slate-400">WORKFLOW {item.number}</span>
                    <StatusLabel>In preparation</StatusLabel>
                  </div>
                  <h3 className="mt-3 text-sm font-semibold text-slate-950">{item.title}</h3>
                  <p className="mt-2 flex-1 text-xs leading-5 text-slate-600">{item.description}</p>
                  <div className="mt-4 border-t border-slate-100 pt-3">
                    <p className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-400">{item.scope}</p>
                    <Link href={`/guidebooks/workflows/${item.slug}`} className="mt-3 inline-flex items-center gap-2 text-xs font-semibold text-slate-700 hover:text-slate-950">
                      Read workflow guide <ArrowRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>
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
              description="Understand professional responsibilities and how they relate to TTL's actual access profiles, permissions and institutional handoffs."
            />
            <div className="mt-4 grid gap-3 lg:grid-cols-2">
              {ROLE_GROUPS.map((item) => (
                <article key={item.number} className="flex min-h-[185px] flex-col rounded-xl border border-slate-200 bg-white p-5 shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[9px] font-semibold tracking-[0.16em] text-slate-400">ROLE AREA {item.number}</span>
                    <StatusLabel>In preparation</StatusLabel>
                  </div>
                  <h3 className="mt-3 text-sm font-semibold text-slate-950">{item.title}</h3>
                  <p className="mt-2 flex-1 text-xs leading-5 text-slate-600">{item.description}</p>
                  <Link href={`/guidebooks/roles/${item.slug}`} className="mt-4 inline-flex items-center gap-2 text-xs font-semibold text-slate-700 hover:text-slate-950">
                    Read role guide <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                </article>
              ))}
            </div>
          </section>
        ) : null}

        <footer className="mt-10 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-4 text-[9px] font-medium text-slate-400">
          <span>Trading Truth Layer · Public Guidebook Centre</span>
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
