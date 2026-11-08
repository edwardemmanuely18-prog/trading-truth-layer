"use client";
import type { UCSClaimResponse } from "@/lib/api";
import { V2AnalyticalVisualizationGallery, type V2AnalyticalOutput, type V2VisualizationKind, } from "@/components/claim-operations/V2AnalyticalVisualizations";
import TrustIntelligenceTI01CrossPillarState from "@/components/trust-intelligence-v2/TrustIntelligenceTI01CrossPillarState";
import TrustIntelligenceTI02InstitutionalState from "@/components/trust-intelligence-v2/TrustIntelligenceTI02InstitutionalState";
import TrustIntelligenceTI03CompositionDrivers from "@/components/trust-intelligence-v2/TrustIntelligenceTI03CompositionDrivers";
import TrustIntelligenceTI04CoverageConfidence from "@/components/trust-intelligence-v2/TrustIntelligenceTI04CoverageConfidence";
import TrustIntelligenceTI05StabilityTrend from "@/components/trust-intelligence-v2/TrustIntelligenceTI05StabilityTrend";
import TrustIntelligenceTI06MaterialChange from "@/components/trust-intelligence-v2/TrustIntelligenceTI06MaterialChange";
import TrustIntelligenceTI07Revalidation from "@/components/trust-intelligence-v2/TrustIntelligenceTI07Revalidation";
import TrustIntelligenceTI08DecisionContext from "@/components/trust-intelligence-v2/TrustIntelligenceTI08DecisionContext";
export type UnknownRecord = Record<string, unknown>;
type Props = {
    response: UCSClaimResponse;
    workspaceId?: number;
};
const GRAPH_SPECS = [
    ["institutional_trust_state_timeline", "Institutional Trust State Timeline", "STATE_TIMELINE"],
    ["trust_pillar_matrix", "Trust Pillar Matrix", "CATEGORY_VALUE"],
    ["trust_composition_graph", "Trust Composition Graph", "RELATIONSHIP_GRAPH"],
    ["trust_state_determination_trace_graph", "State Determination Trace", "RELATIONSHIP_GRAPH"],
    ["trust_driver_interaction_graph", "Driver Interaction Graph", "RELATIONSHIP_GRAPH"],
    ["trust_layer_driver_heatmap", "Layer Driver Heatmap", "COMPOSITION"],
    ["trust_stability_timeline", "Trust Stability Timeline", "STATE_TIMELINE"],
    ["verification_coverage_graph", "Verification Coverage Graph", "RELATIONSHIP_GRAPH"],
    ["capital_allocation_readiness_state_graph", "Capital Allocation Readiness", "STATE_TIMELINE"],
    ["confidence_evidence_quality_graph", "Confidence / Evidence Quality", "CATEGORY_VALUE"],
    ["dependency_graph", "Cross-Pillar Dependency Graph", "RELATIONSHIP_GRAPH"],
    ["revalidation_graph", "Revalidation Graph", "RELATIONSHIP_GRAPH"],
] as const;
function isRecord(value: unknown): value is UnknownRecord {
    return !!value && typeof value === "object" && !Array.isArray(value);
}
function readRecord(...values: unknown[]): UnknownRecord | null {
    for (const value of values) {
        if (isRecord(value))
            return value;
    }
    return null;
}
function readArray(...values: unknown[]): unknown[] {
    for (const value of values) {
        if (Array.isArray(value))
            return value;
    }
    return [];
}
function text(value: unknown, fallback = "Not available"): string {
    if (value === null || value === undefined || value === "")
        return fallback;
    return typeof value === "string" ? value : String(value);
}
function stateTone(value: unknown): string {
    const normalized = text(value, "NOT_AVAILABLE").toUpperCase();
    if (["ESTABLISHED", "READY", "STABLE", "AVAILABLE"].includes(normalized))
        return "border-emerald-200 bg-emerald-50 text-emerald-900";
    if (["LIMITED", "CONDITIONAL", "WATCH", "REVALIDATION_REQUIRED"].includes(normalized))
        return "border-amber-200 bg-amber-50 text-amber-950";
    if (["INSUFFICIENT", "UNAVAILABLE", "BLOCKED"].includes(normalized))
        return "border-rose-200 bg-rose-50 text-rose-950";
    return "border-slate-200 bg-slate-50 text-slate-900";
}
function valueFromResponse(response: UCSClaimResponse): UnknownRecord {
    const state: UnknownRecord = (response.state as unknown as UnknownRecord) ?? {};
    const responseRecord = response as unknown as UnknownRecord;
    const direct = readRecord(state["trust_intelligence"], responseRecord["trust_intelligence"]);
    const analytics = readRecord(state["analytics"]) ?? {};
    const elite = readRecord(direct?.["elite_analytics"], direct?.["analytics"], analytics["trust_intelligence_elite"], state["trust_intelligence_elite"]);
    return {
        ...(direct ?? {}),
        ...(elite ? { elite_analytics: elite } : {}),
    };
}
export default function TrustIntelligenceClaimView({ response, workspaceId }: Props) {
    const value = valueFromResponse(response);
    const elite = readRecord(value["elite_analytics"]) ?? value;
    const canonical = readRecord(value["canonical_state"], elite["canonical_state"]);
    const readiness = readRecord(value["allocation_readiness"], value["capital_allocation_readiness"], canonical?.["readiness"], elite["allocation_readiness"]);
    const confidenceDimensions = readRecord(value["confidence_dimensions"], value["institutional_confidence_index"], canonical?.["confidence_dimensions"], elite["confidence_dimensions"]);
    const coverage = readRecord(value["coverage"], canonical?.["coverage"], elite["coverage"]);
    const dependencyHealth = readRecord(value["dependency_health"], canonical?.["dependency_health"], elite["dependency_health"]);
    const diligenceDelta = readRecord(value["diligence_delta"], elite["diligence_delta"]);
    const limitations = readArray(value["limitations"], canonical?.["limitations"], elite["limitations"]);
    const graphOutputs: V2AnalyticalOutput[] = [];
    for (const [key, label, kind] of GRAPH_SPECS) {
        const graph = elite[key];
        if (graph === undefined || graph === null)
            continue;
        graphOutputs.push({
            key: `trust_intelligence_${key}`,
            label,
            value: graph,
            source_system: "TRUST_INTELLIGENCE",
            domain: "TRUST_INTELLIGENCE",
            methodology: "Canonical Trust Intelligence elite graph projection",
            visualization: { kind: kind as V2VisualizationKind },
        });
    }
    const currentState = value["current_trust_state"] ?? canonical?.["current_state"] ?? elite["current_state"];
    const historicalState = value["historical_trust_state"] ?? canonical?.["historical_state"] ?? elite["historical_state"];
    const trend = value["trust_trend"] ?? canonical?.["trend"] ?? elite["trend"];
    const stability = value["trust_stability"] ?? canonical?.["stability"] ?? elite["stability"];
    const confidence = value["confidence"] ?? canonical?.["confidence"] ?? elite["confidence"];
    const readinessState = readiness?.["state"] ?? value["readiness"] ?? canonical?.["readiness_state"];
    const methodologyVersion = elite["methodology_version"];
    const responseRecord = response as unknown as UnknownRecord;
    const responseMetadata = readRecord(responseRecord["metadata"]);
    const resolvedWorkspaceId = Number(workspaceId ??
        response.claim.workspace_id ??
        responseRecord["workspace_id"] ??
        responseMetadata?.["workspace_id"] ??
        value["workspace_id"] ??
        canonical?.["workspace_id"] ??
        elite["workspace_id"] ??
        0);
    const subdomains = readRecord(value["subdomains"], elite["subdomains"]) ?? {};
    const ti01Data = readRecord(subdomains["TI-01"], subdomains["cross-pillar-state"], value["cross_pillar_state"]) ?? {};
    const ti06Data = readRecord(subdomains["TI-06"], subdomains["ti-06"], subdomains["material-change"], subdomains["material_change"], value["material_change"], elite["material_change"]) ?? {};
    // Prefer the dedicated TI-08 projection when available; retain the existing
    // elite analytics payload as a compatibility fallback for older snapshots.
    const ti08Data = readRecord(
        subdomains["TI-08"],
        subdomains["ti-08"],
        subdomains["decision-context"],
        subdomains["decision_context"],
        value["decision_context"],
        elite["decision_context"],
    ) ?? elite;
    const ti06ClaimId = response.claim.id ?? response.metadata.claim_id;
    const ti06VersionNumber = response.claim.version_number ?? response.metadata.version_number;
    const ti06Payload: UnknownRecord = {
        ...ti06Data,
        subdomain: ti06Data,
        workspace_id: resolvedWorkspaceId,
        claim_id: ti06ClaimId,
        version_number: ti06VersionNumber,
        metadata: {
            ...(responseMetadata ?? {}),
            workspace_id: resolvedWorkspaceId,
            claim_id: ti06ClaimId,
            version_number: ti06VersionNumber,
        },
    };
    const tiGraphs = readRecord(value["graphs"], elite["graphs"]) ?? {};
    return (<section className="space-y-6 rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">

      <div className="border-b border-slate-200 pb-5">

        <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-500">Elite institutional synthesis</div>

        <div className="mt-2 flex flex-wrap items-end justify-between gap-4">

          <div>

            <h2 className="text-2xl font-semibold tracking-tight text-slate-950">Trust Intelligence</h2>

            <p className="mt-2 max-w-4xl text-sm leading-6 text-slate-600">Canonical cross-pillar institutional state rendered directly from the materialized Trust Intelligence read model. The browser does not calculate trust, confidence, readiness, materiality or revalidation.</p>

          </div>

          <div className={`rounded-full border px-3 py-1 text-xs font-semibold ${stateTone(currentState)}`}>{text(currentState)}</div>

        </div>

      </div>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-6">

        <MetricCard label="Current state" value={currentState}/>

        <MetricCard label="Historical state" value={historicalState}/>

        <MetricCard label="Trend" value={trend}/>

        <MetricCard label="Stability" value={stability}/>

        <MetricCard label="Confidence" value={confidence}/>

        <MetricCard label="Readiness" value={readinessState}/>

      </div>

      <div className="grid gap-4 xl:grid-cols-3">

        <DataCard title="Confidence dimensions" value={confidenceDimensions}/>

        <DataCard title="Cross-pillar coverage" value={coverage}/>

        <DataCard title="Dependency health" value={dependencyHealth}/>

      </div>

      <div className="rounded-2xl border border-indigo-200 bg-indigo-50 p-5">

        <div className="text-[11px] font-semibold uppercase tracking-[0.15em] text-indigo-900">V2 analytical discipline</div>

        <div className="mt-2 grid gap-3 md:grid-cols-3 text-sm text-indigo-950">

          <div>Numeric averaging: <strong>disabled</strong></div>

          <div>Universal 0–100 trust score: <strong>not used</strong></div>

          <div>Browser-side trust calculation: <strong>disabled</strong></div>

        </div>

      </div>

      <div className="space-y-5">

        <section id="ti-01" className="scroll-mt-24">

          <TrustIntelligenceTI01CrossPillarState workspaceId={resolvedWorkspaceId} data={ti01Data} canonicalState={canonical ?? {}} graphs={tiGraphs}/>

        </section>

        <section id="ti-02" className="scroll-mt-24">

          <TrustIntelligenceTI02InstitutionalState workspaceId={resolvedWorkspaceId} data={elite} canonicalState={canonical ?? {}} graphs={tiGraphs}/>

        </section>

        <section id="ti-03" className="scroll-mt-24">

          <TrustIntelligenceTI03CompositionDrivers eliteAnalytics={elite} methodologyVersion={methodologyVersion}/>

        </section>

        <section id="ti-04" className="scroll-mt-24">

          <TrustIntelligenceTI04CoverageConfidence data={elite} graphs={tiGraphs} methodologyVersion={methodologyVersion}/>

        </section>

        <section id="ti-05" className="scroll-mt-24">

          <TrustIntelligenceTI05StabilityTrend eliteAnalytics={elite} methodologyVersion={methodologyVersion}/>

        </section>

        <section id="ti-06" className="scroll-mt-24">

          <TrustIntelligenceTI06MaterialChange workspaceId={resolvedWorkspaceId} payload={ti06Payload}/>

        </section>

        <section id="ti-07" className="scroll-mt-24">

          <TrustIntelligenceTI07Revalidation eliteAnalytics={elite} methodologyVersion={methodologyVersion}/>

        </section>

        <section id="ti-08" className="scroll-mt-24">

          <TrustIntelligenceTI08DecisionContext
            data={ti08Data}
            graphs={tiGraphs}
            canonicalState={canonical ?? {}}
            metadata={{ ...(responseMetadata ?? {}), methodology_version: responseMetadata?.["methodology_version"] ?? methodologyVersion }}
            temporalContext={readRecord(value["temporal_context"], elite["temporal_context"], canonical?.["temporal_context"]) ?? {}}
            workspaceId={resolvedWorkspaceId}
            claimId={response.claim.id ?? response.metadata.claim_id}
            versionNumber={response.claim.version_number ?? response.metadata.version_number}
          />

        </section>

      </div>

      <div className="grid gap-4 xl:grid-cols-2">

        <DataCard title="Diligence delta" value={diligenceDelta}/>

        <DataCard title="Canonical limitations" value={limitations}/>

      </div>

      {graphOutputs.length ? (<V2AnalyticalVisualizationGallery outputs={graphOutputs} title="Elite Trust Intelligence Graphs" description="Canonical graph projections from the backend. No browser-side trust arithmetic is performed." layout="profile_deck"/>) : (<div className="rounded-2xl border border-slate-200 bg-slate-50 p-5 text-sm text-slate-600">No canonical Trust Intelligence graph outputs are available in this snapshot.</div>)}

    </section>);
}
function MetricCard({ label, value }: {
    label: string;
    value: unknown;
}) {
    return (<div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">

      <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">{label}</div>

      <div className={`mt-2 text-base font-semibold ${stateTone(value).split(" ").at(-1)}`}>{text(value)}</div>

    </div>);
}
function DataCard({ title, value }: {
    title: string;
    value: unknown;
}) {
    return (<div className="rounded-2xl border border-slate-200 bg-white p-5">

      <div className="text-sm font-semibold text-slate-950">{title}</div>

      <pre className="mt-3 max-h-56 overflow-auto whitespace-pre-wrap text-xs leading-5 text-slate-600">{value == null ? "Not supplied" : JSON.stringify(value, null, 2)}</pre>

    </div>);
}
