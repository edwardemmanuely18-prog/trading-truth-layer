import Link from "next/link";
import type { ReactNode } from "react";

type InstitutionalProfileSectionCoverageProps = {
  workspaceId: number;
  includedSections: string[];
  hasIecIdentity: boolean;
  activeRelationshipCount: number;
  sourceConnectionCount: number;
  sourceNodeCount: number;
  hasGovernanceSummary: boolean;
  hasFinancialSummary: boolean;
  hasTradingSummary: boolean;
  hasRiskSummary: boolean;
  mappedClaimVersionCount: number | null;
  hasTrustAssessment: boolean;
  ownershipContent?: ReactNode;
};

type SectionDefinition = {
  key: string;
  title: string;
  pillarMapping: string;
  profileState: "PARTIAL" | "NOT PRESENT IN PTL-01" | "SEPARATE WORKSPACE";
  currentContribution: (facts: InstitutionalProfileSectionCoverageProps) => string;
  remaining: string;
  href?: (workspaceId: number) => string;
  linkLabel?: string;
};

const SECTION_DEFINITIONS: SectionDefinition[] = [
  {
    key: "institutional_identity",
    title: "Institutional identity",
    pillarMapping: "P01 · Identity",
    profileState: "PARTIAL",
    currentContribution: (facts) => facts.hasIecIdentity
      ? "PTL subject identity and linked IEC institutional identity are presented."
      : "PTL subject identity is presented; a linked IEC identity is not available in this projection.",
    remaining: "Legal-entity identity, registration/authority evidence and identity continuity require their canonical source-backed projections.",
    href: () => "#identity-iec",
    linkLabel: "Inspect identity and IEC",
  },
  {
    key: "ownership_and_structure",
    title: "Ownership and structure",
    pillarMapping: "P01 · Identity · P06 · Governance",
    profileState: "PARTIAL",
    currentContribution: (facts) => facts.activeRelationshipCount > 0
      ? `${facts.activeRelationshipCount} active PTL subject relationship(s) are displayed. These are subject relationships, not proof of legal ownership or beneficial control; they represent governed institution/fund/strategy associations only.`
      : "No active PTL subject relationship is currently displayed. This does not establish that no ownership or control relationship exists.",
    remaining: "No canonical subject-level legal-entity or ownership source is currently mapped into PTL-01. Legal-entity structure, parent/subsidiary relationships, direct and indirect ownership, beneficial owners and control therefore remain unassessed here—not evidence of absence. Entity Discovery preserves raw source relationship assertions with Registry evidence references but does not assign legal semantics or turn them into accepted PTL relationships.",
    href: () => "#relationships",
    linkLabel: "Inspect fund and strategy links",
  },
  {
    key: "leadership_and_personnel",
    title: "Leadership and personnel",
    pillarMapping: "P01 · Identity · P06 · Governance · P11 · Reputation",
    profileState: "NOT PRESENT IN PTL-01",
    currentContribution: () => "No leadership/personnel read projection is currently rendered in the Institutional Profile.",
    remaining: "Key people, roles, decision rights, responsibilities, tenure and attributable experience require an audited canonical source and permission model.",
  },
  {
    key: "governance",
    title: "Governance",
    pillarMapping: "P06 · Governance · P07 · Due Diligence · P10 · Compliance",
    profileState: "PARTIAL",
    currentContribution: (facts) => facts.hasGovernanceSummary
      ? "Governance/Compliance Trust Intelligence summaries and bounded IEC grant/event context are presented."
      : "No governance/Compliance summary is currently available in the returned profile projection.",
    remaining: "Governance bodies, committees, control owners, policy implementation, operating effectiveness, incidents and remediation are not presented as a substantive dossier.",
    href: () => "#governance-compliance",
    linkLabel: "Inspect governance and compliance summary",
  },
  {
    key: "operational_arrangements",
    title: "Operational arrangements",
    pillarMapping: "P02 · Infrastructure · P05 · Risk · P06 · Governance · P10 · Compliance",
    profileState: "PARTIAL",
    currentContribution: (facts) => `${facts.sourceConnectionCount} IEC source connection(s) and ${facts.sourceNodeCount} source node(s) are represented where available. Connectivity metadata and capability discovery do not establish operating effectiveness or successful acquisition.`,
    remaining: "Administrator, custodian, banking, brokerage, execution and technology-provider roles, contractual scope and effective operating relationships are not presented as a complete institutional model.",
    href: () => "#identity-iec",
    linkLabel: "Inspect source topology",
  },
  {
    key: "investment_operations",
    title: "Investment operations",
    pillarMapping: "P02 · Infrastructure · P03 · Financial · P04 · Trading · P05 · Risk",
    profileState: "PARTIAL",
    currentContribution: (facts) => {
      const available = [facts.hasFinancialSummary ? "Financial" : null, facts.hasTradingSummary ? "Trading" : null, facts.hasRiskSummary ? "Risk" : null].filter(Boolean);
      return available.length
        ? `${available.join(", ")} Trust Intelligence summaries are presented from the exact mapped institutional assessment.`
        : "No Financial, Trading or Risk analytical summary is currently available in the returned profile projection.";
    },
    remaining: "Research, investment decision-making, portfolio construction, execution workflow, operational responsibilities and subject-specific performance/risk metrics remain incomplete.",
    href: () => "#financial-trading",
    linkLabel: "Inspect financial and trading summaries",
  },
  {
    key: "claims_and_representations",
    title: "Claims and representations",
    pillarMapping: "P01–P12 as assigned by Claim Operations; includes P08 Transparency and P09 Integrity where those are the claim's canonical pillars",
    profileState: "PARTIAL",
    currentContribution: (facts) => facts.mappedClaimVersionCount === null
      ? "Institutional claim projection is unavailable or has not been returned."
      : `${facts.mappedClaimVersionCount} mapped claim version(s) are included from explicit institutional IEC source-connection scope. CEI is shown as a bounded exact-version summary where available.`,
    remaining: "The safe profile projection does not expose complete claim scope/payload or the canonical claim-specific TVS result. Use PTL-02 for detailed claim and verification inspection.",
    href: (workspaceId) => `/workspace/${workspaceId}/public-trust-layer/public-claims-verification-records`,
    linkLabel: "Open PTL-02 Claims & Verification",
  },
  {
    key: "institutional_assessment",
    title: "Institutional assessment",
    pillarMapping: "P01–P11 lower pillars · P12 synthesis",
    profileState: "PARTIAL",
    currentContribution: (facts) => facts.hasTrustAssessment
      ? "The exact mapped P12 Trust Intelligence assessment and its returned lower-pillar summaries are presented."
      : "The exact mapped P12 Trust Intelligence assessment is not currently available in this profile projection.",
    remaining: "Detailed subdomain interpretation, historical assessment comparison, complete dependency explanations and audience-approved disclosure require their canonical source contracts.",
    href: () => "#trust-intelligence",
    linkLabel: "Inspect Trust Intelligence",
  },
  {
    key: "historical_development",
    title: "Historical development",
    pillarMapping: "Cross-pillar; each historical record retains its source pillar and scope",
    profileState: "SEPARATE WORKSPACE",
    currentContribution: () => "PTL-05 Historical Profile Intelligence exists as a separate capability; it is not assembled here as a complete institutional development history.",
    remaining: "Ownership, leadership, governance, provider and operating-model changes need a subject-bound, effective-dated history with source and as-known-at-the-time context.",
    href: (workspaceId) => `/workspace/${workspaceId}/public-trust-layer/historical-profile-intelligence`,
    linkLabel: "Open Historical Profile Intelligence",
  },
];

function stateClasses(state: SectionDefinition["profileState"]): string {
  if (state === "PARTIAL") return "border-amber-200 bg-amber-50 text-amber-800";
  if (state === "SEPARATE WORKSPACE") return "border-blue-200 bg-blue-50 text-blue-800";
  return "border-slate-200 bg-slate-100 text-slate-700";
}

export default function InstitutionalProfileSectionCoverage(props: InstitutionalProfileSectionCoverageProps) {
  const included = new Set(props.includedSections);
  const configuredInOrder = props.includedSections
    .map((key) => SECTION_DEFINITIONS.find((section) => section.key === key))
    .filter((section): section is SectionDefinition => Boolean(section));
  const notConfigured = SECTION_DEFINITIONS.filter((section) => !included.has(section.key));
  const orderedSections = [...configuredInOrder, ...notConfigured];

  return (
    <div className="mt-5 border-t border-slate-100 pt-5">
      <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-950">Institutional content and source coverage</h3>
          <p className="mt-1 max-w-4xl text-[10px] leading-5 text-slate-600">
            The nine configured sections are content destinations, not evidence of completeness. This matrix shows what PTL-01 currently presents, its canonical pillar relationships and the remaining source-backed content gaps.
          </p>
        </div>
        <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[9px] font-semibold text-slate-600">Read-only crosswalk</span>
      </div>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {orderedSections.map((section, index) => {
          const isIncluded = included.has(section.key);
          return (
            <article key={section.key} className={`min-w-0 rounded-xl border border-slate-200 bg-white p-4 ${section.key === "ownership_and_structure" ? "md:col-span-2 xl:col-span-3" : ""}`}>
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="text-[9px] font-bold uppercase tracking-[0.14em] text-blue-700">Institutional section {String(index + 1).padStart(2, "0")}</div>
                  <h4 className="mt-1 text-xs font-semibold text-slate-950">{section.title}</h4>
                </div>
                <div className="flex flex-wrap gap-1">
                  <span className={`rounded-full border px-2 py-1 text-[8px] font-bold uppercase tracking-wide ${stateClasses(section.profileState)}`}>{section.profileState}</span>
                  <span className={`rounded-full border px-2 py-1 text-[8px] font-bold uppercase tracking-wide ${isIncluded ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-slate-200 bg-slate-100 text-slate-600"}`}>{isIncluded ? "Included" : "Not included"}</span>
                </div>
              </div>

              <div className="mt-3">
                <div className="text-[8px] font-bold uppercase tracking-wide text-slate-500">Related canonical pillars</div>
                <p className="mt-1 text-[9px] leading-4 text-slate-700">{section.pillarMapping}</p>
              </div>

              <div className="mt-3 rounded-lg bg-slate-50 p-3">
                <div className="text-[8px] font-bold uppercase tracking-wide text-slate-500">Currently represented in PTL-01</div>
                <p className="mt-1 text-[9px] leading-4 text-slate-700">{section.currentContribution(props)}</p>
              </div>

              <div className="mt-3">
                <div className="text-[8px] font-bold uppercase tracking-wide text-slate-500">Remaining content requirement</div>
                <p className="mt-1 text-[9px] leading-4 text-slate-600">{section.remaining}</p>
              </div>

              {section.key === "ownership_and_structure" && props.ownershipContent ? (
                <div className="mt-3 border-t border-slate-100 pt-1" data-testid="ownership-declaration-in-coverage-row">
                  {props.ownershipContent}
                </div>
              ) : null}

              {section.href && section.linkLabel ? (
                <div className="mt-3 border-t border-slate-100 pt-2">
                  <Link href={section.href(props.workspaceId)} className="text-[9px] font-semibold text-blue-700 hover:underline">{section.linkLabel} →</Link>
                </div>
              ) : null}
            </article>
          );
        })}
      </div>

      <div className="mt-3 rounded-lg border border-blue-100 bg-blue-50/70 p-3 text-[9px] leading-5 text-blue-900">
        Pillar relationships are a presentation crosswalk only. They do not change canonical claim pillar assignments, create ownership evidence, establish assessment outcomes or grant disclosure permission. P12 remains the Trust Intelligence synthesis of P01–P11.
      </div>
    </div>
  );
}
