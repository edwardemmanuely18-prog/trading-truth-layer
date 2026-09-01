"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
import {
  displayClaimOutput,
  readDasValue,
} from "./claimOutputSources";


export default function FinancialClaimView({
  response,
}: {
  response: UCSClaimResponse;
}) {
  return (
    <Panel
      title="Financial Claim Outputs"
      description="Financial domain analytics are consumed from canonical DAS analytics state; this view performs no calculations."
    >
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-4">
        <Metric
          label="Revenue"
          value={displayClaimOutput(readDasValue(response, "revenue").value)}
        />
        <Metric
          label="Gross Profit"
          value={displayClaimOutput(readDasValue(response, "gross_profit").value)}
        />
        <Metric
          label="Net Income"
          value={displayClaimOutput(readDasValue(response, "net_income").value)}
        />
        <Metric
          label="Cash Balance"
          value={displayClaimOutput(readDasValue(response, "cash_balance").value)}
        />
        <Metric
          label="Assets"
          value={displayClaimOutput(readDasValue(response, "assets").value)}
        />
        <Metric
          label="Liabilities"
          value={displayClaimOutput(readDasValue(response, "liabilities").value)}
        />
        <Metric
          label="Cash Flow"
          value={displayClaimOutput(readDasValue(response, "cash_flow").value)}
        />
      </div>
    </Panel>
  );
}
