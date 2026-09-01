"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
import {
  displayClaimOutput,
  readDasValue,
  readVerificationValue,
} from "./claimOutputSources";


export default function IdentityClaimView({
  response,
}: {
  response: UCSClaimResponse;
}) {
  return (
    <Panel
      title="Identity Claim Outputs"
      description="Identity analytics are consumed from DAS; identity assessment is consumed from TVS when supplied. This view performs no calculations."
    >
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-4">
        <Metric
          label="Identity Score"
          value={displayClaimOutput(readVerificationValue(response, "identity_score").value)}
        />
        <Metric
          label="Subjects"
          value={displayClaimOutput(readDasValue(response, "subjects").value)}
        />
        <Metric
          label="Accounts"
          value={displayClaimOutput(readDasValue(response, "accounts").value)}
        />
        <Metric
          label="Ownership"
          value={displayClaimOutput(readDasValue(response, "ownership").value)}
        />
        <Metric
          label="Authority"
          value={displayClaimOutput(readDasValue(response, "authority").value)}
        />
      </div>
    </Panel>
  );
}
