"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Badge, Metric, Panel } from "@/components/claim-operations/ClaimOperationsShell";

export default function GovernanceState({ response }: { response: UCSClaimResponse }) {
  const value = (response.state?.governance_state ?? {}) as Record<string, unknown>;
  const lifecycle = String(value.lifecycle ?? response.claim.lifecycle ?? "—");
  const version = String(value.version ?? response.claim.version_number ?? "—");
  const status = typeof value.materialization_status === "string"
    ? value.materialization_status.trim().toUpperCase()
    : "UNKNOWN";

  return (
    <Panel
      title="Governance"
      description="Claim-owned lifecycle and lineage remain distinct from optional materialized governance records."
    >
      <div className="mb-4 flex items-center justify-between gap-3">
        <div className="text-sm text-slate-600">
          {status === "CANONICAL_CLAIM_CONTEXT"
            ? "Canonical lifecycle/version/lineage context is present; optional governance records are not asserted as materialized."
            : "Governance state is sourced from canonical UCS data."}
        </div>
        <Badge value={status.replaceAll("_", " ")} tone={status === "MATERIALIZED" ? "success" : "warning"} />
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        <Metric label="Lifecycle" value={lifecycle} />
        <Metric label="Version" value={version} />
        <Metric label="Claim Hash" value={String(value.claim_hash ?? response.claim.claim_hash ?? "—")} />
      </div>
    </Panel>
  );
}
