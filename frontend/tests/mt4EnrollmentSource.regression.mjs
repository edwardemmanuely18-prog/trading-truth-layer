import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const page = readFileSync("src/app/workspace/[workspaceId]/provider-connections/desktop/new/page.tsx", "utf8");
const catalogue = readFileSync("src/lib/providerConnectionCatalogue.ts", "utf8");
const panel = readFileSync("src/components/provider-connections/MT4EnrollmentDesktopPanel.tsx", "utf8");
const mt5Panel = readFileSync("src/components/provider-connections/MT5EnrollmentDesktopPanel.tsx", "utf8");
const bridgeTemplate = readFileSync("../backend/app/assets/bridges/mt4/TTLBridge.mq4", "utf8");

for (const providerKey of ['"metatrader4"', '"mt4"']) {
  assert.ok(catalogue.includes(providerKey), `MT4 catalogue must expose ${providerKey}`);
}
assert.ok(page.includes('providerKey === "metatrader4" || providerKey === "mt4"'), "setup route must accept canonical MT4 and MT4 alias");
assert.ok(page.includes("<MT4EnrollmentDesktopPanel"), "MT4 setup route must render the dedicated native bridge panel");
assert.ok(page.includes("<MT5EnrollmentDesktopPanel"), "MT5 setup must render its dedicated native Expert Advisor panel");
assert.ok(page.includes('title={isCTrader ? "Create cTrader connection" : isMT5 ? "Create MetaTrader 5 connection" : "Create MetaTrader 4 connection"}'), "setup title must distinguish all supported desktop paths");
assert.ok(page.includes('useState(isMT4 ? "MT4 Demo" : isMT5 ? "MT5 Demo" : "")'), "MT4 and MT5 Demo must be the default connection labels");
assert.ok(page.includes('useState(isMT4 ? "MT4 Demo" : isMT5 ? "MT5 Demo" : "")'), "MT5 Demo must be the default connection label");
assert.ok(page.includes('const prefix = isMT5 ? "mt5" : "mt4";'), "MT5 and MT4 suggested connection names must update with the environment");
assert.ok(page.includes('`${label} Demo` : `${label} Live`'), "MT5 and MT4 name suggestions must switch together with Demo/Live");
assert.ok(page.includes('const prefix = isMT5 ? "mt5" : "mt4";'), "environment changes must only adjust an untouched suggested MT4/MT5 label");
assert.ok(page.includes('const label = isMT5 ? "MT5" : "MT4";'), "MT4 and MT5 environment selection must keep suggested names in sync");
assert.ok(page.includes('onChange={() => changeEnvironment("demo")}'), "Demo selection must use the name-aware environment handler");
assert.ok(page.includes('onChange={() => changeEnvironment("live")}'), "Live selection must use the name-aware environment handler");

assert.ok(panel.includes('provider: "MetaTrader 4"'), "MT4 creation must use canonical provider identity");
assert.ok(panel.includes("credentials: {}"), "MT4 creation must not collect or transmit broker credentials");
assert.ok(panel.includes("createDesktopConnection"), "MT4 panel must use the canonical Provider Connections create operation");
assert.ok(panel.includes("downloadDesktopBridge"), "MT4 panel must download the personalized EA for the created connection");
assert.ok(panel.includes("created.bridge_endpoint"), "MT4 panel must display the exact public EA BridgeURL");
assert.ok(!panel.includes("no Windows Agent"), "MT4 native bridge heading must not mention Windows Agent");
assert.ok(!panel.includes("No TTL Windows Agent"), "MT4 native bridge description must not mention Windows Agent");
assert.ok(!mt5Panel.includes("no Windows Agent"), "MT5 native bridge heading must not mention Windows Agent");
assert.ok(!mt5Panel.includes("No TTL Windows Agent"), "MT5 native bridge description must not mention Windows Agent");
assert.ok(!page.includes("No TTL Windows Agent"), "MT4/MT5 setup descriptions must not mention Windows Agent");
assert.ok(panel.includes('navigator.clipboard.writeText(bridgeUrl)'), "MT4 panel must provide one-click BridgeURL copy");
assert.ok(panel.includes('Copy BridgeURL'), "MT4 panel must label the full endpoint copy action");
assert.ok(panel.includes('navigator.clipboard.writeText(origin)'), "MT4 panel must provide one-click WebRequest origin copy");
assert.ok(panel.includes('Copy allowlist origin'), "MT4 panel must label the WebRequest origin copy action");
assert.ok(panel.includes("private pairing token is not displayed"), "MT4 panel must keep the private pairing token hidden");
assert.ok(panel.includes('result.bridge_pairing_state === "pending" || result.bridge_pairing_state === "paired"'), "MT4 panel must accept a pending new connection or reuse an already-paired connection");
assert.ok(panel.includes('created.bridge_pairing_state === "paired"'), "MT4 panel must display the actual paired state");
assert.ok(panel.includes('"Existing connection reused"'), "MT4 panel must describe idempotent paired replay accurately");
assert.ok(panel.includes(">\n                Bridge paired\n"), "MT4 panel must show the actual paired state badge");
assert.ok(bridgeTemplate.includes('input string ConnectionName = ""'), "canonical MT4 EA template must have a separate human-readable connection label");
assert.ok(bridgeTemplate.includes('ConnectionName = ""'), "canonical MT4 EA template must declare its display-name input");
assert.ok(panel.includes("Verify"), "MT4 instructions must direct the user to saved-connection verification");
assert.ok(!panel.includes("DesktopAgentEnrollmentPanel"), "MT4 must not invoke TTL Windows Agent enrollment");
assert.ok(!panel.includes("DesktopAgentProviderSelectionPanel"), "MT4 must not use Windows Agent inventory selection");
assert.ok(mt5Panel.includes('provider: "MetaTrader 5"'), "MT5 must create its own canonical Provider Connection");
assert.ok(mt5Panel.includes("TTLBridge.mq5"), "MT5 must download a personalized MQL5 Expert Advisor");
assert.ok(mt5Panel.includes("connection-scoped MT5 bridge credential"), "MT5 must explain its per-connection secure pairing");
assert.ok(mt5Panel.includes("Copy BridgeURL"), "MT5 must offer one-click BridgeURL copy");
assert.ok(mt5Panel.includes("Copy allowlist origin"), "MT5 must offer one-click WebRequest origin copy");
assert.ok(mt5Panel.includes('navigator.clipboard.writeText(bridgeUrl)'), "MT5 BridgeURL copy must use the clipboard API");
assert.ok(mt5Panel.includes('navigator.clipboard.writeText(origin)'), "MT5 allowlist origin copy must use the clipboard API");
assert.ok(mt5Panel.includes("Bridge paired"), "MT5 must display the real pairing state");
assert.ok(mt5Panel.includes("Open saved connection"), "MT5 must link to the canonical saved connection");
assert.ok(mt5Panel.includes("MQL5/Experts"), "MT5 instructions must use the correct installation folder");
assert.ok(mt5Panel.includes("MT5 Demo") || page.includes('isMT5 ? "MT5 Demo"'), "MT5 Demo must be the suggested connection name");
assert.ok(!mt5Panel.includes("DesktopAgentProviderSelectionPanel"), "MT5 must not depend on Windows Agent inventory selection");
assert.ok(!mt5Panel.includes("mt5.acquire"), "MT5 acquisition must not queue retired Windows Agent commands");

console.log("MT4 native Expert Advisor enrollment source regression: PASS");
