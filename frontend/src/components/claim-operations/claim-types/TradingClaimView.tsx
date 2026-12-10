"use client";

import type { ReactNode } from "react";
import type { UCSClaimResponse } from "@/lib/api";
import { Panel, Metric } from "@/components/claim-operations/ClaimOperationsShell";
import {
  displayClaimOutput,
  readTpsValue,
} from "./claimOutputSources";


type TradingClaimViewProps = {
  response: UCSClaimResponse;
  processedOutputs?: ReactNode;
};

export default function TradingClaimView({
  response,
  processedOutputs,
}: TradingClaimViewProps) {
  return (
    <Panel
      title="Trading Claim Outputs"
      description="Trading outputs are consumed from canonical TPS performance state; this view performs no calculations."
    >
      <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-4">
        <Metric
          label="Trade Count"
          value={displayClaimOutput(readTpsValue(response, "trade_count").value)}
        />
        <Metric
          label="Gross Profit"
          value={displayClaimOutput(readTpsValue(response, "gross_profit").value)}
        />
        <Metric
          label="Gross Loss"
          value={displayClaimOutput(readTpsValue(response, "gross_loss").value)}
        />
        <Metric
          label="Net Profit"
          value={displayClaimOutput(readTpsValue(response, "net_profit").value)}
        />
        <Metric
          label="Profit Factor"
          value={displayClaimOutput(readTpsValue(response, "profit_factor").value)}
        />
        <Metric
          label="Expectancy"
          value={displayClaimOutput(readTpsValue(response, "expectancy").value)}
        />
        <Metric
          label="Win Rate"
          value={displayClaimOutput(readTpsValue(response, "win_rate").value)}
        />
        <Metric
          label="Max Drawdown"
          value={displayClaimOutput(readTpsValue(response, "max_drawdown", "drawdown").value)}
        />
        <Metric
          label="Volatility"
          value={displayClaimOutput(readTpsValue(response, "volatility").value)}
        />
        <Metric
          label="Sharpe"
          value={displayClaimOutput(readTpsValue(response, "sharpe").value)}
        />
        <Metric
          label="Sortino"
          value={displayClaimOutput(readTpsValue(response, "sortino").value)}
        />
      </div>

      {processedOutputs ? (
        <div className="mt-8 border-t border-slate-200 pt-7">
          {processedOutputs}
        </div>
      ) : null}
    </Panel>
  );
}
