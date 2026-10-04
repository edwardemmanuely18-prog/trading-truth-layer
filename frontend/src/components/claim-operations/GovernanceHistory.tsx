"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Badge, Panel } from "@/components/claim-operations/ClaimOperationsShell";

export default function GovernanceHistory({ response }: { response: UCSClaimResponse }) {
  const value = (response.state?.governance_history ?? {}) as Record<string, unknown>;
  const status = typeof value.materialization_status === "string"
    ? value.materialization_status.trim().toUpperCase()
    : "UNKNOWN";

  return (
    <Panel
      title="Governance History"
      description="Audit, review, challenge and approval history is displayed only when supplied by canonical governance materialization."
    >
      <div className="mb-4 flex items-center justify-between gap-3">
        <div className="text-sm text-slate-600">
          {status === "MATERIALIZED_EMPTY"
            ? "History domain is materialized and contains no records."
            : status === "NOT_MATERIALIZED"
              ? "History domain has not been materialized; this is not evidence that historical records do not exist."
              : "History state is available from the canonical snapshot."}
        </div>
        <Badge
          value={status.replaceAll("_", " ")}
          tone={status === "MATERIALIZED" ? "success" : status === "MATERIALIZED_EMPTY" ? "neutral" : "warning"}
        />
      </div>
      <pre className="overflow-auto rounded-2xl bg-slate-50 p-4 text-xs">
        {JSON.stringify(value, null, 2)}
      </pre>
    </Panel>
  );
}
