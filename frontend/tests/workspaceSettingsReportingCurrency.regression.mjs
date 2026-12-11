import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const api = readFileSync(new URL("../src/lib/workspace-settings-v2-api.ts", import.meta.url), "utf8");
const page = readFileSync(new URL("../src/components/settings-v2/WorkspaceSettingsV2Page.tsx", import.meta.url), "utf8");
const provider = readFileSync(new URL("../src/components/WorkspaceTimeProvider.tsx", import.meta.url), "utf8");

assert.match(api, /export type WorkspaceTimeContext = \{[\s\S]*?currency: string;/);
assert.match(api, /export type WorkspaceRegionalSettingsUpdate = \{[\s\S]*?currency\?: string;/);
assert.match(page, /id="settings-workspace-reporting-currency"/);
assert.match(page, /currencyChanged \? \{ currency: currencyDraft\.trim\(\)\.toUpperCase\(\) \} : \{\}/);
assert.match(page, /currency: result\.preferences\.currency/);
assert.ok(page.includes("const currencyDraftValid = /^[A-Za-z]{3}$/.test(currencyDraft);"));
assert.match(provider, /reportingCurrency: string/);
assert.match(provider, /setReportingCurrency\(result\.currency \|\| "USD"\)/);
assert.match(provider, /if \(preferences\.currency !== undefined\) setReportingCurrency\(preferences\.currency \|\| "USD"\)/);

console.log("RRP-02 frontend reporting-currency propagation regression: PASS");