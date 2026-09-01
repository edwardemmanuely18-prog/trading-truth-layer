"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
import {
  displayClaimOutput,
  readDasValue,
  readVerificationValue,
} from "./claimOutputSources";


export default function GovernanceClaimView({
  response,
}: {
  response: UCSClaimResponse;
}) {
  return (
    <Panel
      title="Governance Claim Outputs"
      description="Governance factual analytics are consumed from DAS and governance verification assessment is consumed from TVS. This view performs no calculations."
    >
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-4">
        <Metric
          label="Policy Count"
          value={displayClaimOutput(readDasValue(response, "policy_count").value)}
        />
        <Metric
          label="Approval Count"
          value={displayClaimOutput(readDasValue(response, "approval_count").value)}
        />
        <Metric
          label="Workflow Count"
          value={displayClaimOutput(readDasValue(response, "workflow_count").value)}
        />
        <Metric
          label="Control Count"
          value={displayClaimOutput(readDasValue(response, "control_count").value)}
        />
        <Metric
          label="Governance Score"
          value={displayClaimOutput(readVerificationValue(response, "governance_score").value)}
        />
      </div>
    </Panel>
  );
}
