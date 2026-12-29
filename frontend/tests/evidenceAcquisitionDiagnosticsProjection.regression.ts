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
  health_checks: [
    { component: "Runtime", status: "healthy", checked_at: "2026-12-29T03:53:00Z", detail: "API process is running." },
    { component: "Certification", status: "not_certified", checked_at: null, detail: "Three configured provider groups have no certification record." },
    { component: "Synchronization", status: "healthy", checked_at: "2026-12-29T03:52:00Z", detail: "3 successful and 3 failed of 6 persisted attempts; all current connections are healthy and verified." },
    { component: "Desktop Trading Engine", status: "healthy", checked_at: "2026-12-29T03:53:00Z", detail: "3 configured, 3 connected, 3 verified, 3 healthy." },
    { component: "Gateway Engine", status: "not_configured", checked_at: "2026-12-29T03:53:00Z", detail: "0 configured workspace connections." },
    { component: "Financial Engine", status: "not_configured", checked_at: "2026-12-29T03:53:00Z", detail: "0 configured workspace connections." },
    { component: "Database", status: "healthy", checked_at: "2026-12-29T03:53:00Z" },
  ],
};

const checks = buildEvidenceAcquisitionHealthChecks(diagnostics);
const byName = new Map(checks.map((item) => [item.component, item]));
assertEqual(byName.get("Runtime")?.status, "healthy", "runtime status is passed through");
assertEqual(byName.get("Certification")?.status, "not_certified", "certification status is passed through");
assertEqual(byName.get("Synchronization")?.status, "healthy", "recovered synchronization is healthy");
assertEqual(byName.get("Synchronization")?.checked_at, "2026-12-29T03:52:00Z", "latest synchronization timestamp is preserved");
assertEqual(byName.get("Synchronization")?.detail.includes("3 successful and 3 failed"), true, "historical failures remain visible in detail");
assertEqual(byName.get("Desktop Trading Engine")?.status, "healthy", "workspace desktop health is preserved");
assertEqual(byName.get("Gateway Engine")?.status, "not_configured", "unconfigured gateway is explicit");
assertEqual(byName.get("Financial Engine")?.status, "not_configured", "unconfigured financial engine is explicit");
assertEqual(byName.get("Database")?.detail, "Process-local health monitor status.", "additional runtime checks get explanatory details");

const counts = summarizeEvidenceAcquisitionHealthChecks(checks);
assertEqual(counts.total, 7, "all component checks are counted");
assertEqual(counts.healthy, 4, "runtime, synchronization, desktop and database are healthy");
assertEqual(counts.degraded, 0, "recovered sync history is not a current failure");
assertEqual(counts.unhealthy, 0, "no current component is unhealthy");
assertEqual(counts.informational, 3, "not-certified and unconfigured engine states are informational");
assertEqual(counts.not_recorded, 0, "the current workspace records its operations");
assertEqual(counts.unknown, 0, "the current workspace snapshot has no unknown checks");

assertEqual(buildEvidenceAcquisitionHealthChecks(null).length, 0, "missing diagnostics yields no fabricated checks");
console.log("Evidence Acquisition diagnostics projection regressions passed.");
