"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
import {
  displayClaimOutput,
  readDasValue,
  readTpsValue,
  readVerificationValue,
} from "./claimOutputSources";


export default function RiskClaimView({
  response,
}: {
  response: UCSClaimResponse;
}) {
  return (
    <Panel
      title="Risk Claim Outputs"
      description="Risk analytics are consumed from DAS, trading drawdown from TPS, and risk assessment from TVS when supplied. This view performs no calculations."
    >
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-4">
        <Metric
          label="Exposure"
          value={displayClaimOutput(readDasValue(response, "exposure").value)}
        />
        <Metric
          label="Leverage"
          value={displayClaimOutput(readDasValue(response, "leverage").value)}
        />
        <Metric
          label="Margin"
          value={displayClaimOutput(readDasValue(response, "margin").value)}
        />
        <Metric
          label="Buying Power"
          value={displayClaimOutput(readDasValue(response, "buying_power").value)}
        />
        <Metric
          label="Concentration"
          value={displayClaimOutput(readDasValue(response, "concentration").value)}
        />
        <Metric
          label="Drawdown"
          value={displayClaimOutput(readTpsValue(response, "max_drawdown", "drawdown").value)}
        />
        <Metric
          label="Risk Score"
          value={displayClaimOutput(readVerificationValue(response, "risk_score").value)}
        />
      </div>
    </Panel>
  );
}
