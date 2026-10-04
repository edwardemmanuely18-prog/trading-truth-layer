"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Panel } from "@/components/claim-operations/ClaimOperationsShell";

const GOVERNANCE_OUTPUTS = [
  {
    section: "Governance Evidence Coverage",
    keys: [
      "evidence_class_coverage",
      "control_perimeter_coverage",
      "access_authority_coverage",
      "operational_environment_coverage",
      "governance_record_coverage",
    ],
  },
  {
    section: "Governance Activity Analysis",
    keys: [
      "governed_activity_count",
      "order_activity",
      "execution_activity",
      "trade_activity",
      "deal_activity",
      "position_activity",
      "activity_class_coverage",
    ],
  },
  {
    section: "Governance Process Analysis",
    keys: [
      "approval_state",
      "review_state",
      "decision_state",
      "workflow_state",
      "challenge_state",
      "dispute_state",
    ],
  },
  {
    section: "Governance Control Analysis",
    keys: [
      "control_coverage",
      "control_completeness",
      "control_evidence_state",
      "policy_evidence_state",
      "audit_evidence_state",
    ],
  },
  {
    section: "Governance Integrity / Consistency",
    keys: [
      "activity_consistency",
      "control_consistency",
      "governance_evidence_consistency",
      "audit_source_verification_state",
      "governance_reconciliation_state",
    ],
  },
] as const;

function labelize(key: string) {
  return key
    .replaceAll("_", " ")
    .replace(/\b\w/g, (match) => match.toUpperCase());
}

const RATIO_OUTPUTS = new Set([
  "evidence_class_coverage",
  "control_perimeter_coverage",
  "access_authority_coverage",
  "operational_environment_coverage",
  "governance_record_coverage",
  "activity_class_coverage",
  "control_coverage",
]);

function formatValue(key: string, value: unknown, state: string) {
  if (state !== "COMPUTED" || value == null) {
    return "No canonical value displayed";
  }

  if (typeof value === "number") {
    if (RATIO_OUTPUTS.has(key)) {
      return `${(value * 100).toFixed(1)}%`;
    }
    return new Intl.NumberFormat().format(value);
  }

  return String(value);
}

function stateTone(state: string) {
  switch (state) {
    case "COMPUTED":
      return "border-emerald-200 bg-emerald-50 text-emerald-700";
    case "INSUFFICIENT":
      return "border-amber-200 bg-amber-50 text-amber-700";
    case "NOT_APPLICABLE":
      return "border-slate-200 bg-slate-50 text-slate-600";
    default:
      return "border-slate-200 bg-slate-50 text-slate-600";
  }
}

export default function GovernanceClaimView({
  response,
}: {
  response: UCSClaimResponse;
}) {
  const analytics = response.state?.analytics;
  const outputs = analytics?.domain_outputs ?? {};
  const states = analytics?.domain_output_states ?? {};
  const metadata = analytics?.domain_output_metadata ?? {};

  return (
    <Panel
      title="Governance Claim Analytics"
      description="Governance analytics are derived by DAS from claim-scoped canonical evidence and governance records. TVS remains the owner of governance verification assessment."
    >
      <div className="space-y-8">
        {GOVERNANCE_OUTPUTS.map((group) => (
          <section key={group.section}>
            <div className="mb-3 text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">
              {group.section}
            </div>
            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
              {group.keys.map((key) => {
                const state = String(states[key] ?? "UNAVAILABLE").toUpperCase();
                const value = outputs[key];
                const outputMetadata = metadata[key];

                return (
                  <div
                    key={key}
                    className="min-h-[145px] rounded-2xl border border-slate-300 bg-white p-5 shadow-sm"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="text-base font-semibold text-slate-950">
                        {labelize(key)}
                      </div>
                      <span
                        className={`rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] ${stateTone(state)}`}
                      >
                        {state}
                      </span>
                    </div>
                    <div className="mt-3 text-[11px] font-medium uppercase tracking-[0.14em] text-slate-500">
                      Source: DAS
                    </div>
                    <div className="mt-4 break-words text-lg font-semibold leading-7 text-slate-950">
                      {formatValue(key, value, state)}
                    </div>
                    {outputMetadata?.methodology ? (
                      <div className="mt-2 text-xs leading-5 text-slate-500">
                        {String(outputMetadata.methodology)}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </section>
        ))}

        <section className="rounded-2xl border border-blue-200 bg-blue-50 p-5 text-sm leading-6 text-blue-950">
          Governance Analytics reports deterministic evidence coverage, activity,
          process-state and consistency facts. It does not convert activity volume
          into a governance score. Verification assessment remains owned by TVS.
        </section>
      </div>
    </Panel>
  );
}
