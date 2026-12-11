"use client";

import { useTIWorkspacePresentation } from "./TrustIntelligenceWorkspaceFormatting";

import { useEffect, useState } from "react";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";
import type { TrustIntelligenceSubdomainSlug } from "@/lib/api";
import {
  useTrustIntelligenceSubdomain,
  NoCanonicalState,
  PageError,
  PageLoading,
  unwrapSubdomainData,
} from "./TrustIntelligenceDataBoundary";
import TrustIntelligenceSubdomainSurface from "./TrustIntelligenceSubdomainSurface";
import { useDomainReadModelGeneratedAtPublisher } from "./TrustIntelligenceDomainShell";
import { TRUST_INTELLIGENCE_PAGE_TITLES } from "./TrustIntelligenceTypes";
import { asRecord, stringValue } from "./TrustIntelligenceUtils";
import {
  DefinitionGrid,
  SectionCard,
  StateBadge,
} from "./TrustIntelligencePrimitives";

function formatContextTimestamp(
  value: unknown,
  formatDateTime: (value: unknown, options?: Intl.DateTimeFormatOptions, fallback?: string) => string,
): string {
  const raw = stringValue(value);
  if (!raw) return "Not available";
  return formatDateTime(raw, {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZoneName: "short",
  }, "Not available");
}

const TRUST_INTELLIGENCE_PAGE_ENTITLEMENTS: Partial<
  Record<TrustIntelligenceSubdomainSlug, { key: string; label: string }>
> = {
  "composition-drivers": {
    key: "feature.trust_intelligence.page.composition_readiness.access",
    label: "Composition & Readiness",
  },
  "cross-pillar-state": {
    key: "feature.trust_intelligence.page.cross_pillar_state.access",
    label: "Cross-Pillar State",
  },
  "decision-context": {
    key: "feature.trust_intelligence.page.decision_context.access",
    label: "Decision Context",
  },
  "institutional-state": {
    key: "feature.trust_intelligence.page.institutional_trust_state.access",
    label: "Institutional Trust State",
  },
  "material-change": {
    key: "feature.trust_intelligence.page.material_change.access",
    label: "Material Change & Trust Events",
  },
  revalidation: {
    key: "feature.trust_intelligence.page.revalidation.access",
    label: "Revalidation",
  },
  "stability-trend": {
    key: "feature.trust_intelligence.page.stability_trend.access",
    label: "Stability & Trend",
  },
};

function TrustIntelligenceSubdomainPageContent({
  workspaceId,
  slug,
}: {
  workspaceId: number;
  slug: TrustIntelligenceSubdomainSlug;
}) {
  const presentation = useTIWorkspacePresentation();
  const [revalidationPageIndex, setRevalidationPageIndex] = useState(0);
  const { title, description } = TRUST_INTELLIGENCE_PAGE_TITLES[slug];
  const { data, error, loading, reload, snapshotRetained } =
    useTrustIntelligenceSubdomain(workspaceId, slug, slug === "revalidation" ? revalidationPageIndex : 0);
  const payload = data ? asRecord(data) : null;
  const subdomain = data ? unwrapSubdomainData(data) : {};
  const availability = asRecord(
    subdomain.availability ?? payload?.availability,
  );
  const provenance = asRecord(
    subdomain.provenance ?? payload?.metadata,
  );
  const publishGeneratedAt = useDomainReadModelGeneratedAtPublisher();
  const readModelGeneratedAt = slug === "revalidation" && payload
    ? (asRecord(payload.provenance).generated_at ?? asRecord(payload.metadata).generated_at ?? provenance.generated_at)
    : null;

  useEffect(() => {
    if (slug !== "revalidation" || !publishGeneratedAt) return;
    publishGeneratedAt(readModelGeneratedAt ?? null);
    return () => publishGeneratedAt(null);
  }, [slug, readModelGeneratedAt, publishGeneratedAt]);
  const revalidationOperations = asRecord(subdomain.operations);
  const revalidationRequired = revalidationOperations.required;
  const revalidationDeterminationLabel = revalidationRequired === true
    ? "Revalidation required"
    : revalidationRequired === false
      ? "Revalidation not required"
      : "Not established";
  const isCoverageConfidenceReadiness = slug === "coverage-confidence-readiness";
  const openingStatus = slug === "revalidation" && availability.status
    ? "READ MODEL AVAILABLE"
    : isCoverageConfidenceReadiness && availability.materialized !== false
      ? "AVAILABLE"
      : availability.status;
  const openingDescription = isCoverageConfidenceReadiness
    ? "Institutional assessment of information coverage, canonical basis dependability, present reliance supportability and revalidation status."
    : description;
  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-5 xl:flex-row xl:items-start xl:justify-between">
        <div className="max-w-5xl">
          <div className="text-[9px] font-semibold uppercase tracking-[0.18em] text-slate-500">Institutional assessment</div>
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <h2 className="text-2xl font-semibold tracking-[-0.03em] text-slate-950">{title}</h2>
            {openingStatus ? <StateBadge value={openingStatus} /> : null}
          </div>
          <p className="mt-3 max-w-4xl text-sm leading-6 text-slate-600">{openingDescription}</p>
        </div>
        {payload ? (
          <div className="grid min-w-[235px] gap-2">
            {slug !== "revalidation" ? (
              <div className="rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
                <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-slate-500">Domain context</div>
                <div className="mt-1 text-sm font-semibold text-slate-950">Institutional Trust</div>
                <div className="mt-1 text-xs text-slate-500">Workspace {stringValue(payload.workspace_id, String(workspaceId))}</div>
                {(asRecord(payload.provenance).generated_at ?? asRecord(payload.metadata).generated_at) ? (
                  <div className="mt-1 text-[11px] text-slate-400">Read model generated {formatContextTimestamp(asRecord(payload.provenance).generated_at ?? asRecord(payload.metadata).generated_at, presentation.formatDateTime)}</div>
                ) : null}
              </div>
            ) : null}
            {slug === "revalidation" ? (
              <div className="rounded-2xl border border-cyan-200 bg-gradient-to-br from-white to-cyan-50/60 px-4 py-3 shadow-sm">
                <div className="text-[9px] font-semibold uppercase tracking-[0.16em] text-cyan-800">Authoritative owner</div>
                <div className="mt-1 text-sm font-semibold text-slate-950">Temporal Trust</div>
                <div className="mt-1 inline-flex rounded-full border border-teal-200 bg-teal-50 px-2.5 py-1 text-[9px] font-semibold uppercase tracking-[0.1em] text-teal-900">Owner established</div>
                <div className="mt-2 border-t border-cyan-100 pt-2">
                  <div className="text-[9px] font-semibold uppercase tracking-[0.12em] text-slate-500">Revalidation determination</div>
                  <div className="mt-1 text-xs font-semibold text-slate-800">{revalidationDeterminationLabel}</div>
                </div>
                <div className="mt-1 text-[10px] leading-4 text-slate-500">Owner authority is established; the current requirement determination is a separate Temporal Trust output.</div>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
      {loading ? <PageLoading label={`Loading ${title}…`} /> : null}
      {!loading && error ? (
        <PageError failure={error} onRetry={reload} snapshotRetained={snapshotRetained} />
      ) : null}
      {!loading && data && (!error || snapshotRetained) ? (
        availability.materialized === false && slug !== "revalidation" ? (
          <div className="space-y-5">
            <NoCanonicalState scope={title} />
            <SectionCard
              title="Read-model availability"
              description="The surface remains inspectable without filling missing evidence through browser inference."
            >
              <DefinitionGrid
                entries={[
                  {
                    label: "Availability",
                    value: availability.status,
                  },
                  {
                    label: "Reason",
                    value: availability.reason,
                  },
                  {
                    label: "Source",
                    value:
                      asRecord(provenance).source_system ??
                      asRecord(payload?.metadata).source,
                  },
                  {
                    label: "Owner",
                    value: asRecord(provenance).owner,
                  },
                ]}
              />
            </SectionCard>
          </div>
        ) : (
          <TrustIntelligenceSubdomainSurface
            workspaceId={workspaceId}
            slug={slug}
            payload={data}
            revalidationPageIndex={revalidationPageIndex}
            onRevalidationPageChange={setRevalidationPageIndex}
          />
        )
      ) : null}
    </div>
  );
}

export default function TrustIntelligenceSubdomainPage({
  workspaceId,
  slug,
}: {
  workspaceId: number;
  slug: TrustIntelligenceSubdomainSlug;
}) {
  const entitlement = TRUST_INTELLIGENCE_PAGE_ENTITLEMENTS[slug];
  return (
    <EntitlementPageGate
      entitlementKey={entitlement?.key ?? "feature.trust_intelligence.advanced"}
      featureLabel={entitlement?.label ?? "Advanced Trust Intelligence"}
    >
      <TrustIntelligenceSubdomainPageContent workspaceId={workspaceId} slug={slug} />
    </EntitlementPageGate>
  );
}
