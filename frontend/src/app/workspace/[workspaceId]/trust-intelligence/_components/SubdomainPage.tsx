"use client";

import type { TrustIntelligenceSubdomainResponse, TrustIntelligenceSubdomainSlug } from "@/lib/api";

import DomainShell from "./DomainShell";
import DomainPayload from "./DomainPayload";
import GraphGallery from "./GraphGallery";
import { PageError, PageLoading, useTrustIntelligenceSubdomain } from "./FetchBoundary";
import { pick, stringValue } from "./data";
import {
  CompositionDriversContent,
  CoverageConfidenceReadinessContent,
  CrossPillarContent,
  DecisionContextContent,
  InstitutionalStateContent,
  MaterialChangeContent,
  RevalidationContent,
  StabilityTrendContent,
} from "./SubdomainContent";
import type { TIRecord } from "./types";

const CONFIG: Record<TrustIntelligenceSubdomainSlug, { title: string; description: string }> = {
  "cross-pillar-state": {
    title: "Cross-Pillar State",
    description:
      "Canonical reconstruction of the governed state of the eleven lower pillars, including lifecycle, verification, freshness and dependency context.",
  },
  "institutional-state": {
    title: "Institutional Trust State",
    description:
      "Canonical institutional trust posture with explicit state identity, basis, historical relationship, confidence, readiness and limitations.",
  },
  "composition-drivers": {
    title: "Composition & Drivers",
    description:
      "State-based explanation of how lower-pillar postures compose into the institutional posture without unsupported numerical pillar weighting.",
  },
  "coverage-confidence-readiness": {
    title: "Coverage, Confidence & Readiness",
    description:
      "Separate institutional views of information coverage, confidence in the canonical basis and resulting readiness state.",
  },
  "stability-trend": {
    title: "Stability & Trend",
    description:
      "Current versus historical institutional state, supported transitions, stability, trend and temporal pressure.",
  },
  "material-change": {
    title: "Material Change & Trust Events",
    description:
      "Canonical observations of material change, affected pillars, event timing, impact context and revalidation implications.",
  },
  revalidation: {
    title: "Revalidation",
    description:
      "Institutional presentation of Temporal Trust revalidation requirements, trigger families, affected scope and open requests.",
  },
  "decision-context": {
    title: "Decision Context",
    description:
      "Institutional diligence delta, current versus prior state, changed dimensions, reliance context and explicit limitations.",
  },
};

function renderContent(slug: TrustIntelligenceSubdomainSlug, data: TIRecord) {
  switch (slug) {
    case "cross-pillar-state":
      return <CrossPillarContent data={data} />;
    case "institutional-state":
      return <InstitutionalStateContent data={data} />;
    case "composition-drivers":
      return <CompositionDriversContent data={data} />;
    case "coverage-confidence-readiness":
      return <CoverageConfidenceReadinessContent data={data} />;
    case "stability-trend":
      return <StabilityTrendContent data={data} />;
    case "material-change":
      return <MaterialChangeContent data={data} />;
    case "revalidation":
      return <RevalidationContent data={data} />;
    case "decision-context":
      return <DecisionContextContent data={data} />;
  }
}

export default function SubdomainPage({
  workspaceId,
  slug,
}: {
  workspaceId: number;
  slug: TrustIntelligenceSubdomainSlug;
}) {
  const { data: response, error, loading } = useTrustIntelligenceSubdomain(workspaceId, slug);
  const data = DomainPayload({ response: response as TrustIntelligenceSubdomainResponse | null });
  const metadata = response?.metadata ?? {};

  const state = pick(
    data,
    "current_state",
    "state",
    "status",
    "readiness_state",
    "observation_state",
  );
  const generatedAt = pick(
    data,
    "generated_at",
    "observed_at",
    "as_of",
  ) ?? (metadata as TIRecord)["generated_at"];

  const config = CONFIG[slug];

  return (
    <DomainShell
      workspaceId={workspaceId}
      current={slug}
      title={config.title}
      description={config.description}
      state={state}
      generatedAt={generatedAt}
    >
      {loading ? <PageLoading /> : null}
      {!loading && error ? <PageError message={error} /> : null}
      {!loading && !error ? (
        <>
          {renderContent(slug, data)}
          <div className="mt-6">
            <GraphGallery graphs={pick(data, "graphs", "graph_projections")} title={`${config.title} analytical views`} />
          </div>
          <div className="mt-6 rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4">
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Canonical domain discipline</div>
            <div className="mt-2 text-sm leading-6 text-slate-700">
              This surface renders canonical Trust Intelligence outputs. It does not calculate trust, confidence, readiness, materiality or revalidation scope in the browser.
            </div>
            <div className="mt-2 text-xs text-slate-500">Source: {stringValue((metadata as TIRecord)["source"], "Canonical Trust Intelligence")}</div>
          </div>
        </>
      ) : null}
    </DomainShell>
  );
}
