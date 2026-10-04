"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { useAuth } from "../components/AuthProvider";
import { useRouter } from "next/navigation";

const featureCards = [
  {
    index: "01",
    title: "Evidence Registry",
    eyebrow: "CANONICAL EVIDENCE",
    description:
      "Canonical evidence storage for imported trading activity, normalized into a governed institutional record.",
  },
  {
    index: "02",
    title: "Trading Verification System",
    eyebrow: "TVS · VERIFICATION",
    description:
      "The canonical verification engine for claims, metrics, reports, certificates, and public verification surfaces.",
  },
  {
    index: "03",
    title: "Institutional Investigation System",
    eyebrow: "IIS · INVESTIGATION",
    description:
      "Institutional investigation infrastructure spanning governance, behavior, capital efficiency, broker integrity, execution quality, and readiness.",
  },
  {
    index: "04",
    title: "Evidence Graph",
    eyebrow: "TRACEABILITY",
    description:
      "Relationship mapping across trading evidence, claims, reports, verification artifacts, and lineage.",
  },
  {
    index: "05",
    title: "Institutional Reporting",
    eyebrow: "DISCLOSURE",
    description:
      "Allocator-grade reports, institutional investigations, governance records, claim reports, and due diligence documentation.",
  },
  {
    index: "06",
    title: "Governance & Audit Trail",
    eyebrow: "CONTROL PLANE",
    description:
      "Governed actions, canonical state transitions, auditable lineage, and cryptographically traceable institutional records.",
  },
] as const;

const trustOutputs = [
  ["Verification Certificate", "Verification artifact", "TVS"],
  ["Allocator Due-Diligence Report", "Institutional report", "REPORTING"],
  ["Institutional Investigation Report", "Investigation output", "IIS"],
  ["Institutional Claim Report", "Presentation-grade record", "CLAIM"],
  ["Evidence Bundle", "Governed evidence package", "EVIDENCE"],
  ["Public Verification Record", "Public disclosure surface", "PUBLIC"],
  ["Public Trust Profile", "External trust surface", "TRUST"],
] as const;

const principles = [
  ["Evidence-first", "Every downstream state begins from governed trading evidence."],
  ["Independent verification", "Verification surfaces are designed to be checked independently."],
  ["Governed lifecycle", "Claims move through controlled Draft, Verify, Publish, and Lock states."],
  ["Institutional intelligence", "Investigation and intelligence layers interpret canonical state without replacing its source systems."],
] as const;

function SurfaceCard({
  index,
  title,
  eyebrow,
  description,
}: {
  index: string;
  title: string;
  eyebrow: string;
  description: string;
}) {
  return (
    <article className="group relative overflow-hidden rounded-2xl border border-slate-200 bg-white p-6 transition duration-200 hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-[0_18px_50px_rgba(15,23,42,0.08)]">
      <div className="flex items-start justify-between gap-4">
        <span className="text-[10px] font-semibold tracking-[0.22em] text-slate-400">
          {eyebrow}
        </span>
        <span className="font-mono text-[11px] text-slate-400">{index}</span>
      </div>
      <h3 className="mt-7 text-lg font-semibold tracking-tight text-slate-950">
        {title}
      </h3>
      <p className="mt-3 text-sm leading-7 text-slate-600">{description}</p>
      <div className="mt-6 h-px w-12 bg-slate-200 transition-all duration-200 group-hover:w-20 group-hover:bg-slate-950" />
    </article>
  );
}

function ArchitectureMap() {
  const nodes = [
    ["Evidence", "Registry"],
    ["Claims", "UCS"],
    ["Verification", "TVS"],
    ["Investigation", "IIS"],
    ["Trust", "Public Layer"],
  ] as const;

  return (
    <div className="relative overflow-hidden rounded-3xl border border-white/10 bg-slate-950 p-5 shadow-2xl shadow-slate-950/20 sm:p-6">
      <div className="absolute inset-0 bg-[radial-gradient(circle_at_top_right,rgba(255,255,255,0.08),transparent_34%),radial-gradient(circle_at_bottom_left,rgba(59,130,246,0.12),transparent_30%)]" />
      <div className="relative">
        <div className="flex items-center justify-between">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-500">
              TTL operating architecture
            </div>
            <div className="mt-1 text-sm font-semibold text-white">
              Evidence → Verification → Intelligence → Trust
            </div>
          </div>
          <span className="rounded-full border border-emerald-400/20 bg-emerald-400/10 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.16em] text-emerald-300">
            governed
          </span>
        </div>

        <div className="mt-6 grid gap-2">
          {nodes.map(([primary, secondary], index) => (
            <div key={primary}>
              <div className="flex items-center justify-between rounded-2xl border border-white/10 bg-white/[0.04] px-4 py-3">
                <div>
                  <div className="text-sm font-semibold text-white">{primary}</div>
                  <div className="mt-0.5 text-[11px] uppercase tracking-[0.14em] text-slate-500">{secondary}</div>
                </div>
                <div className="font-mono text-[10px] text-slate-600">0{index + 1}</div>
              </div>
              {index < nodes.length - 1 ? (
                <div className="ml-7 h-4 w-px bg-slate-700" aria-hidden />
              ) : null}
            </div>
          ))}
        </div>

        <div className="mt-5 grid grid-cols-3 gap-2 border-t border-white/10 pt-5">
          <div className="rounded-xl border border-white/10 bg-white/[0.035] p-3">
            <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">Evidence</div>
            <div className="mt-1 text-sm font-semibold text-white">Canonical</div>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/[0.035] p-3">
            <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">State</div>
            <div className="mt-1 text-sm font-semibold text-white">Auditable</div>
          </div>
          <div className="rounded-xl border border-white/10 bg-white/[0.035] p-3">
            <div className="text-[10px] uppercase tracking-[0.16em] text-slate-500">Output</div>
            <div className="mt-1 text-sm font-semibold text-white">Verifiable</div>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function HomePage() {
  const { user, workspaces, loading, logout } = useAuth();
  const router = useRouter();
  const [isExploring, setIsExploring] = useState(false);

  const firstWorkspace = workspaces[0] ?? null;

  const primaryWorkspaceHref = useMemo(() => {
    if (!firstWorkspace) return null;
    return `/workspace/${firstWorkspace.workspace_id}/dashboard`;
  }, [firstWorkspace]);

  return (
    <main className="min-h-screen bg-slate-50 text-slate-950">
      <section className="border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-6 py-4 sm:px-8 lg:px-10">
          <Link href="/" className="group flex min-w-0 items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-950 text-xs font-bold text-white shadow-sm">
              TTL
            </div>
            <div className="min-w-0">
              <div className="text-sm font-semibold tracking-tight text-slate-950">Trading Truth Layer</div>
              <div className="truncate text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-400">
                Verified Trading Claims OS
              </div>
            </div>
          </Link>

          <div className="flex items-center gap-2.5">
            {loading ? (
              <div className="rounded-full border border-slate-200 px-3 py-1.5 text-xs text-slate-500">Loading workspace</div>
            ) : user ? (
              <>
                {primaryWorkspaceHref ? (
                  <Link
                    href={primaryWorkspaceHref}
                    className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800"
                  >
                    Open Workspace
                  </Link>
                ) : null}
                <button
                  type="button"
                  onClick={() => logout()}
                  className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
                >
                  Sign Out
                </button>
              </>
            ) : (
              <>
                <Link
                  href="/login"
                  className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
                >
                  Sign In
                </Link>
                <Link
                  href="/register"
                  className="rounded-xl bg-slate-950 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800"
                >
                  Get Started
                </Link>
              </>
            )}
          </div>
        </div>
      </section>

      <section className="relative overflow-hidden border-b border-slate-200 bg-white">
        <div className="absolute inset-0 bg-[radial-gradient(circle_at_80%_20%,rgba(59,130,246,0.10),transparent_26%),radial-gradient(circle_at_12%_80%,rgba(15,23,42,0.06),transparent_28%)]" />
        <div className="relative mx-auto grid max-w-7xl gap-12 px-6 py-16 sm:px-8 md:py-20 lg:grid-cols-[1.15fr_0.85fr] lg:px-10 lg:py-24">
          <div className="flex flex-col justify-center">
            <div className="inline-flex w-fit items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3.5 py-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-600">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" aria-hidden />
              Institutional trading trust infrastructure
            </div>

            <h1 className="mt-6 max-w-4xl text-4xl font-semibold tracking-[-0.035em] text-slate-950 sm:text-5xl lg:text-[3.65rem] lg:leading-[1.06]">
              Turn trading performance into governed, independently verifiable institutional trust.
            </h1>

            <p className="mt-6 max-w-3xl text-base leading-8 text-slate-600 sm:text-lg">
              Trading Truth Layer transforms trading activity into verified claims, allocator-ready due diligence, institutional investigations, governance records, and public trust surfaces built from canonical evidence.
            </p>

            <div className="mt-8 flex flex-wrap gap-3">
              {user && primaryWorkspaceHref ? (
                <Link
                  href={primaryWorkspaceHref}
                  className="rounded-xl bg-slate-950 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800"
                >
                  Enter Workspace
                </Link>
              ) : (
                <Link
                  href="/register"
                  className="rounded-xl bg-slate-950 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800"
                >
                  Create Workspace
                </Link>
              )}

              <button
                type="button"
                disabled={isExploring}
                onClick={() => {
                  setIsExploring(true);
                  router.push("/leaderboard");
                }}
                className="rounded-xl border border-slate-300 bg-white px-5 py-3 text-sm font-semibold text-slate-800 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {isExploring ? "Opening public proof…" : "Explore Public Proof"}
              </button>
            </div>

            <div className="mt-10 grid max-w-3xl grid-cols-3 gap-3 border-t border-slate-200 pt-6">
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-400">Evidence</div>
                <div className="mt-2 text-sm font-semibold text-slate-950">Canonical record</div>
              </div>
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-400">Verification</div>
                <div className="mt-2 text-sm font-semibold text-slate-950">Independent proof</div>
              </div>
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-400">Trust</div>
                <div className="mt-2 text-sm font-semibold text-slate-950">Governed output</div>
              </div>
            </div>
          </div>

          <ArchitectureMap />
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-6 py-14 sm:px-8 lg:px-10">
        <div className="flex flex-col justify-between gap-4 border-b border-slate-200 pb-6 sm:flex-row sm:items-end">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-400">Institutional outputs</div>
            <h2 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">What TTL produces</h2>
          </div>
          <p className="max-w-xl text-sm leading-6 text-slate-600">
            Canonical evidence is transformed into governed outputs that can support verification, due diligence, investigation, reporting, and public disclosure.
          </p>
        </div>

        <div className="mt-8 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {trustOutputs.map(([title, type, owner]) => (
            <div key={title} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-center justify-between gap-3">
                <span className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-400">{type}</span>
                <span className="rounded-full border border-slate-200 px-2 py-1 text-[9px] font-semibold uppercase tracking-[0.14em] text-slate-500">{owner}</span>
              </div>
              <div className="mt-6 text-sm font-semibold text-slate-950">{title}</div>
            </div>
          ))}
        </div>
      </section>

      <section className="border-y border-slate-200 bg-slate-950 text-white">
        <div className="mx-auto max-w-7xl px-6 py-14 sm:px-8 lg:px-10">
          <div className="max-w-3xl">
            <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-500">Why the architecture matters</div>
            <h2 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">
              A trust stack, not a dashboard collection.
            </h2>
            <p className="mt-4 text-sm leading-7 text-slate-400 sm:text-base">
              TTL separates canonical evidence, verification, investigation, intelligence, governance, and public disclosure so each downstream layer can consume authoritative state without silently replacing the source system.
            </p>
          </div>

          <div className="mt-9 grid gap-3 md:grid-cols-2 lg:grid-cols-4">
            {principles.map(([title, description]) => (
              <div key={title} className="rounded-2xl border border-white/10 bg-white/[0.035] p-5">
                <div className="text-sm font-semibold text-white">{title}</div>
                <div className="mt-2 text-sm leading-6 text-slate-400">{description}</div>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-6 py-14 sm:px-8 lg:px-10">
        <div className="grid gap-8 lg:grid-cols-[0.82fr_1.18fr] lg:items-start">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-400">Operating systems</div>
            <h2 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">The TTL institutional stack</h2>
            <p className="mt-4 max-w-md text-sm leading-7 text-slate-600">
              Each subsystem has a defined role in the institutional trust chain.
            </p>
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            {featureCards.map((card) => (
              <SurfaceCard key={card.title} {...card} />
            ))}
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-6 pb-16 sm:px-8 lg:px-10">
        <div className="overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-sm">
          <div className="grid gap-0 lg:grid-cols-[1fr_1.25fr]">
            <div className="border-b border-slate-200 bg-slate-100 p-7 lg:border-b-0 lg:border-r">
              <div className="text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-400">Institutional trading trust lifecycle</div>
              <h2 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950">Import → Verify → Govern → Investigate → Report → Publish → Trust</h2>
            </div>
            <div className="grid gap-3 p-7 sm:grid-cols-2">
              <div className="rounded-2xl border border-slate-200 p-4">
                <div className="text-xs font-semibold text-slate-950">Evidence</div>
                <div className="mt-2 text-sm leading-6 text-slate-600">Import trading activity into the canonical Evidence Registry.</div>
              </div>
              <div className="rounded-2xl border border-slate-200 p-4">
                <div className="text-xs font-semibold text-slate-950">Verification</div>
                <div className="mt-2 text-sm leading-6 text-slate-600">Produce canonical verification state and independently verifiable artifacts.</div>
              </div>
              <div className="rounded-2xl border border-slate-200 p-4">
                <div className="text-xs font-semibold text-slate-950">Investigation</div>
                <div className="mt-2 text-sm leading-6 text-slate-600">Evaluate institutional findings and decision context through governed investigation systems.</div>
              </div>
              <div className="rounded-2xl border border-slate-200 p-4">
                <div className="text-xs font-semibold text-slate-950">Public trust</div>
                <div className="mt-2 text-sm leading-6 text-slate-600">Publish independently verifiable trust records without exposing private trading data.</div>
              </div>
            </div>
          </div>
        </div>
      </section>
    </main>
  );
}
