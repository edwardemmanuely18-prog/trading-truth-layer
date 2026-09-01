"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
import {
  displayClaimOutput,
  readDasValue,
  readVerificationValue,
} from "./claimOutputSources";


export default function TransparencyClaimView({
  response,
}: {
  response: UCSClaimResponse;
}) {
  return (
    <Panel
      title="Transparency Claim Outputs"
      description="Transparency analytics are consumed from DAS; transparency verification assessment is consumed from TVS. This view performs no calculations."
    >
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-4">
        <Metric
          label="Disclosure Completeness"
          value={displayClaimOutput(readDasValue(response, "disclosure_completeness").value)}
        />
        <Metric
          label="Traceability"
          value={displayClaimOutput(readDasValue(response, "traceability").value)}
        />
        <Metric
          label="Audit Coverage"
          value={displayClaimOutput(readDasValue(response, "audit_coverage").value)}
        />
        <Metric
          label="Evidence Availability"
          value={displayClaimOutput(readDasValue(response, "evidence_availability").value)}
        />
        <Metric
          label="Transparency Score"
          value={displayClaimOutput(readVerificationValue(response, "transparency_score").value)}
        />
      </div>
    </Panel>
  );
}
