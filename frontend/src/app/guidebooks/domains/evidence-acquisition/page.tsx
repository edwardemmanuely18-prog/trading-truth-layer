import type { Metadata } from "next";
import Link from "next/link";
import {
  Activity,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  CircleHelp,
  FileCheck2,
  Fingerprint,
  Layers3,
  Network,
  ShieldCheck,
  Workflow,
} from "lucide-react";
import GuidebooksPublicNavbar from "@/components/guidebooks/GuidebooksPublicNavbar";

export const metadata: Metadata = {
  title: "Evidence Acquisition | TTL V2 Domain Guidebook",
  description:
    "Public guidebook to Trading Truth Layer V2 Evidence Acquisition: sources, provider connections, engines, IEC, Windows Agent and acquisition controls.",
  alternates: {
    canonical: "https://www.tradingtruthlayer.com/guidebooks/domains/evidence-acquisition",
  },
  openGraph: {
    type: "article",
    title: "Evidence Acquisition | TTL V2 Domain Guidebook",
    description:
      "Understand source registration, provider connections, acquisition engines, institutional connectivity and evidence acquisition controls in TTL V2.",
    url: "https://www.tradingtruthlayer.com/guidebooks/domains/evidence-acquisition",
    siteName: "Trading Truth Layer",
  },
};

const contents = [
  ["purpose", "Purpose and scope"],
  ["architecture", "Domain architecture"],
  ["components", "Pages and operating components"],
  ["workflow", "Operating workflows"],
  ["windows-agent", "TTL Windows Agent"],
  ["controls", "Governance and control boundaries"],
  ["troubleshooting", "States and troubleshooting"],
  ["limitations", "Current product notes"],
];

function Section({
  id,
  eyebrow,
  title,
  children,
}: {
  id: string;
  eyebrow: string;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section id={id} className="scroll-mt-28 border-b border-slate-200 py-8 last:border-0">
      <p className="text-[9px] font-bold uppercase tracking-[0.18em] text-slate-400">{eyebrow}</p>
      <h2 className="mt-2 text-xl font-semibold tracking-tight text-slate-950 sm:text-2xl">{title}</h2>
      <div className="mt-4 space-y-4 text-sm leading-7 text-slate-650 [&_strong]:font-semibold [&_strong]:text-slate-900">
        {children}
      </div>
    </section>
  );
}

function Fact({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4">
      <p className="text-[9px] font-bold uppercase tracking-[0.15em] text-slate-400">{label}</p>
      <p className="mt-2 text-sm font-semibold text-slate-900">{value}</p>
    </div>
  );
}

function NumberedStep({
  number,
  title,
  children,
}: {
  number: string;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="grid gap-3 sm:grid-cols-[44px_minmax(0,1fr)]">
      <div className="grid h-10 w-10 place-items-center rounded-xl border border-slate-200 bg-slate-50 font-mono text-xs font-bold text-slate-500">{number}</div>
      <div>
        <h3 className="text-sm font-semibold text-slate-950">{title}</h3>
        <div className="mt-1 text-xs leading-6 text-slate-600">{children}</div>
      </div>
    </div>
  );
}

export default function EvidenceAcquisitionGuidebookPage() {
  return (
    <div className="min-h-screen bg-[#f5f7fa] text-slate-950">
      <GuidebooksPublicNavbar />
      <main className="mx-auto max-w-[1320px] px-4 pb-16 sm:px-6 lg:px-8">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 py-4">
          <Link href="/guidebooks" className="inline-flex items-center gap-2 text-xs font-semibold text-slate-600 hover:text-slate-950">
            <ArrowLeft className="h-3.5 w-3.5" /> Guidebook Centre
          </Link>
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-md border border-blue-200 bg-blue-50 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.12em] text-blue-800">Domain 01</span>
            <span className="rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1 text-[9px] font-bold uppercase tracking-[0.12em] text-amber-800">Public preview · live walkthrough pending</span>
          </div>
        </div>

        <header className="mt-6 overflow-hidden rounded-2xl bg-[#081426] text-white shadow-[0_18px_55px_rgba(2,8,23,0.13)]">
          <div className="grid gap-6 px-5 py-7 sm:px-8 lg:grid-cols-[minmax(0,1fr)_280px] lg:items-end lg:px-10 lg:py-9">
            <div>
              <div className="flex items-center gap-2 text-[9px] font-bold uppercase tracking-[0.2em] text-cyan-200">
                <Layers3 className="h-4 w-4" /> TTL V2 · Domain guidebook
              </div>
              <h1 className="mt-4 text-3xl font-semibold tracking-tight sm:text-4xl">Evidence Acquisition</h1>
              <p className="mt-3 max-w-3xl text-sm leading-7 text-slate-300">
                How Trading Truth Layer identifies supported information sources, manages workspace provider connections and coordinates acquisition-related capabilities while preserving source identity, authorization and evidence ownership.
              </p>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div className="rounded-xl border border-white/10 bg-white/[0.05] p-3">
                <p className="text-[8px] font-bold uppercase tracking-[0.15em] text-slate-400">Document ID</p>
                <p className="mt-1 text-xs font-semibold text-white">TTL-GB-DOM-01</p>
              </div>
              <div className="rounded-xl border border-white/10 bg-white/[0.05] p-3">
                <p className="text-[8px] font-bold uppercase tracking-[0.15em] text-slate-400">Version</p>
                <p className="mt-1 text-xs font-semibold text-white">0.9 · Preview</p>
              </div>
              <div className="rounded-xl border border-white/10 bg-white/[0.05] p-3">
                <p className="text-[8px] font-bold uppercase tracking-[0.15em] text-slate-400">Product</p>
                <p className="mt-1 text-xs font-semibold text-white">TTL V2</p>
              </div>
              <div className="rounded-xl border border-white/10 bg-white/[0.05] p-3">
                <p className="text-[8px] font-bold uppercase tracking-[0.15em] text-slate-400">Review basis</p>
                <p className="mt-1 text-xs font-semibold text-white">Code + UI review</p>
              </div>
            </div>
          </div>
        </header>

        <div className="mt-4 grid gap-3 md:grid-cols-3">
          <Fact label="Domain responsibility" value="Source connectivity and acquisition" />
          <Fact label="Primary records" value="Sources and provider connections" />
          <Fact label="Canonical evidence owner" value="Evidence Registry" />
        </div>

        <div className="mt-5 grid gap-5 lg:grid-cols-[250px_minmax(0,1fr)]">
          <aside className="h-fit rounded-xl border border-slate-200 bg-white p-4 lg:sticky lg:top-5">
            <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-slate-400">On this page</p>
            <nav className="mt-3 space-y-1" aria-label="Evidence Acquisition guidebook contents">
              {contents.map(([id, label], index) => (
                <a key={id} href={`#${id}`} className="flex items-center gap-2 rounded-lg px-2.5 py-2 text-xs font-medium text-slate-600 transition hover:bg-slate-50 hover:text-slate-950">
                  <span className="font-mono text-[9px] text-slate-400">{String(index + 1).padStart(2, "0")}</span>
                  {label}
                </a>
              ))}
            </nav>
            <div className="mt-5 border-t border-slate-100 pt-4">
              <p className="text-[9px] font-bold uppercase tracking-[0.13em] text-slate-400">Related domains</p>
              <Link href="/guidebooks" className="mt-2 inline-flex items-center gap-1.5 text-xs font-semibold text-blue-800 hover:text-blue-950">Browse all domains <ArrowRight className="h-3 w-3" /></Link>
            </div>
          </aside>

          <article className="min-w-0 rounded-xl border border-slate-200 bg-white px-5 sm:px-8">
            <Section id="purpose" eyebrow="01 · Domain responsibility" title="Purpose and scope">
              <p>
                Evidence Acquisition is the TTL domain responsible for the source-facing and provider-connection capabilities used to bring supported institutional information into governed workflows. It covers source identities, acquisition engines, connection configuration, connection verification, synchronization requests and acquisition-related runtime components.
              </p>
              <p>
                The domain helps institutions answer four operational questions: <strong>what sources are available, which provider identities are registered, which workspace connections are configured and verified, and what acquisition activity has been reported?</strong>
              </p>
              <p>
                Evidence Acquisition does not own every downstream decision about the information it receives. Evidence identity, canonical registration, lifecycle and integrity remain responsibilities of the Evidence Registry. Claim scope and claim verification belong to Claim Operations and its Trading Verification System (TVS).
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-4">
                  <div className="flex items-center gap-2 text-xs font-semibold text-emerald-900"><CheckCircle2 className="h-4 w-4" /> Within this domain</div>
                  <p className="mt-2 text-xs leading-5 text-emerald-900/80">Source identities, provider connections, engine access, device pairing, synchronization controls and acquisition diagnostics.</p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <div className="flex items-center gap-2 text-xs font-semibold text-slate-900"><Fingerprint className="h-4 w-4" /> Outside its ownership</div>
                  <p className="mt-2 text-xs leading-5 text-slate-600">Canonical evidence lifecycle, claim validity, institutional trust synthesis and investigation conclusions.</p>
                </div>
              </div>
            </Section>

            <Section id="architecture" eyebrow="02 · Architectural position" title="Domain architecture">
              <p>Evidence Acquisition contains multiple cooperating components. They must not be treated as interchangeable records or as one single connection state.</p>
              <div className="space-y-3">
                <NumberedStep number="01" title="Provider and source definitions">The runtime source registry describes provider identities, their engine association, provider type and runtime/certification metadata. A listed source is not the same thing as a configured workspace connection.</NumberedStep>
                <NumberedStep number="02" title="Acquisition engines">The current provider-connection model includes Desktop Trading, Gateway and Financial engines. Provider Reporting is exposed as a separate reporting route. Engine entitlement and runtime readiness are distinct signals.</NumberedStep>
                <NumberedStep number="03" title="Workspace Provider Connections">A workspace connection stores the configured provider identity and environment. Its connection status, health and verification result are tracked independently.</NumberedStep>
                <NumberedStep number="04" title="Institutional Evidence Connectivity (IEC)">IEC registers institutional identity, source topology and authorization metadata. The live page explicitly states that general acquisition execution is disabled there; provider connections are managed separately.</NumberedStep>
                <NumberedStep number="05" title="TTL Windows Agent">The Agent is a customer-side Windows runtime and device identity used for supported Desktop discovery and bridge workflows. Pairing an Agent does not itself create a broker connection.</NumberedStep>
              </div>
              <div className="mt-4 rounded-xl border border-blue-200 bg-blue-50/70 p-4">
                <p className="text-xs font-semibold text-blue-950">Ownership boundary</p>
                <p className="mt-1 text-xs leading-5 text-blue-950/85">Provider identity ≠ workspace provider connection ≠ paired Windows device ≠ canonical evidence record. Each has its own lifecycle and authorization checks.</p>
              </div>
            </Section>

            <Section id="components" eyebrow="03 · Product surface" title="Pages and operating components">
              <div className="space-y-4">
                <div className="border-b border-slate-100 pb-4">
                  <h3 className="text-sm font-semibold text-slate-950">Evidence Acquisition overview</h3>
                  <p className="mt-1 text-xs leading-6 text-slate-600">The workspace overview summarizes engine entitlement/runtime signals, provider and connection counts, synchronization activity and evidence-footprint information. It explicitly reports runtime registration separately from persisted workspace connections.</p>
                </div>
                <div className="border-b border-slate-100 pb-4">
                  <h3 className="text-sm font-semibold text-slate-950">Sources</h3>
                  <p className="mt-1 text-xs leading-6 text-slate-600">The Sources page is a read-only workspace projection. It shows provider identities, engine association, runtime registration, adapter certification flags, configured/connected/healthy/verified connection counts, synchronization summaries and separately reported Evidence Registry footprint.</p>
                </div>
                <div className="border-b border-slate-100 pb-4">
                  <h3 className="text-sm font-semibold text-slate-950">Provider Connections</h3>
                  <p className="mt-1 text-xs leading-6 text-slate-600">The overview and engine workspaces manage persisted provider connections. Available operations include verification, synchronization, bridge preparation where supported, and deletion. Synchronization is disabled until the connection is verified. Engine entitlement is checked before non-delete operations.</p>
                </div>
                <div className="border-b border-slate-100 pb-4">
                  <h3 className="text-sm font-semibold text-slate-950">Institutional Evidence Connectivity (IEC)</h3>
                  <p className="mt-1 text-xs leading-6 text-slate-600">The IEC landing page creates and lists institutional identity profiles, associates provider-source context and surfaces connectivity exceptions. It states that no evidence is written from this page and general acquisition is disabled here.</p>
                </div>
                <div className="border-b border-slate-100 pb-4">
                  <h3 className="text-sm font-semibold text-slate-950">TTL Windows Agent</h3>
                  <p className="mt-1 text-xs leading-6 text-slate-600">The Agent control plane lists paired installations, device status, heartbeat/last-seen information, detected installed and running providers, release availability and revocation controls.</p>
                </div>
                <div className="border-b border-slate-100 pb-4">
                  <h3 className="text-sm font-semibold text-slate-950">Adapter Registry</h3>
                  <p className="mt-1 text-xs leading-6 text-slate-600">A workspace route exists, but the current deployed view uses a legacy adapter catalogue and trust/synchronization labels. Treat it as a compatibility surface under review, not as the authoritative source for verified provider state. Use the current Sources and Provider Connections projections for those distinctions.</p>
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-slate-950">Diagnostics</h3>
                  <p className="mt-1 text-xs leading-6 text-slate-600">The current deployed page is a reserved placeholder rather than an operational diagnostics console. Do not infer runtime health from the existence of the route. A replacement read-only diagnostics implementation is being reviewed separately and is not yet part of the live product.</p>
                </div>
              </div>
            </Section>

            <Section id="workflow" eyebrow="04 · Operating model" title="Core operating workflows">
              <div className="space-y-5">
                <div>
                  <h3 className="text-sm font-semibold text-slate-950">A. Establishing a provider connection</h3>
                  <div className="mt-3 space-y-3">
                    <NumberedStep number="01" title="Identify the provider">Use Sources to confirm that the provider identity is listed and associated with the intended acquisition engine.</NumberedStep>
                    <NumberedStep number="02" title="Check access and engine availability">The workspace operator must have the required workspace/domain capability, and the selected engine must be available under the workspace entitlement.</NumberedStep>
                    <NumberedStep number="03" title="Configure the workspace connection">Open the relevant Provider Connections engine workspace and configure the provider connection using the supported provider-specific setup.</NumberedStep>
                    <NumberedStep number="04" title="Verify the connection">Run provider verification and review the returned verification outcome. A configured or connected state alone is not a verification result.</NumberedStep>
                    <NumberedStep number="05" title="Request synchronization">Only after the connection is verified can synchronization be requested. A successful request is not, by itself, proof that a batch completed or that canonical evidence records were registered.</NumberedStep>
                    <NumberedStep number="06" title="Review downstream evidence">Check the reported synchronization outcome and then inspect the Evidence Registry for canonical records. Acquisition status and Registry lifecycle remain separate.</NumberedStep>
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <h3 className="text-sm font-semibold text-slate-950">B. Registering an institution in IEC</h3>
                  <p className="mt-2 text-xs leading-6 text-slate-600">An authorized operator creates an institutional identity profile using the legal institution name, institution type, jurisdiction and operating model. Provider sources are attached separately from existing canonical Provider Source Context (PSC) identities. IEC registration creates the institutional profile; it does not itself execute general acquisition or create evidence.</p>
                </div>
              </div>
            </Section>

            <Section id="windows-agent" eyebrow="05 · Desktop connectivity" title="TTL Windows Agent">
              <p>The Agent supports customer-side Windows runtime discovery for supported Desktop trading applications. The current user instructions describe a UI-driven activation process and do not require PowerShell or console commands.</p>
              <div className="space-y-3">
                <NumberedStep number="01" title="Install a published customer release">Use a release surfaced by TTL's Agent page. The page only treats a release as customer-downloadable when it is published, non-prerelease and contains the installer, checksum and build-type marker assets, with signing and checksum requirements satisfied.</NumberedStep>
                <NumberedStep number="02" title="Start the Agent on Windows">Launch TTLWindowsAgent.exe. Its first-run window displays a short activation code.</NumberedStep>
                <NumberedStep number="03" title="Approve the device in TTL">Open the Desktop provider setup page, enter the activation code, review the discovered computer and approve it.</NumberedStep>
                <NumberedStep number="04" title="Create the provider connection separately">Device approval registers the computer only. It does not authenticate a broker account, create a provider connection or authorize trading operations.</NumberedStep>
                <NumberedStep number="05" title="Monitor and revoke when required">The Agent register exposes paired device records, last-seen/heartbeat state, discovered installed/running provider counts and revocation. “Active” means not revoked; it does not necessarily mean the Agent is currently online.</NumberedStep>
              </div>
              <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50/70 p-4">
                <p className="text-xs font-semibold text-amber-950">Revocation boundary</p>
                <p className="mt-1 text-xs leading-5 text-amber-900">Revoking an Agent prevents its token from authenticating again. The UI states that this does not delete provider connections or trading evidence.</p>
              </div>
            </Section>

            <Section id="controls" eyebrow="06 · Governance" title="Governance and control boundaries">
              <ul className="list-disc space-y-2 pl-5 text-xs leading-6 text-slate-600">
                <li><strong>Workspace authorization:</strong> internal pages and operations require an authenticated workspace context and the relevant domain/page capabilities.</li>
                <li><strong>Commercial entitlement:</strong> engine and provider capabilities may be plan/entitlement-gated separately from workspace membership.</li>
                <li><strong>Provider verification:</strong> a provider connection must be verified before synchronization can be requested.</li>
                <li><strong>Device authorization:</strong> Windows Agent approval registers a device and is separate from provider-account authentication.</li>
                <li><strong>Source topology:</strong> IEC connects institutional identity to canonical provider source context; it does not bypass backend authorization.</li>
                <li><strong>Evidence ownership:</strong> acquisition and synchronization do not replace Evidence Registry identity, lineage and lifecycle controls.</li>
                <li><strong>Claim ownership:</strong> provider verification is not a Trading Verification System (TVS) claim verdict.</li>
              </ul>
            </Section>

            <Section id="troubleshooting" eyebrow="07 · Operational interpretation" title="States and troubleshooting">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[620px] border-collapse text-left text-xs">
                  <thead className="bg-slate-50 text-[9px] font-bold uppercase tracking-[0.12em] text-slate-500">
                    <tr>{["Observed state", "What it means", "What to examine next"].map(x => <th key={x} className="px-3 py-3">{x}</th>)}</tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-slate-600">
                    <tr><td className="px-3 py-3 font-semibold text-slate-900">Registered, not connected</td><td className="px-3 py-3">Provider identity exists, but no active workspace connection is reported.</td><td className="px-3 py-3">Provider connection configuration and required engine entitlement.</td></tr>
                    <tr><td className="px-3 py-3 font-semibold text-slate-900">Connected, not verified</td><td className="px-3 py-3">A connection reports connected state but has no successful verification result.</td><td className="px-3 py-3">Run verification and examine provider-specific details.</td></tr>
                    <tr><td className="px-3 py-3 font-semibold text-slate-900">Verified, not synchronized</td><td className="px-3 py-3">Verification exists; synchronization has not been requested or completed.</td><td className="px-3 py-3">Request synchronization and inspect the resulting session/batch record.</td></tr>
                    <tr><td className="px-3 py-3 font-semibold text-slate-900">Agent active, heartbeat stale</td><td className="px-3 py-3">The device is not revoked, but a recent online heartbeat is not established.</td><td className="px-3 py-3">Check the Agent process, network and last-seen details.</td></tr>
                    <tr><td className="px-3 py-3 font-semibold text-slate-900">Evidence not visible in Registry</td><td className="px-3 py-3">A connection or sync status does not prove that canonical evidence registration completed.</td><td className="px-3 py-3">Inspect sync outcome, batch/session details and Registry lifecycle state.</td></tr>
                  </tbody>
                </table>
              </div>
            </Section>

            <Section id="limitations" eyebrow="08 · Documentation status" title="Current product notes and verification limits">
              <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4">
                <div className="flex items-center gap-2 text-xs font-semibold text-amber-950"><CircleHelp className="h-4 w-4" /> Preview status</div>
                <p className="mt-2 text-xs leading-6 text-amber-900">This edition is based on the current main-branch frontend and backend implementation review. An authenticated end-to-end walkthrough of every Evidence Acquisition page and action has not yet been completed. The guidebook is therefore a public preview, not a final operational certification of every provider integration.</p>
              </div>
              <p>
                Two current page-level limitations are recorded: the deployed Adapter Registry still uses a legacy catalogue presentation and should not be treated as the source of truth for provider verification; the deployed Diagnostics route is a placeholder. Any replacement implementation must pass its own acceptance tests before the guidebook is revised to describe it as live.
              </p>
              <p>
                The older Sync Jobs route exists in the application tree but is not treated here as the primary V2 operating workflow. The canonical workflow described in this guidebook begins with Sources and Provider Connections and follows the current verification-before-synchronization control.
              </p>
              <p className="text-xs text-slate-500">Last implementation review: 21 December 2026 · Product edition: TTL V2 · Document ID: TTL-GB-DOM-01.</p>
            </Section>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 py-6">
              <Link href="/guidebooks" className="inline-flex items-center gap-2 text-xs font-semibold text-slate-600 hover:text-slate-950"><ArrowLeft className="h-3.5 w-3.5" /> Back to Guidebook Centre</Link>
              <Link href="/how-it-works" className="inline-flex items-center gap-2 text-xs font-semibold text-blue-800 hover:text-blue-950">Understand the wider TTL architecture <ArrowRight className="h-3.5 w-3.5" /></Link>
            </div>
          </article>
        </div>
      </main>
    </div>
  );
}
