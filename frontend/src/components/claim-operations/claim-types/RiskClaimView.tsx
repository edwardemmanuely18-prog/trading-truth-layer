"use client";

import type { ReactNode } from "react";
import type { UCSClaimResponse } from "@/lib/api";
import { Badge, Panel } from "@/components/claim-operations/ClaimOperationsShell";
import { readDasValue, readTpsValue } from "./claimOutputSources";

function asRecord(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function labelize(value: string): string {
  return value.replace(/_/g, " ").replace(/\s+/g, " ").trim().replace(/\b\w/g, (m) => m.toUpperCase());
}

function measurementFor(
  response: UCSClaimResponse,
  key: string,
  source: "DAS" | "TPS",
): { unit?: string | null; display_unit?: string | null; currency?: string | null } | null {
  if (source === "DAS") {
    const metadata = response.state?.analytics?.domain_output_metadata;
    if (metadata && typeof metadata === "object") {
      const direct = metadata[key];
      if (direct && typeof direct === "object") {
        const record = asRecord(direct);
        return {
          unit: typeof record.unit === "string" ? record.unit : null,
          display_unit: typeof record.display_unit === "string" ? record.display_unit : null,
          currency: typeof record.currency === "string" ? record.currency : null,
        };
      }
    }
  }

  const normalized = key.toLowerCase();
  const currency = (() => {
    const performance = asRecord(response.state?.performance);
    const metadata = asRecord(performance.metadata);
    const direct = [
      performance.reporting_currency,
      metadata.reporting_currency,
      asRecord(metadata.currency_normalization).reporting_currency,
    ];
    return direct.find((item) => typeof item === "string" && item.trim()) as string | undefined;
  })();

  const fallbacks: Record<string, { unit: string; display_unit: string }> = {
    exposure: { unit: "CURRENCY", display_unit: "currency" },
    gross_exposure: { unit: "CURRENCY", display_unit: "currency" },
    net_exposure: { unit: "CURRENCY", display_unit: "currency" },
    margin: { unit: "CURRENCY", display_unit: "currency" },
    margin_headroom: { unit: "CURRENCY", display_unit: "currency" },
    buying_power: { unit: "CURRENCY", display_unit: "currency" },
    unrealized_pnl: { unit: "CURRENCY", display_unit: "currency" },
    mark_to_market: { unit: "CURRENCY", display_unit: "currency" },
    leverage: { unit: "RATIO", display_unit: "ratio" },
    margin_utilization: { unit: "RATIO", display_unit: "ratio" },
    leverage_utilization: { unit: "RATIO", display_unit: "ratio" },
    margin_stress: { unit: "RATIO", display_unit: "ratio" },
    capital_efficiency: { unit: "RATIO", display_unit: "ratio" },
    concentration: { unit: "RATIO", display_unit: "ratio" },
    position_concentration: { unit: "RATIO", display_unit: "ratio" },
    exposure_utilization: { unit: "RATIO", display_unit: "ratio" },
    open_position_count: { unit: "COUNT", display_unit: "count" },
    position_turnover: { unit: "RATIO", display_unit: "ratio" },
    price_validation: { unit: "RATE", display_unit: "%" },
    bid_ask_quality: { unit: "RATE", display_unit: "%" },
    spread: { unit: "PRICE_DELTA", display_unit: "price delta" },
    holding_duration: { unit: "SECONDS", display_unit: "seconds" },
  };
  const fallback = fallbacks[normalized];
  return fallback ? { ...fallback, currency: fallback.unit === "CURRENCY" ? currency ?? null : null } : null;
}

function formatMetricValue(value: unknown, measurement: ReturnType<typeof measurementFor>): ReactNode {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value !== "number" || !measurement) return String(value);
  const unit = measurement.unit?.toUpperCase();
  if (unit === "CURRENCY" && measurement.currency) {
    try {
      return (
        <span className="inline-flex flex-wrap items-baseline gap-2">
          <span>{new Intl.NumberFormat(undefined, { style: "currency", currency: measurement.currency, maximumFractionDigits: 2 }).format(value)}</span>
          <span className="text-xs text-slate-500">{measurement.currency}</span>
        </span>
      );
    } catch {
      return `${value} ${measurement.currency}`;
    }
  }
  if (unit === "RATE") return `${(value * 100).toFixed(2)}%`;
  if (unit === "RATIO") return value.toFixed(4);
  if (unit === "COUNT") return new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(value);
  if (unit === "SECONDS") return `${value.toFixed(2)} seconds`;
  return value.toString();
}

function MetricCard({ label, value, source, measurement }: { label: string; value: unknown; source: string; measurement: ReturnType<typeof measurementFor> }) {
  return (
    <div className="min-w-0 rounded-2xl border border-slate-300 bg-white p-5 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 break-words text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">{label}</div>
        <Badge value={source} tone="info" />
      </div>
      <div className="mt-3 min-w-0 break-words text-xl font-semibold tracking-tight text-slate-950">{formatMetricValue(value, measurement)}</div>
      {measurement?.unit ? (
        <div className="mt-3 flex flex-wrap gap-2">
          <span className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{measurement.display_unit ?? measurement.unit}</span>
          {measurement.currency ? <span className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-slate-500">{measurement.currency}</span> : null}
        </div>
      ) : null}
    </div>
  );
}

export default function RiskClaimView({ response }: { response: UCSClaimResponse }) {
  const dasKeys = [
    "exposure", "gross_exposure", "net_exposure", "leverage",
    "margin_utilization", "margin_headroom", "leverage_utilization",
    "margin_stress", "capital_efficiency", "concentration",
    "position_concentration", "open_position_count", "exposure_utilization",
    "unrealized_pnl", "holding_duration", "position_turnover",
    "mark_to_market", "price_validation", "spread", "bid_ask_quality",
    "margin", "buying_power",
  ];

  const dasOutputs = dasKeys
    .map((key) => ({ key, resolved: readDasValue(response, key) }))
    .filter(({ resolved }) => resolved.value !== undefined && resolved.value !== null);

  const tpsKeys = ["max_drawdown", "volatility", "sharpe", "sortino", "recovery_factor"];
  const tpsOutputs = tpsKeys
    .map((key) => ({ key, resolved: readTpsValue(response, key) }))
    .filter(({ resolved }) => resolved.value !== undefined && resolved.value !== null);

  return (
    <Panel
      title="Risk Claim Outputs"
      description="Risk analytics are consumed from canonical DAS state, with TPS supplying risk-relevant performance statistics. This view performs no calculations."
    >
      <div className="mb-6 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {dasOutputs.map(({ key, resolved }) => (
          <MetricCard key={`das-${key}`} label={labelize(key)} value={resolved.value} source="DAS" measurement={measurementFor(response, key, "DAS")} />
        ))}
      </div>
      {tpsOutputs.length ? (
        <div className="border-t border-slate-200 pt-6">
          <div className="mb-3 text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">TPS Risk-Relevant Outputs</div>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            {tpsOutputs.map(({ key, resolved }) => (
              <MetricCard key={`tps-${key}`} label={labelize(key)} value={resolved.value} source="TPS" measurement={measurementFor(response, key, "TPS")} />
            ))}
          </div>
        </div>
      ) : null}
    </Panel>
  );
}
