export interface DiagnosticsHealthSource {
  runtime_health: string;
  runtime_state: string;
  last_health_check: string | null;
  health_checks: Array<{
    component: string;
    status: string;
    checked_at: string | null;
  }>;
}

export interface DiagnosticsWorkspaceSource {
  summary: {
    synchronization_count: number;
    successful_synchronizations: number;
    failed_synchronizations: number;
    active_synchronizations: number;
    configured_connections: number;
    verified_connections: number;
    healthy_connections: number;
    configured_provider_types: number;
  };
  engines: {
    desktop: EngineWorkspaceSource;
    gateway: EngineWorkspaceSource;
    financial: EngineWorkspaceSource;
  };
  workspace_connections: Array<{
    engine: string;
    provider: string;
    configured_connections: number;
    certified: boolean;
    latest_synchronization: string | null;
  }>;
}

interface EngineWorkspaceSource {
  registered: boolean;
  healthy: boolean;
  configured_connections: number;
  connected_connections: number;
  healthy_connections: number;
  verified_connections: number;
}

export interface DiagnosticsHealthCheckRow {
  component: string;
  status: string;
  checked_at: string | null;
  detail: string;
}

const WORKSPACE_COMPONENTS = new Set([
  "runtime",
  "certification",
  "synchronization",
  "desktoptradingengine",
  "gatewayengine",
  "financialengine",
]);

function componentKey(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]/g, "");
}

function latestSynchronization(
  connections: DiagnosticsWorkspaceSource["workspace_connections"],
): string | null {
  const values = connections
    .map((item) => item.latest_synchronization)
    .filter((value): value is string => Boolean(value))
    .filter((value) => !Number.isNaN(Date.parse(value)));
  if (!values.length) return null;
  return values.reduce((latest, value) =>
    Date.parse(value) > Date.parse(latest) ? value : latest,
  );
}

function engineCheck(
  label: string,
  engine: EngineWorkspaceSource | undefined,
  checkedAt: string | null,
): DiagnosticsHealthCheckRow {
  if (!engine) {
    return {
      component: label,
      status: "unknown",
      checked_at: checkedAt,
      detail: "The current engine readiness projection was not available.",
    };
  }

  return {
    component: label,
    status: engine.registered
      ? engine.healthy ? "healthy" : "attention"
      : "not_registered",
    checked_at: checkedAt,
    detail: [
      engine.registered ? "Registered in the current API process." : "Not registered in the current API process.",
      `${engine.configured_connections} configured workspace connections`,
      `${engine.connected_connections} connected`,
      `${engine.verified_connections} verified`,
      `${engine.healthy_connections} healthy`,
    ].join("; ") + ".",
  };
}

/**
 * Combine process-local health checks with persisted workspace operations.
 * These rows are observational only; no provider is contacted or tested.
 */
export function buildEvidenceAcquisitionHealthChecks(
  diagnostics: DiagnosticsHealthSource | null,
  overview: DiagnosticsWorkspaceSource | null,
): DiagnosticsHealthCheckRow[] {
  if (!diagnostics) return [];

  const connections = overview?.workspace_connections ?? [];
  const configuredProviderGroups = connections.filter(
    (item) => item.configured_connections > 0,
  );
  const certifiedProviderGroups = configuredProviderGroups.filter(
    (item) => item.certified,
  ).length;

  const certificationStatus = !overview
    ? "unknown"
    : configuredProviderGroups.length === 0
      ? "not_applicable"
      : certifiedProviderGroups === configuredProviderGroups.length
        ? "healthy"
        : certifiedProviderGroups > 0
          ? "partial"
          : "not_recorded";

  const attempts = overview?.summary.synchronization_count;
  const successful = overview?.summary.successful_synchronizations ?? 0;
  const failed = overview?.summary.failed_synchronizations ?? 0;
  const active = overview?.summary.active_synchronizations ?? 0;
  const synchronizationStatus = attempts === undefined
    ? "unknown"
    : active > 0
      ? "running"
      : attempts === 0
        ? "not_recorded"
        : failed > 0 && successful > 0
          ? "degraded"
          : failed > 0
            ? "unhealthy"
            : successful > 0
              ? "healthy"
              : "not_recorded";

  const latestSync = latestSynchronization(connections);
  const rows: DiagnosticsHealthCheckRow[] = [
    {
      component: "Runtime",
      status: diagnostics.runtime_health || "unknown",
      checked_at: diagnostics.last_health_check,
      detail: `Evidence Acquisition API runtime is ${diagnostics.runtime_state || "not reported"}.`,
    },
    {
      component: "Certification",
      status: certificationStatus,
      checked_at: null,
      detail: !overview
        ? "Workspace certification projection is unavailable."
        : configuredProviderGroups.length === 0
          ? "No configured workspace provider groups; adapter certification is not applicable."
          : `${certifiedProviderGroups} of ${configuredProviderGroups.length} configured provider groups have an explicit certification record. Certification is separate from connection verification.`,
    },
    {
      component: "Synchronization",
      status: synchronizationStatus,
      checked_at: latestSync,
      detail: !overview
        ? "Workspace synchronization history is unavailable."
        : `${successful} successful and ${failed} failed of ${attempts ?? 0} recorded attempts; ${active} currently synchronizing. Counts are workspace-persisted.`,
    },
    engineCheck("Desktop Trading Engine", overview?.engines.desktop, diagnostics.last_health_check),
    engineCheck("Gateway Engine", overview?.engines.gateway, diagnostics.last_health_check),
    engineCheck("Financial Engine", overview?.engines.financial, diagnostics.last_health_check),
  ];

  const additionalRuntimeChecks = diagnostics.health_checks
    .filter((item) => !WORKSPACE_COMPONENTS.has(componentKey(item.component)))
    .map((item) => ({
      ...item,
      detail: "Additional process-local health-monitor check.",
    }));

  return [...rows, ...additionalRuntimeChecks];
}

export function summarizeEvidenceAcquisitionHealthChecks(
  checks: DiagnosticsHealthCheckRow[],
): { total: number; healthy: number; degraded: number; unhealthy: number; informational: number; unknown: number } {
  return {
    total: checks.length,
    healthy: checks.filter((item) => ["healthy", "success", "ready"].includes(item.status.toLowerCase())).length,
    degraded: checks.filter((item) => ["degraded", "partial", "attention"].includes(item.status.toLowerCase())).length,
    unhealthy: checks.filter((item) => ["unhealthy", "failed", "error"].includes(item.status.toLowerCase())).length,
    informational: checks.filter((item) => ["running", "workspace_configured", "not_registered", "not_applicable"].includes(item.status.toLowerCase())).length,
    unknown: checks.filter((item) => ["unknown", "not_recorded"].includes(item.status.toLowerCase())).length,
  };
}
