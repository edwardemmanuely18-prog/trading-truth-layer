import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const root = process.cwd();
const pagePath = path.join(root, "src/app/workspace/[workspaceId]/ucs/[id]/page.tsx");
const apiPath = path.join(root, "src/lib/api.ts");
const page = fs.readFileSync(pagePath, "utf8");
const api = fs.readFileSync(apiPath, "utf8");

let assertions = 0;
function check(condition, message) {
  assert.ok(condition, message);
  assertions += 1;
}

check(page.includes("Canonical TTL assessment standard"), "canonical TTL question remains visible as the shared claim-type standard");
check(page.includes("Claim-specific assessment question"), "the authored question remains visible as the individual claim assessment scope");
check(page.includes("does not replace or weaken the canonical evidence"), "the page explains that the authored question cannot weaken canonical evidence controls");
check(!page.includes("TTL institutional question"), "the former ambiguous question label is removed");
check(!page.includes("Claim-specific question"), "the former ambiguous authored-question label is removed");

check(page.includes('"Source / Processing Route"'), "the evidence table identifies the source/processing route");
check(page.includes('"Evidence Origin"'), "evidence origin remains separately visible");
check(page.includes('"Evidence Resolution State"'), "the resolution column is no longer IEC-specific");
check(!page.includes('"IEC Resolution State"'), "the IEC-only resolution heading is removed");
check(!page.includes("NO QUALIFYING IEC REPRESENTATION"), "missing acquisition evidence is not described as an IEC-only failure");
check(page.includes("source_adapter_families"), "the UI reads the declared adapter-family eligibility");
check(page.includes("source_engines"), "the UI reads the declared provider/source engines");
check(page.includes("actual IEC resolution still requires an approved exact requirement mapping"), "IEC eligibility is not misrepresented as completed mapping");
check(page.includes("This declaration does not mean evidence was acquired through IEC"), "adapter allow-list is explicitly distinguished from actual acquisition");

const apiTypeStart = api.indexOf("export type UCSClaimDefinition");
const apiTypeEnd = api.indexOf("/* ===========================================================", apiTypeStart);
const apiClaimType = api.slice(apiTypeStart, apiTypeEnd);
check(apiClaimType.includes("source_adapter_families?: string[]"), "typed claim response exposes declared acquisition adapter families");
check(apiClaimType.includes("source_metric_keys?: string[]"), "typed claim response exposes allowed source metric keys");

const functionStart = page.indexOf("function contractSourceTreatment(");
const functionEnd = page.indexOf("\nfunction displayableEvidenceRequirements(", functionStart);
assert.ok(functionStart >= 0 && functionEnd > functionStart, "contract source treatment function can be isolated for behavior testing");
const functionSource = page.slice(functionStart, functionEnd);
const transpiled = ts.transpileModule(functionSource, {
  fileName: "contractSourceTreatment.ts",
  reportDiagnostics: true,
  compilerOptions: {
    target: ts.ScriptTarget.ES2020,
    module: ts.ModuleKind.CommonJS,
    strict: true,
  },
});
const diagnostics = (transpiled.diagnostics ?? []).filter(
  (item) => item.category === ts.DiagnosticCategory.Error,
);
check(diagnostics.length === 0, "source treatment function transpiles without TypeScript errors");

const moduleObject = { exports: {} };
vm.runInNewContext(`
  const DOWNSTREAM_OWNER_BY_TYPE = {
    performance_metrics: "TPS",
    risk_metrics: "DAS",
    verification_result: "TVS",
    verification_artifact: "TVS",
    integrity_scan: "Integrity / Evidence Reasoning",
    evidence_graph: "Evidence Reasoning"
  };
  function displayValue(value) {
    return String(value ?? "").replace(/_/g, " ").replace(/\\b\\w/g, (letter) => letter.toUpperCase());
  }
  function requirementOrigin(requirement) {
    return String(requirement.origin ?? "").trim().toUpperCase();
  }
  ${transpiled.outputText}
  module.exports = { contractSourceTreatment };
`, { module: moduleObject, exports: moduleObject.exports }, { timeout: 1000 });
const contractSourceTreatment = moduleObject.exports.contractSourceTreatment;
const requirement = (overrides = {}) => ({
  evidence_type: "account",
  level: "REQUIRED",
  role: "PRIMARY",
  origin: "ACQUISITION",
  source_engines: [],
  source_adapter_families: [],
  ...overrides,
});

const providerOnly = contractSourceTreatment(requirement({
  source_engines: ["DESKTOP_TRADING_ENGINE", "GATEWAY_ENGINE"],
}));
check(providerOnly.label === "PROVIDER CONNECTIONS · ENGINE ELIGIBILITY", "provider engine eligibility is identified independently");
check(providerOnly.detail.includes("Desktop Trading Engine") && providerOnly.detail.includes("Gateway Engine"), "provider source-engine names are shown");
check(!providerOnly.label.includes("IEC"), "provider-only requirements are not attributed to IEC");

const iecOnly = contractSourceTreatment(requirement({
  source_adapter_families: ["INSTITUTIONAL_SOURCE_ADAPTER"],
}));
check(iecOnly.label === "IEC MAPPING CANDIDATE", "IEC-only adapter eligibility is identified independently");
check(iecOnly.detail.includes("approved exact requirement mapping"), "IEC route description retains the approved exact mapping guard");

const dualRoute = contractSourceTreatment(requirement({
  source_engines: ["FINANCIAL_ENGINE"],
  source_adapter_families: ["INSTITUTIONAL_SOURCE_ADAPTER"],
}));
check(dualRoute.label === "PROVIDER CONNECTIONS · ENGINE ELIGIBILITY + IEC MAPPING CANDIDATE", "a requirement with both declared paths shows both paths");
check(dualRoute.detail.includes("does not mean evidence was acquired through IEC"), "dual-route eligibility is not confused with actual acquisition");

const noRoute = contractSourceTreatment(requirement({ source_engines: [], source_adapter_families: [] }));
check(noRoute.label === "ACQUISITION SOURCE NOT DECLARED", "absence of route declarations is explicit rather than guessed");
check(noRoute.tone === "warning", "missing route declaration is visibly flagged");

const registry = contractSourceTreatment(requirement({ origin: "REGISTRY_DERIVED" }));
check(registry.label === "FROM REGISTRY", "Registry-derived treatment remains unchanged");
const crossPillar = contractSourceTreatment(requirement({ origin: "CROSS_PILLAR" }));
check(crossPillar.label === "FROM CLAIM OPERATIONS", "cross-pillar treatment remains unchanged");
const tvs = contractSourceTreatment(requirement({ origin: "SUBSYSTEM_DERIVED", evidence_type: "verification_result" }));
check(tvs.label === "FROM TVS", "downstream subsystem treatment remains unchanged");

console.log(`UCS claim question and evidence-source attribution regression: PASS (${assertions} assertions)`);
