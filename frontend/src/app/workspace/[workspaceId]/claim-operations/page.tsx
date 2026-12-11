"use client";

import Link from "next/link";
import { useParams } from "next/navigation";

import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
import ClaimOperationsPageShell, {
  Metric,
  Panel,
} from "@/components/claim-operations/ClaimOperationsShell";
import { CLAIM_PROFILES, UCS_CHAPTERS } from "@/components/claim-operations/ucsV2Model";

const SUBDOMAIN_CARDS = [
  {
    href: "builder",
    title: "Claim Builder",
    label: "Institutional Claim Authoring",
    description:
      "Define the institutional question, evidence requirements, authority, scope, verification method, sufficiency, materiality, freshness and reliance posture.",
  },
  {
    href: "library",
    title: "Claim Library",
    label: "Institutional Claim Governance",
    description:
      "Govern lifecycle, versions, lineage and canonical UCS routing for every workspace claim.",
  },
  {
    href: "evidence-review",
    title: "Evidence Review",
    label: "Institutional Due Diligence",
    description:
      "Review claim-specific evidence sufficiency, coverage, freshness, authority, dependencies, conflicts and verification readiness.",
  },
  {
    href: "schema-registry",
    title: "Schema Registry",
    label: "Institutional Workspace Governance",
    description:
      "Govern claim capacity, permissions, verification posture and the 12 canonical pillar definitions.",
  },
  {
    href: "templates",
    title: "Templates",
    label: "Institutional Blueprint Registry",
    description:
      "Standardize complete claim methodologies and recurring verification workflows without reducing templates to saved form values.",
  },
];

export default function ClaimOperationsOverviewPage() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);

  return (
    <EntitlementPageGate
      entitlementKey="feature.claim_operations.page.overview.access"
      featureLabel="Claim Operations Overview"
    >
    <ClaimOperationsPageShell
      workspaceId={workspaceId}
      current="overview"
      eyebrow="Institutional Claim Operations"
      title="Claim Operations"
      description="The operational domain for establishing canonical institutional claims. Claim Operations / UCS owns claim identity, purpose, evidence requirements, authority model, scope, verification method, sufficiency, materiality, freshness, decision context, consumers and lifecycle."
    >
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <Metric
          label="Trust Pillars"
          value="12"
          detail="Institutional questions across four trust layers"
        />
        <Metric
          label="Universal Chapters"
          value="12"
          detail="Every claim uses the same canonical composition"
        />
        <Metric
          label="Subdomains"
          value="5"
          detail="Builder, Library, Evidence Review, Registry, Templates"
        />
        <Metric
          label="Canonical Read Model"
          value="UCS"
          detail="Claim-specific state is served through the bounded route"
        />
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-[1.3fr_0.8fr]">
        <Panel
          title="Claim Operations workflow"
          description="The workflow is the UCS lifecycle, not a collection of disconnected CRUD pages."
        >
          <div className="grid gap-3 md:grid-cols-2">
            {SUBDOMAIN_CARDS.map((card, index) => (
              <Link
                key={card.href}
                href={`/workspace/${workspaceId}/claim-operations/${card.href}`}
                className="rounded-2xl border border-slate-200 p-5 transition hover:border-slate-300 hover:bg-slate-50"
              >
                <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-400">
                  0{index + 1}
                </div>
                <div className="mt-2 text-lg font-semibold text-slate-950">
                  {card.title}
                </div>
                <div className="mt-1 text-xs font-semibold uppercase tracking-[0.12em] text-slate-400">
                  {card.label}
                </div>
                <p className="mt-3 text-sm leading-6 text-slate-600">
                  {card.description}
                </p>
              </Link>
            ))}
          </div>
        </Panel>

        <Panel
          title="Canonical lifecycle"
          description="Historical state is preserved while current state is revalidated over time."
        >
          <div className="space-y-2">
            {[
              "Evidence",
              "Claim",
              "Verification",
              "Investigation",
              "Decision Impact",
              "Public Trust / Reporting",
            ].map((stage, index) => (
              <div
                key={stage}
                className="grid grid-cols-[36px_1fr] items-center gap-3 rounded-xl border border-slate-100 bg-slate-50 px-3 py-3"
              >
                <span className="text-xs font-semibold text-slate-400">
                  {index + 1}
                </span>
                <span className="text-sm font-semibold text-slate-800">
                  {stage}
                </span>
              </div>
            ))}
          </div>
        </Panel>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Panel
          title="Canonical claim composition"
          description="The same twelve chapters apply to all claim types."
        >
          <div className="grid gap-2 sm:grid-cols-2">
            {UCS_CHAPTERS.map(([number, name]) => (
              <div
                key={number}
                className="rounded-xl border border-slate-200 px-4 py-3"
              >
                <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                  Chapter {number}
                </div>
                <div className="mt-1 text-sm font-semibold text-slate-800">
                  {name}
                </div>
              </div>
            ))}
          </div>
        </Panel>

        <Panel
          title="Twelve claim types"
          description="Claim types are institutional questions, not twelve separate navigation domains."
        >
          <div className="space-y-2">
            {CLAIM_PROFILES.map((profile) => (
              <Link
                key={profile.type}
                href={`/workspace/${workspaceId}/claim-operations/builder?claim_type=${profile.type}`}
                className="flex items-center justify-between rounded-xl border border-slate-200 px-4 py-3 hover:bg-slate-50"
              >
                <div>
                  <div className="text-sm font-semibold text-slate-900">
                    {profile.pillarNumber}. {profile.label}
                  </div>
                  <div className="mt-1 text-xs text-slate-500">
                    {profile.institutionalQuestion}
                  </div>
                </div>
                <span className="text-slate-300">→</span>
              </Link>
            ))}
          </div>
        </Panel>
      </div>

      <div className="mt-6 rounded-3xl border border-blue-200 bg-blue-50 p-6">
        <div className="text-sm font-semibold text-blue-950">
          UCS boundary
        </div>
        <p className="mt-2 max-w-5xl text-sm leading-7 text-blue-900/80">
          Claim Operations does not replace Evidence Acquisition, Evidence
          Registry, TVS, Evidence Graph, IIS or Trust Intelligence. It defines
          the claim those domains establish and consumes their canonical
          outputs through explicit boundaries.
        </p>
      </div>
    </ClaimOperationsPageShell>
    </EntitlementPageGate>
  );
}
