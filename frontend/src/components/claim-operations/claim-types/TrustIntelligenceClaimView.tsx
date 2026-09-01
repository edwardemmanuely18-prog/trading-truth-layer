"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
import {
  displayClaimOutput,
  readTrustValue,
} from "./claimOutputSources";


export default function TrustIntelligenceClaimView({
  response,
}: {
  response: UCSClaimResponse;
}) {
  return (
    <Panel
      title="Trust Intelligence Claim Outputs"
      description="Trust Intelligence outputs are consumed from canonical trust-intelligence state; this view performs no calculations."
    >
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-4">
        <Metric
          label="Trust Score"
          value={displayClaimOutput(readTrustValue(response, "trust_score").value)}
        />
        <Metric
          label="Capital Allocation Readiness"
          value={displayClaimOutput(readTrustValue(response, "capital_allocation_readiness").value)}
        />
        <Metric
          label="Trust Stability"
          value={displayClaimOutput(readTrustValue(response, "trust_stability").value)}
        />
        <Metric
          label="Trust Trend"
          value={displayClaimOutput(readTrustValue(response, "trust_trend").value)}
        />
        <Metric
          label="Confidence Rating"
          value={displayClaimOutput(readTrustValue(response, "confidence_rating").value)}
        />
        <Metric
          label="Institutional Confidence Index"
          value={displayClaimOutput(readTrustValue(response, "institutional_confidence_index").value)}
        />
      </div>
    </Panel>
  );
}
