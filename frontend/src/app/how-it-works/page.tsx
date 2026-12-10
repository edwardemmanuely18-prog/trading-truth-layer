import type { Metadata } from "next";
import type { ReactNode } from "react";
import Link from "next/link";

export const metadata: Metadata = {
  title: "How It Works",
  description:
    "Understand how Trading Truth Layer connects institutional sources to governed evidence, claims, verification, market context, intelligence, investigation and authorized external trust.",
  alternates: {
    canonical: "https://www.tradingtruthlayer.com/how-it-works",
  },
  openGraph: {
    title: "How Trading Truth Layer Works",
    description:
      "Explore the TTL institutional architecture, its nine domains, canonical ownership boundaries and evidence-to-trust workflows.",
    url: "https://www.tradingtruthlayer.com/how-it-works",
    siteName: "Trading Truth Layer",
    type: "article",
  },
};

type DomainSectionProps = {
  id: string;
  number: string;
  eyebrow: string;
  title: string;
  summary: string;
  responsibility: string;
  receives: string[];
  owns: string[];
  enables: string[];
  boundary: string;
  accent?: "blue" | "cyan" | "indigo" | "emerald";
};

const sectionLinks = [
  ["Problem", "problem"],
  ["Architecture", "architecture"],
  ["Operating model", "operating-model"],
  ["Connectivity", "connectivity"],
  ["Evidence", "evidence-registry"],
  ["Claims & TVS", "claims-verification"],
  ["Market context", "market-environment"],
  ["Trust Intelligence", "trust-intelligence"],
  ["IIS", "investigation"],
  ["Public Trust", "public-trust"],
  ["Administration", "administration"],
  ["Dashboard", "dashboard"],
  ["Case study", "case-study"],
  ["Outputs", "outputs"],
  ["Boundaries", "boundaries"],
] as const;

const institutionalProblems = [
  {
    number: "01",
    title: "Information is fragmented",
    description:
      "Trading activity, account records, administrator reports and other institutional information originate across different systems and providers. The challenge is connecting them without losing source context.",
    question: "Where did this information originate, and how did it enter the institution's evidence environment?",
  },
  {
    number: "02",
    title: "Evidence is difficult to reconstruct",
    description:
      "A record may be available today without showing what was recorded at the time of an event, which version was used or how later information changed the historical picture.",
    question: "What was recorded before, during and after the event, and what was only obtained or reconstructed later?",
  },
  {
    number: "03",
    title: "Claims can have different scopes",
    description:
      "Two reports may describe similar performance while covering different accounts, periods, instruments, fees or calculation methods.",
    question: "What exactly is being asserted, for which subject and period, and under which methodology?",
  },
  {
    number: "04",
    title: "Context and assessment are separate questions",
    description:
      "A return figure does not explain the market conditions, risk exposures or institutional circumstances surrounding the activity.",
    question: "Under what conditions did the activity occur, and what does the available institutional information show?",
  },
  {
    number: "05",
    title: "Finding a discrepancy is not resolving it",
    description:
      "A difference between sources may require investigation into its origin, materiality, implications, missing information and possible explanations.",
    question: "Why does the discrepancy exist, what does it affect and what can responsibly be concluded?",
  },
];

const architectureLayers = [
  {
    number: "01",
    label: "CONNECTIVITY & ACQUISITION",
    title: "Bring institutional information into governed workflows",
    domains: "Institutional Evidence Connectivity · Evidence Acquisition · IEAN",
    description:
      "Connect supported sources, process incoming information and coordinate evidence requests with authorized external participants.",
    color: "border-cyan-200 bg-cyan-50/70",
  },
  {
    number: "02",
    label: "EVIDENCE & CLAIM FOUNDATION",
    title: "Establish canonical records and defined representations",
    domains: "Evidence Registry · Claim Operations · TVS",
    description:
      "Maintain evidence identity and lineage, define claim scope and run the canonical claim-specific verification process.",
    color: "border-blue-200 bg-blue-50/70",
  },
  {
    number: "03",
    label: "CONTEXT, INTELLIGENCE & INVESTIGATION",
    title: "Examine conditions, institutional states and unresolved matters",
    domains: "Market Environment · Trust Intelligence · IIS",
    description:
      "Provide external market context, governed institutional assessment and structured investigation of material questions.",
    color: "border-indigo-200 bg-indigo-50/70",
  },
  {
    number: "04",
    label: "EXTERNAL TRUST & GOVERNANCE",
    title: "Control access and present authorized information",
    domains: "Public Trust Layer · Administration",
    description:
      "Govern internal membership and external participation, then publish approved profiles, claims and artifacts to permitted audiences.",
    color: "border-emerald-200 bg-emerald-50/70",
  },
];

const acquisitionEngines = [
  {
    title: "Desktop Trading Engine",
    description:
      "Supports defined desktop trading-platform acquisition workflows and their source context.",
  },
  {
    title: "Gateway Engine",
    description:
      "Supports governed connectivity and data exchange through configured gateway paths.",
  },
  {
    title: "Financial Engine",
    description:
      "Supports acquisition and processing paths for relevant financial and account information.",
  },
  {
    title: "Provider Reporting Engine",
    description:
      "Supports structured intake of reporting information from relevant institutional providers.",
  },
];

const temporalRecords = [
  {
    title: "Event time",
    description: "When the underlying trade, movement, decision or other event occurred.",
  },
  {
    title: "Source-record time",
    description: "When the originating system recorded, issued or represented the information.",
  },
  {
    title: "Acquisition time",
    description: "When TTL received or acquired the record from the source or participant.",
  },
  {
    title: "Processing / observation time",
    description: "When TTL observed, normalized, validated or processed the information.",
  },
  {
    title: "Publication time",
    description: "When an approved representation or artifact became available to its intended audience.",
  },
];

const trustPillars = [
  "Identity",
  "Infrastructure",
  "Financial",
  "Trading",
  "Risk",
  "Due Diligence",
  "Governance",
  "Transparency",
  "Compliance",
  "Integrity",
  "Reputation",
  "Trust Intelligence",
];

const ptlSubdomains = [
  {
    title: "Fund / Institution & Strategy Profile",
    description:
      "Present authorized information about an institution, fund or strategy. The profile can organize screening, evidence assessment and deeper-diligence information without treating those assessment layers as automatic public access levels.",
  },
  {
    title: "Public Claims & Verification Records",
    description:
      "Publish defined claims with their applicable scope, canonical verification context, limitations, version and publication reference.",
  },
  {
    title: "Evidence Transparency & Provenance",
    description:
      "Expose permitted source context, evidence coverage, lineage, integrity references and limitations without disclosing restricted source records by default.",
  },
  {
    title: "Trust Intelligence Disclosure",
    description:
      "Present selected and authorized institutional assessment states, their scope, relevant coverage and historical context.",
  },
  {
    title: "Institutional Reports, Certificates & Evidence Packages",
    description:
      "Distribute governed reports and artifacts derived from their canonical source information and approved disclosure scope.",
  },
  {
    title: "Publication, Sharing & Disclosure Governance",
    description:
      "Control audience, consent, approval, publication versions, revisions, suspension, withdrawal and distribution history.",
  },
];

const outputItems = [
  {
    title: "Canonical evidence records",
    description:
      "Identifiable records with source context, provenance, version history and permitted relationships.",
  },
  {
    title: "Governed institutional claims",
    description:
      "Defined representations with explicit subject, period, scope, methodology and evidence references.",
  },
  {
    title: "Claim-specific verification outputs",
    description:
      "TVS outputs tied to the applicable claim scope, evidence snapshot and verification method.",
  },
  {
    title: "Evidence and lineage views",
    description:
      "Structured views of relevant evidence relationships, historical versions and supporting context.",
  },
  {
    title: "Institutional assessments and findings",
    description:
      "Governed Trust Intelligence states and approved IIS findings, conclusions and actions.",
  },
  {
    title: "External profiles and artifacts",
    description:
      "Authorized profiles, verification records, reports, certificates and evidence packages where supported and approved.",
  },
];

const boundaries = [
  [
    "Acquisition is not verification",
    "Receiving a record establishes that information entered an acquisition workflow. It does not establish that every statement in that record is accurate or sufficient.",
  ],
  [
    "Registration is not substantiation",
    "A canonical Registry record establishes identity and traceability. Whether it supports a particular claim depends on scope, relevance, coverage and the applicable assessment.",
  ],
  [
    "Verification is claim-specific",
    "A TVS result applies to its defined claim, evidence snapshot and method. It is not a blanket endorsement of a manager, fund, institution or every representation they make.",
  ],
  [
    "Context is not causation",
    "Market conditions and strategy events may be examined together. Their chronology alone does not prove that one caused the other.",
  ],
  [
    "Investigation is not an investment decision",
    "IIS governs examination, findings, conclusions and actions. The allocator or authorized investment professional retains responsibility for investment judgment and allocation decisions.",
  ],
  [
    "Integrity is not factual truth",
    "A hash or integrity reference can help detect changes to a defined artifact or snapshot. It does not independently prove that every underlying financial assertion is true.",
  ],
];

const caseStudySteps = [
  {
    title: "Acquire the available records",
    domain: "Evidence Acquisition / IEAN",
    description:
      "The manager report, broker account records and administrator statement enter TTL through supported source connectors or governed evidence-request workflows. Acquisition context is retained.",
  },
  {
    title: "Register and relate the evidence",
    domain: "Evidence Registry",
    description:
      "Records receive canonical identities and retain their source, version and relationship context. The reviewer can distinguish broker-originated information from administrator-originated information.",
  },
  {
    title: "Define the reported representation",
    domain: "Claim Operations",
    description:
      "The 15% return is represented as a claim with a defined subject, account or strategy scope, reporting period, methodology and relevant inclusions or exclusions.",
  },
  {
    title: "Evaluate the claim-specific evidence",
    domain: "TVS",
    description:
      "The applicable verification process examines the claim against its governed evidence snapshot and method. The result remains specific to that claim and scope.",
  },
  {
    title: "Examine the surrounding conditions",
    domain: "Market Environment / Trust Intelligence",
    description:
      "Relevant historical market observations and applicable institutional assessment states provide context. They do not independently prove causation or investment suitability.",
  },
  {
    title: "Investigate what remains unresolved",
    domain: "IIS",
    description:
      "Where a material discrepancy or unanswered question warrants investigation, IIS coordinates the case, examines evidence and context, records supported findings and tracks conclusions or actions.",
  },
  {
    title: "Present approved information externally",
    domain: "PTL / Administration",
    description:
      "Subject to authorization and disclosure controls, PTL presents the appropriate profile, claim-specific verification context or report. Administration governs members, permissions and external participation.",
  },
];

const faqs = [
  {
    question: "Does TTL replace brokers, custodians or fund administrators?",
    answer:
      "No. TTL is designed to complement existing institutional systems and supported providers. It connects information and workflows while preserving the source systems' context and the ownership boundaries of TTL's canonical domains.",
  },
  {
    question: "Does evidence registration mean a claim is verified?",
    answer:
      "No. Evidence Registry establishes evidence identity, provenance, versions and relationships. Claim Operations defines the representation and its requirements. TVS performs the applicable claim-specific verification process.",
  },
  {
    question: "Does a verified claim mean a fund is investable?",
    answer:
      "No. A verification result applies to a defined claim and scope. Investment suitability also depends on an allocator's mandate, portfolio, risk tolerance, liquidity needs, operational requirements and independent judgment.",
  },
  {
    question: "Does IIS automatically make an allocator recommendation?",
    answer:
      "No. IIS provides governed investigation of institutional questions and produces findings, conclusions, actions and reports within its scope. It does not replace the allocator's investment decision.",
  },
  {
    question: "Can public visitors inspect all underlying evidence?",
    answer:
      "No. PTL applies controlled publication and disclosure. Public visitors see information specifically approved for public release. More detailed evidence may require a separately authorized, purpose-limited view.",
  },
  {
    question: "Are all capabilities described here available in every TTL release?",
    answer:
      "Availability depends on implementation status, deployment, plan entitlements, integrations and the user's authorization. Architectural descriptions should not be interpreted as confirmation that every planned capability is already generally available.",
  },
];

function Eyebrow({ children }: { children: ReactNode }) {
  return (
    <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-blue-700">
      {children}
    </div>
  );
}

function SectionHeading({
  eyebrow,
  title,
  description,
}: {
  eyebrow: string;
  title: string;
  description: string;
}) {
  return (
    <div className="max-w-3xl">
      <Eyebrow>{eyebrow}</Eyebrow>
      <h2 className="mt-3 text-2xl font-bold tracking-tight text-slate-950 sm:text-3xl lg:text-4xl">
        {title}
      </h2>
      <p className="mt-4 text-sm leading-7 text-slate-600 sm:text-base sm:leading-8">
        {description}
      </p>
    </div>
  );
}

function DomainSection({
  id,
  number,
  eyebrow,
  title,
  summary,
  responsibility,
  receives,
  owns,
  enables,
  boundary,
  accent = "blue",
}: DomainSectionProps) {
  const accentClass = {
    blue: "border-blue-200 bg-blue-50 text-blue-800",
    cyan: "border-cyan-200 bg-cyan-50 text-cyan-800",
    indigo: "border-indigo-200 bg-indigo-50 text-indigo-800",
    emerald: "border-emerald-200 bg-emerald-50 text-emerald-800",
  }[accent];

  return (
    <section id={id} className="scroll-mt-28 border-t border-slate-200 py-14 sm:py-16">
      <div className="grid gap-8 lg:grid-cols-[0.78fr_1.22fr] lg:gap-12">
        <div>
          <div className={`inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-[10px] font-bold uppercase tracking-[0.16em] ${accentClass}`}>
            <span>{number}</span>
            <span>{eyebrow}</span>
          </div>
          <h2 className="mt-4 text-2xl font-bold tracking-tight text-slate-950 sm:text-3xl">
            {title}
          </h2>
          <p className="mt-4 text-sm leading-7 text-slate-600 sm:text-base sm:leading-8">
            {summary}
          </p>
          <div className="mt-6 rounded-2xl border border-slate-200 bg-slate-950 p-5 text-white">
            <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-cyan-300">
              Domain responsibility
            </div>
            <p className="mt-2 text-sm leading-7 text-slate-200">{responsibility}</p>
          </div>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <h3 className="text-sm font-bold text-slate-950">Receives / references</h3>
            <ul className="mt-3 space-y-2 text-sm leading-6 text-slate-600">
              {receives.map((item) => (
                <li key={item} className="flex gap-2">
                  <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-blue-500" aria-hidden="true" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          </div>
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <h3 className="text-sm font-bold text-slate-950">Owns / governs</h3>
            <ul className="mt-3 space-y-2 text-sm leading-6 text-slate-600">
              {owns.map((item) => (
                <li key={item} className="flex gap-2">
                  <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-cyan-600" aria-hidden="true" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          </div>
          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:col-span-2">
            <h3 className="text-sm font-bold text-slate-950">What this enables</h3>
            <ul className="mt-3 grid gap-2 text-sm leading-6 text-slate-600 sm:grid-cols-2">
              {enables.map((item) => (
                <li key={item} className="flex gap-2">
                  <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500" aria-hidden="true" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          </div>
          <div className="rounded-2xl border border-amber-200 bg-amber-50/70 p-5 sm:col-span-2">
            <h3 className="text-sm font-bold text-amber-950">Ownership boundary</h3>
            <p className="mt-2 text-sm leading-7 text-amber-900">{boundary}</p>
          </div>
        </div>
      </div>
    </section>
  );
}

function FlowStep({
  number,
  title,
  description,
  systems,
}: {
  number: string;
  title: string;
  description: string;
  systems: string;
}) {
  return (
    <article className="relative rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
      <div className="flex items-center justify-between gap-3">
        <span className="inline-flex h-9 w-9 items-center justify-center rounded-xl bg-slate-950 text-xs font-bold text-white">
          {number}
        </span>
        <span className="text-right text-[9px] font-bold uppercase tracking-[0.15em] text-blue-700">
          {systems}
        </span>
      </div>
      <h3 className="mt-5 text-lg font-bold text-slate-950">{title}</h3>
      <p className="mt-3 text-sm leading-7 text-slate-600">{description}</p>
    </article>
  );
}

export default function HowItWorksPage() {
  return (
    <main className="min-h-screen bg-slate-50 text-slate-900">
      <a
        href="#main-content"
        className="sr-only z-50 rounded-lg bg-white px-4 py-2 text-sm font-semibold text-slate-950 focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
      >
        Skip to content
      </a>

      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-4 sm:px-8 lg:px-10">
          <Link href="/" className="flex items-center gap-3" aria-label="Trading Truth Layer home">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-950 text-xs font-extrabold tracking-[0.18em] text-white">
              TTL
            </span>
            <span>
              <span className="block text-sm font-bold tracking-tight text-slate-950">Trading Truth Layer</span>
              <span className="mt-0.5 block text-[9px] font-bold uppercase tracking-[0.18em] text-slate-500">
                Institutional Evidence · Verification · Trust
              </span>
            </span>
          </Link>
          <nav aria-label="Primary navigation" className="flex flex-wrap items-center gap-2 text-sm">
            <Link href="/" className="rounded-lg px-3 py-2 font-medium text-slate-600 transition hover:bg-slate-100 hover:text-slate-950">Home</Link>
            <Link href="/how-it-works" aria-current="page" className="rounded-lg bg-blue-50 px-3 py-2 font-semibold text-blue-800">How It Works</Link>
            <Link href="/guidebooks" className="rounded-lg px-3 py-2 font-medium text-slate-600 transition hover:bg-slate-100 hover:text-slate-950">Guidebooks</Link>
            <Link href="/pricing" className="rounded-lg px-3 py-2 font-medium text-slate-600 transition hover:bg-slate-100 hover:text-slate-950">Pricing</Link>
          </nav>
        </div>
      </header>

      <section className="relative isolate overflow-hidden border-b border-slate-200 bg-white">
        <div aria-hidden="true" className="absolute inset-0 -z-10 bg-[radial-gradient(circle_at_80%_12%,rgba(14,165,233,0.12),transparent_30%),radial-gradient(circle_at_8%_90%,rgba(37,99,235,0.08),transparent_28%)]" />
        <div className="mx-auto grid max-w-7xl gap-12 px-6 py-16 sm:px-8 md:py-20 lg:grid-cols-[1.08fr_0.92fr] lg:px-10 lg:py-24">
          <div className="flex flex-col justify-center">
            <Eyebrow>Trust infrastructure operating model</Eyebrow>
            <h1 className="mt-4 max-w-4xl text-4xl font-extrabold leading-[1.08] tracking-[-0.035em] text-slate-950 sm:text-5xl lg:text-[3.65rem]">
              How Trading Truth Layer Works
            </h1>
            <p className="mt-6 max-w-3xl text-base leading-8 text-slate-600 sm:text-lg">
              From fragmented institutional information to governed evidence, verification, intelligence, investigation and authorized external trust.
            </p>
            <p className="mt-4 max-w-3xl text-sm leading-7 text-slate-600 sm:text-base">
              TTL connects supported institutional sources and workflows to a canonical evidence foundation. Its domains maintain distinct responsibilities while enabling authorized users to define claims, examine context, investigate unresolved matters and present approved information externally.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link href="/register" className="rounded-xl bg-slate-950 px-5 py-3 text-sm font-bold text-white shadow-sm transition hover:bg-slate-800">
                Explore TTL
              </Link>
              <Link href="/guidebooks" className="rounded-xl border border-slate-300 bg-white px-5 py-3 text-sm font-bold text-slate-800 transition hover:bg-slate-50">
                Read the Guidebooks
              </Link>
            </div>
            <div className="mt-8 flex flex-wrap gap-2">
              {["Connectivity", "Evidence", "Claims", "Verification", "Context", "Investigation", "Disclosure"].map((label) => (
                <span key={label} className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-[10px] font-bold uppercase tracking-[0.12em] text-slate-600">
                  {label}
                </span>
              ))}
            </div>
          </div>

          <div className="relative overflow-hidden rounded-[28px] border border-slate-800 bg-[#061329] p-5 text-white shadow-2xl shadow-slate-950/15 sm:p-7">
            <div aria-hidden="true" className="absolute inset-0 bg-[radial-gradient(circle_at_top_right,rgba(34,211,238,0.15),transparent_35%),radial-gradient(circle_at_bottom_left,rgba(37,99,235,0.18),transparent_38%)]" />
            <div className="relative">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-cyan-200">TTL operating architecture</div>
                  <div className="mt-1 text-sm font-bold text-white">Connected domains · distinct ownership</div>
                </div>
                <span className="rounded-full border border-cyan-300/30 bg-cyan-300/10 px-3 py-1 text-[9px] font-bold uppercase tracking-[0.16em] text-cyan-100">TTL model</span>
              </div>
              <div className="mt-7 space-y-3">
                {[
                  ["01", "Connect & acquire", "IEC · Evidence Acquisition · IEAN"],
                  ["02", "Register evidence", "Evidence Registry"],
                  ["03", "Define claims", "Claim Operations"],
                  ["04", "Verify defined claims", "Trading Verification System (TVS)"],
                  ["05", "Contextualize & assess", "Market Environment · Trust Intelligence"],
                  ["06", "Investigate", "Institutional Investigation Centre (IIS)"],
                  ["07", "Disclose with control", "Public Trust Layer · Administration"],
                ].map(([number, title, systems], index) => (
                  <div key={number}>
                    <div className="flex items-center gap-3 rounded-xl border border-white/10 bg-white/[0.055] p-3">
                      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-cyan-300/20 bg-cyan-300/10 font-mono text-[10px] font-bold text-cyan-100">{number}</span>
                      <div className="min-w-0 flex-1">
                        <div className="text-sm font-bold text-white">{title}</div>
                        <div className="mt-0.5 text-[10px] leading-5 text-slate-400">{systems}</div>
                      </div>
                    </div>
                    {index < 6 ? <div className="ml-7 h-3 w-px bg-cyan-200/30" aria-hidden="true" /> : null}
                  </div>
                ))}
              </div>
              <div className="mt-6 grid grid-cols-3 gap-2 border-t border-white/10 pt-5">
                {[["Evidence", "Traceable"], ["Assessment", "Governed"], ["Disclosure", "Controlled"]].map(([label, value]) => (
                  <div key={label} className="rounded-xl border border-white/10 bg-white/[0.04] p-3">
                    <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-slate-400">{label}</div>
                    <div className="mt-1 text-xs font-bold text-white">{value}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      <nav aria-label="How it works sections" className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 shadow-sm backdrop-blur">
        <div className="mx-auto flex max-w-7xl gap-2 overflow-x-auto px-6 py-3 sm:px-8 lg:px-10">
          {sectionLinks.map(([label, id]) => (
            <a key={id} href={`#${id}`} className="shrink-0 rounded-full border border-slate-200 px-3 py-2 text-[10px] font-bold text-slate-600 transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600">
              {label}
            </a>
          ))}
        </div>
      </nav>

      <div id="main-content" className="mx-auto max-w-7xl px-6 sm:px-8 lg:px-10">
        <section id="problem" className="scroll-mt-28 py-14 sm:py-16">
          <SectionHeading
            eyebrow="The institutional challenge"
            title="Receiving information is not the same as establishing what it demonstrates."
            description="Institutions may hold extensive records and reports yet still need to establish their origin, scope, relationships, historical context and limitations before relying on the information in an assessment or decision."
          />
          <div className="mt-9 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {institutionalProblems.map((item) => (
              <article key={item.number} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-bold uppercase tracking-[0.18em] text-blue-700">Institutional gap</span>
                  <span className="font-mono text-xs text-slate-400">{item.number}</span>
                </div>
                <h3 className="mt-4 text-lg font-bold text-slate-950">{item.title}</h3>
                <p className="mt-3 text-sm leading-7 text-slate-600">{item.description}</p>
                <div className="mt-5 rounded-xl bg-slate-50 p-4">
                  <div className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-500">Question to establish</div>
                  <p className="mt-2 text-sm font-semibold leading-6 text-slate-800">{item.question}</p>
                </div>
              </article>
            ))}
          </div>
        </section>

        <section id="architecture" className="scroll-mt-28 border-t border-slate-200 py-14 sm:py-16">
          <SectionHeading
            eyebrow="The architecture"
            title="Distinct domains. Defined ownership. Connected institutional workflows."
            description="TTL is organized into nine institutional domains, supported by shared engines, connectivity mechanisms and cross-domain services. The layers below explain how responsibilities are grouped; they are not a rigid execution sequence."
          />
          <div className="mt-9 grid gap-4 lg:grid-cols-2">
            {architectureLayers.map((layer) => (
              <article key={layer.number} className={`rounded-2xl border p-6 ${layer.color}`}>
                <div className="flex items-center justify-between gap-3">
                  <span className="text-[10px] font-extrabold tracking-[0.18em]">{layer.label}</span>
                  <span className="font-mono text-xs opacity-60">{layer.number}</span>
                </div>
                <h3 className="mt-4 text-xl font-bold text-slate-950">{layer.title}</h3>
                <p className="mt-3 text-sm leading-7 text-slate-700">{layer.description}</p>
                <div className="mt-5 border-t border-current/10 pt-4">
                  <div className="text-[9px] font-bold uppercase tracking-[0.16em] opacity-70">Systems and domains</div>
                  <p className="mt-2 text-sm font-bold leading-6 text-slate-900">{layer.domains}</p>
                </div>
              </article>
            ))}
          </div>
          <div className="mt-5 rounded-2xl border border-slate-800 bg-slate-950 p-6 text-white">
            <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-cyan-200">Cross-domain visibility</div>
            <h3 className="mt-2 text-xl font-bold">Dashboard</h3>
            <p className="mt-2 max-w-4xl text-sm leading-7 text-slate-300">
              The Dashboard brings relevant information and operational states into an authorized workspace overview. It presents information owned by the underlying domains; it does not replace their canonical records, calculations or assessment authority.
            </p>
          </div>
          <p className="mt-4 text-xs leading-6 text-slate-500">
            TVS is the canonical claim-specific verification system, while IEC and IEAN are connectivity and external-participation mechanisms. They support the architecture but are not additional institutional domains in the nine-domain count.
          </p>
        </section>

        <section id="operating-model" className="scroll-mt-28 border-t border-slate-200 py-14 sm:py-16">
          <SectionHeading
            eyebrow="How the parts work together"
            title="A governed evidence-to-trust operating model"
            description="A typical institutional workflow connects source information to evidence, claims, verification and relevant downstream examination. Contextual assessment and investigation may occur in parallel or be initiated whenever a material question arises."
          />
          <div className="mt-9 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            <FlowStep number="01" title="Connect and acquire" systems="IEC · ACQUISITION · IEAN" description="Connect supported sources, retrieve or receive relevant information, and coordinate governed requests to eligible external participants." />
            <FlowStep number="02" title="Register canonical evidence" systems="EVIDENCE REGISTRY" description="Establish evidence identity, source context, provenance, versions and relationships so downstream users can reference the appropriate records." />
            <FlowStep number="03" title="Define the claim" systems="CLAIM OPERATIONS" description="Specify the subject, period, scope, methodology, inclusions, exclusions and applicable evidence requirements for a representation." />
            <FlowStep number="04" title="Verify the defined claim" systems="TVS" description="Apply the canonical claim-specific verification process to the defined claim and its applicable evidence snapshot. Preserve the result's scope and limitations." />
            <FlowStep number="05" title="Contextualize and assess" systems="MARKET ENVIRONMENT · TI" description="Examine relevant external conditions and governed institutional assessment states, including coverage, confidence and historical changes where available." />
            <FlowStep number="06" title="Investigate unresolved matters" systems="IIS" description="Initiate a governed investigation into discrepancies, gaps, anomalies or other material questions. Investigation is not restricted to claims that are already verified or locked." />
            <FlowStep number="07" title="Publish authorized information" systems="PTL · ADMINISTRATION" description="Present approved profiles, claims, verification context and artifacts to their permitted audience under applicable consent, access and disclosure controls." />
          </div>
          <div className="mt-6 rounded-2xl border border-blue-200 bg-blue-50/70 p-5">
            <h3 className="text-sm font-bold text-blue-950">Important: this is not a one-way pipeline</h3>
            <p className="mt-2 text-sm leading-7 text-blue-900">
              A new Registry record may affect an existing claim assessment. A material Trust Intelligence change may trigger investigation or revalidation. An IIS finding may inform a governed reassessment. A PTL publication may be reviewed when its underlying claim or source snapshot changes. Each domain retains its own authority and history.
            </p>
          </div>
        </section>

        <DomainSection
          id="connectivity"
          number="01"
          eyebrow="CONNECTIVITY & ACQUISITION"
          title="Evidence Acquisition and institutional connectivity"
          summary="Evidence Acquisition provides the governed intake paths through which supported institutional information enters TTL. It is designed to work with existing providers and systems rather than require every institution to replace its operational infrastructure."
          responsibility="Acquire or receive supported information while retaining the context needed to understand its source, submission path, timing and processing history."
          receives={["Source and account configuration for supported connectors.", "Trading, account and financial records from supported systems.", "Provider reports and other institutional submissions.", "Approved evidence requests and eligible external participant submissions."]}
          owns={["Acquisition workflow and request state.", "Connector or adapter execution context.", "Submission and intake metadata.", "Acquisition outcomes, errors and processing references."]}
          enables={["More structured collection across supported sources.", "Traceability from received information to its acquisition context.", "Governed requests to external participants through IEAN.", "Downstream registration in the canonical Evidence Registry."]}
          boundary="Acquisition does not independently establish that source information is true, complete or sufficient for a claim. Original source ownership and provider-specific permissions remain relevant."
          accent="cyan"
        />

        <section className="border-t border-slate-200 py-12 sm:py-14">
          <div className="max-w-3xl">
            <Eyebrow>Acquisition architecture</Eyebrow>
            <h3 className="mt-3 text-xl font-bold text-slate-950 sm:text-2xl">Four operational engine groups</h3>
            <p className="mt-3 text-sm leading-7 text-slate-600">The TTL acquisition architecture includes specialized engine paths for different source and information contexts. The available connectors and workflows depend on the deployed integration and configuration.</p>
          </div>
          <div className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {acquisitionEngines.map((engine) => (
              <div key={engine.title} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <h4 className="text-sm font-bold text-slate-950">{engine.title}</h4>
                <p className="mt-2 text-sm leading-6 text-slate-600">{engine.description}</p>
              </div>
            ))}
          </div>
          <div className="mt-5 grid gap-4 md:grid-cols-2">
            <div className="rounded-2xl border border-cyan-200 bg-cyan-50/60 p-5">
              <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-cyan-800">IEC</div>
              <h4 className="mt-2 text-lg font-bold text-slate-950">Institutional Evidence Connectivity</h4>
              <p className="mt-2 text-sm leading-7 text-slate-700">IEC describes the institutional connectivity architecture and source relationships that support evidence acquisition. It is not a second evidence repository and does not replace the Registry's authority over canonical evidence identity and provenance.</p>
            </div>
            <div className="rounded-2xl border border-blue-200 bg-blue-50/60 p-5">
              <div className="text-[10px] font-bold uppercase tracking-[0.16em] text-blue-800">IEAN</div>
              <h4 className="mt-2 text-lg font-bold text-slate-950">Institutional Evidence Attestation Network</h4>
              <p className="mt-2 text-sm leading-7 text-slate-700">IEAN governs eligible external participants and evidence-request participation. An external participant can respond to an authorized request without automatically becoming a workspace member or receiving access to internal TTL domains.</p>
            </div>
          </div>
        </section>

        <DomainSection
          id="evidence-registry"
          number="02"
          eyebrow="CANONICAL EVIDENCE"
          title="Evidence Registry: identity, provenance and lineage"
          summary="The Evidence Registry is the authoritative source for canonical evidence identity and provenance within TTL. It maintains the records and relationships that other domains reference when examining claims, assessments and investigations."
          responsibility="Establish and preserve canonical evidence records, their source context, versions, relationships and integrity references."
          receives={["Evidence and submission references from acquisition workflows.", "Source metadata and relevant record context.", "Processing and validation results where applicable.", "Relationships to claims, subjects and other registered records."]}
          owns={["Canonical evidence identity.", "Evidence provenance and source context.", "Evidence version and relationship history.", "Registry record metadata and supported integrity references."]}
          enables={["Trace an evidence record to its available source context.", "Examine which version was used in a defined claim or review.", "Understand supporting, related or conflicting evidence relationships.", "Preserve a traceable foundation for downstream examination."]}
          boundary="Registry registration is not claim verification. The Registry does not independently decide investment suitability, produce Trust Intelligence assessments or conduct IIS investigations. Other domains reference Registry records without creating competing copies of the canonical evidence source."
          accent="blue"
        />

        <section className="border-t border-slate-200 py-12 sm:py-14">
          <SectionHeading
            eyebrow="Temporal evidence"
            title="Reconstruct the chronology without confusing different times"
            description="A reliable historical examination needs to distinguish when an event occurred from when a source recorded it, when TTL received it and when an output was later published."
          />
          <div className="mt-7 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {temporalRecords.map((record, index) => (
              <div key={record.title} className="rounded-2xl border border-slate-200 bg-white p-5">
                <div className="font-mono text-xs font-bold text-blue-700">TIME {String(index + 1).padStart(2, "0")}</div>
                <h3 className="mt-3 text-sm font-bold text-slate-950">{record.title}</h3>
                <p className="mt-2 text-sm leading-6 text-slate-600">{record.description}</p>
              </div>
            ))}
          </div>
          <div className="mt-6 rounded-2xl border border-slate-200 bg-slate-950 p-6 text-white">
            <h3 className="text-lg font-bold">Examine evidence across three event phases</h3>
            <div className="mt-5 grid gap-3 md:grid-cols-3">
              {[
                ["BEFORE", "Conditions and records preceding the event. Establish the baseline and what was knowable or recorded before the event."],
                ["DURING", "Activity, decisions, exposures and source observations recorded during the event."],
                ["AFTER", "Subsequent outcomes, recovery, later records, revisions and unresolved reconstruction limitations."],
              ].map(([label, description]) => (
                <div key={label} className="rounded-xl border border-white/10 bg-white/[0.05] p-4">
                  <div className="text-[10px] font-extrabold tracking-[0.18em] text-cyan-200">{label}</div>
                  <p className="mt-2 text-sm leading-6 text-slate-300">{description}</p>
                </div>
              ))}
            </div>
            <p className="mt-5 text-xs leading-6 text-slate-400">Later reconstruction can help explain an event, but it must remain distinguishable from evidence recorded contemporaneously. A later record should not be represented as though it existed at the event time.</p>
          </div>
        </section>

        <DomainSection
          id="claims-verification"
          number="03"
          eyebrow="CLAIMS & VERIFICATION"
          title="Claim Operations and the Trading Verification System"
          summary="Claim Operations defines the institutional representation and its boundaries. TVS performs the canonical verification process for the defined claim. These responsibilities are connected, but they are not interchangeable."
          responsibility="Claim Operations governs claim identity, subject, scope, requirements and lifecycle. TVS owns the applicable canonical claim-specific verification result for the defined evidence snapshot and method."
          receives={["A defined institutional subject and representation.", "Reporting period, accounts, instruments and applicable inclusions or exclusions.", "Methodology and claim requirements.", "Canonical evidence references and the applicable evidence snapshot."]}
          owns={["Claim identity, scope and claim lifecycle in Claim Operations.", "Claim version and evidence requirement relationships.", "Canonical claim-specific verification result in TVS.", "Verification method and output context applicable to that claim."]}
          enables={["Establish exactly what is being asserted and for which scope.", "Review the evidence associated with the representation.", "Reproduce or inspect an applicable result under its defined method and inputs.", "Provide claim-specific outputs to authorized reports and publication surfaces."]}
          boundary="TVS is not the source of truth for every TTL domain. It does not own original evidence records, Market Environment observations, Trust Intelligence assessments or IIS findings. A verified claim is not a blanket endorsement of the institution or a guarantee of future performance."
          accent="indigo"
        />

        <section className="border-t border-slate-200 py-12 sm:py-14">
          <SectionHeading
            eyebrow="Claim governance"
            title="A claim must retain its scope and history"
            description="A performance representation should remain tied to the subject, period, methodology, evidence snapshot and version that were actually examined. A later change in account, period or methodology should not silently rewrite an earlier published claim."
          />
          <div className="mt-7 rounded-2xl border border-slate-200 bg-white p-5 sm:p-7">
            <div className="grid gap-3 sm:grid-cols-4">
              {[
                ["DRAFT", "Claim is being defined and prepared."],
                ["VERIFIED", "The applicable claim-specific verification process has produced its governed result."],
                ["PUBLISHED", "An approved representation is made available to its permitted audience."],
                ["LOCKED", "A governed final state and its integrity references are preserved where the workflow requires it."],
              ].map(([label, description], index) => (
                <div key={label} className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <div className="font-mono text-[10px] font-extrabold tracking-[0.14em] text-blue-800">{String(index + 1).padStart(2, "0")} · {label}</div>
                  <p className="mt-2 text-sm leading-6 text-slate-600">{description}</p>
                </div>
              ))}
            </div>
            <p className="mt-5 text-xs leading-6 text-slate-500">The exact transition rules and available states are governed by the implemented Claim Operations workflow. Verification and publication are separate decisions; publication does not create a verification result.</p>
          </div>
          <div className="mt-6 grid gap-4 md:grid-cols-2">
            <div className="rounded-2xl border border-indigo-200 bg-indigo-50/60 p-5">
              <h3 className="text-base font-bold text-slate-950">Claim Operations asks</h3>
              <p className="mt-2 text-sm leading-7 text-slate-700">What is being asserted? Which subject and period are covered? What methodology applies? What evidence is required? Which version is being reviewed?</p>
            </div>
            <div className="rounded-2xl border border-blue-200 bg-blue-50/60 p-5">
              <h3 className="text-base font-bold text-slate-950">TVS asks</h3>
              <p className="mt-2 text-sm leading-7 text-slate-700">What does the applicable evidence snapshot support under the defined verification method? What is the canonical result and which limitations remain attached to it?</p>
            </div>
          </div>
        </section>

        <DomainSection
          id="market-environment"
          number="04"
          eyebrow="EXTERNAL CONTEXT"
          title="Market Environment: examine the conditions around activity"
          summary="Market Environment supplies governed external economic and financial observations that can help users examine the context surrounding trading activity, strategy outcomes and institutional events."
          responsibility="Maintain the source observations, relevant dimensions, classifications, historical vintages and context outputs within the Market Environment domain."
          receives={["Supported external economic and market data.", "Source and provider metadata.", "Historical observations and revised vintages.", "Defined context requests from claims, profiles or investigations."]}
          owns={["Source observations and their lineage within the domain.", "Market dimensions and classification methodology.", "Historical vintage and revision context.", "Market-state and context analysis produced by the domain."]}
          enables={["Examine historical conditions around a claim or event.", "Compare strategy activity with relevant external observations.", "Understand data revisions and information vintages.", "Supply contextual references to authorized claims, TI and IIS workflows."]}
          boundary="Market Environment owns its observations and classifications. PTL, IIS and other consumers reference those outputs without creating competing market classifiers. Chronological association between a market event and strategy result does not, by itself, prove causation."
          accent="cyan"
        />

        <section className="border-t border-slate-200 py-12 sm:py-14">
          <SectionHeading
            eyebrow="Historical market context"
            title="Examine the environment before, during and after a material period"
            description="A historical review can align external conditions with strategy performance, drawdown, recovery, material events and evidence coverage. Each track retains its own source and methodological meaning."
          />
          <div className="mt-7 overflow-hidden rounded-2xl border border-slate-800 bg-[#07162D] p-5 text-white sm:p-7">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-cyan-200">Synchronized historical examination</div>
                <h3 className="mt-2 text-lg font-bold">Shared time axis · distinct information tracks</h3>
              </div>
              <span className="rounded-full border border-white/15 px-3 py-1 text-[9px] font-bold uppercase tracking-[0.14em] text-slate-300">Conceptual model</span>
            </div>
            <div className="mt-6 space-y-3">
              {[
                ["Market state", "Rates · inflation · FX · volatility · credit conditions"],
                ["Strategy performance", "Returns · exposure · trading activity"],
                ["Drawdown & recovery", "Peak · trough · time under water · recovery"],
                ["Material events", "External events · account events · strategy changes"],
                ["Evidence coverage", "Available periods · missing intervals · limitations"],
              ].map(([label, detail]) => (
                <div key={label} className="grid gap-2 rounded-xl border border-white/10 bg-white/[0.045] p-3 sm:grid-cols-[150px_1fr] sm:items-center">
                  <div className="text-xs font-bold text-white">{label}</div>
                  <div className="relative h-8 overflow-hidden rounded-lg bg-white/[0.06]">
                    <div className="absolute inset-y-1 left-2 right-2 rounded bg-gradient-to-r from-cyan-400/35 via-blue-400/55 to-indigo-300/30" />
                    <div className="relative flex h-full items-center px-3 text-[9px] font-medium text-slate-200">{detail}</div>
                  </div>
                </div>
              ))}
            </div>
            <p className="mt-5 text-xs leading-6 text-slate-400">A synchronized view helps a reviewer examine what coincided in time. Attribution or causation requires separate methodology and evidence; the timeline alone does not establish it.</p>
          </div>
        </section>

        <DomainSection
          id="trust-intelligence"
          number="05"
          eyebrow="INSTITUTIONAL ASSESSMENT"
          title="Trust Intelligence: examine institutional states and their development"
          summary="Trust Intelligence organizes governed institutional assessments across twelve pillars and their relevant dimensions. It helps authorized users understand assessment state, supporting context, coverage, confidence and material change over time."
          responsibility="Own the canonical Trust Intelligence assessment model, its pillar and dimension states, methodology, coverage and confidence context, and governed assessment history."
          receives={["Canonical evidence and relevant source references.", "Claim and verification context where applicable.", "Market Environment observations where relevant.", "Approved IIS findings through the governed reassessment mechanism."]}
          owns={["Twelve-pillar assessment framework.", "Dimension states, scores and bands where the model defines them.", "Coverage, confidence and readiness context.", "Stability, trend, material change and revalidation history."]}
          enables={["Examine institutional conditions beyond a single performance figure.", "See which assessment dimensions are supported or limited.", "Understand how an institutional state changed over time.", "Provide governed assessment outputs to authorized decision and disclosure workflows."]}
          boundary="Trust Intelligence owns its assessment states and methodology. IIS findings may inform a subsequent governed reassessment, but IIS does not directly overwrite canonical TI scores or states. PTL may disclose only approved assessment information with its scope and limitations."
          accent="indigo"
        />

        <section className="border-t border-slate-200 py-12 sm:py-14">
          <SectionHeading
            eyebrow="Twelve-pillar assessment framework"
            title="A multidimensional institutional view"
            description="The twelve pillars organize different areas of institutional examination. Their availability, evidence coverage and assessment depth can differ by subject and by the information that is legitimately available."
          />
          <div className="mt-7 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            {trustPillars.map((pillar, index) => (
              <div key={pillar} className="flex min-h-20 items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                <span className="font-mono text-[10px] font-bold text-blue-700">{String(index + 1).padStart(2, "0")}</span>
                <span className="text-sm font-bold text-slate-800">{pillar}</span>
              </div>
            ))}
          </div>
          <div className="mt-6 grid gap-3 md:grid-cols-3">
            {[
              ["Assessment state", "What does the applicable model establish for this subject and dimension?"],
              ["Coverage & confidence", "How much relevant information is available, and what limitations affect the assessment?"],
              ["Temporal development", "What changed, when did it change and which governed assessment version applies?"],
            ].map(([title, description]) => (
              <div key={title} className="rounded-2xl border border-slate-200 bg-slate-50 p-5">
                <h3 className="text-sm font-bold text-slate-950">{title}</h3>
                <p className="mt-2 text-sm leading-6 text-slate-600">{description}</p>
              </div>
            ))}
          </div>
        </section>

        <DomainSection
          id="investigation"
          number="06"
          eyebrow="GOVERNED INVESTIGATION"
          title="Institutional Investigation Centre (IIS)"
          summary="IIS provides a governed environment for examining institutional questions that require structured reasoning, evidence coordination, temporal reconstruction, findings, conclusions and actions. An investigation may be initiated when a material question arises; it is not limited to claims that have already been verified or locked."
          responsibility="Own investigation case governance, scope, investigative reasoning records, findings, conclusions, actions and investigation reporting within the defined case authority."
          receives={["Investigation triggers, questions and case context.", "Canonical Registry references and evidence relationships.", "Claim scope and historical versions from Claim Operations.", "TVS verification references where relevant to the investigation question.", "Relevant Market Environment and Trust Intelligence outputs."]}
          owns={["Case identity, governance and investigation scope.", "Investigation plans, questions and review history.", "Findings, conclusions, recommendations and actions.", "Investigation reports and closure or reassessment context."]}
          enables={["Examine discrepancies, gaps, anomalies and unresolved matters.", "Reconstruct relevant event chronology from available evidence.", "Compare alternative explanations and document limitations.", "Preserve the reasoning and support behind investigative conclusions."]}
          boundary="IIS references canonical evidence, claims, market context and TI states; it does not create a second evidence repository or overwrite their source records. IIS does not make an allocator's investment decision, and its findings must pass applicable review and disclosure controls before external publication."
          accent="indigo"
        />

        <section className="border-t border-slate-200 py-12 sm:py-14">
          <SectionHeading
            eyebrow="Investigation lifecycle"
            title="From an unresolved question to a governed finding"
            description="The investigation process structures the question, the evidence examined, the analysis performed and the conclusions that are supportable. It preserves unresolved issues rather than forcing certainty where the evidence does not support it."
          />
          <div className="mt-7 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {[
              ["01", "Initiate", "Record the trigger, question, subject and reason for investigation."],
              ["02", "Govern & scope", "Establish authority, boundaries, objectives and relevant historical versions."],
              ["03", "Coordinate evidence", "Reference canonical records and identify additional evidence requirements."],
              ["04", "Reconstruct", "Build the relevant chronology and distinguish contemporaneous from later information."],
              ["05", "Examine", "Assess discrepancies, materiality, dependencies and alternative explanations."],
              ["06", "Find & conclude", "Record supported findings, conclusions, limitations and unresolved questions."],
              ["07", "Assign actions", "Record actions, owners, review requirements and follow-up."],
              ["08", "Report & close", "Produce governed outputs and preserve the case history."],
            ].map(([number, title, description]) => (
              <article key={number} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <span className="font-mono text-xs font-bold text-indigo-700">{number}</span>
                <h3 className="mt-3 text-base font-bold text-slate-950">{title}</h3>
                <p className="mt-2 text-sm leading-6 text-slate-600">{description}</p>
              </article>
            ))}
          </div>
          <div className="mt-5 rounded-2xl border border-amber-200 bg-amber-50 p-5">
            <h3 className="text-sm font-bold text-amber-950">Investigation is not a forced verdict</h3>
            <p className="mt-2 text-sm leading-7 text-amber-900">An investigation may conclude that a matter is supported, partially supported, unresolved or unable to be established within its scope. The record should preserve the evidence basis and limitations of the conclusion.</p>
          </div>
        </section>

        <DomainSection
          id="public-trust"
          number="07"
          eyebrow="EXTERNAL PRESENTATION & DISCLOSURE"
          title="Public Trust Layer: present authorized information externally"
          summary="The Public Trust Layer is the controlled external presentation, publication and verification environment. It consumes approved information from canonical TTL domains and makes audience-appropriate profiles, claims and artifacts available under defined disclosure rules."
          responsibility="Own profile presentation, publication selection, audience disclosure projections, publication snapshots, external sharing references and publication history."
          receives={["Fund, institution and strategy information authorized for presentation.", "Claim and TVS verification references with applicable scope.", "Permitted evidence provenance, TI assessment and IIS finding references.", "Approved report and artifact inputs from their owning services."]}
          owns={["Fund / Institution and Strategy Profile presentation.", "Public claim and verification record projections.", "Disclosure scope, approval and publication lifecycle.", "Versioned public snapshots and sharing references."]}
          enables={["Present an institution or strategy to an external audience.", "Allow claim-specific verification context to be inspected.", "Disclose permitted evidence coverage and limitations.", "Share approved reports, certificates and evidence packages."]}
          boundary="PTL is not an evidence repository, verification engine, market classifier, TI assessment engine or investigation system. It must not alter canonical source outputs. Public, allocator and restricted views are different disclosure projections; profile depth does not automatically grant access to raw evidence."
          accent="emerald"
        />

        <section className="border-t border-slate-200 py-12 sm:py-14">
          <SectionHeading
            eyebrow="PTL profile architecture"
            title="Understand the opportunity, examine the evidence, inspect further when authorized"
            description="The Fund / Institution and Strategy Profile uses three assessment layers. These describe depth of examination; they are not automatic public-access levels. Actual access depends on identity, purpose, explicit authorization and the disclosure policy for each record."
          />
          <div className="mt-7 grid gap-4 lg:grid-cols-3">
            {[
              ["LAYER 01", "Screening", "Understand the institution or strategy, its mandate, team, characteristics and the claims it presents. Establish whether it merits further examination under the reviewer's criteria."],
              ["LAYER 02", "Evidence assessment", "Examine provenance, source context, coverage, reconciliation, methodology, temporal relevance, support and limitations for the relevant representations."],
              ["LAYER 03", "Deeper due diligence", "Inspect permitted source records, calculations, lineage, historical timelines, discrepancies, approved findings and relevant assessment history."],
            ].map(([label, title, description], index) => (
              <div key={title} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <span className="text-[10px] font-bold uppercase tracking-[0.17em] text-emerald-700">{label}</span>
                <h3 className="mt-3 text-xl font-bold text-slate-950">{title}</h3>
                <p className="mt-3 text-sm leading-7 text-slate-600">{description}</p>
                <div className="mt-5 border-t border-slate-100 pt-3 text-xs font-semibold text-slate-500">Assessment depth {index + 1} of 3</div>
              </div>
            ))}
          </div>
          <div className="mt-6 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {ptlSubdomains.map((item) => (
              <div key={item.title} className="rounded-xl border border-emerald-100 bg-emerald-50/50 p-4">
                <h3 className="text-sm font-bold text-slate-950">{item.title}</h3>
                <p className="mt-2 text-sm leading-6 text-slate-600">{item.description}</p>
              </div>
            ))}
          </div>
        </section>

        <DomainSection
          id="administration"
          number="08"
          eyebrow="IDENTITY, ACCESS & PARTICIPATION GOVERNANCE"
          title="Administration: govern who can access and operate TTL"
          summary="Administration governs workspace identities, membership, domain-aware access, external participation, evidence requests, billing and workspace configuration. It provides the control environment for institutional operations without taking ownership of each domain's substantive records."
          responsibility="Manage workspace administration and authorization, and coordinate controlled participation by internal members and eligible external participants."
          receives={["Authenticated user and workspace identity information.", "Membership and invitation requests.", "Role, domain-access and scope assignments.", "IEAN participant and evidence-request information, plus billing and settings data."]}
          owns={["Workspace membership and access assignments.", "Role and permission governance within delegated authority.", "External participant and evidence-request administration through IEAN.", "Workspace settings, subscription entitlements and administrative history."]}
          enables={["Invite members and configure domain-level access.", "Separate Read-only and Operating access from elevated privileges.", "Manage external evidence participation without granting workspace membership.", "Maintain administrative, billing and access-governance oversight."]}
          boundary="Workspace membership and IEAN participation are separate. An external participant does not become a workspace member merely by responding to an evidence request. Workspace administration also cannot bypass canonical evidence, verification, investigation or publication controls."
          accent="emerald"
        />

        <section className="border-t border-slate-200 py-12 sm:py-14">
          <div className="grid gap-5 md:grid-cols-2">
            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <div className="text-[10px] font-bold uppercase tracking-[0.17em] text-blue-700">Internal identity</div>
              <h3 className="mt-3 text-lg font-bold text-slate-950">Workspace Members & Roles</h3>
              <p className="mt-2 text-sm leading-7 text-slate-600">Internal members receive workspace access according to assigned domain permissions, action privileges and applicable subject or record scope.</p>
            </div>
            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <div className="text-[10px] font-bold uppercase tracking-[0.17em] text-cyan-700">External participation</div>
              <h3 className="mt-3 text-lg font-bold text-slate-950">IEAN External Participants & Evidence Requests</h3>
              <p className="mt-2 text-sm leading-7 text-slate-600">Eligible external participants receive only the access needed to respond to a governed evidence request. Participation does not grant general access to workspace domains.</p>
            </div>
          </div>
        </section>

        <DomainSection
          id="dashboard"
          number="09"
          eyebrow="CROSS-DOMAIN VISIBILITY"
          title="Dashboard: make the authorized institutional picture accessible"
          summary="The Dashboard provides an entry point into relevant institutional information and operational states. It helps users orient themselves and navigate to the domain that owns the underlying record or workflow."
          responsibility="Present an authorized cross-domain overview and route users to the canonical domain records and operations behind each displayed state."
          receives={["Permitted summaries and status references from relevant TTL domains.", "Workspace-level operational and activity information.", "Role- and scope-filtered information for the current member.", "Links to relevant underlying records and workflows."]}
          owns={["Dashboard layout and presentation configuration.", "Cross-domain summary and navigation experience.", "User-facing overview state, subject to its source references."]}
          enables={["See relevant activity and matters requiring attention.", "Navigate to canonical records and domain workflows.", "Understand a permitted cross-domain overview without opening every subsystem.", "Orient different workspace roles to their authorized tasks."]}
          boundary="Dashboard is not the canonical owner of evidence, claims, market observations, assessments, investigations or publication records. It should not recalculate or silently reinterpret source-domain results."
          accent="blue"
        />

        <section id="case-study" className="scroll-mt-28 border-t border-slate-200 py-14 sm:py-16">
          <SectionHeading
            eyebrow="Integrated institutional example"
            title="A manager reports a 15% November return. What can an allocator establish?"
            description="This illustrative scenario shows how multiple TTL domains may contribute to one institutional examination. The figure is a manager-reported representation, not an assumed verification result. The workflow and result depend on the records, scope, methods and approvals actually available."
          />
          <div className="mt-7 rounded-2xl border border-slate-800 bg-slate-950 p-6 text-white sm:p-8">
            <div className="grid gap-6 md:grid-cols-[0.65fr_1.35fr] md:items-center">
              <div>
                <div className="text-[10px] font-bold uppercase tracking-[0.18em] text-cyan-200">Manager-reported figure</div>
                <div className="mt-2 text-5xl font-extrabold tracking-tight">15%</div>
                <div className="mt-2 text-sm text-slate-300">November return · illustrative claim</div>
              </div>
              <div className="grid gap-2 sm:grid-cols-3">
                {[
                  ["Manager report", "Reported performance"],
                  ["Broker records", "Trading and equity history"],
                  ["Administrator", "Capital and statement records"],
                ].map(([title, description]) => (
                  <div key={title} className="rounded-xl border border-white/10 bg-white/[0.055] p-4">
                    <div className="text-sm font-bold text-white">{title}</div>
                    <p className="mt-2 text-xs leading-5 text-slate-400">{description}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>
          <div className="mt-6 space-y-3">
            {caseStudySteps.map((step, index) => (
              <article key={step.title} className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-5 sm:grid-cols-[52px_1fr_1fr] sm:items-start">
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-50 font-mono text-xs font-bold text-blue-800">{String(index + 1).padStart(2, "0")}</span>
                <div>
                  <h3 className="text-sm font-bold text-slate-950">{step.title}</h3>
                  <div className="mt-1 text-[10px] font-bold uppercase tracking-[0.13em] text-blue-700">{step.domain}</div>
                </div>
                <p className="text-sm leading-7 text-slate-600">{step.description}</p>
              </article>
            ))}
          </div>
          <div className="mt-6 rounded-2xl border border-amber-200 bg-amber-50 p-5">
            <h3 className="text-sm font-bold text-amber-950">What the example must not assume</h3>
            <p className="mt-2 text-sm leading-7 text-amber-900">A difference between reports is not automatically evidence of misstatement. A deposit is not trading profit. A registered record is not automatically sufficient. The applicable return methodology, dates, capital movements, fees, valuations, source coverage and claim scope must be examined before a conclusion is reached.</p>
          </div>
        </section>

        <section id="outputs" className="scroll-mt-28 border-t border-slate-200 py-14 sm:py-16">
          <SectionHeading
            eyebrow="Outputs and artifacts"
            title="What the connected workflows may produce"
            description="TTL outputs depend on the capabilities implemented in a release, the source information available, the user's permissions and required approvals. The following describes output categories in the architecture; it is not a statement that every artifact is available to every customer today."
          />
          <div className="mt-8 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {outputItems.map((item, index) => (
              <div key={item.title} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <span className="font-mono text-[10px] font-bold text-blue-700">OUTPUT {String(index + 1).padStart(2, "0")}</span>
                <h3 className="mt-3 text-base font-bold text-slate-950">{item.title}</h3>
                <p className="mt-2 text-sm leading-7 text-slate-600">{item.description}</p>
              </div>
            ))}
          </div>
        </section>

        <section id="boundaries" className="scroll-mt-28 border-t border-slate-200 py-14 sm:py-16">
          <SectionHeading
            eyebrow="Trust boundaries"
            title="What TTL does — and what it does not claim to establish"
            description="Clear boundaries make the infrastructure more understandable and prevent a technical output from being mistaken for a broader assurance or investment conclusion."
          />
          <div className="mt-8 grid gap-3 md:grid-cols-2">
            {boundaries.map(([title, description]) => (
              <article key={title} className="rounded-2xl border border-slate-200 bg-white p-5">
                <h3 className="text-sm font-bold text-slate-950">{title}</h3>
                <p className="mt-2 text-sm leading-7 text-slate-600">{description}</p>
              </article>
            ))}
          </div>
          <div className="mt-6 rounded-2xl border border-slate-800 bg-slate-950 p-6 text-white">
            <h3 className="text-lg font-bold">Complement existing systems. Preserve professional judgment.</h3>
            <p className="mt-3 text-sm leading-7 text-slate-300">TTL is infrastructure software. It does not replace brokerage, custody, fund administration, investment management or the professional judgment of authorized decision-makers. It does not guarantee investment performance, future outcomes or capital allocation decisions.</p>
          </div>
        </section>

        <section className="border-t border-slate-200 py-14 sm:py-16">
          <SectionHeading
            eyebrow="Common questions"
            title="Understand the operating boundaries"
            description="These answers clarify how the domains relate and what their outputs mean."
          />
          <div className="mt-7 space-y-3">
            {faqs.map((item) => (
              <details key={item.question} className="group rounded-2xl border border-slate-200 bg-white p-5 open:border-blue-200 open:bg-blue-50/30">
                <summary className="flex cursor-pointer list-none items-center justify-between gap-4 text-sm font-bold text-slate-950 marker:hidden">
                  <span>{item.question}</span>
                  <span aria-hidden="true" className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full border border-slate-200 text-base text-slate-500 transition group-open:rotate-45">+</span>
                </summary>
                <p className="mt-4 max-w-4xl text-sm leading-7 text-slate-600">{item.answer}</p>
              </details>
            ))}
          </div>
        </section>

        <section className="border-t border-slate-200 py-14 sm:py-16">
          <div className="overflow-hidden rounded-[28px] border border-slate-800 bg-[#061329] p-7 text-white shadow-xl sm:p-10">
            <Eyebrow>Explore the infrastructure</Eyebrow>
            <h2 className="mt-3 max-w-3xl text-3xl font-extrabold tracking-tight sm:text-4xl">
              Understand the information behind institutional trust.
            </h2>
            <p className="mt-4 max-w-2xl text-sm leading-7 text-slate-300 sm:text-base">
              Explore the connected domains, review the operational guidebooks or discuss an institutional problem with the TTL team.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link href="/guidebooks" className="rounded-xl bg-white px-5 py-3 text-sm font-bold text-slate-950 transition hover:bg-slate-100">Explore Guidebooks</Link>
              <Link href="/" className="rounded-xl border border-white/25 px-5 py-3 text-sm font-bold text-white transition hover:bg-white/10">Return to TTL Home</Link>
              <a href="mailto:support@tradingtruthlayer.com?subject=TTL%20Institutional%20Demonstration" className="rounded-xl border border-cyan-300/40 bg-cyan-300/10 px-5 py-3 text-sm font-bold text-cyan-100 transition hover:bg-cyan-300/20">Request a Demonstration</a>
            </div>
          </div>
        </section>
      </div>
    </main>
  );
}
