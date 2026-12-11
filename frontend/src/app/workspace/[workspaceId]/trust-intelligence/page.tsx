"use client";

import { useParams } from "next/navigation";
import EntitlementPageGate from "@/components/entitlement/EntitlementPageGate";

import {
  useTrustIntelligenceDomain,
  PageError,
  PageLoading,
  NoCanonicalState,
} from "@/components/trust-intelligence-v2/TrustIntelligenceDataBoundary";
import TrustIntelligenceOverview from "@/components/trust-intelligence-v2/TrustIntelligenceOverview";
import { asRecord } from "@/components/trust-intelligence-v2/TrustIntelligenceUtils";
import { DefinitionGrid, SectionCard, StateBadge } from "@/components/trust-intelligence-v2/TrustIntelligencePrimitives";

function TrustIntelligenceOverviewPageContent() {
  const params = useParams<{ workspaceId: string }>();
  const workspaceId = Number(params.workspaceId);
  const { data, error, loading, reload, snapshotRetained } = useTrustIntelligenceDomain(workspaceId);
  const availability = asRecord(data?.availability);

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-4 xl:flex-row xl:items-start xl:justify-between">
        <div className="max-w-5xl">
          <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">Institutional command surface</div>
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <h2 className="text-2xl font-semibold tracking-[-0.03em] text-slate-950">Current institutional posture</h2>
            {data ? <StateBadge value={asRecord(data.state).current} /> : null}
          </div>
          <p className="mt-3 text-sm leading-6 text-slate-600">
            The overview assembles canonical state, lower-pillar posture, coverage, confidence, readiness, temporal context and explicit reliance boundaries. It does not calculate trust in the browser.
          </p>
        </div>
        {data ? (
          <div className="rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
            <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Domain context</div>
            <div className="mt-1 text-sm font-semibold text-slate-950">Trust Intelligence</div>
            <div className="mt-1 text-xs text-slate-500">Workspace {String(data.workspace_id ?? workspaceId)}</div>
          </div>
        ) : null}
      </div>

      {loading ? <PageLoading /> : null}
      {!loading && error ? <PageError failure={error} onRetry={reload} snapshotRetained={snapshotRetained} /> : null}
      {!loading && data && (!error || snapshotRetained) && availability.materialized === false ? (
        <div className="space-y-5">
          <NoCanonicalState scope="the Trust Intelligence overview" />
          <SectionCard title="Read-model availability" description="The domain remains inspectable even when the institution does not yet have sufficient canonical state to establish a synthesis.">
            <DefinitionGrid entries={[
              { label: "Availability", value: availability.status },
              { label: "Reason", value: availability.reason },
              { label: "Source", value: asRecord(data.provenance).source_system },
              { label: "Owner", value: asRecord(data.provenance).owner },
            ]} />
          </SectionCard>
        </div>
      ) : null}
      {!loading && data && (!error || snapshotRetained) && availability.materialized !== false ? <TrustIntelligenceOverview data={data} /> : null}
    </div>
  );
}

export default function TrustIntelligenceOverviewPage() {
  return (
    <EntitlementPageGate
      entitlementKey="feature.trust_intelligence.page.overview.access"
      featureLabel="Trust Intelligence Overview"
    >
      <TrustIntelligenceOverviewPageContent />
    </EntitlementPageGate>
  );
}
