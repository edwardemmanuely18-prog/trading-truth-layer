import {
  buildEvidenceAcquisitionHealthChecks,
  summarizeEvidenceAcquisitionHealthChecks,
} from "../src/lib/evidence-acquisition-diagnostics-projection";

function assertEqual(actual: unknown, expected: unknown, message: string): void {
  if (actual !== expected) {
    throw new Error(`${message}: expected ${String(expected)}, got ${String(actual)}`);
  }
}

const diagnostics = {
  runtime_health: "healthy",
  runtime_state: "running",
  last_health_check: "2026-12-29T03:53:00Z",
  health_checks: [
    { component: "Runtime", status: "healthy", checked_at: "2026-12-29T03:53:00Z" },
    { component: "Certification", status: "unknown", checked_at: null },
    { component: "Synchronization", status: "unknown", checked_at: null },
    { component: "Desktop Trading Engine", status: "unknown", checked_at: null },
    { component: "Financial Engine", status: "unknown", checked_at: null },
    { component: "Database", status: "healthy", checked_at: "2026-12-29T03:53:00Z" },
  ],
};

const overview = {
  summary: {
    synchronization_count: 6,
    successful_synchronizations: 3,
    failed_synchronizations: 3,
    active_synchronizations: 0,
    configured_connections: 3,
    connected_connections: 3,
    healthy_connections: 3,
    verified_connections: 3,
    configured_provider_types: 3,
  },
  engines: {
    desktop: {
      registered: true,
      healthy: true,
      configured_connections: 3,
      connected_connections: 3,
      healthy_connections: 3,
      verified_connections: 3,
    },
    gateway: {
      registered: false,
      healthy: false,
      configured_connections: 0,
      connected_connections: 0,
      healthy_connections: 0,
      verified_connections: 0,
    },
    financial: {
      registered: false,
      healthy: false,
      configured_connections: 0,
      connected_connections: 0,
      healthy_connections: 0,
      verified_connections: 0,
    },
  },
  workspace_connections: [
    { engine: "desktop_trading", provider: "mt4", configured_connections: 1, certified: false, latest_synchronization: "2026-12-28T20:06:00Z" },
    { engine: "desktop_trading", provider: "ctrader", configured_connections: 1, certified: false, latest_synchronization: "2026-12-28T20:06:00Z" },
    { engine: "desktop_trading", provider: "mt5", configured_connections: 1, certified: false, latest_synchronization: "2026-12-29T03:52:00Z" },
  ],
};

const checks = buildEvidenceAcquisitionHealthChecks(diagnostics, overview);
const byName = new Map(checks.map((item) => [item.component, item]));

assertEqual(byName.get("Runtime")?.status, "healthy", "runtime uses live process state");
assertEqual(byName.get("Certification")?.status, "not_recorded", "uncertified providers are reported explicitly");
assertEqual(byName.get("Synchronization")?.status, "degraded", "mixed successful and failed sync history is degraded");
assertEqual(byName.get("Synchronization")?.checked_at, "2026-12-29T03:52:00Z", "sync check uses latest workspace sync time");
assertEqual(byName.get("Synchronization")?.detail.includes("3 successful and 3 failed"), true, "sync detail shows persisted counts");
assertEqual(byName.get("Desktop Trading Engine")?.status, "healthy", "desktop status comes from engine runtime projection");
assertEqual(byName.get("Desktop Trading Engine")?.detail.includes("3 configured workspace connections"), true, "desktop detail includes workspace coverage");
assertEqual(byName.get("Gateway Engine")?.status, "not_registered", "unregistered gateway is not unknown");
assertEqual(byName.get("Financial Engine")?.status, "not_registered", "unconfigured financial engine is explicit");
assertEqual(byName.has("Database"), true, "additional process health rows remain visible");
assertEqual(checks.filter((item) => item.component === "Certification").length, 1, "generic unknown certification row is replaced");

const counts = summarizeEvidenceAcquisitionHealthChecks(checks);
assertEqual(counts.healthy, 3, "runtime, desktop and database are healthy");
assertEqual(counts.degraded, 1, "mixed sync history is degraded");
assertEqual(counts.informational, 2, "unregistered engines are informational");
assertEqual(counts.not_recorded, 1, "missing certification is not recorded");
assertEqual(counts.unknown, 0, "derived workspace states are not mislabeled unknown");

const noWorkspace = buildEvidenceAcquisitionHealthChecks(diagnostics, null);
assertEqual(new Map(noWorkspace.map((item) => [item.component, item])).get("Synchronization")?.status, "unknown", "missing workspace projection is not fabricated");

console.log("Evidence Acquisition diagnostics projection regressions passed.");
