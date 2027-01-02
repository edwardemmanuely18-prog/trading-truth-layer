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

const ibkrSourceBridgeContract = [
  "Start-TTL-IBKR-Bridge.ps1",
  "IB Gateway or TWS",
  "same Windows computer as IB Gateway or TWS",
  "Python 3.12",
  "official Windows 64-bit IBKR TWS API",
  "do not bypass SmartScreen or change execution policy",
];
const missingSourceBridgeContent = ibkrSourceBridgeContract.filter(
  (token) => !source.includes(token),
);
if (missingSourceBridgeContent.length > 0) {
  throw new Error(
    `IBKR detail setup must describe the source-based PowerShell bridge workflow: ${missingSourceBridgeContent.join(", ")}`,
  );
}
const retiredIbkrRuntimeSteps = ["Python 3.11 or newer", "run_bridge.bat"];
const remainingIbkrRuntimeSteps = retiredIbkrRuntimeSteps.filter(
  (token) => source.includes(token),
);
if (remainingIbkrRuntimeSteps.length > 0) {
  throw new Error(
    `IBKR detail page still requires the retired Python launcher flow: ${remainingIbkrRuntimeSteps.join(", ")}`,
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

const loadStart = source.indexOf("const load = useCallback");
const verifyStart = source.indexOf("async function handleVerify()");
const synchronizeStart = source.indexOf("async function handleSynchronize()");
const deleteStart = source.indexOf("async function handleDelete()");
if ([loadStart, verifyStart, synchronizeStart, deleteStart].some((index) => index < 0)) {
  throw new Error("Provider detail refresh and action handlers must remain present");
}
const loadSource = source.slice(loadStart, verifyStart);
const synchronizeSource = source.slice(synchronizeStart, deleteStart);
if (
  loadSource.indexOf("setFeedback(null)") < 0 ||
  loadSource.indexOf("setFeedback(null)") > loadSource.indexOf("getProviderConnection(")
) {
  throw new Error("Refreshing connection details must clear stale action feedback before loading");
}
if (
  synchronizeSource.indexOf("await load(true)") < 0 ||
  synchronizeSource.indexOf("await load(true)") > synchronizeSource.indexOf("setFeedback({ tone: \"success\"")
) {
  throw new Error("Synchronization feedback must follow the latest connection refresh");
}

const bindingStep = readFileSync(
  resolve("src/components/provider-connections/DesktopAgentConnectionBindingStep.tsx"),
  "utf8",
);
const bindingContract = [
  "DesktopAgentProviderSelectionPanel",
  "bindDesktopAgentToProviderConnection",
  "getProviderConnection",
  "inventory_sha256",
  "replace_existing",
  "window.confirm",
  "provider authentication, verification and evidence acquisition remain separate",
];
const missingBindingContract = bindingContract.filter((token) => !bindingStep.includes(token));
if (missingBindingContract.length > 0) {
  throw new Error(
    `Desktop Agent setup binding must use the canonical selection and PSC contract: ${missingBindingContract.join(", ")}`,
  );
}

for (const [provider, panelPath] of [
  ["MetaTrader 4", "src/components/provider-connections/MT4EnrollmentDesktopPanel.tsx"],
  ["MetaTrader 5", "src/components/provider-connections/MT5EnrollmentDesktopPanel.tsx"],
]) {
  const panel = readFileSync(resolve(panelPath), "utf8");
  if (
    !panel.includes("DesktopAgentConnectionBindingStep") ||
    !panel.includes(`provider="${provider}"`) ||
    !panel.includes("connectionId={created?.id ?? null}")
  ) {
    throw new Error(
      `${provider} must mount the Agent selection step in its setup lifecycle and bind only after canonical connection creation`,
    );
  }
}

if (!bindingStep.includes("if (!connectionId || !selection || binding) return;")) {
  throw new Error("The Agent selection must not be bound before the canonical Provider Connection exists");
}
if (!bindingStep.includes("const replaceExisting = Boolean(current.desktop_agent_binding);")) {
  throw new Error("The setup flow must inspect the existing PSC binding before attempting replacement");
}
if (!bindingStep.includes("setBound(true)")) {
  throw new Error("The setup flow must report successful canonical Agent binding");
}

console.log("Provider connection detail and MT4/MT5 Stage 5 binding lifecycle regressions passed.");
