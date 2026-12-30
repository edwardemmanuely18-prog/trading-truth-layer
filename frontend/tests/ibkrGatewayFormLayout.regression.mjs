import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const pagePath = resolve(
  "src/app/workspace/[workspaceId]/provider-connections/gateway/new/page.tsx",
);
const source = readFileSync(pagePath, "utf8");
let assertions = 0;

function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

const evidenceOptionsStart = source.indexOf("const GATEWAY_EVIDENCE_OPTIONS");
const evidenceOptionsEnd = source.indexOf("\n];", evidenceOptionsStart);
assert.ok(evidenceOptionsStart >= 0 && evidenceOptionsEnd > evidenceOptionsStart, "Gateway evidence options are explicitly defined");
const categoryBlock = source.slice(evidenceOptionsStart, evidenceOptionsEnd);
const categories = [...categoryBlock.matchAll(/value: "([a-z_]+)"/g)].map((match) => match[1]);
const expectedCategories = [
  "gateways",
  "sessions",
  "authentications",
  "endpoints",
  "connections",
  "accounts",
  "instruments",
  "market_data",
  "quotes",
  "orders",
  "executions",
  "positions",
  "trades",
];
assert.deepEqual(categories, expectedCategories, "All 13 canonical Gateway evidence categories remain available");
assertions += 1;

check(source.includes("Evidence acquisition scope"), "IBKR uses the shared evidence acquisition scope section label");
check(source.includes("Synchronization preset"), "IBKR exposes the synchronization preset selector");
check(source.includes("value={configuration.synchronizationProfile}"), "Preset selection is controlled by the current Gateway configuration");
check(source.includes("handleSelectProfile("), "Preset selection uses the existing Gateway profile application logic");
check(source.includes("GATEWAY_EVIDENCE_OPTIONS.map((item) => ("), "Evidence categories render in a single compact option grid");
check(source.includes("configuration.evidenceCategories.includes(item.value)"), "Evidence options reflect the selected Gateway categories");
check(source.includes("onChange={() => toggleEvidenceCategory(item.value)}"), "Evidence selection remains interactive");
check(source.includes("synchronizationProfile: \"custom\""), "Manual category changes switch the preset to Custom");
check(source.includes("of {ALL_GATEWAY_EVIDENCE_CATEGORIES.length} evidence categories selected."), "Selected category count remains visible");
check(source.includes("onClick={handleSelectAllEvidence}"), "Select All and Clear All remain available");
check(!source.includes("const EVIDENCE_GROUPS = ["), "Legacy oversized evidence group cards are removed");
check(!source.includes("function EvidenceGroup("), "Legacy evidence group card component is removed");
check(!source.includes("function ProfileCard("), "Legacy synchronization profile cards are removed");
check(!source.includes("Synchronization Profile</h2>"), "The separate legacy Synchronization Profile section is removed");

check(source.includes("Connection actions"), "Connection actions use the updated compact section heading");
check(source.includes("onClick={handleTestConnection}"), "Gateway Test Connection action remains available");
check(source.includes("onClick={handleCreateConnection}"), "Gateway connection creation action remains available");
check(source.includes('!isPairedIbkr && workflowState !== "test_success"'), "Only direct Gateway connection creation remains gated by a successful pre-create test");
check(source.includes("Paired IBKR: no pre-create socket test is attempted from the hosted TTL backend."), "Paired IBKR explains why the local bridge is configured after creation");
check(source.includes("Direct Gateway connections can be created after Test Connection succeeds."), "Direct-host Gateway test-first behavior remains explained");
check(source.includes('response.bridge_mode === "paired_https"'), "Post-create navigation follows the backend-authoritative bridge mode");
check(source.includes("testResponse.discovery?.provider"), "Gateway test discovery details remain visible");
check(source.includes("testResponse.synchronization"), "Gateway synchronization test result remains visible");
check(source.includes("onClick={handleReset}"), "Reset Form remains available");

check(source.includes("testGatewayConnection"), "The authenticated Gateway test API remains wired");
check(source.includes("createGatewayConnection"), "The Gateway connection creation API remains wired");
check(source.includes('onChange={() => updateProviderEnvironment("demo")}'), "Switching to Demo uses the environment-aware IBKR port handler");
check(source.includes('onChange={() => updateProviderEnvironment("live")}'), "Switching to Live uses the environment-aware IBKR port handler");
check(source.includes('const nextDefaultPort = nextEnvironment === "live" ? "4001" : "4002";'), "IBKR untouched default port changes to 4001 for Live and 4002 for Demo");
check(source.includes("currentPort !== previousDefaultPort"), "An explicitly configured non-default IBKR port is preserved");
check(source.includes('setWorkflowState("idle");\n        setTestResponse(null);'), "Changing environment clears an environment-specific Gateway test result");

console.log(`IBKR Gateway form layout regression: PASS (${assertions} assertions)`);
