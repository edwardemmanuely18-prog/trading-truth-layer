"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
import {
  displayClaimOutput,
  readDasValue,
  readVerificationValue,
} from "./claimOutputSources";


export default function ComplianceClaimView({
  response,
}: {
  response: UCSClaimResponse;
}) {
  return (
    <Panel
      title="Compliance Claim Outputs"
      description="Compliance facts are consumed from DAS; compliance verification assessment is consumed from TVS. This view performs no calculations."
    >
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-4">
        <Metric
          label="KYC"
          value={displayClaimOutput(readDasValue(response, "kyc").value)}
        />
        <Metric
          label="AML"
          value={displayClaimOutput(readDasValue(response, "aml").value)}
        />
        <Metric
          label="Licensing"
          value={displayClaimOutput(readDasValue(response, "licensing").value)}
        />
        <Metric
          label="Jurisdiction"
          value={displayClaimOutput(readDasValue(response, "jurisdiction").value)}
        />
        <Metric
          label="Compliance Score"
          value={displayClaimOutput(readVerificationValue(response, "compliance_score").value)}
        />
      </div>
    </Panel>
  );
}
