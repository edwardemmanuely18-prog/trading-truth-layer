"use client";

import {
  V2AnalyticalVisualizationGallery,
  type V2AnalyticalOutput,
  type V2VisualizationKind,
} from "@/components/claim-operations/V2AnalyticalVisualizations";
import { isRecord } from "./TrustIntelligenceUtils";
import type { DomainPayload } from "./TrustIntelligenceDataBoundary";
import TrustIntelligencePillarStateTimeline from "./TrustIntelligencePillarStateTimeline";
import TrustIntelligenceAnalyticalMonitoringTimeline from "./TrustIntelligenceAnalyticalMonitoringTimeline";
import TrustIntelligenceAnalyticalRelationshipGraph from "./TrustIntelligenceAnalyticalRelationshipGraph";
import TrustIntelligenceAnalyticalCoverageMatrix from "./TrustIntelligenceAnalyticalCoverageMatrix";

type GraphSpec = {
  key: string;
  label: string;
  kind: V2VisualizationKind;
  family: string;
};

const GRAPH_SPECS: readonly GraphSpec[] = [
  {
    key: "institutional_trust_state_timeline",
    label: "Institutional State Timeline",
    kind: "STATE_TIMELINE",
    family: "institutional-state-timeline",
  },
  {
    key: "trust_pillar_matrix",
    label: "Pillar State Profile",
    kind: "CATEGORY_VALUE",
    family: "pillar-state-profile",
  },
  {
    key: "trust_composition_graph",
    label: "Trust Composition",
    kind: "RELATIONSHIP_GRAPH",
    family: "trust-composition",
  },
  {
    key: "trust_state_determination_trace_graph",
    label: "State Determination Trace",
    kind: "RELATIONSHIP_GRAPH",
    family: "state-determination-trace",
  },
  {
    key: "trust_driver_interaction_graph",
    label: "Driver Interaction Graph",
    kind: "RELATIONSHIP_GRAPH",
    family: "driver-interaction",
  },
  {
    key: "trust_layer_driver_heatmap",
    label: "Layer Driver Heatmap",
    kind: "COMPOSITION",
    family: "layer-driver-heatmap",
  },
  {
    key: "trust_stability_timeline",
    label: "Stability Timeline",
    kind: "STATE_TIMELINE",
    family: "stability-timeline",
  },
  {
    key: "verification_coverage_graph",
    label: "Verification Coverage",
    kind: "RELATIONSHIP_GRAPH",
    family: "verification-coverage",
  },
  {
    key: "capital_allocation_readiness_state_graph",
    label: "Allocation Readiness State",
    kind: "STATE_TIMELINE",
    family: "allocation-readiness",
  },
  {
    key: "confidence_evidence_quality_graph",
    label: "Confidence and Evidence Quality",
    kind: "CATEGORY_VALUE",
    family: "confidence-evidence-quality",
  },
  {
    key: "cross_pillar_dependency_graph",
    label: "Cross-Pillar Dependency",
    kind: "RELATIONSHIP_GRAPH",
    family: "cross-pillar-dependency",
  },
  {
    key: "trust_intelligence_dependency_graph",
    label: "Cross-Pillar Dependency",
    kind: "RELATIONSHIP_GRAPH",
    family: "cross-pillar-dependency",
  },
  {
    key: "dependency_graph",
    label: "Cross-Pillar Dependency",
    kind: "RELATIONSHIP_GRAPH",
    family: "cross-pillar-dependency",
  },
  {
    key: "pillar_intelligence_relationship_graph",
    label: "Pillar Intelligence Relationships",
    kind: "RELATIONSHIP_GRAPH",
    family: "pillar-intelligence",
  },
  {
    key: "revalidation_graph",
    label: "Revalidation Scope",
    kind: "RELATIONSHIP_GRAPH",
    family: "revalidation",
  },
];

function hasRenderableValue(value: unknown): boolean {
  if (value === undefined || value === null) return false;
  if (isRecord(value) && Object.keys(value).length === 0) return false;
  if (Array.isArray(value) && value.length === 0) return false;
  return true;
}

function graphValue(
  graphs: Record<string, unknown> | null | undefined,
  spec: GraphSpec,
): unknown {
  const value = graphs?.[spec.key];
  return hasRenderableValue(value) ? value : undefined;
}

export default function TrustIntelligenceGraphGallery({
  graphs,
  workspaceClaimMonitoring,
  analytical,
  data,
  title = "Institutional analytical views",
  visualizationTitle = title,
  overviewMode = false,
}: {
  graphs: Record<string, unknown> | null | undefined;
  workspaceClaimMonitoring?: Record<string, unknown> | null;
  analytical?: Record<string, unknown> | null;
  data?: DomainPayload;
  title?: string;
  visualizationTitle?: string;
  overviewMode?: boolean;
}) {
  const outputs: V2AnalyticalOutput[] = [];
  const seenFamilies = new Set<string>();
  for (const spec of GRAPH_SPECS) {
    const value = graphValue(graphs, spec);
    if (!hasRenderableValue(value)) continue;
    if (seenFamilies.has(spec.family)) continue;
    seenFamilies.add(spec.family);
    outputs.push({
      key: `trust_intelligence_${spec.key}`,
      label: spec.label,
      value,
      source_system: "TRUST_INTELLIGENCE",
      domain: "Institutional Trust",
      methodology: undefined,
      visualization: {
        kind: spec.kind,
      },
    });
  }

  const hasWorkspaceMonitoring = Boolean(workspaceClaimMonitoring && Object.keys(workspaceClaimMonitoring).length > 0);
  const hasGraphOutputs = outputs.length > 0;

  if (overviewMode) {
    if (!data) return null;
    return (
      <section className="space-y-5">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-[0_14px_34px_-28px_rgba(15,23,42,0.45)] sm:p-6">
          <div className="border-b border-slate-100 pb-4">
            <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-600">Institutional monitoring</div>
            <h2 className="mt-1 text-base font-semibold text-slate-950">Governed state, analytical activity, relationships and coverage</h2>
            <p className="mt-1 max-w-4xl text-sm leading-6 text-slate-600">
              Four complementary monitoring surfaces answer four different institutional questions: what changed in pillar state, what analytical observations occurred, how governed relationships connect, and where institutional coverage is strong or limited.
            </p>
          </div>
          <div className="pt-5">
            {hasWorkspaceMonitoring ? (
              <TrustIntelligencePillarStateTimeline
                workspaceClaimMonitoring={workspaceClaimMonitoring as Record<string, unknown>}
                workspaceTemporalMonitoring={isRecord(data.workspace_temporal_monitoring) ? data.workspace_temporal_monitoring : undefined}
              />
            ) : null}
          </div>
        </div>

        {analytical ? (
          <TrustIntelligenceAnalyticalMonitoringTimeline analytical={analytical} />
        ) : null}

        <TrustIntelligenceAnalyticalRelationshipGraph data={data} />
        <TrustIntelligenceAnalyticalCoverageMatrix data={data} />
      </section>
    );
  }

  if (!hasWorkspaceMonitoring && !hasGraphOutputs) return null;
  return (
    <section className="space-y-5">
      {hasWorkspaceMonitoring ? (
        <TrustIntelligencePillarStateTimeline
          workspaceClaimMonitoring={workspaceClaimMonitoring as Record<string, unknown>}
          workspaceTemporalMonitoring={data && isRecord(data.workspace_temporal_monitoring) ? data.workspace_temporal_monitoring : undefined}
        />
      ) : null}
      {hasGraphOutputs ? (
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-[0_14px_34px_-28px_rgba(15,23,42,0.45)] sm:p-6">
          <div className="border-b border-slate-100 pb-4">
            <div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-500">Analytical intelligence</div>
            <h2 className="mt-1 text-sm font-semibold text-slate-950">{title}</h2>
            <p className="mt-1 text-xs leading-5 text-slate-500">
              Institutional visualizations are rendered directly from governed outputs. The browser does not create trust, confidence, readiness or materiality calculations.
            </p>
          </div>
          <div className="pt-5">
            <V2AnalyticalVisualizationGallery
              outputs={outputs}
              title={visualizationTitle}
              description="Source-provided graph payloads are shown only where usable points or explicit relationships are available."
              layout="profile_deck"
            />
          </div>
        </section>
      ) : null}
    </section>
  );
}
