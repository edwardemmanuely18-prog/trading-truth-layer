"use client";

import type { UCSClaimResponse } from "@/lib/api";
import { Badge, Panel } from "@/components/claim-operations/ClaimOperationsShell";

export default function PublicTrust({ response }: { response: UCSClaimResponse }) {
  const value = (response.state?.public_trust ?? {}) as Record<string, unknown>;
  const status = typeof value.materialization_status === "string"
    ? value.materialization_status.trim().toUpperCase()
    : "UNKNOWN";

  const badge = status === "MATERIALIZED"
    ? { value: "MATERIALIZED", tone: "success" as const }
    : status === "MATERIALIZED_EMPTY"
      ? { value: "MATERIALIZED · NO RECORDS", tone: "neutral" as const }
      : status === "CANONICAL_POLICY_CONTEXT"
        ? { value: "CANONICAL POLICY CONTEXT", tone: "info" as const }
        : { value: status.replaceAll("_", " "), tone: "warning" as const };

  return (
    <Panel
      title="Public Trust"
      description="Public disclosure and verification posture are consumed from canonical lifecycle/policy state and materialized public-trust outputs; the browser does not infer public exposure."
    >
      <div className="mb-4 flex items-center justify-between gap-3">
        <div className="text-sm text-slate-600">
          {status === "CANONICAL_POLICY_CONTEXT"
            ? "Canonical visibility and reliance policy are available. No public URL or public assertion is inferred without materialized output."
            : status === "NOT_MATERIALIZED"
              ? "Public-trust domain has not been materialized for this snapshot."
              : "Public-trust state is available from the canonical snapshot."}
        </div>
        <Badge value={badge.value} tone={badge.tone} />
      </div>
      <pre className="overflow-auto rounded-2xl bg-slate-50 p-4 text-xs">
        {JSON.stringify(value, null, 2)}
      </pre>
    </Panel>
  );
}
