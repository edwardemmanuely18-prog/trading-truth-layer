import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const read = (path) => readFileSync(resolve(process.cwd(), path), "utf8");
const boundary = read("frontend/src/components/trust-intelligence-v2/TrustIntelligenceDataBoundary.tsx");
const overview = read("frontend/src/app/workspace/[workspaceId]/trust-intelligence/page.tsx");
const subdomain = read("frontend/src/components/trust-intelligence-v2/TrustIntelligenceSubdomainPage.tsx");
let assertions = 0;
function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

check(boundary.includes("resolveWorkspaceAccessError(error)"), "Structured workspace access denials are classified through the shared access contract.");
check(boundary.includes('status === 403'), "A confirmed HTTP 403 is distinguished from an unknown request failure.");
check(boundary.includes("isPlanUnavailable(error)"), "Explicit plan restrictions are classified separately.");
check(boundary.includes("isServiceFailure(error)"), "Transient service and network failures have a dedicated classification.");
check(boundary.includes("kind: \"neutral\""), "Unclassified failures use a neutral state rather than a generic red error.");
check(boundary.includes("requestSequenceRef.current === requestSequence"), "Only the newest request may commit state.");
check(boundary.includes("activeKeyRef.current === requestKey"), "Responses from a previous workspace/view cannot commit into the active view.");
check(boundary.includes("requireWorkspaceMatch(payload, workspaceId)"), "The response workspace identifier is validated before accepting a snapshot.");
check(boundary.includes('failure.kind !== "service"'), "Access, plan and neutral failures discard the prior snapshot.");
check(boundary.includes('error?.kind === "service"'), "Snapshot retention is limited to transient service failures.");
check(boundary.includes("activeKeyRef.current = key"), "The active workspace/view key is updated before late responses can commit.");
check(overview.includes('entitlementKey="feature.trust_intelligence.core"'), "The overview entitlement gate is preserved.");
check(subdomain.includes('entitlementKey="feature.trust_intelligence.advanced"'), "The advanced subdomain entitlement gate is preserved.");
check(overview.includes("snapshotRetained"), "Overview can display an explicitly marked retained same-view snapshot.");
check(subdomain.includes("snapshotRetained"), "Subdomain can display an explicitly marked retained same-view snapshot.");
check(!boundary.includes('bg-rose-50 p-5'), "Trust Intelligence no longer uses the former generic red PageError presentation.");

console.log(`Trust Intelligence request-boundary regression: PASS (${assertions} assertions)`);
