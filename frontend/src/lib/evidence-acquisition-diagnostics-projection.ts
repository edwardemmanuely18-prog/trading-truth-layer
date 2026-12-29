export interface DiagnosticsHealthCheckRow {
  component: string;
  status: string;
  checked_at: string | null;
  detail: string;
}

export interface DiagnosticsHealthSource {
  health_checks: Array<{
    component: string;
    status: string;
    checked_at: string | null;
    detail?: string;
  }>;
}

/**
 * The workspace-aware diagnostics endpoint is the authoritative source for
 * component rows. Keep this adapter small so the client never re-infers
 * certification, synchronization or engine status from unrelated counters.
 */
export function buildEvidenceAcquisitionHealthChecks(
  diagnostics: DiagnosticsHealthSource | null,
): DiagnosticsHealthCheckRow[] {
  return (diagnostics?.health_checks ?? []).map((item) => ({
    component: item.component,
    status: item.status,
    checked_at: item.checked_at,
    detail: item.detail ?? "Process-local health monitor status.",
  }));
}

export interface EvidenceAcquisitionHealthCheckCounts {
  total: number;
  healthy: number;
  degraded: number;
  unhealthy: number;
  informational: number;
  not_recorded: number;
  unknown: number;
}

export function summarizeEvidenceAcquisitionHealthChecks(
  checks: DiagnosticsHealthCheckRow[],
): EvidenceAcquisitionHealthCheckCounts {
  const statusOf = (item: DiagnosticsHealthCheckRow) => item.status.toLowerCase();
  return {
    total: checks.length,
    healthy: checks.filter((item) => ["healthy", "success", "ready"].includes(statusOf(item))).length,
    degraded: checks.filter((item) => ["degraded", "partial", "attention"].includes(statusOf(item))).length,
    unhealthy: checks.filter((item) => ["unhealthy", "failed", "error"].includes(statusOf(item))).length,
    informational: checks.filter((item) => [
      "running", "configured", "not_configured", "not_registered", "not_applicable",
    ].includes(statusOf(item))).length,
    not_recorded: checks.filter((item) => [
      "not_recorded", "not_certified",
    ].includes(statusOf(item))).length,
    unknown: checks.filter((item) => statusOf(item) === "unknown").length,
  };
}
