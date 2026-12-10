"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
import {
  displayClaimOutput,
  readDasValue,
  readVerificationValue,
} from "./claimOutputSources";


export default function ReputationClaimView({
  response,
}: {
  response: UCSClaimResponse;
}) {
  return (
    <Panel
      title="Reputation Claim Outputs"
      description="Reputation analytics are consumed from DAS; reputation verification assessment is consumed from TVS. This view performs no calculations."
    >
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-4">
        <Metric
          label="Review Count"
          value={displayClaimOutput(readDasValue(response, "review_count").value)}
        />
        <Metric
          label="Reference Count"
          value={displayClaimOutput(readDasValue(response, "reference_count").value)}
        />
        <Metric
          label="Counterparty Score"
          value={displayClaimOutput(readDasValue(response, "counterparty_score").value)}
        />
        <Metric
          label="External Validation"
          value={displayClaimOutput(readDasValue(response, "external_validation").value)}
        />
        <Metric
          label="Reputation Score"
          value={displayClaimOutput(readVerificationValue(response, "reputation_score").value)}
        />
      </div>
    </Panel>
  );
}
