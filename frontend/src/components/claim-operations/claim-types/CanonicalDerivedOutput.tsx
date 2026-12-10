"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Badge, Metric, Panel } from "@/components/claim-operations/ClaimOperationsShell";

function asRecord(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object"
    ? (value as Record<string, unknown>)
    : {};
}

function display(value: unknown): string {
  if (value === null || value === undefined || value === "") return "Not available";
  if (Array.isArray(value)) return value.length ? value.map(display).join(", ") : "Not available";
  if (typeof value === "object") {
    try { return JSON.stringify(value); } catch { return String(value); }
  }
  return String(value);
}

function labelize(value: string): string {
  return value
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[._-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

function stateTone(value: string): "neutral" | "success" | "warning" | "danger" | "info" {
  switch (value.toUpperCase()) {
    case "COMPUTED":
    case "AVAILABLE":
      return "success";
    case "PARTIAL":
    case "UNKNOWN":
      return "warning";
    case "INSUFFICIENT":
      return "danger";
    default:
      return "neutral";
  }
}

type TpsMetric = {
  key: string;
  value: unknown;
};

const TPS_KEYS = [
  "trade_count",
  "net_profit",
  "gross_profit",
  "gross_loss",
  "profit_factor",
  "expectancy",
  "average_win",
  "average_loss",
  "payoff_ratio",
  "winning_trades",
  "losing_trades",
  "win_rate",
  "loss_rate",
  "max_drawdown",
  "recovery_factor",
  "volatility",
  "sharpe",
  "sortino",
  "performance_band",
];

function readTpsMetrics(
  performance: UCSClaimResponse["state"]["performance"] | undefined,
): TpsMetric[] {
  if (!performance?.available) return [];
  const source = asRecord(performance);
  return TPS_KEYS.flatMap((key) => {
    const value = source[key];
    return value === null || value === undefined || value === ""
      ? []
      : [{ key, value }];
  });
}

function DasOutputs({
  analytics,
}: {
  analytics: UCSClaimResponse["state"]["analytics"] | undefined;
}) {
  const outputs = analytics?.domain_outputs;
  if (!outputs || typeof outputs !== "object") return null;

  const states = asRecord(analytics?.domain_output_states);
  const rows = Object.entries(outputs as Record<string, unknown>);
  if (!rows.length) return null;

  return (
    <Panel
      title="DAS Derived Outputs"
      description="Only outputs actually materialized by DAS are shown. Values are displayed only when DAS reports a computed state; unavailable or insufficient outputs remain explicitly state-labelled."
    >
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {rows.map(([key, value]) => {
          const state = typeof states[key] === "string" ? String(states[key]) : value == null ? "UNAVAILABLE" : "COMPUTED";
          const computed = state.toUpperCase() === "COMPUTED" && value !== null && value !== undefined;
          return (
            <div key={key} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-start justify-between gap-3">
                <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-400">
                  {labelize(key)}
                </div>
                <Badge value={state} tone={stateTone(state)} />
              </div>
              <div className="mt-3 break-words text-2xl font-semibold tracking-tight text-slate-950">
                {computed ? display(value) : state}
              </div>
            </div>
          );
        })}
      </div>
      {(analytics?.warnings?.length || analytics?.limitations?.length) ? (
        <div className="mt-5 grid gap-4 md:grid-cols-2">
          {analytics?.warnings?.length ? (
            <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
              <div className="font-semibold">DAS warnings</div>
              <div className="mt-2 space-y-1">{analytics.warnings.map((item) => <div key={item}>{item}</div>)}</div>
            </div>
          ) : null}
          {analytics?.limitations?.length ? (
            <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
              <div className="font-semibold">DAS limitations</div>
              <div className="mt-2 space-y-1">{analytics.limitations.map((item, index) => (
                <div key={`${item}-${index}`}>{item}</div>
                ))}</div>
            </div>
          ) : null}
        </div>
      ) : null}
    </Panel>
  );
}

function TpsOutputs({
  performance,
}: {
  performance: UCSClaimResponse["state"]["performance"] | undefined;
}) {
  const metrics = readTpsMetrics(performance);
  if (!performance || !performance.available || !metrics.length) return null;

  return (
    <Panel
      title="TPS Derived Outputs"
      description="Performance values are read directly from the claim-scoped TPS result. No browser-side calculation is performed."
    >
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {metrics.map((metric) => (
          <Metric key={metric.key} label={labelize(metric.key)} value={display(metric.value)} />
        ))}
      </div>
    </Panel>
  );
}

export default function CanonicalDerivedOutputs({
  response,
}: {
  response: UCSClaimResponse;
}) {
  const state = response.state;
  const hasTps = Boolean(state.performance?.available && readTpsMetrics(state.performance).length);
  const hasDas = Boolean(state.analytics?.domain_outputs && Object.keys(state.analytics.domain_outputs).length);
  if (!hasTps && !hasDas) {
    return (
      <Panel
        title="Derived / Processed Output State"
        description="Canonical downstream outputs are shown only when their owning subsystem has materialized them from the claim-scoped evidence."
      >
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm leading-6 text-amber-900">
          No derived outputs are currently materialized for this claim version. This is an evidence/state limitation, not a fabricated zero result.
        </div>
      </Panel>
    );
  }

  return (
    <section className="space-y-5">
      <div>
        <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-slate-400">
          Canonical Downstream Output State
        </div>
        <h3 className="mt-2 text-xl font-semibold tracking-tight text-slate-950">
          Derived / Processed Outputs
        </h3>
        <p className="mt-1 max-w-3xl text-xs leading-5 text-slate-500">
          The same claim-scoped snapshot exposes TPS, DAS and TVS state across all twelve claim types. Missing evidence never becomes a synthetic metric.
        </p>
      </div>
      <TpsOutputs performance={state.performance} />
      <DasOutputs analytics={state.analytics} />
    </section>
  );
}
