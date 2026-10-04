"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Badge, Panel } from "@/components/claim-operations/ClaimOperationsShell";

function statusTone(status: string): "neutral" | "success" | "warning" | "danger" {
  switch (status) {
    case "MATERIALIZED":
      return "success";
    case "MATERIALIZED_EMPTY":
      return "neutral";
    case "CANONICAL_CLAIM_CONTEXT":
      return "neutral";
    case "NOT_MATERIALIZED":
    case "DOMAIN_NOT_MATERIALIZED":
      return "warning";
    default:
      return "neutral";
  }
}

export default function Relationships({ response }: { response: UCSClaimResponse }) {
  const value = (response.state?.relationships ?? {}) as Record<string, unknown>;
  const status = typeof value.materialization_status === "string"
    ? value.materialization_status.trim().toUpperCase()
    : "UNKNOWN";

  return (
    <Panel
      title="Relationships"
      description="Claim relationships are shown only from canonical UCS state. Empty relationships, absent source data, and non-materialized relationship state remain distinct."
    >
      <div className="mb-4 flex items-center justify-between gap-3">
        <div className="text-sm text-slate-600">
          {status === "CANONICAL_CLAIM_CONTEXT"
            ? "Canonical consumer/dependency context is available; no fabricated cross-claim records are asserted."
            : status === "MATERIALIZED_EMPTY"
              ? "Relationship domain is materialized and contains no records."
              : status === "NOT_MATERIALIZED"
                ? "Relationship domain has not been materialized for this snapshot."
                : "Relationship state is available from the canonical snapshot."}
        </div>
        <Badge value={status.replaceAll("_", " ")} tone={statusTone(status)} />
      </div>
      <pre className="overflow-auto rounded-2xl bg-slate-50 p-4 text-xs">
        {JSON.stringify(value, null, 2)}
      </pre>
    </Panel>
  );
}
