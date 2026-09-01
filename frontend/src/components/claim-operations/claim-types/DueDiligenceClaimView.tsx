"use client";

import type { UCSClaimResponse } from "@/lib/api";
import {
  Panel,
  Metric,
} from "@/components/claim-operations/ClaimOperationsShell";
import {
  displayClaimOutput,
  readFindingsValue,
  readVerificationValue,
} from "./claimOutputSources";

export default function DueDiligenceClaimView({
  response,
}: {
  response: UCSClaimResponse;
}) {
  return (
    <Panel
      title="Due Diligence Claim Outputs"
      description="Due-diligence outputs are consumed from canonical findings and TVS verification state; this view performs no calculations."
    >
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-4">
        <Metric
          label="Readiness"
          value={displayClaimOutput(
            readFindingsValue(response, "readiness").value,
          )}
        />

        <Metric
          label="Missing Claims"
          value={displayClaimOutput(
            readFindingsValue(response, "missing_claims").value,
          )}
        />

        <Metric
          label="Verification Coverage"
          value={displayClaimOutput(
            readVerificationValue(
              response,
              "verification_coverage",
              "coverage",
            ).value,
          )}
        />

        <Metric
          label="Exceptions"
          value={displayClaimOutput(
            readFindingsValue(response, "exceptions").value,
          )}
        />

        <Metric
          label="Confidence"
          value={displayClaimOutput(
            readFindingsValue(response, "confidence").value,
          )}
        />
      </div>
    </Panel>
  );
}