"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
import {
  displayClaimOutput,
  readDasValue,
  readVerificationValue,
} from "./claimOutputSources";


export default function IntegrityClaimView({
  response,
}: {
  response: UCSClaimResponse;
}) {
  return (
    <Panel
      title="Integrity Claim Outputs"
      description="Integrity analytics are consumed from DAS and integrity verification assessment is consumed from TVS. This view performs no calculations."
    >
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-4">
        <Metric
          label="Integrity Score"
          value={displayClaimOutput(readVerificationValue(response, "integrity_score").value)}
        />
        <Metric
          label="Provenance Coverage"
          value={displayClaimOutput(readDasValue(response, "provenance_coverage").value)}
        />
        <Metric
          label="Hash Coverage"
          value={displayClaimOutput(readDasValue(response, "hash_coverage").value)}
        />
        <Metric
          label="Integrity Alerts"
          value={displayClaimOutput(readDasValue(response, "integrity_alerts").value)}
        />
        <Metric
          label="Consistency"
          value={displayClaimOutput(readDasValue(response, "consistency").value)}
        />
      </div>
    </Panel>
  );
}
