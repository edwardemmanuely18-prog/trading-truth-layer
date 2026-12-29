import { getWorkspaceEvidenceUpdateFromRequest } from "../src/lib/evidence-acquisition-events";

function assertEqual(actual: unknown, expected: unknown, message: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${message}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
  }
}

const cases = [
  {
    path: "/api/workspaces/2/provider-connections/mt5-demo/synchronize",
    method: "POST",
    expected: { workspaceId: 2, source: "provider-connection" },
    message: "provider synchronization refreshes the same workspace",
  },
  {
    path: "/api/workspaces/2/provider-connections/mt5-demo/verify",
    method: "POST",
    expected: { workspaceId: 2, source: "provider-connection" },
    message: "provider verification refreshes the same workspace",
  },
  {
    path: "/api/workspaces/2/provider-connections/desktop/create",
    method: "POST",
    expected: { workspaceId: 2, source: "provider-connection" },
    message: "provider creation refreshes the same workspace",
  },
  {
    path: "/api/workspaces/2/provider-connections/mt5-demo",
    method: "DELETE",
    expected: { workspaceId: 2, source: "provider-connection" },
    message: "provider deletion refreshes the same workspace",
  },
  {
    path: "/api/workspaces/2/evidence-acquisition/synchronize",
    method: "POST",
    expected: { workspaceId: 2, source: "evidence-acquisition" },
    message: "evidence acquisition mutations refresh",
  },
  {
    path: "/api/workspaces/2/evidence-registry/records",
    method: "POST",
    expected: { workspaceId: 2, source: "evidence-registry" },
    message: "evidence registry mutations refresh",
  },
  {
    path: "/api/workspaces/3/provider-connections/mt5-demo/synchronize",
    method: "POST",
    expected: { workspaceId: 3, source: "provider-connection" },
    message: "other workspace mutations retain their own workspace id",
  },
  {
    path: "/api/workspaces/2/provider-connections/mt5-demo",
    method: "GET",
    expected: null,
    message: "reads do not dispatch mutation events",
  },
  {
    path: "/api/workspaces/2/provider-connections/mt5-demo",
    method: "HEAD",
    expected: null,
    message: "HEAD requests do not dispatch mutation events",
  },
  {
    path: "/api/workspaces/2/provider-connections/mt5-demo",
    method: "OPTIONS",
    expected: null,
    message: "OPTIONS requests do not dispatch mutation events",
  },
  {
    path: "/api/workspaces/2/dashboard/overview",
    method: "POST",
    expected: null,
    message: "unrelated workspace mutations do not dispatch evidence events",
  },
  {
    path: "/api/provider-connections/mt5-demo/synchronize",
    method: "POST",
    expected: null,
    message: "unscoped operations are not broadcast",
  },
  {
    path: "/api/workspaces/0/provider-connections/mt5-demo",
    method: "POST",
    expected: null,
    message: "invalid workspace ids are not broadcast",
  },
];

for (const item of cases) {
  assertEqual(
    getWorkspaceEvidenceUpdateFromRequest(item.path, item.method),
    item.expected,
    item.message,
  );
}

console.log("Evidence Acquisition workspace mutation event regressions passed.");
