export interface DiagnosticsHealthSource {
  runtime_health: string;
  runtime_state: string;
  last_health_check: string | null;
  health_checks: Array<{
    component: string;
    status: string;
    checked_at: string | null;
    detail?: string;
  }>;
  workspace_engine_checks?: Array<{
    engine: "desktop" | "gateway" | "financial";
    component: string;
    status: string;
    registered: boolean;
    runtime_healthy: boolean;
    runtime_status?: string;
    configured_connections: number;
    connected_connections: number;
    healthy_connections: number;
    verified_connections: number;
    detail: string;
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
  bucket: "desktop" | "gateway" | "financial",
  engine: EngineWorkspaceSource | undefined,
  diagnostics: DiagnosticsHealthSource,
  checkedAt: string | null,
): DiagnosticsHealthCheckRow {
  const workspaceCheck = diagnostics.workspace_engine_checks?.find(
    (item) => item.engine === bucket,
  );
  if (workspaceCheck) {
    return {
      component: workspaceCheck.component || label,
      status: workspaceCheck.status,
      checked_at: checkedAt,
      detail: workspaceCheck.detail,
    };
  }

  if (!engine) {
    return {
      component: label,
      status: "unknown",
      checked_at: checkedAt,
      detail: "The workspace engine projection was not available.",
    };
  }

  const configured = engine.configured_connections;
  const connected = engine.connected_connections;
  const healthy = engine.healthy_connections;
  const verified = engine.verified_connections;
  const status = configured === 0
    ? "not_configured"
    : connected >= configured && healthy >= configured && verified >= configured
      ? "healthy"
      : connected > 0 || healthy > 0 || verified > 0
        ? "degraded"
        : "configured";

  return {
    component: label,
    status,
    checked_at: checkedAt,
    detail: [
      `${configured} configured workspace connections`,
      `${connected} connected`,
      `${verified} verified`,
      `${healthy} healthy`,
      `process runtime ${engine.registered ? engine.healthy ? "registered and healthy" : "registered but needs attention" : "not registered"}`,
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
          : "not_certified";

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
    engineCheck("Desktop Trading Engine", "desktop", overview?.engines.desktop, diagnostics, diagnostics.last_health_check),
    engineCheck("Gateway Engine", "gateway", overview?.engines.gateway, diagnostics, diagnostics.last_health_check),
    engineCheck("Financial Engine", "financial", overview?.engines.financial, diagnostics, diagnostics.last_health_check),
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
): { total: number; healthy: number; degraded: number; unhealthy: number; informational: number; not_recorded: number; unknown: number } {
  return {
    total: checks.length,
    healthy: checks.filter((item) => ["healthy", "success", "ready"].includes(item.status.toLowerCase())).length,
    degraded: checks.filter((item) => ["degraded", "partial", "attention"].includes(item.status.toLowerCase())).length,
    unhealthy: checks.filter((item) => ["unhealthy", "failed", "error"].includes(item.status.toLowerCase())).length,
    informational: checks.filter((item) => ["running", "workspace_configured", "configured", "not_configured", "not_registered", "not_applicable"].includes(item.status.toLowerCase())).length,
    not_recorded: checks.filter((item) => ["not_recorded", "not_certified"].includes(item.status.toLowerCase())).length,
    unknown: checks.filter((item) => item.status.toLowerCase() === "unknown").length,
  };
}
