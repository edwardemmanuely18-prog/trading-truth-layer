"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
import {
  displayClaimOutput,
  readDasValue,
  readVerificationValue,
} from "./claimOutputSources";


export default function InfrastructureClaimView({
  response,
}: {
  response: UCSClaimResponse;
}) {
  return (
    <Panel
      title="Infrastructure Claim Outputs"
      description="Infrastructure analytics are consumed from DAS; assessment values are consumed from TVS when supplied. This view performs no calculations."
    >
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-4">
        <Metric
          label="Environment Score"
          value={displayClaimOutput(readVerificationValue(response, "environment_score").value)}
        />
        <Metric
          label="Gateway Status"
          value={displayClaimOutput(readDasValue(response, "gateway_status").value)}
        />
        <Metric
          label="Session Count"
          value={displayClaimOutput(readDasValue(response, "session_count").value)}
        />
        <Metric
          label="Authentication State"
          value={displayClaimOutput(readDasValue(response, "authentication_state").value)}
        />
        <Metric
          label="Sync State"
          value={displayClaimOutput(readDasValue(response, "sync_state").value)}
        />
      </div>
    </Panel>
  );
}
