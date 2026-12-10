import assert from "node:assert/strict";
import { formatPtlDisplayLabel } from "../src/lib/public-trust-layer-presentation";

const cases: Array<[unknown, string]> = [
  ["ASSET_MANAGER", "Asset Manager"],
  ["FUND_HAS_STRATEGY", "Fund Has Strategy"],
  ["ownership_and_structure", "Ownership And Structure"],
  ["SUBJECT_PROFILE", "Subject Profile"],
  ["AUM_AND_NAV", "AUM And NAV"],
  ["KYC_AML_REVIEW", "KYC AML Review"],
  ["MiFID_II", "MiFID II"],
  ["UCITS_FUND", "UCITS Fund"],
  ["constructor", "Constructor"],
  [null, "Not available"],
  ["   ", "Not available"],
];

for (const [input, expected] of cases) {
  assert.equal(formatPtlDisplayLabel(input), expected, `Unexpected display label for ${String(input)}`);
}

assert.equal(formatPtlDisplayLabel(undefined, "—"), "—");
console.log(`PTL presentation formatter regression: PASS (${cases.length + 1} cases)`);
