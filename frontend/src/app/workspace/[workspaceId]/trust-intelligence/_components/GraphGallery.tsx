"use client";

import {
  V2AnalyticalVisualizationGallery,
  type V2AnalyticalOutput,
  type V2VisualizationKind,
} from "@/components/claim-operations/V2AnalyticalVisualizations";

import { isRecord } from "./data";

const GRAPH_SPECS: Array<{ key: string; label: string; kind: V2VisualizationKind }> = [
  { key: "institutional_trust_state_timeline", label: "Institutional Trust State Timeline", kind: "STATE_TIMELINE" },
  { key: "trust_pillar_matrix", label: "Trust Pillar Matrix", kind: "CATEGORY_VALUE" },
  { key: "trust_composition_graph", label: "Trust Composition", kind: "RELATIONSHIP_GRAPH" },
  { key: "trust_stability_timeline", label: "Trust Stability Timeline", kind: "STATE_TIMELINE" },
  { key: "verification_coverage_graph", label: "Verification Coverage", kind: "RELATIONSHIP_GRAPH" },
  { key: "capital_allocation_readiness_state_graph", label: "Institutional Readiness State", kind: "STATE_TIMELINE" },
  { key: "confidence_evidence_quality_graph", label: "Confidence / Evidence Quality", kind: "CATEGORY_VALUE" },
  { key: "cross_pillar_dependency_graph", label: "Cross-Pillar Dependency", kind: "RELATIONSHIP_GRAPH" },
  { key: "dependency_graph", label: "Cross-Pillar Dependency", kind: "RELATIONSHIP_GRAPH" },
  { key: "revalidation_graph", label: "Revalidation", kind: "RELATIONSHIP_GRAPH" },
];

export default function GraphGallery({
  graphs,
  title = "Canonical analytical views",
}: {
  graphs: unknown;
  title?: string;
}) {
  if (!isRecord(graphs)) return null;

  const seen = new Set<string>();
  const outputs: V2AnalyticalOutput[] = [];

  for (const spec of GRAPH_SPECS) {
    const value = graphs[spec.key];
    if (value === undefined || value === null) continue;
    if (Array.isArray(value) && value.length === 0) continue;
    if (isRecord(value) && Object.keys(value).length === 0) continue;
    if (seen.has(spec.label)) continue;

    seen.add(spec.label);
    outputs.push({
      key: `trust_intelligence_${spec.key}`,
      label: spec.label,
      value,
      source_system: "TRUST_INTELLIGENCE",
      domain: "TRUST_INTELLIGENCE",
      methodology: "Canonical Trust Intelligence projection",
      visualization: { kind: spec.kind },
    });
  }

  if (!outputs.length) return null;

  return (
    <V2AnalyticalVisualizationGallery
      outputs={outputs}
      title={title}
      description="Canonical Trust Intelligence projections. The browser renders governed outputs and does not calculate institutional trust, confidence, readiness or materiality."
      layout="standard"
    />
  );
}
