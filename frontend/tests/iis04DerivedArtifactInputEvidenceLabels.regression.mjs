import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const frontendRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const workbenchPath = "src/components/institutional-investigation-v2/governance/EvidenceCoordinationWorkbench.tsx";
const source = readFileSync(resolve(frontendRoot, workbenchPath), "utf8");

const selectorStart = source.indexOf("function EvidenceInputSelector(");
assert.notEqual(selectorStart, -1, "Dedicated derived-artifact evidence selector must exist.");
const selectorEnd = source.indexOf("\nfunction FormPanel(", selectorStart);
assert.ok(selectorEnd > selectorStart, "Evidence selector component must be a complete standalone component.");
const selector = source.slice(selectorStart, selectorEnd);

assert.match(source, /<EvidenceInputSelector\s+links=\{links\}\s+value=\{inputLinkIds\}\s+onChange=\{setInputLinkIds\}\s*\/>/,
  "Derived-artifact registration must bind the selector to the existing evidence links and inputLinkIds state.");
assert.doesNotMatch(source, /<select\s+multiple\b/,
  "The plain native multi-select must be removed from derived-artifact input selection.");
assert.match(selector, /type="search"/, "Selector must provide searchable evidence input.");
assert.match(selector, /canonical_evidence_id/, "Search and display must include the complete canonical Evidence ID.");
assert.match(selector, /evidence_link_id/, "Search and selection must retain the investigation evidence-link identity.");
assert.match(selector, /relationship_type/, "Search and metadata must retain the evidence relationship context.");
assert.match(selector, /registry_lifecycle/, "Selector must show Registry lifecycle where supplied.");
assert.match(selector, /evidence_version/, "The actual evidence version must remain available as separately labelled metadata.");
assert.match(selector, /Evidence version \{version\}/, "Evidence version must be displayed as metadata, not appended as a V1-style suffix.");
assert.doesNotMatch(selector, /shortId\s*\(/, "Canonical IDs must not be shortened inside the selector.");
assert.match(selector, /break-all\s+font-mono/, "Full canonical identifiers must wrap instead of truncating or causing horizontal overflow.");
assert.match(selector, /const evidenceTypes = useMemo/, "Evidence type filters must be derived from the available records.");
assert.match(selector, /const filteredLinks = useMemo/, "Search and evidence-type filters must filter the available links.");
assert.match(selector, /typeFilter !== "ALL"/, "The type filter must constrain the visible records.");
assert.match(selector, /Select visible/, "Users must be able to select the currently filtered records.");
assert.match(selector, /Clear selection/, "Users must be able to clear the current selection.");
assert.match(selector, /Selected input evidence/, "Selector must display a selected-input summary.");
assert.match(selector, /updateSelection\(linkId, false\)/, "A selected input must be removable without disturbing other selections.");
assert.match(selector, /await navigator\.clipboard\.writeText\(canonicalId\)/, "Copy ID must copy the complete canonical identifier.");
assert.match(selector, /aria-live="polite"/, "Selector feedback must be announced accessibly.");
assert.match(selector, /MAX_DERIVED_ARTIFACT_INPUT_LINKS/, "UI selection must respect the backend's 100-link request limit.");
assert.match(
  source,
  /input_evidence_link_ids:\s*inputLinkIds/,
  "Derived-artifact request must continue submitting the selected IIS evidence-link IDs.",
);
assert.match(
  source,
  /const availableLinkIds = new Set\(links\.map\(\(item\) => textValue\(item, "evidence_link_id"\)\)\.filter\(Boolean\)\)/,
  "Submission must reject stale selected link references that are absent from the current investigation register.",
);
assert.match(
  source,
  /expected_evidence_version:\s*selected\.evidence_version/,
  "Canonical Registry reconciliation must retain its expected evidence-version check.",
);
assert.match(source, /record\.evidence_version/, "Existing Registry evidence-version inspection must remain intact.");
assert.doesNotMatch(selector, /·\s*v\s*\{/i, "The obsolete V1-style version suffix must not return to the input evidence list.");
assert.match(source, /inputLinkIds\.some\(\(linkId\) => !availableLinkIds\.has\(linkId\)\)/, "Stale selections must be blocked before request submission.");

console.log("IIS-04 derived-artifact evidence selector regression: PASS");
console.log("Assertions: 29");
console.log("Scope: source-contract checks; live browser interaction remains a separate acceptance gate.");
