"use client";

import Link from "next/link";
import { useMemo } from "react";
import { useAuth } from "../components/AuthProvider";
import LogoutButton from "../components/LogoutButton";

type IconName =
  | "network"
  | "database"
  | "claim"
  | "chart"
  | "investigate"
  | "shield"
  | "dashboard"
  | "building"
  | "users"
  | "timeline"
  | "file"
  | "arrow"
  | "check"
  | "globe"
  | "lock";

function Icon({ name, className = "h-5 w-5" }: { name: IconName; className?: string }) {
  const common = {
    className,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.7,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true as const,
  };

  switch (name) {
    case "network":
      return <svg {...common}><circle cx="12" cy="5" r="2.5"/><circle cx="5" cy="18" r="2.5"/><circle cx="19" cy="18" r="2.5"/><path d="m10.8 7.2-4.5 8.5m6.9-8.5 4.5 8.5M7.5 18h9"/></svg>;
    case "database":
      return <svg {...common}><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/><path d="M4 11c0 1.7 3.6 3 8 3s8-1.3 8-3"/></svg>;
    case "claim":
      return <svg {...common}><path d="M7 3.5h7l4 4V20a1 1 0 0 1-1 1H7a2 2 0 0 1-2-2V5.5a2 2 0 0 1 2-2Z"/><path d="M14 3.5v4h4M8.5 13h7M8.5 16.5h4"/><path d="m8.5 9.5 1.2 1.2 2.1-2.1"/></svg>;
    case "chart":
      return <svg {...common}><path d="M4 20V4M4 20h17"/><path d="m7 15 4-4 3 2 5-7"/><path d="M16 6h3v3"/></svg>;
    case "investigate":
      return <svg {...common}><circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 5 5M8 10.5h5M10.5 8v5"/></svg>;
    case "shield":
      return <svg {...common}><path d="M12 3 20 6v5.5c0 4.8-3.1 7.9-8 9.5-4.9-1.6-8-4.7-8-9.5V6l8-3Z"/><path d="m8.5 12 2.3 2.3 4.8-5"/></svg>;
    case "dashboard":
      return <svg {...common}><rect x="3.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.5"/></svg>;
    case "building":
      return <svg {...common}><path d="M4 21V5l8-2v18M12 9h8v12M2.5 21h19"/><path d="M7 7h2M7 11h2M7 15h2M15 12h2M15 16h2"/></svg>;
    case "users":
      return <svg {...common}><circle cx="9" cy="8" r="3"/><path d="M3.5 20v-1.2A5.5 5.5 0 0 1 9 13.3a5.5 5.5 0 0 1 5.5 5.5V20M16 5.5a3 3 0 0 1 0 5.8M17 14a4.5 4.5 0 0 1 3.5 4.4V20"/></svg>;
    case "timeline":
      return <svg {...common}><path d="M4 5h16M4 12h16M4 19h16"/><circle cx="8" cy="5" r="2" fill="currentColor" stroke="none"/><circle cx="15" cy="12" r="2" fill="currentColor" stroke="none"/><circle cx="10" cy="19" r="2" fill="currentColor" stroke="none"/></svg>;
    case "file":
      return <svg {...common}><path d="M7 3.5h7l4 4V20a1 1 0 0 1-1 1H7a2 2 0 0 1-2-2V5.5a2 2 0 0 1 2-2Z"/><path d="M14 3.5v4h4M8.5 12h7M8.5 15.5h7"/></svg>;
    case "arrow":
      return <svg {...common}><path d="M5 12h14M13 6l6 6-6 6"/></svg>;
    case "check":
      return <svg {...common}><path d="m5 12 4.2 4.2L19 6.5"/></svg>;
    case "globe":
      return <svg {...common}><circle cx="12" cy="12" r="9"/><path d="M3.5 12h17M12 3c2.5 2.5 3.5 5.5 3.5 9s-1 6.5-3.5 9c-2.5-2.5-3.5-5.5-3.5-9S9.5 5.5 12 3Z"/></svg>;
    case "lock":
      return <svg {...common}><rect x="4.5" y="10" width="15" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/></svg>;
  }
}

const capabilityCards: Array<{
  number: string;
  title: string;
  description: string;
  systems: string;
  icon: IconName;
}> = [
  {
    number: "01",
    title: "Institutional connectivity",
    description:
      "Bring information into governed workflows through supported source integrations, acquisition processes and external evidence participation.",
    systems: "Evidence Acquisition · Institutional Evidence Connectivity (IEC) · IEAN participation",
    icon: "network",
  },
  {
    number: "02",
    title: "Evidence governance",
    description:
      "Establish evidence identity, source context, provenance, relationships, versions and integrity references across the records used by an institution.",
    systems: "Evidence Registry",
    icon: "database",
  },
  {
    number: "03",
    title: "Claims and verification",
    description:
      "Define what is being asserted, preserve its scope and connect the claim to the evidence and canonical verification process that apply to it.",
    systems: "Claim Operations · Trading Verification System",
    icon: "claim",
  },
  {
    number: "04",
    title: "Market and institutional intelligence",
    description:
      "Examine financial activity alongside relevant market conditions and governed assessments of institutional states, coverage and change.",
    systems: "Market Environment · Trust Intelligence",
    icon: "chart",
  },
  {
    number: "05",
    title: "Institutional investigation",
    description:
      "Structure the examination of discrepancies, evidence gaps, anomalies and unresolved questions, with traceable findings and conclusions.",
    systems: "Institutional Investigation Centre (IIS)",
    icon: "investigate",
  },
  {
    number: "06",
    title: "External transparency and control",
    description:
      "Present authorized profiles, claims and reports while governing workspace identities, permissions, external participation and disclosure.",
    systems: "Public Trust Layer · Administration",
    icon: "shield",
  },
];

const domainGroups = [
  {
    label: "EVIDENCE FOUNDATION",
    description: "Connect supported sources and establish the records used downstream.",
    domains: [
      {
        number: "01",
        name: "Evidence Acquisition",
        description: "Acquire supported institutional information through controlled source and participant workflows.",
        icon: "network" as IconName,
      },
      {
        number: "02",
        name: "Evidence Registry",
        description: "Maintain canonical evidence identity, provenance, relationships, versions and integrity context.",
        icon: "database" as IconName,
      },
    ],
  },
  {
    label: "CLAIMS AND CONTEXT",
    description: "Define institutional representations and examine them in the context in which they occurred.",
    domains: [
      {
        number: "03",
        name: "Claim Operations",
        description: "Define claim subjects, scope, requirements, evidence relationships and governed lifecycle transitions.",
        icon: "claim" as IconName,
      },
      {
        number: "04",
        name: "Market Environment",
        description: "Provide traceable external market and economic context for historical financial activity.",
        icon: "chart" as IconName,
      },
    ],
  },
  {
    label: "INTELLIGENCE AND INVESTIGATION",
    description: "Assess institutional conditions and investigate matters that require deeper examination.",
    domains: [
      {
        number: "05",
        name: "Trust Intelligence",
        description: "Assess institutional conditions across twelve pillars, with dimension states, evidence coverage, confidence and historical change.",
        icon: "shield" as IconName,
      },
      {
        number: "06",
        name: "Institutional Investigation Centre (IIS)",
        description: "Provide a governed framework for examining unresolved questions, evidence discrepancies and material institutional matters.",
        icon: "investigate" as IconName,
      },
    ],
  },
  {
    label: "EXTERNAL TRUST AND CONTROL",
    description: "Publish authorized information and govern the people and permissions behind institutional operations.",
    domains: [
      {
        number: "07",
        name: "Public Trust Layer",
        description: "Present authorized institution and strategy profiles, claims, verification context and disclosure artifacts.",
        icon: "globe" as IconName,
      },
      {
        number: "08",
        name: "Administration",
        description: "Govern workspace identity, domain-aware permissions, external participation, billing and configuration.",
        icon: "users" as IconName,
      },
    ],
  },
  {
    label: "CROSS-DOMAIN VISIBILITY",
    description: "Provide an operational view without replacing the domains that own the underlying information.",
    domains: [
      {
        number: "09",
        name: "Dashboard",
        description: "Bring relevant workspace activity, domain states and items requiring attention into one overview.",
        icon: "dashboard" as IconName,
      },
    ],
  },
];

const audiences = [
  {
    title: "Fund and asset managers",
    description:
      "Organize supporting evidence, define financial representations and prepare authorized information for investor and institutional review.",
    icon: "building" as IconName,
  },
  {
    title: "Allocators and institutional investors",
    description:
      "Examine external manager representations, inspect supporting evidence and identify limitations or unresolved matters.",
    icon: "chart" as IconName,
  },
  {
    title: "Financial institutions and investment organizations",
    description:
      "Coordinate evidence, claims, review and governance across investment, operations, risk and oversight functions.",
    icon: "dashboard" as IconName,
  },
  {
    title: "Proprietary trading firms and teams",
    description:
      "Structure trading records and supporting information for internal governance and appropriate external evaluation.",
    icon: "users" as IconName,
  },
  {
    title: "Professional, independent and retail traders",
    description:
      "Explore supported ways to establish, examine and communicate a defined trading record with appropriate evidence and disclosure.",
    icon: "timeline" as IconName,
  },
  {
    title: "Institutional reviewers and service providers",
    description:
      "Participate in authorized evidence, review and diligence workflows across the financial ecosystem.",
    icon: "file" as IconName,
  },
];

const workflowSteps = [
  {
    number: "01",
    title: "Connect and acquire",
    description:
      "Obtain supported financial and institutional information through source integrations and governed acquisition requests.",
  },
  {
    number: "02",
    title: "Establish canonical evidence",
    description:
      "Register records with their identity, provenance, versions, integrity references and relationships.",
  },
  {
    number: "03",
    title: "Define the claim and its scope",
    description:
      "Establish the subject, period, methodology, inclusions, exclusions and evidence requirements of the representation.",
  },
  {
    number: "04",
    title: "Verify the defined claim",
    description:
      "Apply the canonical Trading Verification System (TVS) to the applicable claim scope and evidence snapshot.",
  },
  {
    number: "05",
    title: "Assess context and institutional state",
    description:
      "Examine relevant market observations, institutional assessments, historical states and stated limitations.",
  },
  {
    number: "06",
    title: "Investigate unresolved matters",
    description:
      "Where required, examine discrepancies and unanswered questions through governed, evidence-linked investigative workflows.",
  },
  {
    number: "07",
    title: "Publish authorized outputs",
    description:
      "Present approved, appropriately scoped verification records, reports, evidence packages and institutional disclosures.",
  },
];

const outputs = [
  {
    type: "VERIFICATION ARTIFACT",
    title: "Verification Certificate",
    description: "A claim-specific artifact presenting defined scope and the applicable canonical verification context.",
    icon: "shield" as IconName,
  },
  {
    type: "INSTITUTIONAL REPORT",
    title: "Allocator Due-Diligence Report",
    description: "Structured information to support examination of an investment manager and its representations.",
    icon: "file" as IconName,
  },
  {
    type: "INVESTIGATION OUTPUT",
    title: "Institutional Investigation Report",
    description: "Approved investigative findings, conclusions and relevant supporting context.",
    icon: "investigate" as IconName,
  },
  {
    type: "CLAIM PRESENTATION",
    title: "Institutional Claim Report",
    description: "A presentation of a defined institutional claim and its supporting verification context.",
    icon: "claim" as IconName,
  },
  {
    type: "EVIDENCE PACKAGE",
    title: "Evidence Bundle",
    description: "A governed collection of permitted supporting records and related artifacts.",
    icon: "database" as IconName,
  },
  {
    type: "PUBLIC DISCLOSURE",
    title: "Public Verification Record",
    description: "An external view of an authorized claim-specific verification record.",
    icon: "globe" as IconName,
  },
  {
    type: "EXTERNAL TRUST PROFILE",
    title: "Public Trust Profile",
    description: "An audience-appropriate presentation of authorized institutional and strategy information.",
    icon: "building" as IconName,
  },
];

const principles = [
  {
    title: "Evidence-first",
    description: "Downstream representations and assessments remain connected to governed source evidence.",
  },
  {
    title: "Canonical ownership",
    description: "Each domain retains authority over its records, calculations, assessments and workflow states.",
  },
  {
    title: "Explicit claim scope",
    description: "The subject, period, methodology and boundaries of a representation remain visible.",
  },
  {
    title: "Temporal traceability",
    description: "Relevant event, observation, acquisition, assessment and publication histories remain distinguishable.",
  },
  {
    title: "Governed investigation",
    description: "Discrepancies and unresolved matters are examined through controlled, evidence-linked processes.",
  },
  {
    title: "Authorized disclosure",
    description: "External presentation respects permissions, source restrictions, scope and publication approval.",
  },
];

function Eyebrow({ children, light = false }: { children: React.ReactNode; light?: boolean }) {
  return (
    <div className={`text-[10px] font-bold uppercase tracking-[0.22em] ${light ? "text-blue-300" : "text-blue-700"}`}>
      {children}
    </div>
  );
}

function SectionHeading({
  eyebrow,
  title,
  description,
  light = false,
}: {
  eyebrow: string;
  title: string;
  description?: string;
  light?: boolean;
}) {
  return (
    <div className="max-w-3xl">
      <Eyebrow light={light}>{eyebrow}</Eyebrow>
      <h2 className={`mt-3 text-3xl font-semibold tracking-[-0.035em] sm:text-4xl ${light ? "text-white" : "text-slate-950"}`}>
        {title}
      </h2>
      {description ? (
        <p className={`mt-4 text-sm leading-7 sm:text-base ${light ? "text-slate-300" : "text-slate-600"}`}>
          {description}
        </p>
      ) : null}
    </div>
  );
}

function ArchitectureVisual() {
  const sources = ["Brokers", "Administrators", "Trading platforms", "External providers"];
  const stages = [
    ["Evidence", "Canonical records", "Register"],
    ["Claims", "Defined scope", "Define"],
    ["Verification", "Claim-specific TVS result", "Verify"],
    ["Context and intelligence", "Market conditions and assessed states", "Assess"],
    ["Investigation", "Governed findings", "Examine"],
    ["Trust", "Authorized external outputs", "Disclose"],
  ] as const;

  return (
    <div className="relative isolate overflow-hidden rounded-[2rem] border border-slate-800 bg-[#030A1C] p-5 text-white shadow-[0_35px_100px_rgba(2,6,23,0.28)] sm:p-7">
      <div className="pointer-events-none absolute inset-0 -z-10 bg-[radial-gradient(circle_at_82%_12%,rgba(14,165,233,0.22),transparent_30%),radial-gradient(circle_at_10%_85%,rgba(37,99,235,0.18),transparent_32%)]" />
      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="text-[10px] font-bold uppercase tracking-[0.22em] text-blue-300">TTL operating architecture</div>
          <div className="mt-2 text-lg font-semibold tracking-tight sm:text-xl">From information to inspectable trust</div>
        </div>
        <span className="rounded-full border border-blue-300/30 bg-blue-300/10 px-3 py-1.5 text-[9px] font-bold uppercase tracking-[0.16em] text-blue-200">
          Interconnected
        </span>
      </div>

      <div className="mt-7">
        <div className="text-[9px] font-bold uppercase tracking-[0.2em] text-slate-500">Supported information sources</div>
        <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
          {sources.map((source) => (
            <div key={source} className="rounded-xl border border-white/10 bg-white/[0.045] px-3 py-3 text-center text-[11px] font-medium text-slate-300">
              {source}
            </div>
          ))}
        </div>
      </div>

      <div className="my-5 flex items-center gap-3">
        <div className="h-px flex-1 bg-gradient-to-r from-transparent via-blue-400/60 to-blue-400/20" />
        <span className="text-[9px] font-bold uppercase tracking-[0.18em] text-blue-300">Governed information flow</span>
        <div className="h-px flex-1 bg-gradient-to-l from-transparent via-blue-400/60 to-blue-400/20" />
      </div>

      <div className="space-y-2">
        {stages.map(([title, subtitle, action], index) => (
          <div key={title}>
            <div className="flex items-center justify-between gap-3 rounded-2xl border border-white/10 bg-slate-900/75 px-4 py-3.5 transition hover:border-blue-400/40 hover:bg-slate-900">
              <div className="flex min-w-0 items-center gap-3">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-blue-400/25 bg-blue-400/10 font-mono text-[10px] text-blue-200">0{index + 1}</span>
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-white">{title}</div>
                  <div className="mt-0.5 text-[10px] uppercase tracking-[0.14em] text-slate-500">{subtitle}</div>
                </div>
              </div>
              <span className="hidden text-[9px] font-semibold uppercase tracking-[0.15em] text-slate-500 sm:block">
                {action}
              </span>
            </div>
            {index < stages.length - 1 ? <div className="ml-8 h-3 w-px bg-gradient-to-b from-blue-400/60 to-slate-700" /> : null}
          </div>
        ))}
      </div>

      <div className="mt-6 grid grid-cols-3 gap-2 border-t border-white/10 pt-5">
        {["Traceable", "Governed", "Versioned"].map((item) => (
          <div key={item} className="rounded-xl bg-white/[0.04] px-2 py-3 text-center text-[10px] font-semibold uppercase tracking-[0.13em] text-slate-300">
            <span className="mx-auto mb-2 flex h-6 w-6 items-center justify-center rounded-full bg-blue-400/10 text-blue-300"><Icon name="check" className="h-3.5 w-3.5"/></span>
            {item}
          </div>
        ))}
      </div>
      <p className="mt-4 text-[10px] leading-5 text-slate-500">Conceptual view of the TTL architecture, not a live status indicator. Available workflows and outputs depend on released capabilities, supported integrations and authorization.</p>
    </div>
  );
}

function ValueCard({
  number,
  title,
  description,
  systems,
  icon,
}: (typeof capabilityCards)[number]) {
  return (
    <article className="group rounded-2xl border border-slate-200 bg-white p-6 shadow-[0_4px_20px_rgba(15,23,42,0.025)] transition duration-200 hover:-translate-y-1 hover:border-blue-200 hover:shadow-[0_18px_45px_rgba(15,23,42,0.08)]">
      <div className="flex items-start justify-between gap-4">
        <span className="flex h-11 w-11 items-center justify-center rounded-xl border border-blue-100 bg-blue-50 text-blue-700 transition group-hover:bg-blue-700 group-hover:text-white">
          <Icon name={icon} className="h-5 w-5" />
        </span>
        <span className="font-mono text-[11px] text-slate-400">{number}</span>
      </div>
      <h3 className="mt-6 text-lg font-semibold tracking-tight text-slate-950">{title}</h3>
      <p className="mt-3 text-sm leading-7 text-slate-600">{description}</p>
      <div className="mt-5 border-t border-slate-100 pt-4 text-[10px] font-semibold uppercase leading-5 tracking-[0.12em] text-slate-400">{systems}</div>
    </article>
  );
}

export default function HomePage() {
  const { user, workspaces, loading } = useAuth();
  const primaryWorkspaceHref = useMemo(() => {
    if (workspaces.length === 1) return `/workspace/${workspaces[0].workspace_id}/dashboard`;
    if (workspaces.length > 1) return "/workspaces/select";
    return null;
  }, [workspaces]);

  const primaryAction = primaryWorkspaceHref
    ? { href: primaryWorkspaceHref, label: workspaces.length > 1 ? "Choose Workspace" : "Open Workspace" }
    : user
      ? { href: "mailto:support@tradingtruthlayer.com?subject=TTL%20Workspace%20Access", label: "Contact TTL" }
      : { href: "/register", label: "Get Started" };

  return (
    <main className="overflow-hidden bg-white text-slate-950">
      {/* Public navigation */}
      <header className="sticky top-0 z-40 border-b border-slate-200/80 bg-white/95 backdrop-blur-xl">
        <div className="mx-auto flex max-w-[1440px] items-center justify-between gap-4 px-5 py-3.5 sm:px-8 lg:px-10">
          <Link href="/" className="flex min-w-0 items-center gap-3" aria-label="Trading Truth Layer home">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#020817] text-[11px] font-extrabold tracking-[0.18em] text-white shadow-sm ring-1 ring-blue-500/30">TTL</span>
            <span className="min-w-0">
              <span className="block text-sm font-bold tracking-tight text-slate-950">Trading Truth Layer</span>
              <span className="mt-0.5 block truncate text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">Institutional evidence · verification · trust</span>
            </span>
          </Link>

          <nav aria-label="Main navigation" className="hidden items-center gap-7 lg:flex">
            <Link href="/how-it-works" className="text-sm font-medium text-slate-600 transition hover:text-blue-700">How It Works</Link>
            <Link href="/founder/edward-emmanuely" className="text-sm font-medium text-slate-600 transition hover:text-blue-700">Founder</Link>
            <Link href="#architecture" className="text-sm font-medium text-slate-600 transition hover:text-blue-700">Architecture</Link>
            <Link href="/guidebooks" className="text-sm font-medium text-slate-600 transition hover:text-blue-700">Guidebooks</Link>
            <Link href="/pricing" className="text-sm font-medium text-slate-600 transition hover:text-blue-700">Pricing</Link>
            <Link href="/leaderboard" className="text-sm font-medium text-slate-600 transition hover:text-blue-700">Public Verification</Link>
          </nav>

          <div className="flex shrink-0 items-center gap-2">
            {loading ? (
              <span className="hidden rounded-full border border-slate-200 px-3 py-2 text-xs text-slate-500 sm:inline-flex">Loading account…</span>
            ) : user ? (
              <>
                {primaryWorkspaceHref ? (
                  <Link href={primaryWorkspaceHref} className="rounded-xl bg-slate-950 px-3.5 py-2.5 text-xs font-semibold text-white transition hover:bg-blue-800 sm:px-4 sm:text-sm">{workspaces.length > 1 ? "Choose Workspace" : "Open Workspace"}</Link>
                ) : (
                  <Link href={primaryAction.href} className="rounded-xl bg-slate-950 px-3.5 py-2.5 text-xs font-semibold text-white transition hover:bg-blue-800 sm:px-4 sm:text-sm">{primaryAction.label}</Link>
                )}
                <LogoutButton label="Sign Out" className="rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 sm:px-4 sm:text-sm" />
              </>
            ) : (
              <>
                <Link href="/login" className="hidden rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 sm:inline-flex">Sign In</Link>
                <Link href="/register" className="rounded-xl bg-slate-950 px-3.5 py-2.5 text-xs font-semibold text-white shadow-sm transition hover:bg-blue-800 sm:px-4 sm:text-sm">Get Started</Link>
              </>
            )}
          </div>
        </div>
        <div className="border-t border-slate-100 lg:hidden">
          <nav aria-label="Mobile navigation" className="mx-auto flex max-w-[1440px] gap-5 overflow-x-auto px-5 py-2.5 text-xs font-medium text-slate-600 sm:px-8">
            <Link href="/how-it-works" className="whitespace-nowrap hover:text-blue-700">How It Works</Link>
            <Link href="/founder/edward-emmanuely" className="whitespace-nowrap hover:text-blue-700">Founder</Link>
            <Link href="#architecture" className="whitespace-nowrap hover:text-blue-700">Architecture</Link>
            <Link href="/guidebooks" className="whitespace-nowrap hover:text-blue-700">Guidebooks</Link>
            <Link href="/pricing" className="whitespace-nowrap hover:text-blue-700">Pricing</Link>
            <Link href="/leaderboard" className="whitespace-nowrap hover:text-blue-700">Public Verification</Link>
          </nav>
        </div>
      </header>

      {/* Hero */}
      <section className="relative isolate border-b border-slate-200 bg-[#F8FAFD]">
        <div aria-hidden="true" className="pointer-events-none absolute inset-0 -z-10 bg-[radial-gradient(circle_at_75%_18%,rgba(59,130,246,0.13),transparent_28%),radial-gradient(circle_at_8%_85%,rgba(14,165,233,0.08),transparent_26%)]" />
        <div className="mx-auto grid max-w-[1440px] gap-12 px-5 py-16 sm:px-8 sm:py-20 lg:grid-cols-[1.02fr_0.98fr] lg:items-center lg:px-10 lg:py-24">
          <div className="flex flex-col justify-center">
            <div className="inline-flex w-fit items-center gap-2 rounded-full border border-blue-100 bg-white px-3.5 py-2 text-[9px] font-bold uppercase tracking-[0.2em] text-blue-800 shadow-sm">
              <span className="h-1.5 w-1.5 rounded-full bg-blue-600" aria-hidden="true" />
              Institutional evidence, verification & trust infrastructure
            </div>
            <h1 className="mt-7 max-w-3xl text-[2.55rem] font-semibold leading-[1.06] tracking-[-0.055em] text-[#071126] sm:text-5xl lg:text-[3.8rem]">
              From fragmented institutional information to <span className="bg-gradient-to-r from-blue-700 via-blue-600 to-cyan-500 bg-clip-text text-transparent">governed evidence, intelligence and verifiable trust.</span>
            </h1>
            <p className="mt-6 max-w-2xl text-base leading-8 text-slate-600 sm:text-lg">
              Trading Truth Layer connects supported institutional sources and information to traceable evidence, governed claims, market context, institutional assessments, investigations and authorized external verification.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link href={primaryAction.href} className="inline-flex items-center gap-2 rounded-xl bg-[#06132D] px-5 py-3.5 text-sm font-semibold text-white shadow-lg shadow-blue-950/10 transition hover:-translate-y-0.5 hover:bg-blue-800">
                {primaryAction.label}<Icon name="arrow" className="h-4 w-4" />
              </Link>
              <Link href="/how-it-works" className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-3.5 text-sm font-semibold text-slate-800 transition hover:border-blue-300 hover:bg-blue-50">
                Explore How TTL Works
              </Link>
            </div>
            <div className="mt-10 grid max-w-2xl grid-cols-3 gap-4 border-t border-slate-200 pt-6">
              <div><div className="text-[9px] font-bold uppercase tracking-[0.17em] text-slate-400">Foundation</div><div className="mt-2 text-sm font-semibold text-slate-900">Canonical evidence</div></div>
              <div><div className="text-[9px] font-bold uppercase tracking-[0.17em] text-slate-400">Assessment</div><div className="mt-2 text-sm font-semibold text-slate-900">Governed state</div></div>
              <div><div className="text-[9px] font-bold uppercase tracking-[0.17em] text-slate-400">External view</div><div className="mt-2 text-sm font-semibold text-slate-900">Authorized proof</div></div>
            </div>
          </div>
          <ArchitectureVisual />
        </div>
      </section>

      {/* Institutional problem */}
      <section className="mx-auto max-w-[1440px] px-5 py-20 sm:px-8 lg:px-10 lg:py-24">
        <SectionHeading
          eyebrow="THE INSTITUTIONAL CHALLENGE"
          title="Information is available. Establishing what it demonstrates is harder."
          description="Financial and institutional information is distributed across systems, providers and reporting processes. Collecting records is only the beginning of a defensible assessment."
        />
        <div className="mt-10 grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
          {[
            ["Fragmented information", "Records originate across brokers, administrators, custodians, trading platforms and internal systems.", "network" as IconName],
            ["Uncertain provenance", "Source, version, reporting period and relationship to a representation may be difficult to establish.", "database" as IconName],
            ["Ambiguous claims", "Reported figures may lack clear scope, consistent methodology or sufficient supporting information.", "claim" as IconName],
            ["Missing historical context", "Performance alone does not explain the market conditions, activity and events surrounding an outcome.", "chart" as IconName],
            ["Unresolved discrepancies", "Identifying a gap does not explain its origin, materiality, implications or resolution.", "investigate" as IconName],
          ].map(([title, description, icon]) => (
            <article key={title as string} className="rounded-2xl border border-slate-200 bg-white p-5">
              <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-100 text-slate-700"><Icon name={icon as IconName}/></span>
              <h3 className="mt-5 text-base font-semibold text-slate-950">{title as string}</h3>
              <p className="mt-2 text-sm leading-6 text-slate-600">{description as string}</p>
            </article>
          ))}
        </div>
      </section>

      {/* Capabilities */}
      <section className="border-y border-slate-200 bg-slate-50">
        <div className="mx-auto max-w-[1440px] px-5 py-20 sm:px-8 lg:px-10 lg:py-24">
          <SectionHeading
            eyebrow="WHAT TTL ENABLES"
            title="One interconnected infrastructure. Six institutional capabilities."
            description="TTL connects evidence, claims, context, assessment, investigation and external disclosure so that each capability can use governed information from the systems responsible for it."
          />
          <div className="mt-10 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {capabilityCards.map((card) => <ValueCard key={card.number} {...card}/>) }
          </div>
        </div>
      </section>

      {/* Nine-domain architecture */}
      <section id="architecture" className="scroll-mt-28 mx-auto max-w-[1440px] px-5 py-20 sm:px-8 lg:px-10 lg:py-24">
        <div className="flex flex-col justify-between gap-5 border-b border-slate-200 pb-7 lg:flex-row lg:items-end">
          <SectionHeading
            eyebrow="THE TTL INSTITUTIONAL ARCHITECTURE"
            title="A defined role for each domain. Connected institutional outcomes."
            description="Nine interconnected domains operate around clear ownership boundaries. Each contributes to the wider evidence-to-trust workflow without replacing the canonical responsibilities of another domain."
          />
          <Link href="/how-it-works" className="inline-flex w-fit shrink-0 items-center gap-2 text-sm font-semibold text-blue-800 transition hover:text-blue-600">
            Explore the architecture <Icon name="arrow" className="h-4 w-4"/>
          </Link>
        </div>
        <div className="mt-10 space-y-10">
          {domainGroups.map((group) => (
            <div key={group.label}>
              <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
                <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-blue-700">{group.label}</div>
                <p className="max-w-2xl text-xs leading-5 text-slate-500">{group.description}</p>
              </div>
              <div className={`mt-4 grid gap-3 ${group.domains.length === 1 ? "lg:grid-cols-2" : "md:grid-cols-2"}`}>
                {group.domains.map((domain) => (
                  <article key={domain.number} className="group flex gap-4 rounded-2xl border border-slate-200 bg-white p-5 transition hover:border-blue-200 hover:shadow-lg hover:shadow-slate-900/5 sm:p-6">
                    <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-blue-100 bg-blue-50 text-blue-700"><Icon name={domain.icon}/></span>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-3">
                        <h3 className="text-base font-semibold text-slate-950">{domain.name}</h3>
                        <span className="font-mono text-[10px] text-slate-400">{domain.number}</span>
                      </div>
                      <p className="mt-2 text-sm leading-6 text-slate-600">{domain.description}</p>
                    </div>
                  </article>
                ))}
              </div>
            </div>
          ))}
        </div>
        <p className="mt-8 rounded-xl border border-blue-100 bg-blue-50/70 px-4 py-3 text-xs leading-6 text-blue-950">
          The Dashboard provides cross-domain visibility. Canonical records, calculations, assessments, investigations and publication states remain owned by their respective systems. Domain capabilities are released progressively; this overview describes architectural responsibilities and does not imply that every V2 capability is enabled in every workspace.
        </p>
      </section>

      {/* Audience */}
      <section className="bg-[#06132D] text-white">
        <div className="mx-auto max-w-[1440px] px-5 py-20 sm:px-8 lg:px-10 lg:py-24">
          <SectionHeading
            light
            eyebrow="WHO TTL IS DESIGNED TO SERVE"
            title="Different participants. Different decisions. A shared evidence foundation."
            description="TTL is designed for participants across the financial and trading ecosystem. The value depends on each user's responsibilities, access rights and the capabilities available to their organization."
          />
          <div className="mt-10 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {audiences.map((audience, index) => (
              <article key={audience.title} className="rounded-2xl border border-white/10 bg-white/[0.045] p-6 transition hover:border-blue-300/40 hover:bg-white/[0.075]">
                <div className="flex items-center justify-between">
                  <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-400/10 text-blue-200"><Icon name={audience.icon}/></span>
                  <span className="font-mono text-[10px] text-slate-500">0{index + 1}</span>
                </div>
                <h3 className="mt-5 text-base font-semibold text-white">{audience.title}</h3>
                <p className="mt-2 text-sm leading-7 text-slate-300">{audience.description}</p>
              </article>
            ))}
          </div>
          <p className="mt-6 max-w-4xl text-xs leading-6 text-slate-400">
            Specific integrations, profile types, verification workflows and disclosure options depend on supported sources, released capabilities, customer configuration and applicable authorization. TTL does not provide investment advice or guarantee investment outcomes.
          </p>
        </div>
      </section>

      {/* How it works */}
      <section className="mx-auto max-w-[1440px] px-5 py-20 sm:px-8 lg:px-10 lg:py-24">
        <SectionHeading
          eyebrow="HOW THE INFRASTRUCTURE OPERATES"
          title="From institutional information to authorized external trust."
          description="A connected set of governed workflows. The sequence can vary by claim, subject and investigation; the underlying ownership and approval boundaries remain explicit."
        />
        <div className="mt-10 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {workflowSteps.map((step) => (
            <article key={step.number} className="relative rounded-2xl border border-slate-200 bg-white p-6">
              <span className="font-mono text-xs font-semibold tracking-[0.12em] text-blue-700">STEP {step.number}</span>
              <h3 className="mt-4 text-lg font-semibold text-slate-950">{step.title}</h3>
              <p className="mt-2 text-sm leading-7 text-slate-600">{step.description}</p>
            </article>
          ))}
        </div>
        <div className="mt-8">
          <Link href="/how-it-works" className="inline-flex items-center gap-2 rounded-xl border border-slate-300 px-5 py-3 text-sm font-semibold text-slate-800 transition hover:border-blue-300 hover:bg-blue-50">Read the detailed operating model <Icon name="arrow" className="h-4 w-4"/></Link>
        </div>
      </section>

      {/* Outputs */}
      <section className="border-y border-slate-200 bg-slate-50">
        <div className="mx-auto max-w-[1440px] px-5 py-20 sm:px-8 lg:px-10 lg:py-24">
          <SectionHeading
            eyebrow="INSTITUTIONAL OUTPUTS"
            title="What the governed workflows can produce."
            description="Depending on enabled capabilities, claim scope and disclosure authorization, TTL can generate or present structured institutional records and artifacts for review, verification and distribution."
          />
          <div className="mt-10 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {outputs.map((output) => (
              <article key={output.title} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-50 text-blue-700"><Icon name={output.icon}/></span>
                <div className="mt-5 text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">{output.type}</div>
                <h3 className="mt-2 text-sm font-semibold text-slate-950">{output.title}</h3>
                <p className="mt-2 text-xs leading-6 text-slate-600">{output.description}</p>
              </article>
            ))}
          </div>
          <p className="mt-6 max-w-5xl text-xs leading-6 text-slate-500">
            Verification is limited to the identified claim, subject, period, methodology, evidence scope and recorded result. A claim-specific verification artifact or public profile is not a blanket endorsement of an institution, manager, fund or investment offering.
          </p>
        </div>
      </section>

      {/* Historical intelligence */}
      <section className="mx-auto max-w-[1440px] px-5 py-20 sm:px-8 lg:px-10 lg:py-24">
        <div className="grid gap-10 lg:grid-cols-[0.82fr_1.18fr] lg:items-start">
          <div>
            <Eyebrow>HISTORICAL CONTEXT AND DEEPER EXAMINATION</Eyebrow>
            <h2 className="mt-3 text-3xl font-semibold tracking-[-0.035em] text-slate-950 sm:text-4xl">A reported outcome is only part of the story.</h2>
            <p className="mt-4 text-sm leading-7 text-slate-600 sm:text-base">
              Understanding financial activity may require examining the conditions before an event, what occurred during it, how the strategy or institution responded and what followed. TTL&apos;s architecture is designed to connect these perspectives to their relevant evidence and limitations.
            </p>
            <Link href="/how-it-works" className="mt-6 inline-flex items-center gap-2 text-sm font-semibold text-blue-800 hover:text-blue-600">Understand the historical workflow <Icon name="arrow" className="h-4 w-4"/></Link>
          </div>
          <div className="space-y-3">
            {[
              ["Historical state and strategy response", "Examine market-state history, strategy performance, drawdown, recovery, material events and evidence coverage on a shared timeline.", "timeline" as IconName],
              ["Track record and stress-period analysis", "Examine defined periods before, during and after adverse events, including exposure, capital movements, recovery and evidence limitations.", "chart" as IconName],
              ["Institutional investigation", "Move from identifying a discrepancy to examining its origin, scope, materiality, supporting evidence and approved conclusions.", "investigate" as IconName],
            ].map(([title, description, icon]) => (
              <article key={title as string} className="flex gap-4 rounded-2xl border border-slate-200 bg-white p-5 sm:p-6">
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-slate-950 text-blue-200"><Icon name={icon as IconName}/></span>
                <div><h3 className="text-base font-semibold text-slate-950">{title as string}</h3><p className="mt-2 text-sm leading-7 text-slate-600">{description as string}</p></div>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* Differentiation */}
      <section className="bg-[#030A1C] text-white">
        <div className="mx-auto max-w-[1440px] px-5 py-20 sm:px-8 lg:px-10 lg:py-24">
          <SectionHeading
            light
            eyebrow="WHY THE ARCHITECTURE MATTERS"
            title="A trust infrastructure stack, not a dashboard collection."
            description="TTL is designed to connect existing institutional systems and preserve the authority of the domains that own evidence, claims, calculations, assessments and investigations."
          />
          <div className="mt-10 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {principles.map((principle, index) => (
              <article key={principle.title} className="rounded-2xl border border-white/10 bg-white/[0.04] p-5">
                <div className="flex items-center justify-between"><span className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-400/10 text-blue-200"><Icon name="check" className="h-4 w-4"/></span><span className="font-mono text-[10px] text-slate-600">0{index + 1}</span></div>
                <h3 className="mt-5 text-sm font-semibold text-white">{principle.title}</h3>
                <p className="mt-2 text-sm leading-6 text-slate-400">{principle.description}</p>
              </article>
            ))}
          </div>
          <div className="mt-9 rounded-2xl border border-blue-300/20 bg-blue-300/[0.07] p-5 sm:p-6">
            <div className="flex items-start gap-3"><Icon name="lock" className="mt-0.5 h-5 w-5 shrink-0 text-blue-200"/><p className="text-sm leading-7 text-slate-200"><strong className="text-white">Designed to complement existing systems.</strong> TTL does not replace brokerage, custody, fund administration, investment management or the professional judgment of authorized decision-makers.</p></div>
          </div>
        </div>
      </section>

      {/* Conversion CTA */}
      <section className="relative isolate overflow-hidden bg-white">
        <div aria-hidden="true" className="pointer-events-none absolute inset-0 -z-10 bg-[radial-gradient(circle_at_50%_100%,rgba(37,99,235,0.12),transparent_48%)]"/>
        <div className="mx-auto max-w-5xl px-5 py-20 text-center sm:px-8 lg:py-24">
          <Eyebrow>EXPLORE TRADING TRUTH LAYER</Eyebrow>
          <h2 className="mt-4 text-3xl font-semibold tracking-[-0.045em] text-slate-950 sm:text-5xl">The information exists. The challenge is establishing what it demonstrates.</h2>
          <p className="mx-auto mt-5 max-w-3xl text-sm leading-7 text-slate-600 sm:text-base">
            Explore how TTL connects institutional information to governed evidence, verification, intelligence, investigation and authorized external trust.
          </p>
          <div className="mt-8 flex flex-wrap justify-center gap-3">
            <Link href="/how-it-works" className="inline-flex items-center gap-2 rounded-xl bg-[#06132D] px-5 py-3.5 text-sm font-semibold text-white transition hover:bg-blue-800">Explore How TTL Works <Icon name="arrow" className="h-4 w-4"/></Link>
            <a href="mailto:support@tradingtruthlayer.com?subject=TTL%20Institutional%20Demonstration" className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-3.5 text-sm font-semibold text-slate-800 transition hover:border-blue-300 hover:bg-blue-50">Request a Demonstration</a>
          </div>
          <p className="mt-6 text-[10px] leading-5 text-slate-400">Demonstrations and access are subject to available product capabilities, supported integrations and authorization.</p>
        </div>
      </section>
    </main>
  );
}
