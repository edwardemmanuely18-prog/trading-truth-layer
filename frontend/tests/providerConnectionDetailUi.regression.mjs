import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const detailPagePath = resolve(
  "src/app/workspace/[workspaceId]/provider-connections/[connectionId]/page.tsx",
);
const source = readFileSync(detailPagePath, "utf8");

const retiredAgentUiReferences = [
  "DesktopAgentProviderSelectionPanel",
  "DesktopAgentProviderSelection",
  "bindDesktopAgentToProviderConnection",
  "desktop_agent_binding",
  "Windows Agent",
  "Agent inventory",
  "Bind Agent",
];

const remaining = retiredAgentUiReferences.filter((token) => source.includes(token));
if (remaining.length > 0) {
  throw new Error(
    `Retired Agent UI is still wired into the provider detail page: ${remaining.join(", ")}`,
  );
}

if (!source.includes('label="Immutable connection key"')) {
  throw new Error("Provider connection detail page must identify the record key as immutable");
}

const retainedConnectionActions = [
  "verifyProviderConnection",
  "synchronizeProviderConnection",
  "deleteProviderConnection",
  "getProviderConnection",
];
const missingActions = retainedConnectionActions.filter((token) => !source.includes(token));
if (missingActions.length > 0) {
  throw new Error(
    `Provider connection detail actions were unexpectedly removed: ${missingActions.join(", ")}`,
  );
}

console.log("Provider connection detail page contains no retired Agent UI and retains core connection actions.");
